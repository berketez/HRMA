"""KAYIP YOK: eski /solid ve /liquid sayfasının sonuç kalemleri yeni ekranda.

Sayılar yanıttan okunup ekrandaki metinle karşılaştırılır; henüz yanıtta
olmayan bloklar (22 Aralık modülleri) örnek yanıta eklenerek denenir.
"""
import json
import re
from pathlib import Path
from urllib.parse import quote

import pytest

KOK = Path(__file__).resolve().parents[2]
KATI = KOK / 'hrma/static/ui/js/kati'
HAZIR = "document.documentElement.dataset.hazir === '1'"
BITTI = ("window.currentResults && "
         "!document.querySelector('#hesapla').disabled")
ORNEK = {'kati': 'Example Solid KNDX BATES 75mm',
         'sivi': 'Example Liquid LOX-RP1 25kN'}
HAM = ('undefined', 'NaN', '[object', 'Infinity', 'ui.', 'liq.', 'null')


@pytest.fixture(scope='module', autouse=True)
def plan_birimi():
    """CAD planı v2 ``unit`` yerine ``units`` yayımlar; ``/api/ui/cad-plan``
    eski adı okur (yama: A18 01-cad-plan-v2-ekrana / A27 01-cad-plan-birimi)."""
    import hrma.export.motor_assembly as ma
    asil = ma.build_plan

    def birimli(*a, **k):
        p = asil(*a, **k)
        if 'unit' not in p and isinstance(p.get('units'), dict):
            p['unit'] = p['units']['length']
        return p
    ma.build_plan = birimli
    yield
    ma.build_plan = asil


def tr(v, d):
    t = f'{v:.{d}f}'
    e, _, k = t.partition('.')
    if len(e) > 4:
        e = re.sub(r'(?<=\d)(?=(\d{3})+$)', '\u202f', e)
    return e + (',' + k if k else '')


def ac(tarayici, tur, dil='tr', ekle=None, proje=None, en=1440):
    b, taban = tarayici
    s = b.new_context(viewport={'width': en, 'height': 900}).new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    if ekle:
        def yanit(yol):
            c = yol.fetch()
            y = c.json()
            ekle(y)
            yol.fulfill(response=c, json=y)
        s.route('**/calculate_*', yanit)
    s.goto(f'{taban}/yeni/{tur}?project={quote(proje or ORNEK[tur])}')
    s.wait_for_function(HAZIR)
    s.click('#hesapla')
    s.wait_for_function(BITTI, timeout=90000)
    s.evaluate("location.hash = '#sonuc'")
    s.wait_for_selector('.sonuc [data-bol=genel]')
    return s


def bolum(s, k):
    s.evaluate(f"document.querySelector('.sonuc [data-bol={k}]').click()")
    s.wait_for_function(f"document.querySelector('#b-{k}').innerText.length > 20")
    return re.sub(r'\s+', ' ', s.inner_text('#b-' + k).replace('\u202f', ' '))


def duz(v, d):
    return tr(v, d).replace('\u202f', ' ')


@pytest.fixture(scope='module')
def kati(tarayici):
    s = ac(tarayici, 'kati')
    yield s
    s.context.close()


@pytest.fixture(scope='module')
def sivi(tarayici):
    s = ac(tarayici, 'sivi')
    yield s
    s.context.close()


# ---------- sözlükler ----------
@pytest.mark.parametrize('dosya', ['sivi_sozluk.js', 'kararlilik.js'])
def test_bolum_sozlugu_iki_dilde_ayni(dosya):
    s = (KATI / dosya).read_text(encoding='utf-8')
    a, b = s.index('en: {'), s.index('tr: {')
    al = lambda p: re.findall(r"""["'](ui\.(?:sb|kr)\.[\w.]+)["']\s*:""", p)  # noqa: E731
    en, turk = al(s[a:b]), al(s[b:])
    assert len(en) > 40 and sorted(set(en)) == sorted(set(turk))
    assert len(en) == len(set(en)), 'yinelenen anahtar'


def test_deger_yoksa_sifir_yazilmaz():
    """null × 1000 = 0: birim çevrimi yalnız parca.js kat() ile yapılır."""
    for ad in ('bloklar.js', 'sivi_bolumler.js', 'kararlilik.js'):
        s = (KATI / ad).read_text(encoding='utf-8')
        kotu = re.findall(r"\bn\([a-z]\w*\.[\w.]+ [*/] ", s)
        assert not kotu, (ad, kotu)


