"""CoreMIDI input via RtMidi. Learn uses the physical source, channel, type and number."""
import json
import sys
import time
from pathlib import Path
from PySide6.QtCore import QTimer, QProcess
from PySide6.QtWidgets import QComboBox,QPushButton,QLabel
from language import tr

ACTIONS={"dialA":"Перестройка VFO A","dialB":"Перестройка VFO B","volume":"Громкость приёма Mac",
         "va":"Выбрать VFO A","vb":"Выбрать VFO B","bandUp":"Диапазон вверх","bandDown":"Диапазон вниз",
         "modeUp":"Вид работы вперёд","modeDown":"Вид работы назад","atten":"Аттенюатор, дБ",
         "filter":"Полоса звука приёма Mac","power":"Возбуждение, %","ptt":"PTT · удерживать","tune":"TUNE · удерживать","rx":"RX","mute":"Звук в динамиках"}
KNOBS={"filter","volume","power","atten","dialA","dialB"}

class MidiControl:
    def __init__(self,w):
        self.w=w
        self.backend=None
        self.port=None
        self.selected=str(w.prefs.value("midi_source",""))
        try:self.maps=json.loads(str(w.prefs.value("midi_maps","{}")))
        except ValueError:self.maps={}
        self.learn=None
        self.editor=False
        self.last={}
        self.tick_count=0
        self.active_hold=None
        self.names=[];self.generation=0;self.received=b"";self.last_alive=0.;self.worker_ready=False;self.error="";self.closing=False
        self.timer=QTimer(w)
        self.timer.timeout.connect(self.poll)
        self.timer.start(15)
        if self.selected:QTimer.singleShot(0,self.start_backend)

    def start_backend(self):
        if self.closing or self.backend is not None:return
        self.error=tr("Запуск MIDI…");self.received=b"";self.last_alive=time.monotonic();self.worker_ready=False
        p=QProcess(self.w);self.backend=p
        p.setProgram(sys.executable)
        p.setArguments(["--midi-worker"] if getattr(sys,"frozen",False) else [str(Path(__file__).with_name("wolflink.py")),"--midi-worker"])
        p.started.connect(lambda:self.send_selection() if self.backend is p else None)
        p.readyReadStandardOutput.connect(lambda:self.read_worker(p))
        p.readyReadStandardError.connect(lambda:p.readAllStandardError())
        p.finished.connect(lambda code,status:self.failed(p,f"MIDI: процесс завершился ({code}, {status})"))
        p.errorOccurred.connect(lambda _:self.failed(p,"MIDI: "+p.errorString()))
        p.start()
        self.describe()

    def write(self,op,**data):
        p=self.backend
        if p is not None and p.state()==QProcess.ProcessState.Running:
            p.write((json.dumps(dict(op=op,**data))+"\n").encode())

    def send_selection(self):
        self.write("select",source=self.selected,generation=self.generation)

    def read_worker(self,p):
        raw=bytes(p.readAllStandardOutput())
        if p is not self.backend:return
        self.received+=raw
        if len(self.received)>262144:
            self.failed(p,"MIDI: переполнение данных");return
        while b"\n" in self.received:
            line,self.received=self.received.split(b"\n",1)
            try:data=json.loads(line)
            except ValueError:continue
            self.last_alive=time.monotonic();self.worker_ready=True
            kind=data.get("kind")
            if kind=="error":
                self.failed(p,"MIDI: "+str(data.get("message","")));return
            if data.get("generation")!=self.generation:continue
            if kind=="ports":
                names=data.get("names",[]);changed=names!=self.names
                self.names=names;self.error=""
                if not data.get("opened") and self.port is not None:self.release()
                self.port=self.selected if data.get("opened") else None
                if changed and self.editor:self.reload_sources()
                elif self.editor:self.describe()
            elif kind=="lost":self.release();self.port=None
            elif kind=="events" and self.port is not None:
                for event in data.get("events",[]):self.event(event)

    def failed(self,p,message):
        if self.backend is not p:return
        self.backend=None;self.port=None;self.names=[];self.error=message
        self.release();self.learn=None
        if p.state()!=QProcess.ProcessState.NotRunning:p.kill()
        # Do not destroy QProcess while a killed child is still exiting.
        if p.state()==QProcess.ProcessState.NotRunning:p.deleteLater()
        else:p.finished.connect(p.deleteLater)
        if not self.closing:
            self.w.health.event(message)
            if self.editor:self.reload_sources()

    def ports(self):
        return list(zip(self.names,range(len(self.names))))

    def emit(self,action,value):
        if action=="filter":
            if self.w.audio:self.w.audio.set_monitor_width(value)
            return
        self.w.front.view.page().runJavaScript("window.midiAction?.("+json.dumps(action)+","+str(int(value))+")")

    def release(self):
        if self.active_hold:
            self.emit(self.active_hold,0)
            self.active_hold=None
        self.last.clear()

    def disconnect(self):
        self.release();self.port=None;self.generation+=1

    def poll(self):
        if self.backend is not None and time.monotonic()-self.last_alive>(3 if self.worker_ready else 8):
            self.failed(self.backend,"MIDI: CoreMIDI не отвечает (тайм-аут)")

    def close(self):
        self.closing=True;self.timer.stop();self.release();self.port=None
        p=self.backend;self.backend=None
        if p is not None:
            if p.state()==QProcess.ProcessState.Running:
                p.write(b'{"op":"quit"}\n');p.closeWriteChannel()
            if p.state()!=QProcess.ProcessState.NotRunning and not p.waitForFinished(150):
                p.kill();p.waitForFinished(300)

    def event(self,data):
        if len(data)!=3:return
        status,num,val=data
        kind=status>>4
        if kind not in (8,9,11):return
        cc=kind==11
        if kind==8:val=0
        key=f"{status%16+1}:{'CC' if cc else 'Note'}:{num}"
        mapping=self.maps.setdefault(self.selected,{})
        if self.learn:
            if not cc and not val:return
            action=self.learn
            if action in KNOBS and not cc:return
            self.learn=None
            for old,entry in list(mapping.items()):
                if entry[0]==action:del mapping[old]
            mapping[key]=[action,self.encoder.currentData()]
            self.save();self.describe();return
        if self.editor or key not in mapping:return
        action,encoding=mapping[key]
        old=self.last.get(key)
        self.last[key]=val
        if action in ('dialA','dialB'):
            if encoding=='relative':
                delta=val if val<64 else val-128 if val>64 else 0
            else:
                delta=val-old if old is not None else 0
            if delta:self.emit(action,delta)
        elif action in KNOBS:self.emit(action,val)
        else:
            pressed=val>=64 if cc else val>0
            was=old is not None and (old>=64 if cc else old>0)
            if pressed==was:return
            if action in ('ptt','tune'):
                if pressed and self.active_hold is None:self.active_hold=action;self.emit(action,1)
                elif not pressed and self.active_hold==action:self.release()
            elif pressed:self.emit(action,1)

    def save(self):
        self.w.prefs.setValue("midi_source",self.selected)
        self.w.prefs.setValue("midi_maps",json.dumps(self.maps))

    def settings(self,form,dialog):
        self.release();self.editor=True;self.learn=None
        self.source=QComboBox()
        self.action=QComboBox()
        self.encoder=QComboBox()
        self.encoder.addItem(tr("Абсолютный CC"),"absolute")
        self.encoder.addItem(tr("Относительный CC (1/127)"),"relative")
        for key,label in ACTIONS.items():self.action.addItem(tr(label),key)
        self.info=QLabel();self.info.setWordWrap(True)
        form.addRow(tr("Вход MIDI"),self.source)
        refresh=QPushButton(tr("Обновить список"));form.addRow(refresh)
        form.addRow(tr("Функция"),self.action);form.addRow(tr("Тип энкодера VFO"),self.encoder)
        learn=QPushButton("MIDI Learn");remove=QPushButton(tr("Удалить назначение"))
        form.addRow(learn);form.addRow(remove);form.addRow(self.info)
        def reload():
            self.source.blockSignals(True);self.source.clear()
            self.source.addItem(tr("Выключено"),"")
            names=[n for n,_ in self.ports()]
            for n in names:self.source.addItem(n,n)
            if self.selected and self.selected not in names:self.source.addItem(self.selected+" (offline)",self.selected)
            self.source.setCurrentIndex(max(0,self.source.findData(self.selected)));self.source.blockSignals(False)
            self.describe()
        self.reload_sources=reload
        def refresh_ports():
            if self.backend is None:self.start_backend()
            else:self.write("refresh")
            reload()
        def select():
            self.disconnect();self.learn=None;self.selected=self.source.currentData() or "";self.save()
            if self.selected and self.backend is None:self.start_backend()
            else:self.send_selection()
            self.describe()
        def arm():
            if self.port is None:self.describe();return
            self.learn=self.action.currentData()
            self.info.setText(tr("Поверните ручку CC или нажмите кнопку MIDI"))
        def forget():
            self.learn=None
            mapping=self.maps.setdefault(self.selected,{})
            for k,v in list(mapping.items()):
                if v[0]==self.action.currentData():del mapping[k]
            self.save();self.describe()
        def finish(_):
            self.editor=False;self.learn=None;self.last.clear()
        def selected_action():
            self.learn=None;self.describe()
        self.action.currentIndexChanged.connect(selected_action)
        refresh.clicked.connect(refresh_ports);learn.clicked.connect(arm);remove.clicked.connect(forget)
        self.source.currentIndexChanged.connect(select);dialog.finished.connect(finish);reload()

    def describe(self):
        if not self.editor:return
        if self.error or self.backend is None:
            self.info.setText((self.error+" · " if self.error else "")+tr("Нажмите «Обновить список» для включения MIDI"));return
        mapping=self.maps.get(self.selected,{})
        self.info.setText('\n'.join(tr(ACTIONS[v[0]])+" ← "+k for k,v in mapping.items()) or tr("Нет назначений MIDI"))
