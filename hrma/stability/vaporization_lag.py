# hrma/stability/vaporization_lag.py — damla buharlaşmasının dağılmış gecikmesi
"""Düşük frekans (chug) için saf ölü zaman yerine damla buharlaşma geçmişi.

Tek ölü zamanlı model bütün iticinin aynı τ_v anında yandığını sayar. Gerçek
püskürtmede damla boyları dağılmıştır: küçük damlalar hemen, büyükler çok geç
buharlaşır. Yanma debisinin enjeksiyon debisine cevabı

    ṁ_b'(s)/ṁ_i'(s) = H(s) = ∫₀^∞ e^{−st} dF(t),     |H(iω)| ≤ 1

olur; F(t) enjekte edilen kütlenin t anına kadar buharlaşan kesridir. F,
Priem–Heidmann etkin boy eğrisinden gelir (NASA TN D-5303 Şekil 9, oksijen
püskürtmesi, geometrik standart sapma 2,3; aynı eğri NASA SP-194 Şek. 6.2.2c).
Boy, damla hızının enjeksiyon hızında kaldığı varsayımıyla zamana çevrilir
(iki kaynak da %50 noktası için bunu kullanır; geç buharlaşan büyük damlalar
gerçekte hızlanır, kuyruk bir miktar UZUN çıkar). %50 noktası τ_v'dir, yani
saf gecikmeli modelle aynı girdi kullanılır; yeni katsayı YOKTUR.

%99'dan sonrası eğride yoktur; kalan %1 son düğüme yığılır.

UYARI — deneyle ÇÜRÜDÜ (23 Ara 2026). TN D-5303'ün sekiz sınır noktasında bu
çekirdek |H|'yi o kadar düşürüyor ki sınır deneyin %72–97 altına iniyor ya da
hiç çıkmıyor (saf ölü zaman: ortanca %28). Yani gerçek motorda damlalar kararlı
dağılımın söylediğinden çok daha EŞFAZLI cevap verir. ``delayed_feed_
impedance`` bu yüzden hiçbir hükümde kullanılmaz; kanıt için durur. Aynı eğri
kararlı YANMA DAĞILIMI için (``vaporization_profile``) geçerlidir: kaynağın
kendi kullanımı odur.
"""

import math

import numpy as np

from hrma.constants import PA_PER_PSI
from hrma.stability.chamber import _positive

__all__ = ['VAPORIZED_FRACTION_O2', 'L50_O2_IN', 'vaporization_transfer',
           'delayed_feed_impedance', 'effective_length_in',
           'vaporized_fraction', 'vaporization_profile', 'L50_RATIO_TO_O2']

#: TN D-5303 Şekil 9: (etkin boy [in], buharlaşan kesrin normal sapması z),
#: Φ(z) = kesir. 300 dpi görüntüden sütun sütun izlendi (±0,03 z); olasılık
#: ekseni 1/2/10/20/40/60/80/99 % çizgilerinden ölçeklendi.
VAPORIZED_FRACTION_O2 = (
    (0.015, -2.26), (0.03, -1.87), (0.05, -1.61), (0.07, -1.44),
    (0.10, -1.28), (0.15, -1.09), (0.20, -0.93), (0.30, -0.69),
    (0.40, -0.51), (0.50, -0.36), (0.70, -0.11), (0.88, 0.0), (1.3, 0.37),
    (1.7, 0.60), (2.0, 0.73), (2.5, 0.93), (3.0, 1.09), (4.0, 1.36),
    (5.0, 1.60), (6.0, 1.79), (7.0, 1.97), (8.0, 2.12), (9.0, 2.26),
    (10.0, 2.33))
#: Aynı şeklin üstünde yazılı %50 noktası [in].
L50_O2_IN = 0.88


def _kernel():
    """(t/τ_v düğümleri, kütle payları): F'nin ince ayrık hâli."""
    x, z = np.array(VAPORIZED_FRACTION_O2).T
    x = np.log(x / L50_O2_IN)
    grid = np.linspace(x[0], x[-1], 81)
    frac = 0.5 * (1.0 + np.array([math.erf(v / math.sqrt(2.0))
                                  for v in np.interp(grid, x, z)]))
    mid = np.exp(0.5 * (grid[1:] + grid[:-1]))
    t = np.concatenate(([math.exp(x[0]) * 0.5], mid, [math.exp(x[-1])]))
    w = np.concatenate(([frac[0]], np.diff(frac), [1.0 - frac[-1]]))
    return t, w


_T, _W = _kernel()


def vaporization_transfer(s, tau_50_s):
    """H(s); ``tau_50_s`` kütlenin yarısının buharlaştığı süre."""
    tau = _positive('tau_50_s', tau_50_s)
    s = np.asarray(s, dtype=complex)
    with np.errstate(all='ignore'):
        return np.exp(-s[..., None] * (tau * _T)) @ _W


