"""V310 / A11 — NASA-CR-158815'in kalan altı BATES koşusu ve eş tanımlı etki süresi kıyası."""
import json
import math
from pathlib import Path

import pytest

from hrma.validation import record_adapters as ra
from hrma.validation.experiment_db import validate_record

DB = Path(ra.__file__).resolve().parents[1] / 'data' / 'validation_records' / 'solid'
YENI = ('e1454', 'e1456', 'e1466', 'e1467', 'e1489', 'e1490')
KOSMAYAN = ('e1454', 'e1456')       # AN-59: raporda kuramsal T_f / c* / yanma yasası yok


def _k(kisa):
    return json.loads((DB / f'sol-nasa1979-bates-{kisa}.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('kisa', YENI)
def test_kayit_semadan_gecer_ve_kimlikleri_tutar(kisa):
    r = _k(kisa)
    assert validate_record(r) == []
    m, g = r['measured'], r['geometry']
    assert m['action_time_s'] > m['web_burn_time_s']
    # Web / web süresi = ortalama yanma hızı (tablonun ayrı sütunu)
    assert g['web_thickness_cm'] / m['web_burn_time_s'] == pytest.approx(
        m['burn_rate_at_avg_pressure_cmps'], rel=5e-3)
    if 'total_impulse_ns' in m:
        assert m['total_impulse_ns'] / (r['inputs']['propellant_mass_kg'] * 9.80665) == pytest.approx(m['isp_s'], rel=5e-3)
    # Türetilen tane, tablo K_N ve itici kütlesini geri verir
    d, o, u = (g[x] / 1000 for x in ('core_diameter_mm', 'grain_outer_diameter_mm', 'grain_length_mm'))
    s = math.pi / 4 * (o * o - d * d)
    at = math.pi / 4 * (g['throat_diameter_initial_cm'] / 100) ** 2
    assert (math.pi * d * u + 2 * s) / at == pytest.approx(g['kn_initial'], rel=2e-3)
    assert s * u * r['propellants']['propellant_density_kgpm3'] == pytest.approx(r['inputs']['propellant_mass_kg'], rel=2e-3)


def test_tutmayan_hucreler_kayda_yazilmadi():
    a = _k('e1456')
    assert 'total_impulse_ns' not in a['measured'] and 'c_star_mps' not in a['measured']
    assert 'eta_c_star' not in _k('e1467')['measured']   # raporda '100.6 ?'
    assert 'Yazılmayan alanlar' in a['notes']


@pytest.mark.parametrize('kisa', KOSMAYAN)
def test_kuramsal_verisi_olmayan_kayit_kosmaz_ve_nedenini_soyler(kisa):
    r = _k(kisa)
    assert 'flame_temperature_k' not in r['propellants'] and r['propellants']['missing_note']
    assert ra.adapt_record(r)['status'] == 'insufficient_inputs'


@pytest.mark.parametrize('kisa', [k for k in YENI if k not in KOSMAYAN])
def test_yeni_kosular_ayarsiz_kosar_isp_bandi(kisa):
    """Ön kayıt K2: Isp sapması ilk altı koşunun bandında (+%3 … +%12)."""
    a = ra.adapt_record(_k(kisa))
    assert a['status'] == 'ok'
    sapma = 100 * (a['predictions']['isp'] / a['measured_si']['isp'] - 1)
    assert 3.0 <= sapma <= 12.0


def test_etki_suresi_es_tanimla_ve_in_sample_bayragiyla():
    a = ra.adapt_record(_k('e1489'))
    assert a['predictions']['action_time'] > a['predictions']['web_burn_time']
    assert a['quantity_flags']['action_time'] == ['in_sample']
    # Kappa: %5 itki eşiği eş tanımlı değil, çapraz adla kalır.
    k = ra.adapt_record(json.loads((DB / 'sol-nakka2000-kappa-kdx002.json').read_text(encoding='utf-8')))
    assert 'action_time' not in k['predictions']
    assert ra.SOLID_CROSS_DEFINITION_TIME in k['predictions']
