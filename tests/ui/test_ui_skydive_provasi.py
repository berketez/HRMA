"""Skydive provası (V310/T32): sıvı motoru ve projeyi ilk kez kullanan kişi.

Her sınama gezintide gözle görülmüş bir kusurun yolunu yürür. Beklenti girilen
değerden, sunucunun yanıtından ya da CAD kaydından kurulur; ekranın bugünkü
çıktısı kopyalanmaz. Ölçütler:
docs/scofield/raw/OH/V310/t32-skydive-provasi/OLCUTLER.md.
"""
import re

import pytest

from tests.ui.test_ui_ilk_kullanici import HAZIR, ac, hesapla, metin, yaz

ALAN = re.compile(r'(?<![\w./\\-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w/\\(-]|\.\w)')
NOKTA = {'tr': ',', 'en': '.'}


def sec(s, alan, deger):
    s.evaluate("i => { const b = document.getElementById(i).closest('.gr')"
               ".querySelector(':scope > button'); if (b.getAttribute('aria-expanded') === "
               "'false') b.click(); }", alan)
    s.select_option('#' + alan, deger)


def tusla(s, alan, yazi):
    """Kullanıcı gibi: tuş tuş (fill olayı güvenilir sayılmayan kollar için)."""
    yaz(s, alan, '')
    s.click('#' + alan)
    s.keyboard.type(yazi)


def temel(s, **ek):
    for a, v in {'thrust': '10000', 'chamber_pressure': '40', 'mixture_ratio': '2.3', **ek}.items():
        yaz(s, a, v)


def yanitla(s):
    """Hesapla'ya basar, /calculate_liquid yanıtını döner (ret dahil)."""
    with s.expect_response(lambda r: r.url.endswith('/calculate_liquid'), timeout=240000) as r:
        s.click('#hesapla')
    s.wait_for_function("!document.querySelector('#hesapla').disabled")
    s.wait_for_timeout(300)
    return r.value


@pytest.mark.parametrize('tur,alan,deger,ek', [
    ('sivi', 'chamber_pressure', '45', (('thrust', '20000'), ('mixture_ratio', '2.2'))),
    ('kati', 'outer_diameter', '90', ()),
    ('hibrit', 'burn_time', '8', ())])
def test_yenileyince_form_ve_sonuc_durur(tarayici, tur, alan, deger, ek):
    """F5 kaydedilmemiş formu ve sonucu siliyordu."""
    s = ac(tarayici, '/yeni/' + tur)
    for a, v in (*ek, (alan, deger)):
        yaz(s, a, v)
    hesapla(s)
    once = metin(s, '#kunye')
    s.reload()
    s.wait_for_function(HAZIR)
    s.wait_for_timeout(500)
    assert s.input_value('#' + alan) == deger
    assert metin(s, '#kunye') == once
    assert not s.evaluate("document.querySelector('.ust .kd').hidden"), 'kaydedilmemiş durumu düştü'
    # sıfırdan açılan ekran eski motoru getirmez
    s.goto(s.taban + '/yeni/' + tur)
    s.wait_for_function(HAZIR)
    assert s.input_value('#' + alan) != deger
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_binlik_ayirici_nasil_okundugunu_yazar(tarayici, dil):
    """"250.000" yazan kullanıcı uyarı görmeden 250 N'luk motor hesaplıyordu."""
    s = ac(tarayici, '/yeni/sivi', dil)
    not_ = "i => { const n = document.getElementById(i).closest('.al')" \
           ".querySelector('small[data-binlik]'); return n ? n.textContent : null; }"
    tusla(s, 'thrust', '250.000')
    m = s.evaluate(not_, 'thrust')
    assert m and re.search(r'\b250\b', m) and '250000' in m and 'ui.' not in m
    assert float(s.input_value('#thrust')) == 250, 'değer değiştirilmemeli'
    tusla(s, 'thrust', '250000')
    assert s.evaluate(not_, 'thrust') is None
    tusla(s, 'mixture_ratio', '2.35')
    assert s.evaluate(not_, 'mixture_ratio') is None
    tusla(s, 'mixture_ratio', '2.350')
    assert '2%s35' % NOKTA[dil] in s.evaluate(not_, 'mixture_ratio')
    s.context.close()


