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

    def al(tur):
        if tur not in bellek:
            y = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json').read_text())
            r = c.post(UC[tur], json=y.get('payload', y)).get_json()
            bellek[tur] = r.get('motor', r) if tur == 'hybrid' else r
        return bellek[tur]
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
    pts, t = g['nozzle_points'], g['thickness_profile_m'][-len(
        g['nozzle_points']):]
    # iç yüz gaz konturu: basınç ve eksenel kuvvet değişmez
    assert np.array_equal(g['contour'][-len(pts):], pts)
    # eşdeğer et aynı çember gerilmesini verir: p·r_gaz/t = p·r_iç/t_gövde.
    # Gövde kesiti burada bağımsız okunur (shapely ile dik doğru).
    from shapely.geometry import LineString, Polygon
    kesit = Polygon(P)
    for i in range(3, len(pts) - 3, 7):
        z = pts[i, 0] * 1000
        b = kesit.intersection(LineString([(z, 0), (z, 500)])).bounds
        assert t[i] == pytest.approx(
            (b[3] - b[1]) / 1000 * pts[i, 1] * 1000 / b[1], rel=2e-2)


@pytest.mark.parametrize('tur', ['solid', 'hybrid'])
def test_hazne_eti_motorun_ve_gecis_silindirde(motor, tur):
    g = bridge.extract_structural_inputs(motor(tur))
    k, t = g['contour'], g['thickness_profile_m']
    assert t[0] == t[1] == g['thickness_m']
    L = g['nozzle_wall']['blend_length_m']
    assert k[1, 0] == pytest.approx(-L) and k[0, 0] < k[1, 0] < 0 == k[2, 0]
    # 3:1 eğim: boy, et farkının üç katı
    assert L == pytest.approx(3 * abs(t[2] - t[1]), rel=1e-9)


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
    assert n['thickness_profile_m'].min() != pytest.approx(t)


def test_dis_kabuk_yerel_etle(motor, monkeypatch):
    """Ağın her kontur noktasındaki kabuk eti motorun kuralından."""
    m = json.loads(json.dumps(motor('liquid')))
    kat = m['structural_analysis']['chamber_structure']
    kabuk = next(k for k in kat['wall_layers'] if k['role'] == 'closeout')
    astar = next(k for k in kat['wall_layers'] if k['role'] == 'liner')
    # örnekte kabuk kullanıcının girdiği etle her yerde aynıdır
    assert kabuk['thickness_rule'] == 'uniform'
    assert np.ptp(bridge.extract_structural_inputs(m)[
        'thickness_profile_m']) < 1e-12
    kabuk['thickness_rule'] = 'local_radius'
    g = bridge.extract_structural_inputs(m)
    t = g['thickness_profile_m'] * 1000
    ot = astar['thickness_mm'] + kat['channel_depth_mm']
    r_gaz = g['nozzle_points'][:, 1].min() * 1000
    assert t.min() == pytest.approx(closeout_thickness_mm(kabuk, r_gaz + ot),
                                    rel=2e-3)
    assert t.max() <= kabuk['thickness_mm'] + 1e-9 and t.min() < 0.8 * t.max()
    assert g['offset_mode'] is None                    # kabuk dik ölçülür
