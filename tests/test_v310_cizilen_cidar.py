"""V310 G6 — FEA'nın nozul cidarı CAD planının çizdiği gövdedir.

Ölçütler: docs/scofield/raw/OH/V310/son-gerilme/OLCUT.md (N1–N3, K1).
"""
import json
import pathlib

import numpy as np
import pytest

from hrma.analysis.closeout_wall import closeout_thickness_mm
from hrma.export.assembly_full import size_full_motor
from hrma.fea import bridge, nozzle_wall as nw

KOK = pathlib.Path(__file__).resolve().parents[1]
UC = {'solid': '/calculate_solid', 'hybrid': '/calculate',
      'liquid': '/calculate_liquid'}


@pytest.fixture(scope='module')
def motor():
    from hrma.app import app
    c, bellek = app.test_client(), {}

    def al(tur, **ek):
        anahtar = (tur, *sorted(ek.items()))
        if anahtar not in bellek:
            y = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json').read_text())
            r = c.post(UC[tur], json=dict(y.get('payload', y), **ek)).get_json()
            bellek[anahtar] = r.get('motor', r) if tur == 'hybrid' else r
        return bellek[anahtar]
    return al


def _govde(motor, tur):
    p = next(q for q in size_full_motor(motor(tur), tur)['parts']
             if q['id'] == nw.HOUSING_PARTS[tur])
    P = np.asarray(p['geometry']['profile_rz_mm'])
    P[:, 0] -= P[:, 0].min()
    return p, P


@pytest.mark.parametrize('tur', ['solid', 'hybrid'])
def test_nozul_eti_planin_govdesinden(motor, tur):
    g = bridge.extract_structural_inputs(motor(tur))
    p, P = _govde(motor, tur)
    n = g['nozzle_wall']
    assert n['source'] == 'assembly_plan' and n['part'] == p['id']
    assert n['wall_m'] == p['dims']['wall_thickness_mm']['value'] / 1000
    # H6 (24 Ara): iç yüz ve et gövdenin kendi kesitidir (G6'nın ilk hâli gaz
    # konturu + eşdeğer etti; ayrı ağla kıyas: fea/test_v310_nozul_govdesi).
    # Gövde kesiti burada bağımsız okunur (shapely ile dik doğru).
    i0 = int(np.flatnonzero(g['contour'][:, 0] >= 0.0)[0])
    pts, t = g['contour'][i0:], g['thickness_profile_m'][i0:]
    from shapely.geometry import LineString, Polygon
    kesit = Polygon(P)
    dusey = np.abs(P[:, 0] - np.roll(P[:, 0], -1)) < 1e-9
    for i in range(3, len(pts) - 3, 7):
        z = pts[i, 0] * 1000
        if np.min(np.abs(P[dusey, 0] - z)) < 0.5:       # basamağın üstü
            continue
        b = kesit.intersection(LineString([(z, 0), (z, 500)])).bounds
        assert pts[i, 1] * 1000 == pytest.approx(b[1], abs=1e-3)
        assert t[i] * 1000 == pytest.approx(b[3] - b[1], abs=1e-3)


@pytest.mark.parametrize('tur', ['solid', 'hybrid'])
def test_hazne_eti_motorun_ve_gecis_silindirde(motor, tur):
    g = bridge.extract_structural_inputs(motor(tur))
    k, t = g['contour'], g['thickness_profile_m']
    L = g['nozzle_wall']['blend_length_m']
    once = k[:, 0] <= -L + 1e-12
    assert np.all(t[once] == g['thickness_m'])
    r_h = g['nozzle_points'][0, 1]
    assert np.allclose(k[once, 1], r_h, rtol=0, atol=1e-12)
    # 3:1 eğim: boy, et ve yarıçap farkının büyüğünün üç katı
    j = int(np.flatnonzero(k[:, 0] >= 0.0)[0])
    assert k[j, 0] == 0.0
    assert L == pytest.approx(3 * max(abs(t[j] - g['thickness_m']),
                                      abs(k[j, 1] - r_h)), rel=1e-9)


def test_kunye_ekrana_yeten_sayilari_tasir(motor):
    k = bridge.extract_structural_inputs(motor('hybrid'))['_basis'][
        'nozul_cidari']
    json.dumps(k)                                      # dizi taşımaz
    assert {'wall_m', 'part', 'source', 'thermal_wall_m'} <= set(k)
    js = (KOK / 'hrma/static/ui/i18n/i18n_ui_analiz.js').read_text('utf-8')
    for a in ('ui.az.yap.nozulGovde', 'ui.az.yap.nozulTek'):
        assert js.count(f'"{a}":') == 2


def test_plan_okunamazsa_eski_tek_et_ve_neden(motor, monkeypatch):
    def yok(*a, **k):
        raise ValueError('housing_not_drawn')
    monkeypatch.setattr(nw, '_housing', yok)
    g = bridge.extract_structural_inputs(motor('hybrid'))
    assert g['thickness_profile_m'] is None and g['nozzle_wall'] is None
    assert g['_basis']['nozul_cidari'] == {
        'unresolved': 'housing_not_sized:ValueError'}


def test_isil_hesap_nozulun_tek_parca_cizimini_kullanir(motor):
    from hrma.export.cad_visualization import nozzle_wall_profile
    m = motor('solid')
    t = nozzle_wall_profile(m['motor_geometry'], unit='m')['wall']
    n = bridge.extract_structural_inputs(m, include_chamber=False)
    assert n['nozzle_wall']['thermal_wall_m'] == t
    # T27: tek parça çizimin eti, montajın çizdiği gövdenin etidir; ısıl ve
    # yapısal analiz aynı sayıyı taşır (eskiden 3,00 ⟷ 7,50 mm).
    assert n['nozzle_wall']['wall_m'] == pytest.approx(t, rel=1e-12)


def _kabuk(m):
    kat = m['structural_analysis']['chamber_structure']
    return kat, next(k for k in kat['wall_layers'] if k['role'] == 'closeout')


def test_dis_kabuk_yerel_etle(motor):
    """Ağın her kontur noktasındaki kabuk eti motorun kuralından."""
    # kullanıcı kabuk etini girerse kabuk her yerde o ettedir
    m = motor('liquid', closeout_thickness=3.5)
    assert _kabuk(m)[1]['thickness_rule'] == 'uniform'
    assert _kabuk(m)[1]['thickness_mm'] == pytest.approx(3.5)
    assert np.ptp(bridge.extract_structural_inputs(m)[
        'thickness_profile_m']) < 1e-12
    # girmezse HRMA boyutlandırır: et yerel yarıçapla değişir (örnek böyledir)
    m = motor('liquid')
    kat, kabuk = _kabuk(m)
    astar = next(k for k in kat['wall_layers'] if k['role'] == 'liner')
    assert kabuk['thickness_rule'] == 'local_radius'
    g = bridge.extract_structural_inputs(m)
    t = g['thickness_profile_m'] * 1000
    ot = astar['thickness_mm'] + kat['channel_depth_mm']
    r_gaz = g['nozzle_points'][:, 1].min() * 1000
    assert t.min() == pytest.approx(closeout_thickness_mm(kabuk, r_gaz + ot),
                                    rel=2e-3)
    assert t.max() <= kabuk['thickness_mm'] + 1e-9 and t.min() < 0.8 * t.max()
    assert g['offset_mode'] is None                    # kabuk dik ölçülür
