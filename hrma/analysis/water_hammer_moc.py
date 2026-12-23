"""Su koçu zaman geçmişi — karakteristikler yöntemi (V35 BESLEME, W1).

``water_hammer`` tek sayı verir (Joukowsky / Michaud tepe) ve EMNİYET HÜKMÜ
orada kalır. Bu modül aynı hattın p(x, t) çözümünü üretir: rezervuar - tek
boru - vana, kararlı Darcy sürtünmesi, seçilen kapanma yasası.

Denklemler
----------
Süreklilik ve momentum, dx/dt = ±a karakteristikleri boyunca (basınç p, hız
V; hat yatay)::

    C+ :  p_P = C_P - B_P·V_P,   C_P = p_A + ρa·V_A,  B_P = ρa + R·|V_A|
    C- :  p_P = C_M + B_M·V_P,   C_M = p_B - ρa·V_B,  B_M = ρa + R·|V_B|
    R = ρ·f·Δx / (2D)

Sürtünme terimi R·V_P·|V_A| biçimindedir: kararlı akışı tam korur ve büyük
sürtünmede kararlıdır. Courant sayısı 1'dir (Δt = Δx/a); ara değer
hesaplanmaz, bu yüzden dalga cephesi yayılmaz.

Sınırlar: yukarıda sabit basınç; aşağıda orifis yasalı vana ve ona seri
sabit direnç (enjektör gibi; verilmezse sıfır)::

    V = V_0·sqrt((p_vana - p_son) / (Δp_v0/τ² + Δp_s0))

``Δp_v0`` ve ``Δp_s0`` anma debisindeki düşümler, ``p_son`` seri direncin
arkasındaki SABİT basınçtır. Δp_s0 = 0'da bilinen τ·V_0·sqrt(Δp/Δp_v0)
yasasına iner. Ya da kapanma doğrudan hız yasası olarak verilir (``linear_velocity``).

Kaynaklar
---------
* Yöntem: Wylie & Streeter, "Fluid Transients" (1978) Böl. 3; Chaudhry,
  "Applied Hydraulic Transients" Böl. 3. KAYNAK DOĞRULANMADI: kitaplar bu
  çalışmada açılamadı, denklem numarası verilmez. Aynı denklemler Lee, Xing
  & Sela (2022), doi:10.2166/9781789062380_0215, Eş. 9.4-9.17'de okundu.
* Doğrulama vakaları: Berrier, "Dynamics of Propellant Feedline Systems",
  AFIT/GA/AA/85D-2 (ADA184865) Böl. IV-V (Wylie & Streeter tek boru
  örneği) ve Lee ve ark. §9.2.9.

Michaud'nun yeri
----------------
Michaud indirgemesi hızın DOĞRUSAL düştüğünü varsayar. Orifis yasalı vanada
açıklık doğrusal azalsa da hız uzun süre korunur ve kapanmanın sonunda
hızla düşer; Δp_v0 küçükse tepe Joukowsky değerine yaklaşır. Çıktıdaki
``comparison`` bloğu bu farkı sayıyla verir.

Kolon ayrılmasının DİNAMİĞİ çözülmez: basınç buhar basıncına indiği andan
sonrası ``valid`` maskesiyle geçersizdir. Kullanıcıya görünen metinler
İngilizcedir.
"""

import math
from typing import Dict, Optional, Sequence

import numpy as np

from hrma.analysis._input_guards import (require_non_negative,
                                         require_positive,
                                         require_whole_number)
from hrma.analysis.feed_route import not_computed
from hrma.analysis.regen_cooling import haaland_friction_factor
from hrma.analysis.water_hammer import (FLUID_PROPERTIES,
                                        WORKING_PRESSURE_REFERENCES,
                                        critical_closure_time,
                                        joukowsky_pressure_rise,
                                        slow_closure_pressure_rise,
                                        wave_speed)
from hrma.constants import P_SEA_LEVEL_PA
from hrma.data.materials_db import get_material

