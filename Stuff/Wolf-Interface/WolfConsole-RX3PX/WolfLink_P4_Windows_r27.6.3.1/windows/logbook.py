"""ADIF journal and lossless updates to contact details."""
from language import tr
from pathlib import Path
import datetime as dt
from contextlib import contextmanager
from collections import deque, Counter
import hashlib, os, re, shutil, tempfile, unicodedata, uuid, time, io
DEFAULT_PATH=Path.home()/'Documents/WolfLinkP4/wolflink_log.adi'
BANDS=[(1800000,2000000,'160m'),(3500000,4000000,'80m'),(5330000,5410000,'60m'),(7000000,7300000,'40m'),(10100000,10150000,'30m'),(14000000,14350000,'20m'),(18068000,18168000,'17m'),(21000000,21450000,'15m'),(24890000,24990000,'12m'),(28000000,29700000,'10m'),(50000000,54000000,'6m'),(144000000,148000000,'2m')]
def field(name,value):
    value=str(value)
    if not value.isascii() or any(ord(c)<32 for c in value):raise ValueError(tr('Для ADIF используйте латиницу и печатные символы'))
    return f'<{name}:{len(value)}>{value}'
# ADI strings are printable ASCII. Preserve the original spelling in an
# application field when the portable display spelling needs transliteration.
_RUS = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                "a b v g d e yo zh z i y k l m n o p r s t u f kh ts ch sh shch ' y ' e yu ya".split()))
_TRANSLIT = str.maketrans({**_RUS, **{c.upper():v.capitalize() for c,v in _RUS.items()}})

def contact_fields(key,value):
    value=value.strip()
    if not value:return {}
    if not value.isprintable():raise ValueError(tr('Введите имя и город одной строкой.'))
    if value.isascii():return {key:value}
    ascii_value=unicodedata.normalize('NFKD',value.translate(_TRANSLIT)).encode('ascii','ignore').decode().strip()
    fields={key:ascii_value} if ascii_value else {}
    fields['APP_WOLFLINK_'+key+'_UTF8']=value.encode('utf-8').hex()
    return fields

def contact_value(fields,key):
    encoded=fields.get('APP_WOLFLINK_'+key+'_UTF8')
    if encoded:
        try:return bytes.fromhex(encoded).decode('utf-8')
        except (ValueError,UnicodeError):pass
    return fields.get(key+'_INTL') or fields.get(key,'')

