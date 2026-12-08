"""CAT bodies. Wolf Interface transfers one zero-terminated command per I²C read."""
from language import tr
MODE_TS = {"LSB":"1", "USB":"2", "CW":"3", "NFM":"4", "SAM":"5", "DIGL":"6", "IQ":"8", "DIGU":"9"}
MODE_FT = {"LSB":"1", "USB":"2", "CW":"3", "NFM":"4", "AM":"5"}
PROFILES = ("AUTO","WOLF-FT450","WOLF-TS2000")
def frequency(profile, vfo, hz):
    width = 11 if profile == "WOLF-TS2000" else 8
    if vfo not in (0,1) or not 0<hz<10**width:
        raise ValueError(tr("Частота выходит за диапазон формата CAT"))
    return f"F{'AB'[vfo]}{hz:0{width}d}"
def modulation(profile, mode):
    if profile=="WOLF-TS2000":return "MD"+MODE_TS[mode]
    return "MD0"+MODE_FT[mode]
def antenna(profile, number):
    return f"AN{number-1}"
def select_vfo(profile,index):
    return f"VS{index}"
# UI bounds for the Wolf profile. Each button sends exactly one command.
PARAMETERS = {
    "Мощность, %": ("PC",0,100,3),
    "Усиление микрофона": ("MG",0,100,3),
    "Скорость CW, WPM": ("KS",10,45,3),
    "Шумоподавление NR": ("NR",0,2,1),
    "Подавитель импульсов NB": ("NB",0,1,1),
    "Автонотч NT": ("NT",0,1,1),
    "Аттенюатор, дБ": ("RA",0,31,2),
}
def parameter(profile, label, value=None):
    key,low,high,width = PARAMETERS[label]
    if value is None:return key
    if not low<=value<=high:raise ValueError(tr("Параметр вне диапазона"))
    return key+f"{value:0{width}d}"


class VfoRefresh:
    """One exact-frequency reapply after a user-requested VFO switch.

    Never step the dial, never act in TX/TUNE/SPLIT or after a retune.
    No retries: P4's dialA/dialB guard is also checked when queued CAT is sent.
    """
    def __init__(self):
        self.pending = None

    def cancel(self):
        self.pending = None

    def arm(self, state, target, request_id, now):
        self.cancel()
        if (len(state) < 9 or target not in (0, 1) or state[0] not in (0, 1)
                or target == state[0] or state[5:8] != [0, 0, 0] or not state[8]
                or not 0 < state[1 + target] < 10**11 or not 0 <= state[3 + target] <= 14):
            return
        self.pending = (target, state[1 + target], state[3 + target], request_id, now + 3.0, False)

    def ack(self, request_id, status):
        if self.pending and self.pending[3] == request_id:
            if not 200 <= status < 300:
                self.cancel()
            else:
                self.pending = (*self.pending[:5], True)

    def observe(self, state, now, busy=False):
        if not self.pending:
            return None
        target, hz, mode, _, deadline, acknowledged = self.pending
        if (now > deadline or len(state) < 9 or not state[8] or state[5:8] != [0, 0, 0]
                or state[1 + target] != hz or state[3 + target] != mode):
            self.cancel()
            return None
        if state[0] != target or not acknowledged or busy:
            return None
        self.cancel()
        return ('dialA' if target == 0 else 'dialB', hz)


def swr_points(text):
    """Optional measured CAT codes at SWR 1, 1.5, 2, 3, 5 (no guessed curve)."""
    try:
        pts = [float(x.strip()) for x in str(text).split(',')]
        if len(pts) == 5 and all(0 <= x <= 9999 for x in pts) and all(a < b for a,b in zip(pts,pts[1:])):
            return pts
    except (ValueError, TypeError):
        pass
    return []


