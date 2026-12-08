"""Local UDP loopback and CoreAudio callback model. No hardware needed."""
from pathlib import Path
import socket
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"windows"))
from transport import Sound, SAMPLES, HEADER

with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
    peer.bind(("127.0.0.1",0))
    peer.settimeout(1)
    audio=Sound(*peer.getsockname(),profile="ultra")
    try:
        audio.stream=True
        audio.depth=audio.dynamic_depth=2 # legacy 10 ms callback fixture
        audio.volume=2
        audio.token=88
        samples=list(range(320))
        for i in range(4):
            packet=SAMPLES.pack(*samples[i*80:(i+1)*80])
            peer.sendto(HEADER.pack(88,i+1)+packet,("127.0.0.1",audio.port))
        until=time.monotonic()+1
        while len(audio.queue)<4 and time.monotonic()<until:time.sleep(.001)
        result=bytearray()
        for n in (103,17,120,80):
            out=bytearray(2*n);audio.playback(out,n,None,None);result.extend(out)
        import struct
        assert struct.unpack("<320h",result)==tuple(2*x for x in samples)
        audio.volume=12
        audio.queue.append(SAMPLES.pack(*([2500]*80)))
        audio.depth=1
        missed=type("Flags",(),{"output_underflow":True})()
        out=bytearray(192)
        audio.playback(out,96,None,missed)
        values=struct.unpack("<96h",out)
        assert values[:80]==(30000,)*80 and values[-1]==0 and audio.host_underruns==1
        assert all(a>b for a,b in zip(values[79:-1],values[80:]))
        audio.queue.append(SAMPLES.pack(*([-3000]*80)))
        audio.queue.append(SAMPLES.pack(*([-3000]*80)))
        audio.playback(out,96,None,None)
        assert struct.unpack_from("<h",out)[0]==-2048
        audio.held=True;audio.gain=1.
        audio.capture(result[:24],12,None,None)
        audio.capture(result[24:320],148,None,None)
        assert peer.recv(512)==HEADER.pack(88,1)+result[:160]
        assert peer.recv(512)==HEADER.pack(88,2)+result[160:320]
        audio.gain=0
        audio.capture(SAMPLES.pack(*([-32768,32767]*40)),80,None,None)
        assert peer.recv(512)==HEADER.pack(88,3)+bytes(SAMPLES.size)
        print("PASS Mac microphone at 0% sends digital silence with valid heartbeat")
        print("PASS UDP loopback, gain, variable buffer lengths, two TX frames")
    finally:
        audio.stream=None
        audio.close()

# The arrival rate is correct but all 20 packets arrive together every 100 ms.
# Once primed, the callback must preserve the complete stream, including order.
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
    peer.bind(("127.0.0.1",0))
    audio=Sound(*peer.getsockname())
    try:
        audio.token=1
        audio.volume=36
        result=[]
        for period in range(20):
            for j in range(20):
                value=period*20+j+1
                audio.enqueue(SAMPLES.pack(*([value]*80)),period*.1+j*.000005)
            for j in range(20):
                block=bytearray(160)
                audio.playback(block,80,None,None)
                result.append(SAMPLES.unpack(block)[0])
        assert result==[i*36 for i in range(1,401)]
        assert (audio.underruns,audio.trimmed)==(0,0)
        assert 20<=audio.reserve<=22
        print("PASS 100 ms bursts, 400 ordered packets, 36x gain, zero discarded or starved")
    finally:
        audio.close()
