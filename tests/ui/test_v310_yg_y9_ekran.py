"""Y9'un ekran sınamaları: demette varsayılan süre, tank konturu, zorunlu kutu."""
import json
import re

import numpy as np
import pytest

from hrma import api_jet3b as aj
from tests.ui.test_ui_analiz_ekran import YERLESIM, _hazir  # noqa: F401
from tests.ui.test_ui_jet3b import _ac as _jet, _yonlendir
from tests.ui.test_ui_yanma import motorlar                 # noqa: F401

pytestmark = pytest.mark.usefixtures('tarayici')


def _son(s):
    return [q for a, q in s.giden if a == 'tahmin'][-1]['request']


def _yaz(s, alan, deger):
    e = s.locator(f'.an-al[data-f={alan}] select, .an-al[data-f={alan}] input')
    (e.select_option if e.evaluate('e => e.tagName') == 'SELECT' else e.fill)(deger)
    s.wait_for_timeout(1200)


# ------------------------------------------------------- demette varsayılan süre
def test_demette_sure_uzun_secilir_elle_secilen_korunur(tarayici, motorlar):  # noqa: F811
    s = _jet(tarayici, motorlar['liquid'])
    _yonlendir(s)
    s.evaluate('k => HRMAAnaliz.motorKoy(k)', motorlar['liquid'])
    s.wait_for_selector('.j-tahmin[data-hal=tamam]')
    kutu = lambda: s.input_value('.an-al[data-f=duration] select')   # noqa: E731
    assert (kutu(), _son(s)['duration']) == ('standard', 'standard')
    for n, sure in (('3', 'long'), ('1', 'standard'), ('4', 'long')):
        _yaz(s, 'n_nozzle', n)
        assert (kutu(), _son(s)['duration']) == (sure, sure), n
        assert _son(s)['duration'] == aj.default_duration(int(n))
    # kullanıcı seçtikten sonra nozul sayısı süreyi değiştirmez
    _yaz(s, 'duration', 'standard')
    for n in ('3', '1', '3'):
        _yaz(s, 'n_nozzle', n)
        assert (kutu(), _son(s)['duration']) == ('standard', 'standard'), n
    assert s.hatalar == []
    s.context.close()


# ------------------------------------------------------------- çalkantı: tank konturu
def _calk(tarayici, motor, w, h=900):
    b, taban = tarayici
    c = b.new_context(viewport={'width': w, 'height': h})
    c.add_init_script("localStorage.setItem('hrma_lang', 'tr')")
    s = c.new_page()
    s.hatalar = []
    s.on('pageerror', lambda e: s.hatalar.append(str(e)))
    s.goto(taban + '/yeni/analiz#calkanti')
    _hazir(s)
    s.evaluate('k => HRMAAnaliz.motorKoy(k)', motor)
    s.click('[data-kos]')
    s.wait_for_function("['hata','tamam'].includes(HRMAAnaliz.durum('calkanti').hal)",
                        timeout=120000)
    s.wait_for_selector('[data-kontur]')
    return s


def _noktalar(d):
    return np.array([[float(q) for q in p.split()] for p in re.findall(r'[ML]([-\d. ]+)', d)])


@pytest.mark.parametrize('tur,w', [('liquid', 1440), ('liquid', 720), ('liquid', 520),
                                   ('hybrid', 1440)])
def test_tank_konturu_hesabin_profilidir(tarayici, motorlar, tur, w):  # noqa: F811
    """Kâhin: motorun tank kartı (iç boy, çap, başlık derinliği), kapalı biçim elips."""
    s = _calk(tarayici, motorlar[tur], w)
    y = s.evaluate("HRMAAnaliz.durum('calkanti').y.tm.tanklar")
    grup = s.locator('[data-tank]').all()
    assert len(grup) == (2 if tur == 'liquid' else 1)
    olcek, ust = [], []
    for g in grup:
        t = next(q for q in y if q['tank_id'] == g.get_attribute('data-tank'))
        R, H = t['geometri']['R_ref_m'], t['geometri']['H_ic_m']
        p = _noktalar(g.locator('[data-kontur]').get_attribute('d'))
        en, boy = np.ptp(p[:, 0]), np.ptp(p[:, 1])
        k = boy / H
        olcek.append(k)
        ust.append((p[:, 1].min(), p[:, 1].max()))
        assert en == pytest.approx(2 * R * k, abs=.25)
        alt, cx = p[:, 1].max(), (p[:, 0].max() + p[:, 0].min()) / 2
        # kutup eksende; teğet çizgisi başlık derinliğinde (2:1 elips: h = R/2)
        assert abs(p[np.argmax(p[:, 1]), 0] - cx) <= .5
        tam = p[np.abs(np.abs(p[:, 0] - cx) - R * k) <= .06]
        assert alt - tam[:, 1].max() == pytest.approx(R / 2 * k, abs=.06 * R * k)
        for r, z in ((p[:, 0] - cx) / k, (alt - p[:, 1]) / k),:
            bas = z < R / 2 - .5 / k
            assert np.allclose((r[bas] / R) ** 2 + (1 - z[bas] / (R / 2)) ** 2, 1.,
                               atol=.12 / (R * k) + .02)
        # sarkaç tankın ekseninde: iki tank alt alta dizilince de
        assert float(g.locator('circle').get_attribute('cx')) == pytest.approx(cx, abs=.2)
        # sıvı konturla kırpılır
        kirp = g.locator('g[clip-path]').get_attribute('clip-path')
        assert g.locator(kirp[4:-1] + ' path').get_attribute('d') == g.locator(
            '[data-kontur]').get_attribute('d')
    assert max(olcek) == pytest.approx(min(olcek), rel=2e-3)          # tek ölçek
    if w == 520:                                    # dar pencerede tanklar alt alta
        assert ust[1][0] > ust[0][1]
    assert s.hatalar == []
    o = s.evaluate(YERLESIM)
    assert o['tasma'] <= 0, json.dumps(o, ensure_ascii=False)[:600]
    s.context.close()


