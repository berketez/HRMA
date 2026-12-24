# tests/chemistry/test_advance.py — `advance`: son durum, öğe korunumu, mertebe.
"""K5 (öğe ≤ 1e-12), K6 (son durum ⟷ Cantera CVODE, rtol 1e-10), K11 (mertebe),
soğuk hücre kısayolunun doğruluğu ve sözleşme davranışı."""
from __future__ import annotations

import pytest

from .common import BUILDS, KINETIC, chemistry, mass_fractions, measure, volume_state

SEED = 311

#: (mekanizma, mol, T, p [bar], dt [s]) — tutuşma öncesi, sırası ve sonrası.
FINAL = [
    ('h2o2_gri30', {'H2': 2, 'O2': 1}, 1200, 20, 5.0e-5),
    ('h2o2_gri30', {'H2': 2, 'O2': 1}, 1200, 20, 6.1e-5),
    ('h2o2_gri30', {'H2': 2, 'O2': 1, 'H2O': 3, 'OH': 0.5}, 2800, 70, 1.0e-7),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 2}, 1500, 50, 1.2e-5),
    ('ch4o2_gri30', {'CH4': 1, 'O2': 1.5, 'CO2': 1, 'H2O': 1}, 2600, 100, 1.0e-7),
    ('n2o_c2h4_gri30', {'C2H4': 1, 'N2O': 6}, 1500, 30, 1.0e-4),
    ('n2o_c2h4_gri30', {'N2O': 1}, 1600, 30, 1.0e-4),
    ('n2o_c4h6_cr201543', {'C4H6': 1, 'N2O': 11}, 1500, 30, 1.0e-4),
]


def final_states():
    import cantera as ct
    import numpy as np

    from .cantera_bridge import cantera_solution
    out = []
    for name, moles, T, p, dt in FINAL:
        c = chemistry(name)
        Y = mass_fractions(name, moles)
        rho, e = volume_state(c, T, p * 1e5, Y)
        T1, Y1, rep = c.advance(rho, e, Y, float(T), dt)
        gas = cantera_solution(name)
        gas.TDY = T, rho, Y
        r = ct.IdealGasReactor(gas)
        net = ct.ReactorNet([r])
        net.rtol, net.atol = 1e-10, 1e-18
        net.advance(dt)
        ref = r.thermo.Y
        big = ref > 1e-3
        out.append({'case': [name, moles, T, p, dt], 'T': T1, 'T_ref': r.T,
                    'dT': abs(T1 / r.T - 1), 'dY': float(np.max(abs(Y1[big] / ref[big] - 1))),
                    'steps': rep['accepted'], 'rejected': rep['rejected'],
                    'drift': rep['element_drift'], 'zeroed': rep['zeroed']})
    return out


def conservation():
    """Rastgele bileşim, T, p ve 1e-9–1e-3 s adım; öğe ve enerji artığı, pozitiflik."""
    import numpy as np

    from hrma.chemistry import native_mechanism
    rng = np.random.default_rng(SEED)
    out = {}
    for name in KINETIC:
        c = chemistry(name)
        d = native_mechanism(name)
        A = np.array([[a / s['weight'] for a in s['atoms']] for s in d['species']])
        worst = {'element': 0.0, 'energy': 0.0, 'min_Y': 0.0, 'sum': 0.0, 'raw_drift': 0.0,
                 'cases': 0, 'finite': True, 'max_steps': 0}
        for _ in range(40):
            Y = rng.dirichlet(np.full(c.num_species, 0.15))
            Y[Y < 1e-12] = 0.0
            Y /= Y.sum()
            T, p = rng.uniform(700, 3300), 10 ** rng.uniform(5, 7.3)
            dt = 10 ** rng.uniform(-9, -3)
            rho, e = volume_state(c, T, p, Y)
            try:
                T1, Y1, rep = c.advance(rho, e, Y, T, dt)
            except RuntimeError as err:
                # Rastgele (radikalce zengin) bileşimin denge sıcaklığı 5000/6000 K veri
                # sınırını aşabilir; adlı istisna beklenen davranıştır ve sayılır.
                worst.setdefault('errors', []).append(type(err).__name__)
                continue
            b0, b1 = Y @ A, Y1 @ A
            ok = b0 > 0
            worst['element'] = max(worst['element'], float(np.max(abs(b1 - b0)[ok] / b0[ok])))
            e1 = c.enthalpy(T1, Y1) - c.gas_constant(Y1) * T1
            worst['energy'] = max(worst['energy'], abs(e1 - e) / (c.cp(T1, Y1) * T1))
            worst['min_Y'] = min(worst['min_Y'], float(Y1.min()))
            worst['sum'] = max(worst['sum'], abs(float(Y1.sum()) - 1))
            worst['raw_drift'] = max(worst['raw_drift'], rep['element_drift'])
            worst['max_steps'] = max(worst['max_steps'], rep['accepted'] + rep['rejected'])
            worst['finite'] = bool(worst['finite'] and np.isfinite(Y1).all() and np.isfinite(T1))
            worst['cases'] += 1
        out[name] = worst
    return out


