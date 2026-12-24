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


# --- V310 T6: ağ nitelik kapısı ve onarım yolu ------------------------------------

@pytest.fixture
def kutu_step(tmp_path):
    from build123d import Box
    from hrma.fea3d import cases_dome as cd
    y = tmp_path / 'kutu.step'
    cd.solid_to_step(Box(20, 20, 4), y, 'KUTU')
    return y


def test_yassi_eleman_onarilir_kapi_gevsemez(kutu_step, monkeypatch):
    """Kapı düşerse aynı ağ iyileştirilir; eşik ve öteki kapılar aynıdır."""
    pytest.importorskip('gmsh')
    from hrma.fea3d import mesh_gmsh as mg
    kur = lambda **k: mg.mesh_step_solid(                      # noqa: E731
        kutu_step, 'KUTU', h_max_m=4e-3, n_through=1, **k)
    temiz = kur()
    assert temiz.info['sliver_repairs'] == 0 and not temiz.info['healed']
    asil, say = mg._gamma, []

    def bozuk(kac):
        def g(mdl):
            say.append(1)
            q = asil(mdl)
            return np.r_[q[:-1], 0.0] if len(say) <= kac else q
        return g
    monkeypatch.setattr(mg, '_gamma', bozuk(1))
    m = kur()
    assert m.info['sliver_repairs'] == 1
    assert m.info['min_gamma'] >= mg.MIN_GAMMA == 0.05
    assert abs(m.info['volume_deviation']) < 1e-9
    say.clear()
    monkeypatch.setattr(mg, '_gamma', bozuk(99))
    with pytest.raises(mg.MeshQualityError, match='gamma'):
        kur()
    assert len(say) == 1 + mg.SLIVER_REPAIRS


def test_kisa_kenar_onarimi_kati_ve_yuzleri_korur(kutu_step):
    pytest.importorskip('gmsh')
    from hrma.fea3d import mesh_gmsh as mg
    m = mg.mesh_step_solid(kutu_step, 'KUTU', h_max_m=4e-3, n_through=1,
                           heal=True)
    assert m.info['healed'] and len(m.info['surfaces']) == 6
    assert m.info['volume_m3'] == pytest.approx(20 * 20 * 4e-9, rel=1e-9)


def test_kapi_dusunce_sirayla_denenir(kutu_step, monkeypatch):
    """İkinci deneme aynı boyutta onarımlıdır; hepsi düşerse adıyla ret."""
    from hrma.fea3d import cases_dome as cd, mesh_gmsh as mg
    asil, gor = mg.mesh_step_solid, []

    def dus(kac):
        def f(*a, h_max_m, heal, **k):
            gor.append((round(h_max_m / 4e-3, 9), heal))
            if len(gor) <= kac:
                raise mg.MeshQualityError('gamma en küçük 0.000 < 0.05')
            return asil(*a, h_max_m=h_max_m, heal=heal, **k)
        return f
    kur = lambda: cd.pressurised_mesh(                         # noqa: E731
        kutu_step, 'KUTU', wet=lambda C: C[:, 2] > 1.9e-3,
        planes={'ALT': (2, -2e-3)}, h_max_m=4e-3, n_through=1)
    monkeypatch.setattr(cd, 'mesh_step_solid', dus(1))
    m = kur()
    assert gor == [(1.0, False), (1.0, True)]
    assert m.info['healed'] and m.info['size_factor'] == 1.0
    gor.clear()
    monkeypatch.setattr(cd, 'mesh_step_solid', dus(99))
    with pytest.raises(mg.MeshQualityError):
        kur()
    assert tuple(gor) == cd.MESH_ATTEMPTS
