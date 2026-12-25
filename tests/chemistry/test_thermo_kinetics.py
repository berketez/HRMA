# tests/chemistry/test_thermo_kinetics.py — ısıl özellikler, hızlar, Jacobian.
"""K1–K3 ve K12 (fail-closed). İkinci yol Cantera 3.1; Jacobian için 4. mertebe
merkezî fark (tepkime hızı derişimde çokterim olduğundan kesme hatası küçüktür).
"""
from __future__ import annotations

import copy

import pytest

from .common import (ATM, BUILDS, KINETIC, chemistry, error_name, mass_fractions, measure,
                     volume_state)

SEED = 20261222


def thermo_errors():
    import numpy as np

    from hrma.chemistry import available_mechanisms, load_mechanism

    from .cantera_bridge import cantera_solution
    out = {}
    rng = np.random.default_rng(SEED)
    for name in available_mechanisms():
        sol, c = cantera_solution(name), chemistry(name)
        pref = load_mechanism(name)['reference_pressure_Pa']
        cp_h_s, mix, temp, jump = [0.0] * 3, 0.0, 0.0, 0.0
        # T = 1000 K'in TAMI yalnız NASA-7'de: sınırda Cantera NASA-9 üst, HRMA alt aralığı alır
        # (iki aralık orada ~1e-8 ayrılır; veri özelliği).
        nasa7 = all(s['thermo']['form'] == 'NASA7' for s in load_mechanism(name)['species'])
        for T in np.concatenate([np.linspace(301, 4999, 48), [999.999, 1000.001] + [1000.0] * nasa7]):
            sol.TP = T, pref
            cp, h, s = c.species_thermo(float(T))
            ref = sol.standard_cp_R, sol.standard_enthalpies_RT, sol.standard_entropies_R
            for i, (a, b) in enumerate(zip((cp, h, s), ref)):
                cp_h_s[i] = max(cp_h_s[i], float(np.max(abs(a - b) / np.maximum(abs(b), ref[0]))))
            Y = rng.dirichlet(np.full(c.num_species, 0.5))
            Y /= Y.sum()
            sol.TPY = T, 2.0e6, Y
            e = c.enthalpy(float(T), Y) - c.gas_constant(Y) * T
            scale = sol.cp_mass * T
            mix = max(mix, abs(c.cp(float(T), Y) / sol.cp_mass - 1),
                      abs(c.enthalpy(float(T), Y) - sol.enthalpy_mass) / scale,
                      abs(e - sol.int_energy_mass) / scale)
            for guess in (400.0, 1500.0, 4900.0):
                back = c.temperature_from_energy(e, Y, guess)
                if abs(T - 1000.0) > 1.0:
                    temp = max(temp, abs(back / T - 1))
                else:                    # aralık sınırında h sıçraması: kök tek değil / yok
                    jump = max(jump, abs(back - T))
        out[name] = {'cp': cp_h_s[0], 'h': cp_h_s[1], 's': cp_h_s[2], 'mixture': mix, 'T(e)': temp,
                     'break_jump_K': jump}
    return out


def _states(sol, ns, count, seed):
    """600–3500 K, 0,1–200 bar; Dirichlet bileşim, en küçük mol kesri 1e-6."""
    import numpy as np
    rng = np.random.default_rng(seed)
    for _ in range(count):
        T, p = rng.uniform(600, 3500), 10 ** rng.uniform(4, np.log10(2e7))
        X = rng.dirichlet(np.full(ns, 0.3)) + 1e-6
        sol.TPX = T, p, X / X.sum()
        yield T, p, sol.concentrations.copy()


def rate_errors():
    import numpy as np

    from hrma.chemistry import load_mechanism

    from .cantera_bridge import cantera_solution
    out = {}
    for name in KINETIC:
        sol, c, doc = cantera_solution(name), chemistry(name), load_mechanism(name)
        m = np.array([r.get('pressure_exponent', 0.0) for r in doc['reactions']])
        nu = sol.product_stoich_coeffs - sol.reactant_stoich_coeffs
        worst_q = worst_w = balance = 0.0
        for T, p, C in _states(sol, c.num_species, 60, SEED):
            q, omega = c.rates_of_progress(T, C)
            # Cantera'da p^m çarpanı yok; denetim aynı çarpanı bağımsız uygular.
            f = (p / ATM) ** m
            qf, qr = sol.forward_rates_of_progress * f, sol.reverse_rates_of_progress * f
            scale = np.maximum(np.maximum(qf, qr), 1e-280)
            worst_q = max(worst_q, float(np.max(abs(q[:, 0] - (qf - qr)) / scale)),
                          float(np.max(abs(q[:, 1] - qf) / scale)),
                          float(np.max(abs(q[:, 2] - qr) / scale)))
            ref, size = nu @ (qf - qr), abs(nu) @ (qf + qr)
            ok = size > 0
            worst_w = max(worst_w, float(np.max(abs(omega - ref)[ok] / size[ok])))
            mass = omega * sol.molecular_weights
            balance = max(balance, float(abs(mass.sum()) / (size @ sol.molecular_weights)))
        out[name] = {'progress': worst_q, 'species': worst_w, 'mass_balance': balance}
    return out


