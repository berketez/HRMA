"""A32: 2–8 nozullu demet, periyodik dilim, uzak alan, duvara sıkıştırma.

Ölçütler: docs/scofield/raw/OH/V310/demet-ag/KABUL_A32.md (D1–D8). Kalite
kapısı üretecin içindedir; geçmeyen ağ adlı ret verir, yani ağın dönmesi
D1'in kendisidir. Akış karşılaştırmaları (D4b, D4c, D7) yerel çekirdek ister:
native/cfd/tools/ag3b/euler_demet.py.
"""
import math

import numpy as np
import pytest

from hrma.cfd3d import mesh3d as m3
from hrma.cfd3d import plume_mesh as pm
from hrma.cfd3d import port_mesh as po
from hrma.cfd3d.mesh3d import MeshError
from tests.cfd3d.ortak import (DORT, KONTUR, euler_flux_tensor, freestream)
from tests.cfd3d.test_jet_ve_port_agi import DAIRE, VAGON, cokgen, yama_alani

LULE = KONTUR['liquid']
AKIM = euler_flux_tensor(2.0, (1, .35, -.2))
KISA = dict(jet_length=1.0, upstream=0.4)
KALIN = 0.0115


def blok(M, ad):
    return next(b['nodes'] for b in M['blocks'] if b['name'] == ad)


def kapi(M):
    """Kapı eşikleri burada yeniden, sayıyla denetlenir (D1)."""
    t = M['meta']['quality']
    assert max(t['growth_i'], t['growth_j']) <= 1.2
    assert max(t['growth_k'], t['growth_interface']) <= 1.5
    assert t['min_angle_deg'] >= 25.0
    return t


# ------------------------------------------------------------ D1, D3: demet


@pytest.mark.parametrize('N,aralik,dudak', [
    (2, 1.5, KALIN), (3, 1.5, KALIN), (4, 1.5, KALIN), (5, 1.5, KALIN),
    (6, 1.5, KALIN), (3, 1.3, KALIN), (3, 1.3, 0.006), (5, 1.3, 0.004)])
def test_demet_dilimi_kapidan_gecer(N, aralik, dudak):
    M = pm.cluster_mesh(LULE, N, spacing=aralik, lip_thickness=dudak,
                        periodic=True, **KISA)
    t = kapi(M)
    if aralik == 1.5:
        assert t['min_angle_deg'] >= 45.0                           # D3
    assert t['aspect_max'] <= 10.0
    assert M['meta']['far_angle_deg'] >= M['meta']['far_angle_before_deg']
    assert max(freestream(M, AKIM)[:1]) <= 1e-13                    # D7a


def test_ilk_hucre_cevre_boyunca_degisir():
    """Kök: dar ve geniş aralığa aynı ilk hücre veriliyordu."""
    M = pm.cluster_mesh(LULE, 5, lip_thickness=KALIN, periodic=True, **KISA)
    n = M['meta']['n_lip']
    ilk = []
    for ad in ('down_ring_out_0', 'down_ring_up_0', 'down_ring_in_0'):
        X = blok(M, ad)[0]
        d = np.linalg.norm(np.diff(X, axis=0), axis=-1)
        assert np.ptp(d[:n], axis=1).max() <= 1e-12       # dudak: eşit
        ilk.append(d[n])
    ilk = np.concatenate(ilk)
    assert ilk.max() / ilk.min() > 1.1
    rim = np.linalg.norm(np.diff(blok(M, 'down_ring_out_0')[0], axis=0),
                         axis=-1)[n - 1]
    assert max((ilk / rim.mean()).max(), (rim.mean() / ilk).max()) <= 1.2


def test_dis_halka_yumusatmasi_acar():
    """D3: sivri uçta satırlar dolar, dış halkanın en küçük açısı büyür."""
    M = pm.cluster_mesh(LULE, 5, lip_thickness=KALIN, periodic=True,
                        far_radius=20.0, **KISA)
    assert M['meta']['far_angle_deg'] >= 50.0
    assert M['meta']['far_angle_deg'] >= M['meta']['far_angle_before_deg'] + 5.0


