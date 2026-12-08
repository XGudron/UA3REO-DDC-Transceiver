"""Desktop preferences. No S3 GPIO, OTA or Wi-Fi endpoints are sent to P4."""
from language import tr
import time
from PySide6.QtCore import QTimer, Qt, QUrl, QStandardPaths, QMimeData
from pathlib import Path
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication
from voice import EQ_EDGES, mic_eq_values
from transport import AUDIO_PROFILES, audio_profile
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QTabWidget, QTextEdit,
    QVBoxLayout, QWidget, QScrollArea, QSlider, QHBoxLayout, QGridLayout, QColorDialog, QFileDialog)
from PySide6.QtGui import QColor
import language
import sys
from concurrent.futures import ThreadPoolExecutor, Future
import cat_commands as cat
from receiver import USBIQ
from iq_recovery import fresh_inventory
from ota import OTAPage
from service_settings import ServiceSettings
from extra_settings import ExtraSettings
from appearance import THEMES, BACKGROUNDS, selected, visible_bands, NEON_QSS, setup_navigation, settings_stylesheet, background_adjustments, save_appearance, button_colors, save_button_colors, PANEL_LAYOUTS, panel_layout, save_panel_layout
from logbook import BANDS
from propagation import options as station_options


def iq_options(prefs):
    def number(name, default, lo, hi):
        try:
            return max(lo, min(hi, int(prefs.value('iq_' + name, default))))
        except (TypeError, ValueError):
            return default
    n = number('fft', 4096, 1024, 8192)
    return dict(fft=n if n in (1024, 2048, 4096, 8192) else 4096,
                span=number('span', 48000, 3000, 48000),
                floor=number('floor', -120, -180, -20),
                ceiling=number('ceiling', -40, -140, 20),
                brightness=number('brightness', 150, 50, 300),
                average=number('average', 35, 0, 95),
                dc=bool(number('dc', 1, 0, 1)),
                swap=bool(number('swap', 0, 0, 1)))


