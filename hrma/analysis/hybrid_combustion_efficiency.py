"""Hibrit motorda yanma verimi (η_c*): karışma hesabı ve öngörü BANDI.

Neden band: η_c* tasarım girdilerinden tek sayı olarak kestirilemiyor. Bu modül
ayar sabiti olmayan bir karışma hesabı verir (:func:`mixing_efficiency`) ve
ölçülmüş kampanyalardan öngörü bandı kurar (:func:`efficiency_band`). Nokta
değerin sınavı ``tools/hibrit_fizik/verim_sinavi.py``'dedir; model sınavı
geçmedikçe ürüne yalnız band verilir (``POINT_MODEL_ACCEPTED``).

Karışma hesabı
--------------
Yakıt port duvarından, oksitleyici çekirdekten gelir. Yakıt kütle kesri Z'nin
ışınsal yayınımı eksen boyunca yürütülür::

    ∂(G·Z)/∂x = (1/r)·∂/∂r[ r·(ρε_t·∂Z/∂r − ρv·Z) ],   ρv = −j·r/R
    ε_t = κ·u*·r·(1 − r/R)          (doğrusal kayma gerilmesi + log yasası)
    ρu* = G·√(C_f/2),  C_f/2 = 0,023·Re_D^-0,2

Art odada ``j = 0`` ve oda çapıyla sürer. Çıkıştaki her akım borusu kendi Z'sinde
dengeye gelir ("karışan yanar"). Aynı durma basıncında yan yana boğulan akımların
boğaz alanları toplanır; bu yüzden toplam c*, kütle ağırlıklı ortalamadır::

    c*_teslim = Σ y_i·c*(Z_i),     η_karışma = c*_teslim / c*(Z̄)

İhmal edilenler ve yönleri: basamak genişlemesindeki dolaşım ve enjektör türbülansı
(η'yi düşük gösterir), sonlu hızlı kimya, damla yanması ve ısı kaybı (yüksek gösterir).

Kaynak: türbülanslı boru akışında log yasası ve κ = 0,41 (Pope, Turbulent Flows, 2000;
kitap elde değil, sayı ders kitabı değeri olarak alındı: "kaynak doğrulanmadı").
Yayımlanmış η_c* eğilimleri: Karabeyoglu ve ark. AIAA 2003-1162 s. 6-7 (L*, akı ve
O/F ile artar). Ölçülmüş aralık: Zilliac ve ark. AIAA 2020-3746 özeti, %55-97.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, Optional, Sequence

import numpy as np

from hrma.analysis.hybrid_regression_models import (ModelNotEvaluated, RegressionInputError,
                                                    _positive)
from hrma.constants import R_UNIVERSAL

VON_KARMAN = 0.41
#: Düz boruda C_f/2 = 0,023·Re_D^-0,2 (McAdams).
HALF_FRICTION_COEFFICIENT = 0.023
RADIAL_CELLS = 40
AXIAL_STEPS = 240

#: Nokta model kabul sınavını geçti mi? ``verim_sinavi.py`` sonucu; elle değiştirme.
POINT_MODEL_ACCEPTED = False


def _march_mixture(z, mdot_kg_s, fuel_rate_kg_s, diameter_m, length_m, viscosity, steps):
    """Z(r) profilini ``length_m`` boyunca yürütür; örtük Euler, eşit alanlı halkalar.

    ``z`` eşit alanlı (eşit debili) halkalardaki yakıt kesridir. Döner: (z, ṁ).
    """
    n = len(z)
    radius = 0.5 * diameter_m
    area = math.pi * radius ** 2
    cell = area / n
    face_r = radius * np.sqrt(np.arange(1, n) / n)            # iç yüzler
    centre_r = radius * np.sqrt((np.arange(n) + 0.5) / n)
    gap = np.diff(centre_r)
    dx = length_m / steps
    wall = math.pi * diameter_m
    j = fuel_rate_kg_s / (wall * length_m)                    # kg/(m²·s)
    mdot = mdot_kg_s
    for _ in range(steps):
        flux_mid = (mdot + 0.5 * j * wall * dx) / area
        re_d = flux_mid * diameter_m / viscosity
        shear = flux_mid * math.sqrt(HALF_FRICTION_COEFFICIENT * re_d ** -0.2)
        diff = VON_KARMAN * shear * face_r * (1.0 - face_r / radius)      # ρε_t
        conductance = 2.0 * math.pi * face_r * diff / gap * dx            # kg/s
        inward = j * face_r / radius * 2.0 * math.pi * face_r * dx        # kg/s, içe
        new_mdot = mdot + j * wall * dx
        old_mass, new_mass = mdot / n, new_mdot / n
        lower, diag, upper = np.zeros(n), np.full(n, new_mass), np.zeros(n)
        rhs = old_mass * z
        # yüz i: hücre i (iç) ile i+1 (dış) arası; içe taşınım dış hücrenin Z'sini getirir
        diag[:-1] += conductance
        upper[:-1] -= conductance + inward
        diag[1:] += conductance + inward
        lower[1:] -= conductance
        rhs[-1] += j * wall * dx                                          # saf yakıt
        for i in range(1, n):                                             # Thomas
            m = lower[i] / diag[i - 1]
            diag[i] -= m * upper[i - 1]
            rhs[i] -= m * rhs[i - 1]
        out = np.empty(n)
        out[-1] = rhs[-1] / diag[-1]
        for i in range(n - 2, -1, -1):
            out[i] = (rhs[i] - upper[i] * out[i + 1]) / diag[i]
        z, mdot = out, new_mdot
    return z, mdot


def mixing_efficiency(mdot_ox_kg_s: float, mdot_fuel_kg_s: float, port_diameter_m: float,
                      port_length_m: float, viscosity_pa_s: float,
                      c_star_of_z: Callable[[float], float],
                      post_chamber_diameter_m: Optional[float] = None,
                      post_chamber_length_m: Optional[float] = None,
                      port_count: int = 1) -> Dict:
    """Ayar sabiti olmayan karışma verimi. ``c_star_of_z(Z)``: yakıt kesrinde c* [m/s].

    Art oda ölçüsü verilmezse yalnız port hesaplanır ve ``post_chamber_status``
    ``not_evaluated`` olur (η düşük kalır).
    """
    n_port = int(port_count)
    if n_port < 1:
        raise RegressionInputError('port_count', port_count, 'an integer >= 1')
    m_ox = float(_positive(mdot_ox_kg_s, 'mdot_ox_kg_s')) / n_port
    m_f = float(_positive(mdot_fuel_kg_s, 'mdot_fuel_kg_s')) / n_port
    d = float(_positive(port_diameter_m, 'port_diameter_m'))
    length = float(_positive(port_length_m, 'port_length_m'))
    mu = float(_positive(viscosity_pa_s, 'viscosity_pa_s'))
    z, mdot = _march_mixture(np.zeros(RADIAL_CELLS), m_ox, m_f, d, length, mu, AXIAL_STEPS)
    z_mean = m_f / (m_ox + m_f)
    c_mean = float(c_star_of_z(z_mean))

    def ratio(profile):
        return float(np.mean([c_star_of_z(float(v)) for v in profile])) / c_mean

    def segregation(profile):
        return float(np.mean((profile - z_mean) ** 2) / (z_mean * (1.0 - z_mean)))

    port_exit = ratio(z)
    out = {'status': 'ok', 'basis': 'turbulent radial mixing of wall-injected fuel; '
           'no fitted constant', 'eta_mixing_port_exit': port_exit,
           'segregation_port_exit': segregation(z), 'mixture_fraction_mean': z_mean,
           'mass_balance_rel': abs(float(np.mean(z)) / z_mean - 1.0)}
    if post_chamber_diameter_m and post_chamber_length_m:
        dc = float(_positive(post_chamber_diameter_m, 'post_chamber_diameter_m'))
        lc = float(_positive(post_chamber_length_m, 'post_chamber_length_m'))
        if n_port > 1:  # portlar ayrı ayrı karışır: kendi payına düşen alan
            dc /= math.sqrt(n_port)
        z, _ = _march_mixture(z, mdot, 0.0, dc, lc, mu, AXIAL_STEPS)
        out.update(post_chamber_status='ok')
    else:
        out.update(post_chamber_status='not_evaluated')
    out.update(eta_mixing=ratio(z), segregation=segregation(z))
    return out


def residence_time_s(chamber_pressure_pa, free_volume_m3, mdot_total_kg_s,
                     gas_temperature_k, molecular_weight_kg_kmol) -> float:
    """τ = ρ·V/ṁ, ideal gaz."""
    p, v, m, t, w = (float(_positive(a, n)) for a, n in (
        (chamber_pressure_pa, 'chamber_pressure_pa'), (free_volume_m3, 'free_volume_m3'),
        (mdot_total_kg_s, 'mdot_total_kg_s'), (gas_temperature_k, 'gas_temperature_k'),
        (molecular_weight_kg_kmol, 'molecular_weight_kg_kmol')))
    return p * w / (R_UNIVERSAL * t) * v / m


def _band_from_stats(medians, within_sds, n_tests, confidence):
    from scipy import stats
    k = len(medians)
    if k < 2:
        return {'status': 'not_evaluated', 'basis': 'needs at least two campaigns',
                'n_campaigns': k}
    s_w2 = float(np.mean(np.square(within_sds))) if len(within_sds) else 0.0
    s_b2 = float(np.var(medians, ddof=1))
    half = float(stats.t.ppf(0.5 + 0.5 * confidence, k - 1)) * math.sqrt(
        s_b2 * (1.0 + 1.0 / k) + s_w2)
    centre = float(np.mean(medians))
    return {'status': 'ok', 'basis': 'campaign-level t predictive interval',
            'center': centre, 'low': centre - half, 'high': centre + half,
            'confidence': confidence, 'n_campaigns': k, 'n_tests': n_tests,
            'between_campaign_sd': math.sqrt(s_b2), 'within_campaign_sd': math.sqrt(s_w2)}


def predictive_band(groups: Dict[str, Sequence[float]], confidence: float = 0.90) -> Dict:
    """Yeni bir KAMPANYANIN tek ateşlemesi için öngörü bandı.

    Gözlem birimi kampanyadır: ``ort ± t(k−1)·√(s²_arası·(1+1/k) + s²_içi)``.
    ``ort`` ve ``s_arası`` kampanya ortancalarından, ``s_içi`` kampanya içi
    varyansların ortalamasındandır. k < 2 ise band üretilmez.
    """
    clean = [np.asarray(v, float) for v in groups.values() if len(v)]
    return _band_from_stats([float(np.median(v)) for v in clean],
                            [float(np.std(v, ddof=1)) for v in clean if len(v) > 1],
                            int(sum(len(v) for v in clean)), confidence)


#: Ölçülmüş kampanyalar: (ortanca, kampanya içi ss | None, test sayısı).
#: Hedef: ``c*_ölçüm / c*_kuram(HRMA)``; Karabeyoglu ve Battista'da kaynağın η_c*'ı.
#: ``tools/hibrit_fizik/verim_sinavi.py`` üretir; test kayıtlardan yeniden hesaplar.
#: Rezaei'nin 1'i aşması HRMA'nın kuramsal c*'ının o yakıtta düşük kaldığını gösterir
#: (tools/hibrit_dogruluk/RAPOR.md §3); fiziksel verim 1'i aşmaz.
MEASURED_CAMPAIGNS: Dict[str, tuple] = {
    'battista2019': (0.9400, None, 1),
    'cardillo2023': (0.8164, 0.0638, 9),
    'carmicino2013': (0.9102, 0.0537, 16),
    'heydari2017': (0.8550, 0.0468, 6),
    'karabeyoglu2003': (0.8500, 0.0405, 17),
    'rezaei2018': (1.0387, 0.0316, 31),
}


def efficiency_band(confidence: float = 0.90) -> Dict:
    """Ürüne verilecek band. ``high_physical`` 1'de kesilir; nokta değer YOKTUR.

    Sınav (tools/hibrit_fizik/RAPOR.md): öteki kampanyalardan kurulan band beş
    kampanyanın testlerini kapsadı, Rezaei'ninkilerin %42'sini kapsadı.
    """
    rows = MEASURED_CAMPAIGNS.values()
    band = _band_from_stats([r[0] for r in rows], [r[1] for r in rows if r[1] is not None],
                            sum(r[2] for r in rows), confidence)
    band.update(high_physical=min(band['high'], 1.0), point_value=None,
                point_value_status='rejected_by_leave_one_campaign_out',
                source='HRMA validation records: ' + ', '.join(sorted(MEASURED_CAMPAIGNS)))
    return band


# --- Karışma merkezli band ----------------------------------------------------
# Sabit band kampanyalar arasındaki farkı tek sayıya sığdırdığı için hem geniş hem de
# Rezaei'yi kapsamıyordu (bırak-bir-kampanya %29). Karışma hesabı farkın bir kısmını
# açıkladığından band onun çevresine kurulur. Sınav: tools/hibrit_fizik/verim_onarim.py;
# ölçüt koşudan önce yazıldı (K1, K2). Kör kampanya (Fraters & Cervone 2016): 9/9.
#: ``ln(η/η_karışma) = a + b·ln G_ox`` (G kg/(m²·s)); yedi kampanya, kampanyalar eşit ağırlıkta.
#: b sıfıra çok yakındır: kazanç akıdan değil karışma hesabından gelir.
MIXING_BAND_A = 0.10513269579543874
MIXING_BAND_B = -0.018275619161115274
#: ``η / (η_karışma·e^a·G^b)``: (ortanca, kampanya içi ss | None, test sayısı).
MIXING_CAMPAIGNS: Dict[str, tuple] = {
    'battista2019': (0.98024, None, 1),
    'cardillo2023': (1.04768, 0.07522, 9),
    'carmicino2013': (0.92127, 0.03919, 16),
    'fraters2016': (0.98690, 0.08347, 9),
    'heydari2017': (0.97011, None, 1),
    'karabeyoglu2003': (1.06559, 0.06737, 17),
    'rezaei2018': (1.09068, 0.05403, 29),
}
#: Kampanyaların gördüğü aralık; dışında band yayımlanmaz.
MIXING_BAND_RANGES = {'eta_mixing': (0.72, 1.02), 'oxidizer_flux_kg_m2_s': (32.0, 801.0)}


def mixing_centred_band(eta_mixing: float, oxidizer_flux_kg_m2_s: float,
                        confidence: float = 0.90) -> Dict:
    """η_c* bandı: ``c*_teslim / c*_kuram(HRMA)`` için, karışma hesabı çevresinde.

    ``eta_mixing``: :func:`mixing_efficiency` çıktısı; ``oxidizer_flux_kg_m2_s``: yanma
    boyunca ortalama oksitleyici akısı. Nokta değer VERİLMEZ (``point_value`` boş): band
    ortası ölçülmüş tek bir motoru temsil etmez. ``high`` 1'i aşabilir, çünkü HRMA'nın
    HTPB/N2O kuramsal c*'ı Rezaei'nin kendi CEA eğrisinin %5 altındadır; ``high_physical``
    1'de kesilir.
    """
    eta = float(_positive(eta_mixing, 'eta_mixing'))
    flux = float(_positive(oxidizer_flux_kg_m2_s, 'oxidizer_flux_kg_m2_s'))
    outside = [name for name, value in (('eta_mixing', eta),
                                        ('oxidizer_flux_kg_m2_s', flux))
               if not MIXING_BAND_RANGES[name][0] <= value <= MIXING_BAND_RANGES[name][1]]
    rows = MIXING_CAMPAIGNS.values()
    base = {'point_value': None, 'point_value_status': 'rejected_by_leave_one_campaign_out',
            'eta_mixing': eta, 'oxidizer_flux_kg_m2_s': flux, 'confidence': confidence,
            'n_campaigns': len(MIXING_CAMPAIGNS), 'n_tests': sum(r[2] for r in rows),
            'source': 'firing records: ' + ', '.join(sorted(MIXING_CAMPAIGNS))}
    if outside:
        return dict(base, status='out_of_range', low=None, high=None, high_physical=None,
                    basis='outside the range of the measured campaigns: ' + ', '.join(
                        f'{n} {MIXING_BAND_RANGES[n][0]:g}-{MIXING_BAND_RANGES[n][1]:g}'
                        for n in outside))
    band = _band_from_stats([r[0] for r in rows], [r[1] for r in rows if r[1] is not None],
                            base['n_tests'], confidence)
    centre = eta * math.exp(MIXING_BAND_A + MIXING_BAND_B * math.log(flux))
    low, high = band['low'] * centre, band['high'] * centre
    return dict(base, status='ok', low=low, high=high, high_physical=min(high, 1.0),
                basis='campaign-level t predictive interval centred on the mixing calculation')


# --- Ürün bloğu -----------------------------------------------------------------
#: Karışmamış oksitleyici çekirdeği, 300 K ideal gaz: (γ, M). NIST WebBook değerleri.
COLD_OXIDIZER = {'n2o': (1.27, 44.013), 'gox': (1.40, 31.999), 'lox': (1.40, 31.999)}
COLD_OXIDIZER_TEMPERATURE_K = 300.0
#: c*(O/F) düğümleri; karışma hesabı aralarını yakıt kesrinde doğrusal okur.
MIXTURE_OF_NODES = (0.6, 1.0, 1.6, 2.4, 3.2, 4.0, 5.0, 6.0, 8.0, 11.0, 20.0, 70.0)
#: Film sıcaklığında gaz viskozitesi (``flame_state``: N2O/HTPB 6,9e-5, GOX/parafin 7,4e-5).
#: Karışma hesabına yalnız Re^-0,1 ile girer; %10 hata çarpanı %1 değiştirir.
DEFAULT_VISCOSITY_PA_S = 7.0e-5


def cold_oxidizer_c_star(oxidizer_key: str) -> Optional[float]:
    """Tepkimeye girmemiş oksitleyicinin c*'ı [m/s]; kaynaklı γ ve M yoksa ``None``."""
    if oxidizer_key not in COLD_OXIDIZER:
        return None
    g, w = COLD_OXIDIZER[oxidizer_key]
    return math.sqrt(g * R_UNIVERSAL / w * COLD_OXIDIZER_TEMPERATURE_K) / (
        g * (2.0 / (g + 1.0)) ** ((g + 1.0) / (2.0 * (g - 1.0))))


