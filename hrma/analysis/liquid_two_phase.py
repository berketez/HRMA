"""İki fazlı sıvı akişı: orifis debisi (SPI/HEM/NHNE), kritik aki, kaynayan hat.

Modeller
--------
* SPI (tek faz, sıkıştırılamaz):  G = sqrt(2·ρ1·(p1 - p2)).
* HEM (homojen denge, izentropik): G = ρ2·sqrt(2(h1 - h2)), s2 = s1;
  kritik aki p2 üzerindeki en büyük değerdir (boğulma).
* NHNE (Dyer; Solomon düzeltmesi)::

      κ = sqrt((p1 - p2)/(p_v - p2)),
      G = κ/(1+κ)·G_SPI + 1/(1+κ)·G_HEM

  Akış HEM'e göre boğulmuşsa arka basınç debiyi etkilemez; bu yüzden NHNE
  boğulma basıncında (p2 = p_boğulma) değerlendirilir. (Depodaki
  ``injector_design.nhne_mass_flow`` SPI payını gerçek arka basınçla alır ve
  debi boğulmadan sonra da artmaya devam eder; iki tanım bilerek ayrıdır.)
* Kaynayan hat: sabit debili, adyabatik, homojen denge akişı::

      dp/dx = -(f/D)·G²v/2 / (1 + G²·dv/dp),   h + G²v²/2 = h0

  1 + G²(dv/dp) → 0 boğulmadır (Fanno eğrisinin ucu).

Kaynaklar: Dyer ve ark. AIAA 2007-5702 ile Solomon (2011) denklemleri
Waxman, Zimmerman, Cantwell, Zilliac (NTRS 20190001326) Eş. 2, 3, 8, 9'dan
okundu; doğrulama verisi aynı yayının Şekil 11, 13 ve Tablo 3'ü ile Palacz &
Cieślik (2021), Aerospace 8(11):317 Tablo 2'dir. Akışkan özellikleri CoolProp
(N₂O: Lemmon & Span 2006). CoolProp yoksa sayı üretilmez (fail-closed).
Kullanıcıya görünen metinler İngilizcedir. Ürüne bağlı değildir.
"""

import math
from functools import lru_cache
from typing import Dict, Optional

import numpy as np
from scipy.optimize import brentq, minimize_scalar

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive)
from hrma.analysis.feed_route import not_computed

try:
    from CoolProp.CoolProp import PropsSI
    COOLPROP_AVAILABLE = True
except ImportError:                                     # pragma: no cover
    PropsSI = None
    COOLPROP_AVAILABLE = False

__all__ = [
    'COOLPROP_FLUIDS',
    'NOT_MODELLED',
    'flashing_line',
    'hem_critical_flux',
    'hem_flux',
    'injector_mass_flow',
    'liquid_state',
    'nhne_flux',
    'self_pressurised_feed',
    'spi_flux',
]

#: Saf akişkan karşılıkları. RP-1 karışımdır; vekil akişkan KONMAZ.
COOLPROP_FLUIDS = {
    'n2o': 'NitrousOxide', 'co2': 'CarbonDioxide', 'lox': 'Oxygen',
    'lh2': 'ParaHydrogen', 'ch4': 'Methane', 'methane': 'Methane',
    'ethanol': 'Ethanol', 'propane': 'n-Propane', 'ammonia': 'Ammonia',
    'water': 'Water', 'nitrogen': 'Nitrogen',
}
MODELS = ('spi', 'hem', 'nhne')
#: Boğulma taramasının düğüm sayısı; en büyük değer ayrıca daraltılır.
CHOKE_SCAN_POINTS = 80

NOT_MODELLED = {
    'metastability': (
        'Metastable (superheated liquid) flow is represented only by the '
        'NHNE blend; nucleation kinetics and hydraulic flip are NOT '
        'modelled.'),
    'inlet_model_switch': (
        'A two-phase injector inlet uses HEM and a liquid inlet uses the '
        'NHNE blend; the predicted flow is discontinuous (up to about 25 %) '
        'where the first vapour appears.'),
    'slip': 'Phase slip is NOT modelled (homogeneous flow).',
    'dissolved_gas': 'Dissolved pressurant release is NOT modelled.',
    'line_transient': (
        'The flashing-line solution is steady; two-phase wave propagation '
        'is NOT modelled.'),
}


