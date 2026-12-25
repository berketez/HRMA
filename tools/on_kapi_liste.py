#!/usr/bin/env python3
"""Ön kapı listesi — aday kesmeden önce yerelde koşacak testleri TÜRETİR (3.1.0).

Neden
-----
20 Kas 2026 (3.0.7 yayını): kod 09:45'te bitti, yayın 13:08. Aday döngüsünü
uzatan kırmızıların hiçbiri ürün hatası değildi (ASCII test adı tavanı, terim
bekçisi, form alanı eşlemesi, step-export listesi, atlama bütçesi …) ve hepsi
yerelde dakikalar içinde görülebilirdi. Karar (Berke, 20 Kas): aday kesmeden
önce kısa bir ön kapı + sürekli CI; başka hızlandırma yok.

Liste ELLE YAZILMAZ. İki kaynaktan türetilir:

1. **CI günlükleri** — ``aday/v3.0.*`` dallarının düşen ``tests`` koşularında
   bir kez bile kırmızı olmuş her test dosyası (``ci-oku``; yalnız
   ``gh run list`` / ``gh run view``, salt okuma). Sonuç bir JSON kaydıdır:
   GitHub günlükleri süreyle siler, kayıt kalır.
2. **Test kaynağı** — depo ağacını TARAYAN bekçiler (``rglob``/``glob``/
   ``os.walk``/``git ls-files`` … depo kökünden türeyen bir yol üstünde) ve
   böyle bir ``tools/`` betiğini çalıştıranlar. Yeni bir dosya eklemek bu
   bekçileri kırabilir; hangi dosyaya dokunulduğuna bakılarak bulunamazlar.

Atlama bütçesinin yerel hesabı (``butce``): son yeşil CI koşusunun ölçülmüş
atlama sayısı + o koşudan beri değişen test dosyalarının CI'da (Linux,
build123d/playwright'sız) ekleyeceği atlama − aynı dosyaların eski atlaması.

FAIL-CLOSED: kayıt okunamazsa, liste boşsa, bütçe ölçülemezse çıkış 2.

Kullanım::

    python3 tools/on_kapi_liste.py ci-oku --cikti <kayıt.json>
    python3 tools/on_kapi_liste.py liste [--duzey dosya]
    python3 tools/on_kapi_liste.py butce
"""

from __future__ import annotations

import argparse
import ast
import collections
import functools
import heapq
import json
import os
import pathlib
import re
import subprocess
import sys
import time

KOK = pathlib.Path(__file__).resolve().parents[1]

#: CI kırmızıları kaydı (depo köküne göre). Seyrek çıkarılmış ağaçta dosya
#: diskte olmayabilir; o zaman ``git show HEAD:`` ile okunur.
KAYIT_YOLU = "docs/scofield/raw/OH/V310/on-kapi/ci_kirmizi.json"
KAYIT_BICIMI = "hrma-on-kapi-ci/1"

#: Taranan aday dalları: 3.0.0 sonrası bütün 3.0.x adayları (3.0.5'in ilk iki
#: gününde aday dalının adı v3.0.1 idi).
DAL_DESENI = r"^aday/v3\.(?:0\.[1-9]|[1-9])"
#: ``main``in gecelik koşusu da okunur: aynı commit sonradan kızarabilir
#: (27 Kas 2026'dan beri böyle: pypdf 7.2.0). Aynı SHA'nın en çok bu kadar
#: düşen koşusu okunur; okunmayanların sayısı kayda yazılır.
ANA_DAL = "main"
EN_COK_AYNI_SHA = 5
GH_DEPO = "berketez/HRMA"

#: Hedef süre [dk] — Berke kararı 20 Kas 2026: "yerelde ~15 dk". Aşılırsa
#: liste KIRPILMAZ, sayı yazılır.
HEDEF_DK = 15.0


@functools.lru_cache(maxsize=None)
def _ayristir(kaynak):
    """``ast.parse`` — aynı kaynak liste adımında beş ayrı soruya cevap verir."""
    return ast.parse(kaynak)


class OnKapiHatasi(RuntimeError):
    """Ön kapı hüküm veremiyor (kayıt/bütçe/liste okunamadı)."""


# ---------------------------------------------------------------------------
# 1) Test kaynağı: depoyu tarayan bekçiler
# ---------------------------------------------------------------------------

_GEZEN_YONTEM = {"rglob", "glob", "iterdir", "walk"}
_GEZEN_ISLEV = {("os", "walk"), ("os", "listdir"), ("os", "scandir"),
                ("glob", "glob"), ("glob", "iglob")}
#: Kanıt dizinleri kaynak ağacı değildir; onları gezen test tarayıcı sayılmaz.
_KANIT_KOKLERI = ("docs",)


def _adlar(dugum):
    return {n.id for n in ast.walk(dugum) if isinstance(n, ast.Name)}


def _metinler(dugum):
    return [n.value for n in ast.walk(dugum)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _kanit_yolu(dugum):
    return any(m == k or m.startswith(k + "/") for m in _metinler(dugum)
               for k in _KANIT_KOKLERI)


def _depo_adlari(agac, tohum=("__file__",)):
    """Değeri ``tohum``dan (depo kökü) türeyen adlar (sabit noktaya dek)."""
    atama, cagri = [], []
    islevler = {n.name: [a.arg for a in n.args.posonlyargs + n.args.args]
                for n in ast.walk(agac)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for n in ast.walk(agac):
        if isinstance(n, ast.Assign):
            for h in n.targets:
                atama.append((_adlar(h), n.value))
        elif isinstance(n, (ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
            atama.append((_adlar(n.target), n.value))
        elif isinstance(n, (ast.For, ast.comprehension)):
            atama.append((_adlar(n.target), n.iter))
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id in islevler):
            cagri.append((islevler[n.func.id], n))
    depo = set(tohum)
    while True:
        once = len(depo)
        for hedefler, deger in atama:
            if _adlar(deger) & depo and not _kanit_yolu(deger):
                depo |= hedefler
        for parametreler, n in cagri:
            for ad, arg in zip(parametreler, n.args):
                if _adlar(arg) & depo and not _kanit_yolu(arg):
                    depo.add(ad)
        if len(depo) == once:
            return depo


def _tarama_dugumleri(agac, depo=None, gezenler=()):
    """Depo ağacını gezen çağrı düğümleri.

    ``gezenler``: kendisine verilen dizini gezen (başka dosyada tanımlı)
    yardımcıların adları; depo köküyle çağrılmaları da taramadır.
    """
    depo = _depo_adlari(agac) if depo is None else depo
    for n in ast.walk(agac):
        if not isinstance(n, ast.Call):
            continue
        ad = getattr(n.func, "id", getattr(n.func, "attr", None))
        kok = None
        if isinstance(n.func, ast.Attribute):
            if (isinstance(n.func.value, ast.Name)
                    and (n.func.value.id, n.func.attr) in _GEZEN_ISLEV):
                kok = n.args[0] if n.args else None
            elif n.func.attr in _GEZEN_YONTEM:
                kok = n.func.value
        adaylar = ([kok] if kok is not None else []) + (n.args if ad in gezenler else [])
        if any(_adlar(k) & depo and not _kanit_yolu(k) for k in adaylar):
            yield n
            continue
        # git ls-files / git grep: çalışma ağacının tamamı
        m = _metinler(n)
        if "git" in m and ("ls-files" in m or "grep" in m):
            yield n


def _parametre_gezenler(agac):
    """PARAMETRE olarak aldığı dizini (doğrudan ya da dolaylı) gezen işlevler."""
    islevler = []
    for d in agac.body:
        # test ve fikstür başka yerden dizinle çağrılmaz
        if (isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef))
                and not d.name.startswith("test_") and not d.decorator_list):
            par = {a.arg for a in d.args.posonlyargs + d.args.args} - {"tmp_path", "self"}
            if par:
                islevler.append((d, _depo_adlari(d, par)))
    gezenler = set()
    while True:
        yeni = {d.name for d, depo in islevler if d.name not in gezenler
                and any(True for _ in _tarama_dugumleri(d, depo, gezenler))}
        if not yeni:
            return gezenler
        gezenler |= yeni


def yardimci_tarayicilar(kok=KOK):
    """``tests/`` ve ``tools/`` altındaki ortak yardımcılar: ``(gezenler, tarayanlar)``.

    tarayanlar: depoyu kendiliğinden gezen işlev/sabit adları. Başka dosyadan
    ithal edilen ad bunlardan biriyse taramaya oradan ulaşılır.
    """
    gezenler, tarayanlar = set(), set()
    for p in sorted([*(pathlib.Path(kok) / "tests").rglob("*.py"),
                     *(pathlib.Path(kok) / "tools").glob("*.py")]):
        kaynak = p.read_text(encoding="utf-8")
        if p.name == pathlib.Path(__file__).name or not re.search(
                r"\b(rglob|glob|iterdir|walk|listdir|scandir|ls-files)\b", kaynak):
            continue
        agac = _ayristir(kaynak)
        gezenler |= _parametre_gezenler(agac)
        tarama = {n.lineno for n in _tarama_dugumleri(agac)}
        for d in agac.body:
            if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef)):
                adlar = set() if d.name.startswith("test_") or d.decorator_list else {d.name}
            elif isinstance(d, ast.Assign):
                adlar = set().union(*(_adlar(h) for h in d.targets))
            else:
                continue
            if any(d.lineno <= s <= d.end_lineno for s in tarama):
                tarayanlar |= adlar
    return gezenler, tarayanlar


def depo_tarama_satirlari(kaynak):
    """Depo ağacını gezen çağrıların satır numaraları (boş = taramıyor)."""
    return sorted({n.lineno for n in _tarama_dugumleri(_ayristir(kaynak))})


