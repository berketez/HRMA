"""V310 T4: hibritte emniyet hedefinin varsayılanı 2,5 ve ön flanşın cidarı.

Ölçütler: ``docs/scofield/raw/OH/V310/bit-hibrit-hedef/OLCUT.md`` (H1–H8,
F1–F8). Beklenen cidar elle: ``1,2 · p · r / (σ_akma / hedef)``, taban 2,0 mm.
"""
import contextlib
import functools
import io
import pathlib
import re
import warnings

import pytest

from hrma.data.materials_db import MATERIALS, get_material
from hrma.engines import hybrid_rocket_engine as hre

KOK = pathlib.Path(__file__).resolve().parents[1]
GOVDE = dict(motor_name='E', fuel_type='htpb', oxidizer_type='n2o',
             thrust=3000, burn_time=8, chamber_pressure=30, of_ratio=6,
             include_plots=False)


@contextlib.contextmanager
def sessiz():
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter('ignore')
        yield


def istek(yol, govde):
    from hrma.app import app
    with sessiz():
        r = app.test_client().post(yol, json=govde)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


@functools.lru_cache(maxsize=None)
def motor(**ek):
    return istek('/calculate', dict(GOVDE, **ek))['motor']


@functools.lru_cache(maxsize=None)
def cekirdek(**ek):
    """Motorun kendi koşusu (montaj tartılmaz, uçuş yok)."""
    with sessiz():
        return hre.HybridRocketEngine(**{**dict(
            thrust=3000, burn_time=8, chamber_pressure=30, of_ratio=6,
            fuel_type='htpb', oxidizer_type='n2o'), **ek}).calculate()


def kasa(m):
    return m['structural_analysis']['chamber_analysis']


def elle_mm(m, hedef):
    """1,2 · p · r / (σ_akma / hedef): dayanım malzeme kaydından, program
    ondan sıcaklıkla düşürdüyse yayımladığı akma."""
    c = kasa(m)
    return 1.2 * m['chamber_pressure'] * 0.1 * m['chamber_diameter'] * 500.0 \
        / (c['yield_strength_used_MPa'] / hedef)


def sayilar(o, p=''):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from sayilar(v, f'{p}.{k}')
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from sayilar(v, f'{p}[{i}]')
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        yield p, o


# --- hedefin varsayılanı --------------------------------------------------
def test_no_target_is_the_same_as_two_and_a_half():
    a, b = dict(sayilar(cekirdek())), dict(sayilar(cekirdek(safety_factor=2.5)))
    fark = {k for k in a.keys() | b.keys()
            if a.get(k) != pytest.approx(b.get(k), rel=1e-12, nan_ok=True)}
    assert fark <= {'.design_safety_factor_input'}


@pytest.mark.parametrize('ek,hedef,kaynak', [
    ({}, 2.5, 'hrma_default'), ({'safety_factor': 4.0}, 4.0, 'user_supplied'),
    ({'safety_factor': 'abc'}, 2.5, 'hrma_default'),
    ({'safety_factor': 50.0}, 2.5, 'hrma_default')])
def test_answer_names_the_source_of_the_target(ek, hedef, kaynak):
    m = cekirdek(**ek)
    dp = m['structural_analysis']['design_parameters']
    for blok in (m, dp):
        assert blok['design_safety_factor'] == hedef
        assert blok['design_safety_factor_source'] == kaynak
    assert kasa(m)['design_safety_factor_target'] == hedef
    assert ('HRMA default' in m['design_safety_factor_basis']) == (
        kaynak == 'hrma_default')
    u = [q for q in m['warnings'] if 'safety_factor' in q['code']]
    assert [q['params']['default_value'] for q in u] == (
        [2.5] if kaynak == 'hrma_default' and ek else [])


@pytest.mark.parametrize('malzeme', ['steel_4130', 'aluminum_6061'])
@pytest.mark.parametrize('itki,hedef', [(3000, None), (20000, None),
                                        (20000, 4.0)])
def test_wall_by_hand(malzeme, itki, hedef):
    """Gerilme kuralının istediği et ve 2,0 mm tabanı (3 kN çelikte taban)."""
    m = cekirdek(chamber_material=malzeme, thrust=itki,
                 chamber_pressure=30 if itki == 3000 else 40,
                 **({'safety_factor': hedef} if hedef else {}))
    c = kasa(m)
    assert c['yield_strength_used_MPa'] <= \
        get_material(malzeme)['yield_strength'] / 1e6 * (1 + 1e-12)
    t = elle_mm(m, hedef or 2.5)
    assert (t < 2.0) == (itki == 3000)
    assert c.get('stress_rule_thickness_mm', c['wall_thickness_used_mm']) \
        == pytest.approx(t, rel=5e-3)
    if itki > 3000 and 'stress_rule_thickness_mm' not in c:
        assert c['wall_thickness_used_mm'] == pytest.approx(t, rel=5e-3)


