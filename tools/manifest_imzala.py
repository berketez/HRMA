#!/usr/bin/env python3
"""Sürüm manifestini üretir, imzalar ve denetler (3.1.0, G-5).

Biçim ve doğrulama kuralları: ``hrma/utils/update_manifest.py``. Bu dosya
gizli anahtarla çalışan TEK koddur ve pakete girmez.

    # Bir kez (Berke): iki anahtar, iki ayrı yerde
    python3 tools/manifest_imzala.py anahtar-uret --hedef zincir:hrma-yayin
    python3 tools/manifest_imzala.py anahtar-uret --hedef dosya:/Volumes/YEDEK/hrma-yedek.pem
    # Her sürümde (packaging/publish_release.sh IMZA_ANAHTARI ile kendisi çağırır):
    python3 tools/manifest_imzala.py uret --surum 3.1.0 --commit <sha> \\
        --dosya macos:dist/….dmg --dosya windows:dist/….exe --cikti dist/HRMA-release-manifest.json
    python3 tools/manifest_imzala.py imzala --manifest … --anahtar zincir:hrma-yayin
    python3 tools/manifest_imzala.py denetle --manifest … --surum 3.1.0 --commit <sha> --dosya …
    # Çevrimdışı makine / donanım anahtarı: mesajı ver, 64 baytlık ham imzayı al
    python3 tools/manifest_imzala.py mesaj --manifest … --cikti mesaj.bin
    openssl pkeyutl -sign -rawin -inkey gizli.pem -in mesaj.bin -out imza.bin
    python3 tools/manifest_imzala.py imza-ekle --manifest … --imza imza.bin --acik-anahtar <hex>

GİZLİ ANAHTAR KURALLARI
  - Ekrana, günlüğe, hata iletisine ve SÜREÇ ARGÜMANINA yazılmaz (``ps`` her
    kullanıcıya argümanları gösterir). Anahtar Zinciri'ne standart girdiyle verilir.
  - Git çalışma ağacının içine yazılmaz, içinden okunmaz.
  - Dosya izni 0600'dan genişse okunmaz.
Dosya biçimi PKCS#8 PEM'dir (RFC 8410): ``openssl`` da okur, yani anahtar bu
betiğe bağlı kalmaz.

Çıkış: 0 tamam · 1 denetim tutmadı · 2 iş yapılamadı (kullanım, dosya, anahtar).
"""

from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import json
import os
import pathlib
import re
import secrets
import stat
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hrma.utils import ed25519, update_manifest as um  # noqa: E402

#: PKCS#8 zarfı: SEQUENCE { 0, { OID 1.3.101.112 }, OCTET STRING { OCTET STRING(32) } }
#: (RFC 8410 §7); ardından 32 baytlık tohum gelir.
PKCS8_PREFIX = bytes.fromhex("302e020100300506032b657004220420")
KEYCHAIN_ACCOUNT = "hrma-release-signing"
#: macOS Anahtar Zinciri aracı; testler vekil verir (kullanıcının zincirine dokunulmaz).
SECURITY_TOOL = os.environ.get("HRMA_SECURITY_TOOL", "/usr/bin/security")


class SigningError(RuntimeError):
    """İş yapılamadı; ileti gizli anahtar taşımaz."""


class Seed:
    """32 baytlık gizli tohum. ``repr``/``str`` değeri göstermez."""

    __slots__ = ("_bytes",)

    def __init__(self, data):
        if len(data) != 32:
            raise SigningError("gizli anahtar 32 bayt değil")
        self._bytes = bytes(data)

    def __repr__(self):
        return "<Seed: gizli>"

    __str__ = __repr__

    def _expand(self):
        digest = hashlib.sha512(self._bytes).digest()
        scalar = int.from_bytes(digest[:32], "little")
        scalar &= (1 << 254) - 8
        scalar |= 1 << 254
        return scalar, digest[32:]

    def public_key(self):
        """RFC 8032 §5.1.5."""
        return ed25519.point_compress(ed25519.point_mul(self._expand()[0], ed25519.BASE))

    def sign(self, message):
        """RFC 8032 §5.1.6; üretilen imza dönmeden önce doğrulanır."""
        scalar, prefix = self._expand()
        public_key = self.public_key()
        r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % ed25519.L
        r_bytes = ed25519.point_compress(ed25519.point_mul(r, ed25519.BASE))
        s = (r + ed25519.challenge(r_bytes, public_key, message) * scalar) % ed25519.L
        signature = r_bytes + s.to_bytes(32, "little")
        if not ed25519.verify(public_key, message, signature):
            raise SigningError("üretilen imza kendi anahtarıyla doğrulanmadı")
        return signature

    def to_pem(self):
        text = base64.b64encode(PKCS8_PREFIX + self._bytes).decode("ascii")
        return "-----BEGIN PRIVATE KEY-----\n%s\n-----END PRIVATE KEY-----\n" % text

    @classmethod
    def from_pem(cls, text):
        m = re.search(r"-----BEGIN PRIVATE KEY-----\s+([A-Za-z0-9+/=\s]+?)\s*"
                      r"-----END PRIVATE KEY-----", text)
        try:
            data = base64.b64decode("".join(m.group(1).split()), validate=True) if m else b""
        except ValueError:
            data = b""
        if len(data) != len(PKCS8_PREFIX) + 32 or not data.startswith(PKCS8_PREFIX):
            raise SigningError("anahtar PKCS#8 biçiminde bir Ed25519 gizli anahtarı değil")
        return cls(data[len(PKCS8_PREFIX):])


