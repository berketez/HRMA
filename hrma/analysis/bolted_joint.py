"""Cıvatalı bağlantı (flanş/kapak) analizi — Shigley yöntemi (Dalga 3).

Basınçlı kap kapak/flanş cıvatalarının ön-yük, tork, yük paylaşımı,
ayrılma (separation) ve emniyet faktörü hesabı. Tüm formüller literatür
referanslıdır:

  Ön-yük        : F_i = 0.75·F_p (yeniden kullanılabilir bağlantı) veya
                  0.90·F_p (kalıcı bağlantı), F_p = A_t·S_p
                  → Shigley's Mechanical Engineering Design, 10th ed.,
                    Sec. 8-7, Eq. (8-31)/(8-32).
  Tork          : T = K·F_i·d, K = 0.20 (kuru) / 0.15 (yağlı)
                  → Shigley Eq. (8-27); K değerleri yaygın "nut factor"
                    pratiği (Machinery's Handbook; NASA-STD-5020 sınıfı
                    uygulama; Shigley Table 8-15 bandı 0.09–0.30 içinde).
                    Tork-kontrollü sıkmada ön-yük saçılımı ±%25 raporlanır
                    (Shigley Sec. 8-8 / NASA-STD-5020 tipik değeri).
  Rijitlikler   : k_b = A_t·E_b/l (tam diş gövde varsayımı, basit model);
                  k_m = E_m·d·A·exp(B·d/l)
                  → Wileman, Choudury, Green (1991), Shigley Eq. (8-23),
                    Table 8-8 (çelik: A=0.78715, B=0.62873;
                    alüminyum: A=0.79670, B=0.63816).
  Yük paylaşımı : C = k_b/(k_b + k_m); F_b = F_i + C·P, F_m = F_i − (1−C)·P
                  → Shigley Eq. (8-24)…(8-26).
  Emniyetler    : proof SF n_p = S_p·A_t/F_b            (Eq. 8-28)
                  aşırı-yük faktörü n_L = (S_p·A_t − F_i)/(C·P)  (Eq. 8-29)
                  ayrılma faktörü n_0 = F_i/(P·(1−C))    (Eq. 8-30)
                  YÖNETEN değerler ön-yük saçılımının UÇLARINDA hesaplanır
                  (F031, 2026-07-25): akma/proof için F_i_max = 1.25·F_i,
                  ayrılma için F_i_min = 0.75·F_i.
                  → NASA-STD-5020A "Requirements for Threaded Fastening
                    Systems in Spaceflight Hardware" Sec. 6.2;
                    Shigley 10th ed. Sec. 8-8.
  Diş alanları  : ISO 898-1:2013 Table A.1 (= Shigley Table 8-1, kaba diş).
  Sınıf dayanımı: ISO 898-1:2013 Table 3 (8.8/10.9/12.9);
                  A2-70 → ISO 3506-1 (R_m ≥ 700, R_p0.2 ≥ 450 MPa).
  Sıcak cıvata  : ``temperature_k`` verilirse S_p, S_y, S_u o sıcaklığa
                  indirilir (``bolt_strength_factors``): karbon çeliği
                  ISO 898-1:1999 Tablo A.1 (300 °C'de biter), üstünde
                  Inconel 718 cıvata (``IN718``). Verilmezse sayı aynıdır.

Malzeme (E modülü) verisi merkezi hrma/data/materials_db.py'den alınır
(parametre tutarlılığı kuralı) — yerel malzeme tablosu YOKTUR; bu modül
yalnız cıvata SINIF dayanımlarını (ISO standart değerleri) taşır.

Kullanıcıya görünen metinler İngilizce'dir.
"""

import numpy as np
from typing import Dict, Optional

from hrma.data import large_fasteners
from hrma.data.materials_db import get_material

# ---------------------------------------------------------------------------
# ISO 898-1:2013 Table A.1 — kaba diş (coarse pitch) gerilme alanları [mm^2]
# (Shigley 10th ed. Table 8-1 ile aynı değerler.)
# ---------------------------------------------------------------------------
#: Cıvata proof (akma) emniyet katsayısının KABUL eşiği — TEK KAYNAK.
#:
#: Bu bir "marj bandı" DEĞİLDİR, modelin kendi hüküm sınırıdır: maksimum
#: ön-yükte (F_i_max = 1,25·F_i, tork saçılımı) cıvata gerilmesi proof
#: dayanımını AŞMAMALIDIR, yani n_proof_min >= 1,0 (NASA-STD-5020A
#: "Requirements for Threaded Fastening Systems in Spaceflight Hardware"
#: Sec. 6.2; Shigley 10th ed. Sec. 8-8, Eq. 8-28). Standart bu sınırın
#: ÜSTÜNDE ayrıca bir "marjinal" bandı tanımlamaz.
#:
#: ÖH D17 / P5B1-06 (Fable-D15 ŞARTI): ``structural_analysis`` ayrı bir
#: ``proof_SF_min < 1.2 -> MARGINAL`` eşiği yazıyordu; depoda o 1,2'nin
#: kaynağı YOKTU (bu modülde tek eşik 1,0). Kaynaksız eşik kaldırıldı ve
#: iki üretici de bu sabiti okuyor (doktrin 4: tek kaynak).
PROOF_SF_ACCEPTANCE_LIMIT: float = 1.0

#: Ayrılma (separation) faktörünün KABUL eşiği — aynı standardın aynı
#: bölümü; ``n_separation_min < 1,0`` eklem açılıyor demektir.
SEPARATION_SF_ACCEPTANCE_LIMIT: float = 1.0


def closure_joint_warning(block):
    """Girilen cıvatalarla kapak birleşimi tutmuyorsa uyarı kaydı, yoksa None.

    Motorlar birleşimi çözüp yayımlıyordu ama uyarı listesi susuyordu: 100 kN,
    100 bar sıvı motorda 4 × M8 ile ayrılma katsayısı 0,31 iken hiçbir satır
    çıkmıyordu. Eşikler yukarıdaki iki kabul sınırıdır.
    """
    if not isinstance(block, dict):
        return None
    ortak = dict(count=block.get('bolt_count'), size=block.get('bolt_size'),
                 grade=block.get('property_class'))
    n0, n_proof = (block.get('separation_factor'),
                   block.get('proof_safety_factor'))
    if n0 is not None and (block.get('separated')
                           or n0 < SEPARATION_SF_ACCEPTANCE_LIMIT):
        kod, katsayi = 'warn.motor.closure_joint_separates', n0
    elif n_proof is not None and n_proof < PROOF_SF_ACCEPTANCE_LIMIT:
        kod, katsayi = 'warn.motor.closure_bolts_over_proof', n_proof
    else:
        return None
    return {'code': kod, 'severity': 'critical',
            'params': dict(ortak, factor=round(float(katsayi), 2))}


# ---------------------------------------------------------------------------
# Kapak/flanş cıvata birleşiminin VARSAYILAN kabulleri — TEK KAYNAK
# ---------------------------------------------------------------------------
#: ÖH D18 (kalem P15B2-09). Bu sözleşme ÜÇ motor dosyasında üç kez yazılıydı
#: (hybrid_rocket_engine.CLOSURE_JOINT_DEFAULTS,
#: LiquidRocketEngine.LIQUID_CLOSURE_JOINT_DEFAULTS,
#: SolidRocketEngine.SOLID_CLOSURE_JOINT_DEFAULTS). ÖLÇÜLDÜ
#: (docs/scofield/raw/OH/D18/hibrit/a1/once.json, P15B2_09; taban 9071a64):
#: üç kopyanın ORTAK üç alanı (size / property_class / bolt_count_range)
#: bugün ayrışmıyor (ayrışan alan sayısı 0) ama eşitliği sınayan bekçi
#: YOKTU — sessiz ayrışma serbestti. Tanım artık burada; kopyalar buradan
#: türetilir ya da buna karşı denetlenir
#: (tests/test_d18_hibrit_a1.py::TestP15B209KapakBirlesimiTekKaynak).
#:
#: Bunlar HESAP DEĞİL, kullanıcı girdisi verilmediğinde kullanılan beyanlı
#: sözleşme değerleridir ve çıktıda adıyla beyan edilirler. Cıvata
#: SAYISI'nın varsayılanı YOKTUR — sayı verilmezse birleşim
#: boyutlandırılmaz (uydurma cıvata sayısı yasak); ``bolt_count_range``
#: yalnız kullanıcının verdiği sayının kabul bandıdır.
CLOSURE_JOINT_DEFAULTS: Dict = {
    'size': 'M8',
    'property_class': '8.8',
    'bolt_count_range': (1, 200),
}

