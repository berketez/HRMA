# -*- coding: utf-8 -*-
"""3B jet: dilim ağı, ölçüler, prob ve kanıt dosyası (olcut_plume3d.json)."""

import json
import math
import pathlib

import numpy as np
import pytest

from hrma.cfd3d import plume3d as pl
from hrma.cfd3d.mesh3d import cell_volumes, validate

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA = ROOT / 'data/cfd3d_referans/plume'
CRITERIA = json.loads((DATA / 'olcut_plume3d.json').read_text(encoding='utf-8'))
G, R, PA, TA = 1.4, 287.0, 101325.0, 293.0


def native():
    mod = pytest.importorskip('hrma_cfd_native',
                              reason='yerel çekirdek derlenmedi')
    if not hasattr(mod, 'e3'):
        pytest.skip('yerel çekirdekte e3 yok')
    return mod


@pytest.fixture(scope='module')
def sector():
    return pl.jet_sector_mesh(pl.sonic_contour(0.02), n_core=6, jet_length=2.0,
                              far_radius=2.5, upstream=0.5)


def uniform(mesh, rho, u, p):
    out = []
    for b in mesh['blocks']:
        one = np.ones(tuple(n - 1 for n in b['nodes'].shape[:3]))
        out.append(pl.conserved(rho * one, u * one, 0 * one, 0 * one, p * one, G))
    return out


def test_dilim_hacmi_silindirin_altida_biri(sector):
    jet = sum(cell_volumes(b['nodes']).sum() for b in sector['blocks']
              if b['name'].startswith('jet'))
    # Çokgen kesit: yarıçaptaki 60° yayı 6 kiriş böler.
    n = sector['meta']['n_core']
    area = 0.5 * n * math.sin(math.pi / 3.0 / n) * 0.02 ** 2
    assert jet == pytest.approx(area * sector['meta']['jet_length_m'], rel=1e-10)


def test_dilim_baglantilari_ve_eksen_blogu(sector):
    v = validate(sector)
    assert v['blocks'] == 10 and v['interface_gap_over_L'] <= 1e-12
    turned = [i for i in sector['interfaces'] if i.get('rotation_deg')]
    assert turned and all(abs(abs(i['rotation_deg']) - 60.0) < 1e-12 for i in turned)
    assert {p['name']: p['kind'] for p in sector['patches']} == {
        'inlet': 'inlet_total', 'nozzle_wall': 'slip_wall', 'lip': 'slip_wall',
        'outer_wall': 'slip_wall', 'upstream': 'farfield', 'farfield': 'farfield',
        'outlet': 'outlet_pressure'}


def test_dilimde_serbest_akim_kalintisi(sector):
    mod = native()
    limit = CRITERIA['olcutler']['P0']['sinir']
    rho = PA / (R * TA)
    a = math.sqrt(G * R * TA)
    for mach in (0.3, 2.0):
        mesh = {**sector, 'patches': [
            {**p, 'kind': 'farfield', 'params': {
                'p': PA, 'T': TA, 'u': [mach * a, 0.0, 0.0]}}
            for p in sector['patches']]}
        core = mod.e3.Euler3D(mesh, gamma=G, R=R)
        rate, _ = core.residual(uniform(mesh, rho, mach * a, PA))
        h = min(cell_volumes(b['nodes']).min() for b in mesh['blocks']) ** (1 / 3)
        scale = np.array([rho, rho * a, rho * a, rho * a, rho * a * a]) * a / h
        worst = max(np.abs(q / scale[:, None, None, None]).max() for q in rate)
        assert worst <= limit


def test_tek_kesitli_olmayan_dilim_ret():
    with pytest.raises(pl.PlumeError, match='bad_sector'):
        pl.jet_sector_mesh(pl.sonic_contour(0.02), sector=2, n_core=6)


def test_ses_alti_paralel_giris_ret(sector):
    mesh = pl.jet_sector_mesh(exit_radius=0.02, n_core=6, jet_length=1.0,
                              far_radius=2.0, upstream=0.3)
    with pytest.raises(pl.PlumeError, match='subsonic_inlet'):
        pl.set_conditions(mesh, gamma=G, R=R, p_ambient=PA, T_ambient=TA,
                          exit_state=(0.9, PA, TA))


def test_prob_olculeri_raporun_sekli():
    # TM-84521 Şekil 2: delik 4,890 mm; koni uçta 20°, gövde 1,524 mm çap.
    assert pl.PROBE['port_mm'] == CRITERIA['prob']['delik_uctan_mm'] == 4.890
    assert float(pl.probe_radius(-1e-3)) == 0.0
    r = pl.probe_radius(np.array([1.461e-3, 8.019e-3, 0.03])) * 1e3
    assert r[0] == pytest.approx(1.461 * math.tan(math.radians(20)), rel=1e-12)
    assert r[1] == r[2] == pytest.approx(0.5 * 1.524, abs=2e-3)


def test_delik_konumu_uctan_geride():
    c = CRITERIA['vakalar']['ns_m10_b100']
    assert float(pl.port_position(0.0, c['d_mm'])) == pytest.approx(0.1228, abs=1e-4)


