"""Enjektör deliği: Cd, kavitasyon, hidrolik kopma, N2O iki faz (V32/SIVI-KANAL).

Tek delik için debi katsayısı üç rejimde çözülür:

* DOLU (tek fazlı): keskin kenar L/d >= 2'de Lichtarowicz; L/d < 2'de NASA
  SP-8089 Şek. 15 eğrisi. Yuvarlatılmış kenarda Borda-Carnot kaybı.
* KAVİTASYONLU: Cd = Cc sqrt(K) (Nurick 1976); arka basınçtan bağımsız debi.
* KOPMUŞ (hydraulic flip): akış delik cidarından ayrılır, Cd = 0,611.

Kaynaklar:
  * K, K_incep, K_crit, Cc, Lichtarowicz, Cd: ANSYS Fluent 12.0 Theory Guide
    §15.9.1 Eş. 15.9-2...15.9-12 (22 Ara 2026'da sayfa okundu; oradaki
    birincil künyeler Nurick 1976, Lichtarowicz 1965, Schmidt & Corradini
    1997, Soteriou 1995 — makaleler AÇILMADI).
  * Cd(L/d): NASA SP-8089 (Gill & Nurick 1976) Şek. 15, s. 43 (görüntüden
    okundu). L/d 4-6 kopmaya özellikle duyarlı: aynı belge s. 84.
  * ÖLÇÜMLE FARK (Waxman vd. 2013, Şek. 15/17/18, N2O/CO2 tek fazlı bölge):
    keskin L/D 9,5: ölçülen 0,65, burada 0,75 (+%15); keskin L/D 12,3: 0,685
    ⟷ 0,72 (+%5); yuvarlak r/D 0,34 L/D 12,3: 0,77 ⟷ 0,92 (+%19). Yani
    yuvarlak giriş TAHMİNDİR (``status='estimate'``), uzun keskin delikte Cd
    belirsizliği ~%15 alınmalıdır.
  * NHNE: Dyer vd. AIAA 2007-5702 (hrma.engines.injector_design ile aynı
    karışım); HEM burada CoolProp hâl denklemiyle BAĞIMSIZ çözülür.
"""
import math

import numpy as np

__all__ = ['contraction_coefficient', 'cavitation_number', 'k_inception',
           'k_critical', 'full_flow_cd', 'evaluate_orifice', 'hem_flux',
           'two_phase_flux', 'hole_distribution', 'SP8089_FIG15']

C_CT = 0.611                      # potansiyel akış, keskin kenar
FLIP_R_OVER_D = 0.05              # r/d bunun üstündeyse kopma beklenmez
#: NASA SP-8089 Şek. 15: (L/d, Cd), kare kenarlı kısa boru, dolu akış.
SP8089_FIG15 = ((0.0, 0.610), (0.25, 0.625), (0.5, 0.663), (0.75, 0.710),
                (1.0, 0.750), (1.5, 0.790), (2.0, 0.812), (2.5, 0.820),
                (3.0, 0.822))
LICHTAROWICZ_LD = (2.0, 10.0)
RE_BAND = (1.0e4, 1.0e6)
_SAT_TOL = 1e-5       # CoolProp doymaya 1e-6 bağıldan yakın (T,P)'yi reddeder
FLIP_SENSITIVE_LD = (4.0, 6.0)


def contraction_coefficient(r_over_d):
    """Büzülme katsayısı (Nurick uyarlaması); r/d arttıkça 1'e gider."""
    if r_over_d < 0:
        raise ValueError('inlet radius ratio must not be negative')
    return 1.0 / math.sqrt(max(1.0 / C_CT ** 2 - 11.4 * r_over_d, 1.0))


def cavitation_number(p1, p2, pv):
    if not p1 > p2 > 0 or pv < 0 or pv >= p1:
        raise ValueError('need p1 > p2 > 0 and 0 <= vapour pressure < p1')
    return (p1 - pv) / (p1 - p2)


def k_inception(r_over_d, Re_h):
    return 1.9 * (1 - r_over_d) ** 2 - 1000.0 / Re_h


def k_critical(l_over_d, r_over_d, Re_h):
    if r_over_d > FLIP_R_OVER_D:
        return 1.0
    return 1 + 1 / ((1 + l_over_d / 4) * (1 + 2000.0 / Re_h)
                    * math.exp(70 * r_over_d))


