"""İlk kullanıcı turu (V310/T7): programı kılavuzsuz gezen mühendisin bulguları.

Her sınama turda gözle görülmüş bir kusurun yolunu yürür. Beklenti ekranın kendi
çıktısından değil, girilen değerden, sunucunun yanıtından ya da adlandırma
kuralından kurulur. Ölçütler: docs/scofield/raw/OH/V310/bit-ilk-kullanici/OLCUTLER.md.
"""
import pytest

from tools import gorsel_kapi as gk

HAZIR = "document.documentElement.dataset.hazir === '1'"
#: tür, değiştirilen alan ve değer, hesap için ayrıca gereken alanlar
MOTORLAR = {
    'kati': ('outer_diameter', '90', ()),
    'sivi': ('chamber_pressure', '45', (('thrust', '20000'), ('mixture_ratio', '2.2'))),
    'hibrit': ('burn_time', '8', ()),
}


def ac(tarayici, yol, dil='tr'):
    b, taban = tarayici
    s = b.new_context(viewport={'width': 1440, 'height': 900},
                      locale={'tr': 'tr-TR', 'en': 'en-US'}[dil]).new_page()
    s.add_init_script("try{if(!localStorage.getItem('hrma_lang'))"
                      "localStorage.setItem('hrma_lang','%s')}catch(e){}" % dil)
    s.sorular, s.hatalar = [], []
    s.on('dialog', lambda d: (s.sorular.append(d.type), d.accept()))
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.set_default_timeout(120000)
    s.taban = taban
    s.goto(taban + yol)
    s.wait_for_function(HAZIR)
    return s


def yaz(s, alan, deger):
    s.evaluate("i => { const b = document.getElementById(i).closest('.gr')"
               ".querySelector(':scope > button'); if (b.getAttribute('aria-expanded') === "
               "'false') b.click(); }", alan)
    s.fill('#' + alan, deger)


def hesapla(s):
    s.click('#hesapla')
    s.wait_for_function(gk.BITTI, timeout=240000)
    s.wait_for_timeout(400)


def metin(s, secici):
    return ' '.join(s.locator(secici).first.inner_text().split())


@pytest.mark.parametrize('tur', sorted(MOTORLAR))
def test_analizlerden_donunce_motor_durur(tarayici, tur):
    """Kaydedilmemiş motor Analizler'e gidip dönünce form ve sonuç bırakıldığı gibidir."""
    alan, deger, ek = MOTORLAR[tur]
    s = ac(tarayici, '/yeni/' + tur)
    for a, v in (*ek, (alan, deger)):
        yaz(s, a, v)
    hesapla(s)
    once = metin(s, '#kunye')
    assert '–' not in once[:40]
    s.click('.gor a[href="/yeni/analiz"]')
    s.wait_for_function(HAZIR)
    assert s.locator('.kenar button').count() > 10
    s.locator('.gor a').first.click()
    s.wait_for_function(HAZIR)
    s.wait_for_timeout(600)
    assert s.input_value('#' + alan) == deger
    assert metin(s, '#kunye') == once
    assert s.locator('.bayatlik').count() == 0
    assert s.sorular == [], 'aynı motorun öbür ekranına geçerken tarayıcı soru sordu'
    assert s.hatalar == []
    # yeni motor bağlantısı eski motoru getirmez
    s.goto(s.taban + '/yeni/' + tur)
    s.wait_for_function(HAZIR)
    assert s.input_value('#' + alan) != deger
    assert metin(s, '#kunye') != once
    s.context.close()


