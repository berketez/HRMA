"""HTPB/N₂O gerileme çiftinin ürüne bağlanması (3.1.0, karar K1).

Karar: 0,132·G^0,555 -> 0,417·G^0,347 (mm/s, G g/cm²·s). Bu dosya sayının
değil BAĞLAMANIN bekçisidir: her yüzey aynı çifti taşıyor mu, bildirim yönü
doğru mu, eski çifti taşıyan proje ne görüyor, ABS ne görüyor. Beklenen
sayılar LİTERAL yazılıdır ya da kayıtlardan yeniden ölçülür; ürün sabitinden
türetilmez.
"""

import contextlib
import io
import re
import statistics
import sys
from pathlib import Path

import pytest

from hrma.data.propellant_database import (
    HTPB_RETIRED_REGRESSION_PAIR, HYBRID_REGRESSION_COEFFICIENTS)

pytestmark = pytest.mark.filterwarnings('ignore')

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / 'hrma' / 'static' / 'js'
ADVANCED = ROOT / 'hrma' / 'templates' / 'advanced.html'
TOOL = ROOT / 'tools' / 'hibrit_dogruluk'

NEW_A, NEW_N = 1.876e-4, 0.347
OLD_A, OLD_N = 3.68e-5, 0.555

BIAS = 'warn.hybrid.htpb_coeff_bias'
RETIRED = 'warn.hybrid.htpb_retired_pair'
SECONDARY = 'warn.hybrid.regression_coeff_secondary_source'
ABS_RETIRED = 'warn.hybrid.abs_retired_pair'
OVERRIDE = 'warn.hybrid.regression_coeff_user_override'


def _engine(**kw):
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    args = dict(thrust=1000, burn_time=10, of_ratio=6.5,
                chamber_pressure=20.0, fuel_type='htpb', oxidizer_type='n2o')
    args.update(kw)
    with contextlib.redirect_stdout(io.StringIO()):
        return HybridRocketEngine(**args)


def _record(engine, code):
    found = [w for w in engine.design_warnings if w.get('code') == code]
    assert len(found) <= 1, found
    return found[0] if found else None


# --- 1. Tek çift, her yüzeyde ------------------------------------------------

def test_catalogue_pair_is_the_published_curve():
    row = HYBRID_REGRESSION_COEFFICIENTS['htpb']
    assert (row['a'], row['n']) == (NEW_A, NEW_N)
    assert NEW_A == pytest.approx(0.417e-3 * 10.0 ** -0.347, rel=1e-3)


def test_every_surface_carries_the_same_pair():
    """Form ön dolgusu, sayfa tablosu, geçici rejim paneli, yardım metinleri.

    Biri eski kalırsa arayüz eski çifti gönderir ve düzeltme kullanıcıya hiç
    ulaşmaz (RAPOR §6).
    """
    html = ADVANCED.read_text(encoding='utf-8')
    assert float(re.search(r'id="regression_a"\s+value="([^"]+)"',
                           html).group(1)) == NEW_A
    assert float(re.search(r'id="regression_n"\s+value="([^"]+)"',
                           html).group(1)) == NEW_N
    rows = re.findall(r"'(htpb|mixture|custom)':\s*\{[^}]*?\ba:\s*([\d.e+-]+)"
                      r"\s*,\s*n:\s*([\d.e+-]+)", html)
    assert {r[0] for r in rows} == {'htpb', 'mixture', 'custom'}
    assert all((float(a), float(n)) == (NEW_A, NEW_N) for _, a, n in rows)
    panel = (JS / 'transient_panel.js').read_text(encoding='utf-8')
    # Boş kutuda sayı yazılmaz: sunucu yakıt + oksitleyicinin çiftini okur.
    assert "num('regression_a', undefined)" in panel
    assert "num('regression_n', undefined)" in panel
    help_js = (JS / 'i18n_advanced.js').read_text(encoding='utf-8')
    a_lines = re.findall(r"'adv\.help\.empiricalCoefficientRG': '(.*)'",
                         help_js)
    n_lines = re.findall(r"'adv\.help\.typicalValuesHtpb0': '(.*)'", help_js)
    assert 'HTPB 1.876e-4' in a_lines[0] and 'HTPB 1,876e-4' in a_lines[1]
    assert 'HTPB 0.347' in n_lines[0] and 'HTPB 0,347' in n_lines[1]
    # Eski sayı yalnız ABS satırında ve ölçüm anlatan yorumlarda kalabilir.
    for text in (html, panel, help_js):
        left = [line.strip() for line in text.splitlines()
                if re.search(r'3[.,]68e-0?5|0[.,]0000368|\b0[.,]555\b', line)
                and not line.strip().startswith(('//', '*', "'abs':"))]
        assert not left, left
    assert "'abs': { density: 1050, a: 1.179e-5, n: 0.799" in html
    assert 'Whitmore & Peterson' not in html, 'ABS çifti o makalenin değil'


