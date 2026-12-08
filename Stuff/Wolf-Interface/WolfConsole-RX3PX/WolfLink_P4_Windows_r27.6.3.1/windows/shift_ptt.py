"""Mac foreground physical left Control (Quartz) with a bounded radio lease.
No global QObject event filters or modal event loops; no background PTT.
"""
import ctypes, sys, time
from itertools import count
from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication
from language import tr

def physical_left_shift():
    if sys.platform=='win32':
        try:
            f=ctypes.WinDLL('user32').GetAsyncKeyState;f.argtypes=[ctypes.c_int];f.restype=ctypes.c_short
            return lambda:bool(f(0xA2)&0x8000)
        except (OSError,AttributeError):return None
    if sys.platform!='darwin':return None
    try:
        lib=ctypes.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')
        f=lib.CGEventSourceKeyState
        f.argtypes=(ctypes.c_int32,ctypes.c_uint16);f.restype=ctypes.c_bool
        return lambda: bool(f(0,59)) # combined session, kVK_Control (not right Control 62)
    except (OSError,AttributeError):return None

class ShiftPTT(QObject):
    ids=count(11000000)
    def __init__(self,w,read=None,clock=time.monotonic):
        super().__init__(w);self.w=w;self.read=read or physical_left_shift();self.clock=clock
        self.token=None;self.armed=False;self.renew_at=0;self.request=None
        self.timer=QTimer(self);self.timer.setTimerType(Qt.TimerType.PreciseTimer);self.timer.setInterval(20);self.timer.timeout.connect(self.tick);self.timer.start()
        w.front.ack.connect(self.ack);w.front.offline.connect(self.cancel)
        QApplication.instance().applicationStateChanged.connect(self.state_changed)
    def say(self,s):
        d=getattr(self.w,'_settings_dialog',None)
        if d is not None and hasattr(d,'ptt_status'):d.ptt_status.setText(tr(s))
    def state_changed(self,state):
        if state!=Qt.ApplicationState.ApplicationActive:self.cancel()
    def foreground(self):
        app=QApplication.instance();w=self.w
        if app.applicationState()!=Qt.ApplicationState.ApplicationActive or not w.isVisible():return False
        d=getattr(w,'_settings_dialog',None)
        active=app.activeWindow()
        # Allow main, settings, and owned sub-dialogs; not unrelated windows.
        while active is not None:
            if active is w or active is d:return not (d is not None and d.ota.busy)
            active=active.parentWidget()
        return False
    def eligible(self):
        w=self.w
        return (not getattr(w,"restore_busy",False) and w.ready and len(w.state)>=10 and w.state[8] and w.state[9] and w.profile!='AUTO'
                and self.clock()-w.laststate<1.5 and w.state[5:7]==[0,0] and not w.held
                and w.front.owner is None and not w.ft8.seq and not w.digital.lease and not w.digital.preparing
                and not getattr(w.ft8,'pending_manual',None) and not getattr(w.digital,'tuning',None)
                and w.protocol!='WEFAX')
    def cancel(self):
        token,self.token=self.token,None;self.armed=False
        if token is not None and self.w.front.owner==token:self.w.front.command(next(self.ids),'release','',token)
        self.say('Левый Control · удерживайте для передачи')
    def ack(self,num,code,message):
        if self.token and num==self.request:
            if code>=400:self.cancel();self.say('Левый Control · передача недоступна')
            else:self.say('Левый Control · PTT включена')
    def tick(self):
        if self.read is None:return
        try:down=self.read()
        except Exception:self.cancel();return
        if not self.foreground():
            if self.token or self.armed:self.cancel()
            return
        if not down:
            if self.token:self.cancel()
            self.armed=True;return
        w=self.w;now=self.clock()
        if self.token:
            if not w.ready or w.front.owner!=self.token or now-w.laststate>1.5 or w.state[6]!=0:
                self.cancel();return
            if now>=self.renew_at:
                self.request=next(self.ids);self.renew_at=now+.3
                w.front.command(self.request,'renew','',self.token)
            return
        if not self.armed:return
        self.armed=False
        if not self.eligible():self.say('Левый Control · передача недоступна');return
        self.request=next(self.ids);self.token=f'control-{self.request}';self.renew_at=now+.3
        self.say('Левый Control · запрос передачи');w.front.command(self.request,'ptt','',self.token)
