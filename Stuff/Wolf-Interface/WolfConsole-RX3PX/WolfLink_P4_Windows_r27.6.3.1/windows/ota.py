"""WolfLink P4 HTTP OTA client. Uses the existing console key, no extra password."""
from language import tr
import hashlib
import http.client
import json
from pathlib import Path
import re
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QFileDialog, QFormLayout, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QWidget)

PORT = 47122


def application_image(path):
    path = Path(path)
    if not 36 <= path.stat().st_size <= 32 * 1024 * 1024:
        raise ValueError(tr('Неверный размер файла приложения ESP32-P4.'))
    data = path.read_bytes()
    if (data[0] != 0xe9 or not 1 <= data[1] <= 16 or
            int.from_bytes(data[12:14], 'little') != 18 or data[32:36] != b'\x32\x54\xcd\xab'):
        raise ValueError(tr('Нужен файл приложения ESP32-P4 .ino.bin. STM32, S3, bootloader, partitions и merged/full USB не подходят.'))
    return data


class OTAWorker(QThread):
    progress = Signal(int)
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, host, key, path=None, parent=None, port=PORT):
        super().__init__(parent)
        self.host, self.key, self.path, self.port = host, key, path, port

    def run(self):
        conn = None
        try:
            if not self.host or not re.fullmatch(r'[A-Za-z0-9.\-]+', self.host):
                raise ValueError(tr('Укажите IP платы или имя wolflink.local без http:// и порта.'))
            # Verify locally before sending an update request or changing the board state.
            data = application_image(self.path) if self.path else None
            headers = {'X-Wolf-Key': self.key, 'Connection': 'close'}
            conn = http.client.HTTPConnection(self.host, self.port, timeout=8)
            conn.request('GET', '/ota/info', headers=headers)
            response = conn.getresponse()
            body = response.read(8192)
            if response.status != 200:
                raise ValueError(tr('Ключ консоли не принят.') if response.status == 401 else body.decode('utf-8', 'replace'))
            info = json.loads(body)
            if info.get('board') != 'WolfLink ESP32-P4' or info.get('chip_id') != 18:
                raise ValueError(tr('Устройство не подтвердило протокол обновления WolfLink P4.'))
            conn.close()
            if data is None:
                self.result.emit(info)
                return
            if info.get('busy'):
                raise ValueError(tr('Плата занята передачей. Отпустите PTT/TUNE и дождитесь RX.'))
            if not info.get('max_size') or len(data) > info['max_size']:
                raise ValueError(tr('Нет подходящего раздела OTA. Установите таблицу разделов с OTA через USB.'))
            if self.isInterruptionRequested():
                return
            boundary = 'WolfLinkFirmwareBoundary'
            first = (f'--{boundary}\r\nContent-Disposition: form-data; name="firmware"; '
                     'filename="firmware.bin"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
            last = f'\r\n--{boundary}--\r\n'.encode()
            headers.update({'Content-Type': 'multipart/form-data; boundary=' + boundary,
                            'Content-Length': str(len(first) + len(data) + len(last)),
                            'X-Wolf-Size': str(len(data)), 'X-Wolf-MD5': hashlib.md5(data).hexdigest()})
            conn = http.client.HTTPConnection(self.host, self.port, timeout=30)
            conn.putrequest('POST', '/ota/update')
            for name, value in headers.items():
                conn.putheader(name, value)
            conn.endheaders()
            conn.send(first)
            for at in range(0, len(data), 16384):
                if self.isInterruptionRequested():
                    raise ValueError(tr('Загрузка прервана.'))
                conn.send(data[at:at + 16384])
                self.progress.emit(min(99, (at + 16384) * 100 // len(data)))
            conn.send(last)
            response = conn.getresponse()
            message = response.read(8192).decode('utf-8', 'replace')
            if response.status != 200 or not message.startswith('OK.'):
                raise ValueError(tr('Обновление отклонено ({status}): {message}').format(status=response.status, message=message))
            self.progress.emit(100)
            self.result.emit({'updated': True, 'version_before': info.get('version')})
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if conn:
                conn.close()


class OTAPage(QWidget):
    def __init__(self, window, host, key, parent=None):
        super().__init__(parent)
        self.window, self.host, self.key = window, host, key
        self.worker = None
        self.busy = False
        form = QFormLayout(self)
        for text in (
            tr('Подключите Mac к той же локальной сети, что и плата P4. Сеть для WolfLink r12 выбирается на дисплее трансивера.'),
            tr('Если на плате уже работает OTA WolfLink, выберите build/P4/WolfLinkP4.ino.bin. Для первой установки с отдельной прошивки WolfP4_AT загрузите скетч WolfLinkP4 через USB. В скетче есть таблица для Flash 32 MB с двумя разделами приложения по 6 MB.'),
            tr('Адрес и ключ берутся из вкладки «Подключение». Дополнительный пароль обновления не нужен. При установленном соединении используется фактический IP подключённой платы.'),
        ):
            label = QLabel(text)
            label.setWordWrap(True)
            form.addRow(label)
        self.address = QLabel('')
        form.addRow(tr('Адрес обновления'), self.address)
        self.check = QPushButton(tr('Проверить плату и раздел OTA'))
        self.check.clicked.connect(lambda: self.start(False))
        form.addRow(self.check)
        self.file = QLineEdit()
        self.file.setReadOnly(True)
        form.addRow(tr('Файл приложения'), self.file)
        self.choose = QPushButton(tr('Выбрать WolfLinkP4.ino.bin…'))
        self.choose.clicked.connect(self.pick)
        form.addRow(self.choose)
        self.upload = QPushButton(tr('Загрузить прошивку по Wi-Fi'))
        self.upload.setEnabled(False)
        self.upload.clicked.connect(lambda: self.start(True))
        form.addRow(self.upload)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        form.addRow(self.progress)
        self.status = QLabel(tr('Ожидание выбора файла. Во время обновления оставьте P4 включённой.'))
        self.status.setWordWrap(True)
        form.addRow(self.status)

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('Приложение ESP32-P4'), '', tr('Прошивки (*.bin)'), options=QFileDialog.Option.DontUseNativeDialog)
        if not path:
            return
        try:
            data = application_image(path)
            self.file.setText(path)
            self.upload.setEnabled(True)
            self.status.setText(tr('{name} · {value:,} байт · ESP32-P4. Готово к загрузке.').format(name=Path(path).name, value=len(data)))
        except Exception as exc:
            self.file.clear()
            self.upload.setEnabled(False)
            self.status.setText(str(exc))

    def start(self, upload):
        if self.busy:
            return
        w = self.window
        address = (w.wire.peerAddress().toString().removeprefix('::ffff:')
                   if w.ready else self.host.text().strip())
        self.address.setText(f'{address}:{PORT}')
        self.busy = True
        for button in (self.check, self.choose, self.upload):
            button.setEnabled(False)
        self.progress.setValue(0)
        self.status.setText(tr('Проверка платы…') if not upload else tr('Проверка и передача прошивки…'))
        self.worker = OTAWorker(address, self.key.text(), self.file.text() if upload else None, self)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.result.connect(self.done)
        self.worker.failed.connect(self.error)
        self.worker.finished.connect(self.finished)
        self.worker.start()

    def done(self, info):
        if info.get('updated'):
            self.status.setText(tr('Прошивка принята и проверена платой. P4 перезапускается. После запуска проверьте версию кнопкой выше и подключитесь заново.'))
        else:
            self.status.setText(tr('{value} · {value1}\nРаздел OTA: {value2:,} байт · ').format(value=info.get('board'), value1=info.get('version'), value2=info.get('max_size', 0))
                                + (tr('занята PTT/TUNE') if info.get('busy') else tr('готова к обновлению')))

    def error(self, message):
        self.status.setText(message + tr('\nЕсли плата не отвечает на проверку OTA, установите новую прошивку через USB и проверьте IP/ключ. При обрыве после передачи файла проверьте версию платы перед повторной загрузкой.'))

    def finished(self):
        self.busy = False
        self.check.setEnabled(True)
        self.choose.setEnabled(True)
        self.upload.setEnabled(bool(self.file.text()))
