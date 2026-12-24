"""V35 FEA3D-MODAL — ısıl gerilme bağı (S1–S6) ve kapıları.

Bantlar ölçmeden ÖNCE ``docs/scofield/raw/OH/V35/fea3d-modal/OLCUT.md`` §S ve
EK 3'e yazıldı. LE11 ×3 (88 k DOF, ~17 s) yalnız ölçüm betiğindedir
(``olcum/vakalar_LE11x3.json``); burada ucuz seviyeler koşar.
"""

import dataclasses

import numpy as np
import pytest

from hrma.fea3d.benchmarks import thermal_analytic as ta
from hrma.fea3d.benchmarks import thermal_stress_cases as ts
from hrma.fea3d.modal3d import prestress_from_result
from hrma.fea3d.model import (GapPairs, PressureLoad, Pretension, Step,
                              TemperatureField)
from hrma.fea3d.solve3d import UnsupportedFeatureError, solve_static
from hrma.fea3d.thermal3d import solve_steady_thermal
from hrma.fea3d.thermal_stress3d import (ThermalStressError,
                                         recover_thermo_stresses,
                                         solve_thermo_static)

_B = ts.BOX
_EAT = _B['E'] * _B['alpha'] * 100.0


def _duzgun(X):
    return np.full(X.shape[0], _B['T_ref'] + 100.0)


class TestKesinCapalar:
    def test_S1_serbest_duzgun(self):
        m = ts.box_thermo_model((2, 2, 2), _duzgun)
        r = solve_thermo_static(m)
        assert np.max(np.abs(r.stress_gauss)) <= 1e-9 * _EAT
        u = _B['alpha'] * 100.0 * m.nodes
        assert np.max(np.abs(r.displacement - u)) <= 1e-9 * np.max(u)

    def test_S2_tam_tutulu(self):
        r = solve_thermo_static(ts.box_thermo_model((2, 2, 2), _duzgun, True))
        s = -_EAT / (1 - 2 * _B['nu'])
        assert np.max(np.abs(r.stress_gauss[:, :, :3] / s - 1)) <= 1e-9
        assert np.max(np.abs(r.stress_gauss[:, :, 3:])) <= 1e-9 * abs(s)

    def test_S3_dogrusal_sicaklik_gerilme_uretmez(self):
        g = np.array([800.0, -300.0, 500.0])
        m = ts.box_thermo_model((3, 2, 2), lambda X: 350.0 + X @ g)
        r = solve_thermo_static(m)
        assert np.max(np.abs(r.stress_gauss)) <= 1e-8 * _EAT
        assert np.max(np.abs(np.asarray(r.displacement))) > 0
        for y in ('average', 'spr'):
            s = recover_thermo_stresses(m, r, y)
            assert np.max(np.abs(s.nodal)) <= 1e-8 * _EAT
            assert s.meta['thermal_strain_removed'] is True


class TestLameSilindiri:
    @pytest.mark.parametrize('end,zincir', [
        ('plane_strain', False), ('plane_strain', True), ('free', False)])
    def test_S4_S5(self, end, zincir):
        c = ts.CYL_TS
        dT = c['T_i'] - c['T_o']
        ref = c['E'] * c['alpha'] * dT / (1 - c['nu'])
        m = ts.cylinder_thermo_model((8, 12, 4), end, zincir)
        r = solve_thermo_static(m, reference=c['T_ref'])
        rr, _, st, sz = ts.cylinder_stress_components(
            m.nodes, recover_thermo_stresses(m, r).nodal)
        for R in (c['a'], c['b']):
            q = abs(rr - R) < 1e-9
            _, et, ez = ta.cylinder_thermal_stress(
                np.array([R]), c['a'], c['b'], dT, c['E'], c['nu'],
                c['alpha'], end)
            assert np.max(np.abs(st[q] - et)) <= 0.01 * ref
            assert np.max(np.abs(sz[q] - ez)) <= 0.01 * ref
        if end == 'free':
            A = np.pi / 4 * (c['b'] ** 2 - c['a'] ** 2)
            assert abs(r.reaction[:, 2].sum()) <= \
                1e-6 * c['E'] * c['alpha'] * dT * A
        assert ('ısıl adım' in r.info['temperature_source']) is zincir

    def test_analitik_ic_tutarlilik(self):
        # σ_r yüzlerde 0; serbest uçta ∫σ_z r dr = 0 ve ∫σ_θ dr = 0
        r = np.linspace(0.05, 0.10, 20001)
        s_r, s_t, s_z = ta.cylinder_thermal_stress(
            r, 0.05, 0.10, 300.0, 200e9, 0.3, 12e-6, 'free', 40.0)
        olcek = 200e9 * 12e-6 * 300
        assert abs(s_r[0]) < 1e-9 * olcek and abs(s_r[-1]) < 1e-9 * olcek
        dr = r[1] - r[0]

        def integral(f):
            return dr * (f.sum() - 0.5 * (f[0] + f[-1]))
        assert abs(integral(s_t)) < 1e-7 * olcek * 0.05
        assert abs(integral(s_z * r)) < 1e-7 * olcek * 0.05 ** 2
        # denge: d(r σ_r)/dr = σ_θ
        assert np.max(np.abs(np.gradient(r * s_r, r)[1:-1] - s_t[1:-1])) < \
            1e-6 * olcek


