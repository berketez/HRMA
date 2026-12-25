"""Yanma kararsızlığı ve geçici rejim kartları gerçek tarayıcıda (B18).

Ölçütler: docs/scofield/raw/OH/V310/bagla-kararsizlik/OLCUT.md (K5, K6, K8,
K10). Sonuç gövdeleri ucun kendi hesabıdır (``api_kararlilik.compute``); kip
tablosu süre için dört kiple hesaplanır, kısma ve iptal gerçek iş süreciyle
sürülür.
"""
import json
import re
import urllib.request
from pathlib import Path

import pytest

from tests.test_v310_api_kararlilik import (BASLATMA, HIBRIT, ISI, KATI,
                                            POMPA)
from tests.ui.test_ui_analiz_ekran import HESAP, SABIR_S, YERLESIM, _hazir

KOK = Path(__file__).resolve().parents[2]
KIPLER = ('1L', '1T', '1T1L', '2T')
METIN = "document.querySelector('.pano').innerText"


def _al(url, govde):
    istek = urllib.request.Request(url, json.dumps(govde).encode(),
                                   {'Content-Type': 'application/json'})
    with urllib.request.urlopen(istek, timeout=SABIR_S) as r:
        return json.loads(r.read())


@pytest.fixture(scope='module')
def motorlar(tarayici):
    _, taban = tarayici
    cikti = {}
    for tur in HESAP:
        govde = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json').read_text(
            encoding='utf-8'))
        cikti[tur] = {'tur': tur, 'ad': 'Sınama', 'govde': govde,
                      'zaman': 1.7e12, 'sonuc': _al(taban + HESAP[tur], govde)}
    return cikti


@pytest.fixture(scope='module')
def yanitlar(motorlar):
    """(kart, parça, motor) → uç yanıtı."""
    from hrma import api_kararlilik as ak
    from hrma.stability import n_tau

    def hesap(analiz, tur, **g):
        y = ak.compute(*ak.parse({
            'analysis': analiz, 'motor_type': tur, 'inputs': g,
            'results': motorlar[tur]['sonuc']}))
        return json.loads(json.dumps(dict(y, ornek=0, girilen=len(g))))
    # 0,8 → 3 s: oksitleyici pompası 28 413 dev/dk'ya çıktı (7667701b7);
    # aynı rotorla mil enerjisi dört katı, 0,8 s'de başlatma bitmiyor.
    baslat = {**BASLATMA, **POMPA, 'duration_s': 3.}
    y = {('gecici', 'transient', 'liquid'): hesap(
        'transient', 'liquid', **baslat),
        ('gecici', 'throttle', 'liquid'): hesap(
        'throttle', 'liquid', minimum_drop_ratio=.15),
        ('gecici', 'restart', 'liquid'): hesap(
        'restart', 'liquid', **baslat, **ISI, igniter_units=3),
        ('gecici', 'transient', 'hybrid'): hesap(
        'transient', 'hybrid', **HIBRIT),
        ('gecici', 'throttle', 'hybrid'): hesap(
        'throttle', 'hybrid', minimum_drop_ratio=.15),
        ('gecici', 'transient', 'solid'): hesap(
        'transient', 'solid', **KATI)}
    eski = n_tau._MODE_SET
    n_tau._MODE_SET = tuple(m for m in eski if m[0] in KIPLER)
    try:
        for tur in HESAP:
            y[('kararlilik', None, tur)] = hesap('acoustics', tur)
    finally:
        n_tau._MODE_SET = eski
    return y


def _ac(tarayici, motor, w=1440, h=900, dil='tr', kart='kararlilik'):
    b, taban = tarayici
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.on('console', lambda m: s.hatalar.append(m.text)
         if m.type == 'error' else None)
    s.goto(f'{taban}/yeni/analiz#{kart}')
    _hazir(s)
    s.evaluate('k => HRMAAnaliz.motorKoy(k)', motor)
    return s


def _koy(s, kart, parca, y):
    if parca:
        s.evaluate("""([k, p]) => { HRMAAnaliz.durum(k).v.parca = p; }""",
                   [kart, parca])
    s.evaluate('([k, y]) => HRMAAnaliz.yanitKoy(k, y)', [kart, y])
    s.wait_for_timeout(200)


def _bicim(v, b=0, dil='tr'):
    """Ekranın sayı biçimi: binlik ayracı ince boşluk ya da yok."""
    m = f'{v:.{b}f}'
    return m.replace('.', ',') if dil == 'tr' else m


def _duz(m):
    return re.sub(r'(?<=\d)[\u2009\u202f\u00a0 ](?=\d{3})', '', m)