def _arac_deseni(arac):
    return re.compile(r"\btools[./]%s\b|\btools import [^\n]*\b%s\b|['\"]%s\.py['\"]"
                      % (arac, arac, arac))


def _ulasan_testler(kaynak, agac, kendisi_mi, tohum_adlar=()):
    """Bir özelliğe (tarama / atlama) ULAŞAN testler: ``{düğüm: {tohum satırı}}``.

    Dosya içi başvuru grafiği: işlev, yöntem, fikstür ve modül sabiti
    düğümdür. ``kendisi_mi(düğüm)`` özelliği doğrudan taşıyan satırları verir;
    başvuran, başvurduğunun satırlarını devralır (sabit nokta).
    """
    tasiyan = collections.defaultdict(set)          # ad -> tohum satırları
    for ad in tohum_adlar:                          # sözlükse değer, tohumun kimliğidir
        tasiyan[ad].add(tohum_adlar[ad] if isinstance(tohum_adlar, dict) else 0)
    birimler = []

    def ekle(dugum, saglar, kimlik=None):
        basvuru = {n.id for n in ast.walk(dugum) if isinstance(n, ast.Name)}
        basvuru |= {n.attr for n in ast.walk(dugum) if isinstance(n, ast.Attribute)
                    and isinstance(n.value, ast.Name) and n.value.id in ("self", "cls")}
        basvuru |= {a.arg for n in ast.walk(dugum) if isinstance(n, ast.arguments)
                    for a in n.args + n.kwonlyargs}
        kendi = set(kendisi_mi(dugum))
        for ad in saglar:
            tasiyan[ad] |= kendi
        birimler.append((saglar, basvuru - saglar, kimlik, kendi))

    for d in agac.body:
        if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef)):
            ekle(d, {d.name}, d.name if d.name.startswith("test_") else None)
        elif isinstance(d, ast.ClassDef):
            for y in d.body:
                if isinstance(y, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    test = d.name.startswith("Test") and y.name.startswith("test_")
                    ekle(y, {y.name}, "%s::%s" % (d.name, y.name) if test else None)
                elif isinstance(y, ast.Assign):
                    ekle(y, _adlar(y))
        elif isinstance(d, ast.Assign):
            ekle(d, set().union(*(_adlar(h) for h in d.targets)))
    degisti = True
    while degisti:
        degisti = False
        for saglar, basvuru, _, _ in birimler:
            gelen = set().union(*(tasiyan[ad] for ad in basvuru if ad in tasiyan))
            for ad in saglar:
                if gelen - tasiyan[ad]:
                    tasiyan[ad] |= gelen
                    degisti = True
    cikti = {}
    for _, basvuru, kimlik, kendi in birimler:
        if kimlik:
            hepsi = kendi.union(*(tasiyan[ad] for ad in basvuru if ad in tasiyan))
            if hepsi:
                cikti[kimlik] = hepsi
    return cikti


def tarayan_testler(kaynak, araclar=(), yardimcilar=((), ())):
    """Taramaya ULAŞAN test düğümleri: ``["test_x", "TestY::test_z", …]``."""
    agac = _ayristir(kaynak)
    satirlar = kaynak.splitlines()
    gezenler, tarayanlar = yardimcilar
    # Yalnız ``tests``/``tools``tan İTHAL edilen yardımcı adı sayılır.
    ithal = {a.asname or a.name for d in ast.walk(agac) if isinstance(d, ast.ImportFrom)
             and re.match(r"(tests|support|conftest|tools)\b", d.module or "") for a in d.names}
    tarama = {id(n) for n in _tarama_dugumleri(agac, gezenler=ithal & set(gezenler))}
    desenler = [_arac_deseni(a) for a in araclar]

    def kendisi(dugum):
        metin = "\n".join(satirlar[dugum.lineno - 1:dugum.end_lineno])
        if any(d.search(metin) for d in desenler):
            yield dugum.lineno
        for n in ast.walk(dugum):
            if id(n) in tarama:
                yield n.lineno

    tohum = ithal & set(tarayanlar)
    # ``from tools import x``: x'e başvuran test de tarar
    for d in agac.body:
        if isinstance(d, (ast.Import, ast.ImportFrom)):
            modul = (getattr(d, "module", None) or "").split(".")[-1]
            for a in d.names:
                if modul in araclar or a.name.split(".")[-1] in araclar:
                    tohum.add((a.asname or a.name).split(".")[0])
    return list(_ulasan_testler(kaynak, agac, kendisi, tohum))


def tarayan_araclar(kok=KOK):
    return sorted(p.stem for p in (pathlib.Path(kok) / "tools").glob("*.py")
                  if p.name != pathlib.Path(__file__).name
                  and depo_tarama_satirlari(p.read_text(encoding="utf-8")))


def tarayan_bekciler(kok=KOK):
    """``{test dosyası: [düğüm]}`` — depoyu kendisi ya da bir tools betiğiyle tarayan."""
    kok = pathlib.Path(kok)
    araclar, yardimcilar = tarayan_araclar(kok), yardimci_tarayicilar(kok)
    cikti = {}
    for p in sorted((kok / "tests").rglob("test_*.py")):
        dugumler = tarayan_testler(p.read_text(encoding="utf-8"), araclar, yardimcilar)
        if dugumler:
            cikti[p.relative_to(kok).as_posix()] = dugumler
    return cikti


# ---------------------------------------------------------------------------
# 2) CI günlükleri
# ---------------------------------------------------------------------------

_ZAMAN = re.compile(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
# Uzun test adında başlık TEK alt çizgiye iner ("_ TestX.test_y _"); hata
# bölümü içindeki "_ _ _ _" ayracı ise başlık değildir.
_BASLIK = re.compile(r"^_+ (?:ERROR (?:at (?:setup|teardown) of|collecting) )?"
                     r"([^\W_][^ ]*(?: .+?)?) _+$")
_BOLUM = re.compile(r"^=+ (.+?) =+$")
_SAYIM = re.compile(r"^(?:=+ )?(?=\d+ (?:failed|passed|error|skipped|deselected))(.*) in [\d.]+s")
_IZ = re.compile(r"^(tests/[\w/]+\.py):\d+: ")
_OZET = re.compile(r"^(?:FAILED|ERROR) (tests/[\w/]+\.py)")
_ATLAMA = re.compile(r"^SKIPPED \[(\d+)\] ([\w/.]+\.py)(?::\d+)?: (.*)$")
_TOPLAM = re.compile(r"^toplanan=(\d+) atlanan=(\d+) \(toplama_duzeyi=(\d+)\) butce=(\d+)")


def _satirlar(gunluk):
    """``gh run view --log`` → (iş adı, zaman damgasız satır)."""
    for ham in gunluk.splitlines():
        parca = ham.split("\t", 2)
        if len(parca) == 3:
            yield parca[0], _ZAMAN.sub("", parca[2])


def _tanim_dizini(kok):
    """``test işlevi adı → {dosya}`` (izi olmayan başlık için yedek yol)."""
    dizin = collections.defaultdict(set)
    for p in (pathlib.Path(kok) / "tests").rglob("*.py"):
        for ad in re.findall(r"^\s*(?:async )?def (test_\w+)",
                             p.read_text(encoding="utf-8"), re.M):
            dizin[ad].add(p.relative_to(kok).as_posix())
    return dizin


def dusenleri_coz(gunluk, kok=KOK, dizin=None):
    """Günlükteki kırmızılar: ``[{is, test, dosya}]``; dosya çözülemezse None.

    Dosya, hata bölümünün izindeki ``tests/…py:N:`` satırlarından okunur; izde
    birden çok dosya varsa (yardımcı modül) testi TANIMLAYAN seçilir.
    """
    dizin = _tanim_dizini(kok) if dizin is None else dizin
    bolumler, acik, hata_bolumunde = [], {}, {}
    for is_adi, satir in _satirlar(gunluk):
        m = _BOLUM.match(satir)
        if m:
            hata_bolumunde[is_adi] = m.group(1) in ("FAILURES", "ERRORS")
            acik.pop(is_adi, None)
            continue
        m = _OZET.match(satir)
        if m:
            bolumler.append({"is": is_adi, "test": satir.split(" ")[1], "iz": [m.group(1)]})
            continue
        m = _BASLIK.match(satir) if hata_bolumunde.get(is_adi) else None
        if m:
            acik[is_adi] = {"is": is_adi, "test": m.group(1), "iz": []}
            bolumler.append(acik[is_adi])
            continue
        if satir.startswith("##["):
            acik.pop(is_adi, None)
            continue
        m = _IZ.match(satir)
        if m and is_adi in acik:
            acik[is_adi]["iz"].append(m.group(1))
    cikti = []
    for b in bolumler:
        islev = re.split(r"[.\[]", b["test"].split("[")[0])[-1]
        aday = dizin.get(islev, set())
        dosya = next((d for d in b["iz"] if d in aday), None)
        if dosya is None:
            testler = [d for d in b["iz"] if pathlib.PurePath(d).name.startswith("test_")]
            if testler:
                dosya = testler[0]
            elif b["test"].startswith("tests/"):
                dosya = b["test"].split("::")[0].split(" ")[0]
            elif len(aday) == 1:
                dosya = next(iter(aday))
        cikti.append({"is": b["is"], "test": b["test"], "dosya": dosya})
    return cikti


def mutabakat(gunluk, kirmizi):
    """pytest'in kendi "N failed, M errors" sayısı ⟷ çözülen kırmızı.

    Döndürür: tutmayan işler ``[{is, pytest, cozulen}]``. Başlığı tanınmayan
    kırmızı böyle yakalanır; sessizce düşmez.
    """
    beklenen = collections.Counter()
    for is_adi, satir in _satirlar(gunluk):
        m = _SAYIM.match(satir)
        if m:
            beklenen[is_adi] += sum(int(n) for n in re.findall(r"(\d+) (?:failed|errors?)", m.group(1)))
    cozulen = collections.Counter(b["is"] for b in kirmizi)
    return [{"is": i, "pytest": beklenen[i], "cozulen": cozulen[i]}
            for i in sorted(set(beklenen) | set(cozulen)) if beklenen[i] != cozulen[i]]


def atlamalari_coz(gunluk):
    """Yeşil koşunun dökümü: dosya başına bütçeye SAYILAN atlama + CI'ın kendi toplamı."""
    kapi = _atlama_kapisi()
    onek, _ = kapi.kanit_sozlesmesi(str(KOK))
    devir = re.compile(kapi.STEP_DEVIR_DESENI)
    dosyalar, kurulu, toplam = collections.Counter(), set(), None
    for is_adi, satir in _satirlar(gunluk):
        m = _TOPLAM.match(satir)
        if m and (toplam is None or int(m.group(1)) > toplam["toplanan"]):
            toplam = {"toplanan": int(m.group(1)), "atlanan": int(m.group(2)),
                      "butce": int(m.group(4))}
        if not is_adi.startswith("pytest (dilim"):
            continue            # STEP işinin atlaması bütçeye girmez
        if satir.startswith("Successfully installed "):
            kurulu.update(_duz_ad(x.rsplit("-", 1)[0]) for x in satir.split()[2:])
        m = _ATLAMA.match(satir)
        if not m:
            continue
        n, dosya, gerekce = int(m.group(1)), m.group(2), m.group(3)
        if gerekce.startswith(onek) or devir.search(gerekce):
            continue
        dosyalar[dosya] += n
    if toplam is None:
        raise OnKapiHatasi("yeşil koşunun günlüğünde 'toplanan= atlanan= butce=' satırı yok")
    if not kurulu:
        raise OnKapiHatasi("yeşil koşunun günlüğünde kurulu dağıtım listesi yok")
    return {"dosyalar": dict(sorted(dosyalar.items())), "ci_toplami": toplam,
            "ci_kurulu": sorted(kurulu)}


def _atlama_kapisi():
    sys.path.insert(0, str(KOK))
    try:
        from tools import atlama_kapisi
    finally:
        sys.path.pop(0)
    return atlama_kapisi


def _gh(*arg, sure=300):
    r = subprocess.run(["gh", *arg, "--repo", GH_DEPO], capture_output=True,
                       text=True, timeout=sure)
    if r.returncode != 0:
        raise OnKapiHatasi("gh %s: %s" % (" ".join(arg[:3]), r.stderr.strip()[:200]))
    return r.stdout


def _gunluk(kimlik, dizin, tam=False):
    """Koşunun günlüğü; ``dizin`` verilirse önce oradaki kopya okunur."""
    ad = ("yesil_%s.log" if tam else "%s.log") % kimlik
    if dizin and (pathlib.Path(dizin) / ad).is_file():
        return (pathlib.Path(dizin) / ad).read_text(encoding="utf-8", errors="replace")
    metin = _gh("run", "view", str(kimlik), "--log" if tam else "--log-failed")
    if dizin:
        (pathlib.Path(dizin) / ad).write_text(metin, encoding="utf-8")
    return metin


def ci_oku(cikti, gunluk_dizini=None, desen=DAL_DESENI):
    kosular = json.loads(_gh(
        "run", "list", "--workflow", "tests.yml", "--limit", "1000", "--json",
        "databaseId,conclusion,headBranch,headSha,createdAt"))
    kosular.sort(key=lambda k: k["createdAt"])
    aday = [k for k in kosular if re.search(desen, k["headBranch"])]
    if not aday:
        raise OnKapiHatasi("aday dalı koşusu bulunamadı (desen %s)" % desen)
    ana = [k for k in kosular if k["headBranch"] == ANA_DAL
           and k["createdAt"] >= aday[0]["createdAt"]]
    ayni_sha, okunmayan = collections.Counter(), 0
    dizin = _tanim_dizini(KOK)
    dusen, okunan = collections.defaultdict(lambda: collections.defaultdict(set)), []
    cozulemeyen, tutmayan = [], []
    for k in aday + ana:
        if k["conclusion"] != "failure":
            continue
        if k in ana:
            ayni_sha[k["headSha"]] += 1
            if ayni_sha[k["headSha"]] > EN_COK_AYNI_SHA:
                okunmayan += 1
                continue
        metin = _gunluk(k["databaseId"], gunluk_dizini)
        kirmizi = dusenleri_coz(metin, dizin=dizin)
        tutmayan += [dict(t, kosu=k["databaseId"]) for t in mutabakat(metin, kirmizi)]
        okunan.append({"kosu": k["databaseId"], "dal": k["headBranch"],
                       "sha": k["headSha"], "kirmizi": len(kirmizi)})
        for b in kirmizi:
            if b["dosya"] is None:
                cozulemeyen.append({"kosu": k["databaseId"], "test": b["test"]})
                continue
            dusen[b["dosya"]][b["test"]].add(k["databaseId"])
    yesil = max((k for k in aday if k["conclusion"] == "success"),
                key=lambda k: k["createdAt"], default=None)
    if yesil is None:
        raise OnKapiHatasi("yeşil aday koşusu yok — atlama tabanı ölçülemiyor")
    kayit = {
        "bicim": KAYIT_BICIMI, "depo": GH_DEPO, "dal_deseni": desen,
        "ana_dalda_okunmayan": okunmayan,
        "dusen_kosular": okunan, "cozulemeyen": cozulemeyen, "mutabakati_tutmayan": tutmayan,
        "kirmizi_dosyalar": {d: {"testler": {t: sorted(n) for t, n in sorted(v.items())},
                                 "kosular": sorted(set().union(*v.values()))}
                             for d, v in sorted(dusen.items())},
        "yesil": dict(atlamalari_coz(_gunluk(yesil["databaseId"], gunluk_dizini, tam=True)),
                      kosu=yesil["databaseId"], dal=yesil["headBranch"], sha=yesil["headSha"]),
    }
    pathlib.Path(cikti).write_text(json.dumps(kayit, ensure_ascii=False, indent=1) + "\n",
                                   encoding="utf-8")
    return kayit


def kayit_oku(yol=None):
    """CI kırmızıları kaydı; okunamazsa hata ("ci-oku" / "ci-ekle" ile üretilir)."""
    return _depo_json(yol or KAYIT_YOLU, KAYIT_BICIMI, "kirmizi_dosyalar")


def ci_ekle(eski, kosular):
    """Kayda junit'ten okunan koşuları ekler: ``kosular = {koşu no: [Kayit]}``.

    Günlük yerine junit: test adı kısaltılmaz, dosya izden tahmin edilmez.
    """
    kayit = json.loads(json.dumps(eski))
    var = {k["kosu"] for k in kayit["dusen_kosular"]}
    for no, kayitlar in sorted(kosular.items()):
        if no in var:
            continue
        kirmizi = {(k.dosya, k.dugum) for k in kayitlar if k.durum == "kirmizi"}
        kayit["dusen_kosular"].append({"kosu": no, "kaynak": "junit", "kirmizi": len(kirmizi)})
        for d, n in sorted(kirmizi):
            v = kayit["kirmizi_dosyalar"].setdefault(d, {"testler": {}, "kosular": []})
            on, _, p = n.partition("[")
            ad = on.replace("::", ".") + ("[" + p if p else "")
            v["testler"][ad] = sorted(set(v["testler"].get(ad, [])) | {no})
            v["kosular"] = sorted(set(v["kosular"]) | {no})
    return kayit


# ---------------------------------------------------------------------------
# 3) Liste
# ---------------------------------------------------------------------------

def _sureler():
    d = json.loads((KOK / "tools" / "ci_dilim_agirliklari.json").read_text(encoding="utf-8"))
    return d.get("dosyalar") or {k: v for k, v in d.items()
                                 if k.startswith("tests/")}


def _dugum(ci_adi):
    """CI başlığı (``TestX.test_y[p]``) → pytest düğümü (``TestX::test_y``)."""
    ad = ci_adi.split("::", 1)[1].replace("::", ".") if "::" in ci_adi else ci_adi
    return ad.split("[", 1)[0].strip().replace(".", "::")


def _tanimli_testler(kaynak):
    cikti = set()
    for d in _ayristir(kaynak).body:
        if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef)):
            cikti.add(d.name)
        # pytest yalnız adı 'Test' ile başlayan sınıfı ve TestCase'i toplar;
        # betik olarak da koşan 'XTest' sınıfının yöntemleri listeye girerse
        # kapı "toplanmadı" deyip hiçbir test koşmadan kapanıyordu.
        elif isinstance(d, ast.ClassDef) and (
                d.name.startswith("Test")
                or any(ast.unparse(b).endswith("TestCase") for b in d.bases)):
            cikti |= {"%s::%s" % (d.name, y.name) for y in d.body
                      if isinstance(y, (ast.FunctionDef, ast.AsyncFunctionDef))}
    return cikti


