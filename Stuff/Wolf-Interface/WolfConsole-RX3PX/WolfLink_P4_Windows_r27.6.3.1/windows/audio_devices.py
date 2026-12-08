"""Local audio route supervisor. No radio commands or decoder ownership.
All PortAudio lifecycle calls run on a single worker, after GUI grants safe RX.
CoreAudio queries use the OS directly, not PortAudio's cached device inventory.
"""
import ctypes as C
import queue
import re
import sys
import threading
import time

_DRIVER_LOCK = threading.Lock()

def fourcc(s):
    return int.from_bytes(s.encode('ascii'), 'big')

class Address(C.Structure):
    _fields_ = [('selector', C.c_uint32), ('scope', C.c_uint32), ('element', C.c_uint32)]

class CoreRoute:
    def __init__(self):
        self.ca = self.cf = None
        if sys.platform != 'darwin': return
        self.ca = C.CDLL('/System/Library/Frameworks/CoreAudio.framework/CoreAudio')
        self.cf = C.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        self.ca.AudioObjectGetPropertyData.argtypes = [C.c_uint32,C.POINTER(Address),C.c_uint32,C.c_void_p,C.POINTER(C.c_uint32),C.c_void_p]
        self.ca.AudioObjectGetPropertyData.restype = C.c_int32
        self.ca.AudioObjectGetPropertyDataSize.argtypes = [C.c_uint32,C.POINTER(Address),C.c_uint32,C.c_void_p,C.POINTER(C.c_uint32)]
        self.ca.AudioObjectGetPropertyDataSize.restype = C.c_int32
        self.cf.CFStringGetCString.argtypes = [C.c_void_p,C.c_char_p,C.c_long,C.c_uint32]
        self.cf.CFStringGetCString.restype = C.c_bool
        self.cf.CFRelease.argtypes = [C.c_void_p]
        self.cf.CFRelease.restype = None

    def prop(self, obj, key, value):
        addr = Address(fourcc(key),fourcc('glob'),0)
        size = C.c_uint32(C.sizeof(value))
        err = self.ca.AudioObjectGetPropertyData(obj,C.byref(addr),0,None,C.byref(size),C.byref(value))
        if err: raise OSError(f'CoreAudio {key}: {err}')
        return value.value

    def snapshot(self):
        if not self.ca: return None
        try:inp = self.prop(1,'dIn ',C.c_uint32())
        except OSError:inp=0
        out = self.prop(1,'dOut',C.c_uint32())
        addr = Address(fourcc('dev#'),fourcc('glob'),0)
        size = C.c_uint32()
        err = self.ca.AudioObjectGetPropertyDataSize(1,C.byref(addr),0,None,C.byref(size))
        if err or size.value > 65536: raise OSError(f'CoreAudio inventory: {err}')
        ids = (C.c_uint32*(size.value//4))()
        if size.value:
            err = self.ca.AudioObjectGetPropertyData(1,C.byref(addr),0,None,C.byref(size),C.byref(ids))
            if err: raise OSError(f'CoreAudio inventory: {err}')
        devices=[]
        for dev in sorted(ids[:size.value//4]):
            try:
                nameptr = self.prop(dev,'lnam',C.c_void_p())
                try:
                    buf=C.create_string_buffer(1024)
                    name=''
                    if nameptr and self.cf.CFStringGetCString(nameptr,buf,len(buf),0x08000100):name=buf.value.decode('utf-8','replace')
                finally:
                    if nameptr:self.cf.CFRelease(nameptr)
                transport=self.prop(dev,'tran',C.c_uint32()).to_bytes(4,'big').decode('ascii','replace')
                devices.append((dev,name,transport))
            except OSError:
                devices.append((dev,'',''))
        return inp,out,tuple(devices)


def device_family_name(name):
    return re.sub(r'\s*(?:\((?:input|output|microphone|headphones|headset)\)|[-–]\s*(?:input|output|microphone|headphones|headset))\s*$', '', name.casefold()).strip()

def device_transport(name,route):
    key=name.casefold();family=device_family_name(name)
    types={kind for _,n,kind in route[2] if n and (n.casefold()==key or device_family_name(n)==family)} if route else set()
    if len(types)==1:return next(iter(types))
    return 'blue' if any(s in key for s in ('bluetooth','airpods','beats')) else ''


def resolve_devices(inventory, defaults, preferences, route):
    """Use names on every reopen. Explicit missing microphone never silently changes.
    Missing selected output temporarily follows system; saved selection is retained.
    """
    def transport(i):
        if i is None or i<0:return ''
        return device_transport(inventory[i]['name'],route)
    def valid(i,kind):
        return isinstance(i,int) and 0<=i<len(inventory) and inventory[i]['max_'+kind+'_channels']>0
    def default(kind):
        i=defaults[0 if kind=='input' else 1]
        return i if valid(i,kind) else -2
    warnings=[]
    def select(kind,pref):
        if pref=='@disabled' and kind=='input':return -2
        if isinstance(pref,int):
            if pref==-2 and kind=='input':return -2
            if valid(pref,kind):return pref
            return default(kind)
        if not pref or pref=='@system':return default(kind)
        for i,d in enumerate(inventory):
            if valid(i,kind) and d['name']==pref:return i
        warnings.append(f'{kind} missing: {pref}')
        return -2 if kind=='input' else default(kind)
    mic=select('input',preferences[0]);out=select('output',preferences[1])
    if out<0:raise OSError('No CoreAudio output device')
    # Match the native default device even if its PortAudio name has a suffix.
    native_types={i:t for i,_,t in route[2]} if route else {}
    bt={'blue','blea'}
    out_bt=transport(out) in bt or (out==defaults[1] and route and native_types.get(route[1]) in bt)
    mic_bt=transport(mic) in bt or (mic==defaults[0] and route and native_types.get(route[0]) in bt)
    # Auto pairs a microphone with the selected output. Explicit input names,
    # system-only input and disabled input retain their exact prior meaning.
    if preferences[0] in ('',-1,None):
        out_name=device_family_name(inventory[out]['name'])
        paired=[i for i,d in enumerate(inventory) if valid(i,'input') and device_family_name(d['name'])==out_name]
        if out_bt:paired=[i for i in paired if transport(i) in bt or i==out or (i==defaults[0] and route and native_types.get(route[0]) in bt)]
        if paired and (out_bt or transport(out)!='bltn'):
            if mic in paired:pass
            elif out in paired:mic=out
            elif len(paired)==1:mic=paired[0]
            else:mic=-2;warnings.append('Несколько микрофонов гарнитуры: выберите вход вручную')
            if mic>=0:warnings.append('Auto: microphone follows output'+(' · Bluetooth HFP / headset' if out_bt else ''))
        elif out_bt:
            # Never select an unrelated Bluetooth microphone just because it is
            # the default. A headphone without input keeps a non-BT input.
            if mic_bt or mic<0:
                mic=next((i for i,d in enumerate(inventory) if valid(i,'input') and (transport(i)=='bltn' or any(x in d['name'].casefold() for x in ('macbook','built-in','встроен')))),-2)
            warnings.append('Bluetooth: matching microphone unavailable; '+('system/built-in input' if mic>=0 else 'input OFF'))
    return mic,out,bool(out_bt),'; '.join(warnings)


class AudioDevices:
    """Main thread sends immutable requests; worker owns driver lifecycle.
    Only GUI may grant a restart, so TX/PTT guards run before any close/open.
    Route detection and driver queries never run on the GUI thread.
    """
    def __init__(self,sound,route_factory=None):
        if route_factory is None:
            if sys.platform=='win32':
                from windows_audio import WindowsRoute
                route_factory=WindowsRoute
            else:route_factory=CoreRoute
        self.sound=sound;self.route_factory=route_factory
        self.closed=threading.Event();self.requests=queue.Queue(maxsize=1);self.events=queue.SimpleQueue()
        self.busy=False;self.active=False;self.latency=None;self.inventory=None
        self.detail='';self.output_name='';self.input_name='';self.rate=0;self.channels=0;self.input_rate=0
        self.phase="startup";self.shutdown_error=""
        self.route=None;self.route_revision=0;self.applied_revision=-1;self.applied=None;self.retry_at=0.
        self._thread=threading.Thread(target=self.run,name='WolfLink-CoreAudio',daemon=False);self._thread.start()
    def emit(self,s):self.events.put('AUDIO DEVICE '+str(s).replace('\n',' '))
    def service(self,wanted,prefs,allowed):
        desired=(bool(wanted),tuple(prefs))
        if self.closed.is_set() or self.busy or not allowed:return
        if time.monotonic()<self.retry_at:return
        if desired==self.applied:
            if not wanted:return
            if self.active and self.applied_revision==self.route_revision:return
        self.busy=True
        self.requests.put_nowait((desired,self.route_revision))
    def request_close(self):
        self.closed.set()
    def close(self):
        # Never allow CPython finalization while a native PortAudio callback can
        # still enter Python via CFFI. A fixed join timeout is NOT a close barrier.
        self.request_close()
        if threading.current_thread() is self._thread:
            raise RuntimeError('AudioDevices.close must be called outside its worker')
        self._thread.join()
    def observe(self,probe):
        try:
            route=probe.snapshot()
            if route is not None and route!=self.route:
                self.route=route;self.route_revision+=1
                self.emit(f'ROUTE revision={self.route_revision} input={route[0]} output={route[1]} devices={[(i,n,t) for i,n,t in route[2]]}')
            s=self.sound.stream
            self.active=bool(s and s.active and time.monotonic()-self.sound.playback_at<5)
            if s:
                latency=s.latency
                self.latency=latency[-1] if isinstance(latency,(tuple,list)) else latency
            else:self.latency=None
        except Exception as exc:
            # Native snapshot failure alone must not invalidate an otherwise live stream.
            self.detail=str(exc)
            try:self.active=bool(self.sound.stream and self.sound.stream.active and time.monotonic()-self.sound.playback_at<5)
            except Exception:self.active=False
    def run(self):
        try:probe=self.route_factory()
        except Exception as exc:
            self.emit(f'route probe unavailable: {exc}');probe=CoreRoute.__new__(CoreRoute);probe.ca=None
        next_probe=0.
        try:
            while not self.closed.is_set():
                if time.monotonic()>=next_probe:
                    self.phase="observe-route"
                    self.observe(probe);next_probe=time.monotonic()+1.
                self.phase="wait-request"
                try:desired,revision=self.requests.get(timeout=.15)
                except queue.Empty:continue
                if self.closed.is_set():break
                wanted,prefs=desired;start=time.monotonic();before_route=self.route
                try:
                    self.phase="driver-lock"
                    with _DRIVER_LOCK:
                        if self.closed.is_set():break
                        # No sound-device call while holding a radio/PCM lock.
                        self.active=False;self.latency=None
                        self.phase="restart-close"
                        self.sound.stop_devices()
                        if self.closed.is_set():break
                        if wanted:
                            self.phase="portaudio-initialize"
                            import sounddevice as sd
                            # There are no other PortAudio streams in this process;
                            # USB IQ and settings inventory use existing helper processes.
                            if sys.platform in ('darwin','win32'):
                                for _ in range(8):
                                    if not getattr(sd,'_initialized',0):break
                                    sd._terminate()
                                if getattr(sd,'_initialized',0):raise OSError('PortAudio reset incomplete')
                                sd._initialize()
                            inventory=[dict(d) for d in sd.query_devices()];self.inventory=inventory
                            defaults=tuple(int(i) for i in sd.default.device)
                            if sys.platform=='win32':
                                from windows_audio import resolve_windows
                                mic,out,bt,headset,warning=resolve_windows(inventory,sd.query_hostapis(),defaults,prefs)
                            else:mic,out,bt,warning=resolve_devices(inventory,defaults,prefs,self.route)
                            if self.closed.is_set():break
                            self.sound.playback_at=time.monotonic()
                            mic_name=inventory[mic]['name'].casefold() if mic>=0 else ''
                            # Bluetooth input only: do not change the verified order
                            # for a built-in microphone + Bluetooth stereo output.
                            if sys.platform!='win32':headset=bool(mic>=0 and (device_transport(mic_name,self.route) in ('blue','blea') or (bt and mic==out) or (bt and device_family_name(mic_name)==device_family_name(inventory[out]['name']))))
                            self.phase="open-stream"
                            self.sound.start(mic,out,native_preferred=(bt or sys.platform=='win32'),headset_input=headset)
                            self.output_name=inventory[out]['name'];self.input_name=inventory[mic]['name'] if mic>=0 and self.sound.microphone else 'OFF'
                            self.rate=int(self.sound.stream.samplerate);self.channels=int(self.sound.stream.channels[-1] if isinstance(self.sound.stream.channels,(tuple,list)) else self.sound.stream.channels)
                            self.input_rate=int(self.sound.microphone.samplerate) if self.sound.microphone else 0
                            self.detail='; '.join(x for x in (warning,self.sound.mic_error) if x)
                            self.emit(f'OPEN out={self.output_name!r} in={self.input_name!r} rate={self.rate} channels={self.channels} input_rate={self.input_rate} bluetooth={int(bt)} headset_input={int(headset)} ms={(time.monotonic()-start)*1000:.1f} {self.detail}')
                        else:
                            self.output_name=self.input_name='';self.rate=self.channels=self.input_rate=0;self.detail='';self.emit('OFF (UDP/decode retained)')
                    self.phase="observe-after-open"
                    self.observe(probe)
                    # Route may change while opening (e.g. HFP); next poll detects later changes.
                    self.applied_revision=self.route_revision
                    # If the user selected another system output while opening, retry once.
                    if wanted and prefs[1] in (None,'',-1) and before_route and self.route and before_route[1]!=self.route[1]:
                        self.applied_revision=revision
                    self.applied=desired;self.retry_at=time.monotonic()+1.5
                except Exception as exc:
                    self.active=False;self.latency=None;self.detail=str(exc);self.applied=None
                    self.retry_at=time.monotonic()+5.;self.emit(f'FAIL {exc}; retry in RX')
                    try:
                        self.phase="error-close"
                        with _DRIVER_LOCK:self.sound.stop_devices()
                    except Exception as close_exc:self.emit(f'CLOSE FAIL {close_exc}')
                finally:self.busy=False
        finally:
            started=time.monotonic()
            self.emit('SHUTDOWN begin')
            try:
                self.phase="shutdown-lock"
                with _DRIVER_LOCK:
                    self.phase="shutdown-native"
                    self.sound.stop_devices()
                self.emit(f'SHUTDOWN streams closed ms={(time.monotonic()-started)*1000:.1f}')
            except Exception as exc:
                self.shutdown_error=str(exc)
                self.emit(f'SHUTDOWN CLOSE FAIL {exc}')
            finally:
                self.active=False;self.busy=False;self.latency=None;self.phase="finished"
                if hasattr(probe,'close'):
                    try:probe.close()
                    except Exception as exc:self.emit(f'ROUTE CLOSE FAIL {exc}')
