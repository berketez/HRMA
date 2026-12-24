"""3.1.0 ürün çözücüsünün kayıtlardaki "bugün" değeri (yeni HTPB çifti, düzeltilmiş kayıtlar).

``tools/hibrit_dogruluk/motor_olcumu.py``'nin yürütücüsünü kullanır; çıktı buradaki
``olcum/urun_310/`` dizinine yazılır (3.0.x ölçümü yerinde kalır). Parçalıdır: aynı komut
kaldığı kayıttan sürer.  ``python urun_olcumu.py taban carmicino_taban cardillo``
"""

import sys

import kayitlar
import motor_olcumu as mo

VARIANTS = ("taban", "carmicino_taban", "cardillo")
DIRECTORY = kayitlar.HERE / "olcum" / "urun_310"


def load():
    out = {}
    for name in VARIANTS:
        path = DIRECTORY / f"{name}.json"
        if path.exists():
            import json
            out.update(json.loads(path.read_text(encoding="utf-8")))
    return out


if __name__ == "__main__":
    mo.OUT_DIR = DIRECTORY
    for name in sys.argv[1:] or VARIANTS:
        while mo.run(name):
            pass