def liste_uret(kayit, kok=KOK, duzey="test"):
    """``[([pytest argümanı], dosya, gerekçe)]``.

    ``duzey="test"``: CI'da kırmızı olmuş TESTLER + taramaya ulaşan testler.
    ``duzey="dosya"``: CI'da kırmızı olmuş dosya BÜTÜN koşar (daha uzun).
    Adı değişmiş/silinmiş kırmızı testin dosyası her iki düzeyde bütün koşar:
    neyin yerini aldığı bilinmez, sessizce düşürülmez.
    """
    kok = pathlib.Path(kok)
    kirmizi = {d: v for d, v in kayit["kirmizi_dosyalar"].items() if (kok / d).is_file()}
    tarayan = tarayan_bekciler(kok)
    if not kirmizi or not tarayan:
        raise OnKapiHatasi("ön kapı listesi eksik (CI kırmızısı %d, tarayan %d dosya) — "
                           "hüküm verilemez" % (len(kirmizi), len(tarayan)))
    satirlar = []
    for d in sorted(set(kirmizi) | set(tarayan)):
        gerekce, dugumler = [], set(tarayan.get(d, ()))
        if dugumler:
            gerekce.append("depoyu tarar (%d test)" % len(dugumler))
        butun = False
        if d in kirmizi:
            v = kirmizi[d]
            kir = {_dugum(t) for t in v["testler"]}
            kayip = kir - _tanimli_testler((kok / d).read_text(encoding="utf-8"))
            butun = duzey == "dosya" or bool(kayip)
            dugumler |= kir
            gerekce.insert(0, "CI'da kırmızı oldu (%d test, %d koşu%s)" % (
                len(kir), len(v["kosular"]), "; adı değişen %d" % len(kayip) if kayip else ""))
        satirlar.append(([d] if butun else ["%s::%s" % (d, k) for k in sorted(dugumler)],
                         d, "; ".join(gerekce)))
    return satirlar


