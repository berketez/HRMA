"""İmzalı sürüm manifesti — güncelleyicinin GitHub'dan bağımsız güven kökü (3.1.0, G-5).

NEDEN. Güncelleyici bugün indirdiği dosyayı GitHub'ın verdiği sha256 özetiyle
karşılaştırıyor (update_checker._run_download). Dosya da özet de aynı yerden
gelir: hesabı ele geçiren kişi ikisini birlikte değiştirir, denetim geçer.
Manifest, sürümün içeriğini hesapta BULUNMAYAN bir gizli anahtarla bağlar;
açık anahtar programın kaynağındadır (:data:`KEY_SLOTS`).

BİÇİM. Sürüm varlıklarından biri: :data:`MANIFEST_NAME`. DSSE zarfı
(https://github.com/secure-systems-lab/dsse/blob/master/protocol.md, okuma
23 Ara 2026)::

    {"payloadType": …, "payload": base64(JSON), "signatures": [{"keyid", "sig"}]}

İmza JSON'un kanonik biçimine değil, gönderilen BAYTLARA atılır
(``PAE(tür, gövde)``); doğrulama gövdeyi yeniden yazmaz, yalnız imzası tutan
baytları ayrıştırır. İmza algoritması Ed25519 (:mod:`hrma.utils.ed25519`).

KARAR SIRASI (:func:`examine_release`):

1. Manifest sürümün dosya listesinde YOK → ``unsigned``: bugünkü davranış
   (GitHub özeti) + ekranda uyarı. :data:`SIGNATURE_POLICY` ``"require"``
   yapılınca bu yol da kapanır.
2. Listede var ama indirilemiyor → ``unavailable``: kurulmaz, yeniden
   denenir. "İmza yok" SAYILMAZ: araya giren biri yalnız bu dosyayı keserek
   denetimi atlatamasın.
3. İmza, sürüm, dosya adı, boyut ya da özetten biri tutmuyor → ``rejected``:
   indirilmez, kurulmaz.
4. Hepsi tutuyor → ``verified``: indirme, manifestteki boyut ve özetle
   denetlenir (GitHub'ınkiyle değil).

ESKİ SÜRÜME DÜŞÜRME ve TEKRAR OYNATMA. İmzalı eski bir manifest hâlâ geçerli
imza taşır; imza tek başına yetmez. İki kural: sürüm kurulu olandan yeni
olmalı; ve bu bilgisayarın daha önce gördüğü en yüksek imzalı sürümden geri
gidilemez (:data:`TRUST_STATE_NAME`). İkincisinin sonucu: yayından geri
çekilen sürümün yerine DAHA YÜKSEK numara çıkar.

SAAT. Kullanıcının saatine güvenilmez: ``issued_at`` yalnız iki manifestin
sırasını belirler, "süresi doldu" kuralı yoktur. Güncellemeyi gizleyen biri
(kullanıcıyı eski sürümde bırakan) bu yüzden yakalanmaz; kurulan dosyayı
değiştiremez.

Yalnız standart kitaplık kullanır; ağ çağrısını çağıran verir (``fetch``).
"""

import base64
import binascii
import hashlib
import json
import os
import re

from hrma.utils import ed25519

#: Sürüm varlığının adı (yayın betiği ve kapı da bunu okur).
MANIFEST_NAME = "HRMA-release-manifest.json"
#: Zarfın en büyük boyutu (bayt) — HRMA SEÇİMİ; gerçek manifest ~2 KB.
MANIFEST_MAX_BYTES = 64 * 1024
MANIFEST_SCHEMA = "hrma-release-manifest/1"
PRODUCT = "HRMA"
#: DSSE gövde türü: imza başka bir belge için atılmış imzayla karışmasın.
PAYLOAD_TYPE = "application/vnd.hrma.release-manifest+json"

