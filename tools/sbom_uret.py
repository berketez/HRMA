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
  5. dağıtımın kendi lisans DOSYASI tanınan bir metinse → ``license.id``;
  6. projenin yayımladığı lisans dosyası okunmuşsa (:data:`PROJE_LISANSI`,
     sürüm + adres + okuma tarihi) → ``license.id``;
  7. hiçbiri yoksa ``licenses`` YAZILMAZ, neden ``hrma:license-missing`` olur.
Hangi yoldan okunduğu ``hrma:license-source`` özelliğindedir.

Dağıtım kayıtlarının dışında kalanlar (3.1.0, A22):
  - YEREL KİTAPLIKLAR: paketteki her ``.dylib/.so/.dll/.pyd`` ya taşıyan
    dağıtımın Python uzantı modülüdür (``hrma:extension-modules`` sayısı) ya da
    gömülü bir üçüncü taraf kitaplığıdır (kendi bileşeni; dosyaları
    ``hrma:file``). İkisine de girmeyen dosya yoktur: toplam
    ``hrma:native-files``ta yazar ve tutmazsa liste üretilmez.
  - ARAYÜZ: ``hrma/static/vendor`` altındaki JS ve yazı tipleri.
  - VERİ: harita ve gökyüzü dosyaları, kimya mekanizmaları (GRI-Mech dahil).
Kapsam DIŞI (listede ``hrma:scope-excluded``): JS paketlerinin ve gömülü
Chromium'un (kaleido) kendi iç bağımlılıkları.

Aynı girdi aynı çıktıyı verir: seri numarası içerikten türetilir; zaman damgası
yalnız ``SOURCE_DATE_EPOCH`` verilirse yazılır.

Biçim kaynağı: CycloneDX 1.5 JSON şeması,
https://raw.githubusercontent.com/CycloneDX/specification/1.5/schema/bom-1.5.schema.json
(okuma 22 Ara 2026). ``denetle`` o şemanın BU BETİĞİN YAZDIĞI alanlarla ilgili
kurallarını uygular; şemanın tamamının yerine geçmez.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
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
    "LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0-only", "LGPL-3.0-or-later",
    "OFL-1.1", "CC-BY-4.0", "ODbL-1.0", "TCL", "FTL", "libpng-2.0", "libtiff", "blessing"))

BILESEN_TURLERI = frozenset((
    "application", "framework", "library", "container", "platform",
    "operating-system", "device", "device-driver", "firmware", "file",
    "machine-learning-model", "data"))
