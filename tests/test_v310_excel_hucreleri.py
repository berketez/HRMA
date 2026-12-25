"""Excel çalışma kitabının hücreleri (3.1.0, node): boş sütun ve metin sayı yok.

24 Ara 2026 incelemesi: hibrit kitabının "Port gelişimi" sayfasında oda basıncı
ve O/F sütunları 211 satırda boştu (değerler yanıtta başka serilerdeydi); sıvı
kitabında bütün sayılar metindi ("25000,0"), Excel'de toplanamıyordu. Beklenti
yanıttaki serilerden numpy ile ayrıca kurulur.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

KOK = Path(__file__).resolve().parents[1]
EXCEL = KOK / 'hrma/static/ui/js/aktarim/excel.js'
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(NODE is None, reason='node kurulu değil')


def _sayfalar(tmp_path, tur, y):
    kaynak = re.sub(r'^import .*$', '', EXCEL.read_text(encoding='utf-8'), flags=re.M)
    m = tmp_path / 'excel.mjs'
    m.write_text("globalThis.window = {};\nconst T = (k, e) => e, SRV = v => v, "
                 "tasarimOrtami = () => null;\n" + kaynak, encoding='utf-8')
    b = tmp_path / 'kos.mjs'
    b.write_text(f"import {{ sayfalar }} from {json.dumps(m.as_uri())};"
                 "let s = ''; for await (const p of process.stdin) s += p;"
                 f"console.log(JSON.stringify(sayfalar({json.dumps(tur)}, JSON.parse(s))));",
                 encoding='utf-8')
    r = subprocess.run([NODE, str(b)], input=json.dumps(y), capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    return {s['name']: s for s in json.loads(r.stdout)}


def test_port_gelisiminde_basinc_ve_of_dolu(tmp_path):
    t = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5]                    # port gelişimi
    te, pc = [0.0, 0.4, 1.1, 2.0], [30.0, 28.0, 25.0, 20.0]   # itki eğrisi: başka örnekleme
    tk, of = [0.0, 0.5, 1.0, 1.5, 2.0], [6.0, 5.9, 5.8, 5.6, 5.5]
    s = _sayfalar(tmp_path, 'hibrit', {'motor': {
        'port_history': {'time': t, 'port_diameter': [0.08] * 6},
        'thrust_curve': {'time': te, 'pressure': pc},
        'of_shift_performance': {'time': tk, 'of_ratio': of}}})['Port history']
    r = np.array(s['rows'][:5], float)
    assert s['headers'][2:] == ['Chamber pressure (bar)', 'O/F ratio']
    assert r[:, 2] == pytest.approx(np.interp(t[:5], te, pc), abs=5e-4)
    assert r[:, 3] == pytest.approx(np.interp(t[:5], tk, of), abs=5e-4)
    # serilerin bittiği andan sonrası uydurulmaz
    assert s['rows'][5][2:] == ['', '']


def test_sivi_kitabinda_sayi_hucresi_sayidir(tmp_path):
    s = _sayfalar(tmp_path, 'sivi', {
        'thrust': 25000.0, 'chamber_pressure': 50.0, 'mixture_ratio': 2.0,
        'throat_diameter': 0.06652, 'expansion_ratio': 12.0,
        'injector_design': {'number_of_elements': 100, 'fuel_orifice_diameter_mm': 1.0204},
        'feed_system': {'mass_flow_rates': {'oxidizer': 6.54512}}})
    b = {r[0]: r[1] for ad in s for r in s[ad]['rows']}
    assert b['Thrust (N)'] == 25000 and b['Throat diameter (mm)'] == 66.52
    assert b['Number of elements'] == 100 and b['Fuel orifice diameter (mm)'] == 1.02
    assert b['Oxidizer mass flow (kg/s)'] == 6.5451
    assert b['Vacuum thrust (N)'] == ''                   # yanıtta olmayan boş kalır
    metin = [v for v in b.values() if isinstance(v, str) and re.fullmatch(r'-?[\d.,]+', v)]
    assert metin == []


@pytest.mark.parametrize('sayfa,islev', [('advanced', 'exportAnalysisExcel'),
                                         ('liquid', 'exportLiquidExcel')])
def test_eski_sayfa_ayni_kurali_tasir(sayfa, islev):
    h = (KOK / f'hrma/templates/{sayfa}.html').read_text(encoding='utf-8')
    g = h[h.index(f'async function {islev}'):][:9000]
    assert re.search(r'const num = [^\n]*Number\(v\.toFixed', g)
    if sayfa == 'advanced':
        assert 'anda(tv, egri.time, egri.pressure)' in g and 'ph.of_ratio' not in g