def order():
    """Sabit adımla genel hata ⟷ h; başvuru çok sıkı toleranslı çözüm. Düzgün rejim:
    su buharının 2800 K, 1 bar'da ayrışmasının ilk 0,2 µs'si."""
    import numpy as np
    name = 'h2o2_gri30'
    T = 2800.0
    Y = mass_fractions(name, {'H2O': 1, 'H2': .3})
    c = chemistry(name, rtol=1e-12, atol=1e-20)
    rho, e = volume_state(c, T, 1e5, Y)
    t_end = 2e-7
    _, ref, _ = c.advance(rho, e, Y, T, t_end)
    errors, steps = [], [4, 8, 16, 32]
    for n in steps:
        f = chemistry(name, fixed_step=t_end / n)
        _, y, _ = f.advance(rho, e, Y, T, t_end)
        errors.append(float(np.max(abs(y - ref))))
    slopes = [float(np.log2(a / b)) for a, b in zip(errors, errors[1:])]
    return {'errors': errors, 'orders': slopes}


def order_conditions():
    """Başlıktaki KPP biçimli katsayılardan α, Γ, b; 4. mertebeye kadar 8 koşulun artığı
    (Hairer & Wanner II, Bölüm IV.7, Tablo 7.1) ve gömülü çözümün 3. mertebe koşulları."""
    import re

    import numpy as np

    from tests.cfd_native import NATIVE
    text = (NATIVE / 'src' / 'chem_integrator.hpp').read_text(encoding='utf-8')

    def array(name):
        body = re.search(rf'double {name}\[\d+\] = \{{(.*?)\}};', text, re.S).group(1)
        return [float(x) for x in body.replace('\n', ' ').split(',')]

    def lower(v):
        M, k = np.zeros((6, 6)), 0
        for i in range(1, 6):
            for j in range(i):
                M[i, j] = v[k]
                k += 1
        return M
    gamma = 0.25
    G = np.linalg.inv(np.eye(6) / gamma - lower(array('c')))
    alpha, m = lower(array('a')) @ G, np.array(array('m'))
    beta = alpha + G

    def residuals(b, order):
        a, bs = alpha.sum(1), beta.sum(1)
        r = [b.sum() - 1, b @ bs - 1 / 2, b @ a**2 - 1 / 3, b @ beta @ bs - 1 / 6]
        if order == 4:
            r += [b @ a**3 - 1 / 4, b @ (a * (alpha @ bs)) - 1 / 8, b @ beta @ a**2 - 1 / 12,
                  b @ beta @ beta @ bs - 1 / 24]
        return float(np.max(np.abs(r)))
    embedded = m.copy()
    embedded[5] -= 1.0                       # ŷ = y1 − K_6
    # Kararlılık işlevi R(∞) = 1 − b Γ^{-1} 1 (katı doğru ⇒ 0; burada β'nın son satırı b).
    return {'order4': residuals(m @ G, 4), 'embedded3': residuals(embedded @ G, 3),
            'stiffly_accurate': float(np.max(np.abs(beta[5] - m @ G)))}


def single_call():
    """Soğuk karışımdan TEK `advance` çağrısı, dt 1e-6–1 s: örtük adım tutuşmanın üstünden
    atlıyor mu (L-kararlı yöntemin bilinen tuzağı)? Başvuru CVODE, küçük ilk adım."""
    import cantera as ct

    from .cantera_bridge import cantera_solution
    out = []
    for name, moles in (('h2o2_gri30', {'H2': 2, 'O2': 1}), ('ch4o2_gri30', {'CH4': 1, 'O2': 2})):
        c = chemistry(name)
        for T in (750.0, 850.0, 950.0, 1100.0):
            for p in (1e5, 3e6):
                Y = mass_fractions(name, moles)
                rho, e = volume_state(c, T, p, Y)
                gas = cantera_solution(name)
                gas.TDY = T, rho, Y
                r = ct.IdealGasReactor(gas)
                net = ct.ReactorNet([r])
                net.rtol, net.atol, net.max_steps = 1e-9, 1e-18, 200000
                for dt in (1e-6, 1e-4, 1e-2, 1.0):
                    net.advance(dt)
                    T1, _, rep = c.advance(rho, e, Y, T, dt)
                    out.append([name, T, p, dt, T1 - r.T, r.T, rep['accepted']])
    return out


