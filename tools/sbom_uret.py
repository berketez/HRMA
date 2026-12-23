#!/usr/bin/env python3
"""Paketin yazılım malzeme listesi (SBOM) — CycloneDX 1.5 JSON (3.1.0).

Kullanım::

    # Derlenmiş paketten (dosyalar yalnız OKUNUR):
    python3 tools/sbom_uret.py --libs HRMA.app/Contents/Resources/libs \\
        --python-koku HRMA.app/Contents/Resources/python \\
        --uygulama-koku HRMA.app/Contents/Resources/app --cikti sbom.json
    # Var olan bir listeyi denetle:
    python3 tools/sbom_uret.py --denetle sbom.json

Bileşenler KURULU DAĞITIM KAYITLARINDAN (``*.dist-info/METADATA``) okunur,
gereksinim dosyasından değil: pakette gerçekten ne varsa o yazılır. Yalnız
standart kütüphane kullanılır.

Lisans kuralı (uydurma yok):
  1. ``License-Expression`` (PEP 639, SPDX ifadesi) → ``expression``;
  2. ``License`` alanı bir SPDX kimliğinin birebir kendisiyse → ``license.id``;
  3. ``License`` tek satırlık başka bir metinse → ``license.name`` (olduğu gibi);
  4. ``License :: …`` sınıflandırıcısı → ``license.name``;
  5. hiçbiri yoksa ``licenses`` YAZILMAZ, neden ``hrma:license-missing`` olur.
Hangi yoldan okunduğu ``hrma:license-source`` özelliğindedir.

Kapsam DIŞI (listede ``hrma:scope-excluded`` olarak beyan edilir): tekerleklerin
içine gömülü yerel kütüphaneler (OCCT, FreeType …; bildirimleri
``packaging/licenses/THIRD_PARTY_NOTICES.txt``), arayüzün JS dosyaları, harita
verisi.

Aynı girdi aynı çıktıyı verir: seri numarası içerikten türetilir; zaman damgası
yalnız ``SOURCE_DATE_EPOCH`` verilirse yazılır.

Biçim kaynağı: CycloneDX 1.5 JSON şeması,
https://raw.githubusercontent.com/CycloneDX/specification/1.5/schema/bom-1.5.schema.json
(okuma 22 Ara 2026). ``denetle`` o şemanın BU BETİĞİN YAZDIĞI alanlarla ilgili
kurallarını uygular; şemanın tamamının yerine geçmez.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import pathlib
import re
import sys
import urllib.parse
import uuid
from importlib.metadata import distributions

KOK = pathlib.Path(__file__).resolve().parents[1]
BICIM_SURUMU = "1.5"

#: ``License`` alanında birebir yazıldığında kimlik sayılan SPDX adları
#: (https://spdx.org/licenses/). Benzetme yapılmaz: "Apache 2.0" kimlik değildir.
SPDX_KIMLIKLERI = frozenset((
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0", "HPND",
    "PSF-2.0", "Unlicense", "Zlib", "0BSD", "MIT-0", "BSL-1.0", "CC0-1.0", "ZPL-2.1",
    "GPL-2.0-only", "GPL-2.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later",
    "LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0-only", "LGPL-3.0-or-later"))

BILESEN_TURLERI = frozenset((
    "application", "framework", "library", "container", "platform",
    "operating-system", "device", "device-driver", "firmware", "file",
    "machine-learning-model", "data"))
_SERI = re.compile(r"^urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_PURL = re.compile(r"^pkg:[a-z][a-z0-9.+-]*/[^\s@?#]+(@[^\s@?#]+)?(\?[^\s#]+)?$")
_ZAMAN = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

KAPSAM_DISI = ("native libraries embedded in wheels (see licenses/THIRD_PARTY_NOTICES.txt); "
               "front-end JavaScript; map data")


class SbomHatasi(ValueError):
    """Liste üretilemiyor ya da biçime uymuyor."""


def duz_ad(ad):
    """PEP 503 normalize dağıtım adı."""
    return re.sub(r"[-_.]+", "-", ad).lower()


def purl(ad, surum):
    return "pkg:pypi/%s@%s" % (duz_ad(ad), urllib.parse.quote(surum, safe=".-_~!"))


def _ozellik(ad, deger):
    return {"name": "hrma:" + ad, "value": deger}


def lisans_coz(md):
    """METADATA → ``(licenses | None, kaynak | None)``."""
    ifade = (md.get("License-Expression") or "").strip()
    if ifade:
        return [{"expression": ifade}], "License-Expression"
    metin = (md.get("License") or "").strip()
    if metin.upper() in ("UNKNOWN", "NONE"):
        metin = ""
    if metin in SPDX_KIMLIKLERI:
        return [{"license": {"id": metin}}], "License"
    if metin and "\n" not in metin and len(metin) <= 100:
        return [{"license": {"name": metin}}], "License"
    sinif = [s.split(" :: ")[-1] for s in (md.get_all("Classifier") or [])
             if s.startswith("License :: ") and s != "License :: OSI Approved"]
    if sinif:
        return [{"license": {"name": s}} for s in sorted(set(sinif))], "Classifier"
    if metin:       # yalnız tam lisans metni var: ilk dolu satırı ad olarak
        return [{"license": {"name": next(s.strip() for s in metin.splitlines()
                                          if s.strip(" =-*"))[:100]}}], "License (text)"
    return None, None


def _gereksinimler(md):
    """İsteğe bağlı (``extra``) olmayan ``Requires-Dist`` adları."""
    for satir in md.get_all("Requires-Dist") or []:
        govde, _, isaret = satir.partition(";")
        m = re.match(r"\s*([A-Za-z0-9][\w.-]*)", govde)
        if m and not re.search(r"\bextra\b", isaret):
            yield duz_ad(m.group(1))


def bilesenler(libs_dizinleri):
    """Dağıtım kayıtları → ``(bileşenler, {bom-ref: [gereksinim adı]})``."""
    satirlar = []
    for dizin in libs_dizinleri:
        dizin = pathlib.Path(dizin)
        if not dizin.is_dir():
            raise SbomHatasi("dizin yok: %s" % dizin)
        kayitlar = list(distributions(path=[str(dizin)]))
        if not kayitlar:
            raise SbomHatasi("dağıtım kaydı (*.dist-info) yok: %s" % dizin)
        for d in kayitlar:
            md = d.metadata
            ad, surum = (md.get("Name") or "").strip(), (md.get("Version") or "").strip()
            if not ad or not surum:
                raise SbomHatasi("adı ya da sürümü okunamayan dağıtım kaydı: %s"
                                 % getattr(d, "_path", "?"))
            satirlar.append((duz_ad(ad), ad, surum, md))
    satirlar.sort(key=lambda s: s[:3])
    adet, cikti, gerek = {}, [], {}
    surumler = {}
    for kimlik, _, surum, _ in satirlar:
        surumler.setdefault(kimlik, set()).add(surum)
    for kimlik, ad, surum, md in satirlar:
        p = purl(ad, surum)
        adet[p] = adet.get(p, 0) + 1
        ref = p if adet[p] == 1 else "%s#%d" % (p, adet[p])
        lisans, kaynak = lisans_coz(md)
        b = {"type": "library", "bom-ref": ref, "name": ad, "version": surum, "purl": p}
        ozellik = []
        if lisans:
            b["licenses"] = lisans
            ozellik.append(_ozellik("license-source", kaynak))
        else:
            ozellik.append(_ozellik("license-missing",
                                    "no License-Expression, License or License classifier "
                                    "in the installed METADATA"))
        if len(surumler[kimlik]) > 1:
            ozellik.append(_ozellik("duplicate-record", "more than one version record is "
                                    "installed: " + ", ".join(sorted(surumler[kimlik]))))
        b["properties"] = ozellik
        cikti.append(b)
        gerek[ref] = sorted(set(_gereksinimler(md)))
    return cikti, gerek


def python_bileseni(kok):
    """Gömülü CPython: sürüm ``patchlevel.h``den, lisans ``LICENSE.txt``den."""
    kok = pathlib.Path(kok)
    baslik = sorted(kok.glob("include/python3*/patchlevel.h"))
    if not baslik:
        raise SbomHatasi("CPython sürümü okunamadı: %s/include/python3*/patchlevel.h yok" % kok)
    m = re.search(r'#define\s+PY_VERSION\s+"([^"]+)"', baslik[0].read_text(encoding="utf-8"))
    if not m:
        raise SbomHatasi("patchlevel.h içinde PY_VERSION yok: %s" % baslik[0])
    b = {"type": "platform", "bom-ref": "pkg:generic/cpython@" + m.group(1),
         "name": "CPython", "version": m.group(1), "purl": "pkg:generic/cpython@" + m.group(1)}
    metin = "".join(p.read_text(encoding="utf-8", errors="replace")
                    for p in sorted(kok.glob("lib/python3*/LICENSE.txt"))[:1])
    if "PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2" in metin:
        b["licenses"] = [{"license": {"id": "PSF-2.0"}}]
        b["properties"] = [_ozellik("license-source", "LICENSE.txt")]
    else:
        b["properties"] = [_ozellik("license-missing", "LICENSE.txt not found in the runtime")]
    return b


def _hrma_bileseni(kok, uygulama_koku=None):
    """HRMA'nın kendisi: sürüm PAKETTEKİ ``hrma/__init__.py``den (verildiyse)."""
    m = re.search(r'^__version__ = "([^"]+)"', (
        pathlib.Path(uygulama_koku or kok) / "hrma" / "__init__.py").read_text(
        encoding="utf-8"), re.M)
    lisans = re.search(r"^license:\s*(\S+)", (kok / "CITATION.cff").read_text(
        encoding="utf-8"), re.M)
    if not m or not lisans:
        raise SbomHatasi("HRMA sürümü (hrma/__init__.py) ya da lisansı (CITATION.cff) okunamadı")
    ref = "pkg:github/berketez/hrma@v" + m.group(1)
    return {"type": "application", "bom-ref": ref, "name": "HRMA", "version": m.group(1),
            "purl": ref, "licenses": [{"license": {"id": lisans.group(1)}}]}


