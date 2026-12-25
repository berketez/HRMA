"""Sıvı motorun dış kabuğu: yarıçapla inceliyorsa iki et de yazılır (3.1.0, node).

24 Ara 2026 incelemesi: Yapı bölümü "dış kabuk 3 mm" diyor, STEP nozulda 2 mm çiziyordu.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


@pytest.mark.skipif(NODE is None, reason='node kurulu değil')
@pytest.mark.parametrize('katman,beklenen', [
    ({'thickness_mm': 3.0, 'throat_thickness_mm': 2.0}, '3.00|2.00'),
    ({'thickness_mm': 3.0, 'throat_thickness_mm': 3.0}, '3.00'),      # her yerde aynı
    ({'thickness_mm': 1.0}, '1.00'),                                  # astar: tek et
])
def test_katman_eti(katman, beklenen):
    s = (KOK / 'hrma/static/ui/js/kati/sivi_bolumler.js').read_text(encoding='utf-8')
    f = re.search(r'^export (const katmanEti = .*)$', s, re.M).group(1)
    r = subprocess.run([NODE], input="""
const say = v => typeof v === 'number' && isFinite(v), nf = (v, d) => v.toFixed(d), n = nf,
  TF = (k, p) => p.b + '|' + p.a; %s; console.log(katmanEti(%s));""" % (f, json.dumps(katman)),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    assert r.stdout.strip() == beklenen
    assert s.count('katmanEti(q)') == 1                               # tablo bunu basar
