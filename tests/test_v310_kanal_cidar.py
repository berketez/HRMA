"""SAYI/H1 — kanalın cidar sınırına göre seçimi (``channel_sizing``).

Arama önce elle kurulu bir ısı devresinde sınanır (cevabı kapalı formda
bilinir), sonra motorda; seçilen kanalın cidarı bağımsız marşla denetlenir.
"""
import numpy as np
import pytest

from hrma.analysis import channel_sizing as cs
from tests.support.bagimsiz_mars import mars
from tests.test_v310_sayi_sivi_k7 import ORNEK


def _yanit(**ek):
    from hrma.app import app
    r = app.test_client().post('/calculate_liquid', json=dict(ORNEK, **ek))
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    return r.get_json()


def _katman(d, rol='liner'):
    return next(k for k in d['structural_analysis']['chamber_structure'][
        'wall_layers'] if k['role'] == rol)

#: 3.1.0 (Z1): cidar kurumsuzdur; filmsiz 50 bar motorda hiçbir kanal 773 K'i
#: tutmuyor. Vakalar 30 bar ve filmle kurulur.
SOGUK = dict(chamber_pressure=30, nozzle_expansion_ratio=4.7,
             contraction_ratio=6, injector_pressure_drop=6)
KUCUK = dict(SOGUK, thrust=10000, engine_cycle='pressure_fed',
             feed_pressure=75, characteristic_length=1.1,
             film_cooling_percent=22)


def _oyuncak(w, h, n):
    """T = 300 + 2,5e5·A^0,8, Δp = 1e-9/(A²·h) bar, A = w·h·n: sığ = soğuk."""
    alan = w * h * n
    return {'hot_wall_K': 300.0 + 2.5e5 * alan ** 0.8,
            'dp_bar': 1e-9 / (alan ** 2 * h), 'mach': 0.1,
            'liner_safety_factor': 4e-3 / w}


LIM = cs.ChannelLimits(hot_wall_K=700.0, liner_safety_factor=2.5,
                       dp_max_bar=30.0, mach=0.5)


def test_tutanlarin_en_dusuk_dusumlusu():
    # 3 mm'lik 20 kanalın düşümü en düşük; onu yalnız astar hedefi eler.
    kume = [[(3e-3, 20, 1.5e-3), (1.5e-3, 60, 1.5e-3), (1e-3, 72, 1.5e-3)]]
    r = cs.size_channel(_oyuncak, kume, LIM, 10e-3)
    assert r['status'] == 'meets_targets'
    c = r['channel']
    assert c['width_m'] != 3e-3            # 3 mm astar hedefini tutmaz
    assert cs.shortfalls(c, LIM) == []
    # Kapalı form: sıcaklık payıyla sınırdaki alan; bulunan en derin kanal
    # onun altında ve ikiye bölme adımı kadar yakınında.
    alan = ((700.0 - cs.WALL_MARGIN_K - 300.0) / 2.5e5) ** 1.25
    h = min(alan / (c['width_m'] * c['n_channels']),
            cs.ASPECT_MAX * c['width_m'])
    assert h * 0.97 <= c['height_m'] <= h * (1 + 1e-9)


def test_tavan_yetmezse_yakin_cozum_ve_gereken_basinc():
    lim = cs.ChannelLimits(hot_wall_K=700.0, liner_safety_factor=0.1,
                           dp_max_bar=1.2, mach=0.5)
    r = cs.size_channel(_oyuncak, [[(1e-3, 72, 1.5e-3)]], lim, 10e-3)
    assert r['status'] == 'closest'
    assert r['channel']['dp_bar'] == pytest.approx(1.2, rel=0.05)
    assert r['channel']['dp_bar'] <= 1.2
    # Tavan olmasa hedefi tutan en derin kanalın düşümü, kapalı formda.
    alan = ((700.0 - cs.WALL_MARGIN_K - 300.0) / 2.5e5) ** 1.25
    assert r['needs'] == pytest.approx(
        1e-9 / (alan ** 2 * alan / (1e-3 * 72)), rel=0.1)
    assert [q['item'] for q in cs.shortfalls(r['channel'], lim)] == [
        'hot_wall_K']


def test_eksik_birimiyle():
    q, = cs.shortfalls({'hot_wall_K': 745.0, 'dp_bar': 3.0}, LIM)
    assert (q['item'], q['missing'], q['unit']) == (
        'hot_wall_K', pytest.approx(45.0), 'K')


def test_hedefleri_tutan_kanal_degismez():
    d = _yanit(**dict(SOGUK, film_cooling_percent=25,
                      chamber_wall_thickness=0.8))
    s = d['cooling_system']['channel_selection']
    assert s['status'] == 'velocity_channel_is_enough' and not s['changed']
    assert s['missing'] == []
    assert d['cooling_system']['channel_width_mm'] == 3.0


@pytest.fixture(scope='module')
def kucuk():
    return _yanit(**KUCUK)


def test_kucuk_rp1_motoru_hedefleri_tutar(kucuk):
    cs_, s = kucuk['cooling_system'], kucuk['cooling_system'][
        'channel_selection']
    assert s['status'] == 'meets_targets' and s['missing'] == []
    once = s['velocity_channel']
    assert once['hot_wall_K'] > 773 and once['coolant_wall_K'] > 728
    r = s['result']
    assert r['hot_wall_K'] <= 773 and r['coolant_wall_K'] <= 728
    # Sonuç hükmün cidarıdır (film veriminin kötü ucu), anma değeri değil.
    assert r['hot_wall_K'] == cs_['wall_temperature_solved_K']
    assert cs_['cooling_channels'] * (
        cs_['channel_width_mm'] + s['land_width_mm']) <= cs_[
            'channel_count_fit']['reference_circumference_mm'] + 1e-9
    kod = {w['code']: w for w in kucuk['input_warnings']}
    assert 'warn.liquid.channel_sized_for_wall' in kod
    assert not [w for w in kod.values() if w['severity'] == 'critical']


