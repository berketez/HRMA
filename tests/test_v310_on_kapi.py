"""3.1.0 YAYIN-ARAÇLARI bekçileri: ön kapı, yayın kuru koşusu, SBOM.

Hiçbir test ağa çıkmaz, yayın yapmaz; ``gh`` yerine çağrıları diske yazan
vekil konur (``tests/test_v306_yayin_sureci.py`` tezgâhı).
"""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_v306_yayin_sureci import (
    SAHTE_SURUM, _gh_cagrilari, _git, _kostur, _yayin_cagrisi, _yayin_tezgahi)
from tools import on_kapi_liste as ok
from tools import sbom_uret as sb

DEPO = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Ön kapı — listenin türetilmesi
# ---------------------------------------------------------------------------

TARAYAN = '''
from pathlib import Path
KOK = Path(__file__).resolve().parents[1]
def _dosyalar(kok):
    return sorted(kok.rglob("*.py"))
def test_depoyu_tarar():
    assert _dosyalar(KOK / "hrma")
class TestSinif:
    def test_yardimciyla_tarar(self):
        assert [p for p in (KOK / "tests").glob("test_*.py")]
    def test_taramaz(self):
        assert 1 + 1 == 2
def test_git_ile_tarar():
    import subprocess
    subprocess.run(["git", "ls-files"], cwd=KOK)
'''

GECICI_DIZIN = '''
import os
from pathlib import Path
KOK = Path(__file__).resolve().parents[1]
KANIT = KOK / "docs" / "scofield"
def test_gecici_dizini_gezer(tmp_path):
    assert list(tmp_path.rglob("*")) == [] and not os.listdir(tmp_path)
def test_tek_dosya_okur():
    assert (KOK / "README.md").read_text()
def test_kanit_dizinini_gezer():
    assert list(KANIT.glob("*.json")) is not None
def test_kanit_dizinini_dogrudan_gezer():
    assert list((KOK / "docs" / "scofield").rglob("*.json")) is not None
'''


def test_depoyu_tarayan_testler_secilir_gecici_dizin_gezen_secilmez():
    assert ok.tarayan_testler(TARAYAN) == [
        "test_depoyu_tarar", "TestSinif::test_yardimciyla_tarar", "test_git_ile_tarar"]
    assert ok.tarayan_testler(GECICI_DIZIN) == []
    # Tarayan bir tools betiğini çağıran test de taramaya ulaşır.
    kaynak = 'from tools import iddia_lint\ndef test_a():\n    iddia_lint.main([])\ndef test_b():\n    pass\n'
    assert ok.tarayan_testler(kaynak, ["iddia_lint"]) == ["test_a"]
    assert ok.tarayan_testler(kaynak, []) == []


def test_baska_dosyadaki_yardimci_uzerinden_tarama_da_bulunur(tmp_path):
    """rc.5'te kızaran ASCII ad envanteri: gezen işlev ``tools/`` altında,
    kökü PARAMETRE olarak alır ve kendi yardımcısına devreder."""
    (tmp_path / "tools").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tools" / "olcer.py").write_text(
        "import os\ndef _dosyalar(taban):\n    return list(os.walk(taban))\n"
        "def envanter(kok):\n    alt = os.path.join(kok, 'tests')\n    return _dosyalar(alt)\n"
        "def topla(a, b):\n    return a + b\n")
    (tmp_path / "tests" / "test_a.py").write_text(
        "from pathlib import Path\nfrom tools.olcer import envanter, topla\n"
        "KOK = Path(__file__).parents[1]\n"
        "def test_envanter(): assert envanter(KOK)\n"
        "def test_gecici(tmp_path): assert envanter(tmp_path) is not None\n"
        "def test_topla(): assert topla(1, 2) == 3\n")
    assert ok.tarayan_bekciler(tmp_path) == {"tests/test_a.py": ["test_envanter"]}


def _gunluk(*satirlar, is_adi="pytest (dilim 1/2)"):
    return "".join("%s\tUNKNOWN STEP\t2026-11-20T08:00:00.0000000Z %s\n" % (is_adi, s)
                   for s in satirlar)


