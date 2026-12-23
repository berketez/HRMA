"""Kayit -> motor kosusu esleme katmani (v2.5.0 G2, korelasyon kosucusu).

Dogrulama kayitlari (hrma/data/validation_records/, SCHEMA.md) sayilari
ORIJINAL birimleriyle, birim-ekli anahtar adlariyla tasir
("thrust_kgf", "chamber_pressure_psia", ...). Birim donusumu KAYIT GIRERKEN
DEGIL, burada yapilir (SCHEMA.md ilke 5). Bu modul:

1. Birim-ekli anahtarlari SI'ya cevirir (``convert_block`` / ``to_si``).
2. Motor tipi basina bir adaptorle kayittaki inputs+geometry+propellants
   bloklarindan HRMA motor kurucu argumanlarini uretir, motoru kosturur ve
   kayittaki ``measured`` anahtarlarina karsilik gelen tahminleri cikarir.
3. record_type farkindaligi (v1):
   - static_fire / flight / motor_test / engine_test -> tam motor kosusu
   - engine_spec / engine_test_point                 -> nokta kiyas kosusu
   - strand_burn_rate                                -> motor kosusu YOK;
     HRMA'nin Saint-Robert a-n modeliyle r(P) noktasal kiyas
   - campaign_statistics / regression_correlation    -> v1'de desteklenmez;
     'not_supported' durumuyla raporlanir (sessiz dusme yok)
   Bu turlerin tamami v2.5.0 G3'ten beri experiment_db.RECORD_TYPES icinde
   birinci sinif sema degerleridir (eski tags-icinde-tasima gecici cozumu
   kayitlarda record_type alanina tasindi).

Durum etiketleri: 'ok' | 'insufficient_inputs' | 'not_supported'.
Eksik girdili kayit HATA degil 'insufficient_inputs' etiketi alir; motor
kosusu sirasinda patlayan kayit istisnayi YUKARI birakir (kosucu 'runner_error'
etiketiyle yakalar).

Dongusellik durusu: adaptor, motor girdisi olarak TUKETTIGI measured
anahtarlarini ``consumed_measured`` listesinde; tuketilen girdilerin aritmetik
turevi olan buyuklukleri ``derived_bases`` listesinde acikca bildirir — kosucu
bunlari skorlamaz. Varsayilan degerle kapatilan girdiler ``assumed_defaults``
sozlugunde gorunur (durustluk: karsilastirmanin varsayimlari gizlenmez).
Skorlanan ama BAGIMSIZ tahmin sayilamayacak buyuklukler ``quantity_flags``
sozlugunde makine-okunur isaretlenir ('in_sample': fitin kendi kaynak veri
seti; 'weak_evidence': tuketilen olcumden turetilmis tutarlilik kontrolu) —
kosucu bu bayraklari hucre istatistigine ve markdown ozetine tasir (F007).

Determinizm: adaptorler saf fonksiyondur; ayni kayit ayni tahmin. Rastgelelik
ve ag erisimi yoktur (sivi motor yolu propellant_data enjeksiyonu ile AGSIZ
kosar; G1 tembel-kurucu garantisi).
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from hrma.constants import G_0, IN_M, LB_KG, P_SEA_LEVEL_PA, PA_PER_PSI

__all__ = [
    "ADAPTER_VERSION",
    "UNIT_TO_SI",
    "DIMENSIONLESS_BASES",
    "BASE_ALIASES",
    "FULL_RUN_RECORD_TYPES",
    "ENGINE_POINT_RECORD_TYPES",
    "SKIP_V1_RECORD_TYPES",
    "split_quantity_key",
    "to_si",
    "convert_block",
    "adapt_record",
]

ADAPTER_VERSION = "1"

# --- Birim tablosu: anahtar soneki -> SI carpani -----------------------------
# Kaynak donusum sabitleri: 1 kgf = 9.80665 N (BIPM); 1 lbf = 4.4482216152605 N
# (NIST SP 811); 1 psi = 6894.757293168 Pa; 1 in = 0.0254 m (tam); 1 atm =
# 101325 Pa; 1 lb = 0.45359237 kg (tam). g/cm^2.s -> kg/m^2.s carpani 10.
UNIT_TO_SI: Dict[str, float] = {
    # basinc -> Pa
    "pa": 1.0,
    "kpa": 1e3,
    "mpa": 1e6,
    "bar": 1e5,
    "atm": P_SEA_LEVEL_PA,   # atm TANIMI merkezden (OH-D26-01)
    # P15B2-10: psi TANIMI merkezden (1 lbf/in^2, kesin tanımlardan türetilir);
    # tablodaki yorum satırında yazan 6894,757293168 ile BİT-AYNIdır.
    "psia": PA_PER_PSI,
    "psi": PA_PER_PSI,
    # kuvvet -> N
    "n": 1.0,
    "kn": 1e3,
    "kgf": G_0,        # kgf TANIMI 1 kg x g_0 (ÖH P10B3-10, tek kaynak)
    "lbf": 4.4482216152605,
    # kutle debisi -> kg/s
    "kgps": 1.0,
    "gps": 1e-3,
    # P15B2-10 kuyruğu (ÖH D30 / fix-29a): lb ve in TANIMLARI da
    # merkezden okunur. Değerler BİT-AYNI (0,45359237 ve 0,0254 tam
    # tanımlardır); değişen tek şey ikinci tanım noktasının kalkmasıdır.
    "lbps": LB_KG,
    # uzunluk -> m
    "m": 1.0,
    "cm": 1e-2,
    "mm": 1e-3,
    "in": IN_M,
    "ft": 0.3048,
    # kutle -> kg
    "kg": 1.0,
    "g": 1e-3,
    "lb": LB_KG,
    # zaman / Isp -> s
    "s": 1.0,
    # hiz -> m/s
    "mps": 1.0,
    "mmps": 1e-3,
    "cmps": 1e-2,
    "inps": IN_M,
    # kutle akisi -> kg/(m^2.s)
    "kgpm2s": 1.0,
    "gpcm2s": 10.0,
    # impuls -> N.s
    "ns": 1.0,
    "kns": 1e3,
    "lbfs": 4.4482216152605,
    # yogunluk -> kg/m^3
    "kgpm3": 1.0,
    "gpcc": 1000.0,
    # alan -> m^2
    "m2": 1.0,
    "cm2": 1e-4,
    "mm2": 1e-6,
    "in2": 0.00064516,
    # N/cm2: NASA-CR-158815 tablolarinin birincil basinc birimi
    # (V307/KATI-DOGRULAMA kalem 3).
    "npcm2": 1e4,
}

# En uzun sonek once denenir ("_mps" "_s"den once yakalansin diye).
_SUFFIXES_BY_LEN = sorted(UNIT_TO_SI, key=len, reverse=True)

# Soneksiz, boyutsuz kabul edilen taban adlar (SCHEMA.md orneklerinden).
DIMENSIONLESS_BASES = frozenset({
    "of_ratio",
    "mixture_ratio",
    "expansion_ratio",
    "eta_c_star",
    "n_segments",
    "n_ports",
    "port_to_throat_ratio",
})

# Taban ad esanlamlilari (sonek soyulduktan SONRA uygulanir).
BASE_ALIASES: Dict[str, str] = {
    "mixture_ratio": "of_ratio",
    "rdot": "regression_rate",
    "regression_rate_avg": "regression_rate",
    "specific_impulse": "isp",
    "isp_sea_level": "isp_sl",
    "isp_vacuum": "isp_vac",
    "thrust_avg": "thrust_mean",
    "average_thrust": "thrust_mean",
    "thrust_max": "thrust_peak",
    "max_thrust": "thrust_peak",
    "peak_thrust": "thrust_peak",
    "impulse_total": "total_impulse",
    "chamber_pressure_max": "chamber_pressure_peak",
    "pressure_max": "chamber_pressure_peak",
    "max_pressure": "chamber_pressure_peak",
    # Enjektör yüzü basıncı, motor testlerinde oda basıncının STANDART ölçüm
    # noktasıdır (basınç ölçeri oraya konur; RL10 CR-190786 Tablo 1-5 bu
    # sütunu böyle verir). Yığılma kaybı nedeniyle enjektör yüzü basıncı,
    # lüle girişindeki durgunluk basıncından tipik olarak %1-2 yüksektir
    # (Sutton & Biblarz 9. baskı Böl. 8) — ön tasarım karşılaştırması için
    # bu fark ihmal edilebilir ve adapter_notes'ta belirtilir.
    # 2026-07-23'e kadar bu takma ad yoktu ve RL10'un BEŞ gerçek ateşleme
    # kaydı "chamber_pressure eksik" diye eleniyordu.
    "chamber_pressure_injector_face": "chamber_pressure",
    "nozzle_expansion_ratio": "expansion_ratio",
}

FULL_RUN_RECORD_TYPES = frozenset({
    "static_fire", "flight", "motor_test", "engine_test",
})
# Nokta kiyas yolu: engine_spec (kamu spec'i) + engine_test_point (motor
# testi nokta olcumu, or. RL10 CR-190786 Tablo 1-5) ayni adaptore gider.
ENGINE_POINT_RECORD_TYPES = frozenset({
    "engine_spec", "engine_test_point",
})
SKIP_V1_RECORD_TYPES = frozenset({
    "campaign_statistics", "regression_correlation",
})

# Hibrit Pc/F sabit-nokta iterasyonu (bkz. _run_hybrid docstring).
# Yakinsama orani ~0.5/iter gozlendi; 1e-4 bagil kalinti Pc'yi %0.01'e
# kilitler — olcum belirsizliklerinin (%0.1+) cok altinda, yeterli.
_HYBRID_MAX_ITER = 12
_HYBRID_RTOL = 1e-4

# --- F022 (2026-07-27): hibritte cebirsel kopya zinciri ----------------------
# thrust = mdot_kayit * g0 * Isp_model oldugu icin thrust hatasi isp hatasiyla
# CEBIRSEL olarak aynidir (deney kaynaklari Isp'yi zaten F/(mdot*g0) diye
# tanimlar; tam DB olcumu: 18 ortak testte |isp_err - thrust_err| maks 0.055
# yuzde puani). thrust_mean ayni sayinin kopyasi, total_impulse = thrust *
# (tuketilen burn_time) ucuncu kopyadir. Zincirdeki ILK olculen buyukluk
# skorlanir, kalanlar derived_bases ile skor disi birakilir — modulun kendi
# ilkesi: 'tuketilen girdilerin aritmetik turevleri skorlanmaz' (docstring;
# ayni ilke _run_liquid::thrust_vac icin zaten uygulaniyordu). Genel ilke:
# Oberkampf & Roy, 'Verification and Validation in Scientific Computing',
# CUP 2010, Bol. 12 (bagimli ciktilar ayri dogrulama metrigi sayilmaz).
_HYBRID_ALGEBRAIC_COPY_CHAIN = ("isp", "thrust", "thrust_mean",
                                "total_impulse")

# --- F022'nin kati karsiligi (2026-08-19, F3 kapanis olcumu) -----------------
# Kati static-fire kayitlarinda total_impulse = m_p * g0 * Isp zinciri iki
# tarafta da tamdir (Nakka Kappa uclusunde bilesim farki <= 0.5 yuzde puani
# olculdu; tests/test_f3_yayimlanmis_korelasyon.py). Ayni Oberkampf & Roy
# ilkesi: bagimli ciktilar ayri dogrulama metrigi sayilmaz. thrust_peak
# ZINCIRDE DEGIL — tepe, egri SEKLININ bagimsiz kanitidir; propellant_mass
# ve burn_time de bagimsiz skorlanir (zincir yalniz carpimlarini tasir).
_SOLID_ALGEBRAIC_COPY_CHAIN = ("isp", "total_impulse")

# --- F007 eki (2026-07-27): hibrit regresyon fitlerinin kaynak kampanyalari --
# HYBRID_REGRESSION_COEFFICIENTS (hrma/data/propellant_database.py) a-n
# fitlerinin geldigi yayinlar (o dosyanin kendi kaynak yorumlarindan):
#   htpb/abs : Doran et al., AIAA 2007-5352 (HTPB/N2O)
#   paraffin : Karabeyoglu et al., JPP 20(6) 2004 / Zilliac & Karabeyoglu,
#              AIAA 2006-4504 (ayni Stanford SP-1a kampanyasi; DB'deki
#              'karabeyoglu2003' kayitlari bu kampanyanin verisidir)
#   pe/pmma  : Zilliac & Karabeyoglu, AIAA 2006-4504 Tablo 2 derlemesi
# Bir kaydin test_id'si veya kaynak kunyesi bu belirteclerden birini
# iceriyorsa, o kaydin regression_rate skoru KENDI fit veri setine karsi
# olculuyor demektir -> 'in_sample' bayragi (veri sizintisi tespiti; tam DB
# olcumu: hybrid regression_rate hucresinin 17/35 girisi karabeyoglu2003).
_HYBRID_FIT_SOURCE_TOKENS = {
    "htpb": ("doran",),
    "abs": ("doran",),
    "paraffin": ("karabeyoglu", "zilliac"),
    "pe": ("zilliac",),
    "pmma": ("zilliac", "greiner", "federick"),
}


# --- Birim cevirisi ----------------------------------------------------------

def split_quantity_key(key: str) -> Tuple[str, Optional[str]]:
    """Birim-ekli anahtari (taban_ad, sonek) olarak ayirir.

    'thrust_kgf' -> ('thrust', 'kgf'); 'of_ratio' -> ('of_ratio', None).
    Sonek eslesmesi buyuk/kucuk duyarsizdir; en uzun sonek once denenir.
    """
    lk = key.lower()
    for suffix in _SUFFIXES_BY_LEN:
        if lk.endswith("_" + suffix):
            base = lk[: -(len(suffix) + 1)]
            if base:
                return base, suffix
    return lk, None


def to_si(key: str, value: Any) -> Tuple[str, Optional[float]]:
    """(kanonik_taban_ad, SI_deger) dondurur; cevrilemeyen anahtar icin None.

    Bilinmeyen sonekli bir sayi ASLA 'SI kabul edilip' skorlanmaz — None doner
    ve kosucu bu anahtari 'unknown_unit' olarak raporlar (sessiz yanlis birim
    yerine acik bosluk).
    """
    base, suffix = split_quantity_key(key)
    base = BASE_ALIASES.get(base, base)
    if suffix is not None:
        return base, float(value) * UNIT_TO_SI[suffix]
    if base in DIMENSIONLESS_BASES:
        return base, float(value)
    return base, None


def convert_block(block: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Bir kayit blogunu (inputs/geometry/measured/propellants) SI'ya cevirir.

    Dondurulen sozluk:
      'si'          : {taban_ad: SI_deger}  (yalniz cevrilebilen sayilar)
      'unconverted' : [orijinal_anahtar]    (sayisal ama birimi COZULEMEDI)
      'duplicate_base': [orijinal_anahtar]  (birim COZULDU ama taban ad dolu)
      'null'        : [taban_ad]            (degeri null — olculmemis)
      'curves'      : [taban_ad]            (egri objesi; v1'de skorlanmaz)
      'text'        : {anahtar: deger}      (metin/bool alanlar, ör. grain_geometry)

    ÖH D29 / app-api-dogrulama a1 · defter P10B2-11 — İKİ SEBEP, İKİ AD.
    ``unconverted`` eskiden İKİ AYRI olayı tek isim altında topluyordu ve
    koşucu ikisini de ``unknown_unit`` diye raporluyordu. ÖLÇÜLDÜ (taban
    ``4c27fa51``, ``once.json`` -> ``P10B2-11``): ``chamber_pressure_psia``
    (birimi BİLİNEN, taban adı ``chamber_pressure_bar`` ile ÇAKIŞAN) ile
    ``combustion_temperature_f`` (birimi gerçekten bilinmeyen) AYNI listeye
    ve aynı ``unknown_unit`` durumuna düşüyordu. İki olayın kullanıcı için
    anlamı ve çözümü ZITTIR: birincisinde kayıt aynı büyüklüğü iki kez
    bildirmiştir (hangisinin geçerli olduğu belirsizdir — kayıt düzeltilir),
    ikincisinde birim tablosuna sonek eklenmesi gerekir. ``unconverted``
    artık YALNIZ ikinci sınıfı taşır; çakışma ``duplicate_base``e gider.
    """
    out: Dict[str, Any] = {
        "si": {}, "unconverted": [], "duplicate_base": [], "null": [],
        "curves": [], "text": {},
    }
    if not block:
        return out
    for key, value in block.items():
        base, _ = split_quantity_key(key)
        base = BASE_ALIASES.get(base, base)
        if value is None:
            out["null"].append(base)
            continue
        if isinstance(value, dict):
            out["curves"].append(base)
            continue
        if isinstance(value, bool) or isinstance(value, str):
            out["text"][key] = value
            continue
        cbase, si = to_si(key, value)
        if si is None:
            out["unconverted"].append(key)          # birim COZULEMEDI
        elif cbase in out["si"]:
            out["duplicate_base"].append(key)       # taban ad ZATEN DOLU
        else:
            out["si"][cbase] = si
    return out