#: Birleşimin ÜYE malzemesi için beyanlı varsayılan. Katı motor bunu
#: BİLEREK KULLANMAZ: ÖH D15 / P2B2-12'de üye malzemesi kasa malzemesinden
#: türetildi (Shigley Böl. 8: üye rijitliği k_m kasanın E modülünden gelir)
#: ve sessizce alüminyuma düşmek yasaklandı — bu yüzden katı motorun
#: kopyasında bu anahtar YOKTUR ve olmaması DOĞRUDUR. Hibrit ve sıvı
#: motorda henüz bir üye-malzemesi girdi kanalı bulunmadığı için değer
#: beyanlı varsayılan olarak kalır.
CLOSURE_JOINT_MEMBER_MATERIAL_DEFAULT: str = 'aluminum_6061'

THREAD_STRESS_AREA_MM2: Dict[str, float] = {
    'M4': 8.78,
    'M5': 14.2,
    'M6': 20.1,
    'M8': 36.6,
    'M10': 58.0,
    'M12': 84.3,
    'M14': 115.0,
    'M16': 157.0,
    'M18': 192.0,
    'M20': 245.0,
    'M22': 303.0,
    'M24': 353.0,
}

# Wileman/Choudury/Green (1991) üye rijitliği eğri uydurma sabitleri
# (Shigley Eq. 8-23, Table 8-8). d/l ~ 0.1–2.0 aralığında geçerli fit.
_WILEMAN_CONSTANTS = {
    'steel': {'A': 0.78715, 'B': 0.62873},
    'aluminum': {'A': 0.79670, 'B': 0.63816},
}

#: Altıköşe cıvata BASMA (yatak) yüzeyinin dış çapı d_w [mm] — ISO 4014 /
#: DIN EN ISO 4014 Tablo 2 "d_w min" sütunu. Yatak gerilmesinin hesaplandığı
#: halka bu çap ile delik çapı arasındadır (VDI 2230 Blatt 1 §5.5.4).
BOLT_BEARING_FACE_DIAMETER_MM = {
    'M4': 5.9, 'M5': 6.9, 'M6': 8.9, 'M8': 11.6, 'M10': 14.6, 'M12': 16.6,
    'M14': 19.6, 'M16': 22.5, 'M18': 25.3, 'M20': 28.2, 'M22': 31.7,
    'M24': 33.6,
}

#: Cıvata deliği çapı [mm] — ISO 273 "medium" (orta) geçme sınıfı. Yatak
#: halkasının İÇ çapıdır; delik büyüdükçe yatak alanı küçülür.
BOLT_CLEARANCE_HOLE_DIAMETER_MM = {
    'M4': 4.5, 'M5': 5.5, 'M6': 6.6, 'M8': 9.0, 'M10': 11.0, 'M12': 13.5,
    'M14': 15.5, 'M16': 17.5, 'M18': 20.0, 'M20': 22.0, 'M22': 24.0,
    'M24': 26.0,
}


#: Sıkma konisinin yarım tepe açısı [derece]: Shigley §8-5 (kesik koni
#: rijitliği, Denk. 8-19…8-22; "alpha = 30 deg" önerisi, sayfa doğrulanmadı).
FRUSTUM_HALF_ANGLE_DEG: float = 30.0

#: Yük giriş düzlemi ve kaldıraç seçeneklerinin künyeleri.
LOAD_PATH_SOURCES: Dict[str, str] = {
    'load_introduction': (
        'NASA-STD-5020B (2021-08-06) App. A.4: P_tb = P_p + n*phi*P_t '
        '(Eq. 47), phi = k_b/(k_b + k_c) (Eq. 49), geometric n = L_lp/L '
        '(Eq. 37), stiffness-based n = integral of dx/(E A) between the '
        'loading planes / over the grip (Eq. 56); loading planes at half the '
        'local member thickness (Figure 3a) unless given; compression zone '
        'A(x): 30 deg frusta (Shigley Sec. 8-5)'),
    'prying': (
        'heel contact at the flange outer edge; B = T + Q and the moment '
        'balance about the bolt line (Struik & de Back model as given by '
        'Thornton, AISC Eng. Journal 1985 Q2 pp. 67-68); ring rotation '
        'theta = M_t D^2/(4 E I) (NASA SP-125 Eq. 9-17); bolt elongation '
        'from k_b and k_m (Shigley Sec. 8-4...8-7)'),
}


def frustum_flexibility(z0_m: float, z1_m: float, grip_m: float,
                        head_diameter_m: float, hole_diameter_m: float,
                        members) -> float:
    """Sıkma bölgesinin z0…z1 arasındaki esnekliği ∫ dz/(E A) [m/N].

    İki uçtan 30° ile açılıp sıkma boyunun ortasında buluşan kesik koniler
    (Shigley §8-5). ``members``: sırayla ``(kalınlık [m], E [Pa])``. Kapalı
    form: D(z) = d_w + 2 z tan(alpha) için
    ∫ 4 dz/(pi E (D² − d²)) = ln[((D1−d)(D0+d))/((D1+d)(D0−d))]
    / (pi E d tan(alpha)).
    """
    if not 0.0 <= z0_m <= z1_m <= grip_m * (1.0 + 1e-12):
        raise ValueError('loading planes must satisfy 0 <= z0 <= z1 <= grip')
    if not head_diameter_m > hole_diameter_m > 0.0:
        raise ValueError('bearing diameter must exceed the hole diameter')
    tan_a = float(np.tan(np.radians(FRUSTUM_HALF_ANGLE_DEG)))
    d = hole_diameter_m
    sinir = [0.0]
    for t, _e in members:
        sinir.append(sinir[-1] + t)
    if abs(sinir[-1] / grip_m - 1.0) > 1e-9:
        raise ValueError('member thicknesses must add up to the grip length')
    kes = sorted({z0_m, z1_m, min(max(grip_m / 2.0, z0_m), z1_m)}
                 | {z for z in sinir if z0_m < z < z1_m})
    toplam = 0.0
    for a, b in zip(kes[:-1], kes[1:]):
        orta = 0.5 * (a + b)
        e = next(m[1] for m, u in zip(members, sinir[1:])
                 if orta <= u * (1.0 + 1e-12))
        # uca en yakın yüzden ölçülen derinlik (alt ya da üst koni)
        u, v = (a, b) if orta <= grip_m / 2.0 else (grip_m - b, grip_m - a)
        D0 = head_diameter_m + 2.0 * u * tan_a
        D1 = head_diameter_m + 2.0 * v * tan_a
        toplam += float(np.log((D1 - d) * (D0 + d) / ((D1 + d) * (D0 - d)))
                        / (np.pi * e * d * tan_a))
    return toplam


def load_introduction_factor(member_thicknesses_m, head_diameter_m: float,
                             hole_diameter_m: float, moduli_pa=None,
                             loading_planes_m=None,
                             method: str = 'stiffness') -> Dict:
    """Yük giriş katsayısı n (NASA-STD-5020B Ek A.4).

    ``method``: ``'stiffness'`` (Denk. 56) | ``'geometric'`` (Denk. 37) |
    ``'envelope'``: cıvata kuvveti için ikisinin büyüğü (``n_bolt``), ayrılma
    için küçüğü (``n_separation``). Standart rijitlik tabanlı n'in cıvataya
    daha az yük verdiğini, geometrik n'in fazla verdiğini yazar (A.4, A.4.3);
    zarf iki hükümde de güvenli yandadır.
    ``loading_planes_m``: ``(l2, l4)`` baş altından ölçülür; verilmezse
    Şekil 3a kabulü (dıştaki iki parçanın yarı kalınlığı). ``(0, L)``: yük
    baş ve somun altından girer, n = 1.
    """
    t = [float(v) for v in member_thicknesses_m]
    if not t or min(t) <= 0.0:
        raise ValueError('member thicknesses must be positive')
    L = float(sum(t))
    E = [1.0] * len(t) if moduli_pa is None else [float(v) for v in moduli_pa]
    if len(E) != len(t) or min(E) <= 0.0:
        raise ValueError('one positive modulus per member is required')
    declared = loading_planes_m is None
    if declared:
        if len(t) < 2:
            raise ValueError('a single member has no default loading planes; '
                             'pass loading_planes_m')
        l2, l4 = t[0] / 2.0, L - t[-1] / 2.0
    else:
        l2, l4 = (float(v) for v in loading_planes_m)
        if not 0.0 <= l2 <= l4 <= L * (1.0 + 1e-12):
            raise ValueError('loading planes must satisfy 0 <= l2 <= l4 <= L')
    n_g = (l4 - l2) / L
    uye = list(zip(t, E))
    n_s = frustum_flexibility(l2, min(l4, L), L, head_diameter_m,
                              hole_diameter_m, uye) / frustum_flexibility(
        0.0, L, L, head_diameter_m, hole_diameter_m, uye)
    if method == 'geometric':
        n_b = n_a = n_g
    elif method == 'stiffness':
        n_b = n_a = n_s
    elif method == 'envelope':
        n_b, n_a = max(n_g, n_s), min(n_g, n_s)
    else:
        raise ValueError("method must be 'stiffness', 'geometric' or "
                         "'envelope'")
    return {'n_bolt': float(n_b), 'n_separation': float(n_a),
            'n_stiffness': float(n_s), 'n_geometric': float(n_g),
            'method': method,
            'loading_planes_m': [l2, l4], 'grip_m': L,
            'loading_planes_assumed': declared,
            'source': LOAD_PATH_SOURCES['load_introduction']}


