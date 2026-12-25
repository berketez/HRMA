"""3.1.0 A22 — SBOM: gömülü yerel kitaplıklar, arayüzün JS'i, veri ve eksik lisanslar.

Paket burada sahte dosyalarla kurulur; gerçek 3.0.7 paketinin ölçümü kanıt
dizinindedir (docs/scofield/raw/OH/V310/yayin-guvenlik/).
"""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from tools import sbom_uret as sb

DEPO = Path(__file__).resolve().parents[1]
MIT = ('The MIT License (MIT)\n\nPermission is hereby granted, free of charge, to any person '
       'obtaining a copy\nTHE SOFTWARE IS PROVIDED "AS IS"\n')


def _dagitim(libs, ad, surum, dosyalar=(), lisans=None, ek=""):
    d = libs / ("%s-%s.dist-info" % (ad.replace("-", "_"), surum))
    d.mkdir(parents=True)
    (d / "METADATA").write_text("Metadata-Version: 2.1\nName: %s\nVersion: %s\n%s\n" % (ad, surum, ek))
    for y in dosyalar:
        (libs / y).parent.mkdir(parents=True, exist_ok=True)
        (libs / y).write_bytes(y.encode())
    (d / "RECORD").write_text("".join("%s,sha256=x,1\n" % y for y in dosyalar))
    for yol, metin in (lisans or {}).items():
        (d / yol).parent.mkdir(exist_ok=True)
        (d / yol).write_text(metin)


@pytest.fixture
def paket(tmp_path):
    libs, app = tmp_path / "libs", tmp_path / "app"
    _dagitim(libs, "cadquery-ocp-novtk", "7.9.3", [
        "OCP/OCP.cpython-312-darwin.so", "OCP/.dylibs/libTKBO.7.9.3.dylib",
        "OCP/.dylibs/libTKernel.7.9.3.dylib", "OCP/.dylibs/libpng16.16.dylib",
        "OCP/.dylibs/libwebp.7.2.0.dylib",
        "OCP/.dylibs/libbilinmeyen.1.dylib"], ek="License: Apache-2.0")
    _dagitim(libs, "pillow", "10.4.0", ["PIL/_imaging.cpython-312-darwin.so", "PIL/.dylibs/libxcb.1.1.0.dylib"],
             {"LICENSE": "HPND\n\n----\n\nLIBPNG\n\nlibpng metni\n"}, "License: HPND")
    _dagitim(libs, "coolprop", "6.8.0", ["CoolProp/CoolProp.cpython-312-darwin.so"])
    _dagitim(libs, "ruamel-yaml-conda", "0.17.21", (), {"LICENSE": MIT})
    _dagitim(libs, "flask-cors", "7.0.0")                 # tabloda OLMAYAN sürüm
    _dagitim(libs, "shapely", "2.1.2", ["shapely/.dylibs/libgeos.3.13.1.dylib"],
             {"licenses/LICENSE_GEOS": "bambaşka bir metin"}, "License: BSD-3-Clause")
    (libs / "kayitsiz").mkdir()
    (libs / "kayitsiz" / "libsahipsiz.dylib").write_bytes(b"x")      # hiçbir RECORD'da yok
    (libs / "kayitsiz" / "x.so.yml").write_text("yerel kitaplık değil")
    (app / "hrma" / "static" / "map" / "bm_pyr" / "0").mkdir(parents=True)
    (app / "hrma" / "__init__.py").write_text('__version__ = "9.9.9"\n')
    shutil.copytree(DEPO / "hrma" / "static" / "vendor", app / "hrma" / "static" / "vendor")
    shutil.copytree(DEPO / "hrma" / "chemistry" / "data", app / "hrma" / "chemistry" / "data")
    (app / "hrma" / "static" / "vendor" / "yeni-kitaplik.js").write_text("var a;")
    (app / "hrma" / "static" / "map" / "vectors_10m.bin").write_bytes(b"v")
    (app / "hrma" / "static" / "map" / "yeni_veri.bin").write_bytes(b"y")
    (app / "hrma" / "cfd_native").mkdir()
    (app / "hrma" / "cfd_native" / "_core.cpython-312-darwin.so").write_bytes(b"c")
    for i in range(50):
        (app / "hrma" / "static" / "map" / "bm_pyr" / "0" / ("%d.webp" % i)).write_bytes(b"k%d" % i)
    return libs, app


def _ozellikler(b, ad):
    return [o["value"] for o in b["properties"] if o["name"] == "hrma:" + ad]