def test_other_fuels_are_untouched():
    table = HYBRID_REGRESSION_COEFFICIENTS
    assert table['paraffin'] == {'a': 1.17e-4, 'n': 0.62}
    assert table['pe'] == {'a': 4.19e-5, 'n': 0.498}
    assert table['pmma'] == {'a': 2.11e-5, 'n': 0.615}


# --- 2. Yayımlanan yanlılık kayıtlardan yeniden ölçülür -----------------------

@pytest.fixture(scope='module')
def measured():
    sys.path.insert(0, str(TOOL))
    try:
        import yasa_sinavi
    finally:
        sys.path.remove(str(TOOL))
    points = [p for p in yasa_sinavi.regression_points('htpb', ('n2o',))
              if p['valid']]
    errors = {}
    for p in points:
        g = p['gox_gpcm2s']
        errors.setdefault(p['campaign'], []).append(tuple(
            100.0 * (a * g ** n / p['rate_mmps'] - 1.0)
            for a, n in ((0.417, 0.347), (0.132, 0.555))))
    return errors


def _stats(rows, k=0):
    e = [r[k] for r in rows]
    return (len(e), statistics.fmean(e), statistics.median(map(abs, e)))


def test_published_bias_reproduces_from_records(measured):
    """3.0.x'in 43 kayıtlık sayısı yeniden üretilemiyordu; yenisi üretilir."""
    p = _record(_engine(), BIAS)['params']
    own = measured['rezaei2018'] + measured['carmicino2013']
    pool = own + measured['heydari2017']
    for rows, keys in ((own, ('own_pool_points', 'bias_pct', 'medape_pct')),
                       (pool, ('independent_pool_points',
                               'independent_pool_bias_pct',
                               'independent_pool_medape_pct'))):
        n, bias, medape = _stats(rows)
        assert p[keys[0]] == n
        assert p[keys[1]] == pytest.approx(bias, abs=0.06)
        assert p[keys[2]] == pytest.approx(medape, abs=0.06)
    by_name = {k['campaign'].split()[0].lower(): k
               for k in p['independent_campaigns']}
    for campaign, rows in measured.items():
        row = by_name[re.sub(r'\d+$', '', campaign)]
        n, bias, medape = _stats(rows)
        assert row['points'] == n
        assert row['bias_pct'] == pytest.approx(bias, abs=0.06)
        if n > 1:
            assert row['medape_pct'] == pytest.approx(medape, abs=0.06)
    errors = [r[0] for r in pool]
    assert p['test_error_range_pct'] == pytest.approx(
        [min(errors), max(errors)], abs=0.06)
    # Kalkan çiftin kullanıcıya söylenen sapması da aynı 46 noktadan.
    n, bias, _ = _stats(pool, 1)
    assert HTPB_RETIRED_REGRESSION_PAIR['points'] == n == 46
    assert HTPB_RETIRED_REGRESSION_PAIR['bias_pct'] == pytest.approx(
        bias, abs=0.06)


# --- 3. Önem düzeyi ve yön -----------------------------------------------------

@pytest.mark.parametrize('kw, severity', [
    ({}, 'info'),
    ({'oxidizer_type': 'h2o2'}, 'warning'),
    ({'flux_mode': 'total'}, 'warning')])
def test_bias_notice_never_disappears_and_severity_follows_scope(kw, severity):
    record = _record(_engine(**kw), BIAS)
    assert record is not None and record['severity'] == severity


def test_severity_limit_is_the_uncertainty_model_sigma():
    from hrma.analysis.uncertainty import DEFAULT_UQ_MODELS
    from hrma.engines import hybrid_rocket_engine as h
    sigma = DEFAULT_UQ_MODELS['hybrid']['regression_lambda'].sigma
    assert h.HTPB_BIAS_WARNING_LIMIT_PCT == pytest.approx(100.0 * sigma)
    assert h.htpb_bias_severity(True) == 'info'


def test_bias_above_the_limit_is_a_warning(monkeypatch):
    from hrma.engines import hybrid_rocket_engine as h
    monkeypatch.setattr(h, 'HTPB_COEFF_DB_BIAS_PCT', -39.5)
    assert h.htpb_bias_severity(True) == 'warning'