#: Güvenilen açık anahtarlar (64 onaltılık basamak; boş = yuva boş).
#:
#: İKİ YUVA: ``primary`` yayınların imzalandığı anahtar; ``next`` onun yedeği.
#: ``next``in gizli yarısı baştan ayrı yerde saklanır: birinci anahtar
#: kaybolursa ya da ele geçerse sonraki sürüm ``next`` ile imzalanır, kurulu
#: programlar onu zaten tanır. O sürümün kaynağında birinci yuvadaki anahtar
#: kaldırılır, yerine ``next`` geçer ve yeni bir yedek yazılır.
#:
#: Değerleri ``tools/manifest_imzala.py anahtar-uret`` basar. Gizli yarısı
#: DEPOYA GİRMEZ. Yuvalar boşken yayın kapısı kapalıdır (release_gate.sh).
KEY_SLOTS = (
    ("primary", "3abc21b29877d8ba3e6a7d126c9e1b7b50e7d7fc7baf4617d8f2f4a1ee043f64"),
    ("next", ""),
)

#: ``"warn"``: imzasız sürüm uyarıyla kurulabilir (geçiş); ``"require"``:
#: imzasız sürüm kurulmaz. Geçiş bitince elle değiştirilir.
SIGNATURE_POLICY = "warn"
SIGNATURE_POLICIES = ("warn", "require")

#: Görülen en yüksek imzalı sürümün kaydı (Belgeler/HRMA). Bozuk ya da
#: silinmiş kayıt güncellemeyi engellemez; o zaman yalnız "kurulu sürümden
#: yeni" kuralı geçerlidir.
TRUST_STATE_NAME = "hrma_update_trust.json"
TRUST_STATE_SCHEMA = "hrma-update-trust/1"

#: Sürüm dosyasının platformu; ``sys.platform`` → manifest adı.
PLATFORMS = {"darwin": "macos", "win32": "windows", "cygwin": "windows"}
FILE_PLATFORMS = ("macos", "windows", "any")

STATUS_VERIFIED = "verified"
STATUS_UNSIGNED = "unsigned"
STATUS_REJECTED = "rejected"
STATUS_UNAVAILABLE = "unavailable"

_VERSION = re.compile(r"(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2,3}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}")
_UTC = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
                  r"T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\dZ")

_MANIFEST_FIELDS = {"schema", "product", "version", "tag", "commit",
                    "issued_at", "min_installed_version", "files"}
_FILE_FIELDS = {"name", "platform", "size", "sha256"}