# Physical Russian keyboard -> QWERTY, not phonetic transliteration.
_CALL_KEYS=str.maketrans('ЙЦУКЕНГШЩЗФЫВАПРОЛДЯЧСМИТЬ.', 'QWERTYUIOPASDFGHJKLZXCVBNM/')
def normalize_call(text):
    return ''.join(c for c in str(text).upper().translate(_CALL_KEYS) if c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/')[:15]

def normalize_contact_text(text):
    """Title case alphabetic words (including Cyrillic and hyphenated names)."""
    return re.sub(r"[^\W\d_]+",lambda m:m.group().capitalize(),str(text))


def record(call,station,grid,mygrid,start,end,freq,sent,received,mode='FT8',qso_id=None,*,name='',city='',profile=None):
    if not re.fullmatch('[A-Z0-9/]{3,15}',call) or not re.fullmatch('[A-Z0-9/]{3,15}',station):raise ValueError(tr('Неверный позывной'))
    a=dt.datetime.fromtimestamp(start,dt.timezone.utc);b=dt.datetime.fromtimestamp(end,dt.timezone.utc)
    values=dict(CALL=call,STATION_CALLSIGN=station,OPERATOR=station,QSO_DATE=a.strftime('%Y%m%d'),TIME_ON=a.strftime('%H%M%S'),QSO_DATE_OFF=b.strftime('%Y%m%d'),TIME_OFF=b.strftime('%H%M%S'),FREQ=f'{freq/1e6:.6f}',MODE=mode,RST_SENT=sent,RST_RCVD=received,QSO_COMPLETE='Y',APP_WOLFLINK_QSO_ID=qso_id or uuid.uuid4().hex)
    for lo,hi,band in BANDS:
        if lo<=freq<=hi:values['BAND']=band;break
    if grid:values['GRIDSQUARE']=grid
    if mygrid:values['MY_GRIDSQUARE']=mygrid
    if mode in ('FT4','FT2'):values.update(MODE='MFSK',SUBMODE=mode)
    if profile:
        for tag,text in profile.items():
            if tag in dict(STATION_FIELDS) and tag not in ('APP_WOLFLINK_EMAIL','APP_WOLFLINK_WEB'):
                values.update(contact_fields(tag,text))
    values.update(contact_fields('NAME',name))
    values.update(contact_fields('QTH',city))
    return ' '.join(field(k,v) for k,v in values.items())+' <EOR>\n'
STATION_FIELDS=(('MY_NAME','Имя оператора'),('MY_CITY','Город'),('MY_COUNTRY','Страна'),('APP_WOLFLINK_MESSAGE','Сообщение'),('MY_RIG','Трансивер'),('MY_ANTENNA','Антенна'),('APP_WOLFLINK_POWER','Мощность станции, Вт (паспортная)'),('APP_WOLFLINK_ANT_HEIGHT','Высота антенны, м'),('APP_WOLFLINK_CLUB','Клуб'),('APP_WOLFLINK_QSL','QSL информация'),('APP_WOLFLINK_CQ_ZONE','CQ Zone'),('APP_WOLFLINK_ITU_ZONE','ITU Zone'),('APP_WOLFLINK_DXCC','DXCC'),('APP_WOLFLINK_EMAIL','Email (локально)'),('APP_WOLFLINK_WEB','Личная страница'))

def station_profile(prefs):
    return {tag:str(prefs.value('station_'+tag,'')) for tag,_ in STATION_FIELDS}

def file_lock(fd,timeout=None):
    import fcntl
    if timeout is None:fcntl.flock(fd,fcntl.LOCK_EX);return
    deadline=time.monotonic()+timeout
    while True:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);return
        except BlockingIOError:
            if time.monotonic()>=deadline:raise OSError('ADIF lock timeout')
            time.sleep(.025)

@contextmanager
def log_lock(path, timeout=None):
    # The lock must survive replacement of the journal inode.
    with path.with_suffix(path.suffix+'.lock').open('a+b') as lock:
        if os.name=='nt':
            import msvcrt
            lock.seek(0)
            deadline=None if timeout is None else time.monotonic()+timeout
            while True:
                try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1);break
                except OSError:
                    if deadline is not None and time.monotonic()>=deadline:raise OSError('ADIF lock timeout')
                    time.sleep(.025)
        else:
            file_lock(lock,timeout)
        yield  # Closing the lock file releases it on both platforms.

_TAG=re.compile(r'<([a-z0-9_]+)(?::(\d{1,9})(?::[a-z])?)?\s*>',re.I)

class SavedQSO(dict):
    """The exact record shown in the table, identified independently of its callsign."""
    def __init__(self,fields,offset,raw):
        super().__init__(fields)
        self.offset=offset
        self.length=len(raw)
        self.digest=hashlib.sha256(raw).digest()

def _records(source,query,*,identity=True,fields_filter=None):
    buffer=''
    pos=offset=0
    fields={}
    while chunk:=source.read(64*1024):
        buffer+=chunk
        boundary=0
        while match:=_TAG.search(buffer,pos):
            key=match[1].upper()
            end=match.end()+int(match[2] or 0)
            if end>len(buffer):
                pos=match.start()
                break
            if match[2] is not None:
                if fields_filter is None or key in fields_filter:fields[key]=buffer[match.end():end].strip()
            elif key in ('EOH','EOR'):
                if identity:raw=buffer[boundary:end].encode('utf-8','surrogateescape')
                if key=='EOR' and fields.get('CALL') and query in fields['CALL'].upper():
                    yield SavedQSO(fields,offset,raw) if identity else fields
                if identity:offset+=len(raw)
                boundary=end
                fields={}
            pos=end
        else:
            partial=buffer.rfind('<',pos)
            pos=partial if partial>=0 else len(buffer)
        buffer=buffer[boundary:]
        pos-=boundary

