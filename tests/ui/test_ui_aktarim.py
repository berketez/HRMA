"""Yeni ekranların "Dışa aktar" menüsü.

İstek gövdeleri: eski sayfanın düğmesi ile yeni menünün satırı AYNI hesap
yanıtıyla gerçek tarayıcıda çalıştırılır, gönderilen gövdeler bayt bayt
karşılaştırılır (üç örnek motor, iki dil). Durum testlerinde sunucunun yerine
hazır yanıt konur: kilit, ret, kopan bağlantı, beklenmeyen dosya, eksik paket.
"""
import io
import json
import re
import zipfile
from pathlib import Path
from urllib.parse import quote

import pytest

KOK = Path(__file__).resolve().parents[2]
UI = KOK / 'hrma' / 'static' / 'ui'
KANCA = "import('./aktarim/aktarim.js');"
HAZIR = ("document.documentElement.dataset.hazir === '1'"
         " && !!document.querySelector('.akm')")
MOTOR = {
    'hibrit': dict(proje='Example Hybrid N2O-HTPB 3kN', eski='/hybrid',
                   uc='/calculate', islev='calculate'),
    'kati': dict(proje='Example Solid KNDX BATES 75mm', eski='/solid',
                 uc='/calculate_solid', islev='calculateSolid'),
    'sivi': dict(proje='Example Liquid LOX-RP1 25kN', eski='/liquid',
                 uc='/calculate_liquid', islev='calculateLiquid'),
}
#: satır -> (rapor türü, eski sayfanın düğmesinin çağırdığı işlev)
ISLER = {
    'hibrit': [('pdf', 'summary', "exportAnalysisPDF('summary')"),
               ('pdf', 'technical', "exportAnalysisPDF('technical')"),
               ('excel', None, 'exportAnalysisExcel()'),
               ('step', None, 'exportSTEP()'), ('stl', None, 'exportSTL()'),
               ('dxf', None, 'exportDXF()'),
               ('cizim', None, 'exportDrawingsPDF()'),
               ('paket', None, 'exportCompleteZip()'),
               ('eng', None, 'downloadEngFile()')],
    'kati': [('pdf', 'summary', "exportPDF('summary')"),
             ('pdf', 'technical', "exportPDF('technical')"),
             ('pdf', 'complete', "exportPDF('complete')"),
             ('excel', None, 'exportSolidExcel()'),
             ('step', None, 'exportSolidSTEP()'),
             ('stl', None, 'exportMotorCAD()'),
             ('dxf', None, 'exportSolidDXF()'),
             ('cizim', None, 'generateDrawings()'),
             ('paket', None, 'exportSolidCompleteZip()'),
             ('eng', None, 'downloadSolidEng()')],
    'sivi': [('pdf', 'summary', "exportPDF('summary')"),
             ('pdf', 'technical', "exportPDF('technical')"),
             ('pdf', 'complete', "exportPDF('complete')"),
             ('excel', None, 'exportLiquidExcel()'),
             ('step', None, 'exportLiquidSTEP()'),
             ('stl', None, 'exportCAD()'), ('dxf', None, 'exportLiquidDXF()'),
             ('cizim', None, 'exportLiquidDrawingsPDF()'),
             ('tank', None, 'exportTankCAD(currentResults.propellant_tanks)'),
             ('paket', None, 'exportLiquidCompleteZip()'),
             ('eng', None, 'downloadLiquidEng()')],
}
HAM = ('undefined', 'NaN', '[object', 'Infinity', 'ui.', 'liq.', 'solid.',
       'null')
UCLAR = re.compile(r'/(api/export-|export_)')


# ---------------------------------------------------------------- düzen
def _kancali(route):
    """Ortak dosyaya önerilen tek satır (yamalar/01-…) uygulanmışsa dokunma."""
    metin = (UI / 'js' / 'cekirdek.js').read_text(encoding='utf-8')
    if KANCA not in metin:
        metin += KANCA + '\n'
    route.fulfill(body=metin, content_type='application/javascript')