# --- Ortak yardimcilar -------------------------------------------------------

def _base_result(record: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "adapter_version": ADAPTER_VERSION,
        "test_id": record.get("test_id"),
        "motor_type": record.get("motor_type"),
        "record_type": record.get("record_type", "static_fire"),
        "status": "ok",
        "reason": None,
        "missing": [],
        # P10B2-02 (2026-08-28): ``missing`` TEK bir sınıfı anlatıyordu ama
        # iki sınıfı birden taşıyordu. ``missing_detail`` o kümeyi ikiye
        # ayırır: değer GERÇEKTEN yok mu, yoksa kayıtta duruyor da birim
        # soneki mi çözülemiyor. Ayrıntılı liste EK alandır; ``missing``
        # birebir aynıdır (koşucunun ``insufficient_inputs`` listesi ve
        # mevcut bekçiler etkilenmez).
        "missing_detail": [],
        "predictions": {},
        "measured_si": {},
        "measured_null": [],
        "measured_curves": [],
        "measured_unconverted": [],
        # P10B2-11: birimi cozulemeyen anahtar (yukarisi) ile ayni buyuklugu
        # ikinci kez bildiren anahtar (asagisi) AYRI raporlanir.
        "measured_duplicate_base": [],
        "input_bases": [],
        "consumed_measured": [],
        "derived_bases": [],
        "assumed_defaults": {},
        "adapter_notes": [],
        # F007 (2026-07-27): makine-okunur skor bayraklari {taban_ad: [bayrak]}.
        # 'in_sample'      -> skor, fitin kendi kaynak veri setine karsi
        #                     (implementasyon dogrulamasi, bagimsiz tahmin degil)
        # 'weak_evidence'  -> skor, tuketilen olcumden turetilmis tutarlilik
        #                     kontrolu. Onceden bu bilgi yalniz serbest-metin
        #                     adapter_notes'taydi ve _aggregate/to_markdown'a
        #                     HIC tasinmiyordu (fizik denetimi F007).
        "quantity_flags": {},
        "convergence": None,
    }


