"""H3 bağımsız denetim: film soğutmalı sıvıda Isp–irtifa eğrisi tek tanımla çizilir.

Bulgu: yeni ekran, film payı düşülmüş irtifa tablosu ile çekirdek akışın taramasını aynı eğride
birleştiriyordu; Isp yükselen irtifada iniyordu (285,2 s @ 8,3 km → 283,4 s @ 10 km).
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

MODUL = Path(__file__).resolve().parents[1] / 'hrma/static/ui/js/sivi_veri.js'
#: 1854 N'luk film soğutmalı LOX/RP-1 motorun ürün yanıtından kesit (tohum 20261224, motor 5).
FILM = {'core_flow_fraction': 0.9801783944499505, 'core_fuel_flow_kg_s': 0.17628084138763997,
        'film_coolant_flow_kg_s': 0.01532876881631652, 'core_mixture_ratio': 3.3}
YANIT = {
    'cooling_system': {'film_cooling': {'performance': FILM}},
    'altitude_performance': [{'altitude': h, 'specific_impulse': i, 'thrust': 1} for h, i in (
        (0, 244.47), (1000, 250.43), (5000, 269.07), (10000, 283.41), (20000, 294.33), (50000, 297.16))],
    'performance_maps': {
        'altitude_performance': {'altitude_range': [0, 25000 / 3, 50000 / 3, 25000],
                                 'isp_vs_altitude': [249.41, 285.18, 298.26, 301.86], 'thrust_vs_altitude': [1, 1, 1, 1]},
        'mixture_ratio_optimization': {'mr_range': [2.0, 3.3], 'isp_vs_mr': [290.0, 303.216], 'cstar_vs_mr': [1, 1]},
        'chamber_pressure_optimization': {'pc_range': [20, 30], 'isp_vs_pc': [300.0, 303.216]}}}


def _seriler(yanit):
    node = shutil.which('node')
    if not node:
        pytest.skip('node yok')
    # Modül tarayıcı ister (cekirdek.js); yalnız "Taramalar" bölümü koşar.
    metin = MODUL.read_text(encoding='utf-8')
    bolum = metin[metin.index('/* ---------- Taramalar'):metin.index('/* ---------- Uyarılar')]
    say = re.search(r'export (const say = .*)', (MODUL.parent / 'cekirdek.js').read_text(encoding='utf-8')).group(1)
    kod = '%s\n%s\nconsole.log(JSON.stringify(seriler(%s)));' % (say.split(';')[0] + ';', bolum, json.dumps(yanit))
    c = subprocess.run([node], input=kod, capture_output=True, text=True, timeout=60)
    assert c.returncode == 0, c.stderr[-600:]
    return json.loads(c.stdout)


def test_film_sogutmada_isp_irtifayla_inmez_ve_kartla_ayni():
    s = _seriler(YANIT)
    isp = s['irtifa']['isp']
    assert all(b > a for a, b in zip(isp, isp[1:])), isp
    pay = 0.17628084138763997 * 4.3 / (0.17628084138763997 * 4.3 + 0.01532876881631652)      # elle: çekirdek / toplam
    assert s['of']['isp'][1] == pytest.approx(303.216 * pay, rel=1e-9)
    assert s['pc']['isp'][1] == pytest.approx(297.206, abs=2e-3)                              # karttaki vakum Isp
    assert s['of']['isp'][0] < 290.0 * pay                                                    # düşük O/F: film payı büyür


def test_film_yoksa_sayilar_ayni():
    y = json.loads(json.dumps(YANIT))
    del y['cooling_system']
    s = _seriler(y)
    assert s['of']['isp'] == [290.0, 303.216] and s['pc']['isp'] == [300.0, 303.216]