# ---------------------------------------------------------------------------
# Anahtar kaynakları
# ---------------------------------------------------------------------------

def _inside_git(path):
    folder = pathlib.Path(path).expanduser().resolve().parent
    return any((parent / ".git").exists() for parent in (folder, *folder.parents))


def _split_source(source):
    kind, _, name = source.partition(":")
    if kind not in ("zincir", "dosya") or not name:
        raise SigningError("anahtar kaynağı 'zincir:<hizmet>' ya da 'dosya:<yol>' olmalı")
    if kind == "zincir" and not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", name):
        raise SigningError("zincir hizmet adı yalnız harf, rakam, nokta, alt çizgi ve tire taşır")
    return kind, name


def _security(arguments, stdin=None):
    try:
        return subprocess.run([SECURITY_TOOL, *arguments], input=stdin, text=True,
                              capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SigningError("Anahtar Zinciri aracı çalışmadı (%s)" % type(exc).__name__) from None


def load_seed(source):
    """Kaynaktan gizli tohum. Hata iletisi içerik taşımaz."""
    kind, name = _split_source(source)
    if kind == "zincir":
        r = _security(["find-generic-password", "-s", name, "-a", KEYCHAIN_ACCOUNT, "-w"])
        if r.returncode != 0:
            raise SigningError("Anahtar Zinciri'nde '%s' okunamadı (çıkış %d)" % (name, r.returncode))
        text = r.stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{64}", text):
            raise SigningError("Anahtar Zinciri'ndeki '%s' kaydı beklenen biçimde değil" % name)
        return Seed(bytes.fromhex(text))
    path = pathlib.Path(name).expanduser()
    if _inside_git(path):
        raise SigningError("gizli anahtar bir git ağacının içinde duruyor; oradan okunmaz: %s" % path)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & 0o077:
            raise SigningError("anahtar dosyasının izni %04o; 0600 olmalı: %s" % (mode, path))
        text = path.read_text(encoding="ascii", errors="replace")
    except OSError as exc:
        raise SigningError("anahtar dosyası okunamadı: %s (%s)" % (path, exc.strerror)) from None
    return Seed.from_pem(text)


def store_seed(source, seed):
    kind, name = _split_source(source)
    if kind == "zincir":
        if _security(["find-generic-password", "-s", name, "-a", KEYCHAIN_ACCOUNT]).returncode == 0:
            raise SigningError("Anahtar Zinciri'nde '%s' zaten var; üstüne yazılmaz" % name)
        # 'security -i' komutu standart girdiden okur: gizli değer argümana girmez.
        # -T "": hiçbir uygulama sormadan okuyamaz, her imzada parola istenir.
        r = _security(["-i"], stdin='add-generic-password -s "%s" -a "%s" -T "" -w "%s"\n' % (
            name, KEYCHAIN_ACCOUNT, seed._bytes.hex()))
        if r.returncode != 0:
            raise SigningError("Anahtar Zinciri'ne yazılamadı (çıkış %d)" % r.returncode)
    else:
        path = pathlib.Path(name).expanduser()
        if _inside_git(path):
            raise SigningError("gizli anahtar git ağacının içine yazılmaz: %s" % path)
        try:
            handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError as exc:
            raise SigningError("anahtar dosyası açılamadı: %s (%s)" % (path, exc.strerror)) from None
        with os.fdopen(handle, "w", encoding="ascii") as out:
            out.write(seed.to_pem())
    if load_seed(source).public_key() != seed.public_key():
        raise SigningError("yazılan anahtar geri okununca farklı çıktı")


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

def file_entry(spec):
    platform, _, name = spec.partition(":")
    path = pathlib.Path(name)
    if platform not in um.FILE_PLATFORMS or not name:
        raise SigningError("--dosya '<platform>:<yol>' olmalı; platform: %s"
                           % ", ".join(um.FILE_PLATFORMS))
    if not path.is_file():
        raise SigningError("dosya yok: %s" % path)
    return {"name": path.name, "platform": platform, "size": path.stat().st_size,
            "sha256": um.file_sha256(path)}


def build_manifest(version, commit, files, min_installed, issued_at=None):
    """İmzasız gövde baytları; üretilen gövde doğrulayıcının kurallarından geçer."""
    issued_at = issued_at or datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = json.dumps({
        "schema": um.MANIFEST_SCHEMA, "product": um.PRODUCT, "version": version,
        "tag": "v" + version, "commit": commit, "issued_at": issued_at,
        "min_installed_version": min_installed,
        "files": sorted(files, key=lambda f: f["name"]),
    }, ensure_ascii=True, indent=1, sort_keys=True).encode("ascii")
    um.parse_manifest(body)
    return body


def write_envelope(path, body, signatures):
    text = json.dumps({
        "payloadType": um.PAYLOAD_TYPE,
        "payload": base64.b64encode(body).decode("ascii"),
        "signatures": [{"keyid": k, "sig": base64.b64encode(s).decode("ascii")}
                       for k, s in signatures]}, indent=1) + "\n"
    path = pathlib.Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="ascii")
    os.replace(temporary, path)


