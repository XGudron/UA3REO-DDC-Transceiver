"""UTC and headset regression. No credentials, real external QSO or hardware."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from email.utils import formatdate
import datetime as dt, os, sys, time, socket, struct, tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'windows'))
import log_sync as m
from logbook import record
from audio_devices import resolve_devices,AudioDevices
from transport import Sound,HEADER,SAMPLES

# UTC across local midnight and UTC midnight, including DST zone and +3 zone.
old_tz=os.environ.get('TZ')
try:
    for tz in ('Europe/Moscow','Europe/Amsterdam','America/New_York'):
        os.environ['TZ']=tz;time.tzset()
        t=dt.datetime(2025,12,31,23,59,58,tzinfo=dt.timezone.utc).timestamp()
        r=m.parse_adif(record('K1ABC','RX3PX','','',t,t+5,7105000,'59','59','SSB'))[0]
        assert (r['QSO_DATE'],r['TIME_ON'],r['QSO_DATE_OFF'],r['TIME_OFF'])==('20251231','235958','20260101','000003')
        assert not m.qso_time_problem(r,now=t+6)
        assert m.qso_time_problem(dict(r,QSO_DATE_OFF='20251231'),now=t+6)
        assert m.qso_time_problem(r,now=t-120)
        assert m.qso_time_problem(dict(r,TIME_ON='246000'),now=t+6)
        assert not m.qso_time_problem(dict(r,TIME_ON='2359'),now=t+6)
        assert m.parse_adif(m.payload(r))[0]['TIME_ON']=='235958'
finally:
    if old_tz is None:os.environ.pop('TZ',None)
    else:os.environ['TZ']=old_tz
    time.tzset()
print('PASS: ADIF UTC in 3 timezones, midnight rollover, 4/6-digit time, invalid/future/end-before-start review, unchanged outbound UTC')
base=1700000000
for shift,state in ((0,'ok'),(12,'warn'),(3600,'bad'),(-10800,'bad')):
    x=m.clock_sample(formatdate(base+shift,usegmt=True),'0',base,base+.2,100,100.2)
    assert x['state']==state and abs(x['offset']-shift)<1
for age,w1,m1 in (('90',base+.2,100.2),('0',base+3600,100.2),('0',base+6,106)):
    try:m.clock_sample(formatdate(base,usegmt=True),age,base,w1,100,m1)
    except ValueError:pass
    else:raise AssertionError('stale/unstable sample accepted')
print('PASS: clock offset and uncertainty, cached date/clock jump/slow reply rejected')
class Vault:
    def __init__(self):self.d={}
    def get(self,k):return self.d.get(k,{})
    def set(self,k,v):self.d[k]=v
with tempfile.TemporaryDirectory() as td:
    p=Path(td);journal=p/'log.adi';journal.write_text(m.HEADER);calls=[];logs=[]
    def send(url,**kw):calls.append(kw);return 200,'RESULT=OK&LOGID=1&COUNT=1'
    state={'state':'bad','offset':3600,'uncertainty':1.2}
    def clock():
        if state['state']=='unknown':raise OSError('offline')
        return state.copy()
    e=m.SyncEngine(p,logger=logs.append,keychain=Vault(),sender=send,clock_probe=clock);e.store=m.Store(p/'test.sqlite3');e.update(journal,True)
    e.save('qrz',dict(call='RX3PX',path=str(journal),enabled=True,pull=False),{'secret':'FAKE'})
    t=time.time()+2
    with journal.open('a') as f:f.write(record('K1ABC','RX3PX','','',t,t,7105000,'59','59','SSB'))
    e.cycle();assert not calls and e.clock_bad and e.snapshot['clock']['blocked'];assert e.store.snapshot()['summary']['qrz']['counts']=={'queued':1}
    state['state']='unknown';e.check_clock(True);e.cycle();assert not calls and e.clock_bad
    state.update(state='ok',offset=0);e.check_clock(True);e.cycle();assert len(calls)==1 and not e.clock_bad
    assert e.store.snapshot()['summary']['qrz']['counts']=={'sent':1}
    t=time.time()+3600
    with journal.open('a') as f:f.write(record('K2ABC','RX3PX','','',t,t,7105000,'59','59','SSB'))
    before=journal.read_bytes();e.scan_cache.clear();e.last_send.clear();e.cycle()
    assert len(calls)==1 and e.store.snapshot()['summary']['qrz']['counts']=={'sent':1,'review':1}
    assert journal.read_bytes()==before and any('LOG SYNC CLOCK' in x for x in logs) and any('QSO PRECHECK' in x for x in logs)
    assert 'FAKE' not in '\n'.join(logs);e.store.db.close()
print('PASS: durable queue paused by verified drift, failure does not clear pause, good clock resumes, future QSO review, no ADIF rewrite/credentials')

def dev(name,i,o,rate):return dict(name=name,max_input_channels=i,max_output_channels=o,default_samplerate=rate)
inv=[dev('MacBook Microphone',1,0,48000),dev('MacBook Speakers',0,2,48000),dev('MI AIRDOTS BASIC_R (Output)',0,2,44100),dev('MI AIRDOTS BASIC_R (Input)',1,0,48000),dev('Other BT',1,0,48000)]
r1=(90,83,((90,'MacBook Microphone','bltn'),(83,'MacBook Speakers','bltn')))
r2=(90,135,r1[2]+((135,'MI AIRDOTS BASIC_R','blue'),(141,'MI AIRDOTS BASIC_R','blue'),(150,'Other BT','blue')))
assert resolve_devices(inv,(0,2),('',''),r2)[:3]==(3,2,True)
assert resolve_devices(inv,(4,2),('',''),r2)[:3]==(3,2,True)
assert resolve_devices(inv,(4,2),('@system',''),r2)[:3]==(4,2,True)
assert resolve_devices(inv,(4,2),('MacBook Microphone',''),r2)[:3]==(0,2,True)
assert resolve_devices(inv,(4,2),('@disabled',''),r2)[:3]==(-2,2,True)
assert resolve_devices(inv[:3]+inv[4:],(3,2),('',''),r2)[:3]==(0,2,True)
assert resolve_devices(inv[:2],(0,1),('',''),r1)[:3]==(0,1,False)
usb=inv[:2]+[dev('USB Headset',1,2,48000)]
assert resolve_devices(usb,(0,2),('',''),(90,160,r1[2]+((160,'USB Headset','usb '),)))[:3]==(2,2,False)
print('PASS: automatic same headset input, distinct input/output device names, other Bluetooth ignored, explicit/system/off overrides, USB headset and unplug')

class DriverError(Exception):pass
opens=[];fake=NS(route=r1,default=NS(device=(0,1)))
class Stream:
    def __init__(self,**kw):self.kw=kw;self.samplerate=kw['samplerate'];self.channels=kw['channels'];self.latency=.05;self.active=False
    def start(self):
        opens.append((type(self).__name__,self.kw['device'],self.samplerate))
        if isinstance(self,Input) and self.kw['device']==3 and self.samplerate==16000:raise DriverError('native mic only')
        self.active=True
    def abort(self):self.active=False
    def close(self,ignore_errors=True):self.active=False
class Duplex(Stream):pass
class Input(Stream):pass
class Output(Stream):pass
class Probe:
    def snapshot(self):return fake.route
fake.RawStream=Duplex;fake.RawInputStream=Input;fake.RawOutputStream=Output;fake.PortAudioError=DriverError
fake.query_devices=lambda i=None,kind=None: (inv[i] if i is not None else inv[:2] if fake.route==r1 else inv)
def until(fn,timeout=4):
    end=time.monotonic()+timeout
    while not fn() and time.monotonic()<end:time.sleep(.005)
    assert fn(),'timeout'
with patch.dict(sys.modules,{'sounddevice':fake}),socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
    peer.bind(('127.0.0.1',0));peer.settimeout(.1);s=Sound(*peer.getsockname(),profile='ultra');s.token=99;s.gain=1;s.voice_settings=(0,0)
    seen=[]
    class Tap:
        def accept(self,seq,pcm):seen.append(seq)
    s.digital_rx=Tap();d=AudioDevices(s,Probe);s.devices=d
    try:
        until(lambda:d.route==r1);d.service(True,('',''),True);until(lambda:d.active and not d.busy)
        assert d.input_name=='MacBook Microphone'
        fake.route=r2;fake.default.device=(0,2);until(lambda:d.route==r2);d.retry_at=0;d.service(True,('',''),False);assert not d.busy
        d.service(True,('',''),True);until(lambda:d.active and not d.busy)
        assert d.input_name==inv[3]['name'] and d.output_name==inv[2]['name'] and d.input_rate==48000
        assert opens[-3:]==[('Input',3,16000),('Input',3,48000),('Output',2,44100)]
        callback=s.microphone.kw['callback'];pcm=struct.pack('<480h',*([500]*480));callback(pcm,480,None,None)
        try:peer.recv(4096)
        except socket.timeout:pass
        else:raise AssertionError('mic sent without PTT')
        s.held=True;callback(pcm,480,None,None);data=peer.recv(4096);assert len(data)==HEADER.size+SAMPLES.size and HEADER.unpack_from(data)[0]==99;s.held=False
        # Native output and UDP decoders still separate.
        for seq in range(1,9):peer.sendto(HEADER.pack(99,seq)+SAMPLES.pack(*([seq]*80)),('127.0.0.1',s.port))
        until(lambda:len(seen)==8)
        fake.route=r1;fake.default.device=(0,1);until(lambda:d.route==r1);d.retry_at=0;d.service(True,('',''),True);until(lambda:d.active and not d.busy)
        assert d.input_name=='MacBook Microphone' and d.output_name=='MacBook Speakers'
    finally:s.close()
    assert not d._thread.is_alive()
print('PASS: worker microphone-first open, native rate fallback/resampling, PTT gating, UDP tap, automatic return and close barrier')
