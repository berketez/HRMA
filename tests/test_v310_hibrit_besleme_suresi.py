# -*- coding: utf-8 -*-
"""Hibritte manşet süre sıvı beslemedir; toplam ve gaz kuyruğu ayrı (karar K9).

Bekçinin üç sorusu: (1) süreler toplam yanma süresini tam bölüyor mu, (2)
gazın çıkışa girdiği an üründen bağımsız çözümle aynı mı, (3) tankı
çözülmeyen motorda alan uydurulmadan boş kalıp nedenini söylüyor mu.
"""
import json
import math
import re
from pathlib import Path

import pytest

from hrma.engines import hybrid_rocket_engine as h

pytestmark = pytest.mark.filterwarnings('ignore')

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'hrma' / 'static' / 'ui'
BASE = dict(motor_name='T', fuel_type='htpb', oxidizer_type='n2o',
            thrust=1000, burn_time=10, chamber_pressure=20, of_ratio=6,
            include_plots=False)
G = 9.80665


@pytest.fixture(scope='module')
def solve():
    from hrma.app import app
    client, memo = app.test_client(), {}

    def f(**kw):
        key = json.dumps(kw, sort_keys=True)
        if key not in memo:
            r = client.post('/calculate', json=dict(BASE, **kw))
            assert r.status_code == 200, r.get_json()
            memo[key] = r.get_json()['motor']
        return memo[key]
    return f


def _independent_onset(m, flat):
    """Kapalı biçim düzey + 0,69 yasası; seriler doğrusal, kök ikiye bölme."""
    CP = pytest.importorskip('CoolProp.CoolProp')
    import numpy as np
    tb, inv = m['tank_blowdown'], m['tank_blowdown']['oxidizer_inventory']
    R = m['oxidizer_tank_slosh']['tank_diameter_m'] / 2.0
    b = 0.0 if flat else R / 2.0          # 2:1 elips: derinlik R/2

    def volume(x):
        if flat:
            return math.pi * R * R * x
        e = min(x, b)
        return (math.pi * 4.0 * (b * e * e - e ** 3 / 3.0)
                + math.pi * R * R * max(0.0, x - b))

    def above(t):
        kg = np.interp(t, inv['liquid_mass_time_s'], inv['liquid_mass_kg'])
        rho = np.interp(t, inv['liquid_mass_time_s'],
                        inv['liquid_density_kg_m3'])
        T = np.interp(t, tb['time_s'], tb['tank_temperature_K'])
        q = np.interp(t, tb['time_s'], tb['mdot_ox_kg_s']) / rho
        gas = CP.PropsSI('D', 'T', float(T), 'Q', 1, 'N2O')
        crit = 0.69 * (q * q * rho / (G * (rho - gas))) ** 0.2
        return kg / rho - volume(crit)

    lo, hi = 0.0, m['burn_time']
    assert above(lo) > 0.0 > above(hi)
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if above(mid) > 0.0 else (lo, mid)
    return lo


@pytest.mark.parametrize('kw, flat', [({}, False),
                                      ({'tank_head_type': 'flat'}, True)])
def test_gas_entry_matches_an_independent_solution(solve, kw, flat):
    m = solve(**kw)
    f = m['oxidizer_feed_phases']
    assert f['status'] == 'modelled' and f['gas_reaches_outlet'] is True
    assert f['tank_bottom'] == ('flat' if flat else 'ellipsoidal_2_1')
    assert m['liquid_feed_time_s'] == pytest.approx(
        _independent_onset(m, flat), rel=1e-3)
    assert f['liquid_level_m'] == pytest.approx(f['pull_through_height_m'],
                                                rel=1e-3)


def test_flat_bottom_draws_gas_earlier_and_strands_more_liquid(solve):
    dome, flat = solve(), solve(tank_head_type='flat')
    assert flat['liquid_feed_time_s'] < dome['liquid_feed_time_s'] - 0.05
    assert (flat['oxidizer_feed_phases']['liquid_left_kg']
            > 1.5 * dome['oxidizer_feed_phases']['liquid_left_kg'])


def test_times_split_the_burn_and_the_burn_time_is_untouched(solve):
    m = solve()
    assert 0.0 < m['gas_tail_time_s'] < m['burn_time']
    assert m['liquid_feed_time_s'] + m['gas_tail_time_s'] == pytest.approx(
        m['burn_time'], abs=1e-12)
    # Hesaba giren süre boşalma çözümünün süresidir; kuyruk onu kısaltmaz.
    assert m['burn_time'] == m['tank_blowdown']['burn_duration_s'] \
        == m['thrust_curve']['time'][-1]


@pytest.mark.parametrize('kw', [
    dict(oxidizer_type='lox', of_ratio=2.3),
    dict(tank_pressure_source='user', tank_pressure=60)])
