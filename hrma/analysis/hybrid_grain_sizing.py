"""Hibrit yakıt bloğunun şekle göre boyutlandırılması.

V310 HİBRİT-TANE (22 Ara 2026). Verilen debi (ya da itki + Isp), O/F, yanma
süresi, gerileme yasası ve başlangıç akısıyla ``hybrid_port_geometry``
şekillerinin ölçülerini çözer: her portun web'i yanma sonunda biter, boy yakıt
debisinden çıkar.

MODEL (0-B, port boyunca ortalama)
----------------------------------
* ``ṙ = a·G_ox^n``; ``G_ox`` portun kendi oksitleyici akısı.
* Oksitleyici portlara EŞİT BASINÇ DÜŞÜMÜYLE bölünür: aynı boy ve yoğunlukta
  ``Δp ∝ f·G²/D_h`` ve pürüzsüz boruda ``f ∝ (G·D_h)^-0,25`` (Blasius) ile
  ``G ∝ D_h^(5/7)``. Sutton & Biblarz 9. baskı s. 610 aynı ilkeyi koşul olarak
  yazar (portların hidrolik çapı eşitse debileri eşittir). Debiyi boyuna
  yürüten ayrıntılı bölüşüm FİZİK kulvarınındır.
  ``flow=PortFlow(viskozite)`` verilirse bölüşüm boyuna yürüyüşün
  (``hybrid_port_march``) basınç düşümü dengesiyle yapılır: giriş, yakıt
  eklenmesi ve sürtünme (:func:`split_by_pressure_drop`). Motor ve düzen
  karşılaştırması bunu kullanır (karar, 22 Ara 2026).
* Oksitleyici debisi sabittir (regülatörlü besleme). Tank boşalması yoktur.
* İtki: ``F(t)/F₀ = ṁ(t)·c*(O/F)/(ṁ₀·c*₀)``, itki katsayısı sabit. ``c*(O/F)``
  verilmezse sabit alınır ve ``thrust_basis`` bunu söyler.

Web dayanımı ``web_load`` verilirse ``hybrid_web_strength`` ile hesaplanır; verilmezse
``web_structural.status = not_evaluated``. Delinmeden sonraki kuyruk
:func:`burn_tail` ile (oksitleyici akarken kalan yakıtın yanması) hesaplanır.

HESAPLANMAYANLAR (adlı): boyuna gerileme farkı, uç yüz yanması, boğaz
aşınması. Helisel portta gerileme artışı ve sürtünme yalnız Mishra–Gupta
bağıntısının yayımlanmış bandında sayı verir.
"""

import math
from dataclasses import dataclass, field, replace

import numpy as np

from scipy.integrate import solve_ivp, trapezoid

from hrma.analysis import hybrid_port_geometry as hpg
from hrma.analysis.hybrid_port_march import (ENTRANCE_LOSS_COEFFICIENT,
                                             FANNING_COEFFICIENT)
from hrma.data.propellant_database import (HTPB_RETIRED_REGRESSION_PAIR,
                                           HYBRID_REGRESSION_COEFFICIENTS,
                                           HYBRID_REGRESSION_SOURCES)

#: Eşit basınç düşümünde ``G ∝ D_h^p``: Blasius ``f ∝ Re^-m``, m = 0,25
#: -> p = (1 + m)/(2 - m).
BLASIUS_EXPONENT = 0.25
EQUAL_DP_EXPONENT = (1.0 + BLASIUS_EXPONENT) / (2.0 - BLASIUS_EXPONENT)
#: Blasius sürtünme katsayısı (Fanning): ``f = 0,079·Re^-0,25``.
BLASIUS_FANNING_COEFFICIENT = 0.079

#: Mishra & Gupta 1979 (Ind. Eng. Chem. Process Des. Dev. 18(1), 130; doi
#: 10.1021/i260069a017): türbülanslı akışta ``f_c - f_s = 0,0075·(d/D_c)^½``.
#: Bağıntı ve Re bandı makale özetinin arama motorundaki alıntısından okundu
#: (22 Ara 2026); çap oranı ve adım bandı ikincil kaynaktan. Makalenin tam metni
#: AÇILAMADI; katsayının Fanning tanımına ait olduğu da özetten görülmüyor.
MISHRA_GUPTA_COEFFICIENT = 0.0075
MISHRA_GUPTA_RE_BAND = (4500.0, 1.0e5)
MISHRA_GUPTA_DIAMETER_RATIO_BAND = (0.003, 0.15)
MISHRA_GUPTA_PITCH_RATIO_BAND = (0.0, 25.4)
MISHRA_GUPTA_SOURCE = (
    'Mishra & Gupta, Ind. Eng. Chem. Process Des. Dev. 18(1) 130 (1979), '
    'doi 10.1021/i260069a017 (only an excerpt of the abstract was read; the '
    'diameter-ratio and pitch bands and the Fanning definition come from '
    'secondary citations; full text not verified)')
#: Sürtünme oranını gerileme oranı saymanın yayımlanmış yargısı.
HELICAL_REGRESSION_NOTE = (
    'skin-friction analogy only: Whitmore, Walker, Merkley & Sobbi, J. '
    'Propul. Power 31(6) 1727 (2015), doi 10.2514/1.B35615, report that this '
    'friction correlation underpredicts the helical regression gain early in '
    'the burn and overpredicts it late; Walker (Utah State thesis, 2015) '
    'measured gains up to 3.0 with ABS/GOX')

#: Yayımlanmış helisel gerileme artışları (düz porta göre). Hiçbiri N2O/HTPB
#: değildir; hız hesabına GİRMEZ, yalnız bağlam olarak yayımlanır. Walker'ın
#: tezinin özeti okundu; öteki iki satır Elram'ın (Technion, 2024) literatür
#: özetinden okundu, asıl makaleler açılamadı.
HELICAL_MEASURED_GAINS = (
    {'gain_factor_max': 3.0, 'fuel': 'ABS', 'oxidizer': 'GOX',
     'source': 'Walker, MS thesis, Utah State University, 2015 (abstract)'},
    {'gain_factor_max': 2.5, 'fuel': 'polyester', 'oxidizer': 'GOX',
     'source': 'Dinisman et al. 2023 ("up to 250 %"), cited in Elram, '
               'Technion project report, 2024'},
    {'gain_factor_max': 4.0, 'fuel': 'ABS', 'oxidizer': 'GOX',
     'source': 'Whitmore et al. 2015 ("200-400 %"), cited in Elram, '
               'Technion project report, 2024'},
)
#: Whitmore & Walker 2017 (JPP 33(2) 398): toplam artışın yaklaşık %75'i
#: sürtünme, kalanı üflemenin merkezkaçla bastırılması; ortalama hata %7,5.
#: Elram 2024'ün özetinden okundu, makalenin denklemleri görülmedi.
HELICAL_FRICTION_SHARE = 0.75

CURVED_PIPE_SOURCE = (
    'Ito friction ratio [Re (r/R)^2]^0.05, NASA TM X-1881 (Taylor 1969) Eq. 11; '
    'gain = 1 + (ratio - 1)/0.75 with the friction share of Whitmore & Walker '
    '2017 (secondary reading). Tested range not known: context only')

#: Komşu portlar arasında web'i olan şekiller: bırakılan web kullanıcıdan istenir.
SHAPES_WITH_INTERNAL_WEBS = ('circular_ring', 'wagon_wheel', 'double_d')

