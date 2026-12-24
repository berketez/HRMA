#!/usr/bin/env bash
# native/liquid/derle.sh — HRMA tank içi sıvı yerel çekirdeğini derler (native/cfd/derle.sh kopyası).
#
# Kullanım:
#   native/liquid/derle.sh debug|ref|fast [--tekerlek <dizin>]
#
# --tekerlek: aynı derlemenin tekerleğini (cp312) <dizin>'e yazar; site/ o
# tekerlekten kurulur (dağıtılan dosya = sınanan dosya). Paket betikleri ve CI
# bu yolu kullanır.
#
# Platform: macOS, Linux ve Windows (Git Bash; MSVC ortamını CMake bulur).
#
# Çıktı: native/liquid/build/<yapılandırma>/
#   site/            hrma_liquid_native eklentisi (PYTHONPATH'e bu dizin verilir)
#   cmake/           CMake derleme dizini (artımlı; compile_commands.json)
#   derleme.log      pip -v + CMake + derleyici çıktısının tamamı
#   derleme.json     yapılandırma, Python, süre, derleyici uyarı sayısı,
#                    ASan çalışma zamanı yolu (debug; macOS ve Linux),
#                    yük ortalaması
#
# AĞSIZ: pip --no-build-isolation --no-deps --no-index. pybind11 ve
# scikit-build-core HRMA_NATIVE_PYTHON'un ortamında HAZIR olmalı
# (bu makinede /Users/apple/HRMA-calisma/venv-native; Anaconda'ya dokunulmaz).
# Sürümlerin TEK kaynağı requirements-build.txt (bu dizinde); derle.sh
# kurmaz, kurulu sürümün EŞİT olduğunu denetler (değilse çıkış 3).
#
# Ortam değişkenleri:
#   HRMA_NATIVE_PYTHON      Python yolu (varsayılan $HOME/HRMA-calisma/venv-native/bin/python;
#                           o yoksa PATH'teki python3)
#   HRMA_NATIVE_BUILD_ROOT  çıktı kökü (varsayılan <bu dizin>/build)
#   HRMA_NATIVE_JOBS        derleme iş sayısı (varsayılan 4; makine paylaşımlı)
#   HRMA_NATIVE_OPENMP      ON|OFF (varsayılan: pyproject.toml → OFF)
#   MACOSX_DEPLOYMENT_TARGET  yalnız macOS; varsayılan 11.0 = uygulamanın
#                           LSMinimumSystemVersion değeri. Verilmezse derleyen
#                           makinenin sürümü yazılırdı (ÖLÇÜLDÜ: minos 27.2).
#
# Çıkış kodları:
#   0  derlendi
#   1  derleme/yapılandırma HATASI (günlüğün sonu stderr'e basılır)
#   2  kullanım hatası
#   3  ÖNKOŞUL YOK (Python / pybind11 / scikit-build-core / cmake ya da
#      requirements-build.txt'ten farklı derleme bağımlılığı sürümü) — testler
#      bunu "yerel çekirdek derlenmedi" atlama sınıfı sayar; HATA DEĞİL
set -euo pipefail

CFG="${1:-}"
case "$CFG" in
  debug|ref|fast) ;;
  *) echo "kullanım: $0 debug|ref|fast [--tekerlek <dizin>]" >&2; exit 2 ;;
esac
TEKERLEK=""
if [ "$#" -gt 1 ]; then
  if [ "$#" -ne 3 ] || [ "$2" != "--tekerlek" ] || [ -z "$3" ]; then
    echo "kullanım: $0 debug|ref|fast [--tekerlek <dizin>]" >&2; exit 2
  fi
  TEKERLEK="$3"
fi

