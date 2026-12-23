"""Yeniden ateşleme bütçesi: her ateşlemede ne harcanır, kaç kez yanar.

Beş kaynak ayrı ayrı sayılır; en küçüğü ateşleme sayısını belirler:

    settling     itici oturtma: ivme a = F/m ile h kadar düşme,
                 t = k·√(2h/a); m = F·t/(g0·Isp)
    chilldown    hat ve pompa soğutma: metal ısısı M·∫c dT; soğutan itici iki
                 sınır arasında kalır — yalnız gizli ısı (en çok tüketim) ve
                 gazın metal sıcaklığına kadar ısınması (en az tüketim)
    pressurant   boşalan hacmi dolduran gaz; şişe basıncı politropik iner
    igniter      ateşleyici sayısı ya da kıvılcım enerjisi
    propellant   görev iticisi

Durmadan sonra ısı geri yürümesi (soak-back): sıcak gövde (oda/nozul) ile
enjektör–hat düğümü arasında iletim, dışarıya kayıp; doğrusal iki düğüm,
kapalı form. Düğüm sıcaklığı itici basıncındaki doyma sıcaklığını geçerse
buhar kilidi: hat yeniden soğutulmadan ateşlenemez.

Dayanaklar: enerji ve ideal gaz bağıntıları burada türetilir; akışkan
özellikleri CoolProp (HEOS). Oturtma süresindeki k (sıçramanın sönmesi için
serbest düşme süresinin katı) girdidir: varsayılan YOK. Kullanıcıya görünen
metinler İngilizcedir. Ürüne bağlı değildir.
"""

import math
from typing import Callable, Dict, List, Optional, Sequence, Union

import numpy as np

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive)
from hrma.analysis.engine_transient import warning_record
from hrma.constants import R_UNIVERSAL
from hrma.constants import g0 as G0

__all__ = ['NOT_MODELLED', 'chilldown_consumption', 'pressurant_budget',
           'restart_budget', 'settling_burn', 'soak_back',
           'transient_losses', 'vapor_lock']

NOT_MODELLED = {
    'settling': (
        'Free fall of the liquid with a supplied multiple. Slosh damping, '
        'geysering and bubble rise are NOT solved.'),
    'chilldown': (
        'Only an energy balance: the real consumption lies between the two '
        'published bounds; the time and the flow regime are NOT solved.'),
    'pressurant': (
        'The gas enters at the supplied tank-gas temperature. Condensation, '
        'evaporation of the propellant and solubility are NOT modelled.'),
    'soak_back': (
        'Two lumped nodes with constant conductances. Radiation is only '
        'included if it is inside the supplied conductance.'),
    'engine_wear': (
        'Life limits of the chamber, the seals and the bearings are NOT part '
        'of this budget.'),
}
#: CoolProp adları (``liquid_two_phase`` ile aynı eşleme + yakıtlar).
FLUIDS = {'lox': 'Oxygen', 'lh2': 'ParaHydrogen', 'methane': 'Methane',
          'n2o': 'NitrousOxide', 'ethanol': 'Ethanol', 'water': 'Water',
          'ammonia': 'Ammonia', 'propane': 'n-Propane'}


def _akiskan(ad: str) -> str:
    try:
        return FLUIDS[str(ad).lower()]
    except KeyError:
        raise ValueError(
            f"no equation of state for '{ad}'; known: "
            + ', '.join(sorted(FLUIDS))) from None


def _eksik(d: Optional[Dict], adlar: Sequence[str]) -> List[str]:
    return [a for a in adlar if (d or {}).get(a) is None]


def _yok(neden: str, eksik: List[str]) -> Dict:
    return {'status': 'not_evaluated', 'basis': neden, 'missing': eksik}