#: Yakınsama: web yineleyicisi ve zaman integrali.
WEB_REL_TOL = 1e-10
WEB_MAX_PASSES = 80
ODE_RTOL = 1e-11
ITERATED_ODE_RTOL = 1e-9
ITERATED_WEB_REL_TOL = 1e-8
#: Yayımlanan zaman serisindeki nokta sayısı.
HISTORY_POINTS = 201


class GrainSizingError(ValueError):
    """Boyutlandırma isteği çözülemiyor (adlı ret)."""

    def __init__(self, code, message):
        super().__init__(f'{code}: {message}')
        self.code = code


@dataclass(frozen=True)
class RegressionLaw:
    """``ṙ = a·G_ox^n`` (SI)."""

    a_si: float
    n: float
    name: str
    source: str

    def rate_m_s(self, G_ox):
        return self.a_si * G_ox ** self.n


def law_from_mm_s_g_cm2_s(a, n, name, source):
    """Yayın birimi ``ṙ[mm/s] = a·G[g/cm²·s]^n`` -> SI (1 g/cm²·s = 10)."""
    return RegressionLaw(a * 1e-3 * 10.0 ** -n, n, name, source)


#: Örnek kıyasta kullanılan iki HTPB/N₂O katsayı çifti. İlki yürürlükteki merkez
#: tablosudur (karar K1), ikincisi 3.1.0'da emekliye ayrılan eski ürün çiftidir. Ad ve sayı
#: aynı kaynaktan gelir (eskiden ilk satır "0.132 G^0.555" adıyla yeni sayıyı taşıyordu).
HTPB_LAWS = (
    RegressionLaw(HYBRID_REGRESSION_COEFFICIENTS['htpb']['a'],
                  HYBRID_REGRESSION_COEFFICIENTS['htpb']['n'],
                  'HTPB 0.417 G^0.347',
                  HYBRID_REGRESSION_SOURCES['htpb']['citation']),
    RegressionLaw(HTPB_RETIRED_REGRESSION_PAIR['a'],
                  HTPB_RETIRED_REGRESSION_PAIR['n'],
                  'HTPB 0.132 G^0.555',
                  'retired in HRMA '
                  f"{HTPB_RETIRED_REGRESSION_PAIR['replaced_in']}: mean error "
                  f"{HTPB_RETIRED_REGRESSION_PAIR['bias_pct']} % on "
                  f"{HTPB_RETIRED_REGRESSION_PAIR['points']} firings"),
)


@dataclass(frozen=True)
class GrainRequirement:
    """Boyutlandırma girdileri (hepsi zorunlu; varsayılan sayı yok).

    ``of_basis``: ``average`` (O/F, tüketilen kütlelerin oranı) ya da
    ``initial`` (bugünkü hibrit çözücünün kuralı: tasarım O/F t = 0'da).
    ``residual_web_m``: yanma sonunda her web'de bırakılan yakıt kalınlığı.
    Portlar arasında web'i olan şekillerde kullanıcı girmeden hesap yapılmaz
    (0 mm açıkça yazılabilir); tek portlu şekillerde boş = 0."""

    oxidizer_flow_kg_s: float
    of_ratio: float
    burn_time_s: float
    initial_flux_kg_m2_s: float
    flux_limit_kg_m2_s: float
    fuel_density_kg_m3: float
    l_over_d_max: float
    of_basis: str = 'average'
    residual_web_m: float = None
    thrust_n: float = None

    def __post_init__(self):
        for ad in ('oxidizer_flow_kg_s', 'of_ratio', 'burn_time_s',
                   'initial_flux_kg_m2_s', 'flux_limit_kg_m2_s',
                   'fuel_density_kg_m3', 'l_over_d_max'):
            v = getattr(self, ad)
            if isinstance(v, bool) or not isinstance(
                    v, (int, float, np.floating)) or not math.isfinite(v) \
                    or v <= 0.0:
                raise GrainSizingError('input_not_positive',
                                       f'{ad} must be a finite number > 0')
        if self.residual_web_m is not None and not (
                math.isfinite(self.residual_web_m)
                and self.residual_web_m >= 0.0):
            raise GrainSizingError('input_not_positive',
                                   'residual_web_m must be >= 0')
        if self.of_basis not in ('average', 'initial'):
            raise GrainSizingError('of_basis_unknown', "of_basis must be "
                                   "'average' or 'initial'")
        if self.initial_flux_kg_m2_s > self.flux_limit_kg_m2_s:
            raise GrainSizingError(
                'initial_flux_exceeds_limit',
                f'the requested initial oxidizer flux '
                f'{self.initial_flux_kg_m2_s:.4g} kg/m2.s is above the limit '
                f'{self.flux_limit_kg_m2_s:.4g} kg/m2.s')

    @classmethod
    def from_thrust(cls, thrust_n, isp_s, of_ratio, **kw):
        """Debi ``F/(Isp·g₀)``'dan; oksitleyici payı ``O/F/(1 + O/F)``."""
        from hrma.constants import G_0
        toplam = thrust_n / (isp_s * G_0)
        return cls(oxidizer_flow_kg_s=toplam * of_ratio / (1.0 + of_ratio),
                   of_ratio=of_ratio, thrust_n=thrust_n, **kw)


@dataclass(frozen=True)
class PortGas:
    """Port gazı (helisel sürtünme için): viskozite [Pa·s], yoğunluk."""

    viscosity_pa_s: float
    density_kg_m3: float = None


@dataclass
class PortFlow:
    """Port akışının ayrıntısı: bölüşüm için gaz viskozitesi [Pa·s] ve akı tabanı.

    ``flux_mode``: ``ox`` (``ṙ = a·G_ox^n``) ya da ``total`` (motorun Marxman
    biçimi; ``RegressionAnalyzer.regression_rate``, her portun kendi hidrolik
    çapıyla). ``length_m`` boyutlandırma yineleyicisinin o anki boyudur."""

    viscosity_pa_s: float
    flux_mode: str = 'ox'
    length_m: float = None
    fuel_density_kg_m3: float = None


@dataclass(frozen=True)
class WebLoad:
    """Web dayanımı girdileri (``hybrid_web_strength.evaluate_web``).

    ``axial_acceleration_g`` boşsa kopma hesabı yalnız basınç düşümüyledir ve
    bunu söyler. ``safety_factor``: istenen emniyet katsayısı.
    ``cross_web_pressure_pa``: komşu portların basınç farkı biliniyorsa; boşsa
    portun bütün basınç düşümü (üst sınır) uygulanır."""

    fuel_key: str
    pressure_pa: float
    gas_temperature_k: float
    molecular_weight_kg_kmol: float
    viscosity_pa_s: float
    axial_acceleration_g: float = None
    lateral_acceleration_g: float = 0.0
    safety_factor: float = 1.0
    cross_web_pressure_pa: float = None


@dataclass
class GrainSizing:
    port_set: hpg.PortSet
    length_m: float
    webs_m: dict
    history: dict
    block: dict = field(repr=False)


# ---------------------------------------------------------------------------
# Şekil: (akış alanı, web'ler, bırakılan web) -> PortSet
# ---------------------------------------------------------------------------
def _parameter(params, name, shape):
    if name not in params:
        raise GrainSizingError('shape_parameter_missing',
                               f'{shape} needs the parameter {name!r}')
    return params[name]


def _build_single(params, A0, w, e):
    r = math.sqrt(A0 / math.pi)
    return hpg.single_circular(2.0 * r, 2.0 * (r + w['center'] + e))