class VfoMemory:
    """One startup restore, sequential accepted commands and matching fresh STATE.
    Uses the original P4 fa/fb/vfo/dial commands. Never requests TX.
    """
    def __init__(self):
        self.done=False;self.target=None;self.wait=None;self.serial=9300200;self.failed=False;self.reapply=False
    @property
    def busy(self):return self.target is not None
    @staticmethod
    def snapshot(s,profile):
        limit=10**8 if profile=='WOLF-FT450' else 10**11
        if profile not in PROFILES[1:] or len(s)<10 or s[8]!=1 or s[0] not in (0,1) or list(s[5:8])!=[0,0,0] or not all(0<h<limit for h in s[1:3]):return None
        return list(s[:3])
    def cancel(self):
        if self.busy:self.failed=True
        self.target=self.wait=None;self.done=True;self.reapply=False
    def operator(self):
        self.cancel();self.failed=False
    def ack(self,num,status):
        if self.wait and num==self.wait[0]:
            if not 200<=status<300:self.cancel()
            else:self.wait=(*self.wait[:5],True)
    def advance(self,s,profile,now,saved=None,blocked=False):
        current=self.snapshot(s,profile)
        if current is None or blocked:
            if self.busy:self.cancel()
            elif profile in PROFILES[1:] and len(s)>=10 and s[8]==1 and (blocked or any(x==1 for x in s[5:8])):self.done=True
            return None
        if not self.done:
            self.done=True
            limit=10**8 if profile=='WOLF-FT450' else 10**11
            if isinstance(saved,list) and len(saved)==3 and all(type(v) is int for v in saved) and saved[0] in (0,1) and all(0<h<limit for h in saved[1:]):self.target=saved.copy()
        if not self.busy:return None
        if self.wait:
            _,idx,until,before,earliest,accepted=self.wait
            if now>until or any(current[i]!=before[i] for i in range(3) if i!=idx) or (idx>=0 and current[idx] not in (before[idx],self.target[idx])):self.cancel();return None
            if not accepted or now<earliest or (idx>=0 and current[idx]!=self.target[idx]):return None
            self.wait=None
            if idx==-1:self.target=None;return None
        # Inactive then active frequency, finally select VFO. Reapply exact
        # active frequency after selection, preserving the r26 RX audio fix.
        for idx in (2-current[0],1+current[0],0):
            if current[idx]!=self.target[idx]:
                self.serial+=1;self.wait=(self.serial,idx,now+4,current.copy(),now+.25,False)
                if idx==0:self.reapply=True
                return (self.serial,('vfo','fa','fb')[idx],self.target[idx])
        if self.reapply:
            self.reapply=False;self.serial+=1;self.wait=(self.serial,-1,now+4,current.copy(),now+.5,False)
            return (self.serial,'dial'+ 'AB'[current[0]],current[1+current[0]])
        self.target=None;return None


class TuningStats:
    """Measure manual frequency requests from host dispatch to ACK and actual STATE.
    ACK 202 is queue acceptance, not confirmation of the RF frequency.
    All methods run in the main Qt thread; bounded by two VFOs.
    """
    def __init__(self, log):
        self.log=log
        self.pending={}
        self.until=0.
        self.count=0
        self.total=0.
        self.minimum=None
        self.maximum=0.
        self.failed=0
        self.superseded=0

    def start(self,num,op,value,state,now):
        if op not in ('fa','fb','dialA','dialB') or not value.isascii() or not value.isdigit() or len(value)>11:return
        vfo=int(op in ('fb','dialB'));hz=int(value)
        if not 0<hz<10**11:return
        self.until=now+.4
        if vfo in self.pending:
            self.superseded+=1;self.pending.pop(vfo)
        if len(state)<9 or not state[8] or state[1+vfo]==hz:return
        self.pending[vfo]=dict(num=num,hz=hz,start=now,ack=None,seen=None)

    def ack(self,num,status,now):
        for vfo,p in list(self.pending.items()):
            if p['num']!=num:continue
            if status>=300:
                self.pending.pop(vfo);self.failed+=1
                self.log(f'TUNE VFO={"AB"[vfo]} hz={p["hz"]} id={num} rejected={status} after_ms={(now-p["start"])*1000:.1f}')
            else:
                p['ack']=now;self.finish(vfo,p)

    def observe(self,state,now):
        self.expire(now)
        if len(state)<9 or not state[8]:return
        for vfo,p in list(self.pending.items()):
            if state[1+vfo]==p['hz'] and p['seen'] is None:
                p['seen']=now;self.finish(vfo,p)

    def finish(self,vfo,p):
        if p['ack'] is None or p['seen'] is None:return
        self.pending.pop(vfo,None)
        ack=(p['ack']-p['start'])*1000;ms=(p['seen']-p['start'])*1000
        self.count+=1;self.total+=ms;self.minimum=ms if self.minimum is None else min(self.minimum,ms);self.maximum=max(self.maximum,ms)
        self.until=max(self.until,p['seen']+.35)
        self.log(f'TUNE VFO={"AB"[vfo]} hz={p["hz"]} id={p["num"]} ack_ms={ack:.1f} state_ms={ms:.1f}')

    def expire(self,now):
        for vfo,p in list(self.pending.items()):
            if now-p['start']>=5.:
                self.pending.pop(vfo);self.failed+=1
                self.log(f'TUNE VFO={"AB"[vfo]} hz={p["hz"]} id={p["num"]} timeout_ms={(now-p["start"])*1000:.1f}')

    def quiet(self,now):
        return now<self.until or any(now-p['start']<1. for p in self.pending.values())

    def cancel(self):
        self.pending.clear();self.until=0.

    def diagnostic(self):
        stats=(f'min_ms={self.minimum:.1f} avg_ms={self.total/self.count:.1f} max_ms={self.maximum:.1f}' if self.count else 'min_ms=NA avg_ms=NA max_ms=NA')
        return f'TUNING confirmed={self.count} {stats} failed={self.failed} superseded={self.superseded} pending={len(self.pending)}'