def delayed_feed_impedance(feed_impedance, injector_impedance, tau_50_s):
    """``liquid_network.chugging_analysis`` için eşdeğer besleme empedansı.

    O işlev devreyi e^{−στ}/(z_enj + Z_b) ile yazar. Gecikme 0 verilip bu
    empedans kullanılınca çarpan H(s)/(z_enj + Z_b) olur.
    """
    z0 = _positive('injector_impedance', injector_impedance)

    def impedance(s):
        zf = feed_impedance(s) if feed_impedance is not None else 0.0
        return (z0 + zf) / vaporization_transfer(s, tau_50_s) - z0
    return impedance


# ---------------------------------------------------------------------------
# Yanma (buharlaşma) dağılımının etkin boydan kestirimi
# ---------------------------------------------------------------------------
#: %50 buharlaşma boyunun oksijene oranı, SP-194 Şek. 6.2.2c (160 dpi
#: okuma; eğriler log eksende birbirine paraleldir, %10 ve %99'da oran
#: 2,5–2,9 (n-heptan) içinde kalır). RP-1 için hidrokarbon eğrisi n-heptandır.
L50_RATIO_TO_O2 = {'oxygen': 1.0, 'fluorine': 1.2, 'n_heptane': 2.6,
                   'hydrazine': 5.4}
_IN = 0.0254
_FT = 0.3048


def effective_length_in(length_m, contraction_ratio, chamber_pressure_pa,
                        reduced_temperature, drop_diameter_m,
                        injection_velocity_m_s):
    """ℓ_eff [in], silindirik kısım (SP-194 Denk. 6.2.2-1).

    ℓ_eff = (x/ε_c^0,44)·(p_c/300 psia)^0,66 / [(1 − T_L/T_kr)^0,40
            ·(d_L/0,006 in)^1,45·(V_i/100 ft/s)^0,75]
    """
    tr = float(reduced_temperature)
    if not 0.0 < tr < 1.0:
        raise ValueError('reduced_temperature must lie in (0, 1).')
    return ((np.asarray(length_m, dtype=float) / _IN)
            / _positive('contraction_ratio', contraction_ratio) ** 0.44
            * (_positive('chamber_pressure_pa', chamber_pressure_pa)
               / PA_PER_PSI / 300.0) ** 0.66
            / ((1.0 - tr) ** 0.40
               * (_positive('drop_diameter_m', drop_diameter_m) / _IN
                  / 0.006) ** 1.45
               * (_positive('injection_velocity_m_s', injection_velocity_m_s)
                  / _FT / 100.0) ** 0.75))


def vaporized_fraction(effective_length, propellant='oxygen'):
    """Buharlaşan kesir (0…1); eğrinin altında 0'a, üstünde 1'e gider."""
    if propellant not in L50_RATIO_TO_O2:
        raise ValueError(f'propellant must be one of '
                         f'{tuple(L50_RATIO_TO_O2)}.')
    x, z = np.array(VAPORIZED_FRACTION_O2).T
    le = np.maximum(np.asarray(effective_length, dtype=float), 1e-12)
    lx = np.log(le / L50_RATIO_TO_O2[propellant])
    lo, hi = np.log(x[0]), np.log(x[-1])
    # uç dışında son iki noktanın eğimiyle (log-olasılık doğrusu)
    zz = np.interp(lx, np.log(x), z)
    zz = np.where(lx < lo, z[0] + (lx - lo) * (z[1] - z[0])
                  / (np.log(x[1]) - lo), zz)
    zz = np.where(lx > hi, z[-1] + (lx - hi) * (z[-1] - z[-2])
                  / (hi - np.log(x[-2])), zz)
    return 0.5 * (1.0 + np.vectorize(math.erf)(zz / math.sqrt(2.0)))


def vaporization_profile(streams, length_m, contraction_ratio,
                         chamber_pressure_pa, points=9):
    """Buharlaşmanın belirlediği yanma dağılımı.

    ``streams``: {mass_fraction, propellant, reduced_temperature,
    drop_diameter_m, injection_velocity_m_s} listesi. Yanma buharlaşmaya
    göre anlıktır (karışma ve kimya süresi katılmaz).

    Returns: (``CombustionProfile``, oda sonunda buharlaşmış kütle kesri).
    Dağılım bu kesre bölünür; kalan sıvı nozulda yanar ya da kaybolur.
    """
    from hrma.stability.n_tau import CombustionProfile
    ratio = np.concatenate(([0.0], np.linspace(0.0, 1.0, points)[1:] ** 1.5))
    total = np.zeros(points)
    for q in streams:
        le = effective_length_in(
            ratio * length_m, contraction_ratio, chamber_pressure_pa,
            q['reduced_temperature'], q['drop_diameter_m'],
            q['injection_velocity_m_s'])
        frac = vaporized_fraction(le, q['propellant'])
        frac[0] = 0.0
        total = total + q['mass_fraction'] * frac
    if not total[-1] > 0.0:
        raise ValueError('nothing vaporizes in this length.')
    u = total / total[-1]
    u[-1] = 1.0
    return CombustionProfile(ratio, u), float(total[-1])
