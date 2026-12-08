"""Reproduce TCP-disconnect/driver-stall without native Mac or real TX.
Uses actual Panel methods extracted from source, real Sound/UDP and fake PortAudio.
"""
import ast, socket, sys, threading, time
from pathlib import Path
from types import SimpleNamespace as NS, MethodType
from unittest.mock import patch
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'windows'))
from transport import Sound, HEADER, SAMPLES
from audio_devices import AudioDevices
from audio_retirement import AudioRetirements, GuiHeartbeat

def until(fn,timeout=4):
    end=time.monotonic()+timeout
    while not fn() and time.monotonic()<end:time.sleep(.005)
    assert fn(),'timeout'

# Actual Panel lifecycle methods (Qt itself is not installed on this test host).
tree=ast.parse((root/'windows/wolflink.py').read_text());panel=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=='Panel')
names=('close_audio','open_connection','connected','audio_service','closeEvent')
methods=[x for x in panel.body if isinstance(x,ast.FunctionDef) and x.name in names]
import queue
calls=[]
def mark(s):return lambda *a,**k:calls.append(s)
class DriverError(Exception):pass
class Probe:
    def snapshot(self):return None
class Stream:
    def __init__(self,**kw):
        self.samplerate=kw['samplerate'];self.channels=kw['channels'];self.latency=.05;self.active=False;self.closed=False;instances.append(self)
    def start(self):self.active=True
    def abort(self):self.active=False
    def close(self,ignore_errors=True):
        close_enter.set();assert close_release.wait(12);self.closed=True
class Duplex(Stream):pass
class Input(Stream):pass
class Output(Stream):pass
inv=[dict(name='Built-in',max_input_channels=1,max_output_channels=1,default_samplerate=16000)]
fake=NS(RawStream=Duplex,RawInputStream=Input,RawOutputStream=Output,PortAudioError=DriverError,default=NS(device=(0,0)))
fake.query_devices=lambda i=None,kind=None:inv if i is None else inv[i]
class Prefs:
    def value(self,k,d=None):return {'input_name':'','output_name':'','key_r4':'123'}.get(k,d)
    def setValue(self,*a):pass
