"""Independent read-only Mac spot workers. No Qt/radio objects in worker threads."""
import collections, datetime, json, math, re, socket, ssl, threading, time, urllib.request, urllib.parse, uuid
from dxcluster import parse_spot, Telnet

# name, setting, default enabled, endpoint
SOURCES = (
    ('DXSpider','direct_spider',1,('dxc.hamserve.uk',7300)),
    ('HamQTH','direct_hamqth',1,('hamqth.com',7300)),
    ('RBN CW','direct_rbn',1,('telnet.reversebeacon.net',7000)),
    ('RBN FT8','direct_rbn_ft8',0,('telnet.reversebeacon.net',7001)),
    ('DX Summit direct','direct_summit',1,('www.dxsummit.fi',443)),
    ('PSK Reporter live','direct_psk',0,('mqtt.pskreporter.info',1884)),
)
CALL=re.compile(r'[A-Z0-9][A-Z0-9/-]{1,23}\Z')
MODE=re.compile(r'\b(SSB|USB|LSB|PHONE|CW|RTTY|FT8|FT4|FT2|JT65|JT9|PSK\d*|MSK144|DIGI|DATA|JS8|WSPR|AM|FM)\b',re.I)

def mode_of(text):
    m=MODE.search(text); s=m[0].upper() if m else '-'
    return 'SSB' if s in ('USB','LSB','PHONE') else s

def clean(call,hz,stamp,source,**extra):
    try:
        call=str(call).upper().strip(); hz=round(float(hz)); stamp=int(stamp)
    except (ValueError,TypeError,OverflowError):return None
    if not CALL.fullmatch(call) or not 100000<=hz<=100_000_000_000 or not 0<stamp<=time.time()+300:return None
    return dict(call=call,hz=hz,utc=stamp,source=source,**extra)

def summit_rows(raw):
    data=json.loads(raw)
    if not isinstance(data,list):raise ValueError('DX Summit: expected JSON array')
    result=[]
    for r in data[:500]:
        if not isinstance(r,dict):continue
        try:
            d=datetime.datetime.fromisoformat(str(r['time']).replace('Z','+00:00'))
            if d.tzinfo is None:d=d.replace(tzinfo=datetime.timezone.utc)
            comment=str(r.get('info') or '')[:160]
            s=clean(r['dx_call'],float(r['frequency'])*1000,d.timestamp(),'DX Summit',receiver=str(r.get('de_call',''))[:24],comment=comment,mode=mode_of(comment),route='direct HTTPS')
            if s:result.append(s)
        except (ValueError,TypeError,KeyError,OverflowError):continue
    if data and not result:raise ValueError('DX Summit: unknown/invalid spot format')
    return result

def grid_xy(grid):
    g=str(grid).upper()
    if not re.fullmatch(r'[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2}(?:[A-X]{2})?)?)?',g):return None
    g=g[:6] # use locator centre at up to six-character accuracy
    lon=(ord(g[0])-65)*20-180+int(g[2])*2;lat=(ord(g[1])-65)*10-90+int(g[3])
    if len(g)==6:return lat+(ord(g[5])-65+.5)/24,lon+(ord(g[4])-65+.5)/12
    return lat+.5,lon+1

def distance(a,b):
    a,b=grid_xy(a),grid_xy(b)
    if a is None or b is None:return None
    p,q=math.radians(a[0]),math.radians(b[0]);dl=math.radians(b[1]-a[1]);v=math.sin((q-p)/2)**2+math.cos(p)*math.cos(q)*math.sin(dl/2)**2
    return round(12742*math.asin(math.sqrt(min(1,max(0,v)))))

