"""B21: turbopompa ve besleme hattı kartı gerçek tarayıcıda.

Ölçütler: ``docs/scofield/raw/OH/V310/bagla-turbo/OLCUT.md`` (T4–T7, T11–T15).
Motor yanıtları ürünün kendi hesap uçlarından, kart yanıtı kartın kendi
isteğinden gelir; hiçbir gövde uydurulmaz.
"""
import copy
import json
import re
import time
import urllib.request
from pathlib import Path

import pytest

from tests.ui.test_ui_analiz_ekran import HESAP, SABIR_S, _hazir

KOK = Path(__file__).resolve().parents[2]
JS = KOK / 'hrma/static/ui/js/analiz/turbopompa.js'
SOZLUK = KOK / 'hrma/static/ui/i18n/i18n_ui_turbopompa.js'
API = KOK / 'hrma/api_turbopompa.py'
UC = '/api/turbopump-design'
BITTI = ("['tamam','hata','bos'].includes("
         "HRMAAnaliz.durum('turbopompa').hal)")
TASMA = """() => [document.documentElement.scrollWidth - innerWidth,
  ...[...document.querySelectorAll('.pano')].map(
    e => e.scrollWidth - e.clientWidth)]"""
HAM = """() => [...document.querySelectorAll('.pano *')]
  .filter(e => !e.children.length).map(e => e.textContent)
  .filter(t => /ui\\.(tp|az)\\.|\\{\\w+\\}|undefined|NaN|\\[object/.test(t))"""


def _al(url, govde):
    r = urllib.request.Request(url, json.dumps(govde).encode(),
                               {'Content-Type': 'application/json'})
    with urllib.request.urlopen(r, timeout=SABIR_S) as y:
        return json.loads(y.read())


@pytest.fixture(scope='module')
def motorlar(tarayici):
    _, taban = tarayici
    out = {}
    for tur in HESAP:
        g = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json').read_text(
            encoding='utf-8'))
        out[tur] = {'tur': tur, 'ad': 'Sınama', 'govde': g, 'zaman': 1.7e12,
                    'sonuc': _al(taban + HESAP[tur], g)}
    return out


def _ac(tarayici, motor, dil='tr', w=1440, h=900):
    b, taban = tarayici
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('console', lambda m: s.hatalar.append(m.text)
         if m.type == 'error' else None)
    s.goto(taban + '/yeni/analiz#turbopompa')
    _hazir(s)
    s.evaluate('k => HRMAAnaliz.motorKoy(k)', motor)
    return s


def _kos(s):
    s.click('[data-kos]')
    s.wait_for_function(BITTI, timeout=SABIR_S * 1000)
    assert s.evaluate("HRMAAnaliz.durum('turbopompa').neden || ''") == ''


@pytest.fixture(scope='module')
def sayfa(tarayici, motorlar):
    s = _ac(tarayici, motorlar['liquid'])
    _kos(s)
    yield s
    assert s.hatalar == []
    s.context.close()


def _tr(v, d):
    t = f'{v:,.{d}f}'.replace(',', ' ').replace('.', ',').replace('-', '−')
    return t


def _duz(t):
    return re.sub(r'[\s   ]+', '', t)


def _hucre(s, satir):
    return [_duz(t) for t in s.evaluate(
        "i => [...document.querySelector(`[data-satir='${i}']`).children]"
        ".map(d => d.textContent)", satir)]


# --- T5 ---------------------------------------------------------------------
@pytest.mark.parametrize('dil', ('tr', 'en'))
@pytest.mark.parametrize('tur', ('solid', 'hybrid'))
def test_pompasiz_motorda_neden_yazar_kosu_dugmesi_yok(tarayici, motorlar,
                                                       tur, dil):
    s = _ac(tarayici, motorlar[tur], dil)
    m = s.inner_text('.an-neden')
    beklenen = {'tr': {'solid': 'Katı motorda pompa yoktur',
                       'hybrid': 'tank basıncıyla beslenir'},
                'en': {'solid': 'A solid motor has no pump',
                       'hybrid': 'from the tank pressure'}}[dil][tur]
    assert beklenen in m
    assert s.query_selector('[data-kos]') is None
    assert s.hatalar == [] and s.evaluate(HAM) == []
    s.context.close()


def test_basinc_beslemeli_sivida_neden_yazar(tarayici, motorlar):
    k = copy.deepcopy(motorlar['liquid'])
    k['sonuc']['turbopump_system']['turbopumps_required'] = False
    s = _ac(tarayici, k)
    # V310/G2: pompa tasarımı yok, çevrim şeması çizilir ve neden yazar
    _kos(s)
    assert 'basınç beslemelidir' in s.inner_text('.pano')
    assert s.query_selector('.cs-svg') is not None
    s.context.close()


