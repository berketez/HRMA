#!/usr/bin/env python3
"""Test raporu aracı (junit): süre sıralaması, kırmızı kümeleri, sıra bağımlılığı, süpürme planı.

Neden (3.1.0, 23 Ara 2026)
--------------------------
Tam süpürme onlarca kırmızı verir ve bunların kökü birkaç tanedir: tek bir
künye alanı 20 ayrı bekçiyi kızartır. Elle okumak saatler alıyor. Bu betik
junit raporlarını (CI yapıtı ya da yerel parça) ve ham CI günlüklerini okur,
aynı izi taşıyan kırmızıları tek kümede toplar, kümenin olası sahibi dalı
birleşme geçmişinden bulur ve kümeyi yeniden koşacak komutu yazar.

Komutlar::

    # 1) CI yapıtlarını indir (salt okuma, yalnız ``berketez/HRMA``)
    python3 tools/test_sureleri.py indir --kosu 51313152155 --dizin D
    # 2) Kırmızıları öbekle; sahibi dalı ve yeniden koşma komutunu yaz
    python3 tools/test_sureleri.py kumele D --taban main --json kumeler.json
    # 3) Yalnız 4 numaralı kümeyi yeniden koş
    python3 tools/test_sureleri.py kos --kumeler kumeler.json --kume 4
    # 4) Birlikte kırmızı, tek başına yeşil olanı ve onu bozanı bul
    python3 tools/test_sureleri.py sira parca_07.xml
    # 5) Test başına süre sıralaması; ön kapının süre kaydı
    python3 tools/test_sureleri.py sirala D1 D2 D3 --kayit sureler.json
    # 6) Tam süpürme planı (2, 3, 4 parça); 7) atlama bütçesi
    python3 tools/test_sureleri.py plan D --yerel YEREL_JUNIT_DIZINI
    python3 tools/test_sureleri.py butce D

FAIL-CLOSED: rapor okunamazsa, boşsa ya da pytest'in kendi sayısını
tutmuyorsa çıkış 2. Süresi bilinmeyen test 0 sn sayılmaz.
"""

from __future__ import annotations

import argparse
import collections
import functools
import json
import os
import pathlib
import re
import statistics
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

KOK = pathlib.Path(__file__).resolve().parents[1]
GH_DEPO = "berketez/HRMA"

#: Bir test kaydı. ``dugum``: ``TestX::test_y[p]``; ``durum``: gecti / kirmizi / atlandi.
Kayit = collections.namedtuple("Kayit", "dosya dugum sure durum ileti govde kaynak")


class RaporHatasi(RuntimeError):
    """Rapor okunamadı ya da kendi sayısını tutmuyor; hüküm verilemez."""


# ---------------------------------------------------------------------------
# 1) Okuma: junit ve ham CI günlüğü
# ---------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def _dosya_siniri(parca):
    """Noktalı adın kaç parçası dosya yoludur? Ağaçta varsa odur; yoksa ilk ``test_`` parçası."""
    for i in range(len(parca), 0, -1):
        if (KOK / ("/".join(parca[:i]) + ".py")).is_file():
            return i - 1
    return next((i for i, p in enumerate(parca) if p.startswith("test_")), None)


def _dosya_dugum(classname, ad):
    """junit ``classname`` + ``name`` → (``tests/…/test_x.py``, ``TestY::test_z[p]``)."""
    parca = [p for p in (classname or "").split(".") if p]
    i = _dosya_siniri(tuple(parca))
    if i is None:                       # toplama hatası: ad modülün kendisidir
        parca = (ad or "").split(".")
        i = next((i for i, p in enumerate(parca) if p.startswith("test_")), None)
        if i is None:
            return None, ad
        return "/".join(parca[:i + 1]) + ".py", ""
    return "/".join(parca[:i + 1]) + ".py", "::".join(parca[i + 1:] + [ad])


def junit_oku(yol):
    """Tek junit dosyası → ``[Kayit]``; raporun kendi sayaçlarıyla mutabık."""
    try:
        kok = ET.parse(yol).getroot()
    except (OSError, ET.ParseError) as h:
        raise RaporHatasi("junit okunamadı (%s): %s" % (yol, h)) from h
    suit = kok if kok.tag == "testsuite" else kok.find("testsuite")
    if suit is None:
        raise RaporHatasi("%s içinde testsuite yok" % yol)
    yol = pathlib.Path(yol)
    kaynak = yol.parent.name + "/" + yol.stem
    kayitlar = []
    for tc in suit.iter("testcase"):
        dosya, dugum = _dosya_dugum(tc.get("classname"), tc.get("name"))
        kir = tc.find("failure")
        kir = tc.find("error") if kir is None else kir
        atla = tc.find("skipped")               # beklenen kırmızı (xfail) koşmuştur
        durum = "kirmizi" if kir is not None else (
            "atlandi" if atla is not None and atla.get("type") != "pytest.xfail" else "gecti")
        kayitlar.append(Kayit(dosya, dugum, float(tc.get("time") or 0), durum,
                              (kir.get("message") or "") if kir is not None else "",
                              (kir.text or "") if kir is not None else "", kaynak))
    beklenen = int(suit.get("failures") or 0) + int(suit.get("errors") or 0)
    okunan = sum(k.durum == "kirmizi" for k in kayitlar)
    # Aynı test hem gövdede hem sökümde kırmızıysa pytest iki sayar, kayıt tektir.
    cift = sum(1 for tc in suit.iter("testcase")
               if tc.find("failure") is not None and tc.find("error") is not None)
    if not kayitlar or okunan + cift != beklenen:
        raise RaporHatasi("%s: rapor %d kırmızı diyor, %d okundu (%d test)"
                          % (yol, beklenen, okunan + cift, len(kayitlar)))
    return kayitlar


_RENK = re.compile(r"\x1b\[[0-9;]*m")
_DAMGA = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
_BASLIK = re.compile(r"^_+ (?:ERROR (?:at (?:setup|teardown) of|collecting) )?"
                     r"([^\W_][^ ]*(?: .+?)?) _+$")
_IZ = re.compile(r"^((?:[\w.-]+[/\\])+[\w.-]+\.py):(\d+): ?(.*)$")
_SAYIM = re.compile(r"^=* ?((?:\d+ [a-z]+,? ?)+) in [\d.]+s")


