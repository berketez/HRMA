"""V310 H6 — kubbe vakası: çizilen boru ve malzeme, dış kaynak dibi yarıçapı.

Kök (24 Ara 2026): 1,5 mm yarıçap İÇ kenara da veriliyordu; orada boru yalnız
0,1·t çıkar ve OCC süreci düşürüyordu (çıkış 139). Ayrıca kart, baş
malzemesi kararından (79f41d104) sonra eski malzemeyi okuyordu."""
import json
import math
import pathlib

import numpy as np
import pytest

pytest.importorskip('build123d')
KOK = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def vaka():
    from hrma.app import app
    from hrma.export.assembly_full import size_full_motor
    from hrma.fea3d import cases_dome as cd
    y = json.loads((KOK / 'tests/ui/veri/govde_liquid.json').read_text())
    r = app.test_client().post('/calculate_liquid', json=y.get(
        'payload', y)).get_json()
    plan = {p['id']: p for p in size_full_motor(r, 'liquid')['parts']}
    return cd, *cd.dome_case_from_engine(r), plan


def test_vaka_cizilen_parcadan(vaka):
    """Kartın eti, malzemesi ve ağzı planın L02 ve L04 parçalarınınkidir."""
    _, case, _, plan = vaka
    boru = np.asarray(plan['L04-ox-1']['geometry']['profile_rz_mm']) / 1000
    x = boru[:, 0].max()                             # kubbe ucu
    uc = boru[boru[:, 0] == x][:, 1]
    assert (case.port_bore_m / 2, case.port_od_m / 2) == pytest.approx(
        (uc.min(), uc.max()), abs=1e-6)
    assert case.material.source.split(':')[1] == plan['L02']['material'][
        'key'] == plan['L04-ox-1']['material']['key']
    # daralan borunun cidar ortası: delik ⟷ dış yüz ayrımı
    ox, r = np.transpose(case.pipe_mid)
    for u, v in boru:
        orta = np.interp(u, ox, r)
        kes = boru[boru[:, 0] == u][:, 1]
        assert kes.min() < orta < kes.max()


def test_dis_dip_yaricapi_tutar(vaka, tmp_path):
    """Yarıçap OCC'de tutar; eklenen hacim elle integralle aynıdır."""
    from build123d import import_step
    cd, case, models, _ = vaka
    r = cd.WELD_TOE_RADIUS_MM
    a, b = (import_step(cd.write_dome_step(
        case, models, tmp_path / f'{ad}.step', fillet_mm=q)).solids()[0]
        for ad, q in (('keskin', None), ('dip', r)))
    assert b.is_valid and len(b.faces()) == len(a.faces()) + 1
    # yay ile iki yüz arasındaki kesit: r²(cot(β/2) − (π − β)/2); β boru ile
    # kubbe dış yüzü arasındaki açı. Ağırlık merkezi köşeye yakın: çevre
    # borunun dış yarıçapında alınır (≤ %5).
    fi = np.radians(np.linspace(0.5, 179.5, 180))
    top = 0.0
    for f in fi:
        dis, boy = cd.weld_toe(case, math.degrees(f), r * 1e-3)
        beta = 2 * math.atan2(r * 1e-3, boy)
        assert 0 < dis <= boy
        alan = r * r * (1 / math.tan(beta / 2) - (math.pi - beta) / 2)
        top += alan * case.port_od_m / 2 * 1000 * (fi[1] - fi[0])
    assert b.volume - a.volume == pytest.approx(top, rel=0.12)


def test_yerel_siklastirma_varsayilani_degistirmez(vaka):
    """``refine`` verilmezse ağ kurucusu eski yoldadır (imza varsayılanı)."""
    import inspect
    from hrma.fea3d.mesh_gmsh import mesh_step_solid
    assert inspect.signature(mesh_step_solid).parameters[
        'refine'].default is None
    cd, case, _, _ = vaka
    P = cd.toe_points(case, 1.5e-3)
    assert P.shape == (362, 3) and np.all(P[:, 2] >= -1e-12)
    # her nokta kubbenin dış yüzünün üstünde
    x, _ = cd._dis_yuz_x(case, np.hypot(P[:, 1], P[:, 2]))
    assert np.allclose(P[:, 0], x, atol=1e-9)