def test_okunmayan_on_deger_sayi_gibi_durmaz(tarayici):
    """Hibritte gönderilmeyen 5 mm cidar ve 'otomatik' anlamındaki 0 sayı diye yazılmaz."""
    s = ac(tarayici, '/yeni/hibrit')
    kutu = ("i => { const e = document.getElementById(i); return JSON.parse(getComputedStyle("
            "e.parentElement, '::before').content); }")
    govde = "async () => (await import('/static/ui/js/hibrit/form.js')).govde()"
    for a in ('wall_thickness', 'mass_flux_chamber', 'initial_port_diameter'):
        s.evaluate("i => document.getElementById(i).closest('.gr').querySelector("
                   "'.ic').hidden = false", a)
        assert s.evaluate(kutu, a) == 'otomatik', a
    assert 'wall_thickness' not in s.evaluate(govde)
    yaz(s, 'wall_thickness', '3')
    s.press('#wall_thickness', 'Tab')
    assert s.evaluate(kutu, 'wall_thickness') == '3'
    assert s.evaluate(govde)['wall_thickness'] == 3
    s.context.close()


@pytest.mark.parametrize('secim,ad', (('', 'bombeli'), ('flat', 'düz')))
def test_kati_kapak_etiketi_hesaplanan_kapagi_soyler(tarayici, secim, ad):
    s = ac(tarayici, '/yeni/kati')
    if secim:
        s.evaluate("v => { const e = document.getElementById('closure_type'); e.value = v; "
                   "e.dispatchEvent(new Event('change', {bubbles: true})); }", secim)
    hesapla(s)
    k = s.evaluate("window.currentResults.structural_analysis.end_cap_analysis")
    assert k['closure_type'] == (secim or 'dished')
    s.click('.gor a[href="#sonuc"]')
    s.wait_for_selector('#ks3', state='attached')
    et = s.evaluate("""async () => { const V = await import('/static/ui/js/kati/veri.js');
        const r = await fetch('/api/ui/cad-plan', {method: 'POST', headers: {'Content-Type':
        'application/json'}, body: JSON.stringify({motor_type: 'solid', results:
        window.currentResults})}); return V.modelKur(window.currentResults, {}, await r.json()).kapak; }""")
    assert et['tip'] == k['closure_type']
    assert et['et'] == pytest.approx(k['closure_thickness_mm'])
    assert s.evaluate("t => window.I18N.t('ui.kt.kap.' + t)", et['tip']) == ad
    s.context.close()


def test_kayitli_projede_dosya_projenin_adiyla_baslar(tarayici):
    s = ac(tarayici, '/yeni/sivi')
    ver = """async a => { const m = await import('/static/ui/js/aktarim/is.js');
        history.replaceState(null, '', a.adres); return a.adlar.map(m.projeAdi); }"""
    adlar = ['HRMA_LIQUID_profile.dxf', 'HRMA-SOLID.eng', 'liquid_engine_cad_17.zip',
             'propellant_tanks_cad_17.zip', 'Benim_Motorum_STEP_package.zip']
    assert s.evaluate(ver, {'adres': '/yeni/sivi', 'adlar': adlar}) == adlar
    assert s.evaluate(ver, {'adres': '/yeni/sivi?project=%C4%B0lk%20s%C4%B1v%C4%B1%20motorum',
                            'adlar': adlar}) == [
        'Ilk_sivi_motorum_profile.dxf', 'Ilk_sivi_motorum.eng', 'Ilk_sivi_motorum_cad_17.zip',
        'Ilk_sivi_motorum_propellant_tanks_cad_17.zip', 'Benim_Motorum_STEP_package.zip']
    s.context.close()


@pytest.mark.parametrize('kapanir,anahtar', ((True, 'ui.uc.c.perde'),
                                             (False, 'ui.uc.c.perdeYetmez')))
def test_kapatmayan_perde_care_diye_onerilmez(tarayici, kapanir, anahtar):
    s = ac(tarayici, '/yeni/ucus')
    r = s.evaluate("""async kapanir => { const M = await import('/static/ui/js/ucus/model.js');
        const ham = await (await fetch('/static/ui/js/ucus/model.js')).text();
        const kod = JSON.parse(/GECERSIZ = (\\[[^\\]]*\\])/.exec(ham)[1].replace(/'/g, '"'))[0];
        const y = {summary: {}, calkanti: {yayim: {neden_kodu: kod, t_gecersiz_bas_s: 6.9},
          slosh_stability: {tanklar: [], bafl_onerisi: {pencere_kapaniyor: kapanir, nominal:
          {tanklar: [{tank_id: 'oksitleyici', oneri: {halka_sayisi: 5, width_ratio: .38}}]}}}}};
        return M.hukum({tam: y}).care; }""", kapanir)
    assert r == [s.evaluate('k => window.I18N.t(k)', anahtar)]
    s.context.close()


