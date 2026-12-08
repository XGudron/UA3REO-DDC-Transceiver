"""FT8, Web Skimmers, P4 output level and ADIF pages."""
from language import tr
from pathlib import Path
import shutil,time,re
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QTimer,Qt,QPoint
from PySide6.QtWidgets import QDialog,QDialogButtonBox,QWidget,QFormLayout,QLabel,QLineEdit,QSpinBox,QDoubleSpinBox,QCheckBox,QPushButton,QComboBox,QScrollArea,QFileDialog,QTextEdit,QTableWidget,QTableWidgetItem,QAbstractItemView,QHBoxLayout,QGridLayout,QVBoxLayout,QHeaderView,QSizePolicy,QMessageBox,QBoxLayout
from ft8_codec import pack_call
from ft8_session import Sequencer
from dxcluster import CALL
from station_feeds import KEYS
from dx_live import SOURCES as LIVE_SOURCES
from worked import repeat_months,first_day
from digital import AUTO_DIAL_MODES,dial_values
from logbook import BANDS
import json
from decimal import Decimal,InvalidOperation
from logbook import STATION_FIELDS,station_profile,Logbook,DEFAULT_PATH,record,display_qso,contact_value,import_adif,remove_duplicates,normalize_call,normalize_contact_text
def normalize_contact_edit(box,text):
    normalized=normalize_contact_text(text)
    if normalized!=text:
        cursor=len(normalize_contact_text(text[:box.cursorPosition()]))
        previous=box.blockSignals(True)
        box.setText(normalized);box.setCursorPosition(cursor);box.blockSignals(previous)


def history_position(dialog_rect,screen_rect,width,height):
    """Return a non-overlapping global position, or dock if space is insufficient."""
    gap=8
    if height>screen_rect.height():return None
    y=max(screen_rect.top(),min(dialog_rect.top(),screen_rect.bottom()-height+1))
    for x in (dialog_rect.right()+1+gap,dialog_rect.left()-width-gap):
        if x>=screen_rect.left() and x+width-1<=screen_rect.right():return QPoint(x,y)
    return None


class LogEntryRow(QWidget):
    """Responsive entry/history row; never compress the height of entry fields."""
    def __init__(self):
        super().__init__();self.row=QBoxLayout(QBoxLayout.Direction.TopToBottom,self)
        self.row.setContentsMargins(0,0,0,0);self.row.setSpacing(10)
        self.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Minimum)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        direction=QBoxLayout.Direction.LeftToRight if self.width()>=970 else QBoxLayout.Direction.TopToBottom
        if self.row.direction()!=direction:self.row.setDirection(direction)


class QsoHistory(QWidget):
    PAGE=100
    def __init__(self,owner,entry_row,entry_card):
        super().__init__(entry_row);self.owner=owner;self.entry_row=entry_row;self.entry_card=entry_card
        self.setObjectName('logCard');self.setMinimumWidth(360);self.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed)
        self.rows=[];self.page=0;self.call='';self.requested=False;self.floating=False
        layout=QVBoxLayout(self);layout.setContentsMargins(10,9,10,9);layout.setSpacing(6)
        heading=QHBoxLayout();self.title=QLabel();self.title.setObjectName('logHeadline');self.title.setWordWrap(True);heading.addWidget(self.title,1)
        close=QPushButton('×');close.setToolTip(tr('Закрыть историю QSO'));close.setFixedSize(32,32);close.setFocusPolicy(Qt.FocusPolicy.NoFocus);close.clicked.connect(self.dismiss);heading.addWidget(close);layout.addLayout(heading)
        self.latest=QLabel();self.latest.setTextFormat(Qt.TextFormat.PlainText);self.latest.setWordWrap(True);self.latest.setMinimumHeight(36);layout.addWidget(self.latest)
        self.table=QTableWidget(0,4);self.table.setHorizontalHeaderLabels(['UTC',tr('МГц'),tr('Режим'), 'RST'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection);self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus);self.table.setAlternatingRowColors(True);self.table.verticalHeader().hide();self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Interactive);self.table.setColumnWidth(0,123)
        self.table.setMinimumHeight(150);self.table.setMaximumHeight(190);layout.addWidget(self.table)
        nav=QHBoxLayout();self.prev=QPushButton('‹');self.next=QPushButton('›');self.pagenote=QLabel();self.pagenote.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for b in (self.prev,self.next):b.setFocusPolicy(Qt.FocusPolicy.NoFocus);b.setFixedWidth(36)
        self.prev.clicked.connect(lambda:self.render(self.page-1));self.next.clicked.connect(lambda:self.render(self.page+1));nav.addWidget(self.prev);nav.addWidget(self.pagenote,1);nav.addWidget(self.next);layout.addLayout(nav)
        # Separate tool window where there is room; in a full-screen settings
        # dialog the very same widget is docked instead. Never use a modal popup.
        self.tool=QDialog(owner.dialog,Qt.WindowType.Tool|Qt.WindowType.WindowDoesNotAcceptFocus)
        self.tool.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,True);self.tool.setWindowModality(Qt.WindowModality.NonModal)
        self.tool.setStyleSheet(owner.dialog.styleSheet());self.tool.setWindowTitle(tr('История QSO'))
        self.tool_layout=QVBoxLayout(self.tool);self.tool_layout.setContentsMargins(0,0,0,0)
        self.tool.rejected.connect(self.dismiss);owner.dialog.finished.connect(lambda _:self.dismiss())
        self.hide();self.tool.hide()
    def reset(self):
        self.dismiss();self.rows=[];self.call='';self.page=0;self.table.setRowCount(0)
    def dismiss(self):
        self.requested=False;self.hide();self.tool.hide()
    def populate(self,call,rows):
        self.call=call;self.rows=rows;self.title.setText(call+' · '+tr('История QSO')+f' ({len(rows)})')
        first=display_qso(rows[0]);frequency=first[3]+' MHz' if first[3]!='—' else rows[0].get('BAND','—')
        self.latest.setText(tr('Последняя связь')+': '+first[0]+' '+first[1]+' UTC\n'+frequency+' · '+first[4]);self.render(0);self.requested=True;self.place()
    def reopen(self):
        if self.requested:self.dismiss()
        elif self.rows:self.requested=True;self.place()
    def render(self,page):
        last=max(0,(len(self.rows)-1)//self.PAGE);self.page=max(0,min(last,page));offset=self.page*self.PAGE
        rows=self.rows[offset:offset+self.PAGE];self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(rows))
            for i,row in enumerate(rows):
                d=display_qso(row);values=(d[0]+'\n'+d[1],d[3] if d[3]!='—' else row.get('BAND','—'),d[4],d[5]+'/'+d[6])
                tooltip=' · '.join(x for x in (d[7],d[8],d[9],row.get('BAND','')) if x and x!='—')
                for j,v in enumerate(values):
                    item=QTableWidgetItem(v);item.setToolTip(tooltip);self.table.setItem(i,j,item)
                self.table.setRowHeight(i,40)
        finally:self.table.setUpdatesEnabled(True)
        self.prev.setEnabled(self.page>0);self.next.setEnabled(self.page<last);self.pagenote.setText(f'{offset+1}–{offset+len(rows)} / {len(self.rows)}' if rows else '—')
    def place(self):
        if not self.requested or not self.entry_card.isVisible() or not self.owner.dialog.isVisible():
            self.hide();self.tool.hide();return
        dialog=self.owner.dialog;screen=dialog.screen().availableGeometry();pos=history_position(dialog.frameGeometry(),screen,424,380)
        external=pos is not None
        if external!=self.floating:
            self.hide();self.tool.hide()
            if external:
                self.entry_row.row.removeWidget(self);self.tool_layout.addWidget(self)
            else:
                self.tool_layout.removeWidget(self);self.entry_row.row.addWidget(self,1,Qt.AlignmentFlag.AlignTop)
            self.floating=external
        if external:
            if self.tool.width()!=400 or self.tool.height()!=340:self.tool.resize(400,340)
            if self.tool.pos()!=pos:self.tool.move(pos)
            self.show()
            if not self.tool.isVisible():self.tool.show()
        else:
            self.tool.hide();self.show()


