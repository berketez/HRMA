"""Analiz ekranı gerçek tarayıcıda: istek eşitliği, sayılar, haller, yerleşim.

İstek eşitliği: eski sayfa ve yeni ekran aynı hesap yanıtıyla sürülür, panel
isteklerinin gövdesi yakalanır ve metin olarak kıyaslanır. Motor hesabı bir
kez gerçekten koşar (eski sayfada); yeni ekrana aynı yanıt verilir.
"""
import json
import math
import re
import urllib.request
from pathlib import Path
from urllib.parse import quote

import pytest

KOK = Path(__file__).resolve().parents[2]

#: Yüklü makinede ilk hibrit hesabı 170 s'yi aştı (22 Ara, yük 39): bekleme payı
SABIR_S = 600

ORNEK = {'hybrid': 'Example Hybrid N2O-HTPB 3kN',
         'solid': 'Example Solid KNDX BATES 75mm',
         'liquid': 'Example Liquid LOX-RP1 25kN'}
HESAP = {'hybrid': '/calculate', 'solid': '/calculate_solid',
         'liquid': '/calculate_liquid'}
HESAPLA = {'hybrid': '() => { calculate(); }',
           'solid': '() => { calculateSolid(); }',
           'liquid': '() => { calculateLiquid(); }'}
#: Yeni ekranda bu uçlar iş yolundan çağrılır; karşılaştırılan, işin taşıdığı
#: gövdedir (metin olarak).
IS_UCU = '/api/analysis-jobs'
IS_TURU = {'cfd': '/api/cfd/nozzle', 'fea_structural': '/api/fea/structural',
           'fea_thermal': '/api/fea/thermal'}
PANEL_UCLARI = ('/api/cfd/nozzle', '/api/fea/structural', '/api/fea/thermal',
                '/api/analysis/wall-profile', '/api/slosh-analysis',
                '/api/uncertainty-analysis', '/parametric-analysis')

merkez = lambda b, a, alan=(): (                                # noqa: E731
    '([b, a, l]) => { AnalysisCenter.select(b, a); l.forEach(([k, v]) => {'
    'const e = document.getElementById(AnalysisCenter._fieldDomId(b, a, k));'
    'e.value = v; e.dispatchEvent(new Event("change")); });'
    'AnalysisCenter.run(); }', [b, a, list(alan)])
mc = lambda d, t: (                                             # noqa: E731
    '([d, t]) => { document.getElementById("uq_level").value = d;'
    'document.getElementById("uq_seed").value = t; UncertaintyPanel.run(); }',
    [d, t])
calk = lambda a, b, y: (                                        # noqa: E731
    '([a, b, y]) => { [["clk_geff_min", a], ["clk_geff_max", b],'
    '["clk_yontem", y]].forEach(([k, v]) => {'
    'document.getElementById(k).value = v; });'
    'document.getElementById("clk_hesapla").click(); }', [a, b, y])
CALK_VARSAYILAN = ('() => document.getElementById("clk_hesapla").click()',
                   None)
tarama = lambda tip, *a: (                                      # noqa: E731
    '([t, l]) => { const e = document.getElementById("param_type");'
    'e.value = t; ["param_start", "param_end", "param_steps"].forEach('
    '(k, i) => { if (l[i] === undefined) return;'
    'const q = document.getElementById(k); q.value = l[i];'
    'q.dispatchEvent(new Event("change")); }); runParametricAnalysis(); }',
    [tip, list(a)])

#: ad -> (motor, analiz, yeni ekranın alanları, eski sayfadaki eylem)
SENARYO = {
    'cfd_sivi': ('liquid', 'cfd', {}, merkez('nozzle_flow', 'cfd')),
    'cfd_hibrit': ('hybrid', 'cfd', {}, merkez('nozzle_flow', 'cfd')),
    'cfd_kati': ('solid', 'cfd', {}, merkez('nozzle_flow', 'cfd')),
    # Viskoz seçenek burada yok: yeni ekran onu ayrı işle çözer (Y5,
    # tests/ui/test_ui_v310_yg_y5_viskoz.py), eski sayfa aynı gövdede yollar.
    'cfd_ince': (
        'hybrid', 'cfd',
        {'resolution': 'standard', 'P_ambient_Pa': '5000', 'Pb_Pa': '40000',
         'separation_factor': '0.35'},
        merkez('nozzle_flow', 'cfd', [
            ('resolution', 'standard'), ('P_ambient_Pa', '5000'),
            ('Pb_Pa', '40000'), ('separation_factor', '0.35')])),
    'yapisal_sivi': ('liquid', 'yapisal', {}, ('() => FeaPanel.run()', None)),
    'yapisal_hibrit': ('hybrid', 'yapisal', {},
                       ('() => FeaPanel.run()', None)),
    'yapisal_kati': ('solid', 'yapisal', {},
                     merkez('chamber_nozzle_wall', 'structural')),
    'isil_hibrit': ('hybrid', 'isil', {},
                    ('() => { ThermalFeaPanel.run(); }', None)),
    'isil_hibrit_soguk': (
        'hybrid', 'isil', {'ortam': '253.15'},
        ('() => { document.getElementById("fea_t_ambient").value = "253.15";'
         'ThermalFeaPanel.run(); }', None)),
    'calkanti_sivi': ('liquid', 'calkanti', {}, CALK_VARSAYILAN),
    'calkanti_hibrit_aralik': (
        'hybrid', 'calkanti',
        {'geff_min': '5', 'geff_max': '40', 'yontem': 'sayisal'},
        calk('5', '40', 'sayisal')),
    'mc_sivi': ('liquid', 'belirsizlik', {}, mc('fast', '42')),
    'mc_hibrit': ('hybrid', 'belirsizlik', {}, mc('fast', '42')),
    'mc_kati_1000_tohum7': ('solid', 'belirsizlik',
                            {'level': 'engineering', 'seed': '7'},
                            mc('engineering', '7')),
    'tarama_of_varsayilan': ('hybrid', 'tarama', {}, tarama('of_ratio')),
    'tarama_oda_basinci': (
        'hybrid', 'tarama',
        {'param_type': 'chamber_pressure', 'param_start': '20',
         'param_end': '45', 'param_steps': '6'},
        tarama('chamber_pressure', '20', '45', '6')),
}