def _dictionary(code):
    text = (JS / 'i18n_common.js').read_text(encoding='utf-8')
    lines = re.findall(r"^\s*'%s': '(.*)',?$" % re.escape(code), text, re.M)
    assert len(lines) == 2, (code, len(lines))
    return lines


def test_text_direction_matches_the_sign():
    """Cümle yönü kelimeyle söyler; sayı işaret değiştirirse metin yalan olur."""
    p = _record(_engine(), BIAS)['params']
    assert p['bias_pct'] > 0 and p['independent_pool_bias_pct'] > 0
    en, tr = _dictionary(BIAS)
    assert 'higher regression rate' in en and 'the grain can come out too short' in en
    assert 'yüksek bir regresyon hızı' in tr and 'yakıt bloğu kısa' in tr
    assert 'the original paper was not read' in en
    assert 'asıl makale okunmadı' in tr


@pytest.mark.parametrize('code, kw', [
    (BIAS, {}),
    (RETIRED, {'regression_a': OLD_A, 'regression_n': OLD_N}),
    (SECONDARY, {'fuel_type': 'abs'}),
    (ABS_RETIRED, {'fuel_type': 'abs', 'regression_a': OLD_A,
                   'regression_n': OLD_N})])
def test_every_placeholder_is_filled(code, kw):
    params = _record(_engine(**kw), code)['params']
    for text in _dictionary(code):
        missing = set(re.findall(r'\{(\w+)\}', text)) - set(params)
        assert not missing, (code, missing)


# --- 4. Eski çifti taşıyan proje ------------------------------------------------

def test_old_pair_is_kept_and_named():
    e = _engine(regression_a=OLD_A, regression_n=OLD_N)
    assert (e.a, e.n) == (OLD_A, OLD_N)
    p = _record(e, RETIRED)['params']
    assert (p['a_used'], p['n_used']) == (OLD_A, OLD_N)
    assert (p['a_catalogue'], p['n_catalogue']) == (NEW_A, NEW_N)
    g = p['flux_kg_m2_s'] / 10.0
    assert p['rate_change_pct'] == pytest.approx(
        100.0 * (0.417 * g ** 0.347 / (0.132 * g ** 0.555) - 1.0), abs=0.3)
    # "Kendi katsayınızı girdiniz" denmez: sayıyı yazan eski formdur.
    assert _record(e, OVERRIDE) is None and _record(e, BIAS) is None


@pytest.mark.parametrize('kw', [
    {'regression_a': 6.399e-5, 'regression_n': 0.554},   # örnek motorun fiti
    {'regression_a': OLD_A * 1.05, 'regression_n': OLD_N}])
def test_own_measurement_is_not_called_the_old_pair(kw):
    e = _engine(**kw)
    assert _record(e, RETIRED) is None
    assert _record(e, OVERRIDE) is not None


def test_missing_pair_takes_the_new_one():
    e = _engine()
    assert (e.a, e.n) == (NEW_A, NEW_N)
    assert _record(e, RETIRED) is None


# --- 5. ABS (karar K12: kendi yayımlanmış çifti) -----------------------------------

ABS_A, ABS_N = 1.179e-5, 0.799


@pytest.mark.parametrize('kw', [
    {}, {'regression_a': ABS_A, 'regression_n': ABS_N}])
def test_abs_uses_its_published_pair_and_names_the_source(kw):
    """Katalog çifti yayının kendi birimlerinden elle: 0,0742·G^0,799 mm/s."""
    e = _engine(fuel_type='abs', **kw)
    assert (e.a, e.n) == (ABS_A, ABS_N)
    p = _record(e, SECONDARY)['params']
    g = p['flux_kg_m2_s'] / 10.0
    rate = e.a * p['flux_kg_m2_s'] ** e.n * 1e3
    assert rate == pytest.approx(0.0742 * g ** 0.799, rel=1e-3)
    assert p['previous_rate_diff_pct'] == pytest.approx(
        100.0 * (0.0742 * g ** 0.799 / (0.132 * g ** 0.555) - 1.0), abs=0.2)
    for code in (RETIRED, ABS_RETIRED, BIAS, OVERRIDE,
                 'warn.hybrid.regression_coeff_borrowed'):
        assert _record(e, code) is None
    en, tr = _dictionary(SECONDARY)
    assert 'secondary compilation' in en and 'ikincil bir derleme' in tr
    assert 'that work was not read' in en and 'o çalışma okunmadı' in tr


