#!/bin/bash
# HRMA ÖN KAPI — aday kesmeden ÖNCE yerelde koşar (3.1.0; Berke 20 Kas 2026).
#
# Yayın kapısının (packaging/release_gate.sh) yerine GEÇMEZ. Amacı, CI'da
# ~33 dk sonra görülecek ürün dışı kırmızıları (depoyu tarayan bekçi, atlama
# bütçesi, adı/terimi/listeyi kilitleyen test) dakikalar içinde göstermek.
#
# Kullanım:
#   bash tools/on_kapi.sh             # 15 dk'ya sığan en değerli küme (toplam süre)
#   DK=30 bash tools/on_kapi.sh       # daha uzun süre, daha çok test
#   DUZEY=test bash tools/on_kapi.sh  # CI'da kızarmış testler + tarayanlar (süresiz)
#   DUZEY=dosya bash tools/on_kapi.sh # CI'da kızarmış dosyaların BÜTÜNÜ (uzun)
#   KABUL_UI=1  bash tools/on_kapi.sh # + yerel tarayıcı düğümleri (kabul_ui)
#   YALNIZ_LISTE=1 bash tools/on_kapi.sh  # hiçbir test koşmadan listeyi yazar
#
# Liste elle yazılmaz: tools/on_kapi_liste.py CI kırmızılarının kaydından, test
# kaynağından ve CI'da ölçülmüş test sürelerinden türetir. Süre dolarsa kapı
# YARIM der (çıkış 3): koşan testler yeşil olsa da kalanlar koşmamıştır.
# FAIL-CLOSED: liste ya da bütçe üretilemezse kapı
# KAPALI. Hiçbir şey göndermez, etiket açmaz, izlenen dosyaya yazmaz.
set -uo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
cd "$SRC" || exit 2
PY="${PYTHON:-python3}"
DUZEY="${DUZEY:-sure}"
DK="${DK:-15}"
CALISMA="$(mktemp -d -t hrma_on_kapi.XXXXXX)" || exit 2
trap 'rm -rf "$CALISMA"' EXIT
DUSEN=0
T0="$(date +%s)"
gecen() { echo "$(( $(date +%s) - T0 )) sn"; }

# Seyrek ağaçta docs/ kanıtını isteyen testler toplanamaz; hüküm verilemez.
if [ "$(git config --bool core.sparseCheckout 2>/dev/null)" = "true" ] && [ "${SEYREK:-0}" != "1" ]; then
    echo "ÖN KAPI KAPALI — bu ağaç seyrek çıkarılmış; docs'lu bağlama ağacında koşun"
    echo "  (yine de denemek için SEYREK=1; docs/ kırmızıları ürün kusuru değildir)"
    exit 2
fi

# Bunlardan biri düşerse CI o koşuda hiç test koşmaz; saniyeler sürer.
echo "── 1/4  CI'ın test öncesi denetimleri"
if ! "$PY" -W ignore tools/on_kapi_liste.py on-adimlar >"$CALISMA/adim.txt"; then
    echo "  KALDI  denetim listesi okunamadı — ÖN KAPI KAPALI"
    exit 2
fi
while IFS= read -r KOMUT; do
    # Bilerek tırnaksız: satır "betik seçenek…" biçimindedir.
    # shellcheck disable=SC2086
    if "$PY" -W ignore $KOMUT >"$CALISMA/adim.log" 2>&1 </dev/null; then
        echo "  GEÇTİ  $KOMUT"
    else
        echo "  KALDI  $KOMUT"
        tail -15 "$CALISMA/adim.log" | sed 's/^/    /'
        DUSEN=$((DUSEN + 1))
    fi
done <"$CALISMA/adim.txt"
echo "  ($(gecen))"

echo "── 2/4  Liste (CI kırmızıları + depoyu tarayan bekçiler; düzey: $DUZEY)"
# Liste, bütçe ve pytest'in toplaması için pay: testlere kalan süre DK - 3.
TEST_DK="$(awk -v d="$DK" 'BEGIN { t = d - 3; print (t > 1 ? t : 1) }')"
SECENEK=(--duzey "$DUZEY")
[ "$DUZEY" = "sure" ] && SECENEK+=(--dk "$TEST_DK")
[ -n "${KATSAYI:-}" ] && SECENEK+=(--katsayi "$KATSAYI")
if ! "$PY" -W ignore tools/on_kapi_liste.py liste "${SECENEK[@]}" \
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
echo "── 3/4  Atlama bütçesi (yerel hesap)"
if "$PY" -W ignore tools/on_kapi_liste.py butce; then
    echo "  GEÇTİ ($(gecen))"
else
    echo "  KALDI ($(gecen))"
    DUSEN=$((DUSEN + 1))
fi

echo "── 4/4  Testler"
ISARET="not agir_canli_uc and not kabul_ui"
[ "${KABUL_UI:-0}" = "1" ] && ISARET="not agir_canli_uc"
# Dosyalar verilir; düğümü tools/on_kapi_liste.py eklentisi seçer.
# Sıra korunur: değerli dosya önce koşar, süre dolarsa değersizi kalır.
cut -d: -f1 "$CALISMA/arg.txt" | awk '!g[$0]++' >"$CALISMA/dosya.txt"
if [ "$DUZEY" = "sure" ]; then
    KALAN=$(( $(awk -v d="$DK" 'BEGIN { printf "%d", d * 60 }') - ($(date +%s) - T0) ))
    [ "$KALAN" -lt 60 ] && KALAN=60
    export HRMA_ON_KAPI_SURE_S="$KALAN" HRMA_ON_KAPI_OZET="$CALISMA/ozet.txt"
fi
HRMA_ON_KAPI_ARG="$CALISMA/arg.txt" "$PY" -m pytest -q -p no:cacheprovider \
    -p tools.on_kapi_liste -m "$ISARET" --durations=10 --continue-on-collection-errors \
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
unset HRMA_ON_KAPI_SURE_S HRMA_ON_KAPI_OZET
YARIM=0
if [ -s "$CALISMA/ozet.txt" ]; then
    read -r KOSAN SECILEN <"$CALISMA/ozet.txt"
    if [ "$KOSAN" -lt "$SECILEN" ] && [ "$RAPOR_RC" -eq 0 ]; then YARIM=1; fi
    OZET="$OZET; $KOSAN/$SECILEN seçilen test koştu"
fi
if [ "$YARIM" -eq 1 ]; then
    echo "  SÜRE DOLDU  $OZET"
elif [ "$RC" -eq 0 ] && [ "$RAPOR_RC" -eq 0 ]; then
    echo "  GEÇTİ  $OZET"
else
    echo "  KALDI  $OZET (pytest çıkış $RC)"
    DUSEN=$((DUSEN + 1))
fi

echo
if [ "$DUSEN" -eq 0 ] && [ "$YARIM" -eq 1 ]; then
    echo "ÖN KAPI YARIM — koşanlar yeşil, süre yetmedi (toplam $(gecen)); DK=<dakika> ile uzatın"
    exit 3
fi
if [ "$DUSEN" -eq 0 ]; then
    echo "ÖN KAPI AÇIK — aday kesilebilir (toplam $(gecen))"
    exit 0
fi
echo "ÖN KAPI KAPALI — $DUSEN adım kaldı (toplam $(gecen)); aday kesmeyin"
exit 1
