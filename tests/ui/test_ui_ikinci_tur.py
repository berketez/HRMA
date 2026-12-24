"""İkinci kullanıcı turu (V310/T26): İngilizce gezinti ve ilk kez koşulan analizler.

Her sınama turda gözle görülmüş bir kusurun yolunu yürür. Beklenti sunucunun
yanıtından, girilen değerden ya da elle hesaptan kurulur; ekranın bugünkü
çıktısı kopyalanmaz. Ölçütler: docs/scofield/raw/OH/V310/bit-ikinci-tur/OLCUTLER.md.
"""
import re
from urllib.parse import quote

import pytest

from tests.ui.test_ui_ilk_kullanici import HAZIR, ac, hesapla, metin

HIBRIT = 'Example Hybrid N2O-HTPB 3kN'
#: kullanıcı metninde görünmemesi gereken iç ad: alan_adi
ALAN = re.compile(r'(?<![\w./\\-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w/\\(-]|\.\w)')
#: tek harfli simge (sigma_y, a_t) alan adı değildir; katalog dosya adı yayımlanan künyedir
SIMGE = {'sigma_y', 'propellant_database'}


@pytest.fixture(scope='module')
def kati(tarayici):
    """Hesaplanmış katı motor ekranı; birkaç sınama paylaşır."""
    s = ac(tarayici, '/yeni/kati', 'en')
    hesapla(s)
    yield s
    s.context.close()


def bolum(s, ad):
    s.evaluate("location.hash = '#sonuc'")
    s.wait_for_selector('.kenar [data-bol=%s]' % ad)
    s.click('.kenar [data-bol=%s]' % ad)
    s.wait_for_timeout(300)


def dil(s, d):
    s.evaluate('d => window.I18N.setLang(d)', d)
    s.wait_for_timeout(800)


def test_ucus_arac_gorunumu_hibriti_cad_planindan_cizer(tarayici):
    """Hibritte plan isteği yanıtın bütünüyle gidiyor, plan boş dönüyor, motor yerine zarf çiziliyordu."""
    b, taban = tarayici
    s = ac(tarayici, '/yeni/ayarlar', 'en')
    plan = []
    s.on('response', lambda r: plan.append(r) if r.url.endswith('/api/ui/cad-plan') else None)
    s.goto(taban + '/yeni/ucus?project=' + quote(HIBRIT))
    s.wait_for_function(HAZIR, timeout=240000)
    s.click('[data-k=arac]')
    s.wait_for_selector('[data-p=motor]')
    s.wait_for_timeout(800)
    y = plan[-1].json()
    assert y['status'] == 'ok'
    donel = [p['id'] for p in y['parts'] if p['geometry'].get('profile_rz_mm')]
    assert {'H01', 'H02', 'H03', 'H07'} <= set(donel)
    cizilen = s.evaluate("[...document.querySelectorAll('[data-p=motor]')].map(e => e.dataset.id)")
    assert sorted(cizilen) == sorted(donel)
    assert 'zarf' not in cizilen
    assert 'has no CAD plan' not in s.inner_text('#ekran')
    assert s.hatalar == []
    s.context.close()


@pytest.mark.parametrize('d', ('en', 'tr'))
def test_dayanak_metninde_ic_ad_yok(kati, d):
    s, metinler = kati, []
    dil(s, d)
    for b in ('basarim', 'yapi', 'kutle', 'uyari'):
        bolum(s, b)
        metinler += s.evaluate("[...document.querySelectorAll('.pano .dayk p, .pano .uyl li')]"
                               '.filter(e => e.closest("details") || e.offsetParent).map(e => e.textContent)')
    dil(s, 'en')
    assert len(metinler) >= 15
    kalan = {k for m in metinler for k in ALAN.findall(m)} - SIMGE
    assert kalan == set()
    assert not [m for m in metinler if 'hrma.analysis' in m]


