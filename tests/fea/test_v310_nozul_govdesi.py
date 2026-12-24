"""V310 H6 — yapısal FEA'nın nozulu, çizilen gövdenin KENDİ kesitidir.

G6'nın ilk hâli gaz konturunu tutup eti "eşdeğer" inceltiyordu; aynı gövdenin
bağımsız ağıyla kıyasta nozul gerilmesi −%44 … +%85 saptı. Burada köprü,
kendisiyle hiçbir kod paylaşmayan T6 çözücüsüne (``govde_t6``) karşı sınanır.
Ölçütler: docs/scofield/raw/OH/V310/bit-gerilme/OLCUT.md."""
import json
import pathlib

import numpy as np
import pytest

from hrma.export.assembly_full import size_full_motor
from hrma.fea import bridge, nozzle_wall as nw, structural_axisym as SA
from tests.fea.govde_t6 import coz, istasyon_ort, kesit

KOK = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(scope='module')
def kosu():
    """tür → (motor, köprü yanıtı, gövde çokgeni [mm]); bir kez koşar."""
    from hrma.app import app
    c, bellek = app.test_client(), {}

    def al(tur):
        if tur not in bellek:
            y = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json'
                            ).read_text('utf-8'))
            m = c.post({'solid': '/calculate_solid', 'hybrid': '/calculate'}[
                tur], json=y.get('payload', y)).get_json()
            m = m.get('motor', m) if tur == 'hybrid' else m
            k = bridge.run_structural_from_motor(
                m, axial_fix=SA.mesnet_kipi_politikasi(tur)['birincil'])
            assert k['status'] == 'ok', k.get('reason')
            p = next(q for q in size_full_motor(m, tur)['parts']
                     if q['id'] == nw.HOUSING_PARTS[tur])
            P = np.asarray(p['geometry']['profile_rz_mm'], dtype=float)
            P[:, 0] -= P[:, 0].min()
            bellek[tur] = (m, k, P)
        return bellek[tur]
    return al


TURLER = pytest.mark.parametrize('tur', ['solid', 'hybrid'])


@TURLER
def test_ag_cizilen_kesiti_tasir(kosu, tur):
    """Ağın iç ve dış yüzü = planın çokgeni (basamağın 1 mm yanı dışında)."""
    _, k, P = kosu(tur)
    g = k['refinement'].mesh
    X = np.asarray(g.nodes)[np.asarray(g.node_index_grid)] * 1000
    z = X[:, 0, 0]
    dy = np.abs(P[:, 0] - np.roll(P[:, 0], -1)) < 1e-9
    kir = np.unique(P[dy, 0])
    i = (z > 2) & (z < P[:, 0].max() - 1)
    i &= np.all(np.abs(z[:, None] - kir) > 1.0, axis=1)
    # köşe yuvarlatması ve istasyon aralığı: en büyük eğim × yarım istasyon
    assert np.count_nonzero(i) > 8
    ic, dis = kesit(P, z[i])
    assert np.allclose(X[i, 0, 1], ic, atol=0.25)
    assert np.allclose(X[i, -1, 1], dis, atol=0.25)


def _t6(k, P, **sinir):
    """Aynı kesit ve aynı yükle T6 çözümü: (sonuç, z, iç, dış) [mm]."""
    yuk = bridge.load_function(k['load_model'])
    dy = np.abs(P[:, 0] - np.roll(P[:, 0], -1)) < 1e-9
    kir = [v for v in np.unique(P[dy, 0]) if 1 < v < P[:, 0].max() - 1]
    z = np.unique(np.round(np.concatenate([
        np.linspace(0, P[:, 0].max(), 180), *([v - .25, v + .25] for v in
                                              kir)]), 6))
    ic, dis = kesit(P, z)
    mal = k['inputs']['material']
    return coz(z, ic, dis, mal.E / 1e6, mal.nu, lambda v: float(yuk(
        np.array([v / 1000]), np.array([0.0]))[0]) / 1e6, **sinir), z, ic, dis


def _kopru_ort(k):
    ix = np.asarray(k['refinement'].mesh.node_index_grid)
    return (np.asarray(k['refinement'].mesh.nodes)[ix[:, 0], 0] * 1000,
            np.asarray(k['von_mises_nodal'])[ix].mean(axis=1) / 1e6)


@TURLER
def test_cozucu_ve_yuk_bagimsiz_agla_ayni(kosu, tur):
    """Yalnız gövde (hazne yok), iki çözücüde aynı sınır: ön yüz u_z = 0,
    radyal serbest. Et ortalaması von Mises her yerde tepenin %3'ü içinde."""
    m, _, P = kosu(tur)
    k = bridge.run_structural_from_motor(m, include_chamber=False,
                                         axial_fix='on_govde')
    T, _, ic, dis = _t6(k, P, donmez=True)
    aa = k['load_model']['analytic_axial']
    # eksenel toplam = motorun gaz konturunun kapalı biçimi
    assert T['eksenel_n'] == pytest.approx(
        aa['convergent_n'] + aa['divergent_n'], rel=5e-3)
    assert T['mesnet_n'] == pytest.approx(-T['eksenel_n'], rel=1e-6)
    zk, vk = _kopru_ort(k)
    bak = np.arange(3.0, P[:, 0].max() - 3.0, 2.0)
    ayri = np.array([istasyon_ort(T, T['vm'], v, 1.5) for v in bak])
    kopru = np.interp(bak, zk, vk)
    ozet = np.round(np.column_stack([bak, ayri, kopru]), 2).tolist()
    assert np.max(np.abs(kopru - ayri)) < 0.03 * ayri.max(), ozet


