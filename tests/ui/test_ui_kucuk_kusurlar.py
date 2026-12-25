"""Küçük ekran kusurları (V310/T33): hibrit, katı, Uçuş ve jet kartı.

Beklenti sunucunun yanıtından, girilen değerden ya da elle hesaptan kurulur;
ekranın bugünkü çıktısı kopyalanmaz.
Ölçütler: docs/scofield/raw/OH/V310/t33-kucuk-kusurlar/OLCUTLER.md.
"""
import re
from urllib.parse import quote

import pytest

from tests.ui.test_ui_ilk_kullanici import HAZIR, ac, hesapla, metin, yaz

HIBRIT = 'Example Hybrid N2O-HTPB 3kN'
KATI = 'Example Solid KNDX BATES 75mm'
PANEL = re.compile(r'[Tt]rajectory panel|[Yy]örünge panel|\bthis panel\b|\bbu panel|6-DOF panel')


def dil(s, d):
    s.evaluate('d => window.I18N.setLang(d)', d)
    s.wait_for_timeout(900)


def bolum(s, ad):
    s.evaluate("location.hash = '#sonuc'")
    s.wait_for_selector('.kenar [data-bol=%s]' % ad)
    s.click('.kenar [data-bol=%s]' % ad)
    s.wait_for_timeout(300)


def ucus(tarayici, proje, d='en'):
    """Uçuş ekranı; ilk 6-DOF koşusunun isteği ve yanıtıyla birlikte."""
    b, taban = tarayici
    s = ac(tarayici, '/yeni/ayarlar', d)
    with s.expect_response(lambda r: r.url.endswith('/api/six-dof-analysis'),
                           timeout=240000) as y:
        s.goto(taban + '/yeni/ucus?project=' + quote(proje))
    s.wait_for_function(HAZIR, timeout=240000)
    s.wait_for_function('!window.HRMAUcus.durum().kosuyor')
    s.wait_for_timeout(300)
    return s, y.value


@pytest.fixture(scope='module')
def hibrit(tarayici):
    s = ac(tarayici, '/yeni/hibrit', 'en')
    hesapla(s)
    yield s
    s.context.close()


@pytest.mark.parametrize('d', ('en', 'tr'))
@pytest.mark.parametrize('en', (1440, 1280, 1100))
def test_kunye_kesilmez(hibrit, d, en):
    s = hibrit
    s.evaluate("location.hash = '#calisma'")
    dil(s, d)
    s.set_viewport_size({'width': en, 'height': 900})
    s.wait_for_timeout(400)
    # yerleşim bir sonraki karede yapılır; meşgul makinede kare 400 ms'yi geçebiliyor
    s.wait_for_function("() => { const k = document.querySelector('#kunye'); "
                        "return k.scrollWidth <= k.clientWidth + 1; }", timeout=10000)
    g = s.evaluate("""() => { const k = document.querySelector('#kunye'),
        son = k.querySelector('div:last-child');
        return {tasma: k.scrollWidth - k.clientWidth, en: k.clientWidth, sar: k.style.flexWrap,
          gizli: [...k.querySelectorAll('small')].map(e => e.hidden), metin: k.innerText,
          sag: Math.max(...[...son.querySelectorAll('*')].map(e => e.getBoundingClientRect().right)),
          sayi: [...k.querySelectorAll('dd')].map(e => e.innerText.trim())}; }""")
    y = s.evaluate('window.currentResults.motor')
    hedef = [v for v in (2.5,) if ('%.2f' % v).replace('.', ',' if d == 'tr' else '.') in g['metin']]
    s.set_viewport_size({'width': 1440, 'height': 900})
    assert g['tasma'] <= 1 and g['sag'] <= en, g
    assert hedef, g['metin']
    # başlık sayılarının hiçbiri düşmez: dokuz kutu, dokuzu da dolu
    assert len(g['sayi']) == 9 and all(re.search(r'\d', x) for x in g['sayi'])
    isp = ('%.1f' % y['isp']).replace('.', ',' if d == 'tr' else '.')
    assert isp in g['metin']


