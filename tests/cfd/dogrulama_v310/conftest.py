import os

import pytest


@pytest.fixture(scope='session')
def cekirdek():
    """``ref`` yapı (gerekirse ``derle.sh`` derler; önkoşul yoksa adıyla atlanır).

    Bir süreç tek eklenti yükler ve ``tests/cfd_native`` aynı süreçte ``ref``
    yükler. Burada ``fast`` yüklenince alfabetik sırada (``tests/cfd`` önce gelir)
    oradaki süreç içi testler düşüyordu; ters sırada ise bu testler sessizce
    ``ref`` ile koşuyordu (ÖLÇÜLDÜ, 23 Ara 2026). ``HRMA_NATIVE_SITE``: araçların
    içindeki ``native('fast')`` çağrıları da aynı yapıyı bulur.
    """
    from tests.cfd_native import derle
    os.environ['HRMA_NATIVE_SITE'] = derle('ref')['site']
    from ortak import native
    mod = native('ref')
    assert mod.build_info()['build'] == 'ref', mod.build_info()
    return mod
