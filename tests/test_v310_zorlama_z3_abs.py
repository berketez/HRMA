"""ABS + oksijen gerileme çifti (3.1.0, kulvar Z3; T18-K02).

Beklenen hız depodaki yayımlanmış kayıttan okunur (Whitmore & Stoddard 2020,
Tablo 4: 13 yakma, gaz oksijen); ürünün sayısı ona karşı sınanır.
"""
import contextlib
import io
import json
from pathlib import Path

import pytest

from hrma.data import propellant_database as db

KAYIT = json.loads((Path(db.__file__).parent / 'validation_records' / 'hybrid'
                    / 'hyb-whitmore2020-abs-gox-regfit.json').read_text(
                        encoding='utf-8'))


def _kayit_hizi(G):
    """Kayıttaki bağıntı [m/s]: cm/s ve g/cm²·s, G kg/m²·s."""
    m = KAYIT['measured']
    return .01 * m['regression_a_coefficient_cmps'] * (G / 10) ** m[
        'regression_n_exponent']


def _motor(oks, **ek):
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine
    girdi = dict(thrust=3000, burn_time=10, of_ratio=2.3, chamber_pressure=30,
                 fuel_type='abs', oxidizer_type=oks, initial_gox=250,
                 uq_mode=True)
    girdi.update(ek)
    with contextlib.redirect_stdout(io.StringIO()):
        m = HybridRocketEngine(**girdi)
        m.calculate()
    return m, {w['code'] for w in m.design_warnings}


@pytest.mark.parametrize('oks', ['lox', 'gox'])
@pytest.mark.parametrize('G', [50, 100, 200])
def test_oksijen_cifti_yayimlanmis_kaydin_hizini_verir(oks, G):
    c = db.hybrid_regression_pair('abs', oks)
    assert c['a'] * G ** c['n'] == pytest.approx(_kayit_hizi(G), rel=2e-3)


def test_n2o_satiri_degismedi():
    c = db.hybrid_regression_pair('abs', 'n2o')
    assert (c['a'], c['n'], c['fit_oxidizer']) == (1.179e-5, .799, None)


def test_lox_motorunun_eti_olculen_hizla_yanma_suresini_tutar():
    """Çizilen et, kayıttaki hızla 10 s'yi taşır (önce 4 s'de bitiyordu)."""
    m, kod = _motor('lox')
    D, dt, t = m.D_port_initial, .01, 0.
    G0D2 = 250. * D * D
    while D < m.D_port_final:
        D += 2 * _kayit_hizi(G0D2 / D / D) * dt
        t += dt
    assert t == pytest.approx(10., rel=.01)
    assert 'warn.hybrid.abs_oxygen_pair' in kod
    assert 'warn.hybrid.regression_coeff_secondary_source' not in kod


def test_girilen_n2o_cifti_korunur_ve_soylenir():
    m, kod = _motor('lox', regression_a=1.179e-5, regression_n=.799)
    assert (m.a, m.n) == (1.179e-5, .799)
    w = next(w for w in m.design_warnings
             if w['code'] == 'warn.hybrid.abs_n2o_pair_with_oxygen')
    assert w['params']['rate_ratio'] == pytest.approx(
        _kayit_hizi(250) / (1.179e-5 * 250 ** .799), abs=.06)
