#!/usr/bin/env python3
"""3B CFD deney veri dosyaları için sayısallaştırma yardımcısı ve şema denetçisi.

C-0 (S32a-5 kalem 7). ÜRÜN KODU DEĞİL: ``hrma/`` bu modülü içe aktarmaz.

Üç iş yapar:

1. **Sayısallaştırma yardımcısı** — grafik pikselini veri değerine çevirir
   (doğrusal ya da logaritmik eksen) ve piksel belirsizliğini değer
   belirsizliğine taşır (``Eksen``, ``sayisallastir``).
2. **Şema denetçisi** — ``data/cfd3d_referans/deney/*.json`` dosyalarını
   fail-closed doğrular (``dogrula_dosya``, ``dogrula_sozluk``): bilinmeyen
   kök anahtar, eksik zorunlu alan, ``deger = null`` iken geçersiz durum,
   belirsizliksiz sayısallaştırma, NaN/Infinity, yinelenen anahtar → HATA.
3. **"Yeniden kurulabilir" bekçisi** — kontur nokta listesinin bir CFD ağına
   girdi olabilecek kadar tutarlı olduğunu denetler (``kontur_denetle``):
   X kesin artan, boğaz X = 0'da R/R* = 1 ve en küçük, ıraksakta R azalmıyor,
   çıkış X'i ve R'si beyan edilen boy/alan oranıyla uyuşuyor.

Güvenlik (karar §28-33): ``eval``/``exec`` yok; JSON ``json.loads`` ile ve
NaN/Infinity/yinelenen anahtar reddiyle okunur; dosya boyutu sınırlı; CLI
yalnız depo kökü altındaki ``.json`` dosyalarını açar ve ``..`` içeren
yolları reddeder. JSON içindeki ``dosya`` alanları künye kaydıdır, bu araç
onları AÇMAZ.

Kullanım::

    python3 tools/olc_cfd3d_veri.py dogrula data/cfd3d_referans/deney/*.json
    python3 tools/olc_cfd3d_veri.py kontur data/cfd3d_referans/deney/dlr_tic_2007.json
"""
from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 4 * 1024 * 1024

SEMA_DENEY = "hrma.cfd3d.deney/1"
SEMA_PLUME = "hrma.cfd3d.plume_secim/1"
SEMA_TASLAK = "hrma.cfd3d.olcut_taslak/1"

DURUMLAR = frozenset({
    "KAYNAKLI",          # sayı kaynak metninden/tablosundan; künye + sayfa
    "SAYISALLASTIRILDI",  # grafikten okundu; belirsizlik ZORUNLU
    "TURETILMIS",        # kaynak sayılarından hesaplandı; betik adı kaynakta
    "HRMA_SECIMI",       # kaynaksız mühendislik seçimi; gerekçe zorunlu
    "OLCULMEDI",         # henüz yok; hangi kart ölçecek kaynakta
    "KAYNAK_VERMIYOR",   # kaynak bu sayıyı vermiyor (kalıcı boşluk)
    "KARAR_BEKLIYOR",    # ana model kararı gerekiyor
})
NULL_DURUMLAR = frozenset({"OLCULMEDI", "KAYNAK_VERMIYOR", "KARAR_BEKLIYOR"})
# RECONSTRUCTED: kontur noktaları dosyada ve bekçiden geçiyor.
# RECONSTRUCTION_PENDING: kurulum tarifi + varsayımlar yazılı, noktalar HENÜZ yok
#   (ör. MOC üreteci gerekiyor). A5 kilidi (olcut_a5.json surum 1) bu değeri
#   tanımaz → okuyan taraf fail-closed davranır (deney_destegi_yok) — bilinçli.
# NOT_RECONSTRUCTIBLE: yayımlanmış bilgiyle kurulamaz; tahminle doldurulmaz.
STATUS_DEGERLERI = frozenset({"RECONSTRUCTED", "RECONSTRUCTION_PENDING", "NOT_RECONSTRUCTIBLE"})
X_SEP_TANIMLARI = frozenset({
    "en_dusuk_p_portu",  # SG15: en düşük duvar basınçlı port
    "teget_kesisim",     # SH07: en dik gradyan teğeti ∩ vakum (MOC) profili
    "sigma_tepesi",      # M20: duvar p standart sapmasının tepesi
    "psp",               # Stark 2005: basınca duyarlı boya (ayrılma bölgesi sınırı)
})

