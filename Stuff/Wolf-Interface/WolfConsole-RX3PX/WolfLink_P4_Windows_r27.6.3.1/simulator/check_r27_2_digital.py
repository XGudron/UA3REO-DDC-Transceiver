"""Exact digital command methods + native decoder PCM loopbacks. No RF output."""
import ast, json, time, sys, tempfile, subprocess, audioop, math
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import numpy as np
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'windows'))
from logbook import BANDS, record, Logbook
from worked import read_day,utc_day
from ft8_codec import mix, tones, waveform,estimate_snr
from receiver import FT8Slots
import receiver
src=ast.parse((root/'windows/digital.py').read_text());klass=next(n for n in src.body if isinstance(n,ast.ClassDef) and n.name=='DigitalModes')
selected=[n for n in src.body if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id in ('DIAL','AUTO_DIAL_MODES') for x in n.targets) or isinstance(n,ast.FunctionDef) and n.name in ('dial_values','working_hz')]
methods=[n for n in klass.body if isinstance(n,ast.FunctionDef) and n.name in ('choose','tune_tick','frequency_hints','action')]
env=dict(BANDS=BANDS,tr=lambda s:s,time=time,json=json,AUTO_MODES=(9,10,13))
exec(compile(ast.Module(body=selected+methods,type_ignores=[]),'digital_actual','exec'),env)
class Prefs:
 def __init__(self):self.d={}
 def value(self,k,d=None):return self.d.get(k,d)
 def setValue(self,k,v):self.d[k]=v
class Fake:
 def clear(self):self.w.protocol='';self.tuning=None;self.target=None
 def state(self):return self.s
for m in methods:setattr(Fake,m.name,env[m.name])
for active in (0,1):
 for mode,hz in [('FT8',14074000),('FT4',14080000),('FT2',14084000),('SSTV',14230000)]:
  f=Fake();calls=[];f.w=NS(held=False,protocol='',front=NS(owner=None),ft8=NS(stop=lambda *_:None,lastslot=0),note=NS(setText=lambda _:None),audio=None,send=calls.append,prefs=Prefs(),profile='WOLF-TS2000');f.s=(active,14200000,1,0,0,0)
  f.choose(mode);assert calls==[f'OP 9000013 dial{"B" if active else "A"} {hz}'],calls
  f.s=(active,hz,1,0,0,0);f.tuning['next']=0;f.tune_tick(f.s);assert calls[-1]=='OP 9000012 mode 9'
  f.s=(active,hz,10,0,0,0);f.tuning['next']=0;f.tune_tick(f.s);assert f.tuning is None and f.target==f.s[:3]
  assert all('voice' not in c and 'PTT' not in c for c in calls)
  assert f.frequency_hints(mode)
  f.s=(active,hz,10,1,0,0);before=len(calls);f.action('select','FT8');assert len(calls)==before
