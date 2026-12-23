# -*- coding: utf-8 -*-
"""Ters mutasyon: kaynağın GEÇİCİ kopyası bozulur, testler kırmızı olmalı.

    python native/cfd/tools/jet3b/mutasyon.py <geçici dizin>
"""

import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[4]
P, S = 'hrma/cfd3d/plume3d.py', 'hrma/cfd3d/cases_sideload.py'
CASES = [
    ('kontrol (bozulmamış)', None, None, None),
    ('delik kayması ters işaretli', P, "+ PROBE['port_mm'] / diameter_mm", "- PROBE['port_mm'] / diameter_mm"),
    ('prob 2. koni açısı 0', P, "t2 = math.tan(math.radians(probe['cone2_deg']))", 't2 = 0.0'),
    ('dönük periyodik açı yarım', P, 'rotation_deg=360.0 / sector', 'rotation_deg=180.0 / sector'),
    ('dudak duvarı uzak alan', P, "tags[(name, 'i-')] = ('lip', 'slip_wall')", "tags[(name, 'i-')] = ('lip', 'farfield')"),
    ('dip ile tepe takası', P, 'return keep(out[-1]), keep(out[1])', 'return keep(out[1]), keep(out[-1])'),
    ('Mach diski eşiği 0,5', P, 'if mach[k - 1] >= 1.0 > mach[k]:', 'if mach[k - 1] >= 0.5 > mach[k]:'),
    ('ses altı paralel giriş kabul', P, 'if not m > 1.0:', 'if not m > 0.0:'),
    ('eksik ortalama gizlenir', P, "'mean': [m / weight for m in mean] if weight else None", "'mean': [m / max(weight, 1e-30) for m in mean]"),
    ('TOP boğaz yayı yarı', S, "x, fit['Rd_bolu_rt'],", "x, 0.5 * fit['Rd_bolu_rt'],"),
    ('ayrılma eşiği kalkar', S, 'elif p[i] - p[k] > 0.2 * p_ambient:', 'elif p[i] - p[k] > 9.9 * p_ambient:'),
    ('döndürmede v_r işareti', S, "ur = (w[2] * c[..., 1] + w[3] * c[..., 2]) / r", "ur = 3.0 * (w[2] * c[..., 1] + w[3] * c[..., 2]) / r"),
    ('tohum bağlı bölgede de', S, '/ rt - 7.0) / 2.0, 0.0, 1.0)', '/ rt + 9.0) / 2.0, 0.0, 1.0)'),
    ('pencere yarıya iner', S, 'window = periods / lowest_hz', 'window = 0.5 * periods / lowest_hz'),
    ('duvar kaygan kalır', S, "p['kind'], p['params'] = 'noslip_adiabatic', {}", "p['params'] = {}"),
    ('Kulite istasyonu kayar', S, '(9.73, 12.07, 14.40, 16.73)', '(9.73, 12.27, 14.40, 16.73)'),
]


def main():
    tmp = pathlib.Path(sys.argv[1]) / 'mut'
    tmp.mkdir(parents=True, exist_ok=True)
    for d in ('hrma', 'tests/cfd3d', 'data/cfd3d_referans', 'native/cfd/tools/jet3b'):
        shutil.copytree(ROOT / d, tmp / d, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', 'map', '*.png'))
    for f in ('tests/__init__.py', 'tests/conftest.py', 'conftest.py', 'pytest.ini'):
        if (ROOT / f).exists():
            shutil.copy(ROOT / f, tmp / f)
    caught = 0
    only = sys.argv[2:]
    for name, path, old, new in CASES:
        if only and not any(q in name for q in only):
            continue
        if path:
            text = (ROOT / path).read_text('utf-8')
            if text.count(old) != 1:
                raise SystemExit(f'{name}: hedef {text.count(old)} kez geçiyor')
            (tmp / path).write_text(text.replace(old, new), 'utf-8')
        r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p',
                            'no:cacheprovider', 'tests/cfd3d/test_plume3d.py',
                            'tests/cfd3d/test_yan_yuk_kurulum.py'], cwd=tmp,
                           capture_output=True, text=True)
        red = r.returncode == 1
        last = [q for q in r.stdout.splitlines() if q.startswith('FAILED')]
        print(('YAKALANDI' if red else 'yeşil    '), name,
              last[0].split('::')[-1][:70] if last else f'(kod {r.returncode})', flush=True)
        caught += red
        if path:
            shutil.copy(ROOT / path, tmp / path)
    print(f'{caught}/{len(CASES) - 1} bozma yakalandı')


if __name__ == '__main__':
    main()