MALIYET = """async p => { const m = await import('/static/ui/js/kati/imalat.js');
    const y = structuredClone(window.currentResults), k = document.createElement('div');
    if (p) y.manufacturing_analysis.propellant_manufacturing.curing_process.process = p;
    m.maliyetKur(k, y); const kay = y.cost_analysis.manufacturing_costs_usd;
    return {ad: [...k.querySelectorAll('.imr')].map(r => [r.querySelector('.a').textContent,
      r.querySelector('b').textContent]), kur: kay.curing,
      surec: window.currentResults.manufacturing_analysis.propellant_manufacturing.curing_process.process}; }"""


@pytest.mark.parametrize('d,soguma,kurleme', (
    ('en', 'Cooling and solidification watch', 'Curing'),
    ('tr', 'Soğuma ve katılaşma gözetimi', 'Kür')))
def test_seker_yakitta_kurleme_kalemi_yok(tarayici, d, soguma, kurleme):
    """KNDX eritilip dökülür: imalat 'kürleme yok' derken maliyet 'Kürleme' yazıyordu."""
    s = ac(tarayici, '/yeni/kati', d)
    hesapla(s)
    r = s.evaluate(MALIYET, None)
    assert r['surec'] == 'melt_cast'
    ad = dict(r['ad'])
    assert soguma in ad and kurleme not in ad
    # sayı aynı kalem: yanıttaki curing, 10 USD altında bir ondalıkla
    beklenen = '%.1f' % r['kur'] if r['kur'] < 10 else '%.0f' % r['kur']
    assert ad[soguma].replace(',', '.') == beklenen
    # bağlayıcısı kürlenen itici eski adını korur
    ad = dict(s.evaluate(MALIYET, 'thermal_cure')['ad'])
    assert kurleme in ad and soguma not in ad
    s.context.close()


@pytest.mark.parametrize('d,ad,uyari', (
    ('en', 'Hole length over diameter, assumed for Cd', 'Hole length was not checked'),
    ('tr', 'Delik boyu/çapı, Cd için varsayılan', 'Delik boyu denetlenmedi')))
def test_varsayilan_delik_boyu_iki_yerde_ayni(hibrit, d, ad, uyari):
    """Uyarı 'L/D hesaplanmadı' derken enjektör kartı 4,00 yazıyordu."""
    s = hibrit
    dil(s, d)
    devre = s.evaluate('window.currentResults.motor.injector_design_detail.ox_circuit')
    assert devre['l_over_d_basis'].startswith('module default')
    v = ('%.2f' % devre['l_over_d']).replace('.', ',' if d == 'tr' else '.')
    bolum(s, 'enjektor')
    satir = dict(s.evaluate("[...document.querySelectorAll('.pano dl.bdl > div')].map(e => "
                            "[e.querySelector('dt').textContent, e.querySelector('dd').textContent])"))
    assert satir[ad] == v
    bolum(s, 'uyari')
    li = [m for m in s.evaluate("[...document.querySelectorAll('.pano .uyl li')].map(e => e.textContent)")
          if uyari in m]
    assert len(li) == 1 and v in li[0]
    tum = s.inner_text('.pano')
    assert 'is not computed for this design' not in tum and 'NOT ISSUED' not in tum


@pytest.fixture(scope='module')
def kati_ucus(tarayici):
    s, _ = ucus(tarayici, KATI)
    yield s
    s.context.close()


@pytest.mark.parametrize('d', ('en', 'tr'))
def test_ucus_eski_panel_adini_anmaz(kati_ucus, d):
    s = kati_ucus
    dil(s, d)
    m = s.evaluate("""() => document.querySelector('#ekran').textContent + ' ' +
        [...document.querySelectorAll('#ekran [title]')].map(e => e.title).join(' ')""")
    assert not PANEL.findall(m)
    # iki uçuş bu ekrandaki adlarıyla geçer; düzlemsel notlar da ekranın dilindedir
    ayr = s.evaluate("[...document.querySelectorAll('.uc-uy details p')].map(e => e.textContent).join(' ')")
    for ad in {'en': ('the planar flight', 'Thrust flown'), 'tr': ('Düzlemsel uçuş', 'Uçan itki')}[d]:
        assert ad in ayr, ad


