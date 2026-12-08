"""Pure preferences and the compact desktop settings navigation."""
from language import tr
from logbook import BANDS
THEMES=(('classic','Исходный WOLF (r20)'),('aurora','Северное сияние'),('cyan','Неон · голубой'),('light','Светлый · Windows'),('titanium','Titanium Pro'),('aurora_pro','Aurora Pro'),('gold','Midnight Gold'),('military','Military Green'),('ice_white','Ice White'),('violet','Cyber Violet'),('carbon','Carbon Pro'),('champagne','Champagne Gold'),('arctic','Arctic Glass'),('ocean','Deep Ocean'),('copper','Copper Studio'),('mono','Monochrome'))
BACKGROUNDS=(('theme','Фон темы'),('solid','Однотонный'),('grid','Техническая сетка'),('aurora','Северное сияние'))

# Main radio instrument layout is independent of themes and workspaces.
PANEL_LAYOUTS=(('classic','Classic — исходная панель'),('compact','Professional Compact'),('digital','Professional Digital'),('hybrid','Professional Hybrid'))
DEFAULT_PANEL_LAYOUT='hybrid'

def panel_layout(prefs):
    value=str(prefs.value('ui_panel_layout',DEFAULT_PANEL_LAYOUT))
    return value if value in dict(PANEL_LAYOUTS) else DEFAULT_PANEL_LAYOUT

def save_panel_layout(prefs,value):
    if value not in dict(PANEL_LAYOUTS):return False
    prefs.setValue('ui_panel_layout',value)
    return True

# Sizes in CSS pixels. Classic always uses its original defaults.
PLOT_SIZES={'ui_pan_height':(154,140,500),'ui_ft_height':(154,90,500),'ui_af_height':(120,95,400)}
def plot_sizes(prefs):
    out={}
    for key,(default,lo,hi) in PLOT_SIZES.items():
        try:out[key]=max(lo,min(hi,int(prefs.value(key,default))))
        except (ValueError,TypeError):out[key]=default
    return out

def save_plot_size(prefs,key,value):
    if key not in PLOT_SIZES:return False
    _,lo,hi=PLOT_SIZES[key]
    if not isinstance(value,int) or not lo<=value<=hi:return False
    prefs.setValue(key,value)
    return True

def selected(prefs,key,choices):
    value=str(prefs.value(key,choices[0][0]))
    return value if value in dict(choices) else choices[0][0]

def background_adjustments(prefs):
    import re
    def number(key,default,lo,hi):
        try:return max(lo,min(hi,int(prefs.value(key,default))))
        except (ValueError,TypeError):return default
    color=str(prefs.value('ui_tint_color','#32a8c0'))
    if not re.fullmatch(r'#[0-9a-fA-F]{6}',color):color='#32a8c0'
    return dict(brightness=number('ui_bg_brightness',100,70,130),tint=number('ui_tint_amount',0,0,35),tint_color=color.lower())

def save_appearance(prefs,theme,background,brightness,tint,color):
    """Cosmetic-only preferences. No radio/audio/decoder side effects."""
    import re
    if theme not in dict(THEMES) or background not in dict(BACKGROUNDS):raise ValueError('Invalid appearance')
    if not re.fullmatch(r'#[0-9a-fA-F]{6}',color):raise ValueError('Invalid tint')
    for key,value in dict(ui_theme=theme,ui_background=background,ui_bg_brightness=max(70,min(130,int(brightness))),ui_tint_amount=max(0,min(35,int(tint))),ui_tint_color=color.lower()).items():
        if str(prefs.value(key,''))!=str(value):prefs.setValue(key,value)

def visible_bands(prefs):
    default=(1<<len(BANDS))-1
    try: mask=int(prefs.value('visible_band_mask',default)) & default
    except (ValueError,TypeError): mask=default
    return [bool(mask & (1<<i)) for i in range(len(BANDS))]

