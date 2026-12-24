"""Tasarım uzayı ekranı (/yeni/tasarim): gerçek arama, ekrandaki sayı, açma.

Ölçütler: docs/scofield/raw/OH/V310/bagla-tasarim/OLCUT.md (A1, A2, E1–E4).
Uç ayağı: tests/test_v310_tasarim_uc.py. Üç sınıfın uçtan uca ölçümü kanıt
dizinindeki ``ucdan_uca.py`` ile alınır; burada en hızlı gerçek arama (KNDX)
ve değerlendiriciden gelen sıvı/hibrit adaylar kullanılır.
"""
import json
import re
from pathlib import Path

import pytest

from hrma import api_tasarim as API
from hrma.design_space import candidates as CD
from hrma.design_space import explorer as X
from hrma.design_space.requirements import parse_requirements
from tests.test_v310_tasarim_uc import OLCUTLER, ORTAK

KOK = Path(__file__).resolve().parents[2]
SOZLUK = KOK / 'hrma/static/ui/i18n/i18n_ui_tasarim.js'
GENISLIK = (1280, 1440, 1920, 390)


@pytest.fixture(autouse=True)
def _is_birakma():
    """Bir testin yarım bıraktığı arama sonrakini 409'a düşürmesin."""
    yield
    for e in API._entries.values():
        e.job.cancel()


def _sayfa(tarayici, dil='tr', genislik=1440, hash_='', hata=None):
    b, taban = tarayici
    c = b.new_context(viewport={'width': genislik, 'height': 900})
    c.add_init_script(f"localStorage.setItem('hrma_lang','{dil}')")
    s = c.new_page()
    if hata is not None:
        s.on('console', lambda m: hata.append(m.text)
             if m.type == 'error' else None)
        s.on('pageerror', lambda e: hata.append('PAGE ' + str(e)))
    s.goto(taban + '/yeni/tasarim' + hash_)
    s.wait_for_function("document.documentElement.dataset.hazir==='1'")
    return s


class BitenIs:
    """Biten iş yerine geçer; sonucu gerçek değerlendirmedir."""

    state = 'done'

    def __init__(self, sonuc):
        self._r = sonuc

    def result(self):
        return self._r

    def cancel(self):
        return False

    def snapshot(self):
        return {'state': 'done', 'elapsed_s': 1.0, 'message': None,
                'time_limit_s': 1.0, 'result': self._r, 'progress': {
                    'searching': [], 'evaluated': 1, 'budget': 1,
                    'found_feasible': len(self._r['feasible'])}}


def _yerlestir(req, satirlar, puansiz=()):
    """Verilen satırlardan gerçek ``assemble`` yanıtı; iş kimliğini döndürür."""
    q = parse_requirements(req)
    parca = [{'motor_class': c, 'rows': [s for s in satirlar
                                         if s['motor_class'] == c],
              'screened_out': [], 'architectures_not_scored': list(puansiz),
              'screening': None, 'engine_runs': 1, 'screening_runs': 0,
              'seconds': 1.0} for c in q.motor_classes]
    r = X.assemble(q, parca, objectives=X.DEFAULT_OBJECTIVES, weights=None,
                   seed=1, stage='wide', budgets=X.budgets_for(q, 'wide'),
                   wall_s=1.0)
    e = API._Entry(BitenIs(json.loads(json.dumps(r, default=X._json))),
                   {'requirement': req, 'stage': 'wide'})
    API._entries[e.id] = e
    return e.id


def _degerlendir(req, anahtar, d):
    q = parse_requirements(req)
    a = next(x for x in CD.enumerate_architectures(q) if x.key == anahtar)
    # Ekrana gelen satır son listeninkidir: sıvıda çizilen motordan tartılır
    return CD.Evaluator(q).evaluate(a, d, drawn=a.motor_class == 'liquid')


SIVI = dict(ORTAK, thrust_n=25000.0, burn_time_s=30.0,
            motor_classes=['liquid'], propellants=['lox/rp1'],
            liquid_combustion_efficiency_pct=97.0)
ABLATIF = {'material': 'inconel_625', 'chamber_pressure_bar': 10.0,
           'of_ratio': 1.8, 'expansion_ratio': 2.5}
REJEN = {'material': 'cucrzr', 'chamber_pressure_bar': 47.0,
         'of_ratio': 1.85, 'expansion_ratio': 7.5, 'contraction_ratio': 4.0,
         'cooling_channel_fill': 1.0, 'liner_thickness_mm': 0.7,
         'cooling_channel_width_mm': 3.0}


@pytest.fixture(scope='module')
def sivi_satirlar():
    return [_degerlendir(SIVI, 'liquid|lox/rp1|pressure_fed|ablative',
                         ABLATIF),
            _degerlendir(SIVI, 'liquid|lox/rp1|gas_generator|regenerative',
                         REJEN)]