# ------------------------------------------------------------- zorunlu verim kutuları
@pytest.mark.parametrize('dil,metin', [('tr', 'zorunlu (varsayılan yok)'),
                                       ('en', 'required (no default)')])
def test_verim_kutulari_zorunlu_yazar(tarayici, dil, metin):
    b, taban = tarayici
    c = b.new_context(viewport={'width': 1440, 'height': 900})
    c.add_init_script(f"localStorage.setItem('hrma_lang', '{dil}')")
    alanlar = ('electric_motor_efficiency', 'electric_inverter_efficiency')
    s = c.new_page()
    s.goto(taban + '/liquid')
    s.wait_for_load_state('networkidle')
    for a in alanlar:
        assert s.get_attribute('#' + a, 'placeholder') == metin
    s.goto(taban + '/yeni/sivi')
    _hazir(s)
    for a in alanlar:                      # yeni ekran aynı niteliği ipucu olarak taşır
        assert s.get_attribute('#' + a, 'title') == metin
    c.close()


# ------------------------------------------------------- oda içi akış: film halkası
def test_filmli_motorun_oda_karti(tarayici):
    """Gerçek koşu (kaba ağ): film satırı, notu, modellenmeyenler; "zaten yüzde" yok."""
    from hrma.cfd_native import available
    from tests.ui.test_ui_oda import KOK, _ac as _oda
    if not available('cfd'):
        pytest.skip('yerel çekirdek yok')
    pytest.importorskip('rocketcea')
    import urllib.request
    govde = dict(json.loads((KOK / 'tests/ui/veri/govde_liquid.json').read_text(
        encoding='utf-8')), film_cooling_percent=10)
    istek = urllib.request.Request(tarayici[1] + '/calculate_liquid', json.dumps(govde).encode(),
                                   {'Content-Type': 'application/json'})
    with urllib.request.urlopen(istek, timeout=300) as r:
        sonuc = json.loads(r.read())
    s = _oda(tarayici, {'tur': 'liquid', 'ad': 'Film', 'govde': govde, 'zaman': 1.7e12,
                        'sonuc': sonuc})
    s.click('[data-kos]')
    s.wait_for_function("['hata','tamam'].includes(HRMAAnaliz.durum('oda').hal)", timeout=600000)
    assert s.evaluate("HRMAAnaliz.durum('oda').hal") == 'tamam'
    f = sonuc['mass_flow_ledger']['film_coolant_mass_flow_kg_s']
    yaz = lambda v, d: f'{v:.{d}f}'.replace('.', ',')                    # noqa: E731
    satir = s.locator('.an-kiy:not([data-uc]) tbody tr', has_text='film soğutma')
    assert satir.count() == 1 and yaz(f, 3) in satir.inner_text()
    m = s.inner_text('.pano')
    # basınca etkisi: film / ana enjektör debisi
    ana = sonuc['mass_flow_ledger']['main_injector_mass_flow_kg_s']
    assert f'Film debisi ({yaz(f, 3)} kg/s)' in m and '%' + yaz(100 * f / ana, 1) in m
    assert 'film debisi burada boğazdan da geçer ve iki hesap ayrı c*' in m
    assert 'zaten yüzde' not in m                  # film katmanı eleman içinde karışmaz
    s.click('.an-ay summary')
    assert 'film soğutma cidar dibinde gaz jetidir' in s.inner_text('.an-ay')
    assert s.hatalar == []
    s.context.close()