@pytest.mark.parametrize('kw, severity', [
    # Oksijenin kendi çifti var (T18-K02); N2O çifti H2O2'de uyarıya çıkar.
    ({}, 'info'), ({'oxidizer_type': 'h2o2', 'of_ratio': 7.0}, 'warning')])
def test_abs_fit_outside_its_oxidizer_is_a_warning(kw, severity):
    record = _record(_engine(fuel_type='abs', **kw), SECONDARY)
    assert record['severity'] == severity
    assert record['params']['fit_oxidizer'] == 'n2o'


def test_abs_old_pair_is_kept_and_named():
    """3.1.0 öncesi ABS projesi: sayı korunur, ödünç olduğu söylenir."""
    e = _engine(fuel_type='abs', regression_a=OLD_A, regression_n=OLD_N)
    assert (e.a, e.n) == (OLD_A, OLD_N)
    p = _record(e, ABS_RETIRED)['params']
    assert (p['a_catalogue'], p['n_catalogue']) == (ABS_A, ABS_N)
    g = p['flux_kg_m2_s'] / 10.0
    assert p['rate_change_pct'] == pytest.approx(
        100.0 * (0.0742 * g ** 0.799 / (0.132 * g ** 0.555) - 1.0), abs=0.2)
    for code in (SECONDARY, RETIRED, BIAS, OVERRIDE):
        assert _record(e, code) is None


def test_abs_own_measurement_is_not_called_the_old_pair():
    e = _engine(fuel_type='abs', regression_a=2.5e-5, regression_n=0.6)
    assert _record(e, OVERRIDE) is not None
    assert _record(e, ABS_RETIRED) is None and _record(e, SECONDARY) is None


def test_abs_published_fit_matches_the_repository_record():
    import json
    path = (ROOT / 'hrma' / 'data' / 'validation_records' / 'hybrid'
            / 'hyb-whitmore2020-multi-regfit-literature.json')
    m = json.loads(path.read_text(encoding='utf-8'))['measured']
    from hrma.data.propellant_database import (
        ABS_N2O_PUBLISHED_FIT, HTPB_N2O_SECOND_PUBLISHED_FIT)
    for fit, fuel in ((ABS_N2O_PUBLISHED_FIT, 'abs'),
                      (HTPB_N2O_SECOND_PUBLISHED_FIT, 'htpb')):
        n = m[f'regression_n_n2o_{fuel}']
        a = m[f'regression_a_n2o_{fuel}_cmps'] * 1e-2 * 10.0 ** -n
        assert (fit['a'], fit['n']) == (pytest.approx(a, rel=1e-12), n)
    row = HYBRID_REGRESSION_COEFFICIENTS['abs']
    assert row['a'] == pytest.approx(ABS_N2O_PUBLISHED_FIT['a'], rel=1e-3)
    assert row['n'] == ABS_N2O_PUBLISHED_FIT['n']


# --- 6. Yakıt yanma sonunda biterse kütle kapanır ----------------------------------

def _march(event, fuel_kg=None):
    """Üç adımlık elle kurulmuş yürüyüş: ṁ_f 2 kg/s, Δt 0,1 s."""
    sol = {'time': [0.1, 0.2, 0.3], 'mdot_ox': [5.0, 5.0, 5.0],
           'mdot_fuel': [2.0, 2.0, 2.0], 'end_event': event}
    if fuel_kg is not None:
        sol['fuel_available_kg'] = fuel_kg
    return sol


def test_last_step_is_shortened_when_the_fuel_runs_out():
    """Yanan yakıt yüklenenden fazla yayımlanamaz (10 kN'da +%0,36 ölçüldü)."""
    from hrma.engines.hybrid_rocket_engine import blowdown_published_series
    out = blowdown_published_series(_march('web_exhausted', 0.5), 0.1)
    assert out['last_step_fraction'] == pytest.approx(0.5, rel=1e-12)
    assert out['time_s'][-1] == pytest.approx(0.25, rel=1e-12)
    burned = 2.0 * out['time_s'][-1]
    assert burned == pytest.approx(0.5, rel=1e-12)


@pytest.mark.parametrize('event, fuel', [
    ('web_exhausted', None), ('injector_unstable', 0.5),
    ('web_exhausted', 0.7)])
def test_last_step_is_full_otherwise(event, fuel):
    from hrma.engines.hybrid_rocket_engine import blowdown_published_series
    out = blowdown_published_series(_march(event, fuel), 0.1)
    assert out['last_step_fraction'] == 1.0
