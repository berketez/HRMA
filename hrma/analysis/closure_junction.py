"""Bombeli kapak (2:1 elipsoidal) ile silindirik kasanın kavşağındaki yerel
gerilme ve hangi sınırla karşılaştırılacağı (B29, karar 2).

Neden gerilme vardır: basınç altında kasa ağzı genişler, 2:1 elipsoidal
kapağın ağzı ise daralır (ekvatorda çevresel gerilme −p·R/t). İki kenar
birlikte kalmak zorunda olduğu için bir kesme ve moment doğar.

Model: iki uzun ince kabuk (elastik temelli kiriş; Timoshenko &
Woinowsky-Krieger, *Theory of Plates and Shells*, 2. baskı, basınçlı kapta
süreksizlik gerilmeleri; Geckeler yaklaşımıyla kapağın ağzı da aynı
denklemle), kalınlıkları ayrı olabilir, iç yüzler aynı hizadadır (orta yüzey
kaçıklığı momenti N·(R₁ − R₂) sayılır). Eşit kalınlıkta kapalı form:
Q₀ = p/(2β), kasadaki en büyük eksenel gerilme 1,085·p·R/t (bekçide elle).

Doğruluk: eksenel simetrik sonlu elemana (CalculiX CAX8, iki kalınlık; kanıt
``docs/scofield/raw/OH/V310/{sayi-kati/k5_fea.json,
sayi-kutle-hk/olcum/2_kavsak_sonlu_eleman_2mm.json}``) göre yüzey gerilmesi
%5–8 BÜYÜK (150,4 ⟷ 139,5 ve 131,5 ⟷ 124,9 MPa): güvenli yan.

SINIFLANDIRMA (ASME BPVC VIII-2, Bölüm 5, gerilme sınıflandırma çizelgesi
5.6: bombeli kapakta kabukla birleşim, iç basınç → zar bileşeni ``P_L``
(yerel birincil), eğilme bileşeni ``Q`` (ikincil)):

* yerel zar gerilmesi:        P_L       <= 1,5 S
* yerel zar + kavşak eğilmesi: P_L + Q  <= S_PS = 3 S

Süreksizlik eğilmesi kendi kendini sınırlar: malzeme akınca iki kenar
uyuşur ve gerilme artmaz; tek yüklemede kırılma nedeni değildir. Bu yüzden
kasanın çember gerilmesi için konan emniyet hedefiyle (akma / SF)
KARŞILAŞTIRILMAZ. ``S = min(sigma_u/3, sigma_y/1,5)`` deponun tek
tanımındandır (``structural_analysis``). Kod sayfaları okunmadı: kaynak
doğrulanmadı.
"""

import math
from typing import Any, Dict

import numpy as np

from hrma.analysis.structural_analysis import (ASME_SHAKEDOWN_MULTIPLIER,
                                               ASME_SM_UTS_DIVISOR,
                                               ASME_SM_YIELD_DIVISOR)

__all__ = ['head_junction_stress', 'junction_verdict']

BASIS = (
    'closed-form discontinuity stress at the junction of the dished closure '
    'and the case tube: two long thin shells with the same edge radius and '
    'slope, inner faces flush (Timoshenko & Woinowsky-Krieger, Theory of '
    'Plates and Shells). The bending part is a SECONDARY stress (ASME BPVC '
    'VIII-2 Part 5, Table 5.6: head-to-shell junction, membrane P_L, bending '
    'Q): it is self-limiting, so it is compared with 3 S and not with the '
    'design safety factor of the wall. S = min(ultimate/3, yield/1.5). The '
    'code pages were not read (source not verified)')
#: Yerel zar gerilmesinin sınırı, S cinsinden (VIII-2, 5.2.2.4).
ASME_PL_MULTIPLIER = 1.5
_SAMPLES = 4001