#: Kod → kullanıcıya gösterilen cümle. Kod makine içindir, cümle ekran için.
MESSAGES = {
    "ok": {
        "en": "The release signature is valid.",
        "tr": "Sürümün imzası geçerli."},
    "unsigned": {
        "en": "This release is not signed. HRMA can only compare the "
              "download with the checksum published on GitHub.",
        "tr": "Bu sürüm imzalı değil. HRMA indirilen dosyayı yalnız "
              "GitHub'da yayımlanan özetle karşılaştırabilir."},
    "no_trusted_key": {
        "en": "This copy of HRMA carries no signing key, so the release "
              "signature could not be checked. The download is only compared "
              "with the checksum published on GitHub.",
        "tr": "Bu HRMA kopyasında imza anahtarı yok; sürümün imzası "
              "denetlenemedi. İndirilen dosya yalnız GitHub'da yayımlanan "
              "özetle karşılaştırılır."},
    "signature_required": {
        "en": "This release is not signed, so it will not be installed.",
        "tr": "Bu sürüm imzalı olmadığı için kurulmayacak."},
    "manifest_unreachable": {
        "en": "The release signature could not be downloaded, so the update "
              "was not started. Check the connection and try again.",
        "tr": "Sürümün imzası indirilemedi, bu yüzden güncelleme "
              "başlatılmadı. Bağlantıyı denetleyip yeniden deneyin."},
    "manifest_url": {
        "en": "The release signature comes from an unexpected address. The "
              "update will not be installed.",
        "tr": "Sürümün imzası beklenmeyen bir adresten geliyor. Güncelleme "
              "kurulmayacak."},
    "malformed": {
        "en": "The release signature file is damaged. The update will not be "
              "installed.",
        "tr": "Sürümün imza dosyası bozuk. Güncelleme kurulmayacak."},
    "too_large": {
        "en": "The release signature file is larger than expected. The "
              "update will not be installed.",
        "tr": "Sürümün imza dosyası beklenenden büyük. Güncelleme "
              "kurulmayacak."},
    "unknown_key": {
        "en": "The release is signed with a key HRMA does not know. The "
              "update will not be installed.",
        "tr": "Sürüm HRMA'nın tanımadığı bir anahtarla imzalanmış. "
              "Güncelleme kurulmayacak."},
    "bad_signature": {
        "en": "The release signature is not valid: the release may have been "
              "altered. The update will not be installed.",
        "tr": "Sürümün imzası tutmuyor: sürüm değiştirilmiş olabilir. "
              "Güncelleme kurulmayacak."},
    "wrong_release": {
        "en": "The signature belongs to another release. The update will not "
              "be installed.",
        "tr": "İmza başka bir sürüme ait. Güncelleme kurulmayacak."},
    "not_newer": {
        "en": "The signed release is not newer than the installed version. "
              "It will not be installed.",
        "tr": "İmzalı sürüm kurulu sürümden yeni değil. Kurulmayacak."},
    "replayed": {
        "en": "An older release is being offered than one this computer has "
              "already seen. It will not be installed.",
        "tr": "Bu bilgisayarın daha önce gördüğünden eski bir sürüm "
              "sunuluyor. Kurulmayacak."},
    "installed_too_old": {
        "en": "This release cannot be installed automatically over the "
              "installed version. Download it from the release page and "
              "install it manually.",
        "tr": "Bu sürüm, kurulu sürümün üstüne otomatik kurulamıyor. Sürüm "
              "sayfasından indirip elle kurun."},
    "file_not_listed": {
        "en": "The installer is not listed in the release signature. The "
              "update will not be installed.",
        "tr": "Kurulum dosyası sürümün imzalı listesinde yok. Güncelleme "
              "kurulmayacak."},
    "size_mismatch": {
        "en": "The size of the installer does not match the signed release. "
              "The update will not be installed.",
        "tr": "Kurulum dosyasının boyutu imzalı sürümle uyuşmuyor. "
              "Güncelleme kurulmayacak."},
    "digest_mismatch": {
        "en": "The content of the installer does not match the signed "
              "release. The update will not be installed.",
        "tr": "Kurulum dosyasının içeriği imzalı sürümle uyuşmuyor. "
              "Güncelleme kurulmayacak."},
}


class ManifestError(ValueError):
    """Manifest kabul edilmedi. ``code``: :data:`MESSAGES` anahtarı."""

    def __init__(self, code, detail):
        super().__init__("%s: %s" % (code, detail))
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------------------
# Zarf ve imza
# ---------------------------------------------------------------------------

def pre_authentication_encoding(payload_type, body):
    """DSSE PAE: ``"DSSEv1" SP LEN(tür) SP tür SP LEN(gövde) SP gövde``."""
    kind = payload_type.encode("utf-8")
    return b"DSSEv1 %d %s %d %s" % (len(kind), kind, len(body), body)


def key_id(public_key):
    """Anahtarın kısa adı: SHA-256'sının ilk 16 basamağı."""
    return hashlib.sha256(public_key).hexdigest()[:16]


def trusted_keys(slots=None):
    """Dolu yuvalar: ``{keyid: (yuva adı, 32 bayt açık anahtar)}``.

    Yuvada geçersiz bir değer varsa ``ValueError``: yazım yanlışı sessizce
    "anahtar yok" sayılırsa program imzayı denetlemeyi bırakırdı.
    """
    keys = {}
    for slot, text in (KEY_SLOTS if slots is None else slots):
        if not text:
            continue
        if not re.fullmatch(r"[0-9a-f]{64}", text) or not ed25519.valid_public_key(
                bytes.fromhex(text)):
            raise ValueError("key slot %r does not hold a valid Ed25519 public key" % slot)
        public_key = bytes.fromhex(text)
        if key_id(public_key) in keys:
            raise ValueError("key slot %r repeats another slot" % slot)
        keys[key_id(public_key)] = (slot, public_key)
    return keys


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ManifestError("malformed", "field %r is repeated" % key)
        out[key] = value
    return out


