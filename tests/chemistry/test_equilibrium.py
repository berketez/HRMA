# tests/chemistry/test_equilibrium.py — denge: Cantera, kinetik limiti, RocketCEA.
"""K7: (p,h) ve (v,e) dengesi ⟷ Cantera ``equilibrate`` (T ≤ 0,1 K, mol kesri ≤ 1e-6).
K8: HRMA'nın kullandığı RocketCEA ile oda sıcaklığı ve c* — fark ölçülür ve
bileşenlerine ayrılır (yakıcı/yakıt giriş entalpisi, ısıl veri/tür kümesi).
"""
from __future__ import annotations

import pytest

from .common import BUILDS, RU, chemistry, mass_fractions, measure, volume_state, weights

#: (mekanizma, yakıt, yakıcı, O/F listesi)
MIXTURES = [
    ('h2o2_gri30', 'H2', 'O2', (3.0, 6.0, 8.0, 12.0)),
    ('ch4o2_gri30', 'CH4', 'O2', (2.5, 3.4, 4.0, 6.0)),
    ('cea_chon_nasa9', 'C4H6', 'N2O', (5.0, 7.0, 9.0, 12.0)),
    ('cea_chon_nasa9', 'CH4', 'O2', (2.5, 3.4, 4.0, 6.0)),
]


def _of(name, fuel, ox, of):
    from hrma.chemistry import load_mechanism
    import numpy as np
    names = [s['name'] for s in load_mechanism(name)['species']]
    Y = np.zeros(len(names))
    Y[names.index(fuel)] = 1 / (1 + of)
    Y[names.index(ox)] = of / (1 + of)
    return Y


def _equilibrate(gas, mode):
    """Cantera'nın iki bağımsız çözücüsünden yakınsayanı (öğe potansiyeli, olmazsa VCS)."""
    import cantera as ct
    start = gas.state
    for solver in ('element_potential', 'vcs', 'auto'):
        try:
            gas.state = start
            gas.equilibrate(mode, solver=solver, rtol=1e-11, max_steps=20000, max_iter=2000)
            return
        except ct.CanteraError:
            continue
    raise RuntimeError(f'Cantera dengesi yakınsamadı: {mode}')


def cantera_errors():
    import numpy as np

    from .cantera_bridge import cantera_solution
    rows = []
    for name, fuel, ox, ofs in MIXTURES:
        c, gas = chemistry(name), cantera_solution(name)
        W = weights(name)
        for of in ofs:
            for p in (1e5, 2e6, 2e7):
                Y = _of(name, fuel, ox, of)
                T0 = 700.0
                h = c.enthalpy(T0, Y)
                r = c.equilibrium('hp', h, p, Y)
                gas.TPY = 3000.0, p, Y
                gas.HP = h, p
                _equilibrate(gas, 'HP')
                X = r['Y'] / W
                X /= X.sum()
                rho, e = volume_state(c, T0, p / 8, Y)
                v = c.equilibrium('ev', e, rho, Y)
                g2T, g2X, g2p = gas.T, gas.X.copy(), None
                gas.TDY = 3000.0, rho, Y
                gas.UV = e, 1 / rho
                _equilibrate(gas, 'UV')
                Xv = v['Y'] / W
                Xv /= Xv.sum()
                g2p = gas.P
                rows.append([name, fuel, of, p, r['T'] - g2T, float(np.max(abs(X - g2X))),
                             v['T'] - gas.T, float(np.max(abs(Xv - gas.X))), v['p'] / g2p - 1,
                             r['T'], r['iterations'], v['iterations']])
    return rows


