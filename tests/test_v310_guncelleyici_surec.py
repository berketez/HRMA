"""3.1.0 YAYIN-ARAÇLARI kalem 1 — güncelleyici yalnız paketin KENDİ süreçlerini kapatır.

Olay (20 Kas 2026, 3.0.6 → 3.0.7 gerçek güncellemesi): argümanında
``/Applications/HRMA.app/Contents/Info.plist`` geçen ilgisiz bir kabuk,
kapanış adımında SIGTERM aldı. ``bundle_pids`` tam komut satırının HERHANGİ
bir yerinde paket yolunu arıyordu.

Kural: süreç, YÜRÜTÜLEN dosyası paketteyse seçilir. macOS'ta ``ps -o comm=``
bunun için yetmez — argv[0]'ı basar (ölçüldü, kanıt dizini): argv[0]'ı
değiştirilmiş ya da göreli yolla açılmış paket süreci kaçar, argv[0]'ı paket
yolu gibi görünen yabancı süreç yakalanır. Gerçek yol ``lsof -d txt``nin ilk
satırıdır (``proc_pidpath`` ile 695/695 aynı ölçüldü).

Süreçlerin hepsi bu testin geçici dizinindeki sahte pakette başlatılır;
kullanıcının süreçlerine dokunulmaz, yalnız kendi PID'lerimiz kapatılır.
"""

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hrma.utils import self_install as si

DEPO = Path(__file__).resolve().parents[1]
YALNIZ_MAC = pytest.mark.skipif(sys.platform != "darwin",
                                reason="macOS güncelleyici betiği (ps/lsof)")

#: Finder'dan açılan uygulamanın ortamı: LANG/LC_* YOK.
FINDER_ORTAMI = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}


def _islevler(*adlar):
    betik = si.build_mac_helper()
    parca = [re.search(r"^UID_SELF=.*$", betik, re.M).group(0)]
    for ad in adlar:
        parca.append(re.search(r"^%s\(\) \{\n.*?^\}\n" % ad, betik,
                               re.M | re.S).group(0))
    return "\n".join(parca)


def _bash(govde, hedef, **ek):
    return subprocess.run(["/bin/bash", "-c", govde],
                          env=dict(FINDER_ORTAMI, TARGET=str(hedef), **ek),
                          capture_output=True, text=True, timeout=60)


def _secilen(hedef, **ek):
    r = _bash(_islevler("bundle_pids") + "\nbundle_pids", hedef, **ek)
    assert r.returncode == 0, r.stderr
    return {int(p) for p in r.stdout.split()}


