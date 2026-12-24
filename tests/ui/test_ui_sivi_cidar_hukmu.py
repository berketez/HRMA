"""Sıvı motorun emniyet hükmü: bilinmeyen ya da sıcak cidar onay almaz.

Üç gerçek motor, gerçek hesapla:

* N2O4/MMH 5 kN: astarın sıcaklığı çözülemez. Ekran kalan dış kabuğun
  katsayısını (12,43) motorun katsayısı gibi yeşil onayla yazıyordu.
* LH2/LOX ışınımla soğuyan 1 kN: cidar 1129 K, Inconel 718'in sınırı 977 K;
  katsayı yeşil onay alıyordu.
* LOX/RP-1 25 kN örneği: cidar çözülür ve sınırın altındadır; yeni bir alarm
  üretilmez.
"""
import re

import pytest

from tests.ui.test_ui_sivi_ek import _ac, _hesapla

MMH = dict(fuel_type='mmh', oxidizer_type='n2o4', thrust='5000',
           chamber_pressure='20', mixture_ratio='2.0', max_burn_duration='30')
ISINIM = dict(fuel_type='lh2', oxidizer_type='lox', thrust='1000',
              chamber_pressure='10', of_min='0.5', mixture_ratio='1.2',
              max_burn_duration='30', injector_pressure_drop='2',
              chamber_material='inconel_718', cooling_type='radiative',
              max_wall_temp='1500')
YAZ = """([i, v]) => { const e = document.getElementById(i); e.value = v;
  e.dispatchEvent(new Event('input', { bubbles: true }));
  e.dispatchEvent(new Event('change', { bubbles: true })); return e.value; }"""


def _motor(tarayici, alanlar, dil='tr'):
    s = _ac(tarayici, dil=dil, yol='/yeni/sivi', hesapla=False)
    for k, v in alanlar.items():
        # Türkçe ekranda sayı kutusu ondalığı virgülle gösterir
        assert s.evaluate(YAZ, [k, v]).replace(',', '.') == v, k
    _hesapla(s)
    s.wait_for_selector('#kunye dd')
    return s


def _serit(s):
    """Şeridin emniyet hücresi: (yazı, işaretin adı)."""
    return s.evaluate("""async () => {
      const { IK } = await import('/static/ui/js/cekirdek.js');
      const d = [...document.querySelectorAll('#kunye div')].pop();
      const i = d.querySelector('.huk svg');
      const t = document.createElement('div');
      const ad = i && Object.keys(IK).find(k => {
        t.innerHTML = IK[k]; return t.innerHTML === i.outerHTML; });
      return [d.querySelector('dd').innerText.replace(/\\s+/g, ' ').trim(),
              ad || null]; }""")


def _sonuc(s, bol):
    s.evaluate("() => { location.hash = '#sonuc'; }")
    s.wait_for_selector(f'.kenar [data-bol={bol}]')
    s.click(f'.kenar [data-bol={bol}]')
    return re.sub(r'\s+', ' ', s.inner_text(f'#b-{bol}'))


@pytest.fixture(scope='module')
def mmh(tarayici):
    s = _motor(tarayici, MMH)
    yield s
    assert s.hatalar == []
    s.close()


@pytest.fixture(scope='module')
def isinim(tarayici):
    s = _motor(tarayici, ISINIM)
    yield s
    assert s.hatalar == []
    s.close()


def _kabuk(s):
    """Motorun yanıtı: astarın katsayısı yok, dış kabuğunki var."""
    k = s.evaluate("() => window.currentResults.structural_analysis"
                   ".chamber_structure.wall_layers.map(q => [q.role, "
                   "q.safety_factor])")
    d = dict(k)
    assert d['liner'] is None and d['closeout'] > 2.5
    return f"{d['closeout']:.2f}".replace('.', ',')


def test_astar_hesaplanamadi_onay_yok(mmh):
    kabuk = _kabuk(mmh)
    metin, isaret = _serit(mmh)
    assert isaret == 'uyari'
    assert metin == '– astar hesaplanamadı' and kabuk not in metin
    menu = mmh.inner_text('#anl [data-an=yapi]')
    assert 'astar hesaplanamadı' in menu and kabuk not in menu


def test_astar_hesaplanamadi_sonuc_bolumleri(mmh):
    kabuk = _kabuk(mmh)
    genel = _sonuc(mmh, 'genel')
    assert 'astar hesaplanamadı' in genel and f'dış kabuk {kabuk}' in genel
    isil = _sonuc(mmh, 'isil')
    assert isil.startswith('Cidar sıcaklığı çözülmedi')
    cikis = mmh.evaluate("() => window.currentResults.cooling_system"
                         ".coolant_exit_temperature")
    # soğutucunun ısındığı ölçekte görünür (ölçek boyut gözlemcisiyle çizilir)
    mmh.wait_for_selector(f'#b-isil #merdiven >> text="{cikis:.0f} K"')
    yapi = _sonuc(mmh, 'yapi')
    assert yapi.startswith('Cidarın emniyet katsayısı yok: astar hesaplanamadı')
    assert 'en düşük emniyet katsayısı' not in yapi
    assert f'Dış kabuk tek başına {kabuk}' in yapi