def test_duz_yalniz_ic_adi_degistirir(kati):
    duz = "async t => (await import('/static/ui/js/cekirdek.js')).duz(t)"
    s = kati
    dil(s, 'en')
    assert s.evaluate(duz, 'proof_pressure_bar = MDP x 1.5 (hrma.analysis.x.F); done') == \
        'proof pressure = MDP x 1.5; done'
    assert s.evaluate(duz, "is measured and published in meta['port_lif']['maks'], but (P8B2-08)") == \
        'is measured, but'
    assert s.evaluate(duz, 'Enter your own a and n. Evidence: tools/hibrit_dogruluk/RAPOR.md.') == \
        'Enter your own a and n.'
    ayni = 't = P*r/(sigma_y/SF), CF_vac x A_t, tools/x_y.md, SP-8073, 6-DOF'
    assert s.evaluate(duz, ayni) == ayni
    dil(s, 'tr')
    assert s.evaluate(duz, 'plate_thickness verilmedi') == 'plaka kalınlığı verilmedi'
    dil(s, 'en')


def test_sifira_yuvarlanan_eksi_deger_isaretsiz(kati):
    f = "async a => { const m = await import('/static/ui/js/cekirdek.js'); return m[a[0]](a[1], a[2]); }"
    bek = [('nf', -0.0004, 2, '0.00'), ('nf', -0.004, 2, '0.00'), ('nf', -0.006, 2, '−0.01'),
           ('nf', -3, 0, '−3'), ('pct', -0.0004, 2, '0.00%'), ('pct', 0.4, 1, '+0.4%'),
           ('pct', -0.4, 1, '−0.4%')]
    assert [kati.evaluate(f, [a, v, d]) for a, v, d, _ in bek] == [b for *_, b in bek]


def test_aralik_ikilisi_liste_gibi_yazilmaz(kati):
    f = """async p => (await import('/static/ui/js/cekirdek.js')).uyariTr({ code: 'x', params: p }).params"""
    p = kati.evaluate(f, {'independent_campaign_bias_band_pct': [5.1, 18.7],
                          'test_error_range_pct': [-20.4, 41.8], 'fields': [1, 2], 'n': 3})
    assert p['independent_campaign_bias_band_pct'] == '5.1 to 18.7'
    assert p['test_error_range_pct'] == '−20.4 to 41.8'
    assert p['fields'] == [1, 2] and p['n'] == 3


def test_sure_siniri_neden_ve_care_yazar(tarayici):
    """"Süre sınırını aştı" tek başına kalıyordu: sınır, kaldığı adım ve çare yazılmıyordu."""
    s = ac(tarayici, '/yeni/analiz', 'en')
    f = "async d => (await import('/static/ui/js/analiz/is.js')).bitisMetni(d)"
    son = {'state': 'timed_out', 'time_limit_s': 600}
    for d, dakika, adim in (('en', '10 minutes', '9 of 11'), ('tr', '10 dakika', '11 adımın 9')):
        dil(s, d)
        tam = s.evaluate(f, dict(son, progress={'done': 9, 'total': 11}))
        kisa = s.evaluate(f, dict(son, progress=None))
        coktu = s.evaluate(f, {'state': 'crashed', 'time_limit_s': 600})
        assert dakika in tam and adim in tam and 'ui.az' not in tam
        assert dakika in kisa and adim not in kisa and 'ui.az' not in kisa
        assert '10' not in coktu and 'ui.az' not in coktu
    s.context.close()


def test_tane_fea_uyarisi_yakiti_adiyla_yazar(kati):
    s = kati
    bolum(s, 'tanefea')
    s.locator('#b-tanefea button').first.click()
    s.wait_for_function("document.querySelector('#b-tanefea details')", timeout=240000)
    s.evaluate("document.querySelectorAll('#b-tanefea details').forEach(d => { d.open = true; })")
    m = metin(s, '#b-tanefea')
    assert 'Thermochemistry for KNDX' in m
    assert 'for kndx' not in m and 'P8B2' not in m and "meta['" not in m
    assert '−0.00%' not in m