def test_toplam_bilesen_gidis_donusu_araci_agirlastirmaz(tarayici):
    """Bileşen'den Toplam'a dönüş faydalı yükü ve artık iticiyi bir kez daha ekliyordu."""
    s, _ = ucus(tarayici, HIBRIT)
    oku = "() => { const d = window.HRMAUcus.kose.kutleDokumu(); return d && d.kalkis; }"
    ozet = "document.querySelector('[data-g=kutle] em').textContent"
    ilk, yazi = s.evaluate(oku), s.evaluate(ozet)
    b = s.evaluate('window.currentResults.vehicle_mass_budget') or {}
    assert ilk == pytest.approx(sum(
        s.evaluate("() => window.HRMAUcus.kose.kutleDokumu().satir.map(r => r[1] || 0)"))
        + s.evaluate("() => window.HRMAUcus.kose.kutleDokumu().itici"), abs=0.01), b
    for _ in range(2):
        s.click('[data-kip=component]')
        s.wait_for_timeout(300)
        assert s.evaluate(ozet) == yazi
        s.click('[data-kip=simple]')
        s.wait_for_timeout(300)
        assert s.evaluate(ozet) == yazi
        assert s.evaluate(oku) == pytest.approx(ilk, abs=2e-3)
    s.context.close()


def test_care_adaylari_elle_hesap(kati_ucus):
    """Aday yük: kalkış kütlesinin payı, yarım kiloya yukarı; kuru kütleye yalnız fark eklenir."""
    g = {'body_length': 2.0, 'nose_length': 0.5, 'dry_mass': 57.0, 'propellant_mass': 13.0,
         'payload_mass': 5.0, 'payload_station': 0.4, 'wind_speed': 5, 'mass_layout': {}}
    r = kati_ucus.evaluate("""async g => { const C = await import('/static/ui/js/ucus/care.js');
        const l = C.adaylar(g).filter(a => !a.boy); return {l, ilk: C.govdeKur(g, l[0]),
          ruzgarli: C.govdeKur(g, Object.assign({ruzgar: 2}, l[0])).wind_speed}; }""", g)
    # 0,07 × 70 = 4,9 → 5,0; 5 + 5 = 10 kg. 0,45 × 70 = 31,5; 5 + 31,5 = 36,5 kg
    assert (r['l'][0]['yuk'], r['l'][-1]['yuk']) == (10.0, 36.5)
    assert all(a['yer'] == 0.4 for a in r['l'])
    assert r['ilk']['dry_mass'] == pytest.approx(62.0) and r['ilk']['payload_mass'] == 10.0
    assert r['ilk']['wind_speed'] == 5 and r['ruzgarli'] == 2


def test_calkantili_hibrite_ucurulmus_care_yazilir(tarayici):
    """Örnek hibrit çalkantıyla açılıyordu, ekran işe yaramayan perdeyi bırakıp duruyordu."""
    s, y = ucus(tarayici, HIBRIT)
    assert y.json()['calkanti']['slosh_stability']['bafl_onerisi']['pencere_kapaniyor'] is False
    istek = []
    s.on('request', lambda r: r.url.endswith('/api/six-dof-analysis')
         and istek.append(r.post_data_json))
    s.click('[data-is=care]')
    s.wait_for_function('!window.HRMAUcus.durum().kosuyor', timeout=240000)
    c = s.evaluate('window.HRMAUcus.durum().U.care')
    assert c['arac'], c
    assert ('%.1f kg' % c['arac']['yuk']) in metin(s, '.uc-bul')
    denenen = istek[-1]
    with s.expect_response(lambda r: r.url.endswith('/api/six-dof-analysis'),
                           timeout=240000) as son:
        s.click('[data-is=care]')
    son = son.value
    # uygulanan araç denenen araçtır ve sunucunun hükmü gerçekten kararlı
    assert son.request.post_data_json == denenen
    assert son.json()['summary']['stable'] is True
    s.wait_for_function('!window.HRMAUcus.durum().kosuyor')
    assert metin(s, '.uc-huk h2').startswith('Stable')
    assert s.hatalar == []
    s.context.close()



