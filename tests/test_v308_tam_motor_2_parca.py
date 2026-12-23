"""ÖH V310 TAM-MOTOR-2 — parça hesapları (OCC'siz).

Ölçütler: ``docs/scofield/raw/OH/V310/tam-motor-2/kabul_olcutleri.md`` (koddan
önce). Beklentiler elle yazılan ikinci yoldan, kaynağın sınır değerinden ya da
çözücünün yayımladığı sayıdan gelir; modülün kendi çıktısı beklenti değildir.
Bu dosya docs/ kanıtını OKUMAZ.
"""

import copy
import math

import pytest

from hrma.analysis import (part_ablative as pa, part_igniter as pg,
                           part_injector_gallery as gal,
                           part_injector_plate as pp, part_mount as pm,
                           part_retention as pr)
from hrma.analysis.part_manifold import INTERPROPELLANT_METAL_MM, Body
from hrma.export import assembly_full as af
from tests.test_v308_parca_kafa_veri import HYBRID, LIQUID


@pytest.fixture(scope='module')
def sivi():
    """Örnek sıvı yanıtı (ürünün örnek projesi)."""
    from tests.test_cad_plan_v2 import _Yanitlar
    return _Yanitlar()['liquid']


@pytest.fixture(scope='module')
def plaka(sivi):
    return pp.design_plate(Body(sivi, 'liquid', {'parts': []}))


# --- L01 iç yakıt galerisi --------------------------------------------------
def _noktalar(y, devre):
    """Havşa düzlemindeki delik merkezleri ``(y, z, havşa yarıçapı)``."""
    out = []
    for h in y['rings']:
        if h['circuit'] != devre:
            continue
        r = h['ring_r_mm'] + y['bore_axial_mm'] * math.tan(
            math.radians(h['incline_deg']))
        for i in range(h['n']):
            a = math.radians(h['phase_deg'] + 360.0 * i / h['n'])
            out.append((r * math.cos(a), r * math.sin(a), 0.75 * h['d_mm']))
    return out


def test_galeri_her_yakit_orifisini_ortar(plaka):
    """G2: her yakıt havşası bütünüyle bir galerinin içindedir."""
    y = plaka['gallery']
    N = _noktalar(y, 'fuel')
    assert len(N) == 100
    for a, b, rh in N:
        r = math.hypot(a, b)
        assert any(lo <= r - rh and r + rh <= hi for lo, hi in y['grooves'])
    # Galeriler dıştan içe zincirlidir: her ara duvarda geçit vardır.
    assert len(y['passages']) == len(y['grooves']) - 1
    assert all(p['n'] >= 1 and p['d_mm'] > 0.0 for p in y['passages'])


def test_iticiler_arasi_metal_kaynagin_sinirinda(plaka):
    """G3: oksitleyici deliği ⟷ galeri ve geçit ≥ 2,54 mm; kaba kuvvetle
    (geçit = eksenden çıkan doğru parçası)."""
    y = plaka['gallery']
    en = math.inf
    for a, b, rh in _noktalar(y, 'oxidizer'):
        r = math.hypot(a, b)
        for lo, hi in y['grooves']:
            en = min(en, max(lo - r, r - hi) - rh)
        for (lo, _h), (_l, hi), p in zip(y['grooves'], y['grooves'][1:],
                                         y['passages']):
            for i in range(p['n']):
                f = math.radians(p['phase_deg'] + 360.0 * i / p['n'])
                c, s = math.cos(f), math.sin(f)
                boy = min(max(a * c + b * s, hi), lo)
                en = min(en, math.hypot(a - boy * c, b - boy * s) - rh
                         - p['d_mm'] / 2.0)
    assert en >= INTERPROPELLANT_METAL_MM - 1e-9
    assert y['min_metal_mm'] == pytest.approx(en, abs=1e-6)