@pytest.mark.parametrize('metni,bek', [
    ('25.000', [25, 25000]), ('1,200', [1.2, 1200]), ('0.125', None), ('2.45', None),
    ('1000', None), ('12.3456', None), ('1234.567', None), ('', None)])
def test_binlik_kurali(tarayici, metni, bek):
    s = getattr(test_binlik_kurali, 's', None)
    if s is None:
        s = test_binlik_kurali.s = ac(tarayici, '/yeni/ayarlar')
    o = s.evaluate("async m => (await import('/static/ui/js/binlik.js')).binlikOku(m)", metni)
    assert (o and [o['okunan'], o['binlik']]) == bek


@pytest.mark.parametrize('dil,cumle', [('tr', 'İtki sıfırdan büyük olmalı'),
                                       ('en', 'Thrust must be greater than zero')])
@pytest.mark.parametrize('deger', ('0', '-5'))
def test_sifir_itki_kutusunu_gosterir(tarayici, dil, cumle, deger):
    """Sunucu bu reddi alan adı vermeden yazıyor: kutu işaretlenmiyor, çare söylenmiyordu."""
    s = ac(tarayici, '/yeni/sivi', dil)
    temel(s, thrust=deger)
    r = yanitla(s)
    assert r.status == 400 and 'invalid_fields' not in r.json()
    m = metin(s, '#ret')
    assert cumle in m and deger.lstrip('-') in m
    assert s.get_attribute('#thrust', 'aria-invalid') == 'true'
    assert s.input_value('#thrust') == deger
    s.context.close()


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_vakumda_bos_genisleme_orani_neden_istendigi(tarayici, dil):
    """Boş kutu için "1,5 ile 300 arasında olmalı" yazıyor, neden istendiği yazmıyordu."""
    s = ac(tarayici, '/yeni/sivi', dil)
    temel(s)
    sec(s, 'design_ambient_mode', 'vacuum')
    y = yanitla(s).json()
    f = y['invalid_fields'][0]
    assert f['field'] == 'nozzle_expansion_ratio' and s.input_value('#nozzle_expansion_ratio') == ''
    m = metin(s, '#ret')
    n = NOKTA[dil]
    assert {'tr': 'boş', 'en': 'is empty'}[dil] in m
    assert (('%g' % f['min']).replace('.', n)) in m and '%g' % f['max'] in m
    assert {'tr': 'vakum', 'en': 'vacuum'}[dil] in m.lower(), 'neden yazmıyor'
    s.context.close()


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_elektrikli_pompa_reddi_ve_uyarisi_alan_adiyla(tarayici, dil):
    s = ac(tarayici, '/yeni/sivi', dil)
    temel(s, thrust='25000', chamber_pressure='70')
    sec(s, 'engine_cycle', 'electric_pump')
    y = yanitla(s).json()
    eksik = y['missing_fields']
    assert eksik
    ad = s.evaluate("l => l.map(i => document.querySelector(`label[for=\"${i}\"]`).innerText.trim())",
                    eksik)
    m = metin(s, '#ret')
    assert all(a in m for a in ad) and ALAN.findall(m) == []
    isaretli = s.evaluate("[...document.querySelectorAll('.al.hatali input, .al.hatali select')].map(e => e.id)")
    assert sorted(isaretli) == sorted(eksik), 'yalnız boş alanlar işaretlenir'
    for a, v in zip(eksik, ('90', '95')):
        yaz(s, a, v)
    r = yanitla(s)
    assert r.status == 200 and not s.is_visible('#ret')
    # türbini olmayan çevrimde "türbin gücü –" yazmaz
    s.evaluate("location.hash = '#sonuc'")
    s.click('.kenar [data-bol=turbo]')
    bas = metin(s, '#b-turbo').split('rpm')[0]
    assert '–' not in bas and {'tr': 'türbin gücü', 'en': 'turbine power'}[dil] not in bas.lower()
    s.evaluate("location.hash = '#calisma'")
    uy = s.evaluate("[...document.querySelectorAll('#uyk details')].map(e => e.textContent)")
    assert uy and [k for u in uy for k in ALAN.findall(u) if k.startswith(('electric_', 'battery_'))] == []
    s.context.close()