def test_the_material_record_factor_is_not_read(monkeypatch):
    """Kayıt 9 olsa da hiçbir hibrit sayısı oynamaz (kaydın kendisi hariç)."""
    once = dict(sayilar(cekirdek()))
    for ad in ('steel_4130', 'graphite', 'steel', 'aluminum_6061'):
        monkeypatch.setitem(MATERIALS, ad, dict(MATERIALS[ad],
                                                safety_factor=9.0))
    with sessiz():
        sonra = dict(sayilar(hre.HybridRocketEngine(
            thrust=3000, burn_time=8, chamber_pressure=30, of_ratio=6,
            fuel_type='htpb', oxidizer_type='n2o').calculate()))
    fark = {k for k in once if sonra.get(k) != pytest.approx(
        once[k], rel=1e-12, nan_ok=True)}
    assert {k for k in fark if 'material_properties' not in k} == set()


def test_material_records_did_not_change():
    assert {k: MATERIALS[k]['safety_factor'] for k in (
        'steel_4130', 'aluminum_6061', 'inconel_718')} == {
        'steel_4130': 4.0, 'aluminum_6061': 4.0, 'inconel_718': 3.0}


def test_three_forms_open_with_the_same_target():
    from hrma.engines import liquid_rocket_engine as liq
    deger = {}
    for ad in ('advanced', 'solid', 'liquid'):
        html = (KOK / f'hrma/templates/{ad}.html').read_text(encoding='utf-8')
        etiket = re.search(r'<input[^>]*id="safety_factor"[^>]*>', html)[0]
        deger[ad] = float(re.search(r'value="([\d.]+)"', etiket)[1])
    assert set(deger.values()) == {hre.SAFETY_FACTOR_DEFAULT}
    assert hre.SAFETY_FACTOR_DEFAULT == liq.SAFETY_FACTOR_DEFAULT == 2.5


def test_form_hint_says_the_rule():
    js = (KOK / 'hrma/static/js/i18n_advanced.js').read_text(encoding='utf-8')
    en, tr = re.findall(r"'adv\.tip\.safetyFactor': '((?:[^'\\]|\\.)*)'", js)
    assert '2.5 is used' in en and 'not a property of the material' in en
    assert '2,5 kullanılır' in tr and 'malzemenin özelliği değildir' in tr
    for eski in ('material record', 'malzeme kaydının'):
        assert eski not in en + tr


def test_quick_geometry_uses_the_same_target():
    q = istek('/api/quick-geometry', dict(GOVDE))
    m = q.get('motor') or q
    c = kasa(m)
    assert c['design_safety_factor_target'] == 2.5
    assert c['wall_thickness_used_mm'] == pytest.approx(
        kasa(cekirdek())['wall_thickness_used_mm'], rel=1e-9)


# --- ön flanşın cidarı ----------------------------------------------------
#: 6+1 portlu 3 kN alüminyum: basıncın istediği 2,23 mm'ye ön flanş
#: kaynaklanamaz; tutan cidar iki katın (4,45 mm) altındadır.
FLANS = dict(chamber_material='aluminum_6061', grain_shape='circular_ring',
             grain_count=6, grain_center_port_ratio=1.0,
             residual_web_thickness=1.0)


def plan_var(m, cidar_mm=None):
    """Bağımsız yol: tam montaj planında ön flanş var mı?"""
    from hrma.export.assembly_full import size_full_motor
    return any(p['id'] == 'H01-fwd'
               for p in size_full_motor(m, 'hybrid')['parts'])


@pytest.fixture(scope='module')
def flansli():
    return motor(**FLANS)


def test_wall_grows_to_the_thinnest_that_holds_the_front_flange(flansli):
    m, c = flansli, kasa(flansli)
    p = m['chamber_wall_policy']
    t = c['wall_thickness_used_mm']
    assert p['wall_set_by'] == c['wall_set_by'] == p['policy'] == 'front_flange'
    assert p['required_wall_thickness_mm'] == pytest.approx(
        elle_mm(m, 2.5), rel=5e-3)
    kural = p['required_wall_thickness_mm']
    assert 2.0 < kural < t <= 2.0 * kural + 1e-9
    f = p['front_flange']
    assert f['drawable'] is True and f['wall_mm'] == pytest.approx(t)
    assert f['wall_without_flange_mm'] == pytest.approx(kural, rel=1e-3)
    assert plan_var(m)
    # Bir basamak incesini kullanıcı yazarsa flanş çizilemez: aranan cidar en
    # incesidir. Kullanıcının cidarı büyütülmez.
    ince = motor(**FLANS, wall_thickness=round(t - 0.1, 3))
    assert kasa(ince)['wall_thickness_used_mm'] == pytest.approx(
        t - 0.1, abs=1e-9)
    assert ince['chamber_wall_policy']['wall_set_by'] == 'user'
    assert not plan_var(ince)
    w = ince['structural_analysis']['weight_analysis']
    assert [b['item'] for b in w['mass_gaps']] == ['head_joint']


