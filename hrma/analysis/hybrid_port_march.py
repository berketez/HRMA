"""Hibrit portta eksen boyunca ve zamanda yürüyüş.

Port boyunca N hücre, zamanda M adım. Her hücrenin durumu yüzeye dik gerileme
``w`` [m]'dir; çevre, alan ve hidrolik çap port nesnesinden okunur (sözleşme
``Port``/``PortSet``). Üç denklem birlikte çözülür:

1. ``∂w/∂t = r(G_ox, G_total, x, D_h, P)`` — gerileme modeli.
2. ``∂ṁ_f/∂x = ρ_f·S(w)·r`` — yakıt kütlesi; yerel akı ve yerel O/F buradan.
3. Çok portta: her portun giriş-çıkış basınç düşümü eşit; debi buna göre bölünür.

Zaman şeması açık orta noktadır (2. mertebe). Kütle defteri GEOMETRİDEN tutulur:
bir adımda gaza verilen yakıt ``ρ_f·[A(w₁) − A(w₀)]·dx``'tir. Kapanış bu yüzden
yuvarlama düzeyindedir; şemanın kendi hatası ayrıca ``fuel_flow_scheme_error_rel``
alanında yayımlanır (anlık ``ρ_f·S·r`` integrali ⟷ geometri).

Kapsam dışı: enjektör çarpma bölgesi, ön/art oda duvarları, portların web
bitince birleşmesi (kalan yakıt ``residual_area_m2`` olarak sayılır), gaz
ataleti ve ateşleme. Yarı kararlı akış kabulüdür.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import numpy as np

from hrma.analysis.hybrid_regression_models import (RegressionInputError,
                                                    RegressionModel, _positive)

#: Keskin kenarlı girişte yerel kayıp katsayısı (White, Fluid Mechanics, küçük
#: kayıplar). Bütün portlarda aynı olduğu için bölüşümü yalnız sürtünme ve
#: kütle eklenmesine karşı ağırlık olarak etkiler.
ENTRANCE_LOSS_COEFFICIENT = 0.5
#: Düz boruda Fanning sürtünmesi C_f = 0,046·Re_D^-0,2 (McAdams). Üfleme sürtünmeyi
#: düşürür; burada düşürülmez, yani sürtünme payı üst sınırdır.
FANNING_COEFFICIENT = 0.046

_FIXED_POINT_TOL = 1e-13
_SPLIT_TOL = 1e-10
_MAX_ITERATIONS = 200


# --- Geometri: kendi dairesel portu + sözleşme nesnesini tablolama -----------

@dataclass(frozen=True)
class CircularPort:
    """Sözleşmedeki ``Port`` arayüzünün dairesel hâli (kapalı form, dizi kabul eder)."""

    closed_form = True  # tablolamadan, doğrudan çağrılır

    initial_diameter_m: float
    web_max_m: float
    count: int = 1
    name: str = 'circular'

    def perimeter_m(self, w):
        return math.pi * (self.initial_diameter_m + 2.0 * np.asarray(w, float))

    def area_m2(self, w):
        return 0.25 * math.pi * (self.initial_diameter_m + 2.0 * np.asarray(w, float)) ** 2

    def hydraulic_diameter_m(self, w):
        return self.initial_diameter_m + 2.0 * np.asarray(w, float)

    def polygons_m(self, w, points=72):
        r = 0.5 * float(self.hydraulic_diameter_m(w))
        a = np.linspace(0.0, 2.0 * math.pi, points, endpoint=False)
        return [[(r * math.cos(t), r * math.sin(t)) for t in a]]


@dataclass(frozen=True)
class CircularPortSet:
    ports: List[CircularPort]
    outer_diameter_m: float

    def residual_area_m2(self) -> float:
        burned = sum(p.count * float(p.area_m2(p.web_max_m)) for p in self.ports)
        return max(0.25 * math.pi * self.outer_diameter_m ** 2 - burned, 0.0)


def single_circular_port(initial_diameter_m: float, outer_diameter_m: float) -> CircularPortSet:
    di, do = float(initial_diameter_m), float(outer_diameter_m)
    if not 0.0 < di < do:
        raise RegressionInputError('outer_diameter_m', do, f'larger than {di}')
    return CircularPortSet([CircularPort(di, 0.5 * (do - di))], do)


class _PortGeometry:
    """Port nesnesinin dizi yüzü. Kapalı form olmayan (ofsetli) port bir kez tablolanır.

    ``path_ratio`` > 1 olan helisel portta akı kesiti ``area_m2``, yakıt hacmi
    ``area_m2·path_ratio``'dur (eksenin metresi başına); çevre zaten eksenin metresi
    başınadır. Kütle defteri hacim alanını kullanır.
    """

    TABLE_POINTS = 401

    def __init__(self, port):
        self.port, self.web = port, float(port.web_max_m)
        if not (math.isfinite(self.web) and self.web > 0.0):
            raise RegressionInputError('web_max_m', port.web_max_m, 'a positive finite number')
        self.count = int(port.count)
        if self.count < 1:
            raise RegressionInputError('count', port.count, 'an integer >= 1')
        self.path_ratio = float(getattr(port, 'path_ratio', 1.0))
        self._direct = bool(getattr(port, 'closed_form', False))
        if not self._direct:
            self.grid = np.linspace(0.0, self.web, self.TABLE_POINTS)
            self._area = np.array([float(port.area_m2(w)) for w in self.grid])
            self._dh = np.array([float(port.hydraulic_diameter_m(w)) for w in self.grid])
            self._per = np.array([float(port.perimeter_m(w)) for w in self.grid])
            if np.any(np.diff(self._area) <= 0.0):
                raise RegressionInputError('area_m2', port.name, 'increasing with w')

    def area(self, w):
        return self.port.area_m2(w) if self._direct else np.interp(w, self.grid, self._area)

    def void_area(self, w):
        """Yakıttan boşalan kesit, eksenin metresi başına hacim [m²]."""
        return self.area(w) * self.path_ratio

    def perimeter(self, w):
        return (self.port.perimeter_m(w) if self._direct
                else np.interp(w, self.grid, self._per))

    def hydraulic_diameter(self, w):
        return (self.port.hydraulic_diameter_m(w) if self._direct
                else np.interp(w, self.grid, self._dh))


# --- Tek an: akı, gerileme, basınç düşümü ------------------------------------

class PortMarchNotConverged(RuntimeError):
    """Sabit nokta yakınsamadı; yarım sonuç yayımlanmaz."""


@dataclass
class _Snapshot:
    rate: List[np.ndarray]
    g_ox: List[np.ndarray]
    g_total: List[np.ndarray]
    fuel_per_cell: List[np.ndarray]
    mdot_ox_port: np.ndarray
    pressure_drop: np.ndarray


def _fluxes(geo, w, x, dx, mdot_port, rate, rho_f):
    area = geo.area(w)
    burning = w < geo.web
    fuel = np.where(burning, rho_f * geo.perimeter(w) * rate, 0.0) * dx
    mid = np.cumsum(fuel) - 0.5 * fuel  # hücre ortasındaki yakıt debisi
    return mdot_port / area, (mdot_port + mid) / area, fuel, burning, area


def _pressure_drop(geo, w, dx, mdot_port, fuel, area, viscosity, density):
    """Giriş plenumundan ortak art odaya düşüm (dinamik basınç çıkışta geri kazanılmaz)."""
    outlet = mdot_port + np.cumsum(fuel)
    inlet = outlet - fuel
    momentum = (outlet ** 2 - inlet ** 2) / area ** 2 / density
    mid = 0.5 * (inlet + outlet) / area
    dh = geo.hydraulic_diameter(w)
    friction = 0.0
    if viscosity is not None:
        cf = FANNING_COEFFICIENT * (mid * dh / viscosity) ** -0.2
        friction = 2.0 * cf * dx / dh * mid ** 2 / density
    g0 = mdot_port / area[0]
    entrance = 0.5 * (1.0 + ENTRANCE_LOSS_COEFFICIENT) * g0 ** 2 / density[0]
    # Komşu hücreler arası alan değişimi (u farkı): ṁ²·Δ(1/A)/A
    step = inlet[1:] ** 2 * (1.0 / area[1:] - 1.0 / area[:-1]) / (
        0.5 * (area[1:] + area[:-1])) / density[1:]
    return float(entrance + np.sum(momentum + friction) + np.sum(step))


def _solve_instant(model, geos, w, x, dx, mdot_ox, pressure, rho_f, viscosity,
                   density_fn, split_guess, rate_guess):
    counts = np.array([g.count for g in geos], float)
    split = split_guess if split_guess is not None else np.array(
        [float(np.mean(g.area(wk))) for g, wk in zip(geos, w)])
    split = split * mdot_ox / float(np.dot(counts, split))
    rates = [np.zeros_like(x) for _ in geos] if rate_guess is None else [
        r.copy() for r in rate_guess]
    multi = len(geos) > 1
    for _ in range(_MAX_ITERATIONS):
        change, snap_ox, snap_tot, fuels, drops = 0.0, [], [], [], []
        for k, geo in enumerate(geos):
            g_ox, g_tot, _, burning, _ = _fluxes(geo, w[k], x, dx, split[k], rates[k], rho_f)
            new = np.where(burning, model.rate_array(
                g_ox, g_tot, x * geo.path_ratio, geo.hydraulic_diameter(w[k]),
                pressure), 0.0)
            change = max(change, float(np.max(np.abs(new - rates[k]))
                                       / max(float(np.max(new)), 1e-30)))
            rates[k] = new
            g_ox, g_tot, fuel, _, area = _fluxes(geo, w[k], x, dx, split[k], new, rho_f)
            snap_ox.append(g_ox)
            snap_tot.append(g_tot)
            fuels.append(fuel)
            if multi:
                of = split[k] / np.maximum(np.cumsum(fuel), 1e-30)
                rho = (np.ones_like(x) if density_fn is None else
                       np.broadcast_to(np.asarray(density_fn(of, pressure), float), x.shape))
                drops.append(_pressure_drop(geo, w[k], dx * geo.path_ratio, split[k],
                                            fuel, area, viscosity, rho))
        if not model.depends_on_total_flux:
            change = 0.0
        drops = np.array(drops)
        if multi:
            mean = float(np.dot(counts * split, drops) / mdot_ox)
            spread = float(np.max(np.abs(drops / mean - 1.0)))
            if change <= _FIXED_POINT_TOL and spread <= _SPLIT_TOL:
                break
            split = split * np.sqrt(mean / drops)
            split = split * mdot_ox / float(np.dot(counts, split))
        elif change <= _FIXED_POINT_TOL:
            break
    else:
        raise PortMarchNotConverged('port flux / flow split fixed point did not converge')
    return _Snapshot(rates, snap_ox, snap_tot, fuels, split, drops)


# --- Yürüyüş -----------------------------------------------------------------

def _validity_summary(model, geos, w_hist, gox_hist, gtot_hist, x, pressures, stride):
    """Yanan hücre-an örneklerinde geçerlilik; ``fraction_out`` alanla ağırlıklı."""
    total = out = 0.0
    reasons: Dict[str, float] = {}
    for k, geo in enumerate(geos):
        for it in range(0, len(w_hist), stride):
            w = w_hist[it][k]
            area = geo.perimeter(w) * geo.count
            dh = geo.hydraulic_diameter(w)
            for i in range(0, len(x), max(1, len(x) // 20)):
                if w[i] >= geo.web:
                    continue
                total += area[i]
                v = model.validity(gox_hist[it][k][i], gtot_hist[it][k][i],
                                   x[i] * geo.path_ratio, dh[i],
                                   pressures[it])
                if v['status'] != 'ok':
                    out += area[i]
                    for r in v['reasons']:
                        reasons[r] = reasons.get(r, 0.0) + area[i]
    if total == 0.0:
        return {'fraction_out': 0.0, 'reasons': {}}
    return {'fraction_out': out / total,
            'reasons': {r: v / total for r, v in sorted(reasons.items())}}


def march_hybrid_port(port_set, grain_length_m: float, mdot_ox_kg_s, burn_time_s: float,
                      fuel_density_kg_m3: float, model: RegressionModel,
                      chamber_pressure_pa: Optional[float] = None, *,
                      n_cells: int = 100, n_steps: int = 200,
                      c_star_fn: Optional[Callable[[float, float], float]] = None,
                      c_star_efficiency: Optional[float] = None,
                      throat_area_m2: Optional[float] = None,
                      discharge_coefficient: float = 1.0,
                      viscosity_pa_s: Optional[float] = None,
                      gas_density_fn: Optional[Callable] = None,
                      validity_gate: str = 'reject',
                      max_fraction_out: float = 0.0) -> Dict:
    """D(x,t), yerel akı, yerel O/F, çıkış O/F ve kalan yakıt.

    ``mdot_ox_kg_s`` sayı ya da ``f(t_s)``. ``c_star_fn(of, P_pa)`` ve
    ``throat_area_m2`` verilirse oda basıncı ``ṁ·η·c*/(C_d·A_t)`` ile yürür;
    verilmezse ``chamber_pressure_pa`` sabittir. ``validity_gate='reject'`` iken
    yanan yüzeyin ``max_fraction_out``'tan büyük payı modelin bandı dışındaysa
    ``status='rejected'`` döner ve sayısal alanlar yayımlanmaz.

    Birimler alan adındadır. Diziler ``[zaman][x]`` düzenindedir.
    """
    length = float(_positive(grain_length_m, 'grain_length_m'))
    t_burn = float(_positive(burn_time_s, 'burn_time_s'))
    rho_f = float(_positive(fuel_density_kg_m3, 'fuel_density_kg_m3'))
    if validity_gate not in ('reject', 'warn'):
        raise RegressionInputError('validity_gate', validity_gate, "'reject' or 'warn'")
    if int(n_cells) < 2 or int(n_steps) < 2:
        raise RegressionInputError('n_cells/n_steps', (n_cells, n_steps), '>= 2')
    flow = mdot_ox_kg_s if callable(mdot_ox_kg_s) else (lambda t, _m=float(
        _positive(mdot_ox_kg_s, 'mdot_ox_kg_s')): _m)
    closes_pressure = c_star_fn is not None and throat_area_m2 is not None
    if closes_pressure:
        a_t = float(_positive(throat_area_m2, 'throat_area_m2'))
        eta = float(_positive(c_star_efficiency, 'c_star_efficiency'))
        cd = float(_positive(discharge_coefficient, 'discharge_coefficient'))
    elif chamber_pressure_pa is None:
        raise RegressionInputError('chamber_pressure_pa', None,
                                   'given, or c_star_fn and throat_area_m2 must be')
    geos = [_PortGeometry(p) for p in port_set.ports]
    if len(geos) > 1 and viscosity_pa_s is None:
        raise RegressionInputError('viscosity_pa_s', None,
                                   'given when the grain has more than one port type')

    dx = length / int(n_cells)
    x = (np.arange(int(n_cells)) + 0.5) * dx
    dt = t_burn / int(n_steps)
    counts = np.array([g.count for g in geos], float)
    w = [np.zeros(int(n_cells)) for _ in geos]
    pressure = float(chamber_pressure_pa) if chamber_pressure_pa else 2.0e6
    split = rates = None
    ledger_kg = scheme_kg = 0.0
    burnout = [np.full(int(n_cells), np.nan) for _ in geos]
    hist: Dict[str, list] = {k: [] for k in ('t', 'w', 'gox', 'gtot', 'rate', 'split',
                                             'fuel', 'cell_fuel', 'p', 'drop')}

    def instant(state, t, p_guess, split0, rates0):
        """Verilen geometri ve anda akı + (varsa) basınç kapanışı."""
        m_ox = float(_positive(flow(t), 'mdot_ox_kg_s'))
        p = p_guess
        for _ in range(60):
            snap = _solve_instant(model, geos, state, x, dx, m_ox, p, rho_f,
                                  viscosity_pa_s, gas_density_fn, split0, rates0)
            m_f = float(sum(c * np.sum(f) for c, f in zip(counts, snap.fuel_per_cell)))
            if not closes_pressure:
                return snap, m_ox, m_f, p
            if m_f <= 0.0:
                return snap, m_ox, m_f, float('nan')
            new = (m_ox + m_f) * eta * float(c_star_fn(m_ox / m_f, p)) / (cd * a_t)
            if abs(new / p - 1.0) < 1e-10:
                return snap, m_ox, m_f, new
            p, split0, rates0 = new, snap.mdot_ox_port, snap.rate
        raise PortMarchNotConverged('chamber pressure did not converge')

    def record(t, snap, m_ox, m_f, p):
        for key, val in (('t', t), ('w', [a.copy() for a in w]), ('gox', snap.g_ox),
                         ('gtot', snap.g_total), ('rate', snap.rate),
                         ('split', snap.mdot_ox_port), ('fuel', (m_ox, m_f)),
                         ('cell_fuel', snap.fuel_per_cell), ('p', p),
                         ('drop', snap.pressure_drop)):
            hist[key].append(val)

    end_of_fuel = None
    for step in range(int(n_steps)):
        t = step * dt
        snap, m_ox, m_f, p_now = instant(w, t, pressure, split, rates)
        record(t, snap, m_ox, m_f, p_now)
        if m_f <= 0.0:
            end_of_fuel = t
            break
        pressure, split, rates = p_now, snap.mdot_ox_port, snap.rate
        half = [np.minimum(wk + 0.5 * dt * rk, g.web)
                for wk, rk, g in zip(w, snap.rate, geos)]
        mid, _, m_f_mid, _ = instant(half, t + 0.5 * dt, pressure, split, rates)
        scheme_kg += m_f_mid * dt
        for k, geo in enumerate(geos):
            # Yarım adımda web'i bitiren hücrede orta hız sıfırdır; o hücre başlangıç
            # hızıyla kapanır (yoksa web sonuna hiç ulaşmadan donar).
            speed_k = np.where(half[k] >= geo.web, snap.rate[k], mid.rate[k])
            new = w[k] + dt * speed_k
            done = (new >= geo.web) & np.isnan(burnout[k])
            if np.any(done):
                burnout[k][done] = t + np.minimum(
                    (geo.web - w[k][done]) / np.maximum(speed_k[done], 1e-30), dt)
            new = np.minimum(new, geo.web)
            ledger_kg += geo.count * rho_f * dx * float(
                np.sum(geo.void_area(new) - geo.void_area(w[k])))
            w[k] = new
    if end_of_fuel is None:
        snap, m_ox, m_f, p_now = instant(w, t_burn, pressure, split, rates)
        record(t_burn, snap, m_ox, m_f, p_now)

    # --- Kütle kapanışı: dilim geometrisinden ayrıca hesaplanır ---
    outer_area = 0.25 * math.pi * float(port_set.outer_diameter_m) ** 2
    open_0 = sum(g.count * float(g.void_area(np.zeros(1))[0]) for g in geos)
    initial_kg = rho_f * (outer_area - open_0) * length
    open_end = sum(g.count * float(np.sum(g.void_area(wk))) * dx
                   for g, wk in zip(geos, w))
    remaining_kg = rho_f * (outer_area * length - open_end)
    sliver_kg = rho_f * float(port_set.residual_area_m2()) * length
    closure = abs(initial_kg - remaining_kg - ledger_kg) / initial_kg
    geometry_gap = abs(outer_area - sum(
        g.count * float(g.void_area(np.array([g.web]))[0]) for g in geos)
        - float(port_set.residual_area_m2())) / outer_area

    pressures = [p if math.isfinite(p) else pressure for p in hist['p']]
    gate = _validity_summary(model, geos, hist['w'], hist['gox'], hist['gtot'], x,
                             pressures, max(1, len(hist['t']) // 10))
    warnings = []
    if gate['fraction_out'] > max_fraction_out:
        warnings.append({'code': 'warn.hybrid.regression_model_out_of_band',
                         'severity': 'critical' if validity_gate == 'reject' else 'warning',
                         'params': {'out_pct': round(100.0 * gate['fraction_out'], 1),
                                    'model': model.name,
                                    'reasons': ', '.join(gate['reasons'])},
                         'fallback': 'Part of the burning surface is outside the validity '
                                     'band of the regression model.'})
        if validity_gate == 'reject':
            return {'status': 'rejected', 'basis': 'regression model validity gate',
                    'source': model.source, 'model': model.name, 'warnings': warnings,
                    'validity': gate}

    ports = []
    for k, geo in enumerate(geos):
        fuel_x = np.array([np.cumsum(c[k]) for c in hist['cell_fuel']])
        ox = np.array([s[k] for s in hist['split']])
        with np.errstate(divide='ignore'):
            of_local = np.where(fuel_x > 0.0, ox[:, None] / np.maximum(fuel_x, 1e-300), np.inf)
        wk = np.array([h[k] for h in hist['w']])
        ports.append({
            'name': str(geo.port.name), 'count': geo.count,
            'web_burned_mm': 1e3 * wk,
            'hydraulic_diameter_mm': 1e3 * np.array([geo.hydraulic_diameter(v) for v in wk]),
            'regression_rate_mm_s': 1e3 * np.array([r[k] for r in hist['rate']]),
            'oxidizer_flux_kg_m2_s': np.array([g[k] for g in hist['gox']]),
            'total_flux_kg_m2_s': np.array([g[k] for g in hist['gtot']]),
            'of_local': of_local,
            'mdot_ox_kg_s': ox,
            'mdot_fuel_kg_s': fuel_x[:, -1],
            'burnout_time_s': burnout[k],
            'web_max_mm': 1e3 * geo.web,
        })
    m_ox = np.array([v[0] for v in hist['fuel']])
    m_f = np.array([v[1] for v in hist['fuel']])
    burnt_out = [b[np.isfinite(b)] for b in burnout]
    first = min((float(b.min()) for b in burnt_out if b.size), default=None)
    everything = all(np.all(np.isfinite(b)) for b in burnout)
    last = max(float(b.max()) for b in burnout) if everything else None
    drops = [d for d in hist['drop'] if len(d)]
    return {
        'status': 'ok', 'basis': 'quasi-steady axial march, explicit midpoint in time',
        'source': model.source, 'model': model.name, 'warnings': warnings,
        # 'diagnostic': öngörü sınavını geçmemiş model; tasarım sayısı sayılmaz.
        'model_role': model.role,
        'validity': gate,
        'time_s': np.array(hist['t']), 'x_m': x, 'ports': ports,
        'mdot_ox_kg_s': m_ox, 'mdot_fuel_kg_s': m_f,
        'of_exit': np.where(m_f > 0.0, m_ox / np.maximum(m_f, 1e-300), np.inf),
        'chamber_pressure_pa': np.array(hist['p']),
        'chamber_pressure_status': 'ok' if closes_pressure else 'input_constant',
        'fuel_initial_kg': initial_kg, 'fuel_burned_kg': ledger_kg,
        'fuel_remaining_kg': remaining_kg, 'fuel_sliver_kg': sliver_kg,
        'fuel_unburned_web_kg': remaining_kg - sliver_kg,
        'web_burnout_first_s': first, 'web_burnout_last_s': last,
        'fuel_exhausted_s': end_of_fuel,
        'mass_closure_rel': closure,
        'fuel_flow_scheme_error_rel': abs(scheme_kg / ledger_kg - 1.0) if ledger_kg else None,
        'port_set_area_gap_rel': geometry_gap,
        'pressure_drop_spread_rel': (max(float(np.ptp(d) / np.mean(d)) for d in drops)
                                     if drops else 0.0),
        'n_cells': int(n_cells), 'n_steps': int(n_steps),
    }


def space_time_average_rate_m_s(result: Dict, port_index: int = 0) -> float:
    """Kütle ölçümüyle aynı tanım: eşdeğer çap artışı / (2·t), yürüyüş sonucundan.

    Dairesel portta ``(D_son,eş − D_0)/(2t)``; ``D_son,eş`` yakılan hacimden gelir
    (Karabeyoglu ve ark. 2007 Eş. 38 ve 45).
    """
    p = result['ports'][port_index]
    d = p['hydraulic_diameter_mm']
    final = math.sqrt(float(np.mean(d[-1] ** 2)))
    return 1e-3 * (final - float(d[0][0])) / (2.0 * float(result['time_s'][-1]))
