import sys,types,runpy
from types import SimpleNamespace as NS
class QObject:
    def __init__(self,*_):pass
class Timer:
    def __init__(self,*_):self.timeout=NS(connect=lambda *_:None)
    def setTimerType(self,*_):pass
    def start(self,*_):pass
    def stop(self,*_):pass
    @staticmethod
    def singleShot(*_):pass
class App:
    def __init__(self,*_):pass
    @staticmethod
    def instance():return None
sys.modules['PySide6']=types.ModuleType('PySide6')
sys.modules['PySide6.QtCore']=NS(QObject=QObject,QTimer=Timer,QCoreApplication=App,Qt=NS(TimerType=NS(PreciseTimer=1)))
sys.modules['repeat_dialog']=NS(confirm_repeat=lambda *_:False)
runpy.run_path(sys.argv[1],run_name='__main__')
