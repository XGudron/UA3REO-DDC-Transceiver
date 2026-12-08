"""Opt-in per-service configuration. No real network calls on the Qt thread."""
from pathlib import Path
import datetime as dt, json, time
from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QLabel,QLineEdit,QComboBox,QCheckBox,QPushButton,QWidget,QHBoxLayout,QTableWidget,QTableWidgetItem,QAbstractItemView,QFileDialog,QMessageBox)
from logbook import DEFAULT_PATH
from log_sync import SERVICES,AUTO,PULL

NAMES={'queued':'В очереди','retry':'Повтор','sending':'Отправка','sent':'Отправлено','confirmed':'QSL','review':'Проверить','blocked':'Настройки'}
SHORT={'qrz':'QRZ','lotw':'LoTW','eqsl':'eQSL','club':'CL','hrd':'HRD','hamqth':'HQ','wave':'WL','hamlog':'HAMLOG'}

def status_text(statuses):
    return ' · '.join(SHORT.get(s,s)+' '+{'sent':'✓','confirmed':'QSL','queued':'…','retry':'↻','sending':'…','review':'!','blocked':'! '}.get(v,v) for s,v in statuses.items())

class LogSyncPage:
    def __init__(self,w,d,form):
        self.w=w;self.d=d;self.engine=w.log_sync;self.loaded=False;self.dirty=False;self.current='';self.rev=-1;self.display_rows=[]
        def label(t):
            v=QLabel(t);v.setWordWrap(True);v.setTextFormat(Qt.TextFormat.PlainText);form.addRow(v);return v
        def button(t,fn):
            b=QPushButton(t);b.clicked.connect(fn);form.addRow(b);return b
        label('LOG Online Sync · локальный ADIF остаётся главным. Все ресурсы выключены до явного включения. Автоматически отправляются только новые связи WolfLink после подключения ресурса.')
        self.clock_label=label('UTC / местное время Windows');self.clock_status=label('Внешняя проверка часов ещё не выполнена')
        self.clockbtn=button('Проверить часы Windows / UTC (без отправки QSO)',lambda:self.engine.submit('clock'))
        self.summary=label('Загрузка настроек…');self.service=QComboBox()
        for s,(name,_,_) in SERVICES.items():self.service.addItem(name,s)
        form.addRow('Ресурс',self.service)
        self.enabled=QCheckBox('Включить отправку новых QSO');form.addRow(self.enabled)
        self.pull=QCheckBox('Получать доступные подтверждения / сверку каждые 6 часов');form.addRow(self.pull)
        self.fields={};self.labels={}
        for k,title in [('call','Позывной станции'),('user','Логин / Email'),('secret','Пароль / ключ'),('api','API Key приложения'),('location','Профиль станции'),('url','HTTPS адрес сервера'),('tqsl','Путь к TQSL (необязательно)')]:
            lab=QLabel(title);edit=QLineEdit();edit.setMaxLength(1024)
            if k in ('secret','api'):edit.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(lab,edit);self.fields[k]=edit;self.labels[k]=lab;edit.textEdited.connect(self.edited)
        self.fields['call'].setMaxLength(15);self.fields['call'].textEdited.connect(lambda t:self.fields['call'].setText(t.upper()))
        self.hint=label('');self.active_path=label('');self.message=label('');self.connection_label=label('');self.connection_label.setMinimumHeight(36)
        self.savebtn=button('Сохранить настройки ресурса',self.save)
        self.testbtn=button('Проверить настройки / подключение (без QSO)',self.test)
        self.pausebtn=button('Приостановить ресурс',lambda:self.engine.submit('pause',self.current))
        button('Открыть сайт ресурса',lambda:QDesktopServices.openUrl(QUrl(SERVICES[self.current][1])))
        self.hamkey=button('HAMLOG · управление доступом Agent',lambda:QDesktopServices.openUrl(QUrl('https://hamlog.online/account/agent.php')))
        self.hamimport=button('HAMLOG · сверить скачанный ADIF / CFM HQSL…',self.import_hamlog)
        self.pullbtn=button('Получить подтверждения / сверить сейчас',lambda:self.request_pull(False))
        self.fullbtn=button('Сверить весь онлайн-журнал',lambda:self.request_pull(True))
        self.remote_export=button('Сохранить несовпавшие записи онлайн в отдельный ADIF…',self.export_remote)
        self.since=QLineEdit();self.since.setPlaceholderText('ГГГГММДД · пусто = весь журнал');form.addRow('Архив с даты (UTC)',self.since)
        self.other=QLineEdit();self.other.setPlaceholderText('Например RA3GIB · пусто = все');form.addRow('Позывной корреспондента (фильтр архива)',self.other)
        button('Экспорт ADIF для ручной загрузки…',self.export)
        self.hamlookup=button('Проверить позывной / дату в локальном ADIF',self.lookup_hamlog)
        self.hamenqueue=button('HAMLOG · отправить одно ранее записанное QSO…',self.enqueue_hamlog)
        label('Старые QSO не отправляются автоматически. Для массовой загрузки используйте ADIF на сайте. Сверка ничего не удаляет и не добавляет в локальный журнал без ручного импорта.')
        button('Синхронизировать новые QSO всех включённых ресурсов',lambda:self.engine.submit('sync'))
        self.table=QTableWidget(0,5);self.table.setHorizontalHeaderLabels(['Ресурс','Позывной','UTC','Статус','Причина']);self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setMinimumHeight(190);form.addRow(self.table)
        button('Повторить выбранную неподтверждённую отправку…',lambda:self.resolve('retry'))
        button('Отметить выбранную запись как отправленную…',lambda:self.resolve('sent'))
        self.service.currentIndexChanged.connect(self.choose);self.enabled.toggled.connect(self.edited);self.pull.toggled.connect(self.edited)
        self.timer=QTimer(d);self.timer.timeout.connect(self.refresh);self.timer.start(1000);d.finished.connect(self.timer.stop)
        self.choose();self.refresh()
    def edited(self,*_):self.dirty=True
    def choose(self,*_):
        self.current=self.service.currentData();s=self.current;c=self.engine.snapshot['configs'].get(s,{})
        self.enabled.setChecked(bool(c.get('enabled')));self.pull.setChecked(bool(c.get('pull')))
        for k,e in self.fields.items():
            e.setText('' if k in ('secret','api') else str(c.get(k,self.w.prefs.value('ft_call','') if k=='call' else '')))
            if k in ('secret','api'):e.setPlaceholderText('Оставьте пустым для сохранения прежнего ключа' if c else 'Введите данные')
        use={'call'}|({'secret'} if s in AUTO else set())
        if s in ('lotw','eqsl','club','hamqth'):use.add('user')
        if s in ('lotw','eqsl','wave'):use.add('location')
        if s=='club':use.add('api')
        if s=='wave':use.add('url')
        if s=='lotw':use.add('tqsl')
        for k,e in self.fields.items():e.setVisible(k in use);self.labels[k].setVisible(k in use)
        self.labels['secret'].setText(SERVICES[s][2]);self.labels['location'].setText({'lotw':'Station Location в TQSL','eqsl':'QTH Nickname','wave':'Station Profile ID'}.get(s,'Профиль'))
        self.hint.setText({'qrz':'Ключ именно LOGBOOK, не XML callsign lookup. Нужна подписка с API.', 'lotw':'Установите TrustedQSL, сертификат и Station Location. Для получения QSL заполните логин и пароль. Подпись с запросом пароля требует настройки в TQSL.', 'eqsl':'Укажите QTH Nickname при нескольких местах работы.', 'club':'Email, App Password и собственный API Key приложения. Только новые связи.', 'hrd':'Экспериментальный адаптер: необходим Upload Code, неизвестный ответ помечается «Проверить».', 'hamqth':'Используется HTTPS realtime API, только новые связи.', 'wave':'Базовый HTTPS URL без /index.php/api и ID станции. Сверка не является подтверждением QSL.', 'hamlog':'Экспериментальный прежний Agent API: только действующий ранее выданный ключ. KEYSTATUS должен подтвердить ваш позывной. Для новых аккаунтов — ADIF; новый код авторизации ещё не реализован. CFM HQSL импортируются отдельно.'}[s])
        self.enabled.setEnabled(s in AUTO);self.pull.setEnabled(s in PULL);self.dirty=False
        for b in (self.hamkey,self.hamimport,self.hamlookup,self.hamenqueue):b.setVisible(s=='hamlog')
        self.refresh_buttons()
    def config(self):
        s=self.current;path=str(Path(str(self.w.prefs.value('log_path',str(DEFAULT_PATH)))).expanduser().absolute())
        c={k:e.text().strip() for k,e in self.fields.items() if k not in ('secret','api') and not e.isHidden()}
        c.update(path=path,call=self.fields['call'].text().strip().upper(),enabled=self.enabled.isChecked(),pull=self.pull.isChecked() and s in PULL)
        secrets={k:self.fields[k].text() for k in ('secret','api') if not self.fields[k].isHidden() and self.fields[k].text()}
        return c,secrets
    def save(self):
        if self.current not in AUTO:return
        c,secret=self.config();self.engine.submit('save',self.current,c,secret);self.dirty=False
        # Never leave typed secrets on display after submitting; Keychain failure is visible.
        for k in ('secret','api'):self.fields[k].clear()
    def test(self):
        c,secret=self.config();self.engine.submit('test',self.current,c,secret)
    def request_pull(self,full):self.engine.submit('pull',self.current,full,None)
    def output_path(self,title):
        p,_=QFileDialog.getSaveFileName(self.d,title,str(Path.home()/'Desktop'/('WolfLink-'+self.current+'-'+time.strftime('%Y%m%d-%H%M%S')+'.adi')),'ADIF (*.adi)')
        if p and not p.lower().endswith(('.adi','.adif')):p+='.adi'
        if p and Path(p).exists():self.message.setText('Выберите новое имя; существующие файлы не перезаписываются.');return ''
        return p
    def export(self):
        c,_=self.config();date=self.since.text().strip()
        try:
            if date:dt.datetime.strptime(date,'%Y%m%d')
            if not c['call']:raise ValueError()
        except ValueError:self.message.setText('Укажите позывной станции и корректную дату ГГГГММДД.');return
        p=self.output_path('Экспорт ADIF')
        if p:self.engine.submit('export',c['path'],c['call'],date,p,self.other.text().strip().upper(),self.current)
    def import_hamlog(self):
        c,_=self.config()
        if not c['call']:self.message.setText('Укажите позывной своего журнала');return
        p,_=QFileDialog.getOpenFileName(self.d,'ADIF, скачанный с HAMLOG.online',str(Path.home()/'Downloads'),'ADIF (*.adi *.adif *.txt)')
        if not p:return
        answer=QMessageBox.question(self.d,'HAMLOG · CFM HQSL','Это файл, полученный кнопкой «Загрузить ADIF со всеми CFM HQSL»?\nДа — все совпавшие записи считаются подтверждёнными.\nНет — обычный экспорт журнала, QSL только по явной отметке CFM.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)
        if answer!=QMessageBox.StandardButton.Cancel:self.engine.submit('hamlog_import',c['path'],c['call'],p,answer==QMessageBox.StandardButton.Yes)
    def lookup_hamlog(self):
        c,_=self.config();self.engine.submit('hamlog_lookup',c['path'],c['call'],self.since.text().strip(),self.other.text().strip().upper())
    def enqueue_hamlog(self):
        c,_=self.config();date=self.since.text().strip();other=self.other.text().strip().upper()
        if not date or not other:self.message.setText('Укажите точную дату UTC и позывной корреспондента');return
        if QMessageBox.question(self.d,'HAMLOG · одно QSO',f'{other} · {date} UTC. Вы проверили, что эта связь отсутствует на сайте? Добавить только одно совпадающее QSO в очередь?')==QMessageBox.StandardButton.Yes:self.engine.submit('hamlog_enqueue',c['path'],c['call'],date,other)
    def export_remote(self):
        p=self.output_path('Несовпавшие записи (проверьте перед импортом)')
        if p:self.engine.submit('pull',self.current,True,p)
    def resolve(self,action):
        n=self.table.currentRow()
        if not 0<=n<len(self.display_rows):return
        s,k,status,*_=self.display_rows[n]
        if status!='review':self.message.setText('Выберите строку «Проверить».');return
        if QMessageBox.question(self.d,'LOG Sync',SERVICES[s][0]+' · '+json.loads(k)[0]+' · '+json.loads(k)[1]+' '+json.loads(k)[2]+' UTC. Проверьте QSO на сайте. '+('Повторить отправку, если записи нет?' if action=='retry' else 'Подтверждаете, что запись уже есть на сайте?'))==QMessageBox.StandardButton.Yes:self.engine.submit('resolve',s,k,action)
    def refresh_buttons(self):
        s=self.current;cfg=self.engine.snapshot['configs'].get(s,{})
        busy=self.engine.busy
        self.savebtn.setEnabled(not busy and s in AUTO);self.testbtn.setEnabled(not busy and s in AUTO);self.pausebtn.setEnabled(not busy and bool(cfg.get('enabled')))
        self.pullbtn.setEnabled(not busy and bool(cfg.get('enabled')) and s in PULL)
        self.fullbtn.setEnabled(not busy and bool(cfg.get('enabled')) and s in ('qrz','wave'))
        self.remote_export.setEnabled(self.fullbtn.isEnabled());self.hamimport.setEnabled(not busy);self.hamlookup.setEnabled(not busy);self.hamenqueue.setEnabled(not busy and bool(cfg.get('enabled')))
    def refresh(self):
        if not self.summary.isVisible():return
        now=dt.datetime.now().astimezone();self.clock_label.setText('Windows: '+now.strftime('%d.%m.%Y %H:%M:%S %z')+'  |  UTC: '+now.astimezone(dt.timezone.utc).strftime('%d.%m.%Y %H:%M:%S'))
        clock=self.engine.snapshot.get('clock',{});self.clock_status.setText(clock.get('text','Внешняя проверка часов ещё не выполнена')+(' · '+dt.datetime.fromtimestamp(clock['at'],dt.timezone.utc).strftime('%H:%M:%S UTC') if clock.get('at') else ''))
        self.clock_status.setStyleSheet('color: '+('#ef9687' if clock.get('blocked') else '#72d8a4' if clock.get('state')=='ok' else '#d6bc8b'))
        self.clockbtn.setEnabled(not self.engine.busy)
        self.message.setText(('Выполняется операция… · ' if self.engine.busy else '')+self.engine.message)
        event=self.engine.snapshot.get('connection',{}).get(self.current,{})
        self.connection_label.setText(('Последний ответ · '+time.strftime('%H:%M:%S',time.localtime(event['at']))+' · '+event['text']) if event else 'Связь с сервером ещё не проверена в этом сеансе')
        self.connection_label.setStyleSheet('color: '+('#72d8a4' if event.get('state')=='ok' else '#ef9687' if event.get('state')=='error' else '#b3c9d4'))
        self.active_path.setText('Текущий ADIF: '+str(self.w.prefs.value('log_path',str(DEFAULT_PATH))))
        self.refresh_buttons()
        if self.rev==self.engine.revision:return
        self.rev=self.engine.revision;snap=self.engine.snapshot
        if not self.dirty:self.choose()
        lines=[]
        for s,(name,_,_) in SERVICES.items():
            c=snap['configs'].get(s,{});r=snap['summary'].get(s,{});counts=r.get('counts',{})
            event=snap.get('connection',{}).get(s,{})
            state='API OK' if event.get('state')=='ok' and c.get('enabled') else 'ОШИБКА' if event.get('state')=='error' or r.get('blocked') else 'НЕ ПРОВЕРЕН' if c.get('enabled') else 'ADIF вручную' if s=='hamlog' else 'ВЫКЛ'
            line=name+' · '+state+(' · '+', '.join(NAMES.get(k,k)+': '+str(v) for k,v in counts.items()) if counts else ' · Нет отправок')+(' · QSL: '+str(r['confirmed']) if r.get('confirmed') else '')+(' · Сверено: '+str(r['remote_present']) if r.get('remote_present') else '')+(' · '+r['blocked'] if r.get('blocked') else '')
            last=r.get('last_sent')
            if last:
                k=json.loads(last['qkey']);line+=' · Последний статус QSO: '+k[0]+' '+k[1]+' '+k[2]+' UTC · '+(last.get('message') or 'запись найдена / отправлена ранее')
            activity=snap.get('activity',{}).get(s,{})
            if activity:line+=' · '+activity['text']
            lines.append(line)
        self.summary.setText('\n'.join(lines));self.display_rows=snap['recent'];self.table.setRowCount(len(self.display_rows))
        for i,(s,k,status,msg,_) in enumerate(self.display_rows):
            ident=json.loads(k)
            for j,text in enumerate((SERVICES[s][0],ident[0],ident[1]+' '+ident[2],NAMES.get(status,status),msg)):
                self.table.setItem(i,j,QTableWidgetItem(str(text)))
