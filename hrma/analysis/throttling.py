"""Kararlı kısma haritası: emniyetli en düşük itki ve onu belirleyen sınır.

Değişken x = toplam itici debisinin anma debisine oranıdır (O/F sabit).
Oda basıncı p_c = ṁ·c*/A_t. Her x'te ayrı ayrı bakılan sınırlar:

    injector_stiffness  en düşük Δp_enj/p_c < verilen oran
    low_frequency       besleme–yanma döngüsü kararsız (NASA TN D-3080
                        karakteristik denklemi, ``chugging_analysis``)
    cooling             soğutucu çıkışı sınır sıcaklığın üstünde
    nozzle_separation   nozulda ayrılma (``hrma.flow.separation``)
    pump_stability      sabit devir eğrisinin eğimi sıfır (dH/dQ = 0):
                        NASA SP-8107 §2.1.1.5, Şekil 12
    hibritte ayrıca     oxidizer_flux, mixture_ratio

Bir sınırın girdisi yoksa sınır ``not_evaluated`` yazılır ve en düşük itki
"değerlendirilen sınırlar içinde" etiketi alır; sessizce geçilmez.

Kısma yöntemleri (enjektör düşümünün x ile değişimi)::

    single_valve   sabit alan:   Δp = Δp0·x²
    dual_manifold  x < x_s'de yalnız birincil manifold: Δp = Δp0·(x/f)²
    pintle         alan debiyi izler: Δp = Δp0, alan alt sınırına kadar
    gas_injection  sıvıya gaz karıştırılır; homojen karışımın özgül hacmi
                   artar: Δp = Δp0·x²·v_k/v_s

Oda modeli (``chamber_model``): TN D-3080 gaz sıcaklığını sabit alır.
Gerçekte basınç yükselince gaz ısınır (izentropik), oda daha çabuk cevap
verir ve sınır yükselir. 'adiabatic' (varsayılan, emniyetli yön) bunu
katar; iki sınır ve deney bandı ``low_frequency_limits``te yan yana durur; ``engine_transient``in zaman çözümüyle aynı sınırı verir::

    δp/p = δṁ/ṁ / [1 + θs - ((γ-1)/γ)·θs·(θs + 1/2)/(1 + θs)]

Pompa noktası: devir, istenen basma basıncına uyar (türbinle kısma); sabit
devirde vanayla kısmada pompa eğrisi üzerinde kalınır, bu harita onu çözmez.

Verim kaybı üç parçadır: nozul (C_F, ayrılma dâhil) her zaman hesaplanır;
ayrışmanın düşük basınçta artması ``equilibrium_c_star_ratio`` ile (CEA);
karışma/buharlaşma kaybı yalnız ``c_star_efficiency_ratio`` verilirse.

Soğutma ölçeği: gaz tarafı ısı akısı p_c^0,8 (Bartz biçimi, NASA SP-125),
soğutucu debisi x: ΔT = ΔT0·(p_c/p_c0)^0,8/x. Kullanıcıya görünen metinler
İngilizcedir. Ürüne bağlı değildir.
"""

import math
from typing import Callable, Dict, List, Optional

import numpy as np

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive)
from hrma.analysis.liquid_network import chugging_analysis
from hrma.analysis.engine_transient import (NozzleThrust, anchored_thrust,
                                            main_chamber_flow,
                                            warning_record)
from hrma.constants import P_SEA_LEVEL_PA, R_UNIVERSAL
from hrma.constants import g0 as G0
from hrma.flow.separation import assess_separation

__all__ = ['METHODS', 'NOT_MODELLED', 'adiabatic_chamber_factor',
           'compare_methods',
           'equilibrium_c_star_ratio', 'hybrid_throttle',
           'injector_drop_ratio', 'liquid_throttle', 'liquid_throttle_input',
           'pump_operating_point']

METHODS = ('single_valve', 'dual_manifold', 'pintle', 'gas_injection')
#: Gaz tarafı ısı akısının basınç üssü (Bartz; NASA SP-125 Eş. 4-13).
HEAT_FLUX_PRESSURE_EXPONENT = 0.8
#: Taranan en düşük debi oranı; altı "sınır bulunmadı" sayılır.
LOWEST_FLOW_FRACTION = 0.01
#: Deneyde sınırdaki enjektör düşümü / bu modelin (sabit sıcaklıklı oda,
#: tek ölü zaman) istediği düşüm: NASA TN D-5303, yapılandırma A–D'nin sekiz
#: sınır noktasının en küçük ve en büyük oranı (0,608 ve 1,460; ortanca hata
#: %28). Koşum: docs/scofield/raw/OH/V310/kararsizlik-onarim/chug_tnd5303.py.
#: Model C'de EMNİYETSİZ yöndedir (deney %46 daha çok düşüm istedi).
CHUG_EXPERIMENT_RATIO = (0.608, 1.460)

