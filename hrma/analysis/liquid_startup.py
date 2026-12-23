"""Sıvı hattında açılış ve kapanış: rijit kolon, Allievi zinciri, dolum.

İki işi vardır ve ikisi de ağ çözücüsünden (``liquid_network``) BAĞIMSIZDIR,
yani onun sınanmasında ikinci yol olarak kullanılır.

1) Kapanma. ``water_hammer`` yavaş kapanmada hızın DOĞRUSAL düştüğünü
   varsayar (Michaud, 2ρLV/T_c). Gerçekte vana HIZI değil AÇIKLIĞI yönetir.
   Vananın tam açık düşümü Δp_v0, hattın toplam sürücü düşümü Δp_top yanında
   küçükse akış kapanmanın son kısmına kadar kesilmez::

       V/V0 = sqrt(Δp_top / (Δp_v0/τ² + Δp_diğer))           (yarı kararlı)
       τ → 0:  V/V0 → τ·sqrt(Δp_top/Δp_v0)
       T_etkin = T_c·sqrt(Δp_v0/Δp_top)                       (Eş. 1)

   ``allievi_closure`` yalnız vana kesitinde yürür (uzay ağı yok): sürtünmesiz
   boruda p - p_r = F(t) - F(t - 2L/a) ve V = V0 - [F(t) + F(t - 2L/a)]/(ρa).
   Sürtünme vana ucunda toplu karesel dirençtir (yaklaşık; hat sürtünmesi
   Joukowsky artışı yanında küçükken geçerli).
   ``rigid_column_closure`` sıkıştırılamaz kolonu çözer; kapalı biçimi
   (bütün yük vanada, doğrusal açıklık) ``rigid_column_closed_form``dur::

       Δp = Δp_v0·(K/2 + sqrt(K + K²/4)),  K = (ρ·L·V0/(Δp_v0·T_c))²   (Eş. 2)

   Eş. 2 burada türetilir: T_c içinde V = τ·V0·sqrt(1+y) sabit y ile dV/dt =
   -V0·sqrt(1+y)/T_c, y = (ρLV0/(Δp_v0 T_c))·sqrt(1+y) → y² = K(1+y).
   (Literatürde Allievi/Johnson bağıntısı; özgün metin açılamadı, KAYNAK
   DOĞRULANMADI.)

2) Dolum. Boş ya da gaz dolu hatta ilerleyen sıvı cephesi, rijit kolon::

       ρ·x·dV/dt = p_t - p_g - [Σk + f·x/D + 1]·ρV|V|/2,  dx/dt = V   (Eş. 3)

   "+1" tank ağzındaki hızlanma yüküdür. Hapsolan gaz politropiktir. Cephe
   kapalı uca (boş hat) çarpınca Joukowsky darbesi ρaV; enjektöre çarpınca
   direnç eğrisiyle kesişen kısmi darbe. Yöntem: Lee & Martin'in rijit kolon
   modeli; deney geometrisi NTRS 20120003148'de, boş hat deneyi (Prickett ve
   ark., AIAA-88-2920) NTRS 20170008981'de okundu.

Kullanıcıya görünen metinler İngilizcedir. Ürüne bağlı değildir.
"""

import math
from typing import Callable, Dict, Optional

import numpy as np
from scipy.integrate import quad, solve_ivp

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive,
                                         require_whole_number)
from hrma.analysis.regen_cooling import haaland_friction_factor

__all__ = [
    'NOT_MODELLED',
    'allievi_closure',
    'ball_valve_area_fraction',
    'effective_closure_time',
    'fill_line',
    'injector_impact_pressure',
    'rigid_column_closed_form',
    'required_closure_time',
    'rigid_column_closure',
    'start_transient',
    'valve_loss_coefficient',
]

NOT_MODELLED = {
    'fill_front': (
        'The liquid front is a flat, full-bore plug: stratified filling, '
        'front break-up, flashing into vacuum and dissolved gas release are '
        'NOT modelled.'),
    'chilldown': 'Line chill-down of cryogenic lines is NOT modelled.',
    'rigid_column': (
        'The rigid-column solutions ignore liquid compressibility; they are '
        'an upper bound only while the effective closure is much longer '
        'than 2L/a.'),
}


