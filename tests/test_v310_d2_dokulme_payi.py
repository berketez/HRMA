"""T15 bağımsız denetim: erimeye kalan küçük pay adıyla söylenir.

Bulgu: 10 kN RP-1 motorunda karbon birikimi dökülünce sıcak cidar 1344 K,
CuCrZr'nin erimesi 1349 K. Gaz viskozitesi ve Prandtl sayısı CEA'nın donmuş
değerleri olunca aynı cidar ~100 K ısınıyor; 5 K'lik pay tek başına "tutuyor"
diye okunmamalı.
"""
import contextlib
import io
import re
from pathlib import Path

import pytest

KOD = 'warn.liquid.deposit_spall_margin_small'
RP1 = dict(motor_name='E', fuel_type='rp1', oxidizer_type='lox', thrust=10000,
           chamber_pressure=50, mixture_ratio=2.3, nozzle_expansion_ratio=8,
           burn_time=10, max_burn_duration=60, feed_pressure=75,
           combustion_efficiency=97, contraction_ratio=4,
           characteristic_length=1.1, safety_factor=2.5,
           injector_type='impinging', engine_cycle='pressure_fed',
           cooling_type='regenerative', chamber_material='cucrzr')


def _uyari_yayimlanan_paya_uyar(y):
    cd = y['thermal_protection']['station_march']['carbon_deposit']
    dok = cd['band']['conservative']['peak_wall_hot_K']
    w = [q for q in y['input_warnings'] if q['code'] == KOD]
    erime = 1349.0                       # CuCrZr katılaşma sıcaklığı [K]
    if 0.0 <= erime - dok < 100.0:
        assert len(w) == 1 and w[0]['severity'] == 'warning'
        assert w[0]['params']['spall_K'] == round(dok)
        assert w[0]['params']['margin_K'] == pytest.approx(erime - dok, abs=1)
    else:
        assert not w
    return erime - dok


def test_kucuk_pay_soylenir():
    with contextlib.redirect_stdout(io.StringIO()):
        from hrma.app import app
        r = app.test_client().post('/calculate_liquid', json=RP1)
    assert r.status_code == 200, r.get_json()
    assert 0.0 <= _uyari_yayimlanan_paya_uyar(r.get_json()) < 100.0


def test_cumle_iki_dilde_ayni_yer_tutucularla():
    s = (Path(__file__).parents[1] / 'hrma/static/js/i18n_common.js').read_text(
        encoding='utf-8')
    c = re.findall(re.escape("'%s': '" % KOD) + r"([^']*)'", s)
    assert len(c) == 2
    a, b = ({*re.findall(r'\{(\w+)\}', q)} for q in c)
    assert a == b == {'spall_K', 'margin_K', 'material', 'scatter_K'}