def _strict_json(data, what):
    """Yinelenen alan, NaN/Inf ve ondalık sayı taşımayan JSON nesnesi."""
    def refuse(text):
        raise ManifestError("malformed", "%s holds the number %s" % (what, text[:32]))
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicates,
                           parse_constant=refuse, parse_float=refuse)
    except ManifestError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ManifestError("malformed", "%s is not JSON (%s)" % (what, type(exc).__name__))
    if not isinstance(value, dict):
        raise ManifestError("malformed", "%s is not a JSON object" % what)
    return value


def _b64(text, what):
    if not isinstance(text, str):
        raise ManifestError("malformed", "%s is not text" % what)
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise ManifestError("malformed", "%s is not base64" % what)


def open_envelope(raw):
    """Zarfı ayrıştırır, imzayı DENETLEMEZ: ``(gövde baytları, [(keyid, imza)])``."""
    if len(raw) > MANIFEST_MAX_BYTES:
        raise ManifestError("too_large", "more than %d bytes" % MANIFEST_MAX_BYTES)
    envelope = _strict_json(raw, "envelope")
    if set(envelope) != {"payloadType", "payload", "signatures"}:
        raise ManifestError("malformed", "unexpected envelope fields %s" % sorted(envelope))
    if envelope["payloadType"] != PAYLOAD_TYPE:
        raise ManifestError("malformed", "unexpected payload type")
    body = _b64(envelope["payload"], "payload")
    listed = envelope["signatures"]
    if not isinstance(listed, list):
        raise ManifestError("malformed", "signatures is not a list")
    signatures = []
    for item in listed:
        if not isinstance(item, dict) or set(item) != {"keyid", "sig"} \
                or not isinstance(item["keyid"], str):
            raise ManifestError("malformed", "unexpected signature fields")
        signatures.append((item["keyid"], _b64(item["sig"], "signature")))
    return body, signatures


def verify_envelope(raw, keys):
    """İmzası tutan gövdeyi ayrıştırır: ``(manifest, imzalayan yuvaların adları)``.

    En az bir güvenilen anahtarın imzası bulunmalı ve güvenilen anahtar adına
    atılmış HER imza tutmalıdır. Tanınmayan anahtarın imzası yok sayılır
    (anahtar değişiminde manifest iki imza taşır; eski program yenisini bilmez).
    """
    body, signatures = open_envelope(raw)
    message = pre_authentication_encoding(PAYLOAD_TYPE, body)
    signers = []
    for keyid, signature in signatures:
        if keyid not in keys:
            continue
        slot, public_key = keys[keyid]
        if not ed25519.verify(public_key, message, signature):
            raise ManifestError("bad_signature", "key %s (%s)" % (keyid, slot))
        signers.append(slot)
    if not signers:
        raise ManifestError("unknown_key", "no signature by a trusted key; found: %s"
                            % (", ".join(k[:32] for k, _ in signatures) or "none"))
    return parse_manifest(body), signers


def _require(ok, what):
    if not ok:
        raise ManifestError("malformed", what)


