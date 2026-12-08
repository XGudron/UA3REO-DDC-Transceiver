"""Internet spots for the Mac panorama. No requests are routed through WolfLink P4."""
from language import tr
from dx_live import DirectFeeds, merge_rows, mode_matches
from professional import ProfessionalIndex
from propagation import options, legacy_enabled, FEATURES
from dataclasses import dataclass, field
import re
import json
import time
from urllib.parse import urlencode
from xml.etree import ElementTree
from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply

ROOT = 'https://wolf-sdr.com/trx_services/'
SOURCES = {'WOLF':'wolf_cluster', 'DX Summit':'cluster_dxsummit', 'RBN':'cluster_rbn',
           'Short-Wave':'cluster_short-wave', 'PSKReporter':None}
KEYS = {'WOLF':'net_wolf', 'DX Summit':'net_summit', 'RBN':'net_rbn',
        'Short-Wave':'net_shortwave', 'PSKReporter':'net_psk'}
LIMIT = 384 * 1024
CALL = re.compile(r'[A-Z0-9][A-Z0-9/-]{1,23}', re.I)
# WOLF band names are also the query values used by the cluster services.
BANDS = (
    (135_700, 137_800, '2200m', False),
    (148_500, 283_500, 'LW', True),
    (472_000, 479_000, '630m', False),
    (526_500, 1_606_500, 'MW', True),
    (1_810_000, 2_000_000, '160m', False),
    (2_300_000, 2_500_000, '120m', True),
    (3_200_000, 3_400_000, '90m', True),
    (3_500_000, 3_800_000, '80m', False),
    (3_900_000, 4_000_000, '75m', True),
    (5_258_500, 5_406_500, '60m', False),
    (5_800_000, 6_300_000, '49m', True),
    (7_000_000, 7_200_000, '40m', False),
    (7_200_000, 7_600_000, '41m', True),
    (9_300_000, 9_995_000, '31m', True),
    (10_100_000, 10_150_000, '30m', False),
    (11_500_000, 12_200_000, '25m', True),
    (13_500_000, 13_900_000, '22m', True),
    (14_000_000, 14_350_000, '20m', False),
    (15_000_000, 15_800_000, '19m', True),
    (17_400_000, 17_900_000, '16m', True),
    (18_068_000, 18_168_000, '17m', False),
    (21_000_000, 21_450_000, '15m', False),
    (21_450_000, 21_995_000, '13m', True),
    (24_890_000, 24_990_000, '12m', False),
    (25_500_000, 26_200_000, '11m', True),
    (26_900_000, 27_995_000, 'CB', False),
    (28_000_000, 29_700_000, '10m', False),
    (50_000_000, 54_000_000, '6m', False),
    (69_900_000, 70_500_000, '4m', False),
    (70_500_000, 108_000_000, 'FM', True),
    (108_000_000, 137_000_000, 'AIR', False),
    (144_000_000, 146_000_000, '2m', False),
    (156_000_000, 174_000_000, 'Marine', False),
    (430_000_000, 446_200_000, '70cm', False),
    (1_260_000_000, 1_300_000_000, '23cm', False),
    (2_320_000_000, 2_450_000_000, '13cm', False),
    (5_650_000_000, 5_850_000_000, '6cm', False),
    (10_000_000_000, 10_489_400_000, '3cm', False),
    (10_489_500_000, 10_490_000_000, 'QO-100', False),
    (24_000_000_000, 24_250_000_000, '1.2cm', False),
)


def band_at(hz):
    return next(((name, broadcast) for low, high, name, broadcast in BANDS if low <= hz <= high), ('', False))