def _cozulemeyen_birim_anahtarlari(base: str,
                                   bloklar: Tuple[Dict[str, Any], ...]
                                   ) -> List[str]:
    """``base`` için kayıtta DURAN ama birimi çözülemeyen özgün anahtarlar.

    ``convert_block``, birimi çözülemeyen anahtarı ÖZGÜN adıyla
    ``unconverted`` listesine koyar ("mdot_ox_lbmps"); taban ad
    çıkarılamadığı için bu sayı hiçbir yerde "mdot_ox" diye görünmez.
    Bağlantı önek eşlemesiyle kurulur: anahtarın kendisi taban ada eşitse ya
    da "taban_" ile başlıyorsa o tabana ait sayılır.
    """
    hits: List[str] = []
    for blok in bloklar:
        for key in blok.get("unconverted", ()):
            lk = str(key).lower()
            if lk == base or lk.startswith(base + "_"):
                hits.append(key)
    return sorted(set(hits))


def _insufficient(result: Dict[str, Any], missing: List[str],
                  bloklar: Tuple[Dict[str, Any], ...] = ()) -> Dict[str, Any]:
    """Girdi yetersiz hükmü — GEREKÇE iki sınıfı ayırır (P10B2-02).

    ÖLÇÜLDÜ (2026-08-28, tam DB; kanıt ``once_korelasyon.json``): beş kayıtta
    ("hyb-amroc1993-htpb-lox-dm01-b1..b4", "hyb-knowles2004-htpb-lox-htt-002")
    gerekçe "gerekli girdiler eksik: ... mdot_ox ..." diyordu ama değer
    kayıtta DURUYOR: ``mdot_ox_lbmps: 619`` / ``mdot_ox_max_lbmps: 15.0``.
    Eksik olan şey değer değil, ``lbmps`` sonekinin ``UNIT_TO_SI`` tablosunda
    BULUNMAMASIDIR. Yanlış gerekçe yanlış iş emri üretiyordu: "deneyi tekrar
    ölç" ile "birim tablosuna sonek ekle" aynı cümleye sığınıyordu.

    Bu onarım birim tablosuna DOKUNMAZ (sonek eklemek beş kaydı koşturur ve
    yayımlanan istatistiği değiştirir — ayrı kalem, P10B2-11). Yalnızca
    hükmün GEREKÇESİ doğru sınıfı söyler; ``missing`` listesi birebir aynıdır.
    """
    result["status"] = "insufficient_inputs"
    eksik = sorted(missing)
    result["missing"] = eksik

    yok: List[str] = []
    birimsiz: List[str] = []
    detay: List[Dict[str, Any]] = []
    for base in eksik:
        anahtarlar = _cozulemeyen_birim_anahtarlari(base, bloklar)
        if anahtarlar:
            birimsiz.append(base)
            detay.append({"field": base, "reason": "unit_unresolved",
                          "record_keys": anahtarlar})
        else:
            yok.append(base)
            detay.append({"field": base, "reason": "value_absent",
                          "record_keys": []})
    result["missing_detail"] = detay

    parcalar = []
    if yok:
        # Metnin bu yarısı DEĞİŞMEDİ: birim sorunu olmayan kayıtlarda
        # gerekçe birebir eskisi gibi kalır.
        parcalar.append("kayitta motor kosusu icin gerekli girdiler eksik: "
                        + ", ".join(yok))
    if birimsiz:
        cift = ", ".join(
            f"{d['field']} <- {'/'.join(d['record_keys'])}"
            for d in detay if d["reason"] == "unit_unresolved")
        parcalar.append(
            "kayitta DEGER VAR ama birim soneki cozulemedi (deger yok "
            "sayilmadi; sonek UNIT_TO_SI tablosunda yok): " + cift)
    result["reason"] = "; ".join(parcalar)
    return result


def _not_supported(record: Dict[str, Any], reason: str) -> Dict[str, Any]:
    result = _base_result(record)
    result["status"] = "not_supported"
    result["reason"] = reason
    return result


def _fill_measured(result: Dict[str, Any], meas: Dict[str, Any]) -> None:
    result["measured_si"] = dict(sorted(meas["si"].items()))
    result["measured_null"] = sorted(meas["null"])
    result["measured_curves"] = sorted(meas["curves"])
    result["measured_unconverted"] = sorted(meas["unconverted"])
    result["measured_duplicate_base"] = sorted(meas.get("duplicate_base", ()))