# ---------------------------------------------------------------------------
# 3b) Süreye sığan seçim: dakikada en çok kırmızı
# ---------------------------------------------------------------------------

#: CI junit'inden test başına süre (``tools/test_sureleri.py sirala --kayit``).
SURE_KAYDI = "docs/scofield/raw/OH/V310/on-kapi/test_sureleri.json"
SURE_BICIMI = "hrma-test-sureleri/1"

#: Süre bantlarının üst sınırları [CI sn]; uzun test daha çok kod koşar, daha sık kızarır.
SURE_BANTLARI = (0.03, 0.3, 1.0, 5.0, 20.0, float("inf"))
#: Test işlevinin o adayda kırmızı çıkma oranı: ``SINIF_ORANI[sınıf][süre bandı]``.
#: H önceden kızarmış, S depoyu tarar, K dosyası değişti, T değişen dosyayı
#: kullanır, - hiçbiri. Ölçüm: 3.0.5–3.0.7 ve 3.1.0-derleme-1'in 17 düşen aday
#: koşusu, 327 769 işlev-koşu; her koşuda yalnız ÖNCE bilinen özellikle. Bandı az
#: örnekli hücre sınıf oranına çekilir (300 sözde gözlem), süreyle azalmaz.
#: Üreten: docs/scofield/raw/OH/V310/on-kapi/geriye_donuk.py.
SINIF_ORANI = {
    "H": (0.02323, 0.04828, 0.04828, 0.04828, 0.04828, 0.04828),
    "S": (0.00192, 0.00502, 0.00502, 0.01192, 0.01192, 0.01234),
    "K": (0.00056, 0.00154, 0.00916, 0.00998, 0.00998, 0.00998),
    "T": (0.00050, 0.00096, 0.00226, 0.00237, 0.00318, 0.00495),
    "-": (0.00001, 0.00005, 0.00013, 0.00019, 0.00027, 0.00069),
}
#: Temsilci yeşilken aynı işlevin başka parametresinin kırmızı çıkma payı.
EK_PARAMETRE_PAYI = 0.1
#: Aynı dosyadan seçilen her ek testin değer çarpanı (kırmızılar dosyada kümelenir).
#: 1,00 / 0,97 / 0,90 / 0,70 geriye dönük denendi; 0,97 hiçbir sürümde belirgin kaybettirmedi.
DOSYA_SONUMU = 0.97
#: pytest'in test başına kendi yükü [s] (toplama, rapor); 0 sn'lik test bedava sayılmaz.
TEST_YUKU_S = 0.004
#: Dosya başına toplama (içe aktarma) yükü [CI sn].
DOSYA_YUKU_S = 0.1
#: Ortak fikstürün bedelini taşıyan test bu süreden uzunsa gizli maliyet sayılır [s].
AGIR_TEST_S = 1.0


def _ortak_dugumler(agac):
    """Bir kez hesaplanıp paylaşılanlar: geniş kapsamlı fikstür, önbellekli işlev, boş modül sözlüğü."""
    def ortak_mi(d):
        m = " ".join(ast.unparse(im) for im in getattr(d, "decorator_list", []))
        return bool(re.search(r"fixture\(.*scope=['\"](module|class|session|package)", m)
                    or re.search(r"\b(lru_cache|cache)\b", m))
    adlar = [d for d in ast.walk(agac)
             if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef)) and ortak_mi(d)]
    # Elle tutulan önbellek: ``_ONBELLEK = {}`` gibi boş modül sözlüğü.
    return adlar + [d for d in agac.body if isinstance(d, ast.Assign)
                    and isinstance(d.value, ast.Dict) and not d.value.keys]


def ortak_yardimcilar(kok=KOK):
    """``{modül ya da conftest dizini: {ad}}`` — BAŞKA dosyadan kullanılan ortak kaynaklar.

    Önbellekli işlevi çağıran yardımcı da ortaktır (sabit nokta).
    """
    kok, cikti = pathlib.Path(kok), {}
    for p in (kok / "tests").rglob("*.py"):
        metin = p.read_text(encoding="utf-8")
        if not re.search(r"scope=|cache\b|^_?[A-Z_]+ = \{\}", metin, re.M):
            continue
        agac = _ayristir(metin)
        adlar = set()
        for d in _ortak_dugumler(agac):
            adlar |= {d.name} if hasattr(d, "name") else set().union(*(_adlar(h) for h in d.targets))
        islevler = {d.name: _adlar(d) for d in agac.body if isinstance(d, ast.FunctionDef)
                    and not d.name.startswith("test_")}
        while True:
            yeni = {n for n, k in islevler.items() if n not in adlar and k & adlar}
            if not yeni:
                break
            adlar |= yeni
        yol = p.relative_to(kok)
        cikti[yol.parent.as_posix() if p.name == "conftest.py" else
              ".".join(yol.with_suffix("").parts)] = adlar
    return cikti


def paylasilan_tohumlar(kaynak, dosya="", yardimcilar=None):
    """``{test düğümü: {ortak kaynağın kimliği}}``.

    junit ortak hesabın süresini İLK kullanan teste yazar; o test seçilmezse
    bedeli sıradaki öder. Dosya içindeki kaynağın kimliği satır numarası,
    conftest'ten ya da başka test modülünden gelenin kimliği ``modül:ad``dır.
    """
    agac = _ayristir(kaynak)
    dis = {}
    for m, adlar in (yardimcilar or {}).items():
        if "/" in m or m == "tests":
            if dosya.startswith(m + "/"):
                dis.update({a: "%s:%s" % (m, a) for a in adlar})
    for d in ast.walk(agac):
        if isinstance(d, ast.ImportFrom) and yardimcilar:
            adlar = yardimcilar.get(d.module or "", ())
            dis.update({(a.asname or a.name): "%s:%s" % (d.module, a.name) for a in d.names if a.name in adlar})
    kimlikler = {id(d) for d in _ortak_dugumler(agac)}
    return _ulasan_testler(kaynak, agac, lambda d: [d.lineno] if id(d) in kimlikler else [], dis)


