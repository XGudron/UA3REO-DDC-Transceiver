"""Build Olivia with no M_PI and verify all three PCM modes; no radio/network."""
from pathlib import Path
import os, shutil, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
source = root / 'modems' / 'olivia'
compiler = os.environ.get('WOLF_GCC_BIN')
cxx = str(Path(compiler) / ('g++.exe' if os.name == 'nt' else 'g++')) if compiler else shutil.which('g++')
if not cxx:
    raise SystemExit('g++ required')
with tempfile.TemporaryDirectory(prefix='olivia_portable_') as td:
    tmp = Path(td)
    wrapper = tmp / 'no_m_pi.cpp'
    wrapper.write_text('#include <math.h>\n#include <cmath>\n#undef M_PI\n#include "olivia.cpp"\n#ifdef M_PI\n#error M_PI unexpectedly defined\n#endif\n')
    exe = tmp / ('WolfOlivia.exe' if os.name == 'nt' else 'WolfOlivia')
    subprocess.run([cxx, '-O3', '-std=c++17', '-I', str(source), str(wrapper), '-lm', '-o', str(exe)], check=True)
    print('PASS: strict C++17 build without M_PI')
    for tones, width in [(8, 250), (16, 500), (32, 1000)]:
        message = b'CQ TEST WOLFLINK P4 OLIVIA 12345\n'
        pcm = subprocess.check_output([str(exe), 'tx', str(tones), str(width)], input=message, timeout=30)
        decoded = subprocess.check_output([str(exe), 'rx', str(tones), str(width)], input=pcm + bytes(64000), timeout=30)
        assert message in decoded, (tones, width, decoded)
        print(f'PASS: Olivia {tones}/{width} PCM loopback, {len(pcm)} bytes')