@pytest.fixture(scope='module')
def yanit():
    """Örnek projenin gerçek hesap yanıtı (motor başına bir hesap)."""
    onbellek = {}

    def al(tarayici, tur):
        if tur not in onbellek:
            m, (b, taban) = MOTOR[tur], tarayici
            s = b.new_page()
            s.goto(f"{taban}/yeni/{tur}?project={quote(m['proje'])}")
            s.wait_for_function("document.documentElement.dataset.hazir"
                                " === '1'", timeout=60000)
            s.wait_for_load_state('networkidle')
            with s.expect_response(
                    lambda r: r.url.endswith(m['uc']), timeout=240000) as r:
                s.click('#hesapla')
            onbellek[tur] = r.value.text()
            s.close()
        return onbellek[tur]
    return al


def _sayfa(tarayici, tur, metin, dil='tr', hesap=True, **ek):
    b, taban = tarayici
    s = b.new_page(accept_downloads=True, **ek)
    s.hatalar, s.istekler = [], []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s.route('**/static/ui/js/cekirdek.js', _kancali)
    s.route('**' + MOTOR[tur]['uc'],
            lambda r: r.fulfill(body=metin, content_type='application/json'))
    s.goto(f"{taban}/yeni/{tur}?project={quote(MOTOR[tur]['proje'])}")
    s.wait_for_function(HAZIR, timeout=60000)
    s.wait_for_load_state('networkidle')
    if hesap:
        s.click('#hesapla')
        s.wait_for_function("window.currentResults && !document"
                            ".querySelector('#hesapla').disabled",
                            timeout=60000)
        s.wait_for_timeout(200)
    return s


def _ac(s):
    if not s.evaluate("document.querySelector('.akm').open"):
        s.click('.akm summary')


def _uca_yanit(s, **cevap):
    """Dışa aktarma uçlarının yerine hazır yanıt; gelen istekler sayılır."""
    def tut(r):
        s.istekler.append((r.request.url, r.request.post_data))
        if cevap.get('kes'):
            r.abort()
        else:
            r.fulfill(**cevap)
    s.route(UCLAR, tut)


def _durum(s, satir):
    return s.locator(f'[data-ak={satir}] .akd')


def _yakala(s, calistir):
    """Tek dışa aktarma isteğinin (yol, gövde) çifti; istek kesilir."""
    s.istekler.clear()
    calistir()
    for _ in range(300):
        if s.istekler:
            break
        s.wait_for_timeout(100)
    assert len(s.istekler) == 1, s.istekler
    u, g = s.istekler[0]
    return u.split('//', 1)[1].split('/', 1)[1], g


def _kitap_sayilari(govde):
    """Excel gövdesinin dilden bağımsız kısmı: dosya adı, satırlar, sayılar."""
    g = json.loads(govde)

    def sayi(h):
        return h if not isinstance(h, str) or re.fullmatch(
            r'-?\d+(,\d+)?', h) else bool(h)
    return json.dumps([g['filename'], [
        [len(k['headers'])] + [[sayi(h) for h in r] for r in k['rows']]
        for k in g['sheets']]])


def _proje_adi(eski, yeni, proje):
    """3.1.0 (H2): kayıtlı projede raporun kapağında projenin adı durur; eski
    sayfa sabit bir ad yollar. Gövdenin kalanı aynıdır."""
    eski['motor_data'].pop('motor_name', None)
    assert yeni['motor_data'].pop('motor_name') == proje


