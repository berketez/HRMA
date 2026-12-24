"""Katı motorun kasa ve kapak kütlesi: üründen BAĞIMSIZ kapalı hesap.

3.0.x'te ölçülmüş kuru kütle çapaları 3.1.0'da iki onaylı adımla değişti:

* **SAYI 14** (5b2abc22f): kasa kabuğu iç çevre × et ile (``π·d·t·L``)
  tartılıyordu, artık halka kesitiyle (``π·(d + t)·t·L``) tartılır.
* **Karar K5** (kapak): kapak kabuğun %30'u sayılıyordu, artık çizilen ön
  kapağın kendisidir. Motor bunu yayımlıyorsa
  (``end_cap_analysis.closure_type``) hacmi burada yeniden hesaplanır.

Çapalar bu yüzden "eski ölçüm + kapalı form farkı" olarak yazılır: eski sayı
lüle, astar, yalıtım ve ateşleyiciyi kilitlemeyi sürdürür, fark ise yalnız iki
adımın kendisidir. Ürünün verdiği yeni toplam hiçbir yere kopyalanmaz.
"""
import math

import numpy as np

#: 3.0.x çapalarının kurulduğu iki oran (ürünün o günkü modeli; tarihsel).
ESKI_KAPAK_ORANI = 0.30
ATESLEYICI_ORANI = 0.05


def kabuk_ince_kg(d, t, L, rho):
    """3.0.x modeli: iç çevre × et (halkanın t/d kadar eksiği)."""
    return math.pi * d * t * L * rho


def kabuk_halka_kg(d, t, L, rho):
    """Halka kesiti: iki dairenin alan farkı."""
    return math.pi / 4.0 * ((d + 2.0 * t) ** 2 - d ** 2) * L * rho


def elips_kabuk_hacmi(a, t, n=20001):
    """2:1 yarım elipsoidin eşit kalınlıklı kabuğu [m³], sayısal integral.

    ``V = ∫ (t + (k1 + k2)·t²/2 + k1·k2·t³/3) dA`` (paralel yüzey); ``k1``
    meridyen, ``k2`` çevresel eğrilik.
    """
    b, f = 0.5 * a, np.linspace(0.0, 0.5 * math.pi, n)
    s = np.sqrt((a * np.sin(f)) ** 2 + (b * np.cos(f)) ** 2)
    k1, k2 = a * b / s ** 3, b / (a * s)
    y = (t + 0.5 * (k1 + k2) * t ** 2 + k1 * k2 * t ** 3 / 3.0) \
        * 2.0 * math.pi * a * np.cos(f) * s
    h = f[1] - f[0]
    return float(h / 3.0 * (y[0] + y[-1] + 4.0 * y[1:-1:2].sum()
                            + 2.0 * y[2:-1:2].sum()))


def kapak_kg(uc_kapak, d, t_kasa, L, rho):
    """Kapağın kütlesi: motor çizilen tek kapağı yayımlıyorsa hacminden,
    yayımlamıyorsa (K5 öncesi) kabuğun %30'u."""
    tip = (uc_kapak or {}).get('closure_type')
    if tip is None:
        return ESKI_KAPAK_ORANI * kabuk_halka_kg(d, t_kasa, L, rho)
    t = float(uc_kapak['closure_thickness_mm']) / 1000.0
    if tip == 'flat':
        return math.pi / 4.0 * (d + 2.0 * t_kasa) ** 2 * t * rho
    assert tip == 'dished', tip
    return elips_kabuk_hacmi(d / 2.0, t) * rho


def kapak_boyu_m(uc_kapak, d, duz_mm):
    """Ön kapağın eksen boyunca yeri [m]: bombelide 2:1 elipsin derinliği
    (d/4) + et; K5 öncesinde ve düz kapakta düz levhanın eti (``duz_mm``)."""
    if (uc_kapak or {}).get('closure_type') != 'dished':
        return duz_mm / 1000.0
    return d / 4.0 + float(uc_kapak['closure_thickness_mm']) / 1000.0


def capa_farki_kg(d, t, L, rho, uc_kapak=None):
    """3.0.x kuru kütle çapasına eklenecek fark [kg]."""
    eski = (1.0 + ESKI_KAPAK_ORANI) * kabuk_ince_kg(d, t, L, rho)
    yeni = kabuk_halka_kg(d, t, L, rho) + kapak_kg(uc_kapak, d, t, L, rho)
    return (1.0 + ATESLEYICI_ORANI) * (yeni - eski)


def motor_farki_kg(motor):
    """``capa_farki_kg``, motor nesnesinin kasa ölçüleriyle."""
    _malzeme, akma, sf, t = motor._case_design()
    kapak = getattr(motor, '_end_cap_analysis')(akma, sf)
    return capa_farki_kg(
        float(motor._case_inner_diameter()), float(t),
        float(motor._case_inner_length()), float(motor._case_density()),
        kapak)