class Yakalayici:
    """Panel isteklerini toplar, hesabı bir kez koşup saklar."""

    def __init__(self, kayit):
        self.kayit, self.istek, self.gecir = kayit, [], False
        self.hesap = {}

    def __call__(self, rota):
        yol = '/' + rota.request.url.split('/', 3)[3].split('?')[0]
        tur = next((t for t, u in HESAP.items() if u == yol), None)
        if tur:
            self.hesap.setdefault(tur, rota.request.post_data)
            if tur not in self.kayit:
                istek = urllib.request.Request(
                    rota.request.url, rota.request.post_data.encode(),
                    {'Content-Type': 'application/json'})
                with urllib.request.urlopen(istek, timeout=SABIR_S) as r:
                    self.kayit[tur] = r.read().decode()
            rota.fulfill(status=200, content_type='application/json',
                         body=self.kayit[tur])
        elif yol == IS_UCU and rota.request.method == 'POST':
            ham = rota.request.post_data
            tur = json.loads(ham)['kind']
            bas = ham.index('"request":') + len('"request":')
            self.istek.append((IS_TURU.get(tur, tur),
                               ham[bas:ham.rindex(',"source_identity":')]))
            if self.gecir:
                rota.continue_()
            else:
                rota.fulfill(status=503, content_type='application/json',
                             body='{"status":"error","error":"kesildi"}')
        elif yol in PANEL_UCLARI and rota.request.method == 'POST':
            self.istek.append((yol, rota.request.post_data))
            if yol == '/api/analysis/wall-profile' or self.gecir:
                rota.continue_()
            else:                    # hesap koşmaz: yalnız gövde aranır
                rota.fulfill(status=503, content_type='application/json',
                             body='{"status":"error","error":"kesildi"}')
        else:
            rota.continue_()


def _sayfa(b, y, w=1440, h=900, dil='tr'):
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.route('**/*', y)
    return s


def _hazir(s):
    s.wait_for_function("document.documentElement.dataset.hazir === '1'",
                        timeout=SABIR_S * 1000)


@pytest.fixture(scope='module')
def kayit():
    return {}


def _analiz(tarayici, kayit, tur, **k):
    b, taban = tarayici
    y = Yakalayici(kayit)
    s = _sayfa(b, y, **k)
    s.goto(f'{taban}/yeni/analiz?project={quote(ORNEK[tur])}')
    _hazir(s)
    assert s.locator('.pr').inner_text() == ORNEK[tur]
    return s, y


@pytest.fixture(scope='module')
def govdeler(tarayici, kayit):
    """{senaryo: (eski istekler, yeni istekler)}"""
    b, taban = tarayici
    cikti = {}
    for tur in ORNEK:
        L = {a: v for a, v in SENARYO.items() if v[0] == tur}
        y = Yakalayici(kayit)
        s = _sayfa(b, y)
        s.goto(f'{taban}/{tur}?project={quote(ORNEK[tur])}')
        s.wait_for_load_state('networkidle')
        s.wait_for_timeout(1500)
        s.evaluate('() => { window.currentResults = null; }')
        s.evaluate(HESAPLA[tur])
        s.wait_for_function('!!window.currentResults', timeout=SABIR_S * 1000)
        s.wait_for_timeout(1500)
        s.wait_for_selector('#uq_run', state='attached', timeout=20000)
        for ad, (_, _, _, (js, arg)) in L.items():
            y.istek = []
            s.evaluate(js, arg)
            s.wait_for_timeout(900 if 'isil' in ad else 350)
            cikti[ad] = [y.istek]
        eski_hesap = y.hesap[tur]
        s.context.close()
        s, y = _analiz(tarayici, kayit, tur)
        cikti['hesap_' + tur] = [[(HESAP[tur], eski_hesap)],
                                 [(HESAP[tur], y.hesap[tur])]]
        for ad, (_, an, alan, _) in L.items():
            s.click(f'.kenar [data-an={an}]')
            s.evaluate('() => document.querySelectorAll(".an-yan")'
                       '.forEach(d => { d.open = true; })')
            for k, v in alan.items():
                e = s.locator(f'.an-al[data-f={k}] select, '
                              f'.an-al[data-f={k}] input')
                if e.evaluate('e => e.tagName') == 'SELECT':
                    e.select_option(v)
                else:
                    e.fill(v)
            y.istek = []
            s.click('[data-kos]')
            s.wait_for_function(
                'a => ["hata", "tamam"].includes(HRMAAnaliz.durum(a).hal)',
                arg=an, timeout=60000)
            cikti[ad].append(y.istek)
        assert s.hatalar == []
        s.context.close()
    return cikti