def bolt_force_after_separation(preload_line_n: float,
                                tension_per_bolt_n: float) -> float:
    """Cıvata kuvveti: ön yük doğrusu ``F_i + C P`` ile dış yükün büyüğü.

    Birleşim açılınca (``F_i <= (1 - C) P``) sıkışan parça yük taşımaz,
    ``F_b = P`` olur (Shigley 10. baskı, 8-7: Eq. 8-24 yalnız sıkışma
    sürerken geçerlidir). Açılma noktasında iki dal eşittir; kapalı
    birleşimde sonuç bit-aynı kalır."""
    return max(preload_line_n, tension_per_bolt_n)


def ring_flange_prying(tension_per_bolt_n: float, preload_n: float,
                       k_bolt_n_per_m: float, k_member_n_per_m: float,
                       bolt_count: int, load_radius_m: float,
                       bolt_radius_m: float, outer_radius_m: float,
                       rings) -> Dict:
    """Halka flanşta kaldıraç (prying) kuvveti Q, cıvata başına [N].

    Yük T cıvata çemberinin b kadar İÇİNDEN girer; flanş döner ve dış kenar
    (a kadar dışarıda) karşı yüze dayanır. Denge: B = T + Q, halkaya kalan
    moment T b − Q a. Uyum: dış kenar etrafında dönen halkanın cıvata
    çemberindeki açılması = cıvatanın ayrılma yükünden sonraki uzaması,

        a (T b − Q a) S = (T + Q − B_0)/k_b,   S = sum(R²/(E I)) n/(2 pi R)
        B_0 = F_i (1 + k_b/k_m)

    ``rings``: ``(net genişlik, kalınlık, E, ağırlık merkezi yarıçapı)``
    [m, Pa]; I = w t³/12. Q, 0 ile rijit halka sınırı T b/a arasındadır.
    Boru cidarının dönmeyi tutması ve cıvata eğilmesi SAYILMAZ (Q büyük çıkar,
    güvenli yan). Yük dışarıdan giriyorsa (b <= 0) bu model uygulanmaz.
    """
    T, Fi, kb, km = (float(v) for v in (tension_per_bolt_n, preload_n,
                                        k_bolt_n_per_m, k_member_n_per_m))
    if not (np.isfinite([T, Fi, kb, km]).all() and T >= 0.0 and Fi >= 0.0
            and kb > 0.0 and km > 0.0 and int(bolt_count) >= 1):
        raise ValueError('tension, preload >= 0 and stiffnesses > 0 required')
    b = float(bolt_radius_m) - float(load_radius_m)
    a = float(outer_radius_m) - float(bolt_radius_m)
    if not a > 0.0:
        raise ValueError('outer_radius_m must exceed bolt_radius_m')
    S = 0.0
    for w, t, e, r_c in rings:
        if not (w > 0.0 and t > 0.0 and e > 0.0 and r_c > 0.0):
            raise ValueError('ring width, thickness, modulus and radius must '
                             'be positive')
        S += r_c ** 2 / (e * w * t ** 3 / 12.0) * bolt_count \
            / (2.0 * np.pi * r_c)
    out = {'load_offset_m': b, 'heel_arm_m': a,
           'source': LOAD_PATH_SOURCES['prying']}
    if b <= 0.0 or T == 0.0:
        return dict(out, status='not_applicable' if b < 0.0 else 'ok',
                    prying_force_n=None if b < 0.0 else 0.0,
                    rigid_limit_n=0.0, bolt_force_n=None if b < 0.0 else T,
                    flange_factor=None if b < 0.0 else 0.0)
    B0 = Fi * (1.0 + kb / km)
    Q = (T * b * a * S - (T - B0) / kb) / (1.0 / kb + a * a * S)
    rijit = T * b / a
    Q = float(min(max(Q, 0.0), rijit))
    return dict(out, status='ok', prying_force_n=Q, rigid_limit_n=rijit,
                bolt_force_n=T + Q, flange_factor=Q / (T + Q))


def _pozitif_sonlu(alan: str, deger) -> float:
    """Sonlu ve kesin pozitif sayı; değilse ``ValueError`` (alan adıyla)."""
    if isinstance(deger, bool):
        raise ValueError(f"'{alan}' must be a number, not a boolean")
    try:
        sayi = float(deger)
    except (TypeError, ValueError):
        raise ValueError(f"'{alan}' must be a number (got {deger!r})")
    if not np.isfinite(sayi):
        raise ValueError(f"'{alan}' must be finite (got {deger!r})")
    if sayi <= 0:
        raise ValueError(
            f"'{alan}' must be strictly positive (got {deger!r}). Zero is not "
            "a measurement and a negative diameter is not a small one: it "
            "enters the load through its SQUARE, so the sign disappears and "
            "the result is indistinguishable from the positive case.")
    return sayi


def seal_diameter_max_mm() -> float:
    """Sızdırmazlık çapı üst sınırı [mm] — YENİ EŞİK DEĞİL.

    Tek kaynak ``MotorDataValidator.limits['chamber_diameter']`` (max 5,0 m).
    Cıvatalı kapak bir hazne/tank kapağıdır; sızdırmazlık çapı hazne ölçeğinde
    bir uzunluktur. Sayı deponun kendi kanonik tablosundan okunur (doktrin 4).
    """
    from hrma.validation.motor_validation import MotorDataValidator
    return float(MotorDataValidator().limits['chamber_diameter']['max']) * 1e3


# ---------------------------------------------------------------------------
# Cıvata dayanımının sıcaklığı (3.1.0 Y1)
# ---------------------------------------------------------------------------
#: Oda sıcaklığı sayılan üst sınır [°C]: ISO 898-1 Madde 1, değerler 10-35 °C
#: ortamda deneyle geçerlidir. Bu bandın içinde çarpan TAM 1'dir.
BOLT_AMBIENT_MAX_C: float = 35.0
#: Dayanım ve ön yük değişiminin ölçüldüğü oda sıcaklığı [°C].
BOLT_REFERENCE_C: float = 20.0
_KELVIN = 273.15
BOLT_AMBIENT_MAX_K: float = BOLT_AMBIENT_MAX_C + _KELVIN

#: Akma (R_eL ya da R_p0,2) [MPa] — ISO 898-1:1999 Ek A, Tablo A.1: °C -> MPa.
#: IS 1367-3:2002 s. 26'dan okundu (ISO 898-1:1999 ile aynı metin). Standart
#: tabloyu "yalnız yol gösterici" diye verir; 2013 baskısındaki Ek B'nin
#: metni doğrulanmadı. Aynı ek: 300 °C'de 100 saat, sıkma kuvvetinin %25'inden
#: fazlasını kalıcı olarak alır (gevşeme burada HESAPLANMAZ).
ISO898_YIELD_AT_C: Dict[str, Dict[float, float]] = {
    '8.8': {20.0: 640.0, 100.0: 590.0, 200.0: 540.0, 250.0: 510.0,
            300.0: 480.0},
    '10.9': {20.0: 940.0, 100.0: 875.0, 200.0: 790.0, 250.0: 745.0,
             300.0: 705.0},
    '12.9': {20.0: 1100.0, 100.0: 1020.0, 200.0: 925.0, 250.0: 875.0,
             300.0: 825.0},
}
#: Paslanmaz A2-70'in üst sınırı [°C]. Eğri ``materials_db`` ss_304 kaydıdır;
#: ISO 3506-1'in kendi oranları daha yüksektir (kaynak doğrulanmadı).
A2_70_MAX_C: float = 400.0

#: Sıcak cıvata sınıfı: Inconel 718 çubuk, AMS 5662 / 5663 en düşük değerleri
#: (Special Metals bülteni SMC-045, Eylül 2007, "AMS 5662 and 5663" tablosu:
#: oda 180 ksi kopma, 150 ksi akma; 1200 °F'ta 140 ve 125 ksi; dövme ve enine
#: çubuğun düşük değerleri).
HOT_BOLT_CLASS: str = 'IN718'
HOT_BOLT_MATERIAL: str = 'inconel_718'
_KSI = 6.894757e6
_IN718_YIELD_PA = 150.0 * _KSI
_IN718_ULTIMATE_PA = 180.0 * _KSI
_IN718_HOT_C = (1200.0 - 32.0) / 1.8
_IN718_HOT_ULTIMATE_RATIO = 140.0 / 180.0
#: Kanıt gerilmesi / akma: ISO 898-1 Tablo 3'ün en düşük oranı (10.9 ve 12.9:
#: 0,88). Nikel alaşımı cıvata için ayrı bir kanıt yükü tanımı yoktur.
_IN718_PROOF_RATIO = 0.88