def test_vakum_motorunun_ateslemesi_tasarim_ortaminda_acilir(tarayici):
    """Vakum nozulu deniz seviyesinde ayrılır: ekran itkisiz ve jetsiz açılıyordu."""
    s = ac(tarayici, '/yeni/sivi', 'en')
    temel(s, nozzle_expansion_ratio='60')
    sec(s, 'design_ambient_mode', 'vacuum')
    y = yanitla(s).json()
    assert y['design_ambient']['is_sea_level'] is False
    s.wait_for_function("document.querySelector('#bosluk').hidden", timeout=120000)
    s.evaluate("location.hash = '#ates'")
    s.wait_for_selector('#gAtes [data-h]')
    s.wait_for_timeout(500)
    m = metin(s, '#gAtes .deger')
    kn = re.search(r'Thrust ([\d.]+) kN', m)
    assert kn and float(kn.group(1)) == pytest.approx(y['thrust'] / 1000, rel=0.01), m
    # kullanıcının seçtiği irtifa görünüm değişince geri alınmaz
    s.evaluate("() => { const r = document.querySelector('#gAtes input'); r.value = 500; r.dispatchEvent(new Event('input')); }")
    h = metin(s, '#gAtes [data-h]')
    s.evaluate("location.hash = '#calisma'")
    s.evaluate("location.hash = '#ates'")
    s.wait_for_timeout(300)
    assert metin(s, '#gAtes [data-h]') == h
    s.context.close()


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_atesleme_degerleri_ust_uste_binmez(tarayici, dil):
    """Deniz seviyesinde uyumlu nozulda "çizilmez, pe = pa" itkinin üstüne biniyordu."""
    s = ac(tarayici, '/yeni/sivi', dil)
    temel(s)
    assert yanitla(s).status == 200
    s.wait_for_function("document.querySelector('#bosluk').hidden", timeout=120000)
    s.evaluate("location.hash = '#ates'")
    s.wait_for_selector('#gAtes .deger dd')
    for w in (1440, 1280, 1100):
        s.set_viewport_size({'width': w, 'height': 900})
        s.wait_for_timeout(300)
        k = s.evaluate("""[...document.querySelectorAll('#gAtes .deger dd')].map(e => {
            const r = document.createRange(); r.selectNodeContents(e); const b = r.getBoundingClientRect();
            return [b.left, b.right, b.top, b.bottom]; })""")
        assert len(k) == 5
        for i, a in enumerate(k):
            for b in k[i + 1:]:
                assert not (a[0] < b[1] - 1 and b[0] < a[1] - 1 and a[2] < b[3] - 1 and b[2] < a[3] - 1), (w, k)
    s.context.close()


def test_acilan_proje_ne_yapilacagini_soyler(tarayici):
    """Proje açıkken boş sahne "girdileri doldurun ya da bir proje açın" diyordu."""
    s = ac(tarayici, '/yeni/sivi?project=Example%20Liquid%20LOX-RP1%2025kN', 'en')
    assert s.input_value('#thrust') != ''
    m = metin(s, '#bosluk')
    assert 'open a project' not in m and 'Calculate' in m
    s.context.close()


