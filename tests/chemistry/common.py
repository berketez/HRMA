# tests/chemistry/common.py — yanma kimyası sınamalarının ortak yardımcıları.
"""Ölçüm ALT SÜREÇTE koşar (tests/cfd_native ile aynı kural).

``measure(cfg, module, function)``: ``tests.chemistry.<module>.<function>()``
sonucunu ``ref`` / ``debug`` / ``fast`` eklentisi yüklü alt süreçten JSON olarak
getirir. Cantera ve RocketCEA YALNIZ burada (ikinci yol) kullanılır; ürün
kodu onlara bağlı değildir.
"""
from __future__ import annotations

import functools
import json
import os
import subprocess
import sys

import pytest

from tests.cfd_native import KOK, METIN, calistir_ortami, derle

TIMEOUT = float(os.environ.get('HRMA_KIMYA_SURE', 300))     # s; ters mutasyon aracı kısaltır
BUILDS = ('ref', 'debug', 'fast')
KINETIC = ('h2o2_gri30', 'ch4o2_gri30', 'n2o_c2h4_gri30', 'n2o_c4h6_cr201543', 'rp1_wang2001',
           'ch4o2_skeletal17', 'n2o_c2h4_skeletal21')
ATM = 101325.0
RU = 8314.46261815324


@functools.lru_cache(maxsize=None)
def measure(cfg, module, function):
    site = os.environ.get('HRMA_KIMYA_SITE')     # ters mutasyon aracı: hazır (bozuk) eklenti
    info = {'site': site, 'python': sys.executable} if site else derle(cfg)
    env = calistir_ortami(info)
    code = (f'import json; from tests.chemistry import {module} as t; '
            f'print("SONUC" + json.dumps(t.{function}()))')
    s = subprocess.run([info['python'], '-c', code], capture_output=True, env=env,
                       timeout=TIMEOUT, cwd=str(KOK), **METIN)
    if s.returncode != 0:
        pytest.fail(f'{module}.{function} [{cfg}] çıkış {s.returncode}:\n'
                    f'{s.stdout[-1500:]}\n{s.stderr[-3000:]}')
    line = [x for x in s.stdout.splitlines() if x.startswith('SONUC')][-1]
    return json.loads(line[len('SONUC'):])


# --- alt süreçte koşan yardımcılar -----------------------------------------

def chemistry(name, **options):
    import hrma_cfd_native as native

    from hrma.chemistry import native_mechanism
    c = native.chem.Chemistry(native_mechanism(name))
    for k, v in options.items():
        setattr(c, k, v)
    return c


def species(c):
    return [c.species_name(i) for i in range(c.num_species)]


def weights(name):
    import numpy as np

    from hrma.chemistry import native_mechanism
    return np.array([s['weight'] for s in native_mechanism(name)['species']])


def mass_fractions(name, moles):
    """{'H2': 2, 'O2': 1} → Y."""
    import numpy as np

    from hrma.chemistry import load_mechanism
    names = [s['name'] for s in load_mechanism(name)['species']]
    Y = np.zeros(len(names))
    for s, x in moles.items():
        Y[names.index(s)] = x
    Y = Y * weights(name)
    return Y / Y.sum()


def volume_state(c, T, p, Y):
    """(ρ, e) — sabit hacim, sabit iç enerji başlangıcı."""
    R = c.gas_constant(Y)
    return p / (R * T), c.enthalpy(T, Y) - R * T


def error_name(f, *a, **k):
    try:
        f(*a, **k)
    except Exception as e:                       # noqa: BLE001 — adı ölçülüyor
        return type(e).__name__
    return 'KABUL'