def _ac_ve_hesapla(s, taban, uc):
    s.click('#tuAc')
    s.wait_for_selector('dialog.pen')
    with s.expect_response(lambda y: y.url == taban + uc,
                           timeout=120000) as y:
        s.click('dialog.pen .dug.ana')
    assert y.value.status == 200, y.value.text()[:300]
    return y.value.json()


# --- gerçek arama, formdan açılışa -----------------------------------------

def test_real_search_from_the_form_to_the_opened_motor(tarayici):
    hata = []
    s = _sayfa(tarayici, hata=hata)
    s.fill('#tu-thrust_n', '1300')
    s.fill('#tu-burn_time_s', '2.3')
    s.fill('#tu-safety_factor', '2')
    s.uncheck('#tuForm [value=hybrid]')
    s.uncheck('#tuForm [value=liquid]')
    s.evaluate("document.querySelectorAll('.tac').forEach(d => d.open = true)")
    for e in s.query_selector_all('#tuForm [data-sinif=solid] input'):
        e.set_checked(e.get_attribute('value') == 'kndx')
    s.click('#tuAra')
    s.wait_for_selector('#tuDurdur')
    metin = s.inner_text('#tuDurum')
    assert '%' not in metin and 'en çok' in metin
    s.wait_for_selector('#tuTab tr', timeout=180000)
    kimlik = re.search(r'wide=(\w+)', s.url).group(1)
    r = API._entries[kimlik].job.result()
    # E1: tablo = uç yanıtı (gösterim basamağında), her mimari satırı
    for k in r['comparison']:
        en = min((p for p in r['feasible']
                  if p['architecture'] == k['architecture']),
                 key=lambda p: p['metrics']['loaded_mass_kg'])['metrics']
        td = [x.inner_text() for x in s.query_selector_all(
            f'#tuTab tr[data-k="{k["architecture"]}"] td')][2:]
        assert td == [str(k['feasible_count'])] + [
            f'{v:.{b}f}'.replace('.', ',') for v, b in (
                (en['loaded_mass_kg'], 1), (en['dry_mass_kg'], 1),
                (en['isp_s'], 1), (en['length_m'], 2),
                (1000 * en['outer_diameter_m'], 0), (en['complexity'], 0))]
    assert s.locator('.nokta').count() == len(r['feasible'])
    # Seçilen tasarımın kütle satırları toplamı yanıttaki dolu kütle
    secili = s.get_attribute('.nokta:has(.halka)', 'data-id')
    aday = next(p for p in r['feasible'] if p['id'] == secili)
    toplam = s.inner_text('.tdl .top dd').replace(',', '.').split()[0]
    assert float(toplam) == round(aday['metrics']['loaded_mass_kg'], 2)
    # A1: motor ekranı aynı motoru hesaplar
    y = _ac_ve_hesapla(s, tarayici[1], '/calculate_solid')
    m, _ = CD.metrics_of('solid', y)
    assert {k: m[k] for k in OLCUTLER} == {
        k: aday['metrics'][k] for k in OLCUTLER}
    assert '/yeni/kati?project=' in s.url
    assert hata == []
    s.context.close()


def test_deep_search_continues_from_the_selected_architecture(tarayici):
    req = dict(ORTAK, thrust_n=1300.0, burn_time_s=2.3,
               motor_classes=['solid'], propellants=['kndx'])
    a = 'solid|kndx|bates'
    satirlar = [_degerlendir(req, a, {
        'material': 'aluminum', 'chamber_pressure_bar': p,
        'core_ratio': 0.4, 'insulation_thickness_mm': 3.0,
        'expansion_ratio': 6.0}) for p in (40.0, 42.0)]
    assert {x['status'] for x in satirlar} == {'feasible'}
    kimlik = _yerlestir(req, satirlar)
    s = _sayfa(tarayici, hash_='#wide=' + kimlik)
    assert s.is_disabled('#tuDerin')
    s.check('#tuTab tr input')
    with s.expect_request(lambda q: q.method == 'POST') as q:
        s.click('#tuDerin')
    g = json.loads(q.value.post_data)
    assert g['stage'] == 'deep' and g['architectures'] == [a]
    assert g['requirement'] == req
    basinc = {p['variables']['chamber_pressure_bar']: p['variables']
              for p in g['start_points']}
    assert basinc == {x['variables']['chamber_pressure_bar']: x['variables']
                      for x in satirlar}
    s.wait_for_selector('#tuDurdur')
    s.wait_for_selector('#tuTab tr', timeout=180000)
    assert s.get_attribute('#tuAsama [data-k=deep]', 'aria-pressed') == 'true'
    # Geniş tarama kaybolmaz: iki kimlik adreste, sonuç geri çağrılır
    assert 'wide=' + kimlik in s.url and 'deep=' in s.url
    s.reload()
    s.wait_for_selector('#tuAsama [data-k=deep][aria-pressed=true]')
    s.click('#tuAsama [data-k=wide]')
    s.wait_for_function("document.querySelectorAll('.nokta').length === 2")
    s.context.close()


