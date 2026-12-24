"""Tasarım raporunda yanan + yanmayan = yüklenen toplamı kapanır (3.1.0).

24 Ara 2026 incelemesi (4 portlu ABS): rapor "yanan 2,37, yanmayan 1,84, yüklenen (yanan +
yanmayan) 4,05" yazıyordu; yanan sabit debili yürüyüşten, yanmayan boşalan tanktandı.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from hrma.engines.hybrid_rocket_engine import HybridRocketEngine

KOK = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


def test_bosalan_tankin_yananiyla_toplam_kapanir():
    y = HybridRocketEngine(thrust=1000, burn_time=10, of_ratio=6.0,
                           chamber_pressure=20.0).calculate()
    assert y['delivered_source'] == 'tank_blowdown'
    assert y['fuel_mass_consumed_kg'] + y['fuel_mass_residual_kg'] == pytest.approx(
        y['fuel_mass_loaded'], rel=1e-9)


@pytest.mark.skipif(NODE is None, reason='node kurulu değil')
def test_satir_sabit_debili_yananin_altina_girer():
    s = (KOK / 'hrma/static/ui/js/hibrit/rapor.js').read_text(encoding='utf-8')
    f = re.search(r'^export (function yananEkle.*)$', s, re.M).group(1)
    r = subprocess.run([NODE], input="""
const say = v => typeof v === 'number' && isFinite(v), nf = (v, d) => v.toFixed(d); %s
const l = [['ox', '1'], ['sabit', '2.37 kg'], ['kalan', '1.84 kg']];
console.log(JSON.stringify([yananEkle(l, 'sabit', 'tank', 2.21), yananEkle(l, 'sabit', 'tank', null),
  yananEkle(l, 'yok', 'tank', 2.21)]));""" % f, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    ekli, bos, yok = json.loads(r.stdout)
    assert [a[0] for a in ekli] == ['ox', 'sabit', 'tank', 'kalan'] and ekli[2][1] == '2.21 kg'
    assert len(bos) == len(yok) == 3                      # sayı ya da satır yoksa eklenmez
    assert s.count("yananEkle(b.satir, T('ui.h.rp.yananSabit')") == 1