def dogrudan_tuketiciler(degisen, kok=KOK):
    """``{test dosyası}`` — değişen dosyayı ithal eden ya da adıyla anan testler."""
    moduller, adlar = set(), set()
    for d in degisen:
        if re.match(r"tests/(?:.*/)?test_\w+\.py$", d):
            continue
        adlar.add(d.rsplit("/", 1)[-1])
        if d.endswith(".py"):
            moduller.add(re.sub(r"\.__init__$", "", d[:-3].replace("/", ".")))
    if not adlar:
        return set()
    desen = re.compile(r"(?<![\w.-])(?:%s)(?![\w-])" % "|".join(
        sorted(map(re.escape, adlar), key=len, reverse=True)))
    ithal = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import\s+(\(?[^#\n]*)|import\s+([\w., ]+))", re.M)
    cikti = set()
    for p in (pathlib.Path(kok) / "tests").rglob("test_*.py"):
        metin = p.read_text(encoding="utf-8", errors="replace")
        anilan = set()
        for kaynak, neler, duz in ithal.findall(metin):
            anilan |= {kaynak} | {"%s.%s" % (kaynak, x) for x in re.findall(r"\w+", neler)}
            anilan |= set(re.split(r"[ ,]+", duz))
        if anilan & moduller or desen.search(metin):
            cikti.add(p.relative_to(kok).as_posix())
    return cikti


def _sinif(dosya, islev, gecmis, tarayan, degisen, tuketici):
    """Testin önceden bilinen EN GÜÇLÜ özelliği (H, S, K, T, -)."""
    if (dosya, islev) in gecmis:
        return "H"
    if (dosya, islev) in tarayan:
        return "S"
    return "K" if dosya in degisen else "T" if dosya in tuketici else "-"


def _dosya_adimlari(ogeler, sonum, dis_bedel=None):
    """Bir dosyanın öğeleri → ``[(değer, süre, [düğüm])]``, oranı azalan adımlar.

    ``ogeler``: ``[(değer, sn, düğüm, {ortak kaynak})]``. Dosyanın içe aktarma
    yükü ilk adıma yazılır. Ortak kaynağın bedeli en ağır kullanıcısının
    (taşıyıcı) süresidir ve bir kez ödenir: taşıyıcıdan önce seçilen ilk
    kullanıcı öder, sonra taşıyıcıdan düşülür (süre fikstürün de olsa testin
    kendisinin de olsa ikisinin toplamı aynıdır). Yalnız hafif kullanıcı
    seçilirse hesap ÜST sınırdır. Oranı artan komşu adımlar birleştirilir;
    böylece yükü tek başına kaldıramayan ucuz testler birlikte değerlendirilir.
    """
    tasiyici = {}
    for i, o in enumerate(ogeler):
        for z in o[3]:
            if z not in tasiyici or o[1] > ogeler[tasiyici[z]][1]:
                tasiyici[z] = i
    # Başka dosyayla paylaşılan kaynağın bedelini bu dosyada kimse taşımıyor olabilir.
    for z, v in (dis_bedel or {}).items():
        if z in tasiyici and ogeler[tasiyici[z]][1] < 0.5 * v:
            tasiyici[z] = None
    bedel = {z: ogeler[i][1] if i is not None else dis_bedel[z] for z, i in tasiyici.items()}
    bedel = {z: v for z, v in bedel.items() if v >= AGIR_TEST_S}
    vekil, kalan, adimlar = set(), set(range(len(ogeler))), []

    def maliyet(i):
        if i in vekil:
            return TEST_YUKU_S
        return ogeler[i][1] + max((bedel[z] for z in ogeler[i][3] if z in bedel and tasiyici[z] != i),
                                  default=0.0)

    yigin = [(-ogeler[i][0] / maliyet(i), i) for i in kalan]
    heapq.heapify(yigin)
    while kalan:
        eksi, i = heapq.heappop(yigin)
        if i not in kalan:
            continue
        kalan.discard(i)
        n = sum(len(a[2]) for a in adimlar)
        adim = [ogeler[i][0] * sonum ** n, maliyet(i) + (0.0 if adimlar else DOSYA_YUKU_S), [ogeler[i][2]]]
        for z in ogeler[i][3]:
            if z in bedel:                          # ödendi
                del bedel[z]
                if tasiyici[z] not in (i, None):
                    vekil.add(tasiyici[z])
                for j in kalan:
                    if z in ogeler[j][3]:
                        heapq.heappush(yigin, (-ogeler[j][0] / maliyet(j), j))
        while adimlar and adimlar[-1][0] * adim[1] <= adim[0] * adimlar[-1][1]:
            o = adimlar.pop()
            adim = [o[0] + adim[0], o[1] + adim[1], o[2] + adim[2]]
        adimlar.append(adim)
    return adimlar


def butceye_sec(islevler, butce_s, oran=None, ek_pay=EK_PARAMETRE_PAYI, sonum=DOSYA_SONUMU, onde=()):
    """Değer/süre oranına göre seçim: ``([(dosya, düğüm)], tahmini sn)``.

    ``islevler``: ``[(dosya, işlev, sınıf, {parametre: sn}, {ortak kaynak})]``.
    Ağır işlevin parametrelerinden ``onde`` (geçmişte kızarmış) olan, yoksa en
    ucuzu temsilcidir; ötekiler düşük değerle ayrı yarışır. Dosya içi sıra ve
    ortak bedeller ``_dosya_adimlari``nda; dosyalar arası seçim oran sırasıyladır.
    """
    oran = SINIF_ORANI if oran is None else oran
    dosyalar, dis_bedel = collections.defaultdict(list), collections.defaultdict(float)
    for dosya, islev, sinif, parca, ortak in islevler:
        for z in ortak:
            if isinstance(z, str):
                dis_bedel[z] = max(dis_bedel[z], *parca.values())
        sirali = sorted(parca.items(), key=lambda x: (
            (dosya, "%s[%s]" % (islev, x[0])) not in onde, x[1], x[0]))
        toplam_sn = sum(parca.values())
        bol = len(sirali) > 1 and toplam_sn > AGIR_TEST_S
        deger = oran[sinif][next(j for j, u in enumerate(SURE_BANTLARI) if toplam_sn < u)]
        for i, (p, v) in enumerate(sirali if bol else [(None, toplam_sn)]):
            ad = "%s[%s]" % (islev, p) if p else islev
            dosyalar[dosya].append((deger * (ek_pay if i else 1.0),
                                    v + TEST_YUKU_S * (1 if bol else len(parca)), ad, ortak))
    adimlar = sorted((-a[0] / a[1], d, n, a) for d, o in dosyalar.items()
                     for n, a in enumerate(_dosya_adimlari(o, sonum, dis_bedel)))
    secilen, toplam, kapali = [], 0.0, set()
    for _, d, _, (_, sn, dugumler) in adimlar:
        if d in kapali or toplam + sn > butce_s:
            kapali.add(d)                           # sonraki adımın bedeli buna dayanır
            continue
        toplam += sn
        secilen += [(d, n) for n in dugumler]
    return sorted(secilen), toplam


def _depo_json(yol, bicim, dolu):
    """Depodaki JSON kayıt; diskte yoksa (seyrek ağaç) commit'ten. Okunamazsa hata."""
    try:
        if pathlib.Path(yol).is_absolute() or (KOK / yol).is_file():
            metin = (KOK / yol).read_text(encoding="utf-8")
        else:
            metin = subprocess.run(["git", "-C", str(KOK), "show", "HEAD:" + str(yol)],
                                   capture_output=True, text=True, check=True, timeout=60).stdout
        kayit = json.loads(metin)
    except (OSError, ValueError, subprocess.SubprocessError) as h:
        raise OnKapiHatasi("kayıt okunamadı (%s): %s" % (yol, h)) from h
    if kayit.get("bicim") != bicim or not kayit.get(dolu):
        raise OnKapiHatasi("%s: %s biçiminde değil ya da boş" % (yol, bicim))
    return kayit


def native_dosyalari(kok=KOK):
    """Yerel C++ derlemesi isteyen test dosyaları; ön kapıya alınmaz.

    CI bunları ayrı işlerde GCC ve MSVC ile derleyip koşar; Mac'in clang'ı o
    kırmızıları (uyarı = hata, DLL) gösteremez, burada yalnız süre yerler.
    """
    try:
        sys.path.insert(0, str(KOK))
        from tools import cfd_native_platform_olcum as p
        return p.yerel_test_dosyalari(pathlib.Path(kok))
    except (ImportError, OSError, AttributeError) as h:
        raise OnKapiHatasi("C++ test kümesi türetilemedi: %s" % h) from h
    finally:
        sys.path.pop(0)


def sureli_liste(kayit, sureler, degisen, butce_s, kok=KOK):
    """Süreye sığan küme: ``[(dosya, [düğüm], sınıflar, CI sn)]``, değerliden değersize.

    ``butce_s`` CI saniyesidir (yerel süre / yerel katsayı). Süresi ölçülmemiş
    test 0 sayılmaz: dosyasının, yoksa dizininin, yoksa takımın işlev başına
    ortalamasını alır.
    """
    kok = pathlib.Path(kok)
    gecmis = {(d, _dugum(t)) for d, v in kayit["kirmizi_dosyalar"].items() for t in v["testler"]}
    tarayan = {(d, n) for d, l in tarayan_bekciler(kok).items() for n in l}
    tuketici = dogrudan_tuketiciler(degisen, kok)
    if not gecmis or not tarayan:
        raise OnKapiHatasi("ön kapı listesi eksik (geçmiş kırmızı %d, tarayan %d)"
                           % (len(gecmis), len(tarayan)))
    olculen = sureler["dosyalar"]
    dizin = collections.defaultdict(list)
    for f, l in olculen.items():
        for v in l.values():
            dizin[f.rsplit("/", 1)[0]].append(sum(v.values()) if isinstance(v, dict) else v)
    toplam = [v for l in dizin.values() for v in l]

    def ortalama(d):
        kume = [sum(v.values()) if isinstance(v, dict) else v for v in olculen.get(d, {}).values()]
        kume = kume or (dizin[d.rsplit("/", 1)[0]] if len(dizin[d.rsplit("/", 1)[0]]) >= 20 else toplam)
        return sum(kume) / len(kume)
    # CI'da atlanan test CI'ı kızartamaz: ölçülmüş atlananlar ile ölçümü olmayan
    # testlerden CI ortamında (Linux, kurulu paketler) atlanacağı kesin olanlar.
    atlanan = {(d, n) for d, l in sureler.get("atlanan", {}).items() for n in l}
    kurulu = set((kayit.get("yesil") or {}).get("ci_kurulu") or ())
    step = set(_atlama_kapisi().step_devir_dosyalari(str(kok))) if kurulu else set()
    yardimcilar, native = ortak_yardimcilar(kok), set(native_dosyalari(kok))
    islevler, sinif, bilinmeyen, elenen = [], {}, 0, 0
    for p in sorted((kok / "tests").rglob("test_*.py")):
        d = p.relative_to(kok).as_posix()
        kaynak = p.read_text(encoding="utf-8")
        kayitli = olculen.get(d, {})
        ort = ortalama(d)
        ortak = paylasilan_tohumlar(kaynak, d, yardimcilar)
        adlar = sorted(n for n in _tanimli_testler(kaynak) if n.split("::")[-1].startswith("test_"))
        if d in native:
            elenen += len(adlar)
            continue
        kesin = {n for n in adlar if n not in kayitli and (d, n) in atlanan}
        if kurulu and any(n not in kayitli and n not in kesin for n in adlar):
            kesin |= set(ci_atlamalari(kaynak, kurulu, step_isinde=d in step)[0]) - set(kayitli)
        for n in adlar:
            if n in kesin:
                elenen += 1
                continue
            v = kayitli.get(n)
            bilinmeyen += v is None
            parca = {q: float(x) for q, x in v.items()} if isinstance(v, dict) else {
                "": float(ort if v is None else v)}
            sinif[(d, n)] = _sinif(d, n, gecmis, tarayan, set(degisen), tuketici)
            islevler.append((d, n, sinif[(d, n)], parca, ortak.get(n, set())))
    onde = {(d, t.split("::", 1)[-1].replace(".", "::", t.split("[")[0].count(".")))
            for d, v in kayit["kirmizi_dosyalar"].items() for t in v["testler"] if "[" in t}
    secilen, sure = butceye_sec(islevler, butce_s, onde=onde)
    dosyalar = collections.defaultdict(list)
    for d, n in secilen:
        dosyalar[d].append(n)
    sn = {(d, n): v for d, n, _, v, _ in islevler}

    def yogunluk(d):
        deger = sum(SINIF_ORANI[sinif[(d, n.split("[", 1)[0])]][0] for n in dosyalar[d])
        bedel = sum(TEST_YUKU_S + (sn[(d, n.split("[", 1)[0])].get(n.split("[", 1)[1][:-1], 0.0)
                                   if "[" in n else sum(sn[(d, n)].values())) for n in dosyalar[d])
        return deger / bedel, bedel
    cikti = [(d, dosyalar[d], "".join(sorted({sinif[(d, n.split("[", 1)[0])] for n in dosyalar[d]})),
              yogunluk(d)[1]) for d in sorted(dosyalar, key=lambda d: (-yogunluk(d)[0], d))]
    return cikti, {"sure": sure, "islev": len(islevler), "secilen": len(secilen),
                   "sinif": collections.Counter(sinif[(d, n.split("[", 1)[0])] for d, n in secilen),
                   "sinif_toplam": collections.Counter(sinif.values()), "suresiz": bilinmeyen, "elenen": elenen}


# ---------------------------------------------------------------------------
# 4) Atlama bütçesinin yerel hesabı
# ---------------------------------------------------------------------------

#: Koşulun CI'daki değeri çözülemedi (ör. çalışma anı durumu).
BILINMIYOR = object()

_CI_PLATFORM = {"sys.platform": "linux", "os.name": "posix"}
#: CI koşucusundaki komut satırı araçları. Kaynak: tests.yml "Node.js" adımı
#: (yokluğu kapıyı kapatır) ve yeşil koşu 44700957007'nin atlama gerekçeleri
#: ("pdftotext kurulu değil", "makensis yok"). Listede olmayan ÇÖZÜLEMEZ.
_CI_ARACLARI = {"node": True, "git": True, "bash": True,
                "pdftotext": False, "makensis": False}


class _CiKosulu:
    """``skipif`` koşulunu CI ortamı (Linux + kurulu dağıtım kümesi) için çözer.

    Çözülemeyen koşul ``BILINMIYOR`` döner; tahmin edilmez.
    """

    def __init__(self, agac, kurulu):
        self.kurulu = kurulu
        self.atama, self.ithal = {}, {}
        for d in agac.body:
            if isinstance(d, ast.Assign) and len(d.targets) == 1 and isinstance(
                    d.targets[0], ast.Name):
                self.atama[d.targets[0].id] = d.value
            elif isinstance(d, ast.Try):
                modul = next((a.name for n in d.body for a in getattr(n, "names", [])
                              if isinstance(n, (ast.Import, ast.ImportFrom))), None)
                modul = next((n.module for n in d.body if isinstance(n, ast.ImportFrom)
                              and n.module), modul)
                if modul:
                    kol = d.body + d.orelse if self.var_mi(modul) else [
                        n for h in d.handlers for n in h.body]
                    for n in kol:
                        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
                            self.atama[n.targets[0].id] = n.value

    def var_mi(self, modul):
        """Modül CI'da kurulu mu? Bilinmiyorsa (yerelde de yok) var sayılmaz."""
        kok = modul.split(".")[0]
        if kok in sys.stdlib_module_names or kok in ("hrma", "tools", "tests", "pytest"):
            return True
        return _duz_ad(kok) in self.kurulu or any(
            _duz_ad(d) in self.kurulu for d in _dagitimlar().get(kok, ()))

    def deger(self, d, derinlik=0):
        if derinlik > 12:
            return BILINMIYOR
        alt = lambda x: self.deger(x, derinlik + 1)                      # noqa: E731
        if isinstance(d, ast.Constant):
            return d.value
        if isinstance(d, ast.Attribute):
            return _CI_PLATFORM.get(ast.unparse(d), BILINMIYOR)
        if isinstance(d, ast.Name):
            return alt(self.atama[d.id]) if d.id in self.atama else BILINMIYOR
        if isinstance(d, ast.UnaryOp) and isinstance(d.op, ast.Not):
            v = alt(d.operand)
            return v if v is BILINMIYOR else not v
        if isinstance(d, ast.BoolOp):
            v = [alt(x) for x in d.values]
            hukum = isinstance(d.op, ast.Or)
            if any(x is not BILINMIYOR and bool(x) is hukum for x in v):
                return hukum
            return BILINMIYOR if BILINMIYOR in v else not hukum
        if isinstance(d, ast.Compare) and len(d.ops) == 1:
            sol, sag = alt(d.left), alt(d.comparators[0])
            if BILINMIYOR in (sol, sag):
                return BILINMIYOR
            islem = {ast.Eq: lambda: sol == sag, ast.NotEq: lambda: sol != sag,
                     ast.Is: lambda: sol is sag, ast.IsNot: lambda: sol is not sag,
                     ast.In: lambda: sol in sag, ast.NotIn: lambda: sol not in sag,
                     }.get(type(d.ops[0]))
            return islem() if islem else BILINMIYOR
        if isinstance(d, ast.Call):
            ad = ast.unparse(d.func)
            if ad.endswith("find_spec") and d.args and isinstance(d.args[0], ast.Constant):
                return True if self.var_mi(d.args[0].value) else None
            if ad.endswith(("shutil.which", "__import__('shutil').which")) and d.args and (
                    isinstance(d.args[0], ast.Constant)):
                v = _CI_ARACLARI.get(d.args[0].value, BILINMIYOR)
                return v if v is BILINMIYOR else (v or None)
            if ad == "sys.platform.startswith" and d.args:
                return "linux".startswith(d.args[0].value)
            if ad == "platform.system":
                return "Linux"
            if ad == "bool" and d.args:
                v = alt(d.args[0])
                return v if v is BILINMIYOR else bool(v)
        return BILINMIYOR


def _duz_ad(ad):
    return re.sub(r"[-_.]+", "-", ad).lower()


_DAGITIM = {}


def _dagitimlar():
    if not _DAGITIM:
        from importlib.metadata import packages_distributions
        _DAGITIM.update(packages_distributions())
    return _DAGITIM


def _im_atlamasi(im, kosul):
    """``pytest.mark.skip/skipif`` düğümü CI'da atlatır mı (True/False/BILINMIYOR)?"""
    ad = ast.unparse(im.func if isinstance(im, ast.Call) else im)
    if ad.endswith("mark.skip"):
        return True
    if not ad.endswith("mark.skipif") or not isinstance(im, ast.Call):
        return False
    ifade = im.args[0] if im.args else next(
        (k.value for k in im.keywords if k.arg == "condition"), None)
    v = kosul.deger(ifade) if ifade is not None else BILINMIYOR
    return v if v is BILINMIYOR else bool(v)


def ci_atlamalari(kaynak, kurulu, devir_modulu="build123d", step_isinde=False):
    """CI'da atlanacak testler: ``({düğüm: gerekçe}, {düğüm: çözülemeyen koşul})``.

    Kaynaklar: ``skip``/``skipif`` imi (işlev, sınıf, modül, takma ad) ve
    gövdede/fikstürde ``importorskip('X')``. Gövdedeki koşullu
    ``pytest.skip(…)`` çözülemeyen sayılır.
    """
    agac = _ayristir(kaynak)
    kosul = _CiKosulu(agac, kurulu)

    def imler(liste):
        for d in liste:
            d = kosul.atama.get(d.id, d) if isinstance(d, ast.Name) else d
            yield from (imler(d.elts) if isinstance(d, (ast.List, ast.Tuple)) else [d])

    kesin, belirsiz = {}, {}

    def isle(kimlik, liste):
        for im in imler(liste):
            v = _im_atlamasi(im, kosul)
            if v is BILINMIYOR:
                belirsiz.setdefault(kimlik, ast.unparse(im)[:90])
            elif v:
                kesin.setdefault(kimlik, ast.unparse(im)[:90])

    modul_imi = [kosul.atama["pytestmark"]] if "pytestmark" in kosul.atama else []
    for d in agac.body:
        if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef)) and d.name.startswith("test_"):
            isle(d.name, modul_imi + d.decorator_list)
        elif isinstance(d, ast.ClassDef) and d.name.startswith("Test"):
            sinif = [y.value for y in d.body if isinstance(y, ast.Assign)
                     and _adlar(y.targets[0]) == {"pytestmark"}]
            for y in d.body:
                if isinstance(y, (ast.FunctionDef, ast.AsyncFunctionDef)) and y.name.startswith("test_"):
                    isle("%s::%s" % (d.name, y.name),
                         modul_imi + sinif + d.decorator_list + y.decorator_list)

    def yok_mu(cagri):
        return (cagri.args and isinstance(cagri.args[0], ast.Constant)
                and not kosul.var_mi(cagri.args[0].value)
                and not (step_isinde and cagri.args[0].value.split(".")[0] == devir_modulu))

    def gez(govde, emin):
        """Gövdedeki atlamalar: ``(satır, kesin mi)``; dal koşulu CI için çözülür."""
        for n in govde:
            if isinstance(n, ast.If):
                v = kosul.deger(n.test)
                if v is BILINMIYOR:
                    yield from gez(n.body, False)
                    yield from gez(n.orelse, False)
                    if any(isinstance(x, ast.Return) for y in n.body for x in ast.walk(y)):
                        emin = False
                else:
                    yield from gez(n.body if v else n.orelse, emin)
            elif isinstance(n, ast.Try):
                modul = [x.name for y in n.body if isinstance(y, ast.Import) for x in y.names]
                modul += [y.module for y in n.body if isinstance(y, ast.ImportFrom) and y.module]
                if any(not kosul.var_mi(m) for m in modul):
                    yield from gez([x for h in n.handlers for x in h.body], emin)
                else:
                    yield from gez(n.body, emin)
                    if not modul:
                        yield from gez([x for h in n.handlers for x in h.body], False)
            elif isinstance(n, (ast.With, ast.AsyncWith)):
                yield from gez(n.body, emin)
            elif isinstance(n, (ast.For, ast.While, ast.FunctionDef, ast.AsyncFunctionDef)):
                yield from gez(n.body, False)
            else:
                for c in ast.walk(n):
                    if not isinstance(c, ast.Call):
                        continue
                    ad = ast.unparse(c.func)
                    if ad == "pytest.skip":
                        yield c.lineno, emin
                    elif ad.endswith("importorskip") and yok_mu(c):
                        yield c.lineno, emin

    def atlayan(emin_mi):
        def kendisi(dugum):
            govde = getattr(dugum, "body", None)
            return [s for s, e in gez(govde if isinstance(govde, list) else [dugum], True)
                    if e is emin_mi]
        return kendisi

    for k, satir in _ulasan_testler(kaynak, agac, atlayan(True)).items():
        kesin.setdefault(k, "atlama (satır %s)" % min(satir))
    for k, satir in _ulasan_testler(kaynak, agac, atlayan(False)).items():
        belirsiz.setdefault(k, "koşullu atlama (satır %s)" % min(satir))
    return kesin, {k: v for k, v in belirsiz.items() if k not in kesin}


def _git(*arg, kok=KOK):
    r = subprocess.run(["git", "-C", str(kok), *arg], capture_output=True, text=True,
                       timeout=120)
    if r.returncode != 0:
        raise OnKapiHatasi("git %s: %s" % (" ".join(arg[:2]), r.stderr.strip()[:200]))
    return r.stdout


def _toplanan_sayisi(dosyalar, kok=KOK):
    """``{dosya: {düğüm: parametre sayısı}}`` — pytest'in kendi toplaması."""
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
         "-m", "not kabul_ui", *dosyalar], cwd=str(kok), capture_output=True, text=True,
        timeout=600)
    sayi = collections.defaultdict(collections.Counter)
    for satir in r.stdout.splitlines():
        if "::" in satir and satir.startswith("tests/"):
            dosya, dugum = satir.split("::", 1)
            sayi[dosya][dugum.split("[", 1)[0]] += 1
    if r.returncode not in (0, 5):
        raise OnKapiHatasi("değişen testler toplanamadı (pytest çıkış %d):\n%s"
                           % (r.returncode, r.stdout[-600:]))
    return sayi


