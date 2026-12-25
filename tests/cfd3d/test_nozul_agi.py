"""Nozul ağı: kabul ölçütleri K1–K9 (native/cfd/tools/ag3b/KABUL.md)."""
import math

import numpy as np
import pytest

from hrma.cfd3d import mesh3d as m3
from hrma.cfd3d import nozzle_mesh as nm
from hrma.cfd3d import quality as q
from hrma.cfd3d.mesh3d import MeshError
from tests.cfd3d.ortak import (KONTUR, MOTORLAR, euler_flux_tensor, freestream,
                               node_set, polyhedral_volume, revolved_volume)


def kontura_uzaklik(P, c):
    """(x, r) noktalarının çokgene en kısa uzaklığı."""
    a, b = c[:-1], c[1:]
    d = b - a
    t = np.clip(np.einsum('pqa,qa->pq', P[:, None] - a, d)
                / np.einsum('qa,qa->q', d, d), 0, 1)
    return np.linalg.norm(P[:, None] - (a + t[..., None] * d), axis=-1).min(1)


# ------------------------------------------------------- tam doğrulama

@pytest.mark.parametrize('motor', MOTORLAR)
@pytest.mark.parametrize('kw', [
    {}, {'first_cell': 2e-5}, {'wall_normal': 0.0, 'core_fraction': 0.55}],
    ids=['es_boyutlu', 'sikistirilmis', 'duzlem_istasyon'])
def test_nozul_degismez_kalite_kontur(motor, kw):
    c = KONTUR[motor]
    duzlem_kati = motor == 'solid' and kw.get('wall_normal') == 0.0
    M = nm.nozzle_mesh(c, n_core=24, check=False, **kw)
    v = m3.validate(M)                                       # K1, K3
    assert v['interface_gap_m'] == 0.0                       # K2 bit-aynı
    if duzlem_kati:
        # Yakınsak eğim 57,5°: düzlem istasyonda açı 90 − 57,5°. Adlı ret.
        with pytest.raises(MeshError) as e:
            q.gate(M)
        assert e.value.code == 'quality_min_angle'
    else:
        q.gate(M, clustered='first_cell' in kw)              # K7a, c, d
        assert M['meta']['quality']['turn_cross_deg'] <= 3 * 90 / 24    # K7f
    # K5: duvar düğümleri konturda, boğaz bit-eşit
    W = np.concatenate([m3.face_nodes(M['blocks'][p['block']], p['face'])
                        .reshape(-1, 3) for p in M['patches']
                        if p['name'] == 'wall'])
    r = np.hypot(W[:, 1], W[:, 2])
    assert kontura_uzaklik(np.stack([W[:, 0], r], 1), c).max() <= 1e-9
    assert M['meta']['r_throat_m'] == c[:, 1].min()
    # K7e: ilk hücre
    if 'first_cell' in kw:
        X = M['blocks'][1]['nodes']
        R = np.hypot(X[..., 1], X[..., 2])
        d = R[:, -1] - R[:, -2]
        assert np.abs(d / kw['first_cell'] - 1).max() <= 1e-9
    # K8
    for mach in (0.0, 0.3, 2.0):
        hucre, sinir = freestream(M, euler_flux_tensor(mach, (1, .35, -.2)))
        assert hucre <= 1e-13 and sinir <= 1e-13


@pytest.mark.parametrize('n_core', [8, 24, 64])
def test_cekirdek_cizgisi_eksende_kirilmaz(n_core):
    """K7f ağ inceldikçe de tutar: dönme n_core ile küçülür."""
    x = np.linspace(0, .1, 3)
    M = nm.duct_mesh(x, np.full(3, .05), n_core=n_core)
    t = q.report(M)['total']
    assert t['turn_cross_deg'] <= 3 * 90 / n_core


@pytest.mark.parametrize('motor', MOTORLAR)
def test_k6_bakisim_bit_aynisi(motor):
    M = nm.nozzle_mesh(KONTUR[motor], n_core=12, first_cell=5e-5, check=False)
    P = node_set(M)
    assert np.array_equal(P, node_set(M, lambda p: p * [1, 1, -1]))
    assert np.array_equal(P, node_set(M, lambda p: m3.rotate_x(p, 90)))


@pytest.mark.parametrize('N', [2, 3, 4, 6, 8])
def test_periyodik_sektor(N):
    M = nm.nozzle_mesh(KONTUR['liquid'], n_core=20, sector=N)
    rot = [i for i in M['interfaces'] if i['rotation_deg']]
    assert rot and all(i['rotation_deg'] == 360 / N for i in rot)
    full = nm.nozzle_mesh(KONTUR['liquid'], n_core=20,
                          core_fraction=M['meta']['core_fraction'])
    if N in (2, 4):                    # dilim 90°: aynı çokgen
        assert m3.mesh_volume(M) * N == pytest.approx(m3.mesh_volume(full),
                                                      rel=1e-12)
    for mach in (0.0, 2.0):
        # Eğik akım periyodik yüzde dönmelidir; hücre kapanışı yine geçerli.
        assert freestream(M, euler_flux_tensor(mach, (1, .3, .2)))[0] <= 1e-13


