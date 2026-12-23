#!/bin/bash
# HRMA ölçüm paketi (macOS): kurulu uygulamanın kendi Python'u ile koşar.
#   bash hrma_olcum.sh <çıktı dizini> [HRMA.app yolu]
set -euo pipefail
HEDEF="${1:-}"
[ -n "$HEDEF" ] || { echo "kullanım: $0 <çıktı dizini> [HRMA.app yolu]"; exit 64; }
RES="${2:-/Applications/HRMA.app}/Contents/Resources"
PY="$RES/python/bin/python3.12"
[ -x "$PY" ] || { echo "HATA: HRMA Python'u bulunamadı: $PY"; exit 9; }
# İmza mührü bozulmasın: pakete __pycache__ yazılmaz.
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$RES/app:$RES/libs"
exec "$PY" -m hrma.olcum --out "$HEDEF"