def gunluk_oku(yol):
    """Ham iş günlüğü (``gh api …/logs``) → kırmızılar. junit'i olmayan işler için.

    pytest'in ``N failed, M errors`` satırıyla mutabık değilse hata: başlığı
    tanınmayan kırmızı sessizce düşmez.
    """
    ham = pathlib.Path(yol).read_text(encoding="utf-8", errors="replace")
    kayitlar, ad, satirlar, bolumde, beklenen = [], None, [], False, 0

    def kapat():
        if ad is None:
            return
        izler = [m.group(1).replace("\\", "/") for m in map(_IZ.match, satirlar) if m]
        testler = [i for i in izler if pathlib.PurePath(i).name.startswith("test_")]
        dosya = testler[0] if testler else (ad if ad.startswith("tests/") else None)
        ileti = "\n".join(s[1:].strip() for s in satirlar if re.match(r"^E\s", s))
        kayitlar.append(Kayit(dosya, "" if dosya == ad else ad.replace(".", "::", ad.split("[")[0].count(".")),
                              0.0, "kirmizi", ileti, "\n".join(satirlar), pathlib.Path(yol).stem))

    for s in ham.splitlines():
        s = _RENK.sub("", _DAMGA.sub("", s.split("\t", 2)[2] if s.count("\t") > 1 else s))
        if re.match(r"^=+ .+ =+$", s):
            kapat()
            ad, satirlar = None, []
            bolumde = bool(re.match(r"^=+ (FAILURES|ERRORS) =+$", s))
        elif bolumde and _BASLIK.match(s):
            kapat()
            ad, satirlar = _BASLIK.match(s).group(1), []
        elif ad is not None:
            satirlar.append(s)
        m = _SAYIM.match(s)
        if m:
            beklenen += sum(int(n) for n in re.findall(r"(\d+) (?:failed|errors?)", m.group(1)))
    kapat()
    if beklenen != len(kayitlar):
        raise RaporHatasi("%s: pytest %d kırmızı diyor, günlükten %d okundu"
                          % (yol, beklenen, len(kayitlar)))
    return kayitlar


def _dosyasi_belirsizi_coz(kayitlar, kok=KOK):
    """İzi okunamayan kırmızının dosyası: işlevi TEK dosya tanımlıyorsa odur."""
    if all(k.dosya for k in kayitlar):
        return kayitlar
    metin = {p.relative_to(kok).as_posix(): p.read_text(encoding="utf-8", errors="replace")
             for p in (pathlib.Path(kok) / "tests").rglob("test_*.py")}
    cikti = []
    for k in kayitlar:
        if not k.dosya:
            islev = k.dugum.split("[", 1)[0].split("::")[-1]
            aday = [d for d, m in metin.items() if re.search(r"def %s\b" % re.escape(islev), m)]
            k = k._replace(dosya=aday[0] if len(aday) == 1 else "(dosya okunamadı)")
        cikti.append(k)
    return cikti


def oku(yollar):
    """Dizin/dosya listesi → kayıtlar. ``.xml`` junit, ``.log`` ham günlüktür.

    Birleşik ``pytest-report`` varsa dilim raporları (aynı testler) okunmaz.
    junit'te bulunan kırmızı günlükten ikinci kez sayılmaz.
    """
    xmller, gunlukler = [], []
    for y in map(pathlib.Path, yollar):
        if y.is_dir():
            xmller += sorted(y.rglob("*.xml"))
            gunlukler += sorted(y.rglob("*.log"))
        elif y.suffix == ".xml":
            xmller.append(y)
        elif y.exists():
            gunlukler.append(y)
        else:
            raise RaporHatasi("rapor yok: %s" % y)
    birlesik = {x.parent.parent for x in xmller if x.parent.name == "pytest-report"}
    xmller = [x for x in xmller if not (x.parent.name.startswith("pytest-report-dilim-")
                                        and x.parent.parent in birlesik)]
    kayitlar = [k for x in xmller for k in junit_oku(x)]
    gorulen = {(k.dosya, k.dugum) for k in kayitlar if k.durum == "kirmizi"}
    if not kayitlar or not xmller:
        # Yalnız günlük verildiyse süre yoktur; kümeleme yine çalışır.
        gorulen = set()
    kosucu_gunlugu = [g for g in gunlukler if re.search(
        r"(?m)^(?:\ufeff?\S+Z )?=+ (?:FAILURES|ERRORS) =+", _RENK.sub("", g.read_text(
            encoding="utf-8", errors="replace")))]
    for g in kosucu_gunlugu:
        kayitlar += [k for k in gunluk_oku(g) if (k.dosya, k.dugum) not in gorulen]
    if not kayitlar:
        raise RaporHatasi("okunacak rapor yok: %s" % ", ".join(map(str, yollar)))
    return _dosyasi_belirsizi_coz(kayitlar)


# ---------------------------------------------------------------------------
# 2) Kırmızıları köküne göre öbekleme
# ---------------------------------------------------------------------------

_YOL = re.compile(r"(?:[\w.-]+/)*[\w.-]+\.(?:py|js|html|hpp|cpp|css|json|yml|patch|png|tex|sh)\b")
_BELIRTEC = re.compile(r"[A-Za-z_][\w.]*\w")
_ISTISNA = re.compile(r"\b([A-Za-z_][\w.]*(?:Error|Exception|Failed|Exit|Warning|Hatasi))\b:? ?(.*)")
_OZET = re.compile(r"\b(?=\d*[a-f])[0-9a-f]{12,64}\b")
_EVRE = re.compile(r'^failed on (?:setup|teardown) with "(.*?)"?$', re.S)
#: Derleyici/bağlayıcı hatası: GCC-Clang ``x.cpp:12:3: error: …``, MSVC ``x.cpp(12): error C4723: …``.
_DERLEYICI = re.compile(r"([\w./\\:-]*?)([\w.-]+\.(?:cpp|hpp|h|cc|obj|lib))(?:[:(]\d+[^ ]*)? ?:? ?"
                        r"((?:fatal )?error(?: [A-Z]+\d+)?: .*)", re.I)
_MSVC_UYARI = re.compile(r"([\w.-]+\.(?:cpp|hpp|h))\(\d+\): (warning C\d+: .*)")
_ALT_ISTISNA = re.compile(r"^((?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*(?:Error|Exception)): (.+)$", re.M)
#: pytest'in ve test araçlarının kendi sözcükleri kök bildirmez.
_ARAC_SOZU = {"status_code", "is_file", "as_posix", "read_text", "write_text", "test_client",
              "get_json", "get_data", "site_packages", "dist_packages", "_pytest", "tmp_path",
              "__init__", "__file__", "__name__", "built_in", "hrma_native", "short_summary"}
#: Makinenin adıyla söylediği kök: bu kümeler başka kümeyle birleştirilmez.
_ADLI_KOK = ("istisna", "derleme", "altsurec")
DOCS_YOK = "docs/ dosyası bu ağaçta yok (seyrek ya da docs'suz ağaç)"
#: Bir belirteç bu kadar test dosyasında geçiyorsa ayırt edici sayılmaz.
EN_COK_YAYGINLIK = 60


def _sade(satir):
    """İletinin sayıdan, özetten ve yoldan arınmış kalıbı."""
    s = _OZET.sub("<özet>", satir)
    s = re.sub(r"0x[0-9a-fA-F]+", "<adres>", s)
    s = re.sub(r"(?:/[\w.@+-]+){3,}/", "…/", s)
    s = re.sub(r"(?<![A-Za-z_\d])[-+]?\d+(?:[.,]\d+)*(?:e[-+]?\d+)?", "#", s)
    return re.sub(r"\s+", " ", s).strip()


def _adlar(metin):
    """Alan/işlev/modül adları: içinde ``_`` ya da ``.`` olan belirteçler.

    Noktalı adın alt çizgili parçaları da sayılır: ``motor.identity.result_id``
    ile ``result_id`` aynı alandır.
    """
    b = {b for b in _BELIRTEC.findall(metin) if len(b) >= 3 and ("_" in b.strip("_") or "." in b)}
    return b | {x for y in b if "." in y and not _YOL.fullmatch(y) for x in y.split(".") if "_" in x.strip("_")}