# --- T4: ekran = uç yanıtı = modül ------------------------------------------
def test_yanit_modulun_dogrudan_cagrisidir(sayfa, motorlar):
    from hrma.api_turbopompa import design_report
    k = motorlar['liquid']
    y = sayfa.evaluate("(({motor, ...y}) => y)("
                       "HRMAAnaliz.durum('turbopompa').y)")
    kimlik = y.pop('source_identity')
    assert kimlik['result_id'] == k['sonuc']['motor_geometry']['identity'][
        'result_id']
    m = json.loads(json.dumps(design_report(
        k['sonuc'], 'liquid', {'gimbal_range': y['mount'].get(
            'gimbal_range')})))
    ayni = y == m
    assert ayni


def test_tablo_hucreleri_uc_yanitinin_sayilaridir(sayfa, motorlar):
    y = sayfa.evaluate("(({motor, ...y}) => y)("
                       "HRMAAnaliz.durum('turbopompa').y)")
    f, o = y['pumps']['fuel'], y['pumps']['ox']
    for satir, al in {
            'p-devir': lambda p: _tr(p['speeds']['engine_rpm'], 0) + 'rpm',
            'p-devirTasarim': lambda p: _tr(p['speeds']['design_rpm'], 0)
            + 'rpm',
            'p-kademe': lambda p: _tr(p['stage_count'], 0),
            'p-cark': lambda p: _tr(p['impeller']['diameter_mm'], 1) + 'mm',
            'p-npshVar': lambda p: _tr(p['npsh']['available_m'], 1) + 'm',
            'p-npshGerek': lambda p: _tr(p['npsh']['required_m'], 1) + 'm',
            'p-aciCikis': lambda p: _tr(p['impeller']['angle_exit_deg'], 1)
            + '°',
            'p-kutle': lambda p: _tr(p['mass']['rotating_kg'], 2) + 'kg',
            'p-kritik1': lambda p: (
                '≤' if p['critical_speed']['bound'] == 'upper' else '')
            + _tr(p['critical_speed']['first_rpm'], 0) + 'rpm'}.items():
        assert _hucre(sayfa, satir)[1:3] == [_duz(al(f)), _duz(al(o))], satir
    t = y['turbine']
    assert _hucre(sayfa, 't-guc')[1:3] == [
        _duz(_tr(t['power'][k], 1)) + 'kW' for k in ('available_kw',
                                                    'required_kw')]
    assert _hucre(sayfa, 't-devir')[1:3] == [
        _duz(_tr(t['speeds'][k], 0)) + 'rpm' for k in ('design_rpm',
                                                      'engine_rpm')]
    # Motor sonucunun türbini tek kademeli değildir: fark gizlenmez.
    assert _hucre(sayfa, 't-kademe')[1:3] == ['1', '3']
    pd = motorlar['liquid']['sonuc']['feed_system']['pressure_drops']
    for q, hat in (('fuel', 'fuel_line'), ('ox', 'oxidizer_line')):
        h = _hucre(sayfa, 'h-' + q)
        assert h[2] == _duz(_tr(pd[hat]['line_diameter_mm'], 0)) + 'mm'
        assert h[4] == _duz(_tr(pd[hat]['line_velocity_m_s'], 1)) + 'm/s'
        assert h[5] == _duz(_tr(pd[hat]['feed_lines'], 2)) + 'bar'
        assert h[8] == h[10] == '–'         # yol yokken gerilme, frekans boş


def test_hukum_tutmayan_denetimleri_sayar(sayfa):
    n = sayfa.evaluate("HRMAAnaliz.durum('turbopompa').y.checks"
                       ".filter(c => c.met === false).length")
    assert n > 0
    assert f'{n} denetim tutmuyor' in sayfa.inner_text('.an-huk h2')
    assert 'Ön boyutlandırma' in sayfa.inner_text('.an-huk h2')
    assert sayfa.evaluate("document.querySelectorAll("
                          "'tr.g3-warning').length") == n
    m = sayfa.inner_text('.an-huk p')
    assert 'gerçek bir turbopompayla karşılaştırılmadı' in m


def test_tipik_malzeme_ve_eksik_girdi_adiyla(sayfa):
    sayfa.evaluate("document.querySelector('details.an-ay').open = true")
    sayfa.wait_for_selector('.an-ay table')
    m = sayfa.inner_text('.an-ay')
    assert m.count('tipik değer, motor vermiyor') == 6
    assert '713C yerine 718' in m
    p = sayfa.inner_text('.pano')
    for a in ('Eyleyici kolu', 'Gimbal malzemesi', 'Hat yük çarpanı'):
        assert a in p.split('Eksik girdi:')[1].split('\n')[0]


