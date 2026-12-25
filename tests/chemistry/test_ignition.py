# tests/chemistry/test_ignition.py — tutuşma gecikmesi: Cantera ve şok tüpü.
"""K4: sabit hacim, sabit iç enerji tutuşma gecikmesi (dT/dt tepesi) ⟷ Cantera
``IdealGasReactor`` (CVODE), ≤ %0,5, 16 koşul. K9: yayımlanmış şok tüpü deneyi.

Deney verisi: FFCM-1 hedef sayfaları (Stanford, web.stanford.edu/group/
haiwanglab/FFCM1/Targets/ign_5a … ign_7b.html; 22 Ara 2026'da okundu) —
D. J. Seery, C. T. Bowman, Combust. Flame 14 (1970) 37-47 ve E. L. Petersen vd.,
Symp. (Int.) Combust. 26 (1996) 799-806. Sayfa ölçülen değeri ve belirsizlik
çarpanını verir; asıl makaleler okunmadı.
"""
from __future__ import annotations

import pytest

from .common import ATM, BUILDS, chemistry, mass_fractions, measure, volume_state

#: (mekanizma, mol, T [K], p [bar], en uzun süre [s])
CASES = [
    ('h2o2_gri30', {'H2': 1, 'O2': 1}, 1000, 1, 3e-3),
    ('h2o2_gri30', {'H2': 2, 'O2': 1}, 1200, 1, 1e-3),
    ('h2o2_gri30', {'H2': 4, 'O2': 1}, 1600, 1, 3e-4),
    ('h2o2_gri30', {'H2': 2, 'O2': 1}, 1100, 10, 3e-2),
    ('h2o2_gri30', {'H2': 1, 'O2': 1}, 1400, 10, 1e-4),
    ('h2o2_gri30', {'H2': 2, 'O2': 1}, 1100, 50, 3e-3),
    ('h2o2_gri30', {'H2': 4, 'O2': 1}, 1300, 100, 1e-4),
    ('h2o2_gri30', {'H2': 1, 'O2': 1}, 1050, 100, 1e-2),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 2}, 1600, 1, 3e-3),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 4}, 1400, 10, 1e-2),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 2}, 1500, 10, 1e-3),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 1}, 1700, 10, 1e-3),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 2}, 1300, 50, 1e-2),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 4}, 1500, 50, 1e-3),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 1}, 1400, 100, 3e-3),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 2}, 1200, 100, 3e-2),
]

#: (etiket, mol kesri, T5 [K], p5 [atm], ölçülen [µs], belirsizlik çarpanı, tanım)
SHOCK_TUBE = [
    ('SB1970 5a', {'CH4': .333, 'O2': .133, 'AR': .534}, 1600, 3.8, 320.0, 1.25, 'dOH*'),
    ('SB1970 6a', {'CH4': .048, 'O2': .191, 'AR': .761}, 1530, 1.6, 528.0, 1.28, 'dp'),
    ('SB1970 6b', {'CH4': .048, 'O2': .191, 'AR': .761}, 1845, 1.96, 35.1, 1.27, 'dp'),
    ('P1996 7a', {'CH4': .034, 'O2': .067, 'AR': .899}, 1408, 34.6, 603.0, 1.22, 'dp'),
    ('P1996 7b', {'CH4': .0028, 'O2': .0056, 'AR': .9916}, 1706, 83.9, 152.0, 1.21, 'dp'),
]


def cantera_delay(name, moles, T, p, t_end):
    """dT/dt tepesi; CVODE rtol 1e-9, atol 1e-17; adım ≤ 0,005 t."""
    import cantera as ct
    import numpy as np

    from .cantera_bridge import cantera_solution
    gas = cantera_solution(name)
    gas.TPX = T, p, moles
    r = ct.IdealGasReactor(gas)
    net = ct.ReactorNet([r])
    net.rtol, net.atol = 1e-9, 1e-17
    t, s = [], []

    def slope():
        g = r.thermo
        return -np.dot(g.partial_molar_int_energies, g.net_production_rates) / (
            g.density * g.cv_mass)
    while net.time < t_end:
        net.max_time_step = max(0.005 * net.time, 1e-7 * t_end)
        net.step()
        t.append(net.time)
        s.append(slope())
    i = int(np.argmax(s))
    x, y = np.array(t[i - 1:i + 2]), np.array(s[i - 1:i + 2])
    a, b, _ = np.polyfit(x - x[1], y, 2)
    return float(x[1] - b / (2 * a)), float(r.T)