for stalled_phase in ('native-close','route-probe'):
    logs=[];calls.clear();instances=[];close_enter=threading.Event();close_release=threading.Event();probe_enter=threading.Event();probe_release=threading.Event();block_probe=False
    class BlockingProbe:
        def snapshot(self):
            if block_probe:probe_enter.set();assert probe_release.wait(12)
            return None
    with patch.dict(sys.modules,{'sounddevice':fake}),socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
        peer.bind(('127.0.0.1',0));peer.settimeout(.2)
        retirement=AudioRetirements(logs.append)
        old=Sound(*peer.getsockname());old.token=77
        old.devices=AudioDevices(old,BlockingProbe)
        old.devices.service(True,('',''),True);until(lambda:old.devices.active and not old.devices.busy)
        old_streams=list(instances);assert old_streams
        if stalled_phase=='route-probe':block_probe=True;assert probe_enter.wait(3)
        ns=dict(time=time,queue=queue,tr=lambda x:x,Sound=lambda host:Sound(host,peer.getsockname()[1]),AudioSpectrum=lambda:None,
                QIODevice=NS(OpenModeFlag=NS(ReadWrite=1)),QAbstractSocket=NS(NetworkLayerProtocol=NS(IPv4Protocol=1),SocketOption=NS(LowDelayOption=1,KeepAliveOption=2)),QDialog=NS(DialogCode=NS(Rejected=0)))
        exec(compile(ast.Module(body=methods,type_ignores=[]),'real_panel_methods','exec'),ns)
        wire=NS(connectToHost=mark('connect'),setSocketOption=lambda *a:None,peerAddress=lambda:NS(toString=lambda:'127.0.0.1'),flush=mark('flush'),disconnectFromHost=mark('disconnect'))
        w=NS(audio=old,audio_retirements=retirement,_closing=False,_exit_pending=False,_settings_dialog=None,
             retry_at=0,want_connection=True,health=NS(persist=logs.append,event=logs.append,connected=mark('connected')),prefs=Prefs(),wire=wire,note=NS(setText=mark('note')),connect_btn=NS(setText=mark('connect_btn')),
             configure_voice=lambda:None,audio_wanted=True,decoder=None,audio_spectrum=None,send=lambda *a:calls.append(a[0]),
             ready=True,state=[0,7140000,14230000,1,1,0,0,0,1,1],laststate=time.monotonic(),held=False,front=NS(owner=None),
             ft8=NS(seq=None,keyed=False,sending=False,rx_pending=None),digital=NS(lease=None,preparing=False,tuning=None),restore_busy=False,
             save_vfo_snapshot=mark('save vfo'),release=mark('release'),shutdown=mark('shutdown'))
        for name in names:setattr(w,name,MethodType(ns[name],w))
        try:
            start=time.monotonic();w.close_audio(wait=False);assert time.monotonic()-start<.2
            assert w.audio is None and old.closed.is_set()
            if stalled_phase=='native-close':assert close_enter.wait(3)
            until(lambda:not retirement.data_pending)
            retirement.poll();assert retirement.driver_pending and retirement.items[0].thread.is_alive()
            # Genuine Panel open_connection/connected must not wait for old CoreAudio.
            w.open_connection();assert 'connect' in calls;w.connected()
            new=w.audio;new.token=99;assert new is not old and new.devices is None and new.device_busy
            assert any(x.startswith('HELLO ') for x in calls)
            # Even with old native driver blocked, UDP and decoder listener operate.
            seen=[];new.digital_rx=NS(accept=lambda seq,pcm:seen.append(seq))
            for i in range(1,21):peer.sendto(HEADER.pack(99,i)+SAMPLES.pack(*([i]*80)),('127.0.0.1',new.port))
            until(lambda:len(seen)==20);assert seen==list(range(1,21))
            w.audio_service(time.monotonic());assert new.devices is None
            # Diagnostic wait record works without waiting for a real 30 s interval.
            retirement.poll(retirement.items[0].started+3.1)
            assert any('SHUTDOWN waiting' in x and 'phase=join-driver' in x for x in logs),logs
            assert any('SHUTDOWN stack' in x for x in logs)
            event=NS(accept=mark('accept'),ignore=mark('ignore'))
            def finished():retirement.poll();return not retirement.items
            if stalled_phase=='native-close':
                # Another disconnect while the first driver is hung: no growing
                # set of native owners, and new UDP is still available.
                w.close_audio(wait=False);until(lambda:not retirement.data_pending)
                w.open_connection();w.connected();new=w.audio;new.token=100
                assert new.devices is None and new.device_busy and instances==old_streams
                close_release.set();until(finished)
                assert not retirement.driver_pending and not retirement.failed
                w.laststate=time.monotonic();w.audio_service(time.monotonic())
                until(lambda:new.devices and new.devices.active and not new.devices.busy)
                assert w.audio is new and not new.device_busy and len(instances)>len(old_streams)
                w.close_audio();assert not retirement.items
            else:
                # Closing the window while driver is stuck does not block the caller.
                start=time.monotonic();w.closeEvent(event);assert time.monotonic()-start<.2
                assert 'ignore' in calls and 'accept' not in calls and w.audio is None
                assert calls.index('release')<calls.index('RX')<calls.index('flush')<calls.index('disconnect')
                assert instances==old_streams
                block_probe=False;probe_release.set();close_release.set()
                until(finished);assert not retirement.driver_pending and not retirement.failed
                w.closeEvent(event);assert calls[-2:]==['shutdown','accept']
            assert all(x.closed for x in old_streams)
            assert any('AUDIO SHUTDOWN joined' in x for x in logs)
        finally:
            block_probe=False;probe_release.set();close_release.set()
            if w.audio:w.close_audio()
            retirement.wait();old.close()
    print('PASS: '+stalled_phase+' stall, non-blocking disconnect, fresh CAT handshake, 20 UDP packets, no concurrent native driver, recovery/deferral')

logs=[];g=GuiHeartbeat(logs.append)
try:
    g.touch(time.monotonic()-5);until(lambda:any('GUI WATCHDOG stack' in x for x in logs),timeout=3)
    g.touch(time.monotonic());until(lambda:any('responsive again' in x for x in logs),timeout=3)
finally:g.close();g.worker.join(2)
print('PASS: independent GUI heartbeat detects stall and recovery, stack locations only')
