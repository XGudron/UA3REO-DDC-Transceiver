"""Deterministic FT8 QSO sequencing. No network or radio access here."""
from language import tr
from dataclasses import dataclass
import random,re
from collections import deque
from ft8_codec import pack_call,pack_message

def parse_message(message):
    words=message.upper().split()
    if len(words)==4 and words[0]=='CQ':words=['CQ',words[2],words[3]]
    if len(words)!=3:return None
    dest,call,extra=words
    try:
        if call=='CQ':return None
        pack_call(call)
        if dest!='CQ':pack_call(dest)
    except ValueError:return None
    return dest,call,extra

@dataclass
class Contact:
    call:str
    grid:str
    hz:int
    parity:int
    start:float
    sent:str
    received:str=''
    stage:str='grid'
    repeats:int=0
    last_rx:int=-1
    first_tx:float=0
    confirmed:bool=False
    manual:bool=False
    additional:bool=False

class Sequencer:
    def __init__(self,call,grid,streams=1,retries=6,rng=None,tx_hz=None,period=15,direct_extra=0):
        if call=='CQ':raise ValueError(tr('Укажите собственный позывной, не CQ'))
        pack_call(call)
        if not re.fullmatch('[A-R]{2}[0-9]{2}([A-X]{2})?',grid):raise ValueError(tr('Укажите локатор, например KO85 или KO85AA'))
        if tx_hz is not None and not 200<=tx_hz<=3500:raise ValueError(tr('Звуковая частота TX должна быть 200–3500 Гц'))
        self.already_worked=set();self.index_ready=True;self.day=None;self.cancelled=set()
        self.period=period
        self.tx_hz=tx_hz
        self.call=call;self.grid=grid;self.limit=max(1,min(3,streams));self.retries=retries
        self.direct_limit=max(0,min(3,int(direct_extra)));self.allow_direct=True
        self.spacing=200 if period==3.75 else 100 if period==7.5 else 80
        self.manual_queue={};self.contacts={};self.finished=set();self.finish_order=deque();self.events=deque(maxlen=100);self.random=rng or random.Random();self.auto=False
    def update_worked(self,day,calls):
        if self.day!=day:
            self.finished.clear();self.finish_order.clear();self.day=day
        self.index_ready=calls is not None
        self.already_worked=calls or set()
        for call,q in list(self.contacts.items()):
            if call in self.already_worked and not q.manual and not q.first_tx:
                del self.contacts[call]

    def finish(self,call):
        if call not in self.finished:self.finished.add(call);self.finish_order.append(call)
        while len(self.finish_order)>5000:self.finished.discard(self.finish_order.popleft())
    def request(self,row,now):
        parsed=parse_message(row['message'])
        if not parsed:raise ValueError(tr('Это сообщение не поддерживает стандартную FT8-связь'))
        call=parsed[1]
        if call==self.call:raise ValueError(tr('Это собственный позывной'))
        pack_message(f'{call} {self.call} {self.grid[:4]}')
        if call not in self.contacts:
            self.cancelled.discard(call)  # only an explicit manual request can re-admit
            self.manual_queue[call]=dict(row)
            self.admit_manual(now)
        return call

    def normal_count(self):
        return sum(not q.additional for q in self.contacts.values())

    def direct_count(self):
        return sum(q.additional for q in self.contacts.values())

    def admit_manual(self,now):
        for call,row in list(self.manual_queue.items()):
            if self.normal_count()>=self.limit:break
            if self.contacts and row['slot']%2==next(iter(self.contacts.values())).parity:continue
            self.add(row,now,manual=True)
            del self.manual_queue[call]

    def add(self,row,now,manual=False,additional=False):
        if not manual and now-row['slot']*self.period>3*self.period:raise ValueError(tr('Декодирование устарело; выберите свежую строку'))
        parsed=parse_message(row['message'])
        if not parsed:raise ValueError(tr('Это сообщение не поддерживает стандартную FT8-связь'))
        dest,call,extra=parsed
        if call==self.call:raise ValueError(tr('Это собственный позывной'))
        if not manual and dest not in ('CQ',self.call):raise ValueError(tr('Оператор ведёт связь с другим корреспондентом'))
        if call in self.contacts:return
        if additional:
            if manual or dest!=self.call or not self.allow_direct or not self.contacts or self.direct_count()>=self.direct_limit:
                raise ValueError(tr('Достигнут лимит дополнительных ответов'))
        elif self.normal_count()>=self.limit:raise ValueError(tr('Достигнут лимит одновременных связей'))
        parity=(row['slot']+1)%2
        if self.contacts and parity!=next(iter(self.contacts.values())).parity:raise ValueError(tr('Другой интервал RX/TX; дождитесь завершения текущих связей'))
        if not manual and row.get('snr') is None:raise ValueError(tr('Нет измеренного рапорта для этого декодирования'))
        hz=self.tx_hz if self.tx_hz is not None else max(300,min(2800,round(row['hz'])));occupied=[q.hz for q in self.contacts.values()]
        if any(abs(hz-f)<self.spacing for f in occupied):hz=next((v for distance in range(100,3401,100) for v in (hz+distance,hz-distance) if 200<=v<=3500 and all(abs(v-f)>=self.spacing for f in occupied)),None)
        if hz is None:raise ValueError(tr('Нет свободной частоты FT8'))
        grid=extra if extra!='RR73' and re.fullmatch('[A-R]{2}[0-9]{2}',extra) else ''
        q=Contact(call,grid,hz,parity,now,f"{max(-30,min(49,row['snr'])):+03d}" if row.get("snr") is not None else "")
        q.manual=manual;q.additional=additional
        pack_message(f'{call} {self.call} {self.grid[:4]}');self.contacts[call]=q
        if now-row["slot"]*self.period<=3*self.period:self.receive(row)
    def receive(self,row):
        parsed=parse_message(row['message'])
        if not parsed:return
        dest,call,extra=parsed;q=self.contacts.get(call)
        if not q or dest!=self.call or row['slot']<=q.last_rx or row['slot']%2==q.parity:return
        q.last_rx=row['slot'];previous=q.stage
        if not q.sent and row.get('snr') is not None:q.sent=f"{max(-30,min(49,row['snr'])):+03d}"
        if not q.sent:return
        if extra!='RR73' and re.fullmatch('[A-R]{2}[0-9]{2}',extra):
            q.grid=extra
            if q.stage=='grid':q.stage='report'
        elif re.fullmatch('[+-][0-9]{2}',extra):
            if q.stage in ('grid','report','rreport'):q.received=extra;q.stage='rreport'
        elif re.fullmatch('R[+-][0-9]{2}',extra) and q.first_tx:q.received=extra[1:];q.confirmed=True;q.stage='rr73'
        elif extra in ('RRR','RR73','73') and q.received and q.first_tx:q.confirmed=True;q.stage='73'
        if q.stage!=previous:q.repeats=0
    def ingest(self,rows,now):
        for row in rows:self.receive(row)
        self.admit_manual(now)
        if not self.index_ready:return
        # Directed requests must be fresh standard grid/report messages, not
        # final acknowledgements or conversations addressed to another station.
        cq=[];direct=[]
        for r in rows:
            parsed=parse_message(r['message'])
            if not parsed:continue
            dest,call,extra=parsed
            if dest=='CQ':cq.append((r,call))
            elif dest==self.call and extra!='RR73' and (re.fullmatch('[A-R]{2}[0-9]{2}',extra) or re.fullmatch('[+-][0-9]{2}',extra)):
                direct.append((r,call))
        def admit(items,additional=False):
            for r,call in items:
                if call in self.already_worked or call in self.finished or call in self.contacts or call in self.cancelled or call in self.manual_queue:continue
                try:self.add(r,now,additional=additional)
                except ValueError:continue
        # Explicit callers get reserved slots during a live QSO, even if it
        # was started manually. AUTO CQ fills only the normal pool.
        had_active=bool(self.contacts)
        if had_active and self.allow_direct:admit(direct,True)
        if self.auto and not self.manual_queue:
            self.random.shuffle(cq)
            if not had_active or not self.direct_limit:admit(direct)
            admit(cq)
            if self.contacts and self.allow_direct:admit(direct,True)
    def plan(self,slot,now):
        plan=[]
        for call,q in list(self.contacts.items()):
            if now-q.start>300 or (slot%2==q.parity and q.repeats>=self.retries):
                reason=tr('истекли 5 минут') if now-q.start>300 else tr('достигнут предел повторов')
                self.events.append(tr('Вызов {call} завершён: {reason}. Для повтора выберите позывной.').format(call=call,reason=reason))
                self.finish(call)
                del self.contacts[call]
        self.admit_manual(now)
        for call,q in self.contacts.items():
            if slot%2!=q.parity or (not q.manual and not q.first_tx and not self.index_ready):continue
            extra={'grid':self.grid[:4],'report':q.sent,'rreport':'R'+q.sent,'rr73':'RR73','73':'73'}[q.stage]
            plan.append(dict(call=call,message=f'{call} {self.call} {extra}',hz=q.hz,stage=q.stage))
        return plan
    def transmitted(self,plan,start):
        completed=[]
        for item in plan:
            q=self.contacts.get(item['call'])
            if not q:continue
            q.first_tx=q.first_tx or start;q.repeats+=1
            if item['stage'] in ('rr73','73') and q.confirmed and q.received:completed.append(q);self.finish(q.call);del self.contacts[q.call]
        return completed
