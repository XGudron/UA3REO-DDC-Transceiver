"""Receive-only analysis taps. Audio playback and PTT keep their own queues."""
from language import tr
import audioop
import base64
import collections
import datetime
from pathlib import Path
import subprocess
import sys
import threading
import time
import re
from ft8_codec import snr_powers,snr_from_powers

PACKETS_PER_SLOT = 3000
BYTES_PER_PACKET = 160

class FT8Slots:
    def __init__(self):
        self.selection = (None,object())
        self.anchor = None
        self.slot = None
        self.buffer = None
        self.count = 0
        self.worker = None
        self.results = collections.deque(maxlen=8)
        self.decoded = None

    def tune(self, context):
        # A fresh identity also invalidates an already running decode on retune.
        if context != self.selection[0]:
            self.selection = (context,object())

    def accept(self, seq, pcm, now, selection=None):
        if selection is not None and selection is not self.selection:return
        context,epoch = self.selection if selection is None else selection
        if context is None:return
        if self.anchor is None or self.anchor[0] is not epoch:
            stamp = round(now * 200)
        else:
            _,prev,stamp = self.anchor
            stamp += (seq-prev) & 0xffffffff
            if abs(stamp-now*200)>100:
                self.buffer=None
                stamp=round(now*200)
        protocol=context[-1] if context[-1] in ("FT4","FT2") else "FT8"
        packets={"FT2":750,"FT4":1500,"FT8":PACKETS_PER_SLOT}[protocol]
        early,minimum={"FT2":(585,550),"FT4":(1170,1100),"FT8":(2680,2550)}[protocol]
        current,offset=divmod(stamp,packets)
        if self.anchor is None or self.anchor[0] is not epoch or self.slot!=current:
            if (self.anchor and self.anchor[0] is epoch and self.slot==current-1
                    and self.decoded != (epoch,self.slot) and self.buffer is not None and self.count>=packets*.95
                    and not (self.worker and self.worker.is_alive())):
                self.decoded=(epoch,self.slot)
                self.worker=threading.Thread(target=self.decode,args=(epoch,self.slot,bytes(self.buffer)),daemon=True)
                self.worker.start()
            self.buffer=bytearray(packets*BYTES_PER_PACKET) if offset< (50 if protocol=="FT2" else 100) else None
            self.count=0
            self.slot=current
        self.anchor=epoch,seq,stamp
        if self.buffer is not None:
            start=offset*BYTES_PER_PACKET
            self.buffer[start:start+BYTES_PER_PACKET]=pcm
            self.count+=1
            if offset>=early and self.count>=minimum and self.decoded!=(epoch,current) and not (self.worker and self.worker.is_alive()):
                self.decoded=(epoch,current)
                self.worker=threading.Thread(target=self.decode,args=(epoch,current,bytes(self.buffer)),daemon=True)
                self.worker.start()

    def decode(self,epoch,slot,pcm):
        protocol={120000:"FT2",240000:"FT4",480000:"FT8"}[len(pcm)]
        period={"FT2":3.75,"FT4":7.5,"FT8":15}[protocol]
        native="FT4" if protocol=="FT2" else protocol
        factor=2 if protocol=="FT2" else 1
        try:
            raw,_=audioop.ratecv(pcm,2,1,16000,24000*factor,None)
            proc=subprocess.run([str(Path(__file__).with_name("WolfFTx.exe" if sys.platform=="win32" else "WolfFTx")),native],
                                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),input=raw.ljust(int(period*factor*48000),b"\0"),capture_output=True,timeout=2 if protocol=="FT2" else 10,check=True)
            lines=proc.stdout.decode("utf-8","replace").splitlines()
            stamp=datetime.datetime.fromtimestamp(slot*period,datetime.timezone.utc).strftime("%H:%M:%S.%f")[:12] if protocol=="FT2" else datetime.datetime.fromtimestamp(slot*period,datetime.timezone.utc).strftime("%H:%M:%S")
            rows=[];matrix=None;computed=False
            for i,line in enumerate(lines):
                match=re.fullmatch(native+r"\s+(\d+) Hz\s+(.+)",line.strip())
                if not match:continue
                hz=int(match[1])*factor;message=match[2].strip()
                if protocol=="FT2" and not 200<=hz<=3500:continue
                if not computed:matrix=snr_powers(pcm,protocol);computed=True
                rows.append(dict(id=f'{slot}-{i}',slot=slot,utc=stamp,hz=hz,message=message,snr=snr_from_powers(matrix,hz)))
            msg=tr('{stamp} UTC · сообщений {value}').format(stamp=stamp, value=len(rows))
        except (OSError,subprocess.SubprocessError) as exc:
            rows=[];msg=tr('Ошибка FT8: {exc}').format(exc=exc)
        self.results.append((epoch,msg,rows))

