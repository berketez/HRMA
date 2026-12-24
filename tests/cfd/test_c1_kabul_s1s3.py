"""SK-1: şoklu referans vakalarında yakınsama ve ayrılma hükmünün sağlamlığı.

Ölçütler: docs/scofield/raw/OH/V310/cfd-kapilari/OLCUT.md S1-S3. Ölçümün kendisi
``tools/c1_kabul_olcum.py``; burada C++ yolu CANLI koşar (kısa), Python yolu
120 s sürdüğü için kanıt dizinindedir. Sentetik satırlar özet kurallarını sınar.
"""
import pathlib
import sys

import numpy as np
import pytest

from hrma import cfd_native
from tests.cfd import conftest as ct

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / 'tools'))
import c1_kabul_olcum as olcum  # noqa: E402

cekirdek = pytest.mark.skipif(not cfd_native.available('cfd'),
                              reason='C++ akış çekirdeği derlenmemiş')


def test_esige_uzakligin_isareti():
    assert olcum.threshold_distance(1.25) == pytest.approx(0.25)
    assert olcum.threshold_distance(0.60) == pytest.approx(-0.40)
    assert olcum.threshold_distance(None) is None


def test_kesen_kapi_adiyla_yazilir():
    assert olcum.blocking_gates({'residual': True, 'mass_flow_in': False,
                                 'throat_mach': None}) == [
        'mass_flow_in', 'throat_mach']


def test_oturma_bantlari_da_kapidir():
    b = {'mass_flow_in': 1e-12, 'mass_flow_out': 2.9e-7, 'throat_mach': None,
         'window': 200, 'tol': 1e-9}
    k = olcum.verdict_gates(1.1e-6, 1e-8, b, 1e-9)
    assert olcum.blocking_gates(k) == ['residual', 'mass_flow_out',
                                       'throat_mach']


def _satir(grid, tol, ayrik, z):
    return {'grid': list(grid), 'tol': tol, 'pe_over_pa': 0.35,
            'divergent_length_m': 0.2,
            'criteria': {'summerfield': {'separated': ayrik, 'distance': -0.1,
                                         'z_m': z, 'available': True},
                         'cfd_tau_w': {'separated': None, 'distance': None,
                                       'z_m': None, 'available': False}}}


def test_ozet_hukum_degisirse_gizlemez():
    satirlar = [_satir(g, t, True, 0.25 + 0.001 * i)
                for i, g in enumerate(olcum.SEPARATION_GRIDS)
                for t in olcum.RESIDUAL_LEVELS]
    o, = olcum.separation_summary(satirlar)
    assert o['verdicts_equal'] and o['criterion'] == 'summerfield'
    assert o['location_shift_fraction'] == pytest.approx(0.005)
    satirlar[0]['criteria']['summerfield']['separated'] = False
    assert not olcum.separation_summary(satirlar)[0]['verdicts_equal']


@cekirdek
@pytest.mark.parametrize('ad,debi', [
    # Python yolunun aynı ağ ve ayarla ölçülen debisi (kanıt: sk1/s1_python.json).
    ('sok_60x12', 4.810086455453829), ('sok_120x24', 4.811350191150906)])
def test_s1_s2_cpp_yakinsar_ve_python_kokuyle_ayni(ad, debi):
    v = ct.EULER_REFERANS_VAKALARI[ad]
    c = v['cozucu']
    grid = ct.lule_gridi(v['ni'], v['nj'])
    gas = {k: c[k] for k in ('P0', 'T0', 'gamma', 'R')}
    s = olcum._cpp_satiri(grid, gas, c, 'hllc')
    assert s['converged'] and s['residual'] < c['tol_res']
    assert s['mass_flow_kg_s'] == pytest.approx(debi, rel=1e-6)
    assert s['shock_column'] == {60: 41, 120: 83}[v['ni']]
    assert s['min_rho'] > 0.0 and s['min_pressure'] > 0.0


@cekirdek
def test_s3_ayrilma_hukmu_ag_ve_yineleme_ile_degismez():
    from hrma.cfd.grid_axisym import build_grid_from_wall
    gas = dict(P0=ct.LULE_P0, T0=ct.LULE_T0, gamma=ct.LULE_GAMMA, R=ct.LULE_R)
    hukum = {}
    for ni, nj in olcum.SEPARATION_GRIDS[:2]:
        z = np.linspace(0.0, ct.LULE_L_CONV + ct.LULE_L_DIV, ni + 1)
        grid = build_grid_from_wall(z, ct.lule_duvar_yaricapi(z), nj)
        U = None
        for tol in olcum.RESIDUAL_LEVELS[:2]:
            U, r, _, _ = olcum.native_solve(grid, gas, None, tol, tol, 60.0,
                                            start=U)
            sonuc = olcum.as_result(grid, U, gas, r['converged'], r['reason'])
            for oran in olcum.PRESSURE_RATIOS:
                kriter, _ = olcum.separation_rows(sonuc, 331343.46 / oran)
                for ad, k in kriter.items():
                    if k['available']:
                        hukum.setdefault((oran, ad), set()).add(k['separated'])
                        assert k['separated'] == (k['distance'] < 0.0)
    assert len(hukum) == 3 * len(olcum.PRESSURE_RATIOS)
    assert all(len(h) == 1 for h in hukum.values())