def test_no_emptying_solution_no_number(solve, kw):
    m = solve(**kw)
    assert m['liquid_feed_time_s'] is None and m['gas_tail_time_s'] is None
    f = m['oxidizer_feed_phases']
    assert (f['status'], f['reason_code']) == (
        'NOT_EVALUATED', 'feed_not_self_pressurised')
    assert 'total burn time is shown' in f['reason']


def _synthetic(n=401, end=10.0, left=0.0):
    """Sabit debi, sabit sıcaklık: 1 kg/s; kalan sıvı doğrusal azalır."""
    t = [end * i / (n - 1) for i in range(n)]
    rho = 785.0
    kg = [(end - x) * 1.0 + left for x in t]
    tb = {'status': 'modelled', 'feed_mode': 'blowdown',
          'total_impulse_Ns': 1.0, 'propellant_consumed_kg': 1.0,
          'time_s': t, 'tank_temperature_K': [293.15] * n,
          'mdot_ox_kg_s': [1.0] * n,
          'oxidizer_inventory': {'liquid_mass_time_s': t,
                                 'liquid_mass_kg': kg,
                                 'liquid_density_kg_m3': [rho] * n}}
    d = 0.2
    slosh = {'tank_diameter_m': d, 'tank_length_m': 0.6,
             'tank_volume_m3': math.pi * 0.01 * 0.6, 'head_type': 'flat'}
    return tb, slosh, rho


def test_constant_flow_case_has_a_hand_answer():
    """Düz dipte an elle yazılır: t = t_son − ρ_l·A·H/ṁ."""
    CP = pytest.importorskip('CoolProp.CoolProp')
    tb, slosh, rho = _synthetic()
    gas = CP.PropsSI('D', 'T', 293.15, 'Q', 1, 'N2O')
    H = 0.69 * ((1.0 / rho) ** 2 * rho / (G * (rho - gas))) ** 0.2
    out = h.oxidizer_feed_phases(tb, slosh, 10.0, G)
    left = rho * math.pi * 0.01 * H
    assert out['liquid_feed_time_s'] == pytest.approx(10.0 - left, rel=1e-6)
    assert out['oxidizer_feed_phases']['liquid_left_kg'] == pytest.approx(
        left, rel=1e-6)


def test_burn_ending_before_the_gas_has_no_tail():
    """Yakıt önce biterse (tankta bol sıvı) gaz kuyruğu yoktur."""
    tb, slosh, _ = _synthetic(left=5.0)
    out = h.oxidizer_feed_phases(tb, slosh, 10.0, G)
    assert out['liquid_feed_time_s'] == 10.0 and out['gas_tail_time_s'] == 0.0
    assert out['oxidizer_feed_phases']['gas_reaches_outlet'] is False


def test_missing_series_is_named_not_guessed():
    tb, slosh, _ = _synthetic()
    tb['oxidizer_inventory']['liquid_mass_kg'] = None
    out = h.oxidizer_feed_phases(tb, slosh, 10.0, G)
    assert out['liquid_feed_time_s'] is None
    assert out['oxidizer_feed_phases']['reason_code'] == 'tank_series_missing'


def test_screen_headline_is_the_liquid_feed_time():
    """Künye şeridi: sıvı besleme öncelikli, yoksa toplam süre."""
    ekran = (UI / 'js' / 'hibrit' / 'ekran.js').read_text(encoding='utf-8')
    i = ekran.index('function kunyeYaz()')
    strip = ekran[i:ekran.index('\n}', i)]
    assert "o.besleme != null ? ['besleme'" in strip
    assert ": ['yanma', x => bc('sure', x, 's')]" in strip
    assert "besleme: 'ui.h.d.besleme'" in strip
    veri = (UI / 'js' / 'hibrit' / 'veri.js').read_text(encoding='utf-8')
    assert "besleme: sayi(m, 'liquid_feed_time_s')" in veri
    assert "kuyruk: sayi(m, 'gas_tail_time_s')" in veri
    d = (UI / 'i18n' / 'i18n_ui_hibrit.js').read_text(encoding='utf-8')
    for key, en, tr in (
            ('ui.h.d.besleme', 'Liquid feed time', 'Sıvı besleme süresi'),
            ('ui.h.d.kuyruk', 'Gas tail', 'Gaz kuyruğu'),
            ('ui.h.d.toplamSure', 'Total burn time', 'Toplam yanma süresi')):
        assert re.findall(r"'%s': '(.*)'," % re.escape(key), d) == [en, tr]


def test_basis_and_reasons_are_translated():
    text = (ROOT / 'hrma' / 'static' / 'js' / 'i18n_common.js').read_text(
        encoding='utf-8')
    for en in (h.OXIDIZER_FEED_PHASES_BASIS,
               *h.OXIDIZER_FEED_PHASES_REASONS.values()):
        assert "'%s':\n" % en.replace("'", "\\'") in text, en[:60]
