"""16 kHz audio transmission and streaming SSTV reception, independent of USB I/Q."""
import numpy as np
from sstv_modes import MODES
from language import tr

RATE=16000
MS=16
AVT_BIT=9.7646

def header(m):
    if m.header=='none':
        return [(1200,30)]
    if m.header=='nvis':
        word=(0b101101010101<<12)|(m.code<<6)|(21^m.code)
        return [(1900,300),(2100,100),(1900,22)]+[(1900 if word&(1<<i) else 2100,22) for i in reversed(range(24))]
    count=16 if m.header=='vis16' else 8
    tones=[(1900,300),(1200,10),(1900,300),(1200,30)]+[
        (1100 if m.wire&(1<<i) else 1300,30) for i in range(count)]+[(1200,30)]
    if m.avt>=0:
        tones*=3
        low,high=(1700,2100) if m.black==1700 else (1600,2200)
        for counter in range(32):
            data=m.avt<<5|counter
            word=data<<8|(data^255)
            tones.append((1900,AVT_BIT))
            tones.extend((high if word&(1<<i) else low,AVT_BIT) for i in reversed(range(16)))
        tones.append((1900,.305))
    elif m.prefix=='scottie':
        tones.append((1200,9))
    elif m.prefix=='fax':
        tones.extend([(1500,2.048),(2300,2.048)]*1220+[(1200,5.12),(2300,262.144)]*20)
    return tones