# ===========================================================================
# Kapanma
# ===========================================================================
def effective_closure_time(closure_time_s: float, valve_drop_Pa: float,
                           total_drop_Pa: float) -> float:
    """Kapanmanın akışı gerçekten kestiği süre (Eş. 1) [s].

    Doğrusal açıklık yasası içindir. ``total_drop_Pa`` anma debisinde kaynak
    ile vana arkası (oda) arasındaki toplam düşümdür, vananınkini de içerir.
    """
    t_c = require_positive(closure_time_s, 'closure_time_s', '[s]')
    dp_v = require_positive(valve_drop_Pa, 'valve_drop_Pa', '[Pa]')
    dp_t = require_positive(total_drop_Pa, 'total_drop_Pa', '[Pa]')
    if dp_t < dp_v:
        raise ValueError('total_drop_Pa must include valve_drop_Pa')
    return t_c * math.sqrt(dp_v / dp_t)


def ball_valve_area_fraction(opening: float, *,
                             ball_to_bore_ratio: float = math.sqrt(2.0)):
    """Küresel vananın geometrik geçiş alanı oranı; ``opening`` = açı/90°.

    Gövde ağzı r yarıçaplı daire; kürenin delik ağzı döndükçe izdüşümü
    (r·cosθ, r) yarı eksenli elips olur ve merkezi c·sinθ kadar kayar,
    c = sqrt(R_b² - r²). Geçiş alanı ikisinin örtüşmesidir. R_b/r = √2 iken
    ağız tam 90°'de kapanır. GEOMETRİK TÜRETME: üretici C_v eğrisi değildir.
    """
    u = float(opening)
    if not 0.0 <= u <= 1.0:
        raise ValueError('opening must be within 0..1')
    oran = require_positive(ball_to_bore_ratio, 'ball_to_bore_ratio', '[-]')
    if oran < math.sqrt(2.0) - 1e-12:
        raise ValueError('ball_to_bore_ratio below sqrt(2) never closes')
    teta = 0.5 * math.pi * (1.0 - u)
    c, cos_t = math.sqrt(oran * oran - 1.0) * math.sin(teta), math.cos(teta)
    if c - cos_t >= 1.0:
        return 0.0

    # y = sin φ: yari genişlik cos φ olur, uçlardaki kök tekilliği kalkar.
    # Örtüşme cos φ > c/(1 + cos θ) iken vardır.
    if c >= 1.0 + cos_t:
        return 0.0
    son = math.acos(min(1.0, c / (1.0 + cos_t)))

    def dilim(fi):
        yari = math.cos(fi)
        return (min(yari, c + cos_t * yari)
                - max(-yari, c - cos_t * yari)) * yari
    # Sağ kenarın hangi eğriden geldiği cos φ = c/(1 - cos θ)'da değişir.
    kirik = ([math.acos(c / (1.0 - cos_t))]
             if cos_t < 1.0 and c < (1.0 - cos_t)
             and math.acos(c / (1.0 - cos_t)) < son else [])
    return 2.0 * quad(dilim, 0.0, son, points=kirik or None)[0] / math.pi


#: Keskin kenarlı deliğin debi katsayısı (serbest akım çizgisi kuramı,
#: π/(π+2) = 0,611; ``liquid_orifice.C_CT`` ile aynı değer).
VALVE_DISCHARGE_COEFFICIENT = math.pi / (math.pi + 2.0)


def valve_loss_coefficient(area_fraction: float, *, discharge_coefficient:
                           float = VALVE_DISCHARGE_COEFFICIENT) -> float:
    """Açılan vananın hız yükü cinsinden kaybı: K = 1/(C_d·τ)² [-].

    Vana delik gibi davranır; geçişten sonra hız yükü geri kazanılmaz ve
    büzülme (C_d) açık vanada da vardır. Lee'nin hapsolmuş hava deneyinde
    (NTRS 20120003148, 9 nokta) Borda–Carnot (1/τ - 1)² + 0,5 biçimi tepeyi
    %59'a varan oranda YÜKSEK verir; bu biçim 9 noktanın hepsini tolerans
    içine alır. Fark gazın ısı geçişi DEĞİLDİR: ısı kaybı politrop üssünü
    düşürür, o da tepeyi büyütür (1,2 ile +%132'ye kadar).
    SINIR: biçim o veri görüldükten sonra seçildi (yedi biçim denendi), C_d
    ayarlanmadı; tepe anları ayrı denetimdir. Tam geçişli (full-bore) vanada
    kayıp daha küçüktür, tepe daha YÜKSEK çıkar: üretici C_v'si varsa
    ``loss_coefficient`` ondan verilmelidir.
    """
    tau = float(area_fraction)
    cd = require_positive(discharge_coefficient, 'discharge_coefficient',
                          '[-]')
    if not 0.0 <= tau <= 1.0:
        raise ValueError('area_fraction must be within 0..1')
    return math.inf if tau < 1e-6 else 1.0 / (cd * tau) ** 2