# --- T14: kesit -------------------------------------------------------------
@pytest.mark.parametrize('pompa', ('ox', 'fuel'))
def test_kesit_olcekli_ve_butun_parcalarla(sayfa, pompa):
    sayfa.click(f'.hap [data-k={pompa}]')
    K = sayfa.evaluate(f"HRMAAnaliz.durum('turbopompa').y.pumps.{pompa}"
                       ".section")
    kutu = sayfa.evaluate("""() => { const l = [...document.querySelectorAll(
      '.an-sahne path[data-p]')].map(e => [e.dataset.p, e.getBBox()]);
      return l.map(([p, b]) => [p, b.x, b.y, b.width, b.height]); }""")
    assert sorted(b[0] for b in kutu) == sorted(p['id'] for p in K['parts'])
    x0, x1 = min(b[1] for b in kutu), max(b[1] + b[3] for b in kutu)
    y0, y1 = min(b[2] for b in kutu), max(b[2] + b[4] for b in kutu)
    boy = K['x_mm'][1] - K['x_mm'][0]
    # iki eksende aynı ölçek: oran bozulmaz
    r = [max(q[1] for p in K['parts'] for g in (p[a] or p['polygons'])
             for q in g['outer']) for a in ('polygons', 'polygons_lower')]
    assert max(r) == pytest.approx(K['r_max_mm'], abs=1e-3)
    assert (x1 - x0) / (y1 - y0) == pytest.approx(boy / sum(r), rel=0.01)
    # parçanın üstüne gelince adı ve malzemesi okunur
    m = next(p for p in K['parts'] if p['role'] == 'shaft')
    b = next(b for b in kutu if b[0] == m['id'])
    svg = sayfa.locator('.an-sahne svg').bounding_box()
    sayfa.mouse.move(svg['x'] + b[1] + b[3] / 2, svg['y'] + b[2] + b[4] * .4)
    assert 'Mil' in sayfa.inner_text('.an-oku')
    assert _duz(_tr(sayfa.evaluate(
        f"HRMAAnaliz.durum('turbopompa').y.pumps.{pompa}.speeds.design_rpm"),
        0)) in _duz(sayfa.inner_text('.dortlu'))


# --- T15: yerleşim ----------------------------------------------------------
@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_tasma_ham_metin_ve_konsol(tarayici, motorlar, dil):
    s = _ac(tarayici, motorlar['liquid'], dil)
    _kos(s)
    for w, h in ((1280, 800), (1440, 900), (1920, 1080), (760, 900)):
        s.set_viewport_size({'width': w, 'height': h})
        for acik in ('false', 'true'):
            s.evaluate("document.querySelector('details.an-ay').open = "
                       + acik)
            s.wait_for_timeout(200)
            assert max(s.evaluate(TASMA)) <= 0, (w, acik)
        assert s.evaluate(HAM) == []
        # menü adı kutusuna sığar
        assert s.evaluate("(e => e.scrollWidth - e.clientWidth)("
                          "document.querySelector('[data-an=turbopompa]'))"
                          ) <= 0
    assert s.hatalar == []
    s.context.close()


def test_koruk_dayanmayan_aci_ekranda_sinirla_yazar(tarayici, motorlar):
    s = _ac(tarayici, motorlar['liquid'])
    s.click('.an-yan summary')
    for a, v in (('gimbal_range', '8'), ('gimbal_actuator_arm_mm', '255'),
                 ('line_load_factor_g', '10')):
        s.fill(f'#anf_turbopompa_{a}', v)
    s.select_option('#anf_turbopompa_gimbal_material', 'inconel_718')
    # iş yolu dört girdiyle açılır; ret süreçte değil kartta yazılır
    _kos(s)
    y = s.evaluate("HRMAAnaliz.durum('turbopompa').y.lines.route")
    assert y['reason_code'] == 'bellows_angle'
    m = s.inner_text('.pano')
    assert f"±{_tr(y['largest_angle_deg'], 1)}°" in m
    assert _hucre(s, 'h-ox')[8] == '–'
    assert s.hatalar == []
    s.context.close()