def parse_spots(data, source):
    rows = {}
    if source == 'PSKReporter':
        root = ElementTree.fromstring(data)
        if root.tag != 'receptionReports':
            raise ValueError(tr('Неожиданный ответ PSKReporter'))
        if root.find('error') is not None:
            raise ValueError(tr('PSKReporter отклонил запрос'))
        for node in root.iter('receptionReport'):
            a = node.attrib
            freq, call = a.get('frequency',''), a.get('senderCallsign','').upper()
            if freq.isdigit() and len(freq)<=12 and CALL.fullmatch(call):
                hz = int(freq)
                if 0 < hz <= 100_000_000_000:
                    rx = a.get('receiverCallsign','')[:24]
                    rows[hz,call,rx] = dict(hz=hz, call=call, source=source, detail=' '.join(filter(None,[rx,a.get('mode','')[:12]])),mode=a.get('mode','-')[:12],grid=a.get('senderLocator','')[:10],receiver=rx.upper(),receiver_grid=a.get('receiverLocator','')[:10],sender_dxcc=a.get('senderDXCC','')[:8])
                    if a.get('flowStartSeconds','').isdigit():rows[hz,call,rx]['utc']=int(a['flowStartSeconds'])
    else:
        body = data.decode('utf-8','replace').strip()
        for row in re.split(r'[\t\r\n]+', body):
            match = re.fullmatch(r'(\d{1,12})\s+([^<>\s]{1,95})(?:\s+([^<>]{1,80}))?',row.strip())
            if not match:
                continue
            hz, label, model = int(match[1]), match[2], match[3] or ''
            if not 0 < hz <= 100_000_000_000:
                continue
            if source=='Short-Wave' and model:
                label, model = label+' '+model, ''
            # Short-wave schedules may use a station name in place of a callsign.
            rows[hz,label] = dict(hz=hz,call=label,source=source,detail=model)
        if body and not rows:
            raise ValueError(tr('Неизвестный формат списка'))
    return list(rows.values())[:600]


@dataclass
class Feed:
    key: tuple = ()
    spots: list = field(default_factory=list)
    reply: object = None
    status: str = ''
    last_ok: float = 0
    due: float = 0


