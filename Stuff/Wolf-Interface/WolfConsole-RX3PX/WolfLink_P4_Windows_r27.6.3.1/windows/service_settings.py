from language import tr
from PySide6.QtCore import QObject,QTimer
from PySide6.QtWidgets import QWidget,QFormLayout,QLabel,QPushButton,QScrollArea,QFrame
import re

def note(form,text):
    label=QLabel(text);label.setWordWrap(True);form.addRow(label);return label

class ServiceSettings(QObject):
    def __init__(self,w,tabs,parent):
        super().__init__(parent);self.w=w
        def page(title):
            widget=QWidget();form=QFormLayout(widget);scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame);scroll.setWidget(widget);tabs.addTab(scroll,title);return form
        f=page(tr('Мост ESP‑01'))
        note(f,tr('WolfP4_AT v0.9. Включите Wi-Fi в меню трансивера WOLF, выберите сеть и введите пароль на его дисплее. После получения IP подключите Mac к той же сети.'))
        note(f,tr('UART1 платы P4: GPIO22 (RX) подключается к TX трансивера, GPIO23 (TX) к RX. Нужен общий GND. Скорость, поиск, подключение, DNS и время задаёт WOLF по AT.'))
        refresh=QPushButton(tr('Проверить обмен WOLF ↔ P4 по UART'));refresh.clicked.connect(lambda:w.send('DIAG') if w.ready else None);f.addRow(refresh)
        self.at_status=note(f,'');self.at_timer=QTimer(self);self.at_timer.timeout.connect(self.bridge_status);self.at_timer.start(500)
        parent.finished.connect(lambda _: self.at_timer.stop())
    def bridge_status(self):
        if not self.at_status.isVisible():return
        if not self.w.ready:
            self.at_status.setText(tr('До подключения Mac состояние моста можно прочитать через USB командой AT?.'))
            return
        line=next((s for s in self.w.network_diagnostic.splitlines() if s.startswith('AT ')),'')
        v=dict(re.findall(r'(\w+)=([^\s]+)',line))
        if not line:
            text=tr('Нажмите «Проверить обмен», чтобы прочитать состояние моста.')
        elif v.get('bridge')!='WolfP4_AT':
            text=tr('Плата сообщает о прежнем AT-мосте. Обновите прошивку P4 до WolfLink r12.')
        else:
            text=(tr('WolfP4_AT {value} · UART {value1} бод · IP {value2}\nПоиск сетей: запросов {value3}, успешно {value4}, ошибок {value5}. Ошибок UART: {value6}.').format(value=v.get('version', '—'), value1=v.get('baud', '—'), value2=v.get('ip', '—'), value3=v.get('scan_req', '—'), value4=v.get('scan_ok', '—'), value5=v.get('scan_fail', '—'), value6=v.get('uart_errors', '—')))
            if v.get('radio_fault')=='1':
                text+=tr('\nМост зарегистрировал сбой связи с C6.')
        self.at_status.setText(text)
