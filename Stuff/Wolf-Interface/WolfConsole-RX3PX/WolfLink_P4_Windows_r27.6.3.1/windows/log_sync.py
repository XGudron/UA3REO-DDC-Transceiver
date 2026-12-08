"""Online LOG worker. Local ADIF remains authoritative; never delete/replace remotely.
All HTTP, SQLite, Keychain and TQSL work runs off the GUI thread.
"""
import datetime as dt
import hashlib, html, io, json, os, queue, re, shutil, sqlite3, ssl, subprocess, tempfile, threading, time, uuid
from pathlib import Path
from urllib import request, parse, error
from html.parser import HTMLParser
from email.utils import parsedate_to_datetime
from logbook import DEFAULT_PATH, _records, _import_key, field

SERVICES={
 'qrz':('QRZ.com','https://www.qrz.com/logbook','API Key журнала'),
 'lotw':('LoTW','https://lotw.arrl.org','Пароль LoTW (для загрузки подтверждений)'),
 'eqsl':('eQSL.cc','https://www.eqsl.cc','Пароль eQSL'),
 'club':('Club Log','https://clublog.org','Application Password'),
 'hrd':('HRDLOG.net','https://www.hrdlog.net','Upload Code'),
 'hamqth':('HamQTH','https://www.hamqth.com','Пароль HamQTH'),
 'wave':('Wavelog','https://www.wavelog.org','API Key'),
 'hamlog':('HAMLOG.online','https://hamlog.online','Ранее выданный API Key Agent'),
}
# Legacy Agent API: experimental, requires an existing authorized key.
# No third-party OAuth client ID or browser session credentials are used.
AUTO=set(SERVICES)
PULL={'qrz','lotw','eqsl','wave'}
HEADER='WolfLink Online LOG\n<ADIF_VER:5>3.1.5 <PROGRAMID:8>WolfLink <EOH>\n'
FIELDS=set('CALL STATION_CALLSIGN OPERATOR QSO_DATE TIME_ON QSO_DATE_OFF TIME_OFF FREQ BAND MODE SUBMODE RST_SENT RST_RCVD GRIDSQUARE MY_GRIDSQUARE NAME QTH DXCC CQZ ITUZ IOTA STATE CNTY COUNTRY CONT TX_PWR SAT_NAME SAT_MODE PROP_MODE BAND_RX FREQ_RX QSO_COMPLETE'.split())
MAX_BODY=32*1024*1024

def sync_indicator(snap,path):
    path=str(Path(path or DEFAULT_PATH).expanduser().absolute())
    configs=snap.get('configs',{});summary=snap.get('summary',{});events=snap.get('connection',{})
    active=[s for s,c in configs.items() if c.get('enabled') and c.get('path')==path]
    waiting=sent=problems=checked=0;lines=[]
    for s in active:
        r=summary.get(s,{});counts=r.get('counts',{});e=events.get(s,{})
        waiting+=sum(counts.get(k,0) for k in ('queued','retry','sending'))
        sent+=sum(counts.get(k,0) for k in ('sent','confirmed'))
        problems+=int(bool(r.get('blocked') or e.get('state')=='error' or counts.get('review') or counts.get('blocked')))
        checked+=int(e.get('state')=='ok')
        lines.append(SERVICES[s][0]+': '+(e.get('text') or 'не проверен в этом сеансе'))
    if 'hamlog' not in active:
        h=summary.get('hamlog',{});lines.append('HAMLOG: ручной ADIF, автоотправка не включена · QSL '+str(h.get('confirmed',0)))
    clock=snap.get('clock',{})
    if clock.get('text'):lines.append(clock['text'])
    if active and clock.get('blocked'):problems+=1
    label='LOG SYNC · '+(f'! {problems} / … {waiting} / ✓ {sent}' if problems else f'… {waiting} / ✓ {sent}' if active else 'OFF')
    return dict(label=label,detail='\n'.join(lines),state='error' if problems else 'ok' if active and checked==len(active) else 'wait')

def identity(row):
    k=_import_key(row)
    return json.dumps(k,separators=(',',':')) if k else None

def station(row):return (row.get('STATION_CALLSIGN') or row.get('OPERATOR') or '').strip().upper()
def timestamp(row):
    try:
        day=row.get('QSO_DATE_OFF') or row['QSO_DATE']; clock=row.get('TIME_OFF') or row['TIME_ON']
        return dt.datetime.strptime(day+clock.ljust(6,'0'),'%Y%m%d%H%M%S').replace(tzinfo=dt.timezone.utc).timestamp()
    except (ValueError,KeyError):return 0

def utc_stamp(day,clock):
    if not re.fullmatch(r'\d{8}',day or '') or not re.fullmatch(r'\d{4}(?:\d{2})?',clock or ''):
        raise ValueError('формат даты/времени UTC')
    return dt.datetime.strptime(day+clock.ljust(6,'0'),'%Y%m%d%H%M%S').replace(tzinfo=dt.timezone.utc).timestamp()

def qso_time_problem(row,now=None):
    """Check ADIF UTC without applying a local timezone or altering records."""
    now=time.time() if now is None else now
    try:
        start=utc_stamp(row.get('QSO_DATE'),row.get('TIME_ON'))
        end=start
        if row.get('TIME_OFF'):
            end=utc_stamp(row.get('QSO_DATE_OFF') or row.get('QSO_DATE'),row['TIME_OFF'])
        elif row.get('QSO_DATE_OFF'):
            utc_stamp(row['QSO_DATE_OFF'],'000000')
        if end<start:return 'TIME_OFF раньше TIME_ON; проверьте дату окончания UTC'
        if max(start,end)>now+60:return 'QSO в будущем (>60 с); проверьте часы Windows и дату UTC'
    except (ValueError,TypeError,OverflowError,OSError):return 'Некорректные QSO_DATE / TIME_ON / TIME_OFF UTC'
    return ''

def clock_sample(date_header,age,wall0,wall1,mono0,mono1):
    """HTTP Date is coarse (seconds); report uncertainty, not NTP accuracy."""
    rtt=mono1-mono0
    if not 0<=rtt<=5 or abs((wall1-wall0)-rtt)>.5 or int(age or 0)!=0:
        raise ValueError('cached response or unstable clock/RTT')
    stamp=parsedate_to_datetime(date_header)
    if stamp.tzinfo is None:raise ValueError('missing UTC offset')
    offset=stamp.timestamp()+.5-(wall0+wall1)/2
    uncertainty=1+rtt/2
    return dict(offset=round(offset,2),uncertainty=round(uncertainty,2),rtt=round(rtt,2),state='bad' if abs(offset)-uncertainty>60 else 'warn' if abs(offset)>2+uncertainty else 'ok')

