"""V308 PARÇA-ISIL bekçileri — O-ring tabloları, oluk seçimi, conta kayıtları.

Beklenen değerler kaynağın basılı sütunlarından ya da elle hesaptan gelir;
modülün kendi çıktısından üretilmez.
"""
import math

import pytest

from hrma.analysis import part_seals as S
from hrma.data import seal_tables as T
from tests.test_v308_parca_isil_veri import (ABLATIVE_50BAR, HYBRID, LIQUID,
                                             SOLID)

SECTIONS = sorted(T.ORING_SECTIONS_IN)


# --- K12: aktarım bekçisi ---------------------------------------------------
@pytest.mark.parametrize('d', SECTIONS)
def test_min_squeeze_column_follows_from_the_other_two(d):
    """Üç tablonun da ayrı bastığı "min squeeze" = d_min − derinlik_max."""
    d_min = d - T.ORING_SECTIONS_IN[d]['tol']
    face = T.FACE_GLAND_SP125_IN[d]
    assert d_min - (face['depth'] + face['depth_tol']) == pytest.approx(
        face['min_squeeze'], abs=1e-9)
    radial = T.RADIAL_GLAND_SP125_IN[d]
    assert d_min - radial['gland'] == pytest.approx(radial['min_squeeze'],
                                                    abs=1e-9)
    parker = T.RADIAL_GLAND_PARKER_IN[d]
    assert d_min - parker['gland'][1] == pytest.approx(parker['squeeze'][0],
                                                       abs=1e-9)
    d_max = d + T.ORING_SECTIONS_IN[d]['tol']
    assert d_max - parker['gland'][0] == pytest.approx(parker['squeeze'][1],
                                                       abs=1e-9)


def test_metal_oring_rows_close_on_their_own_groove():
    """Tablo 9-6: D3 = anma çapı + 0,005 ve oluk boru çapından geniş."""
    for nominal, _od, tube, _wall, d2, d3, depth in T.METAL_ORING_SP125_IN:
        assert d3 == pytest.approx(nominal + 0.005, abs=1e-9)
        assert (d3 - d2) / 2.0 > tube > depth


def test_unit_conversions():
    assert T.inch_to_mm(0.139) == pytest.approx(3.5306, abs=1e-9)
    assert T.fahrenheit_to_kelvin(400.0) == pytest.approx(477.594, abs=1e-3)


# --- K13: sıkıştırma ve doluluk ----------------------------------------------
@pytest.mark.parametrize('d', SECTIONS)
def test_face_gland_meets_both_sources(d):
    g = S.face_gland(d)
    low, high = T.SQUEEZE_BAND_SP8119_PCT[d]['face']
    deep = (g['groove_depth_mm'] + g['groove_depth_tolerance_mm']) / 25.4
    shallow = (g['groove_depth_mm'] - g['groove_depth_tolerance_mm']) / 25.4
    assert low - 1e-6 <= 100 * (1 - deep / d) < 100 * (1 - shallow / d) \
        <= high + 1e-6
    assert d - T.ORING_SECTIONS_IN[d]['tol'] - deep >= \
        T.FACE_GLAND_SP125_IN[d]['min_squeeze'] - 1e-9
    # En kötü doluluk: en büyük halka, en sığ oluk (elle).
    d_max = d + T.ORING_SECTIONS_IN[d]['tol']
    fill = math.pi / 4 * d_max ** 2 / (shallow
                                       * T.FACE_GLAND_SP125_IN[d]['width'])
    assert g['fill_worst'] == pytest.approx(fill, rel=1e-9)
    assert fill < 1.0


def test_sp125_nominal_face_depth_leaves_the_sp8119_band():
    """Derinliğin neden SP-125'ten aynen alınmadığının kanıtı."""
    out = [d for d in SECTIONS if not (
        T.SQUEEZE_BAND_SP8119_PCT[d]['face'][0]
        <= 100 * (1 - T.FACE_GLAND_SP125_IN[d]['depth'] / d)
        <= T.SQUEEZE_BAND_SP8119_PCT[d]['face'][1])]
    assert out == [0.070, 0.210, 0.275]


@pytest.mark.parametrize('d', SECTIONS)
@pytest.mark.parametrize('bar,backups,column', [(60, 0, 'radial'),
                                                (150, 2, 'radial_backup')])
def test_radial_gland_band_and_backup_switch(d, bar, backups, column):
    """1500 psi = 103,4 bar üstünde iki yedek halka (SP-8119 Tablo V)."""
    g = S.radial_gland(d, bar * 1e5, 100e6)
    assert g['backup_rings'] == backups
    low, high = T.SQUEEZE_BAND_SP8119_PCT[d][column]
    squeeze = 100 * (1 - g['gland_depth_mm'] / 25.4 / d)
    assert low - 1e-6 <= squeeze <= high + 1e-6
    assert g['squeeze_ok'] and g['fill_worst'] < 1.0
    width = sum(T.RADIAL_GLAND_PARKER_IN[d]['width'][backups]) / 2 * 25.4
    assert g['groove_width_mm'] == pytest.approx(width)


