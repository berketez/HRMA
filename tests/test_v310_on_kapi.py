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
from tools import test_sureleri as ts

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
    kanit_gerekli(ok.KAYIT_YOLU)
    k = ok.kayit_oku()
    assert k["cozulemeyen"] == [] and k["mutabakati_tutmayan"] == []
    assert sum(k["yesil"]["dosyalar"].values()) == k["yesil"]["ci_toplami"]["atlanan"]
    assert {b["dal"].split("-rc")[0] for b in k["dusen_kosular"] if "dal" in b} >= {
        "aday/v3.0.6", "aday/v3.0.7", "main"}
    # 3.1.0'ın ilk aday koşusu junit'ten eklendi (94 birleşik + 3 step; C++ parçaları dahil).
    assert 51313152155 in {b["kosu"] for b in k["dusen_kosular"]}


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


def _sahte_on_kapi(tmp_path, liste="", butce_rc=0, pytest_govde="def test_x(): pass\n",
                   betik=lambda m: m, on_adim_rc=0, hazirla=lambda kok: None, **ortam):
    """on_kapi.sh'i gerçekten koşturan küçük depo (üretici yerine vekil)."""
    kok = tmp_path / "depo"
    (kok / "tools").mkdir(parents=True)
    (kok / "tests").mkdir()
    (kok / "tools" / "on_kapi.sh").write_text(
        betik((DEPO / "tools" / "on_kapi.sh").read_text(encoding="utf-8")), encoding="utf-8")
    (kok / "tools" / "on_kapi_liste.py").write_text(
        (DEPO / "tools" / "on_kapi_liste.py").read_text(encoding="utf-8").split("def main(")[0]
        + "if __name__ == '__main__':\n"
        "    if sys.argv[1] == 'butce': sys.exit(%d)\n"
        "    if sys.argv[1] == 'on-adimlar': sys.exit(print('tools/adim.py --check'))\n"
        "    open(sys.argv[sys.argv.index('--arg-yaz') + 1], 'w').write(%r + '\\n')\n"
        % (butce_rc, liste), encoding="utf-8")
    (kok / "tools" / "adim.py").write_text(
        "import sys\nprint('kayıtsız isabet')\nsys.exit(%d if sys.argv[1:] == ['--check'] else 9)\n" % on_adim_rc)
    (kok / "tests" / "test_x.py").write_text(pytest_govde)
    (kok / "tests" / "test_m.py").write_text(
        "import pytest\npytest.skip('kanıt yok', allow_module_level=True)\ndef test_m(): pass\n")
    hazirla(kok)
    return subprocess.run(["bash", str(kok / "tools" / "on_kapi.sh")], capture_output=True,
                          text=True, timeout=120,
                          # CI'ın kendi pytest eklentileri kurgu depoda yoktur.
                          env={k: v for k, v in dict(__import__("os").environ,
                                                     PYTHON=sys.executable, **ortam).items()
                               if k not in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS")})


@pytest.mark.parametrize("ayar,cikis,soz", [
    ({"liste": "tests/test_x.py"}, 0, "ÖN KAPI AÇIK"),
    ({"liste": ""}, 2, "liste üretilemedi"),
    ({"liste": "tests/test_x.py", "butce_rc": 1}, 1, "ÖN KAPI KAPALI"),
    # CI'ın test öncesi kapısı düşerse o koşuda hiç test sonucu olmaz.
    ({"liste": "tests/test_x.py", "on_adim_rc": 1}, 1, "KALDI  tools/adim.py --check"),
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
], ids=["yesil", "bos_liste", "butce", "on_adim", "kirmizi_test", "olmayan_dosya", "secilen_dugum", "bayat_dugum",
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


# ---------------------------------------------------------------------------
# Test raporu aracı: kırmızıları köküne göre öbekleme (tools/test_sureleri.py)
# ---------------------------------------------------------------------------

def _junit(yol, testler, beyan=None):
    """``testler``: ``[(classname, ad, süre, ileti|None, gövde)]`` → junit dosyası."""
    import xml.etree.ElementTree as ET
    kok = ET.Element("testsuites")
    kir = sum(t[3] is not None for t in testler) if beyan is None else beyan
    s = ET.SubElement(kok, "testsuite", name="pytest", tests=str(len(testler)),
                      failures=str(kir), errors="0", skipped="0")
    for sinif, ad, sure, ileti, *govde in testler:
        tc = ET.SubElement(s, "testcase", classname=sinif, name=ad, time=str(sure))
        if ileti is not None:
            f = ET.SubElement(tc, "failure", message=ileti)
            f.text = govde[0] if govde else "\n".join("E   " + x for x in ileti.splitlines())
    yol.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(kok).write(yol)
    return yol


KIRMIZILAR = [
    ("tests.test_a", "test_iyi", 0.5, None),
    # Aynı künye alanı üç ayrı dosyada, üç ayrı cümleyle.
    ("tests.test_a.TestX", "test_bit_ayni", 1.0, "AssertionError: ['identity.inputs_sha256', 'motor.mass']"),
    ("tests.test_b", "test_alan[thrust]", 1.0, "AssertionError: thrust 4 yaprağı oynatıyor: ['$.identity.inputs_sha256']"),
    ("tests.alt.test_c", "test_govde", 1.0, "assert ['identity.inputs_sha256'] == []"),
    # Kurulu olmayan paket: istisna adıyla tek küme.
    ("tests.test_d", "test_bir", 0.1, "ModuleNotFoundError: No module named 'pymoo'"),
    ("tests.test_d", "test_iki", 0.1, "ModuleNotFoundError: No module named 'pymoo'"),
    # Aynı derleyici hatası iki ayrı testte; yollar ve satır numaraları farklı.
    ("tests.cfd_native.test_e", "test_1", 0.1, "Failed: derle.sh ref çıkış 1:",
     "E   /a/b/c/native/cfd/src/x.hpp:12:3: error: 'q' may be used uninitialized\nE  son"),
    ("tests.cfd_native.test_f", "test_2", 0.1, "Failed: derle.sh debug çıkış 2:",
     "E   D:\\a\\native\\cfd\\src\\x.hpp:12:3: error: 'q' may be used uninitialized\nE  son"),
    # Aynı dosyada BAŞKA derleyici hatası ayrı köktür (dosya adı ortak olsa da).
    ("tests.cfd_native.test_e", "test_3", 0.1, "Failed: derle.sh ref çıkış 1:",
     "E   /a/b/c/native/cfd/src/x.hpp:90:1: error: unused variable 'k'\nE  son"),
    # MSVC: C2220 yalnız "uyarı hata sayıldı" der, asıl tanı ardındaki uyarıdır.
    ("tests.cfd_native.test_f", "test_4", 0.1, "Failed: derle.sh ref çıkış 1:",
     "E   D:\\a\\y.hpp(5): error C2220: the following warning is treated as an error\n"
     "E   D:\\a\\y.hpp(5): warning C4100: 'v': unreferenced parameter"),
    # Bekçi kusurlu dosyanın adını verir, o dosyanın kendi testi de kırmızıdır.
    ("tests.test_bekci", "test_argv", 0.1, "AssertionError: argv ile geçiliyor: tests/test_g.py:39"),
    ("tests.test_g", "test_node", 0.1, "OSError: [Errno 7] Argument list too long: 'node'"),
    # Hiçbiriyle ortak izi olmayan.
    ("tests.test_h", "test_tek", 0.1, "assert 0.5 == 0.7 ± 0.01"),
]


def test_kirmizilar_kokune_gore_obeklenir_her_kirmizi_tek_kumede(tmp_path):
    kayitlar = ts.oku([_junit(tmp_path / "r" / "a.xml", KIRMIZILAR)])
    kumeler = [sorted(k.dugum for k in c["uyeler"]) for c in ts.kumele(kayitlar)]
    assert sorted(kumeler) == sorted([
        ["TestX::test_bit_ayni", "test_alan[thrust]", "test_govde"], ["test_bir", "test_iki"],
        ["test_1", "test_2"], ["test_3"], ["test_4"], ["test_argv", "test_node"], ["test_tek"]])
    assert {c["iz"] for c in ts.kumele(kayitlar) if c["tur"] == "derleme"} == {
        "x.hpp: error: 'q' may be used uninitialized", "x.hpp: error: unused variable 'k'",
        "y.hpp: warning C4100: 'v': unreferenced parameter"}
    assert {k.dosya for k in kayitlar} >= {"tests/alt/test_c.py", "tests/cfd_native/test_e.py"}


def test_yaygin_ad_kume_kurmaz(tmp_path):
    """Yarıdan çok testte geçen ad (ör. ``status_code``) ortak kök sayılmaz."""
    kayitlar = ts.oku([_junit(tmp_path / "a.xml", [
        ("tests.test_a", "test_1", 0.1, "assert result_block is None"),
        ("tests.test_b", "test_2", 0.1, "AssertionError: result_block boş")])])
    assert len(ts.kumele(kayitlar)) == 1
    assert len(ts.kumele(kayitlar, lambda ad: 500)) == 2


def test_sayisini_tutmayan_ya_da_olmayan_rapor_hukum_vermez(tmp_path):
    bozuk = _junit(tmp_path / "a.xml", KIRMIZILAR, beyan=3)
    for yol in (bozuk, tmp_path / "yok.xml", _junit(tmp_path / "bos.xml", [])):
        with pytest.raises(ts.RaporHatasi):
            ts.oku([yol])
        assert ts.main(["kumele", str(yol)]) == 2


ISGUNLUGU = """2026-12-23T10:00:00.1Z =================== FAILURES ===================
2026-12-23T10:00:00.1Z _________ TestK.test_x[a.b] _________
2026-12-23T10:00:00.1Z tests\\cfd_native\\test_k.py:12: in test_x
2026-12-23T10:00:00.1Z E   ImportError: DLL load failed while importing cekirdek
2026-12-23T10:00:00.1Z %s
2026-12-23T10:00:00.1Z =================== short test summary info ===================
2026-12-23T10:00:00.1Z ============ 2 failed, 3 passed in 5.0s ============
"""


def test_junit_i_olmayan_cpp_isinin_gunlugu_de_okunur(tmp_path):
    tam = tmp_path / "is1.log"
    tam.write_text(ISGUNLUGU % "____ test_y ____\ntests/test_m.py:3: AssertionError\nE   assert 1 == 2")
    k = ts.oku([tam])
    assert [(x.dosya, x.dugum) for x in k] == [
        ("tests/cfd_native/test_k.py", "TestK::test_x[a.b]"), ("tests/test_m.py", "test_y")]
    # pytest'in "2 failed" sayısını tutmayan günlük: sessizce eksik okunmaz.
    (tmp_path / "is2.log").write_text(ISGUNLUGU % "")
    with pytest.raises(ts.RaporHatasi, match="2 kırmızı diyor, günlükten 1"):
        ts.oku([tmp_path / "is2.log"])
    # junit'te zaten olan kırmızı günlükten ikinci kez sayılmaz.
    xml = _junit(tmp_path / "r" / "a.xml", [("tests.test_m", "test_y", 0.1, "assert 1 == 2")])
    assert len([x for x in ts.oku([xml, tam]) if x.durum == "kirmizi"]) == 2


def _gecmisli_depo(tmp_path):
    """Taban + iki dal birleşmesi + koşudan sonraki onarım."""
    kok = tmp_path / "depo"
    for d in ("hrma", "tests"):
        (kok / d).mkdir(parents=True)

    def yaz(yol, metin, konu):
        (kok / yol).write_text(metin, encoding="utf-8")
        _git(kok, "add", "-A")
        _git(kok, "commit", "-qm", konu)

    _git(kok, "init", "-q", "-b", "ana")
    yaz("tests/test_eski.py", "def test_eski(): pass\n", "taban")
    _git(kok, "tag", "taban")
    for dal, dosya, metin in (("v310/isil", "hrma/isil.py", "LB_KG = 0.45\n"),
                              ("v310/kunye", "hrma/kunye.py", "x = {'inputs_sha256': 1}\n")):
        _git(kok, "switch", "-qc", dal)
        yaz(dosya, metin, "iş")
        _git(kok, "switch", "-q", "ana")
        _git(kok, "merge", "-q", "--no-ff", "-m", "Bağlama: %s (açıklama)" % dal, dal)
    _git(kok, "tag", "kosu")
    yaz("hrma/isil.py", "from hrma import LB_KG\n", "onarım")
    return kok


def test_kumenin_sahibi_iletideki_dosyadan_ve_alandan_bulunur(tmp_path, monkeypatch):
    for ad in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv("GIT_%s_NAME" % ad, "t")
        monkeypatch.setenv("GIT_%s_EMAIL" % ad, "t@t")
    kok = _gecmisli_depo(tmp_path)
    kumeler = ts.kumele(ts.oku([_junit(tmp_path / "a.xml", [
        ("tests.test_eski", "test_sabit", 0.1, "AssertionError: çıplak sabit: isil.py:1"),
        ("tests.test_eski", "test_k1", 0.1, "AssertionError: ['identity.inputs_sha256']"),
        ("tests.test_baska", "test_k2", 0.1, "assert ['identity.inputs_sha256'] == []"),
        ("tests.test_baska", "test_bilinmeyen", 0.1, "assert 1 == 2")])]))
    hat = ts.birlesmeler("taban", "kosu", kok)
    sahip = {c["uyeler"][0].dugum: [d for _, d, _ in ts.sahip_bul(c, hat, "taban", "kosu", kok)]
             for c in kumeler}
    assert sahip == {"test_sabit": ["v310/isil"], "test_k1": ["v310/kunye"], "test_bilinmeyen": []}
    onarim = {c["uyeler"][0].dugum: [h["konu"] for h in ts.sonradan_dokunan(
        c, ts.birlesmeler("kosu", "ana", kok))] for c in kumeler}
    assert onarim["test_sabit"] == ["onarım"] and onarim["test_k1"] == []


def test_kume_tek_komutla_yalniz_kendi_testlerini_kosar(tmp_path):
    kok = tmp_path / "depo"
    (kok / "tools").mkdir(parents=True)
    (kok / "tests").mkdir()
    for ad in ("on_kapi_liste.py", "test_sureleri.py"):
        (kok / "tools" / ad).write_text((DEPO / "tools" / ad).read_text(encoding="utf-8"), encoding="utf-8")
    (kok / "tests" / "test_p.py").write_text(
        "import pytest\n@pytest.mark.parametrize('p', ['a', 'b c'])\ndef test_p(p): assert p == 'a'\n"
        "def test_diger(): assert 0\n")
    veri = {"kumeler": [{"no": 1, "testler": [{"dosya": "tests/test_p.py", "dugum": "test_p[b c]"}]},
                        {"no": 2, "testler": [{"dosya": "tests/test_p.py", "dugum": "test_p[a]"}]}]}
    (tmp_path / "k.json").write_text(json.dumps(veri), encoding="utf-8")
    kosu = [subprocess.run([sys.executable, "tools/test_sureleri.py", "kos", "--kumeler",
                            str(tmp_path / "k.json"), "--kume", n], cwd=kok, capture_output=True,
                           text=True, timeout=120) for n in ("1", "2")]
    assert [k.returncode for k in kosu] == [1, 0], kosu[0].stdout + kosu[1].stdout
    assert "1 failed, 2 deselected" in kosu[0].stdout and "1 passed, 2 deselected" in kosu[1].stdout


# ---------------------------------------------------------------------------
# Test raporu aracı: sıra bağımlılığı, süre, plan, atlama bütçesi
# ---------------------------------------------------------------------------

def _sahte_kosucu(bozanlar, gercek=(), kosular=None):
    """Süreç açmayan koşucu: hedef, ``bozanlar[hedef]`` önce koştuysa kızarır."""
    def kos(dugumler):
        if kosular is not None:
            kosular.append(list(dugumler))
        h = dugumler[-1]
        kir = h in gercek or (h in bozanlar and set(bozanlar[h]) <= set(dugumler[:-1]))
        return dict({d: "gecti" for d in dugumler}, **{h: "kirmizi" if kir else "gecti"})
    return kos


def test_sira_bagimli_test_gercek_kirmizidan_ayrilir_bozani_bulunur():
    sirali = ["tests/test_%02d.py::test_%d" % (i, j) for i in range(40) for j in range(3)]
    h, g, y, c = (sirali[100], sirali[50], sirali[70], sirali[110])
    kosular = []
    s = ts.sira_bagimliligi(sirali, [h, g, y, c], _sahte_kosucu(
        {h: [sirali[16]], c: [sirali[3], sirali[90]]}, gercek=[g], kosular=kosular))
    assert s[h] == ("sira", [sirali[16]])
    assert s[g] == ("gercek", []) and s[y] == ("gorulmedi", [])
    # İki dosyanın BİRLİKTE bozduğu test: tek suçlu uydurulmaz, ikisi de kümede kalır.
    hukum, kume = s[c]
    assert hukum == "sira" and {"tests/test_01.py", "tests/test_30.py"} <= set(kume)
    assert len(kosular) < 45                      # 100 önceki test tek tek denenmez


def _arac_deposu(tmp_path, dosyalar):
    kok = tmp_path / "depo"
    (kok / "tools").mkdir(parents=True)
    (kok / "tests").mkdir()
    for ad in ("on_kapi_liste.py", "test_sureleri.py"):
        (kok / "tools" / ad).write_text((DEPO / "tools" / ad).read_text(encoding="utf-8"), encoding="utf-8")
    for ad, metin in dosyalar.items():
        (kok / "tests" / ad).write_text(metin, encoding="utf-8")
    return kok


def test_sira_kipi_gercek_surecte_bozan_testi_adiyla_yazar(tmp_path):
    kok = _arac_deposu(tmp_path, {
        "test_a.py": "def test_temiz(): pass\n",
        "test_b.py": "import os\ndef test_masum(): pass\ndef test_bozan(): os.environ['HRMA_KIR'] = '1'\n",
        "test_c.py": "import os\ndef test_kirli(): assert 'HRMA_KIR' not in os.environ\n"
                     "def test_hep_kirmizi(): assert 0\n"})
    rapor = tmp_path / "parca.xml"
    ortam = {k: v for k, v in dict(__import__("os").environ, PYTHONDONTWRITEBYTECODE="1").items()
             if k not in ("HRMA_KIR", "PYTEST_ADDOPTS", "PYTEST_PLUGINS")}
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests",
                    "--junitxml", str(rapor)], cwd=kok, capture_output=True, timeout=120, env=ortam)
    r = subprocess.run([sys.executable, "tools/test_sureleri.py", "sira", str(rapor)], cwd=kok,
                       capture_output=True, text=True, timeout=300, env=ortam)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "SIRA BAĞIMLI     tests/test_c.py::test_kirli" in r.stdout
    assert "bozan: tests/test_b.py::test_bozan" in r.stdout
    assert "GERÇEK KIRMIZI   tests/test_c.py::test_hep_kirmizi" in r.stdout


def test_sureler_kosularin_medyani_parametre_ayri_yazilir(tmp_path):
    kosu = [ts.oku([_junit(tmp_path / ("k%d.xml" % i), [
        ("tests.test_a", "test_agir[x]", s, None), ("tests.test_a", "test_agir[y]", 9.0, None),
        ("tests.test_a.TestT", "test_hafif", 0.01, None)])]) for i, s in enumerate((1.0, 5.0, 3.0))]
    sure = ts.test_sureleri(kosu)
    assert sure[("tests/test_a.py", "test_agir[x]")] == 3.0
    kayit = ts.sure_kaydi(sure, ["k"], None)["dosyalar"]["tests/test_a.py"]
    assert kayit == {"TestT::test_hafif": 0.01, "test_agir": {"x": 3.0, "y": 9.0}}


def test_plan_en_agir_dosyayi_bolmez_olculmeyeni_sifir_saymaz():
    ci = {("t/a.py", "t"): 100.0, ("t/b.py", "t"): 60.0, ("t/c.py", "t"): 50.0}
    # Yerel ölçüm CI'da da varsa kullanılmaz (duraklama tek testi kat kat uzatır).
    yuk, dayanak = ts.dosya_yukleri(ci, {("t/a.py", "t"): 900.0, ("t/ui.py", "t"): 40.0}, 0.5,
                                    {"t/a.py": 1, "t/yeni.py": 2, "t/veri.py": 0})
    assert dict(yuk) == {"t/a.py": 50.0, "t/b.py": 30.0, "t/c.py": 25.0, "t/ui.py": 40.0,
                         "t/yeni.py": 2 * 145.0 / 4}
    assert (dayanak["t/ui.py"], dayanak["t/yeni.py"]) == ("yerel", "ortalama")
    # CI'da atlanıp yerelde koşacak tarayıcı testi: ölçülmüş eşlerinin ortalaması.
    yuk, _ = ts.dosya_yukleri(ci, {("t/ui.py", "olculu"): 30.0}, 0.5,
                              atlanan=[("t/ui.py", "olculu"), ("t/ui.py", "olcusuz")])
    assert yuk["t/ui.py"] == 60.0
    p = sorted(ts.parcala({"a": 70.0, "b": 30.0, "c": 25.0}, 2), reverse=True)
    assert [x[0] for x in p] == [70.0, 55.0] and p[0][1] == ["a"]
    with pytest.raises(ts.RaporHatasi, match="ortak test az"):
        ts.katsayi(ci, ci)


def test_atlama_butcesi_tek_komutla_ci_raporundan_olculur(tmp_path, capsys):
    """Sayı CI kapısıyla aynı kuraldan gelir; modül düzeyi atlamada bütçe yazılmaz."""
    def rapor(modul):
        (tmp_path / "pytest-report").mkdir(exist_ok=True)
        (tmp_path / "pytest-report" / "pytest-report.xml").write_text(
            '<testsuites><testsuite name="pytest" tests="3" failures="0" errors="0" skipped="2">'
            '<testcase classname="tests.test_a" name="test_1" time="1"/>'
            '<testcase classname="tests.test_a" name="test_2" time="0"><skipped type="pytest.skip" message="ccx yok"/></testcase>'
            '<testcase classname="tests.test_b" name="test_x" time="0"><skipped type="pytest.xfail" message="x"/></testcase>'
            + ('<testcase classname="" name="tests.test_c" time="0"><skipped message="collection skipped">'
               "('tests/test_c.py', 3, 'Skipped: gmsh yok')</skipped></testcase>" if modul else "")
            + "</testsuite></testsuites>", encoding="utf-8")
        cikis = ts.main(["butce", str(tmp_path)])
        return cikis, capsys.readouterr().out
    cikis, yazi = rapor(False)
    assert cikis == 1 and "ATLAMA_BUTCESI = 1\n" in yazi and "tests/test_a.py — ccx yok" in yazi
    # xfail koşmuş testtir: atlanan sayılmaz, süresi ölçümdür.
    durum = {k.dugum: k.durum for k in ts.junit_oku(tmp_path / "pytest-report" / "pytest-report.xml")}
    assert durum == {"test_1": "gecti", "test_2": "atlandi", "test_x": "gecti"}
    cikis, yazi = rapor(True)
    assert cikis == 1 and "BÜTÇE YAZILMAZ" in yazi and "ATLAMA_BUTCESI =" not in yazi


# ---------------------------------------------------------------------------
# Ön kapı — süreye sığan seçim
# ---------------------------------------------------------------------------

ORAN = {k: (v,) * 6 for k, v in {"H": 0.03, "S": 0.01, "K": 0.005, "T": 0.001, "-": 0.0001}.items()}


def test_sureye_sigan_secim_degerli_ve_ucuzu_once_alir_siniri_asmaz():
    islevler = [("a.py", "test_h", "H", {"": 5.0}, set()), ("a.py", "test_t", "T", {"": 5.0}, set()),
                ("b.py", "test_ucuz", "-", {"": 0.0}, set()), ("b.py", "test_dev", "H", {"": 500.0}, set())]
    secilen, sure = ok.butceye_sec(islevler, 6.0, ORAN)
    assert secilen == [("a.py", "test_h"), ("b.py", "test_ucuz")]
    assert 5.0 < sure <= 6.0                     # 0 sn'lik testin de pytest yükü var


def test_agir_parametreli_test_temsilcisiyle_kosar():
    agir = [("a.py", "test_p", "T", {"x": 3.0, "y": 2.0, "z": 9.0}, set())]
    assert ok.butceye_sec(agir, 4.0, ORAN)[0] == [("a.py", "test_p[y]")]
    # Geçmişte kızarmış parametre en ucuz olmasa da temsilcidir.
    assert ok.butceye_sec(agir, 4.0, ORAN, onde={("a.py", "test_p[x]")})[0] == [("a.py", "test_p[x]")]
    assert len(ok.butceye_sec(agir, 20.0, ORAN)[0]) == 3
    # Hafif işlev bölünmez: bütün parametreleri birlikte seçilir.
    assert ok.butceye_sec([("a.py", "test_p", "T", {"x": 0.1, "y": 0.1}, set())], 4.0, ORAN)[0] == [
        ("a.py", "test_p")]


def test_ortak_fiksturun_bedeli_secilen_ilk_kullanicidan_sorulur():
    """junit 60 sn'lik modül fikstürünü ilk teste yazar; ötekiler 0 sn görünür."""
    islevler = [("a.py", "test_ilk", "T", {"": 60.0}, {7}), ("a.py", "test_sonra", "T", {"": 0.0}, {7}),
                ("b.py", "test_bagsiz", "T", {"": 0.0}, set())]
    assert ok.butceye_sec(islevler, 30.0, ORAN)[0] == [("b.py", "test_bagsiz")]
    secilen, sure = ok.butceye_sec(islevler, 61.0, ORAN)
    assert len(secilen) == 3 and 60.0 <= sure < 60.3      # bedel bir kez ödenir
    # Değerli hafif test önce seçilip bedeli öderse taşıyıcı ikinci kez ödemez.
    islevler[1] = ("a.py", "test_sonra", "H", {"": 0.0}, {7})
    assert len(ok.butceye_sec(islevler, 61.0, ORAN)[0]) == 3


def test_ortak_kaynak_kullananlar_kaynaktan_bulunur():
    bulunan = ok.paylasilan_tohumlar(
        "import pytest\nfrom functools import lru_cache\n_ONBELLEK = {}\nBOS_DEGIL = {'a': 1}\n"
        "@pytest.fixture(scope='module')\ndef motor(): return 1\n"
        "@pytest.fixture\ndef taze(): return 1\n"
        "@lru_cache(None)\ndef coz(): return 1\n"
        "def yardimci(): return _ONBELLEK.setdefault('x', 2)\n"
        "def test_a(motor): assert motor\ndef test_b(): assert coz()\ndef test_c(): assert yardimci()\n"
        "def test_d(taze): assert taze\ndef test_e(): assert BOS_DEGIL\n")
    assert sorted(bulunan) == ["test_a", "test_b", "test_c"]


def test_dogrudan_tuketici_ithal_eden_ve_adiyla_anandir(tmp_path):
    (tmp_path / "tests").mkdir()
    for ad, metin in {"ithal": "from hrma.analysis import isil\n", "tam": "import hrma.analysis.isil as x\n",
                      "anan": "YOL = 'static/js/panel.js'\n", "benzer": "Y = 'yan_panel.js'\nimport hrma.isil\n",
                      "ilgisiz": "import os\n"}.items():
        (tmp_path / "tests" / ("test_%s.py" % ad)).write_text(metin)
    assert ok.dogrudan_tuketiciler(["hrma/analysis/isil.py", "hrma/static/js/panel.js"], tmp_path) == {
        "tests/test_ithal.py", "tests/test_tam.py", "tests/test_anan.py"}
    # Yalnız test dosyası değiştiyse tüketici yoktur (dosyanın kendisi K sınıfıdır).
    assert ok.dogrudan_tuketiciler(["tests/test_ithal.py"], tmp_path) == set()


def test_sureli_liste_kayitsiz_testi_sifir_saymaz_degerliyi_one_alir(tmp_path):
    kok = tmp_path
    (kok / "tests").mkdir()
    (kok / "tools").mkdir()
    (kok / "tests" / "test_t.py").write_text(TARAYAN)
    (kok / "tests" / "test_gecmis.py").write_text("def test_kizarmisti(): pass\n")
    (kok / "tests" / "test_z.py").write_text("def test_olculu(): pass\ndef test_yeni(): pass\n")
    kayit = {"kirmizi_dosyalar": {"tests/test_gecmis.py": {"testler": ["test_kizarmisti"], "kosular": [1]}}}
    sure = {"dosyalar": {"tests/test_z.py": {"test_olculu": 40.0}, "tests/test_gecmis.py": {"test_kizarmisti": 1.0},
                         "tests/test_t.py": {"test_depoyu_tarar": 1.0}}}
    liste, o = ok.sureli_liste(kayit, sure, [], 60.0, kok)
    assert liste[0][:2] == ("tests/test_gecmis.py", ["test_kizarmisti"])
    # 40 + 40 (ölçülmemiş test dosyasının ortalamasını alır) 60'a sığmaz: biri kalır.
    assert sum(len(l) for d, l, _, _ in liste if d == "tests/test_z.py") <= 1
    assert o["suresiz"] == o["islev"] - 3
    # CI'da atlanan test CI'ı kızartamaz: süre bol olsa da alınmaz, sayısı yazılır.
    liste, o = ok.sureli_liste(kayit, dict(sure, atlanan={"tests/test_z.py": ["test_yeni"]}), [], 1e4, kok)
    assert {d: l for d, l, _, _ in liste}["tests/test_z.py"] == ["test_olculu"] and o["elenen"] == 1
    with pytest.raises(ok.OnKapiHatasi, match="eksik"):
        ok.sureli_liste({"kirmizi_dosyalar": {}}, sure, [], 60.0, kok)


def test_ci_kaydina_junit_kosusu_eklenir_ayni_kosu_iki_kez_sayilmaz(tmp_path):
    eski = {"bicim": ok.KAYIT_BICIMI, "dusen_kosular": [{"kosu": 1}], "kirmizi_dosyalar": {
        "tests/test_b.py": {"testler": {"test_alan[thrust]": [1]}, "kosular": [1]}}}
    kayitlar = ts.oku([_junit(tmp_path / "a.xml", KIRMIZILAR)])
    yeni = ok.ci_ekle(eski, {2: kayitlar})
    assert yeni == ok.ci_ekle(yeni, {2: kayitlar, 1: kayitlar})
    assert yeni["kirmizi_dosyalar"]["tests/test_b.py"]["testler"] == {"test_alan[thrust]": [1, 2]}
    assert "TestX.test_bit_ayni" in yeni["kirmizi_dosyalar"]["tests/test_a.py"]["testler"]
    assert eski["kirmizi_dosyalar"].keys() == {"tests/test_b.py"}


@pytest.mark.parametrize("govde,cikis,soz", [
    # 60 sn (en düşük sınır) yerine vekil süre: ilk test sınırı aşar, ikincisi koşmaz.
    ("import time\ndef test_x(): time.sleep(1.2)\ndef test_y(): assert 0\n", 3, "ÖN KAPI YARIM"),
    ("import time\ndef test_x(): time.sleep(1.2); assert 0\ndef test_y(): pass\n", 1, "ÖN KAPI KAPALI"),
    ("def test_x(): pass\ndef test_y(): pass\n", 0, "ÖN KAPI AÇIK"),
], ids=["yarim", "yarimda_kirmizi", "bitti"])
def test_sure_dolunca_kapi_yesil_demez(tmp_path, govde, cikis, soz):
    r = _sahte_on_kapi(tmp_path, liste="tests/test_x.py", pytest_govde=govde,
                       betik=lambda m: m.replace("&& KALAN=60", "&& KALAN=1"), DK="0.01")
    assert (r.returncode, soz in r.stdout) == (cikis, True), r.stdout + r.stderr
    assert ("1/2 seçilen test koştu" in r.stdout) == (cikis != 0)


def test_ci_in_test_oncesi_denetimleri_is_akisindan_okunur():
    """Elle ikinci liste tutulmaz; bugünkü iki denetim bulunur, dosya yazan alınmaz."""
    bugun = ok.on_adimlar((DEPO / ok.IS_AKISI).read_text(encoding="utf-8"))
    assert {"tools/iddia_lint.py --check", "tools/node_kapisi_sayimi.py --liste"} <= set(bugun)
    assert not any("--json" in k for k in bugun)
    akis = ("jobs:\n  pytest:\n    steps:\n      - name: A\n        run: |\n"
            "          python tools/a.py --check\n          # python tools/yorum.py\n"
            "          python tools/a.py --debt | tail -1\n"
            "      - name: Test paketi\n        run: python tools/sonra.py\n")
    assert ok.on_adimlar(akis) == ["tools/a.py --check"]
    with pytest.raises(ok.OnKapiHatasi):
        ok.on_adimlar(akis.replace("tools/a.py", "a.py"))


def test_baska_dosyadaki_ortak_kaynagin_bedeli_de_sorulur(tmp_path):
    """conftest'in oturum fikstürü ve başka modülün önbelleği: süresi başka dosyada görünür."""
    (tmp_path / "tests" / "cfd").mkdir(parents=True)
    for ad, metin in {
            "cfd/conftest.py": "import pytest\n@pytest.fixture(scope='session')\ndef cozum(): return 1\n",
            "test_motor.py": "from functools import lru_cache\n@lru_cache\ndef _coz(): return 1\n"
                             "def motor(): return _coz()\ndef test_m(): assert motor()\n",
            "cfd/test_a.py": "def test_a(cozum): assert cozum\ndef test_bagsiz(): pass\n",
            "test_b.py": "from tests.test_motor import motor\ndef test_b(): assert motor()\n"}.items():
        (tmp_path / "tests" / ad).write_text(metin)
    y = ok.ortak_yardimcilar(tmp_path)
    assert y["tests/cfd"] == {"cozum"} and y["tests.test_motor"] == {"_coz", "motor"}
    a = ok.paylasilan_tohumlar((tmp_path / "tests/cfd/test_a.py").read_text(), "tests/cfd/test_a.py", y)
    b = ok.paylasilan_tohumlar((tmp_path / "tests/test_b.py").read_text(), "tests/test_b.py", y)
    assert (a, b) == ({"test_a": {"tests/cfd:cozum"}}, {"test_b": {"tests.test_motor:motor"}})
    # Kaynağı ilk kullanan başka dosyadaki 40 sn'lik testtir; bu dosyanınki 0 sn görünür.
    islevler = [("x.py", "test_ilk", "T", {"": 40.0}, {"m:motor"}), ("y.py", "test_b", "T", {"": 0.0}, {"m:motor"}),
                ("z.py", "test_bagsiz", "T", {"": 0.0}, set())]
    assert ok.butceye_sec(islevler, 30.0, ORAN)[0] == [("z.py", "test_bagsiz")]


def test_kirmizi_testin_suresi_sure_sayilmaz(tmp_path):
    """Derlenemeyen testin 0 sn'si ölçüm değildir; bir koşuda yeşilse o koşu konuşur."""
    kosu = [ts.oku([_junit(tmp_path / ("k%d.xml" % i), [
        ("tests.test_a", "test_x", s, ileti), ("tests.test_a", "test_y", 0.0, "derleme düştü"),
        ("tests.test_a", "test_z", 1.0, None)])]) for i, (s, ileti) in enumerate(((0.0, "derleme düştü"), (7.0, None)))]
    assert ts.test_sureleri(kosu) == {("tests/test_a.py", "test_x"): 7.0, ("tests/test_a.py", "test_z"): 1.0}


def test_cpp_derlemesi_isteyen_dosya_on_kapiya_alinmaz():
    """Küme CI'ın C++ işlerinin kümesidir; elle liste tutulmaz."""
    from tools import cfd_native_platform_olcum as p
    native = ok.native_dosyalari()
    assert native == p.yerel_test_dosyalari() and "tests/liquid_native/test_liquid_yapi.py" in native
    assert "tests/test_v310_on_kapi.py" not in native


def test_sinif_oranlari_geriye_donuk_olcumun_kendisidir():
    """Koddaki oran elle yazılmış sayı değildir: kanıt dizinindeki ölçümle aynıdır."""
    from tests.support.kanit import kanit_gerekli
    yol = kanit_gerekli("docs/scofield/raw/OH/V310/on-kapi/geriye_donuk.json")
    olcum = json.loads((DEPO / yol).read_text(encoding="utf-8"))
    assert {k: tuple(v) for k, v in olcum["SINIF_ORANI"].items()} == ok.SINIF_ORANI
    assert (olcum["kosu"], olcum["islev_kosu"]) == (17, 327769)


def test_seyrek_agacta_kapi_hukum_vermez(tmp_path):
    """docs/ çıkarılmamış ağaçta kanıt isteyen testler toplanamaz: açık da kapalı da denmez."""
    def seyrek(kok):
        _git(kok, "init", "-q")
        _git(kok, "config", "core.sparseCheckout", "true")
    r = _sahte_on_kapi(tmp_path, liste="tests/test_x.py", hazirla=seyrek)
    assert r.returncode == 2 and "seyrek" in r.stdout and "1/4" not in r.stdout, r.stdout
    r = _sahte_on_kapi(tmp_path / "ikinci", liste="tests/test_x.py", hazirla=seyrek, SEYREK="1")
    assert r.returncode == 0 and "ÖN KAPI AÇIK" in r.stdout, r.stdout + r.stderr


def test_toplanamayan_dosya_otekileri_durdurmaz_ama_kirmizidir(tmp_path):
    r = _sahte_on_kapi(tmp_path, liste="tests/test_x.py\ntests/test_bozuk.py",
                       hazirla=lambda kok: (kok / "tests" / "test_bozuk.py").write_text("import yok_boyle_modul\n"))
    assert r.returncode == 1 and "1 düşen" in r.stdout and "2 test" in r.stdout, r.stdout + r.stderr


def test_agactan_kalkmis_parametre_kapiyi_durdurmaz_islev_dusmez(tmp_path):
    """Parametre adı dosya adı olabilir ve silinir; işlevin adı değiştiyse hüküm yine verilmez."""
    govde = ("import pytest\n@pytest.mark.parametrize('p', ['a', 'b'])\ndef test_x(p): assert p != 'b'\n"
             "@pytest.mark.parametrize('p', ['c', 'd'])\ndef test_y(p): assert p != 'd'\n")
    r = _sahte_on_kapi(tmp_path / "1", pytest_govde=govde,
                       liste="tests/test_x.py::test_x[a]\ntests/test_x.py::test_x[silindi]")
    assert r.returncode == 0 and "1 test, 0 düşen" in r.stdout, r.stdout + r.stderr
    r = _sahte_on_kapi(tmp_path / "2", pytest_govde=govde, liste="tests/test_x.py::test_y[silindi]")
    assert r.returncode == 1 and "2 test, 1 düşen" in r.stdout, r.stdout + r.stderr
    r = _sahte_on_kapi(tmp_path / "3", pytest_govde=govde, liste="tests/test_x.py::test_z[a]")
    assert r.returncode == 1 and "test toplanmadı: tests/test_x.py::test_z[a]" in r.stdout, r.stdout


def test_pytestin_toplamadigi_sinif_listeye_girmez():
    """Betik olarak da koşan ``SolidRocketValidationTest`` gibi bir sınıfın
    yöntemi listeye girince kapı "toplanmadı" deyip hiç test koşmuyordu."""
    kaynak = ("import unittest\n"
              "class MotorValidationTest:\n    def test_a(self): pass\n"
              "class TestMotor:\n    def test_b(self): pass\n"
              "class Motor(unittest.TestCase):\n    def test_c(self): pass\n"
              "def test_d(): pass\n")
    assert ok._tanimli_testler(kaynak) == {"TestMotor::test_b", "Motor::test_c", "test_d"}
