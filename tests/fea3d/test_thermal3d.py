"""V35 FEA3D-MODAL — 3B ısı iletimi (T1–T7) ve kapıları.

Bantlar ölçmeden ÖNCE ``docs/scofield/raw/OH/V35/fea3d-modal/OLCUT.md`` §T ve
EK 2'ye yazıldı. Beklentiler analitik ya da NAFEMS hedefidir.
"""

import dataclasses
import math

import numpy as np
import pytest

from hrma.fea3d.benchmarks import thermal_analytic as ta
from hrma.fea3d.benchmarks import thermal_cases as tc
from hrma.fea3d.constraints3d import (cyclic_pairs_by_geometry,
                                      tie_equation)
from hrma.fea3d.mass3d import MassError
from hrma.fea3d.mesh_primitives import (structured_box,
                                        structured_cylinder_sector)
from hrma.fea3d.model import (CyclicSymmetry, FilmLoad, GapPairs, Group,
                              HeatFluxLoad, MirrorSymmetry, Step,
                              TemperatureBC)
from hrma.fea3d.solve3d import UnsupportedFeatureError
from hrma.fea3d.thermal3d import (HeatCapacity, PropertyRangeError,
                                  ThermalError, conductivity_matrix,
                                  film_terms, flux_vector, nodal_heat_flux,
                                  solve_steady_thermal,
                                  solve_transient_thermal, temperature_ladder)


def _mertebe(e, r=2.0):
    return [math.log(a / b) / math.log(r) for a, b in zip(e[:-1], e[1:])]


class TestTerimler:
    def test_iletim_matrisi_sabit_ve_dogrusal(self):
        b = structured_box(0.3, 0.2, 0.1, 2, 2, 1)
        K = conductivity_matrix(b.nodes, b.elems, 5.0)
        assert abs(K - K.T).max() < 1e-13 * abs(K).max()
        assert np.max(np.abs(K @ np.ones(b.nodes.shape[0]))) < \
            1e-12 * abs(K).max()
        g = np.array([2.0, -3.0, 1.0])
        T = b.nodes @ g
        assert T @ (K @ T) == pytest.approx(5.0 * (g @ g) * 0.006, rel=1e-12)

    def test_yuz_terimleri(self):
        b = structured_box(0.3, 0.2, 0.1, 2, 2, 1)
        f = b.groups['X1'][1]
        v = flux_vector(b.nodes, b.elems, f)
        assert v.sum() == pytest.approx(0.02, rel=1e-12)
        # düz tet10 yüzünde köşe yükü 0 (kapalı biçim)
        H, g = film_terms(b.nodes, b.elems, f, 7.0)
        assert g == pytest.approx(7.0 * v, abs=1e-15)
        y = b.nodes[:, 1]
        assert y @ (H @ y) == pytest.approx(7.0 * 0.1 * 0.2 ** 3 / 3,
                                            rel=1e-12)

    def test_kotu_iletkenlik(self):
        b = structured_box(1, 1, 1, 1, 1, 1)
        with pytest.raises(ThermalError):
            conductivity_matrix(b.nodes, b.elems, -1.0)