__all__ = [
    'CLOSURE_LAWS',
    'NOT_MODELLED',
    'closure_fraction',
    'solve_reservoir_pipe_valve',
    'water_hammer_transient',
]

#: Kapanma yasaları. ``linear_velocity`` hızı, ötekiler orifis açıklığını
#: (τ) tarif eder.
CLOSURE_LAWS = ('linear', 'power', 'equal_percentage', 'table',
                'linear_velocity')

#: Tepe ⟷ kapalı biçim kıyasının bandı (B1 tasarımı §1.3, W1 bekçisi).
#: Hüküm değildir; dışına çıkış yalnız beyan edilir.
CLOSED_FORM_BAND = 0.10

#: Kapanma bittikten sonra izlenen gidiş-dönüş sayısı (4 × 2L/a = 8L/a).
DEFAULT_ROUND_TRIPS = 4
DEFAULT_REACHES = 50
#: Çözüm ağının tavanı (düğüm × adım); aşımda ret, sessiz kabalaştırma yok.
MAX_GRID_POINTS = 50_000_000

NOT_MODELLED = {
    'column_separation_dynamics': (
        'Cavity growth and rejoining are NOT modelled (no DVCM/DGCM). '
        'Results after the pressure first reaches the vapour pressure are '
        'masked; the rejoining peak stays with the water_hammer module.'),
    'unsteady_friction': (
        'Unsteady (frequency-dependent) friction is NOT modelled; steady '
        'Darcy friction underestimates the decay of late cycles.'),
    'fluid_structure_interaction': (
        'Pipe motion and Poisson/junction coupling are NOT modelled.'),
    'system': (
        'Pump characteristics, branches, parallel legs, elbows, filters and '
        'elevation are NOT modelled: one uniform horizontal pipe between a '
        'constant-pressure source and the valve. The pressure behind the '
        'valve (or behind the optional series resistance) is held '
        'constant; chamber pressure decay is NOT followed.'),
    'gas': ('Free gas and two-phase flow are NOT modelled.'),
}


# ===========================================================================
# Kapanma yasası
# ===========================================================================
def closure_fraction(t_s, *, law: str, closure_time_s: float,
                     exponent: Optional[float] = None,
                     rangeability: Optional[float] = None,
                     table: Optional[Sequence[Sequence[float]]] = None):
    """Kapanma oranı (1 = açık, 0 = kapalı); ``t_s`` skaler ya da dizi.

    ``closure_time_s = 0`` ani kapanmadır (t > 0'da kapalı). Eşit yüzdeli
    yasada ``rangeability``, üs yasasında ``exponent`` verilmelidir;
    varsayılanları yoktur.
    """
    if law not in CLOSURE_LAWS:
        raise ValueError(f'law must be one of {list(CLOSURE_LAWS)} '
                         f'(got {law!r})')
    t = np.asarray(t_s, dtype=float)
    if law == 'table':
        if table is None:
            raise ValueError("law 'table' needs the closure table "
                             '[(time_s, opening), ...]')
        tab = np.asarray(table, dtype=float)
        if (tab.ndim != 2 or tab.shape[1] != 2 or len(tab) < 2
                or not np.all(np.isfinite(tab))
                or np.any(np.diff(tab[:, 0]) <= 0.0) or tab[0, 0] != 0.0
                or np.any(tab[:, 1] < 0.0) or np.any(tab[:, 1] > 1.0)):
            raise ValueError('table must start at t = 0 with strictly '
                             'increasing times and openings within 0..1')
        return np.interp(t, tab[:, 0], tab[:, 1])
    t_c = require_non_negative(closure_time_s, 'closure_time_s', '[s]')
    if t_c == 0.0:
        return np.where(t > 0.0, 0.0, 1.0)
    u = np.clip(t / t_c, 0.0, 1.0)
    if law == 'equal_percentage':
        if rangeability is None:
            raise ValueError("law 'equal_percentage' needs the valve "
                             'rangeability; there is no default')
        oran = require_positive(rangeability, 'rangeability', '[-]')
        if oran <= 1.0:
            raise ValueError('rangeability must exceed 1')
        return np.where(u >= 1.0, 0.0, oran ** (-u))
    if law == 'power':
        if exponent is None:
            raise ValueError("law 'power' needs the closure exponent; there "
                             'is no default')
        return (1.0 - u) ** require_positive(exponent, 'exponent', '[-]')
    return 1.0 - u