def psk_row(raw,call):
    if len(raw)>8192:return None
    try:
        r=json.loads(raw);tx=str(r['sc']).upper();rx=str(r['rc']).upper()
        if call not in (tx,rx) or not CALL.fullmatch(rx):return None
        snr=int(r['rp']);g=str(r.get('sl',''))[:8];rg=str(r.get('rl',''))[:8]
        if not -128<=snr<=127:return None
        return clean(tx,r['f'],r.get('t_tx') or r['t'],'PSKReporter',receiver=rx,mode=str(r['md']).upper()[:12],snr=snr,grid=g,receiver_grid=rg,distance=distance(g,rg),sender_dxcc=str(r.get('sa',''))[:8],receiver_dxcc=str(r.get('ra',''))[:8],detail=f'{tx} → {rx} · {snr:+d} dB',route='MQTT TLS')
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError):return None

def tls_context():
    import certifi
    return ssl.create_default_context(cafile=certifi.where())

class Worker:
    """One long-lived worker per enabled endpoint; bounded per-source cache and status."""
    def __init__(self,name,endpoint):
        self.name,self.endpoint=name,endpoint;self.lock=threading.Lock();self.wake=threading.Event();self.closed=False;self.config=None;self.epoch=0
        self.rows=collections.OrderedDict();self.status='Выключен';self.state='off';self.last_ok=0;self.received=0;self.thread=None
    def configure(self,call):
        with self.lock:
            if self.config==call:return
            self.config=call;self.epoch+=1;self.rows.clear();self.last_ok=0;self.received=0;self.state='wait' if call else 'off';self.status='Подключение' if call else 'Выключен'
        self.wake.set()
        if call and self.thread is None:
            self.thread=threading.Thread(target=self.run,daemon=True,name='WolfLink-'+self.name);self.thread.start()
    def valid(self,epoch):return not self.closed and epoch==self.epoch
    def set_status(self,epoch,state,status):
        with self.lock:
            if self.valid(epoch):self.state=state;self.status=str(status)[:180];self.last_ok=time.time() if state=='ok' else self.last_ok
    def add(self,epoch,s):
        if not s:return
        with self.lock:
            if not self.valid(epoch):return
            key=(s['call'],s['hz']//10,s.get('receiver','') if self.name=='PSK Reporter live' else '')
            old=self.rows.get(key)
            if old and old['utc']>=s['utc']:return
            self.rows.pop(key,None);self.rows[key]=s;self.received+=1
            while len(self.rows)>500:self.rows.popitem(last=False)
            self.last_ok=time.time();self.state='ok';self.status='Споты поступают'
    def snapshot(self):
        with self.lock:return list(self.rows.values()),dict(name=self.name,state=self.state,status=self.status,count=self.received,last=int(self.last_ok))
    def close(self):self.closed=True;self.wake.set()
    def wait(self,epoch,seconds):
        if self.valid(epoch):self.wake.wait(seconds)
        self.wake.clear()
    def run(self):
        delay=15;prev=-1
        while not self.closed:
            with self.lock:call,epoch=self.config,self.epoch
            if not call:self.wake.wait(1);self.wake.clear();continue
            if epoch!=prev:delay=15;prev=epoch
            self.wake.clear()
            try:
                self.set_status(epoch,'wait','Подключение')
                if self.name=='DX Summit direct':self.summit(epoch)
                elif self.name=='PSK Reporter live':self.mqtt(epoch,call)
                else:self.telnet(epoch,call)
                delay=15
            except Exception as e:
                if self.valid(epoch):
                    # No credentials or response body in diagnostics.
                    retry=delay
                    if self.name=='DX Summit direct':
                        retry=max(60,retry)
                        try:retry=max(retry,min(900,int(e.headers.get('Retry-After','0'))))
                        except (AttributeError,ValueError,TypeError):pass
                    self.set_status(epoch,'error',f'{type(e).__name__}: {str(e)[:110]} · повтор {retry} с');self.wait(epoch,retry);delay=min(240,retry*2)
    def summit(self,epoch):
        while self.valid(epoch):
            now=int(time.time());params=urllib.parse.urlencode(dict(limit=200,from_time=now-3600,to_time=now,include='HF,VHF,UHF'))
            req=urllib.request.Request('https://www.dxsummit.fi/api/v1/spots?'+params,headers={'User-Agent':'WolfLink/1.26.3','Accept':'application/json'})
            started=time.monotonic();raw=bytearray()
            with urllib.request.urlopen(req,timeout=12,context=tls_context()) as response:
                while self.valid(epoch):
                    if time.monotonic()-started>30:raise TimeoutError('HTTP total deadline')
                    block=response.read1(16384)
                    if not block:break
                    raw.extend(block)
                    if len(raw)>384*1024:raise ValueError('HTTP response too large')
            if not self.valid(epoch):return
            rows=summit_rows(raw)
            for s in rows:self.add(epoch,s)
            self.set_status(epoch,'ok',f'HTTP 200 · {len(rows)} спотов · {time.monotonic()-started:.2f} с');self.wait(epoch,60)
    def telnet(self,epoch,call):
        with socket.create_connection(self.endpoint,timeout=8) as sock:
            sock.settimeout(1);sock.setsockopt(socket.SOL_SOCKET,socket.SO_KEEPALIVE,1)
            codec=Telnet();buf='';login=False;auth=False;started=last=time.monotonic();asked=False
            def prompt(text):
                nonlocal login,auth,asked
                low=text.lower().strip()
                if re.search(r'password\s*[:>]\s*$',low):raise RuntimeError('Сервер требует пароль')
                if not login and re.search(r'(?:call(?:sign)?|login|user(?:name)?)\s*[:>]\s*$',low):
                    sock.sendall((call+'\r\n').encode('ascii'));login=True
                elif login and ('welcome' in low or re.search(r'\bde\s+.+>\s*$',low)):
                    auth=True
                    if not asked and self.name in ('DXSpider','HamQTH'):sock.sendall(b'sh/dx 20\r\n');asked=True
                    self.set_status(epoch,'ok','Вход выполнен; ожидание спотов')
            while self.valid(epoch):
                now=time.monotonic()
                if not auth and now-started>30:raise TimeoutError('Нет подтверждения входа')
                if now-last>600:raise TimeoutError('Нет данных 10 минут')
                try:data=sock.recv(8192)
                except socket.timeout:continue
                if not data:raise ConnectionError('Сервер закрыл соединение')
                last=now;text,answer=codec.feed(data)
                if answer:sock.sendall(answer)
                buf+=text.replace('\r','');lines=buf.split('\n');buf=lines.pop()
                for line in lines:
                    s=parse_spot(line)
                    if s:
                        auth=True;source='RBN' if self.name.startswith('RBN') else self.name
                        s.update(source=source,route=self.name+' Telnet')
                        if self.name=='RBN FT8' and s['mode']=='-':s['mode']='FT8'
                        m=re.search(r'([+-]?\d+)\s*dB\b',s['comment'],re.I)
                        if m:s['snr']=int(m[1])
                        self.add(epoch,s)
                    else:prompt(line)
                if len(buf)>2048:buf=''
                prompt(buf)
    def mqtt(self,epoch,call):
        import paho.mqtt.client as mqtt
        c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='WolfLink-'+call.replace('/','-')+'-'+uuid.uuid4().hex[:8]);c.tls_set_context(tls_context())
        failure=[];connected=False;topic=call.replace('/','.')
        def on_connect(client,userdata,flags,reason,properties):
            nonlocal connected
            if reason.is_failure:failure.append(str(reason));return
            connected=True
            client.subscribe([(f'pskr/filter/v2/+/+/{topic}/#',0),(f'pskr/filter/v2/+/+/+/{topic}/#',0)])
            self.set_status(epoch,'wait','MQTT подключён; подписка')
        def on_subscribe(client,userdata,mid,reasons,properties):
            if any(r.is_failure for r in reasons):failure.append('MQTT: подписка отклонена')
            else:self.set_status(epoch,'ok','MQTT · отчёты о своём CALL')
        def on_message(client,userdata,msg):self.add(epoch,psk_row(msg.payload,call))
        c.on_connect=on_connect;c.on_subscribe=on_subscribe;c.on_message=on_message
        try:
            c.connect_timeout=8;c.connect(self.endpoint[0],self.endpoint[1],keepalive=60);started=time.monotonic()
            while self.valid(epoch):
                rc=c.loop(timeout=1)
                if failure:raise ConnectionError(failure[0])
                if rc!=mqtt.MQTT_ERR_SUCCESS:raise ConnectionError(f'MQTT rc={rc}')
                if not connected and time.monotonic()-started>15:raise TimeoutError('MQTT CONNACK')
        finally:c.disconnect()