# ---------- katı ----------
def test_kati_tane_kesiti_fea(kati):
    ilk = bolum(kati, 'tanefea')
    assert 'pay' not in ilk            # koşmadan hüküm yok
    with kati.expect_response('**/api/fea/planar-grain', timeout=90000) as r:
        kati.click('[data-fea-kos]')
    f = r.value.json()['fea']
    kati.wait_for_selector('#b-tanefea .mesh canvas', timeout=60000)
    m = bolum(kati, 'tanefea')
    assert duz(f['bore']['strain_margin'], 2) in m
    assert duz(100 * f['bore']['strain_capability'], 2) in m
    assert duz(f['scalars']['von_mises_gauss_max_pa'] / 1e6, 1) + ' MPa' in m
    assert kati.hatalar == []


def test_kati_kararlilik_yanittan(kati):
    y, m = kati.evaluate('window.currentResults'), bolum(kati, 'kararlilik')
    for kip in y['acoustic_modes']['modes']:
        assert kip['label'] in m and duz(kip['frequency_hz'], 0) in m
    b = y['combustion_stability']['bulk_mode']
    assert duz(b['burn_rate_exponent'], 3) in m
    assert 'değerlendirilmedi' in m    # QSHOD: ölçüm yok, hüküm yok


def test_yanma_katsayisi_kirpilmaz(kati):
    # adresle geçiş: yazılımla çizen tarayıcı yük altında kare veremeyip
    # Playwright'ın "kararlı öğe" beklemesini düşürüyor (GPU'lu Chrome'da 0,6
    # saniyede 73 kare ölçüldü; sayfa takılmıyor)
    kati.evaluate("location.hash = '#calisma'")
    e = kati.locator('#burn_rate_a')
    assert float(e.input_value()) == pytest.approx(0.0007876)
    kati.evaluate("""async () => (await import('/static/ui/js/kati/form.js'))
        .alanaGit('burn_rate_a')""")
    kati.wait_for_selector('#burn_rate_a')
    sig = kati.evaluate("(() => { const e = document.querySelector("
                        "'#burn_rate_a'); return [e.scrollWidth, e.clientWidth];"
                        " })()")
    assert sig[1] > 0 and sig[0] <= sig[1]
    kati.evaluate("location.hash = '#sonuc'")


@pytest.mark.parametrize('tur', ['kati', 'sivi'])
def test_form_sifirlama_projeyi_yazmaz(tarayici, tur):
    b, taban = tarayici
    s = b.new_context().new_page()
    s.set_default_timeout(90000)
    yazma = []
    s.on('request', lambda r: '/api/projects/save' in r.url and yazma.append(r))
    s.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    form = ("Object.fromEntries([...document.querySelectorAll('#form input,"
            "#form select')].map(e => [e.id, e.type === 'checkbox' ? e.checked"
            " : e.value]))")
    s.goto(f'{taban}/yeni/{tur}')
    s.wait_for_function(HAZIR)
    # itici özellikleri sunucudan sonradan dolar; form o zaman oturur
    s.wait_for_load_state('networkidle')
    acilis = s.evaluate(form)
    s.goto(f'{taban}/yeni/{tur}?project={quote(ORNEK[tur])}')
    s.wait_for_function(HAZIR)
    assert s.evaluate(form) != acilis
    s.evaluate("document.querySelector('[data-is=sifirla]').click()")
    s.wait_for_selector('dialog button, [role=dialog] button')
    s.evaluate("""[...document.querySelectorAll('button')].find(
        e => e.textContent.trim() === 'Sıfırla').click()""")
    s.wait_for_url(f'**/yeni/{tur}')
    s.wait_for_function(HAZIR)
    s.wait_for_load_state('networkidle')
    assert s.evaluate(form) == acilis and not yazma
    s.context.close()


# ---------- sıvı ----------
def test_sivi_cevrim_ve_kisma(sivi):
    y, m = sivi.evaluate('window.currentResults'), bolum(sivi, 'cevrim')
    c = y['detailed_feed_system']['engine_cycle_solution']
    for v, d in ((c['pump_power_total_W'] / 1000, 1),
                 (c['pump_discharge_fuel_bar'], 1),
                 (c['pump_discharge_ox_bar'], 1), (c['isp_engine_vac_s'], 1),
                 (c['secondary_exhaust_isp_vac_s'], 1)):
        assert duz(v, d) in m
    n = sum(p['chug_loop_verdict'] == 'unstable'
            for p in y['throttle_map']['points'])
    assert n and m.count('kararsız') == n


