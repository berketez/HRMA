"""Çok portlu hibrit yakıtta web dayanımı ve dilim kopması (ön tasarım kestirimi).

İki kırılma yolu, iki basit model:

1. **Web'in eğilmesi.** İki port arasındaki yakıt şeridi (kol, daireler arası boğaz,
   çapsal duvar) port basınçları farklıysa yandan yüklenir. Boyu genişliğinden çok uzun
   olduğu için genişliği boyunca iki ucu ankastre şerittir. Yumuşak yakıt (HTPB) kalınlığı
   kadar sehim yapar ve gerilerek taşır; bu yüzden denklem gergili şerittir::

       D·w'''' − N·w'' = p,   N = E'·t·(1/2b)·∫w'² dx,   E' = E/(1−ν²),  D = E'·t³/12

   Kapalı çözüm (u = (b/2)·√(N/D)): ankastre momenti ``(p·b²/4)·(u·coth u − 1)/u²``;
   N -> 0 iken bilinen ``p·b²/12``. Gerilme ``N/t + 6M/t²``, kayma ``1,5·(p·b/2)/t``.
   (Timoshenko & Woinowsky-Krieger, Theory of Plates and Shells, 1. bölüm: uzun dikdörtgen
   levhanın silindirik eğilmesi. Kitap elde değil; bağıntı burada türetildi, test
   bağımsız sayısal çözümle karşılaştırır.)

2. **İç parçanın kopması.** Portların içinde kalan yakıt (göbek + kollar ya da çapsal
   duvar) dış halkaya yalnız web köklerinden bağlıdır. Eksenel ivme ve port boyunca
   basınç düşümü onu çıkışa iter; kökteki kayma ``F/(n·t·L)``.

YÜK: komşu portların basınç farkı ÖLÇÜLMÜŞ bir büyüklük değildir. Portlar aynı ön ve art
odaya açıldığı için fark, tek portun kendi basınç düşümünü aşamaz; bu düşüm üst sınır
olarak uygulanır (:func:`port_pressure_drop_bound_pa`). Hüküm de buna göre adlıdır:
``ok_at_bound`` üst sınır yükte bile dayanır; ``fails_at_bound`` üst sınır yükte dayanmaz,
yani uygunluk gösterilemedi (kırılır demek değildir).

HESAPLANMAYANLAR: yüzeye yakın ısınmış ya da erimiş tabakanın yumuşaması, yaşlanma, hız ve
sıcaklık etkisi, ateşleme basınç darbesi, titreşim, çatlak, dış halkanın gövdeye yapışması.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional

import numpy as np

from hrma.analysis.hybrid_regression_models import RegressionInputError, _positive
from hrma.constants import G_0, R_UNIVERSAL

#: Bu oranın üstünde sehim artık küçük değildir; gerilmeyi çekme (zar) taşır.
LARGE_DEFLECTION_RATIO = 0.5


@dataclass(frozen=True)
class FuelStrength:
    """Oda sıcaklığında yakıtın çekme dayanımı aralığı [Pa] ve esneklik modülü [Pa]."""
    tensile_low_pa: float
    tensile_high_pa: float
    elastic_modulus_pa: float
    poisson_ratio: float
    source: str
    source_status: str

    @property
    def shear_low_pa(self) -> float:
        """Tresca: τ = σ/2. Yakıtlar için yayımlanmış kayma dayanımı bulunamadı."""
        return 0.5 * self.tensile_low_pa


#: Yalnız künyesi olan yakıtlar. PE, PMMA, ABS, PLA için kaynak aranmadı -> hesap yok.
FUEL_STRENGTH: Dict[str, FuelStrength] = {
    'htpb': FuelStrength(
        0.51e6, 1.0e6, 2.8e6, 0.495,
        'Quagliano, Wittemberg, Gonzalez & Bacigalupe, J. Research Updates in Polymer '
        'Science 4 (2015) 50-55, Table 1: HTPB/IPDI elastomer 0.51-0.58 MPa, elongation '
        '255-440 %, cured 7 days at 20 C (liner, TiO2 filled); upper value: cured HTPB is '
        '"of the order of 1 MPa or below" (review, search excerpt). Modulus and Poisson '
        'ratio: HRMA fuel table (NASA SP-8075 citation, not re-read)',
        'table_read_for_liner_grade_only'),
    'paraffin': FuelStrength(
        0.94e6, 1.78e6, 512e6, 0.33,
        'Lower: mean ultimate tensile strength of pure paraffin 0.94 MPa (review of '
        'paraffin hybrid fuels with additives, Veale et al. 2017); upper and modulus: '
        'SasolWax 0907 yield 1.78 MPa, E 512 MPa, yield strain 1.05 % at 23 C, 1 mm/min '
        '(Acta Astronautica 206, 2023, 284-298). Poisson ratio 0.33: assumption',
        'values_from_search_excerpts_full_text_not_opened'),
}


def port_pressure_drop_bound_pa(total_flux_kg_m2_s: float, length_m: float,
                                hydraulic_diameter_m: float, pressure_pa: float,
                                gas_temperature_k: float,
                                molecular_weight_kg_kmol: float,
                                viscosity_pa_s: float) -> Dict:
    """Tek portun giriş-çıkış basınç düşümünün üst sınırı [Pa].

    Sabit kesitte momentum: ``Δp = G²/ρ_çıkış + 4f·(L/D_h)·G²/(2ρ)``; G çıkıştaki toplam
    akı, ρ alev sıcaklığındaki gaz (en düşük yoğunluk) ve giriş momentumu sıfır alınır:
    üçü de düşümü büyütür. f = 0,046·Re^-0,2 (McAdams), üflemenin azaltması yok sayılır.
    """
    from hrma.analysis.hybrid_port_march import FANNING_COEFFICIENT
    g, length, d, p, t, w, mu = (float(_positive(v, n)) for v, n in (
        (total_flux_kg_m2_s, 'total_flux_kg_m2_s'), (length_m, 'length_m'),
        (hydraulic_diameter_m, 'hydraulic_diameter_m'), (pressure_pa, 'pressure_pa'),
        (gas_temperature_k, 'gas_temperature_k'),
        (molecular_weight_kg_kmol, 'molecular_weight_kg_kmol'),
        (viscosity_pa_s, 'viscosity_pa_s')))
    rho = p * w / (R_UNIVERSAL * t)
    momentum = g * g / rho
    friction = 2.0 * FANNING_COEFFICIENT * (g * d / mu) ** -0.2 * length / d * g * g / rho
    return {'pressure_drop_pa': momentum + friction, 'momentum_pa': momentum,
            'friction_pa': friction, 'gas_density_kg_m3': rho,
            'basis': 'upper bound: zero inlet momentum, flame-temperature gas, no blowing '
                     'relief of friction'}


# --- 1. Gergili ankastre şerit ------------------------------------------------

_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(24)
_NODES, _WEIGHTS = 0.5 * (_NODES + 1.0), 0.5 * _WEIGHTS


def _slope_integral(u: float) -> float:
    """``∫₀¹ g² dξ``, ``g = [sinh(uξ)/sinh u − ξ]/u²`` (boyutsuz eğim, ξ = x/(b/2)).

    u -> 0 sınırı 2/945. Küçük u'da kapalı biçim birbirini götürür, sayısal integral alınır.
    """
    if u <= 2.0:
        g = (np.sinh(u * _NODES) / math.sinh(u) - _NODES) / (u * u)
        return float(np.dot(_WEIGHTS, g * g))
    coth = 1.0 / math.tanh(u)
    csch2 = 0.0 if u > 300.0 else 1.0 / math.sinh(u) ** 2
    return (0.5 * coth / u - 0.5 * csch2 - 2.0 * (coth / u - 1.0 / (u * u))
            + 1.0 / 3.0) / u ** 4


def clamped_strip(span_m: float, thickness_m: float, pressure_pa: float,
                  elastic_modulus_pa: float, poisson_ratio: float) -> Dict:
    """İki ucu ankastre, uçları birbirine yaklaşmayan uzun şerit; düzgün yanal basınç."""
    b, t, p, e = (float(_positive(v, n)) for v, n in (
        (span_m, 'span_m'), (thickness_m, 'thickness_m'), (pressure_pa, 'pressure_pa'),
        (elastic_modulus_pa, 'elastic_modulus_pa')))
    if not 0.0 <= poisson_ratio < 0.5:
        raise RegressionInputError('poisson_ratio', poisson_ratio, 'in [0, 0.5)')
    ep = e / (1.0 - poisson_ratio ** 2)
    rigidity = ep * t ** 3 / 12.0

    half = 0.5 * b
    # N = u²·D/half² ile germe koşulu tek denklem olur: u² = Q·I(u); sol yan artar,
    # sağ yan azalır, kök tektir.
    big_q = 6.0 * (p * half ** 4 / (rigidity * t)) ** 2
    lo, hi = 1e-2 * min(1.0, math.sqrt(big_q)), 1.0
    while hi * hi < big_q * _slope_integral(hi):
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if mid * mid < big_q * _slope_integral(mid) else (lo, mid)
        if hi - lo <= 1e-14 * hi:
            break
    u = 0.5 * (lo + hi)
    n_force = rigidity * (u / half) ** 2
    if u < 1e-2:                   # u·coth u − 1 ≈ u²/3: gerilmenin katkısı < 1e-5
        moment, deflection = p * b * b / 12.0, p * b ** 4 / (384.0 * rigidity)
    else:
        moment = p * half ** 2 * (u / math.tanh(u) - 1.0) / (u * u)
        deflection = p * half ** 4 / rigidity * (0.5 - math.tanh(0.5 * u) / u) / (u * u)
    linear_deflection = p * b ** 4 / (384.0 * rigidity)
    bending, membrane = 6.0 * moment / t ** 2, n_force / t
    return {'stress_max_pa': bending + membrane, 'bending_stress_pa': bending,
            'membrane_stress_pa': membrane, 'shear_stress_pa': 0.75 * p * b / t,
            'edge_moment_n': moment, 'tension_n_m': n_force, 'deflection_m': deflection,
            'deflection_ratio': deflection / t,
            'linear_deflection_ratio': linear_deflection / t,
            'regime': ('large_deflection' if linear_deflection / t > LARGE_DEFLECTION_RATIO
                       else 'small_deflection')}


# --- 2. Geometri: şekilden web elemanı ve iç parça ----------------------------

def web_elements(port_set, webs) -> Dict:
    """Verilen gerilemelerde portlar arası web ve dış halkaya bağlı iç parça.

    ``webs``: ``{port adı: w [m]}`` ya da tek sayı. Yanıt: ``applicable``, web ``thickness_m``
    (en ince yer), ``span_m`` (yanal genişlik), iç parçanın kesiti ``core_area_m2`` ve
    onu tutan kök sayısı ``roots``. Portlar arasında web'i olmayan şekilde neden yazılır.
    """
    w = webs if isinstance(webs, dict) else {p.name: float(webs) for p in port_set.ports}
    s, q = port_set.shape, port_set.parameters
    if s == 'wagon_wheel':
        n, ws = q['count'], w['slice']
        outer, thickness = q['outer_radius_m'] + ws, q['spoke_thickness_m'] - 2.0 * ws
        # Sivri dilimde (iç yay yok) kol, dilimin iç ucundan başlar.
        inner = max(q['hub_radius_m'] - ws, 0.0) if q['inner_arc'] else max(
            (0.5 * q['spoke_thickness_m'] + q['fillet_radius_m']) / math.sin(math.pi / n)
            - q['fillet_radius_m'] - ws, 0.0)
        span, roots = outer - inner, n
    elif s == 'circular_ring':
        n, wo = q['count'], w['outer']
        r = 0.5 * q['port_diameter_m'] + wo
        thickness = 2.0 * q['pitch_radius_m'] * math.sin(math.pi / n) - 2.0 * r
        # Kalınlık daireler arasında açılır; en ince değer port çapı boyunca sabit alınır
        # (gerilmeyi büyük gösterir).
        span, roots, outer = 2.0 * r, n, q['pitch_radius_m']
    elif s == 'double_d':
        wd = w['d']
        thickness, outer = q['web_thickness_m'] - 2.0 * wd, q['outer_radius_m'] + wd
        half = 0.5 * thickness
        span = 2.0 * math.sqrt(max(outer ** 2 - half ** 2, 0.0))
        roots = 2
    else:
        return {'applicable': False, 'reason': 'this shape has no fuel web between '
                'neighbouring ports that a pressure difference could bend' if s != 'helical'
                else 'the web of a helical port is a coil, not a strip; not modelled'}
    # Yuvarlama düzeyindeki kalınlık bitmiş web'dir (0 mm bırakılan web'in son anı).
    if thickness <= 1e-6 * port_set.outer_radius_m:
        return {'applicable': False, 'reason': 'the web has burned through'}
    # İç parça: kökleri birleştiren çemberin içindeki yakıt.
    void = 0.0
    for p in port_set.ports:
        area = p.count * p.free_area_m2(w[p.name])
        # Halkada portların yarıya yakını çemberin içindedir; tamamı düşülmez.
        void += 0.5 * area if (s == 'circular_ring' and p.name == 'outer') else area
    core = max(math.pi * outer ** 2 - void, 0.0)
    return {'applicable': True, 'reason': None, 'thickness_m': thickness, 'span_m': span,
            'roots': roots, 'core_area_m2': core}


# --- 3. Hüküm ----------------------------------------------------------------

def _not_evaluated(reason):
    return {'status': 'not_evaluated', 'reason': reason, 'stress_mpa': None,
            'safety_factor': None, 'warnings': [], 'source': None}


def evaluate_web(port_set, webs, length_m: float, fuel_key: str,
                 fuel_density_kg_m3: float, cross_web_pressure_pa: float,
                 axial_pressure_drop_pa: float, axial_acceleration_g: Optional[float] = None,
                 lateral_acceleration_g: float = 0.0,
                 required_safety_factor: float = 1.0,
                 load_basis: str = 'upper_bound') -> Dict:
    """Bir andaki web gerilmesi, emniyet katsayısı ve gereken en ince web.

    ``axial_acceleration_g`` verilmezse kopma hesabı yalnız basınç düşümüyle yapılır ve
    ``acceleration_status`` bunu söyler. Emniyet katsayısı, dayanımın ALT değeriyledir;
    üst değerle bulunan ``safety_factor_high`` yanında yazılır. ``load_basis``:
    ``upper_bound`` (hüküm ``ok_at_bound`` / ``fails_at_bound``) ya da ``supplied`` (kullanıcı
    port farkını biliyor; hüküm ``ok_at_load`` / ``fails_at_load``).
    """
    if load_basis not in ('upper_bound', 'supplied'):
        raise RegressionInputError('load_basis', load_basis, "'upper_bound' or 'supplied'")
    strength = FUEL_STRENGTH.get(fuel_key)
    if strength is None:
        return _not_evaluated(f'no sourced tensile strength for fuel {fuel_key!r}')
    length = float(_positive(length_m, 'length_m'))
    rho = float(_positive(fuel_density_kg_m3, 'fuel_density_kg_m3'))
    dp = float(_positive(cross_web_pressure_pa, 'cross_web_pressure_pa'))
    dp_ax = float(_positive(axial_pressure_drop_pa, 'axial_pressure_drop_pa'))
    target = float(_positive(required_safety_factor, 'required_safety_factor'))
    element = web_elements(port_set, webs)
    if not element['applicable']:
        return dict(_not_evaluated(element['reason']), status=(
            'not_evaluated' if port_set.shape != 'single_circular' else 'not_applicable'))
    t, b = element['thickness_m'], element['span_m']
    accel = 0.0 if axial_acceleration_g is None else float(axial_acceleration_g) * G_0

    def stresses(thickness):
        load = dp + rho * thickness * float(lateral_acceleration_g) * G_0
        strip = clamped_strip(b, thickness, load, strength.elastic_modulus_pa,
                              strength.poisson_ratio)
        push = element['core_area_m2'] * (dp_ax + rho * length * accel)
        return strip, push / (element['roots'] * thickness * length)

    def factor(thickness, tensile):
        strip, root = stresses(thickness)
        shear_allow = 0.5 * tensile
        return min(tensile / strip['stress_max_pa'], shear_allow / strip['shear_stress_pa'],
                   shear_allow / root)
    strip, root = stresses(t)
    modes = {'web_bending': strength.tensile_low_pa / strip['stress_max_pa'],
             'web_edge_shear': strength.shear_low_pa / strip['shear_stress_pa'],
             'core_ejection': strength.shear_low_pa / root}
    governing = min(modes, key=modes.get)
    sf = modes[governing]
    # Gereken kalınlık: genişlik sabitken emniyet kalınlıkla monoton artar.
    lo, hi = 1e-6 * b, b
    if factor(hi, strength.tensile_low_pa) < target:
        needed = None
    else:
        for _ in range(100):
            mid = math.sqrt(lo * hi)
            lo, hi = (mid, hi) if factor(mid, strength.tensile_low_pa) < target else (lo, mid)
            if hi / lo < 1.0 + 1e-10:
                break
        needed = hi
    ok = sf >= target
    warnings = [] if ok else [{
        'code': 'web_strength_not_shown', 'severity': 'warning',
        'params': {'web_mm': round(1e3 * t, 2), 'sf': round(sf, 2),
                   'needed_mm': None if needed is None else round(1e3 * needed, 1)},
        'fallback': 'The fuel web between the ports is not shown to survive the upper-bound '
                    'pressure difference; leave a thicker web or fire-test the grain.'}]
    return {
        'status': 'ok', 'load_basis': load_basis,
        'verdict': ('ok' if ok else 'fails') + (
            '_at_bound' if load_basis == 'upper_bound' else '_at_load'),
        'reason': None, 'governing_mode': governing,
        'stress_mpa': 1e-6 * strip['stress_max_pa'], 'safety_factor': sf,
        'safety_factor_high': factor(t, strength.tensile_high_pa),
        'safety_factors': modes, 'required_safety_factor': target,
        'web_thickness_mm': 1e3 * t, 'web_span_mm': 1e3 * b,
        'required_web_thickness_mm': None if needed is None else 1e3 * needed,
        'edge_shear_mpa': 1e-6 * strip['shear_stress_pa'], 'root_shear_mpa': 1e-6 * root,
        'deflection_mm': 1e3 * strip['deflection_m'], 'regime': strip['regime'],
        'linear_deflection_ratio': strip['linear_deflection_ratio'],
        'cross_web_pressure_kpa': 1e-3 * dp, 'axial_pressure_drop_kpa': 1e-3 * dp_ax,
        'acceleration_status': ('not_supplied' if axial_acceleration_g is None else 'ok'),
        'tensile_strength_mpa': [1e-6 * strength.tensile_low_pa,
                                 1e-6 * strength.tensile_high_pa],
        'strength_basis': 'room temperature, slow tensile test; shear = tensile/2 (Tresca)',
        'source': strength.source, 'source_status': strength.source_status,
        'basis': 'clamped long strip with stretching (web) and root shear (inner fuel body) '
                 'under ' + ('the upper-bound port pressure drop' if load_basis == 'upper_bound'
                             else 'the pressure difference you entered'),
        'warnings': warnings}


def web_history(sizing, fuel_key: str, fuel_density_kg_m3: float, pressure_pa: float,
                gas_temperature_k: float, molecular_weight_kg_kmol: float,
                viscosity_pa_s: float, *, axial_acceleration_g: Optional[float] = None,
                lateral_acceleration_g: float = 0.0, required_safety_factor: float = 1.0,
                cross_web_pressure_pa: Optional[float] = None, samples: int = 21) -> Dict:
    """``size_grain`` sonucunda yanma boyunca web: en zayıf an ve hükmün ilk bozulduğu an.

    ``cross_web_pressure_pa`` boşsa portun kendi basınç düşümü (üst sınır) uygulanır.
    """
    h, ports = sizing.history, sizing.port_set.ports
    last = len(h['time_s']) - 1
    rows = []
    for j in range(int(samples)):
        i = round(j * last / (int(samples) - 1))
        webs = {p.name: max(float(h['web_m'][p.name][i]), 0.0) for p in ports}
        fuel_share = 1.0 / float(h['of_ratio'][i])  # çıkıştaki toplam akı için
        drops = [port_pressure_drop_bound_pa(
            float(h['oxidizer_flux_kg_m2_s'][p.name][i]) * (1.0 + fuel_share),
            sizing.length_m * p.path_ratio, p.free_hydraulic_diameter_m(webs[p.name]),
            pressure_pa, gas_temperature_k, molecular_weight_kg_kmol,
            viscosity_pa_s)['pressure_drop_pa'] for p in ports]
        res = evaluate_web(sizing.port_set, webs, sizing.length_m, fuel_key,
                           fuel_density_kg_m3,
                           max(drops) if cross_web_pressure_pa is None
                           else cross_web_pressure_pa, max(drops), axial_acceleration_g,
                           lateral_acceleration_g, required_safety_factor,
                           'upper_bound' if cross_web_pressure_pa is None else 'supplied')
        if res['status'] != 'ok':
            if not rows:
                return res
            break                 # web bitti: sonrası kopuk parça, ayrı alan
        rows.append((float(h['time_s'][i]), res))
    worst_t, worst = min(rows, key=lambda r: r[1]['safety_factor'])
    failed = [t for t, r in rows if r['verdict'].startswith('fails')]
    needed = [r['required_web_thickness_mm'] for _t, r in rows]
    return dict(worst, time_s=worst_t, first_unsafe_time_s=failed[0] if failed else None,
                evaluated_until_s=rows[-1][0],
                required_web_at_burnout_mm=needed[-1],
                history={'time_s': [t for t, _ in rows],
                         'web_thickness_mm': [r['web_thickness_mm'] for _t, r in rows],
                         'safety_factor': [r['safety_factor'] for _t, r in rows],
                         'safety_factor_high': [r['safety_factor_high']
                                                for _t, r in rows],
                         'required_web_thickness_mm': needed,
                         'cross_web_pressure_kpa': [r['cross_web_pressure_kpa']
                                                    for _t, r in rows]})


def cross_web_pressure_from_march(march: Dict, viscosity_pa_s: float,
                                  gas_density_kg_m3: float) -> Dict:
    """Farklı portların aynı kesitteki durgun basınç farkı, port yürüyüşünden [Pa].

    :func:`port_pressure_drop_bound_pa` üst sınırdır; bu işlev TASARIMDAN gelen farkı verir
    (ör. merkez port ile dilim). Portlar ortak ön odadan başlar, ortak art odada biter;
    aradaki fark akı ve hidrolik çap ayrılığından doğar. Özdeş portlarda tasarım farkı
    sıfırdır: orada yükü döküm sapması, çatlak ya da eşitsiz ateşleme belirler, bu işlev onu
    bilmez (``status = 'identical_ports'``). Yoğunluk sabit alınır (alev gazı: en düşük).
    """
    from hrma.analysis.hybrid_port_march import ENTRANCE_LOSS_COEFFICIENT, FANNING_COEFFICIENT
    rho = float(_positive(gas_density_kg_m3, 'gas_density_kg_m3'))
    mu = float(_positive(viscosity_pa_s, 'viscosity_pa_s'))
    ports = march['ports']
    if len(ports) < 2:
        return {'status': 'identical_ports', 'max_difference_pa': None, 'time_s': None,
                'x_m': None, 'reason': 'all ports are the same, so the design itself makes no '
                'pressure difference between them'}
    x = np.asarray(march['x_m'], float)
    dx = float(x[1] - x[0])
    profiles = []
    for p in ports:
        g0 = np.asarray(p['oxidizer_flux_kg_m2_s'], float)
        g = np.asarray(p['total_flux_kg_m2_s'], float)
        d = 1e-3 * np.asarray(p['hydraulic_diameter_mm'], float)
        slope = 2.0 * FANNING_COEFFICIENT * (g * d / mu) ** -0.2 / d * g ** 2 / rho
        friction = np.cumsum(slope, axis=1) * dx - 0.5 * slope * dx
        entrance = 0.5 * (1.0 + ENTRANCE_LOSS_COEFFICIENT) * g0[:, :1] ** 2 / rho
        profiles.append(-entrance - (g ** 2 - g0 ** 2) / rho - friction)
    profiles = np.array(profiles)
    gap = profiles.max(axis=0) - profiles.min(axis=0)
    i, j = np.unravel_index(int(np.argmax(gap)), gap.shape)
    return {'status': 'ok', 'max_difference_pa': float(gap[i, j]),
            'time_s': float(march['time_s'][i]), 'x_m': float(x[j]),
            'exit_mismatch_pa': float(np.max(gap[:, -1])),
            'port_drop_pa': float(np.max(-profiles[:, :, -1])),
            'reason': None}
