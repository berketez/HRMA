"""B29 adım 3: 1T ve 1L çizilen yalıtımlı gerçek boşluktan.
Ölçütler: OLCUT.md T1–T3."""
import math

import numpy as np
import pytest
from scipy.integrate import trapezoid
from scipy.optimize import brentq

from hrma.engines.solid_rocket_engine import SolidRocketEngine as Motor
from hrma.stability import solid_cavity as sc
from tests.test_v310_sayi_kati_kip import ornek_hat


@pytest.fixture(scope='module')
def yanit():
    from hrma.app import app
    from tests.support.form_defaults import form_yuku
    from tests.test_example_projects import HEADERS, load_example_doc
    c = app.test_client()

    def al(**ek):
        y = form_yuku('solid', load_example_doc('solid')['inputs']['fields'])
        y.update(ek)
        r = c.post('/calculate_solid', json=y, headers=HEADERS)
        assert r.status_code == 200, r.get_json()
        return r.get_json()
    return al()


def kip(y, ad):
    return y['acoustic_modes'][ad]


def test_t1_cizilen_yalitim(yanit):
    b = kip(yanit, 'first_tangential_mode')
    assert b['frequency_hz'] == pytest.approx(4646.0, rel=5e-3)
    k = b['cavity']
    assert k['aft_surface'] == 'drawn_aft_insulation'
    # Yarıçap çizilen S08b'nin iç yüzüdür.
    from hrma.export.assembly_full import size_full_motor
    p = next(q for q in size_full_motor(yanit, 'solid')['parts']
             if q['id'] == 'S08b')
    assert k['aft_gas_radius_m'] * 1e3 == pytest.approx(
        p['geometry']['profile_rz_mm'][0][1], rel=1e-9)
    # Kapalı form: arka boşlukta 1,8412 a/(2πR), kip oraya oturur (≤ %3).
    a = yanit['acoustic_modes']['sound_speed_m_s']
    f = 1.8412 * a / (2 * math.pi * k['aft_gas_radius_m'])
    assert b['frequency_hz'] == pytest.approx(f, rel=3e-2)
    assert 'inside the drawn aft insulation' in b['basis']


def test_t2_boyuna_iki_borulu_kapali_form(yanit):
    """1L: dar delik + geniş arka boşluk, iki ucu kapalı iki boru:
    A₁ tan(kL₁) + A₂ tan(kL₂) = 0; L₂ arka boşluğun hacminden. ≤ %2."""
    b = kip(yanit, 'first_longitudinal_mode')
    x, r = np.array(b['cavity']['contour_m']).T
    lg, rp, ra = b['cavity']['grain_length_m'], \
        b['cavity']['port_equivalent_radius_m'], \
        b['cavity']['aft_gas_radius_m']
    m = x >= lg
    V = trapezoid(math.pi * r[m] ** 2, x[m])
    A1, A2 = math.pi * rp ** 2, math.pi * ra ** 2
    L2 = V / A2
    a = yanit['acoustic_modes']['sound_speed_m_s']
    k = brentq(lambda q: A1 * math.sin(q * lg) * math.cos(q * L2)
               + A2 * math.sin(q * L2) * math.cos(q * lg),
               0.51 * math.pi / lg, 0.99 * math.pi / lg)
    assert b['frequency_hz'] == pytest.approx(k * a / (2 * math.pi), rel=2e-2)
    assert b['frequency_hz'] < 0.8 * b['equivalent_cylinder_frequency_hz']


def test_t2_duz_silindir():
    x = np.array([0.0, 0.3, 0.5])
    f = Motor._first_longitudinal_mode((x, np.full(3, 0.04)), 1000.0)
    assert f['frequency_hz'] == pytest.approx(1000.0 / (2 * 0.5), rel=1e-6)


def test_t2_yalitimsiz_karar_degeri():
    """Çıplak kasada B24'ün 475 Hz'i (≤ %1) ve 4336 Hz'i."""
    h = ornek_hat()
    c, a = (h['x_m'], h['r_m']), h['sound_speed_m_s']
    assert Motor._first_longitudinal_mode(c, a)['frequency_hz'] == \
        pytest.approx(475.0, rel=1e-2)
    assert sc.first_tangential_mode(c, a)['frequency_hz'] == \
        pytest.approx(4336.0, rel=1e-3)


def test_t3_okuyanlar_ayni_sayi(yanit):
    a = yanit['acoustic_modes']
    satir = {m['label']: m for m in a['modes']}
    for ad, et in (('first_tangential_mode', '1T'),
                   ('first_longitudinal_mode', '1L')):
        assert satir[et]['frequency_hz'] == a[ad]['frequency_hz']
        assert satir[et]['frequency_basis'] == 'cavity_contour'
    assert [m['label'] for m in a['modes']].count('1L') == 1
    f = [m['frequency_hz'] for m in a['modes']]
    assert f == sorted(f)
    esik = yanit['combustion_stability']['acoustic_response_threshold']
    assert {m['label'] for m in esik['modes']} >= {'1L', '2L'}


def test_t3_arka_yalitim_hatti():
    noz = [[0.0, 0.05], [0.01, 0.045], [0.04, 0.01], [0.06, 0.02]]
    r_a, kesik = Motor._aft_gas_surface(0.05, 0.02, noz, 0.047)
    x, r = sc.solid_cavity_contour(r_a, 0.4, 0.3, 0.02, kesik)
    assert r.max() == 0.047 and r[-1] == 0.01
    # Yalıtım yoksa bugünkü hat bit aynı.
    assert Motor._aft_gas_surface(0.05, 0.02, noz, None) == (0.05, noz)
    for kotu in (0.019, 0.051, float('nan')):
        with pytest.raises(ValueError):
            Motor._aft_gas_surface(0.05, 0.02, noz, kotu)
