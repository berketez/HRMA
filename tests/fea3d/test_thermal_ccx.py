"""V35 FEA3D-MODAL — CalculiX 2.23 ikinci yolu: ısı iletimi (T8, T9) ve ısıl
gerilme (S7). Bantlar ``docs/scofield/raw/OH/V35/fea3d-modal/OLCUT.md``'de,
ölçmeden önce. ccx yoksa gerekçeli atlama (CI'da kurulu değil).
"""

import numpy as np
import pytest

from hrma.fea3d import binaries, ccx_run
from hrma.fea3d.benchmarks import thermal_analytic as ta
from hrma.fea3d.benchmarks import thermal_cases as tc
from hrma.fea3d.benchmarks import thermal_stress_cases as ts
from hrma.fea3d.benchmarks.thermal_ccx import (read_temperatures,
                                               render_thermal_inp,
                                               render_thermal_stress_inp,
                                               run_thermal_ccx,
                                               run_thermal_stress_ccx)
from hrma.fea3d.ccx_run import CcxRunError
from hrma.fea3d.inp3d import InpError
from hrma.fea3d.thermal3d import solve_steady_thermal
from hrma.fea3d.thermal_stress3d import solve_thermo_static

_CCX = binaries.probe_ccx(ccx_run.CCX_PATH)
ccx_gerekli = pytest.mark.skipif(
    _CCX['status'] != 'available',
    reason=f'CalculiX 2.23 bu ortamda yok ({_CCX["reason"]}); ikinci yol '
           'yalnız ccx kurulu makinede koşar')


def test_girdi_metinleri(tmp_path):
    a = render_thermal_inp(tc.cylinder_film_model((1, 1, 1)))
    assert '*DFLUX' in a and '*FILM' in a and '*BOUNDARY' not in a
    b = render_thermal_inp(tc.cylinder_fixed_model((1, 1, 1)))
    assert ', 11, 11, 600' in b and '15, 250' in b
    m = ts.cylinder_thermo_model((1, 1, 1))
    c = render_thermal_stress_inp(m, m.temperature.values, 300.0)
    assert '*EXPANSION, ZERO=300\n' in c
    assert c.index('*INITIAL CONDITIONS') < c.index('*STEP') < \
        c.index('*TEMPERATURE\n')
    with pytest.raises(InpError):
        render_thermal_inp(m)
    y = tmp_path / 'a.dat'
    y.write_text(' temperatures for set NALL and time  1.0\n\n'
                 '         1  3.000000E+02\n', encoding='ascii')
    assert read_temperatures(str(y), 1).tolist() == [300.0]
    with pytest.raises(CcxRunError):
        read_temperatures(str(y), 2)


@ccx_gerekli
def test_T8_iletkenlik_tablosu(tmp_path):
    c = tc.CYL
    m = tc.cylinder_fixed_model((4, 8, 2))
    T, _ = run_thermal_ccx(m, str(tmp_path), 'T8')
    r = solve_steady_thermal(m)
    assert np.max(np.abs(T - r.temperature)) <= 1e-4 * (c['T_i'] - c['T_o'])
    # tablo gerçekten etkili: sabit k'dan fark bandın çok üstünde
    s = solve_steady_thermal(tc.cylinder_fixed_model((4, 8, 2), table=False))
    assert np.max(np.abs(s.temperature - r.temperature)) > \
        1e-2 * (c['T_i'] - c['T_o'])


@ccx_gerekli
def test_T9_aki_ve_film(tmp_path):
    c = tc.CYL
    T_i = float(ta.cylinder_flux_film(c['a'], c['a'], c['b'], c['q'], c['h'],
                                      c['k']))
    m = tc.cylinder_film_model((4, 8, 2))
    T, _ = run_thermal_ccx(m, str(tmp_path), 'T9')
    r = solve_steady_thermal(m)
    assert np.max(np.abs(T - r.temperature)) <= 1e-3 * T_i


@ccx_gerekli
def test_S7_isil_gerilme(tmp_path):
    m = ts.cylinder_thermo_model((4, 6, 2))
    U, S, _ = run_thermal_stress_ccx(m, str(tmp_path), 'S7',
                                     m.temperature.values, 300.0)
    r = solve_thermo_static(m)
    u = r.displacement
    assert np.max(np.abs(U - u)) <= 1e-5 * np.max(np.abs(u))
    a, b = S.mean(axis=1), r.stress_gauss.mean(axis=1)
    assert np.max(np.abs(a - b)) <= 1e-4 * np.max(np.abs(b))
