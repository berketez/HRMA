"""Karışım kesri, CEA tablosu, karışım ölçüleri ve ``solve_chamber`` (CFD-R1)."""
import json
import pathlib
import sys

import numpy as np
import pytest

from hrma.cfd import chamber_post as cp

KOK = pathlib.Path(__file__).resolve().parents[2]
VAKA = json.loads((KOK / 'data/cfd_referans/chamber/ornek_motorlar.json').read_text(encoding='utf-8'))
sys.path.insert(0, str(KOK / 'native/cfd/tools/oda'))


def cekirdek_gerek():
    from hrma.cfd_native import available, reason
    if not available('cfd'):
        pytest.skip(f'yerel çekirdek yok: {reason("cfd")}')


@pytest.fixture(scope='module')
def tablo():
    pytest.importorskip('rocketcea')
    from hrma.cfd.cea_table import table_for
    return table_for(VAKA['liquid'], 'liquid', 50.0, 1.0 / 3.0)


# --- ölçüler ----------------------------------------------------------------
def test_karisim_verimi_iki_uc():                                               # O6
    m = np.array([2.0, 1.0, 0.5, 0.5])
    assert abs(cp.mixing_efficiency(m, np.array([0.0, 0.0, 1.0, 1.0]))) <= 1e-12
    assert abs(cp.mixing_efficiency(m, np.full(4, 0.3)) - 1.0) <= 1e-12
    assert np.isnan(cp.mixing_efficiency(m, np.zeros(4)))       # tek akım: tanımsız


def test_karisim_verimi_rupe_tanimina_esit():
    """E_m = 1 − Σ w (R − r)₊/R − Σ w (r − R)₊/(1 − R)."""
    rng = np.random.default_rng(3)
    m, Z = rng.uniform(0.1, 1, 50), rng.uniform(0, 1, 50)
    w, R = m / m.sum(), (m * Z).sum() / m.sum()
    rupe = 1 - (w * np.maximum(R - Z, 0)).sum() / R - (w * np.maximum(Z - R, 0)).sum() / (1 - R)
    assert cp.mixing_efficiency(m, Z) == pytest.approx(rupe, abs=1e-12)


def test_eleman_girisi_kutleyi_korur():
    from types import SimpleNamespace
    f = SimpleNamespace(G=np.array([0.0, 3.0, 0.0, 1.0, 4.0]), area=np.array([1.0, 1.0, 2.0, 2.0, 0.5]),
                        Zin=np.array([0.0, 0.0, 0.0, 1.0, 1.0]))
    m = f.G * f.area
    for E in (0.0, 0.4, 1.0):
        Z = cp.element_inlet(f, E)
        assert (m * Z).sum() == pytest.approx((m * f.Zin).sum(), rel=1e-14)
        assert cp.mixing_efficiency(m, Z) == pytest.approx(E, abs=1e-12)
    np.testing.assert_array_equal(cp.element_inlet(f, 0.0)[m > 0], f.Zin[m > 0])


def test_karisma_boyu_geri_dusen_egriyi_saymaz():
    z = np.arange(6.0)
    assert cp.mixing_length(z, [0, 0.96, 0.90, 0.96, 0.97, 0.98], 5.0) == 3.0
    assert cp.mixing_length(z, [0, 0.5, 0.6, 0.7, 0.8, 0.9], 5.0) is None
    assert cp.mixing_length(z, [0, 0.5, 0.96, 0.97, 0.98, 0.2], 4.0) == 2.0   # sınırdan sonrası sayılmaz


# --- CEA tablosu ------------------------------------------------------------
def test_tablo_dugumleri_tek_tek_cagriyla_bit_ayni(tablo):                      # O7
    from hrma.engines.cea_bridge import get_combustion_properties
    assert tablo.Z.size == 64
    n = 0
    for z, satir in zip(tablo.Z, tablo.data):
        if not np.isfinite(satir[0]):
            continue
        r = get_combustion_properties('rp1', 'lox', 50.0, (1 - z) / z)
        assert (r['tc_k'], r['c_star_m_s']) == (satir[0], satir[1])
        assert float(tablo.temperature(z)) == pytest.approx(satir[0], rel=1e-13)
        n += 1
    assert n >= 60


def test_tablo_ara_degeri(tablo):                                               # O7
    good = np.isfinite(tablo.data[:, 0])
    from hrma.cfd.cea_table import representable
    orta = [representable(z) for z in 0.5 * (tablo.Z[:-1] + tablo.Z[1:])[good[:-1] & good[1:]]]
    orta = [z for z in orta if np.abs(tablo.Z - z).min() > 1e-6]     # CEA'nın çözebildiği ara noktalar
    assert len(orta) > 45
    e = [abs(float(tablo.temperature(z)) / tablo.at(z)[0] - 1.0) for z in orta]
    assert max(e) <= 0.01, (max(e), orta[int(np.argmax(e))])


