"""Rejeneratif cidarın dış kabuğu: yükü ve kalınlığının kontur boyunca kuralı.

YÜK (3.1.0, karar B28-1). Kabuk kanalların arasındaki kaburgalarla astara
bağlıdır. Kanal ortasından geçen kesitin çevresel dengesi::

    t_astar·σ_astar + t_kabuk·σ_kabuk = p_gaz·r_gaz + p_soğutucu·h = N

Soğutucu basıncı kabuğu dışa, astarı içe iter ve kaburgalar bu ikisini
birbirine bağlar; kesitte yalnız kanal derinliği ``h`` boyunca kalır. Kabuk
bu kuvvetin TAMAMINI tek başına taşıyacak biçimde boyutlanır (astarın payı
sayılmaz), üstüne kanal açıklığındaki eğilme eklenir::

    σ_kabuk = N/t·(1 + t/(2·r_iç)) + p_soğutucu·w²/(2·t²)

``1 + t/(2·r_iç)``: iç yüz ortalamadan fazla zorlanır (Lamé halkasının ilk
mertebesi); kalın kabukta 3B bunu gösterdi (14 mm, 205 mm yarıçap: %3,5).
3B elastik sektörle dokuz kesitte sınandı (kabuk/astar oranı 1,5–20): denge
%0,4 içinde, yayımlanan gerilme hiçbirinde 3B'nin zar + eğilme gerilmesinin
altında değil (docs/scofield/raw/OH/V310/bit-sivi-sogutma/kabuk_3b.json).
3.1.0'a kadar kabuk bütün soğutucu basıncını kendi yarıçapında taşır
sayılıyordu (SP-125 s. 109, birbirine BAĞLI OLMAYAN eş merkezli iki kabuk);
F-1'de çıkışta 152 mm. Kaburgalar çekmeyi taşımıyorsa bağ yoktur ve o eski
yük geçerlidir (``land_tension_pa`` ile denetlenir).

KALINLIK. ``thickness_mm``, ``inner_radius_mm`` yarıçapındaki (silindirik
hazne) ettir; hazneden boğaza yarıçapla iner, haznenin yarıçapını aşan
nozulda gaz basıncı düştüğü için 3:1 eğimle tabana iner::

    t(r_iç) = max(t_en az, t_ref · r_iç / r_ref)                 r_iç <= r_ref
    t(r_iç) = max(t_en az, t_ref - (r_iç - r_ref)/3)             r_iç >  r_ref

(ASME BPVC VIII-1 UW-9(c): farklı kalınlıklar en az farkın üç katı boyda bir
geçişle birleşir; boy burada yarıçap artışıyla ölçülür, kontur boyu ondan
uzundur.) ``t_ref`` bu biçimle HER marş istasyonunda gereken eti verecek
kadar büyüktür (``reference_thickness_m``).

``t_en az`` tabandır: imalat tabanı ya da altındaki astarın basınca dayanım
hedefi için gereken levha, büyük olanı (``minimum_thickness_governing``).

Kullanıcının girdiği kalınlık onun sözüdür ve her yerde aynı kalır
(``uniform``). ``thickness_rule`` alanı taşımayan eski kayıt da öyle okunur.
Motor, CAD, kütle ve denetimler kalınlığı yalnız bu modülden alır.
Burkulma (büyük nozulda dış basınç) DEĞERLENDİRİLMEZ; motor bunu adıyla yazar.
"""
from __future__ import annotations

import math

__all__ = ['RULE_LOCAL', 'RULE_UNIFORM', 'RULE_BASIS',
           'EXTENSION_TAPER_RATIO', 'closeout_thickness_mm',
           'LOAD_BONDED', 'LOAD_UNBONDED', 'hoop_load_n_m',
           'closeout_stress_pa', 'required_thickness_m', 'land_tension_pa',
           'reference_thickness_m']

#: Kabuğun yük modeli: kaburgalarla astara bağlı ya da bağsız (eski).
LOAD_BONDED = 'bonded_lands'
LOAD_UNBONDED = 'full_coolant_pressure'

#: Geçiş boyu / kalınlık farkı (ASME BPVC Section VIII Div. 1, UW-9(c)).
#: Kural ikincil kaynaklarda okundu (23 Ara 2026: Eng-Tips yorum başlıkları,
#: Braun Technologies "ASME VIII-1 FAQ"); standardın kendi metni açılmadı:
#: kaynak doğrulanmadı.
EXTENSION_TAPER_RATIO = 3.0

RULE_LOCAL = 'local_radius'
RULE_UNIFORM = 'uniform'
RULE_BASIS = {
    RULE_LOCAL: (
        'the shell is sized at every jacket station; thickness_mm belongs to '
        'the cylindrical chamber (inner_radius_mm). It gets thinner in '
        'proportion to the local radius toward the throat and runs out with '
        'a 3:1 taper where the nozzle is wider than the chamber, because the '
        'gas pressure has dropped there. It is never thinner than '
        'minimum_thickness_mm: the manufacturing minimum or, when that is '
        'larger, the plate the liner under it needs '
        '(minimum_thickness_governing). Where the nozzle continues beyond '
        'the solved jacket, the strength of that extension is not evaluated'),
    RULE_UNIFORM: ('the thickness you entered is kept at every section of '
                   'the jacket'),
}


def hoop_load_n_m(p_gas_pa, r_gas_m, p_coolant_pa, channel_height_m):
    """Kanal ortası kesitinin halka kuvveti N [N/m] (iki kat birlikte)."""
    return p_gas_pa * r_gas_m + p_coolant_pa * channel_height_m


def closeout_stress_pa(t_m, load_n_m, p_coolant_pa, channel_width_m,
                       inner_radius_m):
    """Bağlı kabuğun iç yüz gerilmesi [Pa]: halka + kanal üstü eğilme."""
    return (load_n_m / t_m + load_n_m / (2.0 * inner_radius_m)
            + p_coolant_pa * channel_width_m**2 / (2.0 * t_m**2))


def required_thickness_m(allowable_pa, load_n_m, p_coolant_pa,
                         channel_width_m, inner_radius_m):
    """``closeout_stress_pa`` = izin gerilmesi olan et [m]; tutmuyorsa inf."""
    izin = allowable_pa - load_n_m / (2.0 * inner_radius_m)
    if izin <= 0.0:
        return math.inf
    c = 2.0 * izin * p_coolant_pa * channel_width_m**2
    return (load_n_m + math.sqrt(load_n_m**2 + c)) / (2.0 * izin)


def land_tension_pa(p_coolant_pa, channel_width_m, land_width_m):
    """Kaburganın ve kökünün çekmesi [Pa]: gaz basıncı yokken (ateşlemeden
    önce) kanal üstüne gelen kuvveti kaburgalar tek başına taşır."""
    return p_coolant_pa * channel_width_m / land_width_m


def reference_thickness_m(stations, r_ref_m, floor_m):
    """Her istasyonda ``t(r) >= gereken`` olan en küçük hazne eti [m].

    ``stations``: (kabuk iç yarıçapı [m], o kesitte gereken et [m]) çiftleri.
    """
    t = floor_m
    for r, need in stations:
        if need <= floor_m:
            continue
        t = max(t, need * r_ref_m / r if r <= r_ref_m
                else need + (r - r_ref_m) / EXTENSION_TAPER_RATIO)
    return t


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
