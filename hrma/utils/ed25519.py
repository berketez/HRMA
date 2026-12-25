"""Ed25519 imza DOĞRULAMASI (RFC 8032 §5.1) — yalnız standart kitaplık.

Güncelleyicinin sürüm manifestini doğrulaması için (hrma/utils/
update_manifest.py). Paketteki bu modül bilerek İMZALAMAZ: gizli anahtarla
çalışan kod yalnız yayın aracındadır (tools/manifest_imzala.py).

NEDEN KENDİ KODUMUZ: pakette `cryptography`/`libsodium` yok; tek bir imza
doğrulaması için ~10 MB yerel kitaplık eklemek yerine RFC'nin yazdığı
aritmetik uygulanır. Doğruluk iki ayakla sınanır: RFC 8032 §7.1 vektörleri
(tests/test_v310_imzali_manifest.py) ve OpenSSL ile rastgele çapraz deneme
(docs/scofield/raw/OH/V310/yayin-guvenlik/).

KURALLAR (RFC 8032'nin izin verdiği en sıkı seçim):

- S ≥ L olan imza reddedilir (§5.1.7 adım 1): aksi hâlde geçerli bir imzadan
  ikinci bir geçerli imza türetilebilir.
- y ≥ p olan nokta kodu reddedilir (§5.1.3 adım 1); x = 0 iken işaret biti 1
  olan kod da (adım 4).
- Denklem çarpansız denetlenir: [S]B = R + [k]A. RFC bunu "yeterli, ama
  zorunlu değil" diye yazar; imzaları yalnız biz ürettiğimiz için gevşek
  (8 çarpanlı) biçime gerek yok.
- Düşük mertebeli açık anahtar reddedilir: öyle bir anahtarla imza mesaja
  bağlı olmaktan çıkar.

Zaman sabitliği aranmaz: doğrulamada gizli veri yoktur.
"""

import hashlib

#: Alan modülü p = 2^255 − 19 (RFC 8032 Tablo 1).
P = 2 ** 255 - 19
#: Grup mertebesi L = 2^252 + 27742317777372353535851937790883648493.
L = 2 ** 252 + 27742317777372353535851937790883648493
#: Eğri sabiti d = −121665/121666 (mod p).
D = -121665 * pow(121666, P - 2, P) % P
#: 2^((p−1)/4): −1'in karekökü (mod p).
SQRT_M1 = pow(2, (P - 1) // 4, P)

PUBLIC_KEY_BYTES = 32
SIGNATURE_BYTES = 64

#: Genişletilmiş homojen koordinat (X, Y, Z, T), x = X/Z, y = Y/Z, xy = T/Z.
IDENTITY = (0, 1, 1, 0)


def point_add(a, b):
    """Nokta toplamı (RFC 8032 §5.1.4)."""
    e1 = (a[1] - a[0]) * (b[1] - b[0]) % P
    e2 = (a[1] + a[0]) * (b[1] + b[0]) % P
    e3 = 2 * a[3] * b[3] * D % P
    e4 = 2 * a[2] * b[2] % P
    e, f, g, h = e2 - e1, e4 - e3, e4 + e3, e2 + e1
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def point_mul(scalar, point):
    """[scalar]·nokta (ikiye katla-topla)."""
    result = IDENTITY
    while scalar > 0:
        if scalar & 1:
            result = point_add(result, point)
        point = point_add(point, point)
        scalar >>= 1
    return result


def point_equal(a, b):
    """Homojen koordinatta eşitlik: x1·z2 = x2·z1 ve y1·z2 = y2·z1."""
    return ((a[0] * b[2] - b[0] * a[2]) % P == 0
            and (a[1] * b[2] - b[1] * a[2]) % P == 0)


def _recover_x(y, sign):
    if y >= P:
        return None
    u, v = (y * y - 1) % P, (D * y * y + 1) % P
    x = u * pow(v, 3, P) * pow(u * pow(v, 7, P), (P - 5) // 8, P) % P
    if (v * x * x - u) % P != 0:
        if (v * x * x + u) % P != 0:
            return None
        x = x * SQRT_M1 % P
    if x == 0 and sign:
        return None
    return P - x if (x & 1) != sign else x


def point_decompress(data):
    """32 bayt → nokta; geçersiz kodda ``None`` (§5.1.3)."""
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % P)


def point_compress(point):
    """Nokta → 32 bayt (§5.1.2)."""
    z_inverse = pow(point[2], P - 2, P)
    x, y = point[0] * z_inverse % P, point[1] * z_inverse % P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


#: Taban noktası B: y = 4/5, x çift (RFC 8032 Tablo 1).
_BASE_Y = 4 * pow(5, P - 2, P) % P
_BASE_X = _recover_x(_BASE_Y, 0)
BASE = (_BASE_X, _BASE_Y, 1, _BASE_X * _BASE_Y % P)


def challenge(r_bytes, public_key, message):
    """k = SHA-512(R ‖ A ‖ M), küçük uçlu tam sayı (mod L)."""
    return int.from_bytes(hashlib.sha512(
        r_bytes + public_key + message).digest(), "little") % L


def valid_public_key(public_key):
    """Anahtar eğride mi, kanonik mi ve düşük mertebeli değil mi?"""
    point = point_decompress(bytes(public_key))
    return point is not None and not point_equal(point_mul(8, point), IDENTITY)


def verify(public_key, message, signature):
    """İmza geçerliyse ``True``. Hiçbir girdi için istisna fırlatmaz."""
    try:
        public_key, message, signature = (
            bytes(public_key), bytes(message), bytes(signature))
    except (TypeError, ValueError):
        return False
    if len(public_key) != PUBLIC_KEY_BYTES or len(signature) != SIGNATURE_BYTES:
        return False
    if not valid_public_key(public_key):
        return False
    r_bytes = signature[:32]
    r_point = point_decompress(r_bytes)
    s = int.from_bytes(signature[32:], "little")
    if r_point is None or s >= L:
        return False
    k = challenge(r_bytes, public_key, message)
    return point_equal(point_mul(s, BASE), point_add(
        r_point, point_mul(k, point_decompress(public_key))))
