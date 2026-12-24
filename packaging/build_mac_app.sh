#!/bin/bash
# HRMA.app + DMG kurucu (macOS arm64)
set -euo pipefail

B="$(cd "$(dirname "$0")" && pwd)"
SRC="$(cd "$B/.." && pwd)"   # depo kökü — betiğin konumundan türetilir
# 2026-08-03: burada sabit "/Users/apple/Desktop/dosyalar/HRMA" yazıyordu.
# Depo /Users/apple/HRMA'ya taşınmıştı; eski yolda yalnız paketleme
# artıkları kalmıştı ve içinde hrma/ ile data/ YOKTU. Yani paketleme
# çalıştırılsaydı boş bir ağaçtan kopyalayacaktı.
# build.noindex: Spotlight ".noindex" ile biten klasörleri indekslemez —
# aksi halde derleme kopyaları Spotlight/Launchpad'de 3 ayrı "HRMA" olarak
# görünüyordu (2026-07-15 şikayeti).
APP="$B/mac/build.noindex/HRMA.app"
RES="$APP/Contents/Resources"

# --- Yerel çekirdekler (3.1.0, A15) -----------------------------------------
# C++ akış (native/cfd) ve tank (native/liquid) çekirdekleri bu makinede,
# paketlenen AĞAÇTAN derlenir; libs/ altına tekerlekten kurulur. FAIL-CLOSED:
# derleme ortamı yoksa macOS paketi ÇIKMAZ (Windows'tan farkı: orada tekerlek
# başka makineden gelir). Bilerek çekirdeksiz paket: HRMA_CEKIRDEKSIZ=1.
# Derleme Python'u: HRMA_NATIVE_PYTHON (varsayılan native/cfd/derle.sh'de).
TEKERLEK_DIZINI="${HRMA_MAC_TEKERLEK_DIZINI:-$B/mac/cekirdek}"

cekirdek_adimi() {   # $1 = paket libs/   $2 = BUILD_INFO.json
    local libs="$1" bilgi="$2" yapi core rc=0
    yapi="$(PYTHONPATH="$SRC" python3 -c 'from hrma.cfd_native import DEFAULT_BUILD; print(DEFAULT_BUILD)')"
    if [ "${HRMA_CEKIRDEKSIZ:-0}" = 1 ]; then
        echo "      HRMA_CEKIRDEKSIZ=1 — yerel çekirdek derlenmedi"
        TEKERLEK_DIZINI="$TEKERLEK_DIZINI.bos"
    else
        for core in cfd liquid; do
            HRMA_NATIVE_BUILD_ROOT="$TEKERLEK_DIZINI/derleme/$core" \
                bash "$SRC/native/$core/derle.sh" "$yapi" --tekerlek "$TEKERLEK_DIZINI" || {
                echo "HATA: native/$core derlenemedi — paket çekirdeksiz ÇIKMAZ."
                echo "      Derleme ortamı: HRMA_NATIVE_PYTHON (pybind11 + scikit-build-core) + cmake."
                echo "      Bilerek çekirdeksiz paket için HRMA_CEKIRDEKSIZ=1."
                return 1
            }
        done
    fi
    python3 "$SRC/tools/cfd_native_platform_olcum.py" paketle --platform macos \
        --dizin "$TEKERLEK_DIZINI" --libs "$libs" --build-info "$bilgi" || rc=$?
    if [ "$rc" = 3 ] && [ "${HRMA_CEKIRDEKSIZ:-0}" = 1 ]; then return 0; fi
    # Eklentilerin kendi (ad-hoc) imzası paketle adımında ölçülür; paket imzası
    # onları ayrıca kaynak mührüne alır ([7/8]).
    return "$rc"
}