@TURLER
def test_haznesiyle_birlikte_govde(kosu, tur):
    """Tam ağ ⟷ T6 (ön yüz serbest). Birleşimden 2√(r t) ötede fark tepenin
    %5'i içinde; birleşime yakın bölümde flanş halkası ağda olmadığından
    fark büyür; ekrandaki cümle onu "yaklaşık 7 MPa" diye söyler."""
    _, k, P = kosu(tur)
    T, z, ic, dis = _t6(k, P)
    zk, vk = _kopru_ort(k)
    bak = np.arange(3.0, P[:, 0].max() - 3.0, 2.0)
    ayri = np.array([istasyon_ort(T, T['vm'], v, 1.5) for v in bak])
    fark = np.abs(np.interp(bak, zk, vk) - ayri)
    uzak = bak > 2 * np.sqrt(ic[0] * (dis - ic)[0])
    assert np.max(fark[uzak]) < 0.05 * ayri.max()
    assert np.max(fark) < 7.5                          # yuvarlanınca 7
    js = (KOK / 'hrma/static/ui/i18n/i18n_ui_analiz.js').read_text('utf-8')
    assert 'about 7 MPa' in js and 'yaklaşık 7 MPa' in js


@TURLER
def test_hazne_elle_kabuk(kosu, tur):
    """Silindirin ortasında zar dengesi: σθ = p r/t, σz = N/A (elle)."""
    m, k, _ = kosu(tur)
    g, inp = k['refinement'].mesh, k['inputs']
    ix, X = np.asarray(g.node_index_grid), np.asarray(g.nodes)
    s = np.asarray(k['stress_nodal'])[ix]
    z = X[ix[:, 0], 0]
    i = int(np.argmin(np.abs(z + 0.5 * inp['chamber_extension_m'])))
    r, t, p = X[ix[i, 0], 1], inp['thickness_m'], inp['inner_pressure_pa']
    aa = k['load_model']['analytic_axial']
    N = aa['convergent_n'] + aa['divergent_n']      # gazın nozula verdiği
    A = np.pi * ((r + t) ** 2 - r ** 2)
    assert s[i, :, 2].mean() == pytest.approx(p * r / t, rel=0.02)
    assert s[i, :, 0].mean() == pytest.approx(N / A, rel=0.05)


@TURLER
def test_hukum_verilir_ve_birlesim_disarida(kosu, tur):
    _, k, _ = kosu(tur)
    h = k['meta']['hukum']
    assert h['verildi'] is True, h['geri_cekme_gerekceleri']
    kap = SA.mesnet_ayrisma_olcusu(
        k['refinement'].mesh, k['inputs']['material'],
        k['inputs']['pressure_load'], k['result'],
        SA.mesnet_kipi_politikasi(tur))
    assert kap['olculdu'] and not kap['asildi']
    a, b = k['meta']['girdiler']['nozul_cidari']['joint_band_m']
    assert a < -k['meta']['girdiler']['nozul_cidari']['blend_length_m'] < b == 0
    # bandın içindeki hiçbir düğüm hükme girmez, dışarıdaki alan silinmez
    X = np.asarray(k['refinement'].mesh.nodes)
    ic = (X[:, 0] >= a) & (X[:, 0] <= b)
    maske = np.asarray(k['result'].saint_venant_maskesi)
    assert ic.any() and not maske[ic].any() and maske[~ic].any()
    assert np.isfinite(np.asarray(k['von_mises_nodal'])[ic]).all()
    yer = h['scl_lineerlestirme']['P_L_Pb_maks_z_m']
    assert not a <= yer <= b


def test_yuk_kunyeden_yeniden_kurulur(kosu):
    """Aktarım ve denge denetimi, çözücünün yükünü künyeden aynen kurar."""
    _, k, _ = kosu('solid')
    kunye = json.loads(json.dumps(k['load_model']))
    f, g = bridge.load_function(kunye), k['inputs']['pressure_load']
    q = kunye['housing_load']
    z = np.linspace(-0.12, 0.08, 400)
    r = np.full_like(z, 0.05)
    assert np.array_equal(f(z, r), g.pressure_fn(z, r))
    # geçiş konisinde gaz yok, oturma konisinde kat sayılı p, sonra düz p
    p = f(z, r)
    assert not p[(z > -q['blend_m']) & (z < 0)].any()
    duz = bridge.load_function(dict(kunye, housing_load=None))
    rg = np.interp(z, q['gas_z_m'], q['gas_r_m'])
    i, j = (z >= 0) & (z < q['seat_end_m']), z > q['seat_end_m']
    assert np.allclose(p[i], q['seat_factor'] * duz(z[i], rg[i]))
    assert np.allclose(p[j], duz(z[j], rg[j]))