def test_S6_le11_merdiven():
    """LE11: ×1 ve ×1,5 seviyesi hedefe monoton yaklaşır; %2 bandı ×2 ve
    ×3'te ortalama yöntemiyle TUTMADI (OLCUT EK 3) — burada yön, işaret ve
    iki halkalı yama bekçisi."""
    e = []
    for lv in ts.LE11_LEVELS[:2]:
        m, A = ts.le11_model(lv)
        r = solve_thermo_static(m)
        s = recover_thermo_stresses(m, r).nodal[A, 2]
        e.append(s / ts.LE11_REF_PA - 1)
        assert m.nodes[A] == pytest.approx([1.0, 0.0, 0.0], abs=1e-12)
    assert e[0] < e[1] < 0.0
    assert abs(e[1]) <= 0.10
    # V310 PARÇA-FEA T4: iki halkalı yamayla %2 bandı ×1,5'te tutar (ortalama
    # yöntemi ×3'te bile %2,5; hata düğüme taşımadandı, çözümden değil)
    s2 = recover_thermo_stresses(m, r, method='patch2', only=[A]).nodal[A, 2]
    assert abs(s2 / ts.LE11_REF_PA - 1) <= 0.02


def test_mekanik_yuk_ustuste_binme():
    c = ts.CYL_TS
    m = ts.cylinder_thermo_model((3, 3, 2))
    p = PressureLoad('p', 'INNER', 20e6)
    adim = Step('ts', 'thermo_static', ('p',), ('stress',))
    ikisi = solve_thermo_static(dataclasses.replace(
        m, loads=(p,), steps=(adim,)))
    isil = solve_thermo_static(m)
    mek = solve_static(dataclasses.replace(
        m, loads=(p,), temperature=None,
        steps=(Step('s', 'static', ('p',), ('stress',)),)))
    u = isil.displacement + mek.displacement
    assert np.max(np.abs(ikisi.displacement - u)) <= 1e-9 * np.max(np.abs(u))
    on = prestress_from_result(m, ikisi)
    assert np.array_equal(on.stress_gauss, ikisi.stress_gauss)
    assert c['T_ref'] == ikisi.reference


class TestKapilar:
    def _zincir(self):
        return ts.cylinder_thermo_model((1, 1, 1), chain=True)

    def test_basvuru_sicakligi_zorunlu(self):
        with pytest.raises(ThermalStressError, match='başvuru'):
            solve_thermo_static(self._zincir())

    def test_basvuru_celiskisi(self):
        m = ts.cylinder_thermo_model((1, 1, 1))
        with pytest.raises(ThermalStressError, match='çelişki'):
            solve_thermo_static(m, reference=293.0)
        with pytest.raises(ThermalStressError, match='farklı'):
            solve_thermo_static(m, temperature=TemperatureField(
                m.temperature.values, 300.0), reference=293.0)

    def test_baska_agin_sicakligi(self):
        a = self._zincir()
        b = ts.cylinder_thermo_model((2, 1, 1), chain=True)
        with pytest.raises(ThermalStressError, match='imza'):
            solve_thermo_static(a, temperature=solve_steady_thermal(b),
                                reference=300.0)
        with pytest.raises(ThermalStressError, match='düğüm sayısı'):
            solve_thermo_static(a, temperature=TemperatureField(
                np.full(3, 300.0), 300.0))
        with pytest.raises(ThermalStressError):
            solve_thermo_static(a, temperature=np.full(a.n_nodes, 300.0),
                                reference=300.0)

    def test_kapsam_disi(self):
        m = ts.cylinder_thermo_model((1, 1, 1))
        g = GapPairs('ara', np.array([[0, 5]]), (1.0, 0, 0), 0.0)
        with pytest.raises(UnsupportedFeatureError, match='aralık'):
            solve_thermo_static(dataclasses.replace(m, gaps=(g,), steps=(
                Step('ts', 'thermo_static', (), ('stress',),
                     active_gaps=True),)))
        p = Pretension('c', 'ZL', 'force', 1.0)
        with pytest.raises(UnsupportedFeatureError, match='ön yük'):
            solve_thermo_static(dataclasses.replace(m, mpcs=(p,)))
        s = dataclasses.replace(m, steps=(
            Step('s', 'static', (), ('stress',)),))
        with pytest.raises(ThermalStressError, match='thermo_static'):
            solve_thermo_static(s)
        with pytest.raises(UnsupportedFeatureError):
            solve_thermo_static(s, 's')

    def test_genlesme_katsayisi_yok(self):
        m = ts.cylinder_thermo_model((1, 1, 1))
        with pytest.raises(ValueError, match='alpha'):
            dataclasses.replace(m, materials={'m': dataclasses.replace(
                m.materials['m'], alpha=None)})