# ===========================================================================
# Çözücü çekirdeği
# ===========================================================================
def _valve_velocity(c_p: float, b_p: float, tau: float, v0: float,
                    dp_valve: float, dp_series: float,
                    p_end: float) -> float:
    """C+ ile (vana + seri direnç) orifis yasasının çözümü; ters akış dâhil."""
    if tau <= 0.0:
        return 0.0
    k = v0 * v0 / (2.0 * (dp_valve / (tau * tau) + dp_series))
    surus = c_p - p_end
    kok = math.sqrt((b_p * k) ** 2 + 2.0 * k * abs(surus))
    # Eşlenik biçim: büyük b_p·k'da iki yakın sayının farkı alınmaz.
    return math.copysign(2.0 * k * abs(surus) / (kok + b_p * k), surus)


def solve_reservoir_pipe_valve(*, length_m: float, diameter_m: float,
                               density_kg_m3: float, wave_speed_m_s: float,
                               friction_factor: float,
                               initial_velocity_m_s: float,
                               upstream_pressure_Pa: float,
                               valve_pressure_drop_Pa: Optional[float],
                               series_pressure_drop_Pa: float = 0.0,
                               closure_law: str = 'linear',
                               closure_time_s: float = 0.0,
                               exponent: Optional[float] = None,
                               rangeability: Optional[float] = None,
                               table: Optional[Sequence] = None,
                               duration_s: Optional[float] = None,
                               probe_x_m: Optional[float] = None,
                               reaches: int = DEFAULT_REACHES) -> Dict:
    """Rezervuar - boru - vana geçici akışı; numpy dizileri döner (SI).

    ``friction_factor = 0`` açıkça istenen sürtünmesiz çözümdür.
    ``valve_pressure_drop_Pa`` vananın TAM AÇIK kararlı düşümüdür; hız
    yasasında kullanılmaz (None olabilir), orifis yasalarında zorunludur.
    ``series_pressure_drop_Pa`` vananın arkasındaki sabit direncin anma
    debisindeki düşümüdür (0: vana çıkış basıncı sabit).

    ``probe_x_m`` vana dışında izlenen kesittir (yukarı uçtan ölçülür, en
    yakın düğüm alınır); verilmezse hattın ortasıdır.
    """
    boy = require_positive(length_m, 'length_m', '[m]')
    d = require_positive(diameter_m, 'diameter_m', '[m]')
    rho = require_positive(density_kg_m3, 'density_kg_m3', '[kg/m^3]')
    a = require_positive(wave_speed_m_s, 'wave_speed_m_s', '[m/s]')
    f = require_non_negative(friction_factor, 'friction_factor', '[-]')
    v0 = require_positive(initial_velocity_m_s, 'initial_velocity_m_s',
                          '[m/s]')
    p_up = require_positive(upstream_pressure_Pa, 'upstream_pressure_Pa',
                            '[Pa]')
    n = require_whole_number(reaches, 'reaches', '[-]')
    if n < 2:
        raise ValueError('reaches must be at least 2')
    hiz_yasasi = closure_law == 'linear_velocity'
    dp0 = p_son = None
    dp_seri = require_non_negative(series_pressure_drop_Pa,
                                   'series_pressure_drop_Pa', '[Pa]')
    dx = boy / n
    dt = dx / a
    x = np.linspace(0.0, boy, n + 1)
    x_iz = (0.5 * boy if probe_x_m is None else
            require_non_negative(probe_x_m, 'probe_x_m', '[m]'))
    if x_iz > boy:
        raise ValueError('probe_x_m lies beyond the line')
    i_iz = int(round(x_iz / dx))
    p = p_up - f * x / d * 0.5 * rho * v0 * v0
    if p[-1] <= 0.0:
        raise ValueError(
            'the steady friction loss exceeds the upstream pressure: the '
            'supplied velocity cannot flow through this line')
    if not hiz_yasasi:
        if valve_pressure_drop_Pa is None:
            raise ValueError('valve_pressure_drop_Pa (fully open valve) is '
                             f"required for closure_law '{closure_law}'")
        dp0 = require_positive(valve_pressure_drop_Pa,
                               'valve_pressure_drop_Pa', '[Pa]')
        p_son = float(p[-1]) - dp0 - dp_seri

    gidis_donus = critical_closure_time(boy, a)
    if closure_law == 'table':
        bitis = float(np.asarray(table, dtype=float)[-1, 0]
                      if table is not None else 0.0)
    else:
        bitis = require_non_negative(closure_time_s, 'closure_time_s', '[s]')
    sure = (bitis + DEFAULT_ROUND_TRIPS * gidis_donus if duration_s is None
            else require_positive(duration_s, 'duration_s', '[s]'))
    adim = int(math.ceil(sure / dt * (1.0 - 1e-12)))
    if (adim + 1) * (n + 1) > MAX_GRID_POINTS:
        raise ValueError(
            f'{adim} steps on {n} reaches exceed the grid limit; shorten '
            'duration_s or use fewer reaches')
    t = dt * np.arange(adim + 1)
    tau = closure_fraction(t, law=closure_law, closure_time_s=bitis,
                           exponent=exponent, rangeability=rangeability,
                           table=table)

    z = rho * a
    r = rho * f * dx / (2.0 * d)
    v = np.full(n + 1, v0)
    p_vana, v_vana = np.empty(adim + 1), np.empty(adim + 1)
    p_iz, v_giris = np.empty(adim + 1), np.empty(adim + 1)
    p_vana[0], v_vana[0] = p[-1], v0
    p_iz[0], v_giris[0] = p[i_iz], v0
    en_az_t = np.empty(adim + 1)
    en_az_t[0] = p.min()
    zarf_ust, zarf_alt = p.copy(), p.copy()
    for k in range(1, adim + 1):
        c_p = p[:-1] + z * v[:-1]
        b_p = z + r * np.abs(v[:-1])
        c_m = p[1:] - z * v[1:]
        b_m = z + r * np.abs(v[1:])
        p_yeni, v_yeni = np.empty(n + 1), np.empty(n + 1)
        # İç düğüm i: C+ (i-1)'den, C- (i+1)'den gelir.
        v_yeni[1:-1] = (c_p[:-1] - c_m[1:]) / (b_p[:-1] + b_m[1:])
        p_yeni[1:-1] = c_p[:-1] - b_p[:-1] * v_yeni[1:-1]
        p_yeni[0] = p_up
        v_yeni[0] = (p_up - c_m[0]) / b_m[0]
        if hiz_yasasi:
            v_yeni[-1] = v0 * tau[k]
        else:
            v_yeni[-1] = _valve_velocity(float(c_p[-1]), float(b_p[-1]),
                                         float(tau[k]), v0, dp0, dp_seri,
                                         p_son)
        p_yeni[-1] = c_p[-1] - b_p[-1] * v_yeni[-1]
        p, v = p_yeni, v_yeni
        p_vana[k], v_vana[k] = p[-1], v[-1]
        p_iz[k], v_giris[k] = p[i_iz], v[0]
        en_az_t[k] = p.min()
        np.maximum(zarf_ust, p, out=zarf_ust)
        np.minimum(zarf_alt, p, out=zarf_alt)
    return {'t_s': t, 'x_m': x, 'opening': tau,
            'p_valve_Pa': p_vana, 'p_probe_Pa': p_iz,
            'probe_x_m': float(x[i_iz]),
            'v_valve_m_s': v_vana, 'v_upstream_m_s': v_giris,
            'p_line_min_Pa': en_az_t,
            'p_envelope_max_Pa': zarf_ust, 'p_envelope_min_Pa': zarf_alt,
            'dt_s': dt, 'reaches': n, 'courant': a * dt / dx,
            'round_trip_s': gidis_donus, 'closure_end_s': bitis}