@pytest.mark.parametrize('ad', ['hesap_' + t for t in ORNEK] + list(SENARYO))
def test_istek_eski_panelle_bayt_bayt_ayni(govdeler, ad):
    eski, yeni = govdeler[ad]
    assert eski and [u for u, _ in eski] == [u for u, _ in yeni]
    for (u, a), (_, b) in zip(eski, yeni):
        assert len(a) > 60, u
        assert a == b, _ilk_fark(u, a, b)


def _ilk_fark(u, a, b):
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y),
             min(len(a), len(b)))
    return f'{u} @{i}: eski …{a[max(0, i - 60):i + 60]}… ' \
           f'yeni …{b[max(0, i - 60):i + 60]}…'


# ------------------------------------------------------------ gerçek koşular
@pytest.fixture(scope='module')
def kati(tarayici, kayit):
    s, y = _analiz(tarayici, kayit, 'solid')
    y.gecir = True
    yield s, y
    assert s.hatalar == []


def _kos(s, an, sure=SABIR_S * 1000):
    s.click(f'.kenar [data-an={an}]')
    s.click('[data-kos]')
    s.wait_for_function(
        'a => ["hata", "tamam", "bos"].includes(HRMAAnaliz.durum(a).hal)',
        arg=an, timeout=sure)
    return s.evaluate('a => HRMAAnaliz.durum(a).y', an)


def _tr(v, d):
    return f'{v:.{d}f}'.replace('.', ',')


@pytest.fixture(scope='module')
def cozum(kati):
    """``f(analiz)``: katı örneğin varsayılan girdiyle GERÇEK yanıtı, kopya.

    Aynı çözüm modülde altı kez koşuyordu (CFD 4, yapısal 4, ısıl 3 kez;
    çekirdeksiz makinede tek CFD 150 saniyeyi aşıyor). İlk isteyen koşturur;
    sonraki sınamalar aynı yanıtı ekrana koyar. Koşunun kendisini sınayanlar
    (``test_yapisal_sayilar…``, ``test_isil_…``, ``test_cfd_alani_…``) ilk
    isteyenlerdir ve düğmeden koşar."""
    s, _ = kati
    bellek = {}

    def f(an):
        if an not in bellek:
            bellek[an] = json.dumps(_kos(s, an))
        else:
            _koy(s, an, json.loads(bellek[an]))
        return json.loads(bellek[an])
    return f


def _sakin(s):
    """Yerleşim oturdu: iki kare üst üste aynı boy ve genişlik (üst sınır
    1 s). Sabit bekleme her durumda 200 ms harcıyordu (504 durum)."""
    s.evaluate("""() => new Promise(bit => { const t0 = performance.now();
      let once = '', ayni = 0; const bak = () => {
        const p = document.querySelector('.pano'), d = document.documentElement,
          n = [d.scrollWidth, d.scrollHeight, p && p.scrollHeight,
               p && p.querySelectorAll('*').length].join();
        ayni = n === once ? ayni + 1 : 0; once = n;
        if (ayni >= 2 || performance.now() - t0 > 1000) bit();
        else requestAnimationFrame(bak); }; requestAnimationFrame(bak); })""")


def test_yapisal_sayilar_yanittan(kati, cozum):
    s, _ = kati
    f = cozum('yapisal')['fea']
    m = s.locator('.dortlu .dg').all_inner_texts()
    ad = s.locator('.dortlu dt').all_inner_texts()
    alt = s.locator('.dortlu .alt').all_inner_texts()
    # Ana satır motorun tanımı: akma / en büyük zar gerilmesi. ASME sınırının
    # katsayısı kendi adıyla ikinci satırda ve hüküm ondan (T6, 24 Ara 2026).
    scl = f['meta']['hukum']['scl_lineerlestirme']
    akma, asme = f['scalars']['yield_strength_pa'], f['scalars'][
        'min_safety_factor']
    assert m[0].strip() == _tr(akma / scl['P_m_maks_pa'], 2)
    assert 'zar gerilmesi' in ad[0] and 'motor' in alt[0]
    assert m[1].strip() == _tr(asme, 2)
    assert 'ASME' in ad[1] and 'hüküm bu satırdan' in alt[1]
    egilme = scl['P_L_Pb_maks_pa'] >= 1.5 * scl['P_m_maks_pa']
    assert ('zar + eğilme' in alt[1]) is egilme
    assert asme == pytest.approx(akma / max(
        1.5 * scl['P_m_maks_pa'], scl['P_L_Pb_maks_pa']), rel=1e-9)
    assert m[2].split()[0] == _tr(f['scalars']['von_mises_nodal_max_pa'] / 1e6, 0)
    assert m[3].split()[0] == _tr(akma / 1e6, 0)
    h = s.locator('.an-huk h2').inner_text()
    assert _tr(asme, 2) in h and 'ASME' in h
    assert s.locator('.an-sahne canvas').count() == 1


