"""3.1.0 A22 — güncelleme akışı imzalı manifestle (tehdit tablosunun testleri).

Ağ yoktur: ``urlopen`` sahte GitHub'dır. Akışın kendisi gerçektir:
denetim → indirme → kurulum kararı → /api/update/* uçları.
"""

import base64
import errno
import hashlib
import io
import json
import os
import types

import pytest

from hrma.utils import update_checker as uc
from hrma.utils import update_manifest as um
from tests.test_v310_imzali_manifest import (BIRINCI, DMG, EXE, ICERIK, ONEK, SATIR, YABANCI,
                                             YUVALAR, _govde, _zarf)

CHROME = os.path.expanduser(
    "~/Library/Caches/ms-playwright/chromium-1208/chrome-mac-arm64/Google Chrome for Testing.app/"
    "Contents/MacOS/Google Chrome for Testing")
SALDIRGAN = b"saldirganin paketi" * 60


class Yanit(io.BytesIO):
    def __init__(self, veri, uzunluk=None):
        super().__init__(veri)
        self.headers = {"Content-Length": str(len(veri) if uzunluk is None else uzunluk)}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def github(tmp_path, monkeypatch):
    """Sahte GitHub: ``durum`` sözlüğü değiştirilerek saldırı kurulur."""
    d = {"etiket": "v3.2.0", "dmg": ICERIK, "ozet": hashlib.sha256(ICERIK).hexdigest(),
         "boyut": len(ICERIK), "zarf": _zarf(_govde(), BIRINCI), "uzunluk": None}

    def ac(istek, timeout=None):
        url = istek.full_url
        if url == uc.RELEASES_API:
            liste = [{"name": a, "size": d["boyut"], "digest": "sha256:" + d["ozet"],
                      "browser_download_url": ONEK + d["etiket"] + "/" + a} for a in (DMG, EXE)]
            if d["zarf"] is not None:
                liste.append({"name": um.MANIFEST_NAME, "browser_download_url":
                              ONEK + d["etiket"] + "/" + um.MANIFEST_NAME})
            return Yanit(json.dumps({"tag_name": d["etiket"], "assets": liste, "body": "",
                                     "html_url": "https://github.com/berketez/HRMA/r"}).encode())
        if url.endswith(um.MANIFEST_NAME):
            if isinstance(d["zarf"], Exception):
                raise d["zarf"]
            return Yanit(d["zarf"])
        if url.endswith(".dmg"):
            return Yanit(d["dmg"], d["uzunluk"])
        raise AssertionError("beklenmeyen adres: " + url)

    monkeypatch.setattr(uc.urllib.request, "urlopen", ac)
    monkeypatch.setattr(uc, "__version__", "3.1.0")
    monkeypatch.setattr(uc, "is_newer", lambda t, v="3.1.0", _i=uc.is_newer: _i(t, v))
    monkeypatch.setattr(uc.sys, "platform", "darwin")
    monkeypatch.setattr(uc, "_cache", {"checked_at": 0.0, "result": None})
    monkeypatch.setattr(uc, "_download", dict(uc._download, state="idle", path="", error="",
                                              size=0, sha256=""))
    monkeypatch.setattr(uc, "_downloads_dir", lambda: str(tmp_path))
    monkeypatch.setattr(um, "KEY_SLOTS", YUVALAR)
    monkeypatch.setattr(um, "trust_state_path", lambda: str(tmp_path / "guven.json"))

    class HemenIplik:
        def __init__(self, target, args=(), daemon=None):
            self.isle = lambda: target(*args)

        def start(self):
            self.isle()
    monkeypatch.setattr(uc, "threading", types.SimpleNamespace(Thread=HemenIplik))
    return d


def _kurulum_izle(monkeypatch):
    from hrma.utils import self_install as si
    cagri = []
    monkeypatch.setattr(si, "plan_install", lambda *a, **k: {
        "mode": "auto", "platform": "darwin", "target": "/Applications/HRMA.app"})
    monkeypatch.setattr(si, "launch_helper", lambda *a, **k: cagri.append(k) or {
        "launched": True, "log": "x"})
    monkeypatch.setattr(si, "schedule_app_exit", lambda *a, **k: None)
    monkeypatch.setattr(uc, "_open_installer", lambda p: cagri.append({"acilan": p}) or {
        "opened": True, "reason": "launched"})
    return cagri


def test_saglam_surum_imzali_boyut_ve_ozetle_iner_ozet_betige_gider(github, tmp_path, monkeypatch):
    cagri = _kurulum_izle(monkeypatch)
    bilgi = uc.check_for_update()
    assert bilgi["signature"]["status"] == "verified"
    assert bilgi["asset"]["digest"] == "sha256:" + SATIR["sha256"]
    assert uc.start_download()["started"] is True
    assert uc.download_status()["state"] == "done", uc.download_status()
    assert (tmp_path / DMG).read_bytes() == ICERIK
    assert uc.start_install()["mode"] == "auto"
    assert cagri == [{"versions": ("3.1.0", "3.2.0"), "expected_sha256": SATIR["sha256"]}]