def _updated_record(raw,updates):
    text=raw.decode('utf-8','surrogateescape')
    remove=set()
    additions=[]
    for key,value in updates.items():
        remove.update((key,key+'_INTL','APP_WOLFLINK_'+key+'_UTF8'))
        additions.extend(field(k,v) for k,v in contact_fields(key,value).items())
    out=[]
    start=pos=0
    while match:=_TAG.search(text,pos):
        key=match[1].upper()
        pos=match.end()+int(match[2] or 0)
        if key in remove and match[2] is not None:
            out.append(text[start:match.start()])
            start=pos
        elif key=='EOR' and match[2] is None:
            out.extend((text[start:match.start()],(' '.join(additions)+' ') if additions else '',text[match.start():]))
            return ''.join(out).encode('utf-8','surrogateescape')
    raise ValueError(tr('Запись QSO неполна.'))

def _version(stat):
    return stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns

class Logbook:
    def __init__(self,path=DEFAULT_PATH):self.path=Path(path).expanduser()
    def append(self,entry,lock_timeout=None):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with log_lock(self.path,lock_timeout), self.path.open('a+b') as f:
            if os.name!='nt':file_lock(f,lock_timeout)
            size=f.seek(0,2)
            ident=re.search(r'<APP_WOLFLINK_QSO_ID:\d+>[a-zA-Z0-9]+',entry)
            if ident and size:
                f.seek(max(0,size-128000))
                if ident[0].encode('ascii') in f.read():return
            if not size:f.write(b'WolfLink radio log\n<ADIF_VER:5>3.1.5 <PROGRAMID:8>WolfLink <EOH>\n')
            f.write(entry.encode('ascii'));f.flush();os.fsync(f.fileno())
    def tail(self):
        if not self.path.exists():return tr('Журнал пока пуст')
        with self.path.open('rb') as f:f.seek(0,2);size=f.tell();f.seek(max(0,size-128000));data=f.read()
        return data.decode('ascii','replace')

    def recent_qsos(self, limit=200, callsign=''):
        try:source=self.path.open(encoding='utf-8',errors='surrogateescape',newline='')
        except FileNotFoundError:return []
        with source:
            return list(reversed(deque(_records(source,callsign.strip().upper()),maxlen=limit)))

    def contact_history(self, callsign):
        """Compatibility API for contact autofill."""
        count,values,_=self.contact_details(callsign)
        return count,values

    def contact_details(self, callsign):
        """One read, exact CALL, newest valid UTC first; only display fields retained."""
        call=normalize_call(callsign)
        result={key:'' for key in ('GRIDSQUARE','NAME','QTH')};best={};rows=[]
        if len(call)<3 or not any(c.isdigit() for c in call):return 0,result,rows
        try:source=self.path.open(encoding='utf-8',errors='surrogateescape',newline='')
        except FileNotFoundError:return 0,result,rows
        keys={'CALL','QSO_DATE','TIME_ON','FREQ','BAND','MODE','SUBMODE','RST_SENT','RST_RCVD','GRIDSQUARE','NAME','QTH','NAME_INTL','QTH_INTL','APP_WOLFLINK_NAME_UTF8','APP_WOLFLINK_QTH_UTF8'}
        with source:
            for i,row in enumerate(_records(source,call,identity=False,fields_filter=keys)):
                if row['CALL'].strip().upper()!=call:continue
                date=row.get('QSO_DATE','');clock=row.get('TIME_ON','')
                try:
                    if len(date)!=8 or len(clock) not in (4,6):raise ValueError('UTC')
                    stamp=dt.datetime.strptime(date+clock.ljust(6,'0'),'%Y%m%d%H%M%S')
                    rank=(1,stamp,i)
                except ValueError:rank=(0,dt.datetime.min,i)
                for key in result:
                    value=contact_value(row,key).strip()
                    if value and (key not in best or rank>best[key]):
                        best[key]=rank;result[key]=value
                rows.append((rank,row))
        rows.sort(key=lambda pair:pair[0],reverse=True)
        return len(rows),result,[row for _,row in rows]

    def snapshot(self,query,previous):
        try:version=_version(self.path.stat())
        except FileNotFoundError:version=None
        key=(self.path,query,version)
        if key==previous:return key,None
        return key,self.recent_qsos(200,query)

    def snapshot_with_count(self,query,previous):
        """One scan for total QSO and up to 200 matching rows; not the filtered count."""
        try:version=_version(self.path.stat())
        except FileNotFoundError:version=None
        key=(self.path,query,version)
        if key==previous:return key,None,None
        recent=deque(maxlen=200);total=0;search=query.strip().upper()
        try:source=self.path.open(encoding='utf-8',errors='surrogateescape',newline='')
        except FileNotFoundError:return key,[],0
        with source:
            for row in _records(source,''):
                total+=1
                if search in row['CALL'].upper():recent.append(row)
        return key,list(reversed(recent)),total

    def update_contact(self,row,name,city):
        updates={k:v.strip() for k,v in (('NAME',name),('QTH',city)) if v.strip()!=contact_value(row,k)}
        if not updates:return
        path=self.path.resolve(strict=True)
        conflict=tr('Журнал изменился. Откройте связь снова.')
        for attempt in range(3):
            temporary=None
            try:
                # Read and copy outside the append lock so that FT8 can log a QSO.
                with path.open('rb') as src:
                    initial=os.fstat(src.fileno())
                    src.seek(row.offset)
                    raw=src.read(row.length)
                    if hashlib.sha256(raw).digest()!=row.digest:raise ValueError(conflict)
                    replacement=_updated_record(raw,updates)
                    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as dst:
                        temporary=Path(dst.name)
                        src.seek(0)
                        remaining=row.offset
                        while remaining:
                            chunk=src.read(min(remaining,1024*1024))
                            if not chunk:raise ValueError(conflict)
                            dst.write(chunk)
                            remaining-=len(chunk)
                        dst.write(replacement)
                        src.seek(row.offset+row.length)
                        shutil.copyfileobj(src,dst,1024*1024)
                        dst.flush()
                        os.fsync(dst.fileno())
                temporary.chmod(initial.st_mode & 0o777)
                with log_lock(path):
                    if _version(path.stat())!=_version(initial):continue
                    os.replace(temporary,path)
                    return
            finally:
                if temporary is not None:temporary.unlink(missing_ok=True)
        raise ValueError(conflict)