def _name(fluid: str) -> str:
    anahtar = str(fluid).lower()
    if anahtar not in COOLPROP_FLUIDS:
        raise ValueError(f"fluid '{fluid}' has no pure-fluid equation of "
                         'state here; two-phase flow is not computed for it')
    if not COOLPROP_AVAILABLE:
        raise ValueError('CoolProp is not installed: no two-phase state is '
                         'computed')
    return COOLPROP_FLUIDS[anahtar]


@lru_cache(maxsize=200_000)
def _props(cikti: str, a: str, va: float, b: str, vb: float, ad: str):
    return PropsSI(cikti, a, va, b, vb, ad)


def liquid_state(fluid: str, *, pressure_Pa: float,
                 temperature_K: Optional[float] = None,
                 quality: Optional[float] = None) -> Dict:
    """Durgun giriş hâli: sıvı (p, T) ya da doymuş/iki fazlı (p, x)."""
    ad = _name(fluid)
    p = require_positive(pressure_Pa, 'pressure_Pa', '[Pa]')
    if (temperature_K is None) == (quality is None):
        raise ValueError('give exactly one of temperature_K or quality')
    if quality is not None:
        x = require_non_negative(quality, 'quality', '[-]')
        if x > 1.0:
            raise ValueError('quality must be within 0..1')
        t = _props('T', 'P', p, 'Q', x, ad)
        ek = ('P', p, 'Q', x)
    else:
        t = require_positive(temperature_K, 'temperature_K', '[K]')
        t_kr = PropsSI('Tcrit', ad)
        if t >= t_kr:
            raise ValueError(f'{t:.2f} K is at or above the critical '
                             f'temperature ({t_kr:.2f} K): no liquid exists')
        p_sat = _props('P', 'T', t, 'Q', 0.0, ad)
        if p < p_sat * (1.0 - 1e-9):
            raise ValueError(
                f'the state is superheated vapour ({p / 1e5:.2f} bar is '
                f'below the vapour pressure {p_sat / 1e5:.2f} bar at '
                f'{t:.2f} K); send quality for a two-phase inlet')
        x = 0.0
        # Doyma çizgisinde (p, T) çifti belirsizdir; Q = 0 alınır.
        ek = (('T', t, 'Q', 0.0) if p <= p_sat * (1.0 + 1e-6)
              else ('P', p, 'T', t))
    return {'fluid': fluid, 'coolprop': ad, 'p_Pa': p, 'T_K': t,
            'quality': x, 'h_J_kg': _props('H', *ek, ad),
            's_J_kgK': _props('S', *ek, ad), 'rho_kg_m3': _props('D', *ek,
                                                                  ad),
            'p_vapor_Pa': _props('P', 'T', t, 'Q', 0.0, ad)}


def spi_flux(density_kg_m3: float, pressure_drop_Pa: float) -> float:
    """Tek fazlı sıkıştırılamaz aki [kg/(m²·s)]."""
    rho = require_positive(density_kg_m3, 'density_kg_m3', '[kg/m^3]')
    return math.sqrt(2.0 * rho * require_non_negative(
        pressure_drop_Pa, 'pressure_drop_Pa', '[Pa]'))


def _hem_at(hal: Dict, p2: float) -> float:
    ad, s = hal['coolprop'], hal['s_J_kgK']
    dh = hal['h_J_kg'] - _props('H', 'P', p2, 'S', s, ad)
    return _props('D', 'P', p2, 'S', s, ad) * math.sqrt(2.0 * max(dh, 0.0))


def hem_critical_flux(hal: Dict) -> Dict:
    """HEM kritik akisı ve boğulma basıncı (durgun hâle bağlı, p2'siz)."""
    ust = min(hal['p_Pa'], hal['p_vapor_Pa']) * (1.0 - 1e-9)
    p_uc = PropsSI('ptriple', hal['coolprop'])
    alt = max(1.05 * p_uc, 0.02 * ust)
    tara = np.linspace(alt, ust, CHOKE_SCAN_POINTS)
    g = np.array([_hem_at(hal, float(p)) for p in tara])
    i = int(np.argmax(g))
    sol, sag = tara[max(i - 1, 0)], tara[min(i + 1, len(tara) - 1)]
    r = minimize_scalar(lambda p: -_hem_at(hal, float(p)),
                        bounds=(float(sol), float(sag)), method='bounded',
                        options={'xatol': 1e-4 * ust})
    if -r.fun > g[i]:
        return {'G': float(-r.fun), 'p_choke_Pa': float(r.x)}
    return {'G': float(g[i]), 'p_choke_Pa': float(tara[i])}