def probe_clock():
    # No account data or QSO sent. TLS verification stays enabled. Date is
    # an approximate independent clock check, not a way to set the Mac clock.
    try:
        import certifi
        context=ssl.create_default_context(cafile=certifi.where())
    except ImportError:context=ssl.create_default_context()
    opener=request.build_opener(NoRedirect(),request.HTTPSHandler(context=context))
    samples=[]
    for url,source in (('https://www.apple.com/library/test/success.html','Apple HTTPS Date'),('https://www.cloudflare.com/cdn-cgi/trace','Cloudflare HTTPS Date')):
        req=request.Request(url+'?wolflink='+uuid.uuid4().hex,headers={'Cache-Control':'no-cache, no-store','Pragma':'no-cache','User-Agent':'WolfLink UTC check'},method='HEAD')
        try:
            w0=time.time();m0=time.monotonic()
            with opener.open(req,timeout=4) as resp:
                w1=time.time();m1=time.monotonic()
                if resp.status!=200:raise ValueError('HTTP status')
                sample=clock_sample(resp.headers['Date'],resp.headers.get('Age','0'),w0,w1,m0,m1)
            sample['source']=source
            samples.append(sample)
            if len(samples)==1 and sample['state']!='bad':return sample
        except Exception:continue
    if not samples:raise OSError('no fresh HTTPS Date')
    # A large offset pauses uploads only if independent servers agree.
    if len(samples)==2 and all(x['state']=='bad' for x in samples) and abs(samples[0]['offset']-samples[1]['offset'])<=samples[0]['uncertainty']+samples[1]['uncertainty']+2:
        return dict(samples[0],source='Apple + Cloudflare HTTPS Date')
    if len(samples)==1 and samples[0]['state']!='bad':return samples[0]
    raise ValueError('large clock offset not independently confirmed')


def rows_from(path):
    try:
        with Path(path).open(encoding='utf-8',errors='surrogateescape',newline='') as f:
            yield from _records(f,'',identity=False)
    except FileNotFoundError:return

def payload(row):
    return ' '.join(field(k,v) for k,v in row.items() if k in FIELDS and v and str(v).isascii() and str(v).isprintable())+' <EOR>\n'

def valid(row,call):
    return bool(identity(row) and station(row)==call and re.fullmatch(r'[A-Z0-9/]{3,15}',row.get('CALL','').upper()) and row.get('QSO_COMPLETE','Y').upper() not in ('N','NIL','?') and row.get('BAND','').upper() not in ('???',''))

class SyncError(Exception):
    def __init__(self,status,message):super().__init__(message);self.status=status

class Keychain:
    """Native macOS Security.framework. No credentials in argv, settings or logs."""
    def __init__(self):
        import ctypes as c, sys
        if sys.platform!='darwin':raise SyncError('blocked','Keychain доступен только на macOS')
        self.c=c;self.sec=c.CDLL('/System/Library/Frameworks/Security.framework/Security');self.cf=c.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        p=c.c_void_p;u=c.c_uint32;s=c.c_char_p
        self.sec.SecKeychainFindGenericPassword.argtypes=[p,u,s,u,s,c.POINTER(u),c.POINTER(p),c.POINTER(p)];self.sec.SecKeychainFindGenericPassword.restype=c.c_int32
        self.sec.SecKeychainAddGenericPassword.argtypes=[p,u,s,u,s,u,p,c.POINTER(p)];self.sec.SecKeychainAddGenericPassword.restype=c.c_int32
        self.sec.SecKeychainItemModifyAttributesAndData.argtypes=[p,p,u,p];self.sec.SecKeychainItemModifyAttributesAndData.restype=c.c_int32
        self.sec.SecKeychainItemFreeContent.argtypes=[p,p];self.sec.SecKeychainItemFreeContent.restype=c.c_int32
        self.cf.CFRelease.argtypes=[p];self.cf.CFRelease.restype=None
    def _find(self,account):
        c=self.c;a=account.encode();s=b'WolfLink LOG Sync';n=c.c_uint32();data=c.c_void_p();item=c.c_void_p()
        code=self.sec.SecKeychainFindGenericPassword(None,len(s),s,len(a),a,c.byref(n),c.byref(data),c.byref(item))
        if code==-25300:return None,None
        if code:raise SyncError('blocked',f'Keychain: OSStatus {code}')
        try:return c.string_at(data,n.value).decode('utf-8'),item
        finally:self.sec.SecKeychainItemFreeContent(None,data)
    def get(self,account):
        value,item=self._find(account)
        if item:self.cf.CFRelease(item)
        return json.loads(value) if value else {}
    def set(self,account,value):
        c=self.c;data=json.dumps(value,ensure_ascii=False).encode();buf=c.create_string_buffer(data);s=b'WolfLink LOG Sync';a=account.encode();_,item=self._find(account)
        if item:
            try:code=self.sec.SecKeychainItemModifyAttributesAndData(item,None,len(data),buf)
            finally:self.cf.CFRelease(item)
        else:code=self.sec.SecKeychainAddGenericPassword(None,len(s),s,len(a),a,len(data),buf,None)
        if code:raise SyncError('blocked',f'Keychain: OSStatus {code}')

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def http(url,form=None,body=None,content_type=None,headers=None):
    u=parse.urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username or u.password:raise SyncError('blocked','Требуется HTTPS без логина в адресе')
    h={'User-Agent':'WolfLink/1.27.631','Accept':'*/*'};h.update(headers or {})
    if form is not None:body=parse.urlencode(form).encode();content_type='application/x-www-form-urlencoded'
    if content_type:h['Content-Type']=content_type
    try:
        import certifi
        context=ssl.create_default_context(cafile=certifi.where())
    except ImportError:context=ssl.create_default_context()
    try:
        with request.build_opener(NoRedirect(),request.HTTPSHandler(context=context)).open(request.Request(url,data=body,headers=h),timeout=15) as r:
            raw=r.read(MAX_BODY+1)
            if len(raw)>MAX_BODY:raise SyncError('review','Слишком большой ответ')
            return r.status,raw.decode('utf-8','replace')
    except error.HTTPError as e:
        # Do not log bodies or URLs that may contain credentials.
        if e.code in (401,403):raise SyncError('blocked',f'HTTP {e.code}: проверьте доступ') from None
        if e.code==429:raise SyncError('retry','HTTP 429: лимит запросов') from None
        if 300<=e.code<400:raise SyncError('blocked','Перенаправление запрещено; проверьте HTTPS адрес') from None
        if e.code in (400,409,422):return e.code,e.read(65536).decode('utf-8','replace')
        raise SyncError('review',f'HTTP {e.code}: результат не подтверждён') from None
    except error.URLError as e:
        import socket
        if isinstance(e.reason,(socket.gaierror,ConnectionRefusedError)) or getattr(e.reason,'errno',None) in (51,65,101,113):raise SyncError('retry','Сеть недоступна') from None
        if isinstance(e.reason,ssl.SSLError):raise SyncError('blocked','Ошибка TLS; небезопасное соединение запрещено') from None
        raise SyncError('review','Сетевой сбой: неизвестно, принят ли QSO') from None
    except (TimeoutError,OSError):raise SyncError('review','Тайм-аут/сбой сети: проверьте онлайн-журнал') from None

def multipart(params,adif):
    boundary='WolfLink'+uuid.uuid4().hex;parts=[]
    for k,v in params.items():parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n')
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="Filename"; filename="wolflink.adi"\r\nContent-Type: application/octet-stream\r\n\r\n{adif}\r\n--{boundary}--\r\n')
    return ''.join(parts).encode(),f'multipart/form-data; boundary={boundary}'