# ===========================================================================
def settling_burn(*, thrust_N: float, vehicle_mass_kg: float,
                  liquid_travel_m: float, specific_impulse_s: float,
                  settling_multiple: float) -> Dict:
    """Oturtma itkisinin süresi ve tüketimi."""
    f = require_positive(thrust_N, 'thrust_N', '[N]')
    a = f / require_positive(vehicle_mass_kg, 'vehicle_mass_kg', '[kg]')
    t1 = math.sqrt(2.0 * require_positive(liquid_travel_m, 'liquid_travel_m',
                                          '[m]') / a)
    t = t1 * require_positive(settling_multiple, 'settling_multiple', '[-]')
    return {'status': 'ok', 'acceleration_m_s2': a, 'free_fall_s': t1,
            'duration_s': t, 'propellant_kg': f * t / (
                G0 * require_positive(specific_impulse_s,
                                      'specific_impulse_s', '[s]')),
            'basis': 'free fall over the liquid travel times the supplied '
                     'multiple'}


def chilldown_consumption(*, fluid: str, pressure_Pa: float,
                          inlet_temperature_K: float, metal_mass_kg: float,
                          metal_specific_heat: Union[
                              float, Callable[[float], float]],
                          metal_temperature_K: float,
                          final_temperature_K: Optional[float] = None
                          ) -> Dict:
    """Metali soğutan itici kütlesi: iki enerji sınırı.

    ``metal_specific_heat`` sayı ya da c(T) [J/(kg·K)]; paslanmaz çelik
    kriyojenik aralıkta sabit değildir, c(T) verilmesi beklenir. Son
    sıcaklık verilmezse doyma sıcaklığıdır.
    """
    import CoolProp.CoolProp as CP
    ad = _akiskan(fluid)
    p = require_positive(pressure_Pa, 'pressure_Pa', '[Pa]')
    m = require_positive(metal_mass_kg, 'metal_mass_kg', '[kg]')
    if p >= CP.PropsSI('Pcrit', ad):
        raise ValueError('chilldown at a supercritical pressure has no '
                         'latent heat; supply the pressure of the vent path')
    ts = CP.PropsSI('T', 'P', p, 'Q', 0, ad)
    tl = require_positive(inlet_temperature_K, 'inlet_temperature_K')
    if tl > ts + 1e-9:
        raise ValueError('the inlet is not liquid at this pressure')
    tm = require_positive(metal_temperature_K, 'metal_temperature_K')
    son = ts if final_temperature_K is None else final_temperature_K
    if not ts <= son:
        raise ValueError('the metal cannot be colder than the boiling '
                         'propellant')
    out = {'fluid': fluid, 'saturation_temperature_k': ts,
           'metal_initial_k': tm, 'metal_final_k': son}
    if tm <= son:
        return {**out, 'status': 'ok', 'heat_j': 0.0, 'minimum_kg': 0.0,
                'maximum_kg': 0.0, 'basis': 'the metal is already cold'}
    c = metal_specific_heat
    n = 400
    t = np.linspace(son, tm, 2 * n + 1)
    cp = np.array([float(c(x)) if callable(c) else float(c) for x in t])
    if np.any(cp <= 0.0):
        raise ValueError('metal_specific_heat must be positive')
    # Dilim başına ısı (Simpson); gaz çıkışı yerel metal sıcaklığında
    dt = (tm - son) / n
    dq = m * dt / 6.0 * (cp[:-2:2] + 4.0 * cp[1::2] + cp[2::2])
    q = float(dq.sum())
    hl = (CP.PropsSI('H', 'P', p, 'T', tl, ad) if tl < ts - 1e-6
          else CP.PropsSI('H', 'P', p, 'Q', 0, ad))
    hg = CP.PropsSI('H', 'P', p, 'Q', 1, ad)
    orta = t[1::2]
    h = np.array([hg if x <= ts + 1e-6 else CP.PropsSI(
        'H', 'P', p, 'T', float(x), ad) for x in orta])
    dm = dq / (h - hl)
    return {**out, 'status': 'ok', 'heat_j': q,
            'maximum_kg': q / (hg - hl), 'minimum_kg': float(dm.sum()),
            'energy_closure': abs(float((dm * (h - hl)).sum()) / q - 1.0),
            'basis': 'energy balance of the hardware: upper bound uses the '
                     'latent heat only, lower bound lets the vapour leave at '
                     'the local metal temperature'}


