"""Offline regression, fake Agent responses only; no external uploads."""
import ast,sys,time,tempfile,json,re
from pathlib import Path
from types import SimpleNamespace as NS
from urllib.parse import urlencode
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'windows'))
import log_sync as m
from logbook import record
class Vault:
    def __init__(self):self.data={}
    def get(self,k):return self.data.get(k,{})
    def set(self,k,v):self.data[k]=v
class Agent:
    def __init__(self):self.calls=[];self.call='RX3PX';self.reply={'STATUS':'OK'}
    def __call__(self,url,**kw):
        assert url=='https://hamlog.online/api/agent/'
        data=json.loads(kw['body']);verb=next(iter(data));self.calls.append(verb)
        return 200,json.dumps({'STATUS':'OK','CALLSIGN':self.call,'EXPIRES':time.time()+10000} if verb=='KEYSTATUS' else self.reply)
def qso(call,offset=-86400):
    t=time.time()+offset
    return record(call,'RX3PX','','',t,t,7105000,'59','59','SSB')
with tempfile.TemporaryDirectory() as td:
    p=Path(td);journal=p/'log.adi';old=qso('RA3GIB');journal.write_text(m.HEADER+old);a=Agent();e=m.SyncEngine(p/'sync',keychain=Vault(),sender=a);e.store=m.Store(p/'sync.sqlite3');e.update(journal,True)
    e.cycle();assert not a.calls
    source=p/'remote.adi';source.write_text(m.HEADER+m.payload(dict(m.parse_adif(old)[0],APP_HAMLOG_QSO_CFM='N')).replace(' <EOR>', ' <APP_HAMLOG_QSO_CFM:1>N <EOR>'))
    e.import_hamlog(str(journal),'RX3PX',str(source),True);assert e.store.snapshot()['summary']['hamlog']['confirmed']==0
    assert e.store.snapshot()['summary']['hamlog']['remote_present']==1
    source.write_text(m.HEADER+m.payload(m.parse_adif(old)[0]));e.import_hamlog(str(journal),'RX3PX',str(source),True);assert e.store.snapshot()['summary']['hamlog']['confirmed']==1
    # An earlier manually synced record must not cause other prior QSOs to auto-upload.
    with journal.open('a') as f:f.write(qso('UA3GIB',2))
    cfg=dict(call='RX3PX',path=str(journal),enabled=True,pull=False,user='')
    e.save('hamlog',cfg,{'secret':'FAKE'});e.cycle();assert a.calls==['KEYSTATUS'];assert e.store.snapshot()['summary']['hamlog']['counts']=={}
    assert e.snapshot['connection']['hamlog']['state']=='ok'
    with journal.open('a') as f:f.write(qso('K1ABC',3))
    e.scan_cache.clear();e.cycle();assert a.calls[-2:]==['KEYSTATUS','ADIFADD'];assert e.store.snapshot()['summary']['hamlog']['counts']=={'sent':1}
    e.scan_cache.clear();e.last_send.clear();e.cycle();assert a.calls.count('ADIFADD')==1
    e.lookup_hamlog(str(journal),'RX3PX','','RA3GIB');assert '1 QSO' in e.message and 'сервер не проверялся' in e.message
    a.call='N0CALL';r=m.parse_adif(old)[0]
    try:m.upload('hamlog',cfg,{'secret':'FAKE'},r,a);raise AssertionError('wrong station accepted')
    except m.SyncError as err:assert err.status=='blocked'
    assert a.calls.count('ADIFADD')==1
    a.call='RX3PX';a.reply={'STATUS':'FAIL'}
    try:m.upload('hamlog',cfg,{'secret':'FAKE'},r,a);raise AssertionError('unconfirmed response accepted')
    except m.SyncError as err:assert err.status=='review'
    assert m.match_remote([r],[dict(r,CALL='UA3GIB')],'RX3PX')[0]==[]
    e.store.db.close()