def display_qso(fields):
    def utc(key,fmt,out):
        value=fields.get(key,'')
        try:return dt.datetime.strptime(value,fmt).strftime(out)
        except ValueError:return value or '—'
    stamp=utc('QSO_DATE','%Y%m%d','%d.%m.%Y')
    clock=utc('TIME_ON','%H%M' if len(fields.get('TIME_ON',''))==4 else '%H%M%S','%H:%M:%S')
    return [stamp,clock,fields['CALL'],fields.get('FREQ') or '—',
            fields.get('SUBMODE') or fields.get('MODE') or '—',fields.get('RST_SENT') or '—',
            fields.get('RST_RCVD') or '—',fields.get('GRIDSQUARE') or '—',
            contact_value(fields,'NAME'),contact_value(fields,'QTH')]

# Import is an explicit, bounded operation; existing rows are never rewritten.
_IMPORT_LIMIT=64*1024*1024
_IMPORT_HEADER=b'WolfLink radio log\n<ADIF_VER:5>3.1.5 <PROGRAMID:8>WolfLink <EOH>\n'

def _import_records(data):
    """Length-aware ADI scanner. Header is not a QSO. Preserve record bytes."""
    text=data.decode('utf-8-sig',errors='strict');pos=0;start=None;fields={};seen=False
    while match:=_TAG.search(text,pos):
        tag=match[1].upper();pos=match.end()+int(match[2] or 0)
        if pos>len(text):raise ValueError('ADIF: незавершённое поле '+tag)
        if match[2] is not None:
            if start is None:start=match.start()
            fields[tag]=text[match.end():pos].strip()
        elif tag=='EOH':
            if seen:raise ValueError('ADIF: заголовок после QSO')
            fields={};start=None
        elif tag=='EOR':
            if start is None or not fields.get('CALL'):raise ValueError('ADIF: запись без CALL')
            yield fields,text[start:pos].encode('utf-8')
            seen=True;fields={};start=None
    if fields or '<' in text[pos:]:raise ValueError('ADIF: неполная запись, отсутствует EOR')