def soak_back(*, hot_mass_kg: float, hot_specific_heat: float,
              hot_temperature_K: float, node_mass_kg: float,
              node_specific_heat: float, node_temperature_K: float,
              conductance_W_K: float, node_loss_W_K: float = 0.0,
              hot_loss_W_K: float = 0.0,
              environment_temperature_K: float = 293.15,
              coast_s: float = 0.0, points: int = 400) -> Dict:
    """Durmadan sonra ısının enjektör/hat düğümüne yürümesi (kapalı form).

    C_h·dT_h/dt = -K(T_h - T_n) - K_h(T_h - T_ç)
    C_n·dT_n/dt = +K(T_h - T_n) - K_n(T_n - T_ç)
    """
    ch = require_positive(hot_mass_kg, 'hot_mass_kg') * require_positive(
        hot_specific_heat, 'hot_specific_heat')
    cn = require_positive(node_mass_kg, 'node_mass_kg') * require_positive(
        node_specific_heat, 'node_specific_heat')
    k = require_positive(conductance_W_K, 'conductance_W_K')
    kn = require_non_negative(node_loss_W_K, 'node_loss_W_K')
    kh = require_non_negative(hot_loss_W_K, 'hot_loss_W_K')
    te = require_positive(environment_temperature_K,
                          'environment_temperature_K')
    a = np.array([[-(k + kh) / ch, k / ch], [k / cn, -(k + kn) / cn]])
    w, v = np.linalg.eig(a)
    # Kayıpsız halde bir özdeğer tam sıfırdır; yuvarlama artığı üstelde
    # sahte büyüme verir
    w[np.abs(w) < 1e-12 * np.max(np.abs(w))] = 0.0
    x0 = np.array([hot_temperature_K, node_temperature_K]) - te
    c = np.linalg.solve(v, x0)

    def an(t):
        return te + (v * np.exp(np.outer(np.atleast_1d(t), w))[:, None, :]
                     ) @ c
    # Tepe: dT_n/dt = 0 (iki üstel) kapalı biçimde
    b = v[1] * c * w
    tepe = 0.0
    if b[0] * b[1] < 0.0 and w[0] != w[1]:
        z = math.log(-b[1] / b[0]) / (w[0] - w[1])
        tepe = max(z, 0.0)
    sonsuz = tepe == 0.0 and kn == kh == 0.0
    ufuk = max(coast_s, 3.0 * tepe, 5.0 / float(np.min(np.abs(
        w[w != 0.0]))))
    t = np.linspace(0.0, ufuk, points)
    s = an(t)
    if tepe > 0.0:
        pik = float(an(tepe)[0, 1])
    elif sonsuz:          # kayıpsız: ortak sıcaklığa yakınsar
        pik = (ch * hot_temperature_K + cn * node_temperature_K) / (ch + cn)
    else:
        pik = float(node_temperature_K)
    son = an(coast_s)[0]
    return {'status': 'ok', 't_s': t, 'hot_temperature_k': s[:, 0],
            'node_temperature_k': s[:, 1], 'node_peak_k': pik,
            'node_peak_time_s': (math.inf if sonsuz else tepe),
            'hot_at_restart_k': float(son[0]),
            'node_at_restart_k': float(son[1]),
            'time_constants_s': sorted(float(-1.0 / z) for z in w
                                       if z != 0.0),
            'basis': 'two lumped nodes, linear conductances, closed form'}