def parse_manifest(body):
    """Gövdeyi ayrıştırır ve her alanın türünü, biçimini denetler."""
    m = _strict_json(body, "manifest")
    _require(set(m) == _MANIFEST_FIELDS, "manifest fields differ: %s"
             % sorted(set(m) ^ _MANIFEST_FIELDS))
    text = ("schema", "product", "version", "tag", "commit", "issued_at",
            "min_installed_version")
    _require(all(isinstance(m[k], str) for k in text), "a text field is not text")
    _require(m["schema"] == MANIFEST_SCHEMA, "unknown schema")
    _require(m["product"] == PRODUCT, "another product")
    _require(_VERSION.fullmatch(m["version"]), "version")
    _require(m["tag"] == "v" + m["version"], "tag is not v<version>")
    _require(_VERSION.fullmatch(m["min_installed_version"]), "min_installed_version")
    _require(_COMMIT.fullmatch(m["commit"]), "commit")
    _require(_UTC.fullmatch(m["issued_at"]), "issued_at")
    files = m["files"]
    _require(isinstance(files, list) and files, "files is empty")
    for f in files:
        _require(isinstance(f, dict) and set(f) == _FILE_FIELDS, "file fields")
        _require(isinstance(f["name"], str) and _FILE_NAME.fullmatch(f["name"]), "file name")
        _require(f["platform"] in FILE_PLATFORMS, "file platform")
        _require(type(f["size"]) is int and f["size"] > 0, "file size")
        _require(isinstance(f["sha256"], str) and _SHA256.fullmatch(f["sha256"]), "file sha256")
    names = [f["name"].lower() for f in files]
    _require(len(set(names)) == len(names), "a file name is repeated")
    return m


# ---------------------------------------------------------------------------
# Sürüm kuralları
# ---------------------------------------------------------------------------

