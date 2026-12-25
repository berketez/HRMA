# -*- coding: utf-8 -*-
"""Miktar-mesafe (QD) tablosu: DESR 6055.09, kütlesel patlama (HD 1.1).

Birincil kaynak: DESR 6055.09, Edition 1, Change 1 (23 Şubat 2024). Denklemler
belgenin METRİK dipnotlarından aynen alınmıştır (Q: kg, D: m); ayak/pound
karşılıkları ``tests/test_v310_yg_y4_mesafe.py`` içinde ikinci yol olarak durur.

* Parça ve moloz mesafesi (HFD): Tablo V3.E3.T2 "Open" sütunu, EQN V3.E3.T2-3
  ve -4; 204,1 kg üstünde 381 m (Tablo V3.E3.T2 son satırı, V3.E3.1.2.1.1.2.1).
* Patlama: Tablo V3.E3.T1 dipnot d, EQN V3.E3.T1-32, -33, -34 (K40..K50).
* Yerleşik bina = ikisinin büyüğü. V1.E7.1.1.3: "QD is determined by the effect
  requiring the greatest distance."
* Kamu yolu = yerleşik binanın %60'ı (Tablo V3.E3.T1 dipnot e, T2 dipnot b).
* Uzaktan kumanda eden personel K24 (V3.E3.1.1.3, V1.E9.3.1.3; en az 88 ft).
* Siperi olmayan patlayıcı tesisi K18 (Tablo V3.E3.T4 dipnot b, EQN V3.E3.T4-7).
* Siperi olmayan yer üstü depolar arası K11 (Tablo V3.E3.T6; metrik V3.E3.T8).

3.1.0'a kadar beş mesafe de yalnız K·W^(1/3) ile bulunuyor, parça mesafesi hiç
sayılmıyordu: 12 kg APCP için yerleşik bina 30 m yayımlanıyordu.
"""
import math

#: HD 1.1 "Open" sütunu: HFD = a + b·ln(Q). EQN V3.E3.T2-3 (Q < 45,4 kg).
HFD_LOW_INTERCEPT_M = 107.87
HFD_LOW_SLOPE_M = 24.14
HFD_MINIMUM_M = 71.9
HFD_MINIMUM_KG = 0.23        # Tablo V3.E3.T2 ilk satırı: <= 0,23 kg -> 71,9 m
#: EQN V3.E3.T2-4 (45,4 <= Q <= 204,1 kg).
HFD_HIGH_INTERCEPT_M = -251.87
HFD_HIGH_SLOPE_M = 118.56
HFD_SPLIT_KG = 45.4
HFD_LOG_LIMIT_KG = 204.1
#: Tablo V3.E3.T2 "> 204,1 kg" satırı (1250 ft).
HFD_ABOVE_LIMIT_M = 381.0

#: Patlama, yerleşik bina: EQN V3.E3.T1-32, -33, -34.
IBD_BLAST_K40 = 15.87
IBD_BLAST_MID_COEFF = 1.1640
IBD_BLAST_MID_EXPONENT = 0.577
IBD_BLAST_K50 = 19.84
IBD_BLAST_MID_FROM_KG = 45359.0
IBD_BLAST_MID_TO_KG = 113398.0

#: Kamu yolu / yerleşik bina oranı (Tablo V3.E3.T1 dipnot e).
PTRD_FRACTION = 0.60

#: Metrik K katsayıları [m/kg^(1/3)]: K24, K18, K11.
K24_REMOTE_PERSONNEL = 9.52
K18_INTRALINE = 7.14
K11_MAGAZINE = 4.36

#: HRMA'nın kendi en küçük mesafesi (standart değeri DEĞİL). Personelde standardın
#: en küçüğü 88 ft = 26,8 m (V1.E9.3.1.3); tesis içinde tablo 22,7 kg ve 20,2 m'den
#: başlar (Tablo V3.E3.T4). 30 m ikisinin de üstünde kalır.
HRMA_FLOOR_M = 30.0

#: Tablo V5.E4.T5 dipnot d: bu TNT eşdeğerine kadar sıvı iticide mesafeyi yetkili
#: birim tek tek belirler.
LIQUID_AUTHORITY_LIMIT_KG = 45.4

GOVERNED_BY_FRAGMENT = 'fragment'
GOVERNED_BY_BLAST = 'blast'
GOVERNED_BY_FLOOR = 'minimum'

