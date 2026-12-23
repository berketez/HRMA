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

from hrma.analysis.hybrid_regression_models import RegressionInputError, _positive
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