def test_ci_gunlugunden_kirmizi_dosya_okunur():
    """CI ``-rs`` ile koşar: özet FAILED satırı yoktur, başlık + iz vardır."""
    gunluk = _gunluk(
        "=================================== FAILURES ===================================",
        "______________ TestA.test_birinci[p-1] ______________",
        "tests/support/yardimci.py:12: in kontrol",
        "_ _ _ _ _ _ _ _ _ _ _ _ _ _ _",
        "tests/test_a.py:40: AssertionError",
        # Uzun ad: başlık tek alt çizgiye iner (rc.7 dilim 16'da kaçan biçim)
        "_ TestCokUzunAd.test_cozulemeyen_cift_durust_raporlanir _",
        "tests/test_uzun.py:3: AssertionError",
        "____ ERROR at setup of test_ikinci ____",
        "tests/test_b.py:9: AssertionError",
        "=========================== short test summary info ============================",
        "tests/test_c.py:1: bu satır hata bölümünde değil",
        "______ test_bolum_disi ______",
        "FAILED tests/test_d.py::test_ozet - assert 0",
        "3 failed, 7 passed, 1 error in 12.50s (0:00:12)")
    dizin = {"test_birinci": {"tests/test_a.py", "tests/test_z.py"}}
    assert [(b["test"], b["dosya"]) for b in ok.dusenleri_coz(gunluk, dizin=dizin)] == [
        ("TestA.test_birinci[p-1]", "tests/test_a.py"),
        ("TestCokUzunAd.test_cozulemeyen_cift_durust_raporlanir", "tests/test_uzun.py"),
        ("test_ikinci", "tests/test_b.py"),
        ("tests/test_d.py::test_ozet", "tests/test_d.py")]
    # pytest'in kendi sayısıyla mutabakat: başlığı tanınmayan kırmızı yakalanır.
    kirmizi = ok.dusenleri_coz(gunluk, dizin=dizin)
    assert ok.mutabakat(gunluk, kirmizi) == []
    assert ok.mutabakat(gunluk, kirmizi[1:]) == [
        {"is": "pytest (dilim 1/2)", "pytest": 4, "cozulen": 3}]
    # Dosyası çözülemeyen kırmızı SESSİZCE düşmez.
    izsiz = _gunluk("==== FAILURES ====", "______ test_izsiz ______")
    assert ok.dusenleri_coz(izsiz, dizin={})[0]["dosya"] is None


def test_depodaki_ci_kaydi_butun_kirmizilari_bir_dosyaya_baglar():
    """Kayıt günlüklerden üretildi; mutabakatı tutmayan ya da adsız kırmızı yok."""
    from tests.support.kanit import kanit_gerekli
    kanit_gerekli("docs/scofield/raw/OH/V310/yayin-araclari/ci_kirmizi.json")
    k = ok.kayit_oku()
    assert k["cozulemeyen"] == [] and k["mutabakati_tutmayan"] == []
    assert sum(k["yesil"]["dosyalar"].values()) == k["yesil"]["ci_toplami"]["atlanan"]
    assert {b["dal"].split("-rc")[0] for b in k["dusen_kosular"]} >= {
        "aday/v3.0.6", "aday/v3.0.7", "main"}


def test_yesil_kosunun_atlama_dokumu_ci_kapisiyla_ayni_kurali_uygular():
    gunluk = _gunluk(
        "Successfully installed numpy-1.26.4 ruamel.yaml-0.18.6",
        "SKIPPED [3] tests/test_a.py:5: yalnız macOS",
        "SKIPPED [2] tests/support/kanit.py:168: kanıt yok: docs/x — yayın dalı",
        "SKIPPED [4] tests/test_c.py:7: could not import 'build123d': No module named 'build123d'",
        "toplanan=100 atlanan=3 (toplama_duzeyi=0) butce=5",
    ) + _gunluk("SKIPPED [1] tests/test_s.py:1: build123d kurulu — .step sınanıyor",
                is_adi="STEP/CAD export (build123d)")
    y = ok.atlamalari_coz(gunluk)
    assert y["dosyalar"] == {"tests/test_a.py": 3}
    assert y["ci_toplami"] == {"toplanan": 100, "atlanan": 3, "butce": 5}
    assert y["ci_kurulu"] == ["numpy", "ruamel-yaml"]
    with pytest.raises(ok.OnKapiHatasi):
        ok.atlamalari_coz(_gunluk("SKIPPED [1] tests/test_a.py:5: x"))