NOT_MODELLED = {
    'mixing_loss': (
        'The loss of mixing and vaporization at low injection velocity is '
        'NOT predicted. Only the equilibrium c* and the thrust coefficient '
        'change; supply c_star_efficiency_ratio(x) from tests to include '
        'it.'),
    'combustion_delay': (
        'The combustion delay follows delay_exponent; with the default 0 it '
        'stays at its design value, while in reality it grows as the '
        'injection velocity falls. The low-frequency limit is then '
        'optimistic.'),
    'rotor_and_valve_dynamics': (
        'Every point is a steady state; the path between two throttle '
        'settings (valve and pump response) is NOT part of this map.'),
    'acoustic': 'High-frequency instability is NOT part of this map.',
    'coolant_phase': (
        'The coolant limit is a bulk temperature. Two-phase cooling, flow '
        'maldistribution between channels and the local wall temperature '
        'are NOT solved.'),
}


def injector_drop_ratio(method: str, x: float, options: Dict,
                        circuit: Dict, chamber_pressure_Pa: float) -> float:
    """Δp(x)/Δp0; yönteme göre."""
    if method == 'single_valve':
        return x * x
    if method == 'dual_manifold':
        f = require_positive(options['primary_area_fraction'],
                             'primary_area_fraction')
        if f >= 1.0:
            raise ValueError('primary_area_fraction must be below 1')
        return (x / f) ** 2 if x <= options['switch_fraction'] else x * x
    if method == 'pintle':
        a = require_positive(options['minimum_area_fraction'],
                             'minimum_area_fraction')
        if a > 1.0:
            raise ValueError('minimum_area_fraction must not exceed 1')
        return 1.0 if x >= a else (x / a) ** 2
    if method == 'gas_injection':
        y = options['gas_mass_fraction']
        y = float(y(x)) if callable(y) else float(y)
        require_non_negative(y, 'gas_mass_fraction')
        if y == 0.0:
            return x * x
        rho = circuit['density_kg_m3']
        rg = R_UNIVERSAL / options['gas_molar_mass'] \
            * options['gas_temperature_K']
        # Gaz yoğunluğu enjektör GİRİŞ basıncında: p_g = p_c + Δp (örtük)
        dp0 = circuit['injector_drop_Pa']
        oran = x * x
        for _ in range(200):
            vk = y * rg / (chamber_pressure_Pa + dp0 * oran) + (1.0 - y) / rho
            yeni = x * x * vk * rho
            if abs(yeni - oran) <= 1e-13 * yeni:
                break
            oran = 0.5 * (oran + yeni)
        return oran
    raise ValueError(f"method must be one of {', '.join(METHODS)}")


def equilibrium_c_star_ratio(*, oxidizer: str, fuel: str,
                             mixture_ratio: float,
                             design_pressure_Pa: float
                             ) -> Callable[[float], float]:
    """c*(p)/c*(p_tasarım): düşük basınçta artan ayrışmanın kaybı (CEA)."""
    from hrma.engines.cea_bridge import get_combustion_properties
    p0 = require_positive(design_pressure_Pa, 'design_pressure_Pa', '[Pa]')
    # Tasarım basıncı düğümdür: orada oran tam 1
    p = np.unique(np.r_[p0 * np.geomspace(LOWEST_FLOW_FRACTION, 1.2, 24), p0])
    c = []
    for z in np.r_[p, p0]:
        r = get_combustion_properties(fuel, oxidizer, float(z) / 1e5,
                                      mixture_ratio, chamber_cp=False)
        if r.get('source') != 'rocketcea' or not r.get('c_star_m_s'):
            raise ValueError('CEA did not return c* for this propellant pair')
        c.append(r['c_star_m_s'])
    oran, lp = np.array(c[:-1]) / c[-1], np.log(p)
    return lambda x: float(np.interp(math.log(x), lp, oran))


