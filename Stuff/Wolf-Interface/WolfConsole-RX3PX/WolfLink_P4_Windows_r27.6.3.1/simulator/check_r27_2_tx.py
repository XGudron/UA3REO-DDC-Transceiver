"""Run with qt_core_double.py on a machine without Qt. Real localhost UDP only."""
import collections, socket, time, sys, tempfile, os
from pathlib import Path
from types import SimpleNamespace as NS
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'windows'))
from PySide6.QtCore import QObject
from ft8_control import FT8Control
from ft8_codec import mix
from transport import Sound,HEADER
with tempfile.TemporaryDirectory() as td:
 os.environ['HOME']=td
 class W(QObject):
  def __init__(self):
   super().__init__();self.protocol='FT2';self.ready=True;self.held=False;self.state=[1,7100000,14084000,1,10,0,0,0,1,1];self.laststate=time.monotonic();self.front=NS(owner=None,ftInfo=NS(emit=lambda _:None));self.note=NS(setText=lambda _:None);self.prefs=NS(value=lambda k,d=None:{'ft_call':'RX3PX','ft_grid':'KO84'}.get(k,d));self.sent=[]
  def send(self,s):self.sent.append(s)
  def ft_context(self,ctx):return (*ctx,'FT2')
 w=W()
 with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
  peer.bind(('127.0.0.1',0));peer.settimeout(4);w.audio=Sound(*peer.getsockname());w.audio.token=123;w.audio.digital=True;w.audio.held=True
  c=FT8Control(w);c.timer.stop();c.configure();assert c.period==3.75 and c.protocol=='FT2' and c.seq.spacing==200
  pcm=mix([dict(message='CQ RX3PX KO84',hz=1500)],.65,'FT2');assert len(pcm)==80640
  slot=(time.time()+.10-.25)/3.75;c.transmit(slot,pcm);received=[];start=None;end=None
  while sum(1 for p in received if p[8:]!=bytes(160))<504:
   p=peer.recv(2048);received.append(p);t=time.monotonic()
   if p[8:]!=bytes(160):start=t if start is None else start;end=t
  c.worker.join(1);assert not c.worker.is_alive();assert 2.45<=end-start<=2.65,(end-start)
  assert all(len(p)==168 and HEADER.unpack_from(p)[0]==123 for p in received)
  assert b''.join(p[8:] for p in received[-504:])==pcm
  assert any(r[0]=='sent' for r in c.results)
  # Cancellation never emits a completed transmission notification.
  c.results.clear();c.transmit((time.time()+.10-.25)/3.75,pcm);time.sleep(.18);c.cancel_tx.set();c.worker.join(1);assert not c.worker.is_alive() and not any(r[0]=='sent' for r in c.results)
  w.audio.close()
 print('PASS: FT2 period/spacing, actual 504 × 5ms UDP packets, intact PCM and cancellation (localhost only)')