#: Kendisi patlayıcı olan (Sınıf 1) barut sınıfları. V1.E7.2.2.1 burada itici
#: kütlesinin TAMAMINI saydırır.
SOLID_EXPLOSIVE_CLASSES = ('composite', 'double_base', 'composite_db',
                           'solid_monoprop')

_FLOOR_NOTE = " 30 m is HRMA's own minimum."

QD_BASIS = {
    'inhabited_building': (
        'The larger of the fragment distance for a motor in the open and the '
        'blast distance sets the inhabited building distance (DESR 6055.09 Tables'
        ' V3.E3.T1 and V3.E3.T2). Single fragments can fly farther than this.'),
    'public_traffic_route': (
        '60 % of the inhabited building distance for a public road (DESR 6055.09 '
        'Table V3.E3.T1, note e). A road with 10,000 or more passengers a day '
        'takes the full distance.'),
    'personnel_facility': (
        'K24 protects a remote operator from blast and heat only; shielding '
        'against fragments is also needed (DESR 6055.09 V1.E9.3.1).' + _FLOOR_NOTE),
    'explosives_facility': (
        'K18, blast only, for an explosives facility without a barricade (DESR '
        '6055.09 Table V3.E3.T4).' + _FLOOR_NOTE),
    'ammunition_storage': (
        'K11 keeps one above-ground magazine from setting off the next when there'
        ' is no barricade (DESR 6055.09 Table V3.E3.T6). It does not protect '
        'people.' + _FLOOR_NOTE),
}
#: Tablo V5.E4.T5 dipnot e: sıvı iticide tesis içinden (K18) kısa mesafe verilmez.
LIQUID_MAGAZINE_BASIS = (
    'K18 is used near liquid propellants because DESR 6055.09 gives no '
    'shorter distance for them (Table V5.E4.T5, note e). It does not protect '
    'people.' + _FLOOR_NOTE)

SOLID_WEIGHT_BASIS = (
    'The full propellant mass. For HD 1.1 the standard counts all of the propellant; '
    'a lower TNT equivalent needs an approved test result (DESR 6055.09 V1.E7.2).')
LIQUID_WEIGHT_BASIS = (
    'The TNT equivalent, as the standard does for liquid propellants (DESR 6055.09 '
    'V5.E4.6.2).')
LIQUID_AUTHORITY_NOTE = (
    ' Up to 45.4 kg of TNT equivalent the responsible authority sets the distance '
    'case by case, so use these values as a guide.')

SOLID_CLASSIFICATION = (
    'The hazard division is assigned by test (TB 700-2 and the UN procedure), not by '
    'quantity. HRMA sizes the distances as for HD 1.1, mass explosion. If your motor '
    'has an assigned division, use the table for that division.')
LIQUID_CLASSIFICATION = (
    'HRMA assigns no hazard division to liquid propellants. The distances are sized '
    'as for HD 1.1, mass explosion, from the TNT equivalent.')

NO_WEIGHT_REASON = (
    'No distance: the explosive weight is not a finite, non-negative number.')


def is_solid_explosive(class_key) -> bool:
    """Sınıf 1 barut mu (kütlenin tamamı patlayıcı ağırlığı sayılır)?"""
    return class_key in SOLID_EXPLOSIVE_CLASSES


def hazardous_fragment_distance_m(weight_kg: float) -> float:
    """Tehlikeli parça mesafesi HFD [m]; açıkta duran, parça üreten HD 1.1."""
    if weight_kg > HFD_LOG_LIMIT_KG:
        return HFD_ABOVE_LIMIT_M
    if weight_kg >= HFD_SPLIT_KG:
        return HFD_HIGH_INTERCEPT_M + HFD_HIGH_SLOPE_M * math.log(weight_kg)
    if weight_kg <= HFD_MINIMUM_KG:
        return HFD_MINIMUM_M
    return HFD_LOW_INTERCEPT_M + HFD_LOW_SLOPE_M * math.log(weight_kg)