# ------------------------------------------------ A1, A2: istek gövdeleri
@pytest.mark.parametrize('dil', ['en', 'tr'])
@pytest.mark.parametrize('tur', list(MOTOR))
def test_istek_govdesi_eski_sayfayla_bayt_esit(tarayici, yanit, tur, dil):
    m, metin, (b, taban) = MOTOR[tur], yanit(tarayici, tur), tarayici
    e = b.new_page()
    e.istekler = []
    e.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    e.route('**' + m['uc'],
            lambda r: r.fulfill(body=metin, content_type='application/json'))
    _uca_yanit(e, kes=True)
    e.goto(f"{taban}{m['eski']}?project={quote(m['proje'])}")
    e.wait_for_load_state('networkidle')
    e.wait_for_timeout(1200)
    e.evaluate('() => { %s(); }' % m['islev'])
    e.wait_for_function('!!window.currentResults || (typeof currentResults'
                        " !== 'undefined' && !!currentResults)")
    e.wait_for_timeout(3000)           # sayfa figürlerini çizsin
    y = _sayfa(tarayici, tur, metin, dil)
    _uca_yanit(y, kes=True)
    _ac(y)
    farkli = []
    for satir, rapor, js in ISLER[tur]:
        # gerçek tıklama: exportCAD ve exportMotorCAD event.target okur
        eski = _yakala(e, lambda: e.evaluate("""js => {
            const b = document.createElement('button'); document.body.append(b);
            b.setAttribute('onclick', js); b.click(); b.remove(); }""", js))
        if rapor:
            y.click(f'[data-ak=pdf] .hap [data-k={rapor}]')
        yeni = _yakala(y, lambda: y.click(f'[data-ak={satir}] > .dug'))
        y.wait_for_selector(f'[data-ak={satir}] .akd.hata')
        if rapor in ('technical', 'complete') and tur != 'hibrit':
            # A28: figürleri sunucu aynı yanıttan kurar; gövdenin kalanı aynı
            e_g, y_g = json.loads(eski[1]), json.loads(yeni[1])
            assert len(e_g.pop('charts')) >= 5
            assert y_g.pop('chart_source') == 'server' and 'charts' not in y_g
            _proje_adi(e_g, y_g, m['proje'])
            eski = (eski[0], json.dumps(e_g))
            yeni = (yeni[0], json.dumps(y_g))
        elif rapor == 'summary' and tur != 'hibrit':
            # özet raporda figür yok; yeni ekran bunu aynı alanla söyler
            y_g = json.loads(yeni[1])
            assert y_g.pop('chart_source') == 'server'
            e_g = json.loads(eski[1])
            assert e_g.pop('charts', []) == []   # eski sayfa boş liste yollar
            _proje_adi(e_g, y_g, m['proje'])
            eski = (eski[0], json.dumps(e_g))
            yeni = (yeni[0], json.dumps(y_g))
        elif tur == 'kati' and satir in ('step', 'dxf', 'cizim', 'paket'):
            # V310/A36: eski sayfa yalnız geometri bloğunu yollar; astar,
            # yalıtım ve barut kütlesi dosyaya girmiyordu
            e_g, y_g = json.loads(eski[1]), json.loads(yeni[1])
            ek = {k: y_g['motor_data'].pop(k) for k in (
                'motor_geometry', 'cad_design', 'nozzle_design',
                'propellant_type', 'density')}
            assert ek['motor_geometry'] == e_g['motor_data'] and all(
                ek.values())
            eski = (eski[0], json.dumps(e_g))
            yeni = (yeni[0], json.dumps(y_g))
        if satir in ('dxf', 'cizim', 'paket'):
            # E5: yeni ekran belgenin dilini de yollar
            y_g = json.loads(yeni[1])
            assert y_g.pop('lang') == dil
            eski = (eski[0], json.dumps(json.loads(eski[1])))
            yeni = (yeni[0], json.dumps(y_g))
        if satir == 'excel' and dil == 'tr':
            # E5: eski sayfanın Türkçe kitabında İngilizce ad ve cümle
            # kalıyordu; yeni ekranınki Türkçedir, satır ve sayılar aynıdır.
            assert yeni != eski
            eski, yeni = ((u, _kitap_sayilari(g)) for u, g in (eski, yeni))
        if eski != yeni:
            farkli.append((satir, rapor, eski[0], yeni[0],
                           len(eski[1]), len(yeni[1])))
    assert not farkli
    assert not y.hatalar
    e.close()
    y.close()


