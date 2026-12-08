"""Measure the speech DSP and test 5 ms UDP blocks through the production callback."""
import socket, sys, time
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'windows'))
from voice import VoiceProcessor
from transport import Sound, HEADER

sr=16000
rng=np.random.default_rng(42)
noise=rng.normal(0,200,(1200,80)).astype('<i2')
v=VoiceProcessor()
start=time.perf_counter()
out=np.array([v.process(b.tobytes(),8,0) for b in noise])
cost=(time.perf_counter()-start)*1000/len(out)
change=10*np.log10(np.mean(out[750:]**2)/np.mean(noise[750:].astype(float)**2))
assert -9<change<-4,(change,cost)
t=np.arange(80*120)/sr
tone=(3000*np.sin(2*np.pi*2200*t)).astype('<i2')
def run(boost):
    fx=VoiceProcessor()
    return np.concatenate([fx.process(b.tobytes(),0,boost) for b in tone.reshape(-1,80)])
dry,bright=run(0),run(3)
presence=10*np.log10(np.mean(bright[1600:]**2)/np.mean(dry[1600:]**2))
assert abs(presence-3)<.1,presence
np.testing.assert_allclose(dry[240:],tone[:-240],atol=1)
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
    peer.bind(('127.0.0.1',0));peer.settimeout(1)
    a=Sound(*peer.getsockname());a.token=25;a.voice_settings=(8,3)
    try:
        a.held=True
        for b in tone[:800].reshape(-1,80):
            a.capture(b.tobytes(),80,None,None)
            assert len(peer.recv(512))==168
        assert a.mic_meter[1]>0
        a.gain=0
        a.capture(tone[:80].tobytes(),80,None,None)
        assert peer.recv(512)[8:]==bytes(160) and a.mic_meter[1]==0
        a.held=False;a.held=True;a.gain=1.
        for _ in range(5):
            a.capture(bytes(160),80,None,None)
            assert peer.recv(512)[8:]==bytes(160)
        a.digital=True;a.capture(tone[:80].tobytes(),80,None,None)
        frame=tone[:80].tobytes();a.send_digital(frame)
        assert peer.recv(512)[8:]==frame
    finally:
        a.close()
print(f'PASS stationary microphone noise {change:.2f} dB, 2.2 kHz {presence:.2f} dB, {cost:.3f} ms/block, 15 ms DSP delay, zero TX, PTT reset, FT8 bypass')

# Compare the optional hiss filter with the same two-tone microphone input.
def filtered_level(frequency,cutoff):
    v=VoiceProcessor()
    tone=np.rint(2000*np.sin(2*np.pi*np.arange(16000)*frequency/16000)).astype('<i2')
    out=np.concatenate([v.process(b.tobytes(),0,0,cutoff) for b in tone.reshape(-1,80)])
    return np.sqrt(np.mean(out[1600:]**2))
for frequency,lo,hi in [(1000,-.2,.2),(6000,-26,-22)]:
    change=20*np.log10(filtered_level(frequency,3000)/filtered_level(frequency,0))
    assert lo<change<hi,(frequency,change)
print('PASS optional 3 kHz microphone low-pass preserves 1 kHz and attenuates 6 kHz by about 24 dB')