def kinetic_limit():
    """Uzun `advance` ⟷ (v,e) dengesi: iki yol aynı ısıl veriyi paylaşır, kodları ayrıdır."""
    import numpy as np
    rows = []
    for name, moles, T, p in (('h2o2_gri30', {'H2': 2, 'O2': 1}, 1500., 5e6),
                              ('ch4o2_gri30', {'CH4': 1, 'O2': 1.8}, 1800., 1e7),
                              ('n2o_c4h6_cr201543', {'C4H6': 1, 'N2O': 9}, 1800., 5e6),
                              ('rp1_wang2001', {'C12H24': 1, 'O2': 14}, 1800., 7e6)):
        c = chemistry(name)
        Y = mass_fractions(name, moles)
        rho, e = volume_state(c, T, p, Y)
        T1, Y1, rep = c.advance(rho, e, Y, T, 1.0)
        r = c.equilibrium('ev', e, rho, Y)
        rows.append([name, T1 - r['T'], float(np.max(abs(Y1 - r['Y']))), r['T'], rep['accepted']])
    return rows


def throat(c, state):
    """Denge (kaymalı) genişleme: izantropta kütle akısı tepesi → (c*, p_t)."""
    import math
    s, h0, pc, Y = state['s'], state['h'], state['p'], state['Y']

    def flux(p):
        r = c.equilibrium('sp', s, p, Y, T_guess=0.9 * state['T'])
        return r['rho'] * math.sqrt(max(2 * (h0 - r['h']), 0.0))
    lo, hi, g = 0.45 * pc, 0.70 * pc, (math.sqrt(5) - 1) / 2
    a, b = hi - g * (hi - lo), lo + g * (hi - lo)
    fa, fb = flux(a), flux(b)
    while hi - lo > 1e-7 * pc:
        if fa < fb:
            lo, a, fa = a, b, fb
            b = lo + g * (hi - lo)
            fb = flux(b)
        else:
            hi, b, fb = b, a, fa
            a = hi - g * (hi - lo)
            fa = flux(a)
    return pc / flux(0.5 * (lo + hi)), 0.5 * (lo + hi)


#: RocketCEA kart girdileri: giriş entalpileri thermo.inp'ten; HRMA hesabı aynı h'yi kullanır.
#: GH2/GOX/GCH4/N2O gaz, 298,15 K; HTPB kartı rocketcea.input_cards'tan okunur
#: (22 Ara 2026: C 7,3165 H 10,3360 O 0,1063, h = 1200 cal/mol).
CEA_CASES = [
    ('H2/O2', 'GH2', 'GOX', ('H2', 'O2'), (4.0, 6.0, 8.0), 'h2o2_gri30'),
    ('CH4/O2', 'GCH4', 'GOX', ('CH4', 'O2'), (2.8, 3.4, 4.0), 'ch4o2_gri30'),
    ('N2O/HTPB', 'HTPB', 'N2O', None, (5.0, 7.0, 9.0), None),
]


def _card(kind, name):
    from rocketcea import input_cards
    table = input_cards.fuelCards if kind == 'fuel' else input_cards.oxCards
    return table[name]


def rocketcea_comparison():
    from rocketcea.cea_obj import CEA_Obj

    from hrma.chemistry import load_mechanism
    rows = []
    for label, fuel, ox, pair, ofs, kinetic in CEA_CASES:
        cea = CEA_Obj(oxName=ox, fuelName=fuel)
        for pc in (20e5, 100e5):
            psia = pc / 6894.757293168
            for of in ofs:
                Tc = cea.get_Tcomb(Pc=psia, MR=of) / 1.8
                cstar = cea.get_Cstar(Pc=psia, MR=of) * 0.3048
                row = {'case': label, 'pc_bar': pc / 1e5, 'OF': of, 'T_cea': Tc, 'cstar_cea': cstar}
                for tag, name in (('nasa9', 'cea_chon_nasa9'), ('gri', kinetic)):
                    if name is None:
                        continue
                    c = chemistry(name)
                    names = [s['name'] for s in load_mechanism(name)['species']]
                    W = weights(name)
                    if pair:
                        Y = _of(name, pair[0], pair[1], of)
                        h = c.enthalpy(298.15, Y)
                    else:
                        Y, h = _htpb_n2o(c, names, W, of)
                    try:
                        r = c.equilibrium('hp', h, pc, Y)
                        cs, _ = throat(c, r)
                        row[tag] = [r['T'], cs, r['W']]
                    except RuntimeError as err:
                        row[tag] = type(err).__name__
                rows.append(row)
    return rows