def test_eski_sayfadaki_her_disa_aktarma_dugmesi_karsilandi():
    """Eski şablona yeni bir dışa aktarma düğmesi gelirse kırmızı olur."""
    #: yeni ekranda bilerek satırı olmayanlar: aynı PDF'in ikinci düğmesi,
    #: ekrana 3B çizim ve regresyon çözümlemesinin kendi çıktısı
    yok = {'exportReport()', 'generateCAD()', 'generateCompletePackage()',
           "exportRegressionData('xlsx')", "exportRegressionData('csv')"}
    for tur, ad in (('hibrit', 'advanced'), ('kati', 'solid'),
                    ('sivi', 'liquid')):
        html = (KOK / 'hrma' / 'templates' / (ad + '.html')).read_text(
            encoding='utf-8')
        eski = {c for c in re.findall(r'onclick="([^"]+)"', html)
                if re.match(r'(export|download|generate(Drawings|CAD|Complete'
                            r'Package))', c)}
        assert eski - yok <= {js for _, _, js in ISLER[tur]}, tur


# ------------------------------------------------ B: kilit
def test_hesap_yokken_ve_bayatken_kilitli_cadden_al_acik(tarayici, yanit):
    s = _sayfa(tarayici, 'kati', yanit(tarayici, 'kati'), hesap=False)
    _uca_yanit(s, status=500, body='{}')
    _ac(s)
    dugme = ".aks[data-ak]:not([data-ak=ork]) > .dug"
    kapali = f"[...document.querySelectorAll('{dugme}')].every(b => b.disabled)"
    assert s.get_attribute('.akh', 'data-k') == 'yok'
    assert s.evaluate(kapali)
    assert s.is_enabled('[data-cadal]')
    s.click('.akh [data-hes]')         # menüdeki Hesapla ekranınkidir
    s.wait_for_function("document.querySelector('.akh').dataset.k === ''")
    assert not s.evaluate(kapali)
    s.keyboard.press('Escape')
    s.evaluate("document.querySelectorAll('.gr .ic')"
               ".forEach(e => { e.hidden = false; })")
    s.fill('#outer_diameter', '74')
    s.wait_for_function("document.querySelector('#ekran')"
                        ".classList.contains('bayat')")
    _ac(s)
    assert s.get_attribute('.akh', 'data-k') == 'bayat'
    assert 'değişti' in s.inner_text('.akh')
    assert s.evaluate(kapali)
    assert s.is_enabled('[data-cadal]')
    # kilit görünüşte değil: düğme zorla açılsa da istek gitmez
    s.evaluate(f"document.querySelectorAll('{dugme}')"
               ".forEach(b => { b.disabled = false; b.click(); })")
    s.wait_for_timeout(600)
    assert s.istekler == []
    s.close()


def test_hesap_surerken_kilitli(tarayici, yanit):
    s = _sayfa(tarayici, 'sivi', yanit(tarayici, 'sivi'))
    s.unroute('**/calculate_liquid')
    s.route('**/calculate_liquid', lambda r: None)      # yanıt hiç gelmez
    _ac(s)
    s.evaluate("document.querySelector('#hesapla').click()")
    s.wait_for_function("document.querySelector('.akh').dataset.k"
                        " === 'suruyor'")
    assert s.is_disabled('[data-ak=step] > .dug')
    s.close()


def test_sonuctaki_eksik_satirin_nedeni_yazar(tarayici, yanit):
    y = json.loads(yanit(tarayici, 'sivi'))
    y['openrocket']['eng_error'] = {'error': 'missing_export_data',
                                    'missing_fields': ['burn_time']}
    y['propellant_tanks'] = {'status': 'not_modelled', 'reason': 'x'}
    y['plots'] = None
    s = _sayfa(tarayici, 'sivi', json.dumps(y))
    _ac(s)
    for satir, metin in (('eng', 'Yanma süresi'), ('tank', 'yanma süresi'),
                         ('grafik', 'grafik yok')):
        assert s.is_disabled(f'[data-ak={satir}] > .dug'), satir
        assert metin.lower() in _durum(s, satir).inner_text().lower()
    assert s.is_enabled('[data-ak=step] > .dug')
    s.close()