@pytest.mark.parametrize('psi,shore', [(500, 70), (1000, 70), (1500, 80),
                                       (2500, 90)])
def test_hardness_follows_sp125_table_7_5(psi, shore):
    assert S.hardness_for(psi) == shore


def test_land_thickness_hand_value():
    """p = 6 MPa, h = 2,8 mm, σ = 100 MPa: s = 2,8·sqrt(18/100) = 1,188 mm;
    kesme payı 6·2,8/57,7 = 0,291 mm (eğilme yönetir)."""
    assert S.land_thickness_mm(6e6, 2.8, 100e6) == pytest.approx(1.18794,
                                                                 abs=1e-4)
    # Kesmenin yönettiği uç: p > 1,0 σ mertebesi.
    assert S.land_thickness_mm(400e6, 2.0, 100e6) == pytest.approx(
        400 * 2.0 / 57.7, rel=1e-9)


def test_installed_section_keeps_the_free_area():
    d, h = 3.53, 2.65
    w = S.ring_width_mm(d, h)
    assert math.pi * h * h / 4 + h * (w - h) == pytest.approx(
        math.pi * d * d / 4, rel=1e-12)
    pts = S.installed_section(10.0, 5.0, h, w)
    assert max(p[0] for p in pts) - min(p[0] for p in pts) == \
        pytest.approx(w)
    assert (min(p[1] for p in pts), max(p[1] for p in pts)) == \
        pytest.approx((5.0, 5.0 + h))


# --- Akışkan uyumu ----------------------------------------------------------
def test_compound_selection_never_claims_an_unlisted_fluid():
    lox = S.compound_for(['LOX'])
    assert lox['compound'] is None and lox['compatible'] is False
    rp1 = S.compound_for(['rp1'])
    assert rp1['compound'] == 'fluorocarbon' and rp1['compatible'] is True
    n2o = S.compound_for(['n2o'])
    assert n2o['compatible'] is None and n2o['unlisted_fluids'] == ['n2o']
    assert 'NOT verified' in n2o['basis']
    # RP-1 ile MMH'nin ortak elastomeri yok.
    assert S.compound_for(['rp1', 'mmh'])['compound'] is None


# --- Kayıtlar ----------------------------------------------------------------
def _groove(part):
    xs = [p[0] for p in part['cuts'][0]['profile_rz_mm']]
    rs = [p[1] for p in part['cuts'][0]['profile_rz_mm']]
    return min(xs), max(xs), min(rs), max(rs)


@pytest.mark.parametrize('body,kind,count', [
    (SOLID, 'solid', 2), (HYBRID, 'hybrid', 2), (LIQUID, 'liquid', 1)])
def test_rings_sit_inside_their_groove(body, kind, count):
    out = S.size_parts(body, kind)
    assert len(out['parts']) == count
    for part in out['parts']:
        x0, x1, r0, r1 = _groove(part)
        box = part['bbox_mm']
        radial = part['cuts'][0]['type'] == 'radial'
        eps = 1e-9
        assert x0 - eps <= box['x_mm'][0] and box['x_mm'][1] <= x1 + eps
        assert r0 - eps <= box['r_mm'][0]
        # Radyal halka boşluğu geçip deliğe değer; yüz halkası olukta kalır.
        assert (box['r_mm'][1] > r1) if radial else \
            (box['r_mm'][1] <= r1 + eps)


def test_solid_seals_leave_the_chamber_volume_alone():
    """Ön oluk x < 0'da; arka oluk L'den sonra ve giriş astarının dışında."""
    from hrma.analysis import part_insulation as I
    out = {p['id']: p for p in S.size_parts(SOLID, 'solid')['parts']}
    assert out['S13-1']['bbox_mm']['x_mm'][1] < 0.0
    assert out['S13-2']['bbox_mm']['x_mm'][0] > 464.0
    liner = next(p for p in I.size_parts(SOLID, 'solid')['parts']
                 if p['id'] == 'S08b')
    x0, _x1, r0, _r1 = _groove(out['S13-2'])
    at_groove = max(r for x, r in liner['geometry']['profile_rz_mm']
                    if x >= x0 - 1.0)
    assert at_groove < r0


def test_hybrid_aft_seal_clears_the_entry_liner_pocket():
    from hrma.analysis import part_insulation as I
    liner = I.size_parts(HYBRID, 'hybrid')['parts'][0]
    aft = next(p for p in S.size_parts(HYBRID, 'hybrid')['parts']
               if p['id'] == 'H13-2')
    assert _groove(aft)[2] - liner['bbox_mm']['r_mm'][1] >= 3.0