# Scoped to settings/LOG, not the original main panel.
NEON_QSS='''
QDialog#settingsR21 { background:#091521; }
QWidget { background:transparent; color:#dceff5; }
QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox,QTextEdit,QTableWidget {background:#0b1c2b;color:#e0f8ff;border:1px solid #35596c;border-radius:6px;padding:5px;selection-background-color:#285a69;}
QPushButton {background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #23424d,stop:1 #112733);border:1px solid #43818d;border-radius:7px;padding:6px 10px;color:#d9f9ff;}
QPushButton:hover {border:1px solid #71f6dc;background:#254b54;}
QPushButton:disabled {color:#738b98;border-color:#263944;}
QListWidget#settingsNav {background:#0b202c;border:1px solid #315969;border-radius:9px;padding:4px;outline:0;}
QListWidget#settingsNav::item {padding:7px 4px;border-radius:6px;min-height:21px;}
QListWidget#settingsNav::item:selected {color:#bcfff2;background:#214c58;border:1px solid #69e5ce;}
QListWidget#settingsNav::item:hover {background:#183746;}
QComboBox QAbstractItemView {background:#0b1c2b;color:#dceff5;selection-background-color:#285a69;}
QScrollArea {border:0;} QCheckBox {spacing:8px;}
QSlider::groove:vertical {width:5px;background:#345261;border-radius:2px;}
QSlider::sub-page:vertical {background:#2b4858;}
QSlider::add-page:vertical {background:#4dc7b0;}
QSlider::handle:vertical {height:13px;margin:0 -6px;border-radius:5px;background:#92fff1;border:1px solid #54c9bb;}
QWidget#logCard {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #102b38,stop:.5 #163b43,stop:1 #2a2446);border:1px solid #4d9d9f;border-radius:9px;}
QLabel#logHeadline {font-size:17px;font-weight:bold;color:#a6ffe4;}
QHeaderView::section {background:#1b3d49;color:#b1ffe9;border:0;border-bottom:1px solid #4b999b;padding:5px;}
QTableWidget {alternate-background-color:#132b3a;gridline-color:#294b59;}
'''


_NAV_ICONS={}

def setup_navigation(tabs,layout):
    from PySide6.QtCore import Qt,QSize
    from PySide6.QtGui import QIcon,QPixmap,QPainter,QColor,QFont
    from PySide6.QtWidgets import QListWidget,QListWidgetItem,QHBoxLayout,QAbstractItemView
    nav=QListWidget();nav.setObjectName('settingsNav');nav.setFixedWidth(180);nav.setIconSize(QSize(26,26));nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    nav.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    icons={'Панорама':'≋','Мост ESP‑01':'↔','Подключение':'↔','Звук Mac':'♫','USB I/Q':'≋','FT8':'8','Передача ESP32':'↑','LOG':'▤','LOG Online Sync':'☁','Web Skimmers':'◎','DX-кластер':'⌁','Диагностика':'!','Обновление':'↻','MIDI':'▦','Горячие клавиши':'⌨','Внешний вид':'◈','Диапазоны':'≡'}
    # Use the existing tab pages so all services and save callbacks remain intact.
    priority=('Подключение','FT8','LOG','LOG Online Sync','Звук Mac','Передача ESP32','USB I/Q','Панорама','Внешний вид','Диапазоны','Горячие клавиши','MIDI','Мост ESP‑01','Web Skimmers','DX-кластер','Обновление','Диагностика')
    ordered=[tr(k) for k in priority]
    def order(i):
        title=tabs.tabText(i)
        return ordered.index(title) if title in ordered else len(ordered)+i
    indices=sorted(range(tabs.count()),key=order)
    for i in indices:
        title=tabs.tabText(i);glyph=next((v for k,v in icons.items() if title in (k,tr(k))), '◇')
        if glyph not in _NAV_ICONS:
            pix=QPixmap(32,32);pix.fill(Qt.GlobalColor.transparent);p=QPainter(pix);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setPen(QColor('#68e8d6'));p.setBrush(QColor('#153d49'));p.drawRoundedRect(2,2,28,28,7,7);p.setFont(QFont('Helvetica Neue',15));p.drawText(pix.rect(),Qt.AlignmentFlag.AlignCenter,glyph);p.end();_NAV_ICONS[glyph]=QIcon(pix)
        nav.addItem(QListWidgetItem(_NAV_ICONS[glyph],title))
    tabs.tabBar().hide();row=QHBoxLayout();row.addWidget(nav);row.addWidget(tabs,1);layout.insertLayout(0,row)
    nav.currentRowChanged.connect(lambda row:tabs.setCurrentIndex(indices[row]) if 0<=row<len(indices) else None)
    tabs.currentChanged.connect(lambda i:nav.setCurrentRow(indices.index(i)) if i in indices else None)
    nav.setCurrentRow(indices.index(tabs.currentIndex()))
    return nav