def test_galeri_agi_elle_ikinci_yol(sivi, plaka):
    """G4: geçit kaybı süreklilik + 1,5 hız yükü + Haaland ile elde yeniden;
    debi sapması sqrt(dP) yasasından; sınır %5."""
    y = plaka['gallery']
    c = sivi['injection_system']['injector_design_detail']['fuel_circuit']
    m, dP = c['mdot_kg_s'], c['delta_p_bar'] * 1e5
    rho = m / (c['manifold']['velocity_m_s'] * math.pi / 4
               * (c['manifold']['d_mm'] * 1e-3) ** 2)
    mu = sivi['detailed_feed_system']['valve_feedline']['fuel_line'][
        'viscosity_Pa_s']
    sira = sorted(((h['ring_r_mm'] + y['bore_axial_mm'] * math.tan(
        math.radians(h['incline_deg'])), h['n']) for h in y['rings']
        if h['circuit'] == 'fuel'), reverse=True)

    def surtunme(v, D, L):
        Re = rho * v * D / mu
        f = (-1.8 * math.log10(6.9 / Re + (3.2e-6 / D / 3.7) ** 1.11)) ** -2
        return f * L / D * 0.5 * rho * v * v
    kayip, en = 0.0, 0.0
    for (lo, _h), (li, hi), p in zip(y['grooves'], y['grooves'][1:],
                                     y['passages']):
        ic = m * sum(n for r, n in sira if r < lo) / 100
        d = p['d_mm'] * 1e-3
        v = ic / p['n'] / (rho * math.pi / 4 * d * d)
        kayip += 1.5 * 0.5 * rho * v * v + surtunme(v, d, (lo - hi) * 1e-3)
        w, h = (hi - li) * 1e-3, y['void_mm'] * 1e-3
        v2 = ic / (2 * p['n']) / (rho * w * h)
        kayip += 0.5 * rho * v2 * v2 + surtunme(
            v2, 2 * w * h / (w + h), math.pi * (li + hi) / 2 * 1e-3 / p['n'])
        en = max(en, kayip)
    ag = y['network']
    assert ag['max_loss_fraction'] * dP == pytest.approx(en, rel=1e-6)
    assert ag['max_flow_deviation'] == pytest.approx(
        1.0 - math.sqrt(1.0 - en / dP), rel=1e-6)
    assert ag['max_flow_deviation'] <= 0.05


def test_galeri_katmani_dayanima_sayilmaz(plaka):
    """G5: SF, galerinin ALTINDA kalan dolu etle hesaplanır."""
    dolu = plaka['thickness_mm'] - plaka['layer_mm']
    for v in plaka['cases'].values():
        assert v['safety_factor'] == pytest.approx(
            v['target'] * (dolu / v['required_mm']) ** 2, rel=1e-12)
        assert v['safety_factor'] >= v['target']


def test_kapatma_halkasi_serit_formulu():
    """Basit mesnetli şerit: M = p w²/8, sigma = 6 M/t²."""
    p, w, S = 7e6, 8.0, 124e6
    t = gal.cover_required_mm(p, w, S)
    assert 6.0 * (p * (w * 1e-3) ** 2 / 8.0) / (t * 1e-3) ** 2 == \
        pytest.approx(S, rel=1e-12)


def test_sigmayan_galeri_adli_neden(sivi):
    """Eleman sayısı yüze göre çoksa galeri uydurulmaz: neden denetimde, tam
    motorda adlı eksik parça; galerisiz plaka kapatma halkası taşımaz."""
    d = copy.deepcopy(sivi)
    det = d['injection_system']['injector_design_detail']
    for c in ('ox_circuit', 'fuel_circuit'):
        det[c]['n_orifices'] = 160
        det[c]['orifice_d_mm'] *= math.sqrt(100 / 160)
    r = pp.size_parts(d, 'liquid', {'parts': []})
    k = r['checks']['L01_fuel_gallery']
    assert k['ok'] is None and k['reason_code'] == 'fit_failed'
    assert {p['id'] for p in r['parts']} == {'L01'}
    m = af.size_full_motor(d, 'liquid')
    n = {q['id']: q for q in m['not_modelled']}['L01-fuel-gallery']
    assert n['reason_code'] == 'fit_failed' and k['reason'] in n['reason']


def test_viskozite_yoksa_galeri_hesaplanmaz():
    """Kapalı-başarısız: sürtünme girdisi yoksa galeri adlı eksik."""
    d = copy.deepcopy(LIQUID)
    d.pop('detailed_feed_system', None)
    k = pp.design_plate(Body(d, 'liquid', {'parts': []}))
    assert k['gallery'] is None
    assert k['gallery_missing'].fields == list(gal.VISCOSITY_FIELDS) or \
        tuple(k['gallery_missing'].fields) == gal.VISCOSITY_FIELDS


# --- L13 bağlantı flanşı ----------------------------------------------------
def test_baglanti_istegi_aci_uydurmaz():
    assert af.mount_request() == {'engine_mount': 'fixed_mount'}
    assert af.mount_request({'gimbal_range': 6}) == {
        'gimbal_range': 6, 'engine_mount': 'gimbal_2axis'}
    # Gimbal seçilip açısı verilmezse parça eksik girdiyle durur.
    m = af.mount_request({'engine_mount': 'gimbal_2axis'})
    assert 'gimbal_range' not in m
    with pytest.raises(ValueError):
        af.mount_request({'gimbal_angle': 6})


def test_kacik_agzin_erisimi():
    """Eksenden kaçık giriş ağzı kendi ekseninde yazılıdır."""
    p = {'bbox_mm': {'r_mm': [10.0, 20.0]},
         'geometry': {'placement': [{'origin_mm': [-5.0, 3.0, 4.0],
                                     'axis': [1, 0, 0]}]}}
    assert pm.port_reach_mm(p) == pytest.approx(25.0)
    assert pm.port_reach_mm({'bbox_mm': {'r_mm': [0, 7.0]},
                             'geometry': {}}) == 7.0