def _version_key(text):
    """Sürüm çekirdeği, dört bileşene tamamlanmış (``3.1.0-beta`` → 3.1.0.0)."""
    core = re.match(r"\d+(?:\.\d+){0,3}", text or "")
    if not core:
        raise ManifestError("malformed", "version %.40r has no numeric core" % (text,))
    parts = [int(n) for n in core.group(0).split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def trust_state_path():
    from hrma.utils import self_install
    return os.path.join(os.path.dirname(self_install.update_log_path()),
                        TRUST_STATE_NAME)


def read_trust_state(path=None):
    """``(en yüksek imzalı sürüm, issued_at)`` ya da ``None``."""
    try:
        with open(path or trust_state_path(), "rb") as handle:
            state = json.loads(handle.read(MANIFEST_MAX_BYTES).decode("utf-8"))
        if state.get("schema") == TRUST_STATE_SCHEMA and _VERSION.fullmatch(
                state["highest_version"]) and _UTC.fullmatch(state["issued_at"]):
            return state["highest_version"], state["issued_at"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def record_trust_state(manifest, path=None):
    """Doğrulanan sürümü kaydeder (yalnız ileri). Yazılamazsa ``False``."""
    path = path or trust_state_path()
    seen = read_trust_state(path)
    new = (manifest["version"], manifest["issued_at"])
    if seen and (_version_key(seen[0]), seen[1]) >= (_version_key(new[0]), new[1]):
        return True
    temporary = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump({"schema": TRUST_STATE_SCHEMA, "highest_version": new[0],
                       "issued_at": new[1]}, handle)
        os.replace(temporary, path)
        return True
    except OSError:
        try:
            os.remove(temporary)
        except OSError:
            pass
        return False


def check_release(manifest, tag, installed_version, seen=None):
    """Sürüm kuralları: etiket, yenilik, tekrar oynatma. Sırası önemlidir."""
    if manifest["tag"] != tag:
        raise ManifestError("wrong_release", "manifest is for %s, release is %.40s"
                            % (manifest["tag"], tag))
    offered = _version_key(manifest["version"])
    if offered <= _version_key(installed_version):
        raise ManifestError("not_newer", "%s offered, %s installed"
                            % (manifest["version"], installed_version))
    if seen and (offered, manifest["issued_at"]) < (_version_key(seen[0]), seen[1]):
        raise ManifestError("replayed", "%s (%s) offered, %s (%s) already seen" % (
            manifest["version"], manifest["issued_at"], seen[0], seen[1]))


def select_file(manifest, asset, platform):
    """Kurulum dosyasının manifestteki satırı; GitHub'ın bilgisi çelişirse red."""
    wanted = PLATFORMS.get(platform)
    entry = next((f for f in manifest["files"] if f["name"] == asset.get("name")
                  and f["platform"] == wanted), None)
    if entry is None:
        raise ManifestError("file_not_listed", "%.80s (%s)" % (asset.get("name"), wanted))
    if asset.get("size") and asset["size"] != entry["size"]:
        raise ManifestError("size_mismatch", "GitHub reports %s bytes, signed %d"
                            % (asset["size"], entry["size"]))
    digest = str(asset.get("digest") or "").lower()
    if digest.startswith("sha256:") and digest[7:].strip() != entry["sha256"]:
        raise ManifestError("digest_mismatch", "GitHub digest differs from the signed one")
    return entry


def verify_file(path, entry):
    """Diskteki dosya imzalı satırla aynı mı? Değilse :class:`ManifestError`."""
    size = os.path.getsize(path)
    if size != entry["size"]:
        raise ManifestError("size_mismatch", "%d bytes on disk, signed %d" % (size, entry["size"]))
    if file_sha256(path) != entry["sha256"]:
        raise ManifestError("digest_mismatch", "sha256 on disk differs from the signed one")


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Güncelleyicinin sorduğu tek soru
# ---------------------------------------------------------------------------

def _verdict(status, code, blocks, **extra):
    return dict({"status": status, "code": code, "message": MESSAGES[code],
                 "blocks_install": blocks, "file": None, "detail": None}, **extra)


def examine_release(tag, assets, asset, installed_version, platform, fetch,
                    download_prefix, *, slots=None, policy=None, state_path=None):
    """Sürümün imza durumu. Uzaktan gelen hiçbir girdi hata fırlatmaz; yalnız
    kaynaktaki bozuk anahtar yuvası ya da politika ``ValueError`` verir.

    ``assets``: GitHub'ın verdiği varlık listesi; ``asset``: kurulacak dosya
    (``update_checker.pick_asset``). ``fetch(url, sınır)`` en çok sınır + 1
    bayt döndürür. ``download_prefix``: bu deponun indirme öneki.

    Dönüş: ``{status, code, message: {en, tr}, blocks_install, file, detail,
    signed_by, issued_at}``; ``file`` doluysa indirme ONUNLA denetlenir.
    """
    policy = SIGNATURE_POLICY if policy is None else policy
    if policy not in SIGNATURE_POLICIES:
        raise ValueError("unknown signature policy %r" % policy)

    def unsigned(code):
        if policy == "require":
            return _verdict(STATUS_REJECTED, "signature_required", True, detail=code)
        return _verdict(STATUS_UNSIGNED, code, False)

    listed = next((a for a in assets or [] if a.get("name") == MANIFEST_NAME), None)
    if listed is None:
        return unsigned("unsigned")
    keys = trusted_keys(slots)
    if not keys:
        return unsigned("no_trusted_key")
    url = listed.get("browser_download_url") or ""
    if url != "%s%s/%s" % (download_prefix, tag, MANIFEST_NAME):
        return _verdict(STATUS_REJECTED, "manifest_url", True, detail=url[:200])
    try:
        raw = fetch(url, MANIFEST_MAX_BYTES)
    except Exception as exc:
        return _verdict(STATUS_UNAVAILABLE, "manifest_unreachable", True,
                        detail="%s: %s" % (type(exc).__name__, exc))
    try:
        manifest, signers = verify_envelope(raw, keys)
        check_release(manifest, tag, installed_version, read_trust_state(state_path))
        entry = select_file(manifest, asset or {}, platform)
    except ManifestError as exc:
        return _verdict(STATUS_REJECTED, exc.code, True, detail=exc.detail)
    record_trust_state(manifest, state_path)
    too_old = (_version_key(installed_version)
               < _version_key(manifest["min_installed_version"]))
    return _verdict(STATUS_VERIFIED, "installed_too_old" if too_old else "ok", too_old,
                    file=dict(entry), signed_by=signers, issued_at=manifest["issued_at"])