def adiabatic_chamber_factor(s, residence_time_s: float, gamma: float):
    """Adyabatik odanın sabit sıcaklıklı odaya oranı, F(s).

    Kütle: θs(π - τ) = ω - (π - τ/2); enerji: τ(1 + θs) = ((γ-1)/γ)·θs·π
    (π, τ, ω: basınç, sıcaklık ve yanan debinin bağıl bozuntuları).
    F = (1 + θs)/[1 + θs - ((γ-1)/γ)·θs(θs + 1/2)/(1 + θs)];
    s → 0'da 1, s → ∞'da γ.
    """
    z = residence_time_s * np.asarray(s, dtype=complex)
    return (1.0 + z) / (1.0 + z - (gamma - 1.0) / gamma * z * (z + 0.5)
                        / (1.0 + z))


def pump_operating_point(*, head_coefficients, flow_m3_s: float,
                         head_m: float) -> Dict:
    """İstenen (Q, H) için devir oranı n ve durma sınırına uzaklık.

    H = h0·n² + h1·n·Q + h2·Q². Sabit devirde eğim Q_s = -h1·n/(2·h2)'de
    sıfırdır; ``stability_ratio`` = Q/Q_s (1'in altı kararsız kol).
    """
    h0, h1, h2 = (float(z) for z in head_coefficients)
    q = require_positive(flow_m3_s, 'flow_m3_s')
    if head_m <= h2 * q * q:
        # Duran pompadan bile bu debi geçer: tank basıncı besler
        return {'speed_ratio': 0.0, 'zero_slope_flow_m3_s': 0.0,
                'stability_ratio': math.inf}
    d = (h1 * q) ** 2 - 4.0 * h0 * (h2 * q * q - head_m)
    n = (-h1 * q + math.sqrt(d)) / (2.0 * h0)
    qs = -h1 * n / (2.0 * h2)
    return {'speed_ratio': n, 'zero_slope_flow_m3_s': qs,
            'stability_ratio': q / qs if qs > 0.0 else math.inf}


def _sinir(ad, ihlal: Optional[Callable[[float], bool]], neden='',
           hassas: float = 1e-12, tarama: int = 160) -> Dict:
    """İhlalin başladığı en büyük x (tarama + ikiye bölme).

    ``clears_again_below``: ihlalin daha aşağıda kalktığı x (çift manifold
    geçişinden sonra olur); güvenli aralık yine de ilk ihlalde biter.
    """
    if ihlal is None:
        return {'name': ad, 'status': 'not_evaluated', 'flow_fraction': None,
                'basis': neden}
    out = {'name': ad, 'status': 'ok', 'clears_again_below': None,
           'violated_at_full_thrust': False, 'basis': neden}
    if ihlal(1.0):
        return {**out, 'flow_fraction': 1.0, 'violated_at_full_thrust': True}

    def gecis(ust, alt, deger):
        """ihlal(ust) != deger, ihlal(alt) == deger → (ust, alt) daraltılır."""
        while ust - alt > hassas * ust:
            o = 0.5 * (alt + ust)
            alt, ust = (o, ust) if ihlal(o) == deger else (alt, o)
        return ust, alt
    once, bulundu = 1.0, None
    for y in np.geomspace(1.0, LOWEST_FLOW_FRACTION, tarama)[1:]:
        y = float(y)
        if bulundu is None and ihlal(y):
            bulundu = gecis(once, y, True)[0]
        elif bulundu is not None and not ihlal(y):
            return {**out, 'flow_fraction': bulundu,
                    'clears_again_below': gecis(once, y, False)[1]}
        once = y
    if bulundu is None:
        return {**out, 'flow_fraction': 0.0, 'basis': neden + '; not reached '
                f'down to {LOWEST_FLOW_FRACTION:.0%} flow'}
    return {**out, 'flow_fraction': bulundu}


