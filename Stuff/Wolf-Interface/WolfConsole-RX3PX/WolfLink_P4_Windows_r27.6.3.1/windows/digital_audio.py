"""Receive worker and PNG conversion. The UDP thread only enqueues PCM."""

import collections
import os
from pathlib import Path
import queue
from pipe_ready import readable
import sys
import subprocess
import threading
import time
import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage
from image_modems import Radiofax, frequencies
from sstv_codec import SSTVReceiver, demodulate
from language import tr
from text_modems import TextReceiver, CWReceiver, PSK31RX
from sstv_modes import MODES

OLIVIA = Path(__file__).with_name("WolfOlivia.exe" if sys.platform=="win32" else "WolfOlivia")


def png(frame):
    data = np.ascontiguousarray(frame)
    fmt = QImage.Format.Format_RGB888 if data.ndim == 3 else QImage.Format.Format_Grayscale8
    img = QImage(data.data, data.shape[1], data.shape[0], data.strides[0], fmt)
    output = QByteArray()
    buf = QBuffer(output)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not img.save(buf, "PNG"):
        raise ValueError(tr("Ошибка записи PNG"))
    return bytes(output)


def load_rgb(path,width=320,height=256):
    img = QImage(path)
    if img.isNull():
        raise ValueError(tr("Не удалось прочитать изображение"))
    img = img.scaled(
        width,
        height,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    img = img.copy((img.width()-width)//2,(img.height()-height)//2,width,height).convertToFormat(
        QImage.Format.Format_RGB888
    )
    return (
        np.frombuffer(img.constBits(), np.uint8)
        .reshape(height,img.bytesPerLine())[:, :width*3]
        .reshape(height,width,3)
        .copy()
    )


class Listener:
    def __init__(self, context):
        self.context = context
        self.queue = queue.Queue(460)
        self.stop = threading.Event()
        self.status = tr("Ожидание звука от WOLF") if context[0]=="SSTV" else "RX"
        self.arrival=time.monotonic()
        self.text = ""
        self.preview = b""
        self.sstv_events = collections.deque()
        self.finished = collections.deque()
        self.finished_meta = collections.deque()
        self.last_seq = None
        self.detected = None
        self.partial = False
        self.preview_id = 0
        self.completed_preview = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def accept(self, seq, pcm):
        self.arrival=time.monotonic()
        try:
            self.queue.put_nowait((seq, pcm))
        except queue.Full:
            pass

    def run(self):
        name, param, manual, *_ = self.context
        child = None
        try:
            if name == "Olivia":
                child = subprocess.Popen(
                    [str(OLIVIA), "rx", *param.split("/")],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    bufsize=0, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                )
                if os.name!="nt":os.set_blocking(child.stdout.fileno(), False)

            def decoder():
                if name == "SSTV":
                    return SSTVReceiver(self.context[1])
                if name=="CW":return CWReceiver(int(param))
                if name=="PSK31":return PSK31RX(int(param))
                if name in ("RTTY","PSK63","PSK125"):
                    return TextReceiver(name,int(param))
                if name == "WEFAX":
                    return Radiofax(*map(int, param.split("/")), manual)

            rx = decoder()
            buf = bytearray()
            last_frame = 0
            last_row=None
            while not self.stop.is_set():
                try:
                    seq, data = self.queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                gap = (seq - self.last_seq - 1) & 0xFFFFFFFF if self.last_seq is not None else 0
                self.last_seq = seq
                if gap > 200:
                    buf.clear()
                    rx = decoder()
                    if name=="SSTV":self.detected=None
                elif gap:
                    buf.extend(bytes(160 * gap))
                buf.extend(data)
                if len(buf) < 4096:
                    continue
                pcm = np.frombuffer(bytes(buf), "<i2")
                buf.clear()
                if isinstance(rx,(TextReceiver,CWReceiver,PSK31RX)):
                    rx.feed(pcm)
                    self.text=rx.text
                    self.status=f"{name} · {getattr(rx,'tuned',rx.center):.0f} Hz · {rx.baud:.2f} "+("WPM" if name=="CW" else "Bd")
                elif child:
                    child.stdin.write(pcm.tobytes())
                    if readable(child.stdout):
                        result = os.read(child.stdout.fileno(), 4096)
                        if not result:
                            raise RuntimeError("WolfOlivia")
                        self.text = (
                            self.text + result.decode("ascii", "replace").replace("\r", "\n")
                        )[-3000:]
                else:
                    old_mode=rx.mode if name=="SSTV" else None
                    complete = rx.feed(demodulate(pcm) if name=="SSTV" else frequencies(pcm))
                    # A late-acquired frame has no confirmed VIS. It can still
                    # reach the end of its estimated raster; archive as partial.
                    partial_done=bool(name=="SSTV" and rx.partial and rx.mode is None and old_mode and rx.row>=old_mode.height)
                    done=complete or partial_done
                    partial_done=bool(name=="SSTV" and done and rx.partial)
                    if name=="SSTV" and rx.mode:
                        self.detected=rx.uncertain or rx.mode.label
                        self.partial=rx.partial
                    if name=="SSTV" and rx.mode and not rx.partial and rx.selection=="auto" and getattr(rx,"reported",-1)!=rx.sequence:
                        self.sstv_events.append(next(k for k,m in MODES.items() if m is rx.mode))
                        rx.reported=rx.sequence
                    if name=="WEFAX" and rx.phase!="wait" and rx.locked:self.detected="WEFAX · APT"
                    self.status = rx.status
                    row_id=(id(rx),getattr(rx,"sequence",0),rx.row)
                    if rx.row and (done or (row_id!=last_row and time.monotonic()-last_frame>.7)):
                        last_row=row_id
                        self.preview = png(rx.image)
                        last_frame = time.monotonic()
                        self.preview_id+=1
                        if done:
                            self.completed_preview=(self.preview_id,time.monotonic(),partial_done)
                            self.finished_meta.append(self.completed_preview)
                            self.finished.append((time.time(), self.preview))
                            if name=="SSTV":
                                tail=rx.buf
                                rx=SSTVReceiver("auto")
                                rx.buf=tail
                                self.sstv_events.append("rearm")
                                self.detected=None
                                self.status=tr("Кадр принят · сохранение через 10 секунд")
        except Exception as exc:
            self.status = str(exc)
        finally:
            if child:
                child.terminate()
                child.wait()
                child.stdin.close()
                child.stdout.close()