def test_her_yerel_dosya_bir_kez_sayilir_ve_kaniti_olmayan_lisans_yazilmaz(paket):
    libs, app = paket
    s = sb.sbom_uret([libs], None, app, ortam={})
    assert sb.denetle(s) == [] and s == sb.sbom_uret([libs], None, app, ortam={})
    assert _ozellikler({"properties": s["metadata"]["properties"]}, "native-files") == [
        "12: 4 extension modules, 8 bundled libraries"]
    assert _ozellikler({"properties": s["metadata"]["properties"]}, "own-extension-modules") == ["1"]
    b = {c["bom-ref"]: c for c in s["components"]}
    yerel = [y.split(" sha256:") for r, c in b.items() if r.startswith("native:")
             for y in _ozellikler(c, "file")]
    beklenen = sorted(p.relative_to(libs).as_posix() for p in libs.rglob("*")
                      if p.suffix in (".dylib", ".so") and "cpython" not in p.name)
    assert sorted(y for y, _ in yerel) == beklenen
    for y, ozet in yerel:
        assert ozet == hashlib.sha256((libs / y).read_bytes()).hexdigest()
    occt = b["native:cadquery-ocp-novtk/Open%20CASCADE%20Technology"]
    assert occt["version"] == "7.9.3" and "Open CASCADE" in occt["licenses"][0]["license"]["name"]
    assert len(_ozellikler(occt, "file")) == 2
    png = b["native:cadquery-ocp-novtk/libpng"]
    webp = b["native:cadquery-ocp-novtk/libwebp"]
    assert "version" not in png and "version" not in webp, "soname sayısı sürüm diye yazıldı"
    # Birinci kanıt (Pillow bölümü) bu pakette yok; ikincisi (projenin dosyası) kullanılır.
    assert webp["licenses"] == [{"license": {"id": "BSD-3-Clause"}}]
    assert _ozellikler(png, "license-source") == ["pillow-10.4.0.dist-info/LICENSE, section LIBPNG"]
    for ref, neden in (("native:cadquery-ocp-novtk/libbilinmeyen", "unrecognised"),
                       ("native:unknown/libsahipsiz", "unrecognised"),
                       ("native:pillow/libxcb", "not found"), ("native:shapely/GEOS", "not found")):
        assert "licenses" not in b[ref] and neden in _ozellikler(b[ref], "license-missing")[0], ref
    # Taşıyan dağıtım kitaplığına, sahipsiz kitaplık uygulamaya bağlıdır.
    bag = {d["ref"]: d.get("dependsOn", []) for d in s["dependencies"]}
    assert occt["bom-ref"] in bag["pkg:pypi/cadquery-ocp-novtk@7.9.3"]
    assert "native:unknown/libsahipsiz" in bag[s["metadata"]["component"]["bom-ref"]]


def test_kaydinda_lisans_yazmayan_dagitimlar_kaynagiyla_tamamlanir(paket):
    libs, app = paket
    b = {c["name"]: c for c in sb.sbom_uret([libs], ortam={})["components"]}
    assert b["ruamel-yaml-conda"]["licenses"] == [{"license": {"id": "MIT"}}]
    assert _ozellikler(b["ruamel-yaml-conda"], "license-source") == [
        "licence file ruamel_yaml_conda-0.17.21.dist-info/LICENSE"]
    assert b["coolprop"]["licenses"] == [{"license": {"id": "MIT"}}]
    assert "v6.8.0/LICENSE (read 2026-12-23)" in _ozellikler(b["coolprop"], "license-source")[0]
    assert "licenses" not in b["flask-cors"], "okunmayan sürümün lisansı varsayıldı"


def test_arayuz_js_veri_ve_grimech_listede(paket):
    libs, app = paket
    s = sb.sbom_uret([libs], None, app, ortam={})
    b = {c["name"]: c for c in s["components"]}
    surum = {ad: b[ad].get("version") for ad in ("plotly.js", "three.js", "MathJax", "Inter (font)")}
    assert surum == {"plotly.js": "1.58.5", "three.js": "0.128.0", "MathJax": "3.2.2", "Inter (font)": None}
    assert b["plotly.js"]["purl"] == "pkg:npm/plotly.js@1.58.5"
    assert _ozellikler(b["Inter (font)"], "version-missing")
    assert "add it to ARAYUZ" in _ozellikler(b["yeni-kitaplik.js"], "license-missing")[0]
    vendor = {p.relative_to(app).as_posix() for p in (app / "hrma/static/vendor").rglob("*")
              if p.is_file() and not p.name.startswith(".")}
    listede = {y.split(" sha256:")[0] for c in b.values() for y in _ozellikler(c, "file")}
    assert vendor <= listede
    assert "add it to VERI" in _ozellikler(b["yeni_veri.bin"], "license-missing")[0]
    mavi = b["NASA Blue Marble Next Generation (December 2004)"]
    assert _ozellikler(mavi, "file-set")[0].startswith("50 files sha256:")
    gri = b["GRI-Mech 3.0"]
    assert "GRI-Mech 3.0 (30 Temmuz 1999)" in _ozellikler(gri, "citation")[0]
    beklenen = {p.name for p in (app / "hrma/chemistry/data").glob("*.json")
                if "GRI30" in json.loads(p.read_text(encoding="utf-8")).get("sources", {})}
    assert beklenen and {Path(y.split(" sha256:")[0]).name for y in _ozellikler(gri, "file")} == beklenen


def test_depodaki_vendor_dosyalarinin_hepsi_taniniyor():
    """Yeni bir JS ya da yazı tipi eklenince lisansı yazılmadan yayınlanamasın."""
    liste = sb.arayuz_bilesenleri(DEPO)
    assert liste and [b["name"] for b in liste if "licenses" not in b] == []


def test_kimya_kaynaklarinin_lisansi_yazili():
    """Pakete giren her kimya kaynağının kullanım koşulu kayıtlıdır (25 Ara 2026)."""
    kok = Path(__file__).resolve().parents[1]
    anahtar = {a for p in (kok / "hrma/chemistry/data").glob("*.json")
               for a in json.loads(p.read_text(encoding="utf-8")).get("sources", {})}
    assert anahtar and anahtar <= set(sb.KIMYA_KAYNAKLARI)
    assert all(l and k for _ad, l, k in sb.KIMYA_KAYNAKLARI.values())
