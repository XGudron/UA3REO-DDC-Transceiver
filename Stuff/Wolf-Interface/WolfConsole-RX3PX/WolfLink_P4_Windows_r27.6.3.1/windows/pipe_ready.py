"""Wait for a subprocess pipe on POSIX or Windows without blocking the GUI."""
import os,select,time
def readable(pipe,timeout=0):
    if os.name!='nt':return bool(select.select([pipe],[],[],timeout)[0])
    import ctypes as c,msvcrt
    from ctypes import wintypes as t
    peek=c.WinDLL('kernel32',use_last_error=True).PeekNamedPipe
    peek.argtypes=(t.HANDLE,c.c_void_p,t.DWORD,c.c_void_p,c.POINTER(t.DWORD),c.c_void_p);peek.restype=t.BOOL
    handle=msvcrt.get_osfhandle(pipe.fileno());end=time.monotonic()+timeout
    while True:
        available=t.DWORD()
        if not peek(handle,None,0,None,c.byref(available),None):
            if c.get_last_error() in (109,232,233):return True # EOF
            raise OSError(c.get_last_error(),'PeekNamedPipe')
        if available.value:return True
        left=end-time.monotonic()
        if left<=0:return False
        time.sleep(min(.01,left))
