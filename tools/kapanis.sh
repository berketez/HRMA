#!/usr/bin/env bash
# kapanis.sh — sürüm kapanış zinciri: sayılardan türeyen bütün dosyaları tek komutla yeniler.
#
#   tools/kapanis.sh <ağaç>              # baştan sona
#   tools/kapanis.sh <ağaç> --basla 5    # 5. adımdan sürer (önceki adımların çıktısı ağaçta durmalı)
#   tools/kapanis.sh <ağaç> --yalniz 3,5 # yalnız bu adımlar (düşen koşunun son satırı bunu yazar)
#   tools/kapanis.sh <ağaç> --liste      # adımlar, bağları ve değiştirdikleri dosyalar
#
# Bütün motor sayıları birleştikten SONRA bir kez koşulur. Bağı kalmayan adımlar aynı anda koşar.
# Bir adım düşerse adı ve günlüğünün son satırları yazılır, ona bağlı olanlar atlanır, ötekiler
# sürer, çıkış kodu 1 olur. Ağaca commit atmaz, dosya silmez.
#
# Makine paylaşılıyorsa: KAPANIS_ES en çok kaç adım, KAPANIS_AGIR en çok kaç ağır adım (tarayıcıda
# CFD ve FEA koşanlar) aynı anda koşsun (varsayılan 15 ve 3).
# Ortam: KAPANIS_PYTHON (varsayılan /opt/anaconda3/bin/python), KAPANIS_NATIVE (derlenmiş C++
# çekirdeğinin dizini; verilmezse ağacın kendi kurulumu), KAPANIS_GUNLUK (günlük dizini),
# KAPANIS_SINIR (bir adımın süre sınırı, saniye; varsayılan 1500).
# Gereken: Playwright + Chrome for Testing, xelatex, derlenmiş çekirdek.
# macOS'un bash 3.2'siyle çalışır (ilişkisel dizi yok).
set -uo pipefail
export LC_ALL="${LC_ALL:-en_US.UTF-8}"

kullanim() { sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
[ $# -ge 1 ] || kullanim
AGAC="$(cd "$1" 2>/dev/null && pwd)" || { echo "ağaç yok: $1"; exit 2; }
shift
BASLA=1; YALNIZ=""; LISTE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --basla) BASLA="${2:?--basla bir sayı ister}"; shift 2 ;;
    --yalniz) YALNIZ="${2:?--yalniz adım numarası ister}"; shift 2 ;;
    --liste) LISTE=1; shift ;;
    *) echo "bilinmeyen seçenek: $1"; kullanim ;;
  esac
done
[ -f "$AGAC/hrma/app.py" ] || { echo "HRMA ağacı değil: $AGAC"; exit 2; }
cd "$AGAC"
PY="${KAPANIS_PYTHON:-/opt/anaconda3/bin/python}"
export PYTHONPATH="${KAPANIS_NATIVE:+$KAPANIS_NATIVE:}$AGAC" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BROWSER=echo MPLBACKEND=Agg PYTHONWARNINGS=ignore
KANIT=docs/scofield/raw/OH