def _check_line(length_m, density_kg_m3, velocity_m_s):
    return (require_positive(length_m, 'length_m', '[m]'),
            require_positive(density_kg_m3, 'density_kg_m3', '[kg/m^3]'),
            require_positive(velocity_m_s, 'velocity_m_s', '[m/s]'))


def rigid_column_closed_form(*, length_m: float, density_kg_m3: float,
                             velocity_m_s: float, valve_drop_Pa: float,
                             closure_time_s: float) -> float:
    """Eş. 2: bütün yük vanada, açıklık doğrusal; en büyük artış [Pa]."""
    boy, rho, v0 = _check_line(length_m, density_kg_m3, velocity_m_s)
    dp = require_positive(valve_drop_Pa, 'valve_drop_Pa', '[Pa]')
    t_c = require_positive(closure_time_s, 'closure_time_s', '[s]')
    k = (rho * boy * v0 / (dp * t_c)) ** 2
    return dp * (0.5 * k + math.sqrt(k + 0.25 * k * k))


def rigid_column_closure(*, length_m: float, density_kg_m3: float,
                         velocity_m_s: float, valve_drop_Pa: float,
                         other_drop_Pa: float, closure_time_s: float,
                         opening: Optional[Callable[[float], float]] = None,
                         end_fraction: float = 1e-6) -> Dict:
    """Rijit kolon + orifis vanası; en büyük vana önü artışı.

    Yük dengesi (kararlı düşümler anma debisinde)::

        ρ·L·dV/dt = Δp_top - (V/V0)²·(Δp_v0/τ² + Δp_diğer)

    ``opening(u)`` 0..1 zaman oranını 1..0 açıklığa çevirir (yoksa doğrusal).
    Değişken w = V/(V0·τ) alınır: τ → 0'da düzgün kalır.
    """
    boy, rho, v0 = _check_line(length_m, density_kg_m3, velocity_m_s)
    dp_v = require_positive(valve_drop_Pa, 'valve_drop_Pa', '[Pa]')
    dp_d = require_non_negative(other_drop_Pa, 'other_drop_Pa', '[Pa]')
    t_c = require_positive(closure_time_s, 'closure_time_s', '[s]')
    dp_top = dp_v + dp_d
    tau = opening or (lambda u: 1.0 - u)
    olcek = t_c / (rho * boy * v0)

    def egim(u, y):
        v = y[0]
        return [olcek * (dp_top - v * abs(v) * (dp_v / tau(u) ** 2 + dp_d))]
    son = 1.0 - end_fraction
    coz = solve_ivp(egim, (0.0, son), [1.0], method='Radau', rtol=1e-9,
                    atol=1e-12, dense_output=False)
    if not coz.success:
        raise ValueError(f'rigid-column integration failed: {coz.message}')
    v = coz.y[0]
    ivme = np.array([egim(u, [x])[0] for u, x in zip(coz.t, v)])
    # Artış, kolonu yavaşlatan basınçtır: -ρL·dV/dt (sürtünme geri kazanımı
    # hariç; o ayrıca eklenir).
    return {'t_s': coz.t * t_c, 'velocity_ratio': v,
            'deceleration_pressure_Pa': -ivme / olcek,
            'peak_rise_Pa': float(np.max(-ivme) / olcek)}


