"""V310 / SAYI-MARŞ 2b — metan/hidrojen ceketi silindirik hazneyi de kaplar.

RP-1 marşı ve toplu ısı zinciri hazne + nozulu kaplıyordu, süperkritik marş
yalnız nozul konturunu. Ceket ısısının yarısı sayılmıyordu; çan kesiği
(SAYI-MARŞ 2) uzun koninin örttüğü bu eksiği görünür kıldı ve kapanan bir
hidrojen genleştirici çevrim reddedildi.
"""

import numpy as np
import pytest

from hrma.app import app
from tests.support.bagimsiz_mars import mars, urun
from tests.test_v310_sayi_mars_sc import METAN

H2 = dict(METAN, fuel_type='lh2', mixture_ratio=5.5, engine_cycle='expander',
          thrust=60000, chamber_pressure=50, feed_pressure=75,
          nozzle_expansion_ratio=12)


def _yanit(govde, **ek):
    r = app.test_client().post('/calculate_liquid', json=dict(govde, **ek))
    return r.status_code, r.get_json()


@pytest.mark.parametrize('govde', [METAN, H2], ids=['metan', 'h2'])
def test_ceket_hazne_boyunu_kaplar_ve_bagimsiz_marsla_ayni(govde):
    kod, d = _yanit(govde)
    assert kod == 200, d
    cs = d['cooling_system']
    mi = cs['regen_supercritical']['march_inputs']
    u, sayi = urun(mi)
    assert u['x_mm'][0] == pytest.approx(-cs['chamber_length'], rel=1e-9)
    b = mars(mi, np.array(u['x_mm']) / 1e3, 'bell_80')
    for ad, deger in sayi.items():
        if deger is not None:
            assert deger == pytest.approx(b[ad], rel=1e-3), ad
    # Ceketin yüzeyi = hazne silindiri + nozulun kesiğe kadarki yanal alanı.
    r_c = cs['chamber_diameter'] / 2e3
    assert b['area_m2'] > 2 * np.pi * r_c * cs['chamber_length'] / 1e3


def test_hidrojenli_genlestirici_cevrim_kapanir():
    """Çevrim kapanır ve ceketin ısısı yakıtın entalpi artışına eşittir.

    Eski sabit (5089 kW) hız hedefli 3 mm kanalınkiydi; 4c9f12313'ten beri
    kanal cidar sınırına göre seçilir, daha dar kanal duvarı soğutur ve daha
    çok ısı çeker. Beklenti artık kopya sayı değil: ṁ·(h_çıkış − h_giriş),
    entalpiler CoolProp'tan, ve bağımsız marşın toplamı.
    """
    from CoolProp.CoolProp import PropsSI
    kod, d = _yanit(H2)
    assert kod == 200, d
    rs = d['cooling_system']['regen_supercritical']
    s, mi = rs['summary'], rs['march_inputs']
    h = [PropsSI('Hmass', 'T', t, 'P', p, 'ParaHydrogen') for t, p in (
        (mi['coolant_inlet_temp'], mi['coolant_inlet_pressure']),
        (s['coolant_exit_temp_K'], s['coolant_exit_pressure_bar'] * 1e5))]
    assert s['total_heat_kW'] == pytest.approx(
        mi['coolant_mdot'] * (h[1] - h[0]) / 1e3, rel=2e-3)
    u, _ = urun(mi)
    x = np.array(u['x_mm']) / 1e3
    b = mars(mi, x, 'bell_80')
    assert s['total_heat_kW'] == pytest.approx(b['heat_kW'], rel=2e-3)
    # Bekçinin konusu: hazne ceketi toplamın görünür bir payıdır (yalnız
    # nozul sayılırken genleştirici kapanmıyordu).
    nozul = mars(mi, x[x >= 0.0], 'bell_80')
    assert nozul['heat_kW'] < 0.75 * s['total_heat_kW']
    assert d['detailed_feed_system']['engine_cycle_solution'][
        'status'] == 'converged'


def test_dar_baslangic_kanalinda_devre_yine_cozulur():
    """2 mm derinlikte basınç kritiğin altına iner; derinlik büyütülür."""
    kod, d = _yanit(METAN, nozzle_type='conical')
    assert kod == 200
    sc = d['cooling_system']['regen_supercritical']
    assert isinstance(sc, dict)
    assert sc['summary']['coolant_exit_pressure_bar'] > 100.0
    assert not [w for w in d['input_warnings']
                if w['code'] == 'warn.liquid.coolant_reaches_saturation']