def hem_flux(hal: Dict, back_pressure_Pa: float) -> Dict:
    """HEM akisı; p2 buhar basıncının üstündeyse SPI ile özdeştir."""
    p2 = require_positive(back_pressure_Pa, 'back_pressure_Pa', '[Pa]')
    if p2 > hal['p_Pa']:
        raise ValueError('back_pressure_Pa exceeds the inlet pressure')
    if p2 >= hal['p_vapor_Pa'] and hal['quality'] == 0.0:
        return {'G': spi_flux(hal['rho_kg_m3'], hal['p_Pa'] - p2),
                'choked': False, 'flashing': False, 'p_station_Pa': p2}
    kr = hem_critical_flux(hal)
    if p2 <= kr['p_choke_Pa']:
        return {'G': kr['G'], 'choked': True, 'flashing': True,
                'p_station_Pa': kr['p_choke_Pa']}
    return {'G': _hem_at(hal, p2), 'choked': False, 'flashing': True,
            'p_station_Pa': p2}


def nhne_flux(hal: Dict, back_pressure_Pa: float) -> Dict:
    """Dyer/Solomon karışımı; boğulmuşsa boğulma basıncında değerlendirilir."""
    if hal['quality'] > 0.0:
        raise ValueError('the NHNE blend is defined for a liquid inlet; use '
                         "model='hem' for a two-phase inlet")
    h = hem_flux(hal, back_pressure_Pa)
    if not h['flashing']:
        return {**h, 'kappa': math.inf}
    p1, pv, p = hal['p_Pa'], hal['p_vapor_Pa'], h['p_station_Pa']
    kappa = math.sqrt((p1 - p) / (pv - p))
    g_spi = spi_flux(hal['rho_kg_m3'], p1 - p)
    return {**h, 'G': (kappa * g_spi + h['G']) / (1.0 + kappa),
            'kappa': kappa}


def injector_mass_flow(*, fluid: str, inlet_pressure_Pa: float,
                       back_pressure_Pa: float, area_m2: float,
                       discharge_coefficient: float, model: str = 'nhne',
                       temperature_K: Optional[float] = None,
                       quality: Optional[float] = None) -> Dict:
    """Orifis/enjektör debisi [kg/s]; iki fazlı akiş ve boğulma dâhil."""
    if model not in MODELS:
        raise ValueError(f'model must be one of {list(MODELS)}')
    alan = require_positive(area_m2, 'area_m2', '[m^2]')
    cd = require_positive(discharge_coefficient, 'discharge_coefficient',
                          '[-]')
    try:
        hal = liquid_state(fluid, pressure_Pa=inlet_pressure_Pa,
                           temperature_K=temperature_K, quality=quality)
    except ValueError as exc:
        return not_computed(str(exc), ['fluid'])
    if model == 'spi':
        aki = {'G': spi_flux(hal['rho_kg_m3'], hal['p_Pa'] - require_positive(
            back_pressure_Pa, 'back_pressure_Pa', '[Pa]')),
               'choked': False, 'flashing': None,
               'p_station_Pa': back_pressure_Pa}
    elif model == 'hem':
        aki = hem_flux(hal, back_pressure_Pa)
    else:
        aki = nhne_flux(hal, back_pressure_Pa)
    return {'status': 'computed', 'model': model,
            'mass_flow_kg_s': cd * alan * aki['G'],
            'mass_flux_kg_m2s': cd * aki['G'], 'choked': aki['choked'],
            'flashing': aki['flashing'], 'kappa': aki.get('kappa'),
            'station_pressure_Pa': aki['p_station_Pa'],
            'vapor_pressure_Pa': hal['p_vapor_Pa'],
            'inlet_density_kg_m3': hal['rho_kg_m3'],
            'not_modelled': dict(NOT_MODELLED)}


