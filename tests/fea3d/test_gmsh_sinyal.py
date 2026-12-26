"""gmsh oturumu süreci kopan bağlantıya karşı korumasız bırakmaz.

``gmsh.initialize`` SIGPIPE'ı varsayılana çevirir; sonra yazılan ilk kapalı
soket süreci 141 ile öldürür (aday 29'da CI dilimi böyle düştü).
"""
import subprocess
import sys

import pytest

KOD = """
import socket, sys
sys.path.insert(0, %r)
%s
a, b = socket.socketpair(); b.close()
try:
    a.sendall(b'x' * 65536)
except (BrokenPipeError, ConnectionResetError):
    print('hata olarak geldi')
"""


def _kos(govde):
    from pathlib import Path
    kok = str(Path(__file__).resolve().parents[2])
    return subprocess.run([sys.executable, '-c', KOD % (kok, govde)],
                          capture_output=True, text=True, timeout=120)


@pytest.mark.skipif(sys.platform == 'win32', reason='SIGPIPE yalnız POSIX')
def test_ag_oturumundan_sonra_kapali_soket_sureci_oldurmez():
    r = _kos('from hrma.fea3d.mesh_gmsh import _oturum\n'
             'with _oturum(): pass')
    assert r.returncode == 0, r.stderr[-400:]
    assert 'hata olarak geldi' in r.stdout