# ===========================================================================
# Hat düzeyi sarmalayıcı
# ===========================================================================
def _friction(friction_factor, rho, v, d, viscosity, roughness):
    if friction_factor is not None:
        return (require_non_negative(friction_factor, 'friction_factor',
                                     '[-]'), 'supplied by the caller')
    re = rho * v * d / require_positive(viscosity, 'dynamic_viscosity_Pa_s',
                                        '[Pa.s]')
    eps = require_non_negative(roughness, 'roughness_m', '[m]')
    return haaland_friction_factor(re, eps / d), 'Haaland (1983)'


def water_hammer_transient(*, fluid: Optional[str] = None,
                           line_length_m: Optional[float] = None,
                           line_id_mm: Optional[float] = None,
                           wall_thickness_mm: Optional[float] = None,
                           pipe_material: Optional[str] = None,
                           flow_velocity_m_s: Optional[float] = None,
                           upstream_pressure_bar: Optional[float] = None,
                           valve_pressure_drop_bar: Optional[float] = None,
                           series_pressure_drop_bar: Optional[float] = None,
                           closure_law: str = 'linear',
                           valve_closure_time_ms: Optional[float] = None,
                           exponent: Optional[float] = None,
                           rangeability: Optional[float] = None,
                           closure_table_ms: Optional[Sequence] = None,
                           friction_factor: Optional[float] = None,
                           dynamic_viscosity_Pa_s: Optional[float] = None,
                           roughness_m: Optional[float] = None,
                           pressure_reference: Optional[str] = None,
                           reaches: int = DEFAULT_REACHES) -> Dict:
    """Besleme hattının su koçu dizisi ve kapalı biçimle kıyası.

    ``valve_closure_time_ms`` verilmezse kapanma anidir. Akışkan
    özellikleri ``water_hammer.FLUID_PROPERTIES`` tablosundandır.
    ``series_pressure_drop_bar`` vananın arkasındaki direncin (enjektör)
    düşümüdür; verilmezse vana çıkış basıncı sabit sayılır ve bu
    ``warnings`` içinde yazılır.
    ``pressure_reference`` ('absolute' | 'gauge') buhar basıncı kıyası için
    gerekir; verilmezse ve iki okuma farklı sonuç veriyorsa bayrak ``None``
    kalır, maske düşük (mutlak) okumaya göre kurulur.
    """
    zorunlu = {'fluid': fluid, 'line_length_m': line_length_m,
               'line_id_mm': line_id_mm,
               'wall_thickness_mm': wall_thickness_mm,
               'pipe_material': pipe_material,
               'flow_velocity_m_s': flow_velocity_m_s,
               'upstream_pressure_bar': upstream_pressure_bar}
    if closure_law != 'linear_velocity':
        zorunlu['valve_pressure_drop_bar'] = valve_pressure_drop_bar
    if friction_factor is None:
        zorunlu.update(dynamic_viscosity_Pa_s=dynamic_viscosity_Pa_s,
                       roughness_m=roughness_m)
    eksik = [ad for ad, v in zorunlu.items() if v is None]
    if eksik:
        return not_computed('the pressure history needs the line, the fluid, '
                            'the valve and a friction model', eksik)
    anahtar = str(fluid).lower()
    if anahtar not in FLUID_PROPERTIES:
        return not_computed(f"fluid '{fluid}' is not in the water-hammer "
                            'fluid table', ['fluid'])
    if (pressure_reference is not None
            and pressure_reference not in WORKING_PRESSURE_REFERENCES):
        raise ValueError('pressure_reference must be one of '
                         f'{list(WORKING_PRESSURE_REFERENCES)}')
    akiskan = FLUID_PROPERTIES[anahtar]
    rho = float(akiskan['density_kg_m3'])
    boy = require_positive(line_length_m, 'line_length_m', '[m]')
    d = require_positive(line_id_mm, 'line_id_mm', '[mm]') / 1e3
    cidar = require_positive(wall_thickness_mm, 'wall_thickness_mm',
                             '[mm]') / 1e3
    v0 = require_positive(flow_velocity_m_s, 'flow_velocity_m_s', '[m/s]')
    try:
        mal = get_material(pipe_material)
    except KeyError as exc:
        return not_computed(str(exc), ['pipe_material'])
    a, _ = wave_speed(float(akiskan['bulk_modulus_Pa']), rho, d, cidar,
                      float(mal['elastic_modulus']))
    f, f_kaynak = _friction(friction_factor, rho, v0, d,
                            dynamic_viscosity_Pa_s, roughness_m)
    t_c = (0.0 if valve_closure_time_ms is None
           else require_non_negative(valve_closure_time_ms,
                                     'valve_closure_time_ms', '[ms]') / 1e3)
    tablo = (None if closure_table_ms is None else
             [(float(q[0]) / 1e3, float(q[1])) for q in closure_table_ms])
    girdi = dict(
        length_m=boy, diameter_m=d, density_kg_m3=rho, wave_speed_m_s=a,
        friction_factor=f, initial_velocity_m_s=v0,
        upstream_pressure_Pa=1e5 * require_positive(
            upstream_pressure_bar, 'upstream_pressure_bar', '[bar]'),
        valve_pressure_drop_Pa=(
            None if valve_pressure_drop_bar is None
            else 1e5 * require_positive(valve_pressure_drop_bar,
                                        'valve_pressure_drop_bar', '[bar]')),
        series_pressure_drop_Pa=(
            0.0 if series_pressure_drop_bar is None
            else 1e5 * require_non_negative(
                series_pressure_drop_bar, 'series_pressure_drop_bar',
                '[bar]')),
        closure_law=closure_law, closure_time_s=t_c, exponent=exponent,
        rangeability=rangeability, table=tablo)
    coz = solve_reservoir_pipe_valve(reaches=reaches, **girdi)

    # --- kolon ayrılması: buhar basıncı MUTLAK basınçla kıyaslanır ---
    p_v = akiskan.get('vapor_pressure_Pa')
    en_az = coz['p_line_min_Pa']
    ayrilma = None
    gecerli = np.ones(len(en_az), dtype=bool)
    ilk = None
    if p_v is not None:
        okuma = {'absolute': en_az <= p_v,
                 'gauge': en_az + P_SEA_LEVEL_PA <= p_v}
        if pressure_reference is not None:
            carpan = okuma[pressure_reference]
            ayrilma = bool(carpan.any())
        else:
            carpan = okuma['absolute']
            if bool(carpan.any()) == bool(okuma['gauge'].any()):
                ayrilma = bool(carpan.any())
        if carpan.any():
            i = int(np.argmax(carpan))
            ilk = float(coz['t_s'][i])
            gecerli[i:] = False

    p_vana = coz['p_valve_Pa']
    maske = np.where(gecerli, p_vana, -np.inf)
    i_tepe = int(np.argmax(maske))
    artis = float(p_vana[i_tepe] - p_vana[0])
    jouk = joukowsky_pressure_rise(rho, a, v0)
    michaud = slow_closure_pressure_rise(
        jouk, coz['round_trip_s'], max(coz['closure_end_s'], coz['dt_s']))
    oran = artis / michaud
    kaba = solve_reservoir_pipe_valve(
        reaches=max(2, coz['reaches'] // 2), **girdi)
    kaba_artis = float(kaba['p_valve_Pa'].max() - kaba['p_valve_Pa'][0])
    tam_artis = float(p_vana.max() - p_vana[0])
    uyarilar = []
    if series_pressure_drop_bar is None and closure_law != 'linear_velocity':
        uyarilar.append(
            'no series resistance behind the valve was supplied: the valve '
            'outlet pressure is held constant')
    if coz['opening'][-1] > 0.0:
        uyarilar.append(
            'the valve does not close fully; the closed-form comparison '
            'assumes a full stop')
    if p_v is None:
        uyarilar.append(
            'column separation was NOT evaluated: this fluid has no vapour '
            'pressure in the table, so the history is not screened')
    elif ayrilma is None:
        uyarilar.append(
            'the column-separation result depends on whether the pressure '
            'is absolute or gauge; send pressure_reference')
    if oran > 1.0 + CLOSED_FORM_BAND:
        uyarilar.append(
            f'the computed pressure rise is {oran:.3g} times the closed-form '
            'slow-closure value used by the water_hammer verdict')
    return {
        'status': 'computed',
        'fluid': anahtar,
        't_s': coz['t_s'].tolist(),
        'opening': coz['opening'].tolist(),
        'p_valve_bar': (p_vana / 1e5).tolist(),
        'p_mid_bar': (coz['p_probe_Pa'] / 1e5).tolist(),
        'v_valve_m_s': coz['v_valve_m_s'].tolist(),
        'valid': gecerli.tolist(),
        'x_m': coz['x_m'].tolist(),
        'p_envelope_max_bar': (coz['p_envelope_max_Pa'] / 1e5).tolist(),
        'p_envelope_min_bar': (coz['p_envelope_min_Pa'] / 1e5).tolist(),
        'envelope_valid': bool(gecerli.all()),
        'p_steady_valve_bar': float(p_vana[0] / 1e5),
        'p_peak_bar': float(p_vana[i_tepe] / 1e5),
        't_peak_s': float(coz['t_s'][i_tepe]),
        'peak_is_masked': bool(p_vana.max() > p_vana[i_tepe]),
        'p_min_bar': float(en_az.min() / 1e5),
        'column_separation_flag': ayrilma,
        'column_separation_time_s': ilk,
        'vapor_pressure_bar': None if p_v is None else p_v / 1e5,
        'pressure_reference': pressure_reference,
        'wave_speed_m_s': a,
        'friction_factor': f,
        'friction_factor_source': f_kaynak,
        'friction_recovery_bar': float(
            girdi['upstream_pressure_Pa'] - p_vana[0]) / 1e5,
        'round_trip_ms': coz['round_trip_s'] * 1e3,
        'comparison': {
            'moc_pressure_rise_bar': artis / 1e5,
            'joukowsky_pressure_rise_bar': jouk / 1e5,
            'closed_form_pressure_rise_bar': michaud / 1e5,
            'moc_over_closed_form': oran,
            'within_band': bool(abs(oran - 1.0) <= CLOSED_FORM_BAND),
            'band': CLOSED_FORM_BAND,
            '_basis': ('closed form = Joukowsky, or the linear (Michaud) '
                       'reduction for closures slower than 2L/a, exactly as '
                       'the water_hammer module computes it. The safety '
                       'verdict stays with that module; a ratio above 1 '
                       'means its slow-closure peak is NOT an upper bound '
                       'for this closure law. The computed rise starts from '
                       'the steady valve pressure, so it includes the line '
                       'friction recovered when the flow stops.'),
        },
        'numerics': {
            'reaches': coz['reaches'], 'dt_s': coz['dt_s'],
            'steps': len(coz['t_s']) - 1, 'courant': coz['courant'],
            'coarse_grid_reaches': kaba['reaches'],
            'rise_change_from_coarse_grid': (
                (tam_artis - kaba_artis) / tam_artis if tam_artis else 0.0),
        },
        'warnings': uyarilar,
        'not_modelled': dict(NOT_MODELLED),
    }
