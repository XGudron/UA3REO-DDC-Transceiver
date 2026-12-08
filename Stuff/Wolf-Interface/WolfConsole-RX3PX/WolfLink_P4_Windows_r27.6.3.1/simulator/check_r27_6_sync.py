"""Offline integration tests: no real HTTP, no Keychain writes, no external QSO."""
import sys,tempfile,time,datetime as dt,json,sqlite3,threading,subprocess
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch
from types import SimpleNamespace
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'windows'))
import log_sync as m
from logbook import record,field

def adif(call='K1ABC',station='N0CALL',offset=0,mode='FT8'):
    t=time.time()+offset
    return record(call,station,'FN42','EM00',t-2,t,14074000,'-12','+03',mode,name='Test Name',city='Test City')

def row(*a,**kw):return m.parse_adif(adif(*a,**kw))[0]

class Vault:
    def __init__(self):self.data={}
    def get(self,k):return dict(self.data.get(k,{}))
    def set(self,k,v):self.data[k]=dict(v)

class MockHTTP:
    def __init__(self):self.calls=[];self.fail=None;self.remote=[]
    def __call__(self,url,**kw):
        self.calls.append((url,kw));assert url.startswith('https://')
        if self.fail:raise self.fail
        if 'qrz.com' in url:
            action=kw['form']['ACTION']
            if action=='STATUS':return 200,'RESULT=OK&DATA=mock'
            if action=='INSERT':return 200,'RESULT=OK&LOGID=123&COUNT=1'
            if action=='FETCH':return 200,urlencode({'RESULT':'OK','COUNT':len(self.remote),'ADIF':m.HEADER+''.join(m.payload(r) for r in self.remote)})
        if 'eqsl.cc' in url:
            if 'ImportADIF' in url:return 200,'<br>Result: 1 out of 1 records added'
            if 'DownloadInBox' in url:return 200,'Your ADIF log file has been built <a href="/test.adi">ADIF</a>'
            return 200,m.HEADER+''.join(m.payload(r) for r in self.remote)
        if 'clublog.org' in url or 'hamqth.com' in url:return 200,'QSO OK'
        if 'hrdlog.net' in url:return 200,'<Response><Result>OK</Result></Response>'
        if 'get_contacts_adif' in url:return 200,json.dumps({'exported_qsos':len(self.remote),'adif':m.HEADER+''.join(m.payload(r) for r in self.remote)})
        if '/api/qso' in url:return 201,'{"status":"success"}'
        if 'lotwreport' in url:return 200,m.HEADER+''.join(m.payload(r) for r in self.remote)
        raise AssertionError('unexpected URL')

