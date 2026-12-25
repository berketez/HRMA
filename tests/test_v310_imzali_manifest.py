"""3.1.0 YAYIN GÜVENLİĞİ (A22, G-5) — imzalı sürüm manifesti.

Ölçütler: docs/scofield/raw/OH/V310/yayin-guvenlik/KABUL_OLCUTLERI.md (E, M, A, Y).
Anahtarların HEPSİ bu testte üretilir; gerçek yayın anahtarı burada yoktur ve
gerekmez. Anahtar Zinciri testleri vekil araçla koşar: kullanıcının zinciri
okunmaz, yazılmaz.
"""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from hrma.utils import ed25519 as ed
from hrma.utils import self_install as si
from hrma.utils import update_manifest as um
from tools import manifest_imzala as mi

DEPO = Path(__file__).resolve().parents[1]
ONEK = "https://github.com/berketez/HRMA/releases/download/"

#: (ad, gizli tohum, açık anahtar, mesaj, imza) — RFC 8032 §7.1, beş Ed25519 vektörü.
RFC8032_7_1 = [
    ("TEST 1",
     "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
     "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
     "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("TEST 2",
     "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
     "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
     "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("TEST 3",
     "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
     "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
     "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
     "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
    ("TEST 1024",
     "f5e5767cf153319517630f226876b86c8160cc583bc013744c6bf255f5cc0ee5",
     "278117fc144c72340f67d0f2316e8386ceffbf2b2428c9c51fef7c597f1d426e",
     "08b8b2b733424243760fe426a4b54908632110a66c2f6591eabd3345e3e4eb98fa6e264bf09efe12ee50"
     "f8f54e9f77b1e355f6c50544e23fb1433ddf73be84d879de7c0046dc4996d9e773f4bc9efe5738829adb"
     "26c81b37c93a1b270b20329d658675fc6ea534e0810a4432826bf58c941efb65d57a338bbd2e26640f89"
     "ffbc1a858efcb8550ee3a5e1998bd177e93a7363c344fe6b199ee5d02e82d522c4feba15452f80288a82"
     "1a579116ec6dad2b3b310da903401aa62100ab5d1a36553e06203b33890cc9b832f79ef80560ccb9a39c"
     "e767967ed628c6ad573cb116dbefefd75499da96bd68a8a97b928a8bbc103b6621fcde2beca1231d206b"
     "e6cd9ec7aff6f6c94fcd7204ed3455c68c83f4a41da4af2b74ef5c53f1d8ac70bdcb7ed185ce81bd8435"
     "9d44254d95629e9855a94a7c1958d1f8ada5d0532ed8a5aa3fb2d17ba70eb6248e594e1a2297acbbb39d"
     "502f1a8c6eb6f1ce22b3de1a1f40cc24554119a831a9aad6079cad88425de6bde1a9187ebb6092cf67bf"
     "2b13fd65f27088d78b7e883c8759d2c4f5c65adb7553878ad575f9fad878e80a0c9ba63bcbcc2732e694"
     "85bbc9c90bfbd62481d9089beccf80cfe2df16a2cf65bd92dd597b0707e0917af48bbb75fed413d238f5"
     "555a7a569d80c3414a8d0859dc65a46128bab27af87a71314f318c782b23ebfe808b82b0ce26401d2e22"
     "f04d83d1255dc51addd3b75a2b1ae0784504df543af8969be3ea7082ff7fc9888c144da2af58429ec960"
     "31dbcad3dad9af0dcbaaaf268cb8fcffead94f3c7ca495e056a9b47acdb751fb73e666c6c655ade82972"
     "97d07ad1ba5e43f1bca32301651339e22904cc8c42f58c30c04aafdb038dda0847dd988dcda6f3bfd15c"
     "4b4c4525004aa06eeff8ca61783aacec57fb3d1f92b0fe2fd1a85f6724517b65e614ad6808d6f6ee34df"
     "f7310fdc82aebfd904b01e1dc54b2927094b2db68d6f903b68401adebf5a7e08d78ff4ef5d63653a6504"
     "0cf9bfd4aca7984a74d37145986780fc0b16ac451649de6188a7dbdf191f64b5fc5e2ab47b57f7f7276c"
     "d419c17a3ca8e1b939ae49e488acba6b965610b5480109c8b17b80e1b7b750dfc7598d5d5011fd2dcc56"
     "00a32ef5b52a1ecc820e308aa342721aac0943bf6686b64b2579376504ccc493d97e6aed3fb0f9cd71a4"
     "3dd497f01f17c0e2cb3797aa2a2f256656168e6c496afc5fb93246f6b1116398a346f1a641f3b041e989"
     "f7914f90cc2c7fff357876e506b50d334ba77c225bc307ba537152f3f1610e4eafe595f6d9d90d11faa9"
     "33a15ef1369546868a7f3a45a96768d40fd9d03412c091c6315cf4fde7cb68606937380db2eaaa707b4c"
     "4185c32eddcdd306705e4dc1ffc872eeee475a64dfac86aba41c0618983f8741c5ef68d3a101e8a3b8ca"
     "c60c905c15fc910840b94c00a0b9d0",
     "0aab4c900501b3e24d7cdf4663326a3a87df5e4843b2cbdb67cbf6e460fec350"
     "aa5371b1508f9f4528ecea23c436d94b5e8fcd4f681e30a6ac00a9704a188a03"),
    ("TEST SHA(abc)",
     "833fe62409237b9d62ec77587520911e9a759cec1d19755b7da901b96dca3d42",
     "ec172b93ad5e563bf4932c70e1245034c35467ef2efd4d64ebf819683467e2bf",
     "ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a"
     "2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f",
     "dc2a4459e7369633a52b1bf277839a00201009a3efbf3ecb69bea2186c26b589"
     "09351fc9ac90b3ecfdfbc7c66431e0303dca179c138ac17ad9bef1177331a704"),
]


# ---------------------------------------------------------------------------
# E — Ed25519
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ad,gizli,acik,mesaj,imza", RFC8032_7_1,
                         ids=[v[0].replace(" ", "_") for v in RFC8032_7_1])