def _hukum(sinirlar: List[Dict], itki: Callable[[float], float],
           nokta: Callable[[float], Dict], fraksiyon) -> Dict:
    deger = [s for s in sinirlar if s['status'] == 'ok']
    eksik = [s['name'] for s in sinirlar if s['status'] != 'ok']
    if not deger:
        return {'status': 'not_evaluated', 'limits': sinirlar,
                'basis': 'no throttling limit could be evaluated',
                'warnings': []}
    en = max(deger, key=lambda s: s['flow_fraction'])
    x = en['flow_fraction']
    bulundu = x > 0.0
    f0 = itki(1.0)
    uyari = []
    if eksik:
        uyari.append(warning_record(
            'throttle.limits_not_evaluated', 'limits without input were not '
            'evaluated: ' + ', '.join(eksik), limits=eksik))
    if en.get('violated_at_full_thrust'):
        uyari.append(warning_record(
            'throttle.violated_at_full_thrust', f"the limit '{en['name']}' "
            'is already violated at full thrust: the engine has no '
            'throttling range by this criterion', 'critical',
            limit=en['name']))
    for s in deger:
        s['thrust_fraction'] = (itki(s['flow_fraction']) / f0
                                if s['flow_fraction'] > 0.0 else 0.0)
    return {'status': 'ok', 'limits': sinirlar,
            'limiting': en['name'] if bulundu else None,
            'minimum_flow_fraction': x if bulundu else None,
            'minimum_thrust_n': itki(x) if bulundu else None,
            'minimum_thrust_fraction': itki(x) / f0 if bulundu else None,
            'throttle_ratio': f0 / itki(x) if bulundu and itki(x) > 0.0
            else None,
            'not_evaluated_limits': eksik,
            'points': [nokta(float(z)) for z in fraksiyon],
            'warnings': uyari, 'not_modelled': dict(NOT_MODELLED)}