def test_sok_hucresi_esit_basincta_nedenini_soyler(kati):
    """Ateşleme 'yok' derken jet kartı aynı ekranı 3,49 D diye anıyordu."""
    s = kati
    s.evaluate("location.hash = '#ates'")
    s.wait_for_timeout(900)
    r = s.evaluate('window.currentResults')
    oran = r['exit_pressure'] / 1.01325 if isinstance(r.get('exit_pressure'), (int, float)) else None
    if oran is not None:
        assert abs(oran - 1) < 0.01
    m = metin(s, '#ekran')
    assert 'Shock cell not drawn, pe = pa' in m


def test_dar_pencerede_bolum_seridi_uzamaz(kati):
    s = kati
    bolum(s, 'mc')
    try:
        for w in (1100, 720):
            s.set_viewport_size({'width': w, 'height': 900})
            s.wait_for_timeout(300)
            boy = s.evaluate("""() => [...document.querySelectorAll('.kenar button')].map(b => { b.click();
                return document.querySelector('.kenar').offsetHeight; })""")
            assert max(boy) <= 60, (w, boy)
    finally:
        s.set_viewport_size({'width': 1440, 'height': 900})


def test_hibrit_kapak_civatasi_cizilen_flansi_soyler(tarayici):
    """Cıvata sayısı girilmemişken 'HRMA seçmez' yazıyor, 3B model 8,41 kg flanşla tartıyordu."""
    s = ac(tarayici, '/yeni/hibrit', 'en')
    hesapla(s)
    m = s.evaluate('window.currentResults.motor')
    kg = m['structural_analysis']['weight_analysis']['drawn_assembly']['items_kg']['joints']
    assert kg > 0 and m['closure_joint'].get('bolt_count') is None
    bolum(s, 'civata')
    t = metin(s, '.pano')
    assert '%.2f kg' % kg in t
    assert 'does not pick one' not in t
    s.context.close()


def test_tam_motor_paneli_kuru_kutle_farkini_aciklar(tarayici):
    s = ac(tarayici, '/yeni/kati', 'en')
    f = """async ([kuru, bos, tur]) => { const M = await import('/static/ui/js/montaj.js'), C = Object.values(M).find(c =>
        c.prototype && c.prototype.butunPanel), e = document.createElement('div');
        const kayit = { mass: { empty: { mass_kg: bos } }, parts: [], motor_type: tur, solid_count: 1,
          sequence: {} }, o = Object.create(C.prototype);
        Object.assign(o, { tam: { kayit, x0: 0, x1: 1, R: 1 }, c: { m: { y: { motor: { design_summary: { masses:
          { dry_mass_kg: kuru } } } }, plan: {} } }, son: null, imza: {} });
        o.butunPanel(e); return [...e.querySelectorAll('.kurufark')].map(x => x.textContent); }"""
    fark = s.evaluate(f, [13.49, 11.72, 'hybrid'])
    assert len(fark) == 1 and '1.77 kg' in fark[0] and 'oxidizer tank' in fark[0]
    sivi = s.evaluate(f, [51.52, 25.53, 'liquid'])
    assert '25.99 kg' in sivi[0] and 'tank' not in sivi[0]
    assert s.evaluate(f, [10.61, 10.61, 'solid']) == []
    ad = "async a => (await import('/static/ui/js/montaj.js')).grupAdi(...a)"
    assert s.evaluate(ad, ['20_injector', 'solid']) == 'Igniter'
    assert 'njector' in s.evaluate(ad, ['20_injector', 'hybrid'])
    s.context.close()


def test_monte_carlo_olcutu_yakiti_adiyla_yazar(kati):
    s = kati
    dil(s, 'en')
    bolum(s, 'mc')
    s.fill('.pano input[type=number]', '20')
    s.evaluate("[...document.querySelectorAll('.pano button')].find(b => b.offsetParent && b.innerText.trim() === 'Run').click()")
    s.wait_for_function("document.querySelector('.pano').innerText.includes('Acceptance')", timeout=240000)
    m = metin(s, '.pano')
    assert "'kndx'" not in m
    assert 'KNDX' in m and 'piecewise' in m
