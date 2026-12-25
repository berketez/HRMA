"""Sıcak cidarın bağıntı aralığı ve O/F eğrisinin Isp adı, gerçek tarayıcıda (T24).

Motor hesabı gerçek sunucuda koşar. Motor yaması 01 uygulanmamışsa yanıta aynı
marş girdileriyle hesaplanan bant eklenir (sayı uydurulmaz). Parça kartı (yama
02) ve grafik adı (yama 03) sınamaları yama uygulanınca koşar.
"""
import copy
import json
import re
from pathlib import Path

import pytest

from tests.test_v310_cidar_bandi import METAN, _motor
from tests.ui.test_ui_sivi_ek import _ac, _hesapla

KOK = Path(__file__).resolve().parents[2]
JS = KOK / 'hrma/static/ui/js'
KART = pytest.mark.skipif('cidarBandi' not in (JS / 'sivi.js').read_text(
    encoding='utf-8'), reason='yama 02 henüz uygulanmadı')
EGRI = pytest.mark.skipif('ui.s.dahilIsp' not in (JS / 'cizim.js').read_text(
    encoding='utf-8'), reason='yama 03 henüz uygulanmadı')
FILMLI_METAN = dict(fuel_type='methane', mixture_ratio=3.2, thrust=50000,
                    engine_cycle='gas_generator', film_cooling_percent=6)


def _bantla(y):
    """Motorun yayımlayacağı bant, yanıtın kendi marş girdileriyle."""
    cs = y['cooling_system']
    if not cs.get('wall_temperature_correlation_band'):
        from hrma.analysis import regen_cooling as rc
        from hrma.engines.liquid_rocket_engine import (
            FILM_COOLING_EFFICIENCY_BAND)
        mi = copy.deepcopy(cs['regen_supercritical']['march_inputs'])
        mi['motor_data']['film_coolant']['efficiency'] = \
            FILM_COOLING_EFFICIENCY_BAND[0]      # hükmün film ucu
        m = rc.station_march_from_inputs(mi)
        cs['wall_temperature_correlation_band'] = rc.hot_wall_correlation_band(
            mi, m, m['summary']['material_allowable_temp_K'])
    return y


@pytest.fixture(scope='module')
def metan(tarayici):
    """Metan ve filmle soğutulan 50 kN motor; hesap gerçek uçtan bir kez."""
    yanit = _bantla(_motor(**FILMLI_METAN))
    s = _ac(tarayici, hesapla=False)
    s.route('**/calculate_liquid', lambda r: r.fulfill(
        status=200, content_type='application/json', body=json.dumps(yanit)))
    _hesapla(s)
    s.yanit = yanit
    yield s
    assert s.hatalar == []
    s.close()


def _sonuc(s, bol='isil'):
    s.evaluate("() => { location.hash = '#sonuc'; }")
    s.wait_for_selector(f'.kenar [data-bol={bol}]')
    s.click(f'.kenar [data-bol={bol}]')


def _binlik(v, dil):
    return re.compile(re.sub(r'(?<=\d)(?=(\d{3})$)', r'\\D?', str(round(v))))


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_aralik_sicak_cidarin_altinda_yazar(metan, dil):
    s, b = metan, metan.yanit['cooling_system'][
        'wall_temperature_correlation_band']
    s.evaluate('d => I18N.setLang(d)', dil)
    _sonuc(s)
    m = s.locator('#b-isil .pbas .cbant').inner_text()
    assert _binlik(b['low_K'], dil).search(m) and _binlik(b['high_K'], dil).search(m)
    assert 'Jackson' in m and 'ui.sn' not in m
    assert ('en sıcak uçtan' if dil == 'tr' else 'uses the hottest') in m
    assert ('nırın altında' if dil == 'tr' else 'elow the limit') in m or \
        b['others_below_limit'] == 0
    # başlık cidarı ve malzeme sınırını aynı motordan yazar
    h = s.locator('#b-isil .pbas h2').inner_text()
    assert _binlik(b['used_K'], dil).search(h), h
    assert _binlik(b['used_K'] - b['limit_K'], dil).search(h), h