def vapor_lock(*, fluid: str, pressure_Pa: float,
               node_temperature_K: float,
               node_peak_K: Optional[float] = None) -> Dict:
    """Düğüm sıcaklığı itici basıncındaki doyma sıcaklığını geçiyor mu?"""
    import CoolProp.CoolProp as CP
    ad = _akiskan(fluid)
    p = require_positive(pressure_Pa, 'pressure_Pa', '[Pa]')
    pc = CP.PropsSI('Pcrit', ad)
    if p >= pc:
        ts, tur = CP.PropsSI('Tcrit', ad), 'critical temperature'
    else:
        ts, tur = CP.PropsSI('T', 'P', p, 'Q', 0, ad), \
            'saturation temperature'
    tepe = node_temperature_K if node_peak_K is None else node_peak_K
    kilit = node_temperature_K >= ts
    out = {'status': 'ok', 'fluid': fluid, 'boiling_temperature_k': ts,
           'margin_k': ts - node_temperature_K, 'vapor_lock': kilit,
           'boils_during_coast': tepe >= ts, 'pressure_to_suppress_bar': None,
           'basis': f'node temperature against the {tur} at the feed '
                    'pressure (CoolProp)'}
    if kilit and node_temperature_K < CP.PropsSI('Tcrit', ad):
        out['pressure_to_suppress_bar'] = CP.PropsSI(
            'P', 'T', node_temperature_K, 'Q', 0, ad) / 1e5
    return out


def pressurant_budget(*, tank_pressure_Pa: float, expelled_volume_m3: float,
                      tank_gas_temperature_K: float, gas_molar_mass: float,
                      bottle_volume_m3: float, bottle_pressure_Pa: float,
                      bottle_temperature_K: float,
                      minimum_bottle_pressure_Pa: float,
                      polytropic_exponent: float = 1.0,
                      compressibility: float = 1.0) -> Dict:
    """Bir ateşlemenin gazı ve şişenin yettiği toplam hacim.

    m = p·V/(R·T). Şişe p_min'e inene kadar politropik boşalır:
    m_verilen = m0·(1 - (p_min/p0)^(1/n)).
    """
    r = R_UNIVERSAL / require_positive(gas_molar_mass, 'gas_molar_mass',
                                       '[kg/kmol]')
    n = require_positive(polytropic_exponent, 'polytropic_exponent')
    p0 = require_positive(bottle_pressure_Pa, 'bottle_pressure_Pa')
    pm = require_positive(minimum_bottle_pressure_Pa,
                          'minimum_bottle_pressure_Pa')
    if pm >= p0:
        raise ValueError('the bottle starts below its minimum pressure')
    m0 = p0 * require_positive(bottle_volume_m3, 'bottle_volume_m3') / (
        require_positive(compressibility, 'compressibility') * r
        * require_positive(bottle_temperature_K, 'bottle_temperature_K'))
    ver = m0 * (1.0 - (pm / p0) ** (1.0 / n))
    yakim = require_positive(tank_pressure_Pa, 'tank_pressure_Pa') \
        * require_positive(expelled_volume_m3, 'expelled_volume_m3') \
        / (r * require_positive(tank_gas_temperature_K,
                                'tank_gas_temperature_K'))
    return {'status': 'ok', 'gas_per_burn_kg': yakim, 'loaded_kg': m0,
            'usable_kg': ver, 'burns': ver / yakim,
            'final_bottle_temperature_k': bottle_temperature_K
            * (pm / p0) ** ((n - 1.0) / n),
            'basis': 'ideal gas in the tank, polytropic bottle blowdown to '
                     'the supplied minimum pressure'}