# ---------------------------------------------------------------- adımlar
# no | ad | bağlı olduğu adımlar | değiştirdiği dosyalar
ADIMLAR='1|sözlük işaretleri silinir||hrma/static/js/i18n_*.js hrma/static/ui/i18n/i18n_ui*.js
2|örnek hibrit (sayfadan)|1|examples/ tests/support/ornek_arac.json tests/support/kabul_sayfa_yukleri.py
3|örnek katı (sayfadan)|1|examples/ tests/support/ornek_arac.json tests/support/kabul_sayfa_yukleri.py
4|örnek sıvı (sayfadan)|1|examples/ tests/support/ornek_arac.json tests/support/kabul_sayfa_yukleri.py
5|gövde kopyaları ve açılış motorları|2 3 4|tests/ui/veri/govde_*.json hrma/olcum/govdeler.json hrma/static/ui/veri/ornek_cad.json
6|kılavuz: girdi tabloları ve ekran adları|5|docs/user_guide/*.tex docs/scofield/raw/OH/V310/kilavuz-*/*.json
7|kılavuz: örnek sayıları (analizlerle)|6|docs/user_guide/*.tex tests/support/kilavuz_govdeleri.json tests/support/kilavuz_analizleri.json
8|kılavuz: eski sayfa sayıları|7|docs/user_guide/*.tex
9|kılavuz görüntüleri, Türkçe|5|docs/user_guide/img/v3_1_0/*_tr.png
10|kılavuz görüntüleri, İngilizce|5|docs/user_guide/img/v3_1_0/*_en.png
11|kılavuz PDF|8 9 10|docs/user_guide/*.pdf hrma/static/docs/*.pdf
12|sürüm notu: değişen sayılar|5|packaging/release_notes_v*.md docs/scofield/raw/OH/V310/belge-sayi/*
13|korelasyon tablosu ve belge sayıları|1|docs/VALIDATION_STATUS.md README.md docs/kapsam/*.md formal/README.md
14|biçimsel ispat satır ipuçları|1|formal/registry.json
15|POST ucu envanteri|1|docs/scofield/raw/OH/D31/fix34/a/post_uclari.json'

adim_1()  { "$PY" tools/kapanis_yardimci.py isaret; }
adim_2()  { ornek hybrid; }
adim_3()  { ornek solid; }
adim_4()  { ornek liquid; }
adim_5()  { "$PY" tools/kapanis_yardimci.py govde && "$PY" -m tests.ui.ornek_cad_uret; }
adim_6()  { "$PY" $KANIT/V310/bit-surum-notu/betik/tablolari_yenile.py && "$PY" tools/ui_adlari.py --yaz; }
adim_7()  { "$PY" docs/user_guide/ornek_sayilari.py --yaz; }
adim_8()  { "$PY" docs/user_guide/guverte_sayilari.py --yaz; }
adim_9()  { "$PY" tools/kilavuz_goruntu.py; }
adim_10() { "$PY" tools/kilavuz_goruntu.py --dil en; }
adim_11() { bash tools/kilavuz_derle.sh; }
adim_12() { "$PY" $KANIT/V310/belge-sayi/once_sonra.py --yaz; }
adim_13() { "$PY" -m hrma.validation.status_report && "$PY" tools/belge_sayilari.py; }
adim_14() { "$PY" formal/check.py --links-only --update-hints; }
adim_15() { "$PY" $KANIT/V310/kirmizi-kapi/betik/post_uc_tazele.py --yaz; }

# Üç motor ayrı süreçte; her biri kendi sunucu portunu ve geçici dizinini açar.
ornek() {
  local port
  port="$("$PY" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
  HRMA_ORNEK_PORT="$port" HRMA_ORNEK_CALISMA="$GUNLUK/ornek-$1" "$PY" examples/generate_examples.py "$1"
}

AGIR_ADIM="7 9 10"
agir() { case " $AGIR_ADIM " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

SAYI=$(printf '%s\n' "$ADIMLAR" | wc -l | tr -d ' ')
# printf %-46s bayt sayar; Türkçe harfte sütun kayar
doldur() { printf '%s%*s' "$1" $(($2 - ${#1})) ''; }
alan() { printf '%s\n' "$ADIMLAR" | sed -n "${1}p" | cut -d'|' -f"$2"; }
if [ "$LISTE" = 1 ]; then
  for n in $(seq 1 "$SAYI"); do
    printf '%2d  %s bağlı: %-7s %s\n' "$n" "$(doldur "$(alan "$n" 2)" 46)" "$(alan "$n" 3)" "$(alan "$n" 4)"
  done
  exit 0
fi
for n in "$BASLA" ${YALNIZ//,/ }; do
  case "$n" in ''|*[!0-9]*) echo "adım numarası sayı olmalı: $n"; exit 2 ;; esac
  [ "$n" -ge 1 ] && [ "$n" -le "$SAYI" ] || { echo "adım 1..$SAYI: $n"; exit 2; }
done

GUNLUK="${KAPANIS_GUNLUK:-$(mktemp -d -t hrma-kapanis)}"
mkdir -p "$GUNLUK"

# --------------------------------------------------------------- ön denetim
# Bir saat sonra düşecek koşu burada düşer: araç, tarayıcı, çekirdek, seyrek ağaçta eksik belge.
"$PY" tools/kapanis_yardimci.py on || exit 2
echo "günlükler: $GUNLUK"

# ------------------------------------------------------------------- koşucu
ZAMAN0=$(date +%s)
hal() { eval "printf '%s' \"\${HAL_$1:-bekliyor}\""; }
hal_yaz() { eval "HAL_$1=\$2"; }
sure() { printf '%d:%02d' $(($1 / 60)) $(($1 % 60)); }
satir() { printf '%s  %2d/%d  %s %6s  %s\n' "$(date +%H:%M:%S)" "$1" "$SAYI" "$(doldur "$(alan "$1" 2)" 46)" "$2" "$3"; }

for n in $(seq 1 "$SAYI"); do
  if [ -n "$YALNIZ" ]; then case ",$YALNIZ," in *",$n,"*) ;; *) hal_yaz "$n" gecildi ;; esac
  elif [ "$n" -lt "$BASLA" ]; then hal_yaz "$n" gecildi; fi
done

COCUK=""
# Her adım kendi süreç grubunda: durdurulunca açtığı sunucu ve tarayıcı da kapanır.
trap 'echo; echo "durduruldu"; for p in $COCUK; do kill -- "-$p" 2>/dev/null; done; exit 130' INT TERM

baslat() {
  local n=$1
  hal_yaz "$n" kosuyor
  eval "T0_$n=$(date +%s)"
  set -m
  # işlemci süresi ayrıca ölçülür: yüklü makinede geçen süre adımın kendi süresi değildir
  ( TIMEFORMAT='%U %S'; { time "adim_$n" 2>&1; echo $? > "$GUNLUK/$n.kod"; } 2> "$GUNLUK/$n.cpu" ) > "$GUNLUK/$n.log" < /dev/null &
  eval "PID_$n=$!"
  COCUK="$COCUK $!"
  set +m
}

DUSEN=0
rm -f "$GUNLUK"/*.kod
while :; do
  suren=0
  for n in $(seq 1 "$SAYI"); do
    case "$(hal "$n")" in
      kosuyor)
        eval "pid=\$PID_$n; t0=\$T0_$n"
        if kill -0 "$pid" 2>/dev/null; then
          suren=1
          if [ $(($(date +%s) - t0)) -gt "${KAPANIS_SINIR:-1500}" ]; then
            kill -- "-$pid" 2>/dev/null
            echo "süre sınırı aşıldı (${KAPANIS_SINIR:-1500} s), adım durduruldu" >> "$GUNLUK/$n.log"
            echo 124 > "$GUNLUK/$n.kod"
          fi
          continue
        fi
        wait "$pid" 2>/dev/null
        kod=$(cat "$GUNLUK/$n.kod" 2>/dev/null || echo "?")
        gecen=$(sure $(($(date +%s) - t0)))
        cpu=$(tail -1 "$GUNLUK/$n.cpu" 2>/dev/null | awk 'NF == 2 && $1 + 0 == $1 { print int($1 + $2 + 0.5) }')
        [ -z "$cpu" ] || gecen="$gecen  işlemci $(sure "$cpu")"
        if [ "$kod" = 0 ]; then
          hal_yaz "$n" tamam; satir "$n" "$gecen" tamam
        else
          hal_yaz "$n" dustu; DUSEN=$((DUSEN + 1))
          satir "$n" "$gecen" "DÜŞTÜ (çıkış $kod): $GUNLUK/$n.log"
          grep -v '^[[:space:]]*$' "$GUNLUK/$n.log" | tail -8 | cut -c1-300 | sed 's/^/          | /'
        fi
        suren=1 ;;
    esac
  done
  for n in $(seq 1 "$SAYI"); do
    [ "$(hal "$n")" = bekliyor ] || continue
    hazir=1; engel=""
    for b in $(alan "$n" 3); do
      case "$(hal "$b")" in
        tamam|gecildi) ;;
        dustu|atlandi) engel="$engel $b" ;;
        *) hazir=0 ;;
      esac
    done
    if [ -n "$engel" ]; then
      hal_yaz "$n" atlandi; DUSEN=$((DUSEN + 1)); satir "$n" "-" "atlandı (bağlı olduğu adım düştü:$engel)"; suren=1
    elif [ "$hazir" = 1 ]; then
      suren=1; kosan=0; kosan_agir=0
      for a in $(seq 1 "$SAYI"); do
        [ "$(hal "$a")" = kosuyor ] || continue
        kosan=$((kosan + 1)); ! agir "$a" || kosan_agir=$((kosan_agir + 1))
      done
      [ "$kosan" -lt "${KAPANIS_ES:-15}" ] || continue
      ! agir "$n" || [ "$kosan_agir" -lt "${KAPANIS_AGIR:-3}" ] || continue
      baslat "$n"
    fi
  done
  [ "$suren" = 1 ] || break
  sleep 1
done

echo "toplam $(sure $(($(date +%s) - ZAMAN0)))"
if [ "$DUSEN" -gt 0 ]; then
  kalan=""
  for n in $(seq 1 "$SAYI"); do
    case "$(hal "$n")" in dustu|atlandi) kalan="$kalan,$n"; echo "  kalan: $n $(alan "$n" 2)" ;; esac
  done
  echo "düzeltince: tools/kapanis.sh $AGAC --yalniz ${kalan#,}"
  exit 1
fi
"$PY" tools/kapanis_yardimci.py degisen
exit 0
