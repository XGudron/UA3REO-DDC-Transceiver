from language import tr
import audioop
import collections
import socket
import struct
import threading
import time
import math
import queue
import numpy as np
from voice import VoiceProcessor

RATE = 16000
FRAMES = 80
HEADER = struct.Struct("!II")
SAMPLES = struct.Struct("<80h")
SIZE = HEADER.size + SAMPLES.size
# Network reserve, not end-to-end delay. CoreAudio request is independent.
AUDIO_PROFILES = {"ultra": ("Ultra Low Latency", 4), "balanced": ("Balanced", 8),
                  "stable": ("Stable", 16), "adaptive": ("Adaptive", 4)}
DEFAULT_AUDIO_PROFILE = "adaptive"

def audio_profile(value):
    return value if isinstance(value,str) and value in AUDIO_PROFILES else DEFAULT_AUDIO_PROFILE


def scale(data, gain):
    if gain == 1:
        return bytes(data)
    return audioop.mul(data, 2, gain)

class Sound:
    def __init__(self, host, audio_port=47121, profile=DEFAULT_AUDIO_PROFILE):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.connect((host, audio_port))
        self.sock.settimeout(.08)
        self.port = self.sock.getsockname()[1]
        self.token = self.seq = self.lost = self.underruns = 0
        self.last = None
        self.host_underruns = self.trimmed = 0
        self.last_sample = 0
        self.fade_in = False
        self.queue = collections.deque(maxlen=64)
        self.tail = b""
        self.closed = threading.Event()
        self._close_lock = threading.Lock()
        self._close_complete=False
        self.shutdown_phase="running"
        self.local_audio_deferred=False
        self.stream = self.microphone = None
        self.mic_error = ""
        self.digital = False
        self.tx_lock = threading.Lock()
        self._held = False
        self.tx_epoch = self.capture_epoch = 0
        self.volume = self.gain = .7
        self.voice = VoiceProcessor()
        self.voice_cutoff = 0
        self.tx_spectrum = None
        self.voice_settings = (0, 0)  # The application supplies the saved profile.
        self.voice_active = False
        self.mic_meter = (0., 0.)  # Timestamp and peak of PCM actually sent.
        self.profile = audio_profile(profile)
        self.depth = AUDIO_PROFILES[self.profile][1]
        self.ui_guard_until=0.0
        self.dynamic_depth = self.depth
        self.last_arrival = None
        self.burst_packets = 0
        self.last_peak = 0.
        self.low_water = None
        self.water_start = None
        self.shrink_samples = 0
        self.primed = False
        self.profile_revision = self.playback_revision = 0
        self.retune_revision = self.retune_seen = 0
        self.retune_flushes = self.retune_packets = 0
        self.trim_revision = self.trim_seen = 0
        self.callback_packets = 1
        self.tx_buffer = bytearray()
        self.monitor_kernel = self.previous_kernel = None
        self.filter_tail = np.zeros(128)
        self.analysis = None
        self.spectrum = None
        self.muted=False;self.digital_rx=None;self.playback_at=time.monotonic()
        self.last_adapt_underruns = 0
        self.tap_drops = self.tap_errors = 0
        self.rx_packets=self.tap_packets=self.ft_packets=self.digital_packets=self.callback_count=0
        self.rx_at=self.tap_at=0.0
        self.devices=None
        self.tap_queue = queue.Queue(maxsize=64)
        self.tap_worker = threading.Thread(target=self.receive_taps, name="WolfLink-RX-analysis", daemon=True)
        self.tap_worker.start()
        self.reader = threading.Thread(target=self.receive, name="WolfLink-RX-UDP", daemon=True)
        self.reader.start()

    def receive(self):
        while not self.closed.is_set():
            try:
                data = self.sock.recv(2048)
            except socket.timeout:
                continue
            except OSError:
                self.closed.wait(.08)
                continue
            if len(data) != SIZE or not self.token:
                continue
            token, seq = HEADER.unpack_from(data)
            if token != self.token:
                continue
            if self.last is not None:
                gap = (seq-self.last) & 0xffffffff
                if not 0 < gap < 0x80000000:
                    continue
                self.lost += gap-1
            self.last = seq
            arrival=time.monotonic();self.rx_packets+=1;self.rx_at=arrival
            pcm=data[HEADER.size:]
            if self.stream and not self.held and not self.muted:
                self.enqueue(pcm, arrival)
            else:
                self.last_arrival = None
            # Playback has priority. Slow analysis must never hold the UDP reader.
            if not self.held:
                spectrum, listener, tap = self.spectrum, self.digital_rx, self.analysis
                selection = tap.selection if tap else None
                if spectrum or listener or (selection and selection[0] is not None):
                    try:
                        self.tap_queue.put_nowait((token,self.tx_epoch,seq,pcm,time.time(),arrival,spectrum,listener,tap,selection))
                    except queue.Full:
                        self.tap_drops += 1

    def receive_taps(self):
        while not self.closed.is_set():
            try:
                token,epoch,seq,pcm,wall,arrival,spectrum,listener,tap,selection = self.tap_queue.get(timeout=.08)
            except queue.Empty:
                continue
            if (self.closed.is_set() or self.held or token!=self.token or epoch!=self.tx_epoch
                    or time.monotonic()-arrival>.32):
                self.tap_drops+=1
                continue
            # Never feed an old mode or VFO context into a new decoder.
            try:
                if spectrum is not None and spectrum is self.spectrum:spectrum.accept(pcm,seq)
                if listener is not None and listener is self.digital_rx and not self.held and epoch==self.tx_epoch:
                    listener.accept(seq,pcm);self.digital_packets+=1
                if (tap is not None and tap is self.analysis and selection and selection[0] is not None
                        and tap.selection is selection and not self.held and epoch==self.tx_epoch):
                    tap.accept(seq,pcm,wall,selection=selection);self.ft_packets+=1
                self.tap_packets+=1;self.tap_at=time.monotonic()
            except Exception:
                self.tap_errors+=1

    def set_profile(self, value):
        value=audio_profile(value)
        if self.profile==value:return
        self.profile=value
        self.depth=AUDIO_PROFILES[value][1]
        self.dynamic_depth=self.depth
        self.last_peak=time.monotonic()
        self.last_adapt_underruns=self.underruns
        self.ui_guard_until=0.0
        self.profile_revision+=1
        # No stream restart, no packet purge; the callback re-primes or drains surplus.

    @property
    def reserve(self):
        if self.profile!="adaptive":return self.depth
        return max(self.depth,self.dynamic_depth,12 if time.monotonic()<self.ui_guard_until else 1)

    def guard_ui_transition(self):
        # Fixed profiles stay fixed. Adaptive retains the proven re-prime guard.
        if self.profile=="adaptive":self.ui_guard_until=time.monotonic()+2.0

    def request_retune(self):
        # Callback owns tail/filter state. Never flush FT decoder or TX PCM.
        self.retune_revision+=1

    def trim_backlog(self, limit):
        removed=0
        while len(self.queue)>limit:
            try:self.queue.popleft();removed+=1
            except IndexError:break
        if removed:
            self.trimmed+=removed
            self.trim_revision+=1
        return removed

    def diagnostic(self):
        try:latency=self.devices.latency if self.devices else getattr(self.stream,"latency",None) if self.stream else None
        except Exception:latency=None
        if isinstance(latency,(tuple,list)):latency=latency[-1]
        device_ms=round(latency*1000,1) if isinstance(latency,(int,float)) else None
        line=(f"AUDIO profile={self.profile} reserve_ms={5*self.reserve} "
              f"queued_ms={5*len(self.queue)+len(self.tail)/32:.1f} device_ms={device_ms if device_ms is not None else 'NA'} "
              f"udp_lost={self.lost} underruns={self.underruns} coreaudio={self.host_underruns} "
              f"trimmed={self.trimmed} analysis_drops={self.tap_drops} analysis_errors={self.tap_errors} "
              f"limit_ms={5*min(64,self.reserve+self.callback_packets-1+8)} retune_flushes={self.retune_flushes} retune_packets={self.retune_packets} "
              f"rx_packets={self.rx_packets} rx_age_ms={round((time.monotonic()-self.rx_at)*1000) if self.rx_at else -1} "
              f"tap_packets={self.tap_packets} ft_packets={self.ft_packets} digital_packets={self.digital_packets} callbacks={self.callback_count}")
        if self.devices:
            d=self.devices
            line+=f" device_busy={int(d.busy)} device_active={int(d.active)} out={d.output_name!r} in={d.input_name!r} rate={d.rate}"
        return line

    def enable_devices(self):
        from audio_devices import AudioDevices
        if self.devices is None:self.devices=AudioDevices(self)

    @property
    def device_busy(self):return self.local_audio_deferred or bool(self.devices and self.devices.busy)

    def enqueue(self, pcm, now):
        if self.profile=="adaptive":
            needed=self.depth
            if self.last_arrival is None:self.burst_packets=1
            else:
                gap=now-self.last_arrival
                self.burst_packets=min(48,self.burst_packets+1) if 0<=gap<.0015 else 1
                if .008 < gap < .250:needed=min(48,max(self.depth,math.ceil(gap/.005)+1))
            # Detect packet batches before the *next* long gap, including startup.
            # Otherwise a short reserve could discard the first 100ms burst.
            needed=max(needed,self.burst_packets)
            if self.underruns!=self.last_adapt_underruns:
                needed=max(needed,min(48,self.dynamic_depth+2))
                self.last_adapt_underruns=self.underruns
            if needed>self.dynamic_depth:
                self.dynamic_depth=needed
                self.last_peak=now
            elif needed==self.dynamic_depth and needed>self.depth:
                self.last_peak=now
            elif now-self.last_peak>2:
                self.dynamic_depth=max(self.depth,self.dynamic_depth-1)
                self.last_peak=now
        self.last_arrival=now
        if len(self.queue)==self.queue.maxlen:
            self.trimmed+=1;self.trim_revision+=1
        self.queue.append(pcm)
        # Do not let a stalled callback accumulate hundreds of milliseconds.
        # Extra 40 ms absorbs short bursts, in addition to the chosen reserve.
        self.trim_backlog(min(self.queue.maxlen,self.reserve+self.callback_packets-1+8))

    def set_monitor_width(self, value):
        # Centre on 1500 Hz. Full clockwise bypasses the monitor filter.
        if value>=127:
            self.monitor_kernel=None
            return
        half_width=75+value*10.8
        n=np.arange(-64,65)
        def lowpass(hz):
            return 2*hz/RATE*np.sinc(2*hz*n/RATE)
        self.monitor_kernel=np.hamming(129)*(lowpass(1500+half_width)-lowpass(1500-half_width))

    def monitor_pcm(self, packet):
        kernel=self.monitor_kernel
        if kernel is not self.previous_kernel:
            self.filter_tail.fill(0)
            self.previous_kernel=kernel
        if kernel is None:return packet
        x=np.concatenate((self.filter_tail,np.frombuffer(packet,"<i2")))
        self.filter_tail=x[-128:].copy()
        return np.convolve(x,kernel,"valid").clip(-32768,32767).astype("<i2").tobytes()

    def playback(self, target, frames, timing, status):
        self.playback_at=time.monotonic();self.callback_count+=1
        if getattr(status, "output_underflow", False):
            self.host_underruns += 1
        target[:] = bytes(len(target))
        if self.closed.is_set():return
        packets = (frames + FRAMES - 1) // FRAMES
        self.callback_packets=packets
        threshold = self.reserve + packets - 1
        if self.retune_seen!=self.retune_revision:
            self.retune_seen=self.retune_revision
            self.retune_flushes+=1;self.retune_packets+=len(self.queue)
            self.queue.clear();self.tail=b'';self.primed=False
            self.filter_tail.fill(0);self.water_start=None;self.shrink_samples=0;self.fade_in=True
            n=min(16,len(target)//2)
            for i in range(n):struct.pack_into('<h',target,2*i,self.last_sample*(n-i-1)//n)
            self.last_sample=0
            return
        self.trim_backlog(min(self.queue.maxlen,threshold+8))
        if self.trim_seen!=self.trim_revision:
            self.trim_seen=self.trim_revision
            self.tail=b'';self.fade_in=True;self.water_start=None;self.shrink_samples=0
        if self.profile_revision!=self.playback_revision:
            self.playback_revision=self.profile_revision
            self.water_start=None
            self.shrink_samples=0
            if len(self.queue)<threshold:self.primed=False
        if self.held or self.muted or not self.token:
            self.queue.clear()
            self.primed = False
            self.tail = b""
            return
        if not self.primed and len(self.queue) < min(threshold, self.queue.maxlen):
            return
        self.primed = True
        # Reduce persistent surplus gently, at most one sample per network packet.
        # Measure the floor over complete burst cycles, not the instantaneous peak.
        now = time.monotonic()
        available=len(self.queue)
        if self.water_start is None:
            self.water_start=now
            self.low_water=available
        self.low_water=min(self.low_water,available)
        if now-self.water_start>=2:
            self.shrink_samples=max(0,(self.low_water-threshold-1)*FRAMES)
            self.low_water=available
            self.water_start=now
        pcm = bytearray(self.tail)
        while len(pcm) < len(target):
            try:
                packet = self.queue.popleft()
            except IndexError:
                self.primed = False
                self.underruns += 1
                break
            if self.shrink_samples and len(self.queue)>threshold:
                # Crossfade adjacent samples across one packet to remove one sample.
                raw=SAMPLES.unpack(packet)
                packet=struct.pack("<79h",*((raw[i]*(78-i)+raw[i+1]*i)//78 for i in range(79)))
                self.shrink_samples-=1
            pcm.extend(scale(self.monitor_pcm(packet), self.volume))
        count = min(len(pcm), len(target))
        if count and self.fade_in:
            # Crossfade from the last output after a discontinuity (1 ms).
            n = min(16, count//2)
            for i in range(n):
                sample = struct.unpack_from("<h",pcm,2*i)[0]
                struct.pack_into("<h",pcm,2*i,(self.last_sample*(n-i-1)+sample*(i+1))//n)
            self.fade_in = False
        target[:count] = bytes(pcm[:count])
        if count:self.last_sample = struct.unpack_from("<h",pcm,count-2)[0]
        if count < len(target):
            n = min(16,(len(target)-count)//2)
            for i in range(n):
                struct.pack_into("<h",target,count+i*2,self.last_sample*(n-i-1)//n)
            self.last_sample = 0
            self.fade_in = True
        self.tail = bytes(pcm[count:])

    def duplex(self, source, target, frames, timing, status):
        self.playback(target,frames,timing,status)
        self.capture(source,frames,timing,status)

    @property
    def held(self):
        return self._held

    @held.setter
    def held(self, enabled):
        with self.tx_lock:
            if self._held != enabled:
                self._held = enabled
                self.tx_epoch += 1
                if self.tx_spectrum:self.tx_spectrum.reset()
                self.mic_meter = (0., 0.)

    def capture(self, source, frames, timing, status):
        if self.closed.is_set():return
        epoch = self.tx_epoch
        if epoch != self.capture_epoch:
            # Drop partial packets and the overlap from the previous PTT lease.
            self.tx_buffer.clear()
            self.voice.reset()
            self.voice_active = False
            self.capture_epoch = epoch
        if self.digital or not self.held or not self.token:
            self.tx_buffer.clear()
            if self.voice_active:
                self.voice.reset()
                self.voice_active = False
                self.mic_meter = (0., 0.)
            return
        self.tx_buffer.extend(source)
        while len(self.tx_buffer) >= SAMPLES.size:
            chunk = self.tx_buffer[:SAMPLES.size]
            del self.tx_buffer[:SAMPLES.size]
            reduction, presence = self.voice_settings
            gain = self.gain
            if gain == 0:
                pcm = bytes(SAMPLES.size)
                if self.voice_active:
                    self.voice.reset()
                self.voice_active = False
            elif reduction or presence or self.voice_cutoff or self.voice.eq_curve is not None:
                self.voice_active = True
                samples = self.voice.process(chunk, reduction, presence, self.voice_cutoff) * gain
                # A smooth knee above -1.1 dBFS leaves normal speech unchanged.
                knee, margin = 28836., 3930.
                magnitude = np.abs(samples)
                limited = np.minimum(magnitude, knee) + margin*np.tanh(np.maximum(magnitude-knee, 0.)/margin)
                pcm = np.rint(np.copysign(limited,samples)).astype('<i2').tobytes()
            else:
                if self.voice_active:
                    self.voice.reset()
                    self.voice_active = False
                pcm = scale(chunk, gain)
            with self.tx_lock:
                if self.closed.is_set() or self.digital or not self.held or self.tx_epoch!=epoch:break
                self.seq = (self.seq+1) & 0xffffffff
                try:
                    self.sock.send(HEADER.pack(self.token,self.seq) + pcm)
                except OSError:
                    continue
                if self.tx_spectrum:self.tx_spectrum.accept(pcm,self.seq)
                now = time.monotonic()
                stamp, previous = self.mic_meter
                peak = audioop.max(pcm, 2)/32768
                self.mic_meter = (now, max(peak, previous*math.exp(-max(0.,now-stamp)/.12)) if gain else 0.)

    def send_digital(self, pcm):
        if not self.digital or not self.token or self.closed.is_set():raise OSError(tr("Поток передачи закрыт"))
        with self.tx_lock:
            if not self.digital or not self.held or not self.token or self.closed.is_set():raise OSError(tr('Поток передачи закрыт'))
            self.seq = (self.seq+1) & 0xffffffff
            self.sock.send(HEADER.pack(self.token,self.seq)+pcm)
            if self.tx_spectrum:self.tx_spectrum.accept(pcm,self.seq)

    def start(self, mic, output, *, native_preferred=False, headset_input=False):
        import sounddevice as sd
        common = dict(samplerate=RATE, dtype="int16", channels=1)
        self.mic_error = ""
        # The built-in Mac microphone/speakers use the original single stream.
        # Keep independent devices available when the pair cannot be opened together.
        def open_stream(factory, **kwargs):
            for delay in (.025,.05):
                try:
                    latency=(.01,delay) if factory is sd.RawStream else delay
                    self.stream=factory(latency=latency, **kwargs)
                    self.stream.start()
                    return True
                except sd.PortAudioError:
                    if self.stream:self.stream.close()
                    self.stream=None
            return False
        def open_input():
            if mic == -2:
                return
            try:
                self.microphone = sd.RawInputStream(device=mic, blocksize=FRAMES, callback=self.capture, latency="low", **common)
                self.microphone.start()
            except Exception as exc:
                if self.microphone:
                    try:self.microphone.close()
                    except Exception:pass
                self.microphone = None
                self.mic_error = str(exc)
                # Some CoreAudio inputs only accept their native sample rate.
                try:
                    device=sd.query_devices(mic,'input');input_rate=round(device['default_samplerate'])
                    input_channels=min(2,device['max_input_channels']);input_state=None;input_epoch=-1
                    if input_rate<=0 or input_channels<1:raise OSError('Invalid input format')
                    def native_input(source,frames,timing,status):
                        nonlocal input_state,input_epoch
                        if self.closed.is_set():return
                        if input_epoch!=self.tx_epoch:input_state=None;input_epoch=self.tx_epoch
                        if self.digital or not self.held or not self.token:return
                        pcm=bytes(source)
                        if input_channels==2:pcm=audioop.tomono(pcm,2,.5,.5)
                        pcm,input_state=audioop.ratecv(pcm,2,1,input_rate,RATE,input_state)
                        self.capture(pcm,len(pcm)//2,timing,status)
                    self.microphone=sd.RawInputStream(device=mic,samplerate=input_rate,channels=input_channels,
                        dtype='int16',blocksize=0,latency='low',callback=native_input)
                    self.microphone.start();self.mic_error=''
                except Exception as native_exc:
                    if self.microphone:
                        try:self.microphone.close()
                        except Exception:pass
                    self.microphone=None;self.mic_error=str(native_exc)
        # A Bluetooth microphone can renegotiate the route from A2DP to HFP.
        # Start capture first, then open the output at its reported native rate.
        # This is local audio only; capture remains gated by the existing PTT lease.
        if headset_input:open_input()
        if not headset_input and not native_preferred and mic != -2 and open_stream(sd.RawStream,device=(mic,output),blocksize=FRAMES,callback=self.duplex,**common):
            self.microphone=self.stream
            return
        if native_preferred or not open_stream(sd.RawOutputStream,device=output,blocksize=0,callback=self.playback,**common):
            device = sd.query_devices(output, "output")
            rate = round(device["default_samplerate"])
            channels = min(2, device["max_output_channels"])
            state = None
            ready = bytearray()
            revision = None

            def native_output(target, frames, timing, status):
                nonlocal state,revision
                if self.closed.is_set():
                    target[:]=bytes(len(target));return
                current=(self.retune_revision,self.trim_revision,self.tx_epoch,self.muted)
                if current!=revision:ready.clear();state=None;revision=current
                need = frames * 2
                while len(ready) < need:
                    n = max(1, ((need-len(ready))//2 * RATE + rate-1)//rate)
                    mono = bytearray(2*n)
                    self.playback(mono,n,timing,status)
                    converted,state = audioop.ratecv(mono,2,1,RATE,rate,state)
                    ready.extend(converted)
                block = bytes(ready[:need])
                del ready[:need]
                target[:] = audioop.tostereo(block,2,1,1) if channels==2 else block

            if rate<=0 or channels<1:raise OSError('Invalid output format')
            if not open_stream(sd.RawOutputStream,device=output,samplerate=rate,channels=channels,
                               dtype="int16",blocksize=0,callback=native_output):
                raise OSError('Cannot open native audio output')
        if not headset_input:open_input()

    def stop(self):
        self.held = False
        self.stop_devices()

    def stop_devices(self):
        # Only local playback/capture state. No changes to UDP, taps, token, digital lease or PTT.
        self.mic_meter = (0., 0.)
        stream,mic=self.stream,self.microphone
        self.stream=self.microphone=None
        errors=[]
        for dev in (mic if mic is not stream else None,stream):
            if dev:
                # Abort instead of draining the output queue during shutdown.
                # A disconnected device may reject abort; still attempt close.
                try:
                    abort=getattr(dev,'abort',None)
                    if abort is not None:abort()
                except Exception:pass
                try:dev.close(ignore_errors=False)
                except Exception as exc:errors.append(str(exc))
        self.last_sample = 0
        self.fade_in = False
        self.stream = self.microphone = None
        self.queue.clear()
        self.retune_seen=self.retune_revision;self.trim_seen=self.trim_revision;self.callback_packets=1
        if not self.held:self.tx_buffer.clear()
        self.last_arrival=None
        self.dynamic_depth=self.depth
        self.last_adapt_underruns=self.underruns
        self.water_start=None
        self.shrink_samples=0
        self.tail = b""
        self.primed = False
        if errors:raise OSError("; ".join(errors))

    def request_stop(self):
        # Fast cancellation only, safe on the Qt thread. No locks or native calls.
        self.closed.set()
        if self.devices:self.devices.request_close()

    def close(self):
        # The completion barrier is distinct from the cancellation event.
        # request_stop may already have run on the GUI thread.
        with self._close_lock:
            if self._close_complete:return
            self.request_stop()
            try:
                self.shutdown_phase="release-ptt"
                self.held=False
                self.shutdown_phase="close-udp"
                self.sock.close()
                self.shutdown_phase="join-udp"
                self.reader.join()
                self.shutdown_phase="join-analysis"
                self.tap_worker.join()
            finally:
                self.shutdown_phase="join-driver"
                if self.devices:self.devices.close()
                else:self.stop()
                self.shutdown_phase="complete"
                self._close_complete=True
