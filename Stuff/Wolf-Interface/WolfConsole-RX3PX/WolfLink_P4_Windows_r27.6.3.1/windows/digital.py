"""Operating modes and radio leases for SSTV, Olivia, FT4, CW and WEFAX."""

import base64, json, re, queue, subprocess, threading, time, uuid
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog
from sstv_codec import encode_sstv
from text_modems import encode_psk31
from sstv_modes import MODES as SSTV_MODES
from digital_audio import Listener, load_rgb, png, OLIVIA
from logbook import BANDS, DEFAULT_PATH, Logbook, field, record, station_profile
from worked import band_of, utc_day, read_day, repeat_months, first_day, queued_keys
from repeat_dialog import confirm_repeat
from language import tr

# Working frequency defaults, in BANDS order. User overrides are saved in QSettings.
DIAL = {
    "FT8": [
        1840000,
        3573000,
        5357000,
        7074000,
        10136000,
        14074000,
        18100000,
        21074000,
        24915000,
        28074000,
        50313000,
        144174000,
    ],
    "FT4": [
        None,
        3575000,
        None,
        7047500,
        10140000,
        14080000,
        18104000,
        21140000,
        24919000,
        28180000,
        50318000,
        None,
    ],
    "FT2": [None,3580000,None,7080000,10144000,14084000,18105000,21144000,24920000,28184000,50318000,None],
    "Olivia": [
        1837500,
        3581500,
        None,
        7071500,
        10141500,
        14071500,
        18101500,
        21071500,
        24921500,
        28121500,
        50303500,
        None,
    ],
    "SSTV": [
        None,
        3730000,
        None,
        7165000,
        None,
        14230000,
        None,
        21340000,
        None,
        28680000,
        None,
        None,
    ],
    "CW": [
        1830000,
        3530000,
        None,
        7030000,
        10116000,
        14060000,
        18086000,
        21060000,
        24906000,
        28060000,
        50090000,
        144060000,
    ],
}
AUTO_DIAL_MODES=("FT8","FT4","FT2","SSTV")
def dial_values(prefs,name):
    defaults=DIAL[name]
    try:
        raw=prefs.value('digital_dial_'+name,'')
        if not raw:return list(defaults)
        vals=json.loads(str(raw))
        if not isinstance(vals,list) or len(vals)!=len(BANDS):raise ValueError
        if any(v is not None and (type(v) is not int or not lo<=v<=hi) for v,(lo,hi,_) in zip(vals,BANDS)):raise ValueError
        return vals
    except (ValueError,TypeError):return list(defaults)

def working_hz(prefs,name,hz):
    if name not in AUTO_DIAL_MODES:return None
    return next((v for v,(lo,hi,_) in zip(dial_values(prefs,name),BANDS) if lo<=hz<=hi),None)

TEXT_MODES=("RTTY","PSK31","PSK63","PSK125")
for text_mode in TEXT_MODES:
    DIAL[text_mode]=([None,3580000,None,7040000,10140000,14070000,18100000,21070000,24920000,28120000,None,None]
                     if text_mode.startswith("PSK") else [None,3580000,None,7045000,10140000,14080000,18100000,21080000,24920000,28080000,None,None])
FAX = {
    "DWD 3855": 3853100,
    "DWD 7880": 7878100,
    "DWD 13882.5": 13880600,
    "Boston 4235": 4233100,
    "Boston 6340.5": 6338600,
    "Boston 9110": 9108100,
    "Boston 12750": 12748100,
}
FORMATS = {
    "Olivia": {"8/250", "16/500", "32/1000"},
    "SSTV": set(SSTV_MODES),
    "WEFAX": {f"{i}/{l}" for i in (288, 576) for l in (60, 90, 120, 240)},
}