def head_junction_stress(pressure_mpa: float, bore_radius_mm: float,
                         head_mm: float, case_mm: float, poisson: float,
                         axis_ratio: float = 2.0) -> Dict[str, float]:
    """Kavşakta en büyük gerilmeler [MPa]; elastiklik modülü sadeleşir.

    ``axis_ratio`` = a/b (2:1 kapakta 2). Döner: ``local_membrane_mpa``
    (von Mises, zar), ``surface_mpa`` (von Mises, zar + eğilme),
    ``surface_side`` (``'case'`` | ``'head'``), ``bending_mpa``,
    ``distance_mm``.
    """
    p, a, nu = float(pressure_mpa), float(bore_radius_mm), float(poisson)
    t = np.array([float(case_mm), float(head_mm)])
    if not (p > 0.0 and a > 0.0 and (t > 0.0).all() and 0.0 < nu < 0.5):
        raise ValueError('pressure, radius and thicknesses must be positive')
    R = a + t / 2.0
    n_ax = p * a * a / (2.0 * R)                    # eksenel kuvvet [N/mm]
    D = t ** 3 / (12.0 * (1.0 - nu * nu))           # / E
    beta = (3.0 * (1.0 - nu * nu)) ** 0.25 / np.sqrt(R * t)
    s_ax = n_ax / t
    s_hoop = np.array([p * a / t[0],
                       p * R[1] / t[1] * (1.0 - axis_ratio ** 2 / 2.0)])
    w_p = R * (s_hoop - nu * s_ax)                  # x E
    b1, b2 = beta
    # w_i(s) = w_p + e^{-βs}(A cos βs + B sin βs); bilinmeyen A1 B1 A2 B2.
    M = np.array([
        [1.0, 0.0, -1.0, 0.0],                      # aynı yarıçap
        [-b1, b1, -b2, b2],                         # w1' = -w2' (eğim)
        [0.0, 2 * D[0] * b1 ** 2, 0.0, -2 * D[1] * b2 ** 2],  # moment
        [D[0] * b1 ** 3, D[0] * b1 ** 3, D[1] * b2 ** 3, D[1] * b2 ** 3]])
    # M1 + N R1 = M2 + N R2; M = -D w'' = 2 D β² B (dışı çeken artı).
    n0 = p * a / 2.0
    A1, B1, A2, B2 = np.linalg.solve(M, np.array([
        w_p[1] - w_p[0], 0.0, n0 * (R[1] - R[0]), 0.0]))
    best: Dict[str, Any] = {}
    zar_en = 0.0
    for i, (A, B, ad) in enumerate(((A1, B1, 'case'), (A2, B2, 'head'))):
        s = np.linspace(0.0, 2.0 * math.pi / beta[i], _SAMPLES)
        e, c, sn = np.exp(-beta[i] * s), np.cos(beta[i] * s), \
            np.sin(beta[i] * s)
        w = e * (A * c + B * sn)                    # kenar etkisi
        egil = 6.0 / t[i] ** 2 * 2.0 * D[i] * beta[i] ** 2 * e * (
            B * c - A * sn)
        eks = s_ax[i]
        # Kubbede ağızdaki zar gerilmesi (çevresel −p·R/t) bütün kenar
        # bölgesinde sabit sayılır: gerçekte kutba doğru söner, yani üst sınır.
        hoop = s_hoop[i] + w / R[i]
        zar = np.sqrt(hoop ** 2 - hoop * eks + eks ** 2)
        zar_en = max(zar_en, float(zar.max()))
        for yon in (1.0, -1.0):
            x, y = eks + yon * egil, hoop + yon * nu * egil
            vm = np.sqrt(x ** 2 - x * y + y ** 2)
            k = int(np.argmax(vm))
            if not best or vm[k] > best['surface_mpa']:
                best = {'surface_mpa': float(vm[k]), 'surface_side': ad,
                        'surface_face': 'outer' if yon > 0 else 'inner',
                        'bending_mpa': float(abs(egil[k])),
                        'distance_mm': float(s[k])}
    return dict(best, local_membrane_mpa=zar_en)


def junction_verdict(pressure_mpa: float, bore_radius_mm: float,
                     head_mm: float, case_mm: float, poisson: float,
                     yield_mpa: float, ultimate_mpa: float) -> Dict[str, Any]:
    """Kavşak gerilmesi, sınıfı ve sınırı. ``ok``: iki sınır da sağlanıyor."""
    g = head_junction_stress(pressure_mpa, bore_radius_mm, head_mm, case_mm,
                             poisson)
    s = min(float(ultimate_mpa) / ASME_SM_UTS_DIVISOR,
            float(yield_mpa) / ASME_SM_YIELD_DIVISOR)
    pl, pq = ASME_PL_MULTIPLIER * s, ASME_SHAKEDOWN_MULTIPLIER * s
    return dict(g, status='ok', allowable_s_mpa=s,
                local_membrane_limit_mpa=pl, secondary_limit_mpa=pq,
                local_membrane_ratio=g['local_membrane_mpa'] / pl,
                secondary_ratio=g['surface_mpa'] / pq,
                stress_class='secondary (P_L + Q)',
                ok=bool(g['local_membrane_mpa'] <= pl
                        and g['surface_mpa'] <= pq), basis=BASIS)
