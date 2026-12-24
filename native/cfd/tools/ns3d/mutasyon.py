# -*- coding: utf-8 -*-
"""Ters mutasyon (M1): viskoz ve SA kaynağının KOPYASINDA bozmalar.

    python native/cfd/tools/ns3d/mutasyon.py <boş çalışma dizini> [bozma adı …]

Kaynak ağaca dokunmaz: ``native/cfd`` verilen dizine kopyalanır, her bozma orada
derlenir (ref) ve ölçüm işlevleri o eklentiyle koşar. Bozulmamış kopya da koşar.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys

BURASI = pathlib.Path(__file__).resolve()
CFD, KOK = BURASI.parents[2], BURASI.parents[4]

BOZMALAR = [
    ('stokes_eksik', 'e3_viscous.hpp', '(gr[0][2][k] + gr[2][0][k]) * nz[k] - lam * nx[k])',
     '(gr[0][2][k] + gr[2][0][k]) * nz[k])'),
    ('devrik_gradyan', 'e3_viscous.hpp', '(gr[0][1][k] + gr[1][0][k]) * ny[k]',
     '(gr[0][1][k] + gr[0][1][k]) * ny[k]'),
    ('isi_isareti', 'e3_viscous.hpp', 'tz * val[2][k] + heat) * area[k]',
     'tz * val[2][k] - heat) * area[k]'),
    ('yuz_agirligi_ters', 'e3_viscous.hpp', 'val[f][k] = w[k] * pl[k] + (1.0 - w[k]) * pr[k];',
     'val[f][k] = w[k] * pr[k] + (1.0 - w[k]) * pl[k];'),
    ('gradyan_tek_dizin_doner', 'e3_viscous.hpp',
     'const Vec3 u = k.rotation.apply({row[0][m], row[1][m], row[2][m]});',
     'const Vec3 u{row[0][m], row[1][m], row[2][m]};'),
    ('duvar_turevi_birinci_mertebe', 'e3_viscous.hpp', 'o.b2 = -s1 / (s2 * (s2 - s1));',
     'o.b2 = 0.0;'),
    ('turbulansli_isi_yok', 'e3_viscous.hpp', 'cond[k] = cfg_.gas.conductivity(mu[k], mt);',
     'cond[k] = cfg_.gas.conductivity(mu[k], 0.0 * mt);'),
    ('simetri_normal_gerilme', 'e3_viscous.hpp', '(div - inner + dn)) * f.area',
     '(div - 0.0 * inner + dn)) * f.area'),
    ('duvar_isi_isareti', 'e3_viscous.hpp', 'F[4] = -w.q * f.area;', 'F[4] = w.q * f.area;'),
    ('sa_cb2_isareti', 'e3_sa.hpp', 'cb2 * rho * grad2 - gam / rho * cross',
     'cb2 * -rho * grad2 - gam / rho * cross'),
    ('sa_yogunluk_terimi_yok', 'e3_sa.hpp', 'cb2 * rho * grad2 - gam / rho * cross',
     'cb2 * rho * grad2 - 0.0 * gam / rho * cross'),
    ('sa_akis_asagi', 'e3_sa.hpp', 'return mass >= 0.0 ? l : r;', 'return mass >= 0.0 ? r : l;'),
    ('periyodik_duvar_kopyasi_yok', 'e3_wall_distance.hpp', 'if (f.rotation_deg == 0.0) {',
     'if (f.rotation_deg != -1.0e9) {'),
]

OLC = '''
import json, math
from tests.cfd_native import test_n3_viskoz as v, test_n3_sa as sa
def hukum():
    s = v.olc_temel()
    for ad in ('gradyan', 'gradyan_T', 'kuvvet', 'enerji_afin', 'isi', 'duvar_turevi'):
        if not s[ad] <= v.V1_DOGRUSAL: return 'V1 ' + ad
    if not s['korunum'] <= v.V6_KORUNUM: return 'V6'
    if not max(v.olc_simetri().values()) <= v.V4_DONME: return 'simetri'
    if not max(v.olc_donme_bolme().values()) <= v.V4_DONME: return 'V4/V5'
    if not max(sa.olc_uzaklik().values()) <= sa.T1_UZAKLIK: return 'T1'
    if abs(sa.olc_yukari_akis()['oran'] - 1.0) > 1e-9: return 'yukarı akış'
    b = [v.boru_kos(4 * m, 4 * m) for m in (2, 4, 8)]
    if any(q['neden'] != 'converged' for q in b): return 'boru yakınsamadı'
    if not (math.log2(b[-2]['u_L2'] / b[-1]['u_L2']) >= v.P1_MERTEBE
            and math.log2(b[-2]['T_L2'] / b[-1]['T_L2']) >= v.P1_MERTEBE): return 'P1'
    if any(abs(b[-1][ad]) > v.P2_BORU for ad in ('tau', 'q', 'T_merkez')): return 'P2/P3'
    s = sa.olc_sa_uretilmis()
    for q in s.values():
        if any(z['neden'] != 'converged' for z in q): return 'SA ÜÇ yakınsamadı'
    p = {k: v.mertebeler(q, 'L2')[-1] for k, q in s.items()}
    if not (p['upwind1'][5] >= sa.T3_BIRINCI and p['muscl2'][5] >= sa.T3_IKINCI): return 'T3'
    if min(p['muscl2'][1:4]) < v.V3_MERTEBE or min(p['muscl2'][0], p['muscl2'][4]) < 1.4: return 'T3 ortalama akış'
    return None
try:
    print('HUKUM' + json.dumps(hukum(), ensure_ascii=False))
except Exception as e:
    print('HUKUM' + json.dumps(type(e).__name__ + ': ' + str(e)[:120], ensure_ascii=False))
'''


def main(dizin, adlar=()):
    bozmalar = [b for b in BOZMALAR if not adlar or b[0] in adlar]
    d = pathlib.Path(dizin).resolve()
    if d.exists() and any(d.iterdir()):
        raise SystemExit(f'dizin boş değil: {d}')
    d.mkdir(parents=True, exist_ok=True)
    k = d / 'cfd'
    shutil.copytree(CFD, k, ignore=shutil.ignore_patterns('build', 'tools', '__pycache__'))
    ortam = dict(os.environ, PYTHONPATH=f'{k / "build/ref/site"}:{KOK}', HRMA_NATIVE_JOBS='3')
    ortam.pop('HRMA_NATIVE_BUILD_ROOT', None)
    sonuc = []
    for ad, dosya, eski, yeni in [('bozulmamış', None, None, None)] + bozmalar:
        if dosya:
            yol = k / 'src' / dosya
            metin = yol.read_text(encoding='utf-8')
            assert metin.count(eski) == 1, (ad, metin.count(eski))
            yol.write_text(metin.replace(eski, yeni), encoding='utf-8')
        r = subprocess.run(['bash', str(k / 'derle.sh'), 'ref'], env=ortam, capture_output=True,
                           text=True)
        if r.returncode:
            h = 'DERLENMEDİ'
        else:
            r = subprocess.run([sys.executable, '-c', OLC], env=ortam, cwd=KOK,
                               capture_output=True, text=True)
            satir = [q for q in r.stdout.splitlines() if q.startswith('HUKUM')]
            h = json.loads(satir[-1][5:]) if satir else f'çöktü ({r.returncode})'
        sonuc.append((ad, h))
        print(f'{ad}: {"YEŞİL" if h is None else "yakalandı → " + str(h)}', flush=True)
        if dosya:
            yol.write_text(metin, encoding='utf-8')
    kacan = [ad for ad, h in sonuc[1:] if h is None or h == 'DERLENMEDİ']
    print(json.dumps(dict(kontrol=sonuc[0][1], bozma=len(bozmalar), kacan=kacan),
                     ensure_ascii=False))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2:])