def degisen_testler(taban_sha, kok=KOK):
    """Yeşil CI commit'inden beri (commit'lenmemişler dahil) değişen test dosyaları."""
    fark = _git("diff", "--name-status", "--no-renames", taban_sha, "--", "tests", kok=kok)
    yeni = _git("ls-files", "--others", "--exclude-standard", "--", "tests", kok=kok)
    durum = {s.split("\t")[1]: s[0] for s in fark.splitlines() if "\t" in s}
    durum.update({s: "A" for s in yeni.splitlines()})
    return {d: v for d, v in sorted(durum.items())
            if re.fullmatch(r"tests/(?:[\w-]+/)*test_\w+\.py", d)}


def butce_hesapla(kayit, kok=KOK, toplanan=_toplanan_sayisi):
    """Bu ağacın CI'da vereceği atlama: ``taban + Σ (yeni kesin − eski kesin)``.

    ``taban``: son yeşil koşunun ÖLÇÜLMÜŞ toplamı. Değişen dosyada aynı
    durağan çözüm eski ve yeni kaynağa uygulanır, yalnız FARK eklenir; çalışma
    anında karar verilen (çözülemeyen) atlamalar ölçülmüş değerinde kalır ve
    artışları ayrı yazılır. Silinen dosyanın ölçülmüş atlaması düşülür.
    """
    kapi = _atlama_kapisi()
    yesil = kayit["yesil"]
    taban = yesil["ci_toplami"]["atlanan"]
    if sum(yesil["dosyalar"].values()) != taban:
        raise OnKapiHatasi("kayıttaki atlama dökümü (%d) CI toplamını (%d) tutmuyor"
                           % (sum(yesil["dosyalar"].values()), taban))
    kurulu = set(yesil["ci_kurulu"])
    degisen = degisen_testler(yesil["sha"], kok)
    duran = [d for d, v in degisen.items() if v != "D"]
    sayi = toplanan(duran, kok) if duran else {}
    step = set(kapi.step_devir_dosyalari(str(kok)))
    satirlar, tahmin, belirsiz = [], taban, 0
    for d, durum in degisen.items():
        eski_n = eski_b = n = b = 0
        if durum == "D":
            n -= yesil["dosyalar"].get(d, 0)
        else:
            say = lambda k, d=d: sayi[d].get(k, 0)                       # noqa: E731
            kesin, bel = ci_atlamalari((pathlib.Path(kok) / d).read_text(encoding="utf-8"),
                                       kurulu, step_isinde=d in step)
            n, b = sum(map(say, kesin)), sum(map(say, bel))
            if durum != "A":
                kesin0, bel0 = ci_atlamalari(_git("show", "%s:%s" % (yesil["sha"], d), kok=kok),
                                             kurulu, step_isinde=d in step)
                eski_n = sum(sayi[d].get(k, 1) for k in kesin0)
                eski_b = sum(sayi[d].get(k, 1) for k in bel0)
        tahmin += n - eski_n
        belirsiz += max(0, b - eski_b)
        if n != eski_n or b > eski_b:
            satirlar.append((d, yesil["dosyalar"].get(d, 0), n - eski_n, max(0, b - eski_b)))
    return {"butce": kapi.ATLAMA_BUTCESI, "taban": taban, "tahmin": tahmin,
            "belirsiz": belirsiz, "degisen": len(degisen), "satirlar": satirlar}