case "${1:-}" in
    "") ;;
    --kuru)            # hiçbir şey yazmaz: girdiler ve çekirdek ortamı yerinde mi
        eksik=0
        # Yolun tek kaynağı aşağıdaki [3/8] satırıdır; buradan okunur.
        anaconda="${ANACONDA_SITE:-$(sed -n 's/^ANACONDA_SITE=.*:-\(.*\)}"$/\1/p' "$B/build_mac_app.sh")}"
        for yol in "$B/runtime/pbs-mac.tar.gz" "$SRC/native/cfd/derle.sh" "$SRC/native/liquid/derle.sh" \
                   "$SRC/tools/cfd_native_platform_olcum.py" "$B/requirements_bundle.txt" \
                   "$anaconda/rocketcea"; do
            if [ -e "$yol" ]; then echo "VAR   $yol"; else echo "YOK   $yol"; eksik=1; fi
        done
        NPY="${HRMA_NATIVE_PYTHON:-$HOME/HRMA-calisma/venv-native/bin/python}"
        if "$NPY" -c 'import pybind11, scikit_build_core' 2>/dev/null && command -v cmake >/dev/null; then
            echo "VAR   çekirdek derleme ortamı ($NPY, $(cmake --version | head -1))"
        else
            echo "YOK   çekirdek derleme ortamı ($NPY içinde pybind11 + scikit-build-core, cmake)"; eksik=1
        fi
        for arac in clang codesign install_name_tool rsync; do
            command -v "$arac" >/dev/null && echo "VAR   $arac" || { echo "YOK   $arac"; eksik=1; }
        done
        if [ -z "${HRMA_GMSH_TEKERLEK_MAC:-}" ]; then
            echo "AĞ    gmsh ve pip paketleri derlemede PyPI'dan iner (gmsh için ağsız yol: HRMA_GMSH_TEKERLEK_MAC)"
        elif [ -f "$HRMA_GMSH_TEKERLEK_MAC" ]; then echo "VAR   gmsh tekerleği $HRMA_GMSH_TEKERLEK_MAC"
        else echo "YOK   gmsh tekerleği $HRMA_GMSH_TEKERLEK_MAC"; eksik=1; fi
        # Paket worktree'sindeki yok sayılan artık git status'ta görünmez, pakete girerdi.
        ARTIK="$(git -C "$SRC" ls-files --others hrma data examples | awk '!/__pycache__/ && n++ < 5')"
        [ -z "$ARTIK" ] || { echo "ARTIK izlenmeyen dosya ürün dizininde:"; echo "$ARTIK"; eksik=1; }
        echo "KURU  adımlar: iskelet, Python, libs, yerel kitaplıklar, kaynaklar, BUILD_INFO, yerel çekirdek, lisans, denetim, imza"
        exit "$eksik" ;;
    --yalniz-cekirdek) # tek adım: <libs dizini> <BUILD_INFO.json>
        [ "$#" = 3 ] && [ -d "$2" ] && [ -f "$3" ] || {
            echo "kullanım: $0 --yalniz-cekirdek <libs dizini> <BUILD_INFO.json>"; exit 64; }
        cekirdek_adimi "$2" "$3"; exit $? ;;
    *) echo "bilinmeyen seçenek: $1 (--kuru | --yalniz-cekirdek <libs> <BUILD_INFO.json>)"; exit 64 ;;
esac

# Sürüm tek kaynaktan: hrma/__init__.py
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/hrma/__init__.py")"
[ -n "$VERSION" ] || { echo "HATA: sürüm okunamadı"; exit 1; }
echo "Sürüm: $VERSION"

echo "[1/8] İskelet..."
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RES"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key><string>HRMA</string>
    <key>CFBundleDisplayName</key><string>HRMA</string>
    <key>CFBundleIdentifier</key><string>io.github.berketez.hrma</string>
    <key>CFBundleVersion</key><string>${VERSION}</string>
    <key>CFBundleShortVersionString</key><string>${VERSION}</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleExecutable</key><string>HRMA</string>
    <key>CFBundleIconFile</key><string>icon.icns</string>
    <key>LSMinimumSystemVersion</key><string>12.0</string>
    <key>NSHighResolutionCapable</key><true/>
    <!-- LSUIElement KALDIRILDI (2026-07-14): pencere artık pywebview ile
         süreç içinde açılıyor; uygulama Dock'ta normal görünür. Eski
         "sonsuz zıplama" sorunu sunucunun arka plana atılıp stub'ın hemen
         çıkmasından kaynaklanıyordu; şimdi python ön planda çalışıyor. -->
</dict>
</plist>
PLIST

# Ana çalıştırılabilir GERÇEK arm64 binary olmalı: script olursa macOS
# mimariyi belirleyemeyip "Intel için üretilmiş / Rosetta desteği bitiyor"
# uyarısı basıyor (2026-07-13 tespiti). Stub yalnızca hrma_baslat.sh'ı çağırır.
# 2026-12-24: en eski macOS VERİLMEDEN derlenen stub derleyen makinenin sürümünü
# taşıyordu (yayımlanan 3.0.7'de ölçüldü: minos 27.2; Info.plist 11.0 diyor).
# Değer plist'ten okunur; önbellekteki eski stub kullanılmaz, her derlemede yenilenir.
ALT_MACOS="$(/usr/bin/plutil -extract LSMinimumSystemVersion raw "$APP/Contents/Info.plist")"
clang -arch arm64 -O2 -mmacosx-version-min="$ALT_MACOS" -o "$B/hrma_stub" "$B/hrma_stub.c"
cp "$B/hrma_stub" "$APP/Contents/MacOS/HRMA"
chmod +x "$APP/Contents/MacOS/HRMA"

# hrma_baslat.sh GERÇEKTE Resources/ altında yaşar; MacOS/ altında ona işaret
# eden bir SYMLINK durur (aşağıda). Neden: codesign, Contents/MacOS içindeki
# HER dosyayı "iç içe kod" sayar ve imzasız script bundle imzasını düşürür
# ("code object is not signed at all — In subcomponent ... hrma_baslat.sh",
# 2026-07-30'da gerçek pakette ölçüldü; +x biti kaldırmak da kurtarmıyor).
# Resources'taki kopya CodeResources mührüne hash ile girer (kaybolabilecek
# xattr imzası yok), symlink ise hedef dizgesi olarak mühürlenir. Stub script'i
# /bin/bash ile symlink YOLU üzerinden çağırır; bu sayede SELF_DIR MacOS/ olur
# ve APP_BUNDLE türetimi değişmez. Güncelleme yardımcısı ditto kullanır,
# ditto symlink'i korur (hrma/utils/self_install.py).
cat > "$RES/hrma_baslat.sh" <<'MAIN'
#!/bin/bash
# DİKKAT: Bu script her zaman Contents/MacOS/hrma_baslat.sh SYMLINK'i
# üzerinden çağrılmalı (stub öyle çağırır). Doğrudan Resources yolundan
# çağrılırsa SELF_DIR/APP_BUNDLE türetimi yanlış çıkar.
set -u
SELF_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_BUNDLE="$(dirname "$(dirname "$SELF_DIR")")"
RES="$APP_BUNDLE/Contents/Resources"

