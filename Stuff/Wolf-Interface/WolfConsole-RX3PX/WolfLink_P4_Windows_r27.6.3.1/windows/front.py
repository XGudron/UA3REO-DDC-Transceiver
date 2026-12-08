from language import tr
from pathlib import Path
import json
import time
import math
from PySide6.QtCore import QObject, Signal, Slot, QUrl
from PySide6.QtWidgets import QApplication
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineScript
import shortcuts
import cat_commands as cat
import language
from appearance import THEMES, BACKGROUNDS, selected, visible_bands, background_adjustments, button_colors, panel_layout, save_panel_layout, plot_sizes, save_plot_size
from worked import repeat_months
from professional import pro_prefs, save_pro

class DesktopPanel(QObject):
    uiPrefs=Signal(str)
    stationInfo=Signal(str)
    proInfo=Signal(str)
    ftInfo=Signal(str)
    analysis=Signal(str)
    state=Signal(str)
    ack=Signal(int,int,str)
    offline=Signal()
    linkInfo=Signal(str)
    statusInfo=Signal(str)
    soundInfo=Signal(bool,int,str)
    logSyncInfo=Signal(str)

    def __init__(self,window):
        super().__init__(window)
        self.window=window
        self.owner=self.press_id=None
        self.last_link=self.last_status=None
        self.last_preferences=self.last_sound=None
        self.last_online_log_revision=-1
        self.view=QWebEngineView(window)
        self.channel=QWebChannel(self.view.page())
        self.channel.registerObject("desktop",self)
        self.view.page().setWebChannel(self.channel)
        self.view.loadFinished.connect(self.panel_ready)
        self.load_panel()

    def panel_ready(self, ok):
        self.window.analysis_pending=None;self.window.analysis_retries=0
        if hasattr(self.window,"digital"):
            self.window.digital.last_frame=None

    def load_panel(self):
        scripts=self.view.page().scripts()
        from sstv_modes import MODES
        for old in scripts.find("WolfLink SSTV"):
            scripts.remove(old)
        catalog=QWebEngineScript()
        catalog.setName("WolfLink SSTV")
        catalog.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        catalog.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        catalog.setSourceCode("window.sstvModes="+json.dumps([(k,m.label) for k,m in MODES.items()])+";")
        scripts.insert(catalog)
        for old in scripts.find("WolfLink language"):
            scripts.remove(old)
        if language.current=="en":
            script=QWebEngineScript()
            script.setName("WolfLink language")
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            script.setSourceCode("window.wolfEnglish="+json.dumps(language.english)+";")
            scripts.insert(script)
        url=QUrl.fromLocalFile(str(Path(__file__).resolve().with_name("panel.html")))
        url.setQuery("lang="+language.current)
        self.view.setUrl(url)

    def cancel(self):
        if self.owner is not None:
            self.window.send("RX")
            self.owner=None
            if self.window.audio:self.window.audio.held=False

    def acknowledge(self,num,status,msg):
        if num==self.press_id and status>=400:
            self.owner=None
            if self.window.audio:self.window.audio.held=False
        self.ack.emit(num,status,msg)

    @Slot(int,str,str,str)
    def command(self,num,op,value,token):
        w=self.window
        if not w.ready or (getattr(w,"_closing",False) and op not in ("rx","release")):
            self.ack.emit(num,503,tr("Нет соединения с ESP32"));return
        if getattr(w,"restore_busy",False) and op not in ("rx","release","renew"):
            self.ack.emit(num,409,tr("Восстановление VFO: дождитесь подтверждения RX"));return
        if op in ("rx","release") and getattr(w,"restore_busy",False):w.vfo_memory.cancel()
        if any(c in value for c in "\r\n") or len(value.encode())>96:
            self.ack.emit(num,400,tr("Недопустимый параметр"));return
        # Panorama clicks use the existing active-VFO dial command, never raw CAT.
        if op in ("spotA","spotB"):
            s=w.state;target=int(op=="spotB");ft=w.ft8;digital=w.digital
            if (w.profile=="AUTO" or len(s)<10 or s[8]!=1 or s[0]!=target
                or s[5:8]!=[0,0,0] or not 0<=time.monotonic()-w.laststate<=0.5
                or w.held or self.owner is not None or (w.audio and w.audio.held)
                or ft.seq or ft.keyed or ft.sending or getattr(ft,"pending_manual",None)
                or ft.rx_pending is not None or digital.lease or digital.preparing or digital.tuning):
                self.ack.emit(num,409,tr("Перестройка по споту: требуется свободный RX"));return
            limit=99999999 if w.profile=="WOLF-FT450" else 99999999999
            if not value.isascii() or not value.isdigit() or not 1<=len(value)<=11 or not 0<int(value)<=limit:
                self.ack.emit(num,400,tr("Проверьте частоту в герцах"));return
            op="dialB" if target else "dialA"
        stats=getattr(w,"tuning_stats",None)
        if stats is not None and stats.pending and op in ("ptt","tune","voice"):
            self.ack.emit(num,409,tr("Дождитесь подтверждения частоты WOLF"));return
        if op in ("ptt","voice") and w.audio and getattr(w.audio,"device_busy",False):
            self.ack.emit(num,409,tr("Звуковое устройство переключается · дождитесь RX"));return
        if w.digital.tuning and op in ("ptt","tune","voice"):
            self.ack.emit(num,409,tr("Дождитесь подтверждения частоты и режима"));return
        if w.digital.tuning and op in ("fa","fb","dialA","dialB","vfo","mode","raw","split"):
            w.digital.clear()  # manual operation cancels an outstanding automatic retune
        if op in ("ptt","tune") and w.protocol=="WEFAX":
            self.ack.emit(num,409,tr("WEFAX работает на приём"));return
        if op in ("rx","ptt","tune"):w.digital.stop_tx()
        if op=="mode" and not w.held:
            # CAT codes 6/9 are DIGL/DIGU, other panel mode buttons leave AUTO.
            if w.protocol!="AUTO" or value not in ("6","9"):w.digital.clear()
        if op in ("rx","ptt","tune") and hasattr(w,"ft8"):w.ft8.stop(tr("FT8 остановлен: ручное управление"))
        if op in ("ptt","tune"):
            if self.owner is not None or w.held:
                self.ack.emit(num,409,tr("Передача уже удерживается"));return
            self.owner=token
            self.press_id=num
            if op=="ptt" and w.audio and w.audio.microphone:
                op="voice";value="speech";w.audio.held=True;w.audio.queue.clear()
        if op in ("renew","release") and self.owner!=token:
            self.ack.emit(num,200 if op=="release" else 409,tr("Удержание завершено"));return
        if op in ("rx","release"):
            self.owner=None
            if w.audio:w.audio.held=False
        if op in ("fa","fb","dialA","dialB","vfo","ptt","voice","tune","mode","raw","split") and hasattr(w,"vfo_memory"):
            w.vfo_memory.operator()
        refresh=getattr(w,"vfo_refresh",None)
        if refresh is not None:
            if op=="vfo" and value in ("0","1") and time.monotonic()-w.laststate<1.0:
                refresh.arm(w.state,int(value),num,time.monotonic())
            elif op not in ("query","message","renew"):
                refresh.cancel()
        stats=getattr(w,"tuning_stats",None)
        if stats is not None:
            if op in ("fa","fb","dialA","dialB"):stats.start(num,op,value,w.state,time.monotonic())
            elif op in ("vfo","mode","raw","split","ptt","voice","tune","rx","release"):stats.cancel()
        w.send(f"OP {num} {op} {value}")

    @Slot()
    def wifi(self):
        self.window.toggle()
        self.update_controls()

    def update_controls(self, force=False):
        w=self.window
        if w.ready:
            link='up'
        elif w.want_connection:
            link='pending'
        else:
            link='down'
        if force or link!=self.last_link:
            self.linkInfo.emit(link)
            self.last_link=link
        status=w.status.text()
        if force or self.last_status!=status:
            self.statusInfo.emit(status)
            self.last_status=status
        engine=getattr(w,'log_sync',None)
        log_key=(engine.revision,str(w.prefs.value('log_path',''))) if engine is not None else None
        if engine is not None and (force or log_key!=self.last_online_log_revision):
            from log_sync import sync_indicator
            self.last_online_log_revision=log_key
            self.logSyncInfo.emit(json.dumps(sync_indicator(engine.snapshot,w.prefs.value('log_path','')),ensure_ascii=False))

    @Slot(str)
    def offlineBrowse(self,value):
        w=self.window
        if w._closing:return
        if w.ready and len(w.state)>=9 and w.state[8] and 0<=time.monotonic()-w.laststate<1.5:return
        try:hz=int(value)
        except (ValueError,TypeError):return
        from station_feeds import band_at
        if not band_at(hz)[0]:return
        w.prefs.setValue('offline_browse_hz',hz);w.prefs.sync()
        # UI preference only, never issue CAT or restore VFO.
        w.station_feeds.set_frequencies(0,0);self.sync_preferences(False)
    @Slot()
    def onlineLogSettings(self):self.window.settings('LOG Online Sync')

    @Slot()
    def requestStations(self):
        if hasattr(self.window,"station_feeds"):
            self.stationInfo.emit(self.window.station_feeds.last_json)
            self.proInfo.emit(self.window.station_feeds.pro_json)

    @Slot(str,bool)
    def plotVisible(self,key,enabled):
        if key not in ('pan_enabled','iq_enabled','af_enabled','show_readings','show_advanced','show_diag'):return
        self.window.prefs.setValue(key,int(enabled));self.window.prefs.sync()
        if key in ('pan_enabled','iq_enabled','af_enabled') and self.window.analysis_retries>=2:
            self.window.analysis_pending=None;self.window.analysis_retries=0
        # analysis_tick handles stream close outside critical TX intervals; no CoreAudio here.
        self.sync_preferences()
    @Slot(str,int)
    def viewValue(self,key,value):
        allowed={'map_span':(12000,48000,96000),'step':(1,10,50,100,500,1000,5000,10000,100000,1000000)}
        if key in allowed and value in allowed[key]:self.window.prefs.setValue(key,value);self.window.prefs.sync()
        elif key in ('ui_pan_height','ui_ft_height','ui_af_height'):
            w=self.window
            if getattr(w,'_closing',False) or w.held or self.owner or w.ft8.critical() or (w.state and w.state[5:7]!=[0,0]):
                self.sync_preferences();return
            if save_plot_size(w.prefs,key,value):self.sync_preferences(False)
    def sync_preferences(self,force=True):
        p=self.window.prefs
        raw=json.dumps(dict(offline_browse_hz=self.window.station_feeds.browse_frequency() if hasattr(self.window,'station_feeds') else 14200000,digital_auto_dial=bool(int(p.value("digital_auto_dial",1))),panel_layout=panel_layout(p),plot_sizes=plot_sizes(p),operator=str(p.value("ft_call","")),buttons=button_colors(p),pro=pro_prefs(p),bg_adjust=background_adjustments(p),repeat_months=repeat_months(p),qso_cards=bool(int(p.value('ft_qso_cards',1))),theme=selected(p,'ui_theme',THEMES),background=selected(p,'ui_background',BACKGROUNDS),bands=visible_bands(p),keys=shortcuts.saved(p),sections={k:bool(int(p.value(k,1))) for k in ('show_readings','show_advanced','show_diag')},pan=bool(int(p.value('pan_enabled',1))),iq_enabled=bool(int(p.value('iq_enabled',0))),swr_points=cat.swr_points(p.value('swr_points','')),audio=bool(int(p.value('af_enabled',1))),step=int(p.value('step',100)),map_span=int(p.value('map_span',48000))))
        if force or raw!=self.last_preferences:
            self.last_preferences=raw;self.uiPrefs.emit(raw)
    @Slot(str,str)
    def proPreference(self,key,value):
        # Cosmetic preferences only; never send CAT or restart audio.
        w=self.window
        if getattr(w,'_closing',False) or w.held or self.owner or w.ft8.critical() or (w.state and w.state[5:7]!=[0,0]):
            self.sync_preferences();return
        if key=='theme' and value in dict(THEMES):self.window.prefs.setValue('ui_theme',value)
        elif key=='panel_layout':
            if not save_panel_layout(w.prefs,value):return
        elif not save_pro(self.window.prefs,key,value):return
        self.sync_preferences(False)

    @Slot(str,str)
    def digitalAction(self,op,value):self.window.digital.action(op,value)

    @Slot(str,str)
    def ftAction(self,op,row):
        if op=='copy_call':
            if any(c['call']==row for c in self.window.ft8.contact_cards()):QApplication.clipboard().setText(row)
            return
        self.window.ft8.action(op,row)

    @Slot(int)
    def analysisDone(self,sequence):
        if self.window.analysis_pending==sequence:self.window.analysis_pending=None;self.window.analysis_retries=0
    @Slot()
    def settings(self):self.window.settings()

    @Slot()
    def logbook(self):self.window.settings("LOG")

    @Slot()
    def ftSettings(self):self.window.settings("FT8")

    @Slot()
    def dxSettings(self):self.window.settings(tr("DX-кластер"))

    @Slot()
    def restartIQ(self):
        self.window.restart_iq()

    @Slot(bool)
    def swapIQ(self, enabled):
        self.window.prefs.setValue("iq_swap", int(enabled))
        self.window.iq.clear()

    @Slot()
    def sound(self):
        self.window.sound()
        self.sync()

    @Slot(int)
    def volume(self,v):
        self.window.level("volume",max(0,min(v,10000)))

    @Slot()
    def sync(self,force=True):
        w=self.window
        if force and w.analysis_retries>=2:w.analysis_pending=None;w.analysis_retries=0
        self.sync_preferences(force)
        self.update_controls(force)
        if hasattr(w,"ft8"):w.ft8.publish(force)
        devices=getattr(w.audio,"devices",None) if w.audio else None
        playing=bool(w.audio and w.audio.stream and (not devices or devices.active))
        detail=tr("Звук выключен")
        if playing:
            detail=tr('PCM · 16 кГц · пропуски UDP {lost} · буфер {underruns} · CoreAudio {host_underruns} · сброшено {trimmed} · запас {value} мс').format(lost=w.audio.lost, underruns=w.audio.underruns, host_underruns=w.audio.host_underruns, trimmed=w.audio.trimmed, value=5 * w.audio.reserve)
            if w.audio.mic_error:detail+=tr(" · микрофон недоступен")
        elif w.ready and w.note.text():detail=w.note.text()
        if devices:
            if devices.busy:detail=tr("Звуковое устройство переключается · декодирование независимо")
            elif playing:detail+=f" · {devices.output_name} · {devices.rate} Hz"
            elif w.audio_wanted:detail=tr("Ожидание звукового устройства")+(f" · {devices.detail}" if devices.detail else "")
            else:detail=tr("Звук выключен · декодирование независимо")
        if getattr(w,'_exit_pending',False):detail=tr("Завершение звука · ожидается CoreAudio")
        elif w.audio and getattr(w.audio,'local_audio_deferred',False):
            detail=tr("Ошибка закрытия звука · необходим перезапуск WolfLink") if w.audio_retirements.failed else tr("CAT/UDP работают · прежнее аудиоустройство ещё закрывается")
        snapshot=(bool(w.ready and w.audio_wanted),int(w.prefs.value("volume",70)),detail)
        if force or snapshot!=self.last_sound:
            self.last_sound=snapshot;self.soundInfo.emit(*snapshot)
