"""V310 C6 — yük giriş düzlemi (n) ve halka flanş kaldıracı (prying).

Bantlar ``docs/scofield/raw/OH/V310/montaj-fea/OLCUT.md``'de, ölçmeden önce.
3B ⟷ kapalı form sayıları aynı dizindeki ``olcum/flans_*.json``.
"""

import copy
import json
import math

import numpy as np
import pytest

from hrma.analysis import bolted_joint as bj
from hrma.analysis import part_flange_joint as pf
from tests.support.kanit import KOK, kanit_gerekli

GRIP = [0.0225, 0.019]
TEMEL = dict(size='M8', property_class='8.8', bolt_count=16,
             grip_length_mm=41.5, member_material='steel')


# ---------------------------------------------------------------------------
# n — NASA-STD-5020B Ek A.4
# ---------------------------------------------------------------------------
def test_frustum_esnekligi_sayisal_integral():
    """Kapalı form ⟷ ∫ dz/(E A(z)); iki malzemeli paket, dört dilim."""
    uye = [(0.0225, 200e9), (0.019, 70e9)]
    L, dw, dh = 0.0415, 0.016, 0.009
    for a, b in ((0.0, L), (0.003, 0.030), (0.012, 0.018), (0.021, 0.041)):
        z = np.linspace(a, b, 200_001)
        D = dw + 2 * np.minimum(z, L - z) * math.tan(math.radians(30))
        E = np.where(z <= 0.0225, 200e9, 70e9)
        y = 1 / (E * math.pi / 4 * (D ** 2 - dh ** 2))
        say = float(np.sum(0.5 * (y[1:] + y[:-1]) * np.diff(z)))
        assert bj.frustum_flexibility(a, b, L, dw, dh, uye) == pytest.approx(
            say, rel=2e-5)


def test_n_sinirlari_ve_silindirik_bolge():
    f = bj.load_introduction_factor
    # yük baş/somun altından → n = 1; ara yüzden → n = 0 (Denk. 47)
    for y in ('stiffness', 'geometric'):
        assert f(GRIP, .016, .009, loading_planes_m=(0, .0415), method=y)[
            'n_bolt'] == pytest.approx(1.0, rel=1e-12)
        assert f(GRIP, .016, .009, loading_planes_m=(.0225, .0225), method=y)[
            'n_bolt'] == 0.0
    # Denk. 58–59: A(x) sabitse iki n eşittir; koni kısa/geniş baş limitinde
    genis = f([1e-5, 1e-5], 1.0, .009)
    assert genis['n_stiffness'] == pytest.approx(genis['n_geometric'],
                                                 rel=1e-4)
    # konide orta bölge geniştir → rijitlik tabanlı n küçüktür (A.4.3)
    r = f(GRIP, .016, .009, method='envelope')
    assert r['n_stiffness'] < r['n_geometric'] == pytest.approx(0.5)
    assert (r['n_bolt'], r['n_separation']) == (r['n_geometric'],
                                                r['n_stiffness'])
    assert r['loading_planes_assumed'] and '5020B' in r['source']


def test_yay_dizisi_ile_n():
    """Denk. 38–48: dört yaylı eklem doğrudan çözülür, n = (B + C)/(BC)."""
    E, L, dw, dh = 200e9, 0.0415, .016, .009
    uye = [(t, E) for t in GRIP]
    l2, l4 = 0.006, 0.033
    k = [1 / bj.frustum_flexibility(a, b, L, dw, dh, uye)
         for a, b in ((0, l2), (l2, .0225), (.0225, l4), (l4, L))]
    kb = 1.76e8
    # düğümler 1…5 (baş … somun); yük 2 ve 4'te; cıvata 1–5
    K = np.zeros((5, 5))
    for (i, j), s in zip(((0, 1), (1, 2), (2, 3), (3, 4), (0, 4)), k + [kb]):
        K[np.ix_((i, j), (i, j))] += s * np.array([[1, -1], [-1, 1]])
    F = np.zeros(5)
    F[1], F[3] = -1.0, 1.0
    u = np.zeros(5)
    u[1:] = np.linalg.solve(K[1:, 1:], F[1:])
    pay = kb * (u[4] - u[0])
    kc = 1 / sum(1 / s for s in k)
    n = bj.load_introduction_factor(GRIP, dw, dh, loading_planes_m=(l2, l4))
    assert pay == pytest.approx(n['n_bolt'] * kb / (kb + kc), rel=1e-9)