with tempfile.TemporaryDirectory() as td:
    p=Path(td);journal=p/'log.adi';journal.write_text(m.HEADER+adif('K2OLD',offset=-86400));original=journal.read_bytes();vault=Vault();http=MockHTTP()
    e=m.SyncEngine(p/'sync',keychain=vault,sender=http);e.store=m.Store(p/'sync'/'sync.sqlite3');e.update(journal,True)
    conf=dict(call='N0CALL',path=str(journal),enabled=True,pull=False,user='test@example.invalid')
    e.save('qrz',conf,{'secret':'FAKE-KEY-TEST'});cfg=e.store.configs()['qrz'];assert 'FAKE-KEY-TEST' not in json.dumps(cfg);assert len(vault.data)==1
    e.cycle();assert not http.calls and not e.store.snapshot()['recent']
    # Manual and digital completed contacts are scanned, not historic imports; station mismatch ignored.
    a=adif('K3NEW',offset=2,mode='SSB');b=adif('K4DIG',offset=3,mode='FT4');foreign=adif('K5WRONG','N1OTHER',offset=4)
    imported=m.payload(row('K6IMP',offset=5));incomplete=adif('K7INC',offset=6).replace('<QSO_COMPLETE:1>Y','<QSO_COMPLETE:1>N')
    with journal.open('a') as f:f.write(a+a+b+foreign+imported+incomplete)
    before=journal.read_bytes();e.scan_cache.clear();e.cycle()
    assert len(http.calls)==1;assert e.store.snapshot()['summary']['qrz']['counts']=={'queued':1,'sent':1}
    e.last_send.clear();e.cycle();assert e.store.snapshot()['summary']['qrz']['counts']=={'sent':2}
    assert all(c[1]['form']['ACTION']=='INSERT' for c in http.calls);assert journal.read_bytes()==before
    assert any('<SUBMODE:3>FT4' in c[1]['form']['ADIF'] for c in http.calls)
    # No duplicates after scan, restart, or confirmation matching.
    e.store.db.close();e.store=m.Store(p/'sync'/'sync.sqlite3');e.scan_cache.clear();e.last_send.clear();e.cycle();assert len(http.calls)==2
    http.remote=[m.parse_adif(b)[0]];e.pull('qrz',cfg,False);assert e.store.snapshot()['summary']['qrz']['confirmed']==1
    assert e.store.snapshot()['statuses'][m.identity(m.parse_adif(b)[0])]['qrz']=='confirmed'
    # Error after possible acceptance: no automatic replay. Manual resolution only.
    with journal.open('a') as f:f.write(adif('K8UNC',offset=7))
    e.scan_cache.clear();e.last_send.clear();http.fail=m.SyncError('review','timeout');e.cycle();assert e.store.snapshot()['summary']['qrz']['counts']['review']==1
    calls=len(http.calls);e.last_send.clear();e.cycle();assert len(http.calls)==calls
    review=next(r for r in e.store.snapshot()['recent'] if r[2]=='review');e.operation('resolve',('qrz',review[1],'retry'));http.fail=None;e.last_send.clear();e.cycle();assert len(http.calls)==calls+1
    # Offline DNS failure remains durable and retryable; account/path switch isolates queue.
    with journal.open('a') as f:f.write(adif('K9OFF',offset=8))
    e.scan_cache.clear();e.last_send.clear();http.fail=m.SyncError('retry','network unavailable');e.cycle();assert e.store.snapshot()['summary']['qrz']['counts']['retry']==1
    calls=len(http.calls);e.last_send.clear();e.cycle();assert len(http.calls)==calls
    http.fail=None;e.operation('pause',('qrz',));e.scan_cache.clear();e.last_send.clear();e.cycle();assert len(http.calls)==calls
    e.save('qrz',conf,{});assert e.store.configs()['qrz']['scope']==cfg['scope'];e.update(p/'other.adi',True);e.cycle();assert len(http.calls)==calls
    # Crash during sending is ambiguous, not replayed.
    e.store.db.execute("UPDATE jobs SET status='sending' WHERE status='retry'");e.store.db.commit();e.store.db.close();e.store=m.Store(p/'sync'/'sync.sqlite3');assert e.store.snapshot()['summary']['qrz']['counts']['review']==1
    # Secure filtered archive copy, no change to local ADIF.
    out=p/'export.adi';e.operation('export',(str(journal),'N0CALL','',str(out)));assert len(list(m.rows_from(out)))==6 # old, 2 new, imported, uncertain, offline
    assert not any(r['CALL'] in ('K5WRONG','K7INC') for r in m.rows_from(out));assert journal.read_bytes().startswith(original)
    assert 'FAKE-KEY-TEST' not in (p/'sync'/'sync.sqlite3').read_bytes().decode('latin1')
    e.store.db.close()
    print('PASS: new QSO only, FT4 + manual, old/archive/foreign/incomplete excluded, dedup, restart, QSL, timeout review, DNS retry, pause, scope, crash, ADIF export, secrets not in SQLite')

# Exercise actual adapter functions and validation with synthetic replies; never contact real services.
r=row();http=MockHTTP();c=dict(call='N0CALL',user='TEST',location='home',url='https://wavelog.example.invalid',path='/tmp/test.adi',pull=False);secret={'secret':'FAKE','api':'FAKE-APP'}
for s in ('qrz','eqsl','club','hrd','hamqth','wave'):
    config=dict(c,location='1' if s=='wave' else c['location']);assert m.upload(s,config,secret,r,http)=='sent'
with patch.object(m,'tqsl_path',return_value='/fake/tqsl'),patch.object(m.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run:
    assert m.upload('lotw',c,secret,r,http)=='sent';args=run.call_args.args[0];assert '-u' in args and '-l' in args and 'FAKE' not in args
for s in m.PULL:
    config=dict(c,location='1' if s=='wave' else c['location']);http.remote=[r];assert len(m.download(s,config,secret,http))==1
    assert m.match_remote([r],[r],c['call'])[0][0][0]==m.identity(r)
assert not m.match_remote([r,r],[r],c['call'])[0]
assert not m.match_remote([r],[dict(r,APP_EQSL_SWL='Y')],c['call'])[0]
try:m.upload('hrd',c,secret,r,lambda *a,**k:(200,'<html>login</html>'));raise AssertionError('unknown response accepted')
except m.SyncError as err:assert err.status=='review'
try:m.config_valid('wave',dict(c,url='http://example.invalid'),secret);raise AssertionError('insecure HTTP allowed')
except m.SyncError:pass
print('PASS: all seven adapters, four read paths, ambiguous/SWL QSL rejected, HTTPS guard, no real requests')

# Actual asynchronous lifecycle and single-instance exclusion.
with tempfile.TemporaryDirectory() as td:
    d=Path(td);v=Vault();a=m.SyncEngine(d,keychain=v,sender=MockHTTP());b=m.SyncEngine(d,keychain=v,sender=MockHTTP());a.start()
    deadline=time.monotonic()+3
    while a.revision==0 and time.monotonic()<deadline:time.sleep(.02)
    assert a.revision>0;b.start();b.thread.join(3);assert 'Другой экземпляр' in b.message
    a.close();a.thread.join(3);assert not a.thread.is_alive()
print('PASS: asynchronous startup/close and single worker lock')
