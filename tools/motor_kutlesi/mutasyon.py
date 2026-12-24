"""Bilinçli bozmalar: testler yakalıyor mu? Model dosyasının KOPYASI bozulur; çalışma ağacına yazılmaz.

Kullanım: python tools/motor_kutlesi/mutasyon.py GECICI_DIZIN
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
M = 'hrma/analysis/engine_mass_model.py'
BOZMALAR = [
    ('birim lb', "r['weight_lbm'] * LB_KG", "r['weight_lbm'] * 0.4"),
    ('tahmin → ortalama aralığı', 'math.sqrt(1.0 + 1.0 / self.n +', 'math.sqrt(1.0 / self.n +'),
    ('aralık düzeyi', 'PREDICTION_LEVEL = 0.90', 'PREDICTION_LEVEL = 0.50'),
    ('serbestlik derecesi', '(self.n - 2)))', '(self.n)))'),
    ('devir birimi', "p['speed_rpm'] * math.pi / 30.0", "p['speed_rpm'] * math.pi / 60.0"),
    ('LH2 tek birim', "in ('lh2', 'h2',", "in ('xx',"),
    ('çizilen parça eklenir', "hw['mass_kg'] - drawn_total, 'relation'", "hw['mass_kg'], 'relation'"),
    ('sınav ailesi eğitime sızar', "train = [r for r in rows if r['family'] != fam]\n        var = _select(train, basis)", "train = list(rows)\n        var = _select(train, basis)"),
    ('küçük motorda toplam verilir', "outside = not fit['thrust_min_n'] <=", "outside = False and not fit['thrust_min_n'] <="),
    ('dışarıda kip', 'tp_basis = TURBOPUMP_BASIS_DEFAULT if outside else basis', 'tp_basis = basis'),
    ('veri dışı etiketi', 'side = BELOW_DATA if x <', 'side = None if x <'),
    ('hidrolik pay', "hyd = [p['weight_flow_lbm_s'] * p['head_ft'] for p in pumps]", "hyd = [p['weight_flow_lbm_s'] for p in pumps]"),
    ('basınç beslemeliye uygulanır', "if feed.get('feed_system_type') != 'turbopump':", "if feed.get('feed_system_type') == 'xx':"),
    ('plaka iki kez', "drawn['injector_assembly'] = masses['injector_assembly']", 'pass'),
]


def main():
    g = Path(sys.argv[1]).resolve()
    shutil.rmtree(g, ignore_errors=True) if g.name == 'mutasyon_gecici' else None
    (g / 'hrma/analysis').mkdir(parents=True, exist_ok=True)
    (g / 'hrma/data').mkdir(parents=True, exist_ok=True)
    (g / 'hrma/__init__.py').write_text('')
    (g / 'hrma/analysis/__init__.py').write_text('')
    shutil.copy(KOK / 'hrma/constants.py', g / 'hrma')          # LB_KG merkezden okunur
    shutil.copy(KOK / 'hrma/data/engine_mass_records.json', g / 'hrma/data')
    shutil.copy(KOK / 'tests/test_v310_motor_kutlesi.py', g / 'test_mk.py')
    kaynak, s = (KOK / M).read_text(encoding='utf-8'), []
    for ad, a, b in [('bozulmamış', '', '')] + BOZMALAR:
        if a and kaynak.count(a) != 1:
            raise SystemExit(f'{ad}: hedef metin {kaynak.count(a)} kez geçiyor')
        (g / M).write_text(kaynak.replace(a, b) if a else kaynak, encoding='utf-8')
        r = subprocess.run([sys.executable, '-B', '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', '-c', os.devnull, '--rootdir', str(g), 'test_mk.py'],
                           cwd=g, capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=str(g)))
        s.append({'bozma': ad, 'yakalandi': r.returncode == 1, 'cikis': r.returncode, 'son': r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-200:]})
        print(ad, r.returncode, s[-1]['son'], flush=True)
        if not a and r.returncode != 0:
            raise SystemExit('bozulmamış kodda kırmızı var; mutasyon turu anlamsız')
    print('yakalanan', sum(x['yakalandi'] for x in s[1:]), '/', len(BOZMALAR))
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(s, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