def tqsl_path(config):
    p=config.get('tqsl','').strip()
    candidates=[p] if p else [str(Path(os.environ.get('ProgramFiles','C:/Program Files'))/'TrustedQSL/tqsl.exe'),str(Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'TrustedQSL/tqsl.exe'),shutil.which('tqsl.exe') or '']
    for p in candidates:
        if p and Path(p).is_file() and os.access(p,os.X_OK):return p
    raise SyncError('blocked','Установите TQSL и укажите исполняемый файл')

def qrz_result(text):
    return dict(parse.parse_qsl(text.strip(),keep_blank_values=True))

def hamlog_request(verb,secret,send=http,**fields):
    code,text=send('https://hamlog.online/api/agent/',body=json.dumps({verb:{'APIKEY':secret['secret'],**fields}},ensure_ascii=True).encode(),content_type='application/json',headers={'Accept':'application/json'})
    try:r=json.loads(text)
    except (ValueError,TypeError):r={}
    if code!=200 or not isinstance(r,dict) or r.get('STATUS')!='OK' or r.get('ERROR'):
        if verb=='KEYSTATUS':raise SyncError('blocked','HAMLOG: ключ не подтверждён сервером; проверьте доступ Agent')
        raise SyncError('review','HAMLOG: ADIFADD не подтверждён; проверьте запись на сайте')
    return r

def hamlog_check(c,secret,send=http):
    # This is read-only. A timeout here cannot have uploaded a QSO.
    try:r=hamlog_request('KEYSTATUS',secret,send)
    except SyncError as e:
        if e.status=='review':raise SyncError('retry','HAMLOG: проверка ключа не завершилась; QSO не отправлялся') from None
        raise
    if str(r.get('CALLSIGN','')).strip().upper()!=c['call']:
        raise SyncError('blocked','HAMLOG: ключ не подтверждает выбранный позывной станции')
    try:
        expiry=float(r.get('EXPIRES') or 0)
        if expiry and expiry<time.time():raise SyncError('blocked','HAMLOG: срок действия ключа истёк')
    except (ValueError,TypeError):pass
    return 'KEYSTATUS OK · '+c['call']

