#!/usr/bin/env bash
# Yan yük doğrulama koşusu, gecelik: bir komut, 10 saat, sabah özet.
#
#   native/cfd/tools/jet/gece_yan_yuk.sh [çıktı dizini] [saat] [iş parçacığı]
#   varsayılan: ~/HRMA-calisma/yan-yuk/g8_n24 10 8
#
# Aynı komut ertesi gece kaldığı yerden sürdürür (bit-aynı). Durdurmak: çıktı
# dizinine DUR adlı boş dosya. İzlemek: tail -f <dizin>/ilerleme.log
# Sabah: <dizin>/OZET.md. Çıktı dizini deponun DIŞINDA olmalı.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../../.." && pwd)"
OUT="${1:-$HOME/HRMA-calisma/yan-yuk/g8_n24}"; HOURS="${2:-10}"; THREADS="${3:-8}"
export OMP_NUM_THREADS=2 VECLIB_MAXIMUM_THREADS=2 OPENBLAS_NUM_THREADS=2 \
       MKL_NUM_THREADS=2 NUMBA_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="${HRMA_NATIVE_SITE:-$ROOT/native/cfd/build/fast/site}"
PY="${HRMA_PYTHON:-/opt/anaconda3/bin/python}"
KEEP=(); command -v caffeinate >/dev/null 2>&1 && KEEP=(caffeinate -i)
cd "$ROOT"
exec nice -n 10 ${KEEP[@]+"${KEEP[@]}"} "$PY" -m hrma.cfd3d.cases_sideload \
     --out "$OUT" --hours "$HOURS" --n-theta 24 --first-cell 2e-5 --axial-cell 0.4 \
     --threads "$THREADS"