KOK_DENEY_ZORUNLU = (
    "_sema", "_status", "kimlik", "baslik", "kaynaklar", "vaka", "geometri",
    "olcumler", "x_sep_tanimi", "kullanim", "uyarilar", "acik_kalemler",
)
KOK_DENEY_SECIMLI = ("_status_gerekce", "yeniden_kurulum", "bilgi", "sayisallastirma")
KOK_PLUME_ZORUNLU = (
    "_sema", "kimlik", "baslik", "kaynaklar", "secim_kurali", "alt_vakalar",
    "zarf", "uyarilar", "acik_kalemler",
)
KOK_PLUME_SECIMLI = ("bilgi",)
KOK_TASLAK_ZORUNLU = (
    "_sema", "kimlik", "baslik", "taslak_notu", "kaynaklar", "kalemler",
    "bant_kurali", "korunum", "zarf", "yasaklar", "acik_kalemler",
)
KOK_TASLAK_SECIMLI = ("bilgi",)


class VeriHatasi(ValueError):
    """Şema ya da girdi hatası (fail-closed)."""


# ---------------------------------------------------------------- sayısallaştırma
@dataclass(frozen=True)
class Eksen:
    """Bir grafik ekseninin piksel ⟷ değer eşlemesi.

    ``p0``/``p1`` iki kalibrasyon işaretinin piksel konumu, ``v0``/``v1``
    o işaretlerin değeri. ``log=True`` ise eşleme log10 uzayında doğrusaldır.
    """

    p0: float
    p1: float
    v0: float
    v1: float
    log: bool = False

    def __post_init__(self) -> None:
        for ad in ("p0", "p1", "v0", "v1"):
            deger = getattr(self, ad)
            if not isinstance(deger, (int, float)) or isinstance(deger, bool) \
                    or not math.isfinite(deger):
                raise VeriHatasi(f"Eksen.{ad} sonlu sayı olmalı: {deger!r}")
        if self.p0 == self.p1:
            raise VeriHatasi("Eksen: p0 == p1 (sıfır uzunluklu kalibrasyon)")
        if self.v0 == self.v1:
            raise VeriHatasi("Eksen: v0 == v1")
        if self.log and (self.v0 <= 0 or self.v1 <= 0):
            raise VeriHatasi("Eksen: log eksende v0, v1 > 0 olmalı")

    def deger(self, piksel: float) -> float:
        if not isinstance(piksel, (int, float)) or not math.isfinite(piksel):
            raise VeriHatasi(f"piksel sonlu sayı olmalı: {piksel!r}")
        t = (piksel - self.p0) / (self.p1 - self.p0)
        if self.log:
            a, b = math.log10(self.v0), math.log10(self.v1)
            return 10.0 ** (a + t * (b - a))
        return self.v0 + t * (self.v1 - self.v0)

    def belirsizlik(self, piksel: float, dpiksel: float) -> float:
        """± dpiksel piksel belirsizliğinin değer uzayındaki yarı genişliği."""
        if not isinstance(dpiksel, (int, float)) or not math.isfinite(dpiksel) \
                or dpiksel < 0:
            raise VeriHatasi(f"dpiksel ≥ 0 sonlu olmalı: {dpiksel!r}")
        return abs(self.deger(piksel + dpiksel) - self.deger(piksel - dpiksel)) / 2.0


def sayisallastir(noktalar_px: Iterable[tuple[float, float]], x: Eksen, y: Eksen,
                  dpx: float, dpy: float) -> list[dict[str, float]]:
    """Piksel noktalarını (değer, ±belirsizlik) sözlüklerine çevirir."""
    cikti = []
    for px, py in noktalar_px:
        cikti.append({
            "x": x.deger(px), "x_pm": x.belirsizlik(px, dpx),
            "y": y.deger(py), "y_pm": y.belirsizlik(py, dpy),
        })
    if not cikti:
        raise VeriHatasi("sayısallaştırılacak nokta yok")
    return cikti