# ---------------------------------------------------------------------------
# Kaldıraç — denge, uyum, sınırlar
# ---------------------------------------------------------------------------
HALKA = [(0.027, t, 200e9, 0.0625) for t in GRIP]
KB, KM = 176.4e6, 1421.7e6


def _q(T, Fi=15921.0, halka=HALKA, r_yuk=0.06244, **ek):
    return bj.ring_flange_prying(T, Fi, KB, KM, 16, r_yuk, 0.0685, 0.0805,
                                 halka, **ek)


def test_kaldirac_dengesi_ve_uyumu():
    """Dönen halka + cıvata yayı doğrudan çözülür (iki bilinmeyen: θ, Q)."""
    T, Fi = 20697.3, 15921.0
    q = _q(T)
    a, b = q['heel_arm_m'], q['load_offset_m']
    S = sum(rc ** 2 / (E * w * t ** 3 / 12) * 16 / (2 * math.pi * rc)
            for w, t, E, rc in HALKA)
    # θ_top = (T b − Q a) S ; a θ_top = (T + Q − B0)/kb
    M = np.array([[1.0, a * S], [a, -1 / KB]])
    v = np.array([T * b * S, (T - Fi * (1 + KB / KM)) / KB])
    teta, Q = np.linalg.solve(M, v)
    assert q['prying_force_n'] == pytest.approx(min(Q, T * b / a), rel=1e-9)
    assert q['bolt_force_n'] == pytest.approx(T + q['prying_force_n'])
    assert 0 < teta and 0 < q['prying_force_n'] <= q['rigid_limit_n']


def test_kaldirac_sinir_durumlari():
    T = 40000.0
    # rijit halka + yumuşak cıvata: Q → 0 (uç açılır); esnek halka → T b/a
    kalin = _q(T, halka=[(0.027, 0.5, 200e9, 0.0625)] * 2)
    ince = _q(T, halka=[(0.027, 0.002, 200e9, 0.0625)] * 2)
    assert kalin['prying_force_n'] == 0.0
    assert ince['prying_force_n'] == pytest.approx(ince['rigid_limit_n'],
                                                   rel=1e-3)
    # ayrılmanın çok altında uyum denklemi uç kuvvetini büyütür; statik sınır
    # (halkaya kalan moment ≥ 0) keser
    az = _q(0.25 * 15921.0)
    assert az['prying_force_n'] == az['rigid_limit_n'] == pytest.approx(
        0.25 * 15921.0 * az['load_offset_m'] / az['heel_arm_m'])
    # yük cıvata çemberinde: Q = 0; dışarıdan: model uygulanmaz
    assert _q(T, r_yuk=0.0685)['prying_force_n'] == 0.0
    dis = _q(T, r_yuk=0.070)
    assert dis['status'] == 'not_applicable' and dis['bolt_force_n'] is None
    # Q, halka kalınlığıyla azalır
    dizi = [_q(T, halka=[(0.027, t, 200e9, 0.0625)] * 2)['prying_force_n']
            for t in (0.01, 0.02, 0.03, 0.04)]
    assert all(x >= y for x, y in zip(dizi, dizi[1:])) and dizi[0] > dizi[-1]
    for kotu in ({'tension_per_bolt_n': -1.0}, {'outer_radius_m': 0.05}):
        arg = dict(tension_per_bolt_n=T, preload_n=1.0, k_bolt_n_per_m=KB,
                   k_member_n_per_m=KM, bolt_count=16, load_radius_m=0.06,
                   bolt_radius_m=0.0685, outer_radius_m=0.08, rings=HALKA)
        with pytest.raises(ValueError):
            bj.ring_flange_prying(**dict(arg, **kotu))


# ---------------------------------------------------------------------------
# BoltedJointAnalyzer / part_flange_joint seçenekleri
# ---------------------------------------------------------------------------
KALD = {'load_radius_mm': 62.44, 'bolt_radius_mm': 68.5,
        'outer_radius_mm': 80.5, 'rings': [(27.0, 22.5, 62.5),
                                           (27.0, 19.0, 62.5)]}


