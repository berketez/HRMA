# -*- coding: utf-8 -*-
"""KABUL.md ölçütlerini `cikti/*.json`den hükme çevirir (elle sayı aktarılmaz) → `cikti/hukum.json`.

    python native/cfd/tools/sst_sinav/hukum.py

Yakınsamamış koşunun hükmü 'yakınsamadı'dır; sayısı yalnız bilgi olarak yanında durur (K15).
"""
from __future__ import annotations

import os

import numpy as np

import ortak_sinav as O

S = []


def yazdir(no, model, deger, tamam, yakinsadi=True, bilgi=''):
    h = 'yakınsamadı' if not yakinsadi else ('geçti' if tamam else 'KALDI')
    S.append(dict(no=no, model=model, deger=deger, hukum=h, ham_hukum=bool(tamam), bilgi=bilgi))
    print(f'{no:3s} {model:11s} {h:12s} {deger} {bilgi}')


def var(ad):
    return os.path.exists(os.path.join(O.CIKTI, ad))


def tumsek():
    son = {}
    for m in ('sst', 'sa_neg'):
        if not var(f'tumsek_{m}.json'):
            continue
        d = O.oku(f'tumsek_{m}.json')
        k = d['aglar']
        o = son[m] = k[-1]
        y, n = o['yakinsadi'], f"{o['ni']}x{o['nj']}"
        c = o['kiyas']['cf']
        f = {x: float(np.interp(x, c['x'], c['fark'])) for x in (0.6321975, 0.75, 0.8678025)}
        yazdir('B1', m, ' / '.join(f'{100 * v:+.1f}%' for v in f.values()), max(map(abs, f.values())) <= 0.05, y, n)
        yazdir('B2', m, f"RMS {100 * c['rms']:.1f}%, en büyük {100 * c['enbuyuk']:.1f}%",
               c['rms'] <= 0.05 and c['enbuyuk'] <= 0.10, y, n)
        yazdir('B3', m, f"{o['kiyas']['cp']['enbuyuk']:.4f}", o['kiyas']['cp']['enbuyuk'] <= 0.02, y, n)
        if 'gci' in d:
            g = d['gci']['cf_075']
            yazdir('B4', m, f"{g['status']}, p {g['p'] or 0:.2f}, GCI {100 * (g['GCI_fine21'] or 9):.1f}%",
                   g['status'] == 'monotonic' and g['GCI_fine21'] <= 0.05, all(q['yakinsadi'] for q in k))
    if len(son) == 2:
        a, b = son['sst'], son['sa_neg']
        r = a['cf_075'] / b['cf_075'], a['cf_100'] / b['cf_100']
        yazdir('B5', 'SST/SA', f'{r[0]:.3f} (0,966); {r[1]:.3f} (1,080)', r[0] < 1 < r[1],
               a['yakinsadi'] and b['yakinsadi'], f"SA {b['ni']}x{b['nj']}")


def ayrilma():
    """Asıl çekirdek ve çıkış yamalı yapı (`yama/cikis_geri_akis.patch`) ayrı satırlarda."""
    for iz in ('', '_geri'):
        xs = {}
        for m, no, bant in (('sa_neg', 'A1', 0.05), ('sst', 'A2', 0.10)):
            if not var(f'ayrilma_{m}{iz}.json'):
                continue
            k = O.oku(f'ayrilma_{m}{iz}.json')['aglar']
            ad = m + ('+yama' if iz else '')
            for o in k:
                y, n = o['yakinsadi'], f"{o['ni']}x{o['nj']}, kalıntı {max(o['kalinti'], *o['turb_kalinti']):.0e}"
                yazdir(no, ad, f"x_sep {o['x_sep']:.3f} ({100 * o['x_sep_fark']:+.1f}%)",
                       abs(o['x_sep_fark']) <= bant, y, n)
                yazdir('A4', ad, f"en büyük {100 * o['on_enbuyuk']:.1f}%, RMS {100 * o['on_rms']:.1f}%",
                       o['on_enbuyuk'] <= 0.07 and o['on_rms'] <= 0.04, y, n)
                r = o['p_geri_maks'] / 0.9418 - 1
                son_port = np.interp(8.62, o['x'], o['p']) * 25.25
                yazdir('A5', ad, f"{o['p_geri_maks']:.3f} ({100 * r:+.1f}%)", -0.01 <= r <= 0.05, y,
                       f'{n}; son ölçüm deliğinde (x/R* 8,62) {son_port:.3f}')
            xs[m] = k[0]
            if len(k) > 1:
                f = k[-1]['x_sep'] / k[-2]['x_sep'] - 1
                yazdir('A6', ad, f"{k[-2]['x_sep']:.3f} -> {k[-1]['x_sep']:.3f} ({100 * f:+.1f}%)", abs(f) <= 0.03,
                       all(q['yakinsadi'] for q in k))
        if len(xs) == 2:
            yazdir('A3', 'SST<SA' + ('+yama' if iz else ''),
                   f"{xs['sst']['x_sep']:.3f} < {xs['sa_neg']['x_sep']:.3f} (aynı kaba ağ)",
                   xs['sst']['x_sep'] < xs['sa_neg']['x_sep'], all(o['yakinsadi'] for o in xs.values()))


