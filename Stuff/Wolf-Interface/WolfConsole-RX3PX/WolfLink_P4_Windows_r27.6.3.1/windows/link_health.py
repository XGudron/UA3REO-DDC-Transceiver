"""Bounded, asynchronous event journal. Reopen on every batch (also recovers unlink)."""
from language import tr
from collections import deque
import time,threading,os,tempfile
from pathlib import Path
class LinkHealth:
    def __init__(self,clock=time.monotonic,log_path=None):
        self.clock=clock;self.started=self.received=0.;self.events=deque(maxlen=120);self.drops=0
        self.log_path=Path(log_path) if log_path else None;self.primary_path=self.log_path
        self._ring=deque(maxlen=4096);self._pending=deque(maxlen=4096);self._lock=threading.Lock();self._wake=threading.Event();self._closing=False
        self._fallback=Path.home()/'.wolflink'/ 'logs'/self.primary_path.name if self.primary_path else None
        self.log_thread=None;self.errors=0;self.lost=0;self.last_write='';self.last_error='';self.bytes_written=0
        if self.log_path:
            self.log_thread=threading.Thread(target=self.write_log,daemon=True,name='WolfLink-events');self.log_thread.start()
    def persist(self,text):
        line=time.strftime('%Y-%m-%d %H:%M:%S')+' '+str(text)[:8192]
        with self._lock:
            self._ring.append(line)
            if self.primary_path:
                if len(self._pending)==self._pending.maxlen:self.lost+=1
                self._pending.append(line)
        self._wake.set()
    def _write_batch(self,lines):
        candidates=[self.log_path,self.primary_path,self._fallback]
        for path in dict.fromkeys(candidates):
            try:
                path.parent.mkdir(parents=True,exist_ok=True)
                # An external deletion must not leave the writer on an unlinked inode.
                if not path.exists():
                    with self._lock: lines=list(self._ring)
                data='\n'.join(lines)+'\n'
                with path.open('a',encoding='utf-8',errors='replace') as f:f.write(data)
                self.log_path=path;self.bytes_written=path.stat().st_size;self.last_write=time.strftime('%H:%M:%S');self.last_error='';return True
            except Exception as e:self.errors+=1;self.last_error=str(e)
        return False
    def write_log(self):
        while True:
            self._wake.wait(.5);self._wake.clear()
            with self._lock:
                lines=list(self._pending);self._pending.clear()
            if lines and not self._write_batch(lines):
                with self._lock:
                    combined=lines+list(self._pending);self.lost+=max(0,len(combined)-4096);self._pending.clear();self._pending.extend(combined[-4096:])
                if not self._closing:self._wake.wait(2)
            if self._closing:return
    def status(self):
        return f'LOG: {self.log_path} | bytes={self.bytes_written} | last={self.last_write or "—"} | errors={self.errors} | queue_lost={self.lost} | {self.last_error or "OK"}'
    def snapshot(self):
        # Called only by operator on demand. Recent ring covers writer failures/unlink.
        try:
            with self.log_path.open('rb') as f:
                f.seek(0,2);size=f.tell();f.seek(max(0,size-2*1024*1024));data=f.read().decode('utf-8',errors='replace')
            if size>2*1024*1024:data='[Последние 2 МиБ]\n'+data.partition('\n')[2]
        except (OSError,AttributeError):data='[Файл событий недоступен; резервная память ниже]\n'
        with self._lock:recent=list(self._ring)
        ring='\n'.join(recent)
        if len(ring)>2*1024*1024:ring='[Резерв: последние 2 МиБ текста]\n'+ring[-2*1024*1024:].partition('\n')[2]
        return self.status()+'\n'+data+'\n--- Резервный буфер (может содержать повторы) ---\n'+ring+'\n'
    def close(self):
        self._closing=True;self._wake.set()
        if self.log_thread:self.log_thread.join(.3)
    def event(self,text):
        self.events.append(time.strftime('%H:%M:%S')+' '+text);self.persist(text)
    def connected(self):self.started=self.received=self.clock();self.event(tr('TCP соединение установлено'))
    def packet(self):self.received=self.clock()
    def expired(self,ready):return self.clock()-self.received>(8.0 if ready else 5.0)