def test_analizor_secenekleri():
    k = dict(external_axial_load_n=16 * 15921.0)
    bos = bj.BoltedJointAnalyzer(**TEMEL).analyze(**k)
    assert 'load_path' not in bos
    assert bos['assumptions'][0].endswith('no prying action')
    n = bj.BoltedJointAnalyzer(**TEMEL, load_introduction={
        'member_thicknesses_mm': [22.5, 19.0], 'method': 'envelope',
        'bearing_diameter_mm': 16.0}).analyze(**k)
    lp = n['load_path']
    phi = n['stiffness']['joint_constant_C']
    assert phi == bos['stiffness']['joint_constant_C']
    assert lp['bolt_load_share'] == pytest.approx(0.5 * phi)
    assert lp['separation_load_share'] < lp['bolt_load_share']
    # iki hüküm de n = 1'e göre: cıvata azalır, ayrılma erkene gelir
    assert n['loads']['bolt_total_load_N'] < bos['loads']['bolt_total_load_N']
    assert n['separation']['separation_load_per_bolt_N'] < \
        bos['separation']['separation_load_per_bolt_N']
    q = bj.BoltedJointAnalyzer(**TEMEL, prying=KALD).analyze(**k)
    p = q['load_path']['prying']['nominal']
    assert p['governing'] == 'prying'
    assert q['loads']['bolt_total_load_N'] == p['bolt_force_n'] > \
        bos['loads']['bolt_total_load_N']
    assert q['safety_factors']['proof_SF_min'] < \
        bos['safety_factors']['proof_SF_min']
    assert 'heel contact' in q['assumptions'][0]
    # küçük yükte ön yük doğrusu geçer: kaldıraç hükmü değiştirmez
    az = bj.BoltedJointAnalyzer(**TEMEL, prying=KALD).analyze(
        external_axial_load_n=16 * 0.25 * 15921.0)
    assert az['load_path']['prying']['nominal']['governing'] == 'preload_line'


def test_analizor_retleri():
    with pytest.raises(ValueError, match='add up'):
        bj.BoltedJointAnalyzer(**TEMEL, load_introduction={
            'member_thicknesses_mm': [10.0, 10.0]})
    with pytest.raises(ValueError, match='unknown load_introduction'):
        bj.BoltedJointAnalyzer(**TEMEL, load_introduction={
            'member_thicknesses_mm': [22.5, 19.0], 'n': 0.3})
    with pytest.raises(ValueError, match='inside the bolt circle'):
        bj.BoltedJointAnalyzer(**TEMEL, prying=dict(
            KALD, load_radius_mm=70.0)).analyze(external_axial_load_n=1e5)
    with pytest.raises(ValueError, match='method must be'):
        bj.load_introduction_factor(GRIP, .016, .009, method='vdi')


def test_uc_boyutlu_sonucla_guvenli_yan():
    """F4: kayıtlı 3B kuvvetler; kapalı form 3B'yi KULLANMAZ (kalibrasyon
    yok), oranı 1,00…1,25 bandında kalır."""
    yol = kanit_gerekli(KOK / 'docs/scofield/raw/OH/V310/montaj-fea/olcum'
                        / 'flans.json')
    v = json.loads(yol.read_text(encoding='utf-8'))
    a = bj.BoltedJointAnalyzer(**TEMEL, load_introduction={
        'member_thicknesses_mm': [22.5, 19.0], 'bearing_diameter_mm': 16.0,
        'method': 'envelope'}, prying=KALD)
    C = a.stiffness()['joint_constant_C'] * a._lif['n_bolt']
    say = 0
    for r in v['runs']:
        if not r['case'].startswith('gercek'):
            continue
        a._prying['load_radius_mm'] = 68.5 + 1e3 * r['load_offset_m']
        for s in r['steps'][1:]:
            B = a.bolt_force_with_prying(s['external_load_n'], 15921.0, C)[
                'bolt_force_n']
            assert 1.0 <= B / s['bolt_force_n'] <= 1.25
            say += 1
    assert say >= 6