@pytest.mark.parametrize('dil,soz', [('tr', 'geçersiz'), ('en', 'not valid')])
def test_eriyen_cidar_yesil_onay_almaz(tarayici, dil, soz):
    """Film soğutmada cidar 3200 K iken katsayı hedefi tutuyor, ekran onay işareti koyuyordu."""
    s = ac(tarayici, '/yeni/sivi', dil)
    temel(s, chamber_pressure='20', mixture_ratio='2.2')
    sec(s, 'cooling_type', 'film_cooling')
    for a, v in (('film_cooling_percent', '10'), ('max_wall_temp', '900'), ('max_burn_duration', '30')):
        yaz(s, a, v)
    c = yanitla(s).json()['structural_analysis']['chamber_structure']
    assert c['model_validity_limit_exceeded'] is True
    assert c['hoop_safety_factor'] >= c['safety_factor'], 'katsayı hedefi tutmalı ki onay sınansın'
    h = s.locator('#kunye .huk')
    assert soz in h.inner_text()
    # işaret: hedefi tutmayan motorunkiyle aynı uyarı, onay değil
    isaret = "async () => (await import('/static/ui/js/cekirdek.js')).IK.uyari"
    assert s.evaluate("a => { const d = document.createElement('span'); d.innerHTML = a;"
                      " return document.querySelector('#kunye .huk svg').outerHTML === d.firstElementChild.outerHTML; }",
                      s.evaluate(isaret))
    s.evaluate("location.hash = '#sonuc'")
    s.click('.kenar [data-bol=isil]')
    assert soz in metin(s, '#b-isil')
    s.context.close()


def test_gecerli_cidarin_hukmu_degismez(tarayici):
    s = ac(tarayici, '/yeni/sivi', 'en')
    temel(s, thrust='25000', chamber_pressure='50')
    c = yanitla(s).json()['structural_analysis']['chamber_structure']
    assert not c.get('model_validity_limit_exceeded')
    assert 'target 2.50' in metin(s, '#kunye .huk')
    s.context.close()


@pytest.mark.parametrize('dil,soz', [('tr', 'modellenmiyor'), ('en', 'not modelled')])
@pytest.mark.parametrize('tip', ('aerospike', 'dual_bell'))
def test_modellenmeyen_nozul_turu_soylenir(tarayici, dil, soz, tip):
    """Aerospike seçen kullanıcı hiçbir uyarı görmeden %80 çan nozulu alıyordu."""
    s = ac(tarayici, '/yeni/sivi', dil)
    temel(s, thrust='25000', chamber_pressure='50')
    sec(s, 'nozzle_type', tip)
    s.wait_for_timeout(200)
    kutu = "document.getElementById('nozzle_type').closest('.al').innerText.toLowerCase()"
    assert soz in s.evaluate(kutu) and '80' in s.evaluate(kutu)
    assert yanitla(s).json()['nozzle_angles']['nozzle_contour_modelled'] is False
    uy = s.evaluate("[...document.querySelectorAll('#uyk details')].map(e => e.textContent.toLowerCase())")
    assert len([u for u in uy if soz in u and '80' in u and 'ui.sv' not in u]) == 1
    sec(s, 'nozzle_type', 'bell_80')
    s.wait_for_timeout(200)
    assert soz not in s.evaluate(kutu)
    s.context.close()


def test_kapanmayan_cevrim_ekranin_dilinde(tarayici):
    """Açık genleştirici çevrimin reddi Türkçe ekranda İngilizce iç cümleydi."""
    s = ac(tarayici, '/yeni/sivi', 'tr')
    s.route('**/calculate_liquid', lambda r: r.fulfill(status=400, json={
        'error': 'The open-cycle propellant ledger (engine thrust = main chamber + turbine '
                 'exhaust) did not close: the cycle power balance stopped converging '
                 '(not_converged).', 'error_type': 'ValueError'}))
    temel(s)
    yanitla(s)
    m = metin(s, '#ret')
    assert 'çevrim' in m and 'değiştirin' in m
    assert ALAN.findall(m) == [] and 'propellant' not in m
    s.context.close()


def test_gecis_rejimi_uyarisi_iki_dilde(tarayici):
    s = ac(tarayici, '/yeni/sivi', 'tr')
    c = ('Reynolds number 3183 falls in the transitional band (2300-4000) where neither the laminar '
         'f = 64/Re law nor the Haaland turbulent correlation is valid; the friction pressure drop below '
         'is an interpolation of unknown accuracy (invalid range declared - no silent extrapolation).')
    m = s.evaluate("async c => (await import('/static/ui/js/sivi_veri.js')).uyariMetni({ message: c, status: 'out_of_validity' })", c)
    assert 'geçiş bölgesinde' in m and '3183' in m and 'transitional' not in m
    s.context.close()