def htpb_card():
    """RocketCEA'nın HTPB kartı: (atomlar, h [J/mol], metin)."""
    import re
    text = '\n'.join(_card('fuel', 'HTPB'))
    m = re.search(r'h,cal=\s*([-\d.]+)', text)
    atoms = {a.capitalize(): float(n) for a, n in re.findall(r'\b([CHONS])\s+(\d+\.?\d*)', text)}
    return atoms, float(m.group(1)) * 4.184, text


def _htpb_n2o(c, names, W, of):
    """HTPB öğelerini gaz türlerinin doğrusal birleşimiyle kur (C, H2, O2 biçimli); h kartın h'si."""
    import numpy as np
    atoms, h_mol, _ = htpb_card()
    M = {'C': 12.011, 'H': 1.008, 'O': 15.999, 'N': 14.007}
    m_fuel = sum(M[a] * n for a, n in atoms.items())             # g/mol
    moles = {'C': atoms.get('C', 0), 'H2': atoms.get('H', 0) / 2, 'O2': atoms.get('O', 0) / 2,
             'N2': atoms.get('N', 0) / 2}
    Y = np.zeros(len(names))
    for s, n in moles.items():
        Y[names.index(s)] = n * W[names.index(s)] / m_fuel / (1 + of)
    i = names.index('N2O')
    Y[i] = of / (1 + of)
    h = (h_mol / m_fuel * 1e3 + of * c.enthalpy_species(i, 298.15)) / (1 + of)
    return Y, h


@pytest.mark.parametrize('cfg', BUILDS)
def test_equilibrium_matches_cantera(cfg):
    rows = measure(cfg, 'test_equilibrium', 'cantera_errors')
    assert len(rows) == 48
    assert all(abs(r[4]) <= 0.1 and r[5] <= 1e-6 and abs(r[6]) <= 0.1 and r[7] <= 1e-6
               for r in rows), rows


@pytest.mark.parametrize('cfg', BUILDS)
def test_long_time_kinetics_reaches_equilibrium(cfg):
    for r in measure(cfg, 'test_equilibrium', 'kinetic_limit'):
        assert abs(r[1]) <= 1e-3 and r[2] <= 1e-6, r


def test_chamber_temperature_and_cstar_match_rocketcea():
    """NASA-9 veri kümesi RocketCEA ile aynı veriyi taşır: kalan fark tür kümesi ve
    RocketCEA'nın yuvarlamalarıdır (≤ %0,05). GRI ısıl verisi (NASA-7, 1993; p° = 1 atm)
    için sınır %0,5 (KABUL K8: üstü olsaydı neden ayrıştırılacaktı)."""
    rows = measure('ref', 'test_equilibrium', 'rocketcea_comparison')
    assert len(rows) == 18
    for r in rows:
        for tag, limit in (('nasa9', 5e-4), ('gri', 5e-3)):
            if tag not in r:
                continue
            T, cstar, _ = r[tag]
            assert abs(T / r['T_cea'] - 1) <= limit, r
            assert abs(cstar / r['cstar_cea'] - 1) <= limit, r


if __name__ == '__main__':
    q = cantera_errors()
    print('T', max(abs(r[4]) for r in q), max(abs(r[6]) for r in q), 'X', max(r[5] for r in q),
          max(r[7] for r in q), 'p', max(abs(r[8]) for r in q), 'yineleme', max(max(r[10:]) for r in q))
    for r in kinetic_limit():
        print(r)
    print(htpb_card(), RU)
    for r in rocketcea_comparison():
        print(r)