# External exports often use Windows encodings, a BOM or byte-counted UTF-8
# lengths. Normalize incoming records to UTF-8 with character lengths, which
# is what the journal reader uses; never rewrite existing journal bytes.
_IMPORT_ENCODINGS={'auto','utf-8-sig','cp1251','cp1252'}

def _decode_import(data,encoding):
    if encoding not in _IMPORT_ENCODINGS:raise ValueError('ADIF: неизвестная кодировка')
    if encoding!='auto':return data.decode(encoding),encoding
    if data.startswith((b'\xff\xfe',b'\xfe\xff')):return data.decode('utf-16'),'utf-16'
    try:return data.decode('utf-8-sig'),'utf-8'
    except UnicodeError:return data.decode('cp1251'),'cp1251'


def _incoming_records(text,byte_lengths=False):
    """Yield (fields, raw, problem) per record. Recover at explicit EOR.

    Never treat a tag inside a correctly length-delimited value as a record
    boundary. On a broken length, recovery is best effort at the next EOR.
    """
    pos=0;start=None;fields={};fixes=[];byte_style=False
    eor=re.compile(r'<EOR\s*>',re.I);trailing_space=re.compile(r'\s*\Z')
    while match:=_TAG.search(text,pos):
        tag=match[1].upper();value_start=match.end();length=match[2]
        if length is None:
            pos=value_start
            if tag=='EOH':
                if 'CALL' in fields:yield {},b'','incomplete'
                fields={};start=None;fixes=[];byte_style=False
            elif tag=='EOR':
                if start is None:yield {},b'','missing_call'
                else:
                    pieces=[];cursor=start
                    for a,b,v in fixes:pieces.extend((text[cursor:a],v));cursor=b
                    pieces.append(text[cursor:pos])
                    yield fields,''.join(pieces).encode('utf-8'),None
                fields={};start=None;fixes=[];byte_style=False
            continue
        if start is None:start=match.start()
        count=int(length);end=value_start+count
        # When UTF-8 length is written in bytes, prefer the byte endpoint only
        # if it actually ends at a tag/EOF and the character endpoint does not.
        def boundary(i):
            if i>len(text):return False
            while i<len(text) and text[i].isspace():i+=1
            return i==len(text) or _TAG.match(text,i) is not None
        if byte_lengths and count:
            # At most count characters; no unbounded scan beyond the field.
            sample=text[value_start:min(end,len(text))]
            if not sample.isascii():
                raw_bytes=sample.encode('utf-8')
                if len(raw_bytes)>=count:
                    try:alternate=value_start+len(raw_bytes[:count].decode('utf-8'))
                    except UnicodeError:alternate=-1
                    if alternate>=value_start and alternate<end and boundary(alternate):
                        # When both endpoints are plausible, use the convention
                        # established by preceding unambiguous fields. A final
                        # EOR consumed by the character count is also evidence.
                        char_boundary=boundary(end)
                        marker=_TAG.match(text,alternate)
                        following=_TAG.match(text,end) if end<=len(text) else None
                        swallowed_eor=bool(marker and marker[1].upper()=='EOR' and (trailing_space.match(text,min(end,len(text))) is not None or (following and following[1].upper()=='CALL')))
                        if not char_boundary or byte_style or swallowed_eor:
                            if not char_boundary:byte_style=True
                            end=alternate;fixes.append((match.start(2),match.end(2),str(end-value_start)))
        if end>len(text) or (not boundary(end) and eor.search(text,value_start,end)):
            # A broken field must not poison the next complete QSO.
            marker=eor.search(text,value_start)
            yield {},b'','broken_length'
            if marker is None:return
            pos=marker.end();fields={};start=None;fixes=[];byte_style=False;continue
        # An obvious second CALL before EOR is a common missing-EOR export.
        if tag=='CALL' and 'CALL' in fields:
            yield {},b'','incomplete';start=match.start();fields={};fixes=[];byte_style=False
        fields[tag]=text[value_start:end].strip();pos=end
    if start is not None or '<' in text[pos:]:yield {},b'','incomplete'


