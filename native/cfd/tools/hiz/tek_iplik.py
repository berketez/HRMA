# -*- coding: utf-8 -*-
"""Tek iş parçacığı yükü: seri taban eklentisi ⟷ yeni eklenti (işlemci süresi).

    python native/cfd/tools/hiz/tek_iplik.py <taban site> <yeni site> <çıktı.json>

İki eklenti dönüşümlü alt süreçlerde ölçülür; süre ``process_time``'ın en küçüğüdür
(makine doluyken duvar süresi değil).
"""
import json
import pathlib
import subprocess
import sys

KOK = pathlib.Path(__file__).resolve().parents[4]
VAKA = ('euler2b_240x48', 'euler2b_480x96', 'ortuk2b_240x48', 'euler3b_kalinti_207360',
        'kimya21_96x32', 'tasinim21_96x32')
KOD = '''
import json, sys, time
sys.path[:0] = [sys.argv[1], %r, %r]
import olcekle as o, hrma_cfd_native as m
if hasattr(m, 'set_cfd_threads'): m.set_cfd_threads(1)
s = {}
for ad in sys.argv[2:]:
    f, _ = o.VAKALAR[ad](); f(); en = 1e9; t0 = time.perf_counter(); n = 0
    while n < 4 or time.perf_counter() - t0 < 1.5:
        a = time.process_time(); f(); en = min(en, time.process_time() - a); n += 1
    s[ad] = en
print(json.dumps(s))
''' % (str(KOK), str(KOK / 'native/cfd/tools/hiz'))


def main():
    taban, yeni, cikti = sys.argv[1:4]
    en = {}
    for _ in range(3):
        for ad, yol in (('taban', taban), ('yeni', yeni)):
            r = subprocess.run([sys.executable, '-c', KOD, yol, *VAKA], capture_output=True,
                               text=True, check=True)
            for v, t in json.loads(r.stdout.strip().splitlines()[-1]).items():
                en.setdefault(v, {}).setdefault(ad, []).append(t)
    son = {v: dict(taban_ms=round(1e3 * min(t['taban']), 3), yeni_ms=round(1e3 * min(t['yeni']), 3),
                   oran=round(min(t['yeni']) / min(t['taban']), 3)) for v, t in en.items()}
    for v, t in son.items():
        print(v, t)
    pathlib.Path(cikti).write_text(json.dumps(son, ensure_ascii=False, indent=1) + '\n',
                                   encoding='utf-8')


if __name__ == '__main__':
    main()