def test_stop_button_ends_the_search_without_a_result(tarayici):
    s = _sayfa(tarayici)
    s.fill('#tu-thrust_n', '3000')
    s.fill('#tu-burn_time_s', '10')
    s.fill('#tu-safety_factor', '2')
    s.uncheck('#tuForm [value=liquid]')
    s.click('#tuAra')
    s.wait_for_selector('#tuDurdur')
    s.click('#tuDurdur')
    s.wait_for_function("!document.querySelector('#tuDurdur') && "
                        "!document.querySelector('#tuAra').disabled",
                        timeout=5000)
    assert 'durduruldu' in s.inner_text('#tuDurum')
    assert s.query_selector('#tuTab') is None
    s.context.close()


def test_running_search_is_found_again_from_the_menu(tarayici):
    """3.1.0 (24 Ara 2026 incelemesi): menüden çıkıp yeniden girince süren arama
    görünmüyor, yeni arama "başka bir arama sürüyor" diye reddediliyor, durdurma
    düğmesi de bulunmuyordu. Boş adresle ve motordan gelen gereksinimle dönülür."""
    s = _sayfa(tarayici)
    s.fill('#tu-thrust_n', '3000')
    s.fill('#tu-burn_time_s', '10')
    s.fill('#tu-safety_factor', '2')
    s.uncheck('#tuForm [value=liquid]')
    s.click('#tuAra')
    s.wait_for_selector('#tuDurdur')
    taban = s.url.split('/yeni')[0]
    for adres, itki in (('/yeni/tasarim', '3000'),
                        ('/yeni/tasarim#itki=1500&sure=6', '1500')):
        s.goto(taban + '/yeni')
        s.goto(taban + adres)
        s.wait_for_selector('#tuDurdur')                    # süren arama ve düğmesi
        assert float(s.input_value('#tu-thrust_n')) == float(itki)
    s.click('#tuDurdur')
    s.wait_for_function("!document.querySelector('#tuDurdur') && "
                        "!document.querySelector('#tuAra').disabled", timeout=5000)
    s.context.close()


# --- sıvı aday: açılan ve alanı olmayan ------------------------------------

def test_liquid_candidate_opens_with_the_same_numbers(tarayici,
                                                      sivi_satirlar):
    kimlik = _yerlestir(SIVI, sivi_satirlar[:1])
    s = _sayfa(tarayici, hash_='#wide=' + kimlik)
    y = _ac_ve_hesapla(s, tarayici[1], '/calculate_liquid')
    m, _ = CD.metrics_of('liquid', y)
    assert {k: m[k] for k in OLCUTLER} == {
        k: sivi_satirlar[0]['metrics'][k] for k in OLCUTLER}
    s.context.close()


def test_candidate_with_an_input_missing_from_the_form_is_not_opened(
        tarayici, sivi_satirlar, monkeypatch):
    gercek = API._form_inputs
    monkeypatch.setattr(API, '_form_inputs', lambda c: {
        k: v for k, v in gercek(c).items() if k != 'cooling_channel_width'})
    kimlik = _yerlestir(SIVI, sivi_satirlar[1:])
    s = _sayfa(tarayici, hash_='#wide=' + kimlik)
    s.click('#tuAc')
    s.wait_for_selector('#tuAcNot.uy')
    assert 'soğutma kanalı genişliği' in s.inner_text('#tuAcNot')
    assert '/yeni/tasarim' in s.url and not s.query_selector('dialog.pen')
    s.context.close()


# --- görünüm ----------------------------------------------------------------

@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_no_overflow_no_console_error_no_best_claim(tarayici, sivi_satirlar,
                                                    dil):
    kimlik = _yerlestir(SIVI, sivi_satirlar)
    for g in GENISLIK:
        hata = []
        s = _sayfa(tarayici, dil, g, '#wide=' + kimlik, hata)
        s.wait_for_selector('#tuTab tr')
        assert s.evaluate(
            'document.documentElement.scrollWidth - innerWidth') <= 0, g
        metin = s.inner_text('body')
        assert not re.search(r'\ben iyi\b|optimum|\bbest\b|undefined|\bNaN\b|'
                             r'ui\.tu\.', metin, re.I), g
        assert hata == [], g
        s.context.close()