def allievi_closure(*, length_m: float, density_kg_m3: float,
                    wave_speed_m_s: float, velocity_m_s: float,
                    valve_drop_Pa: float, line_drop_Pa: float = 0.0,
                    series_drop_Pa: float = 0.0,
                    chamber_pressure_Pa: float = 0.0,
                    chamber_follows_flow: bool = False,
                    closure_time_s: float,
                    opening: Optional[Callable[[float], float]] = None,
                    linear_velocity: bool = False,
                    steps_per_round_trip: int = 200,
                    round_trips_after: int = 4) -> Dict:
    """Vana kesitinde Allievi zinciri (sürtünmesiz dalga, toplu direnç).

    ``chamber_follows_flow``: oda basıncı debiyle orantılı iner (yarı kararlı
    boğulmuş nozul); yanlış ise vana arkası basınç sabittir. Sonuç, vana önü
    basıncının kararlı değerin üstüne çıkışıdır. Zaman adımı 2L/a'nın tam
    bölenidir; zincir o anlarda kesindir, uzay ağı hatası yoktur.
    """
    boy, rho, v0 = _check_line(length_m, density_kg_m3, velocity_m_s)
    a = require_positive(wave_speed_m_s, 'wave_speed_m_s', '[m/s]')
    dp_v = require_positive(valve_drop_Pa, 'valve_drop_Pa', '[Pa]')
    dp_h = require_non_negative(line_drop_Pa, 'line_drop_Pa', '[Pa]')
    dp_s = require_non_negative(series_drop_Pa, 'series_drop_Pa', '[Pa]')
    p_c = require_non_negative(chamber_pressure_Pa, 'chamber_pressure_Pa',
                               '[Pa]')
    t_c = require_non_negative(closure_time_s, 'closure_time_s', '[s]')
    n = require_whole_number(steps_per_round_trip, 'steps_per_round_trip',
                             '[-]')
    gidis = 2.0 * boy / a
    dt = gidis / n
    adim = int(math.ceil((t_c + round_trips_after * gidis) / dt - 1e-9))
    tau = opening or (lambda u: 1.0 - u)
    w = rho * a * v0                      # Joukowsky artışı
    p_kaynak = dp_v + dp_h + dp_s + p_c   # kararlı yük dengesi
    f = np.zeros(adim + 1 + n)            # F(t), t < 0'da sıfır
    v = np.ones(adim + 1)
    p = np.empty(adim + 1)
    p[0] = p_kaynak - dp_h
    p_dogrusal = p_c if chamber_follows_flow else 0.0
    for k in range(1, adim + 1):
        t = k * dt
        u = 1.0 if t_c == 0.0 else min(1.0, t / t_c)
        eski = f[k]                       # F(t - 2L/a) (n kaydırmalı dizi)
        acik = 0.0 if u >= 1.0 else tau(u)
        if linear_velocity:
            hiz = 1.0 - u
        elif acik <= 0.0:
            hiz = 0.0
        else:
            # p_r + W(1 - v) - 2F' = R·v|v| + p_c·v (ya da sabit p_c)
            r = dp_h + dp_v / acik ** 2 + dp_s
            c = p_kaynak + w - 2.0 * eski - (p_c - p_dogrusal)
            b = w + p_dogrusal
            kok = math.sqrt(b * b + 4.0 * r * abs(c))
            hiz = math.copysign(2.0 * abs(c) / (b + kok), c)
        yeni = w * (1.0 - hiz) - eski
        f[k + n] = yeni
        v[k] = hiz
        p[k] = p_kaynak + yeni - eski - dp_h * hiz * abs(hiz)
    i = int(np.argmax(p))
    return {'t_s': dt * np.arange(adim + 1), 'p_valve_Pa': p,
            'velocity_ratio': v, 'peak_rise_Pa': float(p[i] - p[0]),
            'peak_above_source_Pa': float(p[i] - p_kaynak),
            'min_drop_Pa': float(p.min() - p[0]),
            't_peak_s': float(i * dt), 'joukowsky_Pa': w,
            'round_trip_s': gidis}