class TestKararli:
    def test_T1_yama(self):
        w, m = tc.WALL, tc.wall_model((3, 2, 2), 0.0)
        r = solve_steady_thermal(m)
        dT = w['T1'] - w['T0']
        ex = w['T0'] + dT * m.nodes[:, 0] / w['L']
        assert tc.max_node_error(r.temperature, ex) <= 1e-10 * dT
        q = np.array([-w['k0'] * dT / w['L'], 0, 0])
        assert np.max(np.abs(r.heat_flux_gauss - q)) <= 1e-9 * abs(q[0])
        assert np.max(np.abs(nodal_heat_flux(m, r.heat_flux_gauss) - q)) <= \
            1e-9 * abs(q[0])

    def test_T2_kirchhoff(self):
        w = tc.WALL
        dT = w['T1'] - w['T0']
        e = {}
        for n in (8, 32, 64):
            m = tc.wall_model((n, 1, 1))
            r = solve_steady_thermal(m)
            ex, q = ta.kirchhoff_wall(m.nodes[:, 0] / w['L'], dT, w['beta'],
                                      w['k0'], w['L'])
            e[n] = tc.max_node_error(r.temperature - w['T0'], ex) / dT
            assert r.heat_flux_gauss[:, :, 0].mean() == pytest.approx(
                q, rel=1e-3)
            assert r.info['energy']['closure_rel'] <= 1e-8
            assert r.info['temperature_dependent'] is True
        assert e[8] <= 1e-3
        assert _mertebe([e[32], e[64]])[0] >= 2.5          # EK 2, T2b

    def test_T3s_silindir_aki_ve_film(self):
        c = tc.CYL
        arg = (c['a'], c['b'], c['q'], c['h'], c['k'])
        T_i = float(ta.cylinder_flux_film(c['a'], *arg))
        e, sev = [], []
        for n in ((2, 4, 1), (4, 8, 2), (8, 16, 4), (12, 24, 6)):
            m = tc.cylinder_film_model(n)
            r = solve_steady_thermal(m)
            ex = c['T_inf'] + ta.cylinder_flux_film(
                np.hypot(m.nodes[:, 0], m.nodes[:, 1]), *arg)
            e.append(tc.max_node_error(r.temperature, ex) / T_i)
            sev.append({'n_cells': m.n_elems, 'solver_ok': True, 'value':
                        float(r.temperature[m.groups['N_INNER'].ids].mean()),
                        'residual_rel': r.info['residual_rel']})
            en = r.info['energy']
            assert en['closure_rel'] <= 1e-8
            # iç yüz alanı: çeyrek silindir (eğri kenar O(h⁴))
            assert en['flux_W']['ic_aki'] == pytest.approx(
                c['q'] * math.pi / 2 * c['a'] * c['L'], rel=1e-4)
        assert min(_mertebe(e[:3])) >= 2.5
        assert e[3] <= 1e-4                                # EK 2, T3s-b
        g = temperature_ladder(sev[1:])
        assert g['gate_open'] and g['p_formal'] == 3.0 and g['p_min'] == 1.5

    def test_T4_nafems(self):
        c = tc.T4
        seri = ta.nafems_t4_series(c['a'], c['c'])
        assert seri == pytest.approx(tc.T4_REF_C, abs=0.05)
        m = tc.t4_model((18, 30, 1))
        r = solve_steady_thermal(m)
        i = np.flatnonzero((abs(m.nodes[:, 0] - c['a']) < 1e-12)
                           & (abs(m.nodes[:, 1] - c['c']) < 1e-12))
        assert i.size == 3
        T = r.temperature[i] - tc.KELVIN
        assert np.max(np.abs(T - tc.T4_REF_C)) <= 0.1
        assert np.max(np.abs(T - seri)) <= 0.05

    def test_cevrimsel_ve_ayna(self):
        # 30° çevrimsel sektör, dönel simetrik yük: tam silindir çözümü
        c = tc.CYL
        ag = structured_cylinder_sector(c['a'], c['b'], c['L'], 4, 3, 2,
                                        theta_span=math.pi / 6)
        p = cyclic_pairs_by_geometry(ag.nodes, ag.groups['N_SYM_A'][1],
                                     ag.groups['N_SYM_B'][1], 12, (0, 0, 0),
                                     (0, 0, 1))
        yuk = (HeatFluxLoad('q', 'INNER', c['q']),
               FilmLoad('f', 'OUTER', c['h'], c['T_inf']))
        bagli = tc.thermal_model(ag, c['k'], loads=yuk, mpcs=(
            CyclicSymmetry('cev', p, 12, (0, 0, 0), (0, 0, 1)),))
        r = solve_steady_thermal(bagli)
        assert np.max(np.abs(r.temperature[p[:, 0]]
                             - r.temperature[p[:, 1]])) < 1e-9
        arg = (c['a'], c['b'], c['q'], c['h'], c['k'])
        ex = c['T_inf'] + ta.cylinder_flux_film(
            np.hypot(ag.nodes[:, 0], ag.nodes[:, 1]), *arg)
        assert tc.max_node_error(r.temperature, ex) <= \
            1e-3 * float(ta.cylinder_flux_film(c['a'], *arg))
        ayna = tc.thermal_model(ag, c['k'], loads=yuk, mpcs=(
            MirrorSymmetry('a', 'N_SYM_A', (0, 0, 0), (0, 1, 0)),))
        serbest = tc.thermal_model(ag, c['k'], loads=yuk)
        assert np.array_equal(solve_steady_thermal(ayna).temperature,
                              solve_steady_thermal(serbest).temperature)