def compare():
    c = {}
    out = []
    for name, moles, T, p, t_end in CASES:
        c.setdefault(name, chemistry(name))
        Y = mass_fractions(name, moles)
        rho, e = volume_state(c[name], T, p * 1e5, Y)
        r = c[name].ignition_delay(rho, e, Y, float(T), t_end)
        ref, T_end = cantera_delay(name, moles, T, p * 1e5, t_end)
        out.append({'case': [name, moles, T, p], 'delay': r['delay'], 'reference': ref,
                    'error': r['delay'] / ref - 1, 'T_end': r['T_end'], 'T_ref': T_end,
                    'steps': r['steps']})
    return out


def shock_tube():
    c = chemistry('ch4o2_gri30')
    out = []
    for label, moles, T, p, measured, factor, kind in SHOCK_TUBE:
        Y = mass_fractions('ch4o2_gri30', moles)
        rho, e = volume_state(c, T, p * ATM, Y)
        r = c.ignition_delay(rho, e, Y, float(T), 20 * measured * 1e-6)
        out.append({'label': label, 'definition': kind, 'measured_us': measured,
                    'computed_us': r['delay'] * 1e6, 'factor': factor,
                    'ratio': r['delay'] * 1e6 / measured})
    return out


def skeletal():
    """K15/K16 SINAMA koşulları (elemede kullanılmadı): iskelet ⟷ tam mekanizma."""
    rows = []
    for name, full, fuel, ox, stoich in (
            ('ch4o2_skeletal17', 'ch4o2_gri30', 'CH4', 'O2', 2.0),
            ('n2o_c2h4_skeletal21', 'n2o_c2h4_gri30', 'C2H4', 'N2O', 6.0)):
        a, b = (chemistry(n, rtol=1e-5, atol=1e-12) for n in (full, name))
        for p in (5e6, 2e7):
            for T in (1200.0, 1500.0, 2000.0):
                for phi in (0.8, 1.3):
                    q = []
                    for n, c in ((full, a), (name, b)):
                        Y = mass_fractions(n, {fuel: phi, ox: stoich})
                        rho, e = volume_state(c, T, p, Y)
                        t = 3 * q[0][0] if q else 1e-2
                        q.append((c.ignition_delay(rho, e, Y, T, t)['delay'],
                                  c.advance(rho, e, Y, T, 1e-2)[0]))
                    rows.append([name, p, T, phi, q[1][0] / q[0][0] - 1, q[1][1] - q[0][1]])
    return rows


def test_skeletal_mechanisms_on_unseen_conditions():
    rows = measure('fast', 'test_ignition', 'skeletal')
    assert len(rows) == 24
    assert all(abs(r[4]) <= 0.10 and abs(r[5]) <= 10.0 for r in rows), rows


@pytest.mark.parametrize('cfg', BUILDS)
def test_ignition_delay_matches_cantera(cfg):
    rows = measure(cfg, 'test_ignition', 'compare')
    assert len(rows) >= 12
    bad = [r for r in rows if not abs(r['error']) <= 5e-3 or not abs(r['T_end'] - r['T_ref']) < 0.5]
    assert not bad, bad


def test_shock_tube_ignition_within_factor_two():
    rows = measure('ref', 'test_ignition', 'shock_tube')
    assert all(0.5 <= r['ratio'] <= 2.0 for r in rows), rows


if __name__ == '__main__':
    for q in compare():
        print(q['case'], f"{q['delay']:.6e} {q['reference']:.6e} {100 * q['error']:+.4f} %",
              f"T {q['T_end']:.3f} {q['T_ref']:.3f}", q['steps'])
    for q in shock_tube():
        print(q)
    for q in skeletal():
        print(q)