#: Elastiklik modülü oranı E(T)/E(20 °C). Inconel 718: SMC-045 Tablo 4 (°F,
#: 10³ ksi). Karbon çeliği (C > %0,3): ASME B31.1-1995 değerleri (Engineering
#: ToolBox tablosundan; asıl sayfa doğrulanmadı).
_BOLT_MODULUS_F = {
    'inconel_718': {70: 29.0, 200: 28.4, 400: 27.6, 600: 26.7, 800: 25.8,
                    1000: 24.8, 1200: 23.7, 1300: 23.0, 1400: 22.3},
    'steel': {70: 29.3, 200: 28.6, 300: 28.1, 400: 27.5, 500: 27.1,
              600: 26.5},
    'ss_304': {70: 28.3, 200: 27.6, 300: 27.0, 400: 26.5, 500: 25.8,
               600: 25.3, 700: 24.8, 800: 24.1},
}

BOLT_TEMPERATURE_SOURCES: Dict[str, str] = {
    'carbon': ('ISO 898-1:1999 Annex A Table A.1 (yield at temperature, '
               'guidance values; read from IS 1367-3:2002), linear between '
               'the rows; proof and tensile strength scaled by the same '
               'ratio'),
    'A2-70': ('materials_db ss_304 yield curve (AK Steel bulletin) applied '
              'to ISO 3506-1 class 70; the ISO 3506-1 ratios are not '
              'verified'),
    HOT_BOLT_CLASS: ('AMS 5662/5663 minimum values (Special Metals SMC-045) '
                     'on the materials_db inconel_718 yield curve; tensile '
                     'strength through the 1200 F minimum'),
}


class BoltTemperatureError(ValueError):
    """Cıvata sınıfının o sıcaklıkta dayanım verisi yok."""


def _bolt_class_key(property_class: str) -> str:
    """Yazım farklarını tek ada indirir (``'a270'`` -> ``'A2-70'``)."""
    pc = str(property_class).strip().upper().replace('_', '-')
    if pc in ('A2-70', 'A270'):
        return 'A2-70'
    if pc in ('IN718', 'IN-718', 'INCONEL-718', 'INCONEL 718'):
        return HOT_BOLT_CLASS
    return pc


def bolt_temperature_limit_k(property_class: str) -> float:
    """Sınıfın dayanım sayısının bittiği sıcaklık [K]."""
    pc = _bolt_class_key(property_class)
    if pc in ISO898_YIELD_AT_C:
        return max(ISO898_YIELD_AT_C[pc]) + _KELVIN
    if pc == 'A2-70':
        return A2_70_MAX_C + _KELVIN
    if pc == HOT_BOLT_CLASS:
        from hrma.data.materials_db import temperature_limits
        return float(temperature_limits(
            get_material(HOT_BOLT_MATERIAL))['allowable_K'])
    raise ValueError(f"Unknown bolt property class '{property_class}'")


def _interpolate(table: Dict[float, float], x: float) -> float:
    xs = sorted(table)
    return float(np.interp(x, xs, [table[q] for q in xs]))


def bolt_strength_factors(property_class: str,
                          temperature_k: Optional[float]) -> Dict:
    """``{'proof', 'yield', 'ultimate', 'source'}``: oda değerinin katları.

    ``temperature_k`` ``None`` ya da oda bandındaysa (<= 35 °C) TAM 1.
    Veri bittikten sonra ``BoltTemperatureError``: dayanım uydurulmaz."""
    pc = _bolt_class_key(property_class)
    if temperature_k is None:
        return {'proof': 1.0, 'yield': 1.0, 'ultimate': 1.0, 'source': None}
    T = float(temperature_k)
    if not np.isfinite(T) or T <= 0.0:
        raise ValueError(f'bolt temperature must be positive (got {T!r})')
    limit = bolt_temperature_limit_k(pc)
    if T > limit:
        raise BoltTemperatureError(
            f'property class {pc} has no strength data above {limit:.0f} K '
            f'and the bolts are at {T:.0f} K')
    t = T - _KELVIN
    kaynak = BOLT_TEMPERATURE_SOURCES.get(
        pc, BOLT_TEMPERATURE_SOURCES['carbon'])
    if t <= BOLT_AMBIENT_MAX_C:
        return {'proof': 1.0, 'yield': 1.0, 'ultimate': 1.0,
                'source': kaynak}
    if pc in ISO898_YIELD_AT_C:
        satir = ISO898_YIELD_AT_C[pc]
        y = u = _interpolate(satir, t) / satir[BOLT_REFERENCE_C]
    else:
        egri = get_material(HOT_BOLT_MATERIAL if pc == HOT_BOLT_CLASS
                            else 'ss_304')['derating_curve']
        y = u = _interpolate(egri, t)
        if pc == HOT_BOLT_CLASS:
            # Kopma 1200 °F'ta akmadan çok düşer (140/180 ⟷ 125/150).
            u = min(y, 1.0 - (1.0 - _IN718_HOT_ULTIMATE_RATIO)
                    * (t - BOLT_REFERENCE_C)
                    / (_IN718_HOT_C - BOLT_REFERENCE_C)) \
                if t <= _IN718_HOT_C else _IN718_HOT_ULTIMATE_RATIO * min(
                    1.0, y / _interpolate(egri, _IN718_HOT_C))
    return {'proof': y, 'yield': y, 'ultimate': u, 'source': kaynak}


def bolt_modulus_ratio(material_key: str,
                       temperature_k: Optional[float]) -> float:
    """E(T)/E(oda) — ısınan cıvatada kalan ön yükün oranı (<= 1)."""
    if temperature_k is None:
        return 1.0
    t = float(temperature_k) - _KELVIN
    if t <= BOLT_AMBIENT_MAX_C:
        return 1.0
    tablo = _BOLT_MODULUS_F[material_key]
    return min(1.0, _interpolate(tablo, 1.8 * t + 32.0) / tablo[70])


def _bolt_class_props(property_class: str, d_mm: float,
                      temperature_k: Optional[float] = None) -> Dict:
    """Cıvata sınıfı mukavemet değerleri [Pa]; ``temperature_k`` verilirse o
    sıcaklıkta (``bolt_strength_factors``)."""
    p = _bolt_class_props_room(property_class, d_mm)
    if temperature_k is None:
        return p
    f = bolt_strength_factors(property_class, temperature_k)
    return dict(p, S_p=p['S_p'] * f['proof'], S_y=p['S_y'] * f['yield'],
                S_u=p['S_u'] * f['ultimate'],
                temperature_k=float(temperature_k),
                strength_factor=f['proof'],
                ultimate_factor=f['ultimate'],
                source=p['source'] if f['proof'] == 1.0 else
                f"{p['source']}; at {float(temperature_k):.0f} K: "
                f"{f['source']}")


def _bolt_class_props_room(property_class: str, d_mm: float) -> Dict:
    """Cıvata sınıfının oda sıcaklığı mukavemet değerleri [Pa].

    Kaynaklar:
      8.8 / 10.9 / 12.9 → ISO 898-1:2013 Table 3 (S_p = proof stress,
        S_y = R_p0.2, S_u = R_m). 8.8'de d≤16 / d>16 ayrımı standarttan.
      A2-70 → ISO 3506-1 (R_m ≥ 700 MPa, R_p0.2 ≥ 450 MPa). ISO 3506
        ayrıca 'proof stress' tanımlamaz; S_p ≈ 0.9·R_p0.2 alınır — ISO
        898-1 sınıflarındaki S_p/R_p0.2 ≈ 0.88–0.91 oranıyla tutarlı
        (approximate).
    """
    pc = str(property_class).strip().upper().replace('_', '-')
    if pc == '8.8':
        if d_mm <= 16.0:
            return {'S_p': 580e6, 'S_y': 640e6, 'S_u': 800e6,
                    'stainless': False,
                    'source': 'ISO 898-1:2013 Table 3 (class 8.8, d <= 16 mm)'}
        return {'S_p': 600e6, 'S_y': 660e6, 'S_u': 830e6,
                'stainless': False,
                'source': 'ISO 898-1:2013 Table 3 (class 8.8, d > 16 mm)'}
    if pc == '10.9':
        return {'S_p': 830e6, 'S_y': 940e6, 'S_u': 1040e6,
                'stainless': False,
                'source': 'ISO 898-1:2013 Table 3 (class 10.9)'}
    if pc == '12.9':
        return {'S_p': 970e6, 'S_y': 1100e6, 'S_u': 1220e6,
                'stainless': False,
                'source': 'ISO 898-1:2013 Table 3 (class 12.9)'}
    if pc in ('A2-70', 'A270'):
        return {'S_p': 405e6, 'S_y': 450e6, 'S_u': 700e6,
                'stainless': True,
                'source': ('ISO 3506-1 class 70 (Rm >= 700, Rp0.2 >= 450 '
                           'MPa); S_p ~ 0.9*Rp0.2 (approximate)')}
    if _bolt_class_key(property_class) == HOT_BOLT_CLASS:
        return {'S_p': _IN718_PROOF_RATIO * _IN718_YIELD_PA,
                'S_y': _IN718_YIELD_PA, 'S_u': _IN718_ULTIMATE_PA,
                'stainless': False, 'material_key': HOT_BOLT_MATERIAL,
                'source': ('Inconel 718 bar, AMS 5662/5663 minimum values '
                           '(Special Metals SMC-045); S_p = 0.88 Rp0.2 '
                           '(lowest ratio of ISO 898-1 Table 3)')}
    raise ValueError(
        f"Unknown bolt property class '{property_class}'. "
        f"Available: 8.8, 10.9, 12.9, A2-70, {HOT_BOLT_CLASS}")