def test_cok_portlu_hibritte_kanat_payi_tutmayinca_cikis_yolu(tarayici):
    """6 + 1 portlu 1 kN motor: 'hiçbir kanat payı sağlamıyor' cümlesinden sonra yol yoktu."""
    s = ac(tarayici, '/yeni/hibrit', 'en')
    s.evaluate("""() => { const e = document.getElementById('grain_shape');
        e.value = 'circular_ring'; e.dispatchEvent(new Event('change', {bubbles: true})); }""")
    s.wait_for_timeout(400)
    for a, v in (('grain_count', '6'), ('grain_center_port_ratio', '1'), ('residual_web_thickness', '1')):
        yaz(s, a, v)
    s.press('#residual_web_thickness', 'Tab')
    hesapla(s)
    son = lambda r: r.url.endswith('/api/six-dof-analysis')     # noqa: E731
    with s.expect_response(son, timeout=240000) as y:
        s.click('.gor a[href*="/yeni/ucus"]')
    assert y.value.json()['error'] == 'fin_rule_not_met'
    s.wait_for_function(HAZIR)
    s.wait_for_function('!window.HRMAUcus.durum().kosuyor')
    s.click('[data-is=care]')
    s.wait_for_function('!window.HRMAUcus.durum().kosuyor', timeout=240000)
    c = s.evaluate('window.HRMAUcus.durum().U.care')
    assert c['arac'], c
    with s.expect_response(son, timeout=240000) as y:
        s.click('[data-is=care]')
    assert y.value.json()['summary']['stable'] is True
    g = y.value.request.post_data_json
    assert g['body_length'] == c['arac']['boy'] and g['wind_speed'] == c['arac'].get('ruzgar', 5)
    s.wait_for_function('!window.HRMAUcus.durum().kosuyor')
    assert metin(s, '.uc-huk h2').startswith('Stable')
    s.context.close()


def test_ingilizce_uyarida_ham_alan_adi_yok(kati_ucus):
    """Sıvı besleme hattının uyarısı critical_pressure_Pa yazıyordu; sunucu cümlesi değişmez."""
    s = kati_ucus
    dil(s, 'en')
    f = 'm => window.I18N.serverText(m)'
    m = ('the choked pressure drop dP = F_L^2*(p1 - F_F*p_v) was NOT computed because '
         'critical_pressure_Pa was not supplied (the liquid critical pressure ratio factor F_F '
         'needs it).')
    c = s.evaluate(f, m)
    assert 'critical_pressure_Pa' not in c and 'because the critical pressure was not supplied' in c
    assert 'F_L^2*(p1 - F_F*p_v)' in c
    ayni = "fluid['critical_pressure_Pa'], x.critical_pressure_Pa and burn_time(3)"
    assert s.evaluate(f, ayni) == ayni


def test_jet_son_adimi_yapilan_isi_soyler(kati_ucus):
    s = kati_ucus
    r = s.evaluate("""async () => { for (const a of ['i18n_ui_jet3b.js']) await new Promise((t, k) => {
        const e = document.createElement('script'); e.src = '/static/ui/i18n/' + a; e.onload = t;
        e.onerror = k; document.head.append(e); }); const o = {};
        for (const d of ['en', 'tr']) { window.I18N.setLang(d); o[d] = window.I18N.t('ui.az.is.measure'); }
        window.I18N.setLang('en'); return o; }""")
    # api_jet3b._run'ın bu adımda yaptığı üç iş: ölçüm, kütle dengesi, alan dosyası
    for d, sozler in (('en', ('shock cell', 'mass balance', '3D field')),
                      ('tr', ('Şok hücresi', 'kütle dengesi', '3B alan'))):
        for z in sozler:
            assert z in r[d], (d, r[d])