def add_signature(path, public_key, signature):
    """İmzayı doğrulayıp ekler; aynı anahtarın eski imzasının yerine geçer."""
    body, signatures = um.open_envelope(pathlib.Path(path).read_bytes())
    if not ed25519.verify(public_key, um.pre_authentication_encoding(um.PAYLOAD_TYPE, body),
                          signature):
        raise SigningError("imza bu açık anahtarla doğrulanmıyor; manifeste eklenmedi")
    keyid = um.key_id(public_key)
    write_envelope(path, body, [x for x in signatures if x[0] != keyid] + [(keyid, signature)])
    return keyid


def check(path, version=None, commit=None, files=(), slots=None):
    """Yayın kapısının denetimi: hata listesi (boş = sağlam) ve özet satırı."""
    keys = um.trusted_keys(slots)
    if not keys:
        return ["KEY_SLOTS boş: programın kaynağında açık anahtar yok "
                "(anahtar-uret çalıştırıp hrma/utils/update_manifest.py'ye yazın)"], ""
    problems = []
    try:
        manifest, signers = um.verify_envelope(pathlib.Path(path).read_bytes(), keys)
    except um.ManifestError as exc:
        return ["imza tutmuyor (%s): %s" % (exc.code, exc.detail)], ""
    except OSError as exc:
        return ["manifest okunamadı: %s" % exc.strerror], ""
    if version and manifest["version"] != version:
        problems.append("sürüm %s, beklenen %s" % (manifest["version"], version))
    if commit and manifest["commit"] != commit:
        problems.append("commit %.8s, beklenen %.8s" % (manifest["commit"], commit))
    listed = {f["name"]: f for f in manifest["files"]}
    for spec in files:
        entry = file_entry(spec)
        found = listed.pop(entry["name"], None)
        if found is None:
            problems.append("%s manifestte yok" % entry["name"])
        elif found != entry:
            problems.append("%s manifesttekiyle aynı değil (%s)" % (entry["name"], ", ".join(
                k for k in sorted(entry) if found[k] != entry[k])))
    if files and listed:
        problems.append("manifestte yayınlanmayan dosya var: %s" % ", ".join(sorted(listed)))
    return problems, "v%s, commit %.8s, %d dosya, imzalayan yuva: %s, tarih %s" % (
        manifest["version"], manifest["commit"], len(manifest["files"]), ", ".join(signers),
        manifest["issued_at"])


# ---------------------------------------------------------------------------
# Komutlar
# ---------------------------------------------------------------------------