def jacobian_errors():
    import numpy as np

    from .cantera_bridge import cantera_solution
    out = {}
    for name in KINETIC:
        sol, c = cantera_solution(name), chemistry(name)
        ns, worst_c, worst_t = c.num_species, 0.0, 0.0
        # Mertebesi 0,5 olan C12H24 çokterim değil: onun adımı C_j'ye orantılı.
        fuel = 0 if name == 'rp1_wang2001' else -1

        def fd(f, d):
            return (8 * (f(d) - f(-d)) - (f(2 * d) - f(-2 * d))) / (12 * d)
        for T, _, C in _states(sol, ns, 12, SEED + 1):
            _, J, JT = c.jacobian(T, C)
            num = fd(lambda d: c.rates_of_progress(T + d, C)[1], 1e-3 * T)
            worst_t = max(worst_t, float(np.max(abs(num - JT)) / np.max(abs(JT))))
            for j in range(ns):
                def f(d, j=j):
                    x = C.copy()
                    x[j] += d
                    return c.rates_of_progress(T, x)[1]
                col = np.max(abs(J[:, j]))
                num = fd(f, 1e-3 * (C[j] if j == fuel else C.sum()))
                if col > 0:
                    worst_c = max(worst_c, float(np.max(abs(num - J[:, j])) / col))
        out[name] = {'dC': worst_c, 'dT': worst_t}
    return out


def failures():
    import hrma_cfd_native as native
    import numpy as np

    from hrma.chemistry import native_mechanism
    c = chemistry('h2o2_gri30')
    Y = mass_fractions('h2o2_gri30', {'H2': 2, 'O2': 1})
    rho, e = volume_state(c, 1200.0, 1e6, Y)
    nan, neg = Y.copy(), Y.copy()
    nan[0], neg[1] = np.nan, -1e-6
    tiny = Y.copy()
    tiny[1], tiny[0] = -5e-13, Y[0] + 5e-13
    short = chemistry('h2o2_gri30', max_steps=3)
    doc = native_mechanism('h2o2_gri30')

    def broken(edit):
        d = copy.deepcopy(doc)
        edit(d)
        return error_name(native.chem.Chemistry, d)
    return {
        'nan_Y': error_name(c.advance, rho, e, nan, 1200.0, 1e-6),
        'negative_Y': error_name(c.advance, rho, e, neg, 1200.0, 1e-6),
        'sum_Y': error_name(c.advance, rho, e, 0.9 * Y, 1200.0, 1e-6),
        'shape': error_name(c.advance, rho, e, Y[:-1], 1200.0, 1e-6),
        'rho': error_name(c.advance, -1.0, e, Y, 1200.0, 1e-6),
        'nan_rho': error_name(c.advance, np.nan, e, Y, 1200.0, 1e-6),
        'dt': error_name(c.advance, rho, e, Y, 1200.0, -1.0),
        'energy_low': error_name(c.advance, rho, -1e9, Y, 1200.0, 1e-6),
        'energy_nan': error_name(c.temperature_from_energy, np.nan, Y, 1200.0),
        # Enerji veri sınırının (6000 K) az üstünde ve tahmin sınıra çok yakın: ayraç zaten dardır;
        # erken kabul 22 Ara 2026'da gerçek bir hataydı (yanlış T sessizce dönüyordu).
        'energy_above_limit': error_name(
            c.temperature_from_energy,
            c.enthalpy(c.t_max, Y) - c.gas_constant(Y) * c.t_max + 1e3, Y, c.t_max - 1e-9),
        'T_high': error_name(c.cp, 7000.0, Y),
        'T_nan': error_name(c.enthalpy, np.nan, Y),
        'T_low': error_name(c.production_rates, rho, 100.0, Y),
        'max_steps': error_name(short.advance, rho, e, Y, 1200.0, 1e-3),
        'no_transport': error_name(chemistry('cea_chon_nasa9').transport, 1000.0, 1e5,
                                   mass_fractions('cea_chon_nasa9', {'O2': 1})),
        'contract': c.contract_step(5.0, 1e6, 1500.0, 1e-8, Y),
        'nan_rates': error_name(c.production_rates, rho, 1200.0, nan),
        'negative_rates': error_name(c.production_rates, rho, 1200.0, neg),
        'nan_dt': error_name(c.advance, rho, e, Y, 1200.0, np.nan),
        'nan_e': error_name(c.advance, rho, np.nan, Y, 1200.0, 1e-6),
        'nan_equilibrium': error_name(c.equilibrium, 'hp', np.nan, 1e6, Y),
        'mode': error_name(c.equilibrium, 'xx', 1e6, 1e6, Y),
        'hot_equilibrium': error_name(c.equilibrium, 'hp', 1e9, 1e6, Y),
        'species_index': error_name(c.species_name, 99),
        'element_balance': broken(lambda d: d['reactions'][2]['products'].pop()),
        'weight': broken(lambda d: d['species'][0].update(weight=3.0)),
        'coefficient_nan': broken(lambda d: d['species'][0]['coefficients'][0].__setitem__(3, np.nan)),
        'range_order': broken(lambda d: d['species'][0].update(limits=[200.0, 100.0, 6000.0])),
        'negative_A': broken(lambda d: d['reactions'][2].update(rate=[-1.0, 0.0, 0.0])),
        'species_range': broken(lambda d: d['reactions'][2].update(reactants=[(99, 1.0)])),
        'rounding_negative': c.advance(rho, e, tiny, 1200.0, 1e-9)[2]['zeroed'],
    }