class DirectFeeds:
    def __init__(self):self.workers={n:Worker(n,endpoint) for n,_,_,endpoint in SOURCES}
    def configure(self,prefs):
        call=str(prefs.value('dx_call','') or prefs.value('ft_call','')).strip().upper()
        for name,key,default,_ in SOURCES:
            enabled=bool(int(prefs.value(key,default)))
            # HTTPS requires no callsign; all TCP/MQTT subscriptions do.
            own=str(prefs.value('ft_call','')).strip().upper() if name=='PSK Reporter live' else call
            self.workers[name].configure(('HTTPS' if name=='DX Summit direct' else own) if enabled and (name=='DX Summit direct' or CALL.fullmatch(own)) else None)
    def snapshot(self,prefs):
        rows=[];statuses=[]
        for name,key,default,_ in SOURCES:
            if not int(prefs.value(key,default)):continue
            s,info=self.workers[name].snapshot();rows.extend(s)
            if info['state']=='off':info.update(state='wait',status='Укажите свой позывной FT8 / DX')
            statuses.append(info)
        return rows,statuses
    def close(self):
        for w in self.workers.values():w.close()

def mode_matches(mode,radio,protocol=''):
    mode=str(mode or '-').upper()
    if mode=='-':return False
    if radio in (0,1,14):return mode=='SSB'
    if radio==2:return mode=='CW'
    if radio in (3,4):return mode=='FM'
    if radio in (5,6,7,8):return mode=='AM'
    if radio==13:return mode=='RTTY'
    if radio in (9,10):return mode==protocol.upper() if protocol and protocol.upper() not in ('AUTO','DIGI') else mode not in ('SSB','CW','FM','AM')
    return False

