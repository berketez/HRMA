#!/bin/bash
# Mac bundle doğrulama: import + sunucu + kritik uçlar
set -uo pipefail
B="$(cd "$(dirname "$0")" && pwd)"
RES="$B/mac/build.noindex/HRMA.app/Contents/Resources"
PY="$RES/python/bin/python3.12"
export RES
# Duman testi denediği paketi DEĞİŞTİRMEZ. ÖLÇÜLDÜ (15 Eki, v3.0.0): 2.
# bölüm paketin python'unu launcher'sız koşturuyor ve stdlib için __pycache__
# yazıyordu (zoneinfo, ctypes, unittest, ...); codesign "a sealed resource is
# missing or invalid" dedi. DMG bu ağaçtan üretildiği için bozuk mühür
# kullanıcıya giderdi. Kurulu uygulamada launcher.py (_muhru_koru) aynı kapıyı
# zaten kapatıyor; test de aynı koşulda koşar.
export PYTHONDONTWRITEBYTECODE=1

if curl -s -o /dev/null --max-time 2 http://127.0.0.1:8085/; then
  echo "HATA: 8085 portunda zaten bir sunucu var, test sağlıklı olmaz. Önce onu kapat."
  exit 1
fi

echo "== 1) Python sürümü =="
"$PY" --version || exit 1

echo "== 2) Import duman testi (bundle yollarıyla) =="
"$PY" - <<'EOF' || exit 1
import os, sys, site
res = os.environ["RES"]
site.addsitedir(os.path.join(res, "libs"))
sys.path.insert(0, os.path.join(res, "libs"))
sys.path.insert(0, os.path.join(res, "app"))
os.environ.setdefault("MPLBACKEND", "Agg")

import numpy, scipy, plotly, pandas, matplotlib, flask, waitress, trimesh
print("temel paketler OK:", numpy.__version__, scipy.__version__, plotly.__version__)

# /api/export-xlsx bağımlılığı — saha hatası 2026-07-20: bundle'da yoktu
import openpyxl
print("openpyxl OK:", openpyxl.__version__)

import build123d
print("build123d OK:", build123d.__version__)

from hrma.export.step_export import BUILD123D_AVAILABLE
print("BUILD123D_AVAILABLE:", BUILD123D_AVAILABLE)
assert BUILD123D_AVAILABLE, "STEP export devre dışı kalırdı!"
from hrma.export.cad_solids import build_solids, KIND_BUILDERS; from math import pi; _k = KIND_BUILDERS["revolve"]({"name": "smoke_ring", "role": "case", "geometry": {"kind": "revolve", "profile_axes": ["x", "r"], "profile_rz_mm": [[0, 10], [5, 10], [5, 12], [0, 12]], "edge_tags": [[], [], [], []]}}); assert abs(_k.volume - pi * 44 * 5) < 1e-9 * pi * 44 * 5, _k.volume; print("cad_solids (CAD v2) revolve OK:", round(_k.volume, 6))

from hrma.analysis.tank_blowdown import COOLPROP_AVAILABLE
print("COOLPROP_AVAILABLE:", COOLPROP_AVAILABLE)
assert COOLPROP_AVAILABLE

# 2026-12-24: burada hata yutuluyordu; RocketCEA Homebrew'suz Mac'te yüklenmiyordu
# ve derleyen makinede Homebrew olduğu için hiç görülmedi. Aşağıda ayrıca yalıtılır.
from rocketcea.cea_obj import CEA_Obj
print("rocketcea OK")

from hrma.app import app
print("hrma.app OK, route sayısı:", len(list(app.url_map.iter_rules())))

# Yerel C++ çekirdekleri (3.1.0): kapıdan yükle + 2B, 3B, tank tek adım; kalıntı
# sonlu ve > 0 olmalı. Çekirdeksiz paket yalnız BUILD_INFO bunu BEYAN ediyorsa geçer.
import json
from hrma.cfd_native import status
from hrma.cfd_native.vakalar import smoke
beyan = json.load(open(os.path.join(res, "app", "BUILD_INFO.json"), encoding="utf-8")).get("native_cores")
assert beyan, "BUILD_INFO.json native_cores taşımıyor"
if all(b["status"] == "absent" for b in beyan.values()):
    print("YEREL ÇEKİRDEK YOK (BUILD_INFO beyanı):", {c: s["reason_tr"] for c, s in status().items()})
else:
    durum = status()
    for c, b in beyan.items():
        assert durum[c]["status"] == "ok", (c, durum[c].get("reason_tr"))
        assert durum[c]["path"].startswith(res), ("paket dışından yüklendi", durum[c]["path"])
        assert durum[c]["source_digest"] == b["source_digest"], c
    print("yerel çekirdek OK, tek adım kalıntıları:", smoke())
EOF

echo "== 2b) Kullanıcının Mac'i: Homebrew ve Anaconda okunamaz; kitaplıklar + alt süreçler =="
# Derleyen makinede her şey kurulu olduğu için eksik kitaplık görünmez. Yalıtım
# yalnız OKUMAYI kapatır; paketin kendisi değişmez.
YALITIM='(version 1)(allow default)(deny file-read* (subpath "/opt/homebrew") (subpath "/opt/anaconda3") (subpath "/usr/local"))'
sandbox-exec -p "$YALITIM" "$PY" -B "$RES/app/paket_duman.py" || { echo "PAKET DUMANI KALDI"; exit 1; }

echo "== 3) Sunucu ucu testi (launcher üzerinden) =="
export RES
LOG="$B/mac_server_test.log"
HRMA_PORT=8085 "$PY" "$RES/app/launcher.py" > "$LOG" 2>&1 &
SRV=$!
trap 'kill $SRV 2>/dev/null' EXIT

for i in $(seq 1 60); do
  if curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8085/ | grep -q 200; then break; fi
  sleep 1
done
CODE=$(curl -s -o /tmp/hrma_index.html -w '%{http_code}' http://127.0.0.1:8085/)
echo "GET / -> $CODE"
grep -q "HRMA" /tmp/hrma_index.html && echo "index içerik OK" || { echo "INDEX HATALI"; cat "$LOG"; exit 1; }
kill $SRV 2>/dev/null
trap - EXIT
echo "== BUNDLE TESTLERI BASARILI =="