ATLAYAN = '''
import importlib.util, shutil, sys
import pytest
MAC = pytest.mark.skipif(sys.platform != "darwin", reason="yalnız macOS")
NODE = shutil.which("node")
@MAC
def test_mac(): pass
@pytest.mark.skipif(NODE is None, reason="node yok")
def test_node_ci_da_var(): pass
def _tarayici():
    if importlib.util.find_spec("playwright") is None:
        pytest.skip("playwright yok")
def test_tarayici():
    _tarayici()
def test_paket():
    pytest.importorskip("playwright.sync_api")
def test_calisma_aninda_karar(tmp_path):
    if not (tmp_path / "x").exists():
        pytest.skip("dosya yok")
def test_duz(): pass
class TestWin:
    pytestmark = pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows")
    def test_w(self): pass
'''


def test_ci_atlamasi_ortam_icin_cozulur_cozulemeyen_ayri_yazilir():
    kesin, belirsiz = ok.ci_atlamalari(ATLAYAN, {"numpy"})
    assert set(kesin) == {"test_mac", "test_tarayici", "test_paket"}
    assert set(belirsiz) == {"test_calisma_aninda_karar"}
    # playwright CI'da kurulu olsaydı yalnız macOS testi atlanırdı.
    kesin, _ = ok.ci_atlamalari(ATLAYAN, {"numpy", "playwright"})
    assert set(kesin) == {"test_mac"}


def _butce_deposu(tmp_path):
    kok = tmp_path / "depo"
    (kok / "tests").mkdir(parents=True)
    (kok / "tests" / "test_a.py").write_text(
        "import sys, pytest\n@pytest.mark.skipif(sys.platform != 'darwin', reason='m')\n"
        "def test_1(): pass\ndef test_2(): pass\n")
    _git(kok, "init", "-q")
    _git(kok, "add", "-A")
    _git(kok, "commit", "-q", "-m", "taban")
    kayit = {"yesil": {"sha": _git(kok, "rev-parse", "HEAD"), "kosu": 1,
                       "dosyalar": {"tests/test_a.py": 1, "tests/test_b.py": 4},
                       "ci_toplami": {"toplanan": 9, "atlanan": 5, "butce": 5},
                       "ci_kurulu": ["numpy"]}}
    return kok, kayit


def test_atlama_butcesi_yerel_hesabi_yeni_atlamayi_ayni_sayida_ekler(tmp_path):
    kok, kayit = _butce_deposu(tmp_path)

    def sayim(dosyalar, _kok):
        return {d: {"test_1": 1, "test_2": 1, "test_3": 6} for d in dosyalar}

    assert ok.butce_hesapla(kayit, kok, sayim)["tahmin"] == 5         # değişiklik yok
    (kok / "tests" / "test_yeni.py").write_text(                       # 6 parametreli, yalnız macOS
        "import sys, pytest\npytestmark = pytest.mark.skipif(sys.platform != 'darwin', reason='m')\n"
        "def test_3(): pass\n")
    h = ok.butce_hesapla(kayit, kok, sayim)
    assert (h["taban"], h["tahmin"]) == (5, 11)
    a = kok / "tests" / "test_a.py"
    a.write_text(a.read_text().replace("def test_2", "@pytest.mark.skip\ndef test_2"))
    assert ok.butce_hesapla(kayit, kok, sayim)["tahmin"] == 12
    a.unlink()                                                         # silinen dosyanınki düşer
    assert ok.butce_hesapla(kayit, kok, sayim)["tahmin"] == 10
    kayit["yesil"]["dosyalar"]["tests/test_b.py"] = 3                  # döküm toplamı tutmuyor
    with pytest.raises(ok.OnKapiHatasi):
        ok.butce_hesapla(kayit, kok, sayim)


