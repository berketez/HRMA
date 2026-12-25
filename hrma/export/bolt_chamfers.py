"""Altıköşe başlı cıvatanın uç ve baş pahı (görünüş; 3.1.0, G5).

* **Uç:** 45°, dişin dibine kadar (ISO 4753 "CH" pahlı uç). Diş dibi çapı
  ``d3 = d − 1,22687·P`` (ISO 724 / ISO 68-1 temel profili).
* **Baş:** tepe yüzünden 30° (ISO 4014 pah açısını 15°–30° verir); tepedeki
  daire anahtar ağzının ``HEAD_TOP_RATIO`` katıdır (yerleşim varsayımı).

Standart metinleri açılmadı: kaynak doğrulanmadı. Kütle ve ön yük hesabı anma
gövdesiyle sürer (diş de çizilmez); pah yalnız katıda vardır ve hacmi kapalı
formdan bilinir (``removed_volume_mm3``), katı denetimi onu düşer.
"""

import math

__all__ = ['HEAD_TOP_RATIO', 'chamfer', 'envelope_profile',
           'removed_volume_mm3']

#: Tepe dairesinin çapı / anahtar ağzı (varsayım; gerçek başta 0,9–1,0).
HEAD_TOP_RATIO = 0.95
HEAD_ANGLE_DEG = 30.0
#: ISO metrik temel profil: d − d3 = 1,22687·P.
THREAD_ROOT_FACTOR = 1.22687


def chamfer(std):
    """``{'tip_mm', 'root_radius_mm', 'top_radius_mm'}``; tabloda olmayan
    diş boyunda ya da çok kısa gövdede ``None``."""
    from hrma.data.fastener_tables import THREAD_PITCH_MM
    d = std['d_mm']
    P = THREAD_PITCH_MM.get(f'M{d:g}')
    if P is None:
        return None
    c = THREAD_ROOT_FACTOR * P / 2.0
    if c >= 0.5 * std['length_mm'] or c >= d / 2.0:
        return None
    return {'tip_mm': c, 'root_radius_mm': d / 2.0 - c,
            'top_radius_mm': HEAD_TOP_RATIO * std['across_flats_mm'] / 2.0}


def envelope_profile(std, p):
    """Cıvatayı kapsayan dönel zarfın (s, r) profili; s = 0 baş altı, + gövde
    yönü. Zarfla kesişim iki pahı birden verir."""
    k, L, d = std['head_height_mm'], std['length_mm'], std['d_mm']
    R = 1.2 * std['across_flats_mm'] / math.sqrt(3.0)
    a = math.tan(math.radians(HEAD_ANGLE_DEG))
    pay = 1.0                           # koni silindiri keserek sürer
    return [(-k, 0.0), (-k, p['top_radius_mm']),
            (-k + (R - p['top_radius_mm']) * a, R),
            (L - p['tip_mm'] - pay, R),
            (L - p['tip_mm'] - pay, d / 2.0 + pay),
            (L, p['root_radius_mm']), (L, 0.0)]


def removed_volume_mm3(std):
    """İki pahın aldığı hacim (kapalı form), cıvata başına."""
    p = chamfer(std)
    if p is None:
        return 0.0
    r, r3, c = std['d_mm'] / 2.0, p['root_radius_mm'], p['tip_mm']
    uc = math.pi * c * (r * r - (r * r + r * r3 + r3 * r3) / 3.0)
    # Baş: V = 6 tanθ ∫_{-30°}^{30°} ∫_{r_t}^{a/cosφ} (r − r_t) r dr dφ
    a, t = std['across_flats_mm'] / 2.0, p['top_radius_mm']
    f = math.pi / 6.0
    sec, tan = 1.0 / math.cos(f), math.tan(f)
    i3 = sec * tan + math.log(sec + tan)            # ∫ sec³ (−f..f)
    bas = 6.0 * math.tan(math.radians(HEAD_ANGLE_DEG)) * (
        a ** 3 / 3.0 * i3 - t * a * a / 2.0 * 2.0 * tan
        + t ** 3 / 6.0 * 2.0 * f)
    return uc + bas