# ---------------------------------------------------------------- kontur bekçisi
def kontur_denetle(noktalar: list[list[float]], *, L_bolu_rt: float | None = None,
                   Re_bolu_rt: float | None = None, tol: float = 2e-3) -> dict[str, Any]:
    """Konturun "yeniden kurulabilir" olduğunu denetler (R/R*, X/R* birimli).

    Döner: {"gecti": bool, "hatalar": [...], "olcum": {...}}. Hiçbir koşulda
    noktaları düzeltmez ya da tamamlamaz.
    """
    hatalar: list[str] = []
    if not isinstance(noktalar, list) or len(noktalar) < 10:
        return {"gecti": False, "hatalar": ["en az 10 kontur noktası gerekli"], "olcum": {}}
    xs, rs = [], []
    for i, n in enumerate(noktalar):
        if (not isinstance(n, list) or len(n) != 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                           and math.isfinite(v) for v in n)):
            return {"gecti": False, "hatalar": [f"nokta {i} geçersiz: {n!r}"], "olcum": {}}
        xs.append(float(n[0]))
        rs.append(float(n[1]))
    for i in range(1, len(xs)):
        if not xs[i] > xs[i - 1]:
            hatalar.append(f"X kesin artan değil: {i - 1}→{i} ({xs[i - 1]} → {xs[i]})")
    if any(r <= 0 for r in rs):
        hatalar.append("R ≤ 0 nokta var")
    i_min = min(range(len(rs)), key=rs.__getitem__)
    if abs(xs[i_min]) > tol:
        hatalar.append(f"en küçük R X = {xs[i_min]}'da (boğaz X = 0 beklenir)")
    if abs(rs[i_min] - 1.0) > tol:
        hatalar.append(f"boğaz R/R* = {rs[i_min]} (1 beklenir)")
    irak = [(x, r) for x, r in zip(xs, rs) if x > 0]
    for (xa, ra), (xb, rb) in zip(irak, irak[1:]):
        if rb < ra:
            hatalar.append(f"ıraksakta R azalıyor: X {xa} → {xb}")
    if not irak:
        hatalar.append("ıraksak bölüm yok")
    olcum: dict[str, Any] = {"n": len(xs), "x_bogaz": xs[i_min], "r_bogaz": rs[i_min],
                             "x_cikis": xs[-1], "r_cikis": rs[-1],
                             "alan_orani": rs[-1] ** 2}
    if L_bolu_rt is not None and abs(xs[-1] - L_bolu_rt) > tol * max(1.0, L_bolu_rt):
        hatalar.append(f"çıkış X/R* = {xs[-1]} ⟷ beyan L/R* = {L_bolu_rt}")
    if Re_bolu_rt is not None and abs(rs[-1] - Re_bolu_rt) > tol * max(1.0, Re_bolu_rt):
        hatalar.append(f"çıkış R/R* = {rs[-1]} ⟷ beyan {Re_bolu_rt}")
    return {"gecti": not hatalar, "hatalar": hatalar, "olcum": olcum}


# ---------------------------------------------------------------- şema denetimi
def _nicelik_mi(d: dict) -> bool:
    return "deger" in d and "durum" in d


def _nicelik_denetle(d: dict, yol: str, hatalar: list[str]) -> None:
    for alan in ("deger", "birim", "durum", "kaynak"):
        if alan not in d:
            hatalar.append(f"{yol}: nicelikte '{alan}' yok")
    durum = d.get("durum")
    if durum not in DURUMLAR:
        hatalar.append(f"{yol}: geçersiz durum {durum!r}")
        return
    kaynak = d.get("kaynak")
    if not isinstance(kaynak, list) or not kaynak or not all(
            isinstance(k, str) and k.strip() for k in kaynak):
        hatalar.append(f"{yol}: 'kaynak' boş olmayan dizge listesi olmalı")
    if not isinstance(d.get("birim"), str):
        hatalar.append(f"{yol}: 'birim' dizge olmalı")
    deger = d.get("deger")
    if deger is None:
        if durum not in NULL_DURUMLAR:
            hatalar.append(f"{yol}: deger = null iken durum {durum} olamaz")
    else:
        if durum in NULL_DURUMLAR:
            hatalar.append(f"{yol}: durum {durum} iken deger null olmalı")
        if not _sayisal_mi(deger):
            hatalar.append(f"{yol}: deger sayı ya da sayı listesi olmalı")
    if durum == "SAYISALLASTIRILDI":
        b = d.get("belirsizlik")
        if b is None or not (_sayisal_mi(b) or isinstance(b, dict)):
            hatalar.append(f"{yol}: SAYISALLASTIRILDI nicelikte 'belirsizlik' zorunlu")
        if not isinstance(d.get("yontem"), str) or not d.get("yontem"):
            hatalar.append(f"{yol}: SAYISALLASTIRILDI nicelikte 'yontem' zorunlu")
    if durum == "HRMA_SECIMI" and not isinstance(d.get("gerekce"), str):
        hatalar.append(f"{yol}: HRMA_SECIMI nicelikte 'gerekce' zorunlu")