class BoltedJointAnalyzer:
    """Flanş/kapak cıvata bağlantısı analizörü (Shigley 10th ed., Ch. 8).

    Girdi: bağlantı tanımı (cıvata boyutu/sınıfı/sayısı, sıkma boyu, üye
    malzemesi) + yük durumu (kap iç basıncı × kapak/sızdırmazlık alanı).
    Çıktı: cıvata başına yük, önerilen tork, ayrılma marjı, emniyet
    faktörleri (İngilizce alan adlarıyla, JSON-uyumlu sözlük).
    """

    K_DRY = 0.20          # kuru montaj nut factor (Shigley Eq. 8-27 pratiği)
    K_LUBRICATED = 0.15   # yağlı montaj nut factor
    TORQUE_PRELOAD_UNCERTAINTY = 0.25  # ±%25 ön-yük saçılımı (tork kontrolü)

    def __init__(self, size: str = 'M8', property_class: str = '8.8',
                 bolt_count: int = 8, grip_length_mm: float = 20.0,
                 member_material: Optional[str] = None,
                 lubricated: bool = False, reusable: bool = True,
                 load_introduction: Optional[Dict] = None,
                 prying: Optional[Dict] = None,
                 temperature_k: Optional[float] = None):
        """
        Args:
            size: metrik kaba diş boyutu, 'M4'…'M24' (ISO 898-1 Table A.1)
            property_class: '8.8' | '10.9' | '12.9' | 'A2-70' | 'IN718'
            bolt_count: cıvata sayısı (>= 1)
            grip_length_mm: sıkma boyu l (flanş + kapak kalınlığı) [mm]
            member_material: sıkılan üyelerin malzemesi — materials_db
                anahtarı (E modülü ve Wileman sabit seçimi için). ZORUNLU:
                ÖH D15 / P5B1-05 öncesinde bu alan sessizce 'aluminum_6061'
                varsayıyordu ve varsayılan AYRILMA HÜKMÜNÜ ÇEVİRİYORDU
                (ölçüldü, once_b1.json: M10 / 8.8 / 8 cıvata / sıkma boyu
                30 mm / sızdırmazlık çapı 160 mm; 95 / 100 / 110 bar'da
                alüminyum marj 1,2438 / 1,1816 / 1,0742 ile "açılmıyor"
                derken gerçek çelik flanşta 0,9504 / 0,9029 / 0,8208 ile
                AYRILMA çıkıyordu — separated bayrağı False ↔ True). Üye
                malzemesi k_m'yi (dolayısıyla C = k_b/(k_b+k_m) yük dağılım
                oranını) doğrudan belirler ve ayrılma modülün kendi
                beyanına göre ASIL kriterdir; bilinmeyen bir üye malzemesi
                için hüküm KAZANILAMAZ. None -> ValueError.
            lubricated: True → K = 0.15, False → K = 0.20
            reusable: True → F_i = 0.75·F_p, False (kalıcı) → 0.90·F_p
            load_introduction: yük giriş düzlemi (isteğe bağlı; verilmezse
                n = 1, bugünkü sonuç). ``member_thicknesses_mm`` (zorunlu),
                ``method`` ('stiffness' | 'geometric' | 'envelope'),
                ``loading_planes_mm``, ``bearing_diameter_mm`` (rondela dış
                çapı; verilmezse baş altı d_w).
            prying: halka flanş kaldıracı (isteğe bağlı; verilmezse Q = 0,
                bugünkü sonuç). ``load_radius_mm``, ``bolt_radius_mm``,
                ``outer_radius_mm``, ``rings`` [(net genişlik mm, kalınlık
                mm, ağırlık merkezi yarıçapı mm), ...].
            temperature_k: cıvatanın sıcaklığı [K]; verilmezse oda sıcaklığı
                dayanımı (bugünkü sonuç). Sınıfın verisi o sıcaklıkta
                bitmişse ``BoltTemperatureError``.
        """
        size_key = str(size).strip().upper()
        # M27-M36 yalnız adı verilince (``large_fasteners``); listelenmez.
        area = THREAD_STRESS_AREA_MM2.get(
            size_key) or large_fasteners.THREAD_STRESS_AREA_MM2.get(size_key)
        if area is None:
            raise ValueError(
                f"Unknown bolt size '{size}'. "
                f"Available: {sorted(THREAD_STRESS_AREA_MM2)}")
        n = int(bolt_count)
        if n < 1:
            raise ValueError("bolt_count must be >= 1")
        grip = float(grip_length_mm)
        if not np.isfinite(grip) or grip <= 0:
            raise ValueError("grip_length_mm must be a positive number")

        self.size = size_key
        self.d_mm = float(size_key[1:])          # nominal çap [mm]
        self.A_t_mm2 = area
        self.property_class = str(property_class).strip()
        self.temperature_k = None if temperature_k is None \
            else float(temperature_k)
        self.props = _bolt_class_props(self.property_class, self.d_mm,
                                       self.temperature_k)
        self.bolt_count = n
        self.grip_length_mm = grip
        self.lubricated = bool(lubricated)
        self.reusable = bool(reusable)

        # Üye malzemesi merkezi DB'den (E_m + Wileman sabiti seçimi).
        # ÖH D15 / P5B1-05: fail-closed — üye malzemesi uydurulmaz.
        if member_material is None or str(member_material).strip() == '':
            raise ValueError(
                "'member_material' is required: the clamped members' Young "
                "modulus sets the member stiffness k_m and therefore the "
                "load factor C, which governs the joint-separation verdict. "
                "Supplying no material would silently assume one and can "
                "flip 'separated' from False to True (measured: aluminium "
                "default said the joint stays closed at 95-110 bar where "
                "real steel flanges separate). Pass a materials_db key, "
                "e.g. 'steel_4130' or 'aluminum_6061'.")
        self.member_material = str(member_material)
        self._member = get_material(self.member_material)

        # Cıvata E modülü de merkezi DB'den: karbon çeliği sınıfları →
        # 'steel' kaydı; A2-70 → 'ss_304' (östenitik paslanmaz) kaydı.
        self.bolt_material = bolt_mat_key = self.props.get(
            'material_key') or ('ss_304' if self.props['stainless']
                                else 'steel')
        self._bolt_E = float(get_material(bolt_mat_key)['elastic_modulus'])
        self._lif = None if load_introduction is None else \
            self._load_introduction(dict(load_introduction))
        self._prying = None if prying is None else dict(prying)

    def _load_introduction(self, spec: Dict) -> Dict:
        """``load_introduction`` girdisinden n (NASA-STD-5020B Ek A.4)."""
        t = [float(v) * 1e-3 for v in spec.pop('member_thicknesses_mm')]
        plane = spec.pop('loading_planes_mm', None)
        yontem = spec.pop('method', 'stiffness')
        d_w = float(spec.pop('bearing_diameter_mm', None)
                    or BOLT_BEARING_FACE_DIAMETER_MM[self.size]) * 1e-3
        if spec:
            raise ValueError(f'unknown load_introduction keys {sorted(spec)}')
        if abs(sum(t) * 1e3 / self.grip_length_mm - 1.0) > 1e-6:
            raise ValueError('load_introduction.member_thicknesses_mm must '
                             'add up to grip_length_mm')
        return load_introduction_factor(
            t, d_w, BOLT_CLEARANCE_HOLE_DIAMETER_MM[self.size] * 1e-3,
            loading_planes_m=None if plane is None else
            [float(v) * 1e-3 for v in plane], method=yontem)

    def bolt_force_with_prying(self, tension_per_bolt_n: float,
                               preload_n: float, load_share: float,
                               stiffness: Optional[Dict] = None) -> Dict:
        """Cıvata kuvveti: ön yük doğrusu ile kaldıraç dengesinin BÜYÜĞÜ.

        ``load_share``: n·phi (ya da phi). Kaldıraç verilmemişse yalnız
        doğru: ``F_i + C P``; birleşim açılınca (``F_i < (1-C) P``) sıkışma
        kalmaz ve dış yükün tamamını cıvata taşır: ``P``."""
        dogru = bolt_force_after_separation(
            float(preload_n) + float(load_share) * float(tension_per_bolt_n),
            float(tension_per_bolt_n))
        if self._prying is None:
            return {'bolt_force_n': dogru, 'governing': 'preload_line',
                    'prying': None}
        s = stiffness or self.stiffness()
        p = self._prying
        E = float(self._member['elastic_modulus'])
        q = ring_flange_prying(
            tension_per_bolt_n, preload_n, s['k_bolt_N_per_m'],
            s['k_member_N_per_m'], self.bolt_count,
            p['load_radius_mm'] * 1e-3, p['bolt_radius_mm'] * 1e-3,
            p['outer_radius_mm'] * 1e-3,
            [(w * 1e-3, t * 1e-3, E, rc * 1e-3) for w, t, rc in p['rings']])
        if q['status'] != 'ok':
            return {'bolt_force_n': None, 'governing': None, 'prying': q}
        return {'bolt_force_n': max(dogru, q['bolt_force_n']),
                'governing': 'prying' if q['bolt_force_n'] > dogru
                else 'preload_line', 'prying': q}

    # ------------------------------------------------------------------
    # Alt hesaplar
    # ------------------------------------------------------------------

    def preload(self) -> Dict:
        """Ön-yük ve proof yükü (Shigley Eq. 8-31/8-32).

        F_p = A_t·S_p ; F_i = 0.75·F_p (yeniden kullanılabilir) / 0.90·F_p
        (kalıcı bağlantı).
        """
        A_t = self.A_t_mm2 * 1e-6                       # m^2
        F_p = A_t * self.props['S_p']                   # N
        frac = 0.75 if self.reusable else 0.90
        return {'proof_load_N': F_p, 'preload_N': frac * F_p,
                'preload_fraction': frac}

    def torque(self) -> Dict:
        """Önerilen sıkma torku T = K·F_i·d (Shigley Eq. 8-27).

        K = 0.20 kuru / 0.15 yağlı (nut factor). Tork-kontrollü sıkmada
        gerçekleşen ön-yük ±%25 saçılır; bant raporlanır.
        """
        F_i = self.preload()['preload_N']
        K = self.K_LUBRICATED if self.lubricated else self.K_DRY
        d = self.d_mm * 1e-3
        T = K * F_i * d
        u = self.TORQUE_PRELOAD_UNCERTAINTY
        return {
            'recommended_torque_Nm': T,
            'K_nut_factor': K,
            'condition': 'lubricated' if self.lubricated else 'dry',
            'preload_uncertainty_pct': u * 100.0,
            'preload_scatter_band_N': [(1.0 - u) * F_i, (1.0 + u) * F_i],
        }

    def stiffness(self) -> Dict:
        """Cıvata/üye rijitlikleri ve yük paylaşım katsayısı C.

        k_b = A_t·E_b/l : tam diş gövde varsayımı (basit model; kısmen dişli
        cıvatada gerçek k_b biraz daha yüksek → C hafif yüksek olur; ayrılma
        marjı için konservatif, cıvata yük payı için hafif iyimser —
        approximate, ±~%10).
        k_m = E_m·d·A·exp(B·d/l) : Wileman/Choudury/Green FEA fit'i
        (Shigley Eq. 8-23, Table 8-8).
        """
        l = self.grip_length_mm * 1e-3                  # m
        d = self.d_mm * 1e-3                            # m
        A_t = self.A_t_mm2 * 1e-6                       # m^2
        k_b = A_t * self._bolt_E / l

        E_m = float(self._member['elastic_modulus'])
        member_name = str(self._member.get('name', '')).lower()
        if 'aluminum' in member_name or 'aluminium' in member_name:
            const_key = 'aluminum'
        else:
            const_key = 'steel'
        cc = _WILEMAN_CONSTANTS[const_key]
        k_m = E_m * d * cc['A'] * np.exp(cc['B'] * d / l)
        C = k_b / (k_b + k_m)

        notes = []
        if const_key == 'steel' and 'steel' not in member_name:
            notes.append(
                'Wileman constants for steel members used as approximation '
                'for this member material')
        ratio = d / l
        if not (0.1 <= ratio <= 2.0):
            notes.append(
                f'd/l = {ratio:.2f} outside Wileman fit range (0.1-2.0); '
                f'member stiffness approximate')
        return {'k_bolt_N_per_m': k_b, 'k_member_N_per_m': k_m,
                'joint_constant_C': C,
                'member_constants': const_key, 'notes': notes}

    def thermal_preload(self) -> Dict:
        """Isınan birleşimde ön yük: farklı genleşme ve azalan modül.

        ``change_N = (alpha_üye - alpha_cıvata) (T - 20 °C) l / (1/k_b +
        1/k_m)`` (sıkma boyu aynı kalan iki yay; Shigley Böl. 8-4, 8-5
        rijitlikleri). Artı: ön yük artar (akma tarafı), eksi: azalır
        (ayrılma tarafı). ``retained``: E(T)/E(20 °C). Cıvata ile üyeler aynı
        sıcaklıkta sayılır. Sıcaklık yoksa ya da oda bandındaysa 0 ve 1."""
        T = self.temperature_k
        if T is None or T - _KELVIN <= BOLT_AMBIENT_MAX_C:
            return {'change_N': 0.0, 'retained': 1.0}
        s = self.stiffness()
        a_b = float(get_material(self.bolt_material)['thermal_expansion'])
        a_m = float(self._member['thermal_expansion'])
        dT = T - _KELVIN - BOLT_REFERENCE_C
        return {'change_N': (a_m - a_b) * dT * self.grip_length_mm * 1e-3
                / (1.0 / s['k_bolt_N_per_m'] + 1.0 / s['k_member_N_per_m']),
                'retained': bolt_modulus_ratio(self.bolt_material, T)}

    # ------------------------------------------------------------------
    # Ana analiz
    # ------------------------------------------------------------------

    def analyze(self, pressure_bar: Optional[float] = None,
                seal_diameter_mm: Optional[float] = None,
                external_axial_load_n: Optional[float] = None) -> Dict:
        """Yük durumu analizi.

        Yük iki şekilde verilebilir (ikisi birden verilirse toplanır):
          - pressure_bar + seal_diameter_mm: kapak basınç yükü
            P_total = p · π/4 · D_seal²  (D_seal: sızdırmazlık/etkin çap)
          - external_axial_load_n: doğrudan toplam eksenel yük [N]

        Dönen sözlük: cıvata başına yük, önerilen tork (±%25 ön-yük
        saçılımıyla), ayrılma marjı ve emniyet faktörleri
        (Shigley Eq. 8-24…8-30).
        """
        total_load = 0.0
        pressure_pa = None
        if pressure_bar is not None:
            if seal_diameter_mm is None:
                raise ValueError(
                    "seal_diameter_mm is required when pressure_bar is given")
            pressure_pa = float(pressure_bar) * 1e5
            if pressure_pa < 0:
                raise ValueError("pressure_bar must be >= 0")
            # --- P5B1-13 (ÖH D15 / a3): SIZDIRMAZLIK ÇAPI KAPISI ---------
            # ÖLÇÜLDÜ (``a3/once.json``; M10 / 8.8 / 8 cıvata / sıkma boyu
            # 30 mm / 60 bar): çap KARESİNE girdiği için işaret kayboluyordu
            # ve -160 mm ile +160 mm BİREBİR AYNI sonucu veriyordu
            # (120637,15789784805 N, ayrılma marjı 1,504767406275233,
            # ``separated = False``; dört alanın dördü de özdeş). 0 mm çap
            # "sonsuz ayrılma marjı" + ``separated = False`` üretiyordu, yani
            # sızdırmazlığı OLMAYAN bir kapak "açılmıyor" diye onaylanıyordu.
            # 1e9 mm (1000 km) kabul ediliyor, yük 4,7e18 N çıkıyordu. Üçü de
            # ürün yüzünde HTTP 200 idi.
            cap = _pozitif_sonlu('seal_diameter_mm', seal_diameter_mm)
            if cap > seal_diameter_max_mm():
                raise ValueError(
                    f"'seal_diameter_mm' = {seal_diameter_mm} mm is outside "
                    f"the repository's own chamber-diameter band (max "
                    f"{seal_diameter_max_mm():g} mm, from "
                    "MotorDataValidator.limits['chamber_diameter']). A "
                    "sealing diameter is a chamber-scale dimension; no new "
                    "threshold is introduced here.")
            A_cap = np.pi / 4.0 * (cap * 1e-3) ** 2
            total_load += pressure_pa * A_cap
        if external_axial_load_n is not None:
            total_load += float(external_axial_load_n)
        if total_load < 0:
            raise ValueError("Total external load must be >= 0")

        pre = self.preload()
        tq = self.torque()
        st = self.stiffness()

        F_i = pre['preload_N']
        # Yük giriş düzlemi verildiyse cıvata payı n·phi (NASA-STD-5020B
        # Denk. 47); verilmediyse n = 1. Cs: ayrılma hükmünün payı (zarfta
        # cıvatanınkinden küçük; öteki kiplerde aynı).
        C = Cs = st['joint_constant_C']
        if self._lif is not None:
            C, Cs = C * self._lif['n_bolt'], C * self._lif['n_separation']
        A_t = self.A_t_mm2 * 1e-6
        S_p = self.props['S_p']

        P_bolt = total_load / self.bolt_count          # cıvata başına dış yük
        F_bolt = bolt_force_after_separation(          # Shigley Eq. 8-24
            F_i + C * P_bolt, P_bolt)
        F_member = F_i - (1.0 - Cs) * P_bolt           # Shigley Eq. 8-25

        # --- FİZİK DENETİMİ F031 (2026-07-25): ÖN-YÜK SAÇILIMI ------------
        # Tork kontrollü sıkmada gerçekleşen ön-yük ±%25 saçılır. Eski sürüm
        # bu bandı torque() içinde RAPORLUYOR ama emniyet faktörlerine HİÇ
        # uygulamıyordu; tüm SF'ler nominal F_i ile hesaplanıyordu.
        # Standart uygulama (NASA-STD-5020A Sec. 6.2; Shigley 10th ed.
        # Sec. 8-8):
        #   - akma/proof kontrolü  MAKSİMUM ön-yükle (F_i_max = 1.25*F_i)
        #   - ayrılma (separation) kontrolü MİNİMUM ön-yükle (F_i_min = 0.75*F_i)
        # ÖLÇÜLDÜ (M10 8.8, l=30 mm, çelik üye, 8 cıvata, 60 bar x 160 mm):
        #   nominal n_proof = 1.213 -> maks. ön-yükle 0.988 (cıvata proof
        #   dayanımını AŞIYOR); nominal n_0 = 2.006 -> min. ön-yükle 1.505.
        u = self.TORQUE_PRELOAD_UNCERTAINTY
        F_i_max = (1.0 + u) * F_i
        F_i_min = (1.0 - u) * F_i
        if self.temperature_k is not None:
            # Isınan birleşim: farklı genleşme iki uçta da güvensiz yönüyle.
            isi = self.thermal_preload()
            F_i_max = F_i_max + max(isi['change_N'], 0.0)
            F_i_min = min(F_i_min, isi['retained']
                          * (F_i_min + isi['change_N']))
        F_bolt_max = bolt_force_after_separation(      # kritik: akma/proof
            F_i_max + C * P_bolt, P_bolt)
        F_member_min = F_i_min - (1.0 - Cs) * P_bolt   # kritik: ayrılma
        pry = None
        if self._prying is not None:
            # Üç ön yükün her birinde ön yük doğrusu ⟷ kaldıraç, büyüğü.
            pry = {ad: self.bolt_force_with_prying(P_bolt, f, C, st)
                   for ad, f in (('nominal', F_i), ('max', F_i_max),
                                 ('min', F_i_min))}
            if pry['nominal']['bolt_force_n'] is None:
                raise ValueError(
                    'the ring-flange prying model needs the load to enter '
                    'inside the bolt circle (load_radius_mm < '
                    'bolt_radius_mm)')
            F_bolt = pry['nominal']['bolt_force_n']
            F_bolt_max = max(v['bolt_force_n'] for v in pry.values())

        sigma_bolt = F_bolt / A_t
        n_proof = S_p / sigma_bolt if sigma_bolt > 0 else float('inf')
        sigma_bolt_max = F_bolt_max / A_t
        n_proof_min = (S_p / sigma_bolt_max if sigma_bolt_max > 0
                       else float('inf'))
        if C * P_bolt > 0:
            n_overload = (S_p * A_t - F_i) / (C * P_bolt)   # Eq. 8-29
            # Aşırı-yük faktörü de maksimum ön-yükte en düşüktür; ön-yük
            # zaten proof yükünü aşıyorsa faktör negatife düşer -> 0'da kırp.
            n_overload_min = max((S_p * A_t - F_i_max) / (C * P_bolt), 0.0)
        else:
            n_overload = float('inf')
            n_overload_min = float('inf') if S_p * A_t > F_i_max else 0.0
        if P_bolt * (1.0 - Cs) > 0:
            n_separation = F_i / (P_bolt * (1.0 - Cs))      # Eq. 8-30
            n_separation_min = F_i_min / (P_bolt * (1.0 - Cs))
        else:
            n_separation = float('inf')
            n_separation_min = float('inf')
        # Ayrılma kararı MİNİMUM ön-yükte verilir (konservatif; F031).
        separated = bool(F_member_min <= 0.0)
        separated_nominal = bool(F_member <= 0.0)
        # Eq. 8-29 kapalı birleşim içindir. Birleşim bu yükte açıksa cıvata
        # yükün tamamını taşır; proof yüküne kalan pay S_p A_t / P'dir.
        if separated and P_bolt > 0:
            n_overload_min = min(n_overload_min, S_p * A_t / P_bolt)
        if separated_nominal and P_bolt > 0:
            n_overload = min(n_overload, S_p * A_t / P_bolt)

        # --- P5B1-14 (ÖH D15 / a3): ÜYE EZİLMESİ / YATAK GERİLMESİ -------
        # ÖLÇÜLDÜ (``a3/once.json``; M24 / 12.9 / 8 cıvata / 60 bar x 160 mm):
        # magnezyum üyede (akma 220 MPa) modül 330,4 kN cıvata yükü ve
        # 1232,676 N·m tork ÖNERİYOR, ama çıktının hiçbir yerinde
        # ``bearing``/``crush`` geçen TEK bir alan yok (düz anahtar taraması:
        # 0 eşleşme) ve ``assumptions`` listesinde de beyan yok. Yani
        # modelin kapsamadığı bir yetmezlik modu vardı ve o modun
        # YÖNETTİĞİ bir malzemede tam bir tork reçetesi yayımlanıyordu.
        # Onarım BEYAN DEĞİL MODELDİR: yatak gerilmesi gerçekten hesaplanır.
        #
        #   A_yatak = pi/4 (d_w^2 - d_h^2)    [ISO 4014 d_w, ISO 273 delik]
        #   sigma_yatak = F_civata_max / A_yatak
        #   SF = uye_akma / sigma_yatak       [VDI 2230 Blatt 1 §5.5.4]
        d_w = BOLT_BEARING_FACE_DIAMETER_MM.get(self.size)
        d_h = BOLT_CLEARANCE_HOLE_DIAMETER_MM.get(self.size)
        member_yield = self._member.get('yield_strength')
        if d_w and d_h and d_w > d_h and member_yield:
            A_bearing = np.pi / 4.0 * ((d_w * 1e-3) ** 2 - (d_h * 1e-3) ** 2)
            sigma_bearing = F_bolt_max / A_bearing
            n_bearing = float(member_yield) / sigma_bearing
            bearing = {
                'bearing_face_diameter_mm': d_w,
                'clearance_hole_diameter_mm': d_h,
                'bearing_area_mm2': A_bearing * 1e6,
                'bearing_stress_MPa': sigma_bearing / 1e6,
                'member_yield_strength_MPa': float(member_yield) / 1e6,
                'bearing_safety_factor': n_bearing,
                'member_crushing': bool(n_bearing < 1.0),
                'basis': (
                    'sigma_bearing = bolt load at MAXIMUM preload / the '
                    'annulus between the ISO 4014 bearing face (d_w) and the '
                    'ISO 273 medium clearance hole (d_h); compared with the '
                    'clamped member yield strength (VDI 2230 Blatt 1 '
                    'Sec. 5.5.4). A washer or a larger bearing face raises '
                    'this factor; this model assumes NO washer.'),
            }
        else:
            bearing = {
                'bearing_face_diameter_mm': d_w,
                'clearance_hole_diameter_mm': d_h,
                'bearing_area_mm2': None,
                'bearing_stress_MPa': None,
                'member_yield_strength_MPa': (
                    None if not member_yield else float(member_yield) / 1e6),
                'bearing_safety_factor': None,
                'member_crushing': None,
                'basis': (
                    'NOT EVALUATED: no ISO 4014 bearing-face / ISO 273 hole '
                    'entry or no member yield strength for this combination, '
                    'so member crushing was not checked. This is not a '
                    'statement that the member does not crush.'),
            }

        warnings = list(st['notes'])
        if bearing['member_crushing']:
            warnings.append(
                'MEMBER CRUSHING: bearing stress under the bolt head '
                f'({bearing["bearing_stress_MPa"]:.1f} MPa at maximum '
                f'preload) exceeds the clamped member yield strength '
                f'({bearing["member_yield_strength_MPa"]:.1f} MPa, '
                f'{self.member_material}). The recommended torque cannot be '
                'applied as-is: embed a washer, enlarge the bearing face, '
                'or reduce preload. The preload will also relax as the '
                'member embeds, which invalidates the separation margin '
                'computed above.')
        elif (bearing['bearing_safety_factor'] is not None
                and bearing['bearing_safety_factor'] < 1.5):
            warnings.append(
                f'Bearing safety factor {bearing["bearing_safety_factor"]:.2f} '
                '< 1.5 against member yield: local embedding is likely and '
                'will relax the preload')
        elif bearing['bearing_safety_factor'] is None:
            warnings.append(
                'Member bearing/crushing was NOT evaluated for this bolt '
                'size or member material — see bearing.basis')
        if self.props['stainless'] and self.d_mm > 20.0:
            warnings.append(
                'A2-70 property class is commonly limited to <= M20 '
                '(cold-worked austenitic, ISO 3506-1); verify supplier '
                'certificate for larger sizes')
        if separated or n_separation_min < SEPARATION_SF_ACCEPTANCE_LIMIT:
            warnings.append(
                'JOINT SEPARATION: external load exceeds preload capacity at '
                f'minimum preload ({(1.0 - u) * 100:.0f}% of nominal) — '
                'increase bolt count/size or preload')
        elif n_separation_min < 1.5:
            warnings.append(
                f'Separation factor {n_separation_min:.2f} < 1.5 at minimum '
                f'preload ({(1.0 - u) * 100:.0f}% of nominal) — low margin '
                f'against joint opening')
        if n_proof_min < PROOF_SF_ACCEPTANCE_LIMIT:
            warnings.append(
                f'Bolt stress exceeds proof strength at maximum preload '
                f'({(1.0 + u) * 100:.0f}% of nominal, torque-control scatter, '
                f'NASA-STD-5020A Sec. 6.2): proof SF = {n_proof_min:.3f} — '
                'increase bolt size/class or use a preload-indicating method')
        if n_overload_min < 1.0:
            warnings.append(
                'Bolt exceeds proof strength under external load at maximum '
                'preload — increase bolt size/class')

        out = {
            'bolt': {
                'size': self.size,
                'property_class': self.property_class,
                'count': self.bolt_count,
                'nominal_diameter_mm': self.d_mm,
                'stress_area_mm2': self.A_t_mm2,
                'proof_strength_MPa': S_p / 1e6,
                'yield_strength_MPa': self.props['S_y'] / 1e6,
                'ultimate_strength_MPa': self.props['S_u'] / 1e6,
                'strength_source': self.props['source'],
            },
            'preload': {
                'proof_load_N': pre['proof_load_N'],
                'preload_N': F_i,
                # F031: tork saçılımı bandı (SF'lerde fiilen kullanılan uçlar)
                'preload_min_N': F_i_min,
                'preload_max_N': F_i_max,
                'preload_scatter_fraction': u,
                'preload_fraction_of_proof': pre['preload_fraction'],
                'basis': ('reusable connection, F_i = 0.75*F_p'
                          if self.reusable else
                          'permanent connection, F_i = 0.90*F_p')
                         + ' (Shigley 10th ed. Sec. 8-7)',
            },
            'torque': tq,
            'stiffness': {
                'k_bolt_N_per_m': st['k_bolt_N_per_m'],
                'k_member_N_per_m': st['k_member_N_per_m'],
                'joint_constant_C': st['joint_constant_C'],
                'member_material': self.member_material,
                'model': ('k_b = A_t*E_b/l (fully threaded, simple); '
                          'k_m = Wileman exponential fit '
                          '(Shigley Eq. 8-23, Table 8-8)'),
            },
            'loads': {
                'pressure_bar': (pressure_pa / 1e5
                                 if pressure_pa is not None else None),
                'total_external_load_N': total_load,
                'external_load_per_bolt_N': P_bolt,
                'bolt_total_load_N': F_bolt,
                # Açılan birleşimde sıkışma kalmaz (eksi kuvvet yoktur).
                'member_clamp_load_N': max(F_member, 0.0),
                # F031: saçılım uçlarındaki kritik yükler
                'bolt_total_load_max_preload_N': F_bolt_max,
                'member_clamp_load_min_preload_N': max(F_member_min, 0.0),
            },
            'safety_factors': {
                # Nominal ön-yükle (geriye dönük alanlar):
                'proof_SF': n_proof,               # S_p*A_t / F_bolt (Eq. 8-28)
                'overload_factor_nL': n_overload,  # Eq. 8-29
                'separation_factor_n0': n_separation,  # Eq. 8-30
                # YÖNETEN değerler (F031, NASA-STD-5020A Sec. 6.2):
                # proof/akma -> maksimum ön-yük, ayrılma -> minimum ön-yük.
                'proof_SF_min': n_proof_min,
                'overload_factor_nL_min': n_overload_min,
                'separation_factor_n0_min': n_separation_min,
                'governing_basis': (
                    'proof/yield evaluated at maximum preload '
                    f'(+{u * 100:.0f}%), separation at minimum preload '
                    f'(-{u * 100:.0f}%) per NASA-STD-5020A Sec. 6.2 / '
                    'Shigley Sec. 8-8'),
            },
            'separation': {
                # Karar minimum ön-yükte verilir (konservatif, F031).
                'separated': separated,
                'separated_nominal_preload': separated_nominal,
                'separation_load_per_bolt_N': (
                    F_i_min / (1.0 - Cs) if Cs < 1.0 else float('inf')),
                'separation_load_per_bolt_nominal_N': (
                    F_i / (1.0 - Cs) if Cs < 1.0 else float('inf')),
                'margin': n_separation_min,
                'margin_nominal': n_separation,
            },
            # P5B1-14: üye ezilmesi artık MODELLENİR (beyan değil, hesap).
            'bearing': bearing,
            'warnings': warnings,
            'assumptions': [
                'Axial, concentric loading; no prying action',
                'Fully threaded bolt stiffness k_b = A_t*E_b/l (approximate)',
                'Member bearing (crushing) is checked WITHOUT a washer: the '
                'bearing annulus is the ISO 4014 head face against the '
                'ISO 273 medium clearance hole. A hardened washer enlarges '
                'that annulus and raises bearing.bearing_safety_factor',
                'No gasket (metal-to-metal or o-ring face seal joint); '
                'a soft gasket invalidates the Wileman member stiffness',
                'Preload from torque control scatters about +/-25% '
                '(Shigley Sec. 8-8); proof/yield safety is evaluated at the '
                'upper bound and separation at the lower bound '
                '(NASA-STD-5020A Sec. 6.2)',
            ],
            'source': ('Shigley\'s Mechanical Engineering Design 10th ed. '
                       'Ch. 8; ISO 898-1:2013; ISO 3506-1; Wileman et al. '
                       '(1991) J. Mech. Design 113'),
        }
        if self._lif is not None or pry is not None:
            out['load_path'] = {
                'load_introduction': self._lif,
                'bolt_load_share': C,
                'separation_load_share': Cs,
                'prying': pry,
                'bolt_overload_note': (
                    None if pry is None else
                    'overload_factor_nL follows the preload line only; with '
                    'prying use proof_SF_min'),
                'sources': [LOAD_PATH_SOURCES[k] for k, v in (
                    ('load_introduction', self._lif), ('prying', pry))
                    if v is not None]}
            if pry is not None:
                out['assumptions'][0] = (
                    'Axial loading inside the bolt circle; heel contact at '
                    'the flange outer edge (prying) is included')
        return out


def analyze_bolted_joint(pressure_bar: float, seal_diameter_mm: float,
                         bolt_count: int, size: str = 'M8',
                         property_class: str = '8.8',
                         grip_length_mm: float = 20.0,
                         member_material: Optional[str] = None,
                         lubricated: bool = False,
                         reusable: bool = True,
                         external_axial_load_n: Optional[float] = None,
                         load_introduction: Optional[Dict] = None,
                         prying: Optional[Dict] = None,
                         temperature_k: Optional[float] = None) -> Dict:
    """Tek çağrılık kolaylık sarmalayıcısı (gelecekteki endpoint için).

    BoltedJointAnalyzer kurar ve analyze() sonucunu döndürür.
    """
    analyzer = BoltedJointAnalyzer(
        size=size, property_class=property_class, bolt_count=bolt_count,
        grip_length_mm=grip_length_mm, member_material=member_material,
        lubricated=lubricated, reusable=reusable,
        load_introduction=load_introduction, prying=prying,
        temperature_k=temperature_k)
    return analyzer.analyze(pressure_bar=pressure_bar,
                            seal_diameter_mm=seal_diameter_mm,
                            external_axial_load_n=external_axial_load_n)
