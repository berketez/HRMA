#!/usr/bin/env bash
# bolge_olc.sh <geçici dizin> — par.hpp havuzu ⟷ OpenMP bölge süresi (macOS: Homebrew libomp).
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"; T="$1"; mkdir -p "$T"
B="-std=c++17 -O2 -I$D/../../src -DHRMA_FPE_TRAP=0 -DHRMA_FENV_FILE_ACCESS=1 -DHRMA_BOUNDS_CHECK=0"
OMP="${LIBOMP:-/opt/homebrew/opt/libomp}"
if [ -d "$OMP" ]; then
  c++ $B -Xpreprocessor -fopenmp -I"$OMP/include" "$D/bolge_olc.cpp" -L"$OMP/lib" -lomp -Wl,-rpath,"$OMP/lib" -o "$T/bolge_olc"
  otool -L "$T/bolge_olc" | sed -n 2,5p; otool -l "$OMP/lib/libomp.dylib" | grep -A3 LC_BUILD_VERSION; du -k "$OMP/lib/libomp.dylib"
else
  c++ $B "$D/bolge_olc.cpp" -o "$T/bolge_olc"
fi
uptime
"$T/bolge_olc"