def test_isil_hukmu_ve_sayisi_yanittan(kati, cozum):
    s, _ = kati
    f = cozum('isil')['fea']
    tepe = _tr(f['scalars']['peak_wall_T_K'], 0)
    assert tepe in s.locator('.an-huk h2').inner_text()
    assert s.locator('.dortlu .dg').first.inner_text().split()[0] == tepe


def test_monte_carlo_ilerlemesi_sunucunun_sayaci_ve_iptal_sunucuda(kati):
    s, y = kati
    s.click('.kenar [data-an=belirsizlik]')
    s.locator('.an-al[data-f=level] select').select_option('high_fidelity')
    with s.expect_response('**/api/uncertainty-analysis') as r:
        s.click('[data-kos]')
    is_ = r.value.json()['job_id']
    sayac = []
    s.on('response', lambda c: sayac.append(c.json().get('samples_done'))
         if '/uncertainty-analysis/jobs/' in c.url and c.request.method == 'GET'
         else None)
    s.wait_for_function('() => { const p = document.querySelector('
                        '".an-dur progress"); return p && p.value > 0; }',
                        timeout=60000)
    d, t = s.evaluate('() => { const p = document.querySelector('
                      '".an-dur progress"); return [p.value, p.max]; }')
    assert t == 3000 and d in sayac
    s.click('[data-dur]')
    s.wait_for_function('HRMAAnaliz.durum("belirsizlik").hal === "bos"',
                        timeout=60000)
    son = s.evaluate('i => fetch("/api/uncertainty-analysis/jobs/" + i)'
                     '.then(r => r.json())', is_)
    assert son['state'] == 'cancelled'
    assert str(son['samples_done']) in s.locator('.an-neden').inner_text()
    assert s.locator('.an-gov svg, .an-gov canvas').count() == 0


def test_cfd_isinde_gercek_sayac_ve_durdur_sureci_oldurur(kati):
    s, _ = kati
    s.click('.kenar [data-an=cfd]')
    with s.expect_response('**' + IS_UCU) as r:
        s.click('[data-kos]')
    is_ = r.value.json()
    s.wait_for_function('() => /\\d/.test(document.querySelector('
                        '".an-dur").textContent)', timeout=5000)
    assert s.locator('.an-dur progress:not([hidden])').count() == 0
    assert '%' not in s.locator('.an-dur').inner_text()
    s.click('[data-dur]')
    s.wait_for_function('HRMAAnaliz.durum("cfd").hal === "bos"', timeout=8000)
    assert s.evaluate('HRMAAnaliz.durum("cfd").y') is None
    son = s.evaluate('u => fetch(u).then(r => r.json())', is_['poll_url'])
    assert son['state'] == 'cancelled'
    assert 'durdurdun' in s.locator('.an-neden').inner_text()
    assert s.locator('.an-gov svg, .an-gov canvas').count() == 0