def liquid_throttle(engine: Dict, *, method: str = 'single_valve',
                    options: Optional[Dict] = None,
                    fractions=None, low_frequency_band: bool = True) -> Dict:
    """Sıvı motorun kısma haritası.

    ``engine``: chamber_pressure_Pa, throat_area_m2, c_star_m_s,
    residence_time_s, gamma, area_ratio, ambient_pressure_Pa, thrust_N ve
    ``circuits`` {ad: mass_flow_kg_s, injector_drop_Pa, density_kg_m3,
    delay_s, feed_impedance(x) → Z(s)}. İsteğe bağlı: ``c_star_ratio(p_c)``
    (denge etkisi), ``c_star_efficiency_ratio(x)``, ``delay_exponent``,
    ``chamber_model`` ('adiabatic' | 'isothermal'),
    ``cooling`` {temperature_rise_K, inlet_temperature_K,
    limit_temperature_K (sayı ya da p_c → K)}, ``pumps`` {ad:
    head_coefficients, inlet_pressure_Pa, other_drops_Pa},
    ``minimum_drop_ratio``.

    ``low_frequency_band``: iki oda modelinin düşük frekans sınırı ve deney
    bandı da hesaplanır (``low_frequency_limits``); harita süresini uzatır.
    """
    o = dict(options or {})
    if method not in METHODS:
        raise ValueError(f"method must be one of {', '.join(METHODS)}")
    pc0 = require_positive(engine['chamber_pressure_Pa'],
                           'chamber_pressure_Pa')
    c0 = require_positive(engine['c_star_m_s'], 'c_star_m_s')
    at = require_positive(engine['throat_area_m2'], 'throat_area_m2')
    pa = require_non_negative(engine['ambient_pressure_Pa'],
                              'ambient_pressure_Pa')
    devre = engine['circuits']
    m0 = sum(c['mass_flow_kg_s'] for c in devre.values())
    k_a = pc0 / (m0 * c0 / at)      # motorun boğaz katsayısı payı
    denge = engine.get('c_star_ratio')
    verim = engine.get('c_star_efficiency_ratio')
    if method == 'dual_manifold' and o.get('switch_fraction') is None:
        # Geçiş: birincil manifoldun düşümü izin verilen tavana ulaşınca
        tavan = require_positive(o.get('maximum_drop_ratio'),
                                 'maximum_drop_ratio')
        o['switch_fraction'] = min(
            1.0, o['primary_area_fraction'] * math.sqrt(tavan))
    secili = o.get('circuits') or tuple(devre)

    def c_yildiz(x):
        c = c0 * (float(verim(x)) if verim else 1.0)
        if denge is None:
            return c
        p = pc0 * x
        for _ in range(60):
            yeni = k_a * m0 * x * c * float(denge(p)) / at
            if abs(yeni / p - 1.0) < 1e-14:
                break
            p = yeni
        return c * float(denge(p))

    def pc(x):
        return k_a * m0 * x * c_yildiz(x) / at

    def dusum(x):
        p = pc(x)
        return {ad: c['injector_drop_Pa'] * (
            injector_drop_ratio(method, x, o, c, p) if ad in secili
            else x * x) for ad, c in devre.items()}
    itki = NozzleThrust(gamma=engine['gamma'],
                        area_ratio=engine['area_ratio'], throat_area_m2=at,
                        ambient_pressure_Pa=pa,
                        anchor=(pc0, engine['thrust_N']))
    us = engine.get('delay_exponent', 0.0)

    def dongu(x, **k):
        # Sınırın yakınında eğri başlangıç noktasından geçer; ağ sıklaşır
        for n in (6000, 60000, 400000):
            s = _dongu(x, n, **k)
            if s['status'] == 'computed':
                break
        return s

    oda = engine.get('chamber_model', 'adiabatic')
    if oda not in ('adiabatic', 'isothermal'):
        raise ValueError("chamber_model must be 'adiabatic' or 'isothermal'")

    def besleme(c, x, dp, teta, model):
        zf = c['feed_impedance'](x) if c.get('feed_impedance') else None
        if model == 'isothermal':
            return {'feed_impedance': zf} if zf else {}
        # F(s) açık çevrimi çarpar; aynı şey toplam empedansı F'ye bölmektir
        z0 = 2.0 * dp / (c['mass_flow_kg_s'] * x)
        return {'feed_impedance': lambda s: (
            z0 + (zf(s) if zf else 0.0)) / adiabatic_chamber_factor(
                s, teta, engine['gamma']) - z0}

    def _dongu(x, n, model=oda, olcek=1.0):
        # olcek: düşümün deneyde gerekenin kaçta biri sayılacağı (bant)
        d = {ad: z / olcek for ad, z in dusum(x).items()}
        teta = engine['residence_time_s'] * c0 / c_yildiz(x)
        return chugging_analysis(
            chamber_pressure_Pa=pc(x), residence_time_s=teta, points=n,
            circuits={ad: dict(
                mass_flow_kg_s=c['mass_flow_kg_s'] * x,
                injector_drop_Pa=d[ad], delay_s=c['delay_s'] * x ** -us,
                **besleme(c, x, d[ad], teta, model))
                for ad, c in devre.items()})

    def kararsiz(x, **k):
        # En sık ağda bile sarım sayılamıyorsa nokta sınırın üstündedir;
        # kararlı SAYILMAZ
        s = dongu(x, **k)
        return s['status'] != 'computed' or not s['stable']
    gec = [ad for ad, c in devre.items() if c.get('delay_s') is None]
    r_en = engine.get('minimum_drop_ratio')
    sogut, pompa = engine.get('cooling'), engine.get('pumps')

    def soguk_T(x):
        return sogut['inlet_temperature_K'] + sogut['temperature_rise_K'] \
            * (pc(x) / pc0) ** HEAT_FLUX_PRESSURE_EXPONENT / x

    def soguk_sinir(x):
        s = sogut['limit_temperature_K']
        return float(s(pc(x))) if callable(s) else float(s)

    def ayrildi(x):
        return bool(assess_separation(
            pc(x), pa, engine['gamma'],
            area_ratio_exit=engine['area_ratio'])['separated'])

    def pompa_nokta(x):
        d, out = dusum(x), {}
        for ad, p in pompa.items():
            c = devre[ad]
            basma = pc(x) + d[ad] + p['other_drops_Pa'] * x * x
            out[ad] = pump_operating_point(
                head_coefficients=p['head_coefficients'],
                flow_m3_s=c['mass_flow_kg_s'] * x / c['density_kg_m3'],
                head_m=(basma - p['inlet_pressure_Pa'])
                / (c['density_kg_m3'] * G0))
        return out
    sinirlar = [
        _sinir('injector_stiffness', None if r_en is None else (
            lambda x: min(dusum(x).values()) / pc(x) < r_en),
            'no minimum injector drop ratio was supplied' if r_en is None
            else f'lowest injector drop / chamber pressure = {r_en:.3f} '
            '(supplied design rule)'),
        _sinir('low_frequency', None if gec else kararsiz,
               'no combustion delay was supplied for: ' + ', '.join(gec)
               if gec else 'feed-coupled loop, NASA TN D-3080 Eq. 22, '
               f'{oda} chamber gas',
               1e-4, 60),
        _sinir('cooling', None if not sogut else (
            lambda x: soguk_T(x) > soguk_sinir(x)),
            'no coolant data were supplied' if not sogut else
            'coolant bulk outlet temperature against the supplied limit; '
            'heat flux ~ p_c^0.8'),
        _sinir('nozzle_separation', None if pa <= 0.0 else ayrildi,
               'no ambient pressure: separation does not occur in vacuum'
               if pa <= 0.0 else 'hrma.flow.separation, most conservative '
               'criterion'),
        _sinir('pump_stability', None if not pompa else (
            lambda x: min(z['stability_ratio']
                          for z in pompa_nokta(x).values()) < 1.0),
            'no pump head curve was supplied' if not pompa else
            'zero slope of the constant-speed head curve, NASA SP-8107 '
            'Sec. 2.1.1.5')]
    if pa <= 0.0:
        # Vakumda ayrılma yok: bu "eksik girdi" değil, geçerli sonuçtur
        sinirlar[3].update(status='ok', flow_fraction=0.0,
                           violated_at_full_thrust=False)

    def nokta(x):
        d, p = dusum(x), pc(x)
        n = {'flow_fraction': x, 'chamber_pressure_bar': p / 1e5,
             'thrust_n': itki(p), 'thrust_fraction': itki(p) / itki(pc0),
             'isp_s': itki(p) / (m0 * x * G0),
             'injector_drop_bar': {a: z / 1e5 for a, z in d.items()},
             'injector_drop_ratio': {a: z / p for a, z in d.items()},
             'coolant_exit_temperature_k': soguk_T(x) if sogut else None,
             'flow_separated': ayrildi(x) if pa > 0.0 else False}
        if not gec:
            s = dongu(x)
            n.update(low_frequency_stable=bool(s.get('stable')),
                     gain_margin=s.get('gain_margin'),
                     low_frequency_hz=s.get('frequency_Hz'))
        if pompa:
            n['pumps'] = pompa_nokta(x)
        return n
    out = _hukum(sinirlar, lambda x: itki(pc(x)), nokta,
                 np.linspace(1.0, 0.1, 10) if fractions is None
                 else fractions)
    if low_frequency_band and not gec and out['status'] == 'ok':
        out['low_frequency_limits'] = _chug_limits(
            kararsiz, lambda x: itki(pc(x)), oda)
    out['method'], out['options'] = method, {
        k: v for k, v in o.items() if not callable(v)}
    out['source'] = 'hrma.analysis.throttling.liquid_throttle'
    return out