find_real_app() {
  local CAND
  for CAND in "/Applications/HRMA.app" "$HOME/Applications/HRMA.app" \
              "$HOME/Desktop/HRMA.app" "$HOME/Downloads/HRMA.app"; do
    if [ -d "$CAND" ]; then echo "$CAND"; return 0; fi
  done
  mdfind "kMDItemFSName == 'HRMA.app'" 2>/dev/null | grep -v AppTranslocation | head -1
}

# DMG içinden veya translocation altından çalıştırıldıysa gerçek kopyaya yönlen
case "$APP_BUNDLE" in
  *AppTranslocation*|/Volumes/*)
    REAL="$(find_real_app)"
    if [ -n "$REAL" ] && [ -d "$REAL" ] && [ "$REAL" != "$APP_BUNDLE" ]; then
      xattr -dr com.apple.quarantine "$REAL" 2>/dev/null || true
      exec open -n "$REAL"
    fi
    osascript -e 'display dialog "Lütfen önce HRMA simgesini Applications (Uygulamalar) klasörüne sürükleyin, sonra oradan açın." buttons {"Tamam"} with icon caution with title "HRMA Kurulum"' >/dev/null 2>&1
    exit 1
    ;;
esac

# İlk onaydan sonra karantinayı temizle (sonraki açılışlar sorunsuz olsun).
# DİKKAT (2026-07-14): xattr -dr 1.4 GB'lık ağacın tamamını tarıyor ve
# açılışı DAKİKALARCA bloklayabiliyordu. Artık yalnızca bundle kökünde
# karantina işareti varsa ve ARKA PLANDA çalışır; açılışı bekletmez.
if xattr -p com.apple.quarantine "$APP_BUNDLE" >/dev/null 2>&1; then
  ( xattr -dr com.apple.quarantine "$APP_BUNDLE" 2>/dev/null || true ) &
fi

PY="$RES/python/bin/python3.12"
LAUNCH="$RES/app/launcher.py"

LOGDIR="$HOME/Library/Logs"
mkdir -p "$LOGDIR"
LOG="$LOGDIR/HRMA.log"

# ÖN PLANDA çalıştır (2026-07-14): pencereyi launcher pywebview ile süreç
# içinde açar; süreç = uygulama ömrü. Splash shim'i sayesinde pencere
# saniyeler içinde görünür, ağır importlar arkada yüklenir.
export PYTHONUNBUFFERED=1
exec "$PY" "$LAUNCH" >> "$LOG" 2>&1
MAIN
# 755: /bin/bash ile çağrıldığı için +x şart değil ama zararı da yok;
# Resources'ta durduğu için codesign onu kod değil kaynak olarak mühürler.
chmod 755 "$RES/hrma_baslat.sh"
ln -s ../Resources/hrma_baslat.sh "$APP/Contents/MacOS/hrma_baslat.sh"

echo "[2/8] Python runtime..."
tar -xzf "$B/runtime/pbs-mac.tar.gz" -C "$RES"   # 'python/' kökünü açar

echo "[3/8] libs..."
# 2026-08-03 (Faz 7 hazırlığı): burada koşulsuz `cp -R "$B/mac/libs"` vardı ve
# `packaging/mac/` dizini DEPODA YOK — betik ilk çalıştırmada tam bu satırda
# ölüyordu, yani macOS paketi hiç üretilemezdi. `mac/libs` bir GİRDİ değil,
# hızlandırma ÖNBELLEĞİdir: aşağıdaki `pip install --target "$RES/libs"`
# adımları dizini zaten sıfırdan doldurur. Varsa kullanılır (kurulum hızlanır),
# yoksa boş dizinle devam edilir. Sonraki `cp -R ... "$RES/libs/"` çağrıları
# hedef dizinin VAR olmasını beklediği için mkdir koşulsuzdur.
mkdir -p "$RES/libs"
if [ -d "$B/mac/libs" ]; then
    cp -R "$B/mac/libs/." "$RES/libs/"
else
    echo "      mac/libs önbelleği yok — libs pinli listeden kurulacak"
fi

# 2026-08-03: bu adım YOKTU ve macOS paketi bu yüzden hiç üretilemiyordu.
# Aşağıdaki pip çağrıları yalnız pywebview/pyobjc/proxy_tools kuruyor; flask,
# numpy, scipy, reportlab, openpyxl gibi ANA bağımlılıkların tamamı
# `mac/libs` önbelleğinden gelmesi bekleniyordu. O dizin depoda yok, yani
# temiz bir makinede derleme 179. satırdaki "HATA: reportlab eksik!"
# denetiminde ölüyordu — ölçüldü.
# Windows tarafı aynı listeyi zaten kullanıyor (build_win_payload.sh:54);
# iki platform artık TEK pinli kaynaktan besleniyor. Önbellek varsa bile
# koşulur: betiğin kendi notu "mac/libs eski bir kopyadan geliyorsa bile bu
# adım güncel tutar" diyor, aynı ilke.
# --- ÖH D19 / altyapi — defter P10B3-15 ------------------------------------
# Anaconda kaynaklı paketler: yol TEK KAYNAK, sürüm PİNLİ, kopya SESSİZ DEĞİL.
# Ölçüldü (once_p10b3_15.json): `/opt/anaconda3/...` yolu 3 yerde sabit
# yazılıydı, sürüm pini yoktu, cantera/ruamel kopyaları `|| true` ile sessizce
# geçiliyordu ve doğrulama yalnız `[ -d ... ]` idi. "Dizin var" ile "doğru
# sürüm, dolu paket" aynı şey değildir.
ANACONDA_SITE="${ANACONDA_SITE:-/opt/anaconda3/lib/python3.12/site-packages}"
ANACONDA_PIN_DOSYASI="${ANACONDA_PIN_DOSYASI:-$B/anaconda_paket_pinleri.txt}"
if [ ! -d "$ANACONDA_SITE" ]; then
    echo "HATA: Anaconda site-packages yok: $ANACONDA_SITE"
    echo "      ANACONDA_SITE ile yolu verin (rocketcea/cantera/ruamel.yaml"
    echo "      macOS arm64 wheel'i PyPI'da YOK, buradan kopyalanıyor)."
    exit 1
fi
if [ ! -f "$ANACONDA_PIN_DOSYASI" ]; then
    echo "HATA: sürüm pin dosyası yok: $ANACONDA_PIN_DOSYASI"
    exit 1
fi

anaconda_pin_surumu() {   # $1 = paket adı -> pinli sürüm (yoksa boş)
    awk -v p="$1" '$0 !~ /^[[:space:]]*#/ && $1 == p { print $2; exit }'         "$ANACONDA_PIN_DOSYASI"
}

anaconda_pin_dogrula() {  # $1 = paket adı; kaynaktaki sürüm pinle aynı mı
    local pkg="$1" pin bulunan ad
    pin="$(anaconda_pin_surumu "$pkg")"
    if [ -z "$pin" ]; then
        echo "HATA: $pkg için sürüm pini yok ($ANACONDA_PIN_DOSYASI) —"
        echo "      pakete hangi sürümün gireceği ÖLÇÜLEMİYOR."
        exit 1
    fi
    bulunan="$(ls -d "$ANACONDA_SITE/$pkg"-*.dist-info 2>/dev/null | head -1)"
    if [ -z "$bulunan" ]; then
        echo "HATA: $pkg dist-info yok ($ANACONDA_SITE) — sürüm ÖLÇÜLEMİYOR,"
        echo "      pinsiz kopya pakete girmez."
        exit 1
    fi
    ad="$(basename "$bulunan")"; ad="${ad#"$pkg"-}"; ad="${ad%.dist-info}"
    if [ "$ad" != "$pin" ]; then
        echo "HATA: $pkg sürümü $ad, pin $pin ($ANACONDA_PIN_DOSYASI)."
        echo "      Pinli olmayan bir denge termokimyası sürümü pakete"
        echo "      giremez: ölçün, pini güncelleyin, parti kaydına yazın."
        exit 1
    fi
    echo "      $pkg $ad (pin doğrulandı)"
}

anaconda_kopya_dogrula() {  # $1 = paket dizini adı; DOLU mu (varlık değil)
    local ad="$1" n
    n="$(find "$RES/libs/$ad" -type f 2>/dev/null | wc -l | tr -d ' ')"
    if [ ! -d "$RES/libs/$ad" ] || [ "${n:-0}" -lt 1 ]; then
        echo "HATA: $ad kopyalanmadı ya da BOŞ ($n dosya) — 'dizin var'"
        echo "      hükmü kazanılmadı."
        exit 1
    fi
    echo "      $ad kopyalandı ($n dosya)"
}

echo "      pinli bağımlılıklar (requirements_bundle.txt)..."
python3 -m pip install --target "$RES/libs" --upgrade \
    --only-binary=:all: -r "$B/requirements_bundle.txt" \
    --no-warn-script-location
# rocketcea: PyPI'da mac wheel yok — çalışan anaconda ortamından kopyala
# (arm64, numpy 1.26.4 uyumlu). Sürüm PİNLİ (P10B3-15).
anaconda_pin_dogrula rocketcea
cp -R "$ANACONDA_SITE/rocketcea" "$RES/libs/"
cp -R "$ANACONDA_SITE/rocketcea-"*.dist-info "$RES/libs/"
anaconda_kopya_dogrula rocketcea
# 2026-12-24: bu kopya Homebrew'un libgfortran'ına mutlak yolla bağlıdır; Homebrew
# gcc'si olmayan Mac'te RocketCEA SESSİZCE yüklenmiyordu (yayımlanan 3.0.7'de
# ölçüldü). Kitaplık paketin içinden (numpy tekerleği) yanına konur.
python3 "$B/kitaplik_yerlestir.py" gfortran --libs "$RES/libs"

# cantera (+ ruamel.yaml bağımlılığı): denge termokimyası, ~17 MB.
# v2.6.2'de eklendi. Bundle'da YOKTU ve eksikliği SESSİZDİ: CombustionAnalyzer
# import hatasında `_fallback_equilibrium_composition`'a düşüyor, o da ürün
# bileşimini itici çiftinden BAĞIMSIZ sabit bir sözlükten veriyordu (LOX/HTPB
# gibi azotsuz bir çiftte bile %54 N2, ortalama molekül ağırlığı her çiftte
# 29,6 g/mol). Ölçülen c* hatası %4,4-13,4 ve kullanıcıya hiçbir uyarı yok.
# Hibrit yanma analizi paneli bu sınıftan beslendiği için hata kullanıcıya
# ulaşıyordu (hrma/app.py:723).
# Windows tarafında requirements_bundle.txt üzerinden geliyor; macOS'ta
# mac/libs önceden hazırlanmış bir dizin olduğu için buraya elle kopyalanır.
# P10B3-15: `|| true` KALKTI — sessiz kopya, sessiz yanlış termokimya demekti.
anaconda_pin_dogrula cantera
anaconda_pin_dogrula ruamel.yaml
for _pkg in cantera ruamel; do
    cp -R "$ANACONDA_SITE/$_pkg"* "$RES/libs/"
done
anaconda_kopya_dogrula cantera
anaconda_kopya_dogrula ruamel

# pywebview (yerel WKWebView penceresi) + pyobjc ailesi — marker sorunu
# yüzünden --no-deps + açık liste (bkz. build_win_payload.sh notu).
# mac/libs eski bir kopyadan geliyorsa bile bu adım güncel tutar.
python3 -m pip install --target "$RES/libs" --no-deps --only-binary=:all: \
    --upgrade \
    pywebview==6.2.1 bottle==0.13.4 \
    pyobjc-core==12.2.1 pyobjc-framework-Cocoa==12.2.1 \
    pyobjc-framework-Quartz==12.2.1 pyobjc-framework-Security==12.2.1 \
    pyobjc-framework-UniformTypeIdentifiers==12.2.1 \
    pyobjc-framework-WebKit==12.2.1 \
    --no-warn-script-location
# proxy_tools: yalnız sdist (saf Python) → --only-binary'siz ayrı kurulur
python3 -m pip install --target "$RES/libs" --no-deps --upgrade \
    proxy_tools==0.1.0 --no-warn-script-location

# build123d + ocp-gordon: requirements_bundle.txt "2. AŞAMA" beyanı (numpy>=2
# deklare ediyorlar, 1.26.4 ile çalışıyorlar) → --no-deps; Windows'ta
# build_win_payload.sh [3/6] aynı pinlerle kuruyor.
# ÖLÇÜLDÜ (15 Eki, v3.0.0 derlemesi): bu adım macOS'ta HİÇ YOKTU.
# test_bundle_mac.sh "No module named 'build123d'" ile durdu; 2.6.26'nın
# .app'inde de build123d yok (yalnız OCP/ocpsvg). Eksiklik SESSİZDİ:
# step_export.py içe aktarımı try/except ile sarıyor, BUILD123D_AVAILABLE
# False oluyor ve macOS'ta STEP dışa aktarımı devre dışı kalıyordu.
# tools/bundle_kapisi.py beyanı iki betiğin BİRLEŞİK metniyle çaprazladığı
# için tek platformdaki eksiği göremiyordu.
python3 -m pip install --target "$RES/libs" --no-deps --only-binary=:all: \
    --upgrade build123d==0.11.1 ocp-gordon==0.2.0 --no-warn-script-location

# gmsh==4.15.1 (3.1.0): 3B gerilmenin CAD parçalarından kurulan ağı. pip --target
# paylaşılan kitaplığı sessizce atladığı için tekerlek doğrudan açılır.
python3 "$B/kitaplik_yerlestir.py" gmsh --platform macos --libs "$RES/libs" \
    ${HRMA_GMSH_TEKERLEK_MAC:+--tekerlek "$HRMA_GMSH_TEKERLEK_MAC"}

# Doğrulama: pywebview'in JS varlıkları olmadan pencere açılışta çöker
# (OC_PythonException: Cannot find JS directory — 2026-07-14 vakası)
[ -d "$RES/libs/webview/js" ] || { echo "HATA: webview/js eksik!"; exit 1; }
# build123d: yokluğu SESSİZ (STEP dışa aktarımı kapanır; yukarıdaki not)
[ -d "$RES/libs/build123d" ] || { echo "HATA: build123d eksik!"; exit 1; }
[ -d "$RES/libs/ocp_gordon" ] || { echo "HATA: ocp_gordon eksik!"; exit 1; }
[ -d "$RES/libs/reportlab" ] || { echo "HATA: reportlab eksik!"; exit 1; }
# openpyxl: /api/export-xlsx — saha hatası 2026-07-20 (bundle'da yoktu)
[ -d "$RES/libs/openpyxl" ] || { echo "HATA: openpyxl eksik!"; exit 1; }
# cantera: yokluğu SESSİZ ve sonuç YANLIŞ (sabit ürün bileşimi, c* %4-13 hata).
# Derleme burada durmalı; kullanıcı uydurma termokimyayla paket almamalı.
# P10B3-15: VARLIK değil İÇERİK + SÜRÜM. Boş bir `cantera/` dizini de
# `[ -d ]` sınamasından geçiyordu; pakete giren sürüm ise hiç ölçülmüyordu.
anaconda_kopya_dogrula cantera
anaconda_kopya_dogrula rocketcea
for _pkg in rocketcea cantera ruamel.yaml; do
    _pin="$(anaconda_pin_surumu "$_pkg")"
    if [ ! -d "$RES/libs/$_pkg-$_pin.dist-info" ]; then
        echo "HATA: $_pkg-$_pin.dist-info pakette yok — pakete giren sürüm"
        echo "      KANITLANAMIYOR (paketten okunamayan sürüm pinli değildir)."
        exit 1
    fi
done

echo "[4/8] Uygulama kaynakları..."
mkdir -p "$RES/app"
rsync -a --exclude='__pycache__' "$SRC/hrma" "$RES/app/"
# Kılavuz ekranı (/yeni/kilavuz) metni PDF'in kaynağından okur; docs/ pakete
# girmediği için .tex dosyaları ve yalnız ANILAN görseller pakete kopyalanır
# (iki dil, ~28 MB). Depoda ikinci kopya tutulmaz.
PYTHONPATH="$SRC" python3 -c "import sys; from hrma.ui_belge import kilavuz_paketle; print('  kılavuz dosyası:', kilavuz_paketle(sys.argv[1]))" "$RES/app/hrma/static/docs/kilavuz"
# v2.6.25: experimental_data.db pakete GİRMEZ (79 MB).
# İçeriği SENTETİKTİR: 11 uydurma kayıt (literatürden esinlenilmiş çalışma
# noktaları + üretilmiş sinüzoid ve tohumlanmış gürültü) ve 12 096 satır
# sahte zaman serisi. Katman v2.5.0'da (G1) emekliye ayrıldı; hiçbir kod
# okumuyor (hrma/validation/experimental_validation.py bilerek boş bir mezar
# taşı). Dosya gitignore'da olduğu için yalnız geliştirme makinesinde duruyor
# ama rsync onu her kuruluma taşıyordu. Bir tablosunda 'facility' kolonu var:
# kullanıcı açsa gerçek bir test tesisinden gelmiş sanır. Gerçek doğrulama
# verisi hrma/data/validation_records/ altında, git'te izleniyor.
rsync -a --exclude='experimental_data.db' "$SRC/data" "$RES/app/"
cp "$B/launcher.py" "$RES/app/launcher.py"
cp "$B/paket_duman.py" "$RES/app/paket_duman.py"   # paketin kendi duman testi

# --- Örnek projeler ---------------------------------------------------------
# 2026-08-03: examples/ HİÇBİR paketleme betiğinde geçmiyordu. Yayınlanan
# v2.6.26 DMG'si mount edilip ölçüldü: .app içinde TEK BİR .hrma yok.
# Oysa examples/README.md kullanıcıya "bu dizindeki dosyaları
# ~/Documents/HRMA/projects'e kopyalayın" diyor — kurulumla gelmeyen bir
# dizini kopyalamasını istiyordu. Örnekler artık pakete girer.
# generate_examples.py da girer: örneği üreten betik yanında durmazsa
# kullanıcı sayının nereden geldiğini göremez.
rsync -a --exclude='__pycache__' "$SRC/examples" "$RES/app/"
# Sayı SABİT YAZILMAZ: depodaki .hrma sayısı ne ise pakette o kadar olmalı.
# Böylece örnek eklenince bekçi güncellenmek zorunda kalmaz ama paketleme
# sırasında bir örnek düşerse derleme durur.
ORNEK_KAYNAK="$(find "$SRC/examples" -maxdepth 1 -name '*.hrma' | wc -l | tr -d ' ')"
ORNEK_PAKET="$(find "$RES/app/examples" -maxdepth 1 -name '*.hrma' | wc -l | tr -d ' ')"
if [ "$ORNEK_KAYNAK" -lt 1 ]; then
    echo "HATA: depoda hiç örnek proje yok (examples/*.hrma) — paket örneksiz çıkardı"; exit 1
fi
if [ "$ORNEK_PAKET" != "$ORNEK_KAYNAK" ]; then
    echo "HATA: örnek proje sayısı tutmuyor (depo $ORNEK_KAYNAK, paket $ORNEK_PAKET)"; exit 1
fi
echo "      örnek proje: $ORNEK_PAKET adet (.hrma) + generate_examples.py"

# Ağaç = depo (iki yönlü): eksik ürün dosyası da, .gitignore'daki artık da durdurur.
python3 "$B/paket_icerik.py" --kaynak "$SRC" --app "$RES/app"

# --- BUILD_INFO.json --------------------------------------------------------
# Paketin İÇİNE gömülen köken kaydı. Neden gerekli: yayın kapısının 3/8 adımı
# ikilinin commit'ten sonra üretildiğini yalnız DOSYA ZAMANINDAN (mtime)
# okuyabiliyordu. mtime hangi AĞAÇTAN derlendiğini söylemez — `touch` bile
# eski bir paketi yeni gösterir. v2.6.25'te ikili, temsil ettiği commit'ten
# 36 dk 51 sn ÖNCE üretilmişti ve bunu hiçbir kontrol yakalamadı.
# Buradaki kayıt kapıda HEAD ile karşılaştırılır (release_gate.sh 3/8).
#
# UYDURMA YASAK: git okunamazsa alan null yazılır ve gerekçesi `*_basis`
# alanında beyan edilir. Derleme bu yüzden ÖLMEZ (git'siz bir dışa aktarımdan
# derleme meşru olabilir) ama kapı sha'sız paketi yayınlatmaz — yani karar
# yayın anında, kanıta bakarak verilir.
python3 - "$RES/app/BUILD_INFO.json" "$VERSION" "$SRC" "macos-arm64" \
         "packaging/build_mac_app.sh" <<'PY'
import datetime
import json
import subprocess
import sys

hedef, surum, kok, platform, betik = sys.argv[1:6]


def git(*argumanlar):
    try:
        p = subprocess.run(['git', '-C', kok, *argumanlar],
                           capture_output=True, text=True, timeout=30)
    except Exception:
        return None
    return p.stdout.strip() if p.returncode == 0 else None


sha = git('rev-parse', 'HEAD')
durum = git('status', '--porcelain')
kayit = {
    'schema': 1,
    'version': surum,
    'platform': platform,
    'builder': betik,
    'sha': sha,
    'sha_basis': ('git rev-parse HEAD, derleme anında (%s)' % betik) if sha
                 else 'ÖLÇÜLEMEDİ: git yok ya da bu ağaç depo değil — sha null',
    'tree_dirty': None if durum is None else bool(durum),
    'tree_dirty_basis': ('git status --porcelain' if durum is not None
                         else 'ÖLÇÜLEMEDİ: git yok ya da bu ağaç depo değil'),
    'built_at_utc': datetime.datetime.now(
        datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
    'built_at_basis': 'derleme makinesinin UTC saati; sıralama içindir, '
                      'köken kanıtı sha alanıdır',
}
with open(hedef, 'w', encoding='utf-8') as f:
    json.dump(kayit, f, ensure_ascii=False, indent=2, sort_keys=True)
    f.write('\n')
print('      BUILD_INFO.json: sha=%s tree_dirty=%s'
      % (kayit['sha'][:8] if kayit['sha'] else 'YOK', kayit['tree_dirty']))
PY
[ -f "$RES/app/BUILD_INFO.json" ] || { echo "HATA: BUILD_INFO.json yazılamadı"; exit 1; }
# Hesap kodunun özeti (3.1.0): program ilk hesapta ~390 dosya okumasın diye
# PAKETTEKİ hrma/ ağacından bir kez hesaplanır ve kayda yazılır. Ağaç bundan
# sonra değişmemelidir (derlenmiş .pyc özete girmez); kapı 3/10 yeniden ölçer.
PYTHONDONTWRITEBYTECODE=1 python3 "$SRC/hrma/utils/build_info.py" yaz --uygulama-koku "$RES/app"

echo "      yerel C++ çekirdekleri (hrma_cfd_native, hrma_liquid_native)..."
cekirdek_adimi "$RES/libs" "$RES/app/BUILD_INFO.json"

# --- Lisans + üçüncü taraf bildirimleri (3.0.6, S1 lisans) ------------------
# Ölçüldü: v3.0.5 paketinde Resources/app altında LICENSE YOKTU; paket
# RocketCEA (GPLv3) ve lisans dosyası taşımayan Open CASCADE (LGPL-2.1)
# kütüphaneleri taşıyordu. Kaynak 3.0.6'dan itibaren GPL-3.0-or-later; GPL
# programla birlikte lisansın da verilmesini şart koşar. Betik libs/ ve app/
# HAZIR olduktan sonra koşar (dist-info'ları tarar) ve FAIL-CLOSED'dur:
# RocketCEA lisansı yoksa ya da bildirimsiz copyleft dağıtım varsa derleme
# DURUR (set -e). Ayrıntı: packaging/lisans_paketle.py
python3 "$B/lisans_paketle.py" --kaynak "$SRC" --app "$RES/app" --libs "$RES/libs"
[ -s "$RES/app/LICENSE" ] || { echo "HATA: LICENSE pakete girmedi"; exit 1; }
if grep '^Review-Pending:' "$RES/app/licenses/THIRD_PARTY_NOTICES.txt"; then
    echo "!! LİSANS: yukarıdaki metin YAYINDAN ÖNCE okunmalı (satır bildirimden okununca kalkar)."
fi
# v2.5.4 kök temizliği: icon.icns artık packaging/ altında
# v2.6.25: iki ayrı simge varlığı — icon.icns TAM TAŞMA (Tahoe kendi karo
# maskesini uygular), icon_runtime.png önceden yuvarlatılmış (launcher
# setApplicationIconImage_ ile verir, o çağrı maskeyi bypass eder).
# Üretimi: python3 packaging/make_icons.py
cp "$B/icon.icns" "$RES/icon.icns"
cp "$B/icon_runtime.png" "$RES/icon_runtime.png"

echo "[5/8] Temizlik..."
rm -rf "$RES/libs/bin" 2>/dev/null || true   # --target'ın script stub'ları gereksiz (kaleido hariç — kontrol edilecek)
rm -rf "$RES/libs/PyObjCTest"                # pyobjc'nin kendi test paketi (16 MB); hiçbir modül istemez

echo "      yerel kitaplık denetimi (paket dışına bağlanan ikili kalmasın)..."
python3 "$B/kitaplik_yerlestir.py" denetle --kok "$APP/Contents"

echo "[6/8] Bytecode ön-derleme (ilk açılışı hızlandırır)..."
# Paketin KENDİ python'u ile derle (magic number uyumu garanti).
# __pycache__ silinmiyor — ilk açılışta pandas/scipy derleme bedeli kalkar.
"$RES/python/bin/python3.12" -m compileall -q -j 0 "$RES/libs" "$RES/app" || true

echo "[7/8] İmza öncesi temizlik + ad-hoc imza..."
# ---------------------------------------------------------------------------
# KÖK NEDEN (2026-07-28 otomatik güncelleme çökmesi):
# Bu codesign çağrısı eskiden `2>/dev/null || true` ile bitiyordu, yani hata
# YUTULUYORDU ve paket İMZASIZ çıkıyordu; 2.6.0/2.6.1/2.6.2 böyle yayınlandı.
# macOS Tahoe sıkılaşınca lsd paketi launch-disabled kaydetti (-67062, "code
# object is not signed at all"), `open` "executable is missing" dedi ve
# güncelleme yardımcısı eski sürüme geri döndü (kanıt: ~/Documents/HRMA/
# hrma_update_log.txt, 28 Tem 02:54).
#
# 2026-07-30 GERÇEK PAKET ölçümleriyle bulunan İKİ ayrı imza engeli:
#   a) iCloud/Finder .app köküne com.apple.FinderInfo yazıyor ve SİLİNSE
#      BİLE milisaniyeler içinde GERİ YAZIYOR (xattr -cr sonrası "temiz"
#      doğrulandı, 30 ms sonra codesign yine "resource fork, Finder
#      information, or similar detritus not allowed" verdi). Bu xattr
#      mühre GİRMEZ; imzada --no-strict ile tolere edilir. --no-strict
#      yalnız bu imza-öncesi detritus denetimini atlar, üretilen imza
#      temiz ağaçtakiyle aynıdır.
#   b) Contents/MacOS içindeki hrma_baslat.sh "iç içe kod" sayılıyordu ve
#      imzasız script bundle imzasını düşürüyordu. Script artık Resources/
#      altında (yukarıda, [1/8] bölümünde) ve MacOS/'ta symlink var.
#
# Artık: kirlilik temizlenir, imza atılır, doğrulanır; herhangi bir adım
# başarısızsa derleme DURUR (set -e). Sessizce imzasız paket bir daha YOK.
# ---------------------------------------------------------------------------
# 1) Finder/iCloud kirliliği: .DS_Store + AppleDouble (._*) dosyaları.
#    (mac/libs kaynağındaki .DS_Store'lar cp -R ile pakete taşınıyor;
#    ayrıca kullanıcıya çöp göndermemek için de silinmeliler.)
find "$APP" -name '.DS_Store' -delete
find "$APP" -name '._*' -delete
# 2) Genişletilmiş öznitelikler: elimizden gelen temizlik (best effort).
#    com.apple.provenance silinemez, com.apple.FinderInfo iCloud tarafından
#    anında geri yazılır — ikisi de mühre girmediği için imzayı BOZMAZ;
#    bu adım yalnız ağacı olabildiğince sadeleştirir.
xattr -cr "$APP" 2>/dev/null || true
# 3) Bundle seviyesinde ad-hoc imza (arm64 exec ile tutarlı mühür).
#    FAIL-CLOSED: stderr artık görünür ve başarısızlık derlemeyi durdurur.
codesign --force --no-strict -s - "$APP"
# 4) İmza doğrulaması. --strict BİLEREK YOK: sıkı doğrulama da aynı detritus
#    denetimini yapıyor ve iCloud'un geri yazdığı FinderInfo yüzünden her
#    zaman kırmızı kalıyor (2026-07-30 ölçümü). --deep doğrulama imzanın
#    geçerliliğini ve kaynak mührünü tam kontrol eder — v2.6.25'i vuran
#    "code object is not signed at all" hâlini fazlasıyla yakalar. Sıkı
#    (--strict) doğrulama, xattr'sız kopya üzerinde yayın kapısında yapılır
#    (packaging/release_gate.sh, kapı 6/6).
#    Ad-hoc imzada spctl reddi NORMALDİR (Gatekeeper ad-hoc imzayı onaylı
#    geliştirici saymaz); ölçüt codesign doğrulamasıdır.
codesign --verify --deep "$APP"
echo "İmza doğrulandı (ad-hoc)."

# Yazılım malzeme listesi (3.1.0): paketin SON hâlinden okunur; sürüm varlığıdır
# ve imzalı manifeste girer (publish_release.sh, release_gate.sh 8/10).
mkdir -p "$SRC/dist"
python3 "$SRC/tools/sbom_uret.py" --libs "$RES/libs" --python-koku "$RES/python" \
    --uygulama-koku "$RES/app" --cikti "$SRC/dist/HRMA-${VERSION}-macOS.sbom.json"

echo "[8/8] Boyut:"
du -sh "$APP"
echo "TAMAM: $APP (v$VERSION)"