def _sinif(k):
    """Testin dosyası + sınıfı (parametreler ve sınıf arkadaşları aynı yerdedir)."""
    ad = k.dugum.split("[", 1)[0]
    return "%s::%s" % (k.dosya, ad.rsplit("::", 1)[0] if "::" in ad else ad)


def izler(k):
    """Kırmızının taşıdığı izler: ``{(tür, değer): ağırlık}``.

    istisna  çıkarım dışı hata türü + sadeleşmiş ilk satırı (en güçlü)
    derleme  derleyicinin ilk hatası (dosya + ileti)
    altsurec alt sürecin iletiye taşınan son istisnası
    yer      ürün kodunda patlayan satır
    ad, yol  iletinin andığı alan adı ya da dosya
    kalip    sadeleşmiş iletinin aynısı
    sinif    testin kendi dosyası ve sınıfı (yedek)
    """
    satirlar = [s[1:].strip() for s in k.govde.splitlines() if re.match(r"^E\s", s)]
    m = _EVRE.match(k.ileti)
    ileti = m.group(1) if m else k.ileti
    metin = (ileti + "\n" + "\n".join(satirlar))[:20000]
    ilk = next((s for s in ileti.splitlines() if s.strip()), satirlar[0] if satirlar else "")
    cikti = {("kalip", _sade(ilk)[:160]): 1.6, ("sinif", _sinif(k)): 0.7}
    m = _ISTISNA.search(ilk)
    if re.search(r"No such file or directory: '[^']*/docs/", metin):
        cikti[("istisna", DOCS_YOK)] = 3.0          # ürün kusuru değil, ağacın kendisi
    elif m and not m.group(1).endswith("AssertionError"):
        cikti[("istisna", "%s: %s" % (m.group(1), _sade(m.group(2))[:140]))] = 3.0
    m = _DERLEYICI.search(metin)
    if m:
        # MSVC C2220 yalnız "uyarı hata sayıldı" der; asıl tanı ardındaki uyarıdır.
        w = _MSVC_UYARI.search(metin, m.end()) if "C2220" in m.group(3) else None
        cikti[("derleme", "%s: %s" % ((w or m).group(1 if w else 2),
                                      _sade(w.group(2) if w else m.group(3))[:140]))] = 2.6
    alt = [x for x in _ALT_ISTISNA.findall(metin) if not x[0].endswith("AssertionError")]
    if alt and not any(a[0] == "istisna" for a in cikti):
        cikti[("altsurec", "%s: %s" % (alt[-1][0], _sade(alt[-1][1])[:140]))] = 2.2
    for s in k.govde.splitlines():
        m = _IZ.match(s)
        yol = m.group(1).replace("\\", "/") if m else ""
        if re.match(r"(?:hrma|native|tools|packaging)/", yol):
            cikti[("yer", yol + ":" + m.group(2))] = 1.8
    for y in _YOL.findall(metin):
        cikti[("yol", y.lstrip("./"))] = 1.4
    for ad in _adlar(metin):
        son = ad.split(".")[-1]
        if ad not in _ARAC_SOZU and son not in _ARAC_SOZU and not _OZET.fullmatch(ad):
            if not _YOL.fullmatch(ad):
                cikti[("ad", ad)] = 1.5
    if k.dosya:                 # tek başına küme kurmaz; onu ANAN bekçiyle birleştirir
        cikti.setdefault(("yol", k.dosya), 0.1)
    if any(a[0] == "derleme" for a in cikti):
        # Kök derleyicinin söylediğidir; ötekiler (derle.sh, modül adı) yalnız
        # sahibi ararken kullanılır, küme kurmaz.
        cikti = {a: w if a[0] == "derleme" else 0.0 for a, w in cikti.items()}
    return cikti


def yayginlik(kok=KOK):
    """``belirteç → kaç test dosyasında geçiyor`` işlevi."""
    sayac = collections.Counter()
    for p in (pathlib.Path(kok) / "tests").rglob("*.py"):
        b = _adlar(p.read_text(encoding="utf-8", errors="replace"))
        sayac.update(b)
    return lambda ad: sayac.get(ad, 0)


def kumele(kayitlar, yaygin=lambda b: 0):
    """Kırmızıları açgözlü küme örtüsüyle böler; her kırmızı TAM bir kümededir.

    Önce makinenin adıyla söylediği kökler (istisna, derleyici hatası, alt
    sürecin istisnası), sonra ortak alan/dosya adları. Her adımda en çok kırmızıyı en ayırt edici izle açıklayan küme alınır ve
    üyeleri havuzdan çıkar; zincirleme birleşme (A~B, B~C → A~C) olmaz.
    """
    kirmizi = [k for k in kayitlar if k.durum == "kirmizi"]
    iz = [izler(k) for k in kirmizi]
    tasiyan = collections.defaultdict(dict)
    for i, z in enumerate(iz):
        for anahtar, agirlik in z.items():
            if not agirlik or anahtar[0] == "ad" and yaygin(anahtar[1]) > EN_COK_YAYGINLIK:
                continue
            tasiyan[anahtar][i] = agirlik
    kalan, kumeler = set(range(len(kirmizi))), []

    def puan(anahtar):
        uye = [i for i in tasiyan[anahtar] if i in kalan]
        dugum = {(kirmizi[i].dosya, kirmizi[i].dugum) for i in uye}
        # Tek testin izi küme kurmaz: onu en açıklayıcı izi adlandırır.
        return (sum(tasiyan[anahtar][i] for i in uye) - 1.0 if len(dugum) > 1 else
                0.001 * max((tasiyan[anahtar][i] for i in uye), default=0), len(uye))

    while kalan:
        en = max(tasiyan, key=lambda a: (a[0] in _ADLI_KOK and puan(a)[0] > 0.01, puan(a),
                                         a[0] == "istisna", a))
        uye = sorted(i for i in tasiyan[en] if i in kalan)
        kumeler.append({"tur": en[0], "iz": en[1], "uyeler": [kirmizi[i] for i in uye],
                        "izler": collections.Counter(a for i in uye for a in iz[i]
                                                     if a[0] in ("ad", "yol", "yer"))})
        kalan -= set(uye)
        for a in list(tasiyan):
            if not any(i in kalan for i in tasiyan[a]):
                del tasiyan[a]
    # Birinin adı ötekinin üyelerinin en az üçte birinde geçen iki küme aynı köktür.
    for b in sorted((c for c in kumeler if len(c["uyeler"]) > 1 and c["tur"] not in _ADLI_KOK),
                    key=lambda c: len(c["uyeler"])):
        for a in kumeler:
            if a["tur"] in _ADLI_KOK:
                continue
            if a is not b and len(a["uyeler"]) >= len(b["uyeler"]) and (
                    3 * sum((b["tur"], b["iz"]) in izler(k) for k in a["uyeler"]) >= len(a["uyeler"])
                    or 3 * sum((a["tur"], a["iz"]) in izler(k) for k in b["uyeler"]) >= len(b["uyeler"])):
                a["uyeler"] += b["uyeler"]
                a["izler"].update(b["izler"])
                kumeler.remove(b)
                break
    # Tek kalan kırmızı, üyelerinin en az yarısıyla (aynı sınıftan üyeyle: biriyle)
    # ortak ayırt edici izi olan kümeye katılır.
    def ayirt(k):
        # 0,1 ağırlıklı iz testin kendi dosyasıdır; ortak kök kanıtı değildir.
        return {a for a, w in izler(k).items() if w > 1 and a[0] in ("ad", "yol", "yer") + _ADLI_KOK
                and not (a[0] == "ad" and yaygin(a[1]) > EN_COK_YAYGINLIK)}
    tekler = [c for c in kumeler if len(c["uyeler"]) == 1]
    coklar = [(c, [(ayirt(k), _sinif(k)) for k in c["uyeler"]])
              for c in kumeler if len(c["uyeler"]) > 1]
    for t in tekler:
        k = t["uyeler"][0]
        kendi, sinif = ayirt(k), _sinif(k)
        en, secilen = 0.0, None
        for c, uyeler in coklar:
            ortak = sum(bool(kendi & a) for a, _ in uyeler) / len(uyeler)
            if any(s == sinif and kendi & a for a, s in uyeler):
                ortak = max(ortak, 0.5)
            if ortak >= 0.5 and ortak > en:
                en, secilen = ortak, c
        if secilen is not None:
            secilen["uyeler"].append(k)
            secilen["izler"].update(t["izler"])
            kumeler.remove(t)
    kumeler.sort(key=lambda c: -len({(k.dosya, k.dugum) for k in c["uyeler"]}))
    return kumeler


