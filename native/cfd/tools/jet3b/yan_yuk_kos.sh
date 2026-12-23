#!/usr/bin/env bash
# Yan yük doğrulama koşusunu başlatır ya da kaldığı yerden sürdürür.
#
#   native/cfd/tools/jet3b/yan_yuk_kos.sh <çıktı dizini> <saat> [yan_yuk.py seçenekleri]
#   örnek: yan_yuk_kos.sh ~/HRMA-calisma/yan-yuk/n48 10 --n-theta 48
#
# Aynı komut yeniden verilirse son ara kayıttan sürer (bit-aynı). Durdurmak:
# çıktı dizinine DUR adlı boş dosya koyun. İzlemek: tail -f <dizin>/ilerleme.log
#
# - En düşük öncelik (nice 19), 2 iş parçacığı sınırı.
# - Süre bütçesi <saat>; dolunca ara kayıt yazıp çıkar.
# - Beklenmedik çıkışta ara kayıttan en çok 3 kez yeniden başlar.
# - macOS'ta boşta uykuyu engeller (caffeinate); ekranı açık tutmaz.
#
# Ortam: HRMA_NATIVE_SITE (urans3 içeren derleme; varsayılan bu ağacın fast
# yapısı), HRMA_URANS_TREE (unsteady.py'yi içeren ağaç; birleşik ağaçta gerekmez),
# HRMA_YANYUK_KABA (kaba çözüm .npz; verilmezse depodaki, o da yoksa önce koşulur).
set -euo pipefail
if [ "$#" -lt 2 ]; then
  sed -n '2,8p' "$0" >&2; exit 2
fi
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"
OUT="$1"; HOURS="$2"; shift 2
mkdir -p "$OUT"
export OMP_NUM_THREADS=2 VECLIB_MAXIMUM_THREADS=2 OPENBLAS_NUM_THREADS=2 \
       MKL_NUM_THREADS=2 NUMBA_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="${HRMA_NATIVE_SITE:-$ROOT/native/cfd/build/fast/site}:$ROOT"
PY="${HRMA_PYTHON:-/opt/anaconda3/bin/python}"
KEEP=(); command -v caffeinate >/dev/null 2>&1 && KEEP=(caffeinate -i)
LOCK="$OUT/kosu.pid"
if [ -f "$LOCK" ] && kill -0 "$(cat "$LOCK")" 2>/dev/null; then
  echo "RET: bu dizinde koşu sürüyor (PID $(cat "$LOCK"))" >&2; exit 4
fi
echo $$ > "$LOCK"; trap 'rm -f "$LOCK"' EXIT
HAZIR="$ROOT/data/cfd3d_referans/a5/kurulum/kaba_baslangic.npz"
KABA="${HRMA_YANYUK_KABA:-$OUT/yan_yuk_urans_6.npz}"
if [ -z "${HRMA_YANYUK_KABA:-}" ] && [ ! -f "$KABA" ] && [ -f "$HAZIR" ]; then
  KABA="$HAZIR"                      # depodaki hazır kaba çözüm
fi
START=$(date +%s)
if [ ! -f "$KABA" ]; then
  echo "kaba çözüm koşuluyor (1 + 25 dakika)"
  nice -n 19 ${KEEP[@]+"${KEEP[@]}"} "$PY" "$HERE/yan_yuk_kaba.py" sa --attached-to 6 \
       --budget-s 25 --slice-s 25 --cfl 50 --out "$OUT"
  nice -n 19 ${KEEP[@]+"${KEEP[@]}"} "$PY" "$HERE/yan_yuk_kaba.py" urans --attached-to 6 \
       --start "$OUT/yan_yuk_sa_6.npz" --dt 2.5e-6 --budget-s 1500 --out "$OUT"
fi
TRY=0
while :; do
  LEFT=$("$PY" -c "import sys; print(float(sys.argv[1]) - (float(sys.argv[2]) - float(sys.argv[3])) / 3600)" \
         "$HOURS" "$(date +%s)" "$START")
  if "$PY" -c "import sys; sys.exit(0 if float(sys.argv[1]) > 0.002 else 1)" "$LEFT"; then :; else
    echo "süre bütçesi doldu"; exit 0
  fi
  set +e
  nice -n 19 ${KEEP[@]+"${KEEP[@]}"} "$PY" "$HERE/yan_yuk.py" --out "$OUT" --coarse "$KABA" \
       --budget-h "$LEFT" "$@"
  CODE=$?
  set -e
  [ "$CODE" -eq 0 ] && exit 0
  [ "$CODE" -eq 3 ] && exit 3
  TRY=$((TRY + 1))
  if [ "$TRY" -gt 3 ]; then
    echo "üç yeniden başlatma da yetmedi (çıkış $CODE)" >&2; exit "$CODE"
  fi
  echo "çıkış $CODE; ara kayıttan yeniden başlatma $TRY/3"
  sleep 5
done