# ---------------------------------------------------------------------------
# CI'ın testten ÖNCEKİ kapıları
# ---------------------------------------------------------------------------

IS_AKISI = ".github/workflows/tests.yml"


def on_adimlar(metin):
    """``pytest`` işinde "Test paketi"nden önce koşan ``tools/`` denetimleri.

    Biri düşerse CI o dilimde HİÇ test koşmaz (23 Ara 2026, koşu 51329531153:
    16 dilimin 16'sı iddia dili kapısında kaldı, ana takımdan test sonucu yok).
    Komutlar iş akışından okunur; dosya yazan ve borulu satır alınmaz.
    """
    m = re.search(r"(?ms)^  pytest:\n(.*?)^      - name: Test paketi\b", metin)
    komutlar = [k for k in re.findall(
        r"(?m)^(?!\s*#)\s+(?:run: )?python3? (tools/\w+\.py(?: [^\n|>]*)?)$", m.group(1) if m else "")
        if "--json" not in k]
    if not komutlar:
        raise OnKapiHatasi("%s içinde test öncesi denetim bulunamadı" % IS_AKISI)
    return komutlar


# ---------------------------------------------------------------------------
# pytest eklentisi: dosyalar verilir, düğüm seçimi burada yapılır
# ---------------------------------------------------------------------------

#: ``--arg-yaz`` dosyasının yolu. Düğümler komut satırına yazılmaz: docs'suz
#: ağaçta modül düzeyinde atlanan dosyanın düğümü "bulunamadı" sayılır ve
#: pytest bütün koşuyu bırakır (ölçüldü 22 Ara 2026: çıkış 4, 0 test).
ARG_DEGISKENI = "HRMA_ON_KAPI_ARG"


def secim_oku(yol):
    """``{dosya: None (bütün) | {düğüm}}``"""
    secim = {}
    for satir in pathlib.Path(yol).read_text(encoding="utf-8").split("\n"):
        dosya, _, dugum = satir.strip().partition("::")
        if not dugum:
            secim.update({dosya: None} if dosya else {})
        elif secim.setdefault(dosya, set()) is not None:
            secim[dosya].add(dugum)
    return secim


def _dugumleri_sec(config, items):
    import pytest
    secim = secim_oku(os.environ[ARG_DEGISKENI])
    kalan, birakilan = [], []
    toplanan, bulunan = set(), collections.defaultdict(set)
    islevler = collections.defaultdict(set)
    for t in items:
        dosya, _, tam = t.nodeid.partition("::")
        # Listede ``test_x`` bütün parametreler, ``test_x[p]`` yalnız p demektir.
        esler = {tam, tam.split("[", 1)[0]}
        toplanan.add(dosya)
        islevler[dosya].add(tam.split("[", 1)[0])
        istenen = secim.get(dosya, set())
        if istenen is None or esler & istenen:
            kalan.append(t)
            bulunan[dosya] |= esler
        else:
            birakilan.append(t)
    # Dosyası toplanmış ama kendisi olmayan düğüm: liste bayat, hüküm yok.
    # Hiç düğümü toplanmayan dosya modül düzeyinde atlanmıştır (raporda görünür).
    kayip = ["%s::%s" % (d, k) for d, v in secim.items() if v and d in toplanan
             for k in sorted(v - bulunan[d])]
    # Parametre süre kaydından gelir ve ağaçla değişir (dosya adı gibi): işlev
    # duruyorsa eksik parametre hata değildir; seçilen parametrelerinden hiçbiri
    # kalmadıysa işlev bütün koşar, sessizce düşmez.
    bayat = [k for k in kayip if "[" in k and k.split("::", 1)[1].split("[", 1)[0] in islevler[k.split("::", 1)[0]]]
    if bayat:
        kayip = [k for k in kayip if k not in set(bayat)]
        bulunmus = {"%s::%s" % (d, n.split("[", 1)[0]) for d, v in bulunan.items() for n in v
                    if "[" in n and n in (secim.get(d) or ())}
        butun = {k.split("[", 1)[0] for k in bayat} - bulunmus
        geri = [t for t in birakilan if t.nodeid.split("[", 1)[0] in butun]
        kalan += geri
        birakilan = [t for t in birakilan if t not in set(geri)]
        sys.stderr.write("ön kapı: süre kaydındaki %d parametre bu ağaçta yok (%d işlev bütün koşuyor)\n"
                         % (len(bayat), len(butun)))
    if kayip:
        raise pytest.UsageError("ön kapı listesindeki test toplanmadı: %s" % ", ".join(kayip[:5]))
    if birakilan:
        config.hook.pytest_deselected(items=birakilan)
        items[:] = kalan


