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
import json
import os
import pathlib
import re
import subprocess
import sys

KOK = pathlib.Path(__file__).resolve().parents[1]

#: CI kırmızıları kaydı (depo köküne göre). Seyrek çıkarılmış ağaçta dosya
#: diskte olmayabilir; o zaman ``git show HEAD:`` ile okunur.
KAYIT_YOLU = "docs/scofield/raw/OH/V310/yayin-araclari/ci_kirmizi.json"
KAYIT_BICIMI = "hrma-on-kapi-ci/1"

#: Taranan aday dalları: 3.0.0 sonrası bütün 3.0.x adayları (3.0.5'in ilk iki
#: gününde aday dalının adı v3.0.1 idi).
DAL_DESENI = r"^aday/v3\.0\.[1-9]"
#: ``main``in gecelik koşusu da okunur: aynı commit sonradan kızarabilir
#: (27 Kas 2026'dan beri böyle: pypdf 7.2.0). Aynı SHA'nın en çok bu kadar
#: düşen koşusu okunur; okunmayanların sayısı kayda yazılır.
ANA_DAL = "main"
EN_COK_AYNI_SHA = 5
GH_DEPO = "berketez/HRMA"

#: Hedef süre [dk] — Berke kararı 20 Kas 2026: "yerelde ~15 dk". Aşılırsa
#: liste KIRPILMAZ, sayı yazılır.
HEDEF_DK = 15.0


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
        agac = ast.parse(kaynak)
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
    return sorted({n.lineno for n in _tarama_dugumleri(ast.parse(kaynak))})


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
    for ad in tohum_adlar:
        tasiyan[ad].add(0)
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
    agac = ast.parse(kaynak)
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
    """CI kaydı; diskte yoksa (seyrek ağaç) commit'ten. Okunamazsa hata."""
    try:
        if yol:
            metin = pathlib.Path(yol).read_text(encoding="utf-8")
        elif (KOK / KAYIT_YOLU).is_file():
            metin = (KOK / KAYIT_YOLU).read_text(encoding="utf-8")
        else:
            metin = subprocess.run(["git", "-C", str(KOK), "show", "HEAD:" + KAYIT_YOLU],
                                   capture_output=True, text=True, check=True,
                                   timeout=60).stdout
        kayit = json.loads(metin)
    except (OSError, ValueError, subprocess.SubprocessError) as h:
        raise OnKapiHatasi("CI kaydı okunamadı (%s): %s — 'ci-oku' ile üretin"
                           % (yol or KAYIT_YOLU, h)) from h
    if kayit.get("bicim") != KAYIT_BICIMI or not kayit.get("kirmizi_dosyalar"):
        raise OnKapiHatasi("CI kaydı %s biçiminde değil ya da boş" % KAYIT_BICIMI)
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
    for d in ast.parse(kaynak).body:
        if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef)):
            cikti.add(d.name)
        elif isinstance(d, ast.ClassDef):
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
    agac = ast.parse(kaynak)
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
    for t in items:
        dosya, _, dugum = t.nodeid.partition("::")
        dugum = dugum.split("[", 1)[0]
        toplanan.add(dosya)
        istenen = secim.get(dosya, set())
        if istenen is None or dugum in istenen:
            kalan.append(t)
            bulunan[dosya].add(dugum)
        else:
            birakilan.append(t)
    # Dosyası toplanmış ama kendisi olmayan düğüm: liste bayat, hüküm yok.
    # Hiç düğümü toplanmayan dosya modül düzeyinde atlanmıştır (raporda görünür).
    kayip = ["%s::%s" % (d, k) for d, v in secim.items() if v and d in toplanan
             for k in sorted(v - bulunan[d])]
    if kayip:
        raise pytest.UsageError("ön kapı listesindeki test toplanmadı: %s" % ", ".join(kayip[:5]))
    if birakilan:
        config.hook.pytest_deselected(items=birakilan)
        items[:] = kalan


if os.environ.get(ARG_DEGISKENI) and "pytest" in sys.modules:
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
    p = alt.add_parser("liste", help="koşulacak testleri yaz")
    p.add_argument("--kayit")
    p.add_argument("--arg-yaz", metavar="DOSYA",
                   help="pytest argümanlarını da bu dosyaya yaz (satır başına bir)")
    p.add_argument("--duzey", choices=("test", "dosya"), default="test",
                   help="CI'da kırmızı olmuş testler (varsayılan) ya da dosyaların bütünü")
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
        kayit = kayit_oku(a.kayit)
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
