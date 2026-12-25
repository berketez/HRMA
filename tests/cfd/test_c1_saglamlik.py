"""SK-2: şok sensörü, akı tekliği ve pozitiflik.

Ölçütler: docs/scofield/raw/OH/V310/cfd-kapilari/OLCUT.md D1-D5. Uzun koşular
``tools/c1_saglamlik_olcum.py`` ile alınır; burada tek kalıntı çağrısıyla
sınanabilenler durur.
"""
import pathlib
import sys

import numpy as np
import pytest

from hrma import cfd_native
from hrma.cfd import euler_core

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / 'tools'))
import c1_saglamlik_olcum as olcum  # noqa: E402

SINIR = 1.0e-12


@pytest.mark.parametrize('vaka', ['sok_60x12', 'sok_120x24',
                                  'izantropik_120x24'])
@pytest.mark.parametrize('esik', [None, 0.04, 0.16, 1.0e9])
def test_d2_aki_tekligi_python(vaka, esik):
    s = olcum.korunum_satiri(vaka, esik)
    assert s['python']['kutle'] < SINIR and s['python']['enerji'] < SINIR
    if vaka.startswith('sok'):
        assert (s['sensor_hucre'] == 0) == (esik == 1.0e9)


def test_d5_yuz_akisi_iki_hucrede_farkliysa_kirmizi():
    assert olcum.korunum_satiri('sok_60x12', boz=1.0e-6)['python'][
        'kutle'] > 1.0e3 * SINIR


@pytest.mark.skipif(not cfd_native.available('cfd'),
                    reason='C++ akış çekirdeği derlenmemiş')
@pytest.mark.parametrize('vaka', ['sok_60x12', 'sok_120x24'])
def test_d2_aki_tekligi_cpp(vaka):
    s = olcum.korunum_satiri(vaka, native=cfd_native.load('cfd'))
    assert s['cpp']['kutle'] < SINIR and s['cpp']['enerji'] < SINIR


def _sensor_carpani(siddet, yon=1.0):
    """Tek boyutlu basınç basamağı (sıçrama oranı ``siddet``) → en küçük çarpan."""
    ni, nj = 12, 4
    p = np.full(ni + 4, 1.0e5)
    p[8:] *= siddet
    pi = np.repeat(p[:, None], nj, axis=1)
    pj = np.repeat(np.pad(p[2:-2], 0)[None, :], nj + 4, axis=0)
    u = np.full((ni, nj), 100.0 * yon)
    phi = euler_core.shock_cell_weight(pi, pj, u, 0.0 * u)
    return 1.0 if phi is None else float(phi.min())


def test_sensor_surekli_ve_yalniz_sikismada():
    """Anahtar ikili değil: şok şiddeti artarken eğim çarpanı sıçramaz."""
    siddet = np.linspace(1.0, 1.6, 601)
    phi = np.array([_sensor_carpani(s) for s in siddet])
    assert phi[0] == 1.0 and phi[-1] == 0.0
    assert np.all(np.diff(phi) <= 1e-12) and np.max(-np.diff(phi)) < 0.02
    # Aynı basamak ters akışta genişlemedir: sensör susar.
    assert _sensor_carpani(1.6, yon=-1.0) == 1.0
    assert olcum.korunum_satiri('izantropik_120x24')['sensor_hucre'] == 0


def test_olcum_sabitleri_geri_koyar():
    once = euler_core.SHOCK_SENSOR_THRESHOLD
    with olcum.degistir(euler_core, SHOCK_SENSOR_THRESHOLD=9.0):
        assert euler_core.SHOCK_SENSOR_THRESHOLD == 9.0
    with pytest.raises(RuntimeError):
        with olcum.degistir(euler_core, SHOCK_SENSOR_THRESHOLD=9.0):
            raise RuntimeError
    assert euler_core.SHOCK_SENSOR_THRESHOLD == once