class StationFeeds(QObject):
    updated = Signal(str)
    proUpdated = Signal(str)

    def __init__(self, window, manager=None):
        super().__init__(window)
        self.prefs = window.prefs
        self.window=window
        self.health = getattr(window,"health",None)
        self.manager = manager or QNetworkAccessManager(self)
        self.feeds = {name:Feed() for name in SOURCES}
        self.active = self.center = self.browse_frequency()
        self.radio_live=False
        self.mode=None;self.protocol=""
        self.direct=DirectFeeds();self.direct_rows=[];self.direct_status=[];self.direct_logged={}
        self.pro=ProfessionalIndex();self.pro_json="{}";self._pro_inputs=None;self._pro_log_at=0;self.cached_rows=[];self.last_payload={'spots':[],'info':''}
        self.psk_next = 0
        self.last_json = '{"spots":[],"info":"","enabled":false}'
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(1000)

    def browse_frequency(self):
        try:hz=int(self.prefs.value('offline_browse_hz',14200000))
        except (ValueError,TypeError):hz=14200000
        return hz if band_at(hz)[0] else 14200000

    def set_frequencies(self, active, center, mode=None, protocol=""):
        self.radio_live=bool(active and center)
        if self.radio_live:
            self.active,self.center=active,center
            self.mode,self.protocol=mode,protocol
        else:
            self.active=self.center=self.browse_frequency()
            self.mode=None;self.protocol=""

    def request_spec(self, name):
        band, broadcast = band_at(self.center)
        call = str(self.prefs.value('ft_call','')).strip().upper()
        minutes = max(1,min(60,int(self.prefs.value('net_minutes',10))))
        enabled = int(self.prefs.value(KEYS[name], int(name!='PSKReporter')))
        if not enabled:
            return (), '', ''
        if name == 'PSKReporter':
            if not CALL.fullmatch(call):
                return (), '', tr('Укажите позывной в настройках FT8')
            params = {'senderCallsign':call,'rronly':1,'rptlimit':100,'flowStartSeconds':-60*minutes,'noactive':1}
            return (call,minutes), 'https://retrieve.pskreporter.info/query?'+urlencode(params), ''
        # WOLF gateway query includes our callsign, frequency and radio model.
        # Do not announce a fictitious active frequency without a real radio.
        if name=='WOLF' and not self.radio_live:return (), '', tr('Требуется частота WOLF; автономно работают DX Summit / RBN')
        if not band or not self.active:
            return (), '', tr('Ожидание частоты диапазона')
        if broadcast != (name=='Short-Wave'):
            return (), '', ''
        if name=='WOLF':
            if not CALL.fullmatch(call):
                return (), '', tr('Укажите позывной в настройках FT8')
            params = dict(freq=self.active,callsign=call,timeout=minutes,trx='WOLF',with_models=1)
            key = (band,band_at(self.active)[0],call,minutes)
        else:
            params = dict(band=band,timeout=minutes)
            key = (band,minutes)
        return key, ROOT+SOURCES[name]+'.php?background&'+urlencode(params), ''

    def poll(self):
        # Workers keep receiving while FT8 is keyed; defer GUI/cache work.
        ft=getattr(self.window,'ft8',None)
        if ft and ft.critical():
            self.pro.pause();return
        now = time.monotonic()
        tuning=getattr(self.window,'tuning_stats',None)
        if tuning and tuning.quiet(now):return  # defer new HTTP/cache work, not the workers
        self.direct.configure(self.prefs)
        self.direct_rows,self.direct_status=self.direct.snapshot(self.prefs)
        for d in self.direct_status:
            state=(d["state"],d["status"] if d["state"]=="error" else "")
            if self.direct_logged.get(d["name"])!=state:
                self.direct_logged[d["name"]]=state
                if self.health:self.health.persist(f"SPOT {d['name']}: {d['state']} {d['status']}")
        for name,f in self.feeds.items():
            key,url,idle = self.request_spec(name)
            if f.key != key:
                old = f.reply
                f.reply = None
                if old is not None:
                    old.abort()
                f.key, f.spots, f.due, f.last_ok = key, [], 0, 0
            if not key:
                f.status = idle
                continue
            if f.last_ok and now-f.last_ok > 60*int(self.prefs.value('net_minutes',10)):
                f.spots.clear()
            if f.reply is not None or now < f.due:
                continue
            if name=='PSKReporter' and now<self.psk_next:
                f.status=tr('Ожидание интервала PSKReporter')
                continue
            self.fetch(name, url)

        self.publish()

    def publish(self):
        self.last_payload=self.payload()
        raw = json.dumps(self.last_payload,ensure_ascii=False)
        if raw != self.last_json:
            self.last_json=raw
            self.updated.emit(raw)
        # Separate channel: original spot payload stays byte-compatible with r26.3.
        # Classic/source mode only calculates band counts in the existing worker.
        opts=options(self.prefs);enabled=opts['enabled']
        if not enabled:
            self.pro.disable()
            if self.pro_json!='{}':
                self.pro_json='{}';self.pro.reset_delivery();self.proUpdated.emit('{}')
            return
        w=self.window
        if getattr(w,'held',False) or getattr(getattr(w,'front',None),'owner',None) is not None or (self.radio_live and getattr(w,'state',None) and w.state[5:7]!=[0,0]):
            self.pro.pause();return
        ft=getattr(w,'ft8',None)
        # No new jobs or rendering in an active automatic digital session.
        if (ft and (ft.critical() or getattr(ft,'seq',None))) or any(getattr(getattr(w,'digital',None),k,False) for k in ('lease','preparing','tuning')) or getattr(w,'restore_busy',False):
            self.pro.pause();return
        if self._pro_inputs is not None:
            rows,visible=self._pro_inputs
            started=time.perf_counter();result=self.pro.update(self.prefs,rows,visible);submit_ms=(time.perf_counter()-started)*1000
            if result is not None:
                self.pro_json=result;self.proUpdated.emit(result)
            if self.health and time.monotonic()-self._pro_log_at>=30:
                self._pro_log_at=time.monotonic();self.health.persist(f"PRO main_ms={submit_ms:.3f} worker_ms={self.pro.worker_ms:.2f} index_ms={self.pro.index_ms:.2f} chars={len(self.pro_json)} rows={len(rows)} visible={len(visible)}")

    def fetch(self, name, url):
        f = self.feeds[name]
        req = QNetworkRequest(QUrl(url))
        req.setTransferTimeout(12000)
        if name=='PSKReporter':
            self.psk_next = time.monotonic()+300
        started=time.monotonic()
        reply = self.manager.get(req)
        reply.setReadBufferSize(LIMIT+1)
        f.reply, f.status = reply, tr('Запрос…')
        buf = bytearray()

        def read():
            buf.extend(bytes(reply.read(max(0,LIMIT+1-len(buf)))))
            if len(buf)>LIMIT and reply.isRunning():
                reply.abort()

        def finish():
            try:
                if f.reply is not reply:
                    return
                f.reply = None
                f.due = time.monotonic() + (300 if name=='PSKReporter' else 60)
                if len(buf)>LIMIT:
                    raise ValueError(tr('Ответ слишком большой'))
                if reply.error()!=QNetworkReply.NetworkError.NoError:
                    raise ValueError(reply.errorString())
                read()
                if len(buf)>LIMIT:
                    raise ValueError(tr('Ответ слишком большой'))
                f.spots = parse_spots(buf,name)
                f.last_ok = time.monotonic()
                f.status = f'{len(f.spots)} · '+time.strftime('%H:%M:%S UTC',time.gmtime())
                if self.health:self.health.persist(f"SPOT {name}: OK spots={len(f.spots)} bytes={len(buf)} elapsed={time.monotonic()-started:.2f}s")
            except (ValueError,ElementTree.ParseError) as exc:
                f.status = str(exc)
                if self.health:
                    code=reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
                    self.health.event(f"SPOT {name}: FAIL HTTP={code} error={exc} elapsed={time.monotonic()-started:.2f}s")
            finally:
                reply.deleteLater()
                # One aggregate publish per timer tick (not per HTTP completion).
        reply.readyRead.connect(read)
        reply.finished.connect(finish)

    def payload(self):
        spots,status,cards=[],[],[]
        for name,f in self.feeds.items():
            key,_,idle=self.request_spec(name)
            if key and key==f.key:
                spots.extend(dict(s,route=('HTTPS PSK' if name=='PSKReporter' else 'WOLF gateway')) for s in f.spots)
                status.append(name+' · '+(f.status or tr('Ожидание')))
                cards.append(dict(name=name+(' · HTTP' if name=='PSKReporter' else ' Cluster' if name=='WOLF' else ' · шлюз WOLF'),state='wait' if f.reply is not None or not f.status or not f.last_ok and not f.due else 'ok' if f.last_ok and f.status.startswith(str(len(f.spots))+' ·') else 'error',status=f.status or tr('Ожидание'),count=len(f.spots)))
            elif idle:status.append(name+' · '+idle)
        spots.extend(self.direct_rows)
        cards.extend(self.direct_status)
        status.extend(d['name']+' · '+d['status'] for d in self.direct_status)
        minutes=max(1,min(60,int(self.prefs.value('net_minutes',10))))
        now=time.time()
        spots=[s for s in spots if 'utc' not in s or -300<=now-s['utc']<=minutes*60]
        all_bands=spots
        # Use the displayed panorama center, not the opposite VFO.
        band=band_at(self.center)[0]
        if int(self.prefs.value('dx_current_band',1)):
            limits=next(((lo,hi) for lo,hi,name,_ in BANDS if name==band),None)
            spots=[s for s in spots if limits and limits[0]<=s['hz']<=limits[1]]
        if self.mode is not None and int(self.prefs.value('dx_current_mode',0)):
            spots=[s for s in spots if mode_matches(s.get('mode','-'),self.mode,self.protocol)]
        # Preserve evidence from every source for QSO cards even when UI merges.
        self.cached_rows=spots
        if int(self.prefs.value('dx_merge',1)):spots=merge_rows(spots,minutes,now)
        # Keep UI traffic bounded; prioritize newest reports, then exact frequency.
        spots=sorted(spots,key=lambda s:(-s.get('utc',0),s['hz']))[:600]
        reports=sorted((r for r in self.cached_rows if r.get('route')=='MQTT TLS'),key=lambda r:-r.get('utc',0))[:100]
        self._pro_inputs=(all_bands,spots)
        return dict(spots=spots,reports=reports,info=' | '.join(status),sources=cards,enabled=bool(status or cards),band=band,offline=not self.radio_live,browse_hz=self.center,merge=bool(int(self.prefs.value('dx_merge',1))))

    def close(self):
        self.timer.stop()
        self.direct.close()
        self.pro.close()
        for f in self.feeds.values():
            old,f.reply = f.reply,None
            if old is not None:
                old.abort()