class ExtraSettings:
    def __init__(self,w,tabs,dialog):
        self.w=w;self.dialog=dialog;self.skim_notice='';self.dx_notice=''
        def page(name):
            area=QScrollArea();area.setWidgetResizable(True);box=QWidget();form=QFormLayout(box);area.setWidget(box);tabs.addTab(area,name);return form
        def label(form,text):
            c=QLabel(text);c.setWordWrap(True);form.addRow(c);return c
        def spin(form,name,value,lo,hi):
            c=QSpinBox();c.setRange(lo,hi);c.setValue(value);form.addRow(name,c);return c
        def edit(form,name,value):
            c=QLineEdit(str(value));form.addRow(name,c);return c
        def check(form,name,value):
            c=QCheckBox(name);c.setChecked(bool(value));form.addRow(c);return c
        def button(form,name,fn):
            c=QPushButton(name);c.clicked.connect(fn);form.addRow(c);return c
        p=w.prefs;form=page(tr('Передача ESP32'))
        self.level=QDoubleSpinBox();self.level.setRange(-60,32);self.level.setSingleStep(.5);self.level.setSuffix(' dB');self.level.setValue((w.audio_settings or [-38])[0]/2);self.level_dirty=False;self.level.valueChanged.connect(lambda _:setattr(self,'level_dirty',True));form.addRow(tr('Выход ES8311 / SPK'),self.level)
        label(form,tr('Уровень на плате P4 для звука Mac и FT8. В r8 было −19 dB. Значение 0 dB убирает это ослабление; положительное усиление может ограничивать пики. Начните с −10 dB, затем повышайте при контроле ALC/искажений.'))
        self.level_save=button(form,tr('Сохранить уровень на P4'),lambda:w.send('AUDIO SET '+str(round(self.level.value()*2))))
        self.gate_status=label(form,'')
        self.level_status=label(form,tr('Подключитесь к P4; изменение доступно в RX.'))
        label(form,tr('Приёмный ADC не меняется. SPK — мостовой выход: SPK− нельзя соединять с землёй. Для LINE IN нужен согласователь с дифференциальным входом.'))
        form=page(tr('Моя радиостанция'));self.call=edit(form,tr('Мой позывной'),p.value('ft_call',''));self.grid=edit(form,tr('Мой локатор'),p.value('ft_grid',''))
        profile=station_profile(p)
        self.station_fields={tag:edit(form,tr(label_text),profile[tag]) for tag,label_text in STATION_FIELDS}
        for box in self.station_fields.values():box.setMaxLength(240)
        label(form,'Общий профиль: FT8/FT4/FT2, LOG, DX NETWORK, PSK Reporter. Отдельный позывной кластера — только при необходимости.')
        form=page('FT8');label(form,'Позывной, локатор и данные оператора: Настройки → Моя радиостанция.')
        self.auto_dial=check(form,'Автоматическая частота FT8 / FT4 / FT2 / SSTV',int(p.value('digital_auto_dial',1)))
        label(form,'Рабочие частоты, МГц. Порядок: '+', '.join(b for _,_,b in BANDS)+'. Прочерк — частота не задана. FT2: экспериментальный план, проверьте местные правила.')
        self.dial_edits={m:edit(form,m,'; '.join('-' if v is None else f'{v/1e6:.6f}'.rstrip('0').rstrip('.') for v in dial_values(p,m))) for m in AUTO_DIAL_MODES}
        self.qso_cards=check(form,tr('Цветные карточки активных QSO (FT8 / FT4)'),int(p.value('ft_qso_cards',1)))
        repeat_title=label(form,tr('Запрет повторных QSO — срок действия'));repeat_title.setStyleSheet('font-size:15px;font-weight:bold;');
        label(form,tr('Одинаковый позывной, диапазон и цифровой вид.'))
        self.repeat_checks=[]
        repeat_row=QWidget();repeat_layout=QHBoxLayout(repeat_row);repeat_layout.setContentsMargins(0,0,0,0)
        for months,caption in ((0,'Сутки UTC'),(1,'1 месяц'),(6,'6 месяцев'),(12,'1 год')):
            box=QCheckBox(tr(caption));box.setChecked(repeat_months(p)==months);repeat_layout.addWidget(box);self.repeat_checks.append((months,box))
            def toggle(checked,own=box):
                if checked:
                    for _,other in self.repeat_checks:
                        if other is not own:other.setChecked(False)
                elif not any(c.isChecked() for _,c in self.repeat_checks):
                    own.setChecked(True)
            box.toggled.connect(toggle)
        form.addRow(repeat_row)
        label(form,tr('Выберите один период. FT8 и FT4: запрет AUTO CQ и ручного вызова. Сутки UTC — прежняя проверка текущего дня. Срок применяется после закрытия настроек. Уже начатый обмен можно завершить. SSTV/Olivia/PSK31: проверяется указанный CALL.'))
        self.fixed=check(form,tr('Фиксированная звуковая частота передачи'),int(p.value('ft_tx_fixed',0)))
        self.txhz=spin(form,tr('Частота генератора TX'),int(p.value('ft_tx_hz',1500)),200,3500);self.txhz.setSuffix(tr(' Гц'))
        label(form,tr('Это звуковая частота первого тона FT8, не частота VFO. Без фиксации ответ идёт на частоте корреспондента. При нескольких потоках дополнительные частоты выбираются рядом, с шагом 100 Гц; учитывайте полосу фильтра WOLF.'))
        self.streams=spin(form,tr('Одновременных QSO / потоков'),int(p.value('ft_streams',1)),1,3);self.retries=spin(form,tr('Максимум передач одного сообщения'),int(p.value('ft_retries',6)),2,10);self.ftlevel=spin(form,tr('Суммарный цифровой уровень FT8, %'),int(p.value('ft_level',70)),5,90)
        self.direct_extra=spin(form,tr('Дополнительных автоответов на мой CALL'),int(p.value('ft_direct_extra',3)),0,3)
        label(form,tr('В активном QSO — до 3 дополнительных ответов на адресные вызовы в том же RX-интервале. 0 отключает резерв. Общий уровень не увеличивается. При 6 потоках каждый слабее, чем при 3.'))
        label(form,tr('Нажатие на свежий позывной запускает ответ в подходящем 15-секундном интервале UTC. AUTO CQ выбирает случайные CQ и продолжает связи. До 6 потоков используют разные звуковые частоты и делят общий уровень. Все корреспонденты должны передавать в одном RX-интервале.'))
        label(form,tr('Поддержаны стандартные сообщения FT8 и позывные с /P, /R. Это не Fox/Hound. Автоответ не адресуется станциям, вызывающим другого оператора. Соревновательные сообщения и неизвестные хешированные позывные не выбираются.'))
        label(form,tr('Включите синхронизацию системного времени, настройте DIGU/DIGL без SPLIT, отключите VOX и проверьте вход WOLF. RX, СТОП FT8, перестройка, потеря связи и сон останавливают передачу. Она не возобновляется после подключения сама.'))
        form=page('Web Skimmers');self.enabled=check(form,tr('Получать данные на ESP32-P4'),False)
        self.source=QComboBox();self.source.addItems([tr('PSKReporter · кто слышит мой сигнал'),tr('PSKReporter · что слышит указанный приёмник'),'RBN / Telnet DX Cluster']);form.addRow(tr('Источник'),self.source)
        self.skimcall=edit(form,tr('Позывной для запроса / входа'),p.value('ft_call',''));self.only=check(form,tr('RBN: только споты моего позывного'),True)
        self.interval=spin(form,tr('Интервал PSKReporter, секунд'),300,300,3600);self.window=spin(form,tr('Глубина запроса, секунд'),3600,300,86400)
        self.host=edit(form,tr('RBN / Telnet адрес'),'telnet.reversebeacon.net');self.port=spin(form,tr('RBN / Telnet порт'),7000,1,65535)
        self.age=spin(form,tr('Скрывать споты старше, секунд'),int(p.value('skim_age',3600)),300,86400);self.labels=check(form,tr('Метки позывных поверх IQ-панорамы'),int(p.value('skim_labels',1)))
        self.skimsave=button(form,tr('Сохранить Web Skimmers на P4'),self.save_skimmers);self.skimstatus=label(form,tr('Подключитесь к плате для чтения настроек.'))
        label(form,tr('PSKReporter — не чаще раза в пять минут. RBN: 7000 для CW/RTTY, 7001 для FT8. P4 получает данные, Mac показывает таблицу и метки; IQ-панорама остаётся. Сервисы на дисплее WOLF работают через AT-мост независимо.'))
        button(form,tr('Проверить связь и состояние Web Skimmers'),self.check_skimmers)
        self.skimdetails=label(form,'')
        label(form,tr('Проверка PSKReporter: включите получение на P4, выберите «кто слышит мой сигнал», введите свой позывной и сохраните на P4. Передайте FT8 и подождите минимум 5 минут. Пустой ответ означает отсутствие отчётов. Для приёмного режима нужен позывной станции, которая публикует отчёты.'))
        label(form,tr('Web Skimmers показывает интернет-отчёты CW/цифры. Для SSB используйте вкладку DX-кластер. Кнопка проверки читает состояние P4 и не сокращает интервал запросов 300 с.'))
        form=page(tr('DX-кластер'))
        heading=label(form,'DX NETWORK  /  LIVE');heading.setStyleSheet('font-size:21px;font-weight:700;letter-spacing:1px;color:#27a8b8;')
        label(form,'Независимые соединения на Mac · только приём спотов · без нагрузки на P4')
        self.direct_feeds={};self.direct_labels={}
        colors=['#68bff4','#b1a3f7','#ee9994','#ee9994','#e4b85c','#49c9b9']
        for (name,key,default,(host,port)),color in zip(LIVE_SOURCES,colors):
            card=QWidget();card.setStyleSheet('QWidget#dxSource {border:1px solid '+color+';border-radius:8px;}');card.setObjectName('dxSource')
            layout=QVBoxLayout(card);layout.setContentsMargins(10,6,10,6);layout.setSpacing(3)
            box=QCheckBox(name);box.setChecked(bool(int(p.value(key,default))));box.setStyleSheet('font-weight:600;');layout.addWidget(box);self.direct_feeds[key]=box
            status=QLabel(host+':'+str(port));status.setWordWrap(True);layout.addWidget(status);self.direct_labels[name]=status;form.addRow(card)
        label(form,'PSK Reporter by Philip Gladstone · MQTT by Tom Fanning M0LTE. Подписка только на свой позывной; отчёты содержат частоту сигнала, не обязательно частоту VFO.')
        self.dx_current_band=check(form,'Только текущий диапазон',int(p.value('dx_current_band',1)))
        self.dx_current_mode=check(form,'Только текущий режим (споты без режима скрываются)',int(p.value('dx_current_mode',0)))
        self.dx_merge=check(form,'Объединять один позывной в пределах 100 Гц',int(p.value('dx_merge',1)))
        button(form,'Применить источники',self.apply_network)
        label(form,'Прежние источники · шлюз WOLF и HTTP PSKReporter')
        self.feeds={}
        for name,key in KEYS.items():
            caption={'WOLF':tr('WOLF Cluster · использовать позывной FT8 и частоту активного VFO'),
                     'Short-Wave':tr('Short-Wave · вещательные диапазоны'),
                     'PSKReporter':tr('PSKReporter · отчёты о позывном FT8')}.get(name,name)
            self.feeds[key]=check(form,caption,int(p.value(key,int(name!='PSKReporter'))))
        self.net_minutes=spin(form,tr('За последние, мин'),int(p.value('net_minutes',10)),1,60)
        label(form,tr('WOLF Cluster передаёт серверу ваш позывной и частоту, как при работе с дисплея WOLF. При пустом позывном включите его в настройках FT8. Списки обновляются раз в минуту, PSKReporter — раз в пять минут.'))
        label(form,tr('Дополнительный Telnet DX-кластер'))
        self.dx_enabled=check(form,tr('Подключать DX-кластер автоматически'),int(p.value('dx_enabled',0)))
        self.dx_host=edit(form,tr('Сервер'),p.value('dx_host','dxc.hamserve.uk'));self.dx_port=spin(form,tr('Порт'),int(p.value('dx_port',7300)),1,65535)
        self.dx_call=edit(form,tr('Другой позывной для Telnet'),p.value('dx_call',''))
        self.dx_call.setPlaceholderText(tr('Использовать позывной из FT8'))
        self.dx_ssb=check(form,tr('Метки в SSB; исключать явные CW/цифровые споты'),int(p.value('dx_ssb',1)))
        self.dx_age=spin(form,tr('Срок видимости спота'),int(p.value('dx_age',1800)),300,7200);self.dx_age.setSuffix(tr(' с'))
        button(form,tr('Сохранить и подключить / проверить'),self.check_dx)
        self.dx_status=label(form,'');self.dx_debug=QTextEdit();self.dx_debug.setReadOnly(True);self.dx_debug.setMaximumHeight(150);form.addRow(self.dx_debug)
        label(form,tr('Mac подключается к кластеру отдельно от P4. По умолчанию dxc.hamserve.uk:7300; нужен ваш позывной. Telnet без пароля. Метки расположены на частотах спотов; вне окна они остаются в таблице. Публикация спотов и сообщений не производится.'))
        label(form,tr('Споты без указанного режима также показываются в SSB. Известные CW/FT8/RTTY фильтруются. Метка не гарантирует, что станция сейчас слышна.'))
        form=page('LOG');self.logpath=QLineEdit(str(p.value('log_path',str(DEFAULT_PATH))))
        # Entry form first: no scrolling through history before typing a callsign.
        entry_row=LogEntryRow();card=QWidget();card.setObjectName('logCard');card.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed);entry=QGridLayout(card);entry.setContentsMargins(12,10,12,10);entry.setVerticalSpacing(7);entry.setColumnStretch(1,1);entry.setColumnStretch(3,1)
        heading=QLabel(tr('Новая связь · UTC'));heading.setObjectName('logHeadline');entry.addWidget(heading,0,0,1,4)
        self.log_context=None;self.manual_context=False;self.manual_result=None;self.loglive=QLabel('—');entry.addWidget(self.loglive,1,0,1,4)
        def input_at(row,col,title,default='',hint=''):
            c=QLineEdit(default);c.setMinimumHeight(34);c.setMinimumWidth(90);c.setPlaceholderText(hint);entry.addWidget(QLabel(tr(title)),row,col);entry.addWidget(c,row,col+1);return c
        self.logcall=input_at(2,0,'Позывной','','K1ABC');self.loggrid=input_at(2,2,'Локатор','','FN42')
        self.logcall.setMaxLength(15);self.logcall.setInputMethodHints(Qt.InputMethodHint.ImhLatinOnly | Qt.InputMethodHint.ImhPreferUppercase | Qt.InputMethodHint.ImhNoPredictiveText);self.loggrid.setMaxLength(8);self.logcall.returnPressed.connect(self.loggrid.setFocus)
        self.logname=input_at(3,0,'Имя оператора');self.logcity=input_at(3,2,'Город')
        for box in (self.logname,self.logcity):box.textEdited.connect(lambda text,b=box:normalize_contact_edit(b,text))
        self.logmode=QComboBox();self.logmode.addItems(['SSB','CW','FM','AM','RTTY','PSK31','PSK63','PSK125','FT8','FT4','FT2','OLIVIA','SSTV']);entry.addWidget(QLabel(tr('Режим ручной записи')),4,0);entry.addWidget(self.logmode,4,1)
        capture=QPushButton(tr('Текущая частота / режим'));capture.clicked.connect(self.capture_log_context);entry.addWidget(capture,4,2,1,2)
        self.rsts=input_at(5,0,'Переданный рапорт','59');self.rstr=input_at(5,2,'Принятый рапорт','59')
        self.logsave=QPushButton(tr('Записать завершённую связь сейчас'));self.logsave.clicked.connect(self.manual_log);entry.addWidget(self.logsave,6,0,1,3)
        clear=QPushButton(tr('Очистить'));clear.clicked.connect(self.clear_log_entry);entry.addWidget(clear,6,3)
        for box in (self.logmode,capture,self.logsave,clear):box.setMinimumHeight(34)
        # Reserve status height in all states, elide instead of relayout on lookup.
        self.logstatus=QLabel('');self.logstatus.setTextFormat(Qt.TextFormat.PlainText);self.logstatus.setWordWrap(True);self.logstatus.setFixedHeight(46);self.logstatus.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed);entry.addWidget(self.logstatus,7,0,1,4)
        for row in range(2,7):entry.setRowMinimumHeight(row,34)
        entry_row.row.addWidget(card,2,Qt.AlignmentFlag.AlignTop);self.qso_history=QsoHistory(self,entry_row,card);entry_row.row.addWidget(self.qso_history,1,Qt.AlignmentFlag.AlignTop)
        self.history_button=QPushButton(tr('История QSO'));self.history_button.setMinimumHeight(32);self.history_button.setEnabled(False);self.history_button.setFocusPolicy(Qt.FocusPolicy.NoFocus);self.history_button.clicked.connect(self.qso_history.reopen);entry.addWidget(self.history_button,8,2,1,2)
        self.manual_context_button=QPushButton('Частота / UTC вручную');self.manual_context_button.setMinimumHeight(32);self.manual_context_button.clicked.connect(self.offline_log_context);entry.addWidget(self.manual_context_button,8,0,1,2)
        card.setMinimumHeight(entry.minimumSize().height())
        form.addRow(entry_row)
        self.contact_result=None;self.contact_revision=0;self.contact_auto={};self.contact_dirty=set();self.contact_call='';self.contact_done=None
        self.contact_fields={'GRIDSQUARE':self.loggrid,'NAME':self.logname,'QTH':self.logcity}
        for key,box in self.contact_fields.items():box.textEdited.connect(lambda _,k=key:self.contact_dirty.add(k))
        self.contact_timer=QTimer(dialog);self.contact_timer.setSingleShot(True);self.contact_timer.setInterval(250);self.contact_timer.timeout.connect(self.lookup_contact)
        dialog.finished.connect(self.contact_timer.stop)
        self.contact_poll=QTimer(dialog);self.contact_poll.setInterval(80);self.contact_poll.timeout.connect(self.show_contact_result);dialog.finished.connect(self.contact_poll.stop)
        self.logcall.textChanged.connect(self.start_log_entry)
        self.logcall.editingFinished.connect(self.lookup_contact)
        label(form,'CALL: A–Z / 0–9 /, верхний регистр. При точном совпадении — локатор, имя и город из журнала.')
        label(form,tr('Левый Control · удерживайте для голосовой передачи. Поля можно заполнять, не отпуская Control. Частота и UTC фиксируются при вводе позывного.'))
        self.logfilter=edit(form,tr('Поиск по позывному'),'');self.logfilter.setClearButtonEnabled(True)
        self.log_worker=ThreadPoolExecutor(max_workers=1)
        self.import_result=None;self.log_result=None;self.log_version=None;self.log_rows=[];self.log_next_poll=0.
        self.log_timer=QTimer(dialog);self.log_timer.setSingleShot(True);self.log_timer.setInterval(180);self.log_timer.timeout.connect(self.refresh_log)
        self.logfilter.textChanged.connect(lambda _:self.log_timer.start());self.logpath.textChanged.connect(lambda _:self.log_timer.start());self.logpath.textChanged.connect(self.contact_path_changed)
        dialog.finished.connect(self.log_timer.stop);dialog.finished.connect(lambda _:self.log_worker.shutdown(wait=False,cancel_futures=True))
        self.logview=QTableWidget(0,11);self.online_revision=-1
        self.logview.setHorizontalHeaderLabels([tr('Дата UTC'),tr('Время UTC'),tr('Позывной'),tr('МГц'),tr('Режим'),tr('Передан'),tr('Принят'),tr('Локатор'),tr('Имя оператора'),tr('Город'),'Online QSL'])
        header=self.logview.horizontalHeader();header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for column,position in ((8,3),(9,4)):header.moveSection(header.visualIndex(column),position)
        self.logview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.logview.cellActivated.connect(self.edit_contact)
        self.logview.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.logview.setAlternatingRowColors(True)
        self.logview.verticalHeader().hide();self.logview.setMinimumHeight(155);form.addRow(self.logview)
        # Avoid scanning every cell for column sizing on each LOG dialog creation.
        for col,width in enumerate((106,84,108,94,84,76,76,82,130,130)):
            self.logview.setColumnWidth(col,width)
        self.logview.setColumnWidth(10,185)
        self.logtotal=QLabel(tr('Всего QSO')+': —');self.logtotal.setObjectName('logHeadline');form.addRow(self.logtotal)
        self.logsummary=label(form,'')
        self.log_online=label(form,'LOG SYNC · —');self.log_online.setWordWrap(True)
        label(form,tr('Чтобы изменить имя оператора и город, дважды нажмите на строку связи.'))
        form.addRow(tr('ADIF файл'),self.logpath);self.choose_button=button(form,tr('Выбрать ADIF файл'),self.choose_log)
        self.import_encoding=QComboBox();
        for title,code in ((tr('Авто (UTF-8 / UTF-16 / Windows-1251)'),'auto'),('UTF-8','utf-8-sig'),('Windows-1251','cp1251'),('Windows-1252','cp1252')):self.import_encoding.addItem(title,code)
        form.addRow(tr('Кодировка импорта ADIF'),self.import_encoding)
        label(form,tr('Импорт добавляет связи в сохранённый текущий журнал. Файл другого журнала выбирайте кнопкой импорта, а не в поле ADIF файл.'))
        self.cleanup_existing=check(form,tr('Удалять дубликаты текущего журнала при импорте'),int(p.value('log_cleanup_duplicates',1)))
        self.cleanup_existing.toggled.connect(lambda checked:p.setValue('log_cleanup_duplicates',int(checked)))
        label(form,tr('Дубликаты: одинаковые CALL, дата, время UTC, диапазон, режим и станция. Остаётся первая запись. Перед удалением сохраняется полная резервная копия.'))
        self.import_button=button(form,tr('Импорт ADIF из другого журнала…'),self.import_log);self.dedup_button=button(form,tr('Удалить дубликаты в журнале…'),self.dedup_log);self.import_status=label(form,'');self.import_status.setTextFormat(Qt.TextFormat.PlainText);
        self.export_button=button(form,tr('Экспортировать копию ADIF'),self.export_log);button(form,tr('Повторить запись ожидающих QSO'),lambda:(w.ft8.flush_logs(),self.refresh_log()))
        label(form,tr('Автозапись встроенного FT8 включена всегда. Завершённые связи записываются без нажатия кнопки: UTC, позывной, частота, диапазон, рапорты, локаторы. Для других режимов добавьте подтверждённую связь вручную.'))
        self.loaded=False;w.serviceLine.connect(self.on_line);dialog.finished.connect(lambda _:w.serviceLine.disconnect(self.on_line))
        if w.skimmers.config:self.load_skimmers(w.skimmers.config)
        if w.ready and not w.ft8.seq:
            w.send('AUDIO GET');w.send('SKIM GET')
        self.timer=QTimer(dialog);self.timer.timeout.connect(self.refresh_status);self.timer.start(500);dialog.finished.connect(self.timer.stop);self.refresh_status()
    def check_skimmers(self):
        self.skim_notice=''
        if not self.w.ready:self.skimdetails.setText(tr('Нет соединения с P4. Подключитесь на главном экране.'));return
        self.w.send('SKIM GET');self.w.send('SKIM POLL '+str(self.w.skimmers.cursor));self.w.send('DIAG')
    def save_dx(self):
        host=self.dx_host.text().strip();call=self.dx_call.text().strip().upper()
        if self.dx_enabled.isChecked() and (not re.fullmatch(r'[A-Za-z0-9.-]{1,253}',host) or not CALL.fullmatch(call or self.call.text().strip().upper())):raise ValueError(tr('DX-кластер: проверьте сервер, порт и свой позывной'))
        for key,value in dict(dx_enabled=int(self.dx_enabled.isChecked()),dx_host=host,dx_port=self.dx_port.value(),dx_call=call,dx_ssb=int(self.dx_ssb.isChecked()),dx_age=self.dx_age.value()).items():self.w.prefs.setValue(key,value)
    def network_values(self):
        return (tuple(c.isChecked() for c in self.direct_feeds.values()),self.dx_current_band.isChecked(),self.dx_current_mode.isChecked(),self.dx_merge.isChecked())
    def apply_network(self):
        for key,c in {**self.feeds,**self.direct_feeds}.items():self.w.prefs.setValue(key,int(c.isChecked()))
        for key in ('dx_current_band','dx_current_mode','dx_merge'):self.w.prefs.setValue(key,int(getattr(self,key).isChecked()))
        self.w.prefs.setValue('net_minutes',self.net_minutes.value())
        # Timer applies changes asynchronously; no network calls or radio commands here.
    def check_dx(self):
        self.dx_notice=''
        try:self.save_dx();self.w.prefs.sync();self.w.dxcluster.configure(force=True)
        except ValueError as e:self.dx_notice=str(e);self.dx_status.setText(self.dx_notice)
    def on_line(self,line):
        if line.startswith('AUDIO ') and self.w.audio_settings and not self.level_dirty:self.level.blockSignals(True);self.level.setValue(self.w.audio_settings[0]/2);self.level.blockSignals(False)
        if line.startswith('SKIM_CONFIG ') and not self.loaded and self.w.skimmers.config:self.load_skimmers(self.w.skimmers.config)
        if line.startswith(('SKIM_ERROR','SKIM_OK')):self.skim_notice=tr('Параметры сохранены на P4') if line=='SKIM_OK Saved' else line;self.skimstatus.setText(self.skim_notice)
        if line.startswith(('AUDIO_OK','AUDIO_ERROR')):self.level_status.setText(line)
    def load_skimmers(self,v):
        enabled,source,call,only,interval,window,host,port=v
        self.enabled.setChecked(bool(enabled));self.source.setCurrentIndex(source);self.skimcall.setText('' if call=='-' else call);self.only.setChecked(bool(only));self.interval.setValue(interval);self.window.setValue(window);self.host.setText(host);self.port.setValue(port);self.loaded=True
    def refresh_status(self):
        self.finish_manual_log();self.finish_import_log();self.show_contact_result();self.qso_history.place()
        if self.logview.isVisible() and not self.w.ft8.critical():
            self.show_log_result()
            self.update_online_status()
            if self.log_context is None:self.update_log_context_label()
            if self.log_result is None and not self.log_timer.isActive() and time.monotonic()>=self.log_next_poll:self.refresh_log()
        if self.skimdetails.isVisible():
            skim=self.w.skimmers.payload();self.skimdetails.setText((tr('P4 на связи. ') if self.w.ready else tr('P4 отключён. '))+skim['info'])
            self.skimstatus.setText(self.w.skimmers.config_summary()+ ('\n'+self.skim_notice if self.skim_notice else ''))
        if self.dx_status.isVisible():
            live={info['name']:info for info in self.w.station_feeds.direct_status}
            for name,key,default,_ in LIVE_SOURCES:
                info=live.get(name,dict(name=name,status='Выключен',count=0));label=self.direct_labels.get(name)
                if label:
                    value=info['status']+' · '+str(info['count'])
                    if label.text()!=value:label.setText(value)
            dx=self.w.dxcluster.payload();self.dx_status.setText(self.dx_notice or dx['info']);debug='\n'.join(dx['lines'])
            if self.dx_debug.toPlainText()!=debug:self.dx_debug.setPlainText(debug)
        rx=bool(self.w.ready and self.w.state and self.w.state[5:7]==[0,0]);self.level_save.setEnabled(rx);self.skimsave.setEnabled(rx and self.loaded)
        gate=re.search(r'\bspk_en=([01]) spk_open=(\d+)',self.w.network_diagnostic)
        self.gate_status.setText(tr('Усилитель SPK {value}. Включений от микрофона после запуска платы: {value1}').format(value=tr('включён') if gate[1] == '1' else tr('выключен'), value1=gate[2]) if self.w.ready and gate else '')
        if self.w.audio_settings:
            desired,actual,peak=self.w.audio_settings
            info=tr('Записано {value:g} dB; применено ').format(value=desired / 2)+(f'{actual/2:g} dB' if actual!=-999 else tr('ошибка кодека'))+tr('; максимум PCM {value:.1f}%').format(value=100 * peak / 32768)
            if peak and peak*10**(actual/40)>32767:info+=tr(' · возможна перегрузка DAC')
            self.level_status.setText(info)
    def save_skimmers(self):
        call=self.skimcall.text().strip().upper() or '-';host=self.host.text().strip()
        if not re.fullmatch('[A-Z0-9/-]{1,15}',call) or not re.fullmatch('[A-Za-z0-9.-]{1,95}',host):self.skim_notice=tr('Проверьте позывной и адрес');self.skimstatus.setText(self.skim_notice);return
        self.skim_notice=tr('Ожидание ответа P4…');self.w.send(f'SKIM SET {int(self.enabled.isChecked())} {self.source.currentIndex()} {call} {int(self.only.isChecked())} {self.interval.value()} {self.window.value()} {host} {self.port.value()}');self.skimstatus.setText(self.skim_notice)
    def read_dial(self):
        table={}
        for mode,box in self.dial_edits.items():
            parts=box.text().split(';')
            if len(parts)!=len(BANDS):raise ValueError(f'{mode}: нужно {len(BANDS)} значений, разделённых ;')
            vals=[]
            for raw,(lo,hi,band) in zip(parts,BANDS):
                raw=raw.strip().replace(',','.')
                if raw in ('','-','—'):vals.append(None);continue
                try:
                    hz=Decimal(raw)*1000000
                    if not hz.is_finite() or hz!=int(hz) or not lo<=hz<=hi:raise ValueError
                except (InvalidOperation,ValueError,OverflowError):raise ValueError(f'{mode} {band}: проверьте частоту в МГц')
                vals.append(int(hz))
            table[mode]=vals
        return table
    def validate(self):
        self.read_dial()
        if self.dx_enabled.isChecked() and (not re.fullmatch(r'[A-Za-z0-9.-]{1,253}',self.dx_host.text().strip()) or not CALL.fullmatch((self.dx_call.text().strip() or self.call.text().strip()).upper())):raise ValueError(tr('DX-кластер: проверьте адрес и позывной'))
        call=self.call.text().strip().upper();grid=self.grid.text().strip().upper()
        if grid:
            Sequencer(call,grid)
        elif call:
            if call=='CQ':raise ValueError(tr('Укажите собственный позывной FT8'))
            pack_call(call)
        path=Path(self.logpath.text()).expanduser()
        if not path.is_absolute() or path.suffix.lower() not in ('.adi','.adif'):raise ValueError(tr('Укажите полный путь к файлу .adi или .adif'))
    def apply(self):
        for mode,values in self.read_dial().items():self.w.prefs.setValue("digital_dial_"+mode,json.dumps(values))
        self.w.prefs.setValue("digital_auto_dial",int(self.auto_dial.isChecked()))
        for tag,box in self.station_fields.items():self.w.prefs.setValue('station_'+tag,box.text().strip())
        self.save_dx()
        for key,value in dict(ft_qso_cards=int(self.qso_cards.isChecked()),ft_repeat_months=next((m for m,c in self.repeat_checks if c.isChecked()),0),ft_call=self.call.text().strip().upper(),ft_grid=self.grid.text().strip().upper(),ft_streams=self.streams.value(),ft_direct_extra=self.direct_extra.value(),ft_tx_fixed=int(self.fixed.isChecked()),ft_tx_hz=self.txhz.value(),ft_retries=self.retries.value(),ft_level=self.ftlevel.value(),log_path=self.logpath.text(),skim_age=self.age.value(),skim_labels=int(self.labels.isChecked())).items():self.w.prefs.setValue(key,value)
        self.w.dxcluster.configure()
    def choose_log(self):
        if self.import_result is not None or self.manual_result is not None:return
        path,_=QFileDialog.getSaveFileName(self.dialog,tr('Выбрать журнал'),self.logpath.text(),'ADIF (*.adi *.adif)')
        if path:self.logpath.setText(path);self.refresh_log()
    def refresh_log(self):
        if self.import_result is not None:return
        self.log_next_poll=time.monotonic()+1
        if self.log_result:self.log_result.cancel()
        query=self.logfilter.text().strip()
        self.log_result=self.log_worker.submit(Logbook(self.logpath.text()).snapshot_with_count,query,self.log_version)
    def show_log_result(self):
        if not self.log_result or not self.log_result.done() or self.log_timer.isActive():return
        result,self.log_result=self.log_result,None
        try:key,rows,total=result.result()
        except OSError as exc:
            self.log_rows=[];self.log_version=None
            self.logview.setRowCount(0);self.logtotal.setText(tr('Всего QSO')+': —');self.logsummary.setText(str(exc));return
        if key[:2]!=(Path(self.logpath.text()).expanduser(),self.logfilter.text().strip()):return
        if rows is None:return
        started=time.monotonic()
        self.log_version=key
        self.log_rows=rows;self.online_revision=-1
        self.logtotal.setText(tr('Всего QSO')+f': {total:,}'.replace(',',' '))
        self.logview.setUpdatesEnabled(False)
        try:
            self.logview.setRowCount(len(rows))
            for i,row in enumerate(rows):
                for j,value in enumerate(display_qso(row)):
                    item=self.logview.item(i,j)
                    if item is None:self.logview.setItem(i,j,QTableWidgetItem(value))
                    elif item.text()!=value:item.setText(value)
        finally:self.logview.setUpdatesEnabled(True)
        self.w.health.persist(f"UI LOG render_ms={(time.monotonic()-started)*1000:.1f} rows={len(rows)}")
        self.logsummary.setText(tr('Последние завершённые связи: {value}').format(value=len(rows)) if rows else tr('Совпадений нет') if self.logfilter.text().strip() else tr('Журнал пока пуст'))
    def update_online_status(self):
        engine=getattr(self.w,'log_sync',None)
        if engine is None or self.online_revision==engine.revision:return
        from log_sync import identity,sync_indicator
        from log_sync_ui import status_text
        self.online_revision=engine.revision;snap=engine.snapshot
        path=str(Path(self.logpath.text()).expanduser().absolute())
        indicator=sync_indicator(snap,path);self.log_online.setText(indicator['label']+' · '+indicator['detail'].replace('\n',' | '));self.log_online.setStyleSheet('color: '+('#72d8a4' if indicator['state']=='ok' else '#ef9687' if indicator['state']=='error' else '#b3c9d4'))
        for i,row in enumerate(self.log_rows):
            statuses={s:v for s,v in snap['statuses'].get(identity(row),{}).items() if snap['configs'].get(s,{}).get('path')==path}
            value=status_text(statuses) or '—';item=self.logview.item(i,10)
            if item is None:self.logview.setItem(i,10,QTableWidgetItem(value))
            elif item.text()!=value:item.setText(value)
            self.logview.item(i,10).setToolTip(value)

    def edit_contact(self,index,column):
        if self.import_result is not None:return
        if not 0<=index<len(self.log_rows) or self.log_version is None:return
        row=self.log_rows[index]
        # Pin the row and journal shown even if new FT8 contacts arrive while editing.
        log=Logbook(self.log_version[0])
        pending=None
        class ContactDialog(QDialog):
            def reject(self):
                if pending is None:super().reject()
        editor=ContactDialog(self.dialog)
        editor.setWindowTitle(tr('Данные корреспондента')+' · '+row['CALL'])
        form=QFormLayout(editor)
        name=QLineEdit(contact_value(row,'NAME'))
        city=QLineEdit(contact_value(row,'QTH'))
        for box in (name,city):box.textEdited.connect(lambda text,b=box:normalize_contact_edit(b,text))
        form.addRow(tr('Имя оператора'),name)
        form.addRow(tr('Город'),city)
        encoded=row.get('APP_WOLFLINK_SSTV_PNG','')
        if encoded and len(encoded)<2400000:
            import base64,binascii
            from PySide6.QtGui import QPixmap
            preview=QLabel();photo=QPixmap()
            try:
                if photo.loadFromData(base64.b64decode(encoded,validate=True),'PNG'):
                    from PySide6.QtCore import Qt
                    preview.setPixmap(photo.scaled(640,496,Qt.KeepAspectRatio,Qt.SmoothTransformation));form.addRow('SSTV',preview)
            except (ValueError,binascii.Error):pass
        feedback=QLabel()
        feedback.setWordWrap(True)
        form.addRow(feedback)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(tr('Сохранить'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('Отмена'))
        form.addRow(buttons)
        timer=QTimer(editor)
        def save():
            nonlocal pending
            if pending is not None:return
            pending=self.log_worker.submit(log.update_contact,row,normalize_contact_text(name.text()),normalize_contact_text(city.text()))
            buttons.setEnabled(False);name.setReadOnly(True);city.setReadOnly(True)
            timer.start(50)
        def done():
            nonlocal pending
            if not pending.done():return
            timer.stop()
            try:pending.result()
            except (OSError,ValueError) as exc:
                feedback.setText(str(exc))
                pending=None;buttons.setEnabled(True);name.setReadOnly(False);city.setReadOnly(False)
            else:editor.accept()
        timer.timeout.connect(done)
        buttons.accepted.connect(save)
        buttons.rejected.connect(editor.reject)
        (city if column==9 else name).setFocus()
        editor.exec()
        timer.stop()
        self.refresh_log()
        editor.deleteLater()
    def log_operation_busy(self):
        w=self.w
        return bool(w.ft8.seq or w.ft8.critical() or w.held or w.front.owner is not None or (w.ready and w.state[5:7]!=[0,0]) or any(getattr(w.digital,k,False) for k in ('lease','preparing','tuning')))

    def operation_destination(self):
        destination=self.logpath.text().strip()
        if not destination or not Path(destination).expanduser().is_absolute():
            self.import_status.setText(tr('Укажите полный путь к текущему журналу.'));return None
        if Path(destination).expanduser().resolve()!=Path(str(self.w.prefs.value('log_path',str(DEFAULT_PATH)))).expanduser().resolve():
            self.import_status.setText(tr('Сначала сохраните выбранный путь журнала в настройках.'));return None
        return destination

    def set_log_operation_enabled(self,enabled):
        for widget in (self.import_button,self.dedup_button,self.import_encoding,self.cleanup_existing,self.choose_button,self.export_button,self.logpath,self.logsave):widget.setEnabled(enabled)

    def import_log(self):
        if self.import_result is not None or self.manual_result is not None:return
        if self.log_operation_busy():self.import_status.setText(tr('Для импорта остановите AUTO CQ и перейдите на приём.'));return
        destination=self.operation_destination()
        if not destination:return
        path,_=QFileDialog.getOpenFileName(self.dialog,tr('Импорт ADIF из другого журнала…'),str(Path.home()),'ADIF (*.adi *.adif *.ADI *.ADIF);;'+tr('Все файлы')+' (*)')
        if not path:return
        if self.log_operation_busy():self.import_status.setText(tr('Для импорта остановите AUTO CQ и перейдите на приём.'));return
        self.set_log_operation_enabled(False)
        self.import_status.setText(tr('Импорт ADIF… не закрывайте программу.'))
        self.import_result=self.log_worker.submit(import_adif,destination,path,self.import_encoding.currentData(),self.cleanup_existing.isChecked())
        health=self.w.health
        def completed(future):
            try:r=future.result();health.persist(f"ADIF IMPORT added={r['imported']} duplicates={r['duplicates']} removed={r['removed']} skipped={r['skipped']} encoding={r['encoding']} backup={bool(r['backup'])}")
            except Exception as e:health.persist('ADIF IMPORT FAIL '+str(e))
        self.import_result.add_done_callback(completed)

    def dedup_log(self):
        if self.import_result is not None or self.manual_result is not None:return
        if self.log_operation_busy():self.import_status.setText(tr('Для удаления дубликатов остановите AUTO CQ и перейдите на приём.'));return
        destination=self.operation_destination()
        if not destination:return
        answer=QMessageBox.question(self.dialog,tr('Удалить дубликаты?'),tr('Будет проверен весь текущий журнал. Останется первая запись каждого QSO. Перед изменением создаётся полная резервная копия. Продолжить?'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return
        if self.log_operation_busy():self.import_status.setText(tr('Для удаления дубликатов остановите AUTO CQ и перейдите на приём.'));return
        self.set_log_operation_enabled(False);self.import_status.setText(tr('Проверка дубликатов…'))
        self.import_result=self.log_worker.submit(remove_duplicates,destination)
        health=self.w.health
        def completed(future):
            try:r=future.result();health.persist(f"ADIF DEDUP removed={r['removed']} conflicts={r['conflicts']} backup={bool(r['backup'])}")
            except Exception as e:health.persist('ADIF DEDUP FAIL '+str(e))
        self.import_result.add_done_callback(completed)

    def finish_import_log(self):
        if self.import_result is None or not self.import_result.done():return
        future,self.import_result=self.import_result,None
        self.set_log_operation_enabled(True)
        try:r=future.result()
        except Exception as e:self.import_status.setText(str(e));return
        status=[]
        if 'imported' in r:
            status.append(tr('Добавлено: {added} · дубликатов: {duplicates} · пропущено: {skipped}').format(added=r['imported'],duplicates=r['duplicates'],skipped=r['skipped']))
            if r['reasons']:status.append(', '.join(f'{k}: {v}' for k,v in r['reasons'].items()))
            status.append(tr('Кодировка: ')+r['encoding'])
        status.append(tr('Удалено дубликатов из текущего журнала: {value}').format(value=r['removed']))
        if r['conflicts']:status.append(tr('Из них с отличающимися полями: {value} (первая запись сохранена)').format(value=r['conflicts']))
        if r['backup']:status.append(tr('Резервная копия: ')+r['backup'])
        self.import_status.setText('\n'.join(status));self.log_version=None;self.refresh_log()

    def export_log(self):
        if self.import_result is not None or self.manual_result is not None:return
        target,_=QFileDialog.getSaveFileName(self.dialog,tr('Копия журнала'),'WolfLink_export.adi','ADIF (*.adi)')
        if not target:return
        try:
            src=Path(self.logpath.text()).expanduser()
            if src.resolve()!=Path(target).resolve():shutil.copyfile(src,target)
            self.logstatus.setText(tr('Копия сохранена'))
        except OSError as e:self.logstatus.setText(str(e))
    def current_log_context(self):
        s=self.w.state
        if len(s)<9 or not self.w.ready or s[0] not in (0,1) or not s[8] or time.monotonic()-self.w.laststate>1.5:
            return None
        code=s[3+s[0]];protocol=self.w.protocol.upper()
        mode=protocol if protocol in ('FT8','FT4','FT2','OLIVIA','SSTV','RTTY','PSK31','PSK63','PSK125','CW') else {0:'SSB',1:'SSB',2:'CW',3:'FM',4:'FM',5:'AM',6:'AM',7:'AM',8:'AM',13:'RTTY',14:'SSB'}.get(code,'')
        return (time.time(),s[1+s[0]],mode)
    def update_log_context_label(self):
        ctx=self.log_context or self.current_log_context()
        if ctx is None:self.loglive.setText('Автономно · для нового QSO укажите частоту / UTC вручную');return
        from datetime import datetime,timezone
        stamp,hz,mode=ctx
        self.loglive.setText(('РУЧНОЙ UTC · ' if self.manual_context else '● ' if self.log_context else '○ ')+datetime.fromtimestamp(stamp,timezone.utc).strftime('%d.%m.%Y %H:%M:%S UTC')+' / Mac '+datetime.fromtimestamp(stamp).astimezone().strftime('%d.%m.%Y %H:%M:%S %z')+f'  ·  {hz/1e6:.6f} MHz  ·  {mode or chr(8212)}')
    def capture_log_context(self):
        if self.manual_result is not None:return
        ctx=self.current_log_context()
        if ctx is None:self.logstatus.setText(tr('Нет свежей частоты WOLF'));return
        self.log_context=ctx;self.manual_context=False
        if ctx[2]:self.logmode.setCurrentText(ctx[2])
        else:self.logstatus.setText(tr('Выберите вид работы для записи вручную.'))
        self.update_log_context_label()
        default='599' if ctx[2]=='CW' else '-10' if ctx[2] in ('FT8','FT4','FT2') else '59'
        self.rsts.setText(default);self.rstr.setText(default)
    def offline_log_context(self):
        if self.manual_result is not None:return
        if self.w.held or self.w.front.owner or self.w.ft8.critical() or self.w.digital.lease or self.w.digital.preparing:return
        from datetime import datetime,timezone
        from decimal import Decimal,InvalidOperation
        d=QDialog(self.dialog);d.setWindowTitle('QSO · частота и UTC вручную');form=QFormLayout(d)
        current=datetime.now(timezone.utc)
        date=QLineEdit(current.strftime('%Y%m%d'));clock=QLineEdit(current.strftime('%H%M%S'));freq=QLineEdit();freq.setPlaceholderText('7.105000')
        if self.log_context:
            old,hz,_=self.log_context;old=datetime.fromtimestamp(old,timezone.utc);date.setText(old.strftime('%Y%m%d'));clock.setText(old.strftime('%H%M%S'));freq.setText(f'{hz/1e6:.6f}')
        form.addRow('Дата UTC (ГГГГММДД)',date);form.addRow('Время UTC (ЧЧММСС)',clock);form.addRow('Частота (МГц)',freq)
        note=QLabel('Только запись реальной завершённой связи. Не управляет трансивером.');note.setWordWrap(True);form.addRow(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);form.addRow(buttons);buttons.rejected.connect(d.reject)
        def accept():
            try:
                stamp=datetime.strptime(date.text().strip()+clock.text().strip(),'%Y%m%d%H%M%S').replace(tzinfo=timezone.utc).timestamp()
                if len(date.text().strip())!=8 or len(clock.text().strip())!=6 or stamp>time.time()+1:raise ValueError()
                value=Decimal(freq.text().strip().replace(',','.'))*1000000
                if not value.is_finite() or value!=value.to_integral_value():raise ValueError()
                hz=int(value)
                if not any(lo<=hz<=hi for lo,hi,_ in BANDS):raise ValueError()
            except (ValueError,InvalidOperation,OverflowError):note.setText('Проверьте UTC (8+6 цифр, не будущее) и любительский диапазон.');return
            self.log_context=(stamp,hz,self.logmode.currentText());self.manual_context=True;self.update_log_context_label();d.accept()
        buttons.accepted.connect(accept);d.exec()
    def start_log_entry(self,text):
        normalized=normalize_call(text)
        if normalized!=text:
            cursor=len(normalize_call(text[:self.logcall.cursorPosition()]))
            previous=self.logcall.blockSignals(True)
            self.logcall.setText(normalized);self.logcall.setCursorPosition(cursor)
            self.logcall.blockSignals(previous)
        if normalized!=self.contact_call:
            self.contact_call=normalized
            self.reset_contact_lookup()
        if not normalized:self.log_context=None;self.manual_context=False;self.update_log_context_label()
        elif self.log_context is None:self.capture_log_context()
    def reset_contact_lookup(self):
        self.contact_revision+=1
        self.qso_history.reset();self.history_button.setEnabled(False)
        self.contact_timer.stop();self.contact_poll.stop();self.contact_done=None
        if self.contact_result is not None:self.contact_result[2].cancel();self.contact_result=None
        # Clear only values inserted by the lookup, never overwrite a manual edit.
        for key,old in self.contact_auto.items():
            box=self.contact_fields[key]
            if key not in self.contact_dirty and box.text()==old:box.clear()
        self.contact_auto={}
        if not self.logcall.text():self.contact_dirty.clear()
        self.logstatus.clear()
        if len(self.logcall.text())>=3:self.contact_timer.start()
    def contact_path_changed(self,_):self.reset_contact_lookup()
    def lookup_contact(self):
        self.contact_timer.stop()
        call=self.logcall.text();path=self.logpath.text()
        if len(call)<3 or not any(c.isdigit() for c in call) or self.manual_result is not None or self.import_result is not None:return
        if self.contact_result is not None or self.contact_done==(call,path):return
        self.contact_result=(self.contact_revision,(call,path),self.log_worker.submit(Logbook(path).contact_details,call));self.contact_poll.start()
    def show_contact_result(self):
        if self.contact_result is None:return
        revision,key,future=self.contact_result
        if not future.done():return
        self.contact_result=None;self.contact_poll.stop()
        if revision!=self.contact_revision or key!=(self.logcall.text(),self.logpath.text()) or self.manual_result is not None:return
        try:count,values,rows=future.result()
        except (OSError,ValueError) as exc:self.logstatus.setText(str(exc));return
        self.contact_done=key
        if not count:return
        for tag,value in values.items():
            box=self.contact_fields[tag]
            if value and tag not in self.contact_dirty and (not box.text() or box.text()==self.contact_auto.get(tag)):
                box.setText(value.upper() if tag=='GRIDSQUARE' else normalize_contact_text(value));self.contact_auto[tag]=box.text()
        self.logstatus.setText(f'{key[0]} · '+tr('Связей в журнале')+f': {count}. '+tr('Данные корреспондента найдены.'))
        self.history_button.setEnabled(True);self.qso_history.populate(key[0],rows)
    def clear_log_entry(self):
        if self.manual_result is not None:return
        for c in (self.logcall,self.loggrid,self.logname,self.logcity):c.clear()
        self.contact_dirty.clear();self.contact_auto={}
        self.log_context=None;self.manual_context=False;self.update_log_context_label();self.logcall.setFocus()
    def finish_manual_log(self):
        if self.manual_result is None or not self.manual_result.done():return
        future,self.manual_result=self.manual_result,None
        self.logsave.setEnabled(True)
        for c in (self.logcall,self.loggrid,self.logname,self.logcity,self.rsts,self.rstr,self.logmode,self.logpath):c.setEnabled(True)
        try:result=future.result()
        except (ValueError,OSError) as exc:self.logstatus.setText(str(exc));return
        if result is not None:
            # The worker found a completed same-day QSO. Preserve the draft.
            from repeat_dialog import confirm_repeat
            path,entry,call,band,mode=result
            if not confirm_repeat(self.dialog,call,band,mode,logging=True):
                self.logstatus.setText(tr('Повторная запись отменена'));return
            self.submit_manual_log(self.log_worker.submit(Logbook(path).append,entry));return
        self.clear_log_entry();self.refresh_log();self.logstatus.setText(tr('Связь записана'))
    def manual_log(self):
        if self.manual_result is not None or self.import_result is not None:return
        self.lookup_contact();self.show_contact_result()
        if self.contact_result is not None:
            self.logstatus.setText(tr('Проверка позывного в журнале… повторите сохранение после заполнения.'));return
        try:
            if self.log_context is None:self.capture_log_context()
            if self.log_context is None:raise ValueError('Без WOLF: нажмите «Частота / UTC вручную» и укажите фактические данные QSO')
            start,hz,_=self.log_context;now=start if self.manual_context else time.time()
            mode=self.logmode.currentText();call=self.logcall.text().strip().upper()
            entry=record(call,self.call.text().strip().upper(),self.loggrid.text().strip().upper(),self.grid.text().strip().upper(),start,now,hz,self.rsts.text(),self.rstr.text(),mode,name=normalize_contact_text(self.logname.text()),city=normalize_contact_text(self.logcity.text()),profile={k:v.text().strip() for k,v in self.station_fields.items()})
            from worked import DIGITAL,read_day,band_of,utc_day,queued_keys
            day=utc_day(now);path=Path(self.logpath.text()).expanduser();pending=tuple(self.w.ft8.pending_logs)
            band=band_of(hz)
            def write():
                if mode.upper() in DIGITAL and (day,band,mode.upper(),call) in (read_day(path,day)|queued_keys(pending,day)):
                    return path,entry,call,band,mode
                Logbook(path).append(entry)
            self.submit_manual_log(self.log_worker.submit(write))
        except (ValueError,OSError) as e:self.logstatus.setText(str(e))

    def submit_manual_log(self,future):
        self.manual_result=future;self.logsave.setEnabled(False);self.logstatus.setText(tr('Запись ADIF…'))
        for c in (self.logcall,self.loggrid,self.logname,self.logcity,self.rsts,self.rstr,self.logmode,self.logpath):c.setEnabled(False)