def isi():
    for t in (268, 262):
        for m in ('sst', 'sa_neg'):
            if not var(f'isi_{t}_{m}.json'):
                continue
            k = O.oku(f'isi_{t}_{m}.json')['aglar']
            o = k[-1]
            y, n = o['yakinsadi'], f"{t}, {o['ni']}x{o['nj']}"
            yazdir('I1', m, f"y+ {o['yplus_bogaz']:.2f}", o['yplus_bogaz'] <= 2.0, True, n)
            yazdir('I2', m, f"akış {o['kalinti']:.1e}, türbülans {max(o['turb_kalinti']):.1e}", y, True, n)
            yazdir('I3', m, f"en büyük {100 * o['q_enbuyuk']:.0f}%, ortalama {100 * o['q_ortalama']:+.1f}%",
                   o['q_enbuyuk'] <= 0.21 and abs(o['q_ortalama']) <= 0.08, y, n)
            if len(k) > 1:
                f = k[-1]['tepe_q'] / k[-2]['tepe_q'] - 1
                yazdir('I4', m, f"tepe {o['tepe_q'] / 1e3:.0f} kW/m² ({100 * f:+.1f}%), z/L {o['tepe_z_L']:.3f}",
                       abs(f) <= 0.05 and abs(o['tepe_z_L'] - 0.573) <= 0.03, all(q['yakinsadi'] for q in k[-2:]), n)


def karisim():
    if not var('karisim.json'):
        return
    k = {(q['model'], q['mc'], q['h']): q for q in O.oku('karisim.json')}
    c = lambda *a: k[a]['C_omega_effective']  # noqa: E731
    p = lambda *a: k[a]['phi_mid']            # noqa: E731
    yazdir('K1', 'sst', f"C·Φ {c('sst', 0.3, 0.005):.4f}", 0.065 <= c('sst', 0.3, 0.005) <= 0.100)
    yazdir('K2', 'sst_comp', f"C·Φ {c('sst_comp', 0.3, 0.005):.4f}", 0.065 <= c('sst_comp', 0.3, 0.005) <= 0.100)
    yazdir('K3', 'sst_comp', f"Φ {p('sst_comp', 1.0, 0.005):.3f}", 0.10 <= p('sst_comp', 1.0, 0.005) <= 0.35)
    yazdir('K4', 'sst', f"Φ {p('sst', 1.0, 0.005):.3f}", 0.10 <= p('sst', 1.0, 0.005) <= 0.35)
    for m in ('sa', 'sa_comp'):
        S.append(dict(no='K', model=m, hukum='bilgi',
                      deger=f"C·Φ(0,3) {c(m, 0.3, 0.005):.4f}; Φ(1,0) {p(m, 1.0, 0.005):.3f}"))
        print('K  ', m, 'bilgi       ', S[-1]['deger'])
    if ('sst_comp', 1.0, 0.0025) in k:
        f = p('sst_comp', 1.0, 0.0025) / p('sst_comp', 1.0, 0.005) - 1
        yazdir('K5', 'sst_comp', f'{100 * f:+.1f}%', abs(f) <= 0.05)
    if var('sikisma_k6.json'):
        d = O.oku('sikisma_k6.json')
        e = max(map(abs, d['acik_cf_fark'].values()))
        r = O.oku('sikisma_k6_ref.json')['bit_ayni'] if var('sikisma_k6_ref.json') else {}
        yazdir('K6', 'yama', f"ref bit-aynı {sum(r.values())}/{len(r)}; fast {sum(d['bit_ayni'].values())}/"
               f"{len(d['bit_ayni'])}; levha c_f {100 * e:.4f}%", bool(r) and all(r.values()) and e <= 0.005)


def sure():
    """S: koşu başına süre, çevrim ve son kalıntı (tek tablo)."""
    t = []
    for ad in sorted(os.listdir(O.CIKTI)):
        if not ad.endswith('.json') or not ad.startswith(('tumsek_', 'ayrilma_', 'isi_')) or '_dene' in ad:
            continue
        for o in O.oku(ad)['aglar']:
            t.append(dict(kosu=ad[:-5], ag=f"{o['ni']}x{o['nj']}", sure_s=o['sure_s'], cevrim=o['cevrim'],
                          neden=o['neden'], kalinti=o['kalinti'], turb=max(o['turb_kalinti']), yakinsadi=o['yakinsadi']))
            q = t[-1]
            print(f"S  {q['kosu']:24s} {q['ag']:8s} {q['sure_s']:6.0f} s {q['cevrim']:5d} çevrim  akış {q['kalinti']:.0e}  "
                  f"türb {q['turb']:.0e}  {'yakınsadı' if q['yakinsadi'] else 'YAKINSAMADI'}")
    return t


if __name__ == '__main__':
    for f in (tumsek, ayrilma, isi, karisim):
        f()
    O.yaz('hukum.json', dict(olcutler=S, sureler=sure()))