def test_secilen_kanal_bagimsiz_marsla_ayni():
    # Bağımsız marş film bilmez: aynı motor filmsiz.
    kucuk = _yanit(**dict(KUCUK, film_cooling_percent=0))
    sm = kucuk['thermal_protection']['station_march']
    a = kucuk['nozzle_angles']
    from hrma.analysis.regen_cooling import RegenCooling
    u = RegenCooling(**sm['march_inputs']).solve()
    b = mars(sm['march_inputs'], np.array(u['x_mm']) / 1e3,
             a['nozzle_type'], a['exit_diameter_mm'] / 2e3)
    assert sm['peak_wall_temperature_K'] == pytest.approx(
        b['hot_wall_K'], rel=0.01)


@pytest.mark.parametrize('ek, alan, deger', [
    ({'cooling_channel_width': 2.5}, 'channel_width_mm', 2.5),
    ({'cooling_channels': 24}, 'cooling_channels', 24)])
def test_kullanicinin_degeri_degismez(ek, alan, deger):
    d = _yanit(**dict(KUCUK, **ek))
    assert d['cooling_system'][alan] == deger


def test_hiz_hedefi_girilince_arama_yapilmaz():
    d = _yanit(**dict(KUCUK, coolant_velocity_target=30))
    s = d['cooling_system']['channel_selection']
    assert s['status'] == 'velocity_target_is_yours' and not s['changed']
    assert d['cooling_system']['channel_width_mm'] == 3.0
    assert {q['item'] for q in s['missing']} >= {'hot_wall_K'}


def test_metan_motoru_erimez_ve_eksigi_yazar():
    d = _yanit(fuel_type='methane', mixture_ratio=3.2, thrust=50000,
               injector_type='impinging', nozzle_expansion_ratio=8)
    s = d['cooling_system']['channel_selection']
    assert s['changed'] and s['status'] == 'closest'
    r = s['result']
    assert r['hot_wall_K'] < 1349 < s['velocity_channel']['hot_wall_K']
    q = {k['item']: k for k in s['missing']}['hot_wall_K']
    assert q['missing'] == pytest.approx(r['hot_wall_K'] - q['limit'])
    assert r['dp_bar'] <= s['targets']['jacket_pressure_drop_max_bar'] * 1.02
    w = {k['code']: k for k in d['input_warnings']}[
        'warn.liquid.channel_hot_wall_short']
    assert w['params']['missing_K'] == round(q['missing'])


def test_uyari_metinleri_iki_dilde():
    from pathlib import Path
    import re
    js = (Path(__file__).resolve().parents[1]
          / 'hrma/static/js/i18n_common.js').read_text(encoding='utf-8')
    prm = {'channel_sized_for_wall': {'n', 'width_mm', 'height_mm', 'hot_K',
                                      'before_K', 'dp_bar'},
           'channel_sized_for_pressure': {'n', 'width_mm', 'height_mm',
                                          'hot_K', 'before_dp_bar',
                                          'dp_bar'},
           'channel_liner_short': {'n', 'width_mm', 'height_mm', 'value',
                                   'target'},
           'channel_pressure_short': {'needed_bar', 'limit_bar',
                                      'missing_bar'},
           'channel_tank_pressure_short': {'needed_bar', 'limit_bar',
                                           'missing_bar'}}
    for k in ('hot_wall', 'coolant_wall'):
        prm[f'channel_{k}_short'] = {'n', 'width_mm', 'height_mm',
                                     'value_K', 'limit_K', 'missing_K'}
    for kod, p in prm.items():
        satir = [q for q in js.splitlines() if f"'warn.liquid.{kod}'" in q]
        assert len(satir) == 2, kod
        for q in satir:
            assert set(re.findall(r'\{(\w+)\}', q)) <= p


def test_durum_yayimlanan_sonucun_durumudur():
    """1 MN'da arama astarı eksik bulur, kabuk kalınlaşınca eksik kapanır."""
    d = _yanit(**dict(SOGUK, thrust=1.0e6, chamber_pressure=35,
                      nozzle_expansion_ratio=5.3, contraction_ratio=2.5,
                      injector_pressure_drop=7, film_cooling_percent=10))
    s = d['cooling_system']['channel_selection']
    assert (s['status'] == 'meets_targets') == (s['missing'] == [])
    assert s['result']['liner_safety_factor'] >= 2.5
    assert s['status'] == 'meets_targets'
    assert not [w for w in d['input_warnings'] if 'channel_' in w['code']
                and w['severity'] == 'warning']
    # Hız kanalı cidarı tutuyordu, 72 bar düşümü tutmuyordu: neden adıyla.
    assert s['velocity_channel']['hot_wall_K'] <= 773 and s[
        'velocity_channel']['dp_bar'] > s['targets'][
            'jacket_pressure_drop_max_bar']
    assert 'warn.liquid.channel_sized_for_pressure' in {
        w['code'] for w in d['input_warnings']}