def _chug_limits(kararsiz, itki, secili_model) -> Dict:
    """Düşük frekans sınırının iki modeli ve deney bandı yan yana.

    Üründe yayımlanan sınır sabit sıcaklıklı odadır (karar 22 Ara 2026:
    değişmez). Bant, NASA TN D-5303 deneyindeki model hatasının uçlarıdır.
    """
    f0, out = itki(1.0), {}
    vaka = {'isothermal_chamber': dict(model='isothermal'),
            'adiabatic_chamber': dict(model='adiabatic'),
            'experiment_band_low': dict(
                model='isothermal', olcek=CHUG_EXPERIMENT_RATIO[0]),
            'experiment_band_high': dict(
                model='isothermal', olcek=CHUG_EXPERIMENT_RATIO[1])}
    for ad, k in vaka.items():
        s = _sinir(ad, lambda x, k=k: kararsiz(x, **k), '', 1e-3, 40)
        x = s['flow_fraction']
        out[ad] = {'flow_fraction': x,
                   'thrust_fraction': itki(x) / f0 if x else 0.0,
                   'violated_at_full_thrust':
                       s.get('violated_at_full_thrust', False)}
    return {'status': 'ok', 'cases': out,
            'product_case': 'isothermal_chamber',
            'map_case': f'{secili_model}_chamber',
            'experiment_ratio': list(CHUG_EXPERIMENT_RATIO),
            'basis': 'Two chamber models of the same dead-time loop (NASA TN '
                     'D-3080). The band is the spread between measured and '
                     'computed injector drop at eight chugging boundaries '
                     'of NASA TN D-5303 (LOX/gaseous hydrogen, coaxial and '
                     'transpiration-cooled faces, contraction ratio 2 and '
                     '3); the model error had BOTH signs. Other propellants '
                     'and injectors were not tested.'}


def compare_methods(engine: Dict, options: Dict[str, Dict]) -> Dict:
    """Yöntemlerin aynı motorda kıyası; ``options`` yöntem → seçenek."""
    satir = []
    for m, o in options.items():
        s = liquid_throttle(engine, method=m, options=o, fractions=[1.0],
                            low_frequency_band=False)
        satir.append({'method': m, 'minimum_thrust_fraction':
                      s.get('minimum_thrust_fraction'),
                      'throttle_ratio': s.get('throttle_ratio'),
                      'limiting': s.get('limiting'),
                      'limits': {z['name']: z['flow_fraction']
                                 for z in s['limits']},
                      'peak_injector_drop_ratio': s['points'][0][
                          'injector_drop_ratio'] if s['status'] == 'ok'
                      else None})
    # Sınıra ulaşılmayan yöntem (limiting None) taranan aralığın altına iner
    iyi = [z for z in satir if z['peak_injector_drop_ratio'] is not None]
    return {'status': 'ok' if iyi else 'not_evaluated', 'methods': satir,
            'deepest': (min(iyi, key=lambda z: z['minimum_thrust_fraction']
                            or 0.0)['method'] if iyi else None),
            'warnings': [],
            'basis': 'the same engine and the same limits for every method'}