@pytest.mark.parametrize('dil,kok', (('tr', 'Aynı anda en çok 2 analiz'),
                                     ('en', 'At most 2 analyses')))
def test_analiz_siniri_ekranin_dilinde(tarayici, dil, kok):
    s = ac(tarayici, '/yeni/analiz', dil)
    assert s.evaluate("""async () => (await import('/static/ui/js/analiz/kosu.js')).retMetni({
        status: 'error', error: 'analysis_jobs_busy', running: 2, max_running: 2,
        message: '2 analyses are already running (limit 2). Stop one or wait for it.'}, 503)"""
                      ).startswith(kok)
    s.context.close()


def test_cok_portlu_blok_3b_akis_kaydinda(tarayici):
    """3B akış sahnesi yakıt bloğunu ve port düzenini alır (motor-plani yalnız dönel parça verir)."""
    s = ac(tarayici, '/yeni/hibrit')
    s.evaluate("() => { const e = document.getElementById('grain_shape'); e.value = "
               "'circular_ring'; e.dispatchEvent(new Event('change', {bubbles: true})); }")
    for a, v in (('grain_count', '6'), ('grain_center_port_ratio', '1'),
                 ('residual_web_thickness', '2')):
        yaz(s, a, v)
    hesapla(s)
    s.click('.gor a[href="/yeni/analiz"]')
    s.wait_for_function(HAZIR)
    k = s.evaluate("""async () => { const D = await import('/static/ui/js/analiz/devir.js'),
        M = await import('/static/ui/js/analiz/motor3b.js'), G = await import(
        '/static/ui/js/hibrit/tanegeo.js'), k = await M.motorKaydi3b(await D.oku());
        return {parca: k.parcalar.map(p => p.name), port: k.tane && G.portHalkalari(
        k.tane.duzen, {}).length}; }""")
    assert 'fuel_grain' in k['parca']
    assert k['port'] == 7                       # ortada bir, çevrede altı port
    s.context.close()


def test_cozulmemis_cidar_sicakliginda_yesil_onay_yok(tarayici):
    """Işınımla soğutulan sıvı motorda yanma süresi boşken cidar sıcaklığı çözülmez: emniyet
    katsayısı formdaki sınır sıcaklıkta okunur, hedefi geçse de onay işareti almaz."""
    s = ac(tarayici, '/yeni/sivi')
    for a, v in (('thrust', '25000'), ('chamber_pressure', '50'), ('mixture_ratio', '2.3')):
        yaz(s, a, v)
    s.evaluate("() => { const e = document.getElementById('cooling_type'); e.value = 'radiative'; "
               "e.dispatchEvent(new Event('change', {bubbles: true})); }")
    hesapla(s)
    y = s.evaluate("({sf: window.currentResults.structural_analysis.chamber_structure."
                   "hoop_safety_factor, kod: window.currentResults.input_warnings.map(w => w.code)})")
    assert y['sf'] > 2.5 and 'warn.liquid.wall_temperature_assumed_target' in y['kod']
    assert metin(s, '#kunye').endswith('hedef 2,50; cidar sıcaklığı çözülmedi')
    s.click('.gor a[href="#sonuc"]')
    s.locator('.kenar button', has_text='Yapı ve testler').click()
    s.wait_for_timeout(300)
    assert 'Cidar sıcaklığı çözülmedi' in s.evaluate(
        "[...document.querySelectorAll('.pano')].pop().innerText")
    s.context.close()