# --- H15 ateşleyici ---------------------------------------------------------
def test_egik_yan_agiz_siniri():
    """Pay, 90 dereceye giderken et farkı − iz yarısına yaklaşır; kısa et
    farkında hiçbir açı yetmez."""
    v, aci = pg.slanted_mount_margin_mm(44.0, 57.0, 67.5, 51.6, 45.0, 28.7)
    assert v == pytest.approx(13.0 - 0.5 * (45.0 + 28.7), abs=0.1)
    assert v < 0.0 and aci > 85.0
    # Serbest cidar varsa dik yerleşimin kendi payı bulunur (θ = 0).
    v, aci = pg.slanted_mount_margin_mm(44.0, 57.0, 0.0, 100.0, 45.0, 28.7)
    assert v >= 100.0 - 36.85 - 1e-9


def test_uzunluk_siniri_hacmi_korur():
    b = Body(HYBRID, 'hybrid', {'parts': []})
    a = pg.design_pyrotechnic(b, 5.0, 215e6)
    k = pg.design_pyrotechnic(b, 5.0, 215e6,
                              max_length_mm=0.5 * a['basket_length_mm'])
    V = [q['basket_id_mm'] ** 2 * q['basket_length_mm'] for q in (a, k)]
    assert V[0] == pytest.approx(V[1], rel=1e-12)
    assert k['basket_length_mm'] == 0.5 * a['basket_length_mm']


# --- Ablatif kabuk ----------------------------------------------------------
def test_astar_dis_yuzleri_takilabilir():
    """Boğaz silindir; yakınsak kesim ondan dar değil ve öne daralmaz;
    ıraksak kesim arkaya daralmaz."""
    g, b, c = pa.filled_outer((
        [(0., 90.), (10., 80.), (20., 70.)],
        [(20., 78.), (30., 70.), (40., 79.)],
        [(40., 76.), (50., 74.), (60., 95.)]))
    assert [r for _x, r in b] == [79.0, 79.0]
    assert [r for _x, r in g] == [90.0, 80.0, 79.0]
    assert [r for _x, r in c] == [76.0, 76.0, 95.0]


def test_iraksak_basinc_izentropik():
    """A/A* = 1: kritik oran; büyük oranda düşer (elle Mach'tan)."""
    g = 1.22
    assert pa._static_pressure_ratio(1.0, g) == pytest.approx(
        (2 / (g + 1)) ** (g / (g - 1)))
    p = pa._static_pressure_ratio(4.0, g)
    M = math.sqrt(((1 / p) ** ((g - 1) / g) - 1) * 2 / (g - 1))
    alan = (1 / M) * ((2 / (g + 1)) * (1 + (g - 1) / 2 * M * M)) ** (
        (g + 1) / (2 * (g - 1)))
    assert M > 1.0 and alan == pytest.approx(4.0, rel=1e-6)


# --- Eksenel tutma ----------------------------------------------------------
def _halka(pid, x0, x1, r0, r1, **k):
    return dict({'id': pid, 'name': pid.lower().replace('-', '_'),
                 'group': 'g', 'role': 'thermal', 'class': 'thermal',
                 'dims': {}, 'declared': [], 'material': {'key': 'steel'},
                 'geometry': {'kind': 'revolve', 'profile_axes': ['x', 'r'],
                              'profile_rz_mm': [[x0, r0], [x1, r0], [x1, r1],
                                                [x0, r1]]},
                 'bbox_mm': {'x_mm': [x0, x1], 'r_mm': [r0, r1]}}, **k)


def test_yapisma_yuzu_silindirdir():
    A = pr.bond_area_mm2(_halka('S06', 10., 60., 30., 35.),
                         _halka('S07', 0., 100., 35., 40.))
    assert A == pytest.approx(2 * math.pi * 35.0 * 50.0, rel=1e-9)
    # Yalnız alın alına değen parçada yapışma yüzü yoktur.
    assert pr.bond_record(_halka('S06', 10., 60., 30., 35.),
                          _halka('S07', 60., 100., 30., 35.)) is None


def test_yapistirma_emniyeti_uydurulmaz():
    b = pr.bond_record(_halka('S06', 10., 60., 30., 35.),
                       _halka('S07', 0., 100., 35., 40.))
    assert b['safety_factor'] is None and b['status'] == 'not_evaluated'
    assert b['missing_inputs'] == ['bond_shear_strength_mpa',
                                   'axial_acceleration_g']
    assert b['max_gap_mm'] == pytest.approx(0.762)


def test_plan_parcalari_degismez():
    p = [_halka('S06', 10., 60., 30., 35.), _halka('S07', 0., 100., 35., 40.)]
    once = copy.deepcopy(p)
    yeni, _d = pr.hold_axially(p, 'solid')
    assert p == once
    assert yeni[0]['retention'][0]['to'] == 'S07'
