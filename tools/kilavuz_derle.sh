#!/usr/bin/env bash
# kilavuz_derle.sh — kullanım kılavuzlarını TEK KAYNAKTAN (docs/user_guide/*.tex) üretir ve
# uygulamanın açtığı ikizleri (hrma/static/docs/) aynı baytlarla yeniler (ÖH kılavuz dalgası, OH-D31-03 / OH-D21-07).
#   tools/kilavuz_derle.sh            # TR + EN derle, ikizleri kopyala, md5 eşitliğini doğrula
#   tools/kilavuz_derle.sh --deneme DİZİN  # DİZİN'e derler, depodaki PDF'lere dokunmaz
#   tools/kilavuz_derle.sh --kontrol  # derlemeden yalnız ikizlerin eşit olup olmadığını raporla (yayın kapısı)
# Gereksinim: xelatex (MacTeX/TeX Live). CI'da koşmaz (xelatex yok); yerel yayın kapısı adımıdır.
set -euo pipefail
KOK="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"; cd "$KOK"
KAYNAK=docs/user_guide; IKIZ=hrma/static/docs
DOSYALAR=(HRMA-Kullanma-Kilavuzu-TR HRMA-User-Guide-EN)
kontrol() {
  rc=0
  for d in "${DOSYALAR[@]}"; do
    a="$KAYNAK/$d.pdf"; b="$IKIZ/$d.pdf"
    if [ ! -f "$a" ] || [ ! -f "$b" ]; then echo "EKSİK: $a ya da $b"; rc=1; continue; fi
    ma=$(md5 -q "$a"); mb=$(md5 -q "$b")
    if [ "$ma" = "$mb" ]; then echo "EŞİT  $d.pdf ($(stat -f %z "$a") B, md5 $ma)"; else echo "FARKLI $d.pdf: kaynak $ma / ikiz $mb"; rc=1; fi
  done
  return $rc
}
if [ "${1:-}" = "--kontrol" ]; then kontrol; exit $?; fi
command -v xelatex >/dev/null || { echo "xelatex yok"; exit 2; }
DENEME=""
if [ "${1:-}" = "--deneme" ]; then DENEME="${2:?--deneme bir dizin ister}"; mkdir -p "$DENEME"; CIKTI="$(cd "$DENEME" && pwd)"
else CIKTI="$(mktemp -d -t kilavuz-derle)"; fi
kusur=0
for d in "${DOSYALAR[@]}"; do
  echo "== $d"
  # Geçişler: içindekiler + çapraz başvurular. En az 2; "Rerun" uyarısı
  # kalmayana dek, en çok 4 (18 Kas 2026: OTO tabloları yeniden üretilince
  # 2. geçiş "Label(s) may have changed. Rerun" verdi — içindekiler sayfa
  # numarası kayabilirdi).
  gecis=0
  while :; do
    gecis=$((gecis + 1))
    (cd "$KAYNAK" && xelatex -interaction=nonstopmode -halt-on-error -output-directory="$CIKTI" "$d.tex" > "$CIKTI/$d.$gecis.log" 2>&1) \
      || { echo "DERLEME HATASI ($d, geçiş $gecis): $(grep -m1 -E '^!' "$CIKTI/$d.$gecis.log" || true)"; tail -20 "$CIKTI/$d.$gecis.log"; exit 3; }
    if [ "$gecis" -ge 2 ] && ! grep -q 'Rerun' "$CIKTI/$d.$gecis.log"; then break; fi
    if [ "$gecis" -ge 4 ]; then echo "UYARI ($d): 4 geçişten sonra hâlâ 'Rerun' uyarısı"; break; fi
  done
  # sayfa sayısı (bilgi)
  n=$(tr -d '\n' < "$CIKTI/$d.$gecis.log" | grep -oE '\([0-9]+ pages' | tail -1 | tr -d '(' || true)
  # dizgi kapısı: taşan satır, kopuk başvuru, yazı tipinde olmayan harf, eksik görüntü
  g="$CIKTI/$d.$gecis.log"
  tasan=$(grep -c '^Overfull' "$g" || true); kopuk=$(grep -c 'Warning: Reference.*undefined' "$g" || true)
  harf=$(grep -c 'Missing character' "$g" || true); goruntu=$(grep -c 'File .* not found' "$g" || true)
  echo "   geçiş: $gecis; taşan satır $tasan, kopuk başvuru $kopuk, eksik harf $harf, eksik görüntü $goruntu"
  [ "$tasan$kopuk$harf$goruntu" = 0000 ] || { kusur=1; grep -E '^Overfull|undefined|Missing character|not found' "$g" | head -20; }
  if [ -n "$DENEME" ]; then echo "   deneme: $CIKTI/$d.pdf ($(stat -f %z "$CIKTI/$d.pdf") B, $n)"; continue; fi
  [ "$kusur" = 0 ] || { echo "   dizgi kusuru var; PDF depoya yazılmadı"; exit 4; }
  cp "$CIKTI/$d.pdf" "$KAYNAK/$d.pdf"; cp "$CIKTI/$d.pdf" "$IKIZ/$d.pdf"
  echo "   yazıldı: $KAYNAK/$d.pdf + $IKIZ/$d.pdf ($n)"
done
if [ -n "$DENEME" ]; then exit "$kusur"; fi
kontrol
echo "geçici dizin: $CIKTI (log'lar)"