@pytest.mark.parametrize('en, boy', ((1440, 900), (1280, 800), (720, 900)))
def test_yerlesim(metan, en, boy):
    s = metan
    s.set_viewport_size({'width': en, 'height': boy})
    for dil in ('tr', 'en'):
        s.evaluate('d => I18N.setLang(d)', dil)
        _sonuc(s)
        o = s.evaluate("""() => { const p = document.querySelector('#b-isil .cbant'),
          r = p.getBoundingClientRect(), u = p.previousElementSibling.getBoundingClientRect(),
          f = document.querySelector('#b-isil figure').getBoundingClientRect(),
          k = document.querySelector('.pano').getBoundingClientRect();
          return {px: parseFloat(getComputedStyle(p).fontSize), tasma: p.scrollWidth > p.clientWidth + 1,
            sag: r.right <= k.right + 1, ust: r.top >= u.bottom - 1, alt: r.bottom <= f.top + 1, h: r.height,
            sayfa: document.documentElement.scrollWidth <= innerWidth + 1}; }""")
        assert o['px'] >= 12 and not o['tasma'] and o['h'] > 0, (en, dil, o)
        assert o['sag'] and o['ust'] and o['alt'] and o['sayfa'], (en, dil, o)
    s.set_viewport_size({'width': 1440, 'height': 900})


def test_uyari_listede_iki_dilde(metan):
    s, b = metan, metan.yanit['cooling_system'][
        'wall_temperature_correlation_band']
    assert b['limit_code'] == 'above_limit_only_in_used'
    for dil, parca in (('tr', 'Öteki iki bağıntıda sınırın altında'),
                       ('en', 'With the other two the wall stays below it')):
        s.evaluate('d => I18N.setLang(d)', dil)
        _sonuc(s, 'uyari')
        m = s.locator('.uyl').inner_text()
        assert parca in m and 'wall_band' not in m, m[-900:]


def test_uc_durumun_cumlesi(metan):
    """Gerçek bant (LUMEN ölçüsü), sınır bandın içinde gezdirilerek."""
    from hrma.analysis import regen_cooling as rc
    s, m = metan, rc.station_march_from_inputs(METAN)
    T = m['summary']['max_wall_hot_K']
    b = rc.hot_wall_correlation_band(METAN, m, T - 1.0)
    al = """async b => (await import('/static/ui/js/sivi_veri.js')).cidarBandi(
        {cooling_system: {wall_temperature_correlation_band: b}})"""
    s.evaluate("I18N.setLang('tr')")
    assert b['limit_code'] == 'above_limit_only_in_used'
    assert 'Öteki ikisi sınırın altında' in s.evaluate(al, b)
    c = rc.hot_wall_correlation_band(METAN, m, 300.0)
    assert 'sınırın' not in s.evaluate(al, c)
    assert s.evaluate(al, {'status': 'not_evaluated', 'used_K': 1.0}) == ''


@KART
def test_sogutma_kartinda_satir(metan):
    s = metan
    s.evaluate("I18N.setLang('tr')")
    s.evaluate("() => { location.hash = '#calisma'; }")
    s.click('[data-an=isil]')
    m = s.locator('#secp').inner_text()
    assert 'soğutucu bağıntısında' in m, m


@KART
def test_ornek_rp1_motorda_dar_aralik_uyarisiz(tarayici):
    s = _ac(tarayici)
    b = s.evaluate("() => currentResults.cooling_system.wall_temperature_correlation_band")
    assert b['within_5_percent'] and b['warnings'] == []
    _sonuc(s)
    m = s.locator('#b-isil .pbas .cbant').inner_text()
    assert 'sınırın' not in m and 'soğutucu bağıntısında' in m
    assert ('en sıcak uçtan' in m) == b['used_is_hottest']
    assert s.hatalar == []
    s.close()


@EGRI
def test_film_motorunda_of_egrisi_adini_soyler(metan):
    """Yanıttaki eğri çekirdeğindir; ekran film ve dump'ı düşer ve adını yazar."""
    al = """async a => { const v = await import('/static/ui/js/sivi_veri.js'),
      c = await import('/static/ui/js/cizim.js'), y = structuredClone(currentResults);
      if (a) { y.cooling_type = a; delete y.cooling_system.film_cooling;
        if (a !== 'dump_cooling') delete y.feed_system.mass_flow_rates.fuel_film_and_dump; }
      const g = c.seriGrafikleri(v.modelKur(y, {}, null)).of.isp; return [g.yl, g.y]; }"""
    s = metan
    s.evaluate("I18N.setLang('tr')")
    ham = s.yanit['performance_maps']['mixture_ratio_optimization']['isp_vs_mr']
    ad, y = s.evaluate(al, '')
    assert ad == 'Vakum Isp (s), film dahil'
    assert all(a < b for a, b in zip(y, ham) if b)
    assert s.evaluate(al, 'dump_cooling')[0] == 'Vakum Isp (s), dump dahil'
    ad, y = s.evaluate(al, 'regenerative')
    assert ad == 'Vakum Isp (s)' and y == ham