def _build_ring(params, A0, w, e):
    n = _parameter(params, 'count', 'circular_ring')
    k = _parameter(params, 'center_port_ratio', 'circular_ring')
    r = math.sqrt(A0 / (math.pi * (n + k * k)))
    Rp = (r + w['outer'] + 0.5 * e) / math.sin(math.pi / n)
    if k > 0.0:
        Rp = max(Rp, k * r + w['center'] + w['outer'] + e + r)
    return hpg.circular_ring(n, 2.0 * r, Rp, 2.0 * (Rp + r + w['outer'] + e),
                             2.0 * k * r)


def _build_wagon(params, A0, w, e):
    from scipy.optimize import brentq
    n = _parameter(params, 'count', 'wagon_wheel')
    f = _parameter(params, 'fillet_radius_m', 'wagon_wheel')
    k = _parameter(params, 'center_port_ratio', 'wagon_wheel')
    ws, wc = w['slice'], w.get('center', 0.0)
    spoke = 2.0 * ws + e

    def slice_port(Ro, rc):
        # Merkez portu yoksa göbek yarıçapı web kadardır (içe doğru biter).
        Ri = (rc + wc if rc > 0.0 else 0.0) + ws + e
        core, _arc = hpg._slice_core(n, Ro, spoke, Ri, f)
        return hpg.Port('slice', core, f), Ri

    def center(Ro):
        """Merkez portu: hidrolik çapı dilimin ``k`` katı."""
        if k <= 0.0:
            return 0.0

        def fark(rc):
            try:
                p, _Ri = slice_port(Ro, rc)
            except hpg.PortGeometryError:
                return -Ro
            return k * p.free_hydraulic_diameter_m(0.0) - 2.0 * rc
        return brentq(fark, 1e-9 * Ro, Ro, xtol=1e-15, rtol=1e-14)

    def alan(Ro):
        rc = center(Ro)
        return n * slice_port(Ro, rc)[0].free_area_m2(0.0) \
            + math.pi * rc * rc - A0
    lo = (0.5 * spoke + f) / math.sin(math.pi / n) + f
    hi = lo + math.sqrt(A0)
    # Merkez portu varken dilim daha dışarıda başlar: alt sınır, kurulabilen
    # ilk yarıçapa kadar taşınır.
    adim = 0.02 * (hi - lo)

    def dene(r):
        try:
            return alan(r)
        except (hpg.PortGeometryError, ValueError):
            return None
    a, once, kotu = lo + 1e-6 * adim, None, lo
    for _ in range(2000):
        v = dene(a)
        if v is None:
            kotu = a
        elif v >= 0.0:
            break
        else:
            once = a
        a += adim
    else:
        raise GrainSizingError('flow_area_not_reached', 'the wagon wheel '
                               'section cannot hold the required flow area')
    if once is None:        # kurulabilen en küçük kesiti ikiye bölerek bul
        ust = a
        for _ in range(60):
            orta = 0.5 * (kotu + ust)
            v = dene(orta)
            if v is None:
                kotu = orta
            elif v >= 0.0:
                ust = orta
            else:
                once = orta
                break
    if once is None:
        raise GrainSizingError(
            'flow_area_too_small', 'the required flow area is smaller than '
            'the smallest wagon wheel section with these webs; use fewer '
            'slices, a smaller fillet or a lower initial flux')
    Ro = brentq(alan, once, a, xtol=1e-15, rtol=1e-14)
    rc = center(Ro)
    _p, Ri = slice_port(Ro, rc)
    return hpg.wagon_wheel(n, Ro, spoke, Ri, f, 2.0 * (Ro + ws + e),
                           2.0 * rc)


def _build_double_d(params, A0, w, e):
    from scipy.optimize import brentq
    f = _parameter(params, 'fillet_radius_m', 'double_d')
    t = 2.0 * w['d'] + e

    def kur(Ro):
        return hpg.double_d(Ro, t, f, 2.0 * (Ro + w['d'] + e))
    lo = 0.5 * t + 2.0 * f
    lo *= 1.0 + 1e-9
    if kur(lo).initial_flow_area_m2() > A0:
        raise GrainSizingError('flow_area_too_small', 'the fillet radius is '
                               'too large for the required flow area')
    Ro = brentq(lambda r: kur(r).initial_flow_area_m2() - A0, lo,
                lo + 2.0 * math.sqrt(A0), xtol=1e-15, rtol=1e-14)
    return kur(Ro)


def _build_star(params, A0, w, e):
    n = _parameter(params, 'points', 'star')
    v = _parameter(params, 'valley_ratio', 'star')

    def uc(f):
        """Uç yuvarlatma oranı ``f`` iken istenen alanın uç yarıçapı."""
        return math.sqrt(A0 / hpg.star(n, 1.0, v, f, 4.0)
                         .initial_flow_area_m2())
    if 'fillet_radius_m' in params:     # mm verilir: oran = yarıçap / uç
        yaricap, f = _parameter(params, 'fillet_radius_m', 'star'), 0.0
        for _ in range(200):
            onceki, f = f, yaricap / uc(f)
            if abs(f - onceki) <= 1e-15:
                break
        else:
            raise GrainSizingError('star_fillet_not_converged', 'the tip '
                                   'radius does not settle for this fillet')
    else:
        f = _parameter(params, 'fillet_ratio', 'star')
    Rt = uc(f)
    return hpg.star(n, Rt, v * Rt, f * Rt, 2.0 * (Rt + w['star'] + e))


def _build_helical(params, A0, w, e):
    n = _parameter(params, 'starts', 'helical')
    r = math.sqrt(A0 / (math.pi * n))
    R = _parameter(params, 'helix_radius_ratio', 'helical') * r
    P = _parameter(params, 'pitch_ratio', 'helical') * 2.0 * r
    return hpg.helical(2.0 * r, R, P, 2.0 * (R + r + w['helix'] + e), n)


#: Şekil -> (kurucu, port adları). Merkez portu oranı 0 ise ``center`` düşer.
_BUILDERS = {
    'single_circular': (_build_single, ('center',)),
    'circular_ring': (_build_ring, ('outer', 'center')),
    'wagon_wheel': (_build_wagon, ('slice', 'center')),
    'double_d': (_build_double_d, ('d',)),
    'star': (_build_star, ('star',)),
    'helical': (_build_helical, ('helix',)),
}


# ---------------------------------------------------------------------------
# Debi bölüşümü ve gerileme
# ---------------------------------------------------------------------------
def split_flux(port_set, webs, mdot_ox):
    """Eşit basınç düşümünde portların oksitleyici akısı ``{ad: G}``."""
    A = {p.name: p.free_area_m2(webs[p.name]) for p in port_set.ports}
    if len(port_set.ports) == 1:
        p = port_set.ports[0]
        return {p.name: mdot_ox / (p.count * A[p.name])}
    agirlik = {p.name: p.free_hydraulic_diameter_m(webs[p.name])
               ** EQUAL_DP_EXPONENT for p in port_set.ports}
    K = mdot_ox / sum(p.count * A[p.name] * agirlik[p.name]
                      for p in port_set.ports)
    return {ad: K * g for ad, g in agirlik.items()}


#: McAdams üssü: ``C_f = 0,046·Re^-0,2`` -> ``∫G^1,8 dx``.
_FRICTION_FLUX_POWER = 1.8
_SPLIT_REL_TOL = 1e-13
_SPLIT_MAX_PASSES = 200


