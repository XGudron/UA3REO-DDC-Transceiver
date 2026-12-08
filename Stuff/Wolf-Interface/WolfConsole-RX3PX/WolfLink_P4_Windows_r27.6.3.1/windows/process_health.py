"""Background process tree sample using psutil (no ps command or GUI waits)."""
import os,threading
class ProcessHealth:
    def __init__(self,logger,enabled=True):
        self.logger=logger;self.done=threading.Event();self.active=threading.Event();self.last='';self.set_enabled(enabled);self.worker=threading.Thread(target=self.run,daemon=True,name='WolfLink-process-metrics');self.worker.start()
    def set_enabled(self,value):
        if value:self.active.set()
        else:self.active.clear();self.last='PERF process sampling OFF'
    def run(self):
        import psutil
        old={};psutil.cpu_percent(None)
        while not self.done.is_set():
            if self.active.is_set():
                try:
                    parent=psutil.Process(os.getpid());tree=[parent]+parent.children(recursive=True);groups={'all':[0.,0.],'iq':[0.,0.],'web':[0.,0.]};new={}
                    for proc in tree:
                        try:
                            key=(proc.pid,proc.create_time());p=old.get(key,proc);cpu=p.cpu_percent(None);rss=p.memory_info().rss;new[key]=p
                            args=p.cmdline();name=p.name().casefold()
                            for group in ('all', 'iq' if '--iq-worker' in args else '', 'web' if 'qtwebengineprocess' in name else ''):
                                if group:groups[group][0]+=cpu;groups[group][1]+=rss/1048576
                        except psutil.Error:pass
                    old=new;a,b=groups['all'];c,d=groups['iq'];e,f=groups['web'];g=psutil.cpu_percent(None)
                    self.last=f'PERF tree_cpu_pct_est={a:.1f} tree_rss_sum_mib={b:.1f} iq_cpu_pct_est={c:.1f} iq_rss_mib={d:.1f} web_cpu_pct_est={e:.1f} web_rss_sum_mib={f:.1f} system_ps_cpu_pct_est={g:.1f}'
                    if self.active.is_set():self.logger(self.last)
                except Exception as exc:self.logger('PERF process sample unavailable: '+type(exc).__name__)
            if self.done.wait(30):break
    def close(self):self.done.set()