def required_closure_time(*, allowed_rise_Pa: float,
                          max_closure_time_s: float = 60.0,
                          **line) -> Optional[float]:
    """Artışı izin verilen değerde tutan en kısa kapanma süresi [s].

    ``line``: ``allievi_closure`` anahtarları (``closure_time_s`` hariç).
    İzin verilen artış ani kapanmada da aşılmıyorsa 0; ``max_closure_time_s``
    bile yetmiyorsa ``None`` döner (sayı uydurulmaz). Artış, vana önünün
    KARARLI basıncına göredir (sürtünme geri kazanımı içinde): hat kaybından
    küçük bir izin hiçbir sürede sağlanamaz.
    """
    izin = require_positive(allowed_rise_Pa, 'allowed_rise_Pa', '[Pa]')
    ust = require_positive(max_closure_time_s, 'max_closure_time_s', '[s]')
    gidis = 2.0 * line['length_m'] / line['wave_speed_m_s']

    def artis(t):
        # Uzun kapanmada zincir adımı kabalaştırılır (en az 20/gidiş-dönüş)
        n = int(min(200, max(20, 40000 * gidis / max(t, gidis))))
        return allievi_closure(**line, closure_time_s=t,
                               steps_per_round_trip=n)['peak_rise_Pa']
    if artis(0.0) <= izin:
        return 0.0
    alt, t = gidis, gidis
    while artis(t) > izin:
        alt, t = t, 2.0 * t
        if t > ust:
            return None
    sag = t
    while sag / alt > 1.0 + 1e-3:
        t = math.sqrt(alt * sag)
        alt, sag = (t, sag) if artis(t) > izin else (alt, t)
    return sag


# ===========================================================================
# Dolum
# ===========================================================================
def injector_impact_pressure(*, front_velocity_m_s: float,
                             density_kg_m3: float, wave_speed_m_s: float,
                             front_pressure_Pa: float,
                             outlet_area_ratio: float = 0.0,
                             discharge_coefficient: float = 1.0,
                             back_pressure_Pa: float = 0.0) -> float:
    """Cephenin kapalı uca ya da enjektöre çarpma basıncı [Pa].

    Kapalı uçta p = p_f + ρaV. Delikli uçta (toplam delik alanı / hat alanı =
    ``outlet_area_ratio``) aynı karakteristik, orifis yasasıyla kesişir::

        p = p_f + ρa(V - V2),  V2 = C_d·σ·sqrt(2(p - p_b)/ρ)
    """
    v = require_non_negative(front_velocity_m_s, 'front_velocity_m_s',
                             '[m/s]')
    rho = require_positive(density_kg_m3, 'density_kg_m3', '[kg/m^3]')
    a = require_positive(wave_speed_m_s, 'wave_speed_m_s', '[m/s]')
    p_f = require_non_negative(front_pressure_Pa, 'front_pressure_Pa',
                               '[Pa]')
    p_b = require_non_negative(back_pressure_Pa, 'back_pressure_Pa', '[Pa]')
    s = (require_non_negative(outlet_area_ratio, 'outlet_area_ratio', '[-]')
         * require_positive(discharge_coefficient, 'discharge_coefficient',
                            '[-]'))
    tam = p_f + rho * a * v
    if s == 0.0 or tam <= p_b:
        return tam
    # ρ·V2²/(2s²) + ρa·V2 - (tam - p_b) = 0
    k, c = rho / (2.0 * s * s), tam - p_b
    b = rho * a
    v2 = 2.0 * c / (b + math.sqrt(b * b + 4.0 * k * c))
    return p_b + k * v2 * v2