class TestGecici:
    def test_T5_nafems_t3(self):
        m, hc, tf = tc.t3_model((20, 1, 1))
        r = solve_transient_thermal(
            m, t_end=tc.T3['t'], n_steps=128, theta=0.5, heat_capacity=hc,
            initial_temperature=tc.KELVIN, time_functions=tf)
        i = np.flatnonzero(abs(m.nodes[:, 0] - tc.T3['x']) < 1e-12)
        T = r.final[i] - tc.KELVIN
        seri = ta.nafems_t3_series(tc.T3['x'], tc.T3['t'])
        assert seri == pytest.approx(tc.T3_REF_C, abs=0.01)
        assert np.max(np.abs(T - tc.T3_REF_C)) <= 0.10
        assert np.max(np.abs(T - seri)) <= 0.05
        assert r.info['energy']['closure_rel_max'] <= 1e-8
        # tutarlı sığanın küçük alt aşımı ölçülür ve beyan edilir
        assert r.info['max_principle']['status'] in ('ok', 'violated')
        assert r.info['max_principle']['undershoot_K'] < 0.1

    @pytest.mark.parametrize('theta,alt,ust', [(1.0, 0.8, 1.2),
                                               (0.5, 1.7, 2.3)])
    def test_T6_zaman_mertebesi(self, theta, alt, ust):
        k = tc.COOL
        m, hc = tc.cooling_model((12, 1, 1))
        tau = k['L'] ** 2 * k['rho'] * k['cp'] / k['k']
        D = k['T0'] - k['T_inf']

        def coz(N, th):
            return solve_transient_thermal(
                m, t_end=tau, n_steps=N, initial_temperature=k['T0'],
                heat_capacity=hc, theta=th)
        S = {N: coz(N, theta) for N in (40, 80, 160)}
        ince = coz(1280, 0.5)
        for Fo in (0.2, 0.5, 1.0):
            z = [tc.max_node_error(S[N].temperatures[round(Fo * N)],
                                   ince.temperatures[round(Fo * 1280)])
                 for N in S]
            assert all(alt <= p <= ust for p in _mertebe(z))
            if theta == 0.5:
                ex = k['T_inf'] + D * ta.wall_convective_cooling(
                    m.nodes[:, 0] / k['L'], Fo, 1.0)
                assert tc.max_node_error(
                    S[160].temperatures[round(Fo * 160)], ex) <= 1e-3 * D
        # enerji: depolanan ısı, ortalama sıcaklıktan bağımsız hesap
        T_ort = np.mean([ta.wall_convective_cooling(x, 1.0, 1.0)
                         for x in (np.arange(400) + 0.5) / 400])
        E = k['rho'] * k['cp'] * k['L'] * k['w'] ** 2 * D * (T_ort - 1)
        assert ince.info['energy']['stored_J'] == pytest.approx(E, rel=1e-4)

    def test_uzun_sure_kararli_hale_iner(self):
        c = tc.CYL
        m = tc.cylinder_fixed_model((3, 3, 1))
        m = dataclasses.replace(m, materials={'m': dataclasses.replace(
            m.materials['m'], rho=8000.0)})
        r = solve_transient_thermal(
            m, t_end=5e4, n_steps=5, initial_temperature=c['T_o'],
            heat_capacity={'m': HeatCapacity(((250.0, 450.0), (700.0, 600.0)),
                                             'girdi')}, store='last')
        assert r.temperatures.shape == (2, m.n_nodes)
        kar = solve_steady_thermal(m).temperature
        assert tc.max_node_error(r.final, kar) < 1e-6 * (c['T_i'] - c['T_o'])
        assert r.info['temperature_dependent'] is True
        assert r.info['energy']['closure_rel_max'] <= 1e-8

    def test_butun_dugumler_tutulu(self):
        # serbest DOF yok: sıcaklık işlevi aynen döner, depolanan ısı ρc_pVΔT
        b = structured_box(0.1, 0.1, 0.1, 1, 1, 1)
        g = {'HEPSI': Group('node', np.arange(b.nodes.shape[0]))}
        m = tc.thermal_model(b, 10.0, (TemperatureBC('h', 'HEPSI', 300.0),),
                             rho=8000.0, extra_groups=g)
        r = solve_transient_thermal(
            m, t_end=2.0, n_steps=2, initial_temperature=300.0,
            heat_capacity={'m': HeatCapacity(500.0, 'girdi')},
            time_functions={'h': lambda t: 300.0 + 5.0 * t})
        assert r.final == pytest.approx(np.full(m.n_nodes, 310.0), rel=1e-14)
        assert r.info['energy']['stored_J'] == pytest.approx(
            8000.0 * 500.0 * 1e-3 * 10.0, rel=1e-10)
        assert solve_steady_thermal(m).temperature == pytest.approx(300.0)

    def test_sicakliga_bagli_ozgul_isi_entalpisi(self):
        # yalıtımlı + akı: ρ∫c_p dT = q t A (kesin entalpi dengesi)
        b = structured_box(0.01, 0.01, 0.01, 1, 1, 1)
        m = tc.thermal_model(b, 1e5, loads=(HeatFluxLoad('q', 'X0', 1e5),),
                             rho=8000.0)
        a0, a1 = 400.0, 0.5
        hc = {'m': HeatCapacity(((300.0, a0), (1300.0, a0 + 1000 * a1)), 'g')}
        r = solve_transient_thermal(m, t_end=10.0, n_steps=20,
                                    initial_temperature=300.0,
                                    heat_capacity=hc)
        E = 1e5 * 10.0 / (8000.0 * 0.01)             # J/kg
        x = (-a0 + math.sqrt(a0 * a0 + 2 * a1 * E)) / a1
        assert np.mean(r.final) - 300.0 == pytest.approx(x, rel=1e-4)
        assert r.info['max_principle']['status'] == 'not_evaluated'