# ------------------------------------------------ C: hata ve süren iş
def _zip(manifest):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('step/a.step', 'x' * 500)
        z.writestr('MANIFEST.txt', manifest)
    return b.getvalue()


@pytest.fixture(scope='module')
def sivi(tarayici, yanit):
    s = _sayfa(tarayici, 'sivi', yanit(tarayici, 'sivi'))
    yield s
    s.close()


def _cevapla(s, **c):
    s.unroute(UCLAR)
    s.istekler.clear()
    _uca_yanit(s, **c)
    _ac(s)


def test_ret_nedeni_satirda_ve_metin_html_sayilmaz(sivi):
    _cevapla(sivi, status=422, content_type='application/json',
             body=json.dumps({'status': 'error', 'message':
                              'Wall too thin <img src=x onerror=window.__x=1>',
                              'invalid_fields': [{'field': 'wall_thickness',
                                                  'reason': 'too_thin'}]}))
    sivi.click('[data-ak=step] > .dug')
    sivi.wait_for_selector('[data-ak=step] .akd.hata')
    assert 'Wall too thin <img' in _durum(sivi, 'step').inner_text()
    assert sivi.locator('.akp img').count() == 0
    assert sivi.evaluate('window.__x') is None
    assert sivi.is_enabled('[data-ak=step] > .dug')


def test_kopan_baglanti_yazilir_ve_yeniden_denenir(sivi):
    _cevapla(sivi, kes=True)
    sivi.click('[data-ak=dxf] > .dug')
    sivi.wait_for_selector('[data-ak=dxf] .akd.hata')
    assert 'bağlantı koptu' in _durum(sivi, 'dxf').inner_text()
    _cevapla(sivi, status=200, content_type='application/dxf',
             body='0\nSECTION\n')
    with sivi.expect_download() as i:
        sivi.click('[data-ak=dxf] > .dug')
    assert i.value.suggested_filename == 'Example_Liquid_LOX-RP1_25kN_profile.dxf'
    sivi.wait_for_selector('[data-ak=dxf] .akd.indi')
    assert sivi.evaluate("document.querySelector('.akm').open"), \
        'indirme tıklaması menüyü kapattı'


@pytest.mark.parametrize('cevap', [
    dict(content_type='application/json', body='{"status": "ok"}'),
    dict(content_type='application/pdf', body=''),
    dict(content_type='application/pdf', body='<html>hata</html>'),
])
def test_beklenmeyen_dosya_indirildi_sayilmaz(sivi, cevap):
    _cevapla(sivi, status=200, **cevap)
    inen = []
    sivi.on('download', lambda d: inen.append(d))
    sivi.click('[data-ak=cizim] > .dug')
    sivi.wait_for_selector('[data-ak=cizim] .akd.hata')
    assert 'beklenen dosyayı döndürmedi' in _durum(sivi, 'cizim').inner_text()
    assert not inen


def test_eksik_paket_indirildi_diye_gecmez(sivi):
    _cevapla(sivi, status=200, content_type='application/zip', body=_zip(
        '[OK]     STL solids\n[FAILED] Technical drawing PDF: no renderer\n'))
    with sivi.expect_download():
        sivi.click('[data-ak=paket] > .dug')
    sivi.wait_for_selector('[data-ak=paket] .akd.hata')
    m = _durum(sivi, 'paket').inner_text()
    assert 'eksik' in m and 'Teknik resim' in m and 'no renderer' in m
    _cevapla(sivi, status=200, content_type='application/zip',
             body=_zip('[OK]     STL solids\n'))
    with sivi.expect_download():
        sivi.click('[data-ak=paket] > .dug')
    sivi.wait_for_selector('[data-ak=paket] .akd.indi')