def test_face_seal_stays_inside_the_bolt_holes():
    """M8 orta geçme delik 9,0 mm (ISO 273); daire yarıçapı 76,615 mm."""
    checks = S.size_parts(HYBRID, 'hybrid')['checks']
    for pid in ('H13-1', 'H13-2'):
        row = checks[pid]
        assert row['seal_diameter_mm'] / 2 + row['groove_width_mm'] \
            <= 76.61511675946919 - 4.5 + 1e-9


def test_ablative_head_seal_is_outside_the_liner():
    """Bugünkü motorda (birleşim, astarın dışındaki kabuğa göre) oluk
    astarın dış yüzünün dışındadır."""
    from hrma.analysis import part_ablative as A
    from hrma.app import app
    from tests.test_v310_ablatif_cad import MOTOR
    y = app.test_client().post('/calculate_liquid',
                               json=MOTOR['metan_2k5']).get_json()
    liner = next(p for p in A.size_parts(y, 'liquid')['parts']
                 if p['id'] == 'L09-1')
    ring = next(p for p in S.size_parts(y, 'liquid')['parts']
                if p['id'] == 'L15-1')
    assert ring['bbox_mm']['r_mm'][0] > liner['bbox_mm']['r_mm'][1]


def test_ablative_seal_refused_when_the_joint_is_sized_on_the_gas_bore():
    """Kayıtlı (3.1.0 öncesi) yanıtın birleşimi gaz çapına göredir; kabuk
    artık astarın dışında olduğundan conta sığmaz ve adıyla reddedilir."""
    sonuc = S.size_parts(ABLATIVE_50BAR, 'liquid')
    assert not [p for p in sonuc['parts'] if p['id'] == 'L15-1']
    ret = next(n for n in sonuc['not_modelled'] if n['id'] == 'L15-1')
    assert ret['reason_code'] == 'fit_failed'


def test_lox_dome_gets_a_metal_ring_when_the_dome_is_known():
    """Kubbe yoksa eksik parça ADIYLA; varsa SP-125 Tablo 9-6 metal halka."""
    alone = S.size_parts(LIQUID, 'liquid')
    missing = next(n for n in alone['not_modelled'] if n['id'] == 'L15-2')
    assert any('L02' in m for m in missing['missing_inputs'])
    dome = {'id': 'L02', 'geometry': {'profile_rz_mm': [
        [-60.0, 0.0], [-30.0, 0.0], [-30.0, 45.0], [-20.0, 45.0],
        [-20.0, 52.0], [-60.0, 52.0]]},
        'bbox_mm': {'x_mm': [-60.0, -20.0], 'r_mm': [0.0, 52.0]}}
    out = S.size_parts(LIQUID, 'liquid', {'L02': dome})
    ring = next(p for p in out['parts'] if p['id'] == 'L15-2')
    # 90 mm açıklık + 2 x 2,59 mm oluk = 95,2 mm -> 4 inç satırı (0,094 boru).
    assert ring['dims']['section_diameter_mm']['value'] == pytest.approx(
        0.094 * 25.4)
    assert ring['dims']['groove_depth_mm']['value'] == pytest.approx(
        0.075 * 25.4)
    assert out['checks']['L15-2']['compound'] is None


def test_temperature_and_pressure_limits_are_enforced():
    ok = S.service_check(320.0, 5e6, 'elastomer')
    assert ok['temperature_ok'] and ok['pressure_ok']
    assert S.service_check(500.0, 5e6, 'elastomer')['temperature_ok'] is False
    assert S.service_check(90.0, 5e6, 'elastomer')['temperature_ok'] is False
    assert S.service_check(90.0, 5e6, 'metal')['temperature_ok'] is True
    assert S.service_check(300.0, 25e6, 'elastomer')['pressure_ok'] is False


def test_context_rim_is_used_for_the_radial_seal():
    """Kapak kaydı deliğe giren bir çevre yüzü taşıyorsa oluk oradadır."""
    plug = {'id': 'S02', 'geometry': {'profile_rz_mm': [
        [-20.0, 0.0], [0.0, 0.0], [0.0, 42.45], [-20.0, 42.45]]},
        'bbox_mm': {'x_mm': [-20.0, 0.0], 'r_mm': [0.0, 42.45]}}
    out = S.size_parts(SOLID, 'solid', {'S02': plug})
    ring = next(p for p in out['parts'] if p['id'] == 'S13-1')
    assert sum(ring['bbox_mm']['x_mm']) / 2 == pytest.approx(-10.0)
    # 20 mm yüz, 0,275 inç kesite yeter (14,43 mm); küçüğü seçilmez.
    assert ring['dims']['section_diameter_mm']['value'] == pytest.approx(
        0.275 * 25.4)
