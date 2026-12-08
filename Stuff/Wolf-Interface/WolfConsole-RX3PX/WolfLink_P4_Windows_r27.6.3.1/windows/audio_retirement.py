"""Non-blocking disconnect barrier. Main Qt thread never joins a retiring audio session.
The old native driver must finish before another local driver may be opened.
Radio reconnect waits only for the old UDP/analysis threads, not for CoreAudio.
Final Python shutdown still requires all native callbacks to be quiescent.
"""
import queue
import sys
import threading
import time
import traceback


class Retirement:
    def __init__(self, audio):
        self.audio = audio
        self.started = time.monotonic()
        self.next_report = self.started + 3
        self.error = None
        self.thread = threading.Thread(target=self.run, name='WolfLink-audio-retire', daemon=False)
        audio.request_stop()
        self.thread.start()

    def run(self):
        try:
            self.audio.close()
        except Exception as exc:
            self.error = str(exc)


class AudioRetirements:
    def __init__(self, logger):
        self.logger = logger
        self.items = []
        self.failed = False

    def begin(self, audio):
        self.logger('AUDIO SHUTDOWN requested')
        self.items.append(Retirement(audio))

    @property
    def data_pending(self):
        return any(r.audio.reader.is_alive() or r.audio.tap_worker.is_alive() for r in self.items)

    @property
    def driver_pending(self):
        # Driver-free sessions can retire without blocking local audio once
        # their UDP workers are finished. A failed native close is not safe to reuse.
        return self.failed or any(r.audio.devices is not None for r in self.items)

    def poll(self, now=None):
        now = time.monotonic() if now is None else now
        for r in self.items[:]:
            a = r.audio
            d = a.devices
            if d:
                while True:
                    try:self.logger(d.events.get_nowait())
                    except queue.Empty:break
            if not r.thread.is_alive():
                # Already finished; join cannot wait on a native call here.
                r.thread.join()
                error = r.error or (getattr(d, 'shutdown_error', '') if d else '')
                if error:
                    self.failed = True
                    self.logger('AUDIO SHUTDOWN FAILED: '+error)
                else:
                    self.logger(f'AUDIO SHUTDOWN joined ms={(now-r.started)*1000:.1f}')
                self.items.remove(r)
            elif now >= r.next_report:
                self.logger(f'AUDIO SHUTDOWN waiting seconds={now-r.started:.1f} phase={a.shutdown_phase} driver={getattr(d,"phase","none")} reader={int(a.reader.is_alive())} tap={int(a.tap_worker.is_alive())}')
                # Stack locations only; no locals, credentials, or payloads.
                frames = sys._current_frames()
                for t in (r.thread,a.reader,a.tap_worker,getattr(d,'_thread',None)):
                    if t and t.ident in frames:
                        stack = traceback.extract_stack(frames[t.ident],limit=8)
                        self.logger('AUDIO SHUTDOWN stack '+t.name+' '+ ' > '.join(f'{x.filename.rsplit("/",1)[-1]}:{x.lineno}:{x.name}' for x in stack))
                r.next_report=now+30

    def wait(self):
        # Only final application teardown, never ordinary disconnect/reconnect.
        while self.items:
            for r in self.items[:]:r.thread.join(.25)
            self.poll()


class GuiHeartbeat:
    """Independent diagnostic, not a radio watchdog. Never restarts or keys TX."""
    def __init__(self, logger):
        self.logger = logger
        self.last = time.monotonic()
        self.stopped = threading.Event()
        self.ident = threading.get_ident()
        self.reported = False
        self.next_report = 0.
        self.worker = threading.Thread(target=self.run, name='WolfLink-GUI-watchdog', daemon=True)
        self.worker.start()

    def touch(self, now):
        self.last = now

    def run(self):
        while not self.stopped.wait(1.):
            now = time.monotonic()
            gap = now-self.last
            if gap >= 4 and now >= self.next_report:
                self.logger(f'GUI WATCHDOG stalled seconds={gap:.1f}')
                frame = sys._current_frames().get(self.ident)
                if frame:
                    stack = traceback.extract_stack(frame,limit=12)
                    self.logger('GUI WATCHDOG stack '+ ' > '.join(f'{x.filename.rsplit("/",1)[-1]}:{x.lineno}:{x.name}' for x in stack))
                self.reported = True
                self.next_report = now+30
            elif gap < 4 and self.reported:
                self.logger('GUI WATCHDOG responsive again')
                self.reported = False
                self.next_report = 0.

    def close(self):
        self.stopped.set()