def port_pressure_drop(area_m2, hydraulic_diameter_m, oxidizer_flow_kg_s,
                       fuel_flow_kg_s, length_m, viscosity_pa_s):
    """Boyuna yürüyüşün basınç düşümü, kesiti düzgün portta KAPALI integral.

    ``hybrid_port_march._pressure_drop`` ile aynı üç terim (giriş, yakıt
    eklenmesi, sürtünme); yoğunluk 1 alınır, bölüşümde sadeleşir."""
    g0 = oxidizer_flow_kg_s / area_m2
    g1 = (oxidizer_flow_kg_s + fuel_flow_kg_s) / area_m2
    cf = FANNING_COEFFICIENT * (hydraulic_diameter_m / viscosity_pa_s) ** -0.2
    k = _FRICTION_FLUX_POWER
    ort = (g0 ** k if g1 - g0 <= 1e-9 * g0 else
           (g1 ** (k + 1.0) - g0 ** (k + 1.0)) / ((k + 1.0) * (g1 - g0)))
    return (0.5 * (1.0 + ENTRANCE_LOSS_COEFFICIENT) * g0 * g0
            + g1 * g1 - g0 * g0
            + 2.0 * cf * length_m / hydraulic_diameter_m * ort)


def _rate_fn(law, flow):
    """``(G_ox, D_h) -> ṙ``: akı tabanı motorunkiyle aynı."""
    if flow is None or flow.flux_mode == 'ox':
        return lambda G, _dh: law.rate_m_s(G)
    from hrma.analysis.regression_analysis import RegressionAnalyzer

    def hiz(G, dh):
        return RegressionAnalyzer.regression_rate(
            law.a_si, law.n, G, rho_f=flow.fuel_density_kg_m3,
            port_diameter=dh, grain_length=flow.length_m,
            flux_mode=flow.flux_mode, tol=1e-12)['r_dot']
    return hiz


def split_by_pressure_drop(port_set, webs, mdot_ox, law, flow):
    """Eşit basınç düşümünde portların akısı ``{ad: G}`` (yürüyüşün dengesi)."""
    G = split_flux(port_set, webs, mdot_ox)
    if len(port_set.ports) == 1 or flow is None or flow.length_m is None:
        return G
    hiz = _rate_fn(law, flow)
    veri = [(p.name, p.count, p.free_area_m2(webs[p.name]),
             p.free_perimeter_m(webs[p.name]),
             p.free_hydraulic_diameter_m(webs[p.name]))
            for p in port_set.ports]
    for _ in range(_SPLIT_MAX_PASSES):
        dp = {ad: port_pressure_drop(
            A, dh, G[ad] * A, flow.fuel_density_kg_m3 * P * flow.length_m
            * hiz(G[ad], dh), flow.length_m, flow.viscosity_pa_s)
            for ad, _n, A, P, dh in veri}
        ort = sum(n * A * G[ad] * dp[ad] for ad, n, A, _P, _d in veri
                  ) / mdot_ox
        fark = max(abs(v / ort - 1.0) for v in dp.values())
        G = {ad: G[ad] * math.sqrt(ort / dp[ad]) for ad in G}
        K = mdot_ox / sum(n * A * G[ad] for ad, n, A, _P, _d in veri)
        G = {ad: K * g for ad, g in G.items()}
        if fark <= _SPLIT_REL_TOL * 10.0:
            return G
    raise GrainSizingError('port_split_not_converged', 'the oxidizer split '
                           'between the ports did not converge')


def helical_friction(port, w, flux_kg_m2_s, gas):
    """Mishra–Gupta: helisel ve düz portun Fanning sürtünme katsayısı.

    Band dışında ``status = 'not_evaluated'``, sayılar ``None`` + neden."""
    if gas is None:
        return {'status': 'not_evaluated', 'reason': 'no port gas viscosity '
                'was supplied, so the Reynolds number is unknown',
                'friction_ratio': None, 'fanning_helical': None,
                'fanning_straight': None, 'reynolds': None,
                'diameter_ratio': None, 'source': MISHRA_GUPTA_SOURCE}
    d = 2.0 * (port.rho + w)
    Re = flux_kg_m2_s * d / gas.viscosity_pa_s
    oran = d / (2.0 * port.curvature_radius_m)
    adim = port.pitch_m / d
    dis = [f'{ad} = {v:.4g} is outside {band[0]:g}..{band[1]:g}'
           for ad, v, band in (
               ('Re', Re, MISHRA_GUPTA_RE_BAND),
               ('d/D_curvature', oran, MISHRA_GUPTA_DIAMETER_RATIO_BAND),
               ('pitch/d', adim, MISHRA_GUPTA_PITCH_RATIO_BAND))
           if not band[0] <= v <= band[1]]
    # İkinci kaynaklı bağıntı (Itō; NASA TM X-1881, Taylor 1969, Eş. 11). Taylor'ın
    # sınadığı Re ve R_t/R_c aralığı elimizdeki notta yok: hız hesabına GİRMEZ,
    # Mishra–Gupta'nın bandı dışında kalan helis için ölçek bilgisidir.
    from hrma.analysis.liquid_channel_cht import curvature_factor
    egri = curvature_factor(Re, 0.5 * d, port.curvature_radius_m, 'concave')[1]
    cikti = {'reynolds': Re, 'diameter_ratio': oran, 'pitch_ratio': adim,
             'source': MISHRA_GUPTA_SOURCE,
             'curved_pipe_friction_ratio': egri,
             'curved_pipe_gain_estimate':
                 1.0 + (egri - 1.0) / HELICAL_FRICTION_SHARE,
             'curved_pipe_source': CURVED_PIPE_SOURCE}
    if dis:
        return dict(cikti, status='not_evaluated', friction_ratio=None,
                    fanning_helical=None, fanning_straight=None,
                    reason='outside the published range of the correlation: '
                    + '; '.join(dis))
    fs = BLASIUS_FANNING_COEFFICIENT * Re ** -BLASIUS_EXPONENT
    fc = fs + MISHRA_GUPTA_COEFFICIENT * math.sqrt(oran)
    return dict(cikti, status='ok', reason=None, fanning_straight=fs,
                fanning_helical=fc, friction_ratio=fc / fs)


def _rates(port_set, webs, req, law, helical_regression, gas, flow=None):
    G = split_by_pressure_drop(port_set, webs, req.oxidizer_flow_kg_s, law,
                               flow)
    r = _rate_fn(law, flow)
    hiz = {p.name: r(G[p.name], None if flow is None else
                     p.free_hydraulic_diameter_m(webs[p.name]))
           for p in port_set.ports}
    if helical_regression == 'skin_friction':
        p = port_set.ports[0]
        f = helical_friction(p, webs[p.name], G[p.name], gas)
        if f['status'] != 'ok':
            raise GrainSizingError('helical_gain_outside_range', f['reason'])
        hiz[p.name] *= f['friction_ratio']
    return G, hiz


def burn_webs(port_set, req, law, times=None, helical_regression='none',
              gas=None, flow=None):
    """Portların web'ini yanma süresince yürütür; ``{ad: w(t)}``."""
    adlar = [p.name for p in port_set.ports]
    times = [0.0, req.burn_time_s] if times is None else times

    def turev(_t, y):
        webs = {a: max(v, 0.0) for a, v in zip(adlar, y)}
        _G, hiz = _rates(port_set, webs, req, law, helical_regression, gas,
                         flow)
        return [hiz[a] for a in adlar]
    # Akı tabanı ya da bölüşüm yinelemeliyse sağ taraf ~1e-12 gürültülüdür.
    sade = flow is None or (len(adlar) == 1 and flow.flux_mode == 'ox')
    c = solve_ivp(turev, (0.0, req.burn_time_s), [0.0] * len(adlar),
                  method='DOP853', t_eval=times,
                  rtol=ODE_RTOL if sade else ITERATED_ODE_RTOL,
                  atol=1e-15 if sade else 1e-13)
    if not c.success:
        raise GrainSizingError('burn_integration_failed', c.message)
    return dict(zip(adlar, c.y))