# ---------------------------------------------------------------------------
# 3) Olası sahip dal: birleşme geçmişi
# ---------------------------------------------------------------------------

_DAL = re.compile(r"\b((?:v\d[\w.]*|ui|prova|dalga\d+)/[\w.-]+)")


def _git(*arg, kok=KOK, sure=180):
    r = subprocess.run(["git", "-C", str(kok), *arg], capture_output=True, text=True,
                       errors="replace", timeout=sure)
    if r.returncode != 0:
        raise RaporHatasi("git %s: %s" % (" ".join(arg[:3]), r.stderr.strip()[:200]))
    return r.stdout


def birlesmeler(taban, uc="HEAD", kok=KOK):
    """``taban..uc`` ana hattı (yeniden eskiye): ``[{dal, sha, konu, dosyalar}]``.

    Birleşme commit'i dalın adını taşır; doğrudan atılan commit "ana hat" sayılır.
    """
    ham = _git("log", "--first-parent", "-m", "--name-status", "--no-renames",
               "--format=%x01%h%x02%P%x02%s", "%s..%s" % (taban, uc), kok=kok)
    cikti = []
    for blok in ham.split("\x01")[1:]:
        ust, _, govde = blok.partition("\n")
        sha, ebeveyn, konu = ust.split("\x02")
        m = _DAL.search(konu)
        dosyalar = {s.split("\t", 1)[1]: s[0] for s in govde.splitlines() if "\t" in s}
        cikti.append({"dal": m.group(1) if m else "ana hat %s: %s" % (sha, konu[:60]), "sha": sha, "konu": konu,
                      "birlesme": len(ebeveyn.split()) > 1, "dosyalar": dosyalar})
    if not cikti:
        raise RaporHatasi("%s..%s aralığında commit yok" % (taban, uc))
    return cikti


def _belirteci_getiren(belirtec, taban, uc, hat, kok):
    """Belirtecin sayısını değiştiren ana hat adımları (``git log -S``)."""
    ham = _git("log", "--first-parent", "-m", "--format=%h", "-S", belirtec, "%s..%s" % (taban, uc),
               "--", "hrma", "native", "tools", "tests", "packaging", kok=kok)
    return [h for h in hat if h["sha"] in set(ham.split())]


def _kume_yollari(kume, hat):
    """Kümenin andığı dosyalar (kendi testleri hariç): ``Counter``.

    İleti çoğu kez yalnız dosya adını yazar; ad geçmişte TEK yola aitse çözülür.
    """
    testler = {k.dosya for k in kume["uyeler"]}
    adlar = collections.defaultdict(set)
    for h in hat:
        for y in h["dosyalar"]:
            adlar[y.rsplit("/", 1)[-1]].add(y)
    yollar = collections.Counter()
    for (tur, deger), adet in kume["izler"].items():
        if tur == "yer":
            deger = deger.rsplit(":", 1)[0]
        elif tur != "yol":
            continue
        if "/" not in deger:
            aday = {y for y in adlar.get(deger, ()) if y.startswith(("hrma/", "native/", "tools/"))}
            if len(aday) != 1:
                continue
            deger = next(iter(aday))
        if deger not in testler:
            yollar[deger] += adet
    return yollar


def sonradan_dokunan(kume, sonra):
    """Koşudan SONRA kümenin dosyalarına dokunan adımlar (olası onarım)."""
    ilgili = set(_kume_yollari(kume, sonra)) | {k.dosya for k in kume["uyeler"]}
    return [h for h in sonra if ilgili & set(h["dosyalar"])]


def sahip_bul(kume, hat, taban=None, uc="HEAD", kok=KOK, en_cok=3):
    """Kümenin olası sahipleri: ``[(puan, dal, [dayanak])]``, güçlüden zayıfa.

    Dayanaklar: iletide adı geçen ürün/test dosyasını değiştiren adım (3),
    kümenin ortak alan adını getiren adım (3), testin kendisini getiren ya da
    değiştiren adım (2 / 1). Bir dosyaya n adım dokunduysa puan bölünür ve
    son dokunan öne geçer. Dayanak yoksa liste boştur: tahmin yazılmaz.
    """
    puan, dayanak = collections.Counter(), collections.defaultdict(list)

    def ver(adimlar, agirlik, neden):
        for i, h in enumerate(adimlar[:6]):
            pay = agirlik * (0.6 if i == 0 and len(adimlar) > 1 else
                             1.0 if len(adimlar) == 1 else 0.4 / (min(len(adimlar), 6) - 1))
            puan[h["dal"]] += pay
            if neden not in dayanak[h["dal"]]:
                dayanak[h["dal"]].append("%s (%s)" % (neden, h["sha"]))

    n = len(kume["uyeler"])
    testler = {k.dosya for k in kume["uyeler"]}
    for yol, adet in _kume_yollari(kume, hat).most_common(12):
        ver([h for h in hat if yol in h["dosyalar"]], 3.0 * min(adet, n) / n, yol)
    if kume["tur"] == "ad" and taban:
        ver(_belirteci_getiren(kume["iz"].split(".")[-1], taban, uc, hat, kok), 3.0, "`%s`" % kume["iz"])
    for t in sorted(testler):
        tam = [h for h in hat if t in h["dosyalar"]]
        yeni = [h for h in tam if h["dosyalar"][t] == "A"]
        ver(yeni or tam, (2.0 if yeni else 1.0) / len(testler), t)
    return [(round(p, 2), dal, dayanak[dal][:3]) for dal, p in puan.most_common(en_cok)]


# ---------------------------------------------------------------------------
# 4) Kümeyi yeniden koşma
# ---------------------------------------------------------------------------

def _dugum_adi(k):
    return "%s::%s" % (k["dosya"], k["dugum"]) if k["dugum"] else k["dosya"]