def transient_losses(*, start: Dict, shutdown: Dict,
                     specific_impulse_s: float,
                     shutdown_signal_s: float) -> Dict:
    """Başlatma ve kapatmada itkiye dönmeyen itici [kg].

    ``engine_transient`` sonuçlarından: giren itici - ∫F dt/(g0·Isp).
    Başlatma %90 basınca kadar, kapatma sinyalden kayıt sonuna kadar
    sayılır. Odaya girmeyen dolum itici (manifold) ayrıca eklenir: her
    kapanışta boşalır, her başlatmada yeniden dolar. Kapatma kaybı eksi
    çıkabilir: başlatmada odayı dolduran itici kapanışta itkiye döner.
    """
    isp = require_positive(specific_impulse_s, 'specific_impulse_s', '[s]')

    def kayip(r, t0, t1):
        h, f = r['history'], np.asarray(r['thrust_n'])[1:]
        dt = r['network']['numerics']['dt_s']
        sec = (h['t_s'] > t0) & (h['t_s'] <= t1)
        giren = dt * float((h['oxidizer_in_kg_s'] + h['fuel_in_kg_s'])[
            sec].sum())
        return giren - dt * float(f[sec].sum()) / (G0 * isp)
    son = start.get('time_to_90_percent_s')
    if (son is None or start.get('thrust_n') is None
            or shutdown.get('thrust_n') is None):
        return _yok('the start never reached 90 % pressure or a nozzle is '
                    'missing', ['start'])
    dolum = sum(b.capacity_kg for b in start.get('injectors', ()))
    return {'status': 'ok', 'start_loss_kg': kayip(start, 0.0, son),
            'shutdown_loss_kg': kayip(shutdown, shutdown_signal_s, math.inf),
            'dome_fill_kg': dolum,
            'basis': 'propellant that entered the chamber minus the impulse '
                     'equivalent at the supplied steady specific impulse'}