# ---------------------------------------------------------------------------
# Çözücü
# ---------------------------------------------------------------------------
def size_grain(shape, shape_parameters, req, law, cstar_of=None,
               helical_regression='none', gas=None, web_load=None,
               flow=None):
    """Şeklin ölçülerini çözer -> ``GrainSizing``.

    ``flow``: :class:`PortFlow`; verilirse farklı portların debisi boyuna
    yürüyüşün basınç dengesiyle bölünür ve akı tabanı ondan okunur.

    ``cstar_of``: O/F -> c* [m/s] (yalnız itki düzgünlüğü okur).
    ``helical_regression``: ``none`` (düz port yasası) ya da
    ``skin_friction`` (Mishra–Gupta oranı; band dışı -> adlı ret).
    ``web_load``: :class:`WebLoad`; verilirse web dayanımı hesaplanır."""
    if shape not in _BUILDERS:
        raise GrainSizingError('shape_unknown', 'shape must be one of '
                               + ', '.join(sorted(_BUILDERS)))
    if helical_regression not in ('none', 'skin_friction'):
        raise GrainSizingError('helical_regression_unknown',
                               "helical_regression must be 'none' or "
                               "'skin_friction'")
    if helical_regression != 'none' and shape != 'helical':
        raise GrainSizingError('helical_regression_unknown',
                               'the helical regression option applies to the '
                               'helical shape only')
    if req.residual_web_m is None:
        if shape in SHAPES_WITH_INTERNAL_WEBS:
            raise GrainSizingError(
                'residual_web_required', 'enter the fuel web left at the end '
                'of the burn (mm): with 0 mm the webs of this shape vanish '
                'and leave unsupported fuel pieces; 0 is accepted only when '
                'you type it')
        req = replace(req, residual_web_m=0.0)
    kur, adlar = _BUILDERS[shape]
    if 'center' in adlar and len(adlar) > 1 and \
            _parameter(shape_parameters, 'center_port_ratio', shape) == 0:
        adlar = tuple(a for a in adlar if a != 'center')
    A0 = req.oxidizer_flow_kg_s / req.initial_flux_kg_m2_s
    # İlk tahmin: sabit akıyla web (üst sınır; akı yanarken düşer).
    w = {a: law.rate_m_s(req.initial_flux_kg_m2_s) * req.burn_time_s
         for a in adlar}
    m_ox = req.oxidizer_flow_kg_s * req.burn_time_s
    if flow is not None:
        flow = replace(flow, fuel_density_kg_m3=req.fuel_density_kg_m3,
                       length_m=None if flow.flux_mode == 'ox' else
                       flow.length_m or 1.0)

    def boy_cozumu(ps, w):
        """O/F tabanının verdiği boy (yanan kesit ya da t = 0 debisi)."""
        yanan = sum(p.count * p.path_ratio * (
            p.free_area_m2(w[p.name]) - p.free_area_m2(0.0)) for p in ps.ports)
        sifir = dict.fromkeys(adlar, 0.0)
        _g, hiz = _rates(ps, sifir, req, law, helical_regression, gas, flow)
        ilk = sum(req.fuel_density_kg_m3 * p.count * hiz[p.name]
                  * p.free_perimeter_m(0.0) for p in ps.ports)
        return yanan, {
            'average': m_ox / (req.of_ratio * req.fuel_density_kg_m3 * yanan),
            'initial': req.oxidizer_flow_kg_s / (req.of_ratio * ilk)}
    # Boy yalnız bölüşüm ya da toplam akı üzerinden hıza girer.
    boya_bagli = flow is not None and (len(adlar) > 1
                                       or flow.flux_mode != 'ox')
    tol = ITERATED_WEB_REL_TOL if boya_bagli else WEB_REL_TOL
    for gecis in range(1, WEB_MAX_PASSES + 1):
        ps = kur(shape_parameters, A0, w, req.residual_web_m)
        fark = 0.0
        if boya_bagli:
            onceki = flow.length_m
            flow.length_m = boy_cozumu(ps, w)[1][req.of_basis]
            fark = 1.0 if onceki is None else abs(onceki / flow.length_m - 1.0)
        son = burn_webs(ps, req, law, helical_regression=helical_regression,
                        gas=gas, flow=flow)
        yeni = {a: float(son[a][-1]) for a in adlar}
        fark = max([fark] + [abs(yeni[a] - w[a]) / yeni[a] for a in adlar])
        w = yeni
        if fark <= tol:
            break
    else:
        raise GrainSizingError('web_not_converged', 'the web thickness '
                               f'iteration did not converge in '
                               f'{WEB_MAX_PASSES} passes')
    ps = kur(shape_parameters, A0, w, req.residual_web_m)
    pay = ps.web_margin_m(w)
    if pay < req.residual_web_m - 1e-7 * ps.outer_diameter_m:
        raise GrainSizingError(
            'web_breaks_through_early', 'a web is thinner than the burn '
            f'distance by {(req.residual_web_m - pay) * 1e3:.3g} mm; the '
            'port would merge or cut itself before the end of the burn')
    ps.set_webs(w)

    t = np.linspace(0.0, req.burn_time_s, HISTORY_POINTS)
    wt = burn_webs(ps, req, law, times=t,
                   helical_regression=helical_regression, gas=gas, flow=flow)
    # Boy başına yakıt debisi ve portların akısı.
    mdot_L = np.zeros_like(t)
    G = {a: np.zeros_like(t) for a in adlar}
    r_port = {a: np.zeros_like(t) for a in adlar}
    for i in range(len(t)):
        webs = {a: max(float(wt[a][i]), 0.0) for a in adlar}
        g, hiz = _rates(ps, webs, req, law, helical_regression, gas, flow)
        for p in ps.ports:
            G[p.name][i] = g[p.name]
            r_port[p.name][i] = hiz[p.name]
            mdot_L[i] += (req.fuel_density_kg_m3 * p.count * hiz[p.name]
                          * p.free_perimeter_m(webs[p.name]))
    g_max = max(float(v.max()) for v in G.values())
    if g_max > req.flux_limit_kg_m2_s * (1.0 + 1e-9):
        raise GrainSizingError(
            'initial_flux_exceeds_limit', f'one port carries '
            f'{g_max:.4g} kg/m2.s with equal pressure drop, above the limit '
            f'{req.flux_limit_kg_m2_s:.4g} kg/m2.s')
    yanan = sum(p.count * p.path_ratio * (p.free_area_m2(w[p.name])
                                          - p.free_area_m2(0.0))
                for p in ps.ports)
    boylar = {'average': m_ox / (req.of_ratio * req.fuel_density_kg_m3 * yanan),
              'initial': req.oxidizer_flow_kg_s / (req.of_ratio * mdot_L[0])}
    L = boylar[req.of_basis]
    mdot_f = mdot_L * L
    gecmis = {'time_s': t, 'web_m': wt, 'oxidizer_flux_kg_m2_s': G,
              'regression_rate_m_s': r_port,
              'fuel_flow_kg_s': mdot_f,
              'of_ratio': req.oxidizer_flow_kg_s / mdot_f}
    blok = _block(shape, shape_parameters, ps, L, w, gecmis, req, law,
                  cstar_of, helical_regression, gas, yanan, gecis)
    if flow is not None:
        blok['basis'] = blok['basis'].replace(
            'oxidizer split by equal pressure drop',
            'oxidizer split by equal pressure drop (inlet, fuel addition and '
            'wall friction, as in the axial march)')
    # O/F tabanı seçimi boyu değiştirir: iki tabanın boyu ve O/F'si yan yana.
    blok['residual_web_mm'] = req.residual_web_m * 1e3
    blok['of_basis'] = req.of_basis
    blok['of_basis_comparison'] = {
        taban: {'length_mm': boy * 1e3,
                'of_ratio_average': blok['of_ratio_average'] * L / boy,
                'of_ratio_initial': blok['of_ratio_initial'] * L / boy,
                'of_ratio_final': blok['of_ratio_final'] * L / boy}
        for taban, boy in boylar.items()}
    sonuc = GrainSizing(ps, L, w, gecmis, blok)
    if web_load is not None:
        from hrma.analysis import hybrid_web_strength as hws
        blok['web_structural'] = hws.web_history(
            sonuc, web_load.fuel_key, req.fuel_density_kg_m3,
            web_load.pressure_pa, web_load.gas_temperature_k,
            web_load.molecular_weight_kg_kmol, web_load.viscosity_pa_s,
            axial_acceleration_g=web_load.axial_acceleration_g,
            lateral_acceleration_g=web_load.lateral_acceleration_g,
            required_safety_factor=web_load.safety_factor,
            cross_web_pressure_pa=web_load.cross_web_pressure_pa)
        blok['warnings'].extend(blok['web_structural'].get('warnings', ()))
    return sonuc


