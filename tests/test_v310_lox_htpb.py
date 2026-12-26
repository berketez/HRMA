"""3.1.0 (T18): HTPB oksijenle yanınca kendi yayımlanmış gerileme bağıntısı.

3.1.0'a kadar LOX + HTPB motoru N2O/HTPB çiftiyle koşuyordu; 100 kg/m²s akıda
yayımlanmış HTPB/oksijen bağıntısından %32 hızlı. Beklentiler kaynaktan elle
kurulur: Zilliac & Karabeyoglu, AIAA 2006-4504, Tablo 2 (0,146 / 0,681;
3,8-30,2 g/cm²s) ve Sutton & Biblarz 9. baskı Eş. 16-6 (0,104 / 0,681; in/s,
lbm/in²s).
"""
import re
from pathlib import Path

import pytest

from hrma.analysis import hybrid_regression_models as hrm
from hrma.data import propellant_database as db

KOK = Path(__file__).resolve().parents[1]
A_ZK = 0.146e-3 / 10.0 ** 0.681
N_ZK = 0.681
MOTOR = dict(motor_name='T18', fuel_type='htpb', oxidizer_type='lox',
             of_ratio=2.3, chamber_pressure=30, thrust=5000, burn_time=10,
             include_plots=False)


def _coz(**ek):
    from hrma.app import app
    yanit = app.test_client().post('/calculate', json=dict(MOTOR, **ek))
    assert yanit.status_code == 200, yanit.get_data(as_text=True)[:400]
    return yanit.get_json()


def _kodlar(yanit):
    motor = yanit['motor']
    return {u['code']: u for u in motor['design_warnings']
            if isinstance(u, dict) and u.get('code')}


# --- veri --------------------------------------------------------------------

def test_cift_iki_kaynaktan_ayni_sayiyi_verir():
    cift = db.hybrid_regression_pair('htpb', 'lox')
    # Sutton & Biblarz Eş. 16-6: in/s ve lbm/(in² s) -> SI
    sutton = 0.104 * 0.0254 / (0.45359237 / 0.0254 ** 2) ** 0.681
    assert cift['n'] == N_ZK
    assert cift['a'] == pytest.approx(A_ZK, rel=1e-3)
    assert cift['a'] == pytest.approx(sutton, rel=2e-3)
    assert cift['flux_band_kg_m2_s'] == (38.0, 302.0)
    assert 'gaseous oxygen' in cift['basis']


@pytest.mark.parametrize('oks', ['lox', 'gox', 'o2', 'LOX'])
def test_oksijen_anahtarlari_ayni_cifti_okur(oks):
    assert db.hybrid_regression_pair('HTPB', oks)['a'] == 3.043e-5


@pytest.mark.parametrize('yakit', sorted(db.HYBRID_REGRESSION_COEFFICIENTS))
@pytest.mark.parametrize('oks', ['n2o', 'h2o2', 'lox', None])
def test_oteki_ikililer_yakit_satirini_okur(yakit, oks):
    if yakit in ('htpb', 'abs') and oks == 'lox':
        assert db.hybrid_regression_pair(yakit, oks)['fit_oxidizer'] == 'gox'
        return                       # kendi çifti var (abs: T18-K02)
    cift = db.hybrid_regression_pair(yakit, oks)
    assert (cift['a'], cift['n']) == tuple(
        db.HYBRID_REGRESSION_COEFFICIENTS[yakit][k] for k in 'an')
    assert cift['fit_oxidizer'] is None
    assert cift['citation'] == db.HYBRID_REGRESSION_SOURCES[yakit]['citation']


def test_bilinmeyen_yakit_sessizce_htpb_olmaz():
    with pytest.raises(KeyError):
        db.hybrid_regression_pair('sorbitol', 'lox')


def test_oteki_bagintilarin_araligi_elle_hesapla_ayni():
    """G = 100 kg/m²s = 10 g/cm²s = 0,14223 lbm/in²s."""
    ref = 0.146 * 10.0 ** 0.681
    george = 0.304 * 10.0 ** 0.527
    buyuk = 0.065 * 25.4 * (100.0 / (0.45359237 / 0.0254 ** 2)) ** 0.77
    alt, ust = db.htpb_oxygen_fit_spread_pct(100.0)
    assert ust == pytest.approx(100.0 * (george / ref - 1.0), abs=0.1)
    assert alt == pytest.approx(100.0 * (buyuk / ref - 1.0), abs=0.1)


