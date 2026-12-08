"""P4 receives internet feeds; Mac renders bounded, expiring spots."""
from language import tr
import time
from collections import OrderedDict
from PySide6.QtCore import QObject,QTimer
class Skimmers(QObject):
    def __init__(self,w):
        super().__init__(w);self.w=w;self.config=None;self.spots=OrderedDict();self.cursor=0;self.message=tr('Web Skimmers выключен');self.last_reply=0
        self.timer=QTimer(self);self.timer.timeout.connect(self.poll);self.timer.start(500)
    def reset(self):self.cursor=0;self.spots.clear();self.config=None;self.message=tr('Нет связи с P4')
    def poll(self):
        tuning=getattr(self.w,'tuning_stats',None)
        if tuning and tuning.quiet(time.monotonic()):return
        if self.w.ready and self.config and self.config[0] and not (getattr(self.w,'ft8',None) and self.w.ft8.critical()):self.w.send(f'SKIM POLL {self.cursor}')
    def line(self,line):
        try:
            if line.startswith('SKIM_CONFIG '):
                v=line.split()[1:]
                if len(v)==8:self.config=[int(v[0]),int(v[1]),v[2],int(v[3]),int(v[4]),int(v[5]),v[6],int(v[7])]
            elif line.startswith('SKIM_STATUS '):
                _,latest,dropped,message=line.split(' ',3);self.last_reply=time.time()
                if int(latest)<self.cursor:self.cursor=0;self.spots.clear()
                self.message=message
            elif line.startswith('SPOT '):
                _,ident,hz,stamp,snr,call,receiver,mode,grid=line.split();ident=int(ident);self.cursor=max(self.cursor,ident);stamp=int(stamp)
                if not 0<int(hz)<100_000_000_000 or stamp>time.time()+60:return
                key=(call,receiver,mode,int(hz)//10);self.spots.pop(key,None);self.spots[key]=dict(hz=int(hz),utc=stamp,snr=int(snr),call=call,receiver=receiver,mode=mode,grid=grid)
                while len(self.spots)>100:self.spots.popitem(last=False)
            elif line=='SKIM_OK Saved':self.cursor=0;self.spots.clear();self.w.send('SKIM GET')
            elif line.startswith('SKIM_ERROR'):self.message=line
        except (ValueError,TypeError):self.message=tr('Неверный ответ Web Skimmers')
    def payload(self):
        age=int(self.w.prefs.value('skim_age',3600));now=time.time()
        for key,spot in list(self.spots.items()):
            if now-spot['utc']>age:del self.spots[key]
        return dict(enabled=bool(self.config and self.config[0]),info=self.status_text(),spots=list(self.spots.values()),labels=bool(int(self.w.prefs.value('skim_labels',1))))

    def config_summary(self):
        if not self.config:return tr('Параметры P4 ещё не получены')
        on,source,call,only,interval,window,host,port=self.config
        return (tr('Включено') if on else tr('Выключено'))+' · '+[tr('PSKReporter: кто слышит'),tr('PSKReporter: приёмник'),'RBN/Telnet'][source]+' · '+call+(tr(' · запрос раз в {interval} с').format(interval=interval) if source<2 else f' · {host}:{port}')
    def status_text(self):
        if not self.config:return tr('Нет настроек Web Skimmers от P4')
        if not self.config[0]:return tr('Выключено. Включите получение и нажмите «Сохранить Web Skimmers на P4».')
        m=self.message
        known={'Disabled':tr('Выключено'),'Starting':tr('Запуск приёмника'),'PSKReporter request':tr('Выполняется HTTPS-запрос PSKReporter'),'PSKReporter TLS setup failed':tr('Не удалось начать HTTPS: проверьте DNS и время P4'),'RBN connecting':tr('Подключение к RBN'),'RBN waiting for login':tr('RBN: ожидаем запрос позывного'),'RBN connected':tr('RBN подключён; ожидание спотов')}
        if m.startswith('PSKReporter OK, reports='):
            n=m.split('=')[-1];m=tr('PSKReporter ответил. Отчётов: ')+n+(tr('. Отчётов о позывном пока нет; это не ошибка связи.') if n=='0' else '.')
        elif m.startswith('PSKReporter HTTP/TLS '):m=tr('Ошибка PSKReporter ')+m.split()[-1]+tr('. Проверьте интернет, DNS/время P4. При 429/503 дождитесь следующего запроса.')
        else:m=known.get(m,m)
        if self.last_reply and time.time()-self.last_reply>5:m+=tr(' · нет свежего ответа P4')
        return m+tr(' · видимых спотов ')+str(len(self.spots))