# ===========================================================================
# Hibrit: yalnız oksitleyici kısılır
# ===========================================================================
def hybrid_throttle(engine: Dict, *, fractions=None) -> Dict:
    """Hibritte oksitleyiciyle kısma; O/F kayar.

    ṁ_f = ṁ_f0·x^n (ṙ = a·G_ox^n, aynı port) → O/F = (O/F)_0·x^(1-n).
    ``engine``: oxidizer_flow_kg_s, fuel_flow_kg_s, exponent, port_area_m2,
    chamber_pressure_Pa, throat_area_m2, gamma, area_ratio,
    ambient_pressure_Pa, thrust_N, injector_drop_Pa, ``c_star(O/F)`` (yoksa
    sabit). İsteğe bağlı sınırlar: minimum_drop_ratio,
    minimum_oxidizer_flux_kg_m2s, mixture_ratio_range.
    """
    ox0, f0 = engine['oxidizer_flow_kg_s'], engine['fuel_flow_kg_s']
    n = require_non_negative(engine['exponent'], 'exponent')
    pc0, at = engine['chamber_pressure_Pa'], engine['throat_area_m2']
    pa = engine['ambient_pressure_Pa']
    of0 = ox0 / f0
    cs = engine.get('c_star')
    k = pc0 / ((ox0 + f0) * (float(cs(of0)) if cs else 1.0))

    def of(x):
        return of0 * x ** (1.0 - n)

    def debi(x):
        return ox0 * x + f0 * x ** n

    def pc(x):
        return k * debi(x) * (float(cs(of(x))) if cs else 1.0)

    def oran(x):
        return engine['injector_drop_Pa'] * x * x / pc(x)
    itki = NozzleThrust(gamma=engine['gamma'],
                        area_ratio=engine['area_ratio'], throat_area_m2=at,
                        ambient_pressure_Pa=pa,
                        anchor=(pc0, engine['thrust_N']))
    r_en = engine.get('minimum_drop_ratio')
    g_en = engine.get('minimum_oxidizer_flux_kg_m2s')
    of_b = engine.get('mixture_ratio_range')

    def ayrildi(x):
        return bool(assess_separation(
            pc(x), pa, engine['gamma'],
            area_ratio_exit=engine['area_ratio'])['separated'])
    g0_ = ox0 / engine['port_area_m2']
    sinirlar = [
        _sinir('injector_stiffness', None if r_en is None else (
            lambda x: oran(x) < r_en),
            'no minimum injector drop ratio was supplied' if r_en is None
            else 'injector drop / chamber pressure, fixed injector area'),
        _sinir('oxidizer_flux', None if g_en is None else (
            lambda x: g0_ * x < g_en),
            'no minimum oxidizer flux (chuffing, flame holding) was '
            'supplied' if g_en is None else 'supplied minimum port flux'),
        _sinir('mixture_ratio', None if of_b is None else (
            lambda x: not of_b[0] <= of(x) <= of_b[1]),
            'no mixture-ratio range was supplied' if of_b is None else
            'O/F shift x^(1-n) against the supplied range'),
        _sinir('nozzle_separation', None if pa <= 0.0 else ayrildi,
               'hrma.flow.separation, most conservative criterion')]
    if pa <= 0.0:
        sinirlar[3].update(status='ok', flow_fraction=0.0,
                           violated_at_full_thrust=False)

    def nokta(x):
        p = pc(x)
        return {'flow_fraction': x, 'oxidizer_flow_kg_s': ox0 * x,
                'fuel_flow_kg_s': f0 * x ** n, 'mixture_ratio': of(x),
                'chamber_pressure_bar': p / 1e5, 'thrust_n': itki(p),
                'thrust_fraction': itki(p) / itki(pc0),
                'isp_s': itki(p) / (debi(x) * G0),
                'injector_drop_ratio': oran(x),
                'oxidizer_flux_kg_m2s': g0_ * x,
                'flow_separated': ayrildi(x) if pa > 0.0 else False}
    out = _hukum(sinirlar, lambda x: itki(pc(x)), nokta,
                 np.linspace(1.0, 0.1, 10) if fractions is None
                 else fractions)
    if out['status'] == 'ok' and cs is None:
        out['warnings'].append(warning_record(
            'throttle.constant_c_star', 'c* was held constant while the '
            'mixture ratio shifts; supply c_star(O/F)'))
    out['method'] = 'oxidizer_valve'
    out['source'] = 'hrma.analysis.throttling.hybrid_throttle'
    return out