def settings_stylesheet(theme):
    # LOG retains its dedicated Aurora card; only the navigation/control chrome changes.
    if theme in ('light','ice_white','arctic'):
        return NEON_QSS+"""
QDialog#settingsR21 {background:#f3f5f8;}
QWidget {color:#182a3a;}
QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox,QTextEdit,QTableWidget,QComboBox QAbstractItemView {background:#ffffff;color:#182a3a;border-color:#aab8c5;selection-background-color:#cfe5fb;selection-color:#10293f;}
QPushButton {background:#f8fafc;color:#182a3a;border-color:#a6b8c8;}
QPushButton:hover {background:#dceeff;border-color:#377cc0;}
QPushButton:disabled {color:#8190a0;border-color:#c9d1da;}
QListWidget#settingsNav {background:#e8eef5;border-color:#a9bac9;}
QListWidget#settingsNav::item:selected {color:#123f6e;background:#cfe5fb;border-color:#4089c8;}
QListWidget#settingsNav::item:hover {background:#e0eaf4;}
QSlider::groove:vertical {background:#c5d0da;} QSlider::handle:vertical {background:#377cc0;border-color:#175eaa;}
QWidget#logCard {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #f1fbff,stop:.5 #d8f3ec,stop:1 #e7e5f7);border-color:#78aab4;}
QLabel#logHeadline {color:#164d60;} QHeaderView::section {background:#e4edf5;color:#1a3e59;border-color:#a9bac9;}
QTableWidget {alternate-background-color:#eef4f9;gridline-color:#d1dce5;}
"""
    colors={'cyan':('#72dfff','#234c65','#357ca1'),'titanium':('#83d6f1','#344755','#516675'),'aurora_pro':('#8af0c3','#23504a','#45817b'),'gold':('#f5cc80','#483a27','#9b7a46'),'military':('#c5e69b','#374b30','#687d50'),'violet':('#d0b1ff','#443759','#7a62a0')}
    colors.update(carbon=('#80dccb','#263c3c','#4f9d94'),champagne=('#e4c28a','#382f24','#ac8752'),ocean=('#63dbe5','#123747','#3ca5bf'),copper=('#df9b78','#382c27','#ab6e4f'),mono=('#c9c9c9','#282828','#888888'))
    if theme not in colors:return NEON_QSS
    glow,fill,border=colors[theme]
    return NEON_QSS+f"QListWidget#settingsNav::item:selected {{color:{glow};background:{fill};border:1px solid {glow};}} QPushButton:hover {{border-color:{glow};background:{fill};}} QSlider::handle:vertical {{background:{glow};border-color:{border};}}"

def button_colors(prefs,theme=None):
    import re
    theme=theme or selected(prefs,'ui_theme',THEMES)
    prefix='ui_buttons/'+theme+'/'
    def color(key):
        value=str(prefs.value(prefix+key,''));return value.lower() if re.fullmatch(r'#[0-9a-fA-F]{6}',value) else ''
    def level(key,default):
        try:return max(0,min(100,int(prefs.value(prefix+key,default))))
        except (ValueError,TypeError):return default
    return dict(active=color('active'),pressed=color('pressed'),brightness=level('brightness',80),glow=level('glow',45))

def save_button_colors(prefs,theme,values):
    import re
    if theme not in dict(THEMES):raise ValueError('Invalid theme')
    for key in ('active','pressed'):
        v=str(values.get(key,''));prefs.setValue('ui_buttons/'+theme+'/'+key,v.lower() if re.fullmatch(r'#[0-9a-fA-F]{6}',v) else '')
    for key,default in (('brightness',80),('glow',45)):
        prefs.setValue('ui_buttons/'+theme+'/'+key,max(0,min(100,int(values.get(key,default)))))