@pytest.fixture
def surecler(tmp_path):
    """(hedef paket, {ad: Popen} paketten çalışan, {ad: Popen} ilgisiz)."""
    hedef = tmp_path / "Uygulamalar Dizini" / "HRMA.app"
    makos = hedef / "Contents" / "MacOS"
    pybin = hedef / "Contents" / "Resources" / "python" / "bin"
    makos.mkdir(parents=True)
    pybin.mkdir(parents=True)
    # Paket gibi: yorumlayıcının kendisi paketin İÇİNDE durur. (/bin/sleep
    # kopyası olmaz: macOS, yerinden taşınan sistem ikilisini öldürüyor.)
    yorumlayici = os.path.realpath(sys.executable)
    shutil.copy(yorumlayici, makos / "HRMA")
    shutil.copy(yorumlayici, pybin / "python3.12")
    (pybin / "python3").symlink_to("python3.12")
    kabuk = hedef / "Contents" / "Resources" / "hrma_baslat.sh"
    kabuk.write_text("#!/bin/bash\nwhile :; do read -r -t 1 x </dev/zero; done\n")
    kabuk.chmod(0o755)
    (makos / "hrma_baslat.sh").symlink_to("../Resources/hrma_baslat.sh")
    plist = hedef / "Contents" / "Info.plist"
    plist.write_text("<plist/>\n")
    komsu = tmp_path / "Uygulamalar Dizini" / "HRMA.app.yedek" / "Contents" / "MacOS"
    komsu.mkdir(parents=True)
    shutil.copy(yorumlayici, komsu / "HRMA")
    turkce = tmp_path / "Şükrü Işık" / "HRMA.app" / "Contents" / "MacOS"
    turkce.mkdir(parents=True)
    shutil.copy(yorumlayici, turkce / "HRMA")

    uyu = ["-S", "-c", "import time; time.sleep(60)"]
    ortam = dict(os.environ, PYTHONHOME=sys.base_prefix)

    def ac(arg, **k):
        return subprocess.Popen(arg, env=ortam, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, **k)

    paket, ilgisiz = {}, {}
    try:
        paket["mutlak yol"] = ac([str(makos / "HRMA"), *uyu])
        paket["paket python'u (sembolik bağ)"] = ac([str(pybin / "python3"), *uyu])
        paket["göreli yol"] = ac(["./MacOS/HRMA", *uyu], cwd=hedef / "Contents")
        paket["değiştirilmiş argv[0]"] = ac(["HRMA", *uyu],
                                           executable=str(makos / "HRMA"))
        paket["açılış kabuğu"] = ac([str(makos / "hrma_baslat.sh")])
        ilgisiz["izleyen tail (düzenleyici gibi)"] = ac(["/usr/bin/tail", "-f", str(plist)])
        ilgisiz["bekleyici kabuk (20 Kas olayı)"] = ac(
            ["/bin/bash", "-c", "while :; do read -r -t 1 x </dev/zero; done; : %s" % plist])
        ilgisiz["paket dışı python"] = ac(
            [sys.executable, "-c", "import time; time.sleep(60)", str(plist)])
        ilgisiz["argv[0]'ı paket yolu olan yabancı"] = ac(
            [str(makos / "HRMA"), "60"], executable="/bin/sleep")
        ilgisiz["Türkçe yoldaki öteki kopya"] = ac([str(turkce / "HRMA"), *uyu])
        ilgisiz["komşu paket"] = ac([str(komsu / "HRMA"), *uyu])
        time.sleep(0.8)
        for ad, p in {**paket, **ilgisiz}.items():
            assert p.poll() is None, "düzenek: %s kendiliğinden bitti" % ad
        yield hedef, paket, ilgisiz
    finally:
        for p in [*paket.values(), *ilgisiz.values()]:
            p.kill()
            p.wait()


def _adlar(secilen, grup):
    return {ad for ad, p in grup.items() if p.pid in secilen}