def _print_public(public_key):
    print("açık anahtar : %s" % public_key.hex())
    print("anahtar adı  : %s" % um.key_id(public_key))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    alt = ap.add_subparsers(dest="komut", required=True)
    p = alt.add_parser("anahtar-uret", help="yeni gizli anahtar; ekrana yalnız açık yarısı yazılır")
    p.add_argument("--hedef", required=True, help="zincir:<hizmet> | dosya:<yol>")
    p = alt.add_parser("acik-anahtar", help="gizli anahtarın açık yarısı")
    p.add_argument("--anahtar", required=True)
    p = alt.add_parser("uret", help="imzasız manifest")
    p.add_argument("--surum", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--dosya", action="append", required=True, metavar="PLATFORM:YOL")
    p.add_argument("--en-dusuk", default="3.0.0",
                   help="üstüne otomatik kurulabilen en düşük sürüm (varsayılan: %(default)s)")
    p.add_argument("--cikti", required=True)
    p = alt.add_parser("imzala")
    p.add_argument("--manifest", required=True)
    p.add_argument("--anahtar", required=True)
    p = alt.add_parser("mesaj", help="dışarıda imzalanacak baytlar")
    p.add_argument("--manifest", required=True)
    p.add_argument("--cikti", required=True)
    p = alt.add_parser("imza-ekle", help="dışarıda üretilmiş 64 baytlık imza")
    p.add_argument("--manifest", required=True)
    p.add_argument("--imza", required=True)
    p.add_argument("--acik-anahtar", required=True)
    p = alt.add_parser("denetle", help="programın kaynağındaki anahtarlarla denetler")
    p.add_argument("--manifest", required=True)
    p.add_argument("--surum")
    p.add_argument("--commit")
    p.add_argument("--dosya", action="append", default=[], metavar="PLATFORM:YOL")
    p = alt.add_parser("goster", help="gövdeyi yazar (imzayı DENETLEMEZ)")
    p.add_argument("--manifest", required=True)
    a = ap.parse_args(argv)
    try:
        if a.komut == "anahtar-uret":
            seed = Seed(secrets.token_bytes(32))
            store_seed(a.hedef, seed)
            print("gizli anahtar yazıldı: %s" % a.hedef)
            _print_public(seed.public_key())
            print("Açık anahtarı hrma/utils/update_manifest.py KEY_SLOTS yuvasına yazın.")
        elif a.komut == "acik-anahtar":
            _print_public(load_seed(a.anahtar).public_key())
        elif a.komut == "uret":
            body = build_manifest(a.surum, a.commit, [file_entry(d) for d in a.dosya], a.en_dusuk)
            write_envelope(a.cikti, body, [])
            print("manifest üretildi (İMZASIZ): %s" % a.cikti)
        elif a.komut == "imzala":
            seed = load_seed(a.anahtar)
            body, _ = um.open_envelope(pathlib.Path(a.manifest).read_bytes())
            um.parse_manifest(body)
            keyid = add_signature(a.manifest, seed.public_key(), seed.sign(
                um.pre_authentication_encoding(um.PAYLOAD_TYPE, body)))
            print("manifest imzalandı: %s (anahtar %s)" % (a.manifest, keyid))
        elif a.komut == "mesaj":
            body, _ = um.open_envelope(pathlib.Path(a.manifest).read_bytes())
            pathlib.Path(a.cikti).write_bytes(
                um.pre_authentication_encoding(um.PAYLOAD_TYPE, body))
            print("imzalanacak mesaj: %s" % a.cikti)
        elif a.komut == "imza-ekle":
            if not re.fullmatch(r"[0-9a-f]{64}", a.acik_anahtar):
                raise SigningError("açık anahtar 64 onaltılık basamak olmalı")
            keyid = add_signature(a.manifest, bytes.fromhex(a.acik_anahtar),
                                  pathlib.Path(a.imza).read_bytes())
            print("imza eklendi: %s (anahtar %s)" % (a.manifest, keyid))
        elif a.komut == "denetle":
            problems, summary = check(a.manifest, a.surum, a.commit, a.dosya)
            for x in problems:
                print("KALDI  " + x)
            if summary:
                print("manifest: " + summary)
            return 1 if problems else 0
        else:
            body, signatures = um.open_envelope(pathlib.Path(a.manifest).read_bytes())
            print(body.decode("ascii", "replace"))
            print("imzalar: %s (DENETLENMEDİ)" % (", ".join(k for k, _ in signatures) or "yok"))
    except (SigningError, um.ManifestError) as exc:
        print("HATA: %s" % exc, file=sys.stderr)
        return 2
    except OSError as exc:
        print("HATA: %s: %s" % (exc.filename, exc.strerror), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