def test_guc_yasasi_ve_bant_oksitleyiciyi_izler():
    yasa = hrm.power_law_for_fuel('htpb', oxidizer='lox')
    assert yasa.rate_m_s(100.0, 100.0, 1.0, 1.0, 1e6) * 1e3 == pytest.approx(
        0.146 * 10.0 ** 0.681, rel=1e-3)
    assert yasa.flux_band_kg_m2_s == (38.0, 302.0)
    assert hrm.power_law_for_fuel('htpb').flux_band_kg_m2_s == hrm.HTPB_TESTED_BAND
    # 280: oksijen bandının içinde, N2O bandının (32-259) dışında.
    assert hrm.tested_flux_assessment('htpb', 280.0, 100.0, 'lox')['status'] == 'ok'
    assert hrm.tested_flux_assessment('htpb', 280.0, 100.0)['status'] == 'extrapolated'
    dis = hrm.tested_flux_assessment('htpb', 350.0, 100.0, 'lox')
    assert dis['warnings'][0]['code'] == 'warn.hybrid.flux_outside_tested_band'
    assert dis['warnings'][0]['params']['hi'] == 302


# --- form tablosu ------------------------------------------------------------

def test_form_tablosu_oksijen_ciftini_tasir():
    metin = (KOK / 'hrma/templates/advanced.html').read_text(encoding='utf-8')
    bul = re.search(r'oxygen:\s*\{\s*a:\s*([0-9.e+-]+),\s*n:\s*([0-9.e+-]+)', metin)
    assert bul, 'formda HTPB/oksijen çifti yok'
    cift = db.hybrid_regression_pair('htpb', 'lox')
    assert (float(bul.group(1)), float(bul.group(2))) == (cift['a'], cift['n'])


# --- motor -------------------------------------------------------------------

def test_lox_htpb_motoru_yeni_cifti_kullanir_ve_kaynagini_soyler():
    yanit = _coz()
    kayit = yanit['data_sources']['fuel']['regression']
    assert kayit['a_si'] == 3.043e-5 and kayit['n'] == N_ZK
    assert kayit['equals_catalogue'] is True
    assert 'AIAA 2006-4504' in kayit['citation']
    kodlar = _kodlar(yanit)
    # N2O ateşlemelerinde ölçülen sapma bu motorun sayısı değil.
    assert 'warn.hybrid.htpb_coeff_bias' not in kodlar
    assert kodlar['warn.hybrid.htpb_oxygen_pair']['params']['tests'] == 16
    # Yakıt debisi ṁ_f = ρ·A_b·a·G^n: motorun boyu bu hızla tutarlı.
    tane, motor = yanit['motor']['grain_design'], yanit['motor']
    assert tane['grain_length_mm'] > 0 and motor['of_ratio'] == pytest.approx(2.3)


def test_n2o_htpb_motoru_degismez():
    kayit = _coz(oxidizer_type='n2o', of_ratio=6)['data_sources']['fuel']['regression']
    assert (kayit['a_si'], kayit['n']) == (1.876e-4, 0.347)


@pytest.mark.parametrize('a, n, kod', [
    (3.68e-5, 0.555, 'warn.hybrid.htpb_oxygen_retired_pair'),
    (1.876e-4, 0.347, 'warn.hybrid.htpb_n2o_pair_with_oxygen'),
    (5.0e-5, 0.6, 'warn.hybrid.regression_coeff_user_override')])
def test_yazilan_cift_korunur_ve_adiyla_soylenir(a, n, kod):
    yanit = _coz(regression_a=a, regression_n=n)
    kayit = yanit['data_sources']['fuel']['regression']
    assert (kayit['a_si'], kayit['n']) == (a, n)
    kodlar = _kodlar(yanit)
    assert kod in kodlar
    if kod.endswith('override'):
        return
    p = kodlar[kod]['params']
    assert (p['a_catalogue'], p['n_catalogue']) == (3.043e-5, 0.681)
    g = p['flux_kg_m2_s']
    assert p['rate_change_pct'] == pytest.approx(
        100.0 * (A_ZK * g ** N_ZK / (a * g ** n) - 1.0), abs=0.2)
    assert 'warn.hybrid.regression_coeff_user_override' not in kodlar


def test_uyari_metinleri_iki_dilde_var():
    metin = (KOK / 'hrma/static/js/i18n_common.js').read_text(encoding='utf-8')
    for kod in ('htpb_oxygen_pair', 'htpb_oxygen_retired_pair',
                'htpb_n2o_pair_with_oxygen'):
        assert metin.count(f"'warn.hybrid.{kod}':") == 2, kod