# ===========================================================================
# Motor yanıtından girdi
# ===========================================================================
def liquid_throttle_input(result: Dict, inputs: Optional[Dict] = None
                          ) -> Dict:
    """``/calculate_liquid`` yanıtı → ``liquid_throttle`` girdisi.

    ``inputs``: combustion_delay_s, coolant_limit_temperature_K,
    minimum_drop_ratio, pump_head_shape (h0/H, h1·Q/H, h2·Q²/H),
    ambient_pressure_Pa, equilibrium_c_star (True: CEA c*(p)). Gelmeyen girdinin sınırı değerlendirilmez.
    """
    from hrma.analysis.water_hammer import FLUID_PROPERTIES
    g = dict(inputs or {})
    pa = g.get('ambient_pressure_Pa', P_SEA_LEVEL_PA)
    pc = result['chamber_pressure'] * 1e5
    at = 0.25 * math.pi * result['throat_diameter'] ** 2
    m, isp, p_isp = main_chamber_flow(result)
    of = result['mixture_ratio']
    c = pc * at / m
    rt = R_UNIVERSAL / result['molecular_weight'] \
        * result['chamber_temperature']
    v = result['component_sizing']['component_dimensions'][
        'chamber_volume'] * 1e-6
    tau = g.get('combustion_delay_s')
    devre, pompa = {}, {}
    fs = result['detailed_feed_system']
    for ad, blok, tur, pay in (
            ('oxidizer', 'oxidizer_line', 'oxidizer_type', of / (1.0 + of)),
            ('fuel', 'fuel_line', 'fuel_type', 1.0 / (1.0 + of))):
        d = result['feed_system']['pressure_drops'][blok]
        rho = FLUID_PROPERTIES[result[tur]]['density_kg_m3']
        devre[ad] = {'mass_flow_kg_s': m * pay, 'density_kg_m3': rho,
                     'injector_drop_Pa': d['injector'] * 1e5,
                     'delay_s': tau}
        if g.get('pump_head_shape') and fs.get('turbopump_required'):
            diger = 1e5 * sum(d.get(k) or 0.0 for k in (
                'tank_outlet', 'main_valve', 'filters', 'feed_lines',
                'regen_jacket'))
            p1 = fs['tank_pressure_bar'] * 1e5
            h = (pc + d['injector'] * 1e5 + diger - p1) / (rho * G0)
            q = m * pay / rho
            a, b, e = g['pump_head_shape']
            pompa[ad] = {'head_coefficients': (a * h, b * h / q,
                                               e * h / q ** 2),
                         'inlet_pressure_Pa': p1, 'other_drops_Pa': diger}
    out = {'chamber_pressure_Pa': pc, 'throat_area_m2': at, 'c_star_m_s': c,
           'residence_time_s': v * c / (at * rt), 'gamma': result['gamma'],
           'area_ratio': result['expansion_ratio'],
           'ambient_pressure_Pa': pa,
           'thrust_N': anchored_thrust(
               gamma=result['gamma'], area_ratio=result['expansion_ratio'],
               throat_area_m2=at, ambient_pressure_Pa=pa,
               anchor_pressure_Pa=pc, anchor_thrust_N=m * G0 * isp,
               anchor_ambient_Pa=p_isp)(pc),
           'circuits': devre, 'minimum_drop_ratio':
           g.get('minimum_drop_ratio')}
    if pompa:
        out['pumps'] = pompa
    if g.get('equilibrium_c_star'):
        out['c_star_ratio'] = equilibrium_c_star_ratio(
            oxidizer=result['oxidizer_type'], fuel=result['fuel_type'],
            mixture_ratio=of, design_pressure_Pa=pc)
    s = result.get('cooling_system') or {}
    if (g.get('coolant_limit_temperature_K') is not None
            and s.get('coolant_temperature_rise') is not None):
        out['cooling'] = {
            'temperature_rise_K': s['coolant_temperature_rise'],
            'inlet_temperature_K': s['coolant_inlet_temperature'],
            'limit_temperature_K': g['coolant_limit_temperature_K']}
    return out
