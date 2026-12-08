"""r26.4 read-only DX intelligence and validated cosmetic workspaces."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json, math, re, time, threading
from bisect import bisect_left, bisect_right
from logbook import _records, DEFAULT_PATH, BANDS
from worked import band_of
from propagation import options, legacy_enabled, station_data, FEATURES, twilight

# Fixed radio core; keep the old profile schema for migration.
FIXED_PANELS=('overview','audioPlot','groups','stationPanel')
FLEX_PANELS=('webSkimmers','dxPanel','proContest')
PANELS=FIXED_PANELS+FLEX_PANELS
WORKSPACES={name:list(PANELS) for name in ('classic','dx','digital','station','contest')}
WORKSPACES['contest']=list(FIXED_PANELS)+['proContest','webSkimmers','dxPanel']
HALF={name:[] for name in WORKSPACES}

def validate_profile(name, value):
    if name not in WORKSPACES:raise ValueError('workspace')
    if not isinstance(value,dict):value={}
    order=value.get('order');half=value.get('half')
    if isinstance(order,list):order=[x for x in order if x!='proActivity']
    if not isinstance(order,list) or len(order)!=len(PANELS) or not all(isinstance(x,str) for x in order) or set(order)!=set(PANELS):order=WORKSPACES[name].copy()
    if not isinstance(half,list):half=HALF[name].copy()
    return dict(order=list(FIXED_PANELS)+[x for x in order if x in FLEX_PANELS],half=[x for x in FLEX_PANELS if x in half])

def pro_prefs(p):
    name=str(p.value('pro_workspace','classic'))
    if name not in WORKSPACES:name='classic'
    try:profiles=json.loads(str(p.value('pro_layouts','{}')))
    except (ValueError,TypeError):profiles={}
    if not isinstance(profiles,dict):profiles={}
    color=str(p.value('pro_color','source'))
    return dict(features=options(p),workspace=name,profiles={k:validate_profile(k,profiles.get(k)) for k in WORKSPACES},color=color if color in ('source','worked') else 'source')

def save_pro(p,key,value):
    data=pro_prefs(p)
    if key=='workspace' and value in WORKSPACES:p.setValue('pro_workspace',value)
    elif key=='color' and value in ('source','worked'):p.setValue('pro_color',value)
    elif key in ('enabled',*FEATURES) and value in ('0','1'):p.setValue('pro_'+key,int(value))
    elif key=='layout':
        if len(value)>4096:return False
        try:
            v=json.loads(value);name=v['workspace'];profile=validate_profile(name,v['profile'])
        except (ValueError,TypeError,KeyError):return False
        data['profiles'][name]=profile;p.setValue('pro_layouts',json.dumps(data['profiles']))
    else:return False
    return True

def grid_xy(grid):
    g=str(grid).upper()
    if not re.fullmatch(r'[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2}(?:[A-X]{2})?)?)?',g):return None
    lon=(ord(g[0])-65)*20-180+int(g[2])*2;lat=(ord(g[1])-65)*10-90+int(g[3])
    dx,dy=2.,1.
    for i,base in ((4,24),(6,10),(8,24)):
        if len(g)<i+2:break
        dx/=base;dy/=base
        lon+=(ord(g[i])-65 if base==24 else int(g[i]))*dx
        lat+=(ord(g[i+1])-65 if base==24 else int(g[i+1]))*dy
    return lat+dy/2,lon+dx/2

def path_metrics(a,b):
    if a is None or b is None:return {}
    p,q=math.radians(a[0]),math.radians(b[0]);dl=math.radians(b[1]-a[1]);v=math.sin((q-p)/2)**2+math.cos(p)*math.cos(q)*math.sin(dl/2)**2
    km=round(12742*math.asin(math.sqrt(min(1,max(0,v)))))
    result={'km':km}
    if km:result['bearing']=round(math.degrees(math.atan2(math.sin(dl)*math.cos(q),math.cos(p)*math.sin(q)-math.sin(p)*math.cos(q)*math.cos(dl)))%360)%360
    return result

def dxcc_id(v):
    s=str(v or '').strip();return 'dxcc:'+str(int(s)) if re.fullmatch(r'[0-9]{1,3}',s) and 0<int(s)<=999 else ''

def callkey(s):
    s=str(s or '').strip().upper();return s if re.fullmatch(r'[A-Z0-9][A-Z0-9/-]{1,23}',s) and any(x.isdigit() for x in s) and any(x.isalpha() for x in s) else ''

class IndexCancelled(RuntimeError):pass

def checkpoint(cancel):
    if cancel is not None and cancel.is_set():raise IndexCancelled()

class Countries:
    def __init__(self):self.exact={};self.prefix={};self.count=0
    @classmethod
    def read(cls,path,cancel=None):
        obj=cls();entity=None;aliases=[]
        def finish():
            if not entity:return
            for token in ','.join(aliases).replace(';',',').split(','):
                token=token.strip();exact=token.startswith('=');name=re.split(r'[\[({<~]',token.lstrip('='),maxsplit=1)[0].strip().upper()
                if not re.fullmatch(r'[A-Z0-9/]+',name):continue
                if exact and name.startswith('VERSION'):continue
                row=dict(entity);pos=re.search(r'<(-?[\d.]+)/(-?[\d.]+)>',token)
                if pos:
                    try:row['xy']=(float(pos[1]),-float(pos[2]))
                    except ValueError:pass
                (obj.exact if exact else obj.prefix)[name]=row
            obj.count+=1
        path=Path(path).expanduser()
        if path.stat().st_size>32*1024*1024:raise ValueError('CTY.DAT exceeds 32 MiB')
        with path.open(encoding='ascii',errors='replace') as f:
            for n,line in enumerate(f):
                if n%128==0:checkpoint(cancel)
                if not line.strip():continue
                parts=line.rstrip().split(':')
                if len(parts)>=9 and not line[0].isspace():
                    finish();aliases=[];entity=None
                    try:
                        name=parts[0].strip();primary=parts[7].strip().upper();lat,lon=float(parts[4]),-float(parts[5])
                        if primary.startswith('*') or not primary or not (-90<=lat<=90 and -180<=lon<=180):continue
                        entity=dict(key='cty:'+primary,country=name,xy=(lat,lon));aliases=[primary]
                    except ValueError:continue
                elif entity:aliases.append(line.strip())
            finish()
        if not obj.count:raise ValueError('CTY.DAT: no entities')
        return obj
    def find(self,call):
        if call in self.exact:return self.exact[call]
        if '/' in call:
            # Unresolved portable/mobile calls must not inherit a false DXCC.
            return None
        for i in range(len(call),0,-1):
            if call[:i] in self.prefix:return self.prefix[call[:i]]
        return None

class JournalIndex:
    def __init__(self):
        self.calls={};self.entities=set();self.entity_bands=set();self.mapping={};self.qsos=0;self.today=0;self.hour=0;self.recent=[];self.unresolved=0;self.available=False;self.status='ADIF не прочитан';self.country_status='CTY.DAT не выбран';self.countries=Countries();self.key_types=set();self.timestamps=[];self.cty_entities=set();self.cty_bands=set();self.cty_unresolved=0;self.numeric_entities=set();self.numeric_bands=set();self.numeric_unresolved=0;self.confirmed=set();self.confirmed_bands=set();self.confirmed_unresolved=0
    @classmethod
    def read(cls,path,cty_path,now,cancel=None,tracker=False):
        import datetime as dt
        self=cls()
        if cty_path:
            try:self.countries=Countries.read(cty_path,cancel);self.country_status=f'CTY.DAT · {self.countries.count} entities'
            except (OSError,ValueError) as e:self.country_status='CTY.DAT: '+str(e)[:150]
        fields={'CALL','BAND','FREQ','MODE','SUBMODE','QSO_DATE','TIME_ON','QSO_COMPLETE','DXCC','COUNTRY','GRIDSQUARE'}
        if tracker:fields.update(('QSL_RCVD','LOTW_QSL_RCVD','EQSL_QSL_RCVD'))
        try:
            path=Path(path).expanduser()
            if path.stat().st_size>64*1024*1024:raise ValueError('индекс ADIF: файл превышает 64 МиБ')
            with path.open(encoding='utf-8',errors='surrogateescape',newline='') as f:
                for n,r in enumerate(_records(f,'',identity=False,fields_filter=fields)):
                    if n%128==0:
                        checkpoint(cancel)
                        if cancel is not None:time.sleep(.001)
                    call=callkey(r.get('CALL'));band=r.get('BAND','').upper();mode=r.get('SUBMODE') or r.get('MODE','')
                    if not call or r.get('QSO_COMPLETE','Y').upper() not in ('','Y'):continue
                    if not band:
                        try:band=band_of(round(float(r.get('FREQ',''))*1e6))
                        except (ValueError,OverflowError):pass
                    country=self.countries.find(call);key=dxcc_id(r.get('DXCC'));cty=country['key'] if country else ''
                    if key and cty:self.mapping.setdefault(cty,set()).add(key)
                    if cty:self.cty_entities.add(cty);self.cty_bands.add((cty,band))
                    else:self.cty_unresolved+=1
                    if key:self.numeric_entities.add(key);self.numeric_bands.add((key,band))
                    else:self.numeric_unresolved+=1
                    entry=self.calls.setdefault(call,dict(bands=set(),keys=set(),country='',grid=''))
                    if band:entry['bands'].add(band)
                    if key or cty:entry['keys'].add(key or cty)
                    if r.get('COUNTRY'):entry['country']=r['COUNTRY'][:100]
                    if grid_xy(r.get('GRIDSQUARE')):entry['grid']=r['GRIDSQUARE'].upper()
                    if key or cty:self.entities.add(key or cty);self.entity_bands.add((key or cty,band))
                    else:self.unresolved+=1
                    if tracker and any(r.get(f,'').upper()=='Y' for f in ('QSL_RCVD','LOTW_QSL_RCVD','EQSL_QSL_RCVD')):
                        if key or cty:self.confirmed.add(key or cty);self.confirmed_bands.add((key or cty,band))
                        else:self.confirmed_unresolved+=1
                    self.qsos+=1
                    try:
                        t=dt.datetime.strptime(r.get('QSO_DATE','')+r.get('TIME_ON','').ljust(6,'0'),'%Y%m%d%H%M%S').replace(tzinfo=dt.timezone.utc).timestamp()
                        if t>=now-172800:self.timestamps.append(t)
                        item=(t,call,band,mode)
                        self.recent.append(item);self.recent=sorted(self.recent,reverse=True)[:8]
                    except (ValueError,OverflowError):pass
            self.available=True;self.status=f'ADIF · {self.qsos} QSO'
        except FileNotFoundError:self.status='ADIF: файл не найден'
        except (OSError,ValueError) as e:self.status='ADIF: '+str(e)[:150]
        # Alias CTY keys to numeric IDs only when the user's records agree.
        def canonical(k):
            ids=self.mapping.get(k,set());return next(iter(ids)) if len(ids)==1 else k
        self.entities={canonical(k) for k in self.entities};self.entity_bands={(canonical(k),b) for k,b in self.entity_bands};self.key_types={k.split(':')[0] for k in self.entities}
        self.confirmed={canonical(k) for k in self.confirmed};self.confirmed_bands={(canonical(k),b) for k,b in self.confirmed_bands}
        self.timestamps.sort();self.refresh_time(now)
        return self
    def refresh_time(self,now):
        n=bisect_right(self.timestamps,now)
        self.today=n-bisect_left(self.timestamps,int(now//86400)*86400)
        self.hour=n-bisect_right(self.timestamps,now-3600)
    def annotate(self,r,mygrid):
        call=callkey(r.get('call'));band=band_of(r.get('hz',0));entry=self.calls.get(call);country=self.countries.find(call);dx=dxcc_id(r.get('sender_dxcc'));cty=country['key'] if country else ''
        keys=self.mapping.get(cty,set());key=dx or (next(iter(keys)) if len(keys)==1 else cty)
        if not key and entry and len(entry['keys'])==1:key=next(iter(entry['keys']))
        # Keep numeric IDs and CTY estimates separate. A NEW DXCC claim requires
        # complete coverage in the relevant namespace; unknown past records
        # may be the same entity, so do not mark them as new by guessing.
        entities,bands_seen=self.entities,self.entity_bands
        comparable=bool(key) and self.available and not self.unresolved and self.key_types.issubset({key.split(':')[0]}) and len(keys)<=1
        if dx and not self.numeric_unresolved and self.available:
            key=dx;entities,bands_seen=self.numeric_entities,self.numeric_bands;comparable=True
        elif cty and not self.cty_unresolved and self.available and len(keys)<=1:
            key=cty;entities,bands_seen=self.cty_entities,self.cty_bands;comparable=True
        state='unknown'
        if self.available and call:
            if entry and band in entry['bands']:state='worked'
            elif comparable and key in entities and band and (key,band) not in bands_seen and (key,'') not in bands_seen:state='new_band'
            elif comparable and key not in entities:state='new_dxcc'
            elif not entry:state='new_call'
            elif entry:state='worked_call'
        # Prefer an explicit numeric ID for display even if CTY was used to compare.
        display_dx=dx or (next(iter(keys)) if len(keys)==1 else '')
        if not display_dx and entry:
            numeric={k for k in entry['keys'] if k.startswith('dxcc:')}
            if len(numeric)==1:display_dx=next(iter(numeric))
        grid=str(r.get('grid') or '').upper();xy=grid_xy(grid);location='spot locator' if xy else ''
        if xy is None and entry and entry['grid']:grid=entry['grid'];xy=grid_xy(grid);location='ADIF locator'
        if xy is None and country:xy=country['xy'];location='CTY entity centre (approx.)'
        return dict(worked=state,country=country['country'] if country else (entry or {}).get('country',''),dxcc=display_dx.removeprefix('dxcc:') if display_dx.startswith('dxcc:') else '',entity=cty.removeprefix('cty:'),grid=grid if grid_xy(grid) else '',location=location,**path_metrics(grid_xy(mygrid),xy))

def activity(rows):
    buckets={name.upper():set() for _,_,name in BANDS}
    for r in rows:
        band=band_of(r.get('hz',0));call=callkey(r.get('call'))
        if band in buckets and call and r.get('source') not in ('Short-Wave','PSKReporter'):buckets[band].add(call)
    return [dict(band=name,hz=(lo+hi)//2,count=len(buckets[name.upper()])) for lo,hi,name in BANDS]

class ProfessionalIndex:
    """One bounded background job. Never queues work or reads ADIF on Qt thread."""
    def __init__(self):
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='wolf-pro');self.future=None;self.index=None;self.index_key=None;self.checked=0;self.last=None;self.last_config=None;self.submitted=-1e9;self.last_json=None;self.output=None;self.cancel=threading.Event();self.worker_ms=0.;self.index_ms=0.;self.station_cache=None;self.station_at=-1e9;self.station_key=None;self.solar_cache=None
    def compute(self,config,rows,visible):
        started=time.perf_counter();path,cty,grid=config[:3];flags,legacy=config[3:] if len(config)>3 else ((False,False,False),True);now=time.time();checkpoint(self.cancel)
        if not legacy and not any(flags):
            raw=json.dumps(dict(activity=activity(rows)),separators=(',',':'));checkpoint(self.cancel)
            self.index_ms=0.;self.worker_ms=(time.perf_counter()-started)*1000
            return config,raw
        needs_log=legacy or flags[1] or flags[2]
        def stamp(p):
            try:s=Path(p).expanduser().stat();return (s.st_ino,s.st_size,s.st_mtime_ns)
            except OSError:return None
        key=(path if needs_log else None,cty,stamp(path) if needs_log else None,stamp(cty) if cty else None, flags[1])
        if self.index is None or key!=self.index_key:
            idx=JournalIndex.read(path,cty,now,self.cancel,tracker=flags[1]) if needs_log else JournalIndex()
            if not needs_log and cty:
                try:idx.countries=Countries.read(cty,self.cancel)
                except (OSError,ValueError):pass
            checkpoint(self.cancel);self.index=idx;self.index_key=key;self.checked=now;self.index_ms=(time.perf_counter()-started)*1000
        idx=self.index;idx.refresh_time(now);checkpoint(self.cancel)
        result=dict(status=idx.status,country_status=idx.country_status,unresolved=idx.unresolved,available=idx.available,qsos=idx.qsos,today=idx.today,hour=idx.hour,entities=len(idx.entities),recent=idx.recent,activity=activity(rows),details={f"{r['call']}|{r['hz']}":idx.annotate(r,grid) for r in visible}) if legacy else {}
        if not legacy:result['activity']=activity(rows)
        if any(flags):
            sk=(config,key)
            if sk!=self.station_key or time.monotonic()-self.station_at>=15:
                if flags[0]:
                    minute=int(now//60)*60
                    if self.solar_cache is None or self.solar_cache['utc']!=minute:self.solar_cache=twilight(minute,lambda:checkpoint(self.cancel))
                else:self.solar_cache=None
                self.station_cache=station_data(idx,rows,grid,flags,now,lambda:checkpoint(self.cancel),self.solar_cache);self.station_key=sk;self.station_at=time.monotonic()
            result['station']=self.station_cache
        else:self.station_cache=None;self.station_key=None;self.solar_cache=None
        checkpoint(self.cancel)
        raw=json.dumps(result,ensure_ascii=False,separators=(',',':'));self.worker_ms=(time.perf_counter()-started)*1000
        return config,raw
    def update(self,prefs,rows,visible):
        o=options(prefs)
        if not o['enabled']:
            self.disable();return None
        flags=tuple(o[k] for k in FEATURES);legacy=legacy_enabled(prefs)
        # Classic/Station without extra features use only the lightweight band counts.
        config=(str(prefs.value('log_path',str(DEFAULT_PATH))),str(prefs.value('pro_cty_path','')),str(prefs.value('ft_grid','')),flags,legacy)
        changed=None
        if self.future and self.future.done():
            try:cfg,res=self.future.result()
            except IndexCancelled:cfg,res=None,None
            except Exception as e:cfg,res=config,json.dumps(dict(status='DX index: '+str(e)[:150]))
            self.future=None
            if cfg==config:
                self.last_config=cfg;self.output=res
        if self.last_config==config and self.output!=self.last_json and self.output is not None:
            self.last_json=self.output;changed=self.output
        now=time.monotonic()
        if self.future is None and now-self.submitted>=5:
            self.submitted=now;self.cancel.clear();self.future=self.pool.submit(self.compute,config,rows[:5000],visible[:600])
        return changed
    def pause(self):
        self.cancel.set()
    def disable(self):
        self.pause();self.last_config=None;self.output=None;self.last_json=None
        # Do not free caches concurrently with the running worker. Drop them only after exit.
        if self.future is None or self.future.done():
            self.future=None;self.index=None;self.index_key=None;self.station_cache=None;self.station_key=None;self.solar_cache=None
    def reset_delivery(self):
        self.last_json=None
    def close(self):self.pause();self.pool.shutdown(wait=False,cancel_futures=True)