_SERI = re.compile(r"^urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_PURL = re.compile(r"^pkg:[a-z][a-z0-9.+-]*/[^\s@?#]+(@[^\s@?#]+)?(\?[^\s#]+)?$")
_ZAMAN = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

KAPSAM_DISI = ("dependencies bundled inside the front-end JavaScript files and inside "
               "the Chromium build carried by kaleido (see its CREDITS.html)")

#: Lisansı dağıtım kaydında YAZMAYAN dağıtımlar: projenin aynı sürüm etiketindeki
#: lisans dosyası okundu (23 Ara 2026). Sürüm değişince satır geçersiz kalır.
PROJE_LISANSI = {
    ("coolprop", "6.8.0"): (
        "MIT", "https://raw.githubusercontent.com/CoolProp/CoolProp/v6.8.0/LICENSE"),
    ("flask-cors", "6.0.1"): (
        "MIT", "https://raw.githubusercontent.com/corydolphin/flask-cors/6.0.1/LICENSE"),
}
OKUMA_TARIHI = "2026-12-23"

#: Lisans dosyasının tanındığı metinler: kimlik → hepsi geçmeli.
LISANS_METNI = (
    ("Apache-2.0", ("Apache License", "Version 2.0, January 2004", "Grant of Patent License")),
    ("MIT", ("MIT License", "Permission is hereby granted, free of charge, to any person",
             "THE SOFTWARE IS PROVIDED \"AS IS\"")),
)

#: Lisans dosyasının iddia edilen lisans OLDUĞUNU gösteren sözler.
_BSD = ("Redistribution and use in source and binary forms, with or without modification",
        "THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS")
LISANS_IMZASI = {
    "BSD-2-Clause": _BSD, "BSD-3-Clause": _BSD + ("Neither the name of",),
    "LGPL-2.1-only": ("GNU LESSER GENERAL PUBLIC LICENSE", "Version 2.1, February 1999"),
}

YEREL_UZANTI = re.compile(r"\.(?:dylib|so(?:\.\d+)*|dll|pyd)$", re.I)

#: Gömülü yerel kitaplıklar: (dosya adı kalıbı, proje, lisans kanıtı).
#: Kanıt türleri — dosyada gerçekten bulunmazsa lisans YAZILMAZ:
#:   ("bildirim", başlık)          packaging/licenses/THIRD_PARTY_NOTICES.txt bölümü
#:   ("bolum", dağıtım, başlık)    dağıtımın lisans dosyasındaki adlı bölüm
#:   ("dosya", dağıtım, ad, SPDX)  dağıtımın taşıdığı lisans dosyası
#:   ("proje", SPDX, adres)        projenin lisans dosyası (okuma OKUMA_TARIHI)
#:   ("tasiyan",)                  taşıyan dağıtımın kendi lisansı (kendi derlemesi)
#:   ("python-metni", söz, ad)     gömülü Python'un LICENSE.txt'i sözü geçiriyorsa
#: Kanıt bir dizi olabilir: ilk tutan kullanılır (Windows'taki Pillow, macOS'un
#: tersine gömülü kitaplıkların metinlerini taşımaz).
_P = "https://raw.githubusercontent.com/"
YEREL_KITAPLIKLAR = tuple((re.compile(k, re.I), ad, kanit) for k, ad, kanit in (
    (r"^(?:lib)?TK[A-Z0-9a-z]+[.-]|^(?:lib)?TKernel", "Open CASCADE Technology",
     ("bildirim", "Open CASCADE Technology (OCCT)")),
    (r"^(?:lib)?gmsh[.-]", "Gmsh", ("bildirim", "Gmsh")),
    (r"^(?:lib)?freeimage", "FreeImage", ("bildirim", "FreeImage")),
    (r"^(?:lib)?raw[._-]", "LibRaw", ("bildirim", "LibRaw")),
    (r"^(?:lib)?freetype", "FreeType", ("bildirim", "FreeType")),
    (r"^(?:lib)?(?:Iex|IlmThread|OpenEXR|OpenEXRCore)[._-]", "OpenEXR",
     ("proje", "BSD-3-Clause", _P + "AcademySoftwareFoundation/openexr/main/LICENSE.md")),
    (r"^(?:lib)?Imath[._-]", "Imath",
     ("proje", "BSD-3-Clause", _P + "AcademySoftwareFoundation/Imath/main/LICENSE.md")),
    (r"^(?:lib)?Lerc[._-]", "LERC", ("proje", "Apache-2.0", _P + "Esri/lerc/master/LICENSE")),
    (r"^(?:lib)?deflate[._-]", "libdeflate",
     ("proje", "MIT", _P + "ebiggers/libdeflate/master/COPYING")),
    (r"^(?:lib)?(?:jpegxr|jxrglue)[._-]", "jxrlib",
     ("proje", "BSD-2-Clause", _P + "4creators/jxrlib/master/LICENSE")),
    (r"^(?:lib)?openjph[._-]", "OpenJPH",
     ("proje", "BSD-2-Clause", _P + "aous72/OpenJPH/master/LICENSE")),
    (r"^(?:lib)?zstd[._-]", "Zstandard",
     ("proje", "BSD-3-Clause", _P + "facebook/zstd/v1.5.7/LICENSE")),
    (r"^(?:lib)?sundials_", "SUNDIALS",
     ("proje", "BSD-3-Clause", _P + "LLNL/sundials/v7.1.1/LICENSE")),
    (r"^(?:lib)?hdf5[._-]", "HDF5",
     ("proje", "BSD-3-Clause", _P + "HDFGroup/hdf5/develop/LICENSE")),
    (r"^(?:Microsoft\.Web\.WebView2|WebView2Loader)", "Microsoft Edge WebView2 SDK",
     ("proje", "BSD-3-Clause",
      "https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.2849.39/License")),
    (r"^WebBrowserInterop", "pywebview WebBrowserInterop",
     ("dosya", "pywebview", "LICENSE", "BSD-3-Clause")),
    (r"^(?:lib)?jpeg8?[._-]", "libjpeg", (("bolum", "pillow", "LIBJPEG"), (
        "proje", "IJG AND BSD-3-Clause AND Zlib", _P + "libjpeg-turbo/libjpeg-turbo/main/LICENSE.md"))),
    (r"^(?:lib)?lcms2[._-]", "Little CMS", (("bolum", "pillow", "LCMS2"), (
        "proje", "MIT", _P + "mm2/Little-CMS/master/LICENSE"))),
    (r"^(?:lib)?lzma[._-]", "XZ Utils (liblzma)", (("bolum", "pillow", "LIBLZMA"), (
        "proje", "0BSD", _P + "tukaani-project/xz/master/COPYING"))),
    (r"^(?:lib)?openjp2[._-]", "OpenJPEG", (("bolum", "pillow", "OPENJPEG"), (
        "proje", "BSD-2-Clause", _P + "uclouvain/openjpeg/master/LICENSE"))),
    (r"^(?:lib)?png16[._-]", "libpng", (("bolum", "pillow", "LIBPNG"), (
        "proje", "libpng-2.0", _P + "pnggroup/libpng/v1.6.43/LICENSE"))),
    (r"^(?:lib)?tiff[._-]", "libtiff", (("bolum", "pillow", "LIBTIFF"), (
        "proje", "libtiff", "https://gitlab.com/libtiff/libtiff/-/raw/master/LICENSE.md"))),
    (r"^(?:lib)?(?:webp|webpmux|webpdemux|sharpyuv)[._-]", "libwebp",
     (("bolum", "pillow", "LIBWEBP"), (
         "proje", "BSD-3-Clause", _P + "webmproject/libwebp/main/COPYING"))),
    (r"^(?:libz\.|zlib[._-])", "zlib", (("bolum", "pillow", "ZLIB"), (
        "proje", "Zlib", _P + "madler/zlib/v1.3.1/LICENSE"))),
    (r"^(?:lib)?brotli", "Brotli", ("bolum", "pillow", "BROTLI")),
    (r"^(?:lib)?harfbuzz[._-]", "HarfBuzz", ("bolum", "pillow", "HARFBUZZ")),
    # Pillow 10.4.0'ın lisans dosyasında bu ikisinin bölümü YOK; projenin sayfası
    # 23 Ara 2026'da okunamadı (bot koruması). Bölüm gelirse kendiliğinden bulunur.
    (r"^(?:lib)?Xau[._-]", "libXau", ("bolum", "pillow", "LIBXAU")),
    (r"^(?:lib)?xcb[._-]", "libxcb", ("bolum", "pillow", "LIBXCB")),
    (r"^(?:lib)?(?:scipy_)?openblas", "OpenBLAS", ("bolum", "numpy", "Name: OpenBLAS")),
    (r"^(?:lib)?(?:gfortran|gcc_s)", "GCC runtime library",
     ("bolum", "numpy", "Name: GCC runtime library")),
    (r"^(?:lib)?quadmath", "libquadmath", ("bolum", "numpy", "Name: libquadmath")),
    (r"^(?:lib)?omp[._-]", "LLVM OpenMP runtime",
     ("bolum", "scikit-learn", "Name: libomp runtime library")),
    (r"^(?:lib)?geos(?:_c)?[._-]", "GEOS", ("dosya", "shapely", "LICENSE_GEOS", "LGPL-2.1-only")),
    (r"^(?:lib)?3mf[._-]", "lib3mf", ("dosya", "lib3mf", "LICENSE", "BSD-3-Clause")),
    (r"^(?:lib)?(?:swiftshader_lib)?(?:EGL|GLESv2)[._-]", "ANGLE and SwiftShader (Chromium build)",
     ("kaleido",)),
    (r"^(?:lib)?python3", "CPython shared library", ("python",)),
    (r"^(?:Python\.Runtime|ClrLoader)\.", "Python.NET runtime", ("tasiyan",)),
    (r"^(?:System|Microsoft\.Win32\.Primitives|netstandard)\.", ".NET Standard facades",
     ("proje", "MIT", _P + "dotnet/standard/release/2.0.0/LICENSE.TXT")),
    (r"^(?:msvcp|vcruntime|vcomp|concrt)\d+", "Microsoft Visual C++ runtime",
     ("python-metni", "Microsoft Distributable Code",
      "Microsoft Distributable Code terms (python/LICENSE.txt)")),
    (r"^lib(?:crypto|ssl)-3", "OpenSSL",
     ("proje", "Apache-2.0", _P + "openssl/openssl/openssl-3.0/LICENSE.txt")),
    (r"^sqlite3\.dll", "SQLite",
     ("proje", "blessing", "https://www.sqlite.org/copyright.html")),
    (r"^libffi", "libffi", ("python-metni", "libffi - Copyright", "libffi licence (python/LICENSE.txt)")),
    (r"^(?:lib)?c\+\+", "LLVM libc++",
     ("proje", "Apache-2.0 WITH LLVM-exception", _P + "llvm/llvm-project/main/libcxx/LICENSE.TXT")),
    (r"^(?:lib)?(?:tcl|itcl|thread|tk)\d|^(?:lib)?(?:itcl|thread)", "Tcl/Tk",
     ("proje", "TCL", _P + "tcltk/tcl/core-9-0-branch/license.terms")),
))

#: Dosya adındaki sayı projenin KENDİ sürümü olanlar; ötekilerde (soname) sürüm
#: yazılmaz, dosya adı ``hrma:file``da durur.
SURUMU_ADINDA = frozenset(("Open CASCADE Technology", "FreeImage", "GEOS", "zlib", "Zstandard"))


class SbomHatasi(ValueError):
    """Liste üretilemiyor ya da biçime uymuyor."""


def duz_ad(ad):
    """PEP 503 normalize dağıtım adı."""
    return re.sub(r"[-_.]+", "-", ad).lower()


def purl(ad, surum):
    return "pkg:pypi/%s@%s" % (duz_ad(ad), urllib.parse.quote(surum, safe=".-_~!"))


def _ozellik(ad, deger):
    return {"name": "hrma:" + ad, "value": deger}


def lisans_coz(md, kayit=None):
    """Dağıtım kaydı → ``(licenses | None, kaynak | None)``."""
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
    for yol in _lisans_dosyalari(kayit):
        tanima = lisans_metnini_tani(yol)
        if tanima:
            return [{"license": {"id": tanima}}], "licence file " + "/".join(
                yol.parts[yol.parts.index(pathlib.Path(kayit).name):])
    proje = PROJE_LISANSI.get((duz_ad(md.get("Name") or ""), md.get("Version")))
    if proje:
        return [{"license": {"id": proje[0]}}], "upstream %s (read %s)" % (proje[1], OKUMA_TARIHI)
    return None, None


def _lisans_dosyalari(kayit):
    """Dağıtımın ``*.dist-info`` dizinindeki lisans dosyaları."""
    if not kayit or not pathlib.Path(kayit).is_dir():
        return []
    return sorted(p for p in pathlib.Path(kayit).rglob("*") if p.is_file()
                  and re.match(r"(?:LICEN[CS]E|COPYING)", p.name, re.I))


def lisans_metnini_tani(yol):
    metin = " ".join(yol.read_text(encoding="utf-8", errors="replace").split())
    return next((k for k, sozler in LISANS_METNI
                 if all(" ".join(x.split()) in metin or x == "MIT License"
                        and "The MIT License (MIT)" in metin for x in sozler)), None)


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
            satirlar.append((duz_ad(ad), ad, surum, md, getattr(d, "_path", None)))
    satirlar.sort(key=lambda s: s[:3])
    adet, cikti, gerek = {}, [], {}
    surumler = {}
    for kimlik, _, surum, _, _ in satirlar:
        surumler.setdefault(kimlik, set()).add(surum)
    for kimlik, ad, surum, md, kayit in satirlar:
        p = purl(ad, surum)
        adet[p] = adet.get(p, 0) + 1
        ref = p if adet[p] == 1 else "%s#%d" % (p, adet[p])
        lisans, kaynak = lisans_coz(md, kayit)
        b = {"type": "library", "bom-ref": ref, "name": ad, "version": surum, "purl": p}
        ozellik = []
        if lisans:
            b["licenses"] = lisans
            ozellik.append(_ozellik("license-source", kaynak))
        else:
            ozellik.append(_ozellik("license-missing",
                                    "no License-Expression, License or License classifier "
                                    "in the installed METADATA, no recognised licence file"))
        if len(surumler[kimlik]) > 1:
            ozellik.append(_ozellik("duplicate-record", "more than one version record is "
                                    "installed: " + ", ".join(sorted(surumler[kimlik]))))
        b["properties"] = ozellik
        cikti.append(b)
        gerek[ref] = sorted(set(_gereksinimler(md)))
    return cikti, gerek


# ---------------------------------------------------------------------------
# Gömülü yerel kitaplıklar
# ---------------------------------------------------------------------------

def _dosya_sahipleri(libs):
    """``RECORD`` → {göreli yol: dağıtım adı}. Kayıtta olmayan dosya sahipsizdir."""
    sahip = {}
    for kayit in sorted(libs.glob("*.dist-info/RECORD")):
        ust = (kayit.parent / "METADATA").read_text(encoding="utf-8", errors="replace")
        ad = re.search(r"^Name:\s*(\S+)", ust, re.M).group(1)
        for satir in csv.reader(kayit.read_text(encoding="utf-8").splitlines()):
            if satir and YEREL_UZANTI.search(satir[0]):
                sahip[satir[0].replace("\\", "/")] = duz_ad(ad)
    return sahip


def _dagitim_dosyasi(libs, dagitim, ad):
    for dizin in sorted(libs.glob("*.dist-info")):
        if duz_ad(dizin.name.rsplit("-", 1)[0]) == dagitim or duz_ad(
                re.sub(r"-[^-]*\.dist-info$", "", dizin.name)) == dagitim:
            for yol in sorted(dizin.rglob(ad)):
                if yol.is_file():
                    return yol
    return None


def _yerel_lisans(kanit, libs, bildirim, python_lisansi, python_metni="", tasiyan_lisansi=None):
    """Kanıt → ``(licenses | None, kaynak | neden)``; kanıt bulunamazsa neden."""
    if kanit is None:
        return None, "not declared by the carrier and not checked upstream"
    if isinstance(kanit[0], tuple):
        for tek in kanit:
            sonuc = _yerel_lisans(tek, libs, bildirim, python_lisansi, python_metni, tasiyan_lisansi)
            if sonuc[0]:
                break
        return sonuc
    tur = kanit[0]
    if tur == "tasiyan" and tasiyan_lisansi:
        return tasiyan_lisansi, "licence of the carrying distribution"
    if tur == "python-metni" and kanit[1] in python_metni:
        return [{"license": {"name": kanit[2]}}], "LICENSE.txt of the embedded Python"
    if tur in ("tasiyan", "python-metni"):
        return None, "expected evidence not found in the package: %s" % "; ".join(kanit)
    if tur == "bildirim":
        m = re.search(r"^== %s.*?==\n(.*?)(?=^== |\Z)" % re.escape(kanit[1]), bildirim, re.M | re.S)
        satir = m and re.search(r"^Licence:\s*(.+(?:\n  .+)*)", m.group(1), re.M)
        if satir:
            return ([{"license": {"name": " ".join(satir.group(1).split())}}],
                    "licenses/THIRD_PARTY_NOTICES.txt, section " + kanit[1])
    elif tur == "proje":
        return [{"license": {"id": kanit[1]}} if kanit[1] in SPDX_KIMLIKLERI else
                {"expression": kanit[1]}], "upstream %s (read %s)" % (kanit[2], OKUMA_TARIHI)
    elif tur == "python":
        return python_lisansi or (None, "the Python runtime carries no LICENSE.txt")
    elif tur == "kaleido":
        yol = libs / "kaleido" / "executable" / "CREDITS.html"
        if yol.is_file() and "SwiftShader" in yol.read_text(encoding="utf-8", errors="replace"):
            return ([{"license": {"name": "see kaleido/executable/CREDITS.html"}}],
                    "kaleido/executable/CREDITS.html")
    else:
        ad = "LICENSE*" if tur == "bolum" and kanit[1] != "scikit-learn" else (
            "COPYING" if tur == "bolum" else kanit[2])
        yol = _dagitim_dosyasi(libs, kanit[1], ad)
        kisa = yol and "%s/%s" % (yol.parent.name if yol.parent.name.endswith(".dist-info")
                                  else yol.parent.parent.name + "/" + yol.parent.name, yol.name)
        if yol and tur == "dosya" and kanit[3] in LISANS_IMZASI and all(
                x in " ".join(yol.read_text(encoding="utf-8", errors="replace").split())
                for x in LISANS_IMZASI[kanit[3]]):
            return [{"license": {"id": kanit[3]}}], "licence file " + kisa
        metin = yol.read_text(encoding="utf-8", errors="replace") if yol else ""
        m = re.search(r"^%s[ \t]*$(.*?)(?=^Name:|\Z)" % re.escape(kanit[2]), metin, re.M | re.S)
        if m:
            satir = re.search(r"^License:\s*(\S+)\s*$", m.group(1), re.M)
            kimlik = satir and kanit[2].startswith("Name:") and satir.group(1)
            lisans = ({"id": kimlik} if kimlik in SPDX_KIMLIKLERI else
                      {"name": kimlik or "text in %s, section %s" % (kisa, kanit[2])})
            return [{"license": lisans}], "%s, section %s" % (kisa, kanit[2])
    return None, "expected evidence not found in the package: %s" % "; ".join(kanit[1:] or kanit)


def yerel_kitapliklar(libs_dizinleri, python_koku, bildirim, python_lisansi, dagitim_lisansi=None,
                      uygulama_koku=None):
    """``(bileşenler, {taşıyan: uzantı modülü sayısı}, {taşıyan: [bom-ref]}, toplam)``."""
    gruplar, moduller, toplam = {}, {}, 0
    kokler = [(pathlib.Path(d), None) for d in libs_dizinleri]
    if python_koku:
        kokler.append((pathlib.Path(python_koku), "cpython"))
    if uygulama_koku:       # HRMA'nın kendi derlenmiş çekirdeği (varsa)
        kokler.append((pathlib.Path(uygulama_koku), "hrma"))
    for kok, sabit in kokler:
        sahip = {} if sabit else _dosya_sahipleri(kok)
        for yol in sorted(p for p in kok.rglob("*") if p.is_file() and not p.is_symlink()
                          and YEREL_UZANTI.search(p.name)):
            toplam += 1
            goreli = yol.relative_to(kok).as_posix()
            tasiyan = sabit or sahip.get(goreli)
            eslesen = next(((ad, k) for r, ad, k in YEREL_KITAPLIKLAR if r.search(yol.name)), None)
            gomulu = re.search(r"(?:^|/)(?:\.dylibs|[^/]+\.libs)/", goreli)
            modul = re.search(r"\.(?:cpython-|cp3\d|abi3)|\.pyd$", yol.name)
            if tasiyan and not gomulu and (modul or not eslesen) and not re.search(
                    r"\.(?:dylib|dll)$", yol.name, re.I):
                moduller[tasiyan] = moduller.get(tasiyan, 0) + 1
                continue
            ad, kanit = eslesen or (re.sub(r"-[0-9a-f]{32}$", "", re.split(r"[.]", yol.name)[0]), None)
            gruplar.setdefault((tasiyan or "unknown", ad, bool(eslesen)), []).append(
                (kok, goreli, yol, kanit))
    cikti, tasiyan_ref = [], {}
    libs = pathlib.Path(libs_dizinleri[0])
    for (tasiyan, ad, tanindi), dosyalar in sorted(gruplar.items()):
        ref = "native:%s/%s" % (tasiyan, urllib.parse.quote(ad, safe=""))
        lisans, kaynak = _yerel_lisans(dosyalar[0][3], libs, bildirim, python_lisansi,
                                       _python_lisans_metni(python_koku),
                                       (dagitim_lisansi or {}).get(tasiyan))
        b = {"type": "library", "bom-ref": ref, "name": ad}
        surum = {m.group(1) for *_, y, _ in dosyalar for m in [re.search(
            r"\.(\d+(?:\.\d+){1,3})\.(?:dylib|so)$|-(\d+(?:\.\d+)+)\.dll$", y.name)] if m}
        if ad in SURUMU_ADINDA and (geos := [x for x in surum if x]):
            # GEOS'un C arayüzü (libgeos_c) ayrı numara taşır; ana kitaplığınki alınır.
            ana = [m.group(1) for *_, y, _ in dosyalar for m in [re.match(
                r"libgeos\.(\d+\.\d+\.\d+)\.", y.name)] if m] or sorted(geos)
            b["version"] = ana[0]
        ozellik = [_ozellik("bundled-in", tasiyan)]
        if lisans:
            b["licenses"] = lisans
            ozellik.append(_ozellik("license-source", kaynak))
        else:
            ozellik.append(_ozellik("license-missing", kaynak if tanindi else
                                    "unrecognised native library; add it to YEREL_KITAPLIKLAR"))
        ozellik += [_ozellik("file", "%s sha256:%s" % (g, hashlib.sha256(
            y.read_bytes()).hexdigest())) for _, g, y, _ in dosyalar]
        b["properties"] = ozellik
        cikti.append(b)
        tasiyan_ref.setdefault(tasiyan, []).append(ref)
    sayilan = sum(moduller.values()) + sum(len(d) for d in gruplar.values())
    if sayilan != toplam:
        raise SbomHatasi("yerel dosya sayısı tutmuyor: %d bulundu, %d listelendi" % (toplam, sayilan))
    return cikti, moduller, tasiyan_ref, toplam


# ---------------------------------------------------------------------------
# Arayüz dosyaları ve veri
# ---------------------------------------------------------------------------

#: (dosya kalıbı, ad, npm adı, sürümün okunduğu yer, lisans, kaynak). Sürüm
#: ``"ad"`` ise dosya adından, değilse dosyanın içindeki kalıptan okunur.
ARAYUZ = (
    (r"plotly-.*\.js", "plotly.js", "plotly.js", r"plotly\.js v(\d+\.\d+\.\d+)", "MIT",
     "banner in the file: Licensed under the MIT license"),
    (r"three-(\d+\.\d+\.\d+)\.min\.js", "three.js", "three", "ad", "MIT",
     "banner in the file: SPDX-License-Identifier: MIT"),
    (r"OrbitControls-(\d+\.\d+\.\d+)\.js", "three.js OrbitControls (examples/js)", None, "ad", "MIT",
     "upstream %smrdoob/three.js/r128/LICENSE (read %s)" % (_P, OKUMA_TARIHI)),
    (r"mathjax-3-.*\.js", "MathJax", "mathjax", r'VERSION="(\d+\.\d+\.\d+)"', "Apache-2.0",
     "upstream %smathjax/MathJax/3.2.2/LICENSE (read %s)" % (_P, OKUMA_TARIHI)),
    (r"inter-.*\.woff2", "Inter (font)", None, None, "OFL-1.1",
     "upstream %srsms/inter/master/LICENSE.txt (read %s)" % (_P, OKUMA_TARIHI)),
    (r"jetbrains-mono-.*\.woff2", "JetBrains Mono (font)", None, None, "OFL-1.1",
     "upstream %sJetBrains/JetBrainsMono/master/OFL.txt (read %s)" % (_P, OKUMA_TARIHI)),
)


def _dosya_ozelligi(kok, yol):
    return _ozellik("file", "%s sha256:%s" % (yol.relative_to(kok).as_posix(),
                                              hashlib.sha256(yol.read_bytes()).hexdigest()))


def arayuz_bilesenleri(uygulama_koku):
    """``hrma/static/vendor`` altındaki her dosya bir bileşene girer."""
    kok = pathlib.Path(uygulama_koku)
    dizin, gruplar = kok / "hrma" / "static" / "vendor", {}
    for yol in sorted(p for p in dizin.rglob("*") if p.is_file() and not p.name.startswith(".")):
        i = next((i for i, a in enumerate(ARAYUZ) if re.fullmatch(a[0], yol.name)), None)
        gruplar.setdefault((yol.name if i is None else ARAYUZ[i][1], i), []).append(yol)
    cikti = []
    for (ad, i), yollar in sorted(gruplar.items(), key=lambda x: x[0][0]):
        b = {"type": "library" if i is None or i < 4 else "file",
             "bom-ref": "vendor:" + urllib.parse.quote(ad, safe=""), "name": ad}
        if i is None:
            ozellik = [_ozellik("version-missing", "unrecognised vendored file"),
                       _ozellik("license-missing", "unrecognised vendored file; add it to ARAYUZ")]
        else:
            kalip, _, npm, surum_yeri, lisans, kaynak = ARAYUZ[i]
            m = None
            if surum_yeri == "ad":
                m = re.fullmatch(kalip, yollar[0].name)
            elif surum_yeri:
                m = re.search(surum_yeri, yollar[0].read_text(encoding="utf-8", errors="replace"))
            ozellik = [_ozellik("license-source", kaynak)]
            if m:
                b["version"] = m.group(1)
                if npm:
                    b["purl"] = "pkg:npm/%s@%s" % (npm, m.group(1))
            else:
                ozellik.append(_ozellik("version-missing",
                                        "the file does not state its upstream version"))
            b["licenses"] = [{"license": {"id": lisans}}]
        b["properties"] = ozellik + [_dosya_ozelligi(kok, y) for y in yollar]
        cikti.append(b)
    return cikti


#: Veri dosyaları: (kalıplar, ad, lisans, kaynak). ``lisans`` SPDX kimliği ya da ad.
VERI = (
    (("static/map/vectors_*.bin", "static/map/vectors*_manifest.json", "static/map/places.json",
      "static/map/country_labels.json", "static/img/earth_borders.json"),
     "Natural Earth vectors and place names", "Public domain (Natural Earth Terms of Use)",
     "hrma/static/map/vectors_manifest.json, field provenance.license"),
    (("static/map/places_detail*.json",), "GeoNames cities5000 extract", "CC-BY-4.0",
     "hrma/static/map/places_detail_manifest.json, field license"),
    (("static/map/bm_pyr/**/*", "static/img/blue_marble_*.jpg"),
     "NASA Blue Marble Next Generation (December 2004)",
     "NASA imagery: not subject to copyright in the United States; credit NASA as the source",
     "https://www.nasa.gov/nasa-brand-center/images-and-media/ (read %s)" % OKUMA_TARIHI),
    (("static/map/gece/**/*",),
     "NASA Black Marble 2016 (night lights, grayscale)",
     "NASA imagery: not subject to copyright in the United States; credit NASA as the source",
     "licenses/THIRD_PARTY_NOTICES.txt, section NASA Black Marble 2016"),
    (("static/map/harita_paketleri.json",),
     "Map pack list (packs are separate downloads: OpenStreetMap, Copernicus Sentinel-2)",
     "ODbL-1.0", "licenses/THIRD_PARTY_NOTICES.txt, section Map packs"),
    (("static/img/milky_way_eso0932a_*",), "ESO Milky Way panorama eso0932a", "CC-BY-4.0",
     "https://www.eso.org/public/outreach/copyright/ (read %s); credit required" % OKUMA_TARIHI),
    (("static/data/bsc5p_stars.bin",), "Yale Bright Star Catalogue (BSC5P)", None,
     "no licence is recorded in the package"),
)

#: Kimya verisindeki kaynak anahtarı → (ad, lisans, kaynak).
KIMYA_KAYNAKLARI = {
    "GRI30": ("GRI-Mech 3.0", "GRI-Mech disclaimer: free use, no warranty of accuracy or "
              "non-infringement", "http://combustion.berkeley.edu/gri-mech/overview.html, "
              "\"GRI DISCLAIMER / LEGAL NOTICE\" (read %s)" % OKUMA_TARIHI),
    "TP211556": ("NASA Glenn thermodynamic coefficients (NASA/TP-2002-211556)",
                 "US government work (17 U.S.C. 105)", "field license of the data file"),
    "TM4513": ("NASA thermodynamic coefficients (NASA TM-4513)",
               "US government work (17 U.S.C. 105)", "field license of the data file"),
    "WANG2001": ("RP-1 combustion data, T.-S. Wang, NASA Marshall (NTRS 20010067435)",
                 "US government work (17 U.S.C. 105)", "field license of the data file"),
    "CR201543": ("N2O/C4H6 combustion data, NASA CR-201543 (NTRS 19960050012)",
                 "NASA contractor report, released to the public on NTRS",
                 "published coefficients; report cited in the data file"),
    "IUPAC2018": ("Standard atomic weights 2018 (IUPAC/CIAAW)",
                  "published facts, no licence needed", "https://ciaaw.org"),
    "KRITIK": ("Transport parameters estimated by HRMA from critical constants",
               "GPL-3.0-or-later", "HRMA's own estimate; method cited in the data file"),
}


def veri_bilesenleri(uygulama_koku):
    kok = pathlib.Path(uygulama_koku)
    cikti = []

    def ekle(ref, ad, lisans, kaynak, dosyalar, ek=()):
        b = {"type": "data", "bom-ref": "data:" + ref, "name": ad}
        if lisans:
            b["licenses"] = [{"license": {"id" if lisans in SPDX_KIMLIKLERI else "name": lisans}}]
        b["properties"] = [_ozellik("license-source" if lisans else "license-missing", kaynak),
                           *ek]
        if len(dosyalar) > 40:      # karo piramidi: dosya dosya değil, toplam özet
            ozet = hashlib.sha256()
            for y in dosyalar:
                ozet.update(("%s\0%s\n" % (y.relative_to(kok).as_posix(), hashlib.sha256(
                    y.read_bytes()).hexdigest())).encode("utf-8"))
            b["properties"].append(_ozellik("file-set", "%d files sha256:%s" % (
                len(dosyalar), ozet.hexdigest())))
        else:
            b["properties"] += [_dosya_ozelligi(kok, y) for y in dosyalar]
        cikti.append(b)

    alinan = set()
    for kaliplar, ad, lisans, kaynak in VERI:
        dosyalar = sorted({p for k in kaliplar for p in (kok / "hrma").glob(k) if p.is_file()})
        alinan.update(dosyalar)
        if dosyalar:
            ekle(urllib.parse.quote(ad.split(" (")[0], safe=""), ad, lisans, kaynak, dosyalar)
    for dizin in ("map", "data"):
        for y in sorted(p for p in (kok / "hrma" / "static" / dizin).rglob("*")
                        if p.is_file() and p not in alinan and not p.name.startswith(".")):
            ekle(urllib.parse.quote(y.name, safe=""), y.name, None,
                 "unrecognised data file; add it to VERI", [y])
    kaynaklar = {}
    for y in sorted((kok / "hrma" / "chemistry" / "data").glob("*.json")):
        for anahtar, metin in json.loads(y.read_text(encoding="utf-8")).get("sources", {}).items():
            kaynaklar.setdefault(anahtar, (metin, []))[1].append(y)
    for anahtar, (metin, dosyalar) in sorted(kaynaklar.items()):
        ad, lisans, kaynak = KIMYA_KAYNAKLARI.get(anahtar, (
            "Chemistry data source " + anahtar, None,
            "no separate licence recorded; see field license of the data file"))
        ekle("chemistry-" + anahtar, ad, lisans, kaynak, dosyalar, [_ozellik("citation", metin)])
    return cikti


def _python_lisans_metni(kok):
    yollar = [] if not kok else [*sorted(pathlib.Path(kok).glob("lib/python3*/LICENSE.txt")),
                                 *sorted(pathlib.Path(kok).glob("LICENSE.txt"))]
    return yollar[0].read_text(encoding="utf-8", errors="replace") if yollar else ""


def python_bileseni(kok):
    """Gömülü CPython: sürüm ``patchlevel.h``den (macOS) ya da ``python3xx.dll``in
    sürüm kaynağından (Windows), lisans ``LICENSE.txt``den."""
    kok = pathlib.Path(kok)
    baslik = sorted(kok.glob("include/python3*/patchlevel.h"))
    dll = [p for p in sorted(kok.glob("python3*.dll")) if re.fullmatch(r"python3\d+\.dll", p.name)]
    if baslik:
        m = re.search(r'#define\s+PY_VERSION\s+"([^"]+)"', baslik[0].read_text(encoding="utf-8"))
    elif dll:       # sürüm kaynağı UTF-16LE: "ProductVersion" \0… "3.12.10" \0
        veri = dll[0].read_bytes()
        yer = veri.find("ProductVersion".encode("utf-16-le"))
        m = re.search(r"(\d+\.\d+\.\d+)", veri[yer:yer + 64].decode("utf-16-le", "replace")) \
            if yer >= 0 else None
    else:
        raise SbomHatasi("CPython sürümü okunamadı: %s içinde patchlevel.h ya da python3xx.dll yok" % kok)
    if not m:
        raise SbomHatasi("CPython sürümü dosyada yok: %s" % (baslik or dll)[0])
    b = {"type": "platform", "bom-ref": "pkg:generic/cpython@" + m.group(1),
         "name": "CPython", "version": m.group(1), "purl": "pkg:generic/cpython@" + m.group(1)}
    metin = _python_lisans_metni(kok)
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
    py = python_bileseni(python_koku) if python_koku else None
    bildirim_yolu = pathlib.Path(kok) / "packaging" / "licenses" / "THIRD_PARTY_NOTICES.txt"
    bildirim = bildirim_yolu.read_text(encoding="utf-8") if bildirim_yolu.is_file() else ""
    yerel, moduller, tasiyan_ref, yerel_toplam = yerel_kitapliklar(
        libs_dizinleri, python_koku, bildirim,
        (py["licenses"], "LICENSE.txt") if py and "licenses" in py else None,
        {duz_ad(b["name"]): b.get("licenses") for b in liste}, uygulama_koku)
    for b in liste:
        if moduller.get(duz_ad(b["name"])):
            b["properties"].append(_ozellik("extension-modules", str(moduller[duz_ad(b["name"])])))
    if py and moduller.get("cpython"):
        py["properties"].append(_ozellik("extension-modules", str(moduller["cpython"])))
    ad_ref = {}
    for b in liste:
        ad_ref.setdefault(duz_ad(b["name"]), []).append(b["bom-ref"])
    bagimlilik = [{"ref": uygulama["bom-ref"],
                   "dependsOn": sorted(b["bom-ref"] for b in liste)}]
    for b in liste:
        hedef = sorted({r for ad in gerek[b["bom-ref"]] for r in ad_ref.get(ad, ())
                        if r != b["bom-ref"]} | set(tasiyan_ref.pop(duz_ad(b["name"]), ())))
        bagimlilik.append({"ref": b["bom-ref"], **({"dependsOn": hedef} if hedef else {})})
    if py:
        liste.insert(0, py)
        bagimlilik[0]["dependsOn"].append(py["bom-ref"])
        bagimlilik.append({"ref": py["bom-ref"], "dependsOn": tasiyan_ref.pop("cpython", [])})
    # Taşıyanı kayıtta bulunamayan kitaplık doğrudan uygulamaya bağlanır.
    ek = ((arayuz_bilesenleri(uygulama_koku) + veri_bilesenleri(uygulama_koku))
          if uygulama_koku else [])
    bagimlilik[0]["dependsOn"] += [r for x in tasiyan_ref.values() for r in x] + [
        b["bom-ref"] for b in ek]
    liste += yerel + ek
    ust = {"tools": {"components": [{"type": "application", "name": "tools/sbom_uret.py",
                                     "version": uygulama["version"]}]},
           "component": uygulama,
           "properties": [_ozellik("scope-excluded", KAPSAM_DISI),
                          _ozellik("native-files", "%d: %d extension modules, %d bundled libraries"
                                   % (yerel_toplam, sum(moduller.values()),
                                      yerel_toplam - sum(moduller.values()))),
                          *([_ozellik("own-extension-modules", str(moduller["hrma"]))]
                            if moduller.get("hrma") else [])]}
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