def test_no_feasible_design_shows_reasons_instead_of_an_empty_chart(
        tarayici, sivi_satirlar):
    kotu = dict(json.loads(json.dumps(sivi_satirlar[0], default=X._json)),
                status='violates', reasons=['cooling.wall: 1043 K > 773 K'])
    kimlik = _yerlestir(SIVI, [kotu], [{
        'architecture': 'liquid|lox/ethanol|pressure_fed|ablative',
        'motor_class': 'liquid', 'status': 'not_evaluated',
        'reasons': ['cycle.balance: no gas data']}])
    s = _sayfa(tarayici, hash_='#wide=' + kimlik)
    metin = s.inner_text('#tuSonuc')
    assert 'Hiçbir tasarım bütün kısıtlardan geçmedi' in metin
    assert 'Cidar sıcaklığı' in metin and 'LOX / etanol' in metin
    assert s.query_selector('#tuGraf') is None
    s.context.close()


def test_missing_fields_are_named_under_their_box(tarayici):
    s = _sayfa(tarayici)
    s.click('#tuAra')
    s.wait_for_selector('.tht')
    kutular = {e.get_attribute('data-al'): e.inner_text() for e in
               s.query_selector_all('.tal.hatali')}
    assert set(kutular) == {'thrust_n', 'burn_time_s', 'total_impulse_ns',
                            'liquid_combustion_efficiency_pct'}
    # Katsayı HRMA varsayılanıyla dolu gelir (kaynağıyla, 24 Ara 2026)
    assert s.input_value('#tu-safety_factor') == '2.5'
    # Görev kipi: on alanın hepsi ister, sayı varsayılmaz
    s.click('#tuKip [data-k=gorev]')
    s.click('#tuAra')
    s.wait_for_selector('[data-al=payload_kg] .tht')
    assert s.locator('[data-kip=gorev] .tht').count() == 10
    s.context.close()


def test_choosing_mission_or_ambient_does_not_start_a_search(tarayici):
    s, istek = _sayfa(tarayici), []
    s.on('request', lambda q: istek.append(q.url) if q.method == 'POST'
         else None)
    s.fill('#tu-thrust_n', '1300')
    s.fill('#tu-burn_time_s', '2.3')
    s.fill('#tu-safety_factor', '2')
    s.fill('#tu-liquid_combustion_efficiency_pct', '97')
    for k in ('#tuOrtam [data-k=vakum]', '#tuKip [data-k=gorev]',
              '#tuKip [data-k=dogrudan]', '#tuOrtam [data-k=basinc]'):
        s.click(k)
    s.wait_for_timeout(400)
    assert istek == [] and s.locator('.tht').count() == 0
    s.context.close()


def test_language_switch_keeps_the_entered_requirement(tarayici):
    s = _sayfa(tarayici)
    s.fill('#tu-thrust_n', '1234.5')
    s.click('#tuOrtam [data-k=vakum]')
    s.evaluate("I18N.setLang('en')")
    s.wait_for_function("document.querySelector('.tbas').textContent"
                        " === 'Design space'")
    assert s.input_value('#tu-thrust_n') == '1234.5'
    assert s.get_attribute('#tuOrtam [data-k=vakum]', 'aria-pressed') == 'true'
    s.context.close()


# --- sözlük -----------------------------------------------------------------

def _anahtarlar(dil):
    blok = re.search(r'\b%s: \{(.*?)\n        \}' % dil,
                     SOZLUK.read_text('utf-8'), re.S).group(1)
    return re.findall(r"'(ui\.tu\.[^']+)':", blok)


def test_dictionaries_match_and_cover_the_module_names():
    from hrma.design_space.constraints import CONSTRAINT_NAMES
    from hrma.design_space.requirements import (ALL_FIELDS, MISSION_FIELDS,
                                                PROPELLANTS)
    en, tr = _anahtarlar('en'), _anahtarlar('tr')
    assert en == tr and len(en) == len(set(en))
    var = set(en)
    alan = {f for f in set(ALL_FIELDS) | set(MISSION_FIELDS)
            if f not in ('name', 'accept_not_evaluated')}
    assert {f'ui.tu.f.{f}' for f in alan} <= var
    assert {f'ui.tu.c.{c}' for c in CONSTRAINT_NAMES} <= var
    assert {f'ui.tu.i.{x}' for p in PROPELLANTS for x in p.split('/')} <= var
    q = parse_requirements(dict(
        ORTAK, thrust_n=1.0e4, burn_time_s=10.0, motor_classes='any',
        propellants='any', liquid_combustion_efficiency_pct=97.0))
    for a in CD.enumerate_architectures(q):
        for v in a.variables:
            assert f'ui.tu.d.{v.name}' in var, v.name
        for m in a.materials:
            assert f'ui.tu.y.{m}' in var, m
        for x in a.key.split('|')[2:]:
            assert x.endswith('-port') or f'ui.tu.o.{x}' in var, x