class TestKapilar:
    def _duvar(self, **kw):
        return tc.wall_model((2, 1, 1), **kw)

    def test_iletkenlik_yok(self):
        b = structured_box(1, 1, 1, 1, 1, 1)
        with pytest.raises(ValueError, match='conductivity'):
            tc.thermal_model(b, None)

    def test_sinir_kosulu_yok(self):
        b = structured_box(1, 1, 1, 1, 1, 1)
        m = tc.thermal_model(b, 1.0, loads=(HeatFluxLoad('q', 'X0', 1.0),))
        with pytest.raises(ThermalError, match='tanımsız'):
            solve_steady_thermal(m)

    def test_tablo_disi_sicaklik(self):
        c = tc.CYL
        ag = structured_box(0.1, 0.01, 0.01, 2, 1, 1)
        m = tc.thermal_model(ag, c['k_table'], (
            TemperatureBC('a', 'N_X0', 300.0),
            TemperatureBC('b', 'N_X1', 900.0)))
        with pytest.raises(PropertyRangeError, match='dış değerleme'):
            solve_steady_thermal(m)

    def test_celisen_sicaklik(self):
        ag = structured_box(1, 1, 1, 1, 1, 1)
        m = tc.thermal_model(ag, 1.0, (TemperatureBC('a', 'N_X0', 300.0),
                                       TemperatureBC('b', 'N_Y0', 400.0)))
        with pytest.raises(ThermalError, match='çelişiyor'):
            solve_steady_thermal(m)

    def test_yer_degistirme_bagi_ve_aralik(self):
        m = self._duvar()
        eq = tie_equation('bag', np.array([[0, 5]]))
        with pytest.raises(UnsupportedFeatureError, match='ısıl karşılığı'):
            solve_steady_thermal(dataclasses.replace(m, mpcs=(eq,)))
        g = GapPairs('ara', np.array([[0, 5]]), (1.0, 0, 0), 0.0)
        with pytest.raises(UnsupportedFeatureError, match='temas'):
            solve_steady_thermal(dataclasses.replace(m, gaps=(g,)))

    def test_isil_olmayan_adim(self):
        m = dataclasses.replace(self._duvar(), steps=(
            Step('s', 'static', (), ('displacement',)),))
        with pytest.raises(ThermalError, match='ısıl değil'):
            solve_steady_thermal(m)

    @pytest.mark.parametrize('kw,ileti', [
        ({'heat_capacity': {}}, 'özgül ısı'),
        ({'t_end': 0.0}, 't_end'), ({'n_steps': 0}, 'n_steps'),
        ({'theta': 0.7}, 'theta'), ({'store': 'x'}, 'store'),
        ({'initial_temperature': -5.0}, 'başlangıç'),
        ({'time_functions': {'yok': abs}}, 'adımda yok'),
        ({'time_functions': {'film': lambda t: -1.0}}, 'geçersiz'),
        ({'time_functions': {'film': 300.0}}, 'çağrılabilir')])
    def test_gecici_girdi_kapilari(self, kw, ileti):
        m, hc = tc.cooling_model((2, 1, 1))
        arg = {'t_end': 1.0, 'n_steps': 2, 'initial_temperature': 900.0,
               'heat_capacity': hc}
        arg.update(kw)
        with pytest.raises(ThermalError, match=ileti):
            solve_transient_thermal(m, **arg)

    def test_yogunluk_ve_kunye(self):
        m, hc = tc.cooling_model((2, 1, 1))
        ag = structured_box(1, 1, 1, 1, 1, 1)
        yok = tc.thermal_model(ag, 1.0, (TemperatureBC('a', 'N_X0', 300.0),))
        with pytest.raises(MassError):
            solve_transient_thermal(yok, t_end=1.0, n_steps=1,
                                    initial_temperature=300.0,
                                    heat_capacity=hc)
        with pytest.raises(ThermalError, match='künye'):
            HeatCapacity(500.0, '')
        with pytest.raises(ValueError):
            HeatCapacity(((300.0, 1.0),), 'x')

    def test_baglanmamis_bilesen(self):
        b = structured_box(1, 1, 1, 1, 1, 1)
        n = b.nodes.shape[0]
        ag = dataclasses.replace(
            b, nodes=np.vstack([b.nodes, b.nodes + 5.0]),
            elems=np.vstack([b.elems, b.elems + n]),
            groups={'ALL': ('element', np.arange(12)),
                    'N1': ('node', b.groups['N_X0'][1])})
        m = tc.thermal_model(ag, 1.0, (TemperatureBC('a', 'N1', 300.0),))
        with pytest.raises(ThermalError, match='1 bağlı bileşen'):
            solve_steady_thermal(m)
        assert isinstance(m.groups['N1'], Group)