def encode_sstv(rgb,key,cancel=None):
    m=MODES[str(key)]
    if rgb.shape!=(m.height,m.width,3):
        raise ValueError(f'{m.label} · {m.width} × {m.height}')
    output=bytearray()
    position=phase=0.
    def emit(sequence):
        nonlocal phase,position
        parts=[]
        for f,dt in sequence:
            end=position+dt*MS
            n=round(end)-round(position)
            position=end
            parts.append(np.full(n,f) if np.isscalar(f) else f[np.arange(n)*len(f)//n])
        angles=np.cumsum(np.concatenate(parts))*(2*np.pi/RATE)+phase
        output.extend((np.sin(angles)*22000).astype('<i2').tobytes())
        phase=angles[-1]%(2*np.pi)
    emit(header(m))
    for group in range(0,m.height,m.stride):
        if cancel is not None and cancel.is_set():
            raise InterruptedError()
        y=m.raster(group)
        r,g,b=rgb[y:y+m.stride].astype(float).transpose(2,0,1)
        lum=.299*r+.587*g+.114*b
        channels=dict(R=r[0],G=g[0],B=b[0],monoR=r[0],monoB=b[0],Y=lum[0],Y2=lum[-1],
            Cr=128+(r-lum).mean(axis=0)/1.402,Cb=128+(b-lum).mean(axis=0)/1.772)
        channels['alternate']=channels['Cb' if group%2 else 'Cr']
        tones=dict(sync=m.sync,black=m.black,white=m.white,mid=(m.black+m.white)/2,parity=m.white if group%2 else m.black)
        sequence=[]
        for ch,dt in m.steps:
            if ch in channels:
                freq=m.black+np.clip(channels[ch],0,255)*((m.white-m.black)/255)
                tones['last']=freq[-1]
            else:
                freq=tones[ch]
            sequence.append((freq,dt))
        emit(sequence)
    return bytes(output)

def demodulate(pcm):
    x=np.pad(pcm,(96,96),mode='reflect')
    f=np.fft.rfftfreq(len(x),1/RATE)
    spectrum=np.fft.rfft(x)*np.clip((f-650)/300,0,1)*np.clip((3050-f)/400,0,1)
    z=np.zeros(len(x),complex)
    z[:len(spectrum)]=spectrum
    z=np.fft.ifft(z)
    hz=np.angle(z[1:]*np.conj(z[:-1]))*(RATE/(2*np.pi))
    return np.convolve(hz,[.25,.5,.25],mode='same')[95:95+len(pcm)].astype(np.float32)

def symbols(data,start,bit,count):
    pos=(np.arange(count)[:,None]+np.array([.32,.42,.52,.62,.7]))*bit
    return np.median(data[(start+pos).astype(int)],axis=1)

def read_byte(tones):
    bits=tones<1200
    if np.any(abs(tones-np.where(bits,1100,1300))>85):
        return -1
    return sum(int(v)<<i for i,v in enumerate(bits))

def find_header(data,after=0):
    # Work in short bins, then locate the leader transition at the audio sample rate.
    coarse=np.median(data[:len(data)//32*32].reshape(-1,32),axis=1)
    if len(coarse)<60:
        return
    for narrow in (False,True):
        leader,target=(2100,1900) if narrow else (1900,1200)
        candidates=np.flatnonzero((abs(coarse[:-3]-leader)<150)&(abs(coarse[3:]-target)<145)
            &(coarse[:-3]-coarse[3:]>(125 if narrow else 420)))
        for k in candidates:
            if k<24 or k*32<after-128:
                continue
            before=coarse[k-24:k-3]
            offset=float(np.median(before))-leader
            if abs(offset)>150 or np.mean(abs(before-leader-offset)<70)<.72:
                continue
            edges=np.flatnonzero(data[k*32:(k+4)*32]<(target+leader)/2+offset)
            if not len(edges):
                continue
            start=k*32+int(edges[0])
            bit=(22 if narrow else 30)*MS
            count=25 if narrow else 10
            if start+count*bit>len(data):
                continue
            tones=symbols(data,start,bit,count)-offset
            if abs(tones[0]-target)>62:
                continue
            if narrow:
                bits=tones[1:]<2000
                if np.any(abs(tones[1:]-np.where(bits,1900,2100))>74):
                    continue
                word=0
                for v in bits:
                    word=word*2+int(v)
                code=(word>>6)&63
                if word>>12!=0b101101010101 or word&63!=code^21:
                    continue
                kind='nvis'
            else:
                code=read_byte(tones[1:9])
                kind='vis'
                if code==0x23:
                    count=18
                    if start+count*bit>len(data):
                        continue
                    tones=symbols(data,start,bit,count)-offset
                    second=read_byte(tones[9:17])
                    if second<0:
                        continue
                    kind,code='vis16',code+(second<<8)
                if code<0 or abs(tones[-1]-1200)>65:
                    continue
            return kind,code,round(start+count*bit),offset

def pulses(data,tone,tolerance=80):
    if len(data)<8:
        return []
    avg=np.mean(data[:len(data)//8*8].reshape(-1,8),axis=1)
    edges=np.flatnonzero(np.diff(np.r_[False,abs(avg-tone)<tolerance,False])).reshape(-1,2)
    return [(int(a*8),int((b-a)*8)) for a,b in edges if b-a>=5]

LOOKUP={}
for key,mode in MODES.items():
    LOOKUP.setdefault((mode.header,mode.wire),[]).append(key)
LOOKUP['vis',0x86]=['6']  # Historical MMSSTV B/W 12 parity.

class SSTVReceiver:
    def __init__(self,selection='auto'):
        self.selection=selection
        self.mode=None
        self.row=0
        self.sequence=0
        self.image=None
        self.buf=np.empty(0,np.float32)
        self.search_at=self.checked=0
        self.offset=0.
        self.pending=[]
        self.partial=False
        self.uncertain=""
        self.confirmed=False
        self.missing_sync=0.
        self.status=tr('Ожидание заголовка SSTV')

    def begin(self,m,start,partial=False):
        self.mode=m
        self.image=np.zeros((m.height,m.width,3),np.uint8)
        self.buf=self.buf[start:]
        self.sequence+=1
        self.row=0
        self.partial=partial
        self.confirmed=not partial
        self.missing_sync=0.
        self.uncertain=""
        self.monitor=np.empty(0,np.float32)
        self.frac=0.
        self.pending=[]
        self.chroma={}
        self.layout=[]
        pos=0.
        for ch,dt in m.steps:
            if ch in ('R','G','B','monoR','monoB','Y','Y2','Cr','Cb','alternate'):
                self.layout.append((ch,(pos+(np.arange(m.width)+.5)*dt/m.width)*MS))
            if ch=='parity':
                self.parity_pos=int((pos+dt*.5)*MS)
            pos+=dt
        self.status=m.label

    def line_lock(self):
        manual=self.selection!='auto'
        modes=[MODES[self.selection]] if manual else MODES.values()
        cache={};matches=[]
        # Four periodic pulses, matching duration; test a small tuning offset
        # grid. Start at the oldest available line, not the last detected one.
        for m in modes:
            if not m.anchor:continue
            off,width=m.anchor;period=m.period*MS
            for delta in (0,-60,60,-120,120):
                tone=m.sync+delta
                if tone not in cache:cache[tone]=pulses(self.buf,tone,70)
                starts=[p for p,length in cache[tone] if abs(length-width*MS)<max(16,width*MS*.28)]
                if len(starts)<4:continue
                points=np.array(starts)
                for p in starts[-6:][::-1]:
                    if p-off*MS<0:continue
                    errors=[float(np.min(abs(points-(p-i*period)))) for i in (1,2,3)]
                    if max(errors)>max(18,period*.003):continue
                    first=p
                    while first-period-off*MS>=0:
                        j=int(np.argmin(abs(points-(first-period))))
                        if abs(points[j]-(first-period))>max(18,period*.003):break
                        first=points[j]
                    offset=float(np.median(self.buf[p+int(width*MS*.25):p+int(width*MS*.75)]))-m.sync
                    if abs(offset)>150:continue
                    matches.append((m,round(first-off*MS),offset,sum(errors)/period))
                    break
                else:continue
                break
        if not matches:return
        # Modes with identical colour scan timing (M1/M3, S1/S3 etc.) can
        # yield a useful partial image even when height/VIS is unknown.
        groups={}
        for item in matches:
            m=item[0];steps=tuple(('mono' if c in ('monoR','monoB','Y') and len(m.steps)==2 else c,t) for c,t in m.steps)
            sig=(m.width,steps,m.stride,m.black,m.white,m.sync)
            groups.setdefault(sig,[]).append(item)
        ranked=sorted(groups.values(),key=lambda g:min(x[3] for x in g))
        if len(ranked)>1 and min(x[3] for x in ranked[1])-min(x[3] for x in ranked[0])<.0015:
            self.status=tr('Неоднозначная синхронизация SSTV · ожидается VIS или ручной выбор')
            return
        candidates=ranked[0];m,p,offset,_=max(candidates,key=lambda x:(x[0].fields==1,x[0].height))
        self.offset=offset;self.begin(m,p,True)
        if len(candidates)>1:self.uncertain=' / '.join(x[0].label for x in candidates)
        self.status=(self.uncertain or m.label)+' · '+tr('Приём части кадра (без VIS)')

    def arm(self,found):
        kind,code,end,self.offset=found
        keys=LOOKUP.get((kind,code),[])
        choices=[MODES[k] for k in keys if self.selection=='auto' or self.selection==k]
        if not choices:
            self.status=tr('Получен другой или неизвестный протокол')+f' · {kind.upper()} 0x{code:X}'
            self.checked=end
            return False
        self.buf=self.buf[end:]
        self.pending=choices
        self.avt_cursor=0
        self.avt_end=None
        self.checked=0
        self.status=' / '.join(m.label for m in choices)
        return True

    def acquire(self):
        if not self.pending:
            found=find_header(self.buf,self.checked)
            if found:
                self.arm(found)
        if self.pending:
            self.after_header()
            return
        self.checked=max(self.checked,len(self.buf)-int(850*MS))
        if len(self.buf)>=self.search_at:
            self.line_lock()
            self.search_at=len(self.buf)+int(500*MS)
        if self.mode is None and len(self.buf)>int(6300*MS):
            trim=1000*MS
            self.buf=self.buf[trim:]
            self.search_at-=trim
            self.checked=max(0,self.checked-trim)

    def avt_word(self,p,m):
        bit=AVT_BIT*MS
        if p+17*bit>=len(self.buf):
            return
        tones=symbols(self.buf,p,bit,17)-self.offset
        if abs(tones[0]-1900)>70 or np.min(abs(tones[1:]-1900))<110:
            return
        word=0
        for high in tones[1:]>1900:
            word=word*2+int(high)
        if (word>>8)^(word&255)==255 and word>>13==m.avt:
            return (word>>8)&31

    def after_header(self):
        avt=next((m for m in self.pending if m.avt>=0),None)
        other=next((m for m in self.pending if m.avt<0),None)
        if avt:
            if len(self.buf)<190*MS:
                return
            bit=AVT_BIT*MS
            leader=self.buf[300:1900]
            repeated=abs(np.median(leader)-self.offset-1900)<55 and np.std(leader)<70
            if other and not repeated and self.avt_word(0,avt) is None:
                self.begin(other,0)
                return
            stop=len(self.buf)-round(17*bit)-10
            if self.avt_end is None:
                for pos,width in pulses(self.buf[self.avt_cursor:stop+round(bit)],1900+self.offset,60):
                    p=self.avt_cursor+pos
                    if p>stop or abs(width-bit)>bit*.3:
                        continue
                    count=self.avt_word(p,avt)
                    if count is not None:
                        self.avt_end=round(p+((32-count)*17*AVT_BIT+.305)*MS)
                        break
                self.avt_cursor=max(0,stop-round(bit))
            if self.avt_end is not None and len(self.buf)>=self.avt_end:
                self.begin(avt,self.avt_end)
            elif len(self.buf)>10*RATE:
                self.pending=[]; self.buf=self.buf[-RATE:]
            return
        if other.prefix=='fax':
            if len(self.buf)<275*MS:
                return
            if np.mean(abs(self.buf[:50]-1200-self.offset)<100)>.6:
                self.begin(other,0)
                return
            for p,width in pulses(self.buf,1200+self.offset):
                if abs(width-5.12*MS)<20 and len(self.buf)>=p+round((20*other.period+10)*MS):
                    self.begin(other,p+round(20*other.period*MS))
                    return
            if len(self.buf)>12*RATE:
                self.pending=[]; self.buf=self.buf[-RATE:]
            return
        if len(self.buf)>=15*MS:
            extra=other.prefix=='scottie' and np.median(self.buf[16:90])-self.offset<1350
            self.begin(other,9*MS if extra else 0)

    @staticmethod
    def rgb(y,channels):
        cb,cr=(channels.get(c,128.)-128 for c in ('Cb','Cr'))
        return np.clip(np.stack((y+1.402*cr,y-.344136*cb-.714136*cr,y+1.772*cb),axis=1),0,255)

    def paint(self,line):
        m=self.mode
        samples=np.arange(len(line))
        v={ch:np.clip((np.interp(points,samples,line)-m.black-self.offset)*255/(m.white-m.black),0,255)
           for ch,points in self.layout}
        y=m.raster(self.row)
        if 'R' in v:
            self.image[y]=np.stack([v[ch] for ch in 'RGB'],axis=1)
            return
        if 'alternate' in v:
            red=line[self.parity_pos]-self.offset<(m.black+m.white)/2
            self.chroma['Cr' if red else 'Cb']=v.pop('alternate')
            v.update(self.chroma)
            if not red and y and 'Cr' in v:
                self.image[y-1]=self.rgb(self.last_y,v)
            self.last_y=v['Y']
        if 'Cb' in v or 'Cr' in v:
            self.image[y]=self.rgb(v['Y'],v)
            if 'Y2' in v:
                self.image[y+1]=self.rgb(v['Y2'],v)
        else:
            self.image[y]=next(iter(v.values()))[:,None]

    def feed(self,hz):
        self.buf=np.concatenate((self.buf,hz))
        if self.mode and self.partial:
            # A header following a truncated picture must immediately begin a complete capture.
            self.monitor=np.concatenate((self.monitor,hz))[-2*RATE:]
            found=find_header(self.monitor)
            if found and any(self.selection in ('auto',k) for k in LOOKUP.get(found[:2],[])):
                self.mode=None
                self.buf=self.monitor
                self.arm(found)
        if self.mode is None:
            self.acquire()
        m=self.mode
        if m is None:
            return False
        while self.row<m.height:
            exact=self.frac+m.period*MS
            n=round(exact)
            if len(self.buf)<n:
                break
            adjust=0
            sync_found=False
            if m.anchor:
                off,width=m.anchor
                expected=round(off*MS)
                window=round(min(4,width*.65)*MS)
                left=max(0,expected-window)
                ps=pulses(self.buf[left:expected+window+round(width*MS)+8],m.sync+self.offset,100)
                edges=[left+p-expected for p,d in ps if abs(d-width*MS)<max(20,width*MS*.38)]
                if edges:
                    sync_found=True
                    adjust=min(edges,key=abs)
                if off==0:
                    ends=[left+p+d-round(width*MS) for p,d in ps if p==0 and d>width*MS*.62]
                    if ends:
                        sync_found=True
                        adjust=min(ends,key=abs)
            if len(self.buf)<n+max(0,adjust):
                break
            if m.anchor and self.partial:
                self.missing_sync=0. if sync_found else self.missing_sync+m.period/1000
                if self.missing_sync>=5. and self.row>=3*m.stride:
                    self.mode=None;self.search_at=self.checked=0
                    self.status=tr('Частичный кадр SSTV · синхронизация завершилась')
                    # No more raster painting after lost sync. Preserve the received rows.
                    return True
            line=np.pad(self.buf[:n+adjust],(-adjust,0),mode='edge') if adjust<0 else self.buf[adjust:n+adjust]
            self.paint(line)
            self.buf=self.buf[n+adjust:]
            self.frac=exact-n
            self.row+=m.stride
            self.status=f'{self.uncertain or m.label} · {self.row}/{m.height}'+(' · '+tr('Часть кадра (без VIS)') if self.partial else '')
        if self.row==m.height:
            self.mode=None
            self.search_at=self.checked=0
            return not self.partial
        return False