@pytest.mark.parametrize('dudak', [0.0025, 0.004, 0.0079, 0.02])
def test_dudak_hucresi_duvar_hucresine_esit(dudak):
    """İnce ve kalın dudakta köşenin iki yanı eşit çözülür."""
    M = pm.plume_mesh(LULE, n_core=16, jet_length=3.0, lip_thickness=dudak,
                      check=False)
    m3.validate(M)
    ic = blok(M, 'jet_o0')[0]
    d = np.linalg.norm(ic[-1] - ic[-2], axis=-1)
    dis = blok(M, 'outer_o0')[0]
    alin = np.linalg.norm(dis[1] - dis[0], axis=-1)
    assert max(float((d / alin).max()), float((alin / d).max())) <= 1.2
    assert yama_alani(M, 'lip') == pytest.approx(
        cokgen(LULE[-1, 1] + dudak, 64) - cokgen(LULE[-1, 1], 64), rel=1e-12)


@pytest.mark.parametrize('dudak', [0.001, 0.0025])
def test_ince_dudak_kapidan_gecer(dudak):
    """CAD'deki 1–2,5 mm et: duvar hücresi dudağa iner, en-boy eşiği o oranda."""
    J = pm.plume_mesh(LULE, n_core=16, jet_length=4.0, lip_thickness=dudak)
    n, k = J['meta']['n_lip'], 0.0
    assert n == 2
    d = np.linalg.norm(np.diff(blok(J, 'jet_o0')[0], axis=0), axis=-1)[-1]
    np.testing.assert_allclose(d, dudak / n, rtol=1e-9)
    k = float(np.mean(pm.disc_section(8)['gap'])) * LULE[-1, 1] / (dudak / n)
    assert k > 1.0
    assert 10.0 < J['meta']['quality']['aspect_max'] <= 10.0 * k
    if dudak == 0.0025:
        M = pm.cluster_mesh(LULE, 5, lip_thickness=dudak, periodic=True, **KISA)
        assert kapi(M)['aspect_max'] <= 10.0 * k


# --------------------------------------------------------------- D2: uzak alan


@pytest.mark.parametrize('uzak', [10.0, 20.0])
def test_uzak_sinirda_en_boy(uzak):
    J = pm.plume_mesh(LULE, n_core=16, far_radius=uzak, lip_thickness=KALIN)
    assert J['meta']['quality']['aspect_max'] <= 10.0
    # Çıkış düzlemi düzlem kalır; çıkış yüzü jette düzlem, uzakta açılır.
    X = blok(J, 'outer_o0')[..., 0]
    assert np.ptp(X[0]) == 0.0
    assert X[-1, -1].min() > X[-1, 0].max()
    assert (np.diff(X, axis=0) > 0).all()


@pytest.mark.parametrize('N,uzak', [(3, 10.0), (5, 20.0)])
def test_demette_uzak_sinirda_en_boy(N, uzak):
    M = pm.cluster_mesh(LULE, N, far_radius=uzak, lip_thickness=KALIN,
                        periodic=True, jet_length=4.0)
    assert kapi(M)['aspect_max'] <= 10.0


# ------------------------------------------------------- D4a, D8: periyodik dilim


@pytest.mark.parametrize('N', [2, 3, 5])
def test_dilim_tam_cevrenin_sifirinci_dilimidir(N):
    kw = dict(lip_thickness=KALIN, n_core=12, check=False, **KISA)
    A, B = (pm.cluster_mesh(LULE, N, periodic=p, **kw) for p in (True, False))
    a, b = m3.validate(A), m3.validate(B)
    assert b['cells'] == N * a['cells'] and b['blocks'] == N * a['blocks']
    assert a['interface_gap_over_L'] <= 1e-12
    for x, y in zip(A['blocks'], B['blocks']):
        assert x['name'] == y['name']
        np.testing.assert_allclose(x['nodes'], y['nodes'], rtol=0,
                                   atol=1e-13 * a['length_m'])
    donen = [i for i in A['interfaces'] if i['rotation_deg']]
    assert donen and {i['rotation_deg'] for i in donen} == {360.0 / N}
    assert not [i for i in B['interfaces'] if i['rotation_deg']]
    for ad in ('inlet', 'nozzle_wall', 'lip', 'outlet', 'farfield'):
        assert N * yama_alani(A, ad) == pytest.approx(yama_alani(B, ad),
                                                      rel=1e-12)
    assert A['meta']['sector_deg'] == 360.0 / N
    assert B['meta']['sector_deg'] == 360.0