# ------------------------------------------------------------- K10: yerleşim
@pytest.mark.parametrize('dil', ['tr', 'en'])
def test_yerlesim_tasma_cakisma_ham_anahtar_yok(tarayici, motorlar, yanitlar,
                                                dil):
    kusur = []
    for w, h in ((1280, 800), (1440, 900), (1920, 1080), (820, 1100)):
        for tur in HESAP:
            s = _ac(tarayici, motorlar[tur], w, h, dil)
            for (kart, parca, t), y in yanitlar.items():
                if t != tur:
                    continue
                s.evaluate('k => HRMAAnaliz.git(k)', kart)
                _koy(s, kart, parca, y)
                for acik in (False, True):
                    if acik:
                        s.click('.an-ay > summary')
                        s.wait_for_timeout(150)
                    o = s.evaluate(YERLESIM)
                    ham = re.findall(r'\bui\.[a-z]+\.[\w.]+',
                                     s.evaluate(METIN))
                    if o['tasma'] > 0 or o['kucuk'] or o['ust'] or ham:
                        kusur.append((w, kart, parca, tur, acik, o, ham))
            if s.hatalar:
                kusur.append((w, tur, s.hatalar))
            s.context.close()
    assert not kusur, json.dumps(kusur, ensure_ascii=False)[:3000]


# --------------------------------------------- K10: ekrandaki sayı = uç yanıtı
def test_sivi_kip_tablosu_ve_harita_yanitin_sayilari(tarayici, motorlar,
                                                     yanitlar):
    y = yanitlar[('kararlilik', None, 'liquid')]
    s = _ac(tarayici, motorlar['liquid'])
    _koy(s, 'kararlilik', None, y)
    sec = next(m for m in y['modes'] if m['label'] == y['advice']['mode'])
    dg = [_duz(t) for t in s.locator('.dortlu .dg').all_inner_texts()]
    assert dg[0] == _bicim(sec['contour_frequency_hz']) + ' Hz'
    assert _bicim(abs(sec['growth_rate_nominal_min_1_s'])) in dg[1]
    assert dg[2] == _bicim(y['correlation']['n'], 2)
    assert s.locator('.an-huk p').inner_text() == y['advice']['text_tr']
    assert s.locator('.ya-etk').inner_text() == 'Ön değerlendirme'
    # kip değişince sayı da harita da o kipindir
    s.click('.hap [data-k="1L"]')
    m = y['modes'][0]
    assert _duz(s.locator('.dortlu .dg').first.inner_text()) == _bicim(
        m['contour_frequency_hz']) + ' Hz'
    assert _bicim(m['cylinder_frequency_hz']) in _duz(
        s.locator('.dortlu .alt').first.inner_text())
    egri = s.locator('.kr-sahne svg g path')
    assert egri.count() == len(m['neutral_curves'])
    # hüküm dili: kararlı/kararsız yalnız sonuç ekranından okunan satırda
    bas = s.locator('.an-huk h2').inner_text().lower()
    assert 'kararlı' not in bas and 'kararsız' not in bas
    s.context.close()


def test_kati_ve_hibritte_buyume_yerine_neden(tarayici, motorlar, yanitlar):
    for tur in ('solid', 'hybrid'):
        s = _ac(tarayici, motorlar[tur])
        _koy(s, 'kararlilik', None, yanitlar[('kararlilik', None, tur)])
        assert s.locator('.dortlu .yok').inner_text() == 'hesaplanmadı'
        assert 'büyüme hesaplanmadı' in s.locator('.an-huk h2').inner_text()
        # uymayan hesap seçicide yok; katıda tek hesap olduğu için seçici gizli
        s.evaluate("HRMAAnaliz.git('gecici')")
        sec = s.locator('.an-al[data-f=parca] option').evaluate_all(
            'l => l.map(o => o.value)')
        assert sec == (['transient'] if tur == 'solid'
                       else ['transient', 'throttle'])
        assert s.locator('.an-al[data-f=parca]').is_visible() is (
            tur == 'hybrid')
        if tur == 'solid':       # aynı büyüklük: form 50 ms diyorsa burada da
            assert s.evaluate("HRMAAnaliz.durum('gecici').v")[
                'ignition_lag_s'] == str(
                    motorlar[tur]['govde']['ignition_delay'])
        y = yanitlar[('gecici', 'transient', tur)]
        _koy(s, 'gecici', 'transient', y)
        dg = [_duz(t) for t in s.locator('.dortlu .dg').all_inner_texts()]
        assert dg[1] == _bicim(y['start_transient']['peak_pressure_pa']
                               / 1e5, 1) + ' bar'
        assert len(dg) == (3 if tur == 'solid' else 4)
        assert 'hiçbir deneyle kıyaslanmadı' in s.locator(
            '.an-huk p').inner_text()
        assert s.hatalar == []
        s.context.close()


