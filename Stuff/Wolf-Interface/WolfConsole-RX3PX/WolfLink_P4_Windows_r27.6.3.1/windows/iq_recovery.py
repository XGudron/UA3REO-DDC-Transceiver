"""Local USB IQ process supervisor (macOS). No PortAudio calls in the GUI.
Only the latest complete frame crosses the process boundary; no radio commands.
"""
import json
import os
from pipe_ready import readable
import subprocess
import sys
import threading
import time
from pathlib import Path

RATE = 48000
RETRY = (3, 6, 12, 24, 30)
MAX_LINE = 100000  # 8192 * 8 bytes base64 plus metadata


def command(*args):
    return [sys.executable, *([] if getattr(sys, 'frozen', False) else [str(Path(__file__).with_name('wolflink.py'))]), *map(str, args)]


def _send(value):
    if os.name=='nt':
        import msvcrt
        msvcrt.setmode(1,os.O_BINARY)
    # PyInstaller windowed builds may have sys.stdout=None. The Popen pipe is fd 1.
    raw = (json.dumps(value, ensure_ascii=True, separators=(',', ':')) + '\n').encode('ascii')
    while raw:
        count = os.write(1, raw)
        raw = raw[count:]


def inventory_main():
    try:
        import sounddevice as sd
        _send([dict(d) for d in sd.query_devices()])
        return 0
    except Exception:
        return 1