def test_kayit_okunamazsa_hukum_verilmez(tmp_path):
    for icerik in (None, "{bozuk", '{"bicim": "baska"}',
                   '{"bicim": "%s", "kirmizi_dosyalar": {}}' % ok.KAYIT_BICIMI):
        yol = tmp_path / "kayit.json"
        if icerik is not None:
            yol.write_text(icerik)
        for komut in ("liste", "butce"):
            assert ok.main([komut, "--kayit", str(yol)]) == 2


def test_adi_degisen_kirmizi_testin_dosyasi_butun_kosar(tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_duran(): pass\n")
    (tmp_path / "tests" / "test_b.py").write_text("def test_baska(): pass\n")
    (tmp_path / "tests" / "test_t.py").write_text(TARAYAN)
    kayit = {"kirmizi_dosyalar": {
        "tests/test_a.py": {"testler": ["test_duran[x]"], "kosular": [1]},
        "tests/test_b.py": {"testler": ["test_adi_degisti"], "kosular": [1]},
        "tests/test_silindi.py": {"testler": ["test_x"], "kosular": [1]}}}
    arg = {d: a for a, d, _ in ok.liste_uret(kayit, tmp_path)}
    assert arg["tests/test_a.py"] == ["tests/test_a.py::test_duran"]
    assert arg["tests/test_b.py"] == ["tests/test_b.py"]
    assert len(arg["tests/test_t.py"]) == 3 and "tests/test_silindi.py" not in arg
    arg = {d: a for a, d, _ in ok.liste_uret(kayit, tmp_path, duzey="dosya")}
    assert arg["tests/test_a.py"] == ["tests/test_a.py"]


def _sahte_on_kapi(tmp_path, liste="", butce_rc=0, pytest_govde="def test_x(): pass\n"):
    """on_kapi.sh'i gerçekten koşturan küçük depo (üretici yerine vekil)."""
    kok = tmp_path / "depo"
    (kok / "tools").mkdir(parents=True)
    (kok / "tests").mkdir()
    (kok / "tools" / "on_kapi.sh").write_text(
        (DEPO / "tools" / "on_kapi.sh").read_text(encoding="utf-8"), encoding="utf-8")
    (kok / "tools" / "on_kapi_liste.py").write_text(
        (DEPO / "tools" / "on_kapi_liste.py").read_text(encoding="utf-8").split("def main(")[0]
        + "if __name__ == '__main__':\n"
        "    if sys.argv[1] == 'butce': sys.exit(%d)\n"
        "    open(sys.argv[sys.argv.index('--arg-yaz') + 1], 'w').write(%r + '\\n')\n"
        % (butce_rc, liste), encoding="utf-8")
    (kok / "tests" / "test_x.py").write_text(pytest_govde)
    (kok / "tests" / "test_m.py").write_text(
        "import pytest\npytest.skip('kanıt yok', allow_module_level=True)\ndef test_m(): pass\n")
    return subprocess.run(["bash", str(kok / "tools" / "on_kapi.sh")], capture_output=True,
                          text=True, timeout=120,
                          # CI'ın kendi pytest eklentileri kurgu depoda yoktur.
                          env={k: v for k, v in dict(__import__("os").environ,
                                                     PYTHON=sys.executable).items()
                               if k not in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")})


@pytest.mark.parametrize("ayar,cikis,soz", [
    ({"liste": "tests/test_x.py"}, 0, "ÖN KAPI AÇIK"),
    ({"liste": ""}, 2, "liste üretilemedi"),
    ({"liste": "tests/test_x.py", "butce_rc": 1}, 1, "ÖN KAPI KAPALI"),
    ({"liste": "tests/test_x.py", "pytest_govde": "def test_x(): assert 0\n"}, 1, "ÖN KAPI KAPALI"),
    ({"liste": "tests/test_yok.py"}, 1, "ÖN KAPI KAPALI"),
    # Yalnız seçilen düğüm koşar; seçilmeyen kırmızı hükmü etkilemez.
    ({"liste": "tests/test_x.py::test_x",
      "pytest_govde": "def test_x(): pass\ndef test_y(): assert 0\n"}, 0, "ÖN KAPI AÇIK"),
    ({"liste": "tests/test_x.py::test_eski_ad"}, 1, "ÖN KAPI KAPALI"),
    # Modül düzeyinde atlanan dosya ötekilerin koşmasını engellemez (docs'suz ağaç).
    ({"liste": "tests/test_x.py::test_x\ntests/test_m.py::test_m"}, 0, "ÖN KAPI AÇIK"),
    ({"liste": "tests/test_x.py",
      "pytest_govde": "import pytest\n@pytest.mark.skip\ndef test_x(): pass\n"}, 1, "ÖN KAPI KAPALI"),
], ids=["yesil", "bos_liste", "butce", "kirmizi_test", "olmayan_dosya", "secilen_dugum", "bayat_dugum",
        "modul_atlanir", "hepsi_atlandi"])
def test_on_kapi_hukmu(tmp_path, ayar, cikis, soz):
    r = _sahte_on_kapi(tmp_path, **ayar)
    assert (r.returncode, soz in r.stdout) == (cikis, True), r.stdout + r.stderr


# ---------------------------------------------------------------------------
# Yayın betiği — kuru koşu
# ---------------------------------------------------------------------------

def _agac_izi(kok):
    return {p.relative_to(kok).as_posix(): p.read_bytes() for p in kok.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(kok).parts}


def _komut(cikti):
    satir = cikti.split("çalıştırılacak komut:\n", 1)[1].splitlines()[0]
    r = subprocess.run(["bash", "-c", "printf '%s\\n' " + satir], capture_output=True, text=True)
    return r.stdout.splitlines()


@pytest.mark.parametrize("taslak", [False, True])
def test_kuru_kosu_yayinlamaz_yayinin_verecegi_komutu_yazar(tmp_path, monkeypatch, taslak):
    ortam = ({"TASLAK": "1", "KAPIYI_ATLA": "1",
              "KAPIYI_ATLA_GEREKCE": "kuru koşu bekçisi: kapı bilerek atlandı"} if taslak else {})
    kok, kayit, bin_dizin, head = _yayin_tezgahi(tmp_path)
    kos = _kostur_ortamli(monkeypatch, kok, bin_dizin)
    once = _agac_izi(kok)
    kuru = kos(KURU="1", **ortam)
    assert kuru.returncode == 0, kuru.stdout + kuru.stderr
    assert _yayin_cagrisi(kayit) is None, "kuru koşu sürüm açtı"
    assert all(c[0] == "api" for c in _gh_cagrilari(kayit)), "kuru koşu yalnız okur"
    assert _agac_izi(kok) == once, "kuru koşu ağaca yazdı"
    assert "%s YAYINLANMADI" % head in kuru.stdout
    komut = _komut(kuru.stdout)
    assert komut[:3] == ["gh", "release", "create"]
    assert komut[komut.index("--target") + 1] == head
    # Aynı ağaçta gerçek yayın (gh vekili) BİREBİR aynı komutu çalıştırır.
    gercek = kos(**ortam)
    assert gercek.returncode == 0, gercek.stdout + gercek.stderr
    cagri = _yayin_cagrisi(kayit)
    if taslak:      # not dosyası geçici kopyadır; adı her koşuda değişir
        for k in (komut, cagri):
            k[k.index("--notes-file") + 1] = "<geçici>"
        assert "--draft" in cagri
    assert komut[1:] == cagri


def _kostur_ortamli(monkeypatch, kok, bin_dizin):
    """``_kostur`` TASLAK/KAPIYI_ATLA'yı siler; burada ortam betiğe bash ile verilir."""
    sarmal = kok.parent / "sarmal.sh"

    def kos(**ortam):
        atama = "".join("export %s=%s\n" % (k, _tirnak(v)) for k, v in ortam.items())
        sarmal.write_text("%sexec bash %s\n" % (
            atama, _tirnak(str(kok / "packaging" / "publish_release.sh"))), encoding="utf-8")
        monkeypatch.delenv("KURU", raising=False)
        return _kostur(kok, bin_dizin, betik=sarmal)
    return kos


def _tirnak(metin):
    import shlex
    return shlex.quote(metin)


@pytest.mark.parametrize("neden", ["kapi_kapali", "baska_etiket", "head_degisti", "bozuk_deger"])
def test_kuru_kosu_yayini_durduran_denetimde_de_duser(tmp_path, monkeypatch, neden):
    govde = {"kapi_kapali": "exit 1\n",
             "head_degisti": 'cd "$(dirname "$0")/.." && git -c user.name=x -c user.email=x@y.invalid '
                             "-c core.hooksPath=/dev/null commit -q --allow-empty -m yeni\nexit 0\n",
             }.get(neden, "exit 0\n")
    kok, kayit, bin_dizin, _ = _yayin_tezgahi(tmp_path, kapi_govdesi=govde)
    if neden == "baska_etiket":
        (kayit / "cevap_ref.txt").write_text("commit\t%s\n" % ("b" * 40))
    r = _kostur_ortamli(monkeypatch, kok, bin_dizin)(
        KURU="evet" if neden == "bozuk_deger" else "1")
    assert r.returncode == 1, r.stdout + r.stderr
    assert _yayin_cagrisi(kayit) is None and "KURU KOŞU TAMAM" not in r.stdout
    assert SAHTE_SURUM  # tezgâh gerçek bir sürüm numarası kullanmaz


# ---------------------------------------------------------------------------
# SBOM
# ---------------------------------------------------------------------------

def _dagitim(libs, ad, surum, *satirlar):
    d = libs / ("%s-%s.dist-info" % (ad.replace("-", "_"), surum))
    d.mkdir(parents=True)
    (d / "METADATA").write_text("Metadata-Version: 2.1\nName: %s\nVersion: %s\n%s\n" % (
        ad, surum, "".join(s + "\n" for s in satirlar)), encoding="utf-8")


@pytest.fixture
def libs(tmp_path):
    k = tmp_path / "libs"
    _dagitim(k, "Ifadeli_Paket", "1.0+yerel.1", "License-Expression: MIT OR Apache-2.0",
             "Requires-Dist: kimlikli>=1", "Requires-Dist: lisanssiz; extra == 'x'",
             "Requires-Dist: kurulu-degil")
    _dagitim(k, "kimlikli", "2.0", "License: BSD-3-Clause")
    _dagitim(k, "adli", "3.0", "License: Apache 2.0")
    _dagitim(k, "metinli", "4.0", "License: Copyright (c) 2020 X", "        All rights reserved.",
             "Classifier: License :: OSI Approved :: BSD License")
    _dagitim(k, "lisanssiz", "5.0", "License: UNKNOWN")
    _dagitim(k, "cift.kayit", "6.0", "License: MIT")
    _dagitim(k, "cift-kayit", "6.1", "License: MIT")
    return k


def test_sbom_dagitim_kayitlarindan_lisansiyla_uretilir(libs):
    s = sb.sbom_uret([libs], ortam={})
    assert sb.denetle(s) == [] and s["specVersion"] == "1.5"
    b = {(c["name"], c["version"]): c for c in s["components"]}
    assert len(b) == len(list(libs.glob("*.dist-info"))) == 7
    assert b["Ifadeli_Paket", "1.0+yerel.1"]["purl"] == "pkg:pypi/ifadeli-paket@1.0%2Byerel.1"
    lisans = {ad: c.get("licenses") for (ad, _), c in b.items()}
    assert lisans["Ifadeli_Paket"] == [{"expression": "MIT OR Apache-2.0"}]
    assert lisans["kimlikli"] == [{"license": {"id": "BSD-3-Clause"}}]
    assert lisans["adli"] == [{"license": {"name": "Apache 2.0"}}]      # kimliğe BENZETİLMEZ
    assert lisans["metinli"] == [{"license": {"name": "BSD License"}}]
    # Lisansı kayıtta olmayan: uydurma yok, nedeni yazılı.
    assert lisans["lisanssiz"] is None
    assert b["lisanssiz", "5.0"]["properties"][0]["name"] == "hrma:license-missing"
    for surum in ("6.0", "6.1"):
        c = next(c for (_, v), c in b.items() if v == surum)
        assert any(o["name"] == "hrma:duplicate-record" for o in c["properties"])
    bag = {d["ref"]: d.get("dependsOn", []) for d in s["dependencies"]}
    assert bag["pkg:pypi/ifadeli-paket@1.0%2Byerel.1"] == ["pkg:pypi/kimlikli@2.0"]
    # Aynı girdi aynı çıktı; zaman damgası yalnız istenirse.
    assert s == sb.sbom_uret([libs], ortam={}) and "timestamp" not in s["metadata"]
    z = sb.sbom_uret([libs], ortam={"SOURCE_DATE_EPOCH": "0"})
    assert z["metadata"]["timestamp"] == "1970-01-01T00:00:00Z"


def test_sbom_kayitsiz_dizinde_uretilmez(tmp_path):
    (tmp_path / "bos").mkdir()
    for yol in ("bos", "yok"):
        assert sb.main(["--libs", str(tmp_path / yol)]) == 2


BOZMALAR = {
    "bicim_adi": lambda s: s.update(bomFormat="SPDX"),
    "surum": lambda s: s.update(specVersion="1.4"),
    "belge_surumu": lambda s: s.update(version=0),
    "belge_surumu_mantiksal": lambda s: s.update(version=True),
    "seri": lambda s: s.update(serialNumber="123"),
    "ust_alan": lambda s: s.update(baska=1),
    "tur": lambda s: s["components"][0].update(type="paket"),
    "adsiz": lambda s: s["components"][0].pop("name"),
    "alan": lambda s: s["components"][0].update(lisans="MIT"),
    "purl": lambda s: s["components"][0].update(purl="pypi:x"),
    "cift_ref": lambda s: s["components"].append(copy.deepcopy(s["components"][0])),
    "refsiz": lambda s: s["components"][0].pop("bom-ref"),
    "bos_lisans": lambda s: s["components"][0].update(licenses=[]),
    "iki_anahtar": lambda s: s["components"][0].update(
        licenses=[{"license": {"id": "MIT", "name": "MIT"}}]),
    "uydurma_kimlik": lambda s: s["components"][0].update(licenses=[{"license": {"id": "BSD"}}]),
    "ifade_yaninda_lisans": lambda s: s["components"][0].update(
        licenses=[{"expression": "MIT"}, {"license": {"id": "MIT"}}]),
    "olmayan_bagimlilik": lambda s: s["dependencies"][0]["dependsOn"].append("pkg:pypi/yok@1"),
    "cift_bagimlilik": lambda s: s["dependencies"].append(dict(s["dependencies"][0])),
    "zaman": lambda s: s["metadata"].update(timestamp="22.12.2026"),
    "bos_liste": lambda s: s.update(components=[]),
}


def test_sbom_denetimi_bozuk_listeyi_adiyla_reddeder(libs, tmp_path):
    saglam = sb.sbom_uret([libs], ortam={})
    gecen = []
    for ad, boz in BOZMALAR.items():
        s = copy.deepcopy(saglam)
        boz(s)
        if not sb.denetle(s):
            gecen.append(ad)
    assert gecen == []
    yol = tmp_path / "s.json"
    yol.write_text(json.dumps(saglam), encoding="utf-8")
    assert sb.main(["--denetle", str(yol)]) == 0
    yol.write_text(json.dumps(dict(saglam, version=0)), encoding="utf-8")
    assert sb.main(["--denetle", str(yol)]) == 1