def inhabited_building_blast_distance_m(weight_kg: float) -> float:
    """Yerleşik bina patlama mesafesi [m] (K40; 45.359 kg üstünde K50'ye çıkar).

    Belgenin yuvarlanmış katsayıları 113.398 kg'da 0,1 m geri düşer (960,4 ->
    960,3 m); ağırlık artarken mesafe kısalmasın diye büyüğü alınır.
    """
    if weight_kg <= IBD_BLAST_MID_FROM_KG:
        return IBD_BLAST_K40 * math.cbrt(weight_kg)
    mid = (IBD_BLAST_MID_COEFF
           * min(weight_kg, IBD_BLAST_MID_TO_KG) ** IBD_BLAST_MID_EXPONENT)
    if weight_kg <= IBD_BLAST_MID_TO_KG:
        return mid
    return max(mid, IBD_BLAST_K50 * math.cbrt(weight_kg))


def qd_explosive_weight(propellant_mass_kg: float, tnt_equivalent_kg: float,
                        class_key) -> dict:
    """Mesafe tablosuna girilen patlayıcı ağırlığı (NEWQD) ve dayanağı.

    Katı barutta V1.E7.2.2.1 "For HD 1.1, NEWQD equals the NEW" der; V1.E7.2.1
    eşdeğerlik indirimini yalnız onaylı değerle açar, V5.E3.1.3.2 parça mesafesinde
    TNT düzeltmesini yasaklar. HRMA'nın 0,42 gibi katsayıları onaylı değildir:
    kütlenin tamamı girer (eşdeğer büyükse o). Sıvı ve hibritte belge eşdeğer
    patlayıcı ağırlığını girer (V5.E4.6.2, Tablo V5.E4.T5).
    """
    if is_solid_explosive(class_key):
        return {'weight_kg': max(propellant_mass_kg, tnt_equivalent_kg),
                'basis': SOLID_WEIGHT_BASIS}
    basis = LIQUID_WEIGHT_BASIS
    if tnt_equivalent_kg <= LIQUID_AUTHORITY_LIMIT_KG:
        basis += LIQUID_AUTHORITY_NOTE
    return {'weight_kg': tnt_equivalent_kg, 'basis': basis}


def _floored(k_factor: float, weight_kg: float, basis: str) -> dict:
    blast = k_factor * math.cbrt(weight_kg)
    return {'distance_m': max(HRMA_FLOOR_M, blast),
            'governed_by': (GOVERNED_BY_BLAST if blast >= HRMA_FLOOR_M
                            else GOVERNED_BY_FLOOR),
            'blast_distance_m': blast, 'k_factor': k_factor, 'basis': basis}


def quantity_distances(weight_kg: float, liquid: bool = False) -> dict:
    """Beş komşu için en küçük mesafe [m], yöneten kural ve dayanak.

    ``weight_kg``: patlayıcı ağırlığı (:func:`qd_explosive_weight`). Sonlu ve
    negatif olmayan sayı değilse mesafe yayımlanmaz, neden yazılır.
    """
    if not (isinstance(weight_kg, (int, float)) and math.isfinite(weight_kg)
            and weight_kg >= 0.0):
        return {site: {'distance_m': None, 'basis': NO_WEIGHT_REASON}
                for site in QD_BASIS}
    fragment = hazardous_fragment_distance_m(weight_kg)
    blast = inhabited_building_blast_distance_m(weight_kg)
    governed = GOVERNED_BY_BLAST if blast > fragment else GOVERNED_BY_FRAGMENT
    # K katsayısı tek yerden: bütün bölgelerde patlama mesafesi / Q^(1/3).
    k_blast = blast / math.cbrt(weight_kg) if weight_kg > 0.0 else IBD_BLAST_K40

    def _public(share, site):
        return {'distance_m': share * max(fragment, blast),
                'governed_by': governed, 'fragment_distance_m': share * fragment,
                'blast_distance_m': share * blast, 'k_factor': share * k_blast,
                'basis': QD_BASIS[site]}

    intraline = _floored(K18_INTRALINE, weight_kg, QD_BASIS['explosives_facility'])
    return {
        'inhabited_building': _public(1.0, 'inhabited_building'),
        'public_traffic_route': _public(PTRD_FRACTION, 'public_traffic_route'),
        'personnel_facility': _floored(K24_REMOTE_PERSONNEL, weight_kg,
                                       QD_BASIS['personnel_facility']),
        'explosives_facility': intraline,
        'ammunition_storage': (
            dict(intraline, basis=LIQUID_MAGAZINE_BASIS) if liquid
            else _floored(K11_MAGAZINE, weight_kg, QD_BASIS['ammunition_storage'])),
    }
