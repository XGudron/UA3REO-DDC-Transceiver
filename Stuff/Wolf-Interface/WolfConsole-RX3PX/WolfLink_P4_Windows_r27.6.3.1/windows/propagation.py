"""Optional offline station analysis. No network, Qt, CAT or audio access."""
import math, time

FEATURES=('map','tracker','rank')

def options(p):
    def enabled(k,default):return str(p.value('pro_'+k,int(default))).lower() in ('1','true')
    return dict(enabled=enabled('enabled',True),**{k:enabled(k,False) for k in FEATURES})

def legacy_enabled(p):
    return str(p.value('pro_workspace','classic')) not in ('classic','station') or str(p.value('pro_color','source'))=='worked'

def solar(t):
    # Low precision apparent solar position (Julian centuries, equation of time).
    T=(t/86400+2440587.5-2451545)/36525
    L=(280.46646+T*(36000.76983+T*.0003032))%360
    M=math.radians((357.52911+T*(35999.05029-.0001537*T))%360)
    ecc=.016708634-T*(.000042037+.0000001267*T)
    C=math.sin(M)*(1.914602-T*(.004817+.000014*T))+math.sin(2*M)*(.019993-.000101*T)+math.sin(3*M)*.000289
    omega=math.radians(125.04-1934.136*T)
    lam=math.radians(L+C-.00569-.00478*math.sin(omega))
    eps=math.radians(23.439291-.0130042*T+.00256*math.cos(omega))
    dec=math.asin(math.sin(eps)*math.sin(lam));y=math.tan(eps/2)**2;l=math.radians(L)
    eq=4*math.degrees(y*math.sin(2*l)-2*ecc*math.sin(M)+4*ecc*y*math.sin(M)*math.cos(2*l)-.5*y*y*math.sin(4*l)-1.25*ecc*ecc*math.sin(2*M))
    lon=(180-(t%86400)/240-eq/4+180)%360-180
    return math.degrees(dec),lon

def twilight(t,cancel=None):
    """Two-degree cell bands; civil twilight 0 to -6 degrees, night below -6."""
    lat,lon=solar(t);d=math.radians(lat);threshold=math.sin(math.radians(-6));night=[];gray=[]
    cs=[math.cos(math.radians(x+1-180-lon)) for x in range(0,360,2)]
    for y in range(0,180,2):
        if cancel:cancel()
        p=math.radians(89-y);a=math.sin(p)*math.sin(d);b=math.cos(p)*math.cos(d)
        last=0;start=0
        for i,c in enumerate(cs+[2.]):
            v=a+b*c;kind=0 if i==180 or v>=0 else 1 if v>=threshold else 2
            if kind!=last:
                if last:(gray if last==1 else night).append([start*2,y,(i-start)*2])
                start=i;last=kind
    return dict(sun=[round(lat,3),round(lon,3)],night=night,gray=gray,utc=int(t))

def station_data(idx,rows,grid,flags,now,cancel,solar_data=None):
    # Lazy import avoids circular import; all work happens in the existing worker.
    from professional import grid_xy,callkey,path_metrics
    from worked import band_of
    result={};map_on,tracker,rank=flags
    if tracker:
        from logbook import BANDS
        worked={b.upper():0 for _,_,b in BANDS};confirmed=worked.copy()
        for pairs,counts in ((idx.entity_bands,worked),(idx.confirmed_bands,confirmed)):
            for i,(_,band) in enumerate(pairs):
                if i%256==0:cancel()
                if band in counts:counts[band]+=1
        result['tracker']=dict(available=idx.available,qsos=idx.qsos,entities=len(idx.entities),unresolved=idx.unresolved,confirmed=len(idx.confirmed),confirmed_unresolved=idx.confirmed_unresolved,mixed=len(idx.key_types)>1,bands=[dict(band=b,worked=worked[b.upper()],confirmed=confirmed[b.upper()]) for _,_,b in BANDS],status=idx.status)
    if not (map_on or rank):return result
    home=grid_xy(grid);marks=[];candidates=[];seen=set();mapseen=set()
    # Latest first, max 5000 already capped by caller. No extra network requests.
    for i,r in enumerate(sorted(rows,key=lambda x:-(x.get('utc') or 0))[:1500]):
        if i%64==0:
            cancel()
            if i:time.sleep(.001)
        if not rank and len(marks)>=120:break
        call=callkey(r.get('call'));hz=r.get('hz',0)
        if not call or not isinstance(hz,int) or not 0<hz<=99999999999 or r.get('source')=='Short-Wave':continue
        age=max(0,now-r['utc']) if r.get('utc') else None
        if age is not None and age>3600:continue
        is_psk=r.get('source')=='PSKReporter'
        band=band_of(hz)
        if not band:continue
        key=(call,band,r.get('mode','-'))
        if key in seen and not is_psk:continue
        seen.add(key)
        detail=idx.annotate(r,grid) if rank or map_on else {}
        row=dict(call=call,hz=hz,band=band,mode=str(r.get('mode','-'))[:12],source=str(r.get('source',''))[:40],utc=r.get('utc') or 0,worked=detail.get('worked','unknown'),country=detail.get('country',''),grid=detail.get('grid',''),km=detail.get('km'),bearing=detail.get('bearing'))
        if rank and not is_psk:
            # Priority by journal novelty, not guessed RF strength.
            priority={'new_dxcc':4,'new_band':3,'new_call':2,'unknown':1,'worked_call':0,'worked':0}.get(row['worked'],0)
            if priority>0:candidates.append((priority,row))
        if map_on and len(marks)<120:
            country=idx.countries.find(call);xy=grid_xy(detail.get('grid'))
            if xy is None and country:xy=country['xy']
            if xy is not None and (call,band) not in mapseen:
                mapseen.add((call,band));marks.append(dict(row,lat=xy[0],lon=xy[1],location=detail.get('location',''),tune=not is_psk))
            # PSK receiver locator is independent evidence, not the sender frequency target.
            rx=callkey(r.get('receiver'));rg=r.get('receiver_grid','');xy=grid_xy(rg)
            if is_psk and rx and xy and (rx,band,'rx') not in mapseen and len(marks)<120:
                mapseen.add((rx,band,'rx'));metrics=path_metrics(home,xy);marks.append(dict(row,call=rx,grid=rg,lat=xy[0],lon=xy[1],location='PSK receiver locator',tune=False,worked='unknown',country='',km=metrics.get('km'),bearing=metrics.get('bearing')))
    if map_on:result['map']=dict(home=home,marks=marks,**(solar_data if solar_data is not None else twilight(int(now//60)*60,cancel)))
    if rank:result['rank']=[r for _,r in sorted(candidates,key=lambda x:(-x[0],-x[1]['utc'],x[1]['call']))[:30]]
    cancel();return result