def _mm(parameters):
    return {(k[:-2] + '_mm' if k.endswith('_m') else k):
            (v * 1e3 if k.endswith('_m') else v)
            for k, v in parameters.items()}


def _block(shape, params, ps, L, w, h, req, law, cstar_of,
           helical_regression, gas, yanan, gecis):
    rho = req.fuel_density_kg_m3
    D = ps.outer_diameter_m
    uyari = []
    of = h['of_ratio']
    of_ort = req.oxidizer_flow_kg_s * req.burn_time_s / (rho * yanan * L)
    c = np.array([cstar_of(float(x)) for x in of]) if cstar_of is not None \
        else np.ones_like(of)
    toplam = req.oxidizer_flow_kg_s + h['fuel_flow_kg_s']
    itki = toplam * c
    # Ölçek: istenen itki, tasarım O/F'sindeki debi ve c* içindir.
    c0 = cstar_of(req.of_ratio) if cstar_of is not None else 1.0
    itki0 = req.oxidizer_flow_kg_s * (1.0 + 1.0 / req.of_ratio) * c0
    ort = float(trapezoid(itki, h['time_s']) / req.burn_time_s)
    F = None if req.thrust_n is None else req.thrust_n * itki / itki0
    h['thrust_ratio'] = itki / itki0
    kalan = ps.residual_area_m2()
    yuk = ps.initial_fuel_area_m2()
    if shape != 'helical':
        kopuk = ps.state(w).detached_fuel_areas_m2
        # Web sıfıra tam inerken ada henüz ince bağlıdır; biraz sonrasına bak.
        sonra = ps.state({a: v * (1.0 + 1e-6) for a, v in w.items()})
        kopuk = sonra.detached_fuel_areas_m2 or kopuk
        kopuk_kg = rho * L * sum(kopuk)
    else:
        kopuk_kg = None
    ld = L / D
    if ld > req.l_over_d_max:
        uyari.append({'code': 'l_over_d_above_band', 'severity': 'warning',
                      'params': {'l_over_d': ld,
                                 'l_over_d_max': req.l_over_d_max},
                      'fallback': None})
    if kopuk_kg:
        uyari.append({'code': 'unsupported_fuel_at_burnout',
                      'severity': 'warning',
                      'params': {'mass_kg': kopuk_kg}, 'fallback': None})
    helis = None
    if shape == 'helical':
        p = ps.ports[0]
        G = h['oxidizer_flux_kg_m2_s'][p.name]
        helis = {'path_ratio': p.path_ratio,
                 'curvature_radius_mm': p.curvature_radius_m * 1e3,
                 'regression_model': helical_regression,
                 'note': HELICAL_REGRESSION_NOTE,
                 'published_gains': [dict(k) for k in HELICAL_MEASURED_GAINS],
                 'published_gains_basis': 'measured on other propellants; '
                 'context only, never used in the regression rate'}
        for ad, i, web in (('initial', 0, 0.0), ('final', -1, w[p.name])):
            f = helical_friction(p, web, float(G[i]), gas)
            f['friction_pressure_drop_pa'] = None
            # Üflemenin bastırılması dahil kestirim: yalnız bağıntının bandında.
            f['total_gain_estimate'] = (
                1.0 + (f['friction_ratio'] - 1.0) / HELICAL_FRICTION_SHARE
                if f['status'] == 'ok' else None)
            if f['status'] == 'ok' and gas.density_kg_m3:
                f['friction_pressure_drop_pa'] = (
                    4.0 * f['fanning_helical'] * L * p.path_ratio
                    / (2.0 * (p.rho + web))
                    * float(G[i]) ** 2 / (2.0 * gas.density_kg_m3))
            helis[ad] = f
        if helical_regression == 'none':
            uyari.append({'code': 'helical_regression_gain_not_applied',
                          'severity': 'warning', 'params': {},
                          'fallback': 'straight port regression law; a real '
                          'helical port burns through earlier'})
    return {
        'status': 'ok',
        'basis': 'port offset normal to the surface; one mean regression '
                 'rate per port from its own oxidizer flux; oxidizer split '
                 'by equal pressure drop; constant oxidizer flow',
        'source': {'regression_law': law.source,
                   'regression_a_si': law.a_si, 'regression_n': law.n},
        'shape': shape,
        'shape_parameters': dict(params),
        'dimensions': _mm(ps.parameters),
        'outer_diameter_mm': D * 1e3,
        'length_mm': L * 1e3,
        'l_over_d': ld,
        'l_over_d_status': ('above_band' if ld > req.l_over_d_max
                            else 'within_band'),
        'volumetric_loading': ps.loading_fraction(),
        'fuel_mass_loaded_kg': rho * yuk * L,
        'fuel_mass_consumed_kg': rho * yanan * L,
        'fuel_mass_residual_kg': rho * kalan * L,
        'residual_fuel_fraction': kalan / yuk,
        'unsupported_fuel_at_burnout_kg': kopuk_kg,
        'ports': [{
            'name': p.name, 'count': p.count, 'web_mm': w[p.name] * 1e3,
            'hydraulic_diameter_initial_mm':
                p.free_hydraulic_diameter_m(0.0) * 1e3,
            'hydraulic_diameter_final_mm':
                p.free_hydraulic_diameter_m(w[p.name]) * 1e3,
            'oxidizer_flux_initial_kg_m2_s':
                float(h['oxidizer_flux_kg_m2_s'][p.name][0]),
            'oxidizer_flux_final_kg_m2_s':
                float(h['oxidizer_flux_kg_m2_s'][p.name][-1]),
        } for p in ps.ports],
        'of_ratio_initial': float(of[0]),
        'of_ratio_final': float(of[-1]),
        'of_ratio_average': of_ort,
        'of_shift_pct': 100.0 * float(of.max() - of.min()) / of_ort,
        'thrust_variation_pct': 100.0 * float(itki.max() - itki.min()) / ort,
        'thrust_initial_n': None if F is None else float(F[0]),
        'thrust_final_n': None if F is None else float(F[-1]),
        'thrust_average_n': None if F is None else req.thrust_n * ort / itki0,
        'thrust_basis': ('total flow times c*(O/F), constant thrust '
                         'coefficient' if cstar_of is not None else
                         'total flow only; c* taken constant because no '
                         'c*(O/F) was supplied'),
        'helical': helis,
        'web_structural': {'status': hpg.WEB_STRENGTH_STATUS,
                           'stress_mpa': None, 'safety_factor': None,
                           'reason': hpg.WEB_STRENGTH_REASON},
        'solver': {'web_passes': gecis},
        'warnings': uyari,
    }