def fill_line(*, source_pressure_Pa, density_kg_m3: float, diameter_m: float,
              line_length_m: float, initial_liquid_length_m: float,
              gas_pressure_Pa: float, gas: str = 'trapped',
              polytropic_exponent: Optional[float] = None,
              friction_factor: Optional[float] = None,
              dynamic_viscosity_Pa_s: Optional[float] = None,
              roughness_m: Optional[float] = None,
              loss_coefficient=0.0, extra_inertia_length_m: float = 0.0,
              duration_s: float = 10.0,
              wave_speed_m_s: Optional[float] = None,
              outlet_area_ratio: float = 0.0,
              discharge_coefficient: float = 1.0) -> Dict:
    """Hattın dolması (Eş. 3).

    ``gas='trapped'``: kapalı uçta sıkışan politropik gaz; ilk tepe V = 0
    anındadır. ``gas='vented'``: cephe önü basıncı sabittir (boş hat ya da
    açık uç); cephe uca ulaşınca çarpma basıncı hesaplanır.
    ``source_pressure_Pa`` ve ``loss_coefficient`` sayı ya da t'nin işlevi
    olabilir (açılan vana). Sonsuz kayıp = kapalı vana.
    ``extra_inertia_length_m``: başka çaplı ön hattın eşdeğer kolon boyu
    (L·A/A_ön).
    """
    rho = require_positive(density_kg_m3, 'density_kg_m3', '[kg/m^3]')
    d = require_positive(diameter_m, 'diameter_m', '[m]')
    boy = require_positive(line_length_m, 'line_length_m', '[m]')
    x0 = require_positive(initial_liquid_length_m, 'initial_liquid_length_m',
                          '[m]')
    ek = require_non_negative(extra_inertia_length_m,
                              'extra_inertia_length_m', '[m]')
    p_g0 = require_non_negative(gas_pressure_Pa, 'gas_pressure_Pa', '[Pa]')
    sure = require_positive(duration_s, 'duration_s', '[s]')
    if x0 >= boy:
        raise ValueError('initial_liquid_length_m must be shorter than '
                         'line_length_m')
    if gas not in ('trapped', 'vented'):
        raise ValueError("gas must be 'trapped' or 'vented'")
    us = None
    if gas == 'trapped':
        if polytropic_exponent is None:
            raise ValueError('polytropic_exponent is required for trapped '
                             'gas; there is no default')
        us = require_positive(polytropic_exponent, 'polytropic_exponent',
                              '[-]')
        require_positive(p_g0, 'gas_pressure_Pa', '[Pa]')
    if friction_factor is None:
        mu = require_positive(dynamic_viscosity_Pa_s,
                              'dynamic_viscosity_Pa_s', '[Pa.s]')
        eps = require_non_negative(roughness_m, 'roughness_m', '[m]') / d
    else:
        sabit_f = require_non_negative(friction_factor, 'friction_factor',
                                       '[-]')
    kaynak = (source_pressure_Pa if callable(source_pressure_Pa)
              else lambda t: source_pressure_Pa)
    kayip = (loss_coefficient if callable(loss_coefficient)
             else lambda t: loss_coefficient)

    def surtunme(v):
        if friction_factor is not None:
            return sabit_f
        re = rho * abs(v) * d / mu
        return haaland_friction_factor(re, eps) if re > 1.0 else 64.0

    def gaz(x):
        return (p_g0 if gas == 'vented' else
                p_g0 * ((boy - x0) / max(boy - x, 1e-12 * boy)) ** us)

    def turev(t, y):
        x, v = y
        k = kayip(t)
        if not math.isfinite(k):
            return [0.0, 0.0]
        # Hız yükü yalnız tanktan hatta girerken harcanır.
        yuk = k + surtunme(v) * x / d + (1.0 if v > 0.0 else 0.0)
        return [v, (kaynak(t) - gaz(x) - yuk * 0.5 * rho * v * abs(v))
                / (rho * (x + ek))]

    def uca_vardi(t, y):
        return y[0] - boy
    uca_vardi.terminal, uca_vardi.direction = True, 1.0

    def durdu(t, y):
        return y[1]
    durdu.direction = -1.0

    def geri_cekildi(t, y):
        return y[0] - 0.1 * x0
    geri_cekildi.terminal, geri_cekildi.direction = True, -1.0
    coz = solve_ivp(turev, (0.0, sure), [x0, 0.0], method='LSODA',
                    rtol=1e-8, atol=1e-10, max_step=sure / 2000.0,
                    events=[uca_vardi, durdu, geri_cekildi])
    if not coz.success:
        raise ValueError(f'filling integration failed: {coz.message}')
    x, v = coz.y
    p = np.array([gaz(q) for q in x])
    out = {'status': 'computed', 't_s': coz.t, 'front_m': x,
           'velocity_m_s': v, 'gas_pressure_Pa': p, 'impact': None,
           # Kaynak basıncı cepheyi tutamadı: sıvı hattan geri çekildi
           'retreated': bool(len(coz.t_events[2])),
           'first_gas_peak_Pa': None, 'first_gas_peak_time_s': None,
           'not_modelled': dict(NOT_MODELLED)}
    if gas == 'trapped':
        dur = [(t, y[0]) for t, y in zip(coz.t_events[1], coz.y_events[1])
               if y[0] > x0 * (1.0 + 1e-6)]
        if dur:
            out['first_gas_peak_Pa'] = float(gaz(dur[0][1]))
            out['first_gas_peak_time_s'] = float(dur[0][0])
    elif len(coz.t_events[0]):
        v_c = float(coz.y_events[0][0][1])
        out['impact'] = {'time_s': float(coz.t_events[0][0]),
                         'front_velocity_m_s': v_c}
        if wave_speed_m_s is not None:
            out['impact']['pressure_Pa'] = injector_impact_pressure(
                front_velocity_m_s=v_c, density_kg_m3=rho,
                wave_speed_m_s=wave_speed_m_s, front_pressure_Pa=p_g0,
                outlet_area_ratio=outlet_area_ratio,
                discharge_coefficient=discharge_coefficient,
                back_pressure_Pa=p_g0)
        else:
            out['impact']['pressure_Pa'] = None
    return out