def test_grafik_pdf_secilen_figuru_ekranin_dilinde_yollar(tarayici, yanit):
    metin = yanit(tarayici, 'hibrit')
    s = _sayfa(tarayici, 'hibrit', metin)
    _uca_yanit(s, status=200, content_type='application/pdf', body='%PDF-1.4')
    _ac(s)
    s.select_option('[data-ak=grafik] select', 'thrust_altitude')
    with s.expect_download() as i:
        s.click('[data-ak=grafik] > .dug')
    assert i.value.suggested_filename.endswith(
        '_irtifaya_gore_toplam_impuls.pdf')
    g = json.loads(s.istekler[0][1])
    assert g['chart_title'] == 'İrtifaya göre toplam impuls'
    ham = json.loads(json.loads(metin)['plots']['thrust_altitude'])
    yeni = json.loads(g['chart_data'])
    assert [(d.get('x'), d.get('y')) for d in yeni['data']] == [
        (d.get('x'), d.get('y')) for d in ham['data']]       # sayılar aynı
    assert yeni['layout']['title'] != ham['layout']['title']
    s.close()


def test_duran_cizim_motoru_yeniden_acmayi_soyler(sivi):
    _cevapla(sivi, status=503, content_type='application/json',
             body=json.dumps({'status': 'renderer_unavailable', 'error':
                              'sheet could not be drawn (chart renderer '
                              '(kaleido) unavailable or timed out)'}))
    sivi.click('[data-ak=cizim] > .dug')
    sivi.wait_for_selector('[data-ak=cizim] .akd.hata')
    metin = _durum(sivi, 'cizim').inner_text()
    assert 'yeniden açın' in metin, metin
    # Sunucunun iç adı ve İngilizce cümlesi kullanıcıya gösterilmez.
    assert 'kaleido' not in metin and 'renderer' not in metin, metin
    assert sivi.is_enabled('[data-ak=cizim] > .dug')


def test_suren_is_gecen_sureyi_yazar_sira_bekler_vazgecilir(sivi):
    sivi.unroute(UCLAR)
    sivi.istekler.clear()
    sivi.route(UCLAR, lambda r: sivi.istekler.append(r.request.url))
    _ac(sivi)
    sivi.click('[data-ak=step] > .dug')
    sivi.click('[data-ak=stl] > .dug')
    sivi.wait_for_function("/ [2-9] s/.test(document.querySelector("
                           "'[data-ak=step] .akd').innerText)", timeout=9000)
    assert '%' not in _durum(sivi, 'step').inner_text()
    assert 'bekliyor' in _durum(sivi, 'stl').inner_text()
    assert len(sivi.istekler) == 1
    assert 'STEP' in sivi.inner_text('.akm summary em')
    sivi.click('[data-ak=step] [data-kes]')
    sivi.wait_for_function("/Hazırlanıyor/.test(document.querySelector("
                           "'[data-ak=stl] .akd').innerText)")
    assert len(sivi.istekler) == 2
    assert _durum(sivi, 'step').inner_text() == ''
    sivi.click('[data-ak=stl] [data-kes]')
    sivi.wait_for_function("document.querySelector('.akm summary em')"
                           ".textContent === ''")
    assert not sivi.hatalar


# ------------------------------------------------ D: CAD'den al
ONERI = {'throat_diameter_mm': 21.37, 'exit_diameter_mm': 55.5,
         'chamber_diameter_mm': 81.25, 'chamber_length_mm': 402.5}
STEP_YANITI = {
    'filename': 'a.step', 'unit': 'mm', 'analysis_seconds': 0.1,
    'warnings': ['assembly <b>x</b>'], 'solid_analyzed_index': 0,
    'solids': [{'index': 0, 'name': 'chamber__long', 'volume_mm3': 1e6}],
    'candidates': [{'kind': 'cylinder', 'surface': 'inner', 'd1_mm': 81.25,
                    'z0_mm': 0, 'z1_mm': 402.5}],
    'profile_2d': {'outer': [[0, 45], [402, 45]], 'inner': [[0, 40], [402, 40]]},
    'suggestions': {k: {'value': v, 'confidence': 'high',
                        'candidate_index': 0} for k, v in ONERI.items()},
}
ALANLAR = ("() => Object.fromEntries([...document.querySelectorAll("
           "'input[id],select[id]')].filter(e => !/^(ak_|si_)/.test(e.id) &&"
           " e.type !== 'file').map(e => [e.id, e.value]))")