def loose_tolerance():
    """CFD kullanımı: gevşek tolerans + önceki adımın ipucu; gecikmenin iki katı 80 akış adımında.
    Ayrıca aşırı büyük ipucu (1000 s): hata denetimi adımı kendisi küçültmeli."""
    rows, hints = [], []
    for name, moles, T, p in (('h2o2_gri30', {'H2': 2, 'O2': 1}, 1100.0, 5e6),
                              ('ch4o2_gri30', {'CH4': 1, 'O2': 2}, 1400.0, 5e6),
                              ('n2o_c4h6_cr201543', {'C4H6': 1, 'N2O': 9}, 1500.0, 3e6),
                              ('rp1_wang2001', {'C12H24': 1, 'O2': 14}, 1200.0, 7e6)):
        strict, loose = chemistry(name), chemistry(name, rtol=1e-3, atol=1e-9)
        Y = mass_fractions(name, moles)
        rho, e = volume_state(strict, T, p, Y)
        tau = strict.ignition_delay(rho, e, Y, T, 0.1)['delay']
        a, b, Ta, Tb, hint = Y.copy(), Y.copy(), T, T, 0.0
        worst, steps, ignited = 0.0, 0, [None, None]
        for i in range(80):
            Ta, a, _ = strict.advance(rho, e, a, Ta, tau / 40)
            Tb, b, r = loose.advance(rho, e, b, Tb, tau / 40, hint)
            hint, steps = r['last_step'], steps + r['accepted'] + r['rejected']
            worst = max(worst, r['element_drift'])
            for k, x in enumerate((Ta, Tb)):
                if ignited[k] is None and x > 2500.0:
                    ignited[k] = i
        rows.append([name, abs(Ta - Tb), ignited[0], ignited[1], steps / 80, worst])
        for dt in (1e-7, 1e-5, 1e-3):
            hints.append(abs(loose.advance(rho, e, Y, T, dt)[0]
                             - loose.advance(rho, e, Y, T, dt, 1e3)[0]))
    return {'rows': rows, 'hint': max(hints)}


def cold_shortcut():
    """Kısayollu ve kısayolsuz çözüm farkı, toleransla; kısayolun gerçekten kullanıldığı koşullar."""
    import numpy as np
    rows = []
    for name, moles in (('h2o2_gri30', {'H2': 2, 'O2': 1}), ('ch4o2_gri30', {'CH4': 1, 'O2': 2}),
                        ('n2o_c2h4_gri30', {'C2H4': 1, 'N2O': 6})):
        a, b = chemistry(name), chemistry(name, cold_shortcut=False)
        for T in (300.0, 500.0, 700.0, 900.0, 1100.0, 1300.0):
            for dt in (1e-8, 1e-6, 1e-4):
                Y = mass_fractions(name, moles)
                rho, e = volume_state(a, T, 3e6, Y)
                Ta, ya, ra = a.advance(rho, e, Y, T, dt)
                Tb, yb, _ = b.advance(rho, e, Y, T, dt)
                rows.append([name, T, dt, ra['shortcut'], abs(Ta - Tb),
                             float(np.max(abs(ya - yb) / (1e-13 + 1e-6 * abs(yb))))])
    return rows


@pytest.mark.parametrize('cfg', BUILDS)
def test_final_state_matches_cvode(cfg):
    rows = measure(cfg, 'test_advance', 'final_states')
    assert len(rows) >= 6
    assert all(r['dT'] <= 1e-4 and r['dY'] <= 1e-3 for r in rows), rows


@pytest.mark.parametrize('cfg', BUILDS)
def test_elements_energy_and_positivity(cfg):
    rows = measure(cfg, 'test_advance', 'conservation')
    for name, r in rows.items():
        assert r['finite'] and r['cases'] >= 25, (name, r)
        assert r['element'] <= 1e-12 and r['energy'] <= 1e-12 and r['sum'] <= 1e-12, (name, r)
        assert r['min_Y'] >= 0.0, (name, r)


@pytest.mark.parametrize('cfg', ('ref', 'debug'))
def test_rodas4_order(cfg):
    r = measure(cfg, 'test_advance', 'order')
    assert min(r['orders']) >= 3.7, r


def test_rodas4_coefficients_satisfy_order_conditions():
    r = order_conditions()
    assert max(r.values()) <= 1e-12, r


@pytest.mark.parametrize('cfg', ('ref', 'fast'))
def test_single_large_step_does_not_jump_over_ignition(cfg):
    rows = measure(cfg, 'test_advance', 'single_call')
    assert max(abs(r[4]) for r in rows) <= 0.01, rows
    assert sum(r[5] > 3000 for r in rows) >= 4 and sum(r[5] < 1000 for r in rows) >= 4


@pytest.mark.parametrize('cfg', BUILDS)
def test_loose_tolerance_and_step_hint_keep_ignition_time(cfg):
    r = measure(cfg, 'test_advance', 'loose_tolerance')
    assert r['hint'] <= 1.0, r
    for name, dT, i0, i1, steps, drift in r['rows']:
        assert dT <= 0.5 and i0 is not None and abs(i0 - i1) <= 1 and drift <= 1e-12, r


@pytest.mark.parametrize('cfg', ('ref', 'fast'))
def test_cold_cell_shortcut_is_within_tolerance(cfg):
    rows = measure(cfg, 'test_advance', 'cold_shortcut')
    assert any(r[3] for r in rows) and not all(r[3] for r in rows)
    assert all(r[4] <= 1e-6 and r[5] <= 1.0 for r in rows if r[3]), rows


if __name__ == '__main__':
    for q in final_states():
        print(q)
    for k, v in conservation().items():
        print(k, v)
    print(order())
    print(order_conditions())
    print(loose_tolerance())
    print(max(abs(r[4]) for r in single_call()))
    for q in cold_shortcut():
        print(q)