# Git Bash (Windows): yerel Python'a D:/... biçiminde yol verilir; betik yolu
# ters bölüyle gelebilir (dirname yalnız '/' tanır). Diğer sistemlerde etkisiz.
export PYTHONUTF8=1
yerel_yol() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi; }
BETIK="${BASH_SOURCE[0]}"
if command -v cygpath >/dev/null 2>&1; then BETIK="$(cygpath -u "$BETIK")"; fi
KAYNAK="$(yerel_yol "$(cd "$(dirname "$BETIK")" && pwd)")"
CIKTI_KOK="$(yerel_yol "${HRMA_NATIVE_BUILD_ROOT:-$KAYNAK/build}")"
if [ "$(uname -s)" = "Darwin" ]; then
  export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-11.0}"
fi
CIKTI="$CIKTI_KOK/$CFG"
PY="${HRMA_NATIVE_PYTHON:-$HOME/HRMA-calisma/venv-native/bin/python}"
if [ -z "${HRMA_NATIVE_PYTHON:-}" ] && [ ! -x "$PY" ]; then
  # Kaynaktan kuran kullanıcı (Linux): HRMA'yı koşan etkin Python (INSTALL.md).
  PY="$(command -v python3 || echo "$PY")"
fi
JOBS="${HRMA_NATIVE_JOBS:-4}"

onkosul() { echo "ÖNKOŞUL YOK: $*" >&2; exit 3; }

[ -x "$PY" ] || onkosul "Python bulunamadı: $PY (HRMA_NATIVE_PYTHON)"
"$PY" -c 'import pybind11, scikit_build_core' >/dev/null 2>&1 \
  || onkosul "$PY ortamında pybind11 ya da scikit-build-core yok (ağ YOK: kurulmaz)"
"$PY" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' \
  || onkosul "$PY Python 3.12 değil (eklenti cp312)"
command -v cmake >/dev/null 2>&1 || onkosul "cmake PATH'te yok"

# Derleme bağımlılığı sürümleri: TEK kaynak requirements-build.txt.
GEREKSINIM="$KAYNAK/requirements-build.txt"
if [ ! -f "$GEREKSINIM" ]; then
  echo "HATA: $GEREKSINIM yok (derleme bağımlılıklarının tek kaynağı)" >&2
  exit 1
fi
set +e
SURUMLER="$("$PY" - "$GEREKSINIM" <<'PYEOF'
import re, sys
from importlib import metadata
uyumsuz, satirlar = [], []
for satir in open(sys.argv[1], encoding='utf-8'):
    satir = satir.split('#', 1)[0].strip()
    if not satir:
        continue
    m = re.fullmatch(r'([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)', satir)
    if m is None:
        print(f'requirements-build.txt: "==" ile sabitlenmemiş satır: {satir}',
              file=sys.stderr)
        sys.exit(1)
    ad, istenen = m.groups()
    try:
        kurulu = metadata.version(ad)
    except metadata.PackageNotFoundError:
        kurulu = None
    satirlar.append(f'{ad}={kurulu}')
    if kurulu != istenen:
        uyumsuz.append(f'{ad} kurulu {kurulu}, istenen {istenen}')
if uyumsuz:
    print('; '.join(uyumsuz), file=sys.stderr)
    sys.exit(3)
print(' '.join(satirlar))
PYEOF
)"
SURUM_RC=$?
SURUMLER="${SURUMLER%$'\r'}"
set -e
case "$SURUM_RC" in
  0) ;;
  3) onkosul "derleme bağımlılığı sürümü requirements-build.txt ile uyuşmuyor (ağ YOK: kurulmaz)" ;;
  *) echo "HATA: requirements-build.txt okunamadı (çıkış $SURUM_RC)" >&2; exit 1 ;;
esac

PYBIND_DIR="$("$PY" -m pybind11 --cmakedir | tr -d '\r')"
mkdir -p "$CIKTI"
LOG="$CIKTI/derleme.log"
: > "$LOG"

OPENMP_ARG=()
if [ -n "${HRMA_NATIVE_OPENMP:-}" ]; then
  OPENMP_ARG=(-C "cmake.define.HRMA_NATIVE_OPENMP=${HRMA_NATIVE_OPENMP}")