def _propellant_keys(record: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    prop = record.get("propellants") or {}
    fuel = prop.get("hrma_fuel_key") or prop.get("fuel")
    ox = prop.get("hrma_oxidizer_key") or prop.get("oxidizer")
    return (str(fuel).lower() if fuel else None,
            str(ox).lower() if ox else None)


def _propellant_si(record: Dict[str, Any]) -> Dict[str, float]:
    """propellants blogundaki sayisal, birim-ekli alanlar (ör. fuel_density_kgpm3)."""
    return convert_block(record.get("propellants") or {})["si"]


# --- Hibrit: tam motor kosusu ------------------------------------------------

def _run_hybrid(record: Dict[str, Any]) -> Dict[str, Any]:
    """Hibrit static-fire kaydini HybridRocketEngine ile kosar.

    HRMA hibrit motoru TASARIM yonlu calisir: (F, t_b, O/F, Pc, G_ox) alir,
    debiyi F/(g0.Isp) ile, bogazi mdot.c*/(Pc.Cd) ile BOYUTLANDIRIR. Deney
    kaydi ise (mdot_ox, geometri) verir. Eslesme kucuk bir sabit-nokta
    dongusuyle kurulur:

        F_{k+1}  = mdot_toplam_kayit * g0 * Isp_tahmin(k)
        Pc_{k+1} = Pc_k * A_bogaz_tahmin(k) / A_bogaz_kayit

    Yakinsadiginda motorun ic debisi kayittaki mdot_ox ile, bogaz capi
    kayittaki bogaz capiyla eslesir; Pc boylece OLCULEN Pc HIC KULLANILMADAN
    model zincirinden (termokimya c* + bogaz m-dengesinden) TAHMIN edilir.
    initial_gox = mdot_ox / A_port(kayit) verildigi icin motorun port capi da
    kayitla eslesir.

    O/F: deneyde olculen bir sonuctur ama motor termokimyasi icin girdi
    gerekir; kayit inputs'unda yoksa measured'dan TUKETILIR ve skor disi
    birakilir (consumed_measured). mdot_fuel = mdot_ox/O/F aritmetik kimlik
    oldugu icin derived_bases ile skor disidir.

    c* tahmini TEORIK denge c*'idir (eta_c_star uygulanmaz — kayitta test
    bazinda ayrisitirilmis verim yoktur; belirsizlik uydurulmaz). Olculen
    teslim c* ile kiyasta beklenen pozitif sapma adapter_notes'ta anilir.
    """
    from hrma.engines.combustion_analysis import CombustionAnalyzer
    from hrma.engines.hybrid_rocket_engine import HybridRocketEngine

    result = _base_result(record)
    inp = convert_block(record.get("inputs"))
    geo = convert_block(record.get("geometry"))
    meas = convert_block(record.get("measured"))
    prop_si = _propellant_si(record)
    fuel_key, ox_key = _propellant_keys(record)

    # 3.0.9 HİBRİT: kaynak basıncı GÖSTERGE (barg) bildirdiyse mutlak basınca
    # çevrilir; ortam basıncı kayıtta yoksa çevrim UYDURULMAZ, açık hata verilir.
    if geo["text"].get("chamber_pressure_reference") == "gauge":
        p_amb = inp["si"].get("ambient_pressure")
        if p_amb is None:
            raise ValueError(
                "chamber_pressure_reference='gauge' ama inputs'ta "
                "ambient_pressure yok; mutlak basınç hesaplanamaz")
        if "chamber_pressure" in meas["si"]:
            meas["si"]["chamber_pressure"] += p_amb
            result["adapter_notes"].append(
                "Kaynak oda basıncını gösterge bildirir; ölçüm mutlak basınca "
                f"çevrildi (+{p_amb / 1e5:.3f} bar).")

    _fill_measured(result, meas)
    result["input_bases"] = sorted(inp["si"])

    def _from_inputs_or_measured(base: str) -> Optional[float]:
        """Girdiyi once inputs'tan, yoksa measured'dan (TUKETEREK) al."""
        if base in inp["si"]:
            return inp["si"][base]
        if base in meas["si"]:
            result["consumed_measured"].append(base)
            return meas["si"][base]
        return None

    mdot_ox = _from_inputs_or_measured("mdot_ox")
    burn_time = _from_inputs_or_measured("burn_time")
    d_port = geo["si"].get("port_diameter_initial")
    # Bogaz: dogrudan cap; yoksa erozyon-oncesi baslangic capi; o da yoksa
    # bogaz alanindan turet (Hansen kayitlari throat_area_m2 verir).
    d_throat = geo["si"].get("throat_diameter")
    if d_throat is None:
        d_throat = geo["si"].get("throat_diameter_initial")
    if d_throat is None and "throat_area" in geo["si"]:
        d_throat = math.sqrt(4.0 * geo["si"]["throat_area"] / math.pi)

    of = _from_inputs_or_measured("of_ratio")
    if "of_ratio" in result["consumed_measured"]:
        # mdot_fuel = mdot_ox / O/F tuketilen O/F'nin aritmetik kimligidir
        result["derived_bases"].extend(["mdot_fuel", "mdot_total"])

    missing = []
    if mdot_ox is None:
        missing.append("mdot_ox")
    if burn_time is None:
        missing.append("burn_time")
    if of is None:
        missing.append("of_ratio")
    if d_port is None:
        missing.append("port_diameter_initial")
    if d_throat is None:
        missing.append("throat_diameter")
    if fuel_key is None:
        missing.append("hrma_fuel_key")
    if missing:
        return _insufficient(result, missing, (inp, geo, meas))

    if ox_key is None:
        ox_key = "n2o"
        result["assumed_defaults"]["oxidizer_type"] = "n2o"

    a_port = math.pi / 4.0 * d_port ** 2
    a_throat = math.pi / 4.0 * d_throat ** 2
    g_ox = mdot_ox / a_port  # kg/m^2.s — kayit geometrisinden, olcum degil
    mdot_total = mdot_ox * (1.0 + of) / of

    ambient_pa = inp["si"].get("ambient_pressure")
    if ambient_pa is None:
        ambient_bar = 1.0
        result["assumed_defaults"]["ambient_pressure_bar"] = 1.0
    else:
        ambient_bar = ambient_pa / 1e5

    expansion_ratio = geo["si"].get("expansion_ratio")
    if expansion_ratio is None:
        result["assumed_defaults"]["expansion_ratio"] = (
            "auto (HRMA deniz-seviyesi optimal genisleme)")

    rho_f = prop_si.get("fuel_density")
    if rho_f is None:
        result["assumed_defaults"]["fuel_density"] = (
            "HRMA yakit tablosu varsayilani")

    result["adapter_notes"].append(
        "c* tahmini teorik denge c*'idir (eta_c_star uygulanmadi; kayitta "
        "test bazli verim yok). Teslim c* olcumune karsi pozitif sapma "
        "beklenir (tipik eta_c* 0.90-0.98).")
    result["adapter_notes"].append(
        "chamber_pressure tahmini de ayni teorik c* zincirindendir; olculen "
        "eta_c* modele geri beslenmez (dongusellik yasagi), pozitif sapma "
        "model-formu geregidir.")
    result["adapter_notes"].append(
        "flux_mode='ox': HRMA regresyon katsayilari G_ox tabanli literatur "
        "fitleridir (Doran 2007, Karabeyoglu 2003); dogrulama katmani "
        "katsayinin kendi aki tabaniyla kosar.")
    result["adapter_notes"].append(
        "Grain boyu HRMA tarafindan yakit debisi talebinden boyutlandirilir; "
        "kayit geometrisindeki grain_length zorlanmaz (model-formu siniri).")

    analyzer = CombustionAnalyzer(memoize=True)
    pc_bar = 20.0  # baslangic tahmini (motor varsayilani; olcum KULLANILMAZ)
    f_n = mdot_total * G_0 * 200.0  # Isp ~200 s baslangic tahmini
    converged = False
    residual = None
    iterations = 0
    res = None
    for iterations in range(1, _HYBRID_MAX_ITER + 1):
        engine = HybridRocketEngine(
            thrust=f_n,
            burn_time=burn_time,
            of_ratio=of,
            chamber_pressure=pc_bar,
            atmospheric_pressure=ambient_bar,
            expansion_ratio=expansion_ratio if expansion_ratio else 0,
            fuel_type=fuel_key,
            oxidizer_type=ox_key,
            initial_gox=g_ox,
            fuel_density=rho_f,
            # G_ox tabanli fit katsayilari G_ox ile degerlendirilir; 'total'
            # kombinasyonu (1+1/OF)^n = 1.15-1.36 sistematik carpani bindirir
            # (2026-07-18 fizik incelemesi). Tasarim yolunun varsayilani
            # degistirilmedi; bu yalniz dogrulama katmani karari.
            flux_mode="ox",
            track_performance=False,
            uq_mode=True,
            combustion_analyzer=analyzer,
        )
        res = engine.calculate()
        a_throat_pred = math.pi / 4.0 * res["throat_diameter"] ** 2
        pc_new = pc_bar * a_throat_pred / a_throat
        f_new = mdot_total * G_0 * res["isp"]
        residual = max(abs(pc_new - pc_bar) / max(pc_bar, 1e-12),
                       abs(f_new - f_n) / max(f_n, 1e-12))
        pc_bar, f_n = pc_new, f_new
        if residual < _HYBRID_RTOL:
            converged = True
            break

    result["convergence"] = {
        "converged": bool(converged),
        "iterations": iterations,
        "relative_residual": float(residual),
    }

    regression = res.get("regression_rate_avg")
    if regression is None:
        regression = res["regression_rate"]
        result["adapter_notes"].append(
            "regression_rate_avg bulunamadi; baslangic regresyon hizi "
            "kullanildi.")

    result["predictions"] = {
        "c_star": float(res["c_star"]),                # m/s
        "isp": float(res["isp"]),                      # s
        "chamber_pressure": float(pc_bar * 1e5),       # Pa (model tahmini)
        "thrust": float(f_n),                          # N
        "thrust_mean": float(f_n),                     # N (kararli tasarim)
        "total_impulse": float(f_n * burn_time),       # N.s
        "regression_rate": float(regression),          # m/s (yanma ortalamasi)
        "port_diameter_final": float(res["port_diameter_final"]),  # m
    }

    # F022: isp/thrust/thrust_mean/total_impulse cebirsel kopyalardir (modul
    # sabiti _HYBRID_ALGEBRAIC_COPY_CHAIN yorumuna bakin). Olculen ILK halka
    # skorlanir; kalan olculen halkalar derived_bases ile skor disi kalir —
    # aksi halde ayni tek karsilastirma tabloda 2-3 bagimsiz hucre (her biri
    # n=18) gibi gorunuyordu.
    copy_chain_present = [b for b in _HYBRID_ALGEBRAIC_COPY_CHAIN
                          if b in meas["si"]]
    for base in copy_chain_present[1:]:
        if base not in result["derived_bases"]:
            result["derived_bases"].append(base)
    if len(copy_chain_present) > 1:
        result["adapter_notes"].append(
            "ZAYIF KANIT (F022): thrust = mdot_kayit*g0*Isp_model ve "
            "total_impulse = thrust*burn_time oldugundan bu buyuklukler "
            "isp hatasinin cebirsel kopyasidir; yalniz "
            f"'{copy_chain_present[0]}' skorlandi, "
            f"{copy_chain_present[1:]} derived_bases ile skor disi "
            "(tek karsilastirma, tek n).")

    # F007 eki: regresyon hizi, kullanilan a-n fitinin KENDI kaynak
    # kampanyasina karsi olculuyorsa bu bagimsiz tahmin degil implementasyon
    # dogrulamasidir (veri sizintisi). Belirtec eslesmesi test_id + kaynak
    # kunyesi uzerinden yapilir (_HYBRID_FIT_SOURCE_TOKENS yorumu).
    if "regression_rate" in meas["si"]:
        hay = " ".join([
            str(record.get("test_id") or ""),
            str((record.get("source") or {}).get("citation") or ""),
        ]).lower()
        tokens = _HYBRID_FIT_SOURCE_TOKENS.get(fuel_key, ())
        if any(tok in hay for tok in tokens):
            result["quantity_flags"]["regression_rate"] = ["in_sample"]
            result["adapter_notes"].append(
                "IN-SAMPLE: bu kaydin regresyon olcumu, kullanilan a-n "
                "fitinin kaynak kampanyasindandir "
                f"(yakit '{fuel_key}', belirtec {list(tokens)}); skor "
                "bagimsiz tahmin degil implementasyon dogrulamasidir.")
    return result


# --- Sivi: nokta kiyas kosusu ------------------------------------------------

def _run_liquid(record: Dict[str, Any]) -> Dict[str, Any]:
    """Sivi kaydi (engine_spec veya static_fire) icin nokta kiyas kosusu.

    LiquidRocketEngine tasarim noktasi hesabidir: (F, Pc, MR, yakit cifti)
    alir. Itki girdisi tercihi sirasiyla: inputs.thrust, measured.thrust_sl
    (TUKETILIR), measured.thrust (TUKETILIR); hicbiri yoksa 10 kN varsayilir
    (yalniz Isp/c* nokta kiyasi anlamli kalir, itki tahminleri uretilmez).

    AGSIZ kosu (G1 garantisi): kurucuya propellant_data={fuel: {}, ox: {}}
    enjekte edilir — motor .get(...) zincirleriyle kendi referans
    yogunluklarina duser, web fetch HIC cagrilmaz.

    Model-formu notu (2026-07-22 guncellendi): HRMA sivi Isp/c* zinciri artik
    kayittaki GERCEK (Pc, O/F) noktasinda RocketCEA ile cozulur ve teslim
    verim zinciri uygulanir. Bu nedenle kayitta YAYIMLANMIS tasarim
    girdileri -- genisleme orani ve cevrim tipi -- motora GIRDI olarak
    verilir; bunlar ``geometry`` blogundadir, ``measured`` degildir, yani
    olculen performansi modele geri beslemek DEGILDIR. Genisleme orani
    verilmezse motor ortam-eslenik (deniz seviyesi optimum) lule tasarlar;
    ust kademe motorlarinda bu buyuk bir fark yaratir ve adapter_notes'a
    acikca yazilir.
    """
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine

    result = _base_result(record)
    inp = convert_block(record.get("inputs"))
    meas = convert_block(record.get("measured"))
    geo = record.get("geometry") or {}
    fuel_key, ox_key = _propellant_keys(record)

    _fill_measured(result, meas)
    result["input_bases"] = sorted(inp["si"])

    pc = inp["si"].get("chamber_pressure")
    if pc is None and "chamber_pressure" in meas["si"]:
        # Spec'lerde Pc cogunlukla beyan edilen olcumdur; motor girdisi
        # olarak TUKETILIR ve skor disi kalir.
        pc = meas["si"]["chamber_pressure"]
        result["consumed_measured"].append("chamber_pressure")
    of = inp["si"].get("of_ratio")
    if of is None and "of_ratio" in meas["si"]:
        of = meas["si"]["of_ratio"]
        result["consumed_measured"].append("of_ratio")

    missing = []
    if pc is None:
        missing.append("chamber_pressure")
    if of is None:
        missing.append("of_ratio")
    if fuel_key is None:
        missing.append("hrma_fuel_key")
    if ox_key is None:
        missing.append("hrma_oxidizer_key")
    if missing:
        return _insufficient(result, missing, (inp, meas))

    thrust_known = True
    if "thrust" in inp["si"]:
        f_n = inp["si"]["thrust"]
    elif "thrust_sl" in meas["si"]:
        f_n = meas["si"]["thrust_sl"]
        result["consumed_measured"].append("thrust_sl")
    elif "thrust" in meas["si"]:
        f_n = meas["si"]["thrust"]
        result["consumed_measured"].append("thrust")
    else:
        f_n = 10000.0
        thrust_known = False
        result["assumed_defaults"]["thrust_n"] = 10000.0

    # --- Yayimlanmis TASARIM geometrisi motora girdi olarak verilir --------
    # Genisleme orani ve cevrim tipi kaydin ``geometry`` blogundadir; bunlar
    # olculen PERFORMANS degil, motorun yayimlanmis tasarim tanimidir. Vakum
    # Isp'si genisleme oranina kuvvetle baglidir (RS-25: eps=69 -> 462.8 s,
    # eps=200 -> 478.1 s), bu yuzden gercek eps verilmezse model kendi
    # ortam-eslenik lulesini tasarlar ve ust kademe motorlarinda sistematik
    # asiri-tahmin dogar. Verilmediginde davranis eskisi gibi kalir ve
    # adapter_notes'a acikca yazilir.
    overrides = {}
    eps_record = (geo.get("expansion_ratio")
                  # F-1 gibi uzatmali/uzatmasiz iki degeri olan kayitlarda
                  # ucusan konfigurasyon uzatmalidir (SA-503 capasi).
                  or geo.get("expansion_ratio_with_extension"))
    if eps_record is not None:
        overrides["nozzle_expansion_ratio"] = float(eps_record)
        result["adapter_notes"].append(
            f"Genisleme orani kayittan alindi (eps={float(eps_record):g}, "
            "yayimlanmis tasarim geometrisi — olculen performans DEGIL); "
            "Isp bu lulede cozulur.")
    else:
        result["adapter_notes"].append(
            "Kayitta genisleme orani yok; model ortam-eslenik (deniz seviyesi "
            "optimum) lule tasarlar. Ust kademe motorlarinda vakum Isp'si bu "
            "nedenle dusuk tahmin edilebilir.")

    cycle_record = geo.get("cycle")
    if cycle_record:
        overrides["engine_cycle"] = str(cycle_record)
        result["adapter_notes"].append(
            f"Cevrim tipi kayittan alindi ({cycle_record}); acik cevrimlerde "
            "turbin egzozu teslim Isp'sine yansir.")

    engine = LiquidRocketEngine(
        thrust=f_n,
        chamber_pressure=pc / 1e5,
        mixture_ratio=of,
        fuel_type=fuel_key,
        oxidizer_type=ox_key,
        propellant_data={fuel_key: {}, ox_key: {}},  # AGSIZ: fetch yolu kapali
        overrides=overrides or None,
    )
    res = engine.calculate_performance()

    # V306/SIVI-CEKET-A (K5_KARAR EK7): ceketin geçerli çözümü yoksa motor
    # Isp'si ve itkisi YAYIMLANMAZ (None + neden kodu). Kıyas yalnız ceketten
    # bağımsız c* ile yapılır; bekletilen nicelik adıyla not edilir, sayı
    # üretilmez (kapı olmasa float(None) TypeError ile kayıt çökerdi).
    _kapi = res.get("cooling_circuit_publication") or {}
    if (_kapi.get("status") == "not_solved"
            and _kapi.get("withheld_reason_code")
            and res.get("isp_sea_level") is None):
        result["adapter_notes"].append(
            "Motor Isp/itki tahmini YAYIMLANMADI ("
            + str(_kapi.get("withheld_reason")) + ", "
            + str(_kapi.get("code")) + "): soğutma ceketinin geçerli "
            "çözümü yok; yalnız c* kıyaslanır.")
        result["withheld_predictions"] = {
            "quantities": ["isp_sl", "isp", "isp_vac"]
                          + (["thrust_vac"] if thrust_known else []),
            "reason_code": _kapi.get("withheld_reason_code"),
            "reason": _kapi.get("withheld_reason"),
        }
        result["predictions"] = {"c_star": float(res["c_star"])}
        return result

    predictions = {
        "c_star": float(res["c_star"]),            # m/s
        "isp_sl": float(res["isp_sea_level"]),     # s
        "isp": float(res["isp_sea_level"]),        # s (yer testi kabulu)
        "isp_vac": float(res["isp_vacuum"]),       # s
    }
    if thrust_known:
        # Motor F girdisini deniz seviyesi itkisi olarak yorumlar;
        # vakum itkisi F * (Isp_vac/Isp_sl) ile MODEL tahminidir.
        predictions["thrust_vac"] = float(res["thrust_vacuum"])  # N
        if "thrust_sl" in result["consumed_measured"]:
            # ZAYIF KANIT UYARISI (dış denetim, 2026-07-23): itki girdisi
            # ÖLÇÜLEN deniz seviyesi itkisinden geldiğinde, vakum itkisi
            # tahmini F_sl x (Isp_vac/Isp_sl) olur — yani aslında yalnız Isp
            # ORANI sınanır, itkinin kendisi değil. Boğaz alanı da itkiye göre
            # boyutlandığı için bu, bağımsız bir tahminden çok kapanış
            # kontrolüdür. Düşük hata yüzdesi "HRMA itkiyi %0.2 doğrulukla
            # öngörüyor" diye OKUNAMAZ; rapor okuru bunu görmeli.
            result["adapter_notes"].append(
                "ZAYIF KANIT: thrust_vac tahmini, GIRDI olarak tuketilen "
                "olculen thrust_sl'den Isp orani ile turetilmistir; bagimsiz "
                "itki tahmini degil, tutarlilik kontroludur.")
            # F007: ayni bilgi makine-okunur bayrak olarak da tasinir —
            # _aggregate/to_markdown serbest metni okuyamiyordu.
            result["quantity_flags"]["thrust_vac"] = ["weak_evidence"]
    else:
        result["adapter_notes"].append(
            "Itki girdisi kayitta yok (10 kN varsayildi); itki tahminleri "
            "uretilmedi, yalniz Isp/c* kiyaslanir.")
    result["predictions"] = predictions
    return result


# --- Kati: tam motor kosusu --------------------------------------------------

_GRAIN_TYPE_MAP = (
    ("end", "end_burner"),
    ("star", "star"),
    ("wagon", "wagon_wheel"),
    ("bates", "bates"),
)


def _solid_grain_type(record: Dict[str, Any], result: Dict[str, Any]) -> str:
    # F3 onarimi #3 (2026-08-18, olculdu): eski alt-dizgi eslemesi ('star' in
    # text) Turkce kayit metnindeki 'astarlanmis' (astar = kaplama/liner)
    # sozcugune takilip BATES motoru YILDIZ tane olarak kosturuyordu —
    # KSB-002 kaydinda tepe itki +%68.8'lik saf siniflandirma artefakti
    # uretti (bates ile +%7 bandi). Eslesme artik sozcuk sinirlidir
    # (\btoken\b); 'BATES', 'star', 'end burner', 'wagon wheel' gibi gercek
    # anahtar kelimeler ayni sekilde yakalanmaya devam eder.
    text = str((record.get("geometry") or {}).get("grain_geometry", "")).lower()
    for token, grain_type in _GRAIN_TYPE_MAP:
        if re.search(r"\b" + re.escape(token) + r"\b", text):
            return grain_type
    result["assumed_defaults"]["grain_type"] = "bates"
    return "bates"


#: Kati kaydin KENDI itici ozellikleri (V307/KATI-DOGRULAMA kalem 3):
#: HRMA katalogunda olmayan iticili statik ateslemeler (NASA-CR-158815 AN
#: agirlikli BATES kosulari) bu alanlarla kosar. Hepsi ``propellants``
#: blogunda, kaynagin verdigi ya da kayitta 'turetildi' diye isaretlenen
#: degerlerdir; adaptor HICBIRINI varsaymaz (biri eksikse kayit kosmaz).
_SOLID_OWN_PROPELLANT_KEYS = (
    "propellant_density_kgpm3",
    "burn_rate_ref_cmps",
    "burn_rate_ref_pressure_psia",
    "burn_rate_exponent",
    "c_star_theoretical_mps",
    "flame_temperature_k",
    "gamma_equivalent",
    "molecular_weight_equivalent_gpmol",
)

#: Olculen "etki suresi" tabanlari. V310/A11'den beri motor etki suresini
#: AYRI uretir (``action_time`` blogu, tepe basincin %10 esigi); yalniz
#: ``action_time`` olcumu (web suresini de AYRI veren profesyonel kayit) onunla
#: es tanimlidir. ``action_time_5pct`` (Kappa: itkinin %5'i, egriden okunmus)
#: es tanimli DEGILDIR ve ayri adla capraz kiyaslanir (bkz. _run_solid).
_SOLID_ACTION_TIME_BASES = ("action_time", "action_time_5pct")

#: Capraz-tanim kiyasinin adi: tahmin = HRMA web tukenme suresi, olcum =
#: kaydin etki suresi. Iki buyukluk FARKLI tanimlidir; sapma model hatasi
#: olarak okunmaz ('definition_mismatch' bayragi hucreye tasinir).
SOLID_CROSS_DEFINITION_TIME = "web_burn_time_vs_action_time"


def _solid_own_propellant(prop: Dict[str, Any]) -> Tuple[Optional[Dict[str, float]], List[str]]:
    """Kaydin kendi itici ozellikleri: (ozellikler | None, eksik anahtarlar)."""
    eksik = [k for k in _SOLID_OWN_PROPELLANT_KEYS
             if not isinstance(prop.get(k), (int, float))
             or isinstance(prop.get(k), bool)]
    if eksik:
        return None, eksik
    return {k: float(prop[k]) for k in _SOLID_OWN_PROPELLANT_KEYS}, []


def _run_solid(record: Dict[str, Any]) -> Dict[str, Any]:
    """Kati static-fire kaydini SolidRocketEngine ile kosar.

    V307/KATI-DOGRULAMA kalem 2 — KIYAS DONANIMLA YAPILIR. Motor kaydin
    GERCEK donanimini alir; yayimlanmis olanlar tasarim akisinin kendi
    boyutlandirmasinin yerine gecer:
      * bogaz: ``geometry.throat_diameter`` (yoksa ``throat_diameter_initial``)
        -> ``pin_throat_area``; verilmediyse motor bogazi tasarim Pc'sinden
        boyutlandirir (eski yol) ve bu assumed_defaults'ta beyan edilir.
      * genlesme orani: ``geometry.expansion_ratio`` -> ``pin_expansion_ratio``.
      * yogunluk: ``propellants`` blogundaki yogunluk; yoksa BATES kaydinda
        olculen itici kutlesi / tane hacmi (o zaman ``propellant_mass``
        TUKETILIR, skor disi). Ikisi de yoksa katalog (ideal) yogunlugu.
      * itici: ``hrma_propellant_key`` (katalog) ya da kaydin kendi
        ozellikleri (``_SOLID_OWN_PROPELLANT_KEYS``; 'custom' yolu).
    Olcum (16 Kasim 2026, faz 1 D1/D2): bu uc girdi verilmeden KSB-002'de
    itici kutlesi +%9,6, toplam impuls +%30,4 sapiyordu; verilince 0 / +%18,6.

    SURE: HRMA'nin ``burn_time`` ciktisi WEB TUKENME suresidir (aninda
    tutusma, es zamanli tukenme). Tahmin ``web_burn_time`` adiyla yayimlanir
    ve yalniz kaydin ``web_burn_time`` olcumuyle skorlanir. Kayit yalniz
    etki suresi tasiyorsa kiyas ``web_burn_time_vs_action_time`` adiyla AYRI
    ve 'definition_mismatch' bayrakli yapilir; etki/web orani icin evrensel
    bir donusum UYGULANMAZ. Tanimsiz ``burn_time`` olcumu skorlanmaz.

    Tahminler: web tukenme suresi, ortalama/tepe itki, toplam impuls, Isp,
    tepe ve ortalama basinc. Bogaz sabitken tepe basinc gercek bir tahmindir
    (tasarim Pc'sinin yankisi degildir).
    """
    from hrma.engines.solid_rocket_engine import SolidRocketEngine

    result = _base_result(record)
    inp = convert_block(record.get("inputs"))
    geo = convert_block(record.get("geometry"))
    meas = convert_block(record.get("measured"))
    prop_si = _propellant_si(record)
    prop = record.get("propellants") or {}

    _fill_measured(result, meas)
    result["input_bases"] = sorted(inp["si"])

    prop_key = (prop.get("hrma_propellant_key") or prop.get("hrma_fuel_key")
                or prop.get("fuel"))
    prop_key = str(prop_key).lower() if prop_key else None
    kendi, kendi_eksik = (None, [])
    if prop_key is None:
        kendi, kendi_eksik = _solid_own_propellant(prop)

    d_chamber = geo["si"].get("chamber_diameter") or geo["si"].get(
        "grain_outer_diameter")
    grain_length = geo["si"].get("grain_length")
    d_core = geo["si"].get("core_diameter") or geo["si"].get(
        "port_diameter_initial")

    grain_type = _solid_grain_type(record, result)
    if d_core is None and grain_type == "end_burner":
        d_core = 0.0  # eksenel yanmada radyal port yok

    missing = []
    if d_chamber is None:
        missing.append("chamber_diameter")
    if grain_length is None:
        missing.append("grain_length")
    if d_core is None:
        missing.append("core_diameter")
    if prop_key is None and kendi is None:
        missing.append("hrma_propellant_key")
    if missing:
        # Grain geometrisi olmayan ama basinc + yanma hizi tasiyan kayitlar
        # (Nakka strand olcumleri record_type=static_fire olarak girilmis
        # olabilir — strand_burn_rate henuz semada yok): r(P) noktasal
        # kiyasina dusulur; tam motor kosusu YAPILMAZ, not birakilir.
        if _strand_comparable(inp, meas):
            strand = _run_strand(record)
            strand["adapter_notes"].append(
                "Kayit grain geometrisi icermiyor; tam kati motor kosusu "
                "yerine strand r(P) noktasal kiyasina dusuldu "
                f"(eksik: {sorted(missing)}).")
            return strand
        return _insufficient(result, missing, (inp, geo, meas))

    pc = inp["si"].get("chamber_pressure")
    if pc is None and "chamber_pressure" in meas["si"]:
        pc = meas["si"]["chamber_pressure"]
        result["consumed_measured"].append("chamber_pressure")
    if pc is None:
        pc = 40.0e5
        result["assumed_defaults"]["chamber_pressure_bar"] = 40.0

    overrides = {}
    rho = prop_si.get("propellant_density") or prop_si.get("fuel_density")
    if rho is None and grain_type == "bates" and "propellant_mass" in meas["si"]:
        # Kayit yogunluk vermiyor ama taneyi tartmis: yogunluk olculen
        # kutle / tane hacmi (ic delikli silindir). Kutle artik GIRDIDIR.
        hacim = math.pi / 4.0 * (d_chamber ** 2 - d_core ** 2) * grain_length
        if hacim > 0.0:
            rho = meas["si"]["propellant_mass"] / hacim
            result["consumed_measured"].append("propellant_mass")
            result["adapter_notes"].append(
                f"Yogunluk olculen itici kutlesi / tane hacminden alindi "
                f"({rho:.1f} kg/m3); 'propellant_mass' tuketildi (skor disi). "
                f"Katalog yogunlugu ideal (kuramsal en yuksek) degerdir.")
    if rho is not None:
        overrides["density"] = rho

    # F3 onarimi #1 (2026-08-18, olculdu): kayit geometrisindeki BATES segment
    # sayisi motora ULASMIYORDU — motor L/D konvansiyonuyla kendi segment
    # sayisini seciyordu (NASA SP-8064 yaklasigi). Kappa KSB-002 kaydinda
    # (408 mm / 55.9 mm) motor 7 segment varsayarken yayimlanmis motor 4
    # segmentti; fark MADDI olculdu: t_b 1.966 -> 1.714 s (%13), F_tepe
    # 1769 -> 1510 N (%15), Isp 141.8 -> 147.0 s (%3.6). Motor 'n_segments'
    # override'ini zaten destekliyor (_user_segment_count); kayit yalnizca
    # kablolanir — model degistirilmedi.
    n_segments = geo["si"].get("n_segments")
    if n_segments is not None:
        overrides["n_segments"] = int(round(n_segments))
        result["adapter_notes"].append(
            f"BATES segment sayisi kayittan alindi (n_segments="
            f"{int(round(n_segments))}); verilmeseydi motor L/D "
            f"konvansiyonuyla kendi sayisini secerdi.")

    ctor_ek = {}
    if kendi is not None:
        # Kaydin kendi iticisi: r = r_ref * (P / P_ref)^n -> motor
        # konvansiyonu a [m/s/bar^n] = r_ref / (P_ref[bar])^n.
        n_us = kendi["burn_rate_exponent"]
        p_ref_bar = kendi["burn_rate_ref_pressure_psia"] * UNIT_TO_SI["psia"] / 1e5
        ctor_ek = {
            "burn_rate_a": kendi["burn_rate_ref_cmps"] / 100.0 / (p_ref_bar ** n_us),
            "burn_rate_n": n_us,
        }
        overrides.update({
            "density": kendi["propellant_density_kgpm3"],
            "char_velocity": kendi["c_star_theoretical_mps"],
            "flame_temp": kendi["flame_temperature_k"],
            "gamma": kendi["gamma_equivalent"],
            "molecular_weight": kendi["molecular_weight_equivalent_gpmol"],
        })
        result["adapter_notes"].append(
            "Itici HRMA katalogunda yok: yogunluk, yanma hizi yasasi ve "
            "kuramsal termokimya KAYDIN kendi 'propellants' blogundan alindi "
            "(gamma ve molekul agirligi kayitta 'turetildi' diye isaretli tek "
            "faz esdegeridir). c* girdidir; skorlanmaz.")

    engine = SolidRocketEngine(
        grain_type=grain_type,
        propellant_type=prop_key if kendi is None else "custom",
        chamber_diameter=d_chamber * 1000.0,   # kurucu mm bekler
        grain_length=grain_length * 1000.0,    # mm
        core_diameter=d_core * 1000.0,         # mm
        chamber_pressure=pc / 1e5,             # bar
        overrides=overrides or None,
        **ctor_ek,
    )

    # Donanim sabitlemesi: yayimlanmis bogaz ve genlesme orani.
    d_bogaz = geo["si"].get("throat_diameter") or geo["si"].get(
        "throat_diameter_initial")
    if d_bogaz is not None:
        engine.pin_throat_area(math.pi / 4.0 * d_bogaz ** 2)
        result["adapter_notes"].append(
            f"Bogaz kaydin donanim capina sabitlendi ({d_bogaz * 1e3:.3f} mm); "
            f"tasarim basinci bogazi boyutlandirmaz, tepe basinc tahmindir.")
    else:
        result["assumed_defaults"]["throat_sized_from_design_pressure"] = True
        result["adapter_notes"].append(
            "Kayit bogaz capi vermiyor: motor bogazi tasarim basincindan "
            "boyutlandirdi; tepe basinc tasarim Pc'sinin yankisidir.")
    # V307 faz 3 (B1): kaydin kendi iticisinde egzozdaki yogun faz kesri
    # (kaynagin verdigi deger) iki fazli kayip tahminine girer; katalog
    # iticisinde kesir katalogdan gelir, kayit degeri KULLANILMAZ.
    x_yogun = prop.get("al2o3_exhaust_mass_fraction")
    if (kendi is not None and isinstance(x_yogun, (int, float))
            and not isinstance(x_yogun, bool)):
        engine.pin_condensed_mass_fraction(
            float(x_yogun), "propellants.al2o3_exhaust_mass_fraction")
        result["adapter_notes"].append(
            f"Iki fazli kayip tahmini kaydin egzoz Al2O3 kesriyle "
            f"({float(x_yogun):.3f}) degerlendirildi.")
    eps_kayit = geo["si"].get("expansion_ratio")
    if eps_kayit is not None:
        engine.pin_expansion_ratio(eps_kayit)
    else:
        result["assumed_defaults"]["expansion_ratio_optimum_at_design"] = True

    # F3 onarimi #2 (2026-08-18, olculdu): adaptor motorun GERCEKTE cozdugu
    # katsayilari raporlar (katalog yakitlarinda kendi a-n degerleri).
    result["assumed_defaults"]["burn_rate_a"] = float(engine.a)
    result["assumed_defaults"]["burn_rate_n"] = float(engine.n)
    if kendi is None:
        result["adapter_notes"].append(
            "Saint-Robert a-n katsayilari kayittan DEGIL, HRMA'nin kendi yakit "
            "katalogundan/rejim tablosundan gelir (assumed_defaults'ta motorun "
            "gercekte cozdugu degerler raporlanir); yanma-hizi duyarli tahminler "
            "bu varsayimla okunmalidir.")
    res = engine.calculate_performance()
    if "error" in res:
        raise RuntimeError(f"SolidRocketEngine: {res['error']}")

    egri = res.get("thrust_curve") or {}
    curve_pressure = list(egri.get("pressure") or [])
    curve_time = list(egri.get("time") or [])
    predictions = {
        "web_burn_time": float(res["burn_time"]),        # s (web tukenme)
        "thrust_mean": float(res["average_thrust"]),     # N
        "thrust": float(res["average_thrust"]),          # N (kayit 'thrust'
                                                         # derse ortalama)
        "thrust_peak": float(res["max_thrust"]),         # N
        "total_impulse": float(res["total_impulse"]),    # N.s
        "isp": float(res["isp_sea_level"]),              # s
        "isp_sl": float(res["isp_sea_level"]),           # s
        "isp_vac": float(res["isp_vacuum"]),             # s
        "propellant_mass": float(res["propellant_mass"]),  # kg
    }
    if kendi is None:
        predictions["c_star"] = float(res["c_star"])     # m/s
        result["adapter_notes"].append(
            "c* tahmini motorun kendi kamara basincindaki kuramsal degeridir "
            "(bilesimi bilinen iticide NASA CEA; yanma verimi varsayilan 1,0 "
            "— dogrulanmis verim DEGIL).")
    if curve_pressure:
        predictions["chamber_pressure_peak"] = float(max(curve_pressure)) * 1e5
        if len(curve_time) == len(curve_pressure) and len(curve_time) >= 2:
            sure = float(curve_time[-1]) - float(curve_time[0])
            if sure > 0.0:
                alan = sum(0.5 * (curve_pressure[i] + curve_pressure[i + 1])
                           * (curve_time[i + 1] - curve_time[i])
                           for i in range(len(curve_time) - 1))
                predictions["chamber_pressure_avg"] = float(alan / sure) * 1e5

    # V310/A11: es tanimli etki suresi. Kuyruk dagilimi delta bu BATES
    # kosularindan AYARLANDI -> 'in_sample' (bagimsiz beceri kaniti degil;
    # birak-bir-itici sinamasi: docs/scofield/raw/OH/V310/kati-dogruluk).
    etki_blok = res.get("action_time") or {}
    if ("action_time" in meas["si"] and "web_burn_time" in meas["si"]
            and etki_blok.get("status") == "ok"):
        predictions["action_time"] = float(etki_blok["action_time_s"])
        result.setdefault("quantity_flags", {}).setdefault(
            "action_time", []).append("in_sample")
        result["adapter_notes"].append(
            "Etki suresi motorun 'action_time' blogundan (tepe basincin %10 "
            "esigi). Kuyruk modelinin tek parametresi BATES kosularindan "
            "ayarlandigi icin 'in_sample' bayraklidir.")

    # Sure: yalniz es tanimli kiyas skorlanir; etki suresi AYRI adla.
    if "web_burn_time" not in meas["si"]:
        etki = next((b for b in _SOLID_ACTION_TIME_BASES if b in meas["si"]),
                    None)
        if etki is not None:
            result["measured_si"][SOLID_CROSS_DEFINITION_TIME] = float(
                meas["si"][etki])
            result["measured_si"] = dict(sorted(result["measured_si"].items()))
            predictions[SOLID_CROSS_DEFINITION_TIME] = float(res["burn_time"])
            result.setdefault("quantity_flags", {}).setdefault(
                SOLID_CROSS_DEFINITION_TIME, []).append("definition_mismatch")
            result["adapter_notes"].append(
                f"SURE TANIMI FARKLI: HRMA web tukenme suresi ⟷ kaydin "
                f"'{etki}' olcumu (tutusma yukselisi ve kuyruk dahil). Kiyas "
                f"'{SOLID_CROSS_DEFINITION_TIME}' adiyla ayri yayimlanir; "
                f"sapma model hatasi olarak okunmaz ve donusum katsayisi "
                f"uygulanmaz.")
    result["predictions"] = predictions

    # F022'nin kati karsiligi (_SOLID_ALGEBRAIC_COPY_CHAIN yorumu): kayit
    # hem isp hem total_impulse olctuyse bunlar bagimsiz iki kanit degildir;
    # zincirin olculen ILK halkasi skorlanir, kalanlar derived_bases ile
    # skor disi kalir (hibritteki F022 blogunun birebir kardesi).
    copy_chain_present = [b for b in _SOLID_ALGEBRAIC_COPY_CHAIN
                          if b in meas["si"]]
    for base in copy_chain_present[1:]:
        if base not in result["derived_bases"]:
            result["derived_bases"].append(base)
    if len(copy_chain_present) > 1:
        result["adapter_notes"].append(
            "ZAYIF KANIT (F022-kati): total_impulse = m_p*g0*Isp cebirsel "
            "zinciri iki tarafta da tam oldugundan yalniz "
            f"'{copy_chain_present[0]}' skorlandi, "
            f"{copy_chain_present[1:]} derived_bases ile skor disi "
            "(tek karsilastirma, tek n).")
    return result


# --- Strand (serit) yanma hizi: motor kosusu YOK -----------------------------

_STRAND_PRESSURE_BASES = ("pressure", "chamber_pressure", "strand_pressure")
_STRAND_RATE_BASES = ("burn_rate", "regression_rate")


def _strand_comparable(inp: Dict[str, Any], meas: Dict[str, Any]) -> bool:
    """Kayit strand r(P) kiyasina uygun mu (basinc girdisi + hiz olcumu)."""
    has_pressure = any(b in inp["si"] for b in _STRAND_PRESSURE_BASES)
    has_rate = any(b in meas["si"] for b in _STRAND_RATE_BASES)
    return has_pressure and has_rate

def _run_strand(record: Dict[str, Any]) -> Dict[str, Any]:
    """Strand r(P) noktasal kiyasi: HRMA Saint-Robert a-n modeli.

    Motor kosusu YOKTUR. SolidRocketEngine yalniz yakit ozellikleri + a-n
    katsayilari icin kurulur (kurucu ucuz; calculate cagrilmaz) ve
    r = a * P_bar^n (m/s) noktasal degerlendirilir — motorun burn_rate()
    icindeki erozif/port duzeltmeleri strand geometrisinde uygulanmaz.
    """
    from hrma.engines.solid_rocket_engine import SolidRocketEngine

    result = _base_result(record)
    inp = convert_block(record.get("inputs"))
    meas = convert_block(record.get("measured"))
    prop = record.get("propellants") or {}

    _fill_measured(result, meas)
    result["input_bases"] = sorted(inp["si"])

    prop_key = (prop.get("hrma_propellant_key") or prop.get("hrma_fuel_key")
                or prop.get("fuel"))
    prop_key = str(prop_key).lower() if prop_key else None

    pressure = None
    for base in _STRAND_PRESSURE_BASES:
        if base in inp["si"]:
            pressure = inp["si"][base]
            break

    missing = []
    if pressure is None:
        missing.append("pressure")
    if prop_key is None:
        missing.append("hrma_propellant_key")
    if missing:
        return _insufficient(result, missing, (inp, meas))

    from hrma.data import burn_rate_db

    if burn_rate_db.has_law(prop_key):
        # Merkezi rejim yasasi (v2.5.0 G4): yakit-basina, basinc-rejimi-basina
        # yayimlanmis a-n (birim sozlesmesi tabloda acik).
        law = burn_rate_db.BURN_RATE_LAWS[prop_key]
        p_mpa = pressure / 1e6
        r_mps = burn_rate_db.burn_rate_mps(prop_key, pressure)
        result["assumed_defaults"]["burn_rate_law"] = (
            f"{prop_key} rejim tablosu ({law['source']})")
        result["adapter_notes"].append(
            "Strand kiyasi r(P) noktasal degerlendirmedir (motor kosusu yok); "
            "a-n merkezi rejim tablosundan (hrma/data/burn_rate_db.py).")
        if record.get("test_id") in law.get("fit_source_records", []):
            result["adapter_notes"].append(
                "IN-SAMPLE: bu kaydin olcumu, kullanilan a-n fitinin kaynak "
                "veri setindedir; skor bagimsiz tahmin degil implementasyon "
                "dogrulamasidir (bkz. burn_rate_db durustluk notu).")
            # F007: not artik makine-okunur bayrak olarak hucreye/markdown'a
            # tasinir (her iki tahmin adi da isaretlenir; kayit hangisiyle
            # yazdiysa o skorlanir).
            result["quantity_flags"]["burn_rate"] = ["in_sample"]
            result["quantity_flags"]["regression_rate"] = ["in_sample"]
        if not burn_rate_db.in_range(prop_key, p_mpa):
            result["adapter_notes"].append(
                f"Basinc {p_mpa:.3f} MPa kaynak fitin yayimlanmis araliginin "
                f"disinda; en yakin uc rejim ekstrapole edildi (dusuk guven).")
    else:
        # Dogrulanmis yasa yok: motor kurucu varsayilani (dusuk guven).
        #
        # P10B2-03 (2026-08-28) — BEYAN, KULLANILANDAN ÜRETİLİR.
        # ÖLÇÜLDÜ: bu dal koşulsuz olarak "varsayılan a-n = 0,005 / 0,35"
        # beyan ediyordu, ama tahmini aşağıdaki satır motorun GERÇEKTE
        # çözdüğü katsayılarla (``engine.a`` / ``engine.n``) üretiyordu.
        # Bugünkü motor kurucu varsayılanı a = 0,0022334179607548157'dir
        # (``SolidRocketEngine.__init__`` imzası); 50 bar'da beyan edilen a-n
        # r = 19,66 mm/s, kullanılan a-n r = 8,78 mm/s verir — beyanla
        # kullanılan arasında %55,3 fark. Aynı dürüstlük hatası katı tam
        # motor yolunda 2026-08-18'de (F3 onarımı #2) kapatılmıştı; strand
        # dalı o onarımdan pay almamıştı.
        #
        # Motor ÖNCE kurulur, beyan SONRA onun çözdüğü sayılardan yazılır:
        # tek kaynak motorun kendisidir, elle yazılan sabit YOKTUR.
        engine = SolidRocketEngine(
            propellant_type=prop_key,
            chamber_pressure=pressure / 1e5,
        )
        result["assumed_defaults"]["burn_rate_a"] = float(engine.a)
        result["assumed_defaults"]["burn_rate_n"] = float(engine.n)
        result["adapter_notes"].append(
            "Strand kiyasi r = a*P^n noktasal degerlendirmedir (motor kosusu "
            "yok); yakit icin dogrulanmis rejim yasasi YOK, HRMA genel "
            "varsayilan a-n kullanildi (dusuk guven; birim/koken belgesiz). "
            "assumed_defaults'taki a-n, tahminde KULLANILAN katsayilardir "
            "(motor kurucusundan okundu), elle yazilmis bir beyan degildir.")

        r_mps = float(engine.a) * (pressure / 1e5) ** float(engine.n)  # m/s

    result["predictions"] = {
        "burn_rate": r_mps,          # m/s
        "regression_rate": r_mps,    # m/s (kayit bu adla yazdiysa)
    }
    return result


# --- Dagitim -----------------------------------------------------------------

def adapt_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Tek kaydi motor tipine/record_type'ina gore uygun adaptorle kosar.

    Donen sozluk anahtarlari icin modul docstring'ine bakin. Motor kosusu
    sirasindaki istisnalar YUKARI birakilir (kosucu 'runner_error' olarak
    etiketler); eksik girdi ise istisna DEGIL 'insufficient_inputs' durumudur.
    """
    record_type = record.get("record_type", "static_fire")
    motor_type = record.get("motor_type")

    if record_type in SKIP_V1_RECORD_TYPES:
        return _not_supported(
            record,
            f"record_type '{record_type}' v1 korelasyon kosucusunda "
            f"desteklenmiyor (toplu istatistik kayitlari kayit-basina motor "
            f"kosusuna eslenemez).")
    if record_type == "strand_burn_rate":
        return _run_strand(record)
    if record_type not in FULL_RUN_RECORD_TYPES \
            and record_type not in ENGINE_POINT_RECORD_TYPES:
        return _not_supported(
            record, f"bilinmeyen record_type '{record_type}' (v1).")

    if motor_type == "hybrid":
        return _run_hybrid(record)
    if motor_type == "solid":
        return _run_solid(record)
    if motor_type == "liquid":
        return _run_liquid(record)
    return _not_supported(record, f"bilinmeyen motor_type '{motor_type}'.")