def settings_dialog(w, initial_page=None):
    existing = getattr(w, '_settings_dialog', None)
    if existing is not None:
        if initial_page:
            existing.select_page(initial_page)
        existing.raise_()
        return existing
    if w.front.owner is not None:
        w.front.cancel()
    class SettingsDialog(QDialog):
        def reject(self):
            if getattr(self, 'ota', None) and self.ota.busy:
                self.ota.status.setText(tr('Дождитесь завершения операции обновления.'))
                return
            if getattr(self,'save_and_close',None):self.save_and_close()
            else:super().reject()
    d = SettingsDialog(w)
    d.setWindowTitle(tr('WOLF · Настройки'))
    d.setObjectName("settingsR21")
    d.setStyleSheet(settings_stylesheet(selected(w.prefs,"ui_theme",THEMES)))
    d.resize(900, 650)
    geometry=w.prefs.value('settings_geometry',None)
    if geometry:d.restoreGeometry(geometry)
    screen=d.screen().availableGeometry()
    d.resize(min(max(d.width(), 740),screen.width()-40),min(d.height(),screen.height()-70))
    layout = QVBoxLayout(d)
    tabs = QTabWidget()

    def page(title):
        widget = QWidget()
        form = QFormLayout(widget)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        area=QScrollArea();area.setWidgetResizable(True);area.setWidget(widget);tabs.addTab(area, title)
        return form

    def help_text(form, text):
        label = QLabel(text)
        label.setWordWrap(True)
        form.addRow(label)
        return label

    def combo(form, title, values, current):
        c = QComboBox()
        for label, value in values:
            c.addItem(label, value)
        c.setCurrentIndex(max(0, c.findData(current)))
        form.addRow(title, c)
        return c

    def spin(form, title, value, lo, hi, suffix=''):
        c = QSpinBox()
        c.setRange(lo, hi)
        c.setValue(value)
        c.setSuffix(suffix)
        form.addRow(title, c)
        return c

    form = page(tr('Подключение'))
    lang=combo(form,tr('Язык интерфейса / Language'),[('Русский','ru'),('English','en')],language.current)
    host = QLineEdit(str(w.prefs.value('host', 'wolflink.local')))
    host.setPlaceholderText(tr('IP платы или wolflink.local'))
    form.addRow(tr('Адрес ESP32-P4'), host)
    key = QLineEdit(str(w.prefs.value('key_r4', '123')))
    key.setEchoMode(QLineEdit.EchoMode.Password)
    form.addRow(tr('Ключ консоли'), key)
    profile = combo(form, tr('Профиль CAT'), [(v, v) for v in cat.PROFILES],
                    str(w.prefs.value('cat_model', 'AUTO')))
    help_text(form, tr('Выберите сеть Wi-Fi на дисплее WOLF. Подключите Mac к той же локальной сети. Укажите IP трансивера или wolflink.local. Порт консоли 47120.'))
    help_text(form, tr('Ключ консоли меняется через USB P4 с помощью tools/setup_usb.py. Шина WOLF использует SDA GPIO4, SCL GPIO5 и адрес 0x76. Для CAT выберите в WOLF TS-2000 или FT-450. Профиль AUTO определяет его по ответу ID.'))

    reconnect=QCheckBox(tr('Восстанавливать соединение после обрыва'))
    reconnect.setChecked(bool(int(w.prefs.value('reconnect',1))))
    form.addRow(reconnect)

    form = page(tr('Звук Mac'))
    devices = []
    for kind, title in [('input', tr('Микрофон Mac')), ('output', tr('Выход звука Mac'))]:
        c = QComboBox()
        form.addRow(title, c)
        devices.append((kind, c))
    audio_refresh=QPushButton(tr('Обновить список аудиоустройств'));form.addRow(audio_refresh)
    audio_route=QLabel('');audio_route.setWordWrap(True);form.addRow(audio_route)
    help_text(form,tr('Bluetooth: Авто — микрофон выбранного выхода. При подключении гарнитуры используется её микрофон; при отключении — системный вход. Для качественного стерео выберите встроенный микрофон или отключите вход. Гарнитурный режим может снижать качество звука. Декодеры независимы от выхода.'))
    gain = spin(form, tr('Уровень микрофона'), int(w.prefs.value('gain', 70)), 0, 100, '%')
    reduction=spin(form,tr('Подавление шума микрофона TX'),int(w.prefs.value('voice_reduction',8)),0,30,' dB')
    presence=spin(form,tr('Верх голоса TX · 1,8–3 кГц'),int(w.prefs.value('voice_presence',3)),0,6,' dB')
    cutoff=combo(form,tr('Фильтр высокочастотного шума TX'),[(tr('Выключен'),0)]+[(tr('{value} Гц').format(value=n),n) for n in (2400,2700,3000,3400,4000)],int(w.prefs.value('voice_cutoff',0)))
    help_text(form,tr('Фильтр ослабляет шипение выше выбранной частоты. Меньшее значение также приглушает согласные. Обработка действует только на голосовую PTT.'))
    form.addRow(QLabel(tr('Эквалайзер микрофона TX')))
    eq_boxes=[]
    def apply_eq():
        gains=tuple(box.value() for box in eq_boxes)
        for i,db in enumerate(gains):
            w.prefs.setValue(f"mic_eq_{i}",db)
        if w.audio:
            w.audio.voice.set_equalizer(gains)
    eq_panel=QWidget();eq_layout=QHBoxLayout(eq_panel);eq_layout.setContentsMargins(0,0,0,0)
    for i,db in enumerate(mic_eq_values(w.prefs)):
        label=f"{EQ_EDGES[i]}–{EQ_EDGES[i+1]}"
        col=QVBoxLayout();caption=QLabel(label);caption.setAlignment(Qt.AlignmentFlag.AlignCenter);caption.setToolTip(label+' '+tr('Гц'));col.addWidget(caption)
        slider=QSlider(Qt.Orientation.Vertical);slider.setRange(-12,12);slider.setTickPosition(QSlider.TickPosition.TicksBothSides);slider.setTickInterval(6);slider.setValue(db);slider.setMinimumHeight(105);slider.setToolTip(label+' Hz');col.addWidget(slider,1,Qt.AlignmentFlag.AlignHCenter)
        box=QSpinBox();box.setRange(-12,12);box.setSuffix(' dB');box.setValue(db);box.setMaximumWidth(76);col.addWidget(box);eq_layout.addLayout(col,1)
        slider.valueChanged.connect(box.setValue);box.valueChanged.connect(slider.setValue)
        box.setObjectName(f"mic_eq_{i}")
        eq_boxes.append(box)
        box.valueChanged.connect(apply_eq)
    form.addRow(eq_panel)
    reset_eq=QPushButton(tr("Сбросить эквалайзер в 0 дБ"))
    reset_eq.clicked.connect(lambda: [box.setValue(0) for box in eq_boxes])
    form.addRow(reset_eq)
    rx_profile = combo(form, tr('Профиль задержки RX'),
        [(f"{name} · {count*5} ms" if key!="adaptive" else "Adaptive · 20–240 ms", key)
         for key,(name,count) in AUDIO_PROFILES.items()], audio_profile(w.prefs.value('audio_profile','adaptive')))
    help_text(form,tr('Ultra Low Latency — 20 мс; Balanced — 40 мс; Stable — 80 мс. Adaptive автоматически увеличивает запас при джиттере или нехватке PCM и медленно уменьшает его. Это сетевой запас, не полная задержка звука.'))
    help_text(form, tr('Звук и FT8 используют прежний поток ES8311 → P4 → Wi-Fi. USB I/Q подключается отдельно и не воспроизводится в динамиках. Громкость приёма регулируется на главной панели.'))

    form = page('USB I/Q')
    view = combo(form, tr('Показывать панораму'), [
        (tr('Авто · во всех режимах, кроме экрана FT8'), 'auto'),
        (tr('Во всех режимах · вместе с FT8 в DIGL/DIGU'), 'always'),
        (tr('Выключена · только декодирование'), 'off')], str(w.prefs.value('iq_view', 'auto')))
    iq = QComboBox()
    form.addRow(tr('Вход трансивера'), iq)
    source = combo(form, tr('Частота в центре'), [
        (tr('Активный VFO · обычный одиночный приём'), 'active'),
        (tr('VFO A · IQ WOLF при Dual USB IQ + Dual RX'), 'A'),
        (tr('VFO B · AUDIO WOLF при Dual USB IQ + Dual RX'), 'B')],
        str(w.prefs.value('iq_vfo', 'active')))
    help_text(form, tr('Для прошивки 16.61: IQ WOLF Transceiver, 2 канала × 24 бита, 48 000 Гц. Проверьте формат в «Настройке Audio-MIDI» macOS. Автовыбор ищет только вход с WOLF и IQ в имени.') if sys.platform!='win32' else tr('Выберите вход IQ WOLF, два канала, 48 000 Гц. Формат устройства задаётся в параметрах звука Windows.'))
    help_text(form, tr('AUDIO WOLF Transceiver обычно передаёт демодулированный звук. Используйте его для IQ только при соответствующей настройке трансивера (Dual USB IQ). Выбор VFO здесь меняет только подписи частот и не переключает WOLF. В Dual RX согласуйте его с Dual RX IQ / Dual USB IQ на трансивере.'))
    refresh = QPushButton(tr('Обновить список входов и выходов'))
    form.addRow(refresh)
    restart = QPushButton(tr('Перезапустить текущий USB I/Q'))
    restart.clicked.connect(w.restart_iq)
    form.addRow(restart)
    usb_note = help_text(form, '')
    help_text(form, tr('USB I/Q автоматически восстанавливается после подключения кабеля в безопасном RX. Для ручного выбора обновите список входов. Разрешите доступ к микрофону для WolfLink (при запуске из исходников — для Terminal/Python) в настройках конфиденциальности macOS.') if sys.platform!='win32' else tr('Разрешите настольным приложениям доступ к микрофону в параметрах конфиденциальности Windows. После подключения нового устройства обновите список.'))

    form = page(tr('Панорама'))
    pan=QCheckBox(tr('Показывать спектр панорамы и водопад'));pan.setChecked(bool(int(w.prefs.value('pan_enabled',1))));form.addRow(pan)
    iq_enabled=QCheckBox(tr('Включить порт USB I/Q'));iq_enabled.setChecked(bool(int(w.prefs.value('iq_enabled',0))));form.addRow(iq_enabled)
    help_text(form,tr('USB I/Q можно включить до подключения кабеля. Без галочки вход не опрашивается; карта диапазона I²C и позывные остаются доступны.'))
    swr_cal=QLineEdit(str(w.prefs.value('swr_points','') or ''))
    swr_cal.setPlaceholderText(tr('Пусто: исходные деления CAT'))
    form.addRow(tr('Калибровка КСВ (CAT)'),swr_cal)
    help_text(form,tr('Необязательно: пять измеренных кодов RM1 через запятую для КСВ 1, 1.5, 2, 3, 5. Без калибровки вторая стрелка показывает деления CAT, не выдуманное отношение КСВ.'))
    opts = iq_options(w.prefs)
    fft = combo(form, tr('Размер FFT'), [(str(n), n) for n in (1024, 2048, 4096, 8192)], opts['fft'])
    span = combo(form, tr('Полоса на экране'), [(tr('{value} кГц').format(value=n // 1000), n) for n in (3000, 6000, 12000, 24000, 48000)], opts['span'])
    fps = combo(form, tr('Обновление'), [(tr('{n} кадров/с').format(n=n), n) for n in (5, 10, 15, 20)], int(w.prefs.value('iq_fps', 15)))
    floor = spin(form, tr('Низ шкалы'), opts['floor'], -180, -20, ' dBFS')
    ceiling = spin(form, tr('Верх шкалы'), opts['ceiling'], -140, 20, ' dBFS')
    brightness=spin(form,tr('Яркость водопада'),opts['brightness'],50,300,'%')
    help_text(form,tr('Для более высоких пиков уменьшите верх шкалы, например до −50 dBFS. Яркость водопада не меняет измеренный уровень сигнала.'))
    average = spin(form, tr('Сглаживание спектра'), opts['average'], 0, 95, '%')
    dc = QCheckBox(tr('Удалять постоянную составляющую I/Q'))
    dc.setChecked(opts['dc'])
    form.addRow(dc)
    swap = QCheckBox(tr('Поменять I и Q (зеркальное отражение спектра)'))
    swap.setChecked(opts['swap'])
    form.addRow(swap)
    help_text(form, tr('48 кГц — полная полоса USB этой прошивки, ±24 кГц от центра. Меньшая полоса увеличивает центральную часть спектра. FFT 4096 даёт шаг 11,72 Гц. Шкала dBFS показывает цифровой уровень; S-метр трансивера в dBm остаётся отдельным.'))

    af=QCheckBox(tr('Показывать спектр звукового канала Wi-Fi'));af.setChecked(bool(int(w.prefs.value('af_enabled',1))));form.addRow(af)
    afspan=spin(form,tr('Звуковой спектр: верхняя частота'),int(w.prefs.value('af_span',8000)),1000,8000,tr(' Гц'))
    affloor=spin(form,tr('Звуковой спектр: низ шкалы'),int(w.prefs.value('af_floor',-100)),-160,-20,' dBFS')
    afceiling=spin(form,tr('Звуковой спектр: верх шкалы'),int(w.prefs.value('af_ceiling',0)),-80,0,' dBFS')
    help_text(form,tr('Спектр принимаемого звука до 8 кГц при потоке 16 кГц. Это спектр сигнала, а не измерение АЧХ тракта; фильтры WOLF могут быть уже.'))
    d.services=ServiceSettings(w,tabs,d)
    d.extra=ExtraSettings(w,tabs,d)
    from log_sync_ui import LogSyncPage
    d.log_sync=LogSyncPage(w,d,page("LOG Online Sync"))

    form=page(tr('Внешний вид'))
    theme=combo(form,tr('Стиль программы'),[(tr(label),k) for k,label in THEMES],selected(w.prefs,'ui_theme',THEMES))
    radio_layout=combo(form,tr('Компоновка приборов'),[(tr(label),k) for k,label in PANEL_LAYOUTS],panel_layout(w.prefs))
    help_text(form,tr('Classic сохраняет исходную панель; Compact и Digital уменьшают высоту; Hybrid добавляет быстрые кнопки. Выбор независим от темы и рабочего пространства.'))
    def preview_theme(_):
        # Re-polishing the entire multi-page Qt dialog can stall the 20 ms
        # FT scheduler. During a live exchange use the small color sample;
        # the full native theme takes effect on the next opening.
        pass  # Native window is styled on next opening; no full re-polish here.
    theme.currentIndexChanged.connect(preview_theme)
    background=combo(form,tr('Фон главной панели'),[(tr(label),k) for k,label in BACKGROUNDS],selected(w.prefs,'ui_background',BACKGROUNDS))
    help_text(form,tr('Исходный WOLF (r20) и фон темы сохраняют прежний внешний вид главной панели. Изменения не влияют на радио и звук.'))
    bg_options=background_adjustments(w.prefs)
    def bg_slider(title,value,lo,hi):
        row=QWidget();lay=QHBoxLayout(row);lay.setContentsMargins(0,0,0,0)
        slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(lo,hi);slider.setValue(value)
        amount=QLabel(f'{value}%');amount.setMinimumWidth(48);slider.valueChanged.connect(lambda v:amount.setText(f'{v}%'))
        lay.addWidget(slider,1);lay.addWidget(amount);form.addRow(tr(title),row);return slider
    bg_brightness=bg_slider('Яркость фона',bg_options['brightness'],70,130)
    bg_tint=bg_slider('Примесь цвета',bg_options['tint'],0,35)
    bg_color=QPushButton();bg_color_value=bg_options['tint_color']
    preview=QLabel(tr('Образец оттенка фона'));preview.setAlignment(Qt.AlignmentFlag.AlignCenter);preview.setMinimumHeight(56)
    def refresh_preview(*_):
        bg_color.setText(bg_color_value.upper())
        base={'classic':'#111b27','aurora':'#193e42','cyan':'#123448','light':'#f3f5f8','titanium':'#293642','aurora_pro':'#18483f','gold':'#332b20','military':'#293b2c','ice_white':'#eaf2f8','violet':'#322741','carbon':'#252d30','champagne':'#302c26','arctic':'#e5edf1','ocean':'#123747','copper':'#382c27','mono':'#282828'}[theme.currentData()]
        if background.currentData()=='aurora':base='#d0f0e5' if theme.currentData() in ('light','ice_white','arctic') else '#235c55'
        a=QColor(base);b=QColor(bg_color_value);m=bg_tint.value()/100;v=bg_brightness.value()/100
        rgb=[round((1-m)*x+m*y) for x,y in zip((a.red(),a.green(),a.blue()),(b.red(),b.green(),b.blue()))]
        rgb=[round(x*v) if v<=1 else round(x+(255-x)*(v-1)) for x in rgb]
        color=QColor(*rgb).name();fg='#172b3b' if sum(rgb)>400 else '#e3edf5'
        preview.setStyleSheet(f'background:{color};color:{fg};border:1px solid #547485;border-radius:6px;')
    def choose_color():
        # Non-blocking dialog, as for the main settings window.
        picker=QColorDialog(QColor(bg_color_value),d);picker.setWindowTitle(tr('Цвет примеси фона'))
        picker.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog,True)
        def chosen(color):
            nonlocal bg_color_value
            if color.isValid():bg_color_value=color.name();refresh_preview()
        picker.colorSelected.connect(chosen);picker.finished.connect(picker.deleteLater);picker.open()
    bg_color.clicked.connect(choose_color);form.addRow(tr('Цвет примеси фона'),bg_color);form.addRow(preview)
    for control in (bg_brightness,bg_tint):control.valueChanged.connect(refresh_preview)
    theme.currentIndexChanged.connect(refresh_preview);background.currentIndexChanged.connect(refresh_preview)
    help_text(form,tr('100% и 0% сохраняют исходный фон. Меняется только фон главной панели; цвета позывных, приборов, текста и графиков сохранены. Применяется при закрытии настроек.'))
    def reset_background():
        nonlocal bg_color_value
        bg_color_value='#32a8c0';theme.setCurrentIndex(0);background.setCurrentIndex(0);bg_brightness.setValue(100);bg_tint.setValue(0);refresh_preview()
    reset_style=QPushButton(tr('Вернуть исходный вид'));reset_style.clicked.connect(reset_background);form.addRow(reset_style);refresh_preview()
    # Per-theme independent backlight. Empty field means original theme.
    current_button_theme=theme.currentData();button_cfg=button_colors(w.prefs,current_button_theme)
    active_color=QLineEdit(button_cfg['active']);pressed_color=QLineEdit(button_cfg['pressed'])
    active_color.setPlaceholderText('#RRGGBB или цвет темы');pressed_color.setPlaceholderText('#RRGGBB или цвет темы')
    def color_row(label,edit):
        row=QWidget();lay=QHBoxLayout(row);lay.setContentsMargins(0,0,0,0);lay.addWidget(edit,1);pick=QPushButton('Цвет…');lay.addWidget(pick)
        def choose():
            c=QColor(edit.text() or '#72cef4');picker=QColorDialog(c,d);picker.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog,True);picker.colorSelected.connect(lambda c:edit.setText(c.name()));picker.finished.connect(picker.deleteLater);picker.open()
        pick.clicked.connect(choose);form.addRow(label,row)
    color_row('Активные кнопки',active_color);color_row('Кнопки при нажатии',pressed_color)
    button_brightness=bg_slider('Яркость подсветки',button_cfg['brightness'],0,100);button_glow=bg_slider('Свечение кнопок',button_cfg['glow'],0,100)
    sample=QLabel();sample.setMinimumHeight(38);sample.setAlignment(Qt.AlignmentFlag.AlignCenter);form.addRow(sample)
    def sample_buttons(*_):
        a=QColor(active_color.text() or '#72cef4');b=QColor(pressed_color.text() or '#65e7ac');sample.setText('ACTIVE '+a.name()+'  ·  PRESSED '+b.name());sample.setStyleSheet('background:#22343e;color:white;border:2px solid '+a.name()+';border-radius:8px;')
    active_color.textChanged.connect(sample_buttons);pressed_color.textChanged.connect(sample_buttons);sample_buttons()
    button_edits={}
    def stash_buttons():
        button_edits[current_button_theme]=dict(active=active_color.text().strip(),pressed=pressed_color.text().strip(),brightness=button_brightness.value(),glow=button_glow.value())
    def switch_buttons(*_):
        nonlocal current_button_theme
        stash_buttons();current_button_theme=theme.currentData();c=button_edits.get(current_button_theme,button_colors(w.prefs,current_button_theme));active_color.setText(c['active']);pressed_color.setText(c['pressed']);button_brightness.setValue(c['brightness']);button_glow.setValue(c['glow'])
    theme.currentIndexChanged.connect(switch_buttons)
    reset_buttons=QPushButton('Подсветка по умолчанию');reset_buttons.clicked.connect(lambda:(active_color.clear(),pressed_color.clear(),button_brightness.setValue(80),button_glow.setValue(45)));form.addRow(reset_buttons)
    help_text(form,'Цвета TX, аварий и защиты не изменяются. Подсветка сохраняется отдельно для каждой темы.')
    def apply_appearance():
        stash_buttons()
        for k,c in button_edits.items():save_button_colors(w.prefs,k,c)
        save_panel_layout(w.prefs,radio_layout.currentData())
        save_appearance(w.prefs,theme.currentData(),background.currentData(),bg_brightness.value(),bg_tint.value(),bg_color_value)
        # QSettings writes asynchronously; avoid synchronous disk flush during TX.
        w.front.sync_preferences(False)
    apply_style=QPushButton(tr('Применить фон без остановки QSO'));form.addRow(apply_style)
    def apply_style_when_safe():
        if getattr(w,'_closing',False) or w._settings_dialog is not d:return
        if w.ft8.critical():
            apply_style.setEnabled(False);QTimer.singleShot(100,d,apply_style_when_safe);return
        apply_style.setEnabled(True);apply_appearance()
    apply_style.clicked.connect(apply_style_when_safe)
    cty_path=QLineEdit(str(w.prefs.value('pro_cty_path','')));cty_path.setReadOnly(True)
    form.addRow('DXCC · CTY.DAT',cty_path)
    cty_row=QWidget();cty_buttons=QHBoxLayout(cty_row);cty_buttons.setContentsMargins(0,0,0,0)
    cty_pick=QPushButton('Выбрать CTY.DAT');cty_clear=QPushButton('Убрать файл')
    def set_cty(path):
        cty_path.setText(path);w.prefs.setValue('pro_cty_path',path)
    def choose_cty():
        picker=QFileDialog(d,'Country Files · CTY.DAT',str(Path.home()),'Country files (*.dat);;All files (*)')
        picker.setOption(QFileDialog.Option.DontUseNativeDialog,True);picker.setFileMode(QFileDialog.FileMode.ExistingFile)
        picker.fileSelected.connect(set_cty);picker.finished.connect(picker.deleteLater);picker.open()
    cty_pick.clicked.connect(choose_cty);cty_clear.clicked.connect(lambda:set_cty(''))
    cty_buttons.addWidget(cty_pick);cty_buttons.addWidget(cty_clear);form.addRow(cty_row)
    help_text(form,'Для определения стран загрузите CTY.DAT с country-files.com. Без файла используются только точные данные ADIF и DXCC из спота. Журнал не изменяется.')
    form=page('Station / Propagation')
    help_text(form,'Новые модули по умолчанию выключены. Карта локальная, без интернет-тайлов. Выключение DX аналитики прекращает все дополнительные расчёты ADIF, карты и спотов, но не отключает сами сетевые источники DX. Источники отключаются отдельно в DX-кластер.')
    station_checks={}
    for k,label in [('enabled','Включить DX аналитику'),('map','Карта мира / Grayline'),('tracker','DXCC Tracker'),('rank','Intelligent DX')]:
        c=QCheckBox(label);c.setChecked(station_options(w.prefs)[k]);station_checks[k]=c;form.addRow(c)
    process_metrics=QCheckBox('Расширенные метрики процессов (ps / 30 с)');process_metrics.setChecked(str(w.prefs.value('process_metrics',1)).lower() in ('1','true'));form.addRow(process_metrics)
    def apply_station():
        for k,c in station_checks.items():w.prefs.setValue('pro_'+k,int(c.isChecked()))
        w.prefs.setValue('process_metrics',int(process_metrics.isChecked()));w.process_health.set_enabled(process_metrics.isChecked())
        w.front.sync_preferences(False)
    station_apply=QPushButton('Применить модули');station_apply.clicked.connect(lambda:apply_station() if not w.ft8.critical() else w.note.setText('Station: дождитесь свободного RX.'));form.addRow(station_apply)
    form=page('О программе');help_text(form,'WolfLink Professional r27.6.3.1 · RX3PX. Совместимость с трансивером WOLF (UA3REO). Авторство исходных компонентов и лицензии сохранены в проекте.')
    form=page(tr('Диапазоны'))
    help_text(form,tr('Выберите кнопки диапазонов на главной панели. Скрытие не ограничивает ручной ввод частоты и не изменяет текущий VFO.'))
    band_panel=QWidget();band_grid=QGridLayout(band_panel);band_checks=[]
    for i,((lo,hi,name),enabled) in enumerate(zip(BANDS,visible_bands(w.prefs))):
        box=QCheckBox(name.replace('m',' м') if language.current=='ru' else name);box.setChecked(enabled);box.setToolTip(f'{lo/1e6:g}–{hi/1e6:g} MHz');band_grid.addWidget(box,i//3,i%3);band_checks.append(box)
    form.addRow(band_panel)
    all_bands=QPushButton(tr('Показать все диапазоны'));all_bands.clicked.connect(lambda:[c.setChecked(True) for c in band_checks]);form.addRow(all_bands)
    d.ota = OTAPage(w, host, key, d)
    tabs.addTab(d.ota, 'Firmware update' if language.current=='en' else 'Обновление')

    form = page(tr('Диагностика'))
    diagnostic = QTextEdit()
    diagnostic.setReadOnly(True)
    form.addRow(diagnostic)
    log_buttons=QWidget(d);log_row=QHBoxLayout(log_buttons);log_row.setContentsMargins(0,0,0,0)
    get_log=QPushButton('Сохранить лог как…');copy_log=QPushButton('Копировать лог');open_logs=QPushButton('Папка логов')
    log_row.addWidget(get_log);log_row.addWidget(copy_log);log_row.addWidget(open_logs);form.addRow(log_buttons)
    export_status=QLabel('');export_status.setWordWrap(True);form.addRow(export_status)
    def export_text():
        if w.ft8.critical() or w.held or w.front.owner or w.digital.lease or w.digital.preparing or (w.state and any(w.state[5:7])) or w.restore_busy:
            export_status.setText('Дождитесь RX и повторите.');return None
        update_diagnostic();return w.health.snapshot()+'\n--- Текущая диагностика ---\n'+diagnostic.toPlainText()+'\n'
    def export_log():
        data=export_text()
        if data is None:return
        path,_=QFileDialog.getSaveFileName(d,'Сохранить лог',str(Path.home()/'Desktop'/('WolfLink-r27.6.3.1-'+time.strftime('%Y%m%d-%H%M%S')+'.log')),'Log (*.log);;Text (*.txt)')
        if not path:return
        if not Path(path).suffix:path+='.log'
        try:Path(path).write_text(data,encoding='utf-8');export_status.setText('Сохранено: '+path)
        except OSError as exc:export_status.setText('Ошибка записи: '+str(exc));QApplication.clipboard().setText(data)
    def copy_current():
        data=export_text()
        if data is not None:QApplication.clipboard().setText(data);export_status.setText('Журнал скопирован в буфер обмена')
    get_log.clicked.connect(export_log);copy_log.clicked.connect(copy_current)
    open_logs.clicked.connect(lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(w.health.log_path.parent))))
    help_text(form, 'WolfLink r27.6.3.1 · WolfP4_AT v0.9.')

    inventory = []
    device_worker=ThreadPoolExecutor(max_workers=1)
    device_result=None
    device_timer=QTimer(d)
    device_timer.setInterval(80)

    def inventory_for_settings():
        # The independent process has fresh indices. Save names, not indices.
        inventory=fresh_inventory()
        return inventory, inventory

    def refresh_devices(first=False):
        nonlocal device_result
        if device_result is not None:return
        if not w.iq_safe(bool(w.ready and w.state and w.state[5:7]==[0,0] and 0<=time.monotonic()-w.laststate<=.5)):
            # Offline enumeration is fine, but never start a helper during TX/FT.
            if w.ready or w.ft8.seq or w.held:
                usb_note.setText('USB I/Q: дождитесь свободного RX.');return
        f=device_worker.submit(inventory_for_settings)
        device_result=(f,first)
        refresh.setEnabled(False);audio_refresh.setEnabled(False)
        device_timer.start()

    audio_refresh.clicked.connect(lambda:refresh_devices())

    def populate_devices():
        nonlocal inventory,device_result,original_devices,original_iq
        future,first=device_result
        if not future.done():return
        device_timer.stop()
        device_result=None
        refresh.setEnabled(True);audio_refresh.setEnabled(True)
        try:
            inventory,iq_inventory=future.result()
            w.audio_inventory=inventory
            usb_note.setText(tr('Список обновлён. Изменения выбора применятся после сохранения.'));audio_route.setText(tr('Список обновлён. Изменения выбора применятся после сохранения.'))
        except Exception as exc:
            usb_note.setText(tr('Не удалось прочитать устройства: ') + str(exc));audio_route.setText(str(exc))
            return
        old_iq=str(w.prefs.value('iq_device', USBIQ.AUTO) or USBIQ.AUTO) if first else iq.currentData()
        chosen={k:c.currentData() for k,c in devices}
        for kind, c in devices:
            old = (w.prefs.value(kind + '_name', None) if first else chosen[kind])
            if old is None:
                idx = w.audio_device(kind, inventory)
                old = '@disabled' if idx == -2 else inventory[idx]['name'] if idx >= 0 else ''
            c.clear()
            c.addItem('Авто · микрофон выбранного выхода' if kind=='input' else tr('Системное устройство'), '')
            if kind == 'input':
                c.addItem('Системный вход Windows', '@system')
                c.addItem(tr('Отключён · только прослушивание'), '@disabled')
            seen=set()
            for dev in inventory:
                if dev['max_' + kind + '_channels'] and dev['name'] not in seen:
                    seen.add(dev['name'])
                    c.addItem(dev['name'], dev['name'])
            if c.findData(old) < 0:
                c.addItem(str(old) + tr(' · отсутствует'), old)
            c.setCurrentIndex(max(0, c.findData(old)))
        iq.clear()
        iq.addItem(tr('Авто · IQ WOLF Transceiver'), USBIQ.AUTO)
        seen=set()
        for dev in iq_inventory:
            if dev['max_input_channels'] >= 2 and dev['name'] not in seen:
                seen.add(dev['name'])
                iq.addItem(dev['name'], dev['name'])
        if iq.findData(old_iq) < 0:
            iq.addItem(str(old_iq) + tr(' · отсутствует'), old_iq)
        iq.setCurrentIndex(max(0, iq.findData(old_iq)))

        if first:
            original_devices={k:c.currentData() for k,c in devices}
            original_iq=iq.currentData()

    device_timer.timeout.connect(populate_devices)
    d.finished.connect(device_timer.stop)
    d.finished.connect(lambda _:device_worker.shutdown(wait=False,cancel_futures=True))
    # Populate fallbacks even if enumeration fails; Save cannot overwrite them with None.
    for kind, c in devices:
        old = w.prefs.value(kind + '_name', None)
        if old is None:old='@disabled' if kind=='input' and int(w.prefs.value(kind,-1))==-2 else ''
        old=str(old or '')
        c.addItem(tr('Отключён · только прослушивание') if old=='@disabled' else 'Системный вход Windows' if old=='@system' else old or ('Авто · микрофон выбранного выхода' if kind=='input' else tr('Системное устройство')), old)
    iq.addItem(str(w.prefs.value('iq_device', USBIQ.AUTO) or USBIQ.AUTO),
               str(w.prefs.value('iq_device', USBIQ.AUTO) or USBIQ.AUTO))
    original_devices={kind:c.currentData() for kind,c in devices}
    original_iq=iq.currentData()
    original_profile=profile.currentData()
    if device_result is not None and device_result[0].done():populate_devices()
    refresh.clicked.connect(lambda: refresh_devices())

    def update_diagnostic():
        manager=getattr(w.audio,'devices',None) if w.audio else None
        if manager:
            route_text=(tr('Переключение звукового устройства') if manager.busy else
                        f"OUT: {manager.output_name or '—'} · IN: {manager.input_name or '—'} · {manager.rate or '—'} Hz OUT / {manager.input_rate or '—'} Hz IN")
            if manager.detail:route_text+=' · '+manager.detail
            if audio_route.text()!=route_text:audio_route.setText(route_text)
        if not diagnostic.isVisible():return
        iqinfo = w.iq
        age = '—' if not iqinfo.packet else tr('{value:.2f} с').format(value=max(0, iqinfo.clock() - iqinfo.packet[0]))
        text = (tr('{value}\n{value1}\n{value2}\n\n{network_diagnostic}\nОбрывов TCP: {drops}\n').format(value=w.status.text(), value1=w.businfo.text(), value2=w.note.text(), network_diagnostic=w.network_diagnostic, drops=w.health.drops)
                + tr('Последняя причина остановки FTx: ') + (getattr(w.ft8,'last_stop_reason','') or '—') + '\n' + 'Последний сбой интервала с сохранением AUTO CQ: ' + (getattr(w.ft8,'last_fault','') or '—') + '\n' + '\n'.join(w.health.events) + '\n\n' +
                tr('USB: {value}\nЧастота: {rate} Гц; каналы: I / Q\nПринято отсчётов на канал: {frames}\nСобытия разрыва USB: {overflows}\nВозраст последнего блока: {age}\n{status}').format(value=iqinfo.device or tr('не открыт'), rate=iqinfo.rate, frames=iqinfo.frames, overflows=iqinfo.overflows, age=age, status=iqinfo.status))
        if w.audio:text+='\n\n'+w.audio.diagnostic()
        if hasattr(w,'tuning_stats'):text+='\n'+w.tuning_stats.diagnostic()
        feeds=getattr(w,'station_feeds',None)
        if feeds is not None:text+='\n\nИнтернет-станции: '+feeds.last_payload.get('info','')
        text=w.health.status()+'\n'+getattr(getattr(w,'process_health',None),'last','')+'\n\n'+text
        if diagnostic.toPlainText() != text:
            diagnostic.setPlainText(text)
    timer = QTimer(d)
    timer.timeout.connect(update_diagnostic)
    timer.start(1000)
    update_diagnostic()
    tabs.setCurrentIndex(min(tabs.count()-1,int(w.prefs.value('settings_tab',0))))
    def remember_dialog(_):
        w.prefs.setValue('settings_geometry',d.saveGeometry());w.prefs.setValue('settings_tab',tabs.currentIndex())
    d.finished.connect(remember_dialog)
    error = QLabel('')
    error.setWordWrap(True)
    layout.addWidget(error)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    layout.addWidget(buttons)

    w.midi.settings(page("MIDI"),d)
    from shortcuts import KeySettings
    keys=KeySettings(page(tr("Горячие клавиши")),w.prefs)

    def select_page(name):
        tabs.setCurrentIndex(next((i for i in range(tabs.count()) if tabs.tabText(i)==name),tabs.currentIndex()))
        if name == "LOG":
            d.extra.logcall.setFocus()
    d.select_page=select_page
    if initial_page:
        select_page(initial_page)
    d.navigation=setup_navigation(tabs,layout)
    inventory_started=False
    def inventory_on_page(*_):
        nonlocal inventory_started
        if inventory_started or not d.isVisible() or not (iq.isVisible() or any(c.isVisible() for _,c in devices)):return
        refresh_devices(True)
        inventory_started=device_result is not None
    tabs.currentChanged.connect(inventory_on_page)
    # Snapshot only fields that the general save path actually writes. Async
    # device enumeration is compared with its own updated initial values.
    extra=d.extra
    def other_values():
        return (host.text(),key.text(),lang.currentData(),profile.currentData(),reconnect.isChecked(),
                gain.value(),reduction.value(),presence.value(),cutoff.currentData(),rx_profile.currentData(),
                view.currentData(),source.currentData(),fft.currentData(),span.currentData(),fps.currentData(),
                floor.value(),ceiling.value(),brightness.value(),average.value(),dc.isChecked(),swap.isChecked(),
                pan.isChecked(),iq_enabled.isChecked(),swr_cal.text().strip(),af.isChecked(),afspan.value(),affloor.value(),afceiling.value(),
                tuple(c.isChecked() for c in band_checks),
                tuple(b.text() for b in keys.fields.values()),
                tuple(b.text() for b in extra.station_fields.values()),
                extra.dx_enabled.isChecked(),extra.dx_host.text(),extra.dx_port.value(),
                extra.dx_call.text(),extra.dx_ssb.isChecked(),extra.dx_age.value(),extra.qso_cards.isChecked(),
                tuple(c.isChecked() for _,c in extra.repeat_checks),extra.call.text(),extra.grid.text(),
                extra.streams.value(),extra.direct_extra.value(),extra.fixed.isChecked(),extra.txhz.value(),
                extra.retries.value(),extra.ftlevel.value(),extra.logpath.text(),extra.age.value(),extra.labels.isChecked(),extra.auto_dial.isChecked(),tuple(e.text() for e in extra.dial_edits.values()))
    original_other=other_values()
    def other_changed():
        return other_values()!=original_other or any(c.currentData()!=original_devices[k] for k,c in devices) or iq.currentData()!=original_iq
    close_queued=False
    def accept():
        if getattr(d.extra,"import_result",None) is not None:
            error.setText(tr("Дождитесь завершения операции с ADIF."));return
        nonlocal close_queued
        if getattr(w,'_closing',False):return
        if w.ft8.critical():
            if not close_queued:
                close_queued=True
                def retry_close():
                    nonlocal close_queued
                    close_queued=False
                    if w._settings_dialog is d:accept()
                QTimer.singleShot(100,d,retry_close)
            error.setText(tr('Ожидание безопасного интервала RX…'));return
        if d.extra.manual_result is not None:
            error.setText(tr('Дождитесь записи ADIF.'));return
        if d.ota.busy:
            error.setText(tr('Дождитесь завершения операции обновления.'))
            return
        if not other_changed():
            w.guard_window_audio("close")
            d.accept();return
        if not host.text().strip() or any(c in host.text() + key.text() for c in '\r\n\t'):
            error.setText(tr('Введите адрес P4 и ключ без переводов строк и табуляции.'))
            return
        if ceiling.value()-floor.value()<10:
            error.setText(tr('Верх шкалы должен быть выше низа минимум на 10 dB.'))
            return
        if swr_cal.text().strip() and not cat.swr_points(swr_cal.text().strip()):
            error.setText(tr('Калибровка КСВ: пять возрастающих чисел через запятую, либо пустое поле.'));return
        try:keys.values();d.extra.validate()
        except ValueError as e:error.setText(str(e));return
        if afceiling.value()-affloor.value()<10:error.setText(tr('Проверьте шкалу звукового спектра'));return
        w.guard_window_audio("close")
        d.accept()
    d.save_and_close=accept
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('Закрыть'))
    buttons.button(QDialogButtonBox.StandardButton.Save).setText(tr('Сохранить и закрыть'))
    label=QLabel(tr('Параметры Mac сохраняются при закрытии. Настройки P4 — отдельными кнопками своих вкладок.'));label.setWordWrap(True);layout.addWidget(label)
    buttons.accepted.connect(accept)
    buttons.rejected.connect(d.reject)
    ptt_status=QLabel(tr('Левый Control · удерживайте для передачи'))
    d.ptt_status=ptt_status
    layout.addWidget(ptt_status)
    for b in d.findChildren(QPushButton):b.setAutoDefault(False);b.setDefault(False)
    def apply_saved_settings():
        # Internet-only settings do not reapply CAT, audio, ADIF or digital configuration.
        d.extra.apply_network()
        apply_station()
        # A background-only change must never reconfigure CAT, audio, ADIF,
        # services, or the active FT sequencer.
        if not other_changed():
            apply_appearance();return
        net = (host.text().strip(), key.text())
        previous = (str(w.prefs.value('host', 'wolflink.local')), str(w.prefs.value('key_r4', '123')))
        w.prefs.setValue('reconnect',int(reconnect.isChecked()))
        keys.apply();d.extra.apply()
        apply_appearance()
        w.prefs.setValue("visible_band_mask",sum(1<<i for i,c in enumerate(band_checks) if c.isChecked()))
        for name,value in dict(pan_enabled=int(pan.isChecked()),iq_enabled=int(iq_enabled.isChecked()),swr_points=swr_cal.text().strip(),af_enabled=int(af.isChecked()),af_span=afspan.value(),af_floor=affloor.value(),af_ceiling=afceiling.value()).items():w.prefs.setValue(name,value)
        w.prefs.setValue('host', net[0])
        w.prefs.setValue('key_r4', net[1])
        w.prefs.setValue('cat_model', profile.currentData())
        for kind, c in devices:
            if kind in original_devices and c.currentData()==original_devices[kind]:continue
            name = c.currentData()
            idx = -2 if name == '@disabled' else next((i for i, dev in enumerate(inventory)
                  if dev['name'] == name and dev['max_' + kind + '_channels']), -1)
            w.prefs.setValue(kind, idx)
            w.prefs.setValue(kind + '_name', name)
        w.prefs.setValue('audio_profile', audio_profile(rx_profile.currentData()))
        w.prefs.setValue('voice_reduction',reduction.value());w.prefs.setValue('voice_presence',presence.value())
        w.prefs.setValue('voice_cutoff',cutoff.currentData())
        if w.audio and (w.audio.voice_settings!=(reduction.value(),presence.value()) or w.audio.voice_cutoff!=cutoff.currentData()):w.configure_voice()
        if int(w.prefs.value('gain',70))!=gain.value():w.level('gain', gain.value())
        for name, value in dict(device=iq.currentData(), view=view.currentData(), vfo=source.currentData(),
                                fft=fft.currentData(), span=span.currentData(), fps=fps.currentData(),
                                floor=floor.value(), ceiling=ceiling.value(), brightness=brightness.value(), average=average.value(),
                                dc=int(dc.isChecked()), swap=int(swap.isChecked())).items():
            w.prefs.setValue('iq_' + name, value)
        if iq.currentData()!=original_iq:
            w.restart_iq()
        if w.analysis_timer.interval()!=round(1000 / fps.currentData()):w.analysis_timer.setInterval(round(1000 / fps.currentData()))
        if net != previous:
            w.release(tr('FT8 остановлен: изменены параметры подключения'))
            w.want_connection=False;w.retry_at=0;w.wire.abort()
            w.note.setText(tr('Настройки сохранены. Подключитесь к плате.'))
        elif w.ready:
            if w.audio:w.audio.set_profile(rx_profile.currentData())
            if profile.currentData()!=original_profile:
                w.send('PROFILE ' + profile.currentData())
            w.front.sync(False)

        if lang.currentData()!=language.current:
            language.select(lang.currentData())
            w.prefs.setValue('language',language.current)
            for obj,attr in [(w.ft8,'notice'),(w,'ftstatus'),(w.dxcluster,'message'),(w.skimmers,'message'),(w.iq,'status')]:
                setattr(obj,attr,language.relabel(getattr(obj,attr)))
            w.front.load_panel()
            if not w.ready:w.status.setText(tr('Отключено'))
            w.note.clear()
        if not w.ft8.seq:w.prefs.sync()
        w.front.sync_preferences(False)
    def complete(result):
        close_started=time.monotonic()
        w.shift_ptt.cancel()
        if result != QDialog.DialogCode.Accepted:w.guard_window_audio("close")
        timer.stop()
        try:
            if result == QDialog.DialogCode.Accepted:
                apply_saved_settings()
            elif not w.ft8.seq:w.prefs.sync()
        finally:
            w.ui_quiet_until=time.monotonic()+.25
            w._settings_dialog = None
            d.deleteLater()
            w.health.persist(f"UI settings close/apply_ms={(time.monotonic()-close_started)*1000:.1f}")

    # Keep a strong reference until finished. open() uses the main Qt event
    # loop rather than nesting QDialog.exec() inside a WebChannel callback.
    w._settings_dialog = d
    d.finished.connect(complete)
    d.open()
    QTimer.singleShot(0,d,inventory_on_page)
    if initial_page == "LOG":
        d.extra.logcall.setFocus()
    return d

