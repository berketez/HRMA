#!/bin/bash
# HRMA ÖN KAPI — aday kesmeden ÖNCE yerelde koşar (3.1.0; Berke 20 Kas 2026).
#
# Yayın kapısının (packaging/release_gate.sh) yerine GEÇMEZ. Amacı, CI'da
# ~33 dk sonra görülecek ürün dışı kırmızıları (depoyu tarayan bekçi, atlama
# bütçesi, adı/terimi/listeyi kilitleyen test) dakikalar içinde göstermek.
#
# Kullanım:
#   bash tools/on_kapi.sh             # CI'da kızarmış testler + tarayan bekçiler
#   DUZEY=dosya bash tools/on_kapi.sh # CI'da kızarmış dosyaların BÜTÜNÜ (uzun)
#   KABUL_UI=1  bash tools/on_kapi.sh # + yerel tarayıcı düğümleri (kabul_ui)
#   YALNIZ_LISTE=1 bash tools/on_kapi.sh  # hiçbir test koşmadan listeyi yazar
#
# Liste elle yazılmaz: tools/on_kapi_liste.py CI günlüklerinin kaydından ve
# test kaynağından türetir. FAIL-CLOSED: liste ya da bütçe üretilemezse kapı
# KAPALI. Hiçbir şey göndermez, etiket açmaz, izlenen dosyaya yazmaz.
set -uo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
cd "$SRC" || exit 2
PY="${PYTHON:-python3}"
DUZEY="${DUZEY:-test}"
CALISMA="$(mktemp -d -t hrma_on_kapi.XXXXXX)" || exit 2
trap 'rm -rf "$CALISMA"' EXIT
DUSEN=0
T0="$(date +%s)"
gecen() { echo "$(( $(date +%s) - T0 )) sn"; }

echo "── 1/3  Liste (CI kırmızıları + depoyu tarayan bekçiler; düzey: $DUZEY)"
if ! "$PY" -W ignore tools/on_kapi_liste.py liste --duzey "$DUZEY" \
        --arg-yaz "$CALISMA/arg.txt" >"$CALISMA/liste.txt" \
   || ! grep -q '^tests/' "$CALISMA/arg.txt" \
   || grep -qv '^tests/' "$CALISMA/arg.txt"; then
    # Boş satır da "liste" değildir: argümansız pytest BÜTÜN takımı koşar.
    echo "  KALDI  liste üretilemedi — ÖN KAPI KAPALI"
    exit 2
fi
if [ "${YALNIZ_LISTE:-0}" = "1" ]; then cat "$CALISMA/liste.txt"; exit 0; fi
tail -2 "$CALISMA/liste.txt" | sed 's/^/  /'
echo "  ($(gecen))"

# Atlama bütçesi testten ÖNCE: saniyeler sürer, en sık unutulan kırmızı budur.
echo "── 2/3  Atlama bütçesi (yerel hesap)"
if "$PY" -W ignore tools/on_kapi_liste.py butce; then
    echo "  GEÇTİ ($(gecen))"
else
    echo "  KALDI ($(gecen))"
    DUSEN=$((DUSEN + 1))
fi

echo "── 3/3  Testler"
ISARET="not agir_canli_uc and not kabul_ui"
[ "${KABUL_UI:-0}" = "1" ] && ISARET="not agir_canli_uc"
# Dosyalar verilir; düğümü tools/on_kapi_liste.py eklentisi seçer.
cut -d: -f1 "$CALISMA/arg.txt" | sort -u >"$CALISMA/dosya.txt"
HRMA_ON_KAPI_ARG="$CALISMA/arg.txt" "$PY" -m pytest -q -p no:cacheprovider \
    -p tools.on_kapi_liste -m "$ISARET" --durations=10 \
    --junitxml="$CALISMA/rapor.xml" "@$CALISMA/dosya.txt" 2>&1 | tee "$CALISMA/pytest.log"
RC="${PIPESTATUS[0]}"
# Çıkış kodu tek başına yetmez: raporsuz ya da sıfır testli koşu yeşil sayılmaz.
OZET="$("$PY" - "$CALISMA/rapor.xml" <<'PYEOF'
import sys
import xml.etree.ElementTree as ET
try:
    t = ET.parse(sys.argv[1]).getroot().find("testsuite")
    n = int(t.get("tests"))
    d = int(t.get("failures")) + int(t.get("errors"))
    print("%d test, %d düşen, %d atlanan" % (n, d, int(t.get("skipped"))))
    sys.exit(0 if n > int(t.get("skipped")) and d == 0 else 1)
except Exception as h:                      # noqa: BLE001 - raporsuz koşu KALDI
    print("test raporu okunamadı: %s" % h)
    sys.exit(1)
PYEOF
)"
RAPOR_RC=$?
if [ "$RC" -eq 0 ] && [ "$RAPOR_RC" -eq 0 ]; then
    echo "  GEÇTİ  $OZET"
else
    echo "  KALDI  $OZET (pytest çıkış $RC)"
    DUSEN=$((DUSEN + 1))
fi

echo
if [ "$DUSEN" -eq 0 ]; then
    echo "ÖN KAPI AÇIK — aday kesilebilir (toplam $(gecen))"
    exit 0
fi
echo "ÖN KAPI KAPALI — $DUSEN adım kaldı (toplam $(gecen)); aday kesmeyin"
exit 1
