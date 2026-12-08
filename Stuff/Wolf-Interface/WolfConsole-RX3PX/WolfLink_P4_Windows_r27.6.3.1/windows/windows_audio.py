"""Windows endpoint watcher. Independent of PortAudio's cached device list.
Only used from the audio owner thread. COM enumerates endpoint IDs; WASAPI
PortAudio names are resolved separately, without inventing a device identity.
"""
import ctypes as C
import re
import uuid
from ctypes import wintypes as W

class GUID(C.Structure):
    _fields_=[('a',C.c_uint32),('b',C.c_uint16),('c',C.c_uint16),('d',C.c_ubyte*8)]
    @classmethod
    def parse(cls,s):return cls.from_buffer_copy(uuid.UUID(s).bytes_le)

class WindowsRoute:
    def __init__(self):
        self.ole=C.WinDLL('ole32');self.obj=C.c_void_p();self.initialized=False
        self.ole.CoInitializeEx.argtypes=[C.c_void_p,W.DWORD];self.ole.CoInitializeEx.restype=C.c_long
        self.ole.CoCreateInstance.argtypes=[C.POINTER(GUID),C.c_void_p,W.DWORD,C.POINTER(GUID),C.POINTER(C.c_void_p)];self.ole.CoCreateInstance.restype=C.c_long
        self.ole.CoTaskMemFree.argtypes=[C.c_void_p];self.ole.CoTaskMemFree.restype=None
        self.ole.CoUninitialize.argtypes=[];self.ole.CoUninitialize.restype=None
        hr=self.ole.CoInitializeEx(None,0)
        if hr>=0:self.initialized=True
        elif hr & 0xffffffff != 0x80010106:self.check(hr)
        try:
            self.check(self.ole.CoCreateInstance(C.byref(GUID.parse('BCDE0395-E52F-467C-8E3D-C4579291692E')),None,1,C.byref(GUID.parse('A95664D2-9614-4F35-A746-DE8DB63617E6')),C.byref(self.obj)))
        except BaseException:self.close();raise
    @staticmethod
    def check(hr):
        if hr<0:raise OSError('Windows audio HRESULT %08X'%(hr&0xffffffff))
    @staticmethod
    def call(obj,index,result,types,*args):
        table=C.cast(obj,C.POINTER(C.POINTER(C.c_void_p))).contents
        return C.WINFUNCTYPE(result,C.c_void_p,*types)(table[index])(obj,*args)
    def release(self,obj):
        if obj.value:self.call(obj,2,W.ULONG,[]);obj.value=None
    def endpoint_id(self,dev):
        p=C.c_void_p()
        self.check(self.call(dev,5,C.c_long,[C.POINTER(C.c_void_p)],C.byref(p)))
        try:return C.wstring_at(p) if p.value else ''
        finally:self.ole.CoTaskMemFree(p)
    def default(self,flow,role):
        p=C.c_void_p()
        hr=self.call(self.obj,4,C.c_long,[C.c_int,C.c_int,C.POINTER(C.c_void_p)],flow,role,C.byref(p))
        if hr<0:
            if hr&0xffffffff==0x80070490:return '' # no default endpoint
            self.check(hr)
        try:return self.endpoint_id(p)
        finally:self.release(p)
    def snapshot(self):
        ids=[];collection=C.c_void_p()
        self.check(self.call(self.obj,3,C.c_long,[C.c_int,W.DWORD,C.POINTER(C.c_void_p)],2,1,C.byref(collection))) # all active endpoints
        try:
            n=W.UINT();self.check(self.call(collection,3,C.c_long,[C.POINTER(W.UINT)],C.byref(n)))
            for i in range(min(n.value,4096)):
                dev=C.c_void_p()
                self.check(self.call(collection,4,C.c_long,[W.UINT,C.POINTER(C.c_void_p)],i,C.byref(dev)))
                try:ids.append((self.endpoint_id(dev),'',''))
                finally:self.release(dev)
        finally:self.release(collection)
        return tuple(self.default(1,r) for r in range(3)),tuple(self.default(0,r) for r in range(3)),tuple(sorted(ids))
    def close(self):
        self.release(self.obj)
        if self.initialized:self.ole.CoUninitialize();self.initialized=False


def family(name):
    """Normalize common Windows endpoint labels while retaining the actual model."""
    s=name.casefold().strip()
    m=re.match(r'^(?:headphones|headset|speakers|microphone|наушники|гарнитура|динамики|микрофон)\s*\((.*)\)$',s)
    if m:s=m.group(1)
    s=re.sub(r'\b(?:hands[- ]free(?:\s+ag\s+audio)?|stereo|гарнитура|стерео)\b','',s).strip(' -–()')
    return ' '.join(s.split())

def wasapi_defaults(inventory,apis,defaults):
    result=list(defaults)
    preferred=next((i for i,a in enumerate(apis) if 'wasapi' in a['name'].casefold()),None)
    if preferred is not None:
        for k,kind in enumerate(('input','output')):
            i=apis[preferred].get('default_'+kind+'_device',-1)
            if 0<=i<len(inventory) and inventory[i]['max_'+kind+'_channels']>0:result[k]=i
    return tuple(result),preferred

def resolve_windows(inventory,apis,defaults,prefs):
    defaults,preferred=wasapi_defaults(inventory,apis,defaults)
    notes=[]
    def candidates(kind):return [i for i,d in enumerate(inventory) if d['max_'+kind+'_channels']>0]
    def rank(i):return (inventory[i].get('hostapi')!=preferred,i)
    def choose(kind,pref):
        options=candidates(kind);default=defaults[kind=='output']
        if kind=='input' and pref in ('@disabled',-2):return -2
        if isinstance(pref,int) and pref in options:return pref
        if pref in (None,'','@system',-1):return default if default in options else -2
        matched=[i for i in options if inventory[i]['name']==pref]
        if matched:return min(matched,key=rank)
        notes.append(f'{kind} missing: {pref}')
        return -2 if kind=='input' else default if default in options else -2
    mic=choose('input',prefs[0]);out=choose('output',prefs[1])
    if out<0:raise OSError('No Windows audio output device')
    out_name=inventory[out]['name'];f=family(out_name)
    paired=[i for i in candidates('input') if f and family(inventory[i]['name'])==f and inventory[i].get('hostapi')==inventory[out].get('hostapi')]
    if prefs[0] in ('',None,-1):
        if mic not in paired and len(paired)==1:mic=paired[0]
        elif mic not in paired and len(paired)>1:mic=-2;notes.append('Несколько входов гарнитуры: выберите микрофон вручную')
        if mic in paired:notes.append('Auto: microphone follows output')
    bt=bool(re.search(r'bluetooth|airpods|airdots|beats|hands[- ]free|headset|гарнитура',out_name,re.I))
    # Input-first only for a paired headset, or an explicitly selected Bluetooth mic.
    headset=mic>=0 and (mic in paired or bool(re.search(r'bluetooth|airpods|airdots|beats|hands[- ]free|headset|гарнитура',inventory[mic]['name'],re.I)))
    return mic,out,bt,headset,'; '.join(notes)