def fresh_inventory():
    result = subprocess.run(command('--iq-inventory'), stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=12 if os.name=='nt' else 5, check=True, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if len(result.stdout) > 1024*1024:
        raise ValueError('USB inventory too large')
    return json.loads(result.stdout)


def capture_main(key, size, fps, lang='ru'):
    import language
    language.select(lang)
    from receiver import USBIQ
    iq = USBIQ()
    size, fps = int(size), max(5, min(20, int(fps)))
    try:
        iq.select(key, size, retry=False)
        if iq.stream is None:
            _send(dict(event='error', message=iq.status))
            return 2
        _send(dict(event='open', device=iq.device, rate=iq.rate))
        while True:
            iq.select(key, size, retry=False)
            if iq.stream is None:
                _send(dict(event='error', message=iq.status))
                return 3
            # Capture a single immutable packet to avoid mismatching its timestamp.
            packet = iq.packet
            if packet and time.monotonic()-packet[0] <= 1 and len(packet[2]) == size*8:
                import base64
                _send(dict(event='frame', stamp=packet[0], serial=packet[1],
                           data=base64.b64encode(packet[2]).decode('ascii'),
                           frames=iq.frames, overflows=iq.overflows))
            time.sleep(1/fps)
    except (BrokenPipeError, OSError):
        return 4
    finally:
        iq.stop()


class IQRecovery:
    AUTO = '@auto'
    def __init__(self, logger=lambda _:None, launch=None, clock=time.monotonic):
        self.clock=clock; self.log=logger; self.launch=launch or self._launch
        self._request=(None, True, 0); self._state={}; self._wake=threading.Event()
        self._thread=None; self._closed=False; self._revision=0
        self.generation=0; self._clear_at=0.; self._sent=None
    @staticmethod
    def _launch(spec):
        return subprocess.Popen(command('--iq-worker', *spec), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, bufsize=0, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    @property
    def key(self): return self._request[0][0] if self._request[0] else None
    @property
    def stream(self): return self._state.get('device') or None
    @property
    def device(self): return self._state.get('device','')
    @property
    def rate(self): return self._state.get('rate',0)
    @property
    def frames(self): return self._state.get('frames',0)
    @property
    def overflows(self): return self._state.get('overflows',0)
    @property
    def packet(self):
        state=self._state
        return (state['stamp'],state['serial']) if 'stamp' in state else None
    @property
    def status(self): return self._state.get('message','')
    def clear(self):
        self.generation+=1;self._clear_at=self.clock();self._sent=None
    def select(self, key, size=4096, fps=15, *, allowed=True, lang='ru'):
        if self._closed:return
        spec=(key, size if size in (1024,2048,4096,8192) else 4096,
              max(5,min(20,int(fps))),lang) if key else None
        old=self._request
        if spec!=old[0]:self.clear()
        req=(spec,bool(allowed),self._revision)
        if req==old and (not spec or self._thread and self._thread.is_alive()):return
        self._request=req;self._wake.set()
        if spec and (self._thread is None or not self._thread.is_alive()):
            self._thread=threading.Thread(target=self._run,name='WolfLink-USB-IQ',daemon=True);self._thread.start()
    def restart(self):
        # Never calls the driver here; worker obeys the current safe-RX gate.
        self._revision+=1;self.clear()
        spec,_,_=self._request;self._request=(spec,False,self._revision);self._wake.set()
    def stop(self):
        self.select(None,allowed=True)
    def close(self):
        self._closed=True;self._wake.set()
        if self._thread:self._thread.join(1.5)
    def snapshot(self):
        s=self._state;spec,allowed,rev=self._request
        stamp=s.get('stamp',0);age=self.clock()-stamp
        fresh=bool(spec and s.get('spec')==spec and s.get('revision')==rev and
                   0<=age<=1 and stamp>=self._clear_at+spec[1]/RATE and s.get('data'))
        ident=(self.generation,s.get('attempt'),s.get('serial'))
        data=s['data'] if fresh and ident!=self._sent else ''
        if data:self._sent=ident
        return dict(data=data,fresh=fresh,rate=RATE if fresh else 0,format='float32le',
                    generation=f"{self.generation}:{s.get('attempt',0)}",info=s.get('device','')+' · 48 кГц · USB 24 бит → float32' if fresh else self.status,
                    frames=s.get('frames',0),overflows=s.get('overflows',0))
    def indicator(self, wanted, paused=False):
        s=self._state;spec,allowed,rev=self._request
        fresh=bool(spec and s.get('spec')==spec and s.get('revision')==rev and 0<=self.clock()-s.get('stamp',-999)<=1)
        return dict(state='OFF' if not wanted else 'PAUSE' if paused else 'ONLINE' if fresh else ('WAIT' if s.get('state')=='ONLINE' else s.get('state','WAIT')),
                    info=s.get('message','') if wanted else '')
    @staticmethod
    def _kill(proc):
        if proc is None:return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=.35)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=.35)
        except (OSError,subprocess.TimeoutExpired):pass
        finally:
            if proc.stdout:proc.stdout.close()
    def _run(self):
        proc=None; active=None;buf=b'';attempt=0;failures=0;due=0.;last=0.;started=0.;last_frame=0.;target=None
        def publish(state, message, **kw):
            self._state=dict(state=state,message=message,**kw)
        def stop(reason):
            nonlocal proc,active,buf
            if proc is not None:
                self._kill(proc);self.log('USB IQ: close '+reason)
            proc=None;active=None;buf=b''
        def fail(reason):
            nonlocal failures,due
            stop('failure');delay=RETRY[min(failures,len(RETRY)-1)];failures+=1;due=self.clock()+delay
            publish('ERROR',reason+' · retry '+str(delay)+' s');self.log('USB IQ: FAIL '+reason+'; retry='+str(delay)+'s')
        try:
            while not self._closed:
                spec,allowed,rev=self._request;now=self.clock();want=(spec,rev)
                if target!=want:
                    target=want;failures=0;due=0.
                if active!=want and allowed and proc is not None:stop('selection/restart')
                if spec is None and allowed:
                    if self._state: self._state={}
                elif proc is None and spec and allowed and now>=due:
                    # No blocking operation on the GUI; fresh process gets a new device inventory.
                    if self._request!=(spec,allowed,rev):continue
                    attempt+=1;publish('WAIT','Opening USB I/Q…')
                    self.log('USB IQ: open attempt='+str(attempt)+' fft='+str(spec[1])+' fps='+str(spec[2]))
                    try:
                        proc=self.launch(spec);active=want;buf=b'';started=last=self.clock();last_frame=0.
                    except Exception as e:fail(str(e))
                if proc is None:
                    self._wake.wait(.15 if spec else 1);self._wake.clear();continue
                # Always drain existing capture, including while radio is transmitting.
                # No open/restart on TX or an armed digital sequence.
                try:
                    if readable(proc.stdout,.10):
                        raw=os.read(proc.stdout.fileno(),65536)
                        if not raw:fail('capture process exited');continue
                        buf+=raw
                        while b'\n' in buf:
                            line,buf=buf.split(b'\n',1)
                            if len(line)>MAX_LINE:raise ValueError('oversize IQ message')
                            msg=json.loads(line);event=msg.get('event');last=self.clock()
                            if event=='error':fail(str(msg.get('message','capture error'))[:400]);break
                            if event=='open':
                                publish('WAIT','Waiting for samples…',device=str(msg['device']),rate=int(msg['rate']),spec=active[0],revision=active[1]);self.log('USB IQ: OPEN '+str(msg['device'])+' 48000 Hz')
                            if event=='frame':
                                data=msg['data'];stamp=float(msg['stamp']);serial=int(msg['serial'])
                                if len(data)!=4*((active[0][1]*8+2)//3) or not 0<=last-stamp<=2:continue
                                if not last_frame:self.log(f'USB IQ: ONLINE first frame startup_ms={(last-started)*1000:.1f}')
                                if last_frame and serial==self._state.get('serial'):continue
                                if last_frame and last-last_frame>1:self.log('USB IQ: samples resumed')
                                last_frame=last;failures=0
                                old=self._state
                                publish('ONLINE','USB I/Q online',device=old.get('device',''),rate=RATE,spec=active[0],revision=active[1],attempt=attempt,stamp=stamp,serial=serial,data=data,frames=int(msg['frames']),overflows=int(msg['overflows']))
                        if len(buf)>MAX_LINE:raise ValueError('unterminated IQ message')
                    if proc is not None and self.clock()-(last_frame or started)>(3 if last_frame else 8):fail('no fresh samples / startup timeout')
                except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as e:fail(str(e))
        finally:stop('shutdown');self._state={}