@pytest.mark.parametrize('cfg', BUILDS)
def test_thermo_matches_cantera(cfg):
    rows = copy.deepcopy(measure(cfg, 'test_thermo_kinetics', 'thermo_errors'))
    # Aralık sınırındaki sıçrama verinin özelliği (Cantera'da da var); yalnız üst sınırı bekçilenir.
    assert all(r.pop('break_jump_K') <= 0.1 for r in rows.values()), rows
    assert all(v <= 1e-10 for r in rows.values() for v in r.values()), rows


@pytest.mark.parametrize('cfg', BUILDS)
def test_rates_match_cantera(cfg):
    rows = measure(cfg, 'test_thermo_kinetics', 'rate_errors')
    assert set(rows) == set(KINETIC)
    assert all(v <= 1e-8 for r in rows.values() for v in r.values()), rows


@pytest.mark.parametrize('cfg', ('ref', 'debug'))
def test_jacobian_matches_finite_difference(cfg):
    rows = measure(cfg, 'test_thermo_kinetics', 'jacobian_errors')
    assert all(v <= 1e-6 for r in rows.values() for v in r.values()), rows


@pytest.mark.parametrize('cfg', BUILDS)
def test_invalid_input_raises_named_error(cfg):
    r = dict(measure(cfg, 'test_thermo_kinetics', 'failures'))
    assert r.pop('rounding_negative') == 1
    # SOZLESME_YANMA.md imzalarıyla şablon çağrısı: enerji → sıcaklık kapanır.
    assert abs(r.pop('contract')) <= 1e-9
    expected = {
        'nan_Y': 'CompositionError', 'negative_Y': 'CompositionError', 'sum_Y': 'CompositionError',
        'shape': 'CompositionError', 'rho': 'CompositionError', 'nan_rho': 'CompositionError',
        'dt': 'CompositionError', 'energy_low': 'TemperatureRangeError',
        'energy_nan': 'TemperatureRangeError', 'energy_above_limit': 'TemperatureRangeError', 'T_high': 'TemperatureRangeError',
        'T_nan': 'TemperatureRangeError', 'T_low': 'TemperatureRangeError',
        'max_steps': 'ConvergenceError', 'no_transport': 'TransportDataError',
        'nan_rates': 'CompositionError', 'negative_rates': 'CompositionError', 'nan_dt': 'CompositionError', 'nan_e': 'CompositionError',
        'nan_equilibrium': 'CompositionError', 'mode': 'CompositionError',
        'hot_equilibrium': 'TemperatureRangeError', 'species_index': 'CompositionError', 'element_balance': 'MechanismError',
        'weight': 'MechanismError', 'coefficient_nan': 'MechanismError',
        'range_order': 'MechanismError', 'negative_A': 'MechanismError',
        'species_range': 'MechanismError'}
    assert r == expected


if __name__ == '__main__':
    for f in (thermo_errors, rate_errors, jacobian_errors, failures):
        for k, v in f().items():
            print(f.__name__, k, v)