def test_astar_hesaplanamadi_secili_bolum(mmh):
    kabuk = _kabuk(mmh)
    mmh.evaluate("() => { location.hash = '#calisma'; }")
    mmh.wait_for_selector('#anl [data-an=yapi]', state='visible')
    mmh.click('#anl [data-an=yapi]')
    satir = dict(mmh.evaluate(
        "() => [...document.querySelectorAll('#secp dl div')].map(d => "
        "[d.children[0].innerText, d.children[1].innerText])"))
    assert satir['Emniyet katsayısı'] == 'hesaplanmadı'
    assert satir['Yalnız dış kabuk'] == kabuk


def test_sinirin_ustundeki_cidar_onay_almaz(isinim):
    sf, t = isinim.evaluate(
        "() => [window.currentResults.structural_analysis.chamber_structure"
        ".hoop_safety_factor, window.currentResults.cooling_system"
        ".wall_temperature_solved_K]")
    assert sf > 2.5 and 977 < t < 1500       # hedef tutuyor, malzeme tutmuyor
    metin, isaret = _serit(isinim)
    assert isaret == 'uyari' and 'cidar izin verilenden sıcak' in metin
    isil = _sonuc(isinim, 'isil')
    assert isil.startswith(f'Cidar {t:.0f} K, izin verilenin {t - 977:.0f} K '
                           'üstünde'.replace('.', ','))
    yapi = _sonuc(isinim, 'yapi')
    assert 'Cidar izin verilen sıcaklığın üstünde' in yapi


def test_cozulen_ve_soguk_cidarda_yeni_alarm_yok(tarayici):
    s = _ac(tarayici)
    try:
        metin, isaret = _serit(s)
        assert isaret == 'bilgi' and 'yalnız basınç' in metin
        assert _sonuc(s, 'isil').startswith('Astarın sıcak yüzü')
        assert _sonuc(s, 'yapi').startswith('Cidar, basınca dayanım')
        assert s.hatalar == []
    finally:
        s.close()


def test_analizler_dis_kabugu_cidarin_hukmu_yapmaz(tarayici):
    """2B gerilme çözümü yalnız dış kabuğu kurar: "sınırın içinde" onay değil."""
    s = _motor(tarayici, MMH)
    try:
        s.click('nav.gor >> text="Analizler"')
        s.wait_for_url('**/yeni/analiz*')
        s.wait_for_function("document.documentElement.dataset.hazir === '1'")
        s.get_by_role('button', name=re.compile('^Yapısal')).first.click()
        s.get_by_role('button', name='Hesapla', exact=True).click()
        s.wait_for_selector('text=ASME gerilme', timeout=120000)
        metin = re.sub(r'\s+', ' ', s.inner_text('main'))
        assert 'Yalnız dış kabuk çözüldü; astar hesaplanamadığı için ' \
            'cidarın hükmü yok. Dış kabuk: ASME' in metin
    finally:
        s.close()


def test_ingilizce_metinler(tarayici):
    s = _motor(tarayici, MMH, dil='en')
    try:
        metin, isaret = _serit(s)
        assert (metin, isaret) == ('– liner not evaluated', 'uyari')
        assert _sonuc(s, 'yapi').startswith(
            'No safety factor for the wall: the liner could not be evaluated')
        assert _sonuc(s, 'isil').startswith('The wall temperature was not')
    finally:
        s.close()


@pytest.fixture(scope='module')
def sayfa(tarayici):
    b, taban = tarayici
    s = b.new_page()
    s.goto(taban + '/yeni/analiz')
    s.wait_for_function("document.documentElement.dataset.hazir === '1'")
    yield s
    s.close()


def _cagir(s, ad, y):
    return s.evaluate(
        "async ([a, y]) => (await import('/static/ui/js/sivi_veri.js'))[a](y)",
        [ad, y])


def _cidar(*katman):
    return {'structural_analysis': {'chamber_structure': {'wall_layers': [
        {'role': r, 'safety_factor': sf, 'temperature_source': k}
        for r, sf, k in katman]}}}


@pytest.mark.parametrize('katman,eksik', [
    ((('liner', None, ''), ('closeout', 8.0, '')), 'astar'),
    ((('liner', 3.0, ''), ('closeout', None, '')), 'kabuk'),
    ((('liner', None, ''), ('closeout', None, '')), 'cidar'),
    ((('liner', 3.0, ''), ('closeout', 8.0, '')), None), ((), None)])
def test_eksik_katman(sayfa, katman, eksik):
    assert _cagir(sayfa, 'cidarEksik', _cidar(*katman)) == eksik


@pytest.mark.parametrize('kaynak,varsayim', [
    ('ASSUMPTION - no station march', True), ('solved: 1D march', False)])
def test_varsayilan_sicaklikta_okunan_astar(sayfa, kaynak, varsayim):
    y = _cidar(('liner', 3.0, kaynak), ('closeout', 8.0, ''))
    assert _cagir(sayfa, 'cidarVarsayim', y) is varsayim


@pytest.mark.parametrize('kod', [
    'wall_temp_limit_exceeded', 'solved_wall_above_allowable',
    'solved_wall_above_melting', 'radiative_wall_above_allowable',
    'radiative_wall_above_melting'])
def test_cozucunun_sicak_cidar_uyarilari(sayfa, kod):
    y = {'input_warnings': [{'code': 'warn.liquid.' + kod}]}
    assert _cagir(sayfa, 'cidarSicak', y) is True
    assert _cagir(sayfa, 'cidarSicak', {'input_warnings': [
        {'code': 'warn.liquid.channel_sized_for_wall'}]}) is False