def _import_problem(f):
    call=f.get('CALL','').strip().upper()
    if not call or not re.fullmatch(r'[A-Z0-9/]{1,32}',call):return 'missing_call'
    day=f.get('QSO_DATE','');clock=f.get('TIME_ON','')
    if not re.fullmatch(r'\d{8}',day) or not re.fullmatch(r'\d{4}(?:\d{2})?',clock):return 'date_time'
    try:dt.datetime.strptime(day+clock.ljust(6,'0'),'%Y%m%d%H%M%S')
    except ValueError:return 'date_time'
    if not (f.get('MODE') or f.get('SUBMODE')):return 'mode'
    if _import_key(f) is None:return 'band_freq'
    return None

_IMPORT_REASONS={'missing_call':'CALL','date_time':'QSO_DATE / TIME_ON','mode':'MODE / SUBMODE','band_freq':'BAND / FREQ','broken_length':'ADIF length','incomplete':'EOR'}

def _import_key(f):
    """Conservative exact QSO identity; no fuzzy time/frequency guessing."""
    call=f.get('CALL','').strip().upper();day=f.get('QSO_DATE','');clock=f.get('TIME_ON','')
    band=f.get('BAND','').upper();mode=(f.get('SUBMODE') or f.get('MODE','')).upper()
    if mode in ('USB','LSB'):mode='SSB'
    if not band and f.get('FREQ'):
        try:
            hz=round(float(f['FREQ'])*1e6)
            if hz>0:band=next((b.upper() for lo,hi,b in BANDS if lo<=hz<=hi),f'FREQ:{hz}')
        except (ValueError,OverflowError):pass
    if not(call and band and mode and re.fullmatch(r'\d{8}',day) and re.fullmatch(r'\d{4}(?:\d{2})?',clock)):return None
    if len(clock)==4:clock+='00'
    try:dt.datetime.strptime(day+clock,'%Y%m%d%H%M%S')
    except ValueError:return None
    station=(f.get('STATION_CALLSIGN') or f.get('OPERATOR') or '').strip().upper()
    return call,day,clock,band,mode,station

def _bounded_read(path):
    with path.open('rb') as f:
        data=f.read(_IMPORT_LIMIT+1)
    if len(data)>_IMPORT_LIMIT:raise ValueError('ADIF: файл превышает 64 МиБ')
    return data

def _existing_journal(original, cleanup=False):
    """Strictly validate existing data, then remove only exact-identity rows.
    Retain the first QSO, including all its fields; preserve untouched bytes.
    Never discard an unkeyed row or guess a missing time/mode.
    """
    try:
        parsed=list(_import_records(original))
    except UnicodeError as e:
        raise ValueError('ADIF: текущий журнал не ASCII/UTF-8; операция отменена') from e
    keys=set();removed=0;conflicts=0
    if not cleanup:
        return original,{k for f,_ in parsed if (k:=_import_key(f)) is not None},0,0
    rows=list(_records(io.StringIO(original.decode('utf-8'),newline=''),''))
    if len(rows)!=len(parsed) or any(dict(row)!=f for row,(f,_) in zip(rows,parsed)):
        raise ValueError('ADIF: границы записей не совпадают; удаление отменено')
    first={};chunks=[];cursor=0
    for row in rows:
        k=_import_key(row)
        if k is None:continue
        if k not in first:
            first[k]=row;keys.add(k);continue
        raw=original[row.offset:row.offset+row.length]
        if row.offset<cursor or hashlib.sha256(raw).digest()!=row.digest:
            raise ValueError('ADIF: не удалось проверить границы записи; удаление отменено')
        chunks.append(original[cursor:row.offset]);cursor=row.offset+row.length;removed+=1
        conflicts+=dict(first[k])!=dict(row)
    if not removed:return original,keys,0,0
    chunks.append(original[cursor:]);return b''.join(chunks),keys,removed,conflicts


def _read_current(dest):
    try:
        with dest.open('rb') as f:
            st=os.fstat(f.fileno());before=_version(st);original=f.read(_IMPORT_LIMIT+1);mode=st.st_mode&0o777
    except FileNotFoundError:before=None;original=b'';mode=0o600
    if len(original)>_IMPORT_LIMIT:raise ValueError('ADIF: текущий журнал превышает 64 МиБ')
    return before,original,mode


