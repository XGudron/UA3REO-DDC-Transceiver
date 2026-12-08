from pathlib import Path
import importlib.util, os
from PyInstaller.utils.hooks import collect_data_files
package=Path(next(iter(importlib.util.find_spec('_sounddevice_data').submodule_search_locations)))
portaudio=list(package.rglob('*.dll'))
if not portaudio:raise RuntimeError('PortAudio Windows DLL not found')
assets=('panel.html','professional.js','professional.css','instruments.js','station.js','station_world.svg','language.js','english.json','analysis.js','dsp.js','digital_ui.js','hotkeys.js','olivia-license.txt','Wolf.png','ft8_lib.txt','kissfft.txt')
a=Analysis(['wolflink.py'],pathex=['.'],datas=[(f,'.') for f in assets]+collect_data_files('certifi'),binaries=[('WolfFTx.exe','.'),('WolfOlivia.exe','.')]+[(str(p),str(Path('_sounddevice_data')/p.parent.relative_to(package))) for p in portaudio],hiddenimports=['_sounddevice_data','_sounddevice','paho.mqtt.client','keyring.backends.Windows','win32ctypes.pywin32.win32cred','psutil'])
pyz=PYZ(a.pure)
# Console subsystem keeps stdin/stdout available for the frozen helper workers.
if os.environ.get('WOLF_ONEFILE')=='1':
    exe=EXE(pyz,a.scripts,a.binaries,a.datas,[],name='WolfLink-P4',console=True,icon='Wolf.ico',upx=False)
else:
    exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='WolfLink-P4',console=True,icon='Wolf.ico',upx=False)
    dist=COLLECT(exe,a.binaries,a.datas,name='WolfLink-P4',upx=False)
