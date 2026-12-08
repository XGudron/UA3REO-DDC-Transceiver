"""Read-only Mac DX cluster. Bounded asynchronous Telnet and spot history."""
from language import tr
import re,time,datetime
from collections import OrderedDict,deque
from PySide6.QtCore import QObject,QTimer
from PySide6.QtNetwork import QTcpSocket,QAbstractSocket
CALL=re.compile(r'[A-Z0-9][A-Z0-9/-]{1,14}\Z')
LIVE=re.compile(r'^DX de\s+([A-Z0-9/#-]+):?\s+(\d+(?:\.\d+)?)\s+([A-Z0-9/\-]+)\s*(.*)$',re.I)
HISTORY=re.compile(r'^\s*(\d+(?:\.\d+)?)\s+([A-Z0-9/\-]+)\s+(\d{1,2}-[A-Za-z]{3}-\d{4})\s+(\d{4})Z?\s+(.*?)\s+<([A-Z0-9/\-]+)>\s*$',re.I)
ANSI=re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
def parse_spot(line,now=None):
    now=time.time() if now is None else now;m=LIVE.match(ANSI.sub('',line).strip());stamp=now
    if m:
        receiver,freq,call,comment=m.groups();clock=re.search(r'\b([0-2][0-9][0-5][0-9])Z\b',comment)
        if clock and int(clock[1][:2])<24:
            stamp=int(now//86400)*86400+int(clock[1][:2])*3600+int(clock[1][2:])*60
            if stamp>now+300:stamp-=86400
    else:
        m=HISTORY.match(line)
        if not m:return None
        freq,call,date,clock,comment,receiver=m.groups()
        months={name:i+1 for i,name in enumerate('JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split())}
        try:
            day,month,year=date.upper().split('-');stamp=datetime.datetime(int(year),months[month],int(day),int(clock[:2]),int(clock[2:]),tzinfo=datetime.timezone.utc).timestamp()
        except (ValueError,KeyError):return None
    if len(freq)>16:return None
    call=call.upper();receiver=receiver.rstrip(':').upper();hz=round(float(freq)*1000)
    if not CALL.fullmatch(call) or not 100000<=hz<=100_000_000_000:return None
    mode=re.search(r'\b(SSB|USB|LSB|PHONE|CW|RTTY|FT8|FT4|FT2|JT65|JT9|PSK\d*|MSK144|DIGI|DATA|JS8)\b',comment,re.I)
    mode=mode[1].upper() if mode else '-'
    if mode in ('USB','LSB','PHONE'):mode='SSB'
    return dict(call=call,hz=hz,receiver=receiver,comment=comment[:160],mode=mode,utc=int(stamp),source='DX')
class Telnet:
    def __init__(self):self.state=0;self.command=0
    def feed(self,data):
        text=bytearray();answer=bytearray()
        for c in data:
            if self.state==0:
                if c==255:self.state=1
                elif c in (9,10,13,27) or c>=32:text.append(c)
            elif self.state==1:
                if c==255:text.append(c);self.state=0
                elif c in (251,252,253,254):self.command=c;self.state=2
                elif c==250:self.state=3
                else:self.state=0
            elif self.state==2:
                if self.command in (251,253):answer.extend((255,254 if self.command==251 else 252,c))
                self.state=0
            elif self.state==3:
                if c==255:self.state=4
            elif self.state==4:self.state=0 if c==240 else 3
        return text.decode('utf-8','replace'),bytes(answer)
class DXCluster(QObject):
    def __init__(self,w):
        super().__init__(w);self.w=w;self.socket=QTcpSocket(self);self.socket.setReadBufferSize(65536)
        self.socket.connected.connect(self.connected);self.socket.readyRead.connect(self.read);self.socket.disconnected.connect(self.disconnected);self.socket.errorOccurred.connect(self.error)
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(1000)
        self.had_error=False;self.key=None;self.enabled=False;self.blocked=False;self.retry=0;self.started=0;self.login=False;self.auth=False;self.requested=False;self.last=0;self.received=0
        self.spots=OrderedDict();self.lines=deque(maxlen=8);self.buffer='';self.discard=False;self.telnet=Telnet();self.message=tr('DX-кластер выключен');self.configure()
    def config(self):
        p=self.w.prefs
        return bool(int(p.value('dx_enabled',0))),str(p.value('dx_host','dxc.hamserve.uk')).strip(),int(p.value('dx_port',7300)),str(p.value('dx_call','') or p.value('ft_call','')).strip().upper()
    def configure(self,force=False):
        key=self.config()
        if key==self.key and not force:return
        self.key=key;self.enabled,host,port,call=key;self.retry=0;self.blocked=False;self.socket.abort();self.login=self.auth=False
        self.spots.clear();self.lines.clear();self.received=0;self.message=tr('DX-кластер выключен')
        if not self.enabled:return
        if not re.fullmatch(r'[A-Za-z0-9.-]{1,253}',host) or not 1<=port<=65535 or not CALL.fullmatch(call):self.message=tr('Укажите сервер, порт и свой позывной');self.blocked=True;return
        self.connect()
    def connect(self):
        self.had_error=False;self.retry=0;self.started=time.monotonic();self.login=self.auth=self.requested=False;self.buffer='';self.discard=False;self.telnet=Telnet();self.message=tr('Подключение к ')+self.key[1]+':'+str(self.key[2]);self.socket.connectToHost(self.key[1],self.key[2])
    def connected(self):self.message=tr('TCP подключён; ожидаем запрос позывного');self.started=time.monotonic()
    def disconnected(self):
        self.login=self.auth=False
        if self.enabled and not self.blocked:
            self.retry=time.monotonic()+30
            if not self.had_error:self.message=tr('Соединение закрыто; повтор через 30 с')
    def error(self,_):self.had_error=True;self.message=tr('Ошибка DX: ')+self.socket.errorString();self.retry=time.monotonic()+30
    def tick(self):
        if not self.enabled or self.blocked:return
        state=self.socket.state();now=time.monotonic()
        if state==QAbstractSocket.SocketState.UnconnectedState:
            if self.retry and now>=self.retry:self.connect()
        elif not self.auth and now-self.started>15:self.had_error=True;self.message=tr('Ошибка DX: нет подтверждения входа за 15 с');self.socket.abort();self.retry=now+30
    def write(self,data):
        if self.socket.bytesToWrite()<4096:self.socket.write(data)
    def prompt(self,text):
        low=ANSI.sub('',text).lower()
        if re.search(r'password\s*[:>]\s*$',low):self.blocked=True;self.message=tr('Сервер требует пароль; выберите кластер со входом по позывному');self.socket.abort();return
        if not self.login and re.search(r'(?:call(?:sign)?|login|user(?:name)?)\s*[:>]\s*$',low):self.write((self.key[3]+'\r\n').encode('ascii'));self.login=True;self.message=tr('Позывной отправлен; ожидаем вход')
        elif self.login and ('welcome' in low or re.search(r'\bde\s+.+>\s*$',low)):
            self.auth=True;self.message=tr('Подключено; ожидание спотов')
            if not self.requested:self.write(b'sh/dx 20\r\n');self.requested=True
    def line(self,text):
        text=ANSI.sub('',text).strip()
        if not text:return
        self.lines.append(text[:250]);self.prompt(text);s=parse_spot(text)
        if s:
            self.auth=True;self.received+=1;self.last=time.time();self.message=tr('Подключено; споты поступают')
            key=(s['call'],s['hz']//10);self.spots.pop(key,None);self.spots[key]=s
            while len(self.spots)>300:self.spots.popitem(last=False)
    def read(self):
        text,answer=self.telnet.feed(bytes(self.socket.read(8192)))
        if answer:self.write(answer)
        for c in text:
            if c=='\r':continue
            if c=='\n':
                if not self.discard:self.line(self.buffer)
                self.buffer='';self.discard=False
            elif not self.discard:
                self.buffer+=c
                if len(self.buffer)>2048:self.buffer='';self.discard=True
        if not self.discard:self.prompt(self.buffer)
        if self.socket.bytesAvailable():QTimer.singleShot(0,self.read)
    def payload(self,mode=None):
        p=self.w.prefs;now=time.time();age=int(p.value('dx_age',1800));ssb=bool(int(p.value('dx_ssb',1)))
        for key,s in list(self.spots.items()):
            if now-s['utc']>age:del self.spots[key]
        spots=[s for s in self.spots.values() if not ssb or s['mode'] in ('SSB','-')]
        return dict(enabled=self.enabled,labels=not ssb or mode in (0,1),spots=spots,info=self.message+tr(' · получено ')+str(self.received)+tr(' · в фильтре ')+str(len(spots)),last=self.last,lines=list(self.lines))
    def close(self):self.enabled=False;self.timer.stop();self.socket.abort()
