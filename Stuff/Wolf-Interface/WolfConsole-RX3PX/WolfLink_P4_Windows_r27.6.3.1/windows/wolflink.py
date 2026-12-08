# Child entry must precede Qt, audio and desktop imports (also for frozen DMG).
import sys
if __name__ == "__main__" and sys.argv[1:]==["--midi-worker"]:
    from midi_worker import main
    sys.exit(main())

if __name__ == "__main__" and len(sys.argv)>1 and sys.argv[1] in ("--iq-worker","--iq-inventory"):
    from iq_recovery import capture_main, inventory_main
    sys.exit(inventory_main() if sys.argv[1]=="--iq-inventory" else capture_main(*sys.argv[2:]))

from language import tr
import language
import sys
import time
try:import resource
except ImportError:resource=None
import json
import os
import queue
from link_health import LinkHealth
from receiver import FT8Slots, USBIQ, AudioSpectrum
from iq_recovery import IQRecovery
from ft8_control import FT8Control
from skimmers import Skimmers
from dxcluster import DXCluster
from station_feeds import StationFeeds
from settings import settings_dialog, iq_options
from shift_ptt import ShiftPTT
import re
from PySide6.QtCore import Qt, QTimer, QSettings, QIODevice, Signal
from pathlib import Path
from PySide6.QtGui import QIcon, QFontDatabase
from PySide6.QtNetwork import QTcpSocket, QAbstractSocket
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton, QSlider, QSpinBox,
    QVBoxLayout, QWidget, QGroupBox, QProgressBar)
from front import DesktopPanel
from transport import Sound
from audio_retirement import AudioRetirements, GuiHeartbeat
from voice import mic_eq_values
import cat_commands as cat

MODES = ["LSB","USB","CW","NFM","WFM","AM","SAM","SAM-L","SAM-U","DIGL","DIGU","IQ","LOOP","RTTY","DSB"]
CODES = dict(LSB=1,USB=2,CW=3,NFM=4,SAM=5,DIGL=6,IQ=8,DIGU=9)
STYLE = """
QWidget {background:#0c131a;color:#deecf1;font:14px 'Segoe UI'}
QMainWindow {background:#0c131a}
QGroupBox {background:#111f29;border:1px solid #30404c;border-radius:10px;margin-top:14px;padding:18px 10px 10px}
QGroupBox::title {subcontrol-origin:margin;left:14px;color:#9eb5c5}
QPushButton,QComboBox,QSpinBox,QLineEdit {background:#1b2a35;border:1px solid #3b5160;border-radius:6px;padding:7px}
QPushButton:hover {border-color:#5eddbf} QPushButton:pressed {background:#22655f}
QPushButton:disabled {color:#52636b} QLabel#brand {font-size:32px;font-weight:700} QLabel#freq {font-size:39px;color:#75efd0}
QLabel#status {color:#a9c3cf} QPushButton#ptt {background:#5a3029;color:#ffe2cc;font-weight:700}
QSlider::groove:horizontal {height:4px;background:#293d4b} QSlider::handle:horizontal {background:#65d9cb;width:13px;margin:-5px 0;border-radius:6px}
"""
def button(text, fn):
    b=QPushButton(text); b.clicked.connect(lambda checked=False: fn());return b

from digital import DigitalModes