def solve_initial_flux(shape, shape_parameters, req, law, quantity, value,
                       flux_min_kg_m2_s, **kw):
    """Başlangıç akısını, ``quantity`` (``outer_diameter_mm`` ya da
    ``l_over_d``) istenen değere gelecek biçimde çözer; üst sınır akı sınırı.

    Aralıkta kök yoksa adlı ret (uçlardaki değerler iletide)."""
    from scipy.optimize import brentq
    if quantity not in ('outer_diameter_mm', 'l_over_d'):
        raise GrainSizingError('quantity_unknown', "quantity must be "
                               "'outer_diameter_mm' or 'l_over_d'")

    def coz(G0):
        return size_grain(shape, shape_parameters,
                          replace(req, initial_flux_kg_m2_s=G0), law, **kw)
    lo, hi = flux_min_kg_m2_s, req.flux_limit_kg_m2_s
    a, b = (coz(g).block[quantity] - value for g in (lo, hi))
    if a * b > 0.0:
        raise GrainSizingError(
            'target_not_reachable', f'{quantity} = {value:.4g} is not '
            f'reached between {lo:.4g} and {hi:.4g} kg/m2.s '
            f'({a + value:.4g} .. {b + value:.4g})')
    G0 = brentq(lambda g: coz(g).block[quantity] - value, lo, hi,
                xtol=1e-9 * hi, rtol=1e-12)
    return G0, coz(G0)


def requirement_from_motor(response, **override):
    """``/calculate`` yanıtından ``(GrainRequirement, RegressionLaw)``.

    Motorun kendi debisi, O/F'si, istenen yanma süresi, tasarım akısı, yakıt
    yoğunluğu ve KULLANDIĞI gerileme çifti okunur. Akı sınırı ve L/D tavanı
    hibrit çözücünün kendi sabitleridir; ikisi de mühendislik pratiği bandıdır,
    yayımlanmış sınır değildir (künyeleri orada). Eksik alan -> adlı ret."""
    from hrma.engines.hybrid_rocket_engine import (GRAIN_LD_WARN_THRESHOLD,
                                                   OX_FLUX_FLOODING_WARN_KG_M2S)

    def oku(yol):
        d = response
        for a in yol.split('.'):
            d = d.get(a) if isinstance(d, dict) else None
        if d is None:
            raise GrainSizingError('motor_field_missing',
                                   f'the motor response has no {yol}')
        return d
    alanlar = dict(
        oxidizer_flow_kg_s=oku('motor.mdot_ox'),
        of_ratio=float(oku('motor.of_ratio')),
        burn_time_s=float(oku('motor.burn_time_requested_s')),
        initial_flux_kg_m2_s=float(oku('motor.g_ox_design')),
        flux_limit_kg_m2_s=OX_FLUX_FLOODING_WARN_KG_M2S,
        fuel_density_kg_m3=float(oku('data_sources.fuel.density.value_kg_m3')),
        l_over_d_max=GRAIN_LD_WARN_THRESHOLD,
        thrust_n=float(oku('motor.thrust')))
    alanlar.update(override)
    reg = oku('data_sources.fuel.regression')
    yasa = RegressionLaw(float(reg['a_si']), float(reg['n']),
                         'motor response', reg.get('citation') or
                         'entered with the motor request (no citation in the '
                         'response)')
    return GrainRequirement(**alanlar), yasa


# ---------------------------------------------------------------------------
# Kuyruk: tasarım süresi bittikten sonra oksitleyici akmaya devam ederse
# ---------------------------------------------------------------------------
#: Helisel uzaklık alanının ağı (yarıçap × açı) ve eğri noktaları.
HELIX_FIELD_CELLS = (400, 720)
TAIL_POINTS = 81
#: Çevre sıçramalarında aralık bölme: en çok bölme ve alan artığı ölçütü.
TAIL_REFINEMENTS = 160
TAIL_AREA_TOL = 3e-4