@pytest.mark.parametrize('tur', list(MOTOR))
def test_cadden_al_ayni_alanlara_ayni_degeri_yazar(tarayici, yanit, tmp_path,
                                                   tur):
    dosya = tmp_path / 'a.step'
    dosya.write_text('ISO-10303-21;')
    (b, taban), m = tarayici, MOTOR[tur]
    e = b.new_page()
    y = _sayfa(tarayici, tur, yanit(tarayici, tur))
    for s in (e, y):
        s.route('**/api/import/step', lambda r: r.fulfill(
            body=json.dumps(STEP_YANITI), content_type='application/json'))
    e.goto(f"{taban}{m['eski']}?project={quote(m['proje'])}")
    e.wait_for_load_state('networkidle')
    e.wait_for_timeout(1000)
    e0 = e.evaluate(ALANLAR)
    e.evaluate("StepImportUI._analyze(new File(['x'], 'a.step'), null)")
    e.wait_for_selector('#si_apply')
    e.click('#si_apply')
    e1 = e.evaluate(ALANLAR)
    y0 = y.evaluate(ALANLAR)
    _ac(y)
    with y.expect_file_chooser() as f:
        y.click('[data-cadal]')
    f.value.set_files(str(dosya))
    y.wait_for_selector('.akol')
    # bulunamayan ölçü boş; formda yeri olmayan ölçü kapalı ve nedenli
    assert y.input_value('#ak_wall_thickness_mm') == ''
    satir = y.locator('.akol div')
    assert 'Bulunamadı' in satir.nth(4).inner_text()
    if tur != 'hibrit':
        assert y.is_disabled('#ak_chamber_length_mm')
        assert ('tane boyu' if tur == 'kati' else 'karşılığı yok') in \
            satir.nth(3).inner_text()
    assert y.locator('.akcad .uy b').count() == 0     # sunucu metni HTML değil
    y.click('.akcad .dug.ana')
    y.wait_for_selector('.akcad', state='detached')
    y1 = y.evaluate(ALANLAR)
    degisen = {k: v for k, v in e1.items() if v != e0.get(k)}
    assert len(degisen) >= 3
    assert {k: v for k, v in y1.items() if v != y0.get(k)} == degisen
    y.wait_for_function("document.querySelector('#ekran')"
                        ".classList.contains('bayat')")
    y.close()
    e.close()


# ------------------------------------------------ E, F, G2: görünüş ve dil
OLC = """() => { const p = document.querySelector('.akp'), W = innerWidth, o = [];
  const r = p.getBoundingClientRect();
  if (r.left < 0 || r.right > W + .5) o.push(['menü taştı', r.left, r.right]);
  if (document.documentElement.scrollWidth > W) o.push(['yatay taşma']);
  const S = [], w = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) { const n = w.currentNode, e = n.parentElement;
    if (!n.data.trim() || e.closest('.gizli,option') || !e.checkVisibility()) continue;
    if (parseFloat(getComputedStyle(e).fontSize) < 12) o.push(['punto', n.data]);
    const g = document.createRange(); g.selectNodeContents(n);
    for (const q of g.getClientRects()) if (q.width > 1) S.push([q, n]); }
  for (let i = 0; i < S.length; i++) for (let j = i + 1; j < S.length; j++) {
    const [a, n] = S[i], [b, k] = S[j]; if (n === k) continue;
    const x = Math.min(a.right, b.right) - Math.max(a.left, b.left),
          y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (x > 1 && y > 3) o.push(['çakışma', n.data, k.data]); }
  return o; }"""