def _taban():
    from hrma.data.materials_db import get_material
    c = get_material('steel')
    return {'p_mpa': 4.0, 'sf': 2.5, 'case_yield': 250.0, 'wall': 2.0,
            'load_wall': 2.0, 'r_bore': 42.5, 'r_tube': 44.5,
            'case_allowable': 100.0, 'head_allowable': 100.0,
            'head_yield': 250.0, 'head_thickness': 9.5,
            'case_material': {'key': 'steel'}, 'case_props': c,
            'head_material': {'key': 'steel'}, 'x_fwd': 0.0, 'x_aft': 400.0}


def test_parca_flans_kaldirac_secenegi():
    b = _taban()
    bos = pf.design_joint(b, 'fwd', 'head', {})
    ayni = pf.design_joint(b, 'fwd', 'head', {'prying_model': None})
    assert bos == ayni and 'prying' not in bos
    q = pf.design_joint(copy.deepcopy(b), 'fwd', 'head',
                        {'prying_model': 'ring_compatibility'})
    p = q['prying']
    # büyük olan geçer: sabit 0,3'ün altına inilmez
    assert p['flange_factor_used'] >= pf.FLANGE_FACTOR_BOLTS
    assert p['flange_factor'] <= p['flange_factor_used'] \
        + pf.PRYING_FACTOR_TOL
    assert q['bolt_load_n'] == pytest.approx(
        q['separating_force_n'] / (1 - p['flange_factor_used']))
    kapasite = q['count'] * bj.THREAD_STRESS_AREA_MM2[q['size']]
    assert kapasite > bos['count'] * bj.THREAD_STRESS_AREA_MM2[bos['size']]
    with pytest.raises(ValueError, match='prying_model'):
        pf.design_joint(b, 'fwd', 'head', {'prying_model': 'tahmin'})


# ---------------------------------------------------------------------------
# Karar K6 — katsayılar çarpılmaz, büyüğü geçer
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('sf, pc, toplam, yoneten', [
    (4.0, 30.0, 4.0, 'user target'), (1.25, 30.0, 1.5, 'rule factor'),
    (2.5, 45.0, 2.5, 'user target')])
def test_K6_tek_katsayi(sf, pc, toplam, yoneten):
    b = dict(_taban(), p_mpa=4.5, sf=sf, case_allowable=250.0 / sf)
    y = pf.single_design_factor(b, {'chamber_pressure': pc})
    assert y['factor']['rule_factor'] == pytest.approx(45.0 / pc)
    assert y['sf'] == y['factor']['total'] == pytest.approx(toplam)
    assert y['factor']['governing'] == yoneten
    assert y['p_mpa'] == pytest.approx(pc / 10)
    assert y['case_allowable'] == pytest.approx(250.0 / toplam)
    # bağımsız iz: gerilme basınçla doğrusal → işletme basıncındaki gerçek
    # emniyet eskiden SF × 1,5, şimdi en çok (SF, 1,5) hedefinin üstünde
    d = pf.design_joint(y, 'fwd', 'head', {})
    s = d['flange']['ring_stress_mpa']
    assert 250.0 / s >= toplam * (1 - 1e-9)


def test_K6_isletme_basinci_yoksa_taban_ayni():
    b = _taban()
    y = pf.single_design_factor(b, {})
    assert y['factor']['status'] == 'not_evaluated'
    assert {k: v for k, v in y.items() if k != 'factor'} == b


def test_K6_ince_flans_ve_uygunsuz_isareti():
    b = dict(_taban(), p_mpa=4.5, sf=4.0, case_allowable=62.5,
             head_allowable=62.5)
    eski = pf.design_joint(b, 'fwd', 'head', {})
    y = pf.single_design_factor(b, {'chamber_pressure': 30.0})
    yeni = pf.design_joint(y, 'fwd', 'head', {})
    assert yeni['flange']['thickness_mm'] < eski['flange']['thickness_mm']
    # kullanıcı planı hedefi tutmuyorsa uygunsuz yazılır, sessizce geçmez
    az = pf.design_joint(y, 'fwd', 'head', {'count': 4, 'size': 'M8',
                                            'property_class': '8.8'})
    assert az['feasible'] and az['verified'] is False