def sbom_uret(libs_dizinleri, python_koku=None, uygulama_koku=None, kok=KOK,
              ortam=os.environ):
    uygulama = _hrma_bileseni(pathlib.Path(kok), uygulama_koku)
    liste, gerek = bilesenler(libs_dizinleri)
    ad_ref = {}
    for b in liste:
        ad_ref.setdefault(duz_ad(b["name"]), []).append(b["bom-ref"])
    bagimlilik = [{"ref": uygulama["bom-ref"],
                   "dependsOn": sorted(b["bom-ref"] for b in liste)}]
    for b in liste:
        hedef = sorted({r for ad in gerek[b["bom-ref"]] for r in ad_ref.get(ad, ())
                        if r != b["bom-ref"]})
        bagimlilik.append({"ref": b["bom-ref"], **({"dependsOn": hedef} if hedef else {})})
    if python_koku:
        py = python_bileseni(python_koku)
        liste.insert(0, py)
        bagimlilik[0]["dependsOn"].append(py["bom-ref"])
    ust = {"tools": {"components": [{"type": "application", "name": "tools/sbom_uret.py",
                                     "version": uygulama["version"]}]},
           "component": uygulama,
           "properties": [_ozellik("scope-excluded", KAPSAM_DISI)]}
    epok = ortam.get("SOURCE_DATE_EPOCH")
    if epok:
        ust["timestamp"] = datetime.datetime.fromtimestamp(
            int(epok), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sbom = {"bomFormat": "CycloneDX", "specVersion": BICIM_SURUMU, "version": 1,
            "metadata": ust, "components": liste, "dependencies": bagimlilik}
    # Seri numarası içerikten: aynı paket → aynı liste → aynı numara.
    sbom["serialNumber"] = "urn:uuid:%s" % uuid.uuid5(
        uuid.NAMESPACE_URL, json.dumps(sbom, sort_keys=True, ensure_ascii=False))
    hatalar = denetle(sbom)
    if hatalar:
        raise SbomHatasi("üretilen liste biçime uymuyor: " + "; ".join(hatalar[:5]))
    return sbom


# ---------------------------------------------------------------------------
# Biçim denetimi
# ---------------------------------------------------------------------------

_UST_ALANLAR = {"bomFormat", "specVersion", "serialNumber", "version", "metadata",
                "components", "dependencies"}
_USTVERI_ALANLARI = {"timestamp", "tools", "component", "properties"}
_BILESEN_ALANLARI = {"type", "bom-ref", "name", "version", "purl", "licenses", "properties"}


def _lisans_hatalari(yer, lisanslar):
    if not isinstance(lisanslar, list) or not lisanslar:
        yield "%s: licenses boş ya da dizi değil" % yer
        return
    ifade = [x for x in lisanslar if isinstance(x, dict) and "expression" in x]
    if ifade and (len(lisanslar) != 1 or set(ifade[0]) != {"expression"}
                  or not ifade[0]["expression"]):
        yield "%s: SPDX ifadesi tek başına durmalı" % yer
    for x in lisanslar:
        if isinstance(x, dict) and "expression" in x:
            continue
        ic = x.get("license") if isinstance(x, dict) and set(x) == {"license"} else None
        if not isinstance(ic, dict) or len(ic) != 1 or not set(ic) <= {"id", "name"}:
            yield "%s: license yalnız id YA DA name taşımalı" % yer
        elif not isinstance(next(iter(ic.values())), str) or not next(iter(ic.values())):
            yield "%s: lisans değeri boş" % yer
        elif "id" in ic and ic["id"] not in SPDX_KIMLIKLERI:
            yield "%s: '%s' bilinen SPDX kimliği değil" % (yer, ic["id"])


def _bilesen_hatalari(yer, b):
    if not isinstance(b, dict):
        yield "%s: nesne değil" % yer
        return
    if set(b) - _BILESEN_ALANLARI:
        yield "%s: tanınmayan alan %s" % (yer, sorted(set(b) - _BILESEN_ALANLARI))
    if b.get("type") not in BILESEN_TURLERI:
        yield "%s: type '%s' geçersiz" % (yer, b.get("type"))
    if not isinstance(b.get("name"), str) or not b.get("name"):
        yield "%s: name yok" % yer
    if "purl" in b and not _PURL.match(str(b["purl"])):
        yield "%s: purl biçimi bozuk: %s" % (yer, b["purl"])
    if "licenses" in b:
        yield from _lisans_hatalari(yer, b["licenses"])
    for o in b.get("properties", []):
        if not isinstance(o, dict) or not all(isinstance(o.get(k), str) for k in ("name", "value")):
            yield "%s: özellik name/value metin olmalı" % yer


def denetle(sbom):
    """Biçim hataları listesi (boş = uygun)."""
    if not isinstance(sbom, dict):
        return ["kök nesne değil"]
    h = []
    if set(sbom) - _UST_ALANLAR:
        h.append("tanınmayan üst alan %s" % sorted(set(sbom) - _UST_ALANLAR))
    if sbom.get("bomFormat") != "CycloneDX":
        h.append("bomFormat 'CycloneDX' olmalı")
    if sbom.get("specVersion") != BICIM_SURUMU:
        h.append("specVersion '%s' olmalı" % BICIM_SURUMU)
    if type(sbom.get("version")) is not int or sbom["version"] < 1:
        h.append("version 1 ya da büyük tam sayı olmalı")
    if not _SERI.match(str(sbom.get("serialNumber"))):
        h.append("serialNumber urn:uuid biçiminde değil")
    ust = sbom.get("metadata")
    if not isinstance(ust, dict) or "component" not in ust:
        h.append("metadata.component yok")
        ust = {}
    if set(ust) - _USTVERI_ALANLARI:
        h.append("tanınmayan metadata alanı %s" % sorted(set(ust) - _USTVERI_ALANLARI))
    if "timestamp" in ust and not _ZAMAN.match(str(ust["timestamp"])):
        h.append("timestamp biçimi bozuk")
    liste = sbom.get("components")
    if not isinstance(liste, list) or not liste:
        h.append("components boş ya da dizi değil")
        liste = []
    hepsi = ([("metadata.component", ust["component"])] if "component" in ust else []) + [
        ("components[%d]" % i, b) for i, b in enumerate(liste)]
    for yer, b in hepsi:
        h.extend(_bilesen_hatalari(yer, b))
    refler = [b.get("bom-ref") for _, b in hepsi if isinstance(b, dict)]
    if not all(refler):
        h.append("bom-ref'i olmayan bileşen var")
    if len(set(refler)) != len(refler):
        h.append("bom-ref tekil değil")
    gorulen = set()
    for d in sbom.get("dependencies", []):
        if set(d) - {"ref", "dependsOn"} or "ref" not in d:
            h.append("bağımlılık satırının alanları bozuk: %s" % sorted(d))
            continue
        hedef = d.get("dependsOn", [])
        if d["ref"] in gorulen or len(set(hedef)) != len(hedef):
            h.append("bağımlılık yineleniyor: %s" % d["ref"])
        gorulen.add(d["ref"])
        kayip = [r for r in [d["ref"], *hedef] if r not in refler]
        if kayip:
            h.append("bağımlılık listede olmayan bileşeni gösteriyor: %s" % kayip[0])
    return h


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--libs", action="append", default=[],
                    help="dağıtım kayıtlarının durduğu dizin (yinelenebilir)")
    ap.add_argument("--python-koku", help="gömülü CPython kökü (include/, lib/)")
    ap.add_argument("--uygulama-koku", help="paketteki app/ dizini (HRMA sürümü oradan okunur)")
    ap.add_argument("--cikti", help="yazılacak dosya (yoksa stdout)")
    ap.add_argument("--denetle", metavar="DOSYA", help="var olan listeyi denetle")
    a = ap.parse_args(argv)
    try:
        if a.denetle:
            sbom = json.loads(pathlib.Path(a.denetle).read_text(encoding="utf-8"))
            hatalar = denetle(sbom)
            for x in hatalar:
                print("KALDI  " + x, file=sys.stderr)
            print("%s: %s" % (a.denetle, "%d biçim hatası" % len(hatalar) if hatalar
                              else "CycloneDX %s biçimine uygun, %d bileşen"
                              % (BICIM_SURUMU, len(sbom["components"]))))
            return 1 if hatalar else 0
        if not a.libs:
            ap.error("--libs ya da --denetle gerekli")
        sbom = sbom_uret(a.libs, a.python_koku, a.uygulama_koku)
    except (SbomHatasi, OSError, ValueError) as h:
        print("SBOM ÜRETİLEMEDİ: %s" % h, file=sys.stderr)
        return 2
    metin = json.dumps(sbom, ensure_ascii=False, indent=2) + "\n"
    if a.cikti:
        pathlib.Path(a.cikti).write_text(metin, encoding="utf-8")
    else:
        sys.stdout.write(metin)
    eksik = [b["name"] for b in sbom["components"] if "licenses" not in b]
    cift = sorted({duz_ad(b["name"]) for b in sbom["components"]
                   if any(o["name"] == "hrma:duplicate-record" for o in b["properties"])})
    print("SBOM: %d bileşen; lisansı kayıtta olmayan %d%s; çift sürüm kaydı %d%s" % (
        len(sbom["components"]), len(eksik), " (%s)" % ", ".join(eksik) if eksik else "",
        len(cift), " (%s)" % ", ".join(cift) if cift else ""), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