def _commit_journal(dest,before,original,data,mode,operation):
    """Stage, fsync, backup, then compare and atomically replace under lock."""
    if len(data)>_IMPORT_LIMIT:raise ValueError('ADIF: итоговый журнал превышает 64 МиБ')
    temporary=backup_tmp=None;backup=None
    try:
        def stage(content):
            path=None
            try:
                with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as out:
                    path=Path(out.name);out.write(content);out.flush();os.fsync(out.fileno())
                path.chmod(mode);return path
            except BaseException:
                if path:path.unlink(missing_ok=True)
                raise
        temporary=stage(data)
        if before is not None:backup_tmp=stage(original)
        with log_lock(dest,timeout=.5):
            try:current=_version(dest.stat())
            except FileNotFoundError:current=None
            if current!=before:return False,None
            if backup_tmp is not None:
                backup=dest.with_name(dest.stem+'.before-'+operation+'-'+time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]+dest.suffix)
                os.replace(backup_tmp,backup)
            os.replace(temporary,dest)
            return True,str(backup) if backup else None
    finally:
        for path in (temporary,backup_tmp):
            if path:path.unlink(missing_ok=True)


def remove_duplicates(destination):
    """Manual cleanup of the configured log; keep first and exact backup."""
    dest=Path(destination).expanduser().resolve()
    for _ in range(3):
        before,original,mode=_read_current(dest)
        data,_,removed,conflicts=_existing_journal(original,True)
        if not removed:return dict(removed=0,conflicts=0,backup=None)
        ok,backup=_commit_journal(dest,before,original,data,mode,'dedup')
        if ok:return dict(removed=removed,conflicts=conflicts,backup=backup)
    raise ValueError('ADIF: журнал изменяется; повторите в RX')


def import_adif(destination,source,encoding='auto',cleanup_existing=False):
    """Merge unique incoming records; optionally deduplicate current journal.
    Invalid incoming rows are skipped; original bytes backed up before changes.
    """
    dest=Path(destination).expanduser().resolve();src=Path(source).expanduser().resolve(strict=True)
    if dest==src or (dest.exists() and os.path.samefile(dest,src)):raise ValueError('ADIF: нельзя импортировать журнал в самого себя')
    try:text,detected=_decode_import(_bounded_read(src),encoding)
    except UnicodeError as e:raise ValueError('ADIF: не удалось прочитать кодировку файла; выберите другую кодировку') from e
    incoming=[];reasons=Counter()
    for fields,raw,error in _incoming_records(text,detected in ('utf-8','utf-8-sig')):
        error=error or _import_problem(fields)
        if error:reasons[error]+=1
        else:incoming.append((fields,raw))
    skipped=sum(reasons.values());details={_IMPORT_REASONS[k]:v for k,v in reasons.items()}
    if not incoming:
        raise ValueError('ADIF: нет пригодных QSO; пропущено: '+str(skipped)+((' ('+', '.join(f'{k}: {v}' for k,v in details.items())+')') if details else ''))
    report=dict(skipped=skipped,reasons=details,encoding=detected)
    dest.parent.mkdir(parents=True,exist_ok=True)
    for _ in range(3):
        before,original,mode=_read_current(dest)
        base,keys,removed,conflicts=_existing_journal(original,cleanup_existing)
        added=[];duplicates=0
        for f,raw in incoming:
            k=_import_key(f)
            if k in keys:duplicates+=1;continue
            keys.add(k);added.append(raw)
        result=dict(imported=len(added),duplicates=duplicates,removed=removed,conflicts=conflicts,**report)
        if not added and not removed:return dict(backup=None,**result)
        data=(base or _IMPORT_HEADER)+b'\n'+b'\n'.join(added)+b'\n' if added else base
        ok,backup=_commit_journal(dest,before,original,data,mode,'import')
        if ok:return dict(backup=backup,**result)
    raise ValueError('ADIF: журнал изменяется во время импорта; повторите в RX')