fi

export CMAKE_BUILD_PARALLEL_LEVEL="$JOBS"
export PIP_NO_INPUT=1
BASLA="$("$PY" -c 'import time; print(time.time())' | tr -d '\r')"
AYAR=(-C "build-dir=$CIKTI/cmake"
      -C "cmake.define.HRMA_NATIVE_BUILD=$CFG"
      -C "cmake.define.pybind11_DIR=$PYBIND_DIR"
      ${OPENMP_ARG[@]+"${OPENMP_ARG[@]}"})
KURULACAK="$KAYNAK"
RC=0
if [ -n "$TEKERLEK" ]; then
  mkdir -p "$TEKERLEK"
  TEKERLEK="$(yerel_yol "$(cd "$TEKERLEK" && pwd)")"
  set +e
  "$PY" -m pip wheel --no-build-isolation --no-deps --no-index \
    --disable-pip-version-check -v --wheel-dir "$TEKERLEK" \
    "${AYAR[@]}" "$KAYNAK" > "$LOG" 2>&1
  RC=$?
  set -e
  # Bu derlemenin yazdığı dosya (dizinde eski sürüm kalmışsa o DEĞİL; hiçbir şey
  # silinmez, birden çok tekerlek paket adımında hatadır).
  KURULACAK="$TEKERLEK/$(sed -n 's/.*filename=\(hrma_liquid_native-[^ ]*\.whl\).*/\1/p' "$LOG" | tail -1)"
  if [ "$RC" -eq 0 ] && [ ! -f "$KURULACAK" ]; then
    echo "HATA: tekerlek adı günlükten okunamadı: $LOG" >&2; exit 1
  fi
  AYAR=()
fi
if [ "$RC" -eq 0 ]; then
  set +e
  "$PY" -m pip install --no-build-isolation --no-deps --no-index \
    --disable-pip-version-check -v --upgrade \
    --target "$CIKTI/site" ${AYAR[@]+"${AYAR[@]}"} \
    "$KURULACAK" >> "$LOG" 2>&1
  RC=$?
  set -e
fi
BITTI="$("$PY" -c 'import time; print(time.time())' | tr -d '\r')"

if [ "$RC" -ne 0 ]; then
  tail -n 80 "$LOG" >&2
  echo "DERLEME HATASI ($CFG, pip çıkış $RC) — günlük: $LOG" >&2
  exit 1
fi