def _sayisal_mi(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return math.isfinite(v)
    if isinstance(v, list) and v:
        return all(_sayisal_mi(e) for e in v)
    return False


def _yuru(nesne: Any, yol: str, hatalar: list[str]) -> None:
    if isinstance(nesne, dict):
        if _nicelik_mi(nesne):
            _nicelik_denetle(nesne, yol, hatalar)
        for k, v in nesne.items():
            _yuru(v, f"{yol}.{k}", hatalar)
    elif isinstance(nesne, list):
        for i, v in enumerate(nesne):
            _yuru(v, f"{yol}[{i}]", hatalar)
    elif isinstance(nesne, float) and not math.isfinite(nesne):
        hatalar.append(f"{yol}: sonlu olmayan sayı")


def _kok_denetle(d: dict, zorunlu: tuple, secimli: tuple, hatalar: list[str]) -> None:
    for k in zorunlu:
        if k not in d:
            hatalar.append(f"kök: '{k}' eksik")
    izinli = set(zorunlu) | set(secimli)
    for k in d:
        if k not in izinli:
            hatalar.append(f"kök: bilinmeyen anahtar '{k}'")


def _deney_ozel(d: dict, hatalar: list[str]) -> None:
    status = d.get("_status")
    if status not in STATUS_DEGERLERI:
        hatalar.append(f"_status geçersiz: {status!r}")
        return
    geo = d.get("geometri")
    if not isinstance(geo, dict) or not isinstance(geo.get("kontur"), dict):
        hatalar.append("geometri.kontur sözlük olmalı")
        return
    kontur = geo["kontur"]
    noktalar = kontur.get("noktalar_x_r_bolu_rt")
    if status in ("NOT_RECONSTRUCTIBLE", "RECONSTRUCTION_PENDING"):
        gerekce = d.get("_status_gerekce")
        if not isinstance(gerekce, str) or not gerekce.strip():
            hatalar.append(f"{status} iken '_status_gerekce' zorunlu")
        if noktalar is not None:
            hatalar.append(f"{status} dosyada kontur noktası olamaz "
                           "(tahminle doldurma yasak)")
        if status == "RECONSTRUCTION_PENDING":
            yk = d.get("yeniden_kurulum")
            if (not isinstance(yk, dict) or yk.get("nitelik") != "varsayimla"
                    or not yk.get("varsayimlar") or not yk.get("tarif")):
                hatalar.append("RECONSTRUCTION_PENDING iken yeniden_kurulum.nitelik = "
                               "'varsayimla' + boş olmayan 'varsayimlar' ve 'tarif' zorunlu")
    else:
        if noktalar is None:
            hatalar.append("RECONSTRUCTED iken geometri.kontur.noktalar_x_r_bolu_rt zorunlu")
        else:
            beyan = kontur.get("beyan", {})
            sonuc = kontur_denetle(
                noktalar,
                L_bolu_rt=beyan.get("L_bolu_rt"),
                Re_bolu_rt=beyan.get("Re_bolu_rt"),
            )
            for h in sonuc["hatalar"]:
                hatalar.append(f"kontur bekçisi: {h}")
        yk = d.get("yeniden_kurulum")
        if not isinstance(yk, dict) or yk.get("nitelik") not in ("tam", "varsayimla"):
            hatalar.append("RECONSTRUCTED iken yeniden_kurulum.nitelik 'tam' ya da "
                           "'varsayimla' olmalı")
        elif yk["nitelik"] == "varsayimla" and not yk.get("varsayimlar"):
            hatalar.append("yeniden_kurulum 'varsayimla' iken 'varsayimlar' listesi zorunlu")
    xs = d.get("x_sep_tanimi")
    if not isinstance(xs, dict):
        hatalar.append("x_sep_tanimi sözlük olmalı")
    else:
        tanim = xs.get("tanim")
        if tanim is None:
            if not isinstance(xs.get("gerekce"), str):
                hatalar.append("x_sep_tanimi.tanim null iken 'gerekce' zorunlu")
        elif tanim not in X_SEP_TANIMLARI:
            hatalar.append(f"x_sep_tanimi.tanim geçersiz: {tanim!r}")
        if set(xs.get("bilinen_tanimlar", [])) != set(X_SEP_TANIMLARI):
            hatalar.append("x_sep_tanimi.bilinen_tanimlar dört tanımın tamamı olmalı")


def dogrula_sozluk(d: Any) -> list[str]:
    """Bir veri sözlüğünü doğrular; hata listesi döner (boş = geçerli)."""
    hatalar: list[str] = []
    if not isinstance(d, dict):
        return ["kök JSON nesnesi sözlük olmalı"]
    sema = d.get("_sema")
    if sema == SEMA_DENEY:
        _kok_denetle(d, KOK_DENEY_ZORUNLU, KOK_DENEY_SECIMLI, hatalar)
        _deney_ozel(d, hatalar)
    elif sema == SEMA_PLUME:
        _kok_denetle(d, KOK_PLUME_ZORUNLU, KOK_PLUME_SECIMLI, hatalar)
        if not isinstance(d.get("alt_vakalar"), list) or not d.get("alt_vakalar"):
            hatalar.append("alt_vakalar boş olmayan liste olmalı")
    elif sema == SEMA_TASLAK:
        _kok_denetle(d, KOK_TASLAK_ZORUNLU, KOK_TASLAK_SECIMLI, hatalar)
        if not isinstance(d.get("kalemler"), dict) or not d.get("kalemler"):
            hatalar.append("kalemler boş olmayan sözlük olmalı")
    else:
        return [f"bilinmeyen _sema: {sema!r}"]
    _yuru(d, "$", hatalar)
    return hatalar


def _yinelenen_red(cifler: list[tuple[str, Any]]) -> dict:
    sonuc: dict[str, Any] = {}
    for k, v in cifler:
        if k in sonuc:
            raise VeriHatasi(f"yinelenen anahtar: {k!r}")
        sonuc[k] = v
    return sonuc


def _sabit_red(ad: str) -> float:
    raise VeriHatasi(f"JSON'da izin verilmeyen sabit: {ad}")


def guvenli_yol(yol: str | Path, kok: Path = REPO_ROOT) -> Path:
    """CLI yolu: depo kökü altında, '..' içermeyen, normal bir .json dosyası."""
    p = Path(yol)
    if ".." in p.parts:
        raise VeriHatasi(f"'..' içeren yol reddedildi: {yol}")
    tam = (p if p.is_absolute() else Path.cwd() / p).resolve()
    kok = kok.resolve()
    if kok not in tam.parents:
        raise VeriHatasi(f"depo kökü dışındaki yol reddedildi: {yol}")
    if tam.suffix != ".json":
        raise VeriHatasi(f"yalnız .json: {yol}")
    if not tam.is_file():
        raise VeriHatasi(f"dosya yok: {yol}")
    return tam


def json_oku(yol: Path) -> Any:
    boyut = yol.stat().st_size
    if boyut > MAX_BYTES:
        raise VeriHatasi(f"dosya çok büyük ({boyut} bayt > {MAX_BYTES})")
    metin = yol.read_text(encoding="utf-8")
    try:
        return json.loads(metin, object_pairs_hook=_yinelenen_red,
                          parse_constant=_sabit_red)
    except json.JSONDecodeError as exc:
        raise VeriHatasi(f"JSON çözülemedi: {exc}") from exc


def dogrula_dosya(yol: str | Path, kok: Path = REPO_ROOT) -> list[str]:
    try:
        tam = guvenli_yol(yol, kok)
        veri = json_oku(tam)
    except VeriHatasi as exc:
        return [str(exc)]
    return dogrula_sozluk(veri)


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[1] not in ("dogrula", "kontur"):
        print(__doc__.split("Kullanım::")[-1].strip(), file=sys.stderr)
        return 2
    komut, dosyalar = argv[1], argv[2:]
    kotu = 0
    for f in dosyalar:
        if komut == "dogrula":
            hatalar = dogrula_dosya(f)
            print(f"{'GEÇTİ' if not hatalar else 'KALDI'}: {f}")
            for h in hatalar:
                print(f"  - {h}")
            kotu += bool(hatalar)
        else:
            try:
                d = json_oku(guvenli_yol(f))
                kontur = d["geometri"]["kontur"]
                noktalar = kontur["noktalar_x_r_bolu_rt"]
                beyan = kontur.get("beyan", {})
            except (VeriHatasi, KeyError, TypeError) as exc:
                print(f"KALDI: {f}: {exc}")
                kotu += 1
                continue
            if noktalar is None:
                print(f"KURULAMAZ: {f} (kontur noktası yok; _status = {d.get('_status')})")
                kotu += 1
                continue
            s = kontur_denetle(noktalar, L_bolu_rt=beyan.get("L_bolu_rt"),
                               Re_bolu_rt=beyan.get("Re_bolu_rt"))
            print(f"{'GEÇTİ' if s['gecti'] else 'KALDI'}: {f} {json.dumps(s['olcum'])}")
            for h in s["hatalar"]:
                print(f"  - {h}")
            kotu += not s["gecti"]
    return 1 if kotu else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