@pytest.mark.parametrize("saldiri,kod", [
    ("dosya_ve_ozet_degisti", "digest_mismatch"), ("boyut_degisti", "size_mismatch"),
    ("kendi_anahtariyla_imzaladi", "unknown_key"), ("eski_manifesti_yeni_etikete_koydu", "wrong_release"),
    ("manifesti_kesti", "manifest_unreachable")])
def test_ele_gecen_hesap_indirme_ve_kurulum_baslamaz(github, tmp_path, monkeypatch, saldiri, kod):
    cagri = _kurulum_izle(monkeypatch)
    if saldiri in ("dosya_ve_ozet_degisti", "boyut_degisti", "kendi_anahtariyla_imzaladi"):
        github.update(dmg=SALDIRGAN, ozet=hashlib.sha256(SALDIRGAN).hexdigest(),
                      boyut=len(SALDIRGAN) if saldiri == "boyut_degisti" else len(ICERIK))
    if saldiri == "kendi_anahtariyla_imzaladi":
        github["zarf"] = _zarf(_govde(files=[dict(SATIR, sha256=github["ozet"])]), YABANCI)
    elif saldiri == "eski_manifesti_yeni_etikete_koydu":
        github["etiket"] = "v9.0.0"
    elif saldiri == "manifesti_kesti":
        github["zarf"] = OSError("baglanti kesildi")
    bilgi = uc.check_for_update()
    assert bilgi["available"] and bilgi["signature"]["code"] == kod
    r = uc.start_download()
    assert (r["started"], r["reason_code"]) == (False, kod) and set(r["message"]) == {"en", "tr"}
    acilan = []
    monkeypatch.setattr("webbrowser.open", acilan.append)
    r = uc.open_download_in_browser()
    assert r["opened"] is False and r["url"] is None and acilan == []
    assert uc.start_install()["started"] is False
    assert cagri == [] and not (tmp_path / DMG).exists()


def test_manifest_silinirse_uyari_gorunur_bugunku_davranis_surer(github, monkeypatch):
    """Geçiş kipinin AÇIK kalan yanı: hesabı ele geçiren manifesti silebilir."""
    github.update(zarf=None, dmg=SALDIRGAN, boyut=len(SALDIRGAN),
                  ozet=hashlib.sha256(SALDIRGAN).hexdigest())
    bilgi = uc.check_for_update()
    assert bilgi["signature"]["status"] == "unsigned" and not bilgi["signature"]["blocks_install"]
    assert uc.start_download()["started"] is True
    # Politika sıkılınca aynı saldırı durur.
    monkeypatch.setattr(um, "SIGNATURE_POLICY", "require")
    assert uc.check_for_update(force=True)["signature"]["code"] == "signature_required"
    assert uc.start_download()["started"] is False


@pytest.mark.parametrize("neden,soz", [
    ("araya_giren_icerik", "sha256 mismatch"), ("yarim_indirme", "incomplete download"),
    ("yalan_uzunluk", "incomplete download"), ("sonsuz_akis", "larger than the signed size"),
    ("disk_dolu", "No space left")])
def test_indirme_bozulursa_dosya_kalmaz_kurulmaz(github, tmp_path, monkeypatch, neden, soz):
    cagri = _kurulum_izle(monkeypatch)
    uc.check_for_update()
    if neden == "araya_giren_icerik":
        github["dmg"] = SALDIRGAN[:len(ICERIK)].ljust(len(ICERIK), b"x")
    elif neden in ("yarim_indirme", "yalan_uzunluk"):
        github["dmg"] = ICERIK[:100]
        github["uzunluk"] = 100 if neden == "yalan_uzunluk" else len(ICERIK)
    elif neden == "sonsuz_akis":
        github["dmg"] = ICERIK * 2000
    else:
        import builtins
        gercek = builtins.open

        class Dolu:
            def __init__(self, f):
                self.f = f

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.f.close()

            def write(self, b):
                self.f.write(b[:10])
                raise OSError(errno.ENOSPC, "No space left on device")
        monkeypatch.setattr(builtins, "open", lambda y, m="r", *a, **k: (
            Dolu(gercek(y, m, *a, **k)) if str(y).endswith(".download") else gercek(y, m, *a, **k)))
    uc.start_download()
    st = uc.download_status()
    assert st["state"] == "error" and soz in st["error"], st
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith("HRMA-")] == [], "yarım dosya kaldı"
    assert uc.start_install()["started"] is False and cagri == []


