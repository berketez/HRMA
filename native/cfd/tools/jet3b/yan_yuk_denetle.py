# -*- coding: utf-8 -*-
"""Yan yük kurulumunun ölçüt tablosu (olcut_kurulum.json S1–S7).

    PYTHONPATH=<build>/fast/site python native/cfd/tools/jet3b/yan_yuk_denetle.py \
        <koşu dizini> <prova dizini> [sonuc.json]
"""

import json
import pathlib
import re
import sys

import numpy as np

import vakalar as v
from hrma.cfd3d import cases_sideload as sl
from hrma.cfd3d.mesh3d import cell_count, cell_volumes

import hrma_cfd_native as native

pl = v.pl
LIM = json.loads((sl.DATA / 'olcut_kurulum.json').read_text('utf-8'))['olcutler']


def load(p):
    return json.loads(p.read_text('utf-8')) if p.exists() else None


def main():
    run, trial = map(pathlib.Path, sys.argv[1:3])
    rows = []

    def add(key, what, value, limit, ok, note=''):
        rows.append(dict(olcut=key, nicelik=what, deger=value, sinir=limit,
                         gecti=None if ok is None else bool(ok), not_=note))

    d = sl.read_contour_file()
    k, lim = d['denetim'], LIM['S1']['sinir_rt']
    e = max(abs(x - 18.40) for x in k['cikis_x_bolu_rt']['sekil'])
    add('S1', 'çıkış x farkı [r*]', e, lim, e <= lim)
    e = max(abs(r - 38.0 ** 0.5) for r in k['cikis_r_bolu_rt']['sekil'])
    add('S1', 'çıkış r farkı [r*]', e, lim, e <= lim)
    e = float(np.abs(np.subtract(k['istasyonlar']['sekil'],
                                 sl.CASE['kulite_x_over_rt'])).max())
    add('S1', 'Kulite istasyonu farkı [r*]', e, lim, e <= lim)
    e = d['top_uyumu']['artik_en_buyuk_r']
    add('S1', 'TOP biçimine artık [r*]', e, 0.02, e <= 0.02)
    q = load(run / 'yan_yuk_euler.json')
    if q:
        add('S2', 'duvar p, en büyük bağıl fark', q['max_relative'],
            LIM['S2']['sinir_bagil'], q['max_relative'] <= LIM['S2']['sinir_bagil'])
        add('S2', 'duvar p, RMS bağıl fark', q['rms_relative'], LIM['S2']['sinir_rms'],
            q['rms_relative'] <= LIM['S2']['sinir_rms'])
        r = np.abs(q['ports']['relative'])
        x = np.array(q['ports']['x_over_rt'])
        m = np.abs(x - 3.0) > 0.1
        add('bilgi', 'x/r* 3,0 portu dışında en büyük', float(r[m].max()), None, None,
            'port bütün NPR\'lerde aynı sapmayı gösteriyor')
    want, band = LIM['S3']['beklenen_x_rt'], LIM['S3']['sinir_rt']
    ends = {}
    for cut in (5, 6, 8):
        q = load(run / f'yan_yuk_urans_{cut}.json')
        if q:
            ends[cut] = q
    if 6 in ends:
        q = ends[6]
        x = q['x_sep_over_rt']
        late = q['x_sep_last_30_percent']
        add('S3', 'ayrılma başlangıcı x/r* (son an)', x, band,
            x is not None and abs(x - want) <= band,
            f'hedef {want}; t = {q["time_s"] * 1e3:.2f} ms, son %30: '
            f'{late[0]:.2f} – {late[2]:.2f}')
    others = [c for c in ends if c != 6]
    if 6 in ends and others:
        c = others[0]
        e = abs(ends[c]['x_sep_over_rt'] - ends[6]['x_sep_over_rt'])
        add('S4', f'kesme {c} ⟷ 6 ayrılma yeri farkı [r*]', e, LIM['S4']['sinir_rt'],
            e <= LIM['S4']['sinir_rt'])
    else:
        add('S4', 'başlangıç tahmininden bağımsızlık', None, LIM['S4']['sinir_rt'],
            None, 'ikinci başlangıç koşulmadı')
    mesh = sl.full_mesh(48)            # asıl koşunun ağı
    flow = {**mesh, 'patches': [{**p, 'kind': 'farfield', 'params': {
        'p': 1e5, 'T': 300.0, 'u': [2.0 * (1.4 * 287.0 * 300.0) ** 0.5, 0.0, 0.0]}}
        for p in mesh['patches']]}
    core = native.e3.Euler3D(flow, gamma=1.4, R=287.0)
    rho, a = 1e5 / (287.0 * 300.0), (1.4 * 287.0 * 300.0) ** 0.5
    worst = 0.0
    U = [pl.conserved(*(np.full(tuple(n - 1 for n in b['nodes'].shape[:3]), w)
                        for w in (rho, 2.0 * a, 0.0, 0.0, 1e5)), 1.4)
         for b in mesh['blocks']]
    rate, _ = core.residual(U)
    # Ölçek: hücrenin kendi yüz akısı (en küçük hacim en büyük kalıntıyı verir).
    for b, r in zip(mesh['blocks'], rate):
        vol = cell_volumes(b['nodes'])
        n = b['nodes']
        L = np.linalg.norm(n[1:, 1:, 1:] - n[:-1, :-1, :-1], axis=-1)
        scale = np.array([rho, rho * a, rho * a, rho * a, rho * a * a]) * a
        worst = max(worst, float((np.abs(r) * vol / (L * L) / scale[:, None, None, None]
                                  ).max()))
    add('S5', f'serbest akım kalıntısı, {cell_count(mesh)} hücre', worst,
        LIM['S5']['sinir'], worst <= LIM['S5']['sinir'],
        f'kapanış {mesh["meta"]["validation"]["closure_max"]:.1e}')
    log = trial / 'ilerleme.log'
    q = load(trial / 'kosu.json')
    if q and log.exists():
        text = log.read_text('utf-8')
        n = len(re.findall(r'^\S+ \S+ (?:adım|oturma|rampa) ?t? ?', text, re.M))
        add('S6', 'prova: istatistik adımı', q['steps_done'], None, None,
            f'KISMEN: bütçede durdu, ara kaydı var: '
            f'{(trial / "ara_kayit" / "durum.json").exists()}, sürdürüldü: '
            f'{"SÜRDÜRÜLDÜ" in text}, {n} ilerleme satırı, t = {q["time_s"]:.3g} s; '
            'bit-aynılık burada ölçülmedi (A17 testi Z6)')
    if 6 in ends:
        coarse = sl.coarse_mesh(first_cell=ends[6]['first_cell_m'],
                                nozzle_only=True)
        with np.load(run / 'yan_yuk_urans_6.npz') as z:
            U = [z[f'u{b}'] for b in range(len(coarse['blocks']))]
        V = sl.revolve(coarse, U, mesh)
        f = 360.0 / coarse['meta']['wedge_deg']
        for kx, name in ((0, 'kütle'), (4, 'enerji')):
            s = lambda m, W: sum(float((w[kx] * cell_volumes(b['nodes'])).sum())
                                 for b, w in zip(m['blocks'], W)
                                 if b['name'].startswith('nozzle'))
            e = abs(s(mesh, V) / (f * s(coarse, U)) - 1.0)
            add('S7', f'nozuldaki {name} toplamı, bağıl fark', e,
                LIM['S7']['sinir_bagil'], e <= LIM['S7']['sinir_bagil'])
    for r in rows:
        x = lambda q: '—' if q is None else (f'{q:.3g}' if isinstance(q, float) else q)
        print(r['olcut'].ljust(6), r['nicelik'].ljust(46), x(r['deger']), '/', x(r['sinir']),
              {True: 'geçti', False: 'KALDI', None: '—'}[r['gecti']], r['not_'])
    if len(sys.argv) > 3:
        v.dump(sys.argv[3], {'schema': 'hrma.cfd3d.a5.kurulum_sonuc/1', 'tablo': rows})


if __name__ == '__main__':
    main()