print('PASS: Agent read-only auth, wrong station blocked, new only, manual CFM, no duplicate, uncertain reply, exact CALL')
# Use actual methods without the Qt-dependent constructor.
t=ast.parse((Path(__file__).resolve().parents[1]/'windows/station_feeds.py').read_text());klass=next(n for n in t.body if isinstance(n,ast.ClassDef) and n.name=='StationFeeds');names={'ROOT','SOURCES','KEYS','CALL','BANDS'}
body=[n for n in t.body if isinstance(n,ast.Assign) and any(isinstance(v,ast.Name) and v.id in names for v in n.targets) or isinstance(n,ast.FunctionDef) and n.name=='band_at'];body+= [n for n in klass.body if isinstance(n,ast.FunctionDef) and n.name in ('browse_frequency','set_frequencies','request_spec')];ns=dict(re=re,urlencode=urlencode,tr=lambda x:x);exec(compile(ast.Module(body=body,type_ignores=[]),'station_feeds.py','exec'),ns)
prefs={'ft_call':'RX3PX','net_psk':1,'offline_browse_hz':14200000};o=NS(prefs=NS(value=lambda k,d=None:prefs.get(k,d)));o.browse_frequency=lambda:ns['browse_frequency'](o)
setf=lambda a,c:ns['set_frequencies'](o,a,c);req=lambda name:ns['request_spec'](o,name)
setf(0,0);assert o.active==14200000 and not o.radio_live;assert 'band=20m' in req('DX Summit')[1] and req('RBN')[1] and req('PSKReporter')[1] and not req('WOLF')[1]
prefs['offline_browse_hz']=6000000;setf(0,0);assert 'band=49m' in req('Short-Wave')[1] and not req('RBN')[1]
setf(7105000,7105000);assert o.radio_live and 'freq=7105000' in req('WOLF')[1] and 'band=40m' in req('RBN')[1]
setf(0,0);assert o.active==6000000 and not req('WOLF')[1]
print('PASS: offline amateur + broadcast browse; live radio override; no fictitious WOLF frequency')
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1];mac=root/'windows'
mock=(root/'simulator/check_r26_4_panel.py').read_text().split("mock='''",1)[1].split("'''",1)[0].replace("'statusInfo'","'statusInfo','logSyncInfo'")
html=(mac/'panel.html').read_text().replace('<script src="qrc:///qtwebchannel/qwebchannel.js"></script>','<script>'+mock+'</script>')
html=html.replace('<link rel="stylesheet" href="professional.css">','<style>'+(mac/'professional.css').read_text()+'</style>');html=re.sub(r'<script src="([^"]+)"></script>',lambda x:'<script>'+(mac/x[1]).read_text().replace('</script','<\\/script')+'</script>',html)
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox','--disable-dev-shm-usage']);p=browser.new_page(viewport={'width':1500,'height':1000});errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.set_content(html);p.wait_for_function("calls.some(x=>x[0]==='sync')")
    assert p.locator('#offlineBrowse').is_visible();assert p.locator('#ptt').is_disabled()
    p.locator('#offlineBand').select_option('6000000');assert p.evaluate("calls.some(x=>x[0]==='offlineBrowse'&&x[1]==='6000000')")
    assert not p.evaluate("calls.some(x=>['command','cat','write'].includes(x[0]))")
    p.evaluate("signals.logSyncInfo(JSON.stringify({label:'LOG SYNC · ✓ 1',state:'ok',detail:'KEYSTATUS OK'}))");assert '✓ 1' in p.locator('#onlineLogStatus').inner_text()
    p.evaluate('radio(0,1000,0,0)');assert not p.locator('#offlineBrowse').is_visible()
    p.evaluate('signals.offline()');assert p.locator('#offlineBrowse').is_visible() and p.locator('#ptt').is_disabled()
    assert not errors,errors;browser.close()
print('PASS: actual Web UI offline selector, no CAT, status, I2C attach/detach, PTT disabled offline')
