"""N₂O tankı → hat → enjektör → oda bağlaşımı (kendinden basınçlı hibrit).

``nitrous_tank_nonequilibrium`` tank hâlini verir; bu modül o hâlden enjektör
debisini, oda basıncı geri beslemesini, port gerilemesini ve itkiyi çözer.

ENJEKTÖR DEBİSİ
---------------
``injector_design`` işlevleriyle aynı modeller, iki farkla:

1. BOĞULMA. Ürünün ``nhne_mass_flow``'u boğulmadan sonra da arka basınçla
   artar (SPI payı gerçek P₂ ile hesaplanır); ölçülen platonun %10–32 üstünde
   kaldığı ``v32/sivi-hat`` dalında ölçüldü (``oneri_nhne.patch``). Burada
   SPI payı ve κ, HEM'in çözüldüğü istasyonda (boğulma basıncı) alınır.
2. GİRİŞ HÂLİ tankın kendi hâlidir (kızgın sıvı dahil; h₁, s₁ hâl
   denkleminden), doyma sıcaklığından yeniden kurulmaz.

HEM: G = max ρ₂√(2(h₁ − h₂)), s₂ = s₁ (homojen denge). SPI: √(2ρ₁(P₁ − P₂)).
NHNE: G = (κ G_SPI + G_HEM)/(1 + κ), κ = √((P₁ − P₂)/(P_v − P₂)) — Dyer ve
ark., AIAA 2007-5702 (bağıntı Szymborski & Kardaş 2022 Eş. 20–23'te okundu).
"Omega" üst sınırı ayrı yazılmadı: HEM'in kendisi (aynı varsayımın hâl
denklemli tam çözümü) alt sınır, SPI üst sınırdır; ikisi de yayımlanır.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, Optional

import numpy as np

from hrma.analysis.nitrous_tank_nonequilibrium import (
    FLUID, G0, EvaporationClosure, NonequilibriumN2OTank, TankOutlet,
    TankStateError, _CP, pressure_dip)
from hrma.analysis.tank_blowdown import N2O_P_TRIPLE
from hrma.constants import P_SEA_LEVEL_PA

#: HEM taramasının alt basınç oranı. Doymuş N₂O'da boğulma oranı 0,6–0,9
#: arasıdır; buharda ~0,55. 0,25 güvenli alt uçtur (test: kök içeridedir).
_HEM_MIN_RATIO = 0.25


class SaturationTable:
    """Doyma özelliklerinin ln P üzerinde kübik eğrisi (CoolProp'tan, hız için).

    Doğrudan CoolProp ile en büyük bağıl fark testte ölçülür."""
    _cache: Optional['SaturationTable'] = None

    def __init__(self, n=1200):
        from scipy.interpolate import CubicSpline
        st = _CP.AbstractState('HEOS', FLUID)
        self.p_min = 1.02 * N2O_P_TRIPLE
        self.p_max = 0.995 * st.p_critical()
        # kritik noktaya doğru sıklaşan ızgara
        z = np.linspace(0.0, 1.0, n)
        x0, x1 = math.log(self.p_min), math.log(self.p_max)
        lp = x0 + (x1 - x0) * (1.0 - (1.0 - z) ** 2)
        rows = []
        for v in lp:
            st.update(_CP.PQ_INPUTS, math.exp(v), 0.0)
            k = st.saturated_liquid_keyed_output
            g = st.saturated_vapor_keyed_output
            rows.append((st.T(), k(_CP.iDmass), g(_CP.iDmass), k(_CP.iHmass),
                         g(_CP.iHmass), k(_CP.iSmass), g(_CP.iSmass)))
        self._f = CubicSpline(lp, np.array(rows))

    @classmethod
    def shared(cls):
        if cls._cache is None:
            cls._cache = cls()
        return cls._cache

    def __call__(self, p):
        """→ T, ρ_l, ρ_v, h_l, h_v, s_l, s_v (dizi ya da sayı)."""
        q = np.clip(p, self.p_min, self.p_max)
        return np.moveaxis(self._f(np.log(q)), -1, 0)


def _isentropic_flux(h1, s1, p):
    """Homojen denge akısı G(P) ve kalite; kızgın bölgede c_p ≈ sabit uzatma."""
    T, rl, rv, hl, hv, sl, sv = SaturationTable.shared()(p)
    x = (s1 - sl) / (sv - sl)
    xc = np.clip(x, 0.0, 1.0)
    h2 = hl + xc * (hv - hl)
    rho = 1.0 / ((1.0 - xc) / rl + xc / rv)
    over = x > 1.0
    if np.any(over):
        # doymuş buharın izentropik genleşmesi ıslaktır (ds_v/dP < 0);
        # kızgın dal yalnız hafif kızgın girişte görülür. c_p: doyma
        # noktasındaki değer (CoolProp), T-farkı küçük olduğu için sabit.
        cp = _vapour_cp(p)
        dT = T * (np.exp(np.clip((s1 - sv) / cp, 0.0, 1.0)) - 1.0)
        h2 = np.where(over, hv + cp * dT, h2)
        rho = np.where(over, rv * T / (T + dT), rho)
    return rho * np.sqrt(2.0 * np.maximum(h1 - h2, 0.0)), xc


_CPV = {}


def _vapour_cp(p):
    if 'f' not in _CPV:
        st = _CP.AbstractState('HEOS', FLUID)
        t = SaturationTable.shared()
        lp = np.linspace(math.log(t.p_min), math.log(t.p_max), 400)
        c = []
        for v in lp:
            st.update(_CP.PQ_INPUTS, math.exp(v), 1.0)
            c.append(st.saturated_vapor_keyed_output(_CP.iCpmass))
        _CPV['f'] = (lp, np.array(c))
    lp, c = _CPV['f']
    return np.interp(np.log(np.maximum(p, 1.0)), lp, c)


def homogeneous_equilibrium_flux(h1, s1, p1, p2) -> Dict[str, float]:
    """HEM kütle akısı [kg/(m²·s)] ve boğulma istasyonu.

    Boğulma basıncı P₂'den BAĞIMSIZ aranır; P₂ onun altındaysa debi aynıdır."""
    lo = max(_HEM_MIN_RATIO * p1, SaturationTable.shared().p_min)
    hi = p1 * (1.0 - 1e-9)
    if lo >= hi:
        return {'G': 0.0, 'choked': False, 'p_station_pa': p2, 'quality': 0.0}
    a, b = lo, hi
    for n in (40, 12, 12, 12):
        P = np.linspace(a, b, n)
        G, _ = _isentropic_flux(h1, s1, P)
        i = int(np.argmax(G))
        a, b = P[max(i - 1, 0)], P[min(i + 1, n - 1)]
    pc = float(P[i])
    if p2 >= pc:
        G2, x2 = _isentropic_flux(h1, s1, np.array([p2]))
        return {'G': float(G2[0]), 'choked': False, 'p_station_pa': float(p2),
                'quality': float(x2[0])}
    Gc, xc = _isentropic_flux(h1, s1, np.array([pc]))
    return {'G': float(Gc[0]), 'choked': True, 'p_station_pa': pc,
            'quality': float(xc[0])}


def liquid_injector_flux(rho1, h1, s1, p1, p2, pv, model='nhne'):
    """Sıvı girişli enjektörün kütle akısı (C_d = 1).

    pv: girişteki sıvının kendi doyma basıncı P_sat(T₁). Kızgın sıvıda
    pv > p1'dir; κ < 1 olur ve debi HEM'e yaklaşır.
    → {'G','G_spi','G_hem','kappa','choked','p_station_pa'}"""
    if p2 >= p1:
        return {'G': 0.0, 'G_spi': 0.0, 'G_hem': 0.0, 'kappa': None,
                'choked': False, 'p_station_pa': float(p2)}
    spi = math.sqrt(2.0 * rho1 * (p1 - p2))
    if model == 'spi':
        return {'G': spi, 'G_spi': spi, 'G_hem': None, 'kappa': None,
                'choked': False, 'p_station_pa': float(p2)}
    if p2 >= pv:   # hiçbir istasyonda buharlaşma yok
        return {'G': spi, 'G_spi': spi, 'G_hem': spi, 'kappa': math.inf,
                'choked': False, 'p_station_pa': float(p2)}
    # Aşırı soğutulmuş girişte flaşlama P_v'de başlar: tarama oradan aşağı.
    hem = homogeneous_equilibrium_flux(h1, s1, min(p1, pv), p2)
    ps = hem['p_station_pa'] if hem['choked'] else p2
    if model == 'hem':
        g = hem['G']
        kap = None
    else:
        kap = math.sqrt((p1 - ps) / max(pv - ps, 1e-9))
        g = (kap * math.sqrt(2.0 * rho1 * (p1 - ps)) + hem['G']) / (1.0 + kap)
    return {'G': g, 'G_spi': spi, 'G_hem': hem['G'], 'kappa': kap,
            'choked': hem['choked'], 'p_station_pa': float(ps)}


@dataclass(frozen=True)
class InjectorFeed:
    """Hat + enjektör.

    cda_m2: C_d·A. line_resistance_1_m4: ΔP_hat = R ṁ²/(2ρ), yani R = ΣK/A²
    [1/m⁴]. liquid_head_m: tank tabanı ile enjektör arasındaki yükseklik.
    vapour_cda_m2: buhar akışındaki C_d·A (verilmezse sıvıyla aynı; keskin
    delikte buhar C_d'si daha yüksek olabilir, uyarı olarak yazılır).
    """
    cda_m2: float
    model: str = 'nhne'
    line_resistance_1_m4: float = 0.0
    liquid_head_m: float = 0.0
    vapour_cda_m2: Optional[float] = None
    axial_acceleration_m_s2: float = G0

    def __post_init__(self):
        if self.model not in ('nhne', 'hem', 'spi'):
            raise ValueError(f'unknown injector model {self.model!r}')
        if not (math.isfinite(self.cda_m2) and self.cda_m2 > 0.0):
            raise ValueError('cda_m2 must be positive')
        if self.line_resistance_1_m4 < 0.0:
            raise ValueError('line_resistance_1_m4 cannot be negative')

    def flow(self, state, p2, psat_of_t) -> Dict[str, float]:
        """Tank hâlinden debi. psat_of_t(T) → doyma basıncı [Pa]."""
        P = state['P']
        if state['phase'] != 'liquid' or state['m_l'] <= 0.0:
            cda = self.vapour_cda_m2 or self.cda_m2
            vf = state.get('vapour_flux')   # basınçlandırma gazlı karışım
            f = lambda p1: ((vf(p1, p2) if vf else
                             homogeneous_equilibrium_flux(
                state['h_v'], state['s_v'], p1, p2))) if p1 > p2 else {
                    'G': 0.0, 'choked': False, 'p_station_pa': p2,
                    'quality': 1.0}
            r = f(P)
            r['mdot'] = cda * r['G']
            if self.line_resistance_1_m4 > 0.0 and r['mdot'] > 0.0:
                md, _ = self._line(P, state['rho_v'], cda,
                                   lambda p1: f(p1)['G'], r['mdot'], p2)
                r['mdot'] = md
            r.update(G_spi=None, G_hem=r['G'], kappa=None)
            return r
        x = state.get('x_out', 0.0)
        if x > 0.0:
            two = (self._separated if state.get('vapour_flux')
                   else self._two_phase)
            return two(state, p2, psat_of_t, x)
        rho = state.get('rho_out', state['rho_l'])
        T1 = state.get('T_out', state['T_l'])
        h1, s_1 = state.get('h_out', state['h_l']), state.get('s_out',
                                                              state['s_l'])
        p_in = P + rho * self.axial_acceleration_m_s2 * self.liquid_head_m
        pv = psat_of_t(T1)

        def g(p1):
            # sıvı hatta sürtünme izentalpiktir; sıkıştırılamaz sıvıda
            # h sabit → s artışı (P_in − p1)/(ρT)
            s1 = s_1 + (P - p1) / (rho * T1)
            return liquid_injector_flux(rho, h1, s1, p1, p2, pv,
                                        self.model)
        r = g(p_in)
        r['mdot'] = self.cda_m2 * r['G']
        if self.line_resistance_1_m4 > 0.0 and r['mdot'] > 0.0:
            md, p1 = self._line(p_in, rho, self.cda_m2, lambda p: g(p)['G'],
                                r['mdot'], p2)
            r = g(p1)
            r['mdot'] = md
        return r

    def _separated(self, state, p2, psat_of_t, x):
        """Basınçlandırma gazlı tankta ağızdaki iki fazlı akış.

        Ayrık fazlar: sıvı kendi NHNE akısıyla, gaz–buhar karışımı kendi
        boğulmuş akısıyla akar ve alanı debilerine göre bölüşür:
        1/ṁ = (1 − x)/ṁ_sıvı + x/ṁ_gaz. Homojen karışım varsayımı burada
        kullanılmaz (üç bileşenli denge çözümü gerekir). KABUL; iki uç tek
        fazlı akışların kendisidir."""
        liq = self.flow({**state, 'x_out': 0.0}, p2, psat_of_t)
        gas = self.flow({**state, 'x_out': 0.0, 'phase': 'vapour',
                         'rho_v': state['rho_v']
                         + state['m_g'] / state['V_v']}, p2, psat_of_t)
        if liq['mdot'] <= 0.0 or gas['mdot'] <= 0.0:
            return {**liq, 'mdot': 0.0, 'G': 0.0}
        md = 1.0 / ((1.0 - x) / liq['mdot'] + x / gas['mdot'])
        return {**liq, 'mdot': md, 'G': md / self.cda_m2}

    def _two_phase(self, state, p2, psat_of_t, x):
        """Gaz emme altında sıvı–buhar karışımı.

        HEM: karışımın h ve s'siyle. SPI payı homojen karışım yoğunluğuyla;
        denge dışı ağırlık κ, sıvı payıyla (1 − x) küçültülür: x → 0'da NHNE
        sıvı debisi, x → 1'de saf buharın HEM debisi (aradeğer KABUL)."""
        P = state['P']
        hl, sl = state.get('h_out', state['h_l']), state.get('s_out',
                                                             state['s_l'])
        rl = state.get('rho_out', state['rho_l'])
        h1 = (1.0 - x) * hl + x * state['h_v']
        s1 = (1.0 - x) * sl + x * state['s_v']
        rho = 1.0 / ((1.0 - x) / rl + x / state['rho_v'])
        pv = psat_of_t(state.get('T_out', state['T_l']))
        cda = self.cda_m2
        if self.vapour_cda_m2:   # C_dA hacim payıyla sıvıdan buhara geçer
            a = x * rho / state['rho_v']
            cda += a * (self.vapour_cda_m2 - cda)
        p_in = P + rho * self.axial_acceleration_m_s2 * self.liquid_head_m

        def g(p1):
            if p1 <= p2:
                return {'G': 0.0, 'G_spi': 0.0, 'G_hem': 0.0, 'kappa': None,
                        'choked': False, 'p_station_pa': float(p2)}
            sp = s1 + (P - p1) / (rho * state['T_l'])
            hem = homogeneous_equilibrium_flux(h1, sp, p1, p2)
            ps = hem['p_station_pa'] if hem['choked'] else p2
            # tek faz yasası boğulmaz: SPI modelinde ΔP geri basınca kadar
            spi = math.sqrt(2.0 * rho * (
                p1 - (p2 if self.model == 'spi' else ps)))
            if self.model == 'hem':
                k, G = None, hem['G']
            elif self.model == 'spi':
                k, G = None, (1.0 - x) * spi + x * hem['G']
            else:
                k = (1.0 - x) * math.sqrt(
                    (p1 - ps) / max(max(pv, ps) - ps, 1e-9)) \
                    if pv > ps else (1.0 - x) * 1e6
                G = (k * spi + hem['G']) / (1.0 + k)
            return {'G': G, 'G_spi': spi, 'G_hem': hem['G'], 'kappa': k,
                    'choked': hem['choked'], 'p_station_pa': float(ps)}
        r = g(p_in)
        r['mdot'] = cda * r['G']
        if self.line_resistance_1_m4 > 0.0 and r['mdot'] > 0.0:
            md, p1 = self._line(p_in, rho, cda, lambda p: g(p)['G'],
                                r['mdot'], p2)
            r = g(p1)
            r['mdot'] = md
        return r

    def _line(self, p_in, rho, cda, G, md_max, p2):
        from scipy.optimize import brentq
        R = self.line_resistance_1_m4

        def res(p1):
            return cda * G(p1) - math.sqrt(max(2.0 * rho * (p_in - p1) / R, 0))
        p1 = brentq(res, p2, p_in, xtol=1.0, rtol=1e-12)
        return cda * G(p1), p1


def gas_pull_through_height_m(volume_flow_m3_s, rho_l, rho_g,
                              acceleration_m_s2=G0):
    """Gaz emme (hüni) başlangıç yüksekliği — Lubin & Springer (J. Fluid
    Mech. 29:385, 1967): H_c = 0,69·[Q²ρ_l/(g(ρ_l − ρ_g))]^(1/5).

    Durgun başlangıç, düz dip, NOKTA çıkış. Tam metne ulaşılamadı; katsayı
    ``sivi_tank`` kulvarında türetimle denetlendi ve H_c/d < 2 iken kalan
    sıvıyı %16–18 fazla verdiği ölçüldü."""
    return 0.69 * (volume_flow_m3_s ** 2 * rho_l
                   / (acceleration_m_s2 * (rho_l - rho_g))) ** 0.2


def residual_liquid_from_pull_through(volume_flow_m3_s, rho_l, rho_g,
                                      inner_diameter_m, acceleration_m_s2=G0):
    """Düz dipli tankta gaz emme başladığında kalan sıvı [kg]."""
    h = gas_pull_through_height_m(volume_flow_m3_s, rho_l, rho_g,
                                  acceleration_m_s2)
    return {'height_m': h,
            'mass_kg': rho_l * h * math.pi / 4.0 * inner_diameter_m ** 2}


# --- Oda --------------------------------------------------------------------

@dataclass(frozen=True)
class HybridChamber:
    """Dairesel (eş) portlu hibrit oda (motorun kendi yasalarıyla).

    c_star(of) → m/s; thrust_coefficient(pc_pa) → C_F;
    regression: ṙ = a·G_ox^n [m/s], a SI (G kg/m²s).
    volume_m3 ve gas_rt_j_kg (R·T_c) oda dolum zamanını verir.
    """
    throat_area_m2: float
    a: float
    n: float
    fuel_density_kg_m3: float
    grain_length_m: float
    port_diameter_m: float
    max_port_diameter_m: float
    volume_m3: float
    gas_rt_j_kg: float
    c_star: Callable[[float], float]
    thrust_coefficient: Callable[[float], float]
    ambient_pa: float = P_SEA_LEVEL_PA
    port_count: int = 1

    def fuel_flow(self, mdot_ox, D):
        if mdot_ox <= 0.0 or D >= self.max_port_diameter_m:
            return 0.0, 0.0
        N = self.port_count
        r = self.a * (mdot_ox / (N * math.pi / 4.0 * D * D)) ** self.n
        return N * self.fuel_density_kg_m3 * math.pi * D \
            * self.grain_length_m * r, r


def simulate_motor(tank: NonequilibriumN2OTank, feed: InjectorFeed,
                   chamber: HybridChamber, t_end_s, *,
                   initial_chamber_pressure_pa=None, min_chamber_ratio=1.2,
                   vapour_tail=True, rtol=1e-8, output_dt_s=0.02) -> Dict:
    """Tank + enjektör + oda. Oda: dPc/dt = (ṁ_ox + ṁ_f − Pc A_t/c*)·RT/V.

    Koşu; süre dolunca, tank oda basıncına inince ya da oda ortam basıncının
    ``min_chamber_ratio`` katına düşünce (boğaz artık boğulmaz) ya da yakıt
    et kalınlığı bitince durur.
    """
    psat = _psat_function(tank)

    def flows(s, e):
        r = feed.flow(s, max(e[0], chamber.ambient_pa), psat)
        mf, _ = chamber.fuel_flow(r['mdot'], e[1])
        return r['mdot'], mf

    def outflow(t, s, e):
        return feed.flow(s, max(e[0], chamber.ambient_pa), psat)['mdot']

    def extra(t, s, e, md):
        pc, D = e[0], e[1]
        mf, r = chamber.fuel_flow(md, D)
        cs = chamber.c_star(md / mf) if mf > 0.0 else chamber.c_star(math.inf)
        out = pc * chamber.throat_area_m2 / cs
        thrust = max(chamber.thrust_coefficient(pc), 0.0) * pc \
            * chamber.throat_area_m2
        return np.array([(md + mf - out) * chamber.gas_rt_j_kg
                         / chamber.volume_m3, 2.0 * r, mf, thrust])

    s0 = tank.node_states(tank.y0)
    s0['phase'] = 'liquid'
    pc0 = initial_chamber_pressure_pa
    if pc0 is None:   # yarı kararlı başlangıç (ateşleme geçişi modellenmez)
        from scipy.optimize import brentq

        def g(pc):
            md, mf = flows(s0, (pc, chamber.port_diameter_m))
            return pc - (md + mf) * chamber.c_star(
                md / mf if mf else math.inf) / chamber.throat_area_m2
        pc0 = brentq(g, chamber.ambient_pa, s0['P'] * (1 - 1e-9), xtol=1.0)

    def ev(t, z):
        n = len(z) - 4
        return z[n] - min_chamber_ratio * chamber.ambient_pa
    ev.terminal, ev.direction = True, -1

    def ev_web(t, z):   # yakıt bitti: yanma yok, bu modelin sonu
        return chamber.max_port_diameter_m * (1.0 - 1e-9) - z[len(z) - 3]
    ev_web.terminal, ev_web.direction = True, -1
    r = tank.simulate(outflow, t_end_s,
                      extra0=(pc0, chamber.port_diameter_m, 0.0, 0.0),
                      extra_rhs=extra, vapour_tail=vapour_tail, rtol=rtol,
                      output_dt_s=output_dt_s, stop_events=(ev, ev_web))
    x = r.pop('extra')
    if r['end_event'] == 'stop_event':
        r['end_event'] = ('fuel_web_burnout' if x[-1, 1] >=
                          chamber.max_port_diameter_m * (1.0 - 1e-6)
                          else 'chamber_near_ambient')
    At = chamber.throat_area_m2
    r['chamber_pressure_pa'] = x[:, 0].tolist()
    r['port_diameter_m'] = x[:, 1].tolist()
    r['mdot_fuel_kg_s'] = [chamber.fuel_flow(m, D)[0] for m, D in
                           zip(r['mdot_kg_s'], x[:, 1])]
    r['thrust_n'] = [max(chamber.thrust_coefficient(p), 0.0) * p * At
                     for p in x[:, 0]]
    r['fuel_consumed_kg'] = float(x[-1, 2])
    r['total_impulse_n_s'] = float(x[-1, 3])
    t = np.array(r['time_s'])
    liq = r['liquid_exhausted_s']
    r['impulse_liquid_phase_n_s'] = (
        float(np.interp(liq, t, x[:, 3])) if liq is not None else None)
    r['source'] = 'hrma/analysis/nitrous_feed_coupling.py'
    r['injector_model'] = feed.model
    return r


def _psat_function(tank):
    """P_sat(T) — tankın kendi hâl denkleminden (belleğe alınmış ters eğri)."""
    from scipy.interpolate import CubicSpline
    st = tank.eos.sat
    T = np.linspace(183.0, 309.4, 600)
    p = []
    for v in T:
        st.update(_CP.QT_INPUTS, 0.0, v)
        p.append(math.log(st.p()))
    f = CubicSpline(T, p)

    def psat(t):
        if not 183.0 <= t <= 309.4:
            raise TankStateError(f'{t:.2f} K: no N2O saturation pressure')
        return math.exp(float(f(t)))
    return psat


def simulate_cold_flow(tank: NonequilibriumN2OTank, feed: InjectorFeed,
                       t_end_s, back_pressure_pa=P_SEA_LEVEL_PA, **kw) -> Dict:
    """Soğuk akış: arka basınç sabit ya da zamanın işlevi."""
    bp = back_pressure_pa if callable(back_pressure_pa) else (
        lambda t: back_pressure_pa)
    psat = _psat_function(tank)
    return tank.simulate(lambda t, s, e: feed.flow(s, bp(t), psat)['mdot'],
                         t_end_s, back_pressure_pa=bp, **kw)


# --- Ürün motoruna bağlantı -------------------------------------------------

#: Kabarcık yoğunluğu [1/m³]: Zilliac–Karabeyoglu deneyi 2'ye oturtuldu
#: (MAE 0,1035 MPa); 1 ve 3 numaralı deneylerde kör sınandı. Ayrıntı:
#: docs/scofield/raw/OH/V310/n2o-tanki/dogrulama.json.
BUBBLE_NUMBER_CALIBRATED_PER_M3 = 9.1e7
#: Yüzey kapanışının (Zilliac–Karabeyoglu) çarpanı E: aynı deneye (2) aynı
#: yöntemle oturtuldu (MAE 0,1003 MPa). Kör deneylerin çukurunu kabarcık
#: kapanışından iyi verir (1: −%24 ⟷ −%28; 3: +%8 ⟷ +%22; Zimmerman: +%30 ⟷
#: +%75), ama Zimmerman'da D1 ve D2 iki kapanışta da tutmaz; önceden yazılan
#: kural gereği varsayılan değişmedi (n2o-onarim/yuzey.json).
SURFACE_ENHANCEMENT_CALIBRATED = 1163.0
#: Basınç eğrisi kırıldığında tankta kalan sıvının ilk sıvıya oranı: ölçülen
#: en küçük ve en büyük (deney 1: 0,076; deney 2 ve 3: 0,213 ve 0,212;
#: n2o-tanki/kalan_sivi.json). Yayımlanan bandın iki ucudur (Berke'nin
#: 22 Aralık 2026 kararı). 23 Aralık bulgusu: alt uç dipten çıkışla uyumlu
#: ve bu sıvı buharla birlikte sonradan çıkar; üst uç, ağzı dipten ~0,14 m
#: yukarıda bir tankla uyumlu ve sıvı tankta kalır (n2o-onarim/cikis.json).
RESIDUAL_LIQUID_FRACTION_MEASURED = (0.076, 0.213)
#: İlk itki kaybının ölçüldüğü pencere [s] (basınç çukuru ve toparlanması).
EARLY_WINDOW_S = 3.0


def bubble_number_per_m3(inner_diameter_m, basis='volume'):
    """Kabarcık yoğunluğu [1/m³]; ``volume``: sabit, ``wall``: ∝ 1/D.

    ``wall``: kabarcıklar tank duvarında çekirdekleşiyorsa sayı duvar alanı
    / hacim ile (4/D) ölçeklenir; başvuru ayar deneyinin çapı (0,19 m,
    KABUL). Küçük tankta (25 ve 40 mm) çukuru iyileştirir ama önceden yazılan
    kör sınavı geçmedi (n2o-onarim/kor.json): varsayılan ``volume``dur."""
    if basis == 'volume':
        return BUBBLE_NUMBER_CALIBRATED_PER_M3
    if basis != 'wall':
        raise ValueError(f'unknown bubble number basis {basis!r}')
    if not inner_diameter_m > 0.0:
        raise ValueError('inner_diameter_m must be positive')
    return BUBBLE_NUMBER_CALIBRATED_PER_M3 * _CALIBRATION_TANK_DIAMETER_M \
        / inner_diameter_m


#: Ayar deneyinin (Zilliac–Karabeyoglu, V = 0,0354 m³) tank çapı: KABUL,
#: okunan kaynaklarda yazmıyor.
_CALIBRATION_TANK_DIAMETER_M = 0.19


def nonequilibrium_tank_block(ballistics, initial_temperature_k, *,
                              residual_fraction=None,
                              bubble_number_per_m3=None, tank_ld_ratio=None,
                              outlet_height_m=0.0,
                              tank_orientation='vertical',
                              liquid_stratification_k=0.0,
                              evaporation='bubble',
                              comparison=True, max_samples=400) -> Dict:
    """Ürünün ``TransientBallistics`` nesnesinden denge dışı DANIŞMA bloğu.

    ``ballistics``: ``feed_mode='blowdown'`` ile KURULMUŞ nesne (çözülmüş
    olabilir; tankına dokunulmaz, yalnız hacmi okunur).
    ``initial_temperature_k``: ateşleme anındaki tank sıcaklığı. Motorun
    c*(O/F), C_F, gerileme ve web sınırı olduğu gibi kullanılır; değişen
    yalnız tank ve enjektördür. Enjektör C_dA'sı, tasarım noktasında tasarım
    debisini NHNE ile verecek değerdir (ürün aynı kuralı SPI ile uygular).

    ``residual_fraction`` None: çıkış ağzı modeli (``outlet_height_m``,
    ``tank_orientation``) kalan sıvıyı ÖNGÖRÜR. Sayı verilirse o oran kabul
    edilir ve ağız modeli kullanılmaz.
    ``evaporation``: ``bubble`` (varsayılan) | ``surface``; ikisi de aynı tek
    deneye oturtulmuş birer sayı taşır.
    ``comparison``: denge koşusu (ilk 3 s'nin itki kaybı) ve ölçülen kalan
    sıvı bandının iki ucu da koşulur; üç ek koşudur.
    """
    from hrma.analysis.transient_ballistics import web_limit
    from hrma.engines.hybrid_rocket_engine import OX_TANK_LD_RATIO
    tb, e = ballistics, ballistics.e
    base = {'source': 'hrma/analysis/nitrous_feed_coupling.py',
            'role': 'advisory', 'warnings': []}

    def refuse(why):
        return {**base, 'status': 'not_evaluated', 'basis': why}
    if getattr(tb, 'tank', None) is None:
        return refuse('no self-pressurised N2O tank in this run')
    if getattr(e, 'flux_mode', 'ox') != 'ox':
        return refuse('the regression law of this run uses the total flux; '
                      'the coupling supports the oxidiser-flux law only')
    if tb.erosion is not None:
        return refuse('throat erosion is active; the coupling keeps the '
                      'throat fixed')
    n = bubble_number_per_m3 or BUBBLE_NUMBER_CALIBRATED_PER_M3
    LD = tank_ld_ratio or OX_TANK_LD_RATIO
    V = float(tb.tank.V)
    D = (4.0 * V / (math.pi * LD)) ** (1.0 / 3.0)
    T0 = float(initial_temperature_k)
    web = web_limit(e)
    memo = (getattr(e, '_perf_of_min', None), getattr(e, '_perf_of_max', None))
    if evaporation == 'bubble':
        closure = EvaporationClosure('bubble', bubble_number_per_m3=n)
    elif evaporation == 'surface':
        closure = EvaporationClosure(
            'surface', enhancement=SURFACE_ENHANCEMENT_CALIBRATED)
    else:
        raise ValueError(f'unknown evaporation closure {evaporation!r}')
    assumed = residual_fraction is not None
    m_liq = float(e.m_ox)

    # Bağıl tolerans 1e-5: 1e-7'ye göre toplam itki farkı < 1e-5, 20 kat hızlı
    # (ölçüldü; testte sınanır).
    def run(evap, residual=None, rtol=1e-5):
        a = ({'residual_liquid_kg': residual * m_liq} if residual is not None
             else {'outlet': TankOutlet(tank_orientation, outlet_height_m)})
        tank = NonequilibriumN2OTank(
            V, T0, evap, liquid_fill_fraction=fill, inner_diameter_m=D,
            liquid_stratification_k=liquid_stratification_k, **a)
        return simulate_motor(tank, InjectorFeed(cda), ch,
                              6.0 * m_liq / float(e.mdot_ox), rtol=rtol)
    try:
        ch = HybridChamber(
            throat_area_m2=float(e.At), a=float(e.a), n=float(e.n),
            fuel_density_kg_m3=float(e.rho_f),
            grain_length_m=float(e.L_grain),
            port_diameter_m=float(e.D_port_initial),
            max_port_diameter_m=float(web['port_diameter_m']),
            volume_m3=float(getattr(e, 'V_c_actual', e.V_c)),
            gas_rt_j_kg=float(e.R) * float(e.T_c),
            c_star=_LazyCurve(lambda of: e._instantaneous_performance(of)[0]
                              / tb._cd_nozzle),
            # ürün: F = C_F·P_c·A_t·C_D (TransientBallistics.solve)
            thrust_coefficient=lambda p: tb._thrust_coefficient(p)
            * tb._cd_nozzle,
            ambient_pa=float(e.P_a) * 1e5,
            port_count=int(getattr(e, 'port_count', 1) or 1))
        # V310 G3: kesiti daire olmayan tanede yakıt debisi düzenden.
        from hrma.analysis.hybrid_port_layout import layout_chamber
        ch = layout_chamber(e, ch)
        fill = m_liq / tb.tank.props.rho_l(T0) / V
        probe = NonequilibriumN2OTank(V, T0, closure,
                                      liquid_fill_fraction=fill,
                                      inner_diameter_m=D)
        s = probe.node_states(probe.y0)
        s['phase'] = 'liquid'
        G = InjectorFeed(1.0).flow(s, float(e.P_c) * 1e5,
                                   _psat_function(probe))['mdot']
        if G <= 0.0:
            return refuse('the tank pressure does not exceed the design '
                          'chamber pressure')
        cda = float(e.mdot_ox) / G
        r = run(closure, residual_fraction)
        extra = _advisory_comparison(run, r, closure) if comparison else {
            'comparison_status': 'not_requested'}
    except TankStateError as h:
        return {**base, 'status': 'rejected', 'basis': str(h)}
    finally:
        if memo[0] is not None:
            e._perf_of_min, e._perf_of_max = memo
    k = max(len(r['time_s']) // max_samples, 1)

    def pick(key, f=1.0):
        a = r[key]
        i = list(range(0, len(a), k))
        if i[-1] != len(a) - 1:
            i.append(len(a) - 1)
        return [None if a[j] is None else a[j] * f for j in i]
    dip = pressure_dip(r['time_s'], r['tank_pressure_pa'])
    lo, hi = RESIDUAL_LIQUID_FRACTION_MEASURED
    res = (residual_fraction if assumed
           else r.get('residual_liquid_fraction'))
    if assumed:
        how = (f'The run assumes {residual_fraction * 100:.1f} % of the '
               'liquid stays in the tank when the liquid flow ends')
    elif res is not None:
        how = (f'The outlet model predicts {res * 100:.1f} % of the liquid '
               'is still in the tank when the liquid flow ends')
    else:
        how = 'The fuel burned out before the liquid flow ended'
    return {
        **base, 'status': 'ok', 'basis': r['basis'],
        'warnings': [{
            'code': 'n2o_tank.residual_liquid_unknown', 'severity': 'warning',
            'params': {'assumed_fraction': res,
                       'measured_min': lo, 'measured_max': hi,
                       'measured_min_pct': round(lo * 100),
                       'measured_max_pct': round(hi * 100)},
            'fallback': (
                how + '; three published N2O drain tests show '
                f'{lo * 100:.0f}-{hi * 100:.0f} %. The amount depends on how '
                'high the outlet sits above the tank bottom.')}],
        'time_s': pick('time_s'),
        'tank_pressure_bar': pick('tank_pressure_pa', 1e-5),
        'liquid_temperature_k': pick('liquid_temperature_k'),
        'vapour_temperature_k': pick('vapour_temperature_k'),
        'liquid_superheat_k': pick('liquid_superheat_k'),
        'outflow_vapour_fraction': pick('outflow_quality'),
        'chamber_pressure_bar': pick('chamber_pressure_pa', 1e-5),
        'mdot_ox_kg_s': pick('mdot_kg_s'),
        'mdot_fuel_kg_s': pick('mdot_fuel_kg_s'),
        'thrust_n': pick('thrust_n'), 'phase': pick_phase(r['phase'], k),
        'total_impulse_n_s': r['total_impulse_n_s'],
        'liquid_phase_impulse_n_s': r['impulse_liquid_phase_n_s'],
        'liquid_exhausted_s': r['liquid_exhausted_s'],
        'end_event': r['end_event'],
        'pressure_dip_bar': dip['depth_pa'] / 1e5,
        'pressure_dip_time_s': dip['time_s'],
        'injector_cda_m2': cda,
        'evaporation_closure': evaporation,
        'bubble_number_per_m3': n if evaporation == 'bubble' else None,
        'tank_inner_diameter_m': D,
        'residual_liquid_fraction': res,
        'residual_liquid_status': ('assumed' if assumed else 'predicted'
                                   if res is not None else 'not_evaluated'),
        'outlet_height_m': None if assumed else float(outlet_height_m),
        'tank_orientation': None if assumed else tank_orientation,
        'liquid_stratification_k': float(liquid_stratification_k),
        **extra,
        'mass_closure': r['mass_closure'],
        'energy_closure': r['energy_closure']}


#: c*(O/F) düğümleri. Motorun kendi ızgarası 0,05 adımlıdır ve buhar
#: kuyruğu O/F'yi geniş bir aralıkta gezdirir (düğüm başına bir denge
#: çözümü); bu seyrek küme yalnız uğranan aralıkta çözülür. Aradeğer hatası
#: tasarım çevresinde h²/8·|c*″|: testte ölçülür.
_OF_NODES = np.r_[.1, .25, .5, .75, np.arange(1.0, 4.0, .5),
                  np.arange(4.0, 10.0, .25), np.arange(10.0, 14.1, 1.0),
                  16., 18., 20., 25., 30., 40., 50.]


class _LazyCurve:
    """Düğümlerde bir kez çözülen, arada doğrusal eğri (uçta kenetli)."""

    def __init__(self, f, nodes=_OF_NODES):
        self.f, self.x, self.y = f, nodes, {}

    def _node(self, i):
        if i not in self.y:
            self.y[i] = float(self.f(float(self.x[i])))
        return self.y[i]

    def __call__(self, v):
        v = min(max(float(v), self.x[0]), self.x[-1])
        i = min(int(np.searchsorted(self.x, v, side='right')) - 1,
                len(self.x) - 2)
        a, b = self.x[i], self.x[i + 1]
        w = (v - a) / (b - a)
        return (1.0 - w) * self._node(i) + (w * self._node(i + 1)
                                            if w > 0.0 else 0.0)


def _impulse_until(r, t_end):
    """İlk ``t_end`` saniyenin itkisi [N·s]; koşu kısaysa None."""
    t, F = np.array(r['time_s']), np.array(r['thrust_n'])
    if t[-1] < t_end:
        return None
    m = t < t_end
    tt = np.r_[t[m], t_end]
    ff = np.r_[F[m], np.interp(t_end, t, F)]
    return float(np.sum(0.5 * (ff[1:] + ff[:-1]) * np.diff(tt)))


def _advisory_comparison(run, r, closure):
    """Denge koşusuna göre ilk itki kaybı ve kalan sıvı bandı."""
    eq = run(EvaporationClosure.equilibrium(1e-3))
    a, b = _impulse_until(r, EARLY_WINDOW_S), _impulse_until(
        eq, EARLY_WINDOW_S)
    ok = a is not None and b is not None and b > 0.0
    band = []
    for f in RESIDUAL_LIQUID_FRACTION_MEASURED:
        q = run(closure, f)
        band.append({
            'residual_liquid_fraction': f,
            'total_impulse_n_s': q['total_impulse_n_s'],
            'liquid_exhausted_s': q['liquid_exhausted_s'],
            'impulse_change_fraction': q['total_impulse_n_s']
            / r['total_impulse_n_s'] - 1.0})
    v = [r['total_impulse_n_s']] + [q['total_impulse_n_s'] for q in band]
    return {
        'comparison_status': 'ok',
        'equilibrium_total_impulse_n_s': eq['total_impulse_n_s'],
        'early_window_s': EARLY_WINDOW_S,
        'early_impulse_n_s': a, 'early_impulse_equilibrium_n_s': b,
        'early_impulse_loss_fraction': 1.0 - a / b if ok else None,
        'early_impulse_status': 'ok' if ok else 'not_evaluated',
        'residual_liquid_band': band,
        'total_impulse_min_n_s': min(v), 'total_impulse_max_n_s': max(v)}


def pick_phase(phase, k):
    """Faz adlarını seriyle aynı örneklemede döndürür (son örnek dahil)."""
    i = list(range(0, len(phase), k))
    if i[-1] != len(phase) - 1:
        i.append(len(phase) - 1)
    return [phase[j] for j in i]
