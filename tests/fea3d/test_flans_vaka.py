"""F2b — cıvatalı flanş vakası: yük dengesi, kapalı form bağı, retler.

F1/F2 ölçümü ağırdır (≈ 1 dk/vaka); burada en kaba ağla koşar. Bantlar
``docs/scofield/raw/OH/V310/montaj-titresim/OLCUT.md`` §F; sonuç JSON'u
``olcum/flans.json``. Bant TUTMAYAN kalem testte bant diye yazılmaz.
"""

import math

import numpy as np
import pytest

from hrma.fea3d import cases_flange as cf
from hrma.fea3d.assembly_modal import default_material
from hrma.fea3d.blok_aglari import FlangeGeometry

ES = FlangeGeometry(16, 0.0685, 0.008, 0.009, 0.016, 0.05505, 0.08195, 0.0225,
                    0.019, 0.0053, 0.0068)
CELIK = default_material('steel', 'flans')


def test_kapali_form_shigley_bagintisi():
    k = cf.closed_form_joint('M8', 16, 0.0415, 'steel')
    kb, km = k['k_bolt_n_per_m'], k['k_member_n_per_m']
    assert kb == pytest.approx(36.6e-6 * 200e9 / 0.0415, rel=1e-3)
    # Wileman (1991) çelik katsayıları, depo başlığındaki künye
    assert km == pytest.approx(200e9 * 0.008 * 0.78715
                               * math.exp(0.62873 * 8 / 41.5), rel=1e-6)
    assert k['load_share'] == pytest.approx(kb / (kb + km), rel=1e-12)
    assert k['separation_load_n'] == pytest.approx(
        k['preload_n'] / (1 - k['load_share']), rel=1e-12)


def test_F3_yayimlanmis_ornek():
    """SAND2008-0371 Ek C, Tablo C3 (Shigley Örnek 8-5): 5/8"-11, l = 1,0 in
    (k_b = A_t E/l = 6,78E6 lbf/in'den), 0,3125 in dökme demir (E = 16E6 psi),
    kalanı çelik (30E6 psi). Çözümleme 2: k_m = 1,741E7 lbf/in, C = 0,28."""
    psi, inch, lbfin = 6894.757, 0.0254, 175.12684
    km = cf.two_material_member_stiffness(30e6 * psi, 16e6 * psi,
                                          0.3125 * inch, inch, 0.625 * inch)
    kb = 0.226 * inch ** 2 * 30e6 * psi / inch
    assert kb / lbfin == pytest.approx(6.780e6, rel=1e-3)
    assert km / lbfin == pytest.approx(1.741e7, rel=0.05)
    assert kb / (kb + km) == pytest.approx(0.28, rel=0.05)
    print(km / lbfin, kb / (kb + km))
    with pytest.raises(cf.FlangeCaseError):
        cf.two_material_member_stiffness(1.0, 2.0, 0.1, 1.0, 1.0)


def test_yuk_merkezi():
    assert abs(cf.load_eccentricity(ES)) < 1e-3
    gercek = FlangeGeometry(16, 0.0685, 0.008, 0.009, 0.016, 0.0445, 0.0805,
                            0.0225, 0.019, 0.0053, 0.0068)
    assert cf.load_eccentricity(gercek) < -3e-3     # yük içeride → kaldıraç


def test_on_yuk_ve_servis_dengesi():
    Fi = 15921.0
    r = cf.flange_response(ES, CELIK, CELIK, Fi, [0.25 * Fi],
                           {'nq': 2, 'n_rad': 2, 'n_ring': 2, 'nz_flange': 2})
    a, b = r['steps']
    assert a['bolt_force_n'] == pytest.approx(Fi, rel=1e-6)
    assert a['contact_force_n'] == pytest.approx(Fi, rel=1e-6)
    assert abs(b['balance_rel']) <= 1e-6
    # dış yük ön yükten küçükken cıvata yükün küçük bir payını alır
    assert 0.0 < b['load_share'] < 0.25
    assert r['separation_load_n'] is None
    assert r['separation_status'] == 'sweep_does_not_reach_separation'
    assert r['label'] == cf.UNVERIFIED_LABEL
    assert np.isfinite(r['load_eccentricity_m'])


def test_retler():
    for fi, p in ((0.0, [1.0]), (1.0, []), (1.0, [-1.0])):
        with pytest.raises(cf.FlangeCaseError):
            cf.concentric_flange_model(ES, CELIK, CELIK, fi, p)
