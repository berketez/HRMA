"""N₂O tankı (3.1.0): yayımlanmış boşalma deneyleriyle doğrulama bekçisi.

Veri çizimden okunmuştur (kanıt: docs/scofield/raw/OH/V310/n2o-tanki/
deney_verisi.json; buraya seyreltilmiş hâli gömülüdür, çünkü yayın dalında
docs/ yoktur). Kaynaklar:
* ZK1, ZM: Szymborski & Kardaş, Arch. Thermodyn. 43(3):147–176, 2022, Şek. 3
  ve 7 (Zilliac–Karabeyoglu test 1; Zimmerman saydam tankı).
* ZK2, ZK3: Borgdorff, YL tezi, Univ. of Waterloo 2017, Şek. 2.2–2.5
  (Zilliac–Karabeyoglu düzeneği; tank ve arka basınç).
Tek serbest sayı (kabarcık yoğunluğu 9,1e7 1/m³) yalnız ZK2'de ayarlandı.
C_dA'lar ölçülen kütle eğiminden (ZM'de sıvı bitişinden) bulundu; burada
dondurulmuştur. Tutmayan ölçütler ``xfail(strict)`` ile adıyla durur.
"""
import functools

import numpy as np
import pytest

pytest.importorskip('CoolProp')

from hrma.analysis.nitrous_feed_coupling import (  # noqa: E402
    InjectorFeed, simulate_cold_flow)
from hrma.analysis.nitrous_tank_nonequilibrium import (  # noqa: E402
    EvaporationClosure, NonequilibriumN2OTank, pressure_dip)

N_BUBBLE = 9.1e7
#: ZK tankının iç çapı ikincil kaynaklarda yok: KABUL (0,15–0,25 m'de ZK1
#: hatası 0,155–0,184 MPa arasında kalıyor, teshis.json).
D_ZK = 0.19
# t [s], p [bar], tb: basınç eğrisinin kırılması, bp: arka basınç [bar],
# cda [m²]: (denge, denge dışı)
DATA = {
    'ZK1': dict(
        t=[0.017, .3, .6, 1, 1.55, 2, 2.5, 3, 3.5, 4, 4.5, 4.9, 5.4, 6, 7, 8,
           9, 10, 11],
        p=[44.05, 41.95, 38.72, 35.85, 33.43, 35.23, 34.4, 33.41, 31.31,
           30.82, 29.87, 27.81, 23.34, 17.91, 11.66, 7.78, 5.04, 3.45, 2.32],
        tb=4.88, cda=(9.855e-5, 1.076e-4), T0=287.202, V=.0354, m0=20.0),
    'ZK2': dict(
        t=[0.022, .5, 1, 2, 3, 4, 5, 6, 7, 7.8, 8.5, 9, 10, 11, 11.5],
        p=[37.11, 36.29, 35.5, 34.14, 33.02, 32.27, 32.12, 31.82, 31.12,
           30.53, 28.02, 26.28, 23.23, 20.65, 19.5],
        bp=[29.59, 29.04, 28.13, 26.72, 25.59, 24.85, 24.76, 25.01, 24.57,
            24.25, 19.66, 18.34, 16.07, 14.23, 13.37],
        tb=7.8, cda=(4.57e-5, 5.017e-5), T0=280.044, V=.0354, m0=16.2389),
    'ZK3': dict(
        t=[0.018, .5, 1, 2, 3, 4, 5, 6, 7, 7.6, 8.5, 9, 10, 11, 12.3],
        p=[31.24, 30.62, 30.1, 29.14, 28.42, 28.03, 27.74, 27.33, 26.72,
           26.27, 23.6, 22.08, 19.43, 17.18, 14.72],
        bp=[24.73, 24.45, 23.99, 22.95, 22.29, 21.85, 21.86, 21.81, 21.29,
            19.72, 16.64, 15.5, 13.58, 11.93, 10.1],
        tb=7.6, cda=(4.52e-5, 4.926e-5), T0=273.179, V=.0354, m0=14.105),
    'ZM': dict(
        t=[0, .25, .55, 1, 1.7, 3, 4, 5, 6, 7, 8, 8.54, 9.5, 10.5, 12, 14, 17,
           20, 25],
        p=[38.0, 35.62, 34.61, 34.91, 35.28, 34.1, 33.13, 32.28, 31.4, 30.56,
           29.73, 28.94, 24.74, 20.75, 16.31, 11.58, 6.74, 3.9, 1.5],
        tb=8.54, cda=(5.139e-7, 5.561e-7), T0=281.016, V=1.803e-4, D=.0254,
        fill=1 - .113)}