def flashing_line(*, fluid: str, inlet_pressure_Pa: float,
                  mass_flow_kg_s: float, diameter_m: float, length_m: float,
                  friction_factor: float,
                  temperature_K: Optional[float] = None,
                  quality: Optional[float] = None,
                  heat_W_per_m: float = 0.0, steps: int = 200) -> Dict:
    """Kararlı HEM hat akişı; basınç üzerinden yürünür (boğulma adıyla ret).

    ``friction_factor`` iki fazda da sabittir (homojen yaklaşım).
    ``heat_W_per_m`` çevreden giren ısıdır; durgun entalpiyi büyütür.
    """
    d = require_positive(diameter_m, 'diameter_m', '[m]')
    boy = require_positive(length_m, 'length_m', '[m]')
    f = require_positive(friction_factor, 'friction_factor', '[-]')
    m = require_positive(mass_flow_kg_s, 'mass_flow_kg_s', '[kg/s]')
    q = require_non_negative(heat_W_per_m, 'heat_W_per_m', '[W/m]')
    try:
        hal = liquid_state(fluid, pressure_Pa=inlet_pressure_Pa,
                           temperature_K=temperature_K, quality=quality)
    except ValueError as exc:
        return not_computed(str(exc), ['fluid'])
    ad = hal['coolprop']
    g = m / (0.25 * math.pi * d * d)
    h0 = hal['h_J_kg'] + 0.5 * (g / hal['rho_kg_m3']) ** 2
    p, x, v = hal['p_Pa'], 0.0, 1.0 / hal['rho_kg_m3']
    p_uc = PropsSI('ptriple', ad)
    dp = max(f * boy / d * 0.5 * g * g * v / steps, hal['p_Pa'] * 1e-6)
    yol = [(0.0, p, hal['quality'])]
    t_kaynama = None

    def ozgul_hacim(basinc, konum, tahmin):
        # h = h0 - G²v²/2 ile v(p) sabit noktası
        hv = tahmin
        for _ in range(50):
            h = h0 + q * konum / m - 0.5 * (g * hv) ** 2
            yeni = 1.0 / _props('D', 'P', basinc, 'H', h, ad)
            if abs(yeni - hv) <= 1e-11 * yeni:
                return yeni, h
            hv = yeni
        return hv, h
    while True:
        p2 = p - dp
        if p2 <= 1.01 * p_uc:
            return {'status': 'choked', 'reason': 'the pressure falls to the '
                    'triple point before the line ends',
                    'length_reached_m': x, 'inlet_state': hal}
        v2, h2 = ozgul_hacim(p2, x, v)
        # Momentum: Δp_sürtünme = dp - G²(v2 - v)
        kalan = dp - g * g * (v2 - v)
        if kalan <= 0.0:
            return {'status': 'choked',
                    'reason': ('the flow chokes inside the line: this mass '
                               'flow cannot pass at this inlet pressure'),
                    'length_reached_m': x, 'exit_pressure_Pa': p,
                    'inlet_state': hal}
        dx = kalan / (f / d * 0.25 * g * g * (v + v2))
        if x + dx >= boy:
            oran = (boy - x) / dx
            p_son = p - oran * dp
            v_son, h_son = ozgul_hacim(p_son, boy, v2)
            break
        x, p, v = x + dx, p2, v2
        kalite = _props('Q', 'P', p, 'H', h2, ad)
        kalite = min(max(kalite, 0.0), 1.0) if 0.0 <= kalite <= 1.0 else 0.0
        if kalite > 0.0 and t_kaynama is None:
            t_kaynama = x
        yol.append((x, p, kalite))
    kalite = _props('Q', 'P', p_son, 'H', h_son, ad)
    kalite = kalite if 0.0 <= kalite <= 1.0 else 0.0
    yol.append((boy, p_son, kalite))
    return {'status': 'computed', 'exit_pressure_Pa': p_son,
            'exit_quality': kalite, 'exit_density_kg_m3': 1.0 / v_son,
            'exit_velocity_m_s': g * v_son,
            'boiling_starts_at_m': t_kaynama,
            'profile': [list(map(float, s)) for s in yol],
            'inlet_state': hal, 'not_modelled': dict(NOT_MODELLED)}