@YALNIZ_MAC
def test_yalniz_yurutulebiliri_pakette_olan_surec_secilir_ve_kapatilir(surecler, tmp_path):
    hedef, paket, ilgisiz = surecler
    secilen = _secilen(hedef)
    assert _adlar(secilen, ilgisiz) == set(), "ilgisiz süreç seçildi"
    assert _adlar(secilen, paket) == set(paket), "paketin kendi süreci kaçtı"
    assert len(secilen) == len(paket), "beklenmeyen PID: %s" % secilen

    # Türkçe karakterli yol, LANG'sız Finder ortamı: yalnız o kopyanın süreci.
    turkce = hedef.parent.parent / "Şükrü Işık" / "HRMA.app"
    assert _secilen(turkce) == {ilgisiz["Türkçe yoldaki öteki kopya"].pid}

    # Dosya sistemi harf duyarsızsa kullanıcının yazdığı biçim de aynı pakettir.
    farkli = hedef.with_name("hrma.APP")
    if farkli.exists():
        assert _adlar(_secilen(farkli), paket) == set(paket)

    # lsof yanıt vermezse argv[0] ÖNEKİNE düşülür; argümana ASLA bakılmaz.
    golge = tmp_path / "golge"
    golge.mkdir()
    (golge / "lsof").write_text("#!/bin/bash\nexit 1\n")
    (golge / "lsof").chmod(0o755)
    yedek = _secilen(hedef, PATH="%s:%s" % (golge, FINDER_ORTAMI["PATH"]))
    assert "mutlak yol" in _adlar(yedek, paket)
    assert _adlar(yedek, ilgisiz) <= {"argv[0]'ı paket yolu olan yabancı"}

    # Kapanış adımı: gerçek SIGTERM. Ölmüş çocuk zombi kalmasın diye toplanır.
    govde = (_islevler("bundle_pids", "close_bundle_processes")
             + "\nCLOSE_WAIT_S=1; TERM_WAIT_S=15; close_bundle_processes")
    k = subprocess.Popen(["/bin/bash", "-c", govde],
                         env=dict(FINDER_ORTAMI, TARGET=str(hedef)),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    bitis = time.time() + 40
    while k.poll() is None and time.time() < bitis:
        for p in [*paket.values(), *ilgisiz.values()]:
            p.poll()
        time.sleep(0.1)
    cikti = k.communicate(timeout=5)[0]
    assert k.returncode == 0, cikti
    assert "closed after SIGTERM" in cikti
    assert {ad for ad, p in paket.items() if p.poll() is None} == set()
    assert {ad for ad, p in ilgisiz.items() if p.poll() is not None} == set(), \
        "ilgisiz süreç kapatıldı:\n" + cikti


def test_betik_gecerli_ve_ekran_dili_ortami_acik():
    """Finder ortamında LANG yoktur; ``ps``/``lsof`` ASCII dışı yolu kaçışlı
    basar ve karşılaştırma hiç tutmaz. Yol okuyan her çağrı yereli açık verir."""
    betik = si.build_mac_helper()
    r = subprocess.run(["bash", "-n"], input=betik, text=True,
                       capture_output=True, timeout=30)
    assert r.returncode == 0, r.stderr
    kod = [s for s in betik.splitlines() if not s.lstrip().startswith("#")]
    okuyan = [s for s in kod if re.search(r"\bps -(x|p \"\$PID\")|\blsof ", s)]
    assert len(okuyan) >= 4, okuyan
    assert [s for s in okuyan if "LC_ALL=en_US.UTF-8" not in s] == []


def test_windows_kurucusu_da_yurutulebilir_yola_bakar():
    """Windows'ta kapatmayı NSIS yapar: ölçüt ``ExecutablePath`` (komut satırı değil)."""
    nsi = (DEPO / "packaging" / "hrma.nsi").read_text(encoding="utf-8")
    kapatan = [s for s in nsi.splitlines()
               if "Stop-Process" in s and not s.lstrip().startswith(";")]
    assert kapatan
    for s in kapatan:
        assert "ExecutablePath -like '$INSTDIR\\*'" in s
        assert "CommandLine" not in s


# ---------------------------------------------------------------------------
# A22 — kurulum dosyası açılmadan hemen önce yeniden ölçülür (G-5)
# ---------------------------------------------------------------------------

def _ozet(yol):
    import hashlib
    return hashlib.sha256(Path(yol).read_bytes()).hexdigest()


@YALNIZ_MAC
def test_e2e_ozeti_tutan_paket_kurulur(tmp_path):
    from tests.test_v306_guncelleme_kilidi import senaryo
    g = senaryo(str(tmp_path), lambda dmg: si.build_mac_helper(expected_sha256=_ozet(dmg)))
    assert g["rc"] == 0 and g["hedef_surum"] == "2.0.0", g["log"]
    assert "package sha256 verified: %s" % _ozet(g["dmg"]) in g["log"]


@YALNIZ_MAC
def test_e2e_indirildikten_sonra_degisen_paket_acilmaz_eski_surum_acilir(tmp_path):
    """İndirme bitti, denetim geçti; sonra İndirilenler'deki dosya değişti."""
    from tests.test_v306_guncelleme_kilidi import senaryo

    def betik(dmg):
        beklenen = _ozet(dmg)
        with open(dmg, "ab") as f:
            f.write(b"x")
        return si.build_mac_helper("tr", expected_sha256=beklenen)

    g = senaryo(str(tmp_path), betik)
    assert g["rc"] == 1 and g["hedef_surum"] == "1.0.0", g["log"]
    assert "REFUSED: sha256 is" in g["log"] and "mounted:" not in g["log"]
    assert str(g["dmg"]) not in g["open"], "değişmiş kurulum dosyası açıldı"
    assert "open %s" % g["duzenek"].hedef in g["open"], "önceki sürüm yeniden açılmadı"
    assert g["kilit_var"] is False and g["yaninda"] == []
    durum = (tmp_path / "updater" / si.UPDATE_STATUS_NAME).read_text(encoding="utf-8")
    assert "\nresult=failed\nerror=package_changed\n" in durum
    assert si.UPDATE_TEXTS["tr"]["notify.changed"] in g["osascript"]


def test_windows_betigi_ozeti_kurucudan_once_olcer():
    """Metin bekçisi: Windows makinesi yok, betik burada ÇALIŞTIRILMADI."""
    ozet = "ab" * 32
    betik = si.build_win_helper(7, r"C:\Users\x\Downloads\HRMA-Setup.exe",
                                r"C:\HRMA", expected_sha256=ozet).replace("\r\n", "\n")
    olcum = betik.index('certutil -hashfile "C:\\Users\\x\\Downloads\\HRMA-Setup.exe" SHA256')
    kurucu = betik.index('"C:\\Users\\x\\Downloads\\HRMA-Setup.exe" /S /D=C:\\HRMA')
    ret = betik[olcum:betik.index(":hrma_install\n")]
    assert olcum < kurucu and '/c:"%s"' % ozet in ret
    assert "HRMA_ERROR=package_changed" in ret and ret.endswith("goto hrma_status\n")
    assert "Setup.exe\"\n" not in ret.split("goto hrma_install", 1)[1], "ret yolunda kurucu açılıyor"
    bos = si.build_win_helper(7, r"C:\a.exe", r"C:\HRMA")
    assert 'if ""=="" goto hrma_install' in bos


def test_beklenen_ozet_bicimsizse_betik_uretilmez():
    """Sessizce "denetim yok" sayılmaz; komut ikamesi de betiğe giremez."""
    for kotu in ("AB" * 32, "ab" * 31, "$(rm -rf /)", "a" * 64 + "\n", 5, b"ab" * 32):
        with pytest.raises(ValueError):
            si.build_mac_helper(expected_sha256=kotu)
        with pytest.raises(ValueError):
            si.build_win_helper(1, r"C:\a.exe", r"C:\b", expected_sha256=kotu)
    assert "EXPECTED_SHA256=$''" in si.build_mac_helper()


def test_launch_helper_ozeti_betige_gomer(tmp_path, monkeypatch):
    acilan = []
    monkeypatch.setattr(si.subprocess, "Popen", lambda a, **k: acilan.append(a))
    monkeypatch.setattr(si, "_helper_dir", lambda plan: str(tmp_path))
    monkeypatch.setattr(si, "_log_dir", lambda: str(tmp_path))
    plan = {"platform": "darwin", "target": "/Applications/HRMA.app"}
    r = si.launch_helper(plan, "/x/a.dmg", pid=1, expected_sha256="cd" * 32)
    assert r["launched"] and "EXPECTED_SHA256=$'%s'" % ("cd" * 32) in (
        tmp_path / "hrma_update.sh").read_text(encoding="ascii")
    r = si.launch_helper(plan, "/x/a.dmg", pid=1, expected_sha256="bozuk")
    assert r["launched"] is False and len(acilan) == 1, "biçimsiz özetle betik başlatıldı"


def test_yeni_hata_kodunun_metni_iki_dilde():
    assert si.UPDATE_ERROR_ACTIONS["package_changed"] == "redownload"
    for dil in si.UI_LANGS:
        assert si.UPDATE_TEXTS[dil]["window.reason.package_changed"]
