"""Paketin köken kaydı (``BUILD_INFO.json``) ve içindeki kod özeti (3.1.0, A22).

NEDEN. Sonuç kimliği (:mod:`hrma.utils.result_identity`) hesap kodunun
özetini taşır; özet ilk çağrıda ~390 dosya okunarak çıkarılıyor ve diski soğuk
makinede 14 s sürdüğü ölçülmüştü. Pakette kod değişmez: özet derleme sırasında
bir kez hesaplanıp kayda yazılır, program onu okur.

Kayda HANGİ KOŞULDA güvenilir (:func:`embedded_code_fingerprint`): kayıt
programın yanındaki ``BUILD_INFO.json`` olmalı, sürümü çalışan sürümle aynı
olmalı, özetin yöntemi (:data:`FINGERPRINT_METHOD`) bugünkü yöntem olmalı.
Biri tutmazsa ``None`` döner ve çağıran dosyaları okur. Geliştirme ağacında
kayıt yoktur, yani orada davranış değişmez.

Kayıt pakette değiştirilen tek bir ``.py`` dosyasını FARK ETMEZ: o denetim
yayın kapısının ve macOS paket mührünün işidir. Kimlik "hangi sürümün kodu"
sorusunu cevaplar.

Yazma ve denetleme (derleme betikleri ve yayın kapısı)::

    python3 hrma/utils/build_info.py yaz --uygulama-koku <paket>/app
    python3 hrma/utils/build_info.py denetle --uygulama-koku <paket>/app
"""

import json
import os
import re
import sys

BUILD_INFO_NAME = "BUILD_INFO.json"
#: Özetin nasıl alındığı; ``result_identity._read_code_fingerprint`` değişirse
#: sayı artar ve eski kayıtlar kendiliğinden geçersiz kalır.
FINGERPRINT_METHOD = "hrma-code-fingerprint/1"
_FINGERPRINT = re.compile(r"[0-9a-f]{16}")
_MAX_BYTES = 64 * 1024


def app_root():
    """``hrma`` paketinin bulunduğu dizin (pakette ``…/app``)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def read_build_info(root=None):
    """Kayıt sözlüğü; yoksa ya da okunamıyorsa ``None``."""
    try:
        with open(os.path.join(root or app_root(), BUILD_INFO_NAME), "rb") as handle:
            record = json.loads(handle.read(_MAX_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def embedded_code_fingerprint(version, root=None):
    """Derlemede yazılmış kod özeti ya da ``None`` (koşullar modül başlığında)."""
    record = read_build_info(root)
    if (record is None or record.get("version") != version
            or record.get("code_fingerprint_method") != FINGERPRINT_METHOD):
        return None
    value = record.get("code_fingerprint")
    return value if isinstance(value, str) and _FINGERPRINT.fullmatch(value) else None


def _measure(root):
    """``root`` altındaki paketin özeti, programın kendi yöntemiyle.

    Ölçülen ağacın ``hrma``sı içe aktarılmış olmalıdır; başka bir ağacın
    özetini sessizce yazmak kaydı yanlış yapardı.
    """
    from hrma.utils import result_identity
    from hrma import __version__
    loaded = os.path.realpath(os.path.join(os.path.dirname(result_identity.__file__), "..", ".."))
    if loaded != os.path.realpath(root):
        raise RuntimeError("ölçülen ağaç %s, yüklenen hrma %s" % (root, loaded))
    value = result_identity._read_code_fingerprint("hrma")
    if not _FINGERPRINT.fullmatch(value):
        raise RuntimeError("kod özeti çıkarılamadı: %s" % value)
    return value, __version__


def write_code_fingerprint(root):
    """Özeti hesaplayıp var olan kayda ekler; kayıt yoksa hata."""
    record = read_build_info(root)
    if record is None:
        raise RuntimeError("%s yok ya da okunamıyor: %s" % (BUILD_INFO_NAME, root))
    value, version = _measure(root)
    if record.get("version") != version:
        raise RuntimeError("kayıt sürümü %s, paketin sürümü %s" % (record.get("version"), version))
    record.update(code_fingerprint=value, code_fingerprint_method=FINGERPRINT_METHOD)
    path = os.path.join(root, BUILD_INFO_NAME)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(path + ".tmp", path)
    return value


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("komut", choices=("yaz", "denetle"))
    ap.add_argument("--uygulama-koku", required=True, help="paketteki app/ dizini")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.uygulama_koku)
    # Betik dosya olarak koşar: ölçülen ağacın hrma'sı önce gelsin.
    sys.path.insert(0, root)
    try:
        if a.komut == "yaz":
            print("      %s: kod özeti %s" % (BUILD_INFO_NAME, write_code_fingerprint(root)))
            return 0
        value, version = _measure(root)
        stored = embedded_code_fingerprint(version, root)
        print("kod özeti %s, kayıttaki %s" % (value, stored or "YOK"))
        return 0 if stored == value else 1
    except (RuntimeError, ImportError, OSError) as exc:
        print("HATA: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