# change band using the new route, then manually override frequencies in preferences
f.s=(1,14084000,10,0,0,0);f.w.protocol='FT2';f.action('band','21200000');assert calls[-1]=='OP 9000013 dialB 21144000'
f.clear();f.s=(1,14200000,10,0,0,0);f.w.prefs.setValue('digital_auto_dial',0);before=len(calls);f.choose('FT4');assert len(calls)==before and f.target==f.s[:3]
f.w.prefs.setValue('digital_auto_dial',1);vals=list(env['DIAL']['FT2']);vals[5]=14085000;f.w.prefs.setValue('digital_dial_FT2',json.dumps(vals));f.choose('FT2');assert calls[-1]=='OP 9000013 dialB 14085000'
f.s=(1,14200000,10,0,0,0);before=len(calls);f.w.held=True;f.tune_tick(f.s);assert len(calls)==before and f.tuning is None;f.w.held=False
print('PASS: FT8/4/2/SSTV actual A/B CAT methods, band switch, editable frequencies, disable option, TX guard')
# Build existing native sources on the host. Keep distributed Mach-O unchanged.
with tempfile.TemporaryDirectory() as td:
 d=Path(td);src=root/'ft8_source';objects=[]
 for file in sorted((src/'src/ftx').glob('*.c'))+sorted((src/'src/fft').glob('*.c')):
  obj=d/(file.stem+'.o');subprocess.run(['cc','-O3','-std=gnu11','-c',str(file),'-o',str(obj)],check=True);objects.append(str(obj))
 ref=d/'encode.c';ref.write_text('#include "message.h"\n#include "encode.h"\n#include <stdio.h>\nint main(int argc,char**argv){ftx_message_t m;uint8_t t[105];if(ftx_message_encode_std(&m,0,argv[1],argv[2],argv[3]))return 1;ft4_encode(m.payload,t);for(int i=0;i<105;i++)printf("%d",t[i]);return 0;}')
 subprocess.run(['cc','-O3','-I'+str(src/'src/ftx'),str(ref),*objects,'-lm','-o',str(d/'encode')],check=True)
 messages=['CQ RX3PX KO84','K1ABC RX3PX -12','RX3PX K1ABC RR73','K1ABC RX3PX R-08','K1ABC RX3PX 73']
 for msg in messages:assert subprocess.check_output([str(d/'encode'),*msg.split()]).decode()==''.join(map(str,tones(msg,'FT2'))),msg
 print('PASS: five independent C FT4-symbol reference vectors (FT2 double-rate transport)')
 subprocess.run(['c++','-O3','-std=c++17',str(src/'FTx.cpp'),str(src/'FtxReceiver.cpp'),*objects,'-lm','-o',str(d/'WolfFTx')],check=True)
 for mode,period,start,early in [('FT8',15,.5,13.4),('FT4',7.5,.5,5.85),('FT2',3.75,.25,2.925)]:
  pcm=mix([dict(message=m,hz=f) for m,f in zip(messages,[700,1500,2300])],.65,mode)
  assert len(pcm)=={'FT8':404480,'FT4':161280,'FT2':80640}[mode]
  slot=(bytes(round(start*32000))+pcm).ljust(round(period*32000),b'\0');slot=slot[:round(early*32000)].ljust(round(period*32000),b'\0')
  rx=FT8Slots();epoch=object();t=time.monotonic()
  with patch.object(receiver,'__file__',str(d/'receiver.py')):rx.decode(epoch,42,slot)
  _,status,rows=rx.results[-1];assert len(rows)>=3,(mode,status,rows)
  for msg,hz in zip(messages,[700,1500,2300]):assert any(r['message']==msg and abs(r['hz']-hz)<=12 for r in rows),(mode,msg,rows)
  print(f'PASS: {mode} early slot, 3 actual CRC-checked signals, {time.monotonic()-t:.3f}s')
 for expected in (-20,-15,-10,0):
  rng=np.random.default_rng(2);noise=.08;amp=(2*noise**2*2500/8000*10**(expected/10))**.5;x=rng.normal(0,noise,60000);wave=waveform(messages[0],1300,protocol='FT2')*amp;x[4000:4000+len(wave)]+=wave;measured=estimate_snr(np.rint(np.clip(x,-1,1)*32767).astype('<i2').tobytes(),1300,'FT2');assert abs(measured-expected)<=4,(expected,measured)
 print('PASS: approximate FT2 SNR in synthetic AWGN')
 # FT2 ADIF must be recorded with MFSK / FT2 submode.
 now=time.time();path=d/'test.adi';row=record('K1ABC','RX3PX','FN42','KO84',now,now,14084000,'-12','-08',mode='FT2');assert '<MODE:4>MFSK' in row and '<SUBMODE:3>FT2' in row;Logbook(path).append(row);assert (utc_day(now),'20M','FT2','K1ABC') in read_day(path,utc_day(now))
 print('PASS: FT2 ADIF and duplicate guard')