def helical_void_curve(port_set, cells=HELIX_FIELD_CELLS):
    """Helisel portun gerçek boşluğu: ``d -> eksene dik kesitte boşluk [m²]``.

    Vida bakışımı yüzünden eksene dik her kesit aynıdır; kesitteki bir noktanın helis merkez
    çizgisine uzaklığı ``d ≤ r + w`` ise o nokta yanmıştır. Bu tanım kolların birbirine ve dış
    cidara delinmesini kendiliğinden taşır. Döner: ``(d sıralı, boşluk kümülatif)``.
    """
    p = port_set.ports[0]
    Rg, R, k = port_set.outer_radius_m, p.helix_radius_m, p.pitch_m / (2 * math.pi)
    n_r, n_a = cells
    n_a += (-n_a) % (2 * p.count)
    rho = (np.arange(n_r) + 0.5) * Rg / n_r
    psi = (np.arange(n_a) + 0.5) * 2 * math.pi / n_a
    psi = np.where(psi > math.pi, psi - 2 * math.pi, psi)      # (-π, π]
    # En yakın t, 0 ile ψ arasındadır; kaba tarama + Newton.
    s = np.linspace(0.0, 1.0, 41)
    t = psi[None, :, None] * s[None, None, :]
    f = -2 * rho[:, None, None] * R * np.cos(t - psi[None, :, None]) + (k * t) ** 2
    best = np.take_along_axis(np.broadcast_to(t, f.shape), f.argmin(2)[..., None], 2)[..., 0]
    a = rho[:, None] * R
    for _ in range(6):
        slope = a * np.sin(best - psi) + k * k * best
        curve = a * np.cos(best - psi) + k * k
        step = np.where(curve > 0.0, slope / np.where(curve > 0.0, curve, 1.0), 0.0)
        best = best - np.clip(step, -0.05, 0.05)
    d = np.sqrt(np.maximum(rho[:, None] ** 2 + R * R - 2 * a * np.cos(best - psi)
                           + (k * best) ** 2, 0.0))
    d = np.min([np.roll(d, j * n_a // p.count, axis=1) for j in range(p.count)], axis=0)
    weight = np.broadcast_to((rho * Rg / n_r * 2 * math.pi / n_a)[:, None], d.shape)
    order = np.argsort(d, axis=None)
    return d.ravel()[order], np.cumsum(weight.ravel()[order])


def _tail_section(port_set, webs):
    """``(ek gerileme dizisi, akış alanı, boşluk alanı)``: webs'ten yakıt bitene dek."""
    grain = math.pi * port_set.outer_radius_m ** 2
    if port_set.shape == 'helical':
        p = port_set.ports[0]
        d, void = helical_void_curve(port_set)
        w0 = webs[p.name]
        limit = min(g if a in port_set.ONE_SIDED else 0.5 * g
                    for a, _b, g in port_set.gaps)
        x = np.linspace(0.0, max(float(d[-1]) - p.rho - w0, 0.0), TAIL_POINTS)
        area = np.interp(p.rho + w0 + x, d, void)
        area[-1] = grain
        # Delinmeden önce akı portun dik kesitindedir; sonra birleşik boşlukta eksenel akar.
        flow = np.where(w0 + x < limit * (1.0 - 1e-9),
                        p.count * math.pi * (p.rho + w0 + x) ** 2, area)
        return x, flow, area, None

    def state(extra):
        # Üç sınırın aynı noktada değdiği tek tek gerilemelerde halka kapanmayabilir
        # (``boundary_not_closed``); kesit orada süreklidir, 1e-7·R yana kaydırılır.
        for k in range(6):
            try:
                return port_set.state({a: v + extra + k * 1e-7 * port_set.outer_radius_m
                                       for a, v in webs.items()})
            except hpg.PortGeometryError as exc:
                if k == 5 or 'boundary_not_closed' not in str(exc):
                    raise
    if state(0.0).burning_perimeter_m <= 0.0:
        return np.zeros(1), np.array([grain]), np.array([grain]), np.zeros(1)
    lo, hi = 0.0, 2.0 * port_set.outer_radius_m
    while hi - lo > 1e-9 * port_set.outer_radius_m:
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if state(mid).burning_perimeter_m > 0.0 else (lo, mid)
    # Çevre delinmede ve dilim bitişinde sıçrar; alan artışı ile çevre integrali
    # uyuşmayan aralıklar ikiye bölünür.
    x = list(hi * np.linspace(0.0, 1.0, TAIL_POINTS))
    states = [state(float(v)) for v in x]
    for _ in range(TAIL_REFINEMENTS):
        gap = [abs(b.void_area_m2 - a.void_area_m2 - 0.5 * (xb - xa) * (
            a.burning_perimeter_m + b.burning_perimeter_m))
            for a, b, xa, xb in zip(states, states[1:], x, x[1:])]
        worst = int(np.argmax(gap))
        if sum(gap) <= TAIL_AREA_TOL * (grain - states[0].void_area_m2):
            break
        mid = 0.5 * (x[worst] + x[worst + 1])
        x.insert(worst + 1, mid)
        states.insert(worst + 1, state(mid))
    area = np.array([v.void_area_m2 for v in states])
    return np.array(x), area, area, np.array([v.burning_perimeter_m for v in states])


def burn_tail(sizing, req, law, cstar_of=None, oxidizer_time_s=None):
    """Tasarım süresinden sonra: kalan yakıt, itki düşüşü ve kuyruk darbesi.

    Oksitleyici aynı debide akmaya devam eder (``oxidizer_time_s`` verilirse o kadar; boşsa
    yakıt bitene dek). Portlar birleşince tek akış alanı ve tek akı kullanılır. Kopan
    parçaların yerinde kalıp yandığı kabul edilir; gerçekte nozula sürüklenebilirler, bu
    yüzden süre ve darbe ÜST SINIRDIR ve kopuk kütle ayrıca yazılır. Oksitleyici kesilirse
    bu kuyruk oluşmaz; odanın boşalma kuyruğu burada yoktur.
    """
    ps, L, rho = sizing.port_set, sizing.length_m, req.fuel_density_kg_m3
    webs = dict(sizing.webs_m)
    x, flow, void, burning = _tail_section(ps, webs)
    grain = math.pi * ps.outer_radius_m ** 2
    left0 = rho * L * float(grain - void[0])
    m_ox = req.oxidizer_flow_kg_s
    bos = {'status': 'ok', 'fuel_at_tail_start_kg': left0, 'duration_s': 0.0,
           'fuel_burned_kg': 0.0, 'fuel_left_kg': left0, 'impulse_ns': 0.0 if
           req.thrust_n else None, 'history': None, 'warnings': [],
           'basis': 'oxidizer keeps flowing at the design rate; merged ports share one '
                    'flux; loose pieces stay in place and burn (upper bound)'}
    toplam = grain - ps.initial_flow_area_m2()
    if len(x) < 2 or left0 <= 1e-9 * rho * L * toplam:
        return dict(bos, fuel_left_kg=max(left0, 0.0))
    hiz = np.array([law.rate_m_s(m_ox / a) for a in flow])
    t = np.concatenate([[0.0], np.cumsum(np.diff(x) * 0.5 * (1 / hiz[1:] + 1 / hiz[:-1]))])
    yanan = rho * L * (void - void[0])
    if burning is None:
        akis = np.gradient(yanan, t, edge_order=1)
    else:
        akis = rho * L * burning * hiz
    son = t[-1] if oxidizer_time_s is None else min(float(oxidizer_time_s), t[-1])
    zaman = np.linspace(0.0, son, HISTORY_POINTS)
    m_f = np.maximum(np.interp(zaman, t, akis), 0.0)
    kutle = np.interp(zaman, t, yanan)
    of = np.where(m_f > 0.0, m_ox / np.maximum(m_f, 1e-30), np.inf)
    c = np.array([cstar_of(float(v)) for v in of]) if cstar_of is not None \
        else np.ones_like(of)
    c0 = cstar_of(req.of_ratio) if cstar_of is not None else 1.0
    oran = (m_ox + m_f) * c / (m_ox * (1.0 + 1.0 / req.of_ratio) * c0)
    once = float(sizing.history['fuel_flow_kg_s'][-1])
    itki_once = float(sizing.history['thrust_ratio'][-1])
    durum = None if ps.shape == 'helical' else ps.state(
        {a: v + 1e-6 * ps.outer_radius_m for a, v in webs.items()})
    kopuk = None if durum is None else rho * L * float(sum(durum.detached_fuel_areas_m2))
    uyari = []
    if kopuk:
        uyari.append({'code': 'tail_burns_loose_pieces', 'severity': 'warning',
                      'params': {'mass_kg': kopuk}, 'fallback': None})
    if cstar_of is None:
        uyari.append({'code': 'tail_cstar_constant', 'severity': 'warning', 'params': {},
                      'fallback': 'c* was taken constant, so the tail thrust is too high '
                                  'once the oxidizer dominates'})
    # Şemanın kendi hatası: anlık debinin integrali ⟷ geometriden eksilen yakıt.
    kapanis = abs(float(trapezoid(akis, t)) / float(yanan[-1]) - 1.0)
    return dict(
        bos, duration_s=float(son), fuel_burned_kg=float(kutle[-1]),
        fuel_left_kg=left0 - float(kutle[-1]), detached_fuel_kg=kopuk,
        impulse_ns=None if req.thrust_n is None
        else float(trapezoid(req.thrust_n * oran, zaman)),
        thrust_ratio_before=itki_once, thrust_ratio_after=float(oran[0]),
        thrust_ratio_end=float(oran[-1]), thrust_drop_at_start_pct=100.0 * (
            1.0 - float(oran[0]) / itki_once),
        fuel_flow_before_kg_s=once, fuel_flow_after_kg_s=float(m_f[0]),
        mass_closure_rel=kapanis,
        history={'time_s': zaman, 'fuel_flow_kg_s': m_f, 'of_ratio': of,
                 'thrust_ratio': oran, 'fuel_left_kg': left0 - kutle},
        warnings=uyari)
