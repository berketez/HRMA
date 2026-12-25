"""C10: tepe basınç üst sınırı, kısma haritasında iki düşük frekans sınırı.

Ölçütler: docs/scofield/raw/OH/V310/kararsizlik-onarim/OLCUTLER.md (Ç, G).
"""
import json
from pathlib import Path

import numpy as np
import pytest

from hrma.analysis import engine_transient as et
from hrma.analysis import throttling as th
from tests.support.kanit import kanit_gerekli
from tests.test_v36_gecici_baslatma import baslat

KANIT = (Path(__file__).resolve().parents[1]
         / 'docs/scofield/raw/OH/V310/kararsizlik-onarim')
VERI = Path('/Users/apple/HRMA-calisma/2026-12-22/veri/liquid.json')


# --- G-1, G-2: tepe basınç üst sınırı -----------------------------------------
@pytest.fixture(scope='module')
def gecikmeler():
    out = []
    for g in (0.0, 0.002, 0.010):
        r = baslat(sure=0.04 + g, ignition_delay_s=g)[1]
        out.append((r['peak_pressure_bound'], r['peak_pressure_pa'], r))
    return out


def test_g1_ust_sinir_her_gecikmede_tepenin_ustunde(gecikmeler):
    for b, tepe, _ in gecikmeler:
        assert b['total_pa'] == b['charge_pa'] + b['feed_pa'] >= tepe
    # Gecikme 0: yalnız birikim tepeyi sınırlamaz (A-9'un kökü)
    b, tepe, _ = gecikmeler[0]
    assert b['charge_pa'] < tepe


@pytest.mark.xfail(strict=True, reason='yanma süresi ve boşalma sınırda '
                   'sayılmıyor: sınır/tepe 2,3–3,8')
def test_g2_ust_sinir_dar():
    r = baslat(sure=0.05, ignition_delay_s=0.010)[1]
    assert r['peak_pressure_bound']['total_pa'] <= 2.0 * r[
        'peak_pressure_pa']


def test_ust_sinir_hukme_girer():
    def h(ust):
        return et.hard_start_assessment(
            peak_pressure_Pa=60e5, charge_pressure_Pa=20e5,
            limit_pressure_Pa=75e5, design_pressure_Pa=50e5,
            bound_pressure_Pa=ust)
    assert h(None)['verdict'] == 'ok' and h(70e5)['verdict'] == 'ok'
    assert h(80e5)['verdict'] == 'marginal'
    assert h(80e5)['peak_bound_bar'] == pytest.approx(80.0)


def test_ust_sinir_tutusmayinca_bos():
    g = et.GasModel.constant(c_star_m_s=1700.0, gamma=1.2,
                             molar_mass=22.0)
    c = et.ChamberCore(volume_m3=1e-3, throat_area_m2=1e-4, gas=g,
                       ambient_pressure_Pa=1e5)
    h = {'t_s': [0.0, 1.0], 'oxidizer_in_kg_s': [0.2, 0.1],
         'fuel_in_kg_s': [0.05, 0.1]}
    assert et.peak_pressure_bound(c, h, None, None) is None
    # Besleme payı: (0,2 + 0,1)·c*/A_t, en büyükler ayrı ayrı
    b = et.peak_pressure_bound(c, h, 0.0, 3e5)
    assert b['feed_pa'] == pytest.approx(0.3 * 1700.0 / 1e-4, rel=1e-9)


# --- Kısma haritası -------------------------------------------------------------
@pytest.fixture(scope='module')
def harita():
    if not VERI.exists():
        pytest.skip('örnek motor yanıtı yok')
    e = th.liquid_throttle_input(json.loads(VERI.read_text()), {
        'combustion_delay_s': 0.0015, 'minimum_drop_ratio': 0.15,
        'ambient_pressure_Pa': 0.0})
    return e, th.liquid_throttle(e, fractions=[1.0])


def test_iki_sinir_ve_deney_bandi_yan_yana(harita):
    e, r = harita
    v = r['low_frequency_limits']['cases']
    x = {k: z['flow_fraction'] for k, z in v.items()}
    assert (x['experiment_band_low'] < x['isothermal_chamber']
            < x['adiabatic_chamber'] < x['experiment_band_high'])
    # Haritanın kendi sınırı seçilen oda modelininkiyle aynı
    kendi = {s['name']: s for s in r['limits']}['low_frequency'][
        'flow_fraction']
    assert x['adiabatic_chamber'] == pytest.approx(kendi, rel=2e-3)
    assert r['low_frequency_limits']['product_case'] == 'isothermal_chamber'
    e2 = {**e, 'chamber_model': 'isothermal'}
    iso = {s['name']: s for s in th.liquid_throttle(
        e2, fractions=[1.0], low_frequency_band=False)['limits']}
    assert x['isothermal_chamber'] == pytest.approx(
        iso['low_frequency']['flow_fraction'], rel=2e-3)


def test_bant_kapatilabilir(harita):
    r = th.liquid_throttle(harita[0], fractions=[1.0],
                           low_frequency_band=False)
    assert 'low_frequency_limits' not in r


# --- Kanıt dosyalarıyla kilit ----------------------------------------------------
def kanit(ad):
    return json.loads(kanit_gerekli(KANIT / ad).read_text())


def test_deney_orani_kanittan():
    d = kanit('chug_tnd5303.json')
    oran = [q['deney'] / q['hesap'] for q in d['sinir']
            if q['model'] == 'saf_gecikme']
    assert len(oran) == 8
    assert min(oran) == pytest.approx(th.CHUG_EXPERIMENT_RATIO[0], abs=2e-3)
    assert max(oran) == pytest.approx(th.CHUG_EXPERIMENT_RATIO[1], abs=2e-3)
    # Emniyetsiz yönde nokta var: "sınır hep emniyetli yönde" denemez
    assert sum(v > 1.0 for v in oran) == 3


def test_damla_gecmisi_modeli_curudu():
    d = kanit('chug_tnd5303.json')
    assert d['ortanca_damla_gecmisi'] > 3.0 * d['ortanca_saf_gecikme']


@pytest.mark.parametrize('ad,sinir', [
    pytest.param('fark_t50_s', 0.015, marks=pytest.mark.xfail(
        strict=True, reason='G-3a: belgenin vana programı ölçümden 25 ms '
        'geç')),
    pytest.param('fark_t10_s', 0.030, marks=pytest.mark.xfail(
        strict=True, reason='G-3b: gaz tablosu O/F 30\'da kırpılıyor, '
        'sönen alev yok')),
    pytest.param('fark_integral', 0.15, marks=pytest.mark.xfail(
        strict=True, reason='G-3c: aynı iki kök'))])
def test_g3_rl10_kapanisi(ad, sinir):
    d = kanit('rl10_kapanis.json')['model']['program (Şek. 2.1.3), O/F ≤ 30']
    assert abs(d[ad]) <= sinir


def test_rl10_kapanisi_vana_kaymasiyla_yari_sure_tutar():
    # Kök teşhisi (ölçüt değil): program 0,03 s öne alınınca %50 anı oturur
    d = kanit('rl10_kapanis.json')['model'][
        'FSOV programı 0,03 s öne, O/F ≤ 200']
    assert abs(d['fark_t50_s']) < 0.005
    assert np.isfinite(d['integral'])