@functools.lru_cache(maxsize=None)
def run(name, nonequilibrium):
    d = DATA[name]
    c = (EvaporationClosure('bubble', bubble_number_per_m3=N_BUBBLE)
         if nonequilibrium else EvaporationClosure.equilibrium(1e-4))
    fill = ({'total_mass_kg': d['m0']} if 'm0' in d
            else {'liquid_fill_fraction': d['fill']})
    tank = NonequilibriumN2OTank(d['V'], d['T0'], c,
                                 inner_diameter_m=d.get('D', D_ZK), **fill)
    bp = ((lambda t: 1e5 * float(np.interp(t, d['t'], d['bp'])))
          if 'bp' in d else 101325.0)
    r = simulate_cold_flow(tank, InjectorFeed(d['cda'][int(nonequilibrium)]),
                           d['t'][-1] + .01, bp, rtol=1e-7)
    # deney eğrisini 0,1 s aralıklı oku: hata zaman ortalaması olsun
    t = np.arange(d['t'][0], d['t'][-1], .1)
    pm = np.interp(t, r['time_s'], np.array(r['tank_pressure_pa']) / 1e5)
    return {'mae_mpa': float(np.mean(abs(pm - np.interp(t, d['t'], d['p'])))
                             / 10),
            'dip_bar': pressure_dip(r['time_s'],
                                    r['tank_pressure_pa'])['depth_pa'] / 1e5,
            'end': r['liquid_exhausted_s'], 'closure': max(
                r['mass_closure'], r['energy_closure'])}


def measured_dip(name):
    d = DATA[name]
    return d['p'][0] - min(p for t, p in zip(d['t'], d['p']) if t <= 2.0)


ZM_REASON = ('küçük tankta tutmadı: kırılma anında tankta kalan sıvı '
             '(ZK2/ZK3 kütle ölçümünde sıvının ~%21\'i) modelde 0 sayılıyor')


@pytest.mark.parametrize('name', [
    'ZK1', 'ZK3', pytest.param('ZM', marks=pytest.mark.xfail(
        strict=True, reason='D1 ' + ZM_REASON))])
def test_blind_pressure_error(name):
    """D1: MAE ≤ 0,207 MPa (yayımlanmış ZK modelinin ZK1'deki MAE'si)."""
    assert run(name, True)['mae_mpa'] <= 0.207


@pytest.mark.parametrize('name', [
    'ZK1', 'ZK2', 'ZK3', pytest.param('ZM', marks=pytest.mark.xfail(
        strict=True, reason='D2 ' + ZM_REASON))])
def test_better_than_equilibrium(name):
    """D2."""
    assert run(name, True)['mae_mpa'] < run(name, False)['mae_mpa']


@pytest.mark.parametrize('name', [
    'ZK1', pytest.param('ZM', marks=pytest.mark.xfail(
        strict=True, reason='D3: hacimsel kabarcık yoğunluğu 25 mm çaplı '
        'tankta çukuru %75 fazla veriyor (duvar alanına ölçeklenirse %13)'))])
def test_blind_dip_depth(name):
    """D3: ±%30."""
    assert run(name, True)['dip_bar'] == pytest.approx(measured_dip(name),
                                                       rel=.30)


@pytest.mark.parametrize('name', [
    'ZK1', *[pytest.param(k, marks=pytest.mark.xfail(
        strict=True, reason='D4: kırılma anında tankta ~%21 sıvı kalıyor; '
        'model hepsinin çıktığını varsayınca bitişi %28–29 geç veriyor'))
        for k in ('ZK2', 'ZK3')]])
def test_liquid_exhaustion_time(name):
    """D4: ±%10, kalan sıvı 0 kabulüyle."""
    assert run(name, True)['end'] == pytest.approx(DATA[name]['tb'], rel=.10)


@pytest.mark.parametrize('name', sorted(DATA))
@pytest.mark.parametrize('noneq', [False, True])
def test_closure_on_real_test_conditions(name, noneq):
    assert run(name, noneq)['closure'] <= 1e-9


def test_fast_drain_needs_the_nonequilibrium_model():
    """Hızlı boşalan ZK1'de denge modelinin hatası denge dışının en az 1,8
    katı; ölçülen çukur denge modelinde yarıdan az görünür."""
    assert run('ZK1', False)['mae_mpa'] > 1.8 * run('ZK1', True)['mae_mpa']
    assert run('ZK1', False)['dip_bar'] < 0.55 * measured_dip('ZK1')