class DigitalModes:
    def __init__(self, w):
        self.w = w
        self.listener = None
        self.target = self.tuning = None
        self.notice = ""
        self.param = {"Olivia": "8/250", "WEFAX": "576/120", "SSTV": "44"}
        tx = str(w.prefs.value("sstv_tx_format","44"))
        rx = str(w.prefs.value("sstv_rx_format","auto"))
        self.param["SSTV"] = tx if tx in SSTV_MODES else "44"
        self.sstv_paused=False
        self.param.update({name:str(w.prefs.value("text_center_"+name,1500)) for name in TEXT_MODES})
        self.param["CW"]=str(w.prefs.value("text_center_CW",700))
        self.sstv_rx = rx if rx in SSTV_MODES else "auto"
        self.station = "DWD 7880"
        self.manual = False
        self.file = None
        self.capture = None
        self.logged = set()
        self.last_frame = None
        self.last_display = None
        self.archive_pending=[]
        self.received_captures={}
        self.capture_choice=None
        self.archive_notice=""
        self.clear_image=False
        self.capture_preview=None
        self.generation = 0
        self.lease = None
        self.preparing = False
        self.cancel = threading.Event()
        self.results = queue.Queue()
        self.timer = QTimer(w)
        self.timer.timeout.connect(self.tick)
        self.timer.start(40)

    def state(self):
        s = self.w.state
        if (
            not self.w.ready
            or len(s) < 10
            or not s[8]
            or s[0] not in (0, 1)
            or time.monotonic() - self.w.laststate > 1.5
        ):
            return None
        a = s[0]
        return a, s[a + 1], s[a + 3], s[5], s[6], s[7]

    def detach(self):
        if self.listener:
            self.harvest(self.listener)
            self.listener.stop.set()
            self.listener = None
        if self.w.audio:
            self.w.audio.digital_rx = None

    def stop_tx(self):
        self.generation += 1
        self.cancel.set()
        self.preparing = False
        if self.lease:
            self.w.send("RX")
            self.w.held = False
            if self.w.audio:
                self.w.audio.held = False
                self.w.audio.digital = False
        self.lease = None

    def clear(self):
        self.stop_tx()
        self.detach()
        self.target = self.tuning = None
        self.w.protocol = ""
        self.last_frame = None

    def choose(self, name, band=None):
        if getattr(self.w,"restore_busy",False):raise ValueError(tr("Восстановление VFO: дождитесь подтверждения RX"))
        if hasattr(self.w,"vfo_memory"):self.w.vfo_memory.operator()
        s = self.state()
        w = self.w
        if not s or s[3:5] != (0, 0) or w.held or w.front.owner:
            raise ValueError(tr("Дождитесь приёма WOLF"))
        if name not in (*DIAL, "WEFAX", ""):
            raise ValueError(name)
        if band is not None and name in AUTO_DIAL_MODES and working_hz(w.prefs,name,band) is None:
            raise ValueError(f'{name}: для выбранного диапазона частота не задана')
        w.ft8.stop(tr('FT8 остановлен: выбран другой цифровой режим'))
        w.ft8.lastslot = -1
        self.clear()
        if not name:
            return
        a, hz, radio_mode = s[:3]
        # Explicit modem selection or band click, never automatic TX or periodic retune.
        mode = 2 if name == "CW" else (9 if name == "SSTV" and radio_mode in (0,9) else 10)
        target=None
        if name in AUTO_DIAL_MODES and (band is not None or int(w.prefs.value('digital_auto_dial',1))):
            target=working_hz(w.prefs,name,hz if band is None else band)
            if target is None:
                self.notice=f'{name}: для диапазона частота не задана';w.note.setText(self.notice)
                if band is not None:return
        if target and name=='SSTV':mode=9 if target<10000000 else 10
        if target and getattr(w,'profile','')=='WOLF-FT450' and target>=100000000:raise ValueError('Частота недоступна CAT FT-450')
        self.sstv_paused=False
        w.protocol = name
        self.tuning = dict(a=a, mode=mode, hz=target, next=0, end=time.monotonic() + 10)
        self.notice = f'Настройка {name} · {target/1e6:.4f} MHz' if target else tr("Настройка режима WOLF · частота не изменяется")
        self.tune_tick(s)

    def tune_tick(self, s):
        j = self.tuning
        now = time.monotonic()
        if not s or s[0] != j["a"] or s[3:5] != (0, 0) or self.w.held or self.w.front.owner or now > j["end"]:
            self.clear()
            self.w.note.setText(tr("WOLF не подтвердил частоту или режим"))
            return
        if now < j["next"]:
            return
        if j.get('hz') is not None and s[1] != j['hz']:
            self.w.send(f"OP 9000013 dial{'B' if j['a'] else 'A'} {j['hz']}")
            j["next"]=now+.55
        elif s[2] != j["mode"]:
            self.w.send("OP 9000012 mode " + {2: "3", 9: "6", 10: "9"}[j["mode"]])
            j["next"] = now + 0.55
        else:
            self.target = s[:3]
            self.tuning = None
            self.notice = ""

    def frequency_hints(self, name):
        # Pure presentation: same table as the explicit CAT selection.
        if name == "WEFAX":
            return [f"{station}: {hz/1e6:.4f} MHz (USB)" for station,hz in FAX.items()]
        if name not in DIAL:return []
        return [f"{band}: {hz/1e6:.6f}".rstrip("0").rstrip(".")+" MHz" for (_,_,band),hz in zip(BANDS,dial_values(self.w.prefs,name)) if hz]

    def action(self, op, value):
        try:
            mode = self.w.protocol
            if op == "select":
                self.choose(value)
            elif op == "band":
                if mode in AUTO_DIAL_MODES and value.isdigit() and int(self.w.prefs.value("digital_auto_dial",1)):self.choose(mode,int(value))
                return
            elif op == "param":
                if value not in FORMATS.get(mode, set()) or self.lease or self.preparing:
                    raise ValueError(tr("Проверьте параметры"))
                self.param[mode] = value
                if mode=="SSTV":
                    self.w.prefs.setValue("sstv_tx_format",value)
                else:
                    self.detach()
            elif op=="sstv_pause" and mode=="SSTV":
                self.sstv_paused=not self.sstv_paused
                self.detach()
                self.notice=tr("Приём SSTV остановлен") if self.sstv_paused else ""
            elif op=="text_center" and mode in (*TEXT_MODES,"CW") and value.isdigit() and 300<=int(value)<=3200:
                self.param[mode]=value
                self.w.prefs.setValue("text_center_"+mode,value)
            elif op=="sstv_rx" and mode=="SSTV" and (value=="auto" or value in SSTV_MODES):
                if self.sstv_rx!=value:
                    self.sstv_rx=value
                    self.w.prefs.setValue("sstv_rx_format",value)
                    self.detach()
            elif op == "station" and value in FAX:
                self.station = value
                self.notice = tr("Станция выбрана · настройте частоту вручную")
            elif op == "fax" and mode == "WEFAX":
                self.manual = not self.manual
                self.detach()
            elif op == "file":
                path, _ = QFileDialog.getOpenFileName(
                    self.w, tr("Изображение SSTV"), "", "Images (*.jpg *.jpeg *.png *.bmp)"
                )
                if path:
                    self.file = path
                    self.notice = Path(path).name
            elif op == "tx":
                message, call = json.loads(value)
                s = self.state()
                call = call.strip().upper()
                if not call and mode == "Olivia":
                    words = message.upper().split()
                    if words and re.fullmatch(r"(?=.*[0-9])[A-Z0-9/]{3,15}", words[0]):
                        call = words[0]
                months=repeat_months(self.w.prefs)
                if call and s and not months:
                    log = Logbook(self.w.prefs.value("log_path", str(DEFAULT_PATH)))
                    day = utc_day(time.time())
                    band = band_of(s[1])
                    if (day, band, mode.upper(), call) in read_day(log.path, day):
                        if not confirm_repeat(self.w, call, band, mode):
                            return
                        if self.state() != s or mode != self.w.protocol:
                            raise ValueError(tr("Частота или режим изменились"))
                self.start_tx(message,call) if months and call else self.start_tx(message)
            elif op == "stop":
                self.stop_tx()
                self.notice = "RX"
            elif op == "capture":
                if value in self.received_captures:
                    self.capture_choice=value
                    self.capture_preview=self.received_captures[value][0][1]
            elif op == "log":
                self.log(value)
        except (ValueError, OSError) as exc:
            self.notice = str(exc)
            self.w.note.setText(self.notice)

    def start_tx(self, text, target_call=""):
        s = self.state()
        w = self.w
        mode = w.protocol
        if (
            getattr(w,"restore_busy",False)
            or mode not in ("Olivia", "SSTV", "PSK31")
            or not s
            or self.tuning
            or s[2] not in (9, 10)
            or s[3:] != (0, 0, 0)
            or self.lease
            or self.preparing
            or w.held
            or w.ft8.seq
            or w.front.owner
            or not w.audio
            or not w.state[9]
            or not band_of(s[1])
        ):
            raise ValueError(tr("Нужны приём WOLF, ES8311 и выключенный SPLIT"))
        if mode == "SSTV" and not self.file:
            raise ValueError(tr("Выберите изображение"))
        if mode == "Olivia" and (not text.strip() or not text.isascii() or len(text) > 240):
            raise ValueError(tr("Введите 1–240 знаков ASCII"))
        if mode=="PSK31" and (not text.strip() or len(text)>240 or any(c not in "\r\n\t" and not 32<=ord(c)<=126 for c in text)):
            raise ValueError(tr("Введите 1–240 знаков ASCII"))
        self.stop_tx()
        self.preparing = True
        gen = self.generation
        self.cancel = threading.Event()
        param = self.param[mode]
        path = self.file
        level=max(0.01,min(1.,float(w.prefs.value("ft_level",70))/100))
        self.notice = tr("Подготовка передачи")

        cancelled=self.cancel
        months=repeat_months(w.prefs)
        journal=Path(w.prefs.value('log_path',str(DEFAULT_PATH))).expanduser()
        pending=tuple(getattr(w.ft8,'pending_logs',()))
        # Freeze the policy for the prepared transmission. If it changes, require a new TX request.
        guard=(months,journal) if target_call else None
        def prepare():
            try:
                frame = None
                if mode == "SSTV":
                    m=SSTV_MODES[param]
                    rgb=load_rgb(path,m.width,m.height)
                    frame = png(rgb)
                    pcm = encode_sstv(rgb,param,cancelled)
                elif mode=="PSK31":
                    pcm=encode_psk31(text,int(param),.7*level)
                else:
                    pcm = subprocess.run(
                        [str(OLIVIA), "tx", *param.split("/")],
                        input=text.encode(),
                        capture_output=True,
                        check=True,
                        timeout=25,
                    ).stdout
                if cancelled.is_set():return
                if guard and months:
                    day=utc_day(time.time());since=first_day(day,months);band=band_of(s[1])
                    keys=read_day(journal,day,since)|queued_keys(pending,day,since)
                    if any(b==band and m==mode.upper() and c==target_call for _,b,m,c in keys):
                        raise ValueError(tr('Повтор запрещён настройками FT8/FT4: {call} · {band} · {mode}').format(call=target_call,band=band,mode=mode))
                self.results.put((gen, "ready", (pcm, frame, s, guard)))
            except Exception as exc:
                self.results.put((gen, "error", str(exc)))

        threading.Thread(target=prepare, daemon=True).start()

    def ack(self, num, status):
        if num == 9000011 and self.lease:
            if status >= 400:
                self.stop_tx()
                self.notice = tr("WOLF отклонил передачу")
            else:
                self.lease["ack"] = True

    def stream(self, lease):
        audio = self.w.audio
        cancel = self.cancel
        gen = self.generation

        def send():
            try:
                start = time.monotonic()
                pcm = lease["pcm"]
                for i in range(0, len(pcm), 160):
                    due = start + i / 32000
                    if cancel.wait(max(0, due - time.monotonic())):
                        return
                    if time.monotonic() - due > 0.1:
                        raise RuntimeError(tr("Задержка передачи PCM"))
                    audio.send_digital(pcm[i : i + 160].ljust(160, b"\0"))
                if not cancel.wait(0.04):
                    self.results.put((gen, "done", None))
            except Exception as exc:
                self.results.put((gen, "error", str(exc)))

        lease["sending"] = True
        threading.Thread(target=send, daemon=True).start()

    def archive(self, data, when, hz, direction, journal=None, ident=None, partial=False):
        ident = ident or uuid.uuid4().hex
        log = Logbook(journal or self.w.prefs.value("log_path", str(DEFAULT_PATH)))
        root = log.path.parent / (log.path.stem + "_images")
        root.mkdir(parents=True, exist_ok=True)
        path = root / (
            time.strftime("%Y%m%d_%H%M%S", time.gmtime(when))
            + "_"
            + direction + ("_partial" if partial else "")
            + "_"
            + ident[:8]
            + ".png"
        )
        temp=path.with_suffix(".tmp")
        temp.write_bytes(data);temp.replace(path)
        capture=(ident,data,when,hz,path)
        if direction=="RX":
            self.received_captures[ident]=(capture,log.path)
            self.capture_choice=ident
            while len(self.received_captures)>30:self.received_captures.pop(next(iter(self.received_captures)))
        self.archive_notice=tr("Изображение сохранено")+" · "+path.name
        return capture

    def flush_archives(self, force=False):
        now=time.monotonic()
        for item in self.archive_pending[:]:
            due,ident,data,when,hz,journal,partial,listener,preview_id=item
            if not force and now<due:continue
            try:
                self.archive(data,when,hz,"RX",journal,ident,partial)
            except OSError as exc:
                self.archive_notice=str(exc)
                # Keep the image for retry; no repeated disk errors each tick.
                self.archive_pending[self.archive_pending.index(item)]=(now+10,*item[1:]);continue
            self.archive_pending.remove(item)
            if getattr(listener,"preview_id",-1)==preview_id:
                listener.preview=b""
                if listener is self.listener:self.clear_image=True
            self.notice=""

    def capture_options(self):
        return [dict(id=k,label=v[0][4].name,logged=k in self.logged) for k,v in reversed(list(self.received_captures.items()))]

    def capture_payload(self):
        preview=self.capture_preview;self.capture_preview=None
        return dict(captures=self.capture_options(),captureChoice=self.capture_choice,
                    archiveFrame=base64.b64encode(preview).decode() if preview else None,
                    canLog=bool(self.capture_choice and self.capture_choice not in self.logged),
                    clearFrame=self.clear_image,archiveNotice=self.archive_notice)


    def log(self, call):
        if self.capture_choice not in self.received_captures:
            raise ValueError(tr("Выберите сохранённое изображение"))
        (ident,data,when,hz,path),journal=self.received_captures[self.capture_choice]
        if ident in self.logged:
            raise ValueError(tr("Изображение уже в журнале"))
        p = self.w.prefs
        call = call.strip().upper()
        if not re.fullmatch(r"(?=.*[0-9])[A-Z0-9/]{3,15}",call):raise ValueError(tr("Неверный позывной"))
        log = Logbook(journal)
        key = (utc_day(when), band_of(hz), "SSTV", call)
        if key in read_day(log.path, key[0]) and not confirm_repeat(
            self.w, call, key[1], "SSTV", logging=True
        ):
            return
        entry = record(
            call,
            str(p.value("ft_call", "")).strip().upper(),
            "",
            str(p.value("ft_grid", "")),
            when,
            when,
            hz,
            "",
            "",
            "SSTV",
            ident,
            profile=station_profile(p),
        )
        entry = entry.replace(
            "<EOR>", field("APP_WOLFLINK_SSTV_PNG", base64.b64encode(data).decode()) + " " + field("APP_WOLFLINK_SSTV_FILE",path.name)+" <EOR>"
        )
        log.append(entry)
        self.logged.add(ident)
        self.notice = tr("Связь записана")

    def harvest(self, listener):
        while listener.sstv_events:
            key=listener.sstv_events.popleft()
            if key=="rearm":
                self.sstv_rx="auto"
                self.w.prefs.setValue("sstv_rx_format","auto")
                listener.context=(listener.context[0],"auto",*listener.context[2:])
            else:
                self.param["SSTV"]=key
                self.w.prefs.setValue("sstv_tx_format",key)
        while listener.finished:
            when, data = listener.finished.popleft()
            if listener.context[0] == "SSTV":
                meta=listener.finished_meta.popleft() if getattr(listener,"finished_meta",None) else (listener.preview_id,time.monotonic(),False)
                preview_id,completed,partial=meta
                journal=Path(self.w.prefs.value("log_path",str(DEFAULT_PATH))).expanduser()
                self.archive_pending.append((completed+10,uuid.uuid4().hex,data,when,listener.context[-1],journal,partial,listener,preview_id))
                self.archive_notice=tr("Изображение принято · сохранение через 10 секунд")

    def listen(self, name, ctx, eligible):
        if name=="SSTV" and self.sstv_paused:
            return
        if self.listener and self.listener.context[0]=="SSTV":
            self.harvest(self.listener)
        wanted = (
            (
                name,
                self.sstv_rx if name=="SSTV" else self.param.get(name,""),
                self.manual if name == "WEFAX" else False,
                ctx[0],
                ctx[1],
            )
            if eligible
            else None
        )
        # Keep receiving through a late telemetry poll while PCM still arrives.
        if (name=="SSTV" and ctx is None and self.listener and self.target and self.w.ready
                and self.w.audio and not self.w.held and not self.w.audio.held and not self.tuning
                and time.monotonic()-self.w.laststate<8 and time.monotonic()-self.listener.arrival<1):
            wanted=self.listener.context
        if not wanted or (self.listener and self.listener.context != wanted):
            self.detach()
        if wanted and not self.listener:
            self.listener = Listener(wanted)
            self.last_frame = None
        if self.w.audio:
            self.w.audio.digital_rx = self.listener

    def tick(self):
        w = self.w
        s = self.state()
        if self.tuning:
            self.tune_tick(s)
        if self.target and s and s[:3] != self.target:
            if s[2] != self.target[2] or s[0] != self.target[0]:
                self.clear()
            else:
                self.stop_tx()
                self.detach()
                self.target = s[:3]
        while not self.results.empty():
            gen, kind, value = self.results.get_nowait()
            if gen != self.generation:
                continue
            if kind == "error":
                self.stop_tx()
                self.notice = str(value)
            elif kind == "done":
                lease = self.lease
                self.stop_tx()
                self.notice = "RX"
                if lease and lease["frame"]:
                    try:
                        self.archive(lease["frame"], time.time(), lease["s"][1], "TX")
                    except OSError as exc:
                        self.notice = str(exc)
            elif kind == "ready":
                self.preparing = False
                # Older simulator fixtures supply only the first three values.
                pcm, frame, old = value[:3]
                guard=value[3] if len(value)>3 else None
                if guard and guard!=(repeat_months(w.prefs),Path(w.prefs.value('log_path',str(DEFAULT_PATH))).expanduser()):
                    self.notice=tr('Настройки повторов изменились. Повторите запрос TX.');continue
                if (
                    not s
                    or s != old
                    or w.held
                    or w.front.owner
                    or w.ft8.seq
                    or not w.audio
                    or not w.state[9]
                ):
                    self.notice = tr("Передача прервана")
                    continue
                self.lease = dict(
                    pcm=pcm, frame=frame, s=s, ack=False, sending=False, at=time.monotonic()
                )
                w.held = True
                w.audio.digital = True
                w.audio.held = True
                w.audio.queue.clear()
                w.send("OP 9000011 voice ")
        if self.lease:
            lease = self.lease
            if (
                not s
                or s[:3] != lease["s"][:3]
                or s[4:] != (0, 0)
                or not w.held
                or (lease["sending"] and s[3] != 1)
            ):
                self.stop_tx()
                self.notice = tr("Передача прервана")
            elif not lease["sending"]:
                if time.monotonic() - lease["at"] > 2:
                    self.stop_tx()
                    self.notice = tr("WOLF не подтвердил передачу")
                elif s[3] == 1 and lease["ack"]:
                    self.stream(lease)
                    self.notice = "TX"
                else:
                    try:
                        w.audio.send_digital(bytes(160))
                    except OSError as exc:
                        self.stop_tx()
                        self.notice = str(exc)
        if self.listener:
            self.harvest(self.listener)
        self.flush_archives()

    def payload(self, name):
        listener = self.listener
        frame = None
        if listener and listener.preview and self.last_frame is not listener.preview:
            self.last_frame = listener.preview
            frame = base64.b64encode(self.last_frame).decode()
        result=dict(
            name=name,
            status=" · ".join(v for v in (self.notice,
                (tr("Ожидание звука от WOLF") if name=="SSTV" and time.monotonic()-listener.arrival>2
                else listener.status) if listener else "") if v),
            text=listener.text if listener else "",
            frame=frame,
            param=self.param.get(name),
            sstvRx=self.sstv_rx,
            sstvPaused=self.sstv_paused,
            station=self.station,
            manual=self.manual,
            busy=bool(self.lease or self.preparing),
        )
        result.update(self.capture_payload());self.clear_image=False
        return result
