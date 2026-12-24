"""Rejeneratif cidarın dış kabuğu: kalınlığın kontur boyunca kuralı — TEK tanım.

HRMA kabuğu, soğutucu basıncının en büyük ceket yarıçapındaki çember
gerilmesine göre boyutlar. Aynı gerilmeyi taşımak için gereken et yarıçapla
doğru orantılıdır (SP-125 s. 109: dış kabuk yalnız soğutucu basıncının çember
gerilmesini taşır; σ = p·(r_iç + t)/t yalnız t/r_iç'e bağlıdır). Bu yüzden
kabuk hazneye ve boğaza doğru yarıçapla incelir::

    t(r_iç) = max(t_en az, t_max · r_iç / r_iç,max)

``r_iç,max`` soğutma ceketinin çözüldüğü en büyük yarıçaptır. Metan ve LH2
marşı ceketi ε = 6'da bitirir; ötesindeki nozul uzantısında soğutucu basıncı
yoktur, kabuk ``t_max``tan ``extension_thickness_mm``ye (imalat tabanı) 3:1
eğimle iner (ASME BPVC VIII-1 UW-9(c): farklı kalınlıklar en az farkın üç
katı boyda bir geçişle birleşir; boy burada yarıçap artışıyla ölçülür, kontur
boyu ondan uzundur). Uzantının sıcaklığı çözülmez, dayanımı değerlendirilmez.

``t_en az`` tabandır: imalat tabanı ya da altındaki astarın basınca dayanım
hedefi için gereken levha, büyük olanı (``minimum_thickness_governing``).
Taban devrede değilken her kesitte emniyet katsayısı en büyük yarıçaptakine
EŞİT, tabanda ondan büyüktür. 3.1.0'a kadar
``t_max`` her kesite taşınıyordu (karar K13; LE-7 itki odası 1813 kg ⟷
yayımlanan 708 kg).

Kullanıcının girdiği kalınlık onun sözüdür ve her yerde aynı kalır
(``uniform``). ``thickness_rule`` alanı taşımayan eski kayıt da öyle okunur.
Motor, CAD, kütle ve denetimler kalınlığı yalnız bu işlevden alır.
"""
from __future__ import annotations

__all__ = ['RULE_LOCAL', 'RULE_UNIFORM', 'RULE_BASIS',
           'EXTENSION_TAPER_RATIO', 'closeout_thickness_mm']

#: Geçiş boyu / kalınlık farkı (ASME BPVC Section VIII Div. 1, UW-9(c)).
#: Kural ikincil kaynaklarda okundu (23 Ara 2026: Eng-Tips yorum başlıkları,
#: Braun Technologies "ASME VIII-1 FAQ"); standardın kendi metni açılmadı:
#: kaynak doğrulanmadı.
EXTENSION_TAPER_RATIO = 3.0

RULE_LOCAL = 'local_radius'
RULE_UNIFORM = 'uniform'
RULE_BASIS = {
    RULE_LOCAL: (
        'the shell is sized at the largest jacket radius and gets thinner in '
        'proportion to the local radius, so every section carries the same '
        'hoop stress; it is never thinner than minimum_thickness_mm: the '
        'manufacturing minimum or, when that is larger, the plate the liner '
        'under it needs (minimum_thickness_governing). A nozzle that continues beyond the solved '
        'jacket carries no coolant pressure there: the shell runs out to '
        'that minimum with a 3:1 taper, and the strength of that extension '
        'is not evaluated'),
    RULE_UNIFORM: ('the thickness you entered is kept at every section of '
                   'the jacket'),
}


def closeout_thickness_mm(layer, inner_radius_mm):
    """Kabuğun, iç yarıçapı ``inner_radius_mm`` olan kesitteki eti [mm].

    ``layer``: motorun yayımladığı kabuk kaydı (``wall_layers[closeout]``).
    Kural ``local_radius`` ama taban ya da en büyük yarıçap okunamıyorsa
    ``ValueError``: tek kalınlığa sessiz dönüş yok.
    """
    t = float(layer['thickness_mm'])
    if layer.get('thickness_rule') != RULE_LOCAL:
        return t
    try:
        taban = float(layer['minimum_thickness_mm'])
        r_max = float(layer['inner_radius_mm'])
    except (KeyError, TypeError, ValueError):
        raise ValueError(
            'closeout_thickness_rule_incomplete: wall_layers[closeout] '
            'publishes thickness_rule = local_radius without '
            'minimum_thickness_mm and inner_radius_mm') from None
    if not (r_max > 0.0 and taban > 0.0):
        raise ValueError('closeout_thickness_rule_incomplete: '
                         'minimum_thickness_mm and inner_radius_mm must be '
                         'positive')
    r = float(inner_radius_mm)
    if r > r_max:
        return max(min(t, taban), t - (r - r_max) / EXTENSION_TAPER_RATIO)
    return min(t, max(taban, t * r / r_max))
