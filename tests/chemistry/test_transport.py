# tests/chemistry/test_transport.py — μ, λ, D ⟷ Cantera mixture-averaged (K10 ≤ %3).
"""İki yol aynı Lennard-Jones verisini kullanır; çarpışma integrali kaynağı farklıdır
(HRMA: Neufeld + Brokaw kapalı biçimi; Cantera: Monchick–Mason tablosu)."""
from __future__ import annotations

import pytest

from .common import BUILDS, chemistry, mass_fractions, measure

SEED = 77


def errors():
    import numpy as np

    from .cantera_bridge import cantera_solution
    out = {}
    rng = np.random.default_rng(SEED)
    for name in ('h2o2_gri30', 'ch4o2_gri30', 'n2o_c2h4_gri30'):
        c, gas = chemistry(name), cantera_solution(name)
        ns = c.num_species
        w = {'mu_pure': (0.0, ''), 'lambda_pure': (0.0, ''), 'mu_water': 0.0, 'lambda_water': 0.0, 'mu_mix': 0.0, 'lambda_mix': 0.0,
             'D_mix': 0.0, 'D_median': []}
        for T in (300.0, 600.0, 1000.0, 1800.0, 2600.0, 3500.0):
            for k in range(ns):
                Y = np.zeros(ns)
                Y[k] = 1.0
                gas.TPY = T, 1e6, Y
                mu, lam, _ = c.transport(T, 1e6, Y)
                e = abs(mu / gas.viscosity - 1), abs(lam / gas.thermal_conductivity - 1)
                if gas.species_names[k] == 'H2O':
                    w['mu_water'] = max(w['mu_water'], e[0])
                    w['lambda_water'] = max(w['lambda_water'], e[1])
                    continue
                w['mu_pure'] = max(w['mu_pure'], (e[0], gas.species_names[k]))
                w['lambda_pure'] = max(w['lambda_pure'], (e[1], gas.species_names[k]))
            for _ in range(10):
                Y = rng.dirichlet(np.full(ns, 0.3))
                Y /= Y.sum()
                gas.TPY = T, 3e6, Y
                mu, lam, D = c.transport(T, 3e6, Y)
                w['mu_mix'] = max(w['mu_mix'], abs(mu / gas.viscosity - 1))
                w['lambda_mix'] = max(w['lambda_mix'], abs(lam / gas.thermal_conductivity - 1))
                d = abs(D / gas.mix_diff_coeffs - 1)
                w['D_mix'] = max(w['D_mix'], float(np.max(d)))
                w['D_median'].append(float(np.median(d)))
        w['D_median'] = float(np.median(w['D_median']))
        w['fit'] = c.transport_fit_error
        out[name] = w
    return out


def water_viscosity():
    """Saf H2O, 2 kPa: [T, HRMA, Cantera, IAPWS (CoolProp)] Pa s."""
    import CoolProp.CoolProp as CP

    from .cantera_bridge import cantera_solution
    c, gas = chemistry('h2o2_gri30'), cantera_solution('h2o2_gri30')
    Y = mass_fractions('h2o2_gri30', {'H2O': 1})
    rows = []
    for T in (400.0, 600.0, 800.0, 1000.0, 1200.0):
        gas.TPY = T, 2000.0, Y
        rows.append([T, c.transport(T, 2000.0, Y)[0], gas.viscosity,
                     CP.PropsSI('V', 'T', T, 'P', 2000.0, 'Water')])
    return rows


def limits():
    """D ~ 1/p; μ, λ basınçtan bağımsız; saf tür sınırı sonlu."""
    import numpy as np
    c = chemistry('h2o2_gri30')
    Y = mass_fractions('h2o2_gri30', {'H2': 1})
    a, b = c.transport(1500.0, 1e5, Y), c.transport(1500.0, 1e7, Y)
    return [a[0] / b[0], a[1] / b[1], float(np.max(abs(a[2] / b[2] / 100 - 1))),
            bool(np.isfinite(a[2]).all() and (a[2] > 0).all())]


@pytest.mark.parametrize('cfg', BUILDS)
def test_transport_matches_cantera(cfg):
    for name, r in measure(cfg, 'test_transport', 'errors').items():
        for key in ('mu_pure', 'lambda_pure'):
            assert r[key][0] <= 0.03, (name, key, r)
        for key in ('mu_mix', 'lambda_mix', 'D_mix'):
            assert r[key] <= 0.03, (name, key, r)


@pytest.mark.xfail(strict=True, reason='K10 TUTMADI: saf H2O için Neufeld+Brokaw ⟷ Monchick-Mason '
                   'farkı %3,6 (ölçüt %3); ölçüt gevşetilmedi')
def test_pure_water_within_three_percent_of_cantera():
    for r in measure('ref', 'test_transport', 'errors').values():
        assert r['mu_water'] <= 0.03 and r['lambda_water'] <= 0.03, r


def test_pure_water_viscosity_against_iapws():
    """Üçüncü yol (IAPWS, CoolProp): 800 K üstünde HRMA'nın hatası ≤ %2,5 ve Cantera'nınkinden küçük."""
    pytest.importorskip('CoolProp')
    for T, ours, cantera, iapws in measure('ref', 'test_transport', 'water_viscosity'):
        assert abs(ours / iapws - 1) <= 0.08
        if T >= 1000.0:
            assert abs(ours / iapws - 1) <= min(0.025, abs(cantera / iapws - 1))


def test_transport_pressure_scaling_and_pure_limit():
    r = measure('ref', 'test_transport', 'limits')
    assert r[0] == 1.0 and r[1] == 1.0 and r[2] <= 1e-12 and r[3]


if __name__ == '__main__':
    for k, v in errors().items():
        print(k, v)
    print(water_viscosity())
    print(limits())
