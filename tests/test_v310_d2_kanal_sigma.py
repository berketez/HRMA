"""T15 bağımsız denetim: turbopompalı motorda sığma bloğu, CAD ve ekran çözülen kanalı anlatır.

Bulgu: çevrim ceketi yeniden çözerken sığma bloğu hız hedefli kanala dönüyordu
(50 kN metan: çözülen 148 × 1,0 mm, blok 65 × 3,0 mm). CAD kanalı bloktan
çizdiği için ya yanlış kanal çizilip tartılıyor ya da montaj "kanal sınırı
aşıldı" diye düşüyordu; marş da 1,5 mm kaburgayla "148 kanal sığmaz" diyordu.
"""
import contextlib
import io
import json
import math

import pytest

METAN = dict(motor_name='E', fuel_type='methane', oxidizer_type='lox',
             thrust=50000, chamber_pressure=50, mixture_ratio=3.2,
             nozzle_expansion_ratio=8, burn_time=10, max_burn_duration=60,
             feed_pressure=75, combustion_efficiency=97, contraction_ratio=4,
             characteristic_length=1.1, safety_factor=2.5,
             injector_type='impinging', engine_cycle='gas_generator',
             cooling_type='regenerative', chamber_material='cucrzr')


@pytest.fixture(scope='module')
def yanit():
    with contextlib.redirect_stdout(io.StringIO()):
        from hrma.app import app
        r = app.test_client().post('/calculate_liquid', json=METAN)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_sigma_blogu_cozulen_kanali_anlatir(yanit):
    c = yanit['cooling_system']
    f = c['channel_count_fit']
    assert f['n_used'] == c['cooling_channels']
    assert f['channel_width_mm'] == pytest.approx(c['channel_width_mm'])
    # elle: kanal tabanı çevresi 2π(r_boğaz + astar), adım = genişlik + kaburga
    cevre = 2 * math.pi * (yanit['throat_diameter'] * 500
                           + f['hot_wall_thickness_mm'])
    adim = f['channel_width_mm'] + f['land_width_mm']
    assert c['cooling_channels'] * adim <= cevre
    assert (c['cooling_channels'] + 1) * adim > cevre
    assert f['status'] == 'fits'


def test_hrma_kendi_kanali_icin_sigmaz_demez(yanit):
    assert 'do not physically fit' not in json.dumps(yanit)


def test_cad_cozulen_kanali_cizer(yanit):
    from hrma.export.cad_jacket import read_regen_wall
    c, w = yanit['cooling_system'], read_regen_wall(yanit)
    assert w['count'][0] == c['cooling_channels']
    assert w['channel_width'][0] == pytest.approx(c['channel_width_mm'])
    h = yanit['component_sizing']['head_end_drawn']
    assert h.get('status') == 'drawn', h.get('reason')