def full_flow_cd(l_over_d, r_over_d, Re_h):
    """Kavitasyonsuz, dolu akış Cd ve kullanılan yöntem."""
    if r_over_d > 1e-6:
        # Borda-Carnot: büzülmeden sonra ani genişleme + boru sürtünmesi.
        from hrma.analysis.regen_cooling import haaland_friction_factor
        cc = contraction_coefficient(r_over_d)
        f = haaland_friction_factor(0.8 * Re_h, 0.0)
        return (1 / math.sqrt(1 + (1 / cc - 1) ** 2 + f * l_over_d),
                'Borda-Carnot loss + wall friction (HRMA derivation)')
    if l_over_d >= LICHTAROWICZ_LD[0]:
        cdu = 0.827 - 0.0085 * l_over_d
        return (1 / (1 / cdu + 20 * (1 + 2.25 * l_over_d) / Re_h),
                'Lichtarowicz (Fluent Theory Guide Eq. 15.9-9/10)')
    x, y = zip(*SP8089_FIG15)
    return float(np.interp(l_over_d, x, y)), 'NASA SP-8089 Fig. 15'


def evaluate_orifice(*, d, length, p1, p2, rho, mu, pv, inlet_radius=0.0):
    """Tek deliğin rejimi, Cd'si, debisi ve kavitasyon/kopma payı (SI)."""
    if min(d, length, rho, mu) <= 0:
        raise ValueError('orifice diameter, length, density and viscosity '
                         'must be positive')
    ld, rd = length / d, inlet_radius / d
    K = cavitation_number(p1, p2, pv)
    v_id = math.sqrt(2 * (p1 - p2) / rho)
    Re_h = rho * v_id * d / mu
    cc = contraction_coefficient(rd)
    cd_full, yontem = full_flow_cd(ld, rd, Re_h)
    cd_cav = cc * math.sqrt(K)
    ki, kc = k_inception(rd, Re_h), k_critical(ld, rd, Re_h)
    if K < kc:
        rejim, cd = 'flipped', C_CT if rd <= FLIP_R_OVER_D else cc
    elif cd_cav < cd_full:
        rejim, cd = 'cavitating', cd_cav
    else:
        rejim, cd = 'full', cd_full
    sorun = []
    if not RE_BAND[0] <= Re_h <= RE_BAND[1]:
        sorun.append('Reynolds number outside 1e4...1e6')
    if ld > LICHTAROWICZ_LD[1]:
        sorun.append('L/d above 10: outside the discharge coefficient data')
    if rd > 0.147:
        sorun.append('inlet radius above 0.147 d: contraction coefficient '
                     'saturates at 1')
    tahmin = rd > 1e-6 and rejim == 'full'
    A = math.pi * d * d / 4
    m = cd * A * rho * v_id
    # Kavitasyonun başladığı Δp (p1 sabit): Cc sqrt(K) = Cd_full
    dp_cav = (p1 - pv) / (cd_full / cc) ** 2
    return {'regime': rejim, 'cd': cd, 'cd_full': cd_full, 'cc': cc,
            'cavitation_number': K, 'k_inception': ki, 'k_critical_flip': kc,
            'incipient_cavitation': K <= ki, 'flip_margin': K / kc - 1,
            'l_over_d_flip_sensitive': (FLIP_SENSITIVE_LD[0] <= ld
                                        <= FLIP_SENSITIVE_LD[1]
                                        and rd <= FLIP_R_OVER_D),
            'dp_choked_by_cavitation': dp_cav, 'reynolds': Re_h,
            'l_over_d': ld, 'mass_flow': m, 'mean_velocity': m / (rho * A),
            'method': yontem, 'cd_uncertainty': 0.20 if rd > 1e-6 else 0.15,
            'issues': sorun + (['rounded-inlet discharge coefficient is a loss '
                                'estimate: 19 % above the one measured case '
                                '(Waxman 2013)'] if tahmin else []),
            'status': ('out_of_range' if sorun else
                       'estimate' if tahmin else 'evaluated')}


# --------------------------------------------------------------------------
# İki fazlı kütle akısı (N2O ve CoolProp'un bildiği her akışkan)
# --------------------------------------------------------------------------
def hem_flux(p1, T1, p2, fluid='N2O', n=160):
    """Homojen denge, izentropik genleşme: G = max_p ρ(p,s1) sqrt(2(h1-h)).

    Giriş durumu GERÇEK (T1, p1) hâlidir. ``injector_design.hem_flux_solution``
    girişi sıkıştırılamaz sayar (s1 = s_l(T1), h1 = h_l + Δp/ρ_l); doymuş
    girişte iki çözüm aynıdır, basınçlandırılmış girişte o %2-9 DÜŞÜK verir.
    """
    try:
        from CoolProp.CoolProp import PropsSI
    except Exception as exc:  # pragma: no cover - ortam bağımlı
        raise RuntimeError('CoolProp is required for two-phase flow') from exc
    ps = PropsSI('P', 'T', T1, 'Q', 0, fluid)
    if p1 < ps * (1 - _SAT_TOL):
        raise ValueError('upstream state is not liquid (p1 below saturation)')
    girdi = (('T', T1, 'Q', 0) if p1 <= ps * (1 + _SAT_TOL)
             else ('T', T1, 'P', p1))
    s1, h1 = PropsSI('S', *girdi, fluid), PropsSI('H', *girdi, fluid)
    p = np.unique(np.concatenate([np.linspace(p2, p1 * (1 - 1e-6), n),
                                  [min(max(ps * 0.9999, p2), p1 * .999999)]]))
    for tur in range(2):            # ikinci tur: enbüyüğün çevresi inceltilir
        h = PropsSI('H', 'P', p, 'S', np.full(p.size, s1), fluid)
        rho = PropsSI('D', 'P', p, 'S', np.full(p.size, s1), fluid)
        G = rho * np.sqrt(2 * np.maximum(h1 - h, 0))
        i = int(np.argmax(G))
        if tur == 0 and i > 0:
            p = np.linspace(p[i - 1], p[min(i + 1, p.size - 1)], 41)
    return {'G': float(G[i]), 'choked': float(p[i]) > p2 * (1 + 1e-9), 'throat_pressure': float(p[i]),
            'saturation_pressure': ps}