def test_sivi_turbopompa_besleme_enjektor(sivi):
    y = sivi.evaluate('window.currentResults')
    a, m = y['detailed_feed_system']['turbopump_analysis'], bolum(sivi, 'turbo')
    for p in ('oxidizer_pump', 'fuel_pump'):
        assert duz(a[p]['rotational_speed'], 0) in m
        assert duz(a[p]['npsh_available'], 2) in m
    m = bolum(sivi, 'besleme')
    for hat in ('oxidizer_line', 'fuel_line'):
        for k in ('filters', 'feed_lines', 'injector'):
            assert duz(y['feed_system']['pressure_drops'][hat][k], 2) + ' bar' in m
    assert duz(y['propellant_tanks']['oxidizer_tank']['structural']['tank_mass'],
               1) in m
    m, i = bolum(sivi, 'enjektor'), y['injector_design']
    assert duz(i['fuel_orifice_diameter_mm'], 3) in m


def test_sivi_yapi_kutle_verim_imalat(sivi):
    y = sivi.evaluate('window.currentResults')
    s, m = y['structural_analysis'], bolum(sivi, 'yapi')
    for k in s['chamber_structure']['wall_layers']:
        assert duz(k['safety_factor'], 2) in m
    assert duz(s['design_requirements']['proof_pressure'], 1) in m
    m = bolum(sivi, 'kutle')
    for v in y['component_sizing']['component_masses'].values():
        assert v is None or duz(v, 1) in m
    # Y7: baş taraf ve plaka montajdan tartılır; örnekte eksik parça yok
    assert 'Baş taraf ve birleşimler' in m and 'tartılmadı' not in m
    assert duz(y['efficiency_breakdown']['applied_delivery_efficiency_pct'],
               1) in bolum(sivi, 'verim')
    f = y['manufacturing_analysis']['critical_tolerances']['features']
    m = bolum(sivi, 'imalat')
    for t in f.values():
        assert duz(t['nominal_mm'], 2) in m


def test_sivi_kararlilik_gecikmeye_bagli_hukum(sivi):
    y, m = sivi.evaluate('window.currentResults'), bolum(sivi, 'kararlilik')
    s = y['combustion_analysis']['stability_analysis']
    assert duz(s['chug_loop']['frequency_hz'], 1) + ' Hz' in m
    if s['chug_loop']['tau_choice_sensitivity']['verdict_is_tau_sensitive']:
        assert 'Hüküm gecikmeye bağlı' in m


def test_blok_yoksa_bolumu_de_yok(sivi):
    k = sivi.evaluate("[...document.querySelectorAll('.sonuc [data-bol]')]"
                      '.map(b => b.dataset.bol)')
    assert 'gecici' not in k
    m = bolum(sivi, 'cevrim') + bolum(sivi, 'turbo') + bolum(sivi, 'besleme')
    for ad in ('Batarya', 'Açık genleştirici', 'İndüser, çark', 'Oda başına'):
        assert ad not in m
    assert sivi.hatalar == []


# ---------- henüz bağlanmamış bloklar ----------
T = [0.0, 0.1, 0.2, 0.3]
BLOK = {
    'start_transient': {
        'status': 'ok', 't_s': T, 'chamber_pressure_pa': [1e5, 2e6, 54.1e5, 5e6],
        'ignition_time_s': 0.062, 'time_to_90_percent_s': 0.425,
        'peak_pressure_pa': 54.1e5, 'overshoot_fraction': 0.082,
        'hard_start': {'verdict': 'ok', 'charge_pressure_bar': 57.3,
                       'limit_pressure_bar': 75.0}},
    'shutdown_transient': {
        'status': 'ok', 't_s': T, 'chamber_pressure_pa': [5e6, 4e6, 2e5, 1e5],
        'tail_off': {'time_to_10_percent_s': 0.1047,
                     'cutoff_impulse_n_s': 2291.25}},
    'restart_budget': {
        'status': 'ok', 'ignitions': 4, 'limiting': 'pressurant',
        'per_restart_total_kg': 303.7, 'overhead_fraction': 0.0115,
        'resources': {'pressurant': 4.19, 'igniter': 6.0}},
    'throttle_envelope': {'vacuum': {
        'status': 'ok', 'minimum_thrust_fraction': 0.58,
        'limiting': 'low_frequency',
        'limits': [{'name': 'low_frequency', 'status': 'ok',
                    'thrust_fraction': 0.58},
                   {'name': 'cooling', 'status': 'not_evaluated'}]}},
    'gimbal_hardware': {'load_cases': [
        {'name': 'nominal', 'gimbal_angle_deg': 0.0, 'side_N': 0.0,
         'actuator_force_N': 394.7, 'pivot_reaction_N': 29764.4,
         'max_bolt_tension_N': 3671.2, 'stroke_full_travel_m': 0.0}]},
    'turbopump_design': {'fuel_pump': {
        'inducer': {'blade_count': 3, 'inlet': {'tip_diameter_m': 0.0207}},
        'impeller': {'exit': {'diameter_m': 0.0309}}}}}
