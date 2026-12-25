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
  * Dyer'in κ'sı kabarcık büyüme süresinin (τ_b = sqrt(3ρ_l/(2(P_v-P_2))))
    delikte kalma süresine (τ_r = L sqrt(ρ_l/2ΔP)) oranıdır; oranda kalan 1/L
    çarpanı düşürülmüştür (Waxman Eş. 6-8 '∝' yazar). Yani κ delik boyunu ve
    çapını GÖRMEZ; boy etkisi burada ``hem_tube_flux`` ile (cidar sürtünmesi)
    hesaplanır, L/d < 3'te ise yalnız sınırlar verilir.
  * Omega: Leung, AIChE J. 32 (1986) hâl denklemi v/v_s = ω(P_s/P - 1) + 1.
    Makale AÇILMADI (KAYNAK DOĞRULANMADI); akı ifadesi burada o hâl
    denkleminden türetilir ve HEM ile sınanır.
"""
import math

import numpy as np

__all__ = ['contraction_coefficient', 'cavitation_number', 'k_inception',
           'k_critical', 'full_flow_cd', 'evaluate_orifice', 'hem_flux',
           'two_phase_flux', 'hole_distribution', 'SP8089_FIG15',
           'omega_flux', 'hem_tube_flux', 'flashing_injector_flux',
           'liquid_inlet_by_path', 'circuit_hole_state']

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
    # Buharlaşma varsa akı enbüyüğü P_s'te ya da altındadır (sıvıda akı basınç
    # düştükçe artar). P_s üstü taranmaz: P1 kritik basıncın üstündeyken
    # CoolProp orada sonsuz döndürüyor ve enbüyük sessizce yanlış çıkıyordu.
    ust = min(ps * 0.9999, p1 * (1 - 1e-6)) if p2 < ps * 0.9999 else (
        p1 * (1 - 1e-6))
    p = np.unique(np.linspace(p2, ust, n))
    for tur in range(2):            # ikinci tur: enbüyüğün çevresi inceltilir
        h = PropsSI('H', 'P', p, 'S', np.full(p.size, s1), fluid)
        rho = PropsSI('D', 'P', p, 'S', np.full(p.size, s1), fluid)
        if not (np.all(np.isfinite(h)) and np.all(np.isfinite(rho))):
            raise ValueError('the equation of state returned no value on the '
                             'expansion path (state too close to critical)')
        G = rho * np.sqrt(2 * np.maximum(h1 - h, 0))
        i = int(np.argmax(G))
        if tur == 0 and i > 0:
            p = np.linspace(p[i - 1], p[min(i + 1, p.size - 1)], 41)
    return {'G': float(G[i]), 'choked': float(p[i]) > p2 * (1 + 1e-9), 'throat_pressure': float(p[i]),
            'saturation_pressure': ps}


def liquid_inlet_by_path(p1, T1, fluid='N2O', n=400):
    """Aşırı soğutulmuş girişin (h1, s1)'i, hâl denkleminin (P,T) çağrısı
    OLMADAN: doymuş sıvıdan izotermal sıkıştırma,

        dh = v (1 - βT) dp,   ds = -β v dp   (Maxwell bağıntıları).

    ``injector_design.hem_flux_solution`` β = 0 alır (h1 = h_l + v Δp, s1 =
    s_l). N₂O'da βT ≈ 1-3 olduğundan o hâl T1'den SICAK bir sıvıdır: erken
    buharlaşır, akı düşük çıkar. Bağımsız denetim ve ``first_order`` alanı
    (doymadaki β, v ile tek adım; tablolu üründe kullanılabilecek biçim) için.
    """
    from CoolProp.CoolProp import PropsSI
    ps = PropsSI('P', 'T', T1, 'Q', 0, fluid)
    if p1 < ps:
        raise ValueError('upstream state is not liquid (p1 below saturation)')
    hl, sl = (PropsSI(a, 'T', T1, 'Q', 0, fluid) for a in 'HS')
    v0 = 1 / PropsSI('D', 'T', T1, 'Q', 0, fluid)
    if p1 <= ps * (1 + _SAT_TOL):
        return {'h': hl, 's': sl, 'incompressible': (hl, sl),
                'first_order': (hl, sl), 'beta_T': None}
    # Doymanın dibindeki (P,T) çiftini CoolProp reddeder; ilk düğüm Q = 0'dır.
    p = ps + (p1 - ps) * np.linspace(0, 1, n)
    ic = p[1:] if p[1] > ps * (1 + _SAT_TOL) else np.array([p1])
    p = np.concatenate([[ps], ic])
    T = np.full(ic.size, T1)
    b_ad = 'isobaric_expansion_coefficient'
    v = np.concatenate([[v0], 1 / PropsSI('D', 'T', T, 'P', ic, fluid)])
    b = np.concatenate([[PropsSI(b_ad, 'T', T1, 'Q', 0, fluid)],
                        np.atleast_1d(PropsSI(b_ad, 'T', T, 'P', ic, fluid))])
    dp = p1 - ps
    top = lambda y: float(0.5 * ((y[1:] + y[:-1]) * np.diff(p)).sum())
    return {'h': hl + top(v * (1 - b * T1)), 's': sl - top(b * v),
            'incompressible': (hl + v0 * dp, sl), 'beta_T': float(b[0] * T1),
            'first_order': (hl + v0 * (1 - b[0] * T1) * dp,
                            sl - b[0] * v0 * dp)}


def omega_flux(p1, T1, p2, fluid='N2O'):
    """Omega yöntemi: iki faz hacmi yalnız doyma hâlinden, v = v_l [ω(P_s/P
    - 1) + 1], ω = c_p T P_s ρ_l (v_fg/h_fg)².

    Momentumdan G² = 2∫v dp / v_t²; boğaz basıncı akıyı enbüyük yapandır
    (kapalı biçimin köküyle aynı). HEM'in ucuz yaklaşığıdır; kritik noktaya
    yaklaştıkça (N₂O'da > ~290 K) c_p ve v_fg hızla değişir, sapma büyür.
    """
    from CoolProp.CoolProp import PropsSI
    ps = PropsSI('P', 'T', T1, 'Q', 0, fluid)
    if p1 < ps * (1 - _SAT_TOL):
        raise ValueError('upstream state is not liquid (p1 below saturation)')
    vl, vg = (1 / PropsSI('D', 'T', T1, 'Q', q, fluid) for q in (0, 1))
    hfg = (PropsSI('H', 'T', T1, 'Q', 1, fluid)
           - PropsSI('H', 'T', T1, 'Q', 0, fluid))
    w = (PropsSI('C', 'T', T1, 'Q', 0, fluid) * T1 * ps / vl
         * ((vg - vl) / hfg) ** 2)
    if p2 >= ps:
        return {'G': math.sqrt(2 * (p1 - p2) / vl), 'omega': w,
                'choked': False, 'throat_pressure': p2}
    p = np.linspace(p2, ps, 4001)
    is_ = (p1 - ps) + ps * w * np.log(ps / p) - (w - 1) * (ps - p)
    G = np.sqrt(2 * np.maximum(is_, 0) / vl) / (w * (ps / p - 1) + 1)
    i = int(np.argmax(G))
    return {'G': float(G[i]), 'omega': w, 'choked': i > 0,
            'throat_pressure': float(p[i])}


def _tube_capacity(G, h0, s0, p1, p2, fluid, n=80):
    """Bu akıyla girişten sonra harcanabilen en büyük f·L/d (Fanno, homojen
    denge). Döner (f·L/d, uç basınç); giriş bu akıyı geçiremiyorsa (-1, None).
    """
    from CoolProp.CoolProp import PropsSI
    # Giriş: durgun hâlden izentropik hızlanma, ses altı dal.
    pg = np.linspace(p1 * (1 - 1e-6), p2, n)
    v = 1 / PropsSI('D', 'P', pg, 'S', np.full(n, s0), fluid)
    h = PropsSI('H', 'P', pg, 'S', np.full(n, s0), fluid)
    ok = np.isfinite(v) & np.isfinite(h)
    pg, v, h = pg[ok], v[ok], h[ok]
    g = np.sqrt(2 * np.maximum(h0 - h, 0)) / v
    i = int(np.argmax(g >= G))
    if g[i] < G:
        return -1.0, None
    pa = float(np.interp(G, g[i - 1:i + 1], pg[i - 1:i + 1])) if i else pg[0]
    if pa <= p2:
        return 0.0, p2
    # Boru: h + G²v²/2 = h0; -dp = G² dv + (f/d)(G² v/2) dx
    p = np.linspace(pa, p2, n)
    vv = np.interp(-p, -pg, v)
    for _ in range(20):
        yeni = 1 / PropsSI('D', 'P', p, 'H', h0 - 0.5 * (G * vv) ** 2, fluid)
        fark, vv = float(np.max(abs(yeni / vv - 1))), yeni
        if fark < 1e-7:
            break
    d = -np.diff(p) * 0.5 * (1 / vv[1:] + 1 / vv[:-1])
    fl = np.concatenate([[0.0], np.cumsum(2 * d / G ** 2)]) - 2 * np.log(
        vv / vv[0])
    j = int(np.nanargmax(fl))
    return float(fl[j]), float(p[j])


def hem_tube_flux(p1, p2, fluid='N2O', *, T1=None, quality=None, l_over_d=0.0,
                  friction_factor=0.0):
    """Delik boyunun etkisi: izentropik giriş + sürtünmeli homojen denge boru.

    Aynı giriş hâlinde uzun delik daha az geçirir. Yeni katsayı YOKTUR; f
    dışarıdan (pürüzsüz boru, sıvı Reynolds'u) gelir. ``l_over_d = 0`` HEM'dir.
    Giriş iki fazlıysa ``quality`` verilir.
    """
    from scipy.optimize import brentq
    from CoolProp.CoolProp import PropsSI
    if (T1 is None) == (quality is None):
        raise ValueError('give exactly one of T1 or quality')
    if l_over_d < 0 or friction_factor < 0 or not p1 > p2 > 0:
        raise ValueError('need p1 > p2 > 0 and non-negative L/d and friction')
    if quality is not None:
        gir = ('P', p1, 'Q', quality)
    else:
        ps = PropsSI('P', 'T', T1, 'Q', 0, fluid)
        if p1 < ps * (1 - _SAT_TOL):
            raise ValueError('upstream state is not liquid (p1 below '
                             'saturation)')
        gir = (('T', T1, 'Q', 0) if p1 <= ps * (1 + _SAT_TOL)
               else ('T', T1, 'P', p1))
    s0, h0 = PropsSI('S', *gir, fluid), PropsSI('H', *gir, fluid)
    pg = np.linspace(p1 * (1 - 1e-6), p2, 400)
    r = PropsSI('D', 'P', pg, 'S', np.full(400, s0), fluid)
    h = PropsSI('H', 'P', pg, 'S', np.full(400, s0), fluid)
    G = np.where(np.isfinite(r * h), r * np.sqrt(2 * np.maximum(h0 - h, 0)), 0)
    i = int(np.argmax(G))
    Gm, hedef = float(G[i]), friction_factor * l_over_d
    if hedef < 1e-9:
        return {'G': Gm, 'exit_pressure': float(pg[i]), 'fl_over_d': 0.0,
                'choked': i < 399, 'G_no_friction': Gm}
    f = lambda g: _tube_capacity(g, h0, s0, p1, p2, fluid)[0] - hedef
    g = brentq(f, 0.2 * Gm, Gm * (1 - 1e-6), xtol=5e-4 * Gm, rtol=1e-4)
    pe = _tube_capacity(g, h0, s0, p1, p2, fluid)[1]
    return {'G': float(g), 'exit_pressure': pe, 'fl_over_d': hedef,
            'choked': pe > p2 * (1 + 1e-6), 'G_no_friction': Gm}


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


#: Kesilmiş Dyer akısının sınandığı delik boyu (Waxman, L/d 12,3) ve HEM'in
#: tuttuğu en kısa delik (Palacz, L/d 2,7). Altında ölçüm okunmadı.
EQUILIBRIUM_LD = 2.7


def flashing_injector_flux(p1, p2, fluid='N2O', *, T1=None, quality=None,
                           l_over_d=None, friction_factor=0.0):
    """Buharlaşan delik için seçilmiş akı ve sınırları [kg/m²s] (C_d = 1).

    Model seçimi (ölçümle, bkz. docs/.../V310/besleme-kanal):

    * sıvı giriş, aşırı soğutulmuş: ``two_phase_flux()['G']`` (boğulma
      basıncında kesilmiş Dyer): 9 N₂O noktasında ort. %3,6; ayarda hiç
      görülmeyen 20 CO₂ noktasında (kare, yuvarlak, pahlı giriş) %4,5.
      Çap için ayrı düzeltme gerekmiyor: Nino & Razavi (AIAA 2019-4154, Tablo
      3; PDF okundu) boğulmada kesilen NHNE'nin hatasını 0,79 / 1,5 / 1,93 mm'de
      (L/d 23,3 / 12 / 9,5) %5,2-6,5 / 2,7-3,5 / 1,6 bulur.
    * iki fazlı giriş (``quality`` > 0): ``hem_tube_flux``; girişte buhar
      varken çekirdeklenme gecikmesi yoktur. Doymuş N₂O'da L/d 2,7-20 arasında
      beş nokta %4-9. Dyer doymuş girişte κ = 1 verir ve debiyi %31 YÜKSEK
      gösterir.
    * L/d < 2,7: denge kurulmayabilir. ``G`` tahmindir; gerçek değer ``G_low``
      (HEM) ile ``G_high`` (buharlaşmasız) arasındadır. Debinin FAZLASI oda
      basıncını yükseltir: oda dayanımı ``G_high`` ile denetlenmelidir.
    """
    if quality:
        h = hem_tube_flux(p1, p2, fluid, quality=quality,
                          l_over_d=l_over_d or 0.0,
                          friction_factor=friction_factor)
        from CoolProp.CoolProp import PropsSI
        rho = PropsSI('D', 'P', p1, 'Q', quality, fluid)
        out = {'G': h['G'], 'G_low': h['G'],
               'G_high': math.sqrt(2 * rho * (p1 - p2)),
               'model': 'hem_tube', 'choked': h['choked']}
    else:
        r = two_phase_flux(p1, T1, p2, fluid)
        out = {'G': r['G'], 'G_low': r['G_hem'], 'G_high': r['G_spi'],
               'model': ('single_phase' if r['regime'] == 'single_phase'
                         else 'dyer_capped'), 'choked': r['choked']}
    sorun = []
    if out['model'] != 'single_phase':
        if l_over_d is None:
            sorun.append('hole length not given: equilibrium is assumed, not '
                         'checked')
        elif l_over_d < EQUILIBRIUM_LD:
            sorun.append('L/d below 2.7: no measurement was found; vapour may '
                         'not form inside the hole and the flow can reach '
                         'G_high')
    return {**out, 'status': 'estimate' if sorun else 'evaluated',
            'issues': sorun}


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


# --------------------------------------------------------------------------
# Sıvı motor enjektör devresi: deliklerin akış rejimi
# --------------------------------------------------------------------------
#: Plaka kalınlığı bilinmiyorken taranan delik boyu (L/d). 0 en kötü uçtur:
#: kopma eşiği K_crit orada en büyüktür. Üst uç Cd bağıntısının geçerlik
#: sınırıdır (LICHTAROWICZ_LD).
HOLE_LD_SCAN = (0.0, LICHTAROWICZ_LD[1])
HOLE_STATE_SOURCE = (
    'cavitation number K, flip threshold and discharge coefficient: Nurick '
    '1976 and Lichtarowicz 1965 as given in the ANSYS Fluent 12.0 Theory '
    'Guide, section 15.9.1; short sharp-edged holes: NASA SP-8089 Fig. 15')


def circuit_hole_state(circuit, *, pc_bar, mu, length_known):
    """Tasarlanan enjektör devresinin deliklerinde akış rejimi (nötr denetim).

    ``circuit``: ``design_injector`` devresi (keskin kenarlı sıvı deliği).
    Delik planını DEĞİŞTİRMEZ. Plaka kalınlığı verilmişse
    (``length_known``) rejim o delikte çözülür; verilmemişse hüküm yalnız
    her delik boyunda aynı çıkıyorsa verilir (``status='any_length'``).
    ``mass_flow_ratio``: bu bağıntının debisi / tasarım debisi.
    """
    out = {'status': 'not_evaluated', 'regime': None,
           'source': HOLE_STATE_SOURCE}
    if circuit.get('flow_model') != 'SPI' or circuit.get(
            'orifice_inlet') != 'sharp':
        return dict(out, reason='only sharp-edged single-phase liquid holes '
                                'are covered by these relations')
    dp = float(circuit['delta_p_bar']) * 1e5
    cd = float(circuit['cd'])
    v = float(circuit['velocity_m_s'])
    p2 = float(pc_bar) * 1e5
    pv = float(circuit['vapor_pressure_bar']) * 1e5
    if not (dp > 0 and cd > 0 and v > 0 and p2 > 0):
        return dict(out, reason='pressure drop or velocity is not available')
    if length_known and not (mu and mu > 0):
        length_known = False        # Re bilinmiyor: en kötü uçla sınanır
    if pv >= p2:
        return dict(out, reason='the liquid boils inside the hole at this '
                                'chamber pressure; the single-phase relations '
                                'do not apply')
    d = float(circuit['orifice_d_mm']) * 1e-3
    rho = 2.0 * dp * (cd / v) ** 2          # tasarımın kendi SPI bağıntısı
    v_id = math.sqrt(2.0 * dp / rho)
    # Viskozite yoksa Re → ∞: kopma eşiği ve dolu akış Cd'si en büyük olur.
    re_h = rho * v_id * d / float(mu) if mu and mu > 0 else 1e12
    k = cavitation_number(p2 + dp, p2, pv)
    kisa, uzun = HOLE_LD_SCAN
    if not length_known:
        kc = max(k_critical(kisa, 0.0, re_h), k_critical(uzun, 0.0, re_h))
        # Dolu akışın en büyük Cd'si bu aralıkta: kavitasyon ona göre sınanır
        cd_max = max(full_flow_cd(x, 0.0, re_h)[0]
                     for x in (kisa, 1.0, 2.0, 3.0, uzun))
        dolu = k > kc and C_CT * math.sqrt(k) > cd_max
        out.update(cavitation_number=k, flip_threshold=kc,
                   flip_margin=k / kc - 1.0,
                   reynolds=re_h if mu and mu > 0 else None)
        if dolu:
            return dict(out, status='any_length', regime='full',
                        basis='the hole runs full for every hole length '
                              'between 0 and 10 diameters, so the verdict '
                              'does not need the plate thickness')
        return dict(out, reason='the regime depends on the hole length; '
                                'enter the plate thickness')
    r = evaluate_orifice(d=d, length=float(circuit['l_over_d']) * d,
                         p1=p2 + dp, p2=p2, rho=rho, mu=float(mu), pv=pv)
    return dict(out, status=r['status'], regime=r['regime'],
                cavitation_number=k, flip_threshold=r['k_critical_flip'],
                flip_margin=r['flip_margin'], reynolds=re_h,
                discharge_coefficient=r['cd'],
                mass_flow_ratio=r['cd'] / cd,
                cd_uncertainty=r['cd_uncertainty'], issues=r['issues'],
                basis='regime of the designed hole at its own length')