def test_sektor_bir_tam_cevredir():
    M = nm.nozzle_mesh(KONTUR['liquid'], n_core=8, sector=1, check=False)
    m3.validate(M)
    assert not any(i['rotation_deg'] for i in M['interfaces'])


# ------------------------------------------------------- K4: hacim

def duct(x, r, n):
    return nm.duct_mesh(np.asarray(x), np.asarray(r), n_core=n)


def mertebe(err):
    err = np.abs(err)
    return np.log2(err[:-1] / err[1:])


@pytest.mark.parametrize('cisim', ['silindir', 'koni'])
def test_k4_silindir_ve_koni(cisim):
    L, r0, r1 = 0.3, 0.05, (0.05 if cisim == 'silindir' else 0.02)
    exact = math.pi * L / 3 * (r0 * r0 + r0 * r1 + r1 * r1)
    err = []
    for n in (8, 16, 32, 64):
        x = np.linspace(0, L, n + 1)
        r = r0 + (r1 - r0) * x / L
        M = duct(x, r, n)
        m3.validate(M)
        V = m3.mesh_volume(M)
        assert V == pytest.approx(polyhedral_volume(x, r, 4 * n), rel=1e-12)
        err.append(V / exact - 1)
    p = mertebe(np.array(err))
    assert (np.abs(p - 2.0) <= 0.1).all(), (err, p)


@pytest.mark.parametrize('motor', MOTORLAR)
def test_k4_hrma_konturu(motor):
    c = KONTUR[motor]
    exact = revolved_volume(c)
    err = []
    for n in (8, 16, 32, 64):
        # Orantılı inceltme: büyüme de her ×2'de karekök alır.
        h = nm.resolve_sizes(c, n)
        x, r, _ = nm.axial_stations(c, growth=nm.GROWTH_AXIAL ** (8 / n), **h)
        M = duct(x, r, n)
        V = m3.mesh_volume(M)
        assert V == pytest.approx(polyhedral_volume(x, r, 4 * n), rel=1e-12)
        err.append(V / exact - 1)
    p = mertebe(np.array(err))
    assert (np.abs(p - 2.0) <= 0.1).all(), (err, p)


@pytest.mark.parametrize('motor', MOTORLAR)
def test_2b_kahinle_ayni_istasyonda_hacim(motor):
    """2B çekirdeğin AxisymGrid'i (2π'li tam dönel) ⟷ 3B: aynı duvar
    istasyonlarında oran çevre çokgeninin alan oranıdır, başka fark yok."""
    from hrma.cfd.grid_axisym import build_grid_from_wall
    c, n = KONTUR[motor], 24
    x, r, _ = nm.axial_stations(c, **nm.resolve_sizes(c, n))
    V2 = build_grid_from_wall(x, r, 12).volume.sum()
    V3 = m3.mesh_volume(duct(x, r, n))
    m = 4 * n
    assert V3 / V2 == pytest.approx(math.sin(2 * math.pi / m) * m
                                    / (2 * math.pi), rel=1e-12)


# ------------------------------------------------------- bir boyutlu aralık

def test_graded_uc_hucreler_ve_oran():
    L = np.array([1.0, 0.4, 2.5])
    s, g = nm.graded(40, L, 1e-3, 0.03)
    d = np.diff(s, axis=-1)
    np.testing.assert_allclose(d[:, 0], 1e-3, rtol=1e-12)
    np.testing.assert_allclose(d[:, -1], 0.03, rtol=1e-9)
    oran = np.maximum(d[:, 1:] / d[:, :-1], d[:, :-1] / d[:, 1:])
    assert (oran.max(1) <= np.exp(np.abs(g)) * (1 + 1e-9)).all()
    assert np.array_equal(s[:, -1], L)


def test_smooth_layers_duzgun_aile():
    """Uç hücreler tam; boy sürekli değişince düğümler de sürekli değişir."""
    L = np.linspace(0.2, 2.0, 400)
    s, g = nm.smooth_layers(12, L, 0.03, 0.05)
    d = np.diff(s, axis=-1)
    np.testing.assert_allclose(d[:, 0], 0.03, rtol=1e-12)
    np.testing.assert_allclose(d[:, -1], 0.05, rtol=1e-9)
    oran = np.abs(np.log(d[:, 1:] / d[:, :-1])).max(1)
    assert (oran <= g + 1e-9).all()
    basamak = np.abs(np.diff(s, axis=0)).max()
    assert basamak <= 1.5 * (L[1] - L[0])