class Panel(QMainWindow):
    serviceLine=Signal(str)
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WolfLink Professional r27.6.3.1 · P4 Windows")
        self.prefs=QSettings("WolfLink","P4Windows")
        self._settings_dialog=None
        self._settings_pending=False
        self._closing=False
        self._exit_pending=False
        self.ui_quiet_until=0.0
        language.select(self.prefs.value("language","ru"))
        if not self.prefs.contains("ft_call"):
            self.prefs.setValue("ft_call","")
        if self.prefs.value("cat_model","AUTO") not in cat.PROFILES:self.prefs.setValue("cat_model","AUTO")
        self.profile="AUTO";self.antenna_expected=None;self.antenna_deadline=0;self.antenna_query=0;self.audio=None;self.ready=False;self.held=False;self.state=[];self.laststate=0;self.last_meter=0;self.last_reply=0
        self.health=LinkHealth(log_path=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'WolfLinkP4'/'logs'/('radio_r27.6.3.1_'+time.strftime('%Y%m%d-%H%M%S')+f'-{time.time_ns()%1000000000:09d}.log'));self.health.event('SESSION WolfLink r27.6.3.1 / 1.27.631 · P4 Windows');self.want_connection=False;self.retry_at=0;self.retry_delay=2
        self.audio_retirements=AudioRetirements(self.health.persist)
        self.gui_heartbeat=GuiHeartbeat(self.health.persist)
        self.tuning_stats=cat.TuningStats(self.health.persist)
        self._audio_tune_anchor=None
        self._perf_at=time.monotonic();self._perf_cpu=time.process_time()
        from process_health import ProcessHealth
        self.process_health=ProcessHealth(self.health.persist,str(self.prefs.value('process_metrics',1)).lower() in ('1','true'))
        self.network_diagnostic='';self.analysis_pending=None;self.analysis_pending_since=0.;self.analysis_retries=0
        self.wire=QTcpSocket(self)
        self.wire.setReadBufferSize(65536)
        self.wire.connected.connect(self.connected);self.wire.disconnected.connect(self.offline)
        self.wire.errorOccurred.connect(self.socket_error)
        self.wire.readyRead.connect(self.read)
        root=QWidget();self.setCentralWidget(root);layout=QVBoxLayout(root);layout.setContentsMargins(24,18,24,18)
        title=QHBoxLayout();brand=QLabel("WolfLink");brand.setObjectName("brand");title.addWidget(brand)
        title.addWidget(QLabel("Professional"));title.addStretch()
        self.connect_btn=button(tr("Подключить"),self.toggle);title.addWidget(self.connect_btn)
        title.addWidget(button(tr("Настройки"),self.settings));layout.addLayout(title)
        self.status=QLabel(tr("Отключено"));self.status.setObjectName("status");self.status.setWordWrap(True);layout.addWidget(self.status)
        cards=QHBoxLayout();self.values=[];self.vfbuttons=[]
        for i,name in enumerate(["A","B"]):
            box=QGroupBox("VFO "+name);col=QVBoxLayout(box);hz=QLabel("—");hz.setObjectName("freq")
            hz.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont));col.addWidget(hz)
            select=button(tr("Выбрать ")+name,lambda n=i:self.control(cat.select_vfo,n));col.addWidget(select)
            cards.addWidget(box);self.values.append(hz);self.vfbuttons.append(select)
        layout.addLayout(cards)
        meterrow=QHBoxLayout();meterrow.addWidget(QLabel("S-METER"))
        self.meter=QProgressBar();self.meter.setRange(-140,0);self.meter.setFormat("—")
        self.meter.setStyleSheet("QProgressBar{border:1px solid #293d4b;border-radius:4px;text-align:center} QProgressBar::chunk{background:#247f71}")
        meterrow.addWidget(self.meter);layout.addLayout(meterrow)
        controls=QGroupBox(tr("Трансивер"));grid=QGridLayout(controls);layout.addWidget(controls)
        self.freq=QLineEdit();self.freq.setPlaceholderText(tr("Частота, Гц"));self.freq.returnPressed.connect(self.setfreq)
        grid.addWidget(self.freq,0,0,1,2);grid.addWidget(button(tr("Установить"),self.setfreq),0,2)
        self.step=QComboBox();self.step.addItems(["1","10","50","100","500","1000","10000"]);self.step.setCurrentText(str(self.prefs.value("step","100")))
        self.step.currentTextChanged.connect(lambda v:self.prefs.setValue("step",v))
        grid.addWidget(button("−",lambda:self.bump(-1)),0,3);grid.addWidget(self.step,0,4);grid.addWidget(button("+",lambda:self.bump(1)),0,5)
        self.mode=QComboBox();self.mode.addItems(list(CODES));self.mode.textActivated.connect(lambda m:self.control(cat.modulation,m))
        grid.addWidget(self.mode,1,0);self.ant=QComboBox();self.ant.addItems([tr("Антенна…"),"ANT 1","ANT 2","ANT 3","ANT 4"])
        self.ant.activated.connect(lambda i:self.set_antenna(i) if i else None);grid.addWidget(self.ant,1,1)
        self.sound_btn=button(tr("Включить звук"),self.sound);grid.addWidget(self.sound_btn,1,2)
        self.ptt=QPushButton(tr("Удерживать PTT"));self.ptt.setObjectName("ptt");self.ptt.pressed.connect(self.press);self.ptt.released.connect(self.release);grid.addWidget(self.ptt,1,3,1,2)
        grid.addWidget(button("RX",lambda:self.send("RX")),1,5)
        for i,(name,code) in enumerate([("MUTE","MT"),("LOCK","LK"),("SCAN","SC"),("XIT","XT"),("VOX","VX")]):
            box=QComboBox();box.addItems([name+"…",tr("Выкл"),tr("Вкл")])
            box.activated.connect(lambda n,c=code,b=box:(self.switch(c,n-1),b.setCurrentIndex(0)) if n else None)
            grid.addWidget(box,2,i)
        extra=QGroupBox(tr("Дополнительные функции CAT"));form=QGridLayout(extra);layout.addWidget(extra)
        self.param=QComboBox();self.param.addItems(list(cat.PARAMETERS));self.amount=QSpinBox()
        def limits():
            _,lo,hi,_=cat.PARAMETERS[self.param.currentText()]
            self.amount.setRange(lo,hi)
        self.param.currentIndexChanged.connect(limits);limits()
        form.addWidget(self.param,0,0);form.addWidget(self.amount,0,1)
        form.addWidget(button(tr("Установить"),lambda:self.control(cat.parameter,self.param.currentText(),self.amount.value())),0,2)
        form.addWidget(button(tr("Прочитать"),lambda:self.control(cat.parameter,self.param.currentText())),0,3)
        for i,(label,cmd) in enumerate([(tr("Диапазон −"),"BD"),(tr("Диапазон +"),"BU"),(tr("Состояние IF"),"IF"),(tr("Проверить CAT ID"),"ID")]):
            form.addWidget(button(label,lambda v=cmd:self.cat(v)),1,i)
        self.businfo=QLabel(tr("Ожидание CAT"));layout.addWidget(self.businfo)
        levels=QGroupBox(tr("Звук"));row=QHBoxLayout(levels);layout.addWidget(levels)
        self.sliders={}
        for name,label in [("volume",tr("Динамики Mac")),("gain",tr("Микрофон Mac"))]:
            row.addWidget(QLabel(label));sl=QSlider(Qt.Orientation.Horizontal);sl.setRange(0,10000 if name=="volume" else 100);self.sliders[name]=sl
            sl.setValue(int(self.prefs.value(name,70)));sl.valueChanged.connect(lambda v,k=name:self.level(k,v));row.addWidget(sl)
        term=QGroupBox(tr("CAT и сообщения"));row=QHBoxLayout(term);layout.addWidget(term)
        self.raw=QLineEdit();self.raw.setPlaceholderText("FA;");row.addWidget(self.raw)
        self.raw.returnPressed.connect(lambda:self.cat(self.raw.text()));row.addWidget(button("CAT",lambda:self.cat(self.raw.text())))
        row.addWidget(button(tr("На дисплей Wolf"),lambda:self.send("MSG "+self.raw.text())))
        self.note=QLabel("");self.note.setWordWrap(True);layout.addWidget(self.note)
        self.timer=QTimer(self);self.timer.setTimerType(Qt.TimerType.PreciseTimer);self.timer.timeout.connect(self.tick);self.timer.start(180)
        QApplication.instance().applicationStateChanged.connect(lambda state:self.release() if state!=Qt.ApplicationState.ApplicationActive and not (getattr(self,"ft8",None) and self.ft8.seq) else None)
        self.resize(880,520)

        self.audio_wanted=True;self.protocol=""
        self.vfo_refresh=cat.VfoRefresh()
        self.vfo_memory=cat.VfoMemory();self.vfo_saved_at=0;self.vfo_saved_value=None;self.vfo_restore_key=None
        self.decoder=FT8Slots();self.iq=IQRecovery(self.health.persist);self.audio_spectrum=AudioSpectrum();self.tx_spectrum=AudioSpectrum();self.analysis_context=None
        self.ftrows=[];self.ftstatus=""
        self.front=DesktopPanel(self)
        self.ft8=FT8Control(self)
        from log_sync import SyncEngine
        self.log_sync=SyncEngine(logger=self.health.persist);self.log_sync.start()
        self.digital=DigitalModes(self)
        from midi_control import MidiControl
        self.midi=MidiControl(self)
        self.shift_ptt=ShiftPTT(self)
        self.skimmers=Skimmers(self)
        self.dxcluster=DXCluster(self)
        self.station_feeds=StationFeeds(self)
        self.station_feeds.updated.connect(self.front.stationInfo.emit)
        self.station_feeds.proUpdated.connect(self.front.proInfo.emit)
        self.audio_settings=None
        self.takeCentralWidget()
        # Keep existing control state/callbacks alive while removing the Tools UI.
        self._control_state=root
        root.setParent(self);root.hide()
        wrapper=QWidget();stack=QVBoxLayout(wrapper)
        stack.addWidget(self.front.view,1)
        stack.addWidget(self.note)
        self.setCentralWidget(wrapper)
        self.front_timer=QTimer(self)
        self.front_timer.timeout.connect(self.front.update_controls)
        self.front_timer.start(70)
        self.analysis_timer=QTimer(self)
        self.analysis_timer.timeout.connect(self.analysis_tick)
        fps=max(5,min(20,int(self.prefs.value("iq_fps",15))))
        self.analysis_timer.start(round(1000/fps))
        self.resize(1180,850)
        self.setMinimumSize(480,380)
        geometry=self.prefs.value("main_geometry",None)
        if geometry:self.restoreGeometry(geometry)

    def audio_device(self,kind,inventory):
        name=self.prefs.value(kind+"_name",None)
        if name is None:
            old=int(self.prefs.value(kind,-1))
            if kind=="input" and old==-2:return -2
            return old if 0<=old<len(inventory) and inventory[old]["max_"+kind+"_channels"] else -1
        if kind=="input" and name=="@disabled":return -2
        if not name:return -1
        return next((i for i,dev in enumerate(inventory) if dev["name"]==name and dev["max_"+kind+"_channels"]),-1)

    def configure_voice(self):
        if self.audio:
            self.audio.voice.set_equalizer(mic_eq_values(self.prefs))
            self.audio.voice_cutoff=int(self.prefs.value("voice_cutoff",0))
            self.audio.voice_settings=(max(0,min(30,int(self.prefs.value('voice_reduction',8)))),
                                      max(0,min(6,int(self.prefs.value('voice_presence',3)))))

    def settings(self, initial_page=None):
        # Return from the WebChannel slot before constructing/activating Qt windows.
        if self._settings_pending or self._exit_pending:
            return
        self._settings_pending=True
        waiting=tr('Настройки/LOG: ожидание безопасного интервала RX…')
        if self.ft8.critical():self.note.setText(waiting)
        def show_settings():
            if self.ft8.critical():
                if not self._closing and not self._exit_pending:QTimer.singleShot(100,self,show_settings)
                else:self._settings_pending=False
                return
            self._settings_pending=False
            if self.isVisible() and not self._closing and not self._exit_pending:
                if hasattr(self.note,"text") and self.note.text()==waiting:self.note.clear()
                self.shift_ptt.cancel()
                self.guard_window_audio("open")
                opened=time.monotonic()
                settings_dialog(self, initial_page)
                self.health.persist(f"UI settings build/open_ms={(time.monotonic()-opened)*1000:.1f}")
        QTimer.singleShot(0,self,show_settings)

    def guard_window_audio(self, phase):
        # Keep render/serialization bursts away from Cocoa focus transitions.
        self.ui_quiet_until=time.monotonic()+.25
        audio=self.audio
        if not audio or not audio.stream:return
        audio.guard_ui_transition()
        before=(audio.underruns,audio.host_underruns,audio.lost,audio.trimmed)
        def measure():
            if self.audio is not audio:return
            after=(audio.underruns,audio.host_underruns,audio.lost,audio.trimmed)
            delta=tuple(b-a for a,b in zip(before,after))
            self.health.event(f'UI {phase}: Δbuffer={delta[0]} ΔCoreAudio={delta[1]} ΔUDP={delta[2]} Δtrim={delta[3]}')
        QTimer.singleShot(1000,self,measure)

    def socket_error(self,_):
        message=self.wire.errorString();self.note.setText(message);self.health.event(message)
        if self.want_connection:self.schedule_reconnect()
    def schedule_reconnect(self):
        if self._exit_pending or self._closing:return
        if self.want_connection and bool(int(self.prefs.value('reconnect',1))):
            self.retry_at=time.monotonic()+self.retry_delay;self.retry_delay=min(15,self.retry_delay*2)
        elif self.want_connection:
            self.want_connection=False
    def toggle(self):
        if self._exit_pending or self._closing:return
        if self.want_connection or self.wire.state()!=QTcpSocket.SocketState.UnconnectedState:
            self.want_connection=False;self.retry_at=0;self.release();self.wire.abort();return
        self.want_connection=True;self.retry_delay=2;self.open_connection()
    def open_connection(self):
        if self._closing or self._exit_pending:return
        self.audio_retirements.poll()
        if self.audio_retirements.data_pending:
            self.retry_at=time.monotonic()+.5
            self.note.setText(tr("Остановка прежнего UDP/анализа · повтор подключения"));return
        self.retry_at=0;self.health.started=time.monotonic();self.health.event(tr('TCP: попытка подключения'))
        self.connect_btn.setText(tr("Отмена"));self.wire.connectToHost(str(self.prefs.value("host","wolflink.local")),47120, QIODevice.OpenModeFlag.ReadWrite, QAbstractSocket.NetworkLayerProtocol.IPv4Protocol)
    def connected(self):
        if self._closing or self._exit_pending:self.wire.abort();return
        self.health.connected()
        self.wire.setSocketOption(QAbstractSocket.SocketOption.LowDelayOption,1)
        self.wire.setSocketOption(QAbstractSocket.SocketOption.KeepAliveOption,1)
        try:self.audio=Sound(self.wire.peerAddress().toString().removeprefix("::ffff:"))
        except OSError as e:self.wire.abort();self.note.setText(str(e));return
        self.configure_voice()
        self.audio.muted=not self.audio_wanted
        self.audio.analysis=self.decoder
        self.tx_spectrum=AudioSpectrum()
        self.audio.tx_spectrum=self.tx_spectrum
        self.audio.spectrum=self.audio_spectrum
        self.audio.set_profile(self.prefs.value("audio_profile","adaptive"))
        for k in ["volume","gain"]:setattr(self.audio,k,int(self.prefs.value(k,70))/100)
        # A stale CoreAudio owner must not prevent a new CAT/UDP session.
        self.audio.local_audio_deferred=self.audio_retirements.driver_pending
        if not self.audio.local_audio_deferred:self.audio.enable_devices()
        else:self.health.persist('AUDIO deferred: previous driver still closing; CAT/UDP reconnect allowed')
        self.send(f"HELLO {self.audio.port} {self.prefs.value('key_r4','123')}",True)
    def offline(self):
        self.tuning_stats.cancel();self._audio_tune_anchor=None
        if self.vfo_memory.busy:self.vfo_memory.cancel()
        self.vfo_refresh.cancel()
        self.digital.clear()
        self.ft8.stop(tr("FT8 остановлен: отключение"));self.skimmers.reset()
        if self.ready:self.health.drops+=1;self.health.event(tr('TCP разорван; передача остановлена'))
        self.analysis_pending=None;self.analysis_retries=0;self.audio_settings=None
        self.schedule_reconnect()
        self.decoder.tune(None);self.iq.stop();self.analysis_context=None;self.ftrows=[]
        self.front.owner=None;self.front.offline.emit()
        self.profile="AUTO";self.antenna_expected=None;self.businfo.setText(tr("Ожидание CAT"));self.ready=self.held=False;self.state=[];self.laststate=0;self.connect_btn.setText(tr("Подключить"))
        self.close_audio(wait=False)
        self.sound_btn.setText(tr("Включить звук"));self.status.setText(tr("Отключено"))
        for label in self.values:label.setText("—")
    def close_audio(self,wait=True):
        audio=self.audio
        if audio is not None:
            self.audio=None
            self.audio_retirements.begin(audio)
        if wait:self.audio_retirements.wait()

    def send(self,line,login=False):
        if (not self.ready and not login) or self.wire.state()!=QTcpSocket.SocketState.ConnectedState or '\n' in line or '\r' in line:return
        if self.wire.bytesToWrite()>16384:
            self.health.event(tr('Очередь TCP переполнена'));QTimer.singleShot(0,self.wire.abort);return
        self.wire.write((line+"\n").encode())
        if line in ('RX','HOLD','PING') or line.startswith(('OP ','HELLO ')):self.wire.flush()
    def read(self):
        for _ in range(64):
            if not self.wire.canReadLine():break
            line=bytes(self.wire.readLine()).decode(errors="replace").rstrip("\r\n")
            if len(line)>8192:self.health.event(tr('Слишком длинный ответ P4'));self.wire.abort();return
            self.health.packet()
            if line.startswith(('SKIM_','SPOT ')):
                self.skimmers.line(line);self.serviceLine.emit(line);continue
            if line.startswith(('AUDIO ','AUDIO_OK','AUDIO_ERROR')):
                if line.startswith('AUDIO '):
                    try:
                        values=list(map(int,line.split()[1:]))
                        if len(values)==3:self.audio_settings=values
                    except ValueError:pass
                self.serviceLine.emit(line);continue
            if line.startswith(('NET ','AT ')):
                self.network_diagnostic=(line if line.startswith('NET ') else self.network_diagnostic.split('\n')[0]+'\n'+line)
                self.health.persist(line);continue
            if line.startswith("READY ") and self.audio:
                self.audio.token=int(line.split()[1]);self.ready=True;self.retry_delay=2;self.connect_btn.setText(tr("Отключить"));self.note.setText(tr("Соединение установлено"))
                self.send("PANEL");self.send("AUDIO GET");self.send("SKIM GET");self.front.sync()
                self.send("PROFILE "+str(self.prefs.value("cat_model","AUTO")))
            elif line.startswith("PANELSTATE "):
                self.front.state.emit(line[11:])
            elif line.startswith("ACK "):
                _,num,status,*msg=line.split(" ",3)
                self.tuning_stats.ack(int(num),int(status),time.monotonic())
                self.vfo_refresh.ack(int(num),int(status))
                was_restoring=self.vfo_memory.busy
                self.vfo_memory.ack(int(num),int(status))
                if was_restoring and not self.vfo_memory.busy:self.health.event(f"VFO restore: ACK {status}, aborted")
                if num=="9200000":self.health.event(f"VFO refresh CAT ACK {status}: {msg[0] if msg else ''}")
                self.digital.ack(int(num),int(status))
                self.ft8.acknowledged(int(num),int(status),msg[0] if msg else "")
                self.front.acknowledge(int(num),int(status),msg[0] if msg else "")
            elif line.startswith("BUS "):
                _,profile,detected,offered,failed=line.split()
                if profile!=self.profile:
                    self.profile=profile;self.mode.clear()
                    self.mode.addItems(list(cat.MODE_TS if profile=="WOLF-TS2000" else cat.MODE_FT))
                self.businfo.setText(tr('CAT {profile} · по ID: {detected} · ответов с командой в буфер I²C: {offered} · коротких записей: {failed}').format(profile=profile, detected=detected, offered=offered, failed=failed))
            elif line.startswith("STATE\t"):
                parts=line.split("\t",14)
                if len(parts)!=15:continue
                self.state=list(map(int,parts[1:14]));self.laststate=time.monotonic()
                a,fa,fb,ma,mb,tx,tune,split,online,codec,rssi,frames,reply=self.state
                self.tuning_stats.observe(self.state,self.laststate)
                self.audio_retune(a,fa,fb,ma,mb,tx,tune,online)
                for i,hz in enumerate([fa,fb]):
                    label=f"{hz:,}".replace(","," ") if online and hz>0 else "—"
                    if self.values[i].text()!=label:self.values[i].setText(label)
                    label=tr("Активен") if online and a==i else tr("Выбрать ")+"AB"[i]
                    if self.vfbuttons[i].text()!=label:self.vfbuttons[i].setText(label)
                refresh=self.vfo_refresh.observe(self.state,self.laststate,
                    busy=bool(self.held or self.front.owner or self.ft8.seq or self.digital.preparing or self.digital.tuning or self.digital.lease))
                if refresh:
                    op,hz=refresh;self.send(f"OP 9200000 {op} {hz}")
                    self.health.event(f"VFO refresh {op}: {hz} Hz (unchanged)")
                m=ma if a==0 else mb
                self.decoder.tune(self.ft_context((a,(fa,fb)[a],m)) if online and a in (0,1) and tx==0 and tune==0 else None)
                if online and 0<=m<len(MODES):
                    index=self.mode.findText(MODES[m])
                    if self.mode.currentIndex()!=index:self.mode.setCurrentIndex(index)
                tag=("TX" if tx==1 else "RX" if tx==0 else "…") if online else tr("Ожидание Wolf")
                signal = tr('Wi-Fi {rssi} дБм').format(rssi=rssi) if -127 < rssi < 0 else tr("Wi-Fi подключён")
                self.status.setText(f"{tag}   ·   {signal}   ·   I²C {frames}   ·   ES8311 {('OK' if codec else tr('ошибка'))}")
                if parts[14] and getattr(self,"reply_id",None)!=reply:
                    answer=parts[14].rstrip(";");antenna_displayed=False
                    if self.antenna_expected is not None and answer.startswith("AN"):
                        digits=answer[2:]
                        if digits.isdigit():
                            actual=int(digits)+1
                            self.ant.setCurrentIndex(actual if 1<=actual<=4 else 0)
                            self.note.setText(tr('Запрошена ANT {antenna_expected}, Wolf сообщил ANT {actual}').format(antenna_expected=self.antenna_expected, actual=actual))
                            self.antenna_expected=None;antenna_displayed=True
                    reading=re.fullmatch(r"SM[23](-?\d+);?",parts[14])
                    if reading:
                        db=-abs(int(reading[1]));self.meter.setValue(max(-140,db));self.meter.setFormat(tr('{db} дБм').format(db=db));self.last_reply=time.monotonic()
                    elif not answer.startswith("AN") or not antenna_displayed:self.note.setText(parts[14])
                self.reply_id=reply
            elif line.startswith("ERR ") and self.held:
                reason=line[4:]
                if reason=='Удержание завершено' and self.ft8.keyed:self.ft8.recover_slot('P4: '+reason)
                else:self.release('P4: '+reason)
                self.note.setText(reason)
            elif line!="PONG":self.note.setText(line)
        if self.wire.canReadLine():QTimer.singleShot(0,self.read)
    def audio_retune(self,a,fa,fb,ma,mb,tx,tune,online):
        # Only playback, not decoder slots or the TX path. Confirmed radio STATE.
        if not online or a not in (0,1) or tx or tune or not self.audio or not self.audio.stream or self.audio.held:
            self._audio_tune_anchor=None;return
        context=(a,(fa,fb)[a],(ma,mb)[a])
        if context[1]<=0:return
        previous=self._audio_tune_anchor
        if previous is None:self._audio_tune_anchor=context;return
        if previous[0]!=a or previous[2]!=context[2] or abs(previous[1]-context[1])>=2000:
            self._audio_tune_anchor=context;self.audio.request_retune()

    def switch(self,code,value):
        if self.profile=="AUTO":
            self.note.setText(tr("Ожидание ответа CAT ID"));return
        self.cat(code+str(value))
    def control(self,encode,*args):
        if self.profile=="AUTO":
            self.note.setText(tr("Ожидание ответа ID. Проверьте CAT ID или выберите профиль в настройках."));return False
        try:self.cat(encode(self.profile,*args));return True
        except (ValueError,KeyError) as e:self.note.setText(str(e));return False
    def set_antenna(self,i):
        if self.control(cat.antenna,i):
            self.antenna_expected=i;self.antenna_deadline=time.monotonic()+4;self.antenna_query=time.monotonic()+.55
        self.ant.setCurrentIndex(0)
    def cat(self,cmd):
        if self.restore_busy:return
        if re.fullmatch(r"(?:FA|FB|VS)\d+;?",cmd.strip(),re.I):self.vfo_memory.operator()
        self.vfo_refresh.cancel()
        if not self.ready:self.note.setText(tr("Подключитесь к плате"));return
        self.send("CAT "+cmd.strip())
    def setfreq(self):
        try:hz=int(self.freq.text().replace(" ",""))
        except ValueError:self.note.setText(tr("Введите частоту в герцах"));return
        self.tune(hz)
    def tune(self,hz):
        if self.state and self.state[0] in (0,1) and 0<hz<10**11:self.control(cat.frequency,self.state[0],hz)
    def bump(self,d):
        if self.state and self.state[0] in (0,1):
            hz=self.state[1+self.state[0]]
            if hz>0:self.tune(hz+d*int(self.step.currentText()))
    def level(self,k,v):
        self.prefs.setValue(k,v)
        slider=self.sliders[k]
        slider.blockSignals(True);slider.setValue(v);slider.blockSignals(False)
        if self.audio:setattr(self.audio,k,v/100)
        self.front.sync()
    def sound(self):
        if not self.ready or not self.audio:return
        self.audio_wanted=not self.audio_wanted
        # Listening is independent from FT RX/TX and the radio connection.
        self.audio.muted=not self.audio_wanted
        if not self.audio_wanted and not (self.audio.digital or self.ft8.seq or self.digital.preparing or self.digital.lease):
            self.release()  # preserve manual voice/PTT safety when muting
        self.sound_btn.setText(tr("Выключить звук") if self.audio_wanted else tr("Включить звук"))
        self.audio_service(time.monotonic())

    def audio_service(self,now):
        audio=self.audio
        if not audio:return
        if not audio.devices:
            if self.audio_retirements.driver_pending:return
            if self._closing or self._exit_pending:return
            audio.enable_devices()
            audio.local_audio_deferred=False
            self.health.persist('AUDIO recovered: previous driver released')
        devices=audio.devices
        while True:
            try:event=devices.events.get_nowait()
            except queue.Empty:break
            self.health.persist(event)
        if devices.inventory is not None:self.audio_inventory=devices.inventory
        # Every device operation is granted by the GUI only in fresh free RX.
        # Digital UDP never depends on completion of a local CoreAudio operation.
        safe=bool(self.ready and len(self.state)>=10 and self.state[5:7]==[0,0]
                  and self.state[8] and self.state[9] and 0<=now-self.laststate<=.5
                  and not self.held and not audio.held and not self.front.owner
                  and not self.ft8.seq and not self.ft8.keyed and not self.ft8.sending
                  and not getattr(self.ft8,"pending_manual",None) and self.ft8.rx_pending is None
                  and not self.digital.lease and not self.digital.preparing and not self.digital.tuning
                  and not self.restore_busy and not self._closing)
        prefs=[]
        for kind in ('input','output'):
            name=self.prefs.value(kind+'_name',None)
            if name is None:
                try:name=int(self.prefs.value(kind,-1))
                except (ValueError,TypeError):name=-1
                # Migrate legacy index once the worker has a real inventory.
                inv=devices.inventory
                if inv and 0<=name<len(inv) and inv[name]['max_'+kind+'_channels']:
                    name=inv[name]['name'];self.prefs.setValue(kind+'_name',name)
                elif name==-2 and kind=='input':name='@disabled';self.prefs.setValue(kind+'_name',name)
                elif name==-1:name='';self.prefs.setValue(kind+'_name',name)
            prefs.append(name)
        devices.service(self.audio_wanted,prefs,safe)
    def press(self):
        if self.audio and self.audio.device_busy:
            self.note.setText(tr("Звуковое устройство переключается · дождитесь RX"));return
        if self.tuning_stats.pending:
            self.note.setText(tr("Дождитесь подтверждения частоты WOLF"));return
        if self.restore_busy or self.front.owner:return
        self.vfo_memory.operator();self.vfo_refresh.cancel()
        self.ft8.stop(tr("FT8 остановлен: ручная PTT"))
        if not self.ready or not self.audio or self.profile=="AUTO" or not self.state or not self.state[8]:return
        self.held=self.audio.held=True;self.audio.queue.clear();self.send("PTT" if self.audio.microphone else "PTT-RADIO")
    def release(self,reason=None):
        if hasattr(self,"digital"):self.digital.stop_tx()
        if hasattr(self,"ft8"):self.ft8.stop(reason)
        if hasattr(self,"front"):self.front.cancel()
        if self.held:self.held=False;self.send("RX")
        if self.audio:self.audio.held=False
    def ft_context(self,ctx):
        if ctx and ctx[2] in (9,10) and self.protocol in ("","FT4","FT8","FT2") and not self.digital.tuning:
            return (*ctx,self.protocol) if self.protocol in ("FT4","FT2") else ctx
        return None

    def iq_safe(self, rx):
        return bool(rx and not self.held and not self.front.owner and not (self.audio and self.audio.held)
                    and not self.ft8.seq and not self.ft8.critical() and not self.digital.lease
                    and not self.digital.preparing and not self.digital.tuning and not self.restore_busy
                    and not self._closing)

    def restart_iq(self):
        self.iq.restart();self.health.persist('USB IQ: manual restart requested (safe RX gate)')

    def analysis_can_publish(self,now):
        if self.analysis_pending is None:return True
        if now-self.analysis_pending_since<3.:return False
        if self.analysis_retries>=2:return False
        self.analysis_retries+=1
        self.health.persist(f'GUI analysis ACK timeout: seq={self.analysis_pending}; retry={self.analysis_retries}/2')
        return True

    def analysis_tick(self):
        ctx=None
        rx=False
        if self.ready and self.state and time.monotonic()-self.laststate<1.5:
            a,fa,fb,ma,mb,tx,tune,_,online=self.state[:9]
            if online and a in (0,1) and (fa,fb)[a]>0:
                ctx=(a,(fa,fb)[a],(ma,mb)[a]);rx=(tx==0 and tune==0)
        mode=ctx[2] if ctx else None
        ft=self.ft_context(ctx)
        self.decoder.tune(ft if rx else None)
        if (ctx,self.protocol)!=self.analysis_context:
            self.ftrows=[];self.ftstatus=tr("Ожидание полного интервала 15 с UTC").replace("15",{"FT2":"3.75","FT4":"7.5"}.get(self.protocol,"15"))
            self.analysis_context=(ctx,self.protocol)
        if ft:
            while self.decoder.results:
                epoch,msg,rows=self.decoder.results.popleft()
                if epoch is self.decoder.selection[1]:
                    self.ftstatus=msg;self.ftrows=(self.ftrows+rows)[-60:]
                    self.ft8.ingest(rows)

        view=str(self.prefs.value("iq_view","auto"))
        pan_enabled=bool(int(self.prefs.value("pan_enabled",1)))
        iq_enabled=bool(int(self.prefs.value("iq_enabled",0)))
        is_iq=iq_enabled and pan_enabled and view!="off" and (not ft or view=="always")
        device=str(self.prefs.value("iq_device",USBIQ.AUTO) or USBIQ.AUTO)
        opts=iq_options(self.prefs)
        source=str(self.prefs.value("iq_vfo","active"))
        source_vfo=(0 if source=="A" else 1 if source=="B" else ctx[0]) if ctx else None
        center=self.state[1+source_vfo] if source_vfo is not None else 0
        self.station_feeds.set_frequencies(ctx[1] if ctx else 0,center if is_iq else (ctx[1] if ctx else 0),self.state[3+source_vfo] if is_iq and source_vfo is not None else mode,self.protocol)
        iq_context=(source_vfo,rx,is_iq)
        if iq_context!=getattr(self,"iq_context",None):
            self.iq_context=iq_context;self.iq.clear()
        # USB device operations run only in a separate process. Keep an existing
        # capture alive during TX, but defer open/restart/selection to safe RX.
        iq_safe=self.iq_safe(rx and 0<=time.monotonic()-self.laststate<=.5)
        self.iq.select(device if is_iq and ctx else None,opts["fft"],
                       max(5,min(20,int(self.prefs.value("iq_fps",15)))),allowed=iq_safe or not self.ready,lang=language.current)
        name=self.protocol
        show_mode=name if name in ('Olivia','SSTV','WEFAX','RTTY','PSK31','PSK63','PSK125','CW') else ''
        self.digital.listen(show_mode,ctx,bool(rx and show_mode and not self.digital.tuning))
        now=time.monotonic()
        publish=now>=self.ui_quiet_until and not self._settings_pending and not (self._settings_dialog is not None and self._settings_dialog.isVisible()) and self.analysis_can_publish(now)
        if not publish:return
        tuning=getattr(self,'tuning_stats',None)
        tuning=bool(tuning and tuning.quiet(now))
        if tuning and now-getattr(self,'_last_analysis_publish',0)<.12:return
        self._last_analysis_publish=now
        iqdata=self.iq.snapshot() if is_iq and rx else {}
        ft_info=self.ftstatus if rx else tr("Пауза · ожидание приёма")
        if iqdata.get("fresh"):
            payload=dict(kind="iq",hz=center,options=opts,**iqdata)
            if ft:payload.update(rows=self.ftrows,ft_info=ft_info)
        elif ft:
            payload=dict(kind="ft",info=ft_info,rows=self.ftrows)
        else:payload=dict(kind="none")
        self.analysis_sequence=getattr(self,'analysis_sequence',0)+1
        if bool(int(self.prefs.value('af_enabled',1))):
            transmitting=bool(ctx and not rx)
            source=self.tx_spectrum if transmitting else self.audio_spectrum
            snapshot=source.snapshot()
            if transmitting and not (self.audio and self.audio.held):
                snapshot.update(fresh=False,data='')
            payload['audio']=dict(**snapshot,tx=transmitting,digital=transmitting and mode in (9,10,13),
                                  tones=[item['hz'] for item in self.ft8.plan] if transmitting and self.ft8.sending else [],
                                  span=int(self.prefs.value('af_span',8000)),floor=int(self.prefs.value('af_floor',-100)),
                                  ceiling=int(self.prefs.value('af_ceiling',0)))

        payload['digitalMode']=self.digital.payload(show_mode) if show_mode else None
        payload['frequencyHints']=self.digital.frequency_hints(name or ('FT8' if ft else 'CW' if mode==2 else ''))
        payload['iq_status']=self.iq.indicator(iq_enabled,paused=bool(iq_enabled and (not is_iq or not ctx or not rx or (not iq_safe and not self.iq.stream))))
        payload['protocol']=self.protocol
        # Internet spot lists do not need the audio/FFT refresh rate. Reuse the
        # snapshot for 500 ms, immediately refresh on mode or connection changes.
        spot_key=(mode,self.ready)
        if spot_key!=getattr(self,'_spot_key',None) or (not tuning and now-getattr(self,'_spot_at',0)>=.5):
            self._spot_key=spot_key;self._spot_at=now
            self._spot_snapshot=(self.skimmers.payload(),self.dxcluster.payload(mode))
        payload['skimmers'],payload['dx']=self._spot_snapshot
        payload['pan_enabled']=pan_enabled
        payload['mode']=mode
        payload['sequence']=self.analysis_sequence;self.analysis_pending=self.analysis_sequence;self.analysis_pending_since=now
        self.front.analysis.emit(json.dumps(payload,ensure_ascii=False))

    @property
    def restore_busy(self):return self.vfo_memory.busy
    def vfo_blocked(self):
        return bool(self.held or self.front.owner or (self.audio and self.audio.held) or self.ft8.seq or self.ft8.keyed or self.ft8.sending or getattr(self.ft8,"pending_manual",None) or self.ft8.rx_pending is not None or self.digital.lease or self.digital.preparing or self.digital.tuning or self._closing or (self._settings_dialog is not None and self._settings_dialog.ota.busy))
    def vfo_key(self):
        return 'vfo_memory/'+str(self.prefs.value('host','wolflink.local'))+'/'+self.profile
    def remember_vfo(self,now):
        memory=self.vfo_memory
        if not self.ready or not 0<=now-self.laststate<=.5:
            if memory.busy:memory.cancel();self.health.event('VFO restore: stale STATE; aborted')
            return
        key=self.vfo_key()
        if memory.busy and key!=self.vfo_restore_key:memory.cancel();return
        saved=None
        if not memory.done:
            try:saved=json.loads(str(self.prefs.value(key,'null')))
            except (ValueError,TypeError):pass
        blocked=self.vfo_blocked();was_busy=memory.busy
        command=memory.advance(self.state,self.profile,now,saved,blocked)
        if command:
            self.vfo_restore_key=key;self.vfo_refresh.cancel()
            num,op,value=command;self.send(f'OP {num} {op} {value}');self.health.event(f'VFO restore: {op} {value}');return
        if was_busy and not memory.busy:self.health.event('VFO restore: '+('aborted' if memory.failed else 'confirmed'))
        self.save_vfo_snapshot(now)
    def save_vfo_snapshot(self,now,force=False):
        if (not self.ready or not 0<=now-self.laststate<=.5 or self.vfo_memory.busy or self.vfo_memory.failed or not self.vfo_memory.done or self.vfo_blocked()):return
        state=self.vfo_memory.snapshot(self.state,self.profile);key=self.vfo_key()
        if state is not None and (key,state)!=self.vfo_saved_value and (force or now-self.vfo_saved_at>=1):
            self.prefs.setValue(key,json.dumps(state));self.vfo_saved_at=now;self.vfo_saved_value=(key,state)

    def tick(self):
        now=time.monotonic()
        self.gui_heartbeat.touch(now)
        self.audio_retirements.poll(now)
        if self._exit_pending:
            if not self.audio_retirements.items:QTimer.singleShot(0,self,self.close)
            return
        last=getattr(self,'last_main_tick',now);self.last_main_tick=now
        if now-last>.40:self.health.event(f'GUI timer gap={(now-last)*1000:.0f} ms; STATE age={now-self.laststate:.3f}s; TCP pending={self.wire.bytesToWrite()}')
        # Heartbeat first; do not make it wait behind display or audio queries.
        if self.ready:self.send('HOLD' if self.held else 'PING')
        if now-getattr(self,'_perf_at',now)>=30:
            cpu=time.process_time();pct=100*(cpu-self._perf_cpu)/(now-self._perf_at)
            peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024**2 if sys.platform=='darwin' else 1024) if resource else 0
            if sys.platform=='win32':
                try:
                    import psutil
                    memory=psutil.Process().memory_info();peak=getattr(memory,'peak_wset',memory.rss)/1048576
                except Exception:pass
            self.health.persist(f'PERF main_cpu_pct={pct:.1f} peak_rss_mib={peak:.1f}')
            if self.audio:self.health.persist(self.audio.diagnostic())
            self.health.persist(self.tuning_stats.diagnostic())
            self._perf_at=now;self._perf_cpu=cpu
        self.tuning_stats.expire(now)
        self.remember_vfo(now)
        self.audio_service(now)
        from logbook import DEFAULT_PATH
        # No I2C means no local radio session; online LOG is a Mac service.
        # Do not use a fictitious RX state to authorize radio operations.
        radio_live=bool(self.ready and len(self.state)>=9 and self.state[8])
        self.log_sync.update(self.prefs.value("log_path",str(DEFAULT_PATH)), not self._closing and not self.held and not self.ft8.critical() and not self.digital.lease and not self.digital.preparing and not self.digital.tuning and not self.front.owner and not self.tuning_stats.quiet(now) and (not radio_live or bool(now-self.laststate<.7 and self.state[5:7]==[0,0])))
        if self.ready and not self.ft8.critical() and time.monotonic()-getattr(self,"audio_info_at",0)>1:
            self.front.sync(False);self.audio_info_at=time.monotonic()
        if self.ready and not self.ft8.critical() and not self.tuning_stats.quiet(now) and time.monotonic()-getattr(self,'diag_at',0)>5:
            self.send('DIAG');self.send('AUDIO GET');self.diag_at=time.monotonic()
        now=time.monotonic()
        if self.antenna_expected is not None and now>=self.antenna_deadline:
            self.note.setText(tr("Ответ на запрос антенны не получен"));self.antenna_expected=None
        if self.antenna_expected is not None and now>=self.antenna_query:
            self.cat("AN");self.antenna_query=now+.8
        if self.antenna_expected is None and self.ready and self.state and self.state[8] and self.state[5]==0 and not self.held and not self.tuning_stats.quiet(now) and now-self.last_meter>1.2:
            self.send("METER");self.last_meter=now
        if now-self.last_reply>3:self.meter.setValue(-140);self.meter.setFormat("—")
        if self.ready and self.laststate and now-self.laststate>2 and not self.ft8.seq:self.release(tr('FT8 остановлен: устаревшие данные WOLF')+f' ({now-self.laststate:.3f}s)')
        if self.wire.state()==QTcpSocket.SocketState.ConnectedState and self.health.expired(self.ready):
            self.health.event(tr('Нет сообщений P4: тайм-аут TCP'));self.release(tr('Нет сообщений P4: тайм-аут TCP'));self.wire.abort()
        if self.want_connection and self.wire.state() in (QTcpSocket.SocketState.HostLookupState,QTcpSocket.SocketState.ConnectingState) and now-self.health.started>8:
            self.wire.abort();self.schedule_reconnect()
        if self.retry_at and now>=self.retry_at and self.wire.state()==QTcpSocket.SocketState.UnconnectedState:self.open_connection()
        self.ptt.setText(tr("PTT · микрофон Mac") if self.audio and self.audio.microphone else tr("PTT · без звука Mac"))
        self.ptt.setEnabled(bool(self.ready and self.audio and self.profile!="AUTO" and self.state and self.state[8] and not self.audio.device_busy and (self.held or self.state[5:7]==[0,0]) and (not self.audio.stream or self.state[9])))
        if self.wire.state()==QTcpSocket.SocketState.UnconnectedState:
            self.connect_btn.setText(tr('Повтор через {value} с · отмена').format(value=max(0, int(self.retry_at - now) + 1)) if self.retry_at else tr("Подключить"))
    def closeEvent(self,event):
        if self._closing:event.accept();return
        d=self._settings_dialog
        if d is not None and (d.ota.busy or d.extra.manual_result is not None):
            event.ignore();return
        # Keep the event loop responsive while the native close barrier is pending.
        if not self._exit_pending:
            self._exit_pending=True
            self.save_vfo_snapshot(time.monotonic(),True)
            self.want_connection=False;self.retry_at=0
            self.release();self.send("RX");self.wire.flush()
            self.wire.disconnectFromHost()
            self.ready=False
            self.close_audio(wait=False)
        self.audio_retirements.poll()
        if self.audio_retirements.items:
            self.note.setText(tr("Завершение звука · ожидается CoreAudio"))
            event.ignore();return
        self.shutdown()
        event.accept()

    def shutdown(self):
        if self._closing:return
        d=self._settings_dialog
        self._closing=True
        self.save_vfo_snapshot(time.monotonic(),True)
        # First stop new radio actions, then unkey BEFORE any potentially slow cleanup.
        self.want_connection=False;self.retry_at=0
        for timer in (self.timer,self.front_timer,self.analysis_timer,self.shift_ptt.timer,self.ft8.timer,self.digital.timer):timer.stop()
        self.shift_ptt.cancel()
        self.release();self.send("RX");self.wire.flush()
        self.log_sync.close()
        # Close native audio before Qt/CPython teardown or other UI cleanup.
        self.close_audio()
        if d is not None:d.done(QDialog.DialogCode.Rejected)
        self.midi.close()
        self.prefs.setValue("main_geometry",self.saveGeometry());self.prefs.sync()
        self.digital.detach();self.digital.flush_archives(force=True)
        self.ft8.close_logs();self.ft8.index.close();self.station_feeds.close();self.dxcluster.close()
        # Offline only once; the old code invoked it both via signal and manually.
        self.wire.disconnected.disconnect(self.offline)
        self.wire.disconnectFromHost();self.offline();self.iq.close();self.process_health.close()
        self.gui_heartbeat.close()
        self.health.persist('SHUTDOWN complete');self.health.close()

if __name__=="__main__":
    app=QApplication(sys.argv);app.setWindowIcon(QIcon(str(Path(__file__).with_name("Wolf.png"))));app.setStyle("Fusion");app.setStyleSheet(STYLE)
    window=Panel();app.aboutToQuit.connect(window.shutdown);window.show()
    try:
        result=app.exec()
    finally:
        try:window.shutdown()
        finally:window.close_audio()
    sys.exit(result)