# ===========================================================================
def restart_budget(*, burn: Dict, settling: Optional[Dict] = None,
                   chilldown: Optional[List[Dict]] = None,
                   pressurant: Optional[Dict] = None,
                   igniter: Optional[Dict] = None,
                   propellant: Optional[Dict] = None,
                   soak: Optional[Dict] = None,
                   feed: Optional[List[Dict]] = None) -> Dict:
    """Bütün kaynakları toplar; ateşleme sayısını ve belirleyeni yazar.

    burn        {'propellant_kg': ana yanışın tüketimi, 'start_loss_kg',
                 'shutdown_loss_kg'} (geçici rejimden)
    settling    ``settling_burn`` girdisi + 'available_kg' (ayrı itici) ya
                 da 'from_main_tank': True
    chilldown   ``chilldown_consumption`` girdileri listesi; 'bound'
                 'maximum' (varsayılan, emniyetli) ya da 'minimum'. İlk
                 ateşleme verilen metal sıcaklığından, sonrakiler
                 'restart_metal_temperature_K' ya da ``soak``tan
    pressurant  ``pressurant_budget`` girdisi
    igniter     {'units': sayı} ya da {'energy_per_start_J', 'stored_J'}
    propellant  {'usable_kg'}
    soak, feed  ``soak_back`` girdisi ve buhar kilidi bakılacak hatlar
                 [{'fluid', 'pressure_Pa'}]

    İlk ateşleme de sayılır: ``ignitions`` toplam, ``restarts`` = -1 eksiği.
    """
    eksik = _eksik(burn, ('propellant_kg', 'start_loss_kg',
                          'shutdown_loss_kg'))
    if eksik:
        return {**_yok('the main burn and its start and shutdown losses are '
                       'needed', ['burn.' + e for e in eksik]),
                'warnings': []}
    kaynak, uyari, out = {}, [], {}

    def uyar(kod, metin, **k):
        uyari.append(warning_record('restart.' + kod, metin, **k))
    kalemler = {'main_burn_kg': burn['propellant_kg'],
                'start_loss_kg': burn['start_loss_kg'],
                'shutdown_loss_kg': burn['shutdown_loss_kg']}
    dugum = None
    if soak is not None:
        s = soak_back(**soak)
        out['soak_back'] = s
        dugum = s['node_at_restart_k']
        out['vapor_lock'] = [vapor_lock(
            fluid=f['fluid'], pressure_Pa=f['pressure_Pa'],
            node_temperature_K=dugum, node_peak_K=s['node_peak_k'])
            for f in feed or []]
        for f in out['vapor_lock']:
            if f['vapor_lock']:
                uyar(
                    'vapor_lock', f"the {f['fluid']} node is {-f['margin_k']:.1f} K above "
                    'its boiling point at restart: the line must be chilled '
                    'or purged before ignition', severity='critical',
                    excess_k=-f['margin_k'])
    else:
        out['soak_back'] = _yok('no soak-back data were supplied', ['soak'])
        uyar('soak_back_missing',
             'heat soak-back after shutdown was not evaluated')
    if settling is not None:
        g = {k: v for k, v in settling.items()
             if k not in ('available_kg', 'from_main_tank')}
        o = out['settling'] = settling_burn(**g)
        if settling.get('from_main_tank'):
            kalemler['settling_kg'] = o['propellant_kg']
        elif settling.get('available_kg') is not None:
            kaynak['settling'] = 1.0 + settling['available_kg'] \
                / o['propellant_kg']      # ilk ateşleme yerde/oturmuş
        else:
            uyar('settling_source_missing',
                 'the settling propellant source was not supplied')
    else:
        out['settling'] = _yok('no settling data were supplied',
                               ['settling'])
        uyar('settling_missing', 'propellant settling was not evaluated')
    ilk = yeni = 0.0
    if chilldown:
        satir = []
        for c in chilldown:
            c = dict(c)
            tr = c.pop('restart_metal_temperature_K', dugum)
            sinir = c.pop('bound', 'maximum') + '_kg'
            a = chilldown_consumption(**c)
            if tr is None:
                b = a
                uyar('restart_metal_unknown',
                     'the restart metal temperature is unknown: the '
                     'first-start value was used')
            else:
                b = chilldown_consumption(**{**c, 'metal_temperature_K': max(
                    tr, a['saturation_temperature_k'])})
            ilk, yeni = ilk + a[sinir], yeni + b[sinir]
            satir.append({'first': a, 'restart': b, 'bound': sinir})
        out['chilldown'] = satir
    else:
        out['chilldown'] = _yok('no hardware mass to chill was supplied',
                                ['chilldown'])
        uyar('chilldown_missing', 'chilldown consumption was not evaluated')
    kalemler['chilldown_kg'] = yeni
    atesleme_kg = sum(kalemler.values())
    if propellant and propellant.get('usable_kg') is not None:
        ilk_kg = atesleme_kg - yeni + ilk - kalemler.get('settling_kg', 0.0)
        kalan = propellant['usable_kg'] - ilk_kg
        kaynak['propellant'] = (1.0 + kalan / atesleme_kg if kalan >= 0.0
                                else propellant['usable_kg'] / ilk_kg)
    if pressurant is not None:
        out['pressurant'] = pressurant_budget(**pressurant)
        kaynak['pressurant'] = out['pressurant']['burns']
    if igniter is not None:
        if igniter.get('units') is not None:
            kaynak['igniter'] = float(igniter['units'])
        elif not _eksik(igniter, ('energy_per_start_J', 'stored_J')):
            kaynak['igniter'] = igniter['stored_J'] \
                / igniter['energy_per_start_J']
    degerlenmeyen = [k for k in ('propellant', 'pressurant', 'igniter',
                                 'settling') if k not in kaynak
                     and not (k == 'settling' and 'settling_kg' in kalemler)]
    if degerlenmeyen:
        uyar('resources_missing', 'resources without data do not limit the '
             'count: ' + ', '.join(degerlenmeyen), resources=degerlenmeyen)
    out.update(per_restart_kg=kalemler, per_restart_total_kg=atesleme_kg,
               overhead_fraction=1.0 - burn['propellant_kg'] / atesleme_kg,
               warnings=uyari, not_modelled=dict(NOT_MODELLED),
               source='hrma.analysis.engine_restart.restart_budget')
    if not kaynak:
        return {**out, 'status': 'not_evaluated', 'ignitions': None,
                'basis': 'no resource was supplied, so nothing limits the '
                         'number of ignitions'}
    en = min(kaynak, key=kaynak.get)
    # Kayan nokta: tam bölünen kaynak bir eksik sayılmasın
    n = int(math.floor(kaynak[en] * (1.0 + 1e-12)))
    return {**out, 'status': 'ok', 'ignitions': n, 'restarts': max(n - 1, 0),
            'limiting': en, 'resources': kaynak,
            'basis': 'smallest of the supplied resources; the first ignition '
                     'is included'}