CEVRIM = {
    'electric_drive': {'status': 'ok', 'battery_power_W': 82461.3,
                       'overall_efficiency': 0.931, 'heat_loss_W': 5689.8},
    'battery': {'status': 'ok', 'mass_kg': 19.09, 'limited_by': 'energy',
                'power_limited_mass_kg': 13.05, 'energy_limited_mass_kg': 19.09,
                'energy_delivered_j': 12369195.0, 'duration_s': 150.0},
    'multi_chamber': {'status': 'ok', 'n_chambers': 4, 'n_preburners': 1,
                      'mdot_total_kg_s': 10.0, 'thrust_total_n': None,
                      'per_chamber': {'mdot_kg_s': 2.479, 'mr': 2.3,
                                      'pressure_bar': 50.0, 'thrust_n': None}}}
YF = {'status': 'ok', 'modes': [
    {'label': '1T', 'azimuthal_m': 1, 'radial_nodes': 0, 'axial_j': 0,
     'cylinder_frequency_hz': 5597.0, 'contour_frequency_hz': 5654.0,
     'growth_rate_min_1_s': -645.0, 'growth_rate_max_1_s': 1053.0,
     'growth_rate_nominal_min_1_s': -292.0, 'growth_rate_nominal_max_1_s': 399.0,
     'driven_share': 0.5}],
    'correlation': {'n': 1.23, 'tau_s': 6.2e-5, 'relative_spread_wide': 0.5}}


def _ekle(y):
    y.update(BLOK)
    y['detailed_feed_system']['engine_cycle_solution'].update(CEVRIM)
    y['combustion_analysis']['stability_analysis']['high_frequency'] = YF


def test_bloklar_yanita_girince_gorunur(tarayici):
    s = ac(tarayici, 'sivi', ekle=_ekle)
    m = bolum(s, 'gecici')
    for metin in ('54,1 bar', '2291 N·s', '62 ms', '%58', 'hesaplanmadı',
                  '303,7 kg', 'Basınçlandırma gazı'):
        assert metin in m, metin
    m = bolum(s, 'cevrim')
    assert '82,5 kW' in m and '19,1 kg' in m and '3,44 kWh' in m
    assert '4 oda' in m and '0,0 kN' not in m      # itki null: satır yok
    m = bolum(s, 'kararlilik')
    assert '5654' in m and '-292 … 399'.replace('-', '−') in m
    assert 'bu sonuçta modellenmedi' not in m
    assert 'İndüser' in bolum(s, 'turbo') and '29 764' in bolum(s, 'besleme')
    assert s.hatalar == []
    s.context.close()


def test_katida_blok_gelince_yuksek_frekans_ve_atesleme(tarayici):
    kip = dict(YF['modes'][0], contour_frequency_hz=4336.0)
    for k in list(kip):
        if k.startswith('growth') or k == 'driven_share':
            kip[k] = None

    def ekle(y):
        y['combustion_stability']['high_frequency'] = {
            'status': 'not_evaluated', 'modes': [kip], 'correlation': None}
        y['start_transient'] = BLOK['start_transient']
    s = ac(tarayici, 'kati', ekle=ekle)
    m = bolum(s, 'kararlilik')
    assert '4336' in m and 'büyüme hızı verilmez' in m
    assert '54,1 bar' in bolum(s, 'gecici')
    assert s.hatalar == []
    s.context.close()


def test_degerlendirilmeyen_blok_eksik_girdiyi_soyler(tarayici):
    def ekle(y):
        y['start_transient'] = {'status': 'not_evaluated',
                                'missing': ['line_length_m', 'ignition_delay_s']}
    s = ac(tarayici, 'sivi', ekle=ekle)
    m = bolum(s, 'gecici')
    assert 'hat boyu' in m and 'ateşleme gecikmesi' in m and ' 0,0' not in m
    s.context.close()


@pytest.mark.parametrize('tur', ['kati', 'sivi'])
@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_butun_bolumler_ham_deger_tasma_kucuk_yazi_yok(tarayici, tur, dil):
    s = ac(tarayici, tur, dil, en=1280, ekle=_ekle if tur == 'sivi' else None)
    for k in s.evaluate("[...document.querySelectorAll('.sonuc [data-bol]')]"
                        '.map(b => b.dataset.bol)'):
        m = bolum(s, k)
        for ham in HAM:
            assert ham not in m, (k, ham)
        o = s.evaluate("""() => [document.documentElement.scrollWidth - innerWidth,
            [...document.querySelectorAll('.sonuc *')].filter(e =>
              e.getClientRects().length && [...e.childNodes].some(n =>
                n.nodeType === 3 && n.textContent.trim()) &&
              parseFloat(getComputedStyle(e).fontSize) < 12).length]""")
        assert o[0] <= 0 and o[1] == 0, (k, o)
    assert s.hatalar == []
    s.context.close()