def upload(s,c,secret,row,send=http):
    problem=qso_time_problem(row)
    if problem:raise SyncError('review',problem)
    adif=payload(row);call=c['call'];pw=secret.get('secret','');user=c.get('user','')
    if s=='hamlog':
        if not valid(row,call):raise SyncError('blocked','HAMLOG: неверный позывной станции или данные QSO')
        hamlog_check(c,secret,send)
        hamlog_request('ADIFADD',secret,send,ADIFDATA=adif)
        return 'sent'
    if s=='qrz':
        _,text=send('https://logbook.qrz.com/api',form={'KEY':pw,'ACTION':'INSERT','ADIF':adif});r=qrz_result(text)
        if r.get('RESULT')=='OK' and (r.get('LOGID') or r.get('LOGIDS') or r.get('COUNT')=='1'):return 'sent'
        if r.get('RESULT')=='AUTH':raise SyncError('blocked','QRZ: API Key или подписка')
        if r.get('RESULT')=='FAIL' and 'duplicate' in r.get('REASON','').lower():raise SyncError('review','QRZ: возможный дубль; сверить запись')
        raise SyncError('review','QRZ: запись не подтверждена; проверьте ключ, подписку и даты')
    if s=='eqsl':
        if c.get('location'):adif=adif.replace(' <EOR>', ' '+field('APP_EQSL_QTH_NICKNAME',c['location'])+' <EOR>')
        b,ct=multipart({'EQSL_USER':user or call,'EQSL_PSWD':pw},HEADER+adif)
        _,text=send('https://www.eqsl.cc/qslcard/ImportADIF.cfm',body=b,content_type=ct)
        t=html.unescape(re.sub('<[^>]+>',' ',text))
        if re.search(r'Result:\s*1\s+out of\s+1\s+records added',t,re.I):return 'sent'
        if re.search(r'password|pswd|multiple accounts|QTH nickname',t,re.I):raise SyncError('blocked','eQSL: проверьте пароль, даты и QTH Nickname')
        raise SyncError('review','eQSL: запись не подтверждена (возможен дубль)')
    if s=='club':
        code,text=send('https://clublog.org/realtime.php',form={'email':user,'password':pw,'callsign':call,'api':secret.get('api',''),'adif':adif})
        if code==200 and re.search(r'\bQSO\s+(?:OK|Duplicate|Modified)\b',text,re.I):return 'sent'
        raise SyncError('review',f'Club Log: HTTP {code}')
    if s=='hamqth':
        code,text=send('https://www.hamqth.com/qso_realtime.php',form={'u':user or call,'p':pw,'c':call,'adif':adif,'prg':'WolfLink','cmd':'insert'})
        if code==200 and re.search(r'\bQSO\s+OK\b',text,re.I):return 'sent'
        raise SyncError('review',f'HamQTH: HTTP {code}; проверьте запись/дубль')
    if s=='hrd':
        code,text=send('https://robot.hrdlog.net/NewEntry.aspx',form={'Callsign':call,'Code':pw,'App':'WolfLink','ADIFData':adif})
        # Be conservative: never treat generic HTTP 200 as accepted.
        import xml.etree.ElementTree as ET
        try:
            root=ET.fromstring(text);tags={x.tag.split('}')[-1].lower():(x.text or '').strip() for x in root.iter()}
        except ET.ParseError:tags={}
        if tags.get('error'):raise SyncError('review','HRDLOG: запись отклонена; проверьте Upload Code')
        if code==200 and (tags.get('result','').lower() in ('ok','success') or tags.get('status','').lower() in ('ok','success') or tags.get('newentry','').lower() in ('ok','success')):return 'sent'
        raise SyncError('review','HRDLOG: неподтверждённый ответ; проверьте сайт')
    if s=='wave':
        code,text=send(c['url'].rstrip('/')+'/index.php/api/qso',body=json.dumps({'key':pw,'station_profile_id':c['location'],'type':'adif','string':adif}).encode(),content_type='application/json',headers={'Accept':'application/json'})
        try:r=json.loads(text)
        except ValueError:r={}
        if code in (200,201) and isinstance(r,dict) and (r.get('status') in ('success','dupe') or r.get('success') is True or str(r.get('status','')).lower()=='created'):return 'sent'
        raise SyncError('review','Wavelog: сервер не подтвердил запись')
    if s=='lotw':
        exe=tqsl_path(c)
        with tempfile.TemporaryDirectory(prefix='wolflink-lotw-') as d:
            p=Path(d)/'qso.adi';p.write_text(HEADER+adif,encoding='ascii')
            try:r=subprocess.run([exe,'-d','-u','-a','new','-x','-l',c['location'],str(p)],capture_output=True,timeout=90,stdin=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:raise SyncError('review','TQSL: тайм-аут; проверьте LoTW') from None
            if r.returncode==0:return 'sent'
            raise SyncError('review',f'TQSL: код {r.returncode}; проверьте сертификат, профиль и LoTW')
    raise SyncError('blocked','Только ADIF обмен')

class Links(HTMLParser):
    def __init__(self):super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':self.links.extend(v for k,v in attrs if k=='href' and v)

def parse_adif(text):
    if not re.search(r'<EOH\s*>',text,re.I) and not re.search(r'<EOR\s*>',text,re.I):raise SyncError('review','Ответ не содержит ADIF')
    return list(_records(io.StringIO(text),'',identity=False))

def download(s,c,secret,send=http,full=False):
    pw=secret.get('secret','');user=c.get('user','') or c['call']
    if s=='qrz':
        rows=[];cursor=0
        for _ in range(400):
            opt=f'MAX:250,AFTERLOGID:{cursor},STATUS:'+('ALL' if full else 'CONFIRMED')
            if not full and c.get('since'):opt+=',MODSINCE:'+c['since']
            _,text=send('https://logbook.qrz.com/api',form={'KEY':pw,'ACTION':'FETCH','OPTION':opt});r=qrz_result(text)
            if r.get('RESULT')=='AUTH':raise SyncError('blocked','QRZ: API Key или подписка')
            if r.get('COUNT')=='0' and r.get('RESULT')=='OK':break
            if r.get('RESULT')!='OK':raise SyncError('review','QRZ FETCH: проверьте подписку/ключ')
            part=parse_adif(r['ADIF']) if r.get('ADIF') else []
            rows.extend(part)
            if len(part)<250:break
            ids=[int(x['APP_QRZLOG_LOGID']) for x in part if x.get('APP_QRZLOG_LOGID','').isdigit()]
            if not ids or max(ids)<cursor:raise SyncError('review','QRZ: ошибка пагинации')
            cursor=max(ids)+1
        else:raise SyncError('review','QRZ: превышен предел страниц')
        return rows
    if s=='lotw':
        # Explicit start date prevents changes to default server-side last-query state from hiding records.
        params={'login':user,'password':pw,'qso_query':'1','qso_qsl':'yes','qso_qslsince':c.get('since','1900-01-01'),'qso_owncall':c['call'],'qso_withown':'yes'}
        _,text=send('https://lotw.arrl.org/lotwuser/lotwreport.adi?'+parse.urlencode(params));return parse_adif(text)
    if s=='eqsl':
        params={'UserName':user,'Password':pw,'ConfirmedOnly':'1','HamOnly':'1'}
        if c.get('location'):params['QTHNickname']=c['location']
        _,text=send('https://www.eqsl.cc/qslcard/DownloadInBox.cfm?'+parse.urlencode(params))
        if 'Your ADIF log file has been built' not in text:raise SyncError('review','eQSL: InBox недоступен; проверьте учётную запись')
        parser=Links();parser.feed(text)
        for link in parser.links:
            url=parse.urljoin('https://www.eqsl.cc/qslcard/DownloadInBox.cfm',link);u=parse.urlsplit(url)
            if u.scheme=='https' and u.hostname in ('www.eqsl.cc','eqsl.cc') and not u.username and not u.password and u.path.lower().endswith(('.adi','.txt')):
                _,data=send(url);return parse_adif(data)
        raise SyncError('review','eQSL: ссылка ADIF не найдена')
    if s=='wave':
        _,text=send(c['url'].rstrip('/')+'/index.php/api/get_contacts_adif',body=json.dumps({'key':pw,'station_id':int(c['location']),'fetchfromid':0}).encode(),content_type='application/json')
        r=json.loads(text)
        if not isinstance(r,dict) or 'exported_qsos' not in r:raise SyncError('review','Wavelog: экспорт не подтверждён')
        return parse_adif(r['adif']) if int(r['exported_qsos']) else []
    raise SyncError('blocked','Загрузка через API не поддерживается')


def target_id(s,c):
    # Account, station and journal identity. Secret changes deliberately do not
    # change the ledger except for key-only services (key may select a new book).
    return hashlib.sha256(json.dumps([s,c['path'],c['call'],c.get('user',''),c.get('location',''),c.get('url',''),c.get('key_fingerprint','')],ensure_ascii=False).encode()).hexdigest()

def config_valid(s,c,secret):
    if s not in AUTO:raise SyncError('blocked','Для этого ресурса предусмотрен ADIF обмен')
    if not re.fullmatch(r'[A-Z0-9/]{3,15}',c['call']) or not any(x.isdigit() for x in c['call']):raise SyncError('blocked','Введите позывной станции')
    if not c['path']:raise SyncError('blocked','Не выбран локальный журнал')
    if s!='lotw' and not secret.get('secret'):raise SyncError('blocked','Введите ключ или пароль')
    if s=='lotw' and not c.get('location'):raise SyncError('blocked','Укажите точное имя Station Location в TQSL')
    if s=='club' and (not c.get('user') or not secret.get('api')):raise SyncError('blocked','Club Log: нужны email, App Password и API Key приложения')
    if s=='wave':
        u=parse.urlsplit(c.get('url',''))
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment or not c.get('location','').isdigit():raise SyncError('blocked','Wavelog: HTTPS базовый URL и числовой ID станции')
    if s=='eqsl' and c.get('location') and not c['location'].isascii():raise SyncError('blocked','QTH Nickname должен быть ASCII')
    if c.get('pull') and s=='lotw' and (not c.get('user') or not secret.get('secret')):raise SyncError('blocked','Для получения LoTW нужен логин и пароль')

def match_remote(local,remote,call):
    """Only exact identity or unambiguous minute-resolution match. Never guess mode."""
    idx={};minutes={}
    for r in local:
        k=_import_key(r)
        if not k or k[-1]!=call:continue
        idx.setdefault(k,[]).append(r)
        minutes.setdefault((k[0],k[1],k[2][:4],*k[3:]),[]).append(r)
    results=[];unmatched=[]
    for r in remote:
        if any(r.get(k,'').upper()=='Y' for k in ('APP_EQSL_SWL','SWL')):continue
        own=station(r)
        if own and own!=call:continue
        copy=dict(r,STATION_CALLSIGN=call);k=_import_key(copy)
        if not k:continue
        if len(r.get('TIME_ON',''))==4:
            matches=minutes.get((k[0],k[1],k[2][:4],*k[3:]),[])
        else:matches=idx.get(k,[])
        if len(matches)==1:results.append((identity(matches[0]),r))
        else:unmatched.append(r)
    return results,unmatched

class Store:
    def __init__(self,path):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.db=sqlite3.connect(path,timeout=3);self.db.row_factory=sqlite3.Row
        os.chmod(path,0o600)
        self.db.executescript('''PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS config(service TEXT PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS scope(id TEXT PRIMARY KEY, start REAL NOT NULL, blocked TEXT DEFAULT '', pulled REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS jobs(scope TEXT, qkey TEXT, adif TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER DEFAULT 0, due REAL DEFAULT 0, message TEXT DEFAULT '', updated REAL NOT NULL, PRIMARY KEY(scope,qkey));
        CREATE INDEX IF NOT EXISTS due_jobs ON jobs(scope,status,due);
        CREATE TABLE IF NOT EXISTS baseline(scope TEXT, qkey TEXT, PRIMARY KEY(scope,qkey));
        CREATE TABLE IF NOT EXISTS confirmations(scope TEXT, qkey TEXT, status TEXT NOT NULL, PRIMARY KEY(scope,qkey));
        ''')
        # A previous process may have crashed after posting but before committing.
        self.db.execute("UPDATE jobs SET status='review',message='Программа завершилась во время отправки; проверьте сайт' WHERE status='sending'");self.db.commit()
    def configs(self):return {r['service']:json.loads(r['data']) for r in self.db.execute('SELECT * FROM config')}
    def save(self,s,c,baseline):
        scope=c['scope'];now=time.time()
        with self.db:
            new=self.db.execute('INSERT OR IGNORE INTO scope(id,start) VALUES(?,?)',(scope,now)).rowcount
            old=self.configs().get(s,{})
            first_auto=old.get('manual_only',False) and c.get('enabled') and old.get('scope')==scope
            if first_auto:self.db.execute('UPDATE scope SET start=? WHERE id=?',(now,scope))
            if new or first_auto:self.db.executemany('INSERT OR IGNORE INTO baseline VALUES(?,?)',((scope,k) for k in baseline if k))
            self.db.execute('INSERT OR REPLACE INTO config VALUES(?,?)',(s,json.dumps(c,ensure_ascii=False)))
            self.db.execute("UPDATE scope SET blocked='' WHERE id=?",(scope,))
            self.db.execute("UPDATE jobs SET status='retry',due=0 WHERE scope=? AND status='blocked'",(scope,))
    def scan(self,c,rows):
        scope=c['scope'];start=self.db.execute('SELECT start FROM scope WHERE id=?',(scope,)).fetchone()[0]
        added=0;now=time.time()
        with self.db:
            for r in rows:
                # Imported external archival QSOs (no local UUID) never enter auto queue.
                if not re.fullmatch(r'[0-9a-fA-F]{32}',r.get('APP_WOLFLINK_QSO_ID','')) or timestamp(r)<int(start) or not valid(r,c['call']):continue
                k=identity(r)
                if self.db.execute('SELECT 1 FROM baseline WHERE scope=? AND qkey=?',(scope,k)).fetchone() or self.db.execute('SELECT 1 FROM confirmations WHERE scope=? AND qkey=?',(scope,k)).fetchone():continue
                added+=self.db.execute('INSERT OR IGNORE INTO jobs(scope,qkey,adif,status,updated) VALUES(?,?,?,?,?)',(scope,k,payload(r),'queued',now)).rowcount
        return added
    def block(self,scope,message):
        with self.db:self.db.execute('UPDATE scope SET blocked=? WHERE id=?',(message,scope))
    def blocked(self,scope):return self.db.execute('SELECT blocked FROM scope WHERE id=?',(scope,)).fetchone()[0]
    def next(self,scope):
        if self.blocked(scope):return None
        return self.db.execute("SELECT * FROM jobs WHERE scope=? AND status IN ('queued','retry') AND due<=? ORDER BY updated LIMIT 1",(scope,time.time())).fetchone()
    def sending(self,j):
        with self.db:self.db.execute("UPDATE jobs SET status='sending',attempts=attempts+1 WHERE scope=? AND qkey=?",(j['scope'],j['qkey']))
    def finish(self,j,status,msg=''):
        attempts=j['attempts']+1
        if status=='retry' and attempts>=6:status='review';msg='Лимит повторов. '+msg
        with self.db:self.db.execute('UPDATE jobs SET status=?,message=?,due=?,updated=? WHERE scope=? AND qkey=?',(status,msg,time.time()+min(1800,30*2**min(attempts,6)),time.time(),j['scope'],j['qkey']))
        if status=='blocked':self.block(j['scope'],msg)
    def mark_remote(self,c,matched,s,full):
        with self.db:
            for k,r in matched:
                confirmed=(s in ('qrz','lotw','eqsl') and not full) or (s=='qrz' and r.get('APP_QRZLOG_STATUS','').upper() in ('C','CONFIRMED')) or (s=='hamlog' and (r.get('APP_HAMLOG_QSO_CFM','').strip().upper() in ('Y','1','TRUE','C','CONFIRMED') or (not full and not r.get('APP_HAMLOG_QSO_CFM','').strip())))
                # Wavelog is a mirror, not independent QSL issuer.
                status='confirmed' if confirmed else 'sent'
                self.db.execute("INSERT INTO confirmations VALUES(?,?,?) ON CONFLICT(scope,qkey) DO UPDATE SET status=CASE WHEN confirmations.status='confirmed' THEN 'confirmed' ELSE excluded.status END",(c['scope'],k,status))
                self.db.execute("UPDATE jobs SET status=?,message='',updated=? WHERE scope=? AND qkey=? AND status!='confirmed'",(status,time.time(),c['scope'],k))
            self.db.execute('UPDATE scope SET pulled=? WHERE id=?',(time.time(),c['scope']))
    def snapshot(self):
        configs=self.configs();summary={};statuses={};recent=[]
        for s,c in configs.items():
            scope=c['scope'];counts=dict(self.db.execute('SELECT status,COUNT(*) FROM jobs WHERE scope=? GROUP BY status',(scope,)).fetchall())
            confirmed=self.db.execute("SELECT COUNT(*) FROM confirmations WHERE scope=? AND status='confirmed'",(scope,)).fetchone()[0]
            summary[s]={'counts':counts,'confirmed':confirmed,'blocked':self.blocked(scope),'remote_present':self.db.execute('SELECT COUNT(*) FROM confirmations WHERE scope=?',(scope,)).fetchone()[0],'last_pull':self.db.execute('SELECT pulled FROM scope WHERE id=?',(scope,)).fetchone()[0]}
            last=self.db.execute("SELECT qkey,updated,message FROM jobs WHERE scope=? AND status IN ('sent','confirmed') ORDER BY updated DESC LIMIT 1",(scope,)).fetchone()
            if last:summary[s]['last_sent']=dict(last)
            for r in self.db.execute('SELECT qkey,status,message,updated FROM jobs WHERE scope=? ORDER BY updated DESC',(scope,)):
                if c.get('enabled'):statuses.setdefault(r['qkey'],{})[s]=r['status']
                recent.append((s,r['qkey'],r['status'],r['message'],r['updated']))
            for r in self.db.execute('SELECT qkey,status FROM confirmations WHERE scope=?',(scope,)):
                if c.get('enabled') or s=='hamlog':statuses.setdefault(r['qkey'],{})[s]=r['status']
        recent.sort(key=lambda r:r[-1],reverse=True)
        return {'configs':configs,'summary':summary,'statuses':statuses,'recent':recent[:200]}

class SyncEngine:
    """GUI only publishes a path/idle flag. No network or disk waits on GUI."""
    def __init__(self,root=None,logger=None,keychain=None,sender=http,clock_probe=None):
        self.root=Path(root or Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'WolfLinkP4'/'OnlineLOG');self.log=logger or (lambda _:None)
        self.keychain=keychain;self.sender=sender;self.commands=queue.Queue();self.stop=threading.Event();self.allowed=False;self.path='';self.snapshot={'configs':{},'summary':{},'statuses':{},'recent':[]};self.message='';self.revision=0;self.thread=None;self.busy=False;self.scan_cache={};self.secrets={};self.last_send={};self.connection={};self.activity={};self.last_check={};self.manual_scan=set()
        self.clock_probe=clock_probe if clock_probe is not None else (probe_clock if sender is http else None)
        self.clock_result={};self.clock_bad=False;self.clock_checked=-1e9;self.clock_anchor=None
    def start(self):
        if self.thread is None:
            self.thread=threading.Thread(target=self.run,daemon=True,name='WolfLink-OnlineLOG');self.thread.start()
    def update(self,path,allowed):
        self.path=str(Path(path).expanduser().absolute());self.allowed=bool(allowed)
    def submit(self,op,*args):self.start();self.commands.put((op,args))
    def close(self):self.allowed=False;self.stop.set();self.commands.put(('stop',()))
    def _keychain(self):
        if self.keychain is None:self.keychain=WindowsCredentials() if os.name=='nt' else Keychain()
        return self.keychain
    def secret(self,c):
        k=c['scope']
        if k not in self.secrets:self.secrets[k]=self._keychain().get(k)
        return self.secrets[k]
    def publish(self):
        snap=self.store.snapshot();snap['connection']={k:dict(v) for k,v in self.connection.items()};snap['activity']={k:dict(v) for k,v in self.activity.items()};snap['clock']=dict(self.clock_result,blocked=self.clock_bad);self.snapshot=snap;self.revision+=1
    def check_clock(self,force=False):
        if not self.clock_probe or not self.allowed or self.stop.is_set():return
        now=time.monotonic();wall=time.time()
        changed=self.clock_anchor is not None and abs((wall-self.clock_anchor[0])-(now-self.clock_anchor[1]))>2
        interval=60 if self.clock_bad or self.clock_result.get('state')=='unknown' else 1800
        if not force and not changed and now-self.clock_checked<interval:return
        self.clock_checked=now;self.clock_anchor=(wall,now)
        try:
            result=self.clock_probe();self.clock_bad=result['state']=='bad'
            result=dict(result,at=time.time());result.setdefault('source','HTTPS Date')
            result['text']=f"UTC: сервер − Mac {result['offset']:+.1f} с (оценка ±{result['uncertainty']:.1f} с) · {result['source']}"
            if self.clock_bad:result['text']+=' · автоотправка приостановлена; исправьте часы Windows'
            elif result['state']=='warn':result['text']+=' · проверьте автоматическую установку времени'
        except Exception as exc:
            result=dict(state='unknown',at=time.time(),text='UTC: внешний источник недоступен ('+type(exc).__name__+'); часы не проверены')
            if self.clock_bad:result['text']+=' · прежняя приостановка сохраняется'
        self.clock_result=result
        self.log('LOG SYNC CLOCK: '+result['text']+' · local='+dt.datetime.now().astimezone().isoformat(timespec='seconds')+' · UTC='+dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'))
        self.publish()
    def service_event(self,s,state,text):
        target=self.activity if state in ('manual','queued','local_error') else self.connection
        target[s]={'state':state,'text':text,'at':time.time()};self.note(SERVICES[s][0]+': '+text);self.publish()
    def note(self,text):self.message=text;self.log('LOG SYNC: '+text)
    def save(self,s,c,entered):
        c=dict(c);old=self.store.configs().get(s,{});prior=self.secret(old) if old else {};secret={**prior,**{k:v for k,v in entered.items() if v}}
        c['call']=c['call'].upper().strip();c['path']=str(Path(c['path']).expanduser().absolute());c['user']=c.get('user','').strip()
        if s in ('qrz','wave') and secret.get('secret'):c['key_fingerprint']=hashlib.sha256(secret['secret'].encode()).hexdigest()
        c['scope']=target_id(s,c)
        if old.get('manual_only') and not c.get('enabled') and old.get('scope')==c['scope']:c['manual_only']=True
        if old and c['scope']!=old['scope']:
            # Do not silently reuse credentials from an unrelated target.
            secret={k:v for k,v in entered.items() if v}
            if s in ('qrz','wave') and not secret.get('secret'):raise SyncError('blocked','При смене журнала/аккаунта введите ключ заново')
        if c.get('enabled'):config_valid(s,c,secret)
        # Pausing a configured service is possible even if Keychain is locked.
        if secret:self._keychain().set(c['scope'],secret);self.secrets[c['scope']]=secret
        baseline=(identity(r) for r in rows_from(c['path']))
        self.store.save(s,c,baseline);self.scan_cache.pop(s,None);self.last_check.pop(s,None);self.service_event(s,'configured' if c.get('enabled') else 'off','Настройки сохранены; сервер ещё не проверен' if c.get('enabled') else 'Автоотправка отключена')
    def test(self,s,c,entered):
        old=self.store.configs().get(s,{})
        c=dict(c);c['call']=c['call'].upper().strip();c['path']=str(Path(c['path']).expanduser().absolute());c['user']=c.get('user','').strip()
        secret={**(self.secret(old) if old else {}),**{k:v for k,v in entered.items() if v}}
        if s in ('qrz','wave') and secret.get('secret'):c['key_fingerprint']=hashlib.sha256(secret['secret'].encode()).hexdigest()
        if old and target_id(s,c)!=old['scope']:
            secret={k:v for k,v in entered.items() if v}
        config_valid(s,c,secret)
        saved=bool(old and old.get('scope')==target_id(s,c) and not entered)
        checked='ok' if saved else 'validated'
        suffix='' if saved else ' · параметры ещё не сохранены'
        if s=='qrz':
            _,text=self.sender('https://logbook.qrz.com/api',form={'KEY':secret['secret'],'ACTION':'STATUS'})
            if qrz_result(text).get('RESULT')!='OK':raise SyncError('blocked','QRZ: проверка не прошла')
            self.service_event(s,checked,'STATUS OK · авторизация проверена (без QSO)'+suffix)
        elif s=='hamlog':self.service_event(s,checked,hamlog_check(c,secret,self.sender)+' · без QSO'+suffix)
        elif s=='lotw':tqsl_path(c);self.service_event(s,'configured','TQSL найден; сервер и сертификат ещё не проверены')
        elif s=='wave':
            # Documented read-only fetch, no mutation; bounded response.
            download(s,c,secret,self.sender);self.service_event(s,checked,'Чтение ADIF успешно'+suffix)
        else:self.service_event(s,'configured','Поля заполнены; авторизация будет проверена при первой отправке (без тестового QSO)')
    def pull(self,s,c,full=False,export=None):
        if s not in PULL:raise SyncError('blocked','Сервис не поддерживает чтение в этой версии')
        secret=self.secret(c);config_valid(s,c,secret)
        pulled=self.store.db.execute('SELECT pulled FROM scope WHERE id=?',(c['scope'],)).fetchone()[0]
        query=dict(c)
        if pulled and not full:query['since']=(dt.datetime.fromtimestamp(pulled,dt.timezone.utc).date()-dt.timedelta(days=2)).isoformat()
        remote=download(s,query,secret,self.sender,full);local=list(rows_from(c['path']))
        matched,unmatched=match_remote(local,remote,c['call']);self.store.mark_remote(c,matched,s,full)
        if export and s not in ('qrz','wave'):raise SyncError('blocked','Экспорт несовпавших QSO только для полного журнала QRZ/Wavelog')
        if export:
            # Only contacts from explicit selected remote account; never overwrite local ADIF.
            path=Path(export)
            if path.resolve()==Path(c['path']).resolve():raise SyncError('blocked','Нельзя перезаписывать рабочий журнал')
            with path.open('x',encoding='ascii') as f:
                f.write(HEADER)
                for r in unmatched:f.write(payload(dict(r,STATION_CALLSIGN=c['call'])))
        self.service_event(s,'ok',f'Получено {len(remote)}, совпало {len(matched)}, без однозначного совпадения {len(unmatched)}')
    def operation(self,op,args):
        if op in ('test','pull') and not self.allowed:raise SyncError('blocked','Завершите передачу / перестройку и повторите в RX')
        if op=='save':self.save(*args)
        elif op=='pause':
            s=args[0];c=self.store.configs().get(s)
            if c:
                c['enabled']=False
                with self.store.db:self.store.db.execute('UPDATE config SET data=? WHERE service=?',(json.dumps(c),s))
                self.service_event(s,'off','Приостановлено')
        elif op=='test':
            self.check_clock();self.test(*args)
        elif op=='clock':
            if not self.allowed:raise SyncError('blocked','Завершите передачу / перестройку и повторите проверку часов')
            self.check_clock(True)
        elif op=='pull':
            self.check_clock()
            s,full,export=args;c=self.store.configs().get(s)
            if not c or not c.get('enabled'):raise SyncError('blocked','Сначала сохраните и включите ресурс')
            if c['path']!=self.path:raise SyncError('blocked','Выбран другой локальный ADIF')
            self.pull(s,c,full,export)
        elif op=='sync':
            self.check_clock(True)
            self.scan_cache.clear();self.last_check.clear()
            self.manual_scan={s for s,c in self.store.configs().items() if c.get('enabled') and c['path']==self.path}
            active=[SERVICES[s][0] for s,c in self.store.configs().items() if c.get('enabled') and c['path']==self.path]
            self.note('Проверка очереди: '+', '.join(active) if active else 'Нет включённых онлайн-журналов для текущего ADIF; отправки не было')
            self.publish()
        elif op=='hamlog_import':
            path,call,source,confirmed_only=args
            self.import_hamlog(path,call,source,confirmed_only)
        elif op=='hamlog_lookup':
            path,call,date,other=args;self.lookup_hamlog(path,call,date,other)
        elif op=='hamlog_enqueue':
            path,call,date,other=args;self.enqueue_hamlog(path,call,date,other)
        elif op=='resolve':
            s,k,action=args;c=self.store.configs().get(s)
            if not c:raise SyncError('blocked','Ресурс не настроен')
            with self.store.db:self.store.db.execute("UPDATE jobs SET status=?,due=0,attempts=0,message=?,updated=? WHERE scope=? AND qkey=? AND status='review'",('queued' if action=='retry' else 'sent','' if action=='retry' else 'Наличие QSO подтверждено пользователем на сайте',time.time(),c['scope'],k))
            self.publish();self.note('Статус изменён пользователем')
        elif op=='export':
            path,call,date,out,*rest=args;other=rest[0] if rest else '';service=rest[1] if len(rest)>1 else ''
            if Path(path).resolve()==Path(out).resolve():raise SyncError('blocked','Нельзя перезаписывать журнал')
            n=0
            with Path(out).open('x',encoding='ascii') as f:
                f.write(HEADER);seen=set()
                for r in rows_from(path):
                    if not valid(r,call) or r.get('QSO_DATE','')<date or (other and r.get('CALL','').upper()!=other):continue
                    k=identity(r)
                    if k in seen:continue
                    seen.add(k);f.write(payload(r));n+=1
            self.note(f'ADIF экспорт: {n} QSO; загрузите файл на сайт вручную. Отправка не подтверждена')
            if service=='hamlog':self.service_event('hamlog','manual',f'ADIF подготовлен: {n} QSO; на сервер не отправлен')
    def import_hamlog(self,path,call,source,confirmed_only):
        path=str(Path(path).expanduser().absolute());call=call.upper().strip()
        if not re.fullmatch(r'[A-Z0-9/]{3,15}',call) or not any(x.isdigit() for x in call):raise SyncError('blocked','Укажите позывной своего журнала')
        if Path(path).resolve()==Path(source).resolve():raise SyncError('blocked','Выбран локальный журнал, а не файл с HAMLOG')
        if Path(source).stat().st_size>MAX_BODY:raise SyncError('blocked','ADIF больше 32 МиБ')
        raw=Path(source).read_bytes()
        try:text=raw.decode('utf-8-sig')
        except UnicodeDecodeError:text=raw.decode('cp1251',errors='replace')
        remote=parse_adif(text)
        if not Path(path).is_file():raise SyncError('blocked','Локальный ADIF не найден')
        local=list(rows_from(path));matched,unmatched=match_remote(local,remote,call)
        c=self.store.configs().get('hamlog')
        if c and (c['call']!=call or c['path']!=path):raise SyncError('blocked','HAMLOG настроен на другой журнал/позывной; проверьте настройки')
        if not c:
            c=dict(call=call,path=path,enabled=False,pull=False,user='',manual_only=True);c['scope']=target_id('hamlog',c)
            self.store.save('hamlog',c,(identity(r) for r in local))
        self.store.mark_remote(c,matched,'hamlog',not confirmed_only)
        # Never change the local ADIF; unmatched data is only diagnostic evidence.
        sample=', '.join(f"{r.get('CALL','?')} {r.get('QSO_DATE','?')} {r.get('TIME_ON','?')} {r.get('BAND','?')} {r.get('SUBMODE') or r.get('MODE','?')}" for r in unmatched[:8])
        self.service_event('hamlog','manual',f'ADIF сверка: {len(remote)} записей, совпало {len(matched)}, не совпало {len(unmatched)}, исключено {len(remote)-len(matched)-len(unmatched)}'+(' · '+sample if sample else '')+' · API не проверялся')
    def lookup_hamlog(self,path,call,date,other):
        if date:dt.datetime.strptime(date,'%Y%m%d')
        if not re.fullmatch(r'[A-Z0-9/]{3,15}',other):raise SyncError('blocked','Введите точный позывной корреспондента')
        if not Path(path).is_file():raise SyncError('blocked','Локальный ADIF не найден')
        rows=[r for r in rows_from(path) if r.get('CALL','').upper()==other and (not date or r.get('QSO_DATE')==date)]
        rows.sort(key=lambda r:(r.get('QSO_DATE',''),r.get('TIME_ON','')),reverse=True)
        details=[]
        for r in rows[:8]:
            details.append(f"{r.get('CALL')} {r.get('QSO_DATE','?')} {r.get('TIME_ON','?')} UTC {r.get('FREQ','?')} MHz {r.get('BAND','?')} {r.get('SUBMODE') or r.get('MODE','?')} · станция {station(r) or '?'} · "+(qso_time_problem(r) or ('поля ADIF OK' if valid(r,call) else 'проверить поля / станцию')))
        self.note(f'Локальный ADIF: {other} · {len(rows)} QSO'+(' | '+' | '.join(details) if details else '')+' · сервер не проверялся')
        self.publish()
    def enqueue_hamlog(self,path,call,date,other):
        c=self.store.configs().get('hamlog')
        if not c or not c.get('enabled') or c['path']!=str(Path(path).expanduser().absolute()) or c['call']!=call:raise SyncError('blocked','Сначала сохраните и включите HAMLOG для этого журнала')
        dt.datetime.strptime(date,'%Y%m%d')
        if not re.fullmatch(r'[A-Z0-9/]{3,15}',other):raise SyncError('blocked','Укажите точный позывной корреспондента')
        candidates=[r for r in rows_from(path) if valid(r,call) and r.get('CALL','').upper()==other and r.get('QSO_DATE')==date]
        if not candidates:raise SyncError('blocked','QSO по указанному позывному и дате не найдено')
        if len(candidates)!=1:raise SyncError('blocked','Найдено несколько QSO; используйте экспорт ADIF и ручную сверку')
        r=candidates[0];k=identity(r);scope=c['scope']
        if self.store.db.execute('SELECT 1 FROM confirmations WHERE scope=? AND qkey=?',(scope,k)).fetchone():raise SyncError('blocked','Запись уже найдена при сверке')
        with self.store.db:n=self.store.db.execute("INSERT OR IGNORE INTO jobs(scope,qkey,adif,status,updated) VALUES(?,?,?,?,?)",(scope,k,payload(r),'queued',time.time())).rowcount
        self.service_event('hamlog','queued',f'{other} {date} {r.get("TIME_ON")} UTC: '+('добавлено в очередь' if n else 'уже имеется статус в очереди; повтор не создан'))
    def cycle(self):
        if not self.allowed or self.stop.is_set():return
        now=time.monotonic();configs=self.store.configs();parsed={}
        if any(c.get('enabled') and c.get('path')==self.path for c in configs.values()):self.check_clock()
        for s,c in configs.items():
            if not self.allowed or self.stop.is_set():return
            if not c.get('enabled') or c['path']!=self.path:continue
            scope=c['scope']
            try:
                p=Path(c['path']);st=p.stat() if p.exists() else None;version=(st.st_ino,st.st_size,st.st_mtime_ns) if st else None
                prev=self.scan_cache.get(s)
                if prev is None or (prev[0]!=version and now-prev[1]>=10):
                    if c['path'] not in parsed:parsed[c['path']]=list(rows_from(p))
                    added=self.store.scan(c,parsed[c['path']]);self.scan_cache[s]=(version,now)
                    if added:self.publish();self.note(f'{SERVICES[s][0]}: +{added} QSO в очереди')
                    if s in self.manual_scan:
                        self.manual_scan.discard(s);counts=self.store.snapshot()['summary'].get(s,{}).get('counts',{});waiting=sum(counts.get(k,0) for k in ('queued','retry','sending'))
                        self.note(f'{SERVICES[s][0]}: проверка ADIF завершена · новых {added}, ожидают {waiting}, требуют проверки {counts.get("review",0)+counts.get("blocked",0)}');self.publish()
                if self.store.blocked(scope):continue
                if s=='hamlog' and now-self.last_check.get(s,-1e9)>=900:
                    self.last_check[s]=now;self.busy=True
                    try:
                        secret=self.secret(c);config_valid(s,c,secret);self.service_event(s,'ok',hamlog_check(c,secret,self.sender))
                    except SyncError as e:
                        if e.status=='blocked':self.store.block(scope,str(e))
                        self.service_event(s,'error',str(e));continue
                    finally:self.busy=False
                if not self.allowed or self.stop.is_set():return
                j=self.store.next(scope)
                if j is not None and not self.clock_bad and now-self.last_send.get(s,-1e9)>= (30 if s in ('club','hamqth','lotw') else 10):
                    self.last_send[s]=now;self.store.sending(j);self.publish();self.busy=True
                    try:
                        secret=self.secret(c);config_valid(s,c,secret);row=parse_adif(j['adif'])[0]
                        self.log(f"LOG SYNC QSO PRECHECK {SERVICES[s][0]}: {row.get('CALL','?')} {row.get('QSO_DATE','?')} {row.get('TIME_ON','?')} UTC; END {row.get('QSO_DATE_OFF','—')} {row.get('TIME_OFF','—')} UTC")
                        result=upload(s,c,secret,row,self.sender);self.store.finish(j,result,'Ответ сервера: OK');ident=json.loads(j['qkey']);self.service_event(s,'ok',f'{ident[0]} {ident[1]} {ident[2]} UTC · QSO принято сервером')
                    except SyncError as e:self.store.finish(j,e.status,str(e));self.service_event(s,'error',str(e))
                    except Exception as e:self.store.finish(j,'review','Неподтверждённый результат: '+type(e).__name__);self.service_event(s,'error','Результат не подтверждён: '+type(e).__name__)
                    finally:self.busy=False;self.publish()
                    return
                # Conservative frequency for potentially large confirmation downloads.
                pulled=self.store.db.execute('SELECT pulled FROM scope WHERE id=?',(scope,)).fetchone()[0]
                if s in PULL and c.get('pull') and time.time()-max(pulled,c.get('pull_attempt',0))>=21600:
                    c['pull_attempt']=time.time()
                    with self.store.db:self.store.db.execute('UPDATE config SET data=? WHERE service=?',(json.dumps(c),s))
                    self.busy=True
                    try:self.pull(s,c)
                    except SyncError as e:
                        if e.status=='blocked':self.store.block(scope,str(e))
                        self.service_event(s,'error',str(e))
                    finally:self.busy=False
                    return
            except Exception as e:
                text='Ошибка обработки: '+type(e).__name__
                previous=self.connection.get(s,{})
                if previous.get('text')!=text or time.time()-previous.get('at',0)>60:self.service_event(s,'error',text)
    def run(self):
        try:
            self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
            self.lock=(self.root/'worker.lock').open('a+b');os.chmod(self.root/'worker.lock',0o600)
            try:
                if os.name=='nt':
                    import msvcrt
                    self.lock.seek(0);msvcrt.locking(self.lock.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError:raise SyncError('blocked','Другой экземпляр WolfLink уже выполняет LOG Sync') from None
            self.store=Store(self.root/'sync.sqlite3');self.publish()
            while not self.stop.is_set():
                try:op,args=self.commands.get(timeout=1)
                except queue.Empty:op=None
                if op=='stop':break
                if op:
                    self.busy=True
                    try:self.operation(op,args)
                    except SyncError as e:
                        if op in ('test','save','pull') and args and args[0] in SERVICES:self.service_event(args[0],'error',str(e))
                        elif op.startswith('hamlog_'):self.service_event('hamlog','local_error',str(e))
                        else:self.note(str(e))
                    except Exception as e:self.note('Операция LOG Sync: '+type(e).__name__)
                    finally:self.busy=False;self.publish()
                else:self.cycle()
        except SyncError as e:self.note(str(e))
        except Exception as e:self.note('LOG Sync недоступен: '+type(e).__name__)
        finally:
            if hasattr(self,'store'):self.store.db.close()
            if hasattr(self,'lock'):self.lock.close()

class WindowsCredentials:
    def __init__(self):
        from keyring.backends.Windows import WinVaultKeyring
        self.vault=WinVaultKeyring()
    def get(self,account):
        try:return json.loads(self.vault.get_password('WolfLinkP4 LOG Sync',account) or '{}')
        except Exception as e:raise SyncError('blocked','Windows Credential Manager: '+type(e).__name__) from None
    def set(self,account,value):
        try:self.vault.set_password('WolfLinkP4 LOG Sync',account,json.dumps(value,ensure_ascii=False))
        except Exception as e:raise SyncError('blocked','Windows Credential Manager: '+type(e).__name__) from None