def test_bes_nozul_varsayilan_boylarda_dort_milyonun_altinda():
    """D8: tam çevre = 5 × dilim (yukarıdaki test); burada dilim kurulur."""
    M = pm.cluster_mesh(LULE, 5, lip_thickness=KALIN, periodic=True)
    kapi(M)
    assert 5 * m3.cell_count(M) <= 4_000_000


def test_taban_levhasi():
    kw = dict(lip_thickness=KALIN, n_core=12, check=False, periodic=True, **KISA)
    A, B = (pm.cluster_mesh(LULE, 4, base_plate=p, **kw) for p in (True, False))
    assert not [p for p in B['patches'] if p['name'] == 'base_plate']
    levha = [p for p in A['patches'] if p['name'] == 'base_plate']
    assert {p['kind'] for p in levha} == {'slip_wall'}
    # Levha, nozul gövdelerinin arasını ve çevresini örter; uzak halka açıktır.
    assert yama_alani(A, 'base_plate') + yama_alani(A, 'upstream') == (
        pytest.approx(yama_alani(B, 'upstream'), rel=1e-12))
    x = {round(float(blok_x), 12) for p in levha for blok_x in np.unique(
        A['blocks'][p['block']]['nodes'][0, ..., 0])}
    assert len(x) == 1                                       # düzlem levha


# ------------------------------------------------------------- D1, D6: portlar

R0, R1 = (0.5 * DORT[f'port_diameter_{k}_m'] for k in ('initial', 'final'))
PORT_BOY = dict(port_length=0.02, aft_length=0.02)


def test_dort_port_yanma_ortasi():
    M = po.port_mesh(KONTUR['hybrid4'], dict(DAIRE, port_radius=0.5 * (R0 + R1)),
                     **PORT_BOY)
    t = kapi(M)
    assert t['aspect_max'] <= 10.0 and t['min_angle_deg'] >= 45.0
    assert freestream(M, AKIM)[0] <= 1e-13


def kenar(P, eksen):
    d = np.diff(P, axis=eksen)
    return np.sqrt((d * d).sum(-1))


def test_sikistirilmis_port_kesiti():
    """D6: port yüzeyinde ve art oda cidarında ilk hücre tam istenen boy."""
    d = 5e-5
    R = float(KONTUR['hybrid4'][0, 1])
    port, dolgu, bilgi = po.circular_section(4, R0, DAIRE['ring_radius'], R, 24,
                                             first_cell=d)
    assert bilgi['wall'] == ('far',)
    for k in ('o0', 'o1', 'o2', 'o3'):
        np.testing.assert_allclose(kenar(port[k], 0)[-1], d, rtol=1e-9)
    np.testing.assert_allclose(kenar(dolgu['far'], 0)[-1], d, rtol=1e-9)
    np.testing.assert_allclose(np.hypot(*dolgu['far'][-1].T), R, rtol=1e-14)
    for P in dolgu.values():
        e = kenar(P, 0)
        assert np.maximum(e[1:] / e[:-1], e[:-1] / e[1:]).max() <= 1.2


@pytest.mark.parametrize('d', [5e-5, 2e-5])
def test_sikistirilmis_vagon_kesiti(d):
    R = float(KONTUR['hybrid4'][0, 1])
    port, dolgu, _ = po.wagon_section(6, VAGON['hub_radius'],
                                      VAGON['port_radius'], VAGON['web'], R, 16,
                                      first_cell=d)
    P = port['port']
    e = kenar(P, 0)
    np.testing.assert_allclose(e[[0, -1]], d, rtol=1e-9)     # göbek, port dışı
    yan = kenar(P, 1)
    np.testing.assert_allclose(yan[-1][[0, -1]], d, rtol=1e-9)
    assert (yan[:, [0, -1]] <= d * (1 + 1e-9)).all()
    h = kenar(dolgu['ring'], 0)
    np.testing.assert_allclose(h[-1], d, rtol=1e-9)          # oda cidarı
    for Q in (P, *dolgu.values()):
        assert pm._quad_angle(Q) >= 50.0   # göbekte 20°/9°'ye iniyordu
        for ax, esik in ((0, 1.2), (1, 1.5)):
            k = kenar(Q, ax)
            a = k.take(range(1, k.shape[ax]), ax) / k.take(
                range(k.shape[ax] - 1), ax)
            assert max(a.max(), 1.0 / a.min()) <= esik


