"""Build Windows x64 decoder helpers with MSYS2 UCRT64 GCC (or explicit WOLF_GCC_BIN)."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
if os.name!='nt':raise SystemExit('Run this script on Windows 10/11 x64.')
bin_dir=Path(os.environ.get('WOLF_GCC_BIN',r'C:\msys64\ucrt64\bin'))
cc=str(bin_dir/'gcc.exe') if (bin_dir/'gcc.exe').is_file() else shutil.which('gcc')
cxx=str(bin_dir/'g++.exe') if (bin_dir/'g++.exe').is_file() else shutil.which('g++')
if not cc or not cxx:raise SystemExit('Install MSYS2 UCRT64 and mingw-w64-ucrt-x86_64-gcc; see README_RU.md')
if 'x86_64-w64-mingw32' not in subprocess.check_output([cxx,'-dumpmachine'],text=True):raise SystemExit('Require x86_64 MinGW-w64 compiler, not MSYS or Cygwin')
env=os.environ.copy();env['PATH']=str(Path(cxx).parent)+os.pathsep+env.get('PATH','')
def run(cmd):subprocess.run(list(map(str,cmd)),check=True,env=env)
with tempfile.TemporaryDirectory(prefix='wolflink_p4_native_') as td:
    tmp=Path(td);src=root/'ft8_source';obj=[]
    for p in sorted((src/'src/ftx').glob('*.c'))+sorted((src/'src/fft').glob('*.c')):
        o=tmp/(p.stem+'.o');run([cc,'-O3','-std=gnu11','-c',p,'-o',o]);obj.append(o)
    run([cxx,'-O3','-std=c++17','-static','-static-libgcc','-static-libstdc++',src/'FTx.cpp',src/'FtxReceiver.cpp',*obj,'-lm','-o',tmp/'WolfFTx.exe'])
    run([cxx,'-O3','-std=c++17','-static','-static-libgcc','-static-libstdc++',root/'modems/olivia/olivia.cpp','-lm','-o',tmp/'WolfOlivia.exe'])
    for name in ('WolfFTx.exe','WolfOlivia.exe'):
        p=tmp/name
        assert p.read_bytes()[:2]==b'MZ'
        shutil.copy2(p,root/'windows'/name)
print('Native Windows decoders built.')