def test_prob_agi_ekseni_prob_ucuna_kadar():
    mesh = pl.probe_mesh(pl.sonic_contour(0.02), 0.5 * 0.04)
    kinds = {p['name']: p for p in mesh['patches']}
    assert 'probe' in kinds and 'axis' in kinds
    for p in mesh['patches']:
        if p['name'] in ('probe', 'axis'):
            n = mesh['blocks'][p['block']]['nodes'][:, 0]
            r = np.hypot(n[..., 1], n[..., 2])
            assert (r.max() > 0) == (p['name'] == 'probe')
    clean = pl.probe_mesh(pl.sonic_contour(0.02), 0.5 * 0.04, with_probe=False)
    assert 'probe' not in {p['name'] for p in clean['patches']}
    assert [b['nodes'].shape[0] for b in clean['blocks']] == [
        b['nodes'].shape[0] for b in mesh['blocks']]


def test_prob_agi_hacimleri_pozitif():
    mesh = pl.probe_mesh(pl.sonic_contour(0.02), -0.2 * 0.04)
    assert min(cell_volumes(b['nodes']).min() for b in mesh['blocks']) > 0.0


def test_uclar_bilinen_dalgada():
    x = np.linspace(0.0, 4.0, 401)
    dips, peaks = pl.extrema(x, 1.0 + 0.5 * np.cos(2 * np.pi * x / 1.3),
                             prominence=0.05)
    assert [q[0] for q in dips] == pytest.approx([0.65, 1.95, 3.25], abs=1e-3)
    assert [q[0] for q in peaks] == pytest.approx([1.3, 2.6, 3.9], abs=1e-3)


def test_kucuk_dalga_uc_sayilmaz():
    x = np.linspace(0.0, 2.0, 401)
    y = 1.0 - 0.4 * x + 0.01 * np.sin(40 * x)
    assert pl.extrema(x, y, prominence=0.05) == ([], [])


def test_mach_diski_ilk_inis():
    x = np.linspace(-0.5, 3.0, 351)
    m = np.maximum(3.0 - x, 0.8)
    assert pl.mach_disk(x, m) == pytest.approx(2.0, abs=1e-9)
    assert pl.mach_disk(x, np.full_like(x, 0.5)) is None


def test_tam_genlesme_ve_ses_alti_jet_reddi():
    # β = 1 → M_j = √2 (TM-84521 Tablo 1).
    mj, dj = pl.fully_expanded(3.247, 1.0, G)
    assert mj == pytest.approx(math.sqrt(2.0), abs=2e-4) and dj > 1.0
    with pytest.raises(pl.PlumeError, match='subsonic_jet'):
        pl.fully_expanded(1.5, 1.0, G)


def test_sure_butcesi_bitince_ortalama_eksik_isaretlenir(sector):
    mod = native()
    mesh = {**sector, 'patches': [dict(p) for p in sector['patches']]}
    pl.set_conditions(mesh, gamma=G, R=R, p_ambient=PA, T_ambient=TA,
                      p0=3.247 * PA, T0=TA)
    U = pl.initial_state(mesh, gamma=G, R=R, p_ambient=PA, T_ambient=TA,
                         inside=lambda x, r: (2.5 * PA / (R * TA), 150.0, 0.0,
                                              2.5 * PA))
    r = pl.march(mod, mesh, U, gamma=G, R=R, t_end=1.0, average_from=0.5,
                 time_budget_s=0.05)
    assert r['reason'] == 'time_budget' and r['mean'] is None


# --- kanıt dosyası (kiyas.py çıktısı) ------------------------------------------------

RESULT = DATA / 'sonuc_plume3d.json'


@pytest.mark.skipif(not RESULT.exists(), reason='koşu sonucu kaydı yok')
def test_kanit_tablosu_kendi_sayilariyla_tutarli():
    rows = json.loads(RESULT.read_text(encoding='utf-8'))['tablo']
    seen = {r['olcut'] for r in rows if r['gecti'] is not None}
    assert {'P1', 'P2', 'P3', 'P3e', 'P4', 'P6', 'P7', 'P8'} <= seen
    for r in rows:
        if r['gecti'] is not None:
            assert r['gecti'] == (abs(r['deger'] - r['hedef']) <= r['sinir']), r


@pytest.mark.skipif(not RESULT.exists(), reason='koşu sonucu kaydı yok')
def test_kanit_hedefleri_deneyden_ve_prob_kaymasindan():
    rows = json.loads(RESULT.read_text(encoding='utf-8'))['tablo']
    c = CRITERIA['vakalar']
    want = {('P3e', 0.37),
            ('P3', c['ns_m10_b100']['ilk_cukur_ikinci_dibi_uc'] + 4.890 / 39.82),
            ('P6', c['ns_m15_b134']['dipler_uc'][0] + 4.890 / 42.67),
            ('P4', c['love_m10_p10']['l_mach_diski'])}
    have = [(r['olcut'], r['hedef']) for r in rows]
    for key, value in want:
        assert any(k == key and h == pytest.approx(value, abs=1e-9) for k, h in have)