def test_sikistirilmis_vagon_agi():
    d = 1.5e-4
    M = po.port_mesh(KONTUR['hybrid4'], VAGON, n_core=16, first_cell=d,
                     growth=1.15, port_length=0.03, aft_length=0.03)
    assert kapi(M)['aspect_max'] <= 1000.0
    assert M['meta']['first_cell_m'] == d
    assert freestream(M, AKIM)[0] <= 1e-13


# -------------------------------------------------------------- sözleşme, ret


def test_cikista_istege_bagli_sicaklik():
    """Çözücü serbest jet çıkışında geri akış için T ister (e3_mesh_io.hpp)."""
    M = pm.plume_mesh(LULE, n_core=8, jet_length=3.0, check=False,
                      lip_thickness=KALIN)
    out = [p for p in M['patches'] if p['kind'] == 'outlet_pressure']
    out[0]['params'] = {'p': 1e5, 'T': 288.0}
    m3.validate(M)
    out[0]['params'] = {'p': 1e5, 'T': -1.0}
    with pytest.raises(MeshError) as e:
        m3.validate(M)
    assert e.value.code == 'bad_patch_params'
    out[0]['params'] = {'p': 1e5, 'u': 1.0}
    with pytest.raises(MeshError):
        m3.validate(M)


@pytest.mark.parametrize('kod,f', [
    ('ports_too_coarse', lambda: po.circular_section(
        4, 0.0304, DAIRE['ring_radius'], 0.0736, 4)),
    ('bad_first_cell', lambda: po.wagon_section(
        6, 0.015, 0.055, 0.008, 0.0736, 16, first_cell=0.01)),
    ('bad_size', lambda: po.wagon_section(
        6, 0.015, 0.055, 0.008, 0.0736, 16, first_cell=-1e-5)),
    ('lip_thickness_required', lambda: pm.cluster_mesh(LULE, 5)),
    ('bad_size', lambda: pm.cluster_mesh(LULE, 5, lip_thickness=0.0)),
])
def test_adli_ret(kod, f):
    with pytest.raises(MeshError) as e:
        f()
    assert e.value.code == kod


def test_uzak_bolge_plani():
    """Üç yöndeki hücre boyu birlikte büyür; açılma eğimi sınırlıdır."""
    asagi = np.linspace(0.0, 2.0, 21)
    yan = np.linspace(-0.5, 0.0, 6)
    P = pm.FarPlan(yan, asagi, 1.0, 11.0, cross=0.9)
    assert P.down[0] == 0.0 and P.up[-1] == 0.0
    np.testing.assert_allclose(np.diff(P.down), P.dx)
    np.testing.assert_allclose(np.diff(P.up), P.dx)
    assert P.dx > 0.1                                        # jetinkinden iri
    acilma = P.down[-1] - asagi[-1]
    assert 0.0 < acilma <= pm.FLARE_SLOPE * 10.0
    r = np.linspace(1.0, 11.0, 200)
    tavan = P.limit(r)
    assert (np.diff(tavan) >= 0).all()
    # Tavandaki hücre çıkış yüzünde (açılmış) en-boy kapısının altındadır.
    w = (r - 1.0) / 10.0
    eksen = 0.1 + pm._open_up(w) * (P.dx - 0.1)
    assert (tavan * P.lean / eksen).max() <= 10.0
    # Yakın alan yeterliyse açılmaz.
    Q = pm.FarPlan(yan, asagi, 0.1, 0.3, cross=1e-3)
    assert math.isclose(Q.down[-1], asagi[-1]) and Q.lean == 1.0