@pytest.mark.parametrize("imzali", [True, False])
def test_indirildikten_sonra_degisen_dosya_ne_otomatik_ne_elle_acilir(github, tmp_path, monkeypatch, imzali):
    if not imzali:
        github["zarf"] = None
    cagri = _kurulum_izle(monkeypatch)
    uc.start_download()
    (tmp_path / DMG).write_bytes(ICERIK[:-1] + b"X")
    r = uc.start_install()
    assert (r["started"], r["reason_code"]) == (False, "digest_mismatch") and cagri == []


def test_eski_kurulu_surum_sayfaya_yonlendirilir(github, monkeypatch):
    github["zarf"] = _zarf(_govde(min_installed_version="3.1.9"), BIRINCI)
    assert uc.start_download()["reason_code"] == "installed_too_old"
    acilan = []
    monkeypatch.setattr("webbrowser.open", acilan.append)
    assert uc.open_download_in_browser()["opened"] and acilan == ["https://github.com/berketez/HRMA/r"]


def test_manifest_inmezse_sonuc_kisa_onbelleklenir(github, monkeypatch):
    github["zarf"], saglam = OSError("x"), github["zarf"]
    assert uc.check_for_update()["signature"]["status"] == "unavailable"
    github["zarf"] = saglam
    assert uc.check_for_update()["signature"]["status"] == "unavailable"      # önbellek
    uc._cache["checked_at"] -= uc.ERROR_CACHE_TTL_S + 1
    assert uc.check_for_update()["signature"]["status"] == "verified"


def test_uclar_imza_durumunu_ve_reddi_tasir(github):
    from hrma.app import app
    github["zarf"] = _zarf(_govde(), YABANCI)
    with app.test_client() as c:
        s = c.get("/api/update/check").get_json()["signature"]
        assert s["status"] == "rejected" and "Kurulmayacak" in s["message"]["tr"].title()
        r = c.post("/api/update/download", headers={"Origin": "http://localhost"}).get_json()
        assert r["started"] is False and r["reason_code"] == "unknown_key"


ARAYUZ = """() => new Promise(bitti => {
  window.I18N = {lang: DIL, t: (k, f) => f, has: () => true, tf: (k, p, f) => f};
  window.fetch = (u, o) => { (window.cagri = window.cagri || []).push(u); return Promise.resolve(
    {json: () => Promise.resolve(u.endsWith('/check') ? BILGI : {started: false})}); };
  const s = document.createElement('script'); s.textContent = KOD; document.head.appendChild(s);
  window.hrmaCheckForUpdates(true);
  setTimeout(() => { const r = document.getElementById('hrma-update-signature');
    const d = [...document.querySelectorAll('#hrma-update-modal button')][0];
    const e = document.querySelector('#hrma-update-modal a'); d.click();
    bitti({metin: r && r.textContent, durum: r && r.dataset.signature, rol: r && r.getAttribute('role'),
           kapali: d.disabled, baglanti: e.parentNode.style.display !== 'none', cagri: window.cagri}); }, 300);
})"""


@pytest.mark.parametrize("dil", ["tr", "en"])
def test_pencere_imza_durumunu_yazar_reddedileni_indirtmez(dil):
    """Gerçek tarayıcıda gerçek update_check.js (playwright yoksa atlanır)."""
    from pathlib import Path
    api = pytest.importorskip("playwright.sync_api")
    if not os.path.exists(CHROME):
        pytest.skip("tarayıcı kurulu değil: %s" % CHROME)
    kod = (Path(uc.__file__).parents[1] / "static" / "js" / "update_check.js").read_text(encoding="utf-8")

    def sor(sayfa, durum, code, engel):
        bilgi = {"available": True, "latest": "v3.2.0", "current": "3.1.0", "source": "api",
                 "signature": {"status": durum, "code": code, "blocks_install": engel,
                               "message": um.MESSAGES[code]}}
        sayfa.goto("about:blank")
        return sayfa.evaluate(ARAYUZ.replace("BILGI", json.dumps(bilgi)).replace(
            "KOD", json.dumps(kod)).replace("DIL", json.dumps(dil)))
    with api.sync_playwright() as p:
        t = p.chromium.launch(executable_path=CHROME, args=["--disable-3d-apis"])
        try:
            s = t.new_page()
            r = sor(s, "rejected", "bad_signature", True)
            assert r["metin"] == um.MESSAGES["bad_signature"][dil] and r["rol"] == "alert"
            assert r["kapali"] and not r["baglanti"] and r["cagri"] == ["/api/update/check"], r
            r = sor(s, "unsigned", "unsigned", False)
            assert r["metin"] == um.MESSAGES["unsigned"][dil] and r["durum"] == "unsigned"
            assert not r["kapali"] or "/api/update/download" in r["cagri"], r
            r = sor(s, "verified", "ok", False)
            assert r["metin"] == um.MESSAGES["ok"][dil] and r["rol"] is None and r["baglanti"]
        finally:
            t.close()