def test_cfd_alani_imleci_hucrenin_degerini_okur(kati, cozum):
    s, _ = kati
    c = cozum('cfd')['cfd']
    # Kart, 1B ile aynı tanımdaki Mach'ı yazar (akı ağırlıklı kesit), hacim
    # ortalamasını değil; tanım kartta durur.
    m = c['section_mach']['exit']
    assert _tr(m['mach'], 2) != _tr(c['section_average']['mach'][-1], 2)
    ad, v, _, alt = _kutular(s)[0]
    assert (ad, v) == (
        'Çıkışta Mach, tek boyutlu eşdeğer', _tr(m['mach'], 2))
    assert 'aynı kütle, momentum ve enerjiyi' in alt
    assert '%' + _tr(m['difference_to_1d_percent'], 1).replace(
        '-', '−') in alt
    assert 'Mach ' + v in s.locator('.an-huk h2').inner_text()
    assert s.locator('.kenar [data-an=cfd] em').inner_text() == 'M ' + v
    f, k = c['field'], s.locator('.an-sahne').bounding_box()
    K = s.evaluate('HRMAAnaliz.durum("cfd").y.kontur')
    z0, z1, R = K[0][0], K[-1][0], max(p[1] for p in K)
    ol = min((k['width'] - 28) / (z1 - z0), (k['height'] - 74) / (2 * R))
    x0 = 14 + ((k['width'] - 28) - (z1 - z0) * ol) / 2
    cy = 34 + (k['height'] - 74) / 2
    ni, nj = len(f['z_m']), len(f['z_m'][0])
    for i, j in ((3, 0), (ni // 4, nj // 2), (ni // 2, nj - 1),
                 (3 * ni // 4, 2), (ni - 2, nj - 2)):
        z, r = f['z_m'][i][j], f['r_m'][i][j]
        s.mouse.move(k['x'] + x0 + (z - z0) * ol, k['y'] + cy - r * ol)
        m = s.locator('.an-oku').inner_text()
        assert f"Mach {_tr(f['mach'][i][j], 2)}" in m, (i, j, m)
        assert _tr(f['temperature_K'][i][j], 0) in m, (i, j, m)
        assert _tr(f['pressure_Pa'][i][j] / 1e5, 2) in m, (i, j, m)


def test_motora_uymayan_analiz_nedenini_yazar(kati):
    s, _ = kati
    s.click('.kenar [data-an=calkanti]')
    assert 'sıvı tankı' in s.locator('.an-neden').inner_text()
    assert s.locator('.an-gov svg, .an-gov canvas, [data-kos]').count() == 0
    # parametrik tarama katıda açıldı (A31): koşu düğmesi vardır, sonuç yok
    s.click('.kenar [data-an=tarama]')
    assert s.locator('[data-kos]').count() == 1
    assert s.locator('.an-gov svg, .an-gov canvas').count() == 0


# ------------------------------------------------ hüküm ve düşmanca yanıtlar
def _koy(s, an, y):
    s.evaluate('([a, y]) => HRMAAnaliz.yanitKoy(a, y)', [an, y])


def test_hukum_yanittaki_durumdan(kati, cozum):
    s, _ = kati
    h = lambda: s.locator('.an-huk h2').inner_text()            # noqa: E731
    ton = lambda: s.locator('.an-huk i').get_attribute('data-ton')  # noqa: E731
    asil = cozum('cfd')
    y = json.loads(json.dumps(asil))
    y['cfd']['converged'] = False
    _koy(s, 'cfd', y)
    assert 'yakınsamadı' in h() and ton() == 'uyari'
    y['cfd']['converged'] = None
    _koy(s, 'cfd', y)
    assert 'hükmü vermedi' in h() and ton() == 'uyari'
    y = json.loads(json.dumps(asil))
    y['cfd']['separation'].update(separated=True,
                                  separated_length_fraction=.32)
    _koy(s, 'cfd', y)
    assert '%32' in h() and 'ayrılıyor' in h() and ton() == 'uyari'
    y = cozum('yapisal')
    y['fea']['meta']['hukum'].update(
        verildi=False, geri_cekme_gerekceleri=['motor_cidar_hukmu_geri_cekildi'])
    _koy(s, 'yapisal', y)
    assert 'hükmü verilmedi' in h() and ton() == 'uyari'
    assert 'verilmedi' in s.locator('.dortlu .dg').first.inner_text()
    y['fea']['meta']['hukum']['verildi'] = True
    y['fea']['scalars']['min_safety_factor'] = .87
    _koy(s, 'yapisal', y)
    assert 'aşıldı' in h() and ton() == 'kotu'
    y = cozum('isil')
    y['fea']['material_limits'].update(exceeds_allowable=True)
    _koy(s, 'isil', y)
    assert 'aşıyor' in h() and ton() == 'kotu'


def _neden(kod, durum, tr):
    return {'code': kod, 'state': durum, 'params': {},
            'text': {'tr': tr, 'en': tr}, 'fallback': tr}


def _kutular(s):
    """[(ad, değer kutusu, sayı mı, alt satır)] ekrandaki sırayla."""
    return s.evaluate("""() => [...document.querySelectorAll('.dortlu > div')]
      .map(d => [d.querySelector('dt').textContent,
                 d.querySelector('.dg').textContent.trim(),
                 !d.querySelector('.dg .yok'),
                 d.querySelector('.alt').textContent])""")


@pytest.mark.parametrize('kod,durum,converged,debi,harita', [
    ('cfd.not_converged', 'not_converged', False, False, 'soluk'),
    ('cfd.not_evaluated', 'not_evaluated', None, False, 'soluk'),
    ('cfd.mass_imbalance', 'rejected', True, False, 'soluk'),
    ('cfd.field_unphysical', 'rejected', True, False, 'yok'),
    ('cfd.outlet_backflow', 'rejected', True, True, 'soluk'),
    ('cfd.ambient_not_applied', 'rejected', True, True, 'soluk'),
    ('cfd.separation_not_solved', 'rejected', True, True, 'ayrilma')])
def test_kullanilamaz_kosunun_sayisi_yazilmaz(kati, cozum, kod, durum,
                                              converged, debi, harita):
    """Yakınsamayan ya da geçersiz 2B koşunun çıkış Mach'ı, basıncı ve cidar
    basıncı sayı olarak durmaz; nedeni yazar. Debi boğazda belirlenir: yalnız
    alanın kendisi güvenilirken kalır. Sol sütunda da Mach yazmaz."""
    s, _ = kati
    y = cozum('cfd')
    c, neden = y['cfd'], 'SINAMA-NEDENI'
    assert c['result_validity']['verdict'] == 'usable'
    _koy(s, 'cfd', y)
    M = _tr(c['section_mach']['exit']['mach'], 2)
    assert all(k[2] for k in _kutular(s)[:4])
    c['converged'] = converged
    c['result_validity'].update(verdict='diagnostic_only', status=durum,
                                reasons=[_neden(kod, durum, neden)])
    if kod == 'cfd.separation_not_solved':
        f = c['field']['z_m']
        c['separation'].update(separated=True, separated_length_fraction=.3,
                               separation_z_m=f[int(.8 * len(f))][0])
    _koy(s, 'cfd', y)
    k = _kutular(s)
    assert [q[2] for q in k[:4]] == [False, False, debi, True], k
    assert all(q[3].strip() for q in k[:4]), k
    govde = s.locator('.an-gov').inner_text() + s.locator('.an-huk').inner_text()
    assert f'Mach {M}' not in govde and M not in k[0][1]
    assert s.locator('.kenar [data-an=cfd] em').inner_text() == '!'
    assert s.locator('.an-huk i').get_attribute('data-ton') == 'uyari'
    if harita == 'yok':
        assert s.locator('.an-sahne canvas').count() == 0
        assert 'fiziksel' in s.locator('.an-gor').inner_text()
        return
    s.wait_for_selector('.an-sahne .ya-ortu', timeout=60000)
    assert s.locator('.an-sahne .ya-ortu').inner_text().strip()
    kare = s.locator('.an-sahne rect[data-gecersiz]')
    assert kare.count() == (1 if harita == 'ayrilma' else 0)
    # güvenilmeyen alanın renk ölçeğinde ve imlecinde de sayı yoktur
    assert (s.locator('.an-cub .s').count() == 0) is not debi
    kutu = s.locator('.an-sahne').bounding_box()
    s.mouse.move(kutu['x'] + .3 * kutu['width'],
                 kutu['y'] + 34 + (kutu['height'] - 74) / 2 - 2)
    assert ('Mach' in s.locator('.an-oku').inner_text()) is debi
    s.mouse.move(5, 5)
    assert bool(s.locator('.an-oku').inner_text().strip()) is debi


def test_ic_sokun_yeri_ve_nedeni_yazilir(kati, cozum):
    """Nozul içindeki şok: oturan çözüm yerini 1B ile yan yana yazar; oturmayan
    çözüm sayı vermez, nedeni ve 1B şok yerini yazar."""
    s, _ = kati
    y = cozum('cfd')
    c = y['cfd']
    zb = c['throat']['minimum_radius_z_m']
    c['internal_shock'] = {'z_m': zb + .0201, 'z_1d_m': zb + .0215,
                           'mach_upstream_1d': 2.43, 'backflow_cells': 0}
    _koy(s, 'cfd', y)
    h = s.locator('.an-huk h2').inner_text()
    assert '20,1 mm' in h and '21,5 mm' in h, h
    assert 'Sürtünme yok' in s.locator('.an-huk p').inner_text()
    c['separation'].update(separated=True, separated_length_fraction=.6,
                           separation_z_m=zb + .0123)
    c['result_validity'].update(verdict='diagnostic_only', status='rejected',
                                reasons=[_neden('cfd.separation_not_solved',
                                                'rejected', 'x')])
    _koy(s, 'cfd', y)
    h = s.locator('.an-huk h2').inner_text()
    assert '20,1 mm' in h and '12,3 mm' in h and 'ayrılır' in h, h
    assert [q[2] for q in _kutular(s)[:3]] == [False, False, True]
    c['internal_shock'].update(z_m=None, backflow_cells=52)
    c.update(converged=False, convergence_status='shock_with_backflow')
    c['result_validity'].update(
        verdict='diagnostic_only', status='rejected',
        reasons=[_neden('cfd.not_converged', 'not_converged', 'a'),
                 _neden('cfd.inviscid_backflow', 'rejected', 'b')])
    _koy(s, 'cfd', y)
    h = s.locator('.an-huk h2').inner_text()
    assert 'geri dönüyor' in h and '21,5 mm' in h and '2,43' in h, h
    k = _kutular(s)
    assert [q[2] for q in k[:3]] == [False] * 3
    assert all('geri dönüyor' in q[3] for q in k[:3]), k


def test_alansiz_yanit_grafik_cizmez(kati):
    s, _ = kati
    _koy(s, 'yapisal', {'fea': {'status': 'NOT_MODELLED',
                                'missing': ['chamber_diameter'],
                                'reason': 'no wall'}})
    assert 'chamber_diameter' in s.locator('.an-neden').inner_text()
    assert s.locator('.an-gov canvas, .an-gov svg').count() == 0


def test_yanit_metni_html_sayilmaz(kati, cozum):
    s, _ = kati
    zehir = '<img src=x onerror="window.zehir=1">'
    y = cozum('cfd')
    y['cfd']['not_modelled'] = {'a': zehir}
    y['cfd']['assumptions'] = [zehir]
    y['cfd']['convergence_basis'] = zehir
    _koy(s, 'cfd', y)
    s.click('.an-ay > summary')
    s.wait_for_timeout(300)
    assert zehir in s.locator('.an-ay').inner_text()
    y = cozum('yapisal')
    y['fea']['scalars']['material_key'] = zehir
    y['fea']['meta']['not_modelled'] = [zehir]
    _koy(s, 'yapisal', y)
    s.click('.an-ay > summary')
    s.evaluate('z => HRMAAnaliz.motorKoy(Object.assign({}, {tur: "solid",'
               'ad: z, sonuc: window.currentResults, govde: {}, zaman: 0}))',
               zehir)
    s.wait_for_timeout(300)
    assert s.locator('.pr').inner_text() == zehir
    assert s.evaluate('window.zehir') is None
    assert s.locator('#ekran img').count() == 0


def test_motor_degisince_eski_sonuc_kalmaz(tarayici, kayit):
    s, y = _analiz(tarayici, kayit, 'solid')
    y.gecir = True
    _kos(s, 'yapisal')
    assert s.locator('.kenar [data-an=yapisal] em').inner_text()
    s.evaluate('() => HRMAAnaliz.motorKoy({tur: "solid", ad: "B",'
               'sonuc: window.currentResults, govde: {}, zaman: 0})')
    haller = s.evaluate('() => ["cfd", "yapisal", "isil", "belirsizlik"]'
                        '.map(a => [HRMAAnaliz.durum(a).hal,'
                        'HRMAAnaliz.durum(a).y])')
    assert haller == [['bos', None]] * 4
    assert s.locator('.an-gov canvas').count() == 0
    s.context.close()


def test_reddedilen_motor_nedenini_yazar(tarayici, kayit):
    b, taban = tarayici
    y = Yakalayici({'solid': None})
    s = _sayfa(b, y)
    s.route('**/calculate_solid', lambda r: r.fulfill(
        status=422, content_type='application/json',
        body='{"status":"error","error":"no web left"}'))
    s.goto(f'{taban}/yeni/analiz?project={quote(ORNEK["solid"])}')
    _hazir(s)
    assert 'no web left' in s.locator('.an-sec p').inner_text()
    s.wait_for_selector('.an-liste tr')
    assert s.locator('.an-liste tr').count() == 3
    assert s.locator('.pano canvas').count() == 0
    s.context.close()


# ------------------------------------------------------------------ yerleşim
YERLESIM = r"""() => {
  const o = {tasma: document.documentElement.scrollWidth - innerWidth,
             kucuk: [], ust: []}, L = [];
  const g = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (g.nextNode()) {
    const n = g.currentNode, e = n.parentElement;
    if (!n.data.trim() || !e || e.closest('script,style,option,.gizli'))
      continue;
    const b = getComputedStyle(e);
    if (b.visibility === 'hidden' || !e.checkVisibility()) continue;
    const r = document.createRange(); r.selectNodeContents(n);
    const k = r.getBoundingClientRect();
    if (k.width < 1 || k.height < 1) continue;
    const p = e.closest('.pano');      // kaydırılınca kırpılan yazı görünmez
    if (p && getComputedStyle(p).overflowY === 'auto') {
      const q = p.getBoundingClientRect();
      if (k.top < q.top || k.bottom > q.bottom) continue;
    }
    if (parseFloat(b.fontSize) < 12)
      o.kucuk.push([n.data.trim().slice(0, 40), b.fontSize]);
    L.push({m: n.data.trim().slice(0, 40), k, e});
  }
  for (let i = 0; i < L.length; i++) for (let j = i + 1; j < L.length; j++) {
    const a = L[i].k, b = L[j].k;
    const x = Math.min(a.right, b.right) - Math.max(a.left, b.left);
    const y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (x > 2 && y > 4 && !L[i].e.contains(L[j].e) && !L[j].e.contains(L[i].e))
      o.ust.push([L[i].m, L[j].m, Math.round(x), Math.round(y)]);
  }
  return o;
}"""


@pytest.fixture(scope='module')
def yanitlar(tarayici, kayit, cozum):
    """Örnek motorların gerçek panel yanıtları (yerleşim denetimi için)."""
    cikti = {'solid': {an: cozum(an) for an in ('cfd', 'yapisal', 'isil')}}
    for tur, l in (('solid', ('belirsizlik',)),
                   ('hybrid', ('yapisal', 'calkanti', 'tarama')),
                   ('liquid', ('yapisal', 'calkanti'))):
        s, y = _analiz(tarayici, kayit, tur)
        y.gecir = True
        cikti.setdefault(tur, {})
        for an in l:
            if an == 'tarama':
                s.click('.kenar [data-an=tarama]')
                s.locator('.an-al[data-f=param_steps] input').fill('4')
            cikti[tur][an] = _kos(s, an)
            assert cikti[tur][an], (tur, an, s.evaluate(
                'a => HRMAAnaliz.durum(a).neden', an))
        s.context.close()
    return cikti


@pytest.mark.parametrize('ad,dil', [
    ('HRMA-Kullanma-Kilavuzu-TR.tex', 'tr'), ('HRMA-User-Guide-EN.tex', 'en')])
def test_kilavuz_ekrandaki_analizleri_sirasiyla_anlatir(tarayici, ad, dil):
    """Kılavuzun üç analiz tablosu ekranın sol sütunuyla aynı adları aynı
    sırayla taşır (ekran on beşe çıkmış, kılavuz yedide kalmıştı)."""
    b, taban = tarayici
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.goto(taban + '/yeni/analiz')
    s.wait_for_selector('.kenar [data-an]')
    ekran = s.locator('.kenar [data-an] span').all_inner_texts()
    c.close()
    assert len(ekran) >= 15
    metin = (KOK / 'docs' / 'user_guide' / ad).read_text('utf-8')
    for tablo in ('tab:an-tur', 'tab:an-girdi', 'tab:an-cikti'):
        i = metin.index('\\label{%s}' % tablo)
        son = min(j for j in (metin.find('\\end{tabular}', i),
                              metin.find('\\end{longtable}', i)) if j > 0)
        assert re.findall(r'(?m)^\\ui\{([^}]+)\} &', metin[i:son]) == \
            ekran, tablo


@pytest.mark.parametrize('ad,o,dil', [
    ('HRMA-Kullanma-Kilavuzu-TR.tex', ',', 'tr'),
    ('HRMA-User-Guide-EN.tex', '.', 'en')])
def test_kilavuzun_analiz_sayilari(tarayici, yanitlar, ad, o, dil):
    """Kılavuzun "örnek sonuç" sütunu bugünkü çözümlerin sayısıdır (hibrit ve
    sıvı CFD, hibrit ısıl bu modülde koşmaz: betik/analiz_oku.py okur)."""
    metin = ' '.join((KOK / 'docs' / 'user_guide' / ad).read_text('utf-8')
                     .split())
    n = lambda v, d: f'{v:.{d}f}'.replace('.', o)               # noqa: E731
    # Kılavuz kartın manşetini yazar: akmaya göre katsayı (``katsayilar.ana``).
    # ``min_safety_factor`` ASME sınırınınkidir, onun üçte ikisi.
    b, taban = tarayici
    s = b.new_page()
    s.goto(taban + '/yeni/analiz')
    ana = s.evaluate("""async l => { const m = await import(
        '/static/ui/js/analiz/yapisal.js'); return l.map(f => m.katsayilar(f).ana); }""",
        [yanitlar[t]['yapisal']['fea'] for t in ('hybrid', 'solid', 'liquid')])
    s.close()
    sf = dict(zip(('hybrid', 'solid', 'liquid'), (n(v, 2) for v in ana)))
    c = yanitlar['solid']['cfd']['cfd']
    M, k = (n(c['section_mach']['exit']['mach'], 2),
            n(c['separation']['wall_pressure_margin_min'], 2))
    T_w = '%.0f' % yanitlar['solid']['isil']['fea']['scalars'][
        'peak_wall_T_K']
    for p in ({'tr': (f"Hibrit {sf['hybrid']}; katı {sf['solid']}; sıvı "
                      f"{sf['liquid']} (astar)", f'Katı: {M} ve {k}.',
                      f'katı {T_w}~K;'),
               'en': (f"Hybrid {sf['hybrid']}; solid {sf['solid']}; liquid "
                      f"{sf['liquid']} (liner)", f'Solid: {M} and {k}.',
                      f'solid {T_w}~K;')}[dil]):
        assert p in metin, p


@pytest.mark.parametrize('dil', ['tr', 'en'])
@pytest.mark.parametrize('w,h', [(1440, 900), (1280, 800), (720, 1000)])
def test_yerlesim(tarayici, kayit, yanitlar, dil, w, h):
    kusur = []
    for tur, l in yanitlar.items():
        s, _ = _analiz(tarayici, kayit, tur, w=w, h=h, dil=dil)
        hepsi = ['cfd', 'akis3b', 'yapisal', 'isil', 'calkanti', 'belirsizlik', 'tarama']
        for an in hepsi:
            if an in l:
                _koy(s, an, l[an])
            else:
                s.click(f'.kenar [data-an={an}]')
            _sakin(s)
            for acik in (False, True):
                if acik:
                    if not s.locator('.an-ay > summary').count():
                        continue
                    s.click('.an-ay > summary')
                    _sakin(s)
                o = s.evaluate(YERLESIM)
                if o['tasma'] > 0 or o['kucuk'] or o['ust']:
                    kusur.append((tur, an, acik, o))
        assert s.hatalar == []
        s.context.close()
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:3000]


def test_sayi_bicimi_dile_gore(tarayici, kayit, yanitlar):
    s, _ = _analiz(tarayici, kayit, 'solid', dil='en')
    _koy(s, 'yapisal', yanitlar['solid']['yapisal'])
    v = yanitlar['solid']['yapisal']['fea']['scalars']['min_safety_factor']
    assert math.isfinite(v)
    assert s.locator('.dortlu .dg').nth(1).inner_text().strip() == f'{v:.2f}'
    s.context.close()