def test_tartim_satiri_yalniz_istenince_ve_reddi_nedenle(tarayici, motorlar):
    """Tartımın kendisi iki dakikadır (kanıt: ``olcum.json``); burada o
    koşunun kütleleri yanıta konur, satırın yazımı sınanır."""
    s = _ac(tarayici, motorlar['liquid'])
    _kos(s)
    assert s.query_selector("[data-satir='p-kutleBirim']") is None
    s.evaluate("""() => { const y = HRMAAnaliz.durum('turbopompa').y;
      y.pumps.fuel.mass.drawn = {status: 'not_evaluated',
        reason_code: 'solid_not_built', basis: 'x', fields: []};
      y.pumps.ox.mass.drawn = {status: 'ok', total_kg: 5.207077051262046};
      HRMAAnaliz.yanitKoy('turbopompa', y); }""")
    h = _hucre(s, 'p-kutleBirim')
    assert h[1].startswith('tartılamadı') and h[2] == '5,21kg'
    assert s.hatalar == [] and s.evaluate(HAM) == []
    s.context.close()


# --- T6, T8: gerçek iş ------------------------------------------------------
def test_is_kosar_durur_ve_sonucu_yazar(tarayici, motorlar):
    s = _ac(tarayici, motorlar['liquid'])
    s.click('.an-yan summary')
    for a, v in (('gimbal_range', '5'), ('gimbal_actuator_arm_mm', '255'),
                 ('line_load_factor_g', '10')):
        s.fill(f'#anf_turbopompa_{a}', v)
    s.select_option('#anf_turbopompa_gimbal_material', 'inconel_718')
    s.click('[data-kos]')
    s.wait_for_timeout(3000)
    t0 = time.monotonic()
    s.click('[data-dur]')
    s.wait_for_function("HRMAAnaliz.durum('turbopompa').hal === 'bos'",
                        timeout=5000)
    assert time.monotonic() - t0 <= 2.0
    _kos(s)
    r = s.evaluate("HRMAAnaliz.durum('turbopompa').y.lines.route")
    assert r['status'] == 'ok'
    for q in ('fuel', 'ox'):
        l = [z for z in r['runs'] if z['side'] == q and z['sustained_mpa']]
        h = _hucre(s, 'h-' + q)
        assert h[8] == _duz(_tr(max(z['sustained_mpa'] for z in l), 0)
                            ) + 'MPa'
        assert h[10] == _duz(_tr(min(z['first_modes_hz'][0] for z in l), 0)
                             ) + 'Hz'
    assert 'Frekans doğrulanmadı' in s.inner_text('.pano')
    assert s.hatalar == [] and s.evaluate(HAM) == []
    s.context.close()


# --- T13: sözlük ------------------------------------------------------------
def _sozluk():
    m = SOZLUK.read_text(encoding='utf-8')
    en, tr = m.split('        tr: {')
    al = lambda b: dict(re.findall(r'^\s+"((?:[^"\\]|\\.)+)": "((?:[^"\\]|\\.)*)"',
                                   b, re.M))
    return al(en), al(tr)


def test_sozluk_iki_dilde_ayni_anahtar_ve_yer_tutucu():
    en, tr = _sozluk()
    assert list(en) == list(tr) and len(en) > 150
    for k in en:
        assert en[k] and tr[k]
        assert set(re.findall(r'\{\w+\}', en[k])) == set(
            re.findall(r'\{\w+\}', tr[k])), k
    # kod adı, emoji ve ünlem ekrana çıkmaz
    for v in [*en.values(), *tr.values()]:
        assert not re.search(r'[\U0001F300-\U0001FAFF]|!|_', v), v


def test_ucun_her_kodu_ekranda_cumledir():
    """Uçtaki her neden, denetim, rol kodu sözlükte."""
    from hrma.analysis.turbopump_housing import ROLE_COLOR
    from hrma.analysis.turbopump_layout import PUMP_MATERIAL_RULE
    en, _ = _sozluk()
    m = API.read_text(encoding='utf-8')
    denetim = set(re.findall(r"ekle\('(\w+)'", m))
    assert denetim and not [d for d in denetim if f'ui.tp.c.{d}' not in en]
    neden = set(re.findall(r"_missing\(\s*'(\w+)'", m)) - {
        'line_inputs', 'not_requested'}
    neden |= {'gear_not_sized', 'not_evaluated_elongation_missing'}
    assert not [n for n in neden if f'ui.tp.neden.{n}' not in en]
    assert not [r for r in ROLE_COLOR if f'ui.tp.rol.{r}' not in en]
    assert not [r for r in [*PUMP_MATERIAL_RULE, 'pump_housing', 'disc',
                            'turbine_housing'] if f'ui.tp.m.{r}' not in en]
    for a in set(re.findall(r"(?:progress|say)\('(\w+)'", m)):
        assert f'ui.az.is.{a}' in en, a
    ret = set(re.findall(r"DesignRefused\(\s*'(\w+)'", m))
    assert not [r for r in ret if f'ui.tp.ret.{r}' not in en]