# ASan çalışma zamanı: eklenti, ASan'sız derlenmiş Python yorumlayıcısına
# yüklendiği için çalışma zamanı ÖNCEDEN yüklenmelidir (testlerde
# tests/liquid_native/__init__.py calistir_ortami):
#   macOS: DYLD_INSERT_LIBRARIES — ÖLÇÜLDÜ (5 Eki 2026, Apple clang 21).
#   Linux: LD_PRELOAD — gcc'de libasan.so, clang'da
#          libclang_rt.asan-<mimari>.so. ÖLÇÜLMEDİ.
# -print-file-name bulamadığı adı olduğu gibi döndürür; mutlak ve var olan
# yol değilse boş bırakılır (test, debug'da boş yolu KIRMIZI sayar).
ASAN_RT=""
if [ "$CFG" = "debug" ]; then
  case "$(uname -s)" in
    Darwin)
      ASAN_RT="$("${CXX:-c++}" -print-file-name=libclang_rt.asan_osx_dynamic.dylib)" ;;
    Linux)
      if "${CXX:-c++}" --version 2>/dev/null | grep -qi clang; then
        ASAN_RT="$("${CXX:-c++}" -print-file-name="libclang_rt.asan-$(uname -m).so")"
      else
        ASAN_RT="$("${CXX:-c++}" -print-file-name=libasan.so)"
      fi ;;
    MINGW*|MSYS*|CYGWIN*)
      # MSVC: çalışma zamanı DLL'i cl.exe'nin yanındadır. Python eklentinin
      # bağımlılıklarını eklentinin KENDİ dizininde arar; oraya kopyalanır.
      # Önce vcvars64'ün PATH'e koyduğu cl. Günlükten okuma ikinci yoldur ve
      # sürücü harfinden sonra eğik çizgi ister: gevşek kural "compiler:
      # C:/..." satırında "r: C:/..." yolunu veriyordu, DLL bulunamıyor ve
      # debug eklentisi yüklenmiyordu (ölçüldü, CI 51354285788, 51368442105).
      CL_YOLU="$(command -v cl || true)"
      [ -n "$CL_YOLU" ] || CL_YOLU="$(grep -oE '[A-Za-z]:[\\/][^":]*[\\/]cl\.exe' "$LOG" | head -1 | tr -d '\r' || true)"
      [ -n "$CL_YOLU" ] || { echo "HATA: cl.exe bulunamadı; ASan DLL'i kopyalanamaz" >&2; exit 1; }
      ASAN_DLL="$(dirname "$(cygpath -u "$CL_YOLU")")/clang_rt.asan_dynamic-x86_64.dll"
      [ -e "$ASAN_DLL" ] || { echo "HATA: ASan DLL'i yok: $ASAN_DLL (cl: $CL_YOLU)" >&2; exit 1; }
      cp "$ASAN_DLL" "$CIKTI/site/" ;;
  esac
  case "$ASAN_RT" in
    /*) [ -e "$ASAN_RT" ] || ASAN_RT="" ;;
    *) ASAN_RT="" ;;
  esac
fi

"$PY" - "$CIKTI" "$CFG" "$PY" "$BASLA" "$BITTI" "$ASAN_RT" "$LOG" "$SURUMLER" "$KURULACAK" <<'PYEOF'
import glob, json, os, re, sys
cikti, cfg, py, basla, bitti, asan_rt, log, surumler, kurulacak = sys.argv[1:10]
metin = open(log, encoding='utf-8', errors='replace').read()
# Derleyici uyarısı biçimi: "<dosya>:<satır>:<sütun>: warning: ..." (clang, gcc)
# ya da "<dosya>(<satır>[,<sütun>]): warning C####: ..." (MSVC)
uyarilar = re.findall(r'^.*(?::\d+:\d+|\(\d+(?:,\d+)?\))\s?: warning .*$|^.*:\d+:\d+: warning: .*$',
                      metin, flags=re.M)
eklenti = sorted(glob.glob(os.path.join(cikti, 'site', 'hrma_liquid_native*')))
try:
    yuk = os.getloadavg()
except (OSError, AttributeError):          # Windows'ta getloadavg yok
    yuk = None
json.dump({
    'build': cfg,
    'python': py,
    'site': os.path.join(cikti, 'site'),
    'eklenti': eklenti,
    'compile_commands': os.path.join(cikti, 'cmake', 'compile_commands.json'),
    'sure_s': round(float(bitti) - float(basla), 2),
    'derleyici_uyari_sayisi': len(uyarilar),
    'derleyici_uyarilari': uyarilar[:50],
    'asan_runtime': asan_rt or None,
    'tekerlek': kurulacak if kurulacak.endswith('.whl') else None,
    'macos_alt_surum': os.environ.get('MACOSX_DEPLOYMENT_TARGET'),
    'derleme_bagimliliklari': dict(s.split('=', 1) for s in surumler.split()),
    'yuk_ortalamasi': yuk,
}, open(os.path.join(cikti, 'derleme.json'), 'w', encoding='utf-8'),
    ensure_ascii=False, indent=1)
PYEOF

echo "derlendi: $CFG → $CIKTI/site (günlük $LOG)"
if [ -n "$TEKERLEK" ]; then echo "tekerlek: $KURULACAK"; fi