def _nhne_at(p1, pv, p2, rho, G_hem):
    if p2 >= pv:
        return math.sqrt(2 * rho * (p1 - p2))
    k = math.sqrt((p1 - p2) / (pv - p2))
    return (k * math.sqrt(2 * rho * (p1 - p2)) + G_hem) / (1 + k)


def two_phase_flux(p1, T1, p2, fluid='N2O'):
    """SPI, HEM ve Dyer NHNE kütle akıları [kg/m²s] (Cd = 1).

    ``G_nhne`` Dyer karışımının ham hâlidir ve arka basınç düştükçe artmaya
    devam eder. ÖLÇÜM (Waxman vd. 2013, Stanford, Şek. 11/16: N2O, 280 K,
    D 1,5 mm, L/D 12,3) debinin PLATOYA oturduğunu gösterir; ham NHNE derin
    ΔP'de platonun %21-38 üstündedir. ``G``: NHNE, HEM boğulma basıncından
    daha aşağıda değerlendirilmez; 9 noktada ortalama mutlak fark %3,6, en
    çok %12. Bu kesme HRMA türetmesidir ve AYNI veriyle seçildi; kısa delikte
    (L/D < ~3) plato olmayabilir (aynı kaynak s. 5).
    """
    from CoolProp.CoolProp import PropsSI
    hem = hem_flux(p1, T1, p2, fluid)
    pv = hem['saturation_pressure']
    rho = (PropsSI('D', 'T', T1, 'Q', 0, fluid) if p1 <= pv * (1 + _SAT_TOL)
           else PropsSI('D', 'T', T1, 'P', p1, fluid))
    spi = math.sqrt(2 * rho * (p1 - p2))
    if p2 >= pv:
        return {'regime': 'single_phase', 'G_spi': spi, 'G_hem': spi,
                'G_nhne': spi, 'G': spi, 'kappa': math.inf, **{k: hem[k] for k in
                                                     ('choked', 'throat_pressure')}}
    kap = math.sqrt((p1 - p2) / (pv - p2))
    return {'regime': 'flashing', 'G_spi': spi, 'G_hem': hem['G'],
            'G_nhne': (kap * spi + hem['G']) / (1 + kap), 'kappa': kap,
            'G': _nhne_at(p1, pv, max(p2, hem['throat_pressure']), rho,
                          hem['G']),
            'choked': hem['choked'], 'throat_pressure': hem['throat_pressure']}


def hole_distribution(n, mdot, rho, d, cd, manifold_area, *, d_tolerance=0.0,
                      manifold_diameter=None, spacing=0.0):
    """Bir uçtan beslenen manifoldda delikler arası debi (n delik).

    Kaynaklar: manifold momentumu/sürtünmesi (``manifold_distribution``) ve
    delik çapı toleransı (ṁ ~ d²). Çapraz akışın Cd'ye etkisi (SP-8089 s. 41:
    Cd düşer) sayısal bağıntısı bulunmadığı için hesaba girmez, söylenir.
    """
    from hrma.analysis.liquid_channel_cht import manifold_distribution
    A = math.pi * d * d / 4
    R = 1 / (2 * rho * (cd * A) ** 2)
    s = manifold_distribution(n, mdot, rho, R, manifold_area,
                              D_in=manifold_diameter, spacing=spacing)
    t = ((1 + d_tolerance / d) ** 2, (1 - d_tolerance / d) ** 2)
    return {**s, 'tolerance_ratio': t,
            'worst_ratio': (s['min_ratio'] * t[1], s['max_ratio'] * t[0]),
            'cross_to_jet_velocity': s['manifold_velocity']
            / (mdot / n / (rho * A)),
            'issues': ['cross-flow effect on the discharge coefficient is not '
                       'evaluated (no sourced correlation)']}