def c_star_curve(c_star_of_ratio: Callable[[float], float], oxidizer_key: str,
                 nodes: Sequence[float] = MIXTURE_OF_NODES) -> Callable[[float], float]:
    """``O/F -> c*`` çözücüsünden ``Z -> c*`` eğrisi (Z yakıt kütle kesri, 0'da soğuk gaz)."""
    cold = cold_oxidizer_c_star(oxidizer_key)
    if cold is None:
        raise ModelNotEvaluated(f'no sourced cold-gas properties for {oxidizer_key!r}')
    ratios = sorted(nodes, reverse=True)
    z = np.array([0.0] + [1.0 / (1.0 + of) for of in ratios])
    values = np.array([cold] + [float(_positive(c_star_of_ratio(of), 'c_star'))
                                for of in ratios])
    return lambda fraction: float(np.interp(fraction, z, values))


def combustion_efficiency_block(mdot_ox_kg_s: float, mdot_fuel_kg_s: float,
                                port_diameter_initial_m: float, port_diameter_final_m: float,
                                grain_length_m: float,
                                c_star_of_ratio: Callable[[float], float], oxidizer_key: str,
                                eta_c_star_used: Optional[float] = None,
                                chamber_diameter_m: Optional[float] = None,
                                post_chamber_length_m: Optional[float] = None,
                                viscosity_pa_s: float = DEFAULT_VISCOSITY_PA_S,
                                port_count: int = 1) -> Dict:
    """Yanıta girecek blok: motorun kendi geometrisiyle ölçülmüş verim bandı.

    Kullanılan η DEĞİŞMEZ; blok onun bandın neresinde durduğunu söyler. Karışma hesabı
    (``eta_mixing``) tanı değeridir, tasarım verimi olarak önerilmez.
    """
    try:
        curve = c_star_curve(c_star_of_ratio, oxidizer_key)
    except ModelNotEvaluated as exc:
        return {'status': 'not_evaluated', 'reason': str(exc), 'low': None, 'high': None,
                'high_physical': None, 'eta_mixing': None, 'point_value': None,
                'eta_c_star_used': eta_c_star_used, 'position': None, 'warnings': []}
    diameter = 0.5 * (float(_positive(port_diameter_initial_m, 'port_diameter_initial_m'))
                      + float(_positive(port_diameter_final_m, 'port_diameter_final_m')))
    mix = mixing_efficiency(mdot_ox_kg_s, mdot_fuel_kg_s, diameter, grain_length_m,
                            viscosity_pa_s, curve, chamber_diameter_m, post_chamber_length_m,
                            port_count)
    flux = float(mdot_ox_kg_s) / port_count / (0.25 * math.pi * diameter ** 2)
    band = mixing_centred_band(mix['eta_mixing'], flux)
    out = dict(band, eta_mixing_status='diagnostic', eta_c_star_used=eta_c_star_used,
               post_chamber_status=mix['post_chamber_status'], position=None, warnings=[],
               evidence='blind campaign 9/9 firings inside; every campaign left out in turn: '
               'at least 82 % inside (7 campaigns, 82 firings, 10 candidate bands tried)')
    if band['status'] == 'ok' and eta_c_star_used is not None:
        eta = float(_positive(eta_c_star_used, 'eta_c_star_used'))
        out['position'] = ('below' if eta < band['low'] else
                           'above' if eta > band['high_physical'] else 'inside')
        if out['position'] != 'inside':
            out['warnings'].append({
                'code': 'warn.hybrid.eta_outside_mixing_band', 'severity': 'warning',
                'params': {'eta': round(eta, 3), 'lo': round(band['low'], 2),
                           'hi': round(band['high_physical'], 2),
                           'n': band['n_tests']},
                'fallback': 'The c* efficiency {eta} is outside the range {lo}-{hi} that the '
                            'measured firings ({n}) give for a motor with this port and '
                            'post-chamber.'})
    return out