@pytest.mark.parametrize('tur', list(MOTOR))
def test_tasma_punto_cakisma_ham_metin(tarayici, yanit, tur):
    for dil in ('tr', 'en'):
        s = _sayfa(tarayici, tur, yanit(tarayici, tur), dil)
        _uca_yanit(s, status=422, content_type='application/json',
                   body=json.dumps({'error': 'a long server reason ' * 6}))
        for w, h in ((1440, 900), (1280, 800), (720, 1000)):
            s.set_viewport_size({'width': w, 'height': h})
            s.wait_for_timeout(150)
            _ac(s)
            if w == 1440:
                s.click('[data-ak=step] > .dug')
                s.wait_for_selector('[data-ak=step] .akd.hata')
            assert s.evaluate(OLC) == [], (dil, w)
        metin = s.inner_text('.akp') + s.inner_text('.akm summary')
        assert not [h for h in HAM if h in metin]
        assert 'lüle' not in metin.lower()
        assert not s.hatalar
        s.close()


@pytest.mark.parametrize('tur', ['hibrit', 'sivi'])
def test_daralan_pencerede_eski_parca_seridi_sayfayi_tasirmaz(
        tarayici, yanit, tur):
    """Parça şeridinin düğmeleri piksel konumludur ve pencere daralınca bir
    SONRAKİ karede yeniden yazılır. O karede (işlemci doluyken yüzlerce ms)
    eski düğmeler sayfayı sağa taşırıyordu: 720 pikselde 764–830. Yukarıdaki
    sınama bunu yalnız yük altında, rastgele yakalıyordu; burada bayat düğme
    elle konur ve aynı işte ölçülür."""
    s = _sayfa(tarayici, tur, yanit(tarayici, tur), 'en')
    s.set_viewport_size({'width': 720, 'height': 1000})
    s.wait_for_timeout(400)
    once, bayat = s.evaluate("""() => {
      const D = document.documentElement, b = document.querySelector(
        '#parca button'), o = D.scrollWidth - innerWidth;
      b.style.left = innerWidth + 'px'; b.style.width = '110px';
      return [o, D.scrollWidth - innerWidth]; }""")
    assert (once, bayat) == (0, 0)
    s.close()


def test_klavye_ve_dil_degisimi(tarayici, yanit):
    s = _sayfa(tarayici, 'hibrit', yanit(tarayici, 'hibrit'))
    s.focus('.akm summary')
    s.keyboard.press('Enter')
    assert s.evaluate("document.querySelector('.akm').open")
    s.keyboard.press('Tab')
    s.keyboard.press('ArrowDown')
    assert s.evaluate("!!document.activeElement.closest('.akp')")
    s.keyboard.press('Escape')
    assert not s.evaluate("document.querySelector('.akm').open")
    assert s.evaluate("document.activeElement.closest('.akm') !== null")
    s.evaluate("I18N.setLang('en')")
    s.wait_for_function("document.querySelector('.akm summary span')"
                        ".textContent === 'Export'")
    assert s.locator('.akm').count() == 1
    _ac(s)
    assert 'Technical drawing' in s.inner_text('.akp')
    s.close()


def test_sozluk_iki_dilde_esit():
    m = (UI / 'i18n' / 'i18n_ui_aktarim.js').read_text(encoding='utf-8')
    en, tr = m.split('        tr: {')
    a, b = (re.findall(r"'(ui\.ak\.[^']+)':", x) for x in (en, tr))
    assert len(a) == len(set(a)) and a == b
    kod = ''.join(p.read_text(encoding='utf-8')
                  for p in sorted((UI / 'js' / 'aktarim').glob('*.js')))
    kullanilan = set(re.findall(r"'(ui\.ak\.[\w.]*\w)'", kod))
    assert kullanilan <= set(a)
    # adı parçadan kurulan anahtarlar: her cümlenin karşılığı var
    for k in re.findall(r"/, '(\w+)'", kod):
        assert 'ui.ak.u.' + k in a
    assert 'lüle' not in m.lower()