def test_the_grown_wall_is_one_number_everywhere(flansli):
    m, c = flansli, kasa(flansli)
    t = c['wall_thickness_used_mm']
    isi = m['heat_transfer_analysis']['design_parameters']['wall_thickness']
    assert isi == pytest.approx(t, rel=1e-9)
    assert c['manufacturing_floor_mm'] == pytest.approx(2.0)
    assert 'front flange' in c['safety_factor_basis']
    w = m['structural_analysis']['weight_analysis']
    assert w['mass_gaps'] == [] and w['mass_source'] == 'drawn_assembly'
    assert m['design_summary']['key_dimensions']['dry_mass_complete'] is True
    kod = [u['code'] for u in m['warnings']]
    assert kod.count('warn.hybrid.wall_raised_for_front_flange') == 1
    assert 'warn.hybrid.wall_at_manufacturing_floor' not in kod
    assert 'warn.hybrid.head_joint_not_in_dry_mass' not in kod


def test_second_pass_equals_a_fresh_motor_with_that_floor(monkeypatch,
                                                          flansli):
    """İkinci geçiş artık taşımaz: tabanı baştan o cidar olan yeni bir
    motorla bütün sayılar aynıdır."""
    t = kasa(flansli)['wall_thickness_used_mm']
    monkeypatch.setattr(hre, 'WALL_THICKNESS_SIZED_MIN_M', t / 1000.0)
    a = dict(sayilar(flansli))
    b = dict(sayilar(istek('/calculate', dict(GOVDE, **FLANS))['motor']))
    # Bir motorda olup ötekinde olmayan sayı da farktır.
    fark = {k for k in a if b.get(k) is None or a[k] != pytest.approx(
        b[k], rel=1e-12, nan_ok=True)}
    assert {k for k in fark if 'chamber_wall_policy' not in k
            and 'manufacturing_floor' not in k and 'identity' not in k
            and 'solver_wall_time_s' not in k
            and not k.startswith(('.warnings', '.design_warnings'))} == set()


def test_reasons_are_told_apart():
    celik = cekirdek(chamber_material='steel_4130')
    assert celik['chamber_wall_policy']['wall_set_by'] == 'manufacturing_floor'
    assert 'front_flange' not in celik['chamber_wall_policy']
    assert celik['structural_analysis']['chamber_analysis'][
        'manufacturing_floor_mm'] == pytest.approx(2.0)
    kalin = cekirdek(chamber_material='steel_4130', thrust=20000,
                     chamber_pressure=40, safety_factor=4.0)
    assert kalin['chamber_wall_policy']['wall_set_by'] == 'stress'


def test_beyond_the_limit_the_wall_stays_and_the_need_is_said(monkeypatch):
    """Gereken cidar üst sınırı aşarsa cidar değişmez, eksik kütle uyarısı
    durur, gereken cidar yazılır; kullanıcı onu girince flanş çizilir.
    (Sınır burada 1 kata indirilir: ürünün sınırı 2 kattır.)"""
    from hrma.analysis import hybrid_front_flange as hff
    assert hff.WALL_LIMIT_FACTOR == 2.0
    monkeypatch.setattr(hff, 'WALL_LIMIT_FACTOR', 1.0)
    m = istek('/calculate', dict(GOVDE, **FLANS))['motor']
    p, c = m['chamber_wall_policy'], kasa(m)
    f = p['front_flange']
    assert c['wall_thickness_used_mm'] == pytest.approx(
        elle_mm(m, 2.5), rel=5e-3)
    assert p['wall_set_by'] == 'stress'
    assert f['drawable'] is False and f['wall_mm'] is None
    assert f['needed_wall_mm'] > p['required_wall_thickness_mm']
    kod = {u['code']: u for u in m['warnings']}
    assert 'warn.hybrid.head_joint_not_in_dry_mass' in kod
    assert kod['warn.hybrid.front_flange_needs_wall']['params'][
        'needed_mm'] == f['needed_wall_mm']
    k = motor(**FLANS, wall_thickness=f['needed_wall_mm'])
    assert plan_var(k)
    assert k['structural_analysis']['weight_analysis']['mass_gaps'] == []


def test_new_warnings_read_in_both_languages():
    js = (KOK / 'hrma/static/js/i18n_common.js').read_text(encoding='utf-8')
    for kod, alan in (('wall_raised_for_front_flange', ('rule_mm', 'wall_mm')),
                      ('front_flange_needs_wall', ('needed_mm', 'wall_mm'))):
        metin = re.findall(rf"'warn\.hybrid\.{kod}': '([^']*)'", js)
        assert len(metin) == 2
        assert all('{%s}' % a in t for a in alan for t in metin)