def test_graded_tek_yonlu_ve_ret():
    s, _ = nm.smooth_layers(10, 1.0, 0.02)
    d = np.diff(s)
    assert d[0] == pytest.approx(0.02, rel=1e-9)
    np.testing.assert_allclose(d[1:] / d[:-1], d[1] / d[0], rtol=1e-6)
    with pytest.raises(MeshError) as e:
        nm.graded(2, 1.0, 1e-9, 1e-9)
    assert e.value.code == 'bad_spacing'


def test_koseden_uc_blok_120_derece():
    """Çekirdek köşesi: kenar yarıçapla 60° (dilim açısından bağımsız)."""
    for wedge in (math.pi / 3, math.pi / 2, 2 * math.pi / 3):
        half, e = wedge / 2, 1e-6
        r1, r0 = (nm.kite_side(half - a, half, 0.5) for a in (0.0, e))
        assert math.degrees(math.atan2(r1, (r1 - r0) / e)) == pytest.approx(
            60.0, abs=1e-3)


# ------------------------------------------------------- K9: bozuk girdi

C = KONTUR['liquid']
BOZUK = [
    ('bad_contour', dict(contour=[[0, 1], [1, 1]])),
    ('bad_contour', dict(contour='kontur')),
    ('bad_contour', dict(contour=C[::-1])),
    ('bad_contour', dict(contour=np.where(C == C[3, 1], np.nan, C))),
    ('bad_contour', dict(contour=C * [1, -1])),
    ('contour_without_throat', dict(contour=C[:20])),
    ('bad_cell_count', dict(n_core=7)),
    ('bad_cell_count', dict(n_core=2)),
    ('bad_cell_count', dict(n_core=True)),
    ('bad_cell_count', dict(n_core=16.0)),
    ('bad_core_fraction', dict(core_fraction=1.2)),
    ('bad_first_cell', dict(first_cell=-1e-5)),
    ('bad_first_cell', dict(first_cell=float('nan'))),
    ('bad_first_cell', dict(first_cell=0.05)),
    ('bad_sector', dict(sector=0)),
    ('bad_sector', dict(sector=2.5)),
    ('bad_spacing', dict(h_throat=-1.0)),
    ('bad_wall_normal', dict(wall_normal=1.5)),
    ('quality_growth', dict(core_fraction=0.75)),
    ('bad_spacing', dict(core_fraction=0.85)),
    ('quality_aspect', dict(first_cell=5e-7)),
]


@pytest.mark.parametrize('kod,kw', BOZUK, ids=[f'{i}_{k}' for i, (k, _)
                                               in enumerate(BOZUK)])
def test_bozuk_girdi_adli_ret(kod, kw):
    kw = dict(kw)
    kontur = kw.pop('contour', C)
    with pytest.raises(MeshError) as e:
        nm.nozzle_mesh(kontur, **dict({'n_core': 16}, **kw))
    assert e.value.code == kod


def test_yanittan_kontur():
    pts = C.tolist()
    for box in ({'nozzle_contour': {'points': pts}},
                {'motor': {'nozzle_contour': {'points': pts}}}):
        assert np.array_equal(nm.contour_from_response(box), C)
    with pytest.raises(MeshError) as e:
        nm.contour_from_response({'motor': {}})
    assert e.value.code == 'missing_contour'


def test_duvara_dik_ilk_hucre_konide():
    """Koni (duvar doğru): bildirilen kalınlık düğümden ölçülenle aynı."""
    x = np.linspace(0, .1, 21)
    r = .05 - .4 * x
    for s in (None, np.full(21, -.004)):
        if s is not None:
            s[[0, -1]] = 0.0
        M = nm.duct_mesh(x, r, n_core=8, first_cell=1e-4, shift=s)
        X = M['blocks'][1]['nodes'][:, -2, 4]
        R = np.hypot(X[:, 1], X[:, 2])
        d = (.05 - .4 * X[:, 0] - R) / math.hypot(1, .4)
        assert M['meta']['first_cell_normal_m'] == pytest.approx(
            [d.min(), d.max()], rel=1e-6)


def test_weld_kapali_dilimde_bit_ayni():
    x = np.linspace(0, .1, 4)
    M = nm.duct_mesh(x, np.full(4, .05), n_core=8, sector=3)
    ic = [i for i in M['interfaces'] if not i['rotation_deg']]
    for i in ic:
        A, B = m3.interface_nodes(M, i)
        assert np.array_equal(A, B)