def test_rfc8032_vektorleri(ad, gizli, acik, mesaj, imza):
    acik, mesaj, imza = map(bytes.fromhex, (acik, mesaj, imza))
    tohum = mi.Seed(bytes.fromhex(gizli))
    assert tohum.public_key() == acik
    assert tohum.sign(mesaj) == imza
    assert ed.verify(acik, mesaj, imza) is True


def test_bozuk_imza_ve_mesaj_reddedilir():
    _, _, acik, mesaj, imza = RFC8032_7_1[2]
    acik, mesaj, imza = map(bytes.fromhex, (acik, mesaj, imza))
    for i in range(0, 512, 7):          # imzanın her bölgesinden bitler (R, S, işaret)
        b = bytearray(imza)
        b[i // 8] ^= 1 << (i % 8)
        assert ed.verify(acik, mesaj, bytes(b)) is False, i
    for i in range(16):
        b = bytearray(mesaj)
        b[i // 8] ^= 1 << (i % 8)
        assert ed.verify(acik, bytes(b), imza) is False


#: Mertebesi 8'i bölen kanonik nokta kodları: (0,1), (0,−1), (±√−1, 0) ve 8. mertebe.
DUSUK_MERTEBE = [
    (1).to_bytes(32, "little"),
    (ed.P - 1).to_bytes(32, "little"),
    bytes(32),
    bytes(31) + b"\x80",
]


@pytest.mark.parametrize("durum", ["s_arti_L", "y_buyuk_p", "egri_disi", "x_sifir_isaret",
                                   "dusuk_mertebe", "uzunluk", "tur"])
def test_rfc_ve_siki_kural_redleri_istisna_firlatmaz(durum):
    _, _, acik, mesaj, imza = RFC8032_7_1[1]
    acik, mesaj, imza = map(bytes.fromhex, (acik, mesaj, imza))
    assert ed.verify(acik, mesaj, imza)
    if durum == "s_arti_L":             # aynı denklemi sağlayan İKİNCİ imza
        s = int.from_bytes(imza[32:], "little") + ed.L
        esdeger = imza[:32] + s.to_bytes(32, "little")
        assert ed.point_equal(ed.point_mul(s, ed.BASE), ed.point_mul(s - ed.L, ed.BASE))
        assert ed.verify(acik, mesaj, esdeger) is False
    elif durum == "y_buyuk_p":          # y = 1 + p, (0,1) noktasının kanonik olmayan kodu
        kod = (ed.P + 1).to_bytes(32, "little")
        assert ed.point_decompress(kod) is None and ed.verify(kod, mesaj, imza) is False
        assert ed.verify(acik, mesaj, kod + imza[32:]) is False
    elif durum == "egri_disi":
        kod = next(y.to_bytes(32, "little") for y in range(2, 50)
                   if ed.point_decompress(y.to_bytes(32, "little")) is None)
        assert ed.verify(kod, mesaj, imza) is False
        assert ed.verify(acik, mesaj, kod + imza[32:]) is False
    elif durum == "x_sifir_isaret":
        assert ed.point_decompress((1 | 1 << 255).to_bytes(32, "little")) is None
    elif durum == "dusuk_mertebe":
        # R = [S]B ve A = birim: çarpansız denklemi HER mesaj için sağlar; anahtar
        # denetimi olmasa imza mesaja bağlı olmazdı.
        sahte = ed.point_compress(ed.point_mul(5, ed.BASE)) + (5).to_bytes(32, "little")
        for kod in DUSUK_MERTEBE:
            assert ed.point_decompress(kod) is not None, kod.hex()
            assert ed.valid_public_key(kod) is False
            assert ed.verify(kod, b"herhangi", sahte) is False
    elif durum == "uzunluk":
        for a, i in ((acik[:-1], imza), (acik + b"\0", imza), (acik, imza[:-1]),
                     (acik, imza + b"\0"), (b"", b"")):
            assert ed.verify(a, mesaj, i) is False
    else:
        for bozuk in (None, "metin", [300], object()):
            assert ed.verify(bozuk, mesaj, imza) is False
            assert ed.verify(acik, bozuk, imza) is False
            assert ed.verify(acik, mesaj, bozuk) is False


def test_paketteki_moduller_yalniz_standart_kitaplik_ve_imzalamaz():
    import ast
    for ad in ("ed25519", "update_manifest", "build_info"):
        agac = ast.parse((DEPO / "hrma" / "utils" / (ad + ".py")).read_text(encoding="utf-8"))
        for d in ast.walk(agac):
            kokler = ([x.name for x in d.names] if isinstance(d, ast.Import)
                      else [d.module] if isinstance(d, ast.ImportFrom) else [])
            for k in kokler:
                assert k.split(".")[0] in sys.stdlib_module_names or k.startswith("hrma"), (ad, k)
            if isinstance(d, ast.FunctionDef):
                assert "sign" not in d.name.split("_"), "pakette imzalama işlevi: " + d.name


# ---------------------------------------------------------------------------
# M — manifest
# ---------------------------------------------------------------------------

BIRINCI, YEDEK, YABANCI = (mi.Seed(hashlib.sha256(b"A22 test anahtari %d" % i).digest())
                           for i in range(3))
YUVALAR = (("primary", BIRINCI.public_key().hex()), ("next", YEDEK.public_key().hex()))
DMG, EXE = "HRMA-Setup-3.2.0-macOS.dmg", "HRMA-Setup-3.2.0.exe"
ICERIK = b"sahte kurulum dosyasi" * 50
SATIR = {"name": DMG, "platform": "macos", "size": len(ICERIK),
         "sha256": hashlib.sha256(ICERIK).hexdigest()}


def _govde(**degisen):
    m = {"schema": um.MANIFEST_SCHEMA, "product": "HRMA", "version": "3.2.0", "tag": "v3.2.0",
         "commit": "a" * 40, "issued_at": "2027-01-10T09:00:00Z",
         "min_installed_version": "3.1.0",
         "files": [dict(SATIR), dict(SATIR, name=EXE, platform="windows")]}
    m.update(degisen)
    return json.dumps({k: v for k, v in m.items() if v is not None}).encode()


def _zarf(govde, *imzalayanlar, tur=um.PAYLOAD_TYPE):
    mesaj = um.pre_authentication_encoding(tur, govde)
    return json.dumps({"payloadType": tur, "payload": base64.b64encode(govde).decode(),
                       "signatures": [{"keyid": um.key_id(t.public_key()),
                                       "sig": base64.b64encode(t.sign(mesaj)).decode()}
                                      for t in imzalayanlar]}).encode()


def _sor(tmp_path, zarf, *, etiket="v3.2.0", kurulu="3.1.0", varlik=None, platform="darwin",
         listede=True, url=None, yuvalar=YUVALAR, **kw):
    def getir(adres, sinir):
        if isinstance(zarf, Exception):
            raise zarf
        return zarf[:sinir + 1]
    varlik = dict({"name": DMG, "size": len(ICERIK), "digest": ""}, **(varlik or {}))
    liste = [{"name": varlik["name"], "browser_download_url": ONEK + etiket + "/" + varlik["name"]}]
    if listede:
        liste.append({"name": um.MANIFEST_NAME, "browser_download_url":
                      url or ONEK + etiket + "/" + um.MANIFEST_NAME})
    return um.examine_release(etiket, liste, varlik, kurulu, platform, getir, ONEK,
                              slots=yuvalar, state_path=str(tmp_path / "guven.json"), **kw)


def test_dsse_pae_ornegi():
    """DSSE protocol.md'nin yayımlanmış örneği."""
    assert um.pre_authentication_encoding("http://example.com/HelloWorld", b"hello world") == \
        b"DSSEv1 29 http://example.com/HelloWorld 11 hello world"


def test_saglam_manifest_dogrulanir_ve_dosya_satirini_verir(tmp_path):
    h = _sor(tmp_path, _zarf(_govde(), BIRINCI),
             varlik={"digest": "sha256:" + SATIR["sha256"].upper()})
    assert (h["status"], h["code"], h["blocks_install"]) == ("verified", "ok", False), h
    assert h["file"] == SATIR and h["signed_by"] == ["primary"]
    assert um.read_trust_state(str(tmp_path / "guven.json")) == ("3.2.0", "2027-01-10T09:00:00Z")
    w = _sor(tmp_path, _zarf(_govde(), BIRINCI), varlik={"name": EXE}, platform="win32")
    assert w["file"]["platform"] == "windows"


RED = {
    "oynanmis_govde": ("bad_signature", lambda: {"zarf": _zarf(_govde(), BIRINCI).replace(
        base64.b64encode(_govde())[:400], base64.b64encode(_govde(commit="b" * 40))[:400])}),
    "baska_turun_imzasi": ("bad_signature", lambda: {"zarf": _zarf(
        _govde(), BIRINCI, tur="application/baska").replace(
        b"application/baska", um.PAYLOAD_TYPE.encode())}),
    "baska_govde_turu": ("malformed", lambda: {"zarf": _zarf(_govde(), BIRINCI, tur="application/baska")}),
    "yabanci_anahtar": ("unknown_key", lambda: {"zarf": _zarf(_govde(), YABANCI)}),
    "imzasiz_zarf": ("unknown_key", lambda: {"zarf": _zarf(_govde())}),
    "guvenilen_imzanin_biri_bozuk": ("bad_signature", lambda: {"zarf": _bir_imza_bozuk()}),
    "etiket_baska": ("wrong_release", lambda: {"zarf": _zarf(_govde(), BIRINCI), "etiket": "v3.3.0"}),
    "ayni_surum": ("not_newer", lambda: {"zarf": _zarf(_govde(), BIRINCI), "kurulu": "3.2.0"}),
    "eski_surum": ("not_newer", lambda: {"zarf": _zarf(_govde(), BIRINCI), "kurulu": "3.10.0"}),
    "dosya_listede_yok": ("file_not_listed", lambda: {
        "zarf": _zarf(_govde(), BIRINCI), "varlik": {"name": "HRMA-Setup-3.2.0-macos.dmg"}}),
    "baska_platformun_dosyasi": ("file_not_listed", lambda: {
        "zarf": _zarf(_govde(), BIRINCI), "varlik": {"name": EXE}}),
    "github_boyutu_farkli": ("size_mismatch", lambda: {
        "zarf": _zarf(_govde(), BIRINCI), "varlik": {"size": 7}}),
    "github_ozeti_farkli": ("digest_mismatch", lambda: {
        "zarf": _zarf(_govde(), BIRINCI), "varlik": {"digest": "sha256:" + "0" * 64}}),
    "baska_adres": ("manifest_url", lambda: {
        "zarf": _zarf(_govde(), BIRINCI), "url": "https://example.invalid/" + um.MANIFEST_NAME}),
    "buyuk_zarf": ("too_large", lambda: {"zarf": b"x" * (um.MANIFEST_MAX_BYTES + 5)}),
    "json_degil": ("malformed", lambda: {"zarf": b"<html>404</html>"}),
    "ic_ice_json": ("malformed", lambda: {"zarf": b"[" * 60000}),
    "yinelenen_alan": ("malformed", lambda: {"zarf": b'{"payload":"","payload":"",' +
                                             _zarf(_govde(), BIRINCI)[1:]}),
}


def _bir_imza_bozuk():
    z = json.loads(_zarf(_govde(), BIRINCI, YEDEK))
    b = bytearray(base64.b64decode(z["signatures"][1]["sig"]))
    b[40] ^= 1
    z["signatures"][1]["sig"] = base64.b64encode(bytes(b)).decode()
    return json.dumps(z).encode()


@pytest.mark.parametrize("ad", sorted(RED))
def test_red_nedenleri_adiyla_ve_kurulum_kapali(tmp_path, ad):
    kod, kur = RED[ad]
    h = _sor(tmp_path, **kur())
    assert (h["status"], h["code"], h["blocks_install"], h["file"]) == ("rejected", kod, True, None), h
    assert not (tmp_path / "guven.json").exists(), "reddedilen sürüm 'görüldü' diye yazıldı"


@pytest.mark.parametrize("degisen", [
    {"commit": None}, {"fazla": 1}, {"schema": "hrma-release-manifest/2"}, {"product": "BASKA"},
    {"version": "3.2", "tag": "v3.2"}, {"version": "3.2.0-rc1", "tag": "v3.2.0-rc1"},
    {"tag": "v3.2.1"}, {"commit": "A" * 40}, {"issued_at": "2027-13-01T00:00:00Z"},
    {"issued_at": 5}, {"min_installed_version": "x"}, {"files": []}, {"files": {}},
    {"files": [dict(SATIR, size=0)]}, {"files": [dict(SATIR, size=True)]},
    {"files": [dict(SATIR, size=1.5)]}, {"files": [dict(SATIR, sha256="0" * 63)]},
    {"files": [dict(SATIR, name="../x.dmg")]}, {"files": [dict(SATIR, platform="linux")]},
    {"files": [SATIR, dict(SATIR, name=DMG.upper())]}, {"files": [dict(SATIR, ek=1)]},
], ids=lambda d: "_".join(sorted(d)))
def test_imzali_ama_bicimsiz_manifest_reddedilir(tmp_path, degisen):
    h = _sor(tmp_path, _zarf(_govde(**degisen), BIRINCI))
    assert (h["status"], h["code"]) == ("rejected", "malformed"), h


def test_tekrar_oynatma_daha_once_gorulenden_eskisi_reddedilir(tmp_path):
    yeni = _zarf(_govde(version="3.3.0", tag="v3.3.0", issued_at="2027-02-01T00:00:00Z"), BIRINCI)
    assert _sor(tmp_path, yeni, etiket="v3.3.0")["status"] == "verified"
    # Kurulu 3.1.0; 3.2.0 ondan yeni ve imzası sağlam, ama 3.3.0 görülmüştü.
    h = _sor(tmp_path, _zarf(_govde(), BIRINCI))
    assert (h["status"], h["code"]) == ("rejected", "replayed")
    # Aynı sürümün yerini alan (daha yeni tarihli) manifestten sonra eskisi de reddedilir.
    h = _sor(tmp_path, _zarf(_govde(version="3.3.0", tag="v3.3.0",
                                    issued_at="2027-01-31T00:00:00Z"), BIRINCI), etiket="v3.3.0")
    assert h["code"] == "replayed"
    # Bozuk kayıt güncellemeyi kilitlemez; kurulu sürüm kuralı geçerli kalır.
    (tmp_path / "guven.json").write_text("{bozuk")
    assert _sor(tmp_path, _zarf(_govde(), BIRINCI))["status"] == "verified"


def test_gecis_imza_yoksa_uyari_politika_sikilinca_kapali(tmp_path):
    h = _sor(tmp_path, b"", listede=False)
    assert (h["status"], h["code"], h["blocks_install"]) == ("unsigned", "unsigned", False)
    h = _sor(tmp_path, b"", listede=False, policy="require")
    assert (h["status"], h["code"], h["blocks_install"]) == ("rejected", "signature_required", True)
    h = _sor(tmp_path, _zarf(_govde(), BIRINCI), yuvalar=(("primary", ""), ("next", "")))
    assert (h["status"], h["code"], h["blocks_install"]) == ("unsigned", "no_trusted_key", False)
    with pytest.raises(ValueError):
        _sor(tmp_path, b"", policy="uyar")


def test_listedeki_manifest_inmiyorsa_imza_yok_sayilmaz(tmp_path):
    h = _sor(tmp_path, OSError("baglanti kesildi"))
    assert (h["status"], h["code"], h["blocks_install"]) == (
        "unavailable", "manifest_unreachable", True)


def test_iki_anahtar_yuvasi(tmp_path):
    assert _sor(tmp_path, _zarf(_govde(), YEDEK))["signed_by"] == ["next"]
    assert _sor(tmp_path, _zarf(_govde(), BIRINCI, YEDEK))["signed_by"] == ["primary", "next"]
    # Değişim sürümü: tanınmayan üçüncü anahtarın imzası eski programı durdurmaz.
    assert _sor(tmp_path, _zarf(_govde(), YABANCI, YEDEK))["status"] == "verified"
    for bozuk in ((("primary", "zz"),), (("primary", "00" * 32),),
                  (YUVALAR[0], ("next", YUVALAR[0][1]))):
        with pytest.raises(ValueError):
            um.trusted_keys(bozuk)


def test_en_dusuk_surumun_altindan_otomatik_kurulmaz(tmp_path):
    h = _sor(tmp_path, _zarf(_govde(min_installed_version="3.1.5"), BIRINCI))
    assert (h["status"], h["code"], h["blocks_install"]) == ("verified", "installed_too_old", True)


def test_dosya_diskte_imzali_satirla_karsilastirilir(tmp_path):
    yol = tmp_path / DMG
    yol.write_bytes(ICERIK)
    um.verify_file(str(yol), SATIR)
    yol.write_bytes(ICERIK[:-1])                                # yarım inmiş
    with pytest.raises(um.ManifestError) as e:
        um.verify_file(str(yol), SATIR)
    assert e.value.code == "size_mismatch"
    yol.write_bytes(ICERIK[:-1] + b"X")                         # aynı boy, başka içerik
    with pytest.raises(um.ManifestError) as e:
        um.verify_file(str(yol), SATIR)
    assert e.value.code == "digest_mismatch"


def test_kaynaktaki_yuvalar_gecerli_ve_iletiler_iki_dilde():
    um.trusted_keys()                       # yazım yanlışı burada patlar
    assert [ad for ad, _ in um.KEY_SLOTS] == ["primary", "next"]
    assert um.SIGNATURE_POLICY in um.SIGNATURE_POLICIES
    kaynak = (DEPO / "hrma" / "utils" / "update_manifest.py").read_text(encoding="utf-8")
    kodlar = set(re.findall(r'ManifestError\("(\w+)"', kaynak)) | {k for k, _ in RED.values()}
    assert kodlar <= set(um.MESSAGES)
    for kod, m in um.MESSAGES.items():
        assert set(m) == {"en", "tr"} and all(len(x) > 20 for x in m.values()), kod


# ---------------------------------------------------------------------------
# A — imzalama aracı
# ---------------------------------------------------------------------------

def _arac(*arg, ortam=None):
    return subprocess.run([sys.executable, str(DEPO / "tools" / "manifest_imzala.py"), *map(str, arg)],
                          capture_output=True, text=True, timeout=120,
                          env=dict(os.environ, **(ortam or {})))


@pytest.fixture
def dagitim(tmp_path):
    """İki kurulum dosyası + üretilmiş, imzasız manifest."""
    d = tmp_path / "dist"
    d.mkdir()
    (d / DMG).write_bytes(ICERIK)
    (d / EXE).write_bytes(ICERIK + b"exe")
    dosyalar = ["--dosya", "macos:%s" % (d / DMG), "--dosya", "windows:%s" % (d / EXE)]
    r = _arac("uret", "--surum", "3.2.0", "--commit", "c" * 40, *dosyalar,
              "--cikti", d / um.MANIFEST_NAME)
    assert r.returncode == 0, r.stderr
    return d, dosyalar


#: Anahtar Zinciri vekili: çağrıları ve argümanlarını kaydeder, değeri dosyada tutar.
VEKIL_ZINCIR = """#!%s
import json, pathlib, re, sys
kok = pathlib.Path(__file__).parent
girdi = sys.stdin.read() if sys.argv[1:] == ["-i"] else ""
with open(kok / "cagrilar.jsonl", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
kayit = kok / "zincir.txt"
if girdi:
    kayit.write_text(re.search(r'-w "([0-9a-f]{64})"', girdi).group(1))
elif not kayit.exists():
    sys.exit(44)
elif sys.argv[-1] == "-w":
    print(kayit.read_text())
"""


def _vekil(tmp_path):
    yol = tmp_path / "vekil" / "security"
    yol.parent.mkdir()
    yol.write_text(VEKIL_ZINCIR % sys.executable)
    yol.chmod(0o755)
    return yol


@pytest.mark.parametrize("kaynak", ["dosya", "zincir"])
def test_arac_uctan_uca_gizli_anahtar_hicbir_yerde_gorunmez(tmp_path, dagitim, kaynak):
    d, dosyalar = dagitim
    vekil = _vekil(tmp_path)
    ortam = {"HRMA_SECURITY_TOOL": str(vekil)}
    hedef = ("dosya:%s" % (tmp_path / "gizli.pem")) if kaynak == "dosya" else "zincir:hrma-sinama"
    ciktilar = [_arac("anahtar-uret", "--hedef", hedef, ortam=ortam)]
    assert ciktilar[0].returncode == 0, ciktilar[0].stderr
    acik = re.search(r"açık anahtar : ([0-9a-f]{64})", ciktilar[0].stdout).group(1)
    if kaynak == "dosya":
        yol = tmp_path / "gizli.pem"
        assert yol.stat().st_mode & 0o777 == 0o600
        gizli = mi.Seed.from_pem(yol.read_text())._bytes
        cagrilar = ""
    else:
        gizli = bytes.fromhex((vekil.parent / "zincir.txt").read_text())
        cagrilar = (vekil.parent / "cagrilar.jsonl").read_text()
        assert '["-i"]' in cagrilar
    assert mi.Seed(gizli).public_key().hex() == acik
    ciktilar += [_arac("acik-anahtar", "--anahtar", hedef, ortam=ortam),
                 _arac("imzala", "--manifest", d / um.MANIFEST_NAME, "--anahtar", hedef, ortam=ortam),
                 _arac("anahtar-uret", "--hedef", hedef, ortam=ortam),        # üstüne yazmaz
                 _arac("goster", "--manifest", d / um.MANIFEST_NAME)]
    assert [r.returncode for r in ciktilar] == [0, 0, 0, 2, 0], [r.stderr for r in ciktilar]
    hepsi = "".join(r.stdout + r.stderr for r in ciktilar) + cagrilar + (
        d / um.MANIFEST_NAME).read_text()
    for bicim in (gizli.hex(), gizli.hex().upper(), base64.b64encode(gizli).decode(),
                  base64.b64encode(mi.PKCS8_PREFIX + gizli).decode(), repr(gizli)):
        assert bicim not in hepsi, "gizli anahtar çıktıda/argümanda göründü"
    assert "gizli" in repr(mi.Seed(gizli)) and gizli.hex() not in "%s %r" % ((mi.Seed(gizli),) * 2)
    yuvalar = (("primary", acik), ("next", ""))
    hatalar, ozet = mi.check(d / um.MANIFEST_NAME, "3.2.0", "c" * 40, dosyalar[1::2], yuvalar)
    assert hatalar == [] and "primary" in ozet
    h = _sor(tmp_path, (d / um.MANIFEST_NAME).read_bytes(), yuvalar=yuvalar)
    assert h["status"] == "verified" and h["file"]["sha256"] == SATIR["sha256"]


def test_arac_gizli_anahtari_git_agacina_yazmaz_genis_izni_okumaz(tmp_path):
    depo = tmp_path / "depo" / "alt"
    depo.mkdir(parents=True)
    (tmp_path / "depo" / ".git").mkdir()
    r = _arac("anahtar-uret", "--hedef", "dosya:%s" % (depo / "k.pem"))
    assert r.returncode == 2 and "git" in r.stderr and not (depo / "k.pem").exists()
    (depo / "k.pem").write_text(BIRINCI.to_pem())
    (depo / "k.pem").chmod(0o600)
    r = _arac("acik-anahtar", "--anahtar", "dosya:%s" % (depo / "k.pem"))
    assert r.returncode == 2 and "git" in r.stderr
    acik = tmp_path / "acik.pem"
    acik.write_text(BIRINCI.to_pem())
    acik.chmod(0o644)
    r = _arac("acik-anahtar", "--anahtar", "dosya:%s" % acik)
    assert r.returncode == 2 and "0600" in r.stderr
    acik.write_text("-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n")
    acik.chmod(0o600)
    r = _arac("acik-anahtar", "--anahtar", "dosya:%s" % acik)
    assert r.returncode == 2 and "AAAA" not in r.stderr + r.stdout
    assert _arac("acik-anahtar", "--anahtar", "zincir:a;rm -rf").returncode == 2


def test_disarida_uretilen_imza_eklenir_yanlisi_eklenmez(tmp_path, dagitim):
    d, dosyalar = dagitim
    m = d / um.MANIFEST_NAME
    assert _arac("mesaj", "--manifest", m, "--cikti", tmp_path / "m.bin").returncode == 0
    mesaj = (tmp_path / "m.bin").read_bytes()
    assert mesaj.startswith(b"DSSEv1 ")
    once = m.read_bytes()
    (tmp_path / "i.bin").write_bytes(YABANCI.sign(mesaj))
    acik = YEDEK.public_key().hex()
    r = _arac("imza-ekle", "--manifest", m, "--imza", tmp_path / "i.bin", "--acik-anahtar", acik)
    assert r.returncode == 2 and m.read_bytes() == once
    (tmp_path / "i.bin").write_bytes(YEDEK.sign(mesaj))
    r = _arac("imza-ekle", "--manifest", m, "--imza", tmp_path / "i.bin", "--acik-anahtar", acik)
    assert r.returncode == 0, r.stderr
    assert mi.check(m, "3.2.0", "c" * 40, dosyalar[1::2], YUVALAR)[0] == []


@pytest.mark.parametrize("neden,soz", [
    ("yuva_bos", "KEY_SLOTS boş"), ("imzasiz", "imza tutmuyor"), ("yabanci", "imza tutmuyor"),
    ("surum", "beklenen 3.2.1"), ("commit", "beklenen dddddddd"), ("dosya_degisti", "aynı değil (sha256"),
    ("dosya_eksik", "yayınlanmayan dosya"), ("dosya_fazla", "manifestte yok"), ("yok", "okunamadı")],
    ids=["yuva_bos", "imzasiz", "yabanci", "surum", "commit", "dosya_degisti", "dosya_eksik",
         "dosya_fazla", "yok"])
def test_denetim_yayin_icin_nedenini_adiyla_yazar(tmp_path, dagitim, neden, soz):
    d, dosyalar = dagitim
    m = d / um.MANIFEST_NAME
    if neden != "imzasiz":
        t = YABANCI if neden == "yabanci" else BIRINCI
        mi.add_signature(m, t.public_key(), t.sign(um.pre_authentication_encoding(
            um.PAYLOAD_TYPE, um.open_envelope(m.read_bytes())[0])))
    liste = dosyalar[1::2]
    if neden == "dosya_degisti":
        (d / DMG).write_bytes(ICERIK[:-1] + b"X")
    elif neden == "dosya_eksik":
        liste = liste[:1]
    elif neden == "dosya_fazla":
        (d / "ek.json").write_text("{}")
        liste = liste + ["any:%s" % (d / "ek.json")]
    elif neden == "yok":
        m = d / "baska.json"
    hatalar, _ = mi.check(m, "3.2.1" if neden == "surum" else "3.2.0",
                          ("d" if neden == "commit" else "c") * 40, liste,
                          (("primary", ""),) if neden == "yuva_bos" else YUVALAR)
    assert len(hatalar) == 1 and soz in hatalar[0], hatalar


# ---------------------------------------------------------------------------
# Y — yayın betiği ve kapı (gerçek betikler, sahte depo, gh vekili)
# ---------------------------------------------------------------------------

def _yayin_deposu(tmp_path, sbom=True, yuvali=True):
    """test_v306_yayin_sureci tezgâhı + imza aracı + sınama anahtarlı kaynak."""
    import shutil
    from tests.test_v306_yayin_sureci import SAHTE_SURUM, _git, _yayin_tezgahi
    kok, kayit, bin_dizin, _ = _yayin_tezgahi(tmp_path)
    (kok / "hrma" / "utils").mkdir()
    (kok / "tools").mkdir()
    (kok / "hrma" / "utils" / "__init__.py").write_text("")
    for ad in ("ed25519.py", "update_manifest.py"):
        shutil.copy(DEPO / "hrma" / "utils" / ad, kok / "hrma" / "utils" / ad)
    shutil.copy(DEPO / "tools" / "manifest_imzala.py", kok / "tools")
    # Kaynakta yayının gerçek anahtarı var: sınama kendi anahtarını (ya da boş yuvayı) koyar.
    hedef = kok / "hrma" / "utils" / "update_manifest.py"
    yeni, n = re.subn(r'\("primary", "[0-9a-f]*"\)', '("primary", "%s")' % (
        BIRINCI.public_key().hex() if yuvali else ""), hedef.read_text(encoding="utf-8"))
    assert n == 1
    hedef.write_text(yeni, encoding="utf-8")
    if sbom:
        for p in ("macOS", "Windows"):
            (kok / "dist" / ("HRMA-%s-%s.sbom.json" % (SAHTE_SURUM, p))).write_text("{}")
    _git(kok, "add", "-A", "hrma", "tools")
    _git(kok, "commit", "-q", "-m", "imza")
    anahtar = tmp_path / "gizli.pem"
    anahtar.write_text(BIRINCI.to_pem())
    anahtar.chmod(0o600)
    return kok, kayit, bin_dizin, _git(kok, "rev-parse", "HEAD"), "dosya:%s" % anahtar


def _yayinla(monkeypatch, kok, bin_dizin, **ortam):
    from tests.test_v306_yayin_sureci import _kostur
    for k in ("KURU", "IMZA_ANAHTARI"):
        monkeypatch.delenv(k, raising=False)
    for k, v in ortam.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("PYTHON", sys.executable)
    return _kostur(kok, bin_dizin)


def test_yayin_betigi_uretir_imzalar_yukler_kuru_kosu_distte_iz_birakmaz(tmp_path, monkeypatch):
    from tests.test_v306_yayin_sureci import SAHTE_SURUM, _yayin_cagrisi
    kok, kayit, bin_dizin, head, anahtar = _yayin_deposu(tmp_path)
    # Kapı vekili kendisine verilen manifesti görür.
    (kok / "packaging" / "release_gate.sh").write_text(
        '#!/bin/bash\ncp "$HRMA_MANIFEST" "%s/kapidaki.json"\n' % kayit)
    once = {p.name: p.read_bytes() for p in (kok / "dist").iterdir()}
    kuru = _yayinla(monkeypatch, kok, bin_dizin, KURU="1", IMZA_ANAHTARI=anahtar)
    assert kuru.returncode == 0, kuru.stdout + kuru.stderr
    assert _yayin_cagrisi(kayit) is None
    assert {p.name: p.read_bytes() for p in (kok / "dist").iterdir()} == once
    komut = kuru.stdout.split("çalıştırılacak komut:\n", 1)[1].splitlines()[0]
    r = _yayinla(monkeypatch, kok, bin_dizin, IMZA_ANAHTARI=anahtar)
    assert r.returncode == 0, r.stdout + r.stderr
    cagri = _yayin_cagrisi(kayit)
    adlar = [Path(x).name for x in cagri if x.startswith(str(kok / "dist"))]
    assert adlar == ["HRMA-Setup-%s-macOS.dmg" % SAHTE_SURUM, "HRMA-Setup-%s.exe" % SAHTE_SURUM,
                     "HRMA-%s-macOS.sbom.json" % SAHTE_SURUM,
                     "HRMA-%s-Windows.sbom.json" % SAHTE_SURUM, um.MANIFEST_NAME]
    ayrik = subprocess.run(["bash", "-c", "printf '%s\\n' " + komut], capture_output=True, text=True)
    assert ayrik.stdout.splitlines()[1:] == cagri, "kuru koşunun yazdığı komut yayınınkinden farklı"
    # Yüklenen manifesti güncelleyicinin kendi kuralları da kabul eder.
    m, _ = um.verify_envelope((kok / "dist" / um.MANIFEST_NAME).read_bytes(), um.trusted_keys(YUVALAR))
    assert m["commit"] == head and len(m["files"]) == 4
    assert BIRINCI._bytes.hex() not in kuru.stdout + kuru.stderr + r.stdout + r.stderr


@pytest.mark.parametrize("neden", ["anahtar_yok", "paket_kapidan_sonra_degisti", "yabanci_anahtar"])
def test_yayin_betigi_imza_tutmazsa_yayinlamaz(tmp_path, monkeypatch, neden):
    from tests.test_v306_yayin_sureci import SAHTE_SURUM, _yayin_cagrisi
    kok, kayit, bin_dizin, _, anahtar = _yayin_deposu(tmp_path)
    if neden == "anahtar_yok":
        anahtar = "dosya:%s" % (tmp_path / "yok.pem")
    elif neden == "yabanci_anahtar":
        (tmp_path / "gizli.pem").write_text(YABANCI.to_pem())
    else:
        (kok / "packaging" / "release_gate.sh").write_text(
            '#!/bin/bash\nprintf x >> "%s"\n' % (kok / "dist" / ("HRMA-Setup-%s.exe" % SAHTE_SURUM)))
    r = _yayinla(monkeypatch, kok, bin_dizin, IMZA_ANAHTARI=anahtar)
    assert r.returncode == 1 and "yayın YOK" in r.stdout, r.stdout + r.stderr
    assert _yayin_cagrisi(kayit) is None


def _kapi_islevi(*adlar):
    betik = (DEPO / "packaging" / "release_gate.sh").read_text(encoding="utf-8")
    return "\n".join(re.search(r"^%s\(\) *\{.*?(?:^\}|\})\n" % ad, betik, re.M | re.S).group(0)
                     for ad in adlar)


@pytest.mark.parametrize("neden,soz", [
    (None, "GECTI imzalı manifest: v9.9.9"), ("manifest_yok", "manifesti yok"),
    ("sbom_yok", "yayınlanacak dosya yok"), ("yuva_bos", "KEY_SLOTS boş"),
    ("commit", "beklenen eeeeeeee"), ("imza", "bad_signature"), ("exe", "aynı değil")],
    ids=["saglam", "manifest_yok", "sbom_yok", "yuva_bos", "commit", "imza", "exe"])
def test_kapi_imzali_manifesti_denetler(tmp_path, monkeypatch, neden, soz):
    from tests.test_v306_yayin_sureci import SAHTE_SURUM
    kok, _, bin_dizin, head, anahtar = _yayin_deposu(
        tmp_path, sbom=neden != "sbom_yok", yuvali=neden != "yuva_bos")
    d = kok / "dist"
    dosyalar = ["macos:dist/HRMA-Setup-%s-macOS.dmg" % SAHTE_SURUM,
                "windows:dist/HRMA-Setup-%s.exe" % SAHTE_SURUM,
                "any:dist/HRMA-%s-macOS.sbom.json" % SAHTE_SURUM,
                "any:dist/HRMA-%s-Windows.sbom.json" % SAHTE_SURUM]
    if neden not in ("manifest_yok", "sbom_yok"):
        govde = mi.build_manifest(SAHTE_SURUM, head, [
            mi.file_entry(x.replace("dist/", str(d) + "/")) for x in dosyalar], "3.1.0")
        mi.write_envelope(d / um.MANIFEST_NAME, govde, [(um.key_id(BIRINCI.public_key()), (
            YABANCI if neden == "imza" else BIRINCI).sign(
                um.pre_authentication_encoding(um.PAYLOAD_TYPE, govde)))])
    if neden == "exe":
        (d / ("HRMA-Setup-%s.exe" % SAHTE_SURUM)).write_bytes(b"sahte exf")
    govde = ('set -uo pipefail\nHATA=0\nbasarili() { echo "GECTI $1"; }\n'
             'basarisiz() { echo "KALDI $1"; HATA=1; }\n%s\nimzali_manifest_denetle "$@"\nexit $HATA\n'
             % _kapi_islevi("imzali_manifest_denetle"))
    r = subprocess.run(["bash", "-c", govde, "kapi", "dist/" + um.MANIFEST_NAME, *dosyalar],
                       cwd=kok, capture_output=True, text=True, timeout=60, env=dict(
                           os.environ, SRC=str(kok), PY=sys.executable, VERSION=SAHTE_SURUM,
                           YEREL="e" * 40 if neden == "commit" else head))
    assert soz in r.stdout and r.returncode == (0 if neden is None else 1), r.stdout + r.stderr


def test_kapi_denetimleri_betikte_cagriliyor():
    """İşlevin varlığı yetmez: kapı onları gerçekten çağırmalı."""
    betik = (DEPO / "packaging" / "release_gate.sh").read_text(encoding="utf-8")
    assert re.search(r'^imzali_manifest_denetle "\$MANIFEST_YOL" "macos:\$DMG_YOL" '
                     r'"windows:\$EXE_YOL"', betik, re.M)
    assert len(re.findall(r"^\s*kod_ozeti_denetle ", betik, re.M)) == 2


# ---------------------------------------------------------------------------
# B — BUILD_INFO.json kod özeti
# ---------------------------------------------------------------------------

def _paket_agaci(tmp_path):
    """Paketteki app/ gibi: hrma'nın gerçek alt kümesi + köken kaydı."""
    import shutil
    app = tmp_path / "app"
    (app / "hrma" / "utils").mkdir(parents=True)
    (app / "hrma" / "__init__.py").write_text('__version__ = "9.9.9"\n')
    (app / "hrma" / "utils" / "__init__.py").write_text("")
    (app / "hrma" / "veri.json").write_text('{"a": 1}\n')
    for ad in ("result_identity.py", "build_info.py"):
        shutil.copy(DEPO / "hrma" / "utils" / ad, app / "hrma" / "utils" / ad)
    (app / "BUILD_INFO.json").write_text(json.dumps(
        {"schema": 1, "version": "9.9.9", "sha": "a" * 40}))
    return app


def _koken(app, komut):
    return subprocess.run([sys.executable, "-B", str(app / "hrma" / "utils" / "build_info.py"), komut,
                           "--uygulama-koku", str(app)], capture_output=True, text=True, timeout=60)


def test_kod_ozeti_kayda_yazilir_kimligin_hesapladigiyla_ayni(tmp_path):
    from hrma.utils import build_info as bi
    app = _paket_agaci(tmp_path)
    assert _koken(app, "denetle").returncode == 1               # henüz yazılmadı
    r = _koken(app, "yaz")
    assert r.returncode == 0, r.stderr
    kayit = json.loads((app / "BUILD_INFO.json").read_text())
    assert kayit["sha"] == "a" * 40, "var olan alan kayboldu"
    kimlik = subprocess.run(
        [sys.executable, "-B", "-c", "from hrma.utils import result_identity as r;"
         "print(r._read_code_fingerprint('hrma'))"], cwd=app, capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(app)))
    assert kimlik.stdout.strip() == kayit["code_fingerprint"], kimlik.stderr
    assert bi.embedded_code_fingerprint("9.9.9", str(app)) == kayit["code_fingerprint"]
    assert _koken(app, "denetle").returncode == 0
    (app / "hrma" / "veri.json").write_text('{"a": 2}\n')       # paket kayıttan sonra değişti
    assert _koken(app, "denetle").returncode == 1


@pytest.mark.parametrize("degisen", [
    {"version": "9.9.8"}, {"code_fingerprint_method": "hrma-code-fingerprint/0"},
    {"code_fingerprint": "ZZ"}, {"code_fingerprint": None}, None],
    ids=["surum", "yontem", "bicim", "bos", "bozuk_kayit"])
def test_uymayan_kayda_guvenilmez(tmp_path, degisen):
    from hrma.utils import build_info as bi
    kayit = {"version": "9.9.9", "code_fingerprint": "ab" * 8,
             "code_fingerprint_method": bi.FINGERPRINT_METHOD}
    yol = tmp_path / "BUILD_INFO.json"
    yol.write_text(json.dumps(kayit))
    assert bi.embedded_code_fingerprint("9.9.9", str(tmp_path)) == "ab" * 8
    yol.write_text("{bozuk" if degisen is None else json.dumps(dict(kayit, **degisen)))
    assert bi.embedded_code_fingerprint("9.9.9", str(tmp_path)) is None


def test_baska_agacin_ozeti_kayda_yazilmaz(tmp_path):
    """--uygulama-koku'nda hrma yoksa çalışan ağacın özeti yazılmamalı."""
    from hrma import __version__
    (tmp_path / "BUILD_INFO.json").write_text(json.dumps({"version": __version__}))
    r = subprocess.run([sys.executable, "-B", str(DEPO / "hrma" / "utils" / "build_info.py"), "yaz",
                        "--uygulama-koku", str(tmp_path)], capture_output=True, text=True,
                       timeout=60, env=dict(os.environ, PYTHONPATH=str(DEPO)))
    assert r.returncode == 2 and "ölçülen ağaç" in r.stderr and "code_fingerprint" not in (tmp_path / "BUILD_INFO.json").read_text()
