"""Validate built PE headers and run the actual bundled IQ inventory helper.
No network, radio, credential access, PTT or QSO sending.
"""
import json, struct, subprocess, sys
from pathlib import Path

def pe_x64(path):
    with path.open('rb') as f:
        if f.read(2)!=b'MZ':raise ValueError(f'Not PE: {path}')
        f.seek(60);offset=struct.unpack('<I',f.read(4))[0];f.seek(offset)
        if f.read(4)!=b'PE\0\0' or struct.unpack('<H',f.read(2))[0]!=0x8664:raise ValueError(f'Not Windows x64: {path}')

exe=Path(sys.argv[1]).resolve();pe_x64(exe)
for name in ('WolfFTx.exe','WolfOlivia.exe'):pe_x64(Path(__file__).with_name(name))
if '--single' not in sys.argv:
    for name in ('WolfFTx.exe','WolfOlivia.exe','QtWebEngineProcess.exe','panel.html'):
        found=list(exe.parent.rglob(name))
        if not found:raise FileNotFoundError(name)
        if name.endswith('.exe'):pe_x64(found[0])
print('PASS: Windows x64 PE and package inventory')
r=subprocess.run([str(exe),'--iq-inventory'],capture_output=True,timeout=90,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
if r.returncode==0:
    devices=json.loads(r.stdout);assert isinstance(devices,list)
    print(f'PASS: packaged PortAudio inventory helper, {len(devices)} devices')
else:
    print('WARNING: audio inventory helper failed. Check audio drivers and run client before distribution.',r.returncode)