def test_gecici_rejim_sayilari_yanitin(tarayici, motorlar, yanitlar):
    y = yanitlar[('gecici', 'transient', 'liquid')]
    s = _ac(tarayici, motorlar['liquid'], kart='gecici')
    _koy(s, 'gecici', 'transient', y)
    assert y['start_complete'] is True
    s.evaluate('y => HRMAAnaliz.yanitKoy("gecici", y)',
               dict(y, start_complete=False))
    assert 'tamamlanmadı' in s.locator('.an-huk h2').inner_text()
    _koy(s, 'gecici', 'transient', y)
    b, k = y['start_transient'], y['shutdown_transient']
    dg = [_duz(t) for t in s.locator('.dortlu .dg').all_inner_texts()]
    assert dg == [_bicim(b['time_to_90_percent_s'], 3) + ' s',
                  _bicim(b['hard_start']['peak_pressure_bar'], 1) + ' bar',
                  _bicim(y['limit_pressure_pa'] / 1e5, 1) + ' bar',
                  _bicim(k['tail_off']['cutoff_impulse_n_s']) + ' N·s']
    y = yanitlar[('gecici', 'throttle', 'liquid')]
    _koy(s, 'gecici', 'throttle', y)
    dg = s.locator('.dortlu .dg').all_inner_texts()
    assert dg[:2] == ['%' + _bicim(
        100 * y[a]['minimum_thrust_fraction']) for a in ('sea_level',
                                                         'vacuum')]
    assert 'aynı hükmü alıyor' in s.evaluate(METIN)
    y = yanitlar[('gecici', 'restart', 'liquid')]
    _koy(s, 'gecici', 'restart', y)
    assert s.locator('.dortlu .dg').first.inner_text() == '3'
    assert 'soğutulmalı' in s.locator('.an-huk h2').inner_text()
    assert s.hatalar == []
    s.context.close()


# ------------------------------------------------- K5, K6, K8: gerçek iş
def test_ornek_deger_dugmesi_hesap_baslatmaz_eksik_adiyla(tarayici, motorlar):
    s = _ac(tarayici, motorlar['liquid'], kart='gecici')
    s.click('[data-kos]')
    s.wait_for_selector('.an-bol[data-hal=hata]')
    m = s.evaluate(METIN)
    assert 'Besleme hattı boyu' in m and 'varsayılmazlar' in m
    s.evaluate("HRMAAnaliz.motorKoy(Object.assign({}, "
               "{tur: 'liquid', ad: 'b', govde: {}, zaman: 1.7e12, "
               "sonuc: window.currentResults}))")
    s.click('.an-yan > summary')
    s.fill('#anf_gecici_line_length_m', '2.5')
    s.click('[data-kr-ornek]')
    assert s.locator('.an-bol').get_attribute('data-hal') == 'bos'
    v = s.evaluate("HRMAAnaliz.durum('gecici').v")
    assert v['line_length_m'] == '2.5' and v['ignition_delay_s'] == '1'
    assert v['igniter_units'] == '' and v['limit_pressure_bar'] == ''
    assert 'motorunuzun ölçüleri' not in s.locator(
        '.an-neden p').last.inner_text()
    s.context.close()


def test_kisma_tarayicidan_gercek_is(tarayici, motorlar, yanitlar):
    s = _ac(tarayici, motorlar['liquid'], kart='gecici')
    s.select_option('.an-al[data-f=parca] select', 'throttle')
    s.click('[data-kos]')
    s.wait_for_selector('.an-bol[data-hal=tamam]', timeout=SABIR_S * 1000)
    y = s.evaluate("HRMAAnaliz.durum('gecici').y")
    b = yanitlar[('gecici', 'throttle', 'liquid')]
    assert y['vacuum']['limiting'] == 'low_frequency'
    a = {q['name']: q for q in y['vacuum']['limits']}['low_frequency']
    c = {q['name']: q for q in b['vacuum']['limits']}['low_frequency']
    assert a['flow_fraction'] == c['flow_fraction']
    assert s.hatalar == []
    s.context.close()


def test_kip_hesabi_sayacla_kosar_durdurulunca_biter(tarayici, motorlar):
    s = _ac(tarayici, motorlar['liquid'])
    s.click('[data-kos]')
    s.wait_for_function(
        "(document.querySelector('.an-dur b') || {}).textContent"
        " === '1 / 32'", timeout=SABIR_S * 1000, polling=50)
    assert 'kip durumundan' in s.locator('.an-dur').inner_text()
    s.click('[data-dur]')
    s.wait_for_selector('.an-bol[data-hal=bos]', timeout=5000)
    from hrma import api_kararlilik as ak
    assert all(j.finished() for j in ak._jobs.values())
    assert s.hatalar == []
    s.context.close()