def start_transient(*, source_pressure_Pa: float, density_kg_m3: float,
                    diameter_m: float, line_length_m: float,
                    initial_liquid_length_m: float, friction_factor: float,
                    wave_speed_m_s: float, vapor_pressure_Pa: float,
                    injector_drop_Pa: float, injector_mass_flow_kg_s: float,
                    back_pressure_Pa: float, loss_coefficient: float = 0.0,
                    settle_time_s: float = 0.1,
                    reaches: int = 40) -> Dict:
    """Boş hattın açılışı: dolum → enjektöre çarpma → dalga sönümü.

    Hat başına yazılır (paralel kolda ``injector_mass_flow_kg_s`` kol
    payıdır). Dolum rijit kolondur; çarpmadan sonra bütün kolon cephe hızıyla
    yürürken enjektör direncini görür ve ağ çözücüsü devralır. Gaz enjektörden
    serbestçe kaçar sayılır (``back_pressure_Pa`` sabit).
    """
    from hrma.analysis import liquid_network as ag
    from hrma.analysis import liquid_network_components as bl
    dp = require_positive(injector_drop_Pa, 'injector_drop_Pa', '[Pa]')
    me = require_positive(injector_mass_flow_kg_s, 'injector_mass_flow_kg_s',
                          '[kg/s]')
    alan = 0.25 * math.pi * diameter_m ** 2
    cda = me / math.sqrt(2.0 * density_kg_m3 * dp)
    dolum = fill_line(
        source_pressure_Pa=source_pressure_Pa, density_kg_m3=density_kg_m3,
        diameter_m=diameter_m, line_length_m=line_length_m,
        initial_liquid_length_m=initial_liquid_length_m,
        gas_pressure_Pa=back_pressure_Pa, gas='vented',
        friction_factor=friction_factor, loss_coefficient=loss_coefficient,
        wave_speed_m_s=wave_speed_m_s, outlet_area_ratio=cda / alan)
    if dolum['impact'] is None:
        return {'status': 'not_computed', 'missing_inputs': [],
                'reason': 'the line does not fill: the source pressure does '
                          'not drive the front to the injector'}
    v = dolum['impact']['front_velocity_m_s']
    n = ag.LiquidNetwork(
        [bl.PressureBoundary('source', source_pressure_Pa),
         bl.Junction('injector_in', vapor_pressure_Pa=vapor_pressure_Pa,
                     density_kg_m3=density_kg_m3),
         bl.PressureBoundary('chamber', back_pressure_Pa)],
        [bl.Pipe('line', 'source', 'injector_in', line_length_m, diameter_m,
                 density_kg_m3, wave_speed_m_s, friction_factor,
                 vapor_pressure_Pa=vapor_pressure_Pa, gas_fraction=1e-7),
         bl.Resistance('injector', 'injector_in', 'chamber', dp / me ** 2,
                       role='injector')])
    m0 = density_kg_m3 * alan * v
    # Kolonun ucu çarpma anında arka basınçtadır
    r = n.transient(settle_time_s, reaches_min=reaches,
                    initial=n.state_from_flows(
                        {'line': m0, 'injector': m0},
                        {'injector_in': back_pressure_Pa}))
    p = r['pressure_Pa']['injector_in']
    kapali = injector_impact_pressure(
        front_velocity_m_s=v, density_kg_m3=density_kg_m3,
        wave_speed_m_s=wave_speed_m_s, front_pressure_Pa=back_pressure_Pa)
    return {'status': 'computed', 'fill_time_s': dolum['impact']['time_s'],
            'front_velocity_m_s': v,
            'slam_pressure_closed_end_Pa': kapali,
            'slam_pressure_injector_Pa': dolum['impact']['pressure_Pa'],
            'peak_pressure_Pa': float(p[1:].max()),
            'settled_pressure_Pa': float(p[-1]),
            'fill': dolum, 'history': r, 'warnings': r['warnings'],
            'not_modelled': dict(NOT_MODELLED)}