#: Testlerin süre sınırı [s] ve kapının okuduğu özet dosyası ("koşan seçilen").
#: Sınır dolunca pytest durur; koşmayan test yeşil sayılmaz, kapı YARIM der.
SURE_DEGISKENI, OZET_DEGISKENI = "HRMA_ON_KAPI_SURE_S", "HRMA_ON_KAPI_OZET"


class _SureSiniri:
    def __init__(self, sinir, ozet):
        self.bitis = time.monotonic() + sinir
        self.ozet, self.secilen, self.kosan = ozet, 0, 0

    def pytest_collection_finish(self, session):
        self.secilen = len(session.items)

    def pytest_runtest_logfinish(self):
        self.kosan += 1

    def pytest_runtest_teardown(self, item, nextitem):
        if nextitem is not None and time.monotonic() > self.bitis:
            item.session.shouldstop = "ön kapı süresi doldu"

    def pytest_sessionfinish(self):
        if self.ozet:
            pathlib.Path(self.ozet).write_text("%d %d\n" % (self.kosan, self.secilen), encoding="utf-8")


def _sinir_kur(config):
    # Ortamdan alınıp silinir: testlerin açtığı iç pytest bu sınıra uymaz.
    sinir, ozet = os.environ.pop(SURE_DEGISKENI, ""), os.environ.pop(OZET_DEGISKENI, "")
    if sinir:
        config.pluginmanager.register(_SureSiniri(float(sinir), ozet))


if os.environ.get(ARG_DEGISKENI) and "pytest" in sys.modules:
    pytest_configure = _sinir_kur
    # tryfirst: ``-m`` süzgecinden ÖNCE; yoksa süzülen düğüm "kayıp" görünür.
    pytest_collection_modifyitems = sys.modules["pytest"].hookimpl(tryfirst=True)(_dugumleri_sec)


# ---------------------------------------------------------------------------
# Komut satırı
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    alt = ap.add_subparsers(dest="komut", required=True)
    p = alt.add_parser("ci-oku", help="CI günlüklerinden kırmızı kaydını üret (gh, salt okuma)")
    p.add_argument("--cikti", required=True)
    p.add_argument("--gunluk-dizini", help="günlük kopyalarının durduğu/yazılacağı dizin")
    p = alt.add_parser("ci-ekle", help="kayda junit yapıtlarından yeni koşuları ekle")
    p.add_argument("--kayit", help="büyütülecek kayıt (varsayılan depodaki)")
    p.add_argument("--cikti", required=True)
    p.add_argument("yapit", nargs="+", help="koşu dizinleri; dizinin adı koşu numarasıdır")
    p = alt.add_parser("liste", help="koşulacak testleri yaz")
    p.add_argument("--kayit")
    p.add_argument("--sureler", default=SURE_KAYDI, help="test süresi kaydı (--duzey sure)")
    p.add_argument("--dk", type=float, default=HEDEF_DK, help="testlere ayrılan yerel süre [dk]")
    p.add_argument("--katsayi", type=float, help="yerel/CI süre oranı (varsayılan: süre kaydındaki medyan)")
    p.add_argument("--arg-yaz", metavar="DOSYA",
                   help="pytest argümanlarını da bu dosyaya yaz (satır başına bir)")
    p.add_argument("--duzey", choices=("sure", "test", "dosya"), default="sure",
                   help="süreye sığan en değerli küme (varsayılan); CI'da kırmızı olmuş "
                        "testler + tarayanlar; ya da o dosyaların bütünü")
    alt.add_parser("on-adimlar", help="CI'ın testten önce koştuğu tools/ denetimleri")
    p = alt.add_parser("butce", help="CI atlama bütçesinin yerel hesabı")
    p.add_argument("--kayit")
    a = ap.parse_args(argv)
    try:
        if a.komut == "ci-oku":
            k = ci_oku(a.cikti, a.gunluk_dizini)
            print("CI kaydı: %d düşen koşu, %d kırmızı test dosyası, %d çözülemeyen; "
                  "atlama tabanı koşu %s: %d" % (
                      len(k["dusen_kosular"]), len(k["kirmizi_dosyalar"]),
                      len(k["cozulemeyen"]), k["yesil"]["kosu"],
                      k["yesil"]["ci_toplami"]["atlanan"]))
            for t in k["mutabakati_tutmayan"]:
                print("UYARI: koşu %(kosu)s, %(is)s: pytest %(pytest)d kırmızı diyor, "
                      "%(cozulen)d çözüldü" % t)
            return 1 if k["mutabakati_tutmayan"] or k["cozulemeyen"] else 0
        if a.komut == "on-adimlar":
            print("\n".join(on_adimlar((KOK / IS_AKISI).read_text(encoding="utf-8"))))
            return 0
        kayit = kayit_oku(a.kayit)
        if a.komut == "ci-ekle":
            sys.path.insert(0, str(KOK))
            from tools import test_sureleri as ts
            yeni = ci_ekle(kayit, {int(pathlib.Path(y).name): ts.oku([y]) for y in a.yapit})
            pathlib.Path(a.cikti).write_text(json.dumps(yeni, ensure_ascii=False, indent=1) + "\n",
                                             encoding="utf-8")
            print("CI kaydı: %d düşen koşu, %d kırmızı test dosyası" % (
                len(yeni["dusen_kosular"]), len(yeni["kirmizi_dosyalar"])))
            return 0
        if a.komut == "liste" and a.duzey == "sure":
            sureler = _depo_json(a.sureler, SURE_BICIMI, "dosyalar")
            katsayi = a.katsayi or (sureler.get("yerel_katsayi") or {}).get("medyan")
            if not katsayi:
                raise OnKapiHatasi("yerel/CI katsayısı yok: süre kaydını --yerel ile üretin ya da --katsayi verin")
            degisen = [d for d in _git("diff", "--name-only", kayit["yesil"]["sha"], "--", "hrma",
                                       "tools", "tests", "native", "packaging", "data").splitlines() if d]
            liste, o = sureli_liste(kayit, sureler, degisen, a.dk * 60 / katsayi)
            if a.arg_yaz:
                pathlib.Path(a.arg_yaz).write_text(
                    "".join("%s::%s\n" % (d, n) for d, l, _, _ in liste for n in l), encoding="utf-8")
            for d, l, g, v in liste:
                print("%6.1f sn %4d test  %-5s %s" % (v, len(l), g, d))
            print("ön kapı (süre düzeyi): %d dosyadan %d seçim / %d işlev (%s); süresi ölçülmemiş %d, "
                  "CI'da atlandığı ya da C++ derlemesi istediği için alınmayan %d işlev" % (
                len(liste), o["secilen"], o["islev"], ", ".join(
                    "%s %d/%d" % (k, o["sinif"][k], o["sinif_toplam"][k]) for k in "HSKT-"), o["suresiz"], o["elenen"]))
            print("tahmin: CI'da en çok %.1f dk, yerelde %.1f dk (katsayı %.2f; %d değişen dosya)" % (
                o["sure"] / 60, o["sure"] * katsayi / 60, katsayi, len(degisen)))
            return 0
        if a.komut == "liste":
            liste = liste_uret(kayit, duzey=a.duzey)
            if a.arg_yaz:
                pathlib.Path(a.arg_yaz).write_text(
                    "".join(x + "\n" for arg, _, _ in liste for x in arg), encoding="utf-8")
            sure = _sureler()
            for arg, d, g in liste:
                print("%7s sn  %-58s %s" % ("?" if d not in sure else round(sure[d]), d, g))
            butun = [d for arg, d, _ in liste if arg == [d]]
            print("ön kapı (%s düzeyi): %d dosya — %d bütün, %d dosyadan %d test" % (
                a.duzey, len(liste), len(butun), len(liste) - len(butun),
                sum(len(arg) for arg, d, _ in liste if arg != [d])))
            kirmizi = [d for d in kayit["kirmizi_dosyalar"] if (KOK / d).is_file()]
            print("CI'da ölçülmüş süre: bütün koşan dosyalar %.1f dk; dosya düzeyi seçilseydi "
                  "kırmızı dosyalar %.1f dk (hedef %.0f dk)" % (
                      sum(sure.get(d, 0) for d in butun) / 60,
                      sum(sure.get(d, 0) for d in kirmizi) / 60, HEDEF_DK))
            return 0
        h = butce_hesapla(kayit)
        for d, once, n, b in h["satirlar"]:
            print("  %-52s CI'da ölçülen %3d, fark %+d%s" % (
                d, once, n, " (çözülemeyen +%d)" % b if b else ""))
        print("  atlama: taban %(taban)d (koşu %(kosu)s) → tahmin %(tahmin)d; bütçe %(butce)d; "
              "çözülemeyen +%(belirsiz)d; %(degisen)d değişen test dosyası"
              % dict(h, kosu=kayit["yesil"]["kosu"]))
        if h["tahmin"] > h["butce"]:
            print("KALDI: CI atlama bütçesi aşılacak (%d > %d)" % (h["tahmin"], h["butce"]))
            return 1
        if h["tahmin"] + h["belirsiz"] > h["butce"]:
            print("UYARI: çözülemeyen koşullar atlarsa bütçe aşılır (%d > %d)" % (
                h["tahmin"] + h["belirsiz"], h["butce"]))
        return 0
    except OnKapiHatasi as h:
        print("ÖN KAPI HÜKÜM VEREMİYOR: %s" % h, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