def test_saf_akimda_sicaklik_bos(tablo):
    assert np.isnan(tablo.temperature(0.0)) and np.isnan(tablo.temperature(1.0))
    assert tablo.at(0.0) is None and tablo.at(1.0) is None


# --- Z taşınımı -------------------------------------------------------------
def test_z_tasinimi_bessel_serisi():                                            # O4
    cekirdek_gerek()
    import skaler
    a, b = (skaler.coz(25 * n, 12 * n)[0] for n in (1, 2))
    assert b['L2'] <= 0.02 and np.log2(a['L2'] / b['L2']) >= 1.5
    assert abs(b['denge']) <= 1e-12 and b['tasma'] <= 1e-12


# --- örnek motor, uçtan uca -------------------------------------------------
@pytest.fixture(scope='module')
def sivi():
    cekirdek_gerek()
    pytest.importorskip('rocketcea')
    return cp.solve_chamber(VAKA['liquid'], 'coarse', seconds=150.0)


def test_sivi_oda_yakinsar_ve_korunur(sivi):                                    # O3, O5
    c = sivi['convergence']
    assert sivi['status'] == 'ok', c
    assert abs(c['mass_balance']) <= 1e-6 and abs(c['mixture']['balance']) <= 1e-6
    assert c['mixture']['overshoot'] <= 1e-12


def test_sivi_oda_basinci(sivi):                                                # O9
    m, s = VAKA['liquid'], sivi['summary']
    from hrma.cfd.chamber_core import ChamberGas
    g = ChamberGas.from_motor(m, 'liquid')
    debi = sum(r['mdot_kg_s'] for r in sivi['rings'])
    At = np.pi * sivi['geometry']['throat_radius_m'] ** 2
    assert s['face_pressure_bar'] * 1e5 == pytest.approx(debi * g.c_star / (0.98 * At), rel=0.05)


def test_eleman_karisimi_eta_yuzde_verilen_degerdir(sivi):
    a, b = sivi['mixing_cases']['separate'], sivi['mixing_cases']['element']
    assert abs(a['efficiency'][0]) < 0.05
    assert b['efficiency'][0] == pytest.approx(b['element_mixing'], abs=5e-3)
    assert b['throat_mixing_efficiency'] > a['throat_mixing_efficiency']
    # Z doğrusal taşınır: eleman uç durumu ayrı akımlardan tam hesaplanır
    E = b['element_mixing']
    np.testing.assert_allclose(1 - b['efficiency'], (1 - E) * (1 - a['efficiency']), atol=5e-3)


def test_sozlesme_alanlari(sivi):
    n = sivi['fields']['mixture_fraction'].shape
    assert sivi['fields']['z_nodes_m'].shape == (n[0] + 1, n[1] + 1)
    for k in ('velocity_z_m_s', 'velocity_r_m_s', 'pressure_pa', 'temperature_flow_k', 'temperature_eq_k',
              'of_ratio', 'mu_t_pa_s', 'k_turb_m2_s2', 'omega_turb_1_s'):
        assert sivi['fields'][k].shape == n, k
    s = sivi['summary']
    assert s['mixing_length_mm'] is None or s['mixing_length_mm'] > 0
    assert 0 < s['face_open_area_share'] < 1 and s['throat_mean_of'] == pytest.approx(2.0, rel=1e-9)
    assert sivi['source'] and sivi['basis'] and all('code' in w for w in sivi['warnings'])
    assert all(len(v) == 2 and all(v) for v in sivi['not_modelled'].values())      # TR ve EN


def test_tablo_bozulunca_akis_bit_ayni(sivi, monkeypatch):                      # O15
    """CEA tablosu son işlemdir: bozuk tabloyla hız ve Z alanı bit bit aynı kalır."""
    from hrma.cfd import cea_table
    asil = cea_table.CeaTable.at
    monkeypatch.setattr(cea_table.CeaTable, 'at', lambda self, z: None if asil(self, z) is None else tuple(
        2.0 * x for x in asil(self, z)))
    cea_table._cached.cache_clear()
    try:
        d = cp.solve_chamber(VAKA['liquid'], 'coarse', seconds=150.0)
    finally:
        cea_table._cached.cache_clear()
    for k in ('velocity_z_m_s', 'velocity_r_m_s', 'pressure_pa', 'mixture_fraction'):
        assert np.array_equal(d['fields'][k], sivi['fields'][k]), k
    T0, T1 = sivi['fields']['temperature_eq_k'], d['fields']['temperature_eq_k']
    assert np.nanmax(T1) == pytest.approx(2 * np.nanmax(T0))


def test_kati_motor_reddedilir():
    with pytest.raises(cp.ChamberInputError) as h:
        cp.solve_chamber({'grain': {}}, 'coarse')
    assert h.value.code == 'unsupported_motor'
