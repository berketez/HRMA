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


# ---------------------------------------------------------------------------
# V310 C6: yük bölgesi, n ve kaldıraç girdisi
# ---------------------------------------------------------------------------
def test_yuk_bolgeleri_ve_merkezi():
    """Bileşke ağdan hesaplanır; kapalı form merkezle ve alanla uyuşur."""
    ag = {'nq': 2, 'n_rad': 2, 'n_ring': 2, 'nz_flange': 2}
    f = lambda z: cf.concentric_flange_model(                 # noqa: E731
        ES, CELIK, CELIK, 1.0, [1.0], ag, load_zone=z)[0]
    dis, bas = f('outer_faces'), f('under_head')
    assert dis.mesh_params['load_resultant_offset_m'] == pytest.approx(
        cf.load_eccentricity(ES), abs=5e-5)
    # oturma halkası: merkez cıvata ekseninde, ortalama yarıçap halka içinde
    assert bas.mesh_params['load_resultant_offset_m'] == pytest.approx(
        0.0, abs=5e-5)
    assert 0.0045 < bas.mesh_params['load_mean_radius_m'] < 0.008
    bant = f(('band', 0.055, 0.062))
    assert bant.mesh_params['load_resultant_offset_m'] < -4e-3
    for m in (dis, bas, bant):
        P = [y for y in m.loads if y.name.startswith('P0_')]
        assert len(P) == 2 and all(y.pressure < 0 for y in P)
    with pytest.raises(cf.FlangeCaseError, match='hiçbir ağ yüzü'):
        f(('band', 0.2, 0.3))
    with pytest.raises(cf.FlangeCaseError, match='load_zone'):
        f('merkez')


def test_kapali_form_n_ve_kaldirac():
    k = cf.closed_form_joint('M8', 16, 0.0415, 'steel')
    n = cf.closed_form_joint('M8', 16, 0.0415, 'steel', bearing_diameter_m=.016,
                             member_thicknesses_m=(0.0225, 0.019))
    assert k['load_introduction_factor'] == 1.0
    assert 0.2 < n['load_introduction_factor'] < 0.5
    assert n['load_share'] == pytest.approx(
        n['load_introduction_factor'] * k['load_share'])
    gercek = FlangeGeometry(16, 0.0685, 0.008, 0.009, 0.016, 0.0445, 0.0805,
                            0.0225, 0.019, 0.0053, 0.0068)
    q = cf.closed_form_joint('M8', 16, 0.0415, 'steel', geom=gercek,
                             load_offset_m=-0.00606)
    P = 1.3 * 15921.0
    assert q['bolt_force'](P)['governing'] == 'prying'
    assert q['bolt_force'](P)['bolt_force_n'] > k['bolt_force'](P)[
        'bolt_force_n']
    with pytest.raises(cf.FlangeCaseError, match='load_offset_m'):
        cf.ring_prying_input(gercek, None)


def test_yuk_bas_altindan_etkin_rijitlikler():
    """n = 1 yükünde C ve ön yük kısalması k_b ile k_m'i ayrı ayrı verir;
    baş ve somun esnediği için 3B k_b gövde değerinin altındadır."""
    Fi = 15921.0
    r = cf.flange_response(ES, CELIK, CELIK, Fi, [0.25 * Fi],
                           {'nq': 2, 'n_rad': 2, 'n_ring': 2, 'nz_flange': 2},
                           load_zone='under_head')
    k = cf.effective_stiffnesses(r)
    C = k['k_bolt_n_per_m'] / (k['k_bolt_n_per_m'] + k['k_member_n_per_m'])
    assert C == pytest.approx(r['load_share_initial'], rel=1e-9)
    govde = 200e9 * math.pi / 4 * ES.bolt_diameter ** 2 / 0.0415
    assert 0.6 * govde < k['k_bolt_n_per_m'] < govde
    # aynı ağda dış yüzden giren yük cıvataya daha az yük verir (n < 1)
    assert r['load_share_initial'] > 0.047 * 1.5
    with pytest.raises(cf.FlangeCaseError, match='under_head'):
        cf.effective_stiffnesses(dict(r, load_zone='outer_faces'))
