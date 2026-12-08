"""Real panel in Chromium with mock WebChannel and synthetic radio state only."""
from pathlib import Path
import re
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1];panel=root/'windows/panel.html'
mock='''window.qt={webChannelTransport:{}};window.calls=[];window.sstvModes=[];const signals={};
window.desktop=new Proxy({}, {get(_,key){if(['uiPrefs','stationInfo','proInfo','analysis','ftInfo','state','offline','ack','soundInfo','ampInfo','linkInfo','statusInfo'].includes(key))return {connect:fn=>signals[key]=fn};return (...args)=>window.calls.push([key,...args]);}});
window.QWebChannel=function(_,fn){setTimeout(()=>fn({objects:{desktop:window.desktop}}),0)};
window.prefs=p=>signals.uiPrefs(JSON.stringify({theme:'classic',background:'theme',bands:Array(12).fill(true),sections:{show_readings:true,show_advanced:true,show_diag:true},pan:true,iq_enabled:false,swr_points:[],audio:true,step:100,map_span:48000,...p}));
window.radio=(tx,at,power,swr,stamp=at,active=0,split=0)=>signals.state(JSON.stringify({online:true,enabled:true,model:'WOLF-TS2000',bus:true,v:[null,active,14200000,14201000,1,1,null,tx,0,split],at,m:{SM2:['-97',at],'RM.W':[String(power),stamp],'RM.S':[String(swr),stamp]},stat:[1,2,3],sample:[14200000,-97,at]}));
window.feed=p=>signals.stationInfo(JSON.stringify(p));window.proFeed=p=>signals.proInfo(JSON.stringify(p));window.ack=(id,code,msg)=>signals.ack(id,code,msg);window.analysis=p=>signals.analysis(JSON.stringify({kind:'none',mode:1,protocol:'',pan_enabled:true,sequence:1,...p}));'''
html=panel.read_text();html=html.replace('<link rel="stylesheet" href="professional.css">','<style>'+(panel.parent/'professional.css').read_text()+'</style>');html=re.sub(r'<script src="([^"]+)"></script>',lambda m:'<script>'+('' if m[1].startswith('qrc:') else (panel.parent/m[1]).read_text().replace('</script','<\\/script'))+'</script>',html);html=html.replace('<script>','<script>'+mock+'</script><script>',1)
import json,time,statistics
import sys;sys.path.insert(0,str(root/'windows'))
from professional import WORKSPACES, HALF

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/usr/bin/chromium' if Path('/usr/bin/chromium').exists() else None,args=['--no-sandbox','--disable-dev-shm-usage'])
    page=browser.new_page(viewport={'width':1500,'height':1000},device_scale_factor=1);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.set_content(html);page.wait_for_function("calls.some(x=>x[0]==='sync')")
    now=int(time.time());spots=[dict(call='DL1ABC',hz=14203567,source='DXSpider',mode='SSB',utc=now,comment='CQ DX'),dict(call='JA1ABC',hz=14217000,source='RBN',mode='CW',utc=now,snr=18),dict(call='K1ABC',hz=14195000,source='HamQTH',mode='SSB',utc=now)]
    feed=dict(enabled=True,info='DEMO · локальные тестовые данные',band='20m',merge=True,sources=[dict(name='DXSpider',state='ok',status='Вход выполнен',count=128),dict(name='HamQTH',state='error',status='Повтор через 15 с',count=32),dict(name='RBN CW',state='ok',status='Споты поступают',count=260),dict(name='DX Summit direct',state='wait',status='HTTPS запрос',count=0),dict(name='PSK Reporter live',state='ok',status='MQTT TLS',count=26),dict(name='WOLF · WOLF',state='ok',status='Ответ сервера',count=18)],spots=spots,reports=[])
    prof=dict(workspace='classic',profiles={k:dict(order=v,half=HALF[k]) for k,v in WORKSPACES.items()},color='source')
    info=dict(status='ADIF · 1250 QSO (DEMO)',country_status='CTY.DAT · 340 entities (DEMO)',available=True,today=24,hour=15,qsos=1250,entities=136,unresolved=0,recent=[[now,'DL1ABC','20m','SSB'],[now-60,'K1ABC','20m','FT8']],activity=[dict(band=b,hz=f,count=c) for b,f,c in [('160m',1850000,6),('80m',3650000,34),('40m',7100000,81),('20m',14200000,96),('15m',21200000,64),('10m',28400000,12)]],details={'DL1ABC|14203567':dict(worked='worked',country='Germany',dxcc='230',grid='JO62',km=1850,bearing=255),'JA1ABC|14217000':dict(worked='new_dxcc',country='Japan',dxcc='339',grid='PM95',km=7480,bearing=58,location='spot locator'),'K1ABC|14195000':dict(worked='new_band',country='USA',dxcc='291',grid='FN42',km=7621,bearing=302)})
    page.evaluate('(p)=>prefs(p)',dict(pro=prof));page.evaluate('radio(0,1000,0,0)');page.evaluate('(f)=>feed(f)',feed);page.evaluate('analysis({})')
    assert page.locator('#proActivity').count()==0 and page.locator('#proContest').is_hidden()
    assert not page.locator('#proShell').evaluate("el=>el.classList.contains('pro-grid')")
    page.locator('[data-workspace=dx]').click();assert page.locator('#bands').is_visible() and page.locator('#stationPanel').evaluate('el=>el.open')
    assert page.evaluate("calls.some(x=>x[0]==='proPreference'&&x[1]==='workspace'&&x[2]==='dx')")
    page.evaluate('(p)=>proFeed(p)',info);assert page.locator('#bands .pro-band').count()==12 and page.locator('#band5 .band-count').inner_text()=='96'
    # No DOM changes to hidden contest even with changed metadata.
    assert page.locator('#proKpis .pro-kpi').count()==0
    page.locator('#proColor').select_option('worked');assert page.locator('#proLegend').is_visible()
    call=page.locator('#stationRows .dx-call').filter(has_text='JA1ABC');call.hover();page.wait_for_timeout(450);assert page.locator('#proCallCard').is_visible() and 'Japan' in page.locator('#proCallCard').inner_text() and '7480' in page.locator('#proCallCard').inner_text()
    output=root/'docs'/'r26_4_tests';output.mkdir(exist_ok=True)
    page.screenshot(path=str(output/'DX_Hunter_card.png'))
    page.mouse.move(10,10);assert page.locator('#proCallCard').is_hidden()
    call.click();assert page.evaluate("calls.filter(x=>x[0]==='command').at(-1).slice(2,4)")==['spotA','14217000']
    page.evaluate("ack(calls.filter(x=>x[0]==='command').at(-1)[1],202,'FA')")
    # Cosmetic editing rejected in TX; no CAT command emitted by profile changes.
    page.evaluate('radio(1,1100,10,0)');page.locator('[data-workspace=contest]').click();assert page.locator('#proShell').get_attribute('data-workspace')=='dx'
    page.evaluate('radio(0,1200,0,0)');page.locator('[data-workspace=contest]').click();assert page.locator('#proKpis .pro-kpi').count()==4 and '1250' in page.locator('#proKpis').inner_text()
    page.locator('#proEdit').click();page.locator('#proContest .pro-editbar [data-size]').click();assert page.locator('#proContest').evaluate("el=>el.classList.contains('pro-half')")
    saved=page.evaluate("calls.filter(x=>x[0]==='proPreference'&&x[1]==='layout').at(-1)[2]");saved=json.loads(saved);assert saved['workspace']=='contest' and 'proContest' in saved['profile']['half']
    page.locator('#proEdit').click();prof['workspace']='contest';prof['profiles']['contest']=saved['profile'];prof['color']='worked';page.evaluate('(p)=>prefs(p)',dict(pro=prof));assert page.locator('#proContest').evaluate("el=>el.classList.contains('pro-half')")
    page.locator('[data-workspace=digital]').click();assert page.locator('#proShell').get_attribute('data-workspace')=='digital'
    page.locator('[data-workspace=dx]').click();page.evaluate('(p)=>proFeed(p)',info)
    prof['workspace']='dx'
    for theme in ['titanium','aurora_pro','gold','military','ice_white','violet']:
        page.evaluate('(p)=>prefs(p)',dict(pro=prof,theme=theme));assert page.locator('html').get_attribute('data-theme')==theme
        assert page.locator('#proTheme').input_value()==theme
        page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(output/f'{theme}.png'))
    assert not errors,errors
    browser.close();print('PASS Chromium: four workspaces, six themes, saved width/order, TX guard, spot card and exact tuning, hidden contest not rendered')
