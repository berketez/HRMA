# -*- coding: utf-8 -*-
"""Ters mutasyon (KABUL.md T12): kaynağın geçici kopyasında bozma → derleme → testler.

    python native/cfd/tools/sst/mutasyon.py <geçici dizin> --out kanit.json

Her bozma tek satırdır; `ref` yapısı kopyada artımlı derlenir ve
tests/cfd_native/test_sst_tasinim.py (kopyadaki) koşar. Yakalanmış sayılmak için
derlemenin BAŞARILI ve en az bir testin düşmüş olması gerekir. Ölçümlerin hepsi tek
alt süreçte koştuğundan, her bozmada yalnız ilgili ``olc_*`` kümesi açık bırakılır
(kopyadaki test dosyasında; süre), geri kalan düğümler o turda seçilmez.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

KOK = os.path.abspath(os.path.join(os.path.dirname(__file__), *[os.pardir] * 4))
T, S, M = 'sst_transport.hpp', 'solver_axisym.hpp', 'mb_viscous.hpp'
BOZMALAR = [
    ('k duvarda 0 değil (dışdeğer)', T, '    bk.j_hi = view(std::as_const(ws.zeros));\n', ''),
    ('ω duvar değeri 10 kat küçük', T, ': 10.0 * 6.0 * (ws.wall_mu[i]', ': 6.0 * (ws.wall_mu[i]'),
    ('σ_k ile σ_ω yer değişmiş', T, 'ws.gam_k[c] = mu[c] + s.sigma_k * s.mu_t;',
     'ws.gam_k[c] = mu[c] + s.sigma_w * s.mu_t;'),
    ('çapraz difüzyon kalıntıda yok', T,
     '(out.production_w[c] - out.destruction_w[c]) + out.cross_w[c];',
     '(out.production_w[c] - out.destruction_w[c]);'),
    ('çevresel gerilme S içinde yok', T, 'ur_r * ur_r + hoop * hoop', 'ur_r * ur_r + 0.0 * hoop'),
    ('muscl2 uç eğimi sıfır', T, '            return phi[c + step] - phi[c];\n', '            return 0.0;\n'),
    ('duvar Γ’sı hücreninki', T, 'const double m = j == nj ? gam_wall[i]', 'const double m = j == nj ? 0.0 * gam_wall[i] + gam[c - 1]'),
    ('güncelleme pozitif değil', T, 'return phi * ((phi - delta * (theta * r)) / (phi - delta * r));',
     'return phi + delta + 0.0 * r;'),
    ('giriş iletkenliği örtük değil', T, 'return in.gamma[j] * g.fi.area[q] / g.fi.dn[q];', 'return 0.0;'),
    ('sürücüde ω_w hücre ν’süyle', S, 'wall_[6][i] * config_.R * wall_[4][i] / cell(U, c).p,',
     'mu_[c] / U[c],'),
    ('μ_t S ile yenilenmiyor', S, '                sst_refresh_viscosity(U);\n', ''),
    ('jette hayalet Γ_ω yanlış', M, 'k.pgw[c] = k.pmu[c] + s.sigma_w * s.mu_t;',
     'k.pgw[c] = k.pmu[c] + s.sigma_k * s.mu_t;'),
    ('jette Σ U_f φ_c payı yok', M, '-(net(k.fi.ak, k.fj.ak) - k.tk[c] * vol)', '-(net(k.fi.ak, k.fj.ak))'),
    ('jette arayüz gradyanı taşınmıyor', M, 'k.pg[v * k.np + gi] = link ?', 'k.pg[v * k.np + gi] = (link && v < 8) ?'),
]


#: Hızlı ölçüm kümesi ve onu kullanan düğümler; bozmaya özel ağır kümeler.
HIZLI = {'olc_kahin': 't1_kalinti', 'olc_surucu_kalinti': 't1_surucunun', 'olc_duzgun': 't2_',
         'olc_korunum': 't3_', 'olc_pozitif': 't5_', 'olc_jet_duzgun': 't10_jet_duzgun',
         'olc_jet_capraz': 't10_jet_tek', 'olc_jet_kos': 't10_jet_ilerler',
         'olc_jet_arayuz': 't10_jet_arayuz'}
OZEL = {'giriş iletkenliği örtük değil': {'olc_mms': 't4_'},
        'μ_t S ile yenilenmiyor': {'olc_cozum': 't8_'}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('gecici')
    ap.add_argument('--out')
    ap.add_argument('--yalniz', type=int, nargs='*')
    a = ap.parse_args()
    k = os.path.abspath(a.gecici)
    if not os.path.isdir(k):
        os.makedirs(k)
        for y in ('native/cfd', 'tests', 'hrma', 'data'):
            if os.path.isdir(os.path.join(KOK, y)):
                shutil.copytree(os.path.join(KOK, y), os.path.join(k, y), symlinks=True,
                                ignore=shutil.ignore_patterns('build', '__pycache__', 'static'))
    kaynak = lambda f: os.path.join(k, 'native', 'cfd', 'src', f)       # noqa: E731
    ortam = dict(os.environ, HRMA_NATIVE_JOBS='2', PYTHONPATH=k)
    doc = []
    if a.out and a.yalniz and os.path.exists(a.out):
        doc = json.load(open(a.out, encoding='utf-8'))
    for n, (ad, f, eski, yeni) in enumerate([('temiz ağaç', T, '', '')] + BOZMALAR):
        if a.yalniz and n not in a.yalniz:
            continue
        with open(kaynak(f), encoding='utf-8') as h:
            asil = h.read()
        if eski:
            assert asil.count(eski) >= 1, ad
        try:
            with open(kaynak(f), 'w', encoding='utf-8') as h:
                h.write(asil.replace(eski, yeni, 1) if eski else asil)
            d = subprocess.run(['bash', os.path.join(k, 'native', 'cfd', 'derle.sh'), 'ref'], env=ortam,
                               capture_output=True, text=True)
            if d.returncode:
                sonuc = dict(ad=ad, derlendi=False, not_=d.stderr[-400:])
            else:
                kume = OZEL.get(ad, HIZLI)
                test = 'tests/cfd_native/test_sst_tasinim.py'
                with open(os.path.join(KOK, test), encoding='utf-8') as h:
                    metin = h.read()
                metin = re.sub(r'^def (olc_\w+)\(', lambda e: e.group(0) if e.group(1) in kume
                               else f'def _kapali_{e.group(1)}(', metin, flags=re.M)
                with open(os.path.join(k, test), 'w', encoding='utf-8') as h:
                    h.write(metin)
                p = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-k',
                                    'ref and (' + ' or '.join(kume.values()) + ')', test], cwd=k,
                                   env=ortam, capture_output=True, text=True)
                dusen = sorted(set(re.findall(r'FAILED \S+::(\w+)', p.stdout)))
                sonuc = dict(ad=ad, derlendi=True, dusen=dusen, yakalandi=bool(dusen),
                             ozet=p.stdout.strip().splitlines()[-1])
        finally:
            with open(kaynak(f), 'w', encoding='utf-8') as h:
                h.write(asil)
        print(json.dumps(sonuc, ensure_ascii=False), flush=True)
        doc = [x for x in doc if x['ad'] != ad] + [sonuc]   # yinelenen bozmanın son koşusu geçerli
        if a.out:
            with open(a.out, 'w', encoding='utf-8') as h:
                json.dump(doc, h, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