class USBIQ:
    """Independent receive-only USB tap; WOLF 16.61 exposes 2x24 PCM at 48 kHz.

    CoreAudio converts the USB samples to float32 without truncating to int16.
    Only the latest complete FFT window is retained, never a playback queue.
    """
    RATE = 48000
    AUTO = "@auto"
    RETRY_SECONDS = 3.0

    def __init__(self, backend=None, clock=time.monotonic):
        self.backend = backend
        self.clock = clock
        self.stream = None
        self.key = None
        self.packet = None
        self.status = ""
        self.rate = 0
        self.device = ""
        self.frames = 0
        self.overflows = 0
        self.size = 4096
        self.generation = 0
        self._epoch = None
        self._next_try = 0
        self._opened_at = 0
        self._sent = None

    @staticmethod
    def is_wolf_iq(name):
        import re
        return bool(re.search(r"wolf", name, re.I) and
                    re.search(r"(?:^|[^a-z])i\s*/?\s*q(?:$|[^a-z])", name, re.I))

    @classmethod
    def resolve(cls, devices, key):
        matches = [(i, d) for i, d in enumerate(devices)
                   if d["max_input_channels"] >= 2 and
                   (cls.is_wolf_iq(d["name"]) if key == cls.AUTO else d["name"] == key)]
        if not matches:
            raise ValueError(tr('Вход IQ WOLF Transceiver не найден. Подключите USB WOLF к Mac; проверьте 2 канала / 24 бита / 48 кГц в Audio MIDI Setup. Проверьте выбранное устройство; USB I/Q повторит попытку в безопасном RX.'))
        if len(matches) > 1:
            raise ValueError(tr('Найдено несколько одинаковых USB IQ входов. Задайте уникальные имена в Audio MIDI Setup и выберите нужный.'))
        return matches[0]

    def clear(self):
        # The callback discards its pre-retune history on the next invocation.
        self.generation += 1
        self.packet = None
        self._sent = None

    def _close(self):
        self._epoch = None
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass
        self.clear()
        self.rate = 0
        self.device = ""

    def stop(self):
        self._close()
        self.key = None
        self._next_try = 0
        self.status = ""

    def select(self, key, size=4096, *, retry=True):
        if size not in (1024, 2048, 4096, 8192):
            size = 4096
        if (key, size) != (self.key, self.size):
            self.stop()
            self.key, self.size = key, size
        if not key:
            return
        now = self.clock()
        if self.stream is not None:
            last = self.packet[0] if self.packet else self._opened_at
            try:
                healthy = self.stream.active and now - last < 2.0
            except Exception:
                healthy = False
            if healthy:
                return
            self._close()
            self.status = tr("USB IQ прерван; повторное подключение…") if retry else tr("USB I/Q прерван. Переключите галочку USB I/Q после подключения кабеля.")
            self._next_try = now + self.RETRY_SECONDS if retry else float("inf")
        if now < self._next_try:
            return
        self._next_try = now + self.RETRY_SECONDS
        try:
            if self.backend is None:
                import sounddevice
                self.backend = sounddevice
            sd = self.backend
            inventory=list(sd.query_devices())
            if sys.platform=='win32':
                preferred=next((i for i,a in enumerate(sd.query_hostapis()) if 'wasapi' in a['name'].casefold()),None)
                candidates=[(i,d) for i,d in enumerate(inventory) if d['hostapi']==preferred and d['max_input_channels']>=2 and (self.is_wolf_iq(d['name']) if key==self.AUTO else d['name']==key)]
                if len(candidates)==1:idx,dev=candidates[0]
                elif len(candidates)>1:raise ValueError(tr('Несколько входов USB IQ WASAPI; выберите уникальное устройство.'))
                else:idx,dev=self.resolve(inventory,key)
            else:idx,dev=self.resolve(inventory,key)
            options = dict(device=idx, samplerate=self.RATE, channels=2, dtype="float32")
            # Do not globally reinitialize PortAudio: RX/TX audio uses it too.
            # The WOLF IQ interface has just one native sample rate (48 kHz).
            if sd.query_hostapis(dev["hostapi"])["name"] == "Core Audio":
                options["extra_settings"] = sd.CoreAudioSettings(
                    channel_map=[0, 1], fail_if_conversion_required=True)
            sd.check_input_settings(**options)
            epoch = self._epoch = object()
            buf = b""
            generation = self.generation
            serial = 0
            self.frames = self.overflows = 0

            def capture(data, frames, timing, flags):
                nonlocal buf, generation, serial
                if self._epoch is not epoch:
                    return
                if generation != self.generation or flags:
                    buf = b""
                    generation = self.generation
                if flags:
                    self.overflows += 1
                buf = (buf + bytes(data))[-self.size * 8:]
                self.frames += frames
                serial += 1
                self.packet = (self.clock(), serial, buf, generation)

            self._opened_at = now
            self.stream = sd.RawInputStream(**options, blocksize=0, callback=capture)
            self.stream.start()
            self.rate = int(round(self.stream.samplerate))
            if self.rate != self.RATE:
                raise ValueError(tr("Для WOLF 16.61 требуется ровно 48000 Гц"))
            self.device = dev["name"]
            self.status = tr("Поток USB IQ открыт")
        except Exception as exc:
            self._close()
            self.status = "USB IQ: " + str(exc)
            if not retry:self._next_try=float("inf")

    def snapshot(self):
        packet = self.packet
        age = self.clock() - packet[0] if packet else None
        fresh = packet is not None and age <= 1 and packet[3] == self.generation
        complete = fresh and len(packet[2]) == self.size * 8
        ident = (self.generation, packet[1]) if complete else None
        data = ""
        if complete and ident != self._sent:
            data = base64.b64encode(packet[2]).decode("ascii")
            self._sent = ident
        if complete:
            info = self.device + tr(" · 48 кГц · USB 24 бит → float32")
        elif self.stream is not None:
            info = tr("Ожидание отсчётов USB IQ. Проверьте доступ к микрофону в macOS и USB-кабель.")
        else:
            info = self.status
        return dict(data=data, fresh=bool(complete), rate=self.rate, format="float32le",
                    generation=self.generation, info=info, frames=self.frames,
                    overflows=self.overflows)

class AudioSpectrum:
    """Latest 2048 PCM samples, independent of playback gain and decode queues."""
    def __init__(self):self.reset()
    def reset(self):
        self.packet=None;self.buffer=b'';self.last=None;self.serial=0;self.sent=0
    def accept(self,pcm,seq):
        if self.packet and (time.monotonic()-self.packet[0]>.10 or ((seq-self.last)&0xffffffff)!=1):self.buffer=b''
        self.last=seq;self.buffer=(self.buffer+pcm)[-4096:];self.serial+=1
        self.packet=(time.monotonic(),self.serial,self.buffer)
    def snapshot(self):
        p=self.packet;fresh=bool(p and time.monotonic()-p[0]<1 and len(p[2])==4096);data=''
        if fresh and p[1]!=self.sent:self.sent=p[1];data=base64.b64encode(p[2]).decode('ascii')
        return dict(data=data,fresh=fresh,rate=16000)