def kos(dugumler, kok=KOK, junit=None, ek=(), sure=None, sessiz=False):
    """Yalnız verilen düğümleri koşar; seçimi ``on_kapi_liste`` eklentisi yapar.

    Dosyalar listede ilk geçtikleri sırayla koşar. Çıkış kodu döner.
    """
    with tempfile.TemporaryDirectory(prefix="hrma_kos.") as g:
        liste = pathlib.Path(g) / "arg.txt"
        liste.write_text("".join(d + "\n" for d in dugumler), encoding="utf-8")
        dosyalar = list(dict.fromkeys(d.split("::", 1)[0] for d in dugumler))
        komut = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p",
                 "tools.on_kapi_liste", "--tb=short", *ek, *dosyalar]
        if junit:
            komut.append("--junitxml=%s" % junit)
        ortam = {a: v for a, v in os.environ.items() if a not in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")}
        ortam.update(HRMA_ON_KAPI_ARG=str(liste), PYTHONPATH=str(kok), PYTHONDONTWRITEBYTECODE="1")
        try:
            return subprocess.run(komut, cwd=str(kok), env=ortam, timeout=sure,
                                  stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL if sessiz else None,
                                  stderr=subprocess.STDOUT if sessiz else None).returncode
        except subprocess.TimeoutExpired as h:
            raise RaporHatasi("koşu %s sn'de bitmedi" % sure) from h


# ---------------------------------------------------------------------------
# 5) Sıra bağımlılığı: birlikte kırmızı, tek başına yeşil
# ---------------------------------------------------------------------------

def _durumu(kosucu, dugumler, hedef):
    durum = kosucu(list(dugumler) + [hedef]).get(hedef)
    if durum is None:
        raise RaporHatasi("%s koşuda toplanmadı" % hedef)
    return durum


def _bozani_ara(kosucu, adaylar, hedef, acici):
    """İkiye bölerek hedefi kırmızı yapan TEK adayı bulur; bulunamazsa kalan küme döner."""
    while len(adaylar) > 1:
        orta = len(adaylar) // 2
        for yari in (adaylar[orta:], adaylar[:orta]):     # bozan çoğu kez yakındadır
            if _durumu(kosucu, acici(yari), hedef) == "kirmizi":
                adaylar = yari
                break
        else:
            return adaylar                                 # iki yarı da tek başına yetmiyor
    return adaylar


def sira_bagimliligi(sirali, hedefler, kosucu):
    """Her kırmızı için hüküm: ``{hedef: (hüküm, bozan)}``.

    ``sirali``: aynı süreçte koşmuş düğümler (koşu sırasıyla). ``kosucu``
    düğüm listesini yeni bir süreçte koşar, ``{düğüm: durum}`` döner.

    gercek   tek başına da kırmızı
    sira     tek başına yeşil, öncekilerle kırmızı; ``bozan`` = en küçük önceki küme
    gorulmedi tek başına da öncekilerle de yeşil (zaman, yük ya da ortam)
    """
    yer = {d: i for i, d in enumerate(sirali)}
    sonuc = {}
    for h in hedefler:
        if _durumu(kosucu, [], h) == "kirmizi":
            sonuc[h] = ("gercek", [])
            continue
        onceki = sirali[:yer[h]]
        if not onceki or _durumu(kosucu, onceki, h) != "kirmizi":
            sonuc[h] = ("gorulmedi", [])
            continue
        dosyalar = list(dict.fromkeys(d.split("::", 1)[0] for d in onceki))
        acici = lambda ds, o=onceki: [d for d in o if d.split("::", 1)[0] in set(ds)]  # noqa: E731
        kalan = _bozani_ara(kosucu, dosyalar, h, acici)
        if len(kalan) == 1:
            testler = _bozani_ara(kosucu, acici(kalan), h, list)
            kalan = testler if len(testler) == 1 else kalan
        sonuc[h] = ("sira", kalan)
    return sonuc


def _surec_kosucusu(kok, sure, sayac):
    def kosucu(dugumler):
        sayac[0] += 1
        with tempfile.TemporaryDirectory(prefix="hrma_sira.") as g:
            rapor = pathlib.Path(g) / "r.xml"
            kos(dugumler, kok=kok, junit=rapor, sure=sure, sessiz=True)
            if not rapor.is_file():
                raise RaporHatasi("koşu rapor üretmedi (%d düğüm)" % len(dugumler))
            return {_dugum_adi(k._asdict()): k.durum for k in junit_oku(rapor)}
    return kosucu


def _sira(a):
    kayitlar = junit_oku(a.rapor)
    kirmizi = [_dugum_adi(k._asdict()) for k in kayitlar if k.durum == "kirmizi"]
    hedefler = a.test or kirmizi
    yok = [h for h in hedefler if h not in kirmizi]
    if yok or not hedefler:
        raise RaporHatasi("raporda kırmızı olmayan hedef: %s" % (yok or "kırmızı yok"))
    sayac = [0]
    # Birlikte koşan testler atlananlar hariç, koşu sırasıyla.
    sirali = [_dugum_adi(k._asdict()) for k in kayitlar if k.durum != "atlandi"]
    sonuc = sira_bagimliligi(sirali, hedefler, _surec_kosucusu(KOK, a.sure, sayac))
    for h, (hukum, bozan) in sonuc.items():
        print({"gercek": "GERÇEK KIRMIZI   ", "sira": "SIRA BAĞIMLI     ",
               "gorulmedi": "TEKRARLANMADI    "}[hukum] + h)
        for b in bozan[:10]:
            print("    bozan: %s" % b)
        if len(bozan) == 1:
            print("    yeniden: python3 -m pytest '%s' '%s'" % (bozan[0], h))
    say = collections.Counter(h for h, _ in sonuc.values())
    print("%d kırmızı: %d gerçek, %d sıra bağımlı, %d tekrarlanmadı; %d ayrı koşu" % (
        len(sonuc), say["gercek"], say["sira"], say["gorulmedi"], sayac[0]))
    return 0


# ---------------------------------------------------------------------------
# 6) Süreler, yerel katsayı, tam süpürme planı
# ---------------------------------------------------------------------------

#: Bu süreden kısa testin CI ⟷ yerel oranı ölçüm gürültüsüdür [s].
KATSAYI_TABANI_S = 1.0


def test_sureleri(rapor_kumeleri):
    """``{(dosya, düğüm): medyan sn}`` — her öğe bir koşunun kayıtlarıdır.

    Atlanan ve KIRMIZI test girmez: kırmızı erken durur, süresi testin süresi
    değildir (derlenemeyen C++ testi 0 sn görünüyordu, yerelde 71 sn sürüyor).
    """
    top = collections.defaultdict(list)
    for kayitlar in rapor_kumeleri:
        koseli = collections.Counter()
        for k in kayitlar:
            if k.durum == "gecti" and k.dosya:
                koseli[(k.dosya, k.dugum)] = max(koseli[(k.dosya, k.dugum)], k.sure)
        for a, v in koseli.items():
            top[a].append(v)
    return {a: statistics.median(v) for a, v in top.items()}


def katsayi(ci, yerel):
    """Yerel/CI süre oranı: ``{medyan, q1, q3, toplam, n}`` (ortak ve ≥1 sn'lik testler)."""
    ortak = [a for a in ci if a in yerel and ci[a] >= KATSAYI_TABANI_S]
    if len(ortak) < 20:
        raise RaporHatasi("katsayı için ortak test az (%d < 20)" % len(ortak))
    oran = [yerel[a] / ci[a] for a in ortak]
    q = statistics.quantiles(oran, n=4)
    return {"medyan": round(q[1], 3), "q1": round(q[0], 3), "q3": round(q[2], 3),
            "toplam": round(sum(yerel[a] for a in ortak) / sum(ci[a] for a in ortak), 3), "n": len(ortak)}


def dosya_yukleri(ci, yerel, oran, test_sayisi=None, atlanan=()):
    """``({dosya: tahmini yerel sn}, {dosya: dayanak})``.

    CI'da ölçülen test CI × oran; yalnız yerelde ölçülen (tarayıcı, ccx) yerel
    süresiyle. CI'da atlanan ama yerelde koşacak (``atlanan``) ve hiç ölçülmemiş
    test, aynı durumdaki ölçülmüş testlerin (önce kendi dizininin) ortalamasını alır. Hiçbir raporda olmayan dosya sıfır sayılmaz: test sayısı × aynı
    dizinin test başına ortalaması. Yerel ölçüm CI'da da varsa kullanılmaz;
    tek bir duraklama (SIGSTOP, 140'lık yük) testi 16 kat uzun gösterebiliyor.
    """
    yuk, dayanak = collections.Counter(), {}
    say, top = collections.Counter(), collections.Counter()
    for a in set(ci) | set(yerel):
        v = ci[a] * oran if a in ci else yerel[a]
        yuk[a[0]] += v
        dayanak[a[0]] = "ci" if a in ci else dayanak.get(a[0], "yerel")
        for dizin in (a[0].rsplit("/", 1)[0], ""):
            say[dizin] += 1
            top[dizin] += v
    olcu = collections.defaultdict(list)
    for a in set(atlanan) & set(yerel):
        olcu[a[0].rsplit("/", 1)[0]].append(yerel[a])
        olcu[""].append(yerel[a])
    for d, _ in (a for a in atlanan if a not in ci and a not in yerel):
        kume = olcu[d.rsplit("/", 1)[0]] if len(olcu[d.rsplit("/", 1)[0]]) >= 20 else olcu[""]
        if kume:
            yuk[d] += sum(kume) / len(kume)
            dayanak[d] = "atlanan"
    for d, n in (test_sayisi or {}).items():
        if d not in yuk and n:
            dizin = d.rsplit("/", 1)[0]
            dizin = dizin if say[dizin] >= 20 else ""
            yuk[d] = n * top[dizin] / say[dizin]
            dayanak[d] = "ortalama"
    return yuk, dayanak


def parcala(yukler, n):
    """En ağır dosya en boş parçaya: ``[(sn, [dosya])]``."""
    parca = [[0.0, []] for _ in range(n)]
    for d in sorted(yukler, key=lambda d: (-yukler[d], d)):
        p = min(parca, key=lambda q: q[0])
        p[0] += yukler[d]
        p[1].append(d)
    return parca


def _plan(a):
    kosular = [oku([d]) for d in a.rapor]
    ci = test_sureleri(kosular)
    yerel = test_sureleri([oku(a.yerel)]) if a.yerel else {}
    atlanan = {(k.dosya, k.dugum) for k in kosular[0] if k.durum == "atlandi" and k.dosya and k.dugum}
    k = katsayi(ci, yerel) if yerel else None
    # Medyan tipik testin, toplam İŞİN oranıdır; ağır CFD testleri paralelde
    # medyandan çok yavaşlar (12 Eki 2026, üç parça: medyan 0,45, toplam 1,12).
    oranlar = [a.oran] if a.oran else [k["medyan"], k["toplam"]] if k else []
    if not oranlar:
        raise RaporHatasi("yerel katsayı yok: --yerel ya da --oran verin")
    if k:
        print("yerel/CI katsayısı (%d ortak test ≥ %.0f sn): medyan %.2f, çeyrekler %.2f–%.2f, "
              "toplam %.2f" % (k["n"], KATSAYI_TABANI_S, k["medyan"], k["q1"], k["q3"], k["toplam"]))
    agac = {p.relative_to(KOK).as_posix(): len(re.findall(
        r"(?m)^\s*(?:async )?def test_", p.read_text(encoding="utf-8", errors="replace")))
        for p in (KOK / "tests").rglob("test_*.py")}
    for oran in oranlar:
        yuk, dayanak = dosya_yukleri(ci, yerel, oran, agac, atlanan - set(ci))
        yuk = {d: v for d, v in yuk.items() if d in agac}
        say = collections.Counter(dayanak[d] for d in yuk)
        ek = sum(yuk.values()) - sum(v for d, v in dosya_yukleri(ci, yerel, oran, agac)[0].items() if d in agac)
        print("kullanılan oran %.2f; %d dosya: %d CI ölçümü, %d yalnız yerel ölçüm, %d dizin ortalaması; "
              "%d dosyada CI'da atlanıp yerelde koşacak test (%.0f dk, yerel ortalamayla tahmin)" % (
                  oran, len(yuk), say["ci"], say["yerel"], say["ortalama"], say["atlanan"], ek / 60))
        en = sorted(yuk, key=lambda d: -yuk[d])[:5]
        print("toplam iş %.0f dk; en uzun dosyalar: %s" % (
            sum(yuk.values()) / 60, ", ".join("%s %.0f dk" % (d, yuk[d] / 60) for d in en)))
        for n in a.parca:
            p = parcala(yuk, n)
            print("  %d parça: en uzun %.0f dk, en kısa %.0f dk" % (
                n, max(x[0] for x in p) / 60, min(x[0] for x in p) / 60))
            if a.liste_dizini:
                for i, (_, dosyalar) in enumerate(p, 1):
                    hedef = pathlib.Path(a.liste_dizini) / ("parca_%d_%d.txt" % (i, n))
                    hedef.write_text("\n".join(sorted(dosyalar)) + "\n", encoding="utf-8")
    return 0


def _sirala(a):
    kumeler_ = [oku([d]) for d in a.rapor]
    sure = test_sureleri(kumeler_)
    islev = collections.defaultdict(list)
    for (d, n), v in sure.items():
        islev[(d, n.split("[", 1)[0])].append(v)
    toplam = sum(sure.values())
    print("%d koşu, %d test, %d işlev, toplam %.1f dk" % (len(kumeler_), len(sure), len(islev), toplam / 60))
    birikim = 0.0
    for i, (ad, v) in enumerate(sorted(islev.items(), key=lambda x: -sum(x[1]))[:a.ilk], 1):
        birikim += sum(v)
        print("%3d %7.1f sn  %5.1f%%  %s::%s%s" % (i, sum(v), 100 * birikim / toplam, ad[0], ad[1],
                                                    " (%d parametre)" % len(v) if len(v) > 1 else ""))
    if a.kayit:
        from_yerel = test_sureleri([oku(a.yerel)]) if a.yerel else None
        kayit = sure_kaydi(sure, [str(x) for x in a.rapor],
                           katsayi(sure, from_yerel) if from_yerel else None,
                           {(k.dosya, k.dugum) for g in kumeler_ for k in g
                            if k.durum == "atlandi" and k.dosya and k.dugum})
        pathlib.Path(a.kayit).write_text(json.dumps(kayit, ensure_ascii=False, separators=(",", ":"))
                                         + "\n", encoding="utf-8")
        print("süre kaydı: %s (%d dosya)" % (a.kayit, len(kayit["dosyalar"])))
    return 0


SURE_BICIMI = "hrma-test-sureleri/1"


def sure_kaydi(sure, kaynak, oran, atlanan=()):
    """Ön kapının okuduğu kayıt: ``dosyalar[dosya][işlev] = sn`` ya da ``{parametre: sn}``.

    Parametreler yalnız işlevin toplamı 2 sn'yi aşınca tek tek yazılır.
    ``atlanan``: hiçbir koşuda koşmamış (hep atlanmış) düğümler; süresi yoktur,
    CI'da kızaramaz da (tarayıcı, ccx, docs kanıtı isteyen testler).
    """
    dosyalar = collections.defaultdict(lambda: collections.defaultdict(dict))
    for (d, n), v in sure.items():
        islev, _, p = n.partition("[")
        dosyalar[d][islev][p[:-1] if p else ""] = round(v, 3)
    ciplak = collections.defaultdict(set)
    for d, n in atlanan:
        if n.split("[", 1)[0] not in dosyalar.get(d, ()):
            ciplak[d].add(n.split("[", 1)[0])
    return {"bicim": SURE_BICIMI, "kaynak": kaynak, "yerel_katsayi": oran,
            "atlanan": {d: sorted(v) for d, v in sorted(ciplak.items())}, "dosyalar": {
        d: {i: ({p: v for p, v in sorted(ps.items())} if len(ps) > 1 and sum(ps.values()) > 2.0
                else round(sum(ps.values()), 3)) for i, ps in sorted(v.items())}
        for d, v in sorted(dosyalar.items())}}


# ---------------------------------------------------------------------------
# 7) Atlama bütçesinin ölçümü
# ---------------------------------------------------------------------------

def _butce(a):
    """CI'ın birleşik raporundan bütçeyi ölçer; ``ATLAMA_BUTCESI`` için sayıyı yazar."""
    sys.path.insert(0, str(KOK))
    from tools import atlama_kapisi as kapi
    raporlar = [p for y in map(pathlib.Path, a.rapor) for p in (
        y.rglob("pytest-report.xml") if y.is_dir() else [y]) if "dilim" not in p.parent.name]
    if len(raporlar) != 1:
        raise RaporHatasi("tek birleşik pytest-report.xml beklenir, %d bulundu" % len(raporlar))
    junit_oku(raporlar[0])                                  # rapor kendi sayısını tutuyor mu
    onek, _ = kapi.kanit_sozlesmesi(str(KOK))
    atlanan, modul, _, toplam = kapi.atlamalari_ayikla(str(raporlar[0]), onek)
    # STEP işine devredilen dosyalar KOŞUNUN commit'indeki iş akışından okunur;
    # bu ağacınki yeniyse sayı kayar (aday 4: 661 yerine 666 okunuyordu).
    with tempfile.TemporaryDirectory(prefix="hrma_butce.") as g:
        yol = pathlib.Path(g) / kapi.STEP_IS_AKISI
        yol.parent.mkdir(parents=True)
        yol.write_text(_git("show", "%s:%s" % (a.uc, kapi.STEP_IS_AKISI)), encoding="utf-8")
        step = kapi.step_devir_dosyalari(g)
    atlanan = [x for x in atlanan if not kapi.step_devri_mi(x, step)]
    dosya, neden = collections.Counter(), collections.defaultdict(collections.Counter)
    for ad, mesaj, _ in atlanan:
        d = _dosya_dugum(ad.split("::", 1)[0], ad.split("::", 1)[-1])[0] or ad
        dosya[d] += 1
        neden[d][re.sub(r"^Skipped: ", "", mesaj.split("\n")[0])[:90]] += 1
    onceki = {}
    if a.onceki:
        onceki = json.loads(pathlib.Path(a.onceki).read_text(encoding="utf-8"))["yesil"]["dosyalar"]
    for d in sorted(dosya, key=lambda d: (-(dosya[d] - onceki.get(d, 0)), d)):
        if dosya[d] != onceki.get(d, 0):
            print("  %+4d (%d) %s — %s" % (dosya[d] - onceki.get(d, 0), dosya[d], d,
                                            neden[d].most_common(1)[0][0]))
    for d in sorted(set(onceki) - set(dosya)):
        print("  %+4d (0) %s" % (-onceki[d], d))
    print("ölçülen atlama %d (toplanan %d, modül düzeyi %d); bugünkü bütçe %d" % (
        len(atlanan), toplam, len(modul), kapi.ATLAMA_BUTCESI))
    if modul:
        print("BÜTÇE YAZILMAZ: %d modül toplama düzeyinde atlandı, önce onlar çözülür: %s" % (
            len(modul), ", ".join(x[0].strip(":") for x in modul[:8])))
        return 1
    print("tools/atlama_kapisi.py: ATLAMA_BUTCESI = %d" % len(atlanan))
    return 0 if len(atlanan) == kapi.ATLAMA_BUTCESI else 1


# ---------------------------------------------------------------------------
# Komut satırı
# ---------------------------------------------------------------------------

YAPIT_DESENLERI = ("pytest-report", "step-report", "cekirdek-*-rapor-*")


def _indir(a):
    dizin = pathlib.Path(a.dizin) / str(a.kosu)
    if dizin.exists():
        raise RaporHatasi("%s zaten var; indirilen yapıt yeni bir dizine konur" % dizin)
    desen = list(YAPIT_DESENLERI) + (["pytest-report-dilim-*"] if a.dilimler else [])
    dizin.mkdir(parents=True)
    r = subprocess.run(["gh", "run", "download", str(a.kosu), "--repo", GH_DEPO, "-D", str(dizin)]
                       + [x for p in desen for x in ("-p", p)], capture_output=True, text=True, timeout=600)
    n = len(list(dizin.rglob("*.xml")))
    if r.returncode != 0 or not n:
        raise RaporHatasi("koşu %s: yapıt inmedi (%s)" % (a.kosu, r.stderr.strip()[:200]))
    print("%s: %d junit raporu" % (dizin, n))
    return 0


def _kumele(a):
    kayitlar = oku(a.rapor)
    kirmizi = [k for k in kayitlar if k.durum == "kirmizi"]
    kumeler = kumele(kayitlar, yayginlik())
    hat = birlesmeler(a.taban, a.uc) if a.taban else []
    sonra = []
    if a.taban and _git("rev-parse", a.uc) != _git("rev-parse", "HEAD"):
        sonra = birlesmeler(a.uc) if _git("rev-list", "-n1", "%s..HEAD" % a.uc).strip() else []
    tekil = {(k.dosya, k.dugum) for k in kirmizi}
    for y in map(pathlib.Path, a.rapor):
        if y.is_dir() and any(y.glob("*-report/*.xml")) and not (y / "pytest-report").is_dir():
            print("UYARI: %s içinde birleşik pytest-report yok; ana takımın dilimleri hiç test "
                  "koşmamış olabilir (testten önceki bir kapı düşmüştür). Aşağıdaki tablo eksiktir." % y)
    print("%d rapor kaydı, %d kırmızı (%d ayrı test, %d dosya) → %d küme" % (
        len(kayitlar), len(kirmizi), len(tekil), len({d for d, _ in tekil}), len(kumeler)))
    cikti = []
    # İletisi ayrı ama dosyası aynı kümeler çoğu kez tek kökün ayrı ölçümleridir:
    # birleştirilmez (kanıt yok), yanına yazılır.
    dosyada = collections.defaultdict(set)
    for i, c in enumerate(kumeler, 1):
        for k in c["uyeler"]:
            dosyada[k.dosya].add(i)
    for i, c in enumerate(kumeler, 1):
        komsu = sorted(set().union(*(dosyada[k.dosya] for k in c["uyeler"])) - {i})
        testler = sorted({(k.dosya, k.dugum) for k in c["uyeler"]})
        sahip = sahip_bul(c, hat, a.taban, a.uc) if hat else []
        onarim = [h["sha"] + " " + h["konu"][:70] for h in sonradan_dokunan(c, sonra)][:3]
        ornek = next((s for s in c["uyeler"][0].ileti.splitlines() if s.strip()), "")
        print("\n%d. %d test | ortak iz (%s): %s" % (i, len(testler), c["tur"], c["iz"][:110]))
        print("   ileti: %s" % ornek[:190])
        for p, dal, dayanak in sahip:
            print("   sahip? %4.1f %s ← %s" % (p, dal, "; ".join(dayanak)[:190]))
        if a.taban and not sahip:
            print("   sahip? bulunamadı (iletide değişen dosya ya da alan adı yok)")
        if komsu:
            print("   aynı test dosyasında kırmızı başka kümeler: %s" % ", ".join(map(str, komsu[:12])))
        for o in onarim:
            print("   koşudan sonra dokunan: %s" % o)
        for d, n in testler[:a.goster]:
            print("     %s::%s" % (d, n))
        if len(testler) > a.goster:
            print("     … %d test daha" % (len(testler) - a.goster))
        cikti.append({"no": i, "tur": c["tur"], "iz": c["iz"], "ileti": ornek,
                      "testler": [{"dosya": d, "dugum": n} for d, n in testler],
                      "kaynaklar": dict(collections.Counter(k.kaynak for k in c["uyeler"])),
                      "sahip": [{"puan": p, "dal": dal, "dayanak": dy} for p, dal, dy in sahip],
                      "sonradan": onarim, "ayni_dosyada": komsu})
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps(
            {"bicim": "hrma-kirmizi-kume/1", "rapor": [str(x) for x in a.rapor], "taban": a.taban,
             "uc": a.uc, "kirmizi": len(kirmizi), "kumeler": cikti}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        print("\nYeniden koşma: python3 tools/test_sureleri.py kos --kumeler %s --kume <no>" % a.json)
    return 0


def _kume_testleri(yol, nolar):
    veri = json.loads(pathlib.Path(yol).read_text(encoding="utf-8"))
    secilen = [c for c in veri["kumeler"] if not nolar or c["no"] in nolar]
    if not secilen:
        raise RaporHatasi("küme yok: %s" % nolar)
    return [_dugum_adi(t) for c in secilen for t in c["testler"]]


def _kos(a):
    dugumler = _kume_testleri(a.kumeler, set(a.kume or ()))
    eksik = sorted({d.split("::")[0] for d in dugumler if not (KOK / d.split("::")[0]).is_file()})
    if eksik:
        raise RaporHatasi("bu ağaçta olmayan test dosyası: %s" % ", ".join(eksik[:5]))
    return kos(dugumler, junit=a.junit, ek=["--collect-only"] if a.yalniz_topla else [])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    alt = ap.add_subparsers(dest="komut", required=True)
    p = alt.add_parser("indir", help="CI koşusunun junit yapıtlarını indir (salt okuma)")
    p.add_argument("--kosu", type=int, required=True)
    p.add_argument("--dizin", required=True)
    p.add_argument("--dilimler", action="store_true", help="dilim raporları da (sıra bağımlılığı için)")
    p.set_defaults(is_=_indir)
    p = alt.add_parser("kumele", help="kırmızıları köküne göre öbekle")
    p.add_argument("rapor", nargs="+", help="junit dizini/dosyası ya da ham iş günlüğü")
    p.add_argument("--taban", help="sahip dal bu committen sonraki birleşmelerde aranır (ör. main)")
    p.add_argument("--uc", default="HEAD", help="koşunun kaynağı olan commit")
    p.add_argument("--json", help="kümeleri yaz (``kos`` bunu okur)")
    p.add_argument("--goster", type=int, default=6)
    p.set_defaults(is_=_kumele)
    p = alt.add_parser("kos", help="bir kümeyi yeniden koş")
    p.add_argument("--kumeler", required=True)
    p.add_argument("--kume", type=int, action="append", help="tekrarlanabilir; verilmezse hepsi")
    p.add_argument("--junit")
    p.add_argument("--yalniz-topla", action="store_true")
    p.set_defaults(is_=_kos)
    p = alt.add_parser("sira", help="birlikte kırmızı, tek başına yeşil testi ve onu bozanı bul")
    p.add_argument("rapor", help="TEK sürecin junit raporu (yerel parça ya da CI dilimi)")
    p.add_argument("--test", action="append", help="yalnız bu düğüm (tekrarlanabilir)")
    p.add_argument("--sure", type=float, default=1800, help="tek koşunun süre sınırı [sn]")
    p.set_defaults(is_=_sira)
    p = alt.add_parser("sirala", help="test başına süre; ön kapının süre kaydı")
    p.add_argument("rapor", nargs="+", help="her öğe bir koşunun dizini")
    p.add_argument("--ilk", type=int, default=30)
    p.add_argument("--kayit", help="süre kaydını yaz")
    p.add_argument("--yerel", nargs="+", help="yerel junit (katsayı için)")
    p.set_defaults(is_=_sirala)
    p = alt.add_parser("plan", help="tam süpürmenin süre tahmini")
    p.add_argument("rapor", nargs="+", help="CI koşusu dizinleri")
    p.add_argument("--yerel", nargs="+", help="yerel junit parçaları")
    p.add_argument("--oran", type=float, help="yerel/CI oranı (verilmezse --yerel'den ölçülür)")
    p.add_argument("--parca", type=int, nargs="+", default=[2, 3, 4])
    p.add_argument("--liste-dizini", help="parça dosya listelerini yaz (parca_k_N.txt)")
    p.set_defaults(is_=_plan)
    p = alt.add_parser("butce", help="atlama bütçesini CI raporundan ölç")
    p.add_argument("rapor", nargs="+")
    p.add_argument("--uc", default="HEAD", help="koşunun kaynağı olan commit")
    p.add_argument("--onceki", help="önceki yeşil koşunun kaydı (ci_kirmizi.json) — dosya farkı")
    p.set_defaults(is_=_butce)
    a = ap.parse_args(argv)
    try:
        return a.is_(a)
    except (RaporHatasi, OSError, ValueError, KeyError, subprocess.SubprocessError) as h:
        print("HÜKÜM VERİLEMEDİ: %s" % h, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