def self_pressurised_feed(*, fluid: str, tank_temperature_K: float,
                          line_diameter_m: float, line_length_m: float,
                          friction_factor: float, injector_area_m2: float,
                          discharge_coefficient: float,
                          chamber_pressure_Pa,
                          tank_pressure_Pa: Optional[float] = None,
                          loss_coefficient: float = 0.0,
                          steps: int = 80) -> Dict:
    """Kendinden basınçlı besleme: tank → hat → enjektör, kararlı denge.

    Tank çıkışı doymuş sıvıdır (``tank_pressure_Pa`` verilmezse) ya da gazla
    aşırı basınçlandırılmıştır. Hat HEM ile yürünür; enjektöre iki fazlı
    varan akış HEM, sıvı varan akış NHNE ile geçer. ``loss_coefficient``
    vana/dirsek kaybıdır, eşdeğer boya çevrilip hatta YAYILIR (K·D/f).
    ``chamber_pressure_Pa`` sayı ya da debinin işlevi olabilir (oda bağı).
    """
    d = require_positive(line_diameter_m, 'line_diameter_m', '[m]')
    f = require_positive(friction_factor, 'friction_factor', '[-]')
    boy = (require_positive(line_length_m, 'line_length_m', '[m]')
           + require_non_negative(loss_coefficient, 'loss_coefficient',
                                  '[-]') * d / f)
    cda = (require_positive(injector_area_m2, 'injector_area_m2', '[m^2]')
           * require_positive(discharge_coefficient, 'discharge_coefficient',
                              '[-]'))
    try:
        ad = _name(fluid)
        t = require_positive(tank_temperature_K, 'tank_temperature_K', '[K]')
        if t >= PropsSI('Tcrit', ad):
            raise ValueError('the tank is above the critical temperature: '
                             'there is no liquid to feed')
        p_sat = _props('P', 'T', t, 'Q', 0.0, ad)
        doygun = tank_pressure_Pa is None
        p_t = p_sat if doygun else tank_pressure_Pa
        giris = ({'quality': 0.0} if doygun else {'temperature_K': t})
        tank = liquid_state(fluid, pressure_Pa=p_t, **giris)
    except ValueError as exc:
        return not_computed(str(exc), ['fluid'])
    oda = (chamber_pressure_Pa if callable(chamber_pressure_Pa)
           else lambda m: chamber_pressure_Pa)

    def hat(m):
        return flashing_line(fluid=fluid, inlet_pressure_Pa=p_t,
                             mass_flow_kg_s=m, diameter_m=d, length_m=boy,
                             friction_factor=f, steps=steps, **giris)

    def enjektor(cikis, m):
        p, x = cikis['exit_pressure_Pa'], cikis['exit_quality']
        g = m / (0.25 * math.pi * d * d)
        # Enjektör ağzında hat hız yükü durgun hâle eklenir (küçük terim).
        if x > 0.0:
            hal = liquid_state(fluid, pressure_Pa=p, quality=x)
        else:
            h = tank['h_J_kg'] - 0.5 * (g / cikis['exit_density_kg_m3']) ** 2
            t_c = _props('T', 'P', p, 'H', h, ad)
            hal = liquid_state(fluid, pressure_Pa=p, temperature_K=t_c)
        p_c = require_positive(oda(m), 'chamber_pressure_Pa', '[Pa]')
        if p_c >= p:
            return {'G': 0.0, 'choked': False, 'p_station_Pa': p_c}, hal, p_c
        return ((hem_flux if x > 0.0 else nhne_flux)(hal, p_c), hal, p_c)

    def fark(m):
        c = hat(m)
        if c['status'] != 'computed':
            return -m                 # hat bu debiyi geçiremez
        return cda * enjektor(c, m)[0]['G'] - m
    ust = cda * spi_flux(tank['rho_kg_m3'], p_t)
    alt = 1e-4 * ust
    if fark(alt) <= 0.0:
        return not_computed('the chamber pressure is not below the pressure '
                            'delivered to the injector: no forward flow',
                            ['chamber_pressure_Pa'])
    m = brentq(fark, alt, ust, xtol=1e-7 * ust, rtol=1e-9)
    c = hat(m)
    if c['status'] != 'computed':
        return {'status': 'choked', 'reason': 'the feed line itself chokes '
                'before the injector; enlarge the line',
                'mass_flow_kg_s': m, 'tank_pressure_Pa': p_t}
    e, hal, p_c = enjektor(c, m)
    return {'status': 'computed', 'mass_flow_kg_s': m,
            'tank_pressure_Pa': p_t, 'vapor_pressure_Pa': p_sat,
            'injector_inlet_pressure_Pa': c['exit_pressure_Pa'],
            'injector_inlet_quality': c['exit_quality'],
            'line_loss_Pa': p_t - c['exit_pressure_Pa'],
            'boiling_starts_at_m': c['boiling_starts_at_m'],
            'chamber_pressure_Pa': p_c, 'injector_choked': e['choked'],
            'injector_model': 'hem' if c['exit_quality'] > 0.0 else 'nhne',
            'lossless_mass_flow_kg_s': cda * nhne_flux(
                tank, min(p_c, 0.999 * p_t))['G'],
            'not_modelled': dict(NOT_MODELLED)}