def merge_rows(rows,minutes,now=None):
    """Dedup same call within 100 Hz, without merging incompatible known modes.
    Keep the exact frequency of the newest observation; do not average frequencies.
    """
    now=time.time() if now is None else now
    valid=[]
    for r in rows:
        stamp=r.get('utc')
        if stamp is not None and not -300<=now-stamp<=60*minutes:continue
        valid.append(r)
    groups={};out=[]
    for r in sorted(valid,key=lambda s:(str(s['call']).upper(),s['hz'])):
        key=str(r['call']).upper();current=groups.get(key);mode=r.get('mode','-')
        if current is None or r['hz']-current['_low']>100 or (mode!='-' and current.get('mode','-') not in ('-',mode)):
            current=dict(r,_low=r['hz'],sources=[r['source']],routes=[r.get('route',r['source'])]);groups[key]=current;out.append(current)
            if r['source']=='WOLF' and r.get('detail'):current['wolf_model']=r['detail']
            continue
        for k,v in [('sources',r['source']),('routes',r.get('route',r['source']))]:
            if v not in current[k]:current[k].append(v)
        # Prefer observed UTC over untimed legacy rows; WOLF model annotation retained separately.
        oldmode=current.get('mode','-')
        if r.get('utc',0)>current.get('utc',0):
            current.update({k:v for k,v in r.items() if k not in ('sources','routes')})
        if current.get('mode','-')=='-':current['mode']=mode if mode!='-' else oldmode
        if r['source']=='WOLF' and r.get('detail'):current['wolf_model']=r['detail']
    for r in out:r.pop('_low',None)
    return out
