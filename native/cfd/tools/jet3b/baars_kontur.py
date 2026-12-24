# -*- coding: utf-8 -*-
"""Baars ve ark. 2012 Şekil 6a-d'nin VEKTÖR yollarından TOP konturu ve duvar basıncı.

Metin koordinat vermiyor; ama raporun PDF'inde Şekil 6'nın kontur çizgisi ve
statik basınç işaretçileri vektördür. Eksen ölçeği eksen tiklerinden, denetim
metindeki bağımsız sayılardan gelir (çıkış x/r* = 18,40, A_e/A* = 38, Kulite
istasyonları 9,73 / 12,07 / 14,40 / 16,73, 37 port, aralık 0,45).

    python native/cfd/tools/jet3b/baars_kontur.py [PDF] [çıktı.json]

`pdftocairo` (poppler) gerekir. Kontur ayrıca kuramsal TOP biçimiyle uydurulur:
boğaz arkası yay (R_d) + ona teğet parabol (ikinci derece Bézier; θ_n, θ_e).
"""

import json
import pathlib
import re
import subprocess
import sys
import tempfile

import numpy as np

PDF = ('/Users/apple/HRMA-kaynaklar/indirilen/'
       'Baars_2012_NASA_wall_pressure_unsteadiness_side_loads.pdf')
ROOT = pathlib.Path(__file__).resolve().parents[4]
OUT = ROOT / 'data/cfd3d_referans/a5/kurulum/baars_2012_top_kontur.json'
LENGTH, AREA_RATIO = 18.40, 38.0                      # s. 9-10
STATIONS = (9.73, 12.07, 14.40, 16.73)                # s. 10
NPR = {'a': (24.0, 25.0, 26.0), 'b': (28.3, 30.2, 31.0),
       'c': (38.0, 40.0, 45.1), 'd': (48.0, 50.0)}    # Şekil 6 göstergeleri


def paths(pdf):
    with tempfile.TemporaryDirectory() as d:
        svg = pathlib.Path(d) / 's.svg'
        subprocess.run(['pdftocairo', '-svg', '-f', '13', '-l', '13', pdf,
                        str(svg)], check=True)
        text = svg.read_text()
    out = []
    for m in re.finditer(r'<path ([^>]*?)/>', text, re.S):
        d = re.search(r'\bd="([^"]*)"', m.group(1)).group(1)
        # Bézier: bütün denetim noktaları alınır (daire işaretçinin ortası).
        xy = np.array(re.findall(r'-?\d+\.?\d*', d), float).reshape(-1, 2)
        out.append((xy, 'C' in d, 'fill="none"' in m.group(1)))
    return out


def ticks(P, box):
    """Panelin x (5, 10, 15) ve sağ eksen (0,2 … 2,0) tikleri → ölçek."""
    x0, x1, y0, y1 = box
    xs, ys = set(), set()
    for p, _, _ in P:
        if len(p) != 2:
            continue
        a, b = p
        if a[0] == b[0] and abs(a[1] - y0) < 1 and 10 < b[1] - a[1] < 20:
            xs.add(round(a[0], 3))
        if a[1] == b[1] and abs(a[0] - x1) < 1 and 10 < a[0] - b[0] < 20 \
                and y0 - 1 < a[1] < y1 + 1:
            ys.add(round(a[1], 3))
    return np.array(sorted(xs)), np.array(sorted(ys))


def panels(P):
    """Kontur eğrilerinin bulunduğu dört panel, yukarıdan aşağı (a, b, c, d)."""
    right = [p for p, _, _ in P if len(p) == 2 and p[0, 0] == p[1, 0]
             and abs(p[0, 1] - p[1, 1]) > 700 and 2650 < p[0, 0] < 2720]
    seen = {}
    for p in right:
        seen[round(p[:, 1].min(), -1)] = (p[:, 1].min(), p[:, 1].max(), p[0, 0])
    return [seen[k] for k in sorted(seen, reverse=True)]


def extract(pdf):
    P = paths(pdf)
    out = {}
    for tag, (y0, y1, xr) in zip('abcd', panels(P)):
        tx, ty = ticks(P, (0, xr, y0, y1))
        tx = tx[(tx > 1300) & (tx < xr - 100)]
        if len(tx) != 3 or len(ty) != 10:
            raise SystemExit(f'panel {tag}: tik sayısı {len(tx)}, {len(ty)}')
        kx = (tx[2] - tx[0]) / 10.0
        x_of = lambda x: 5.0 + (x - tx[0]) / kx
        ky = (ty[-1] - ty[0]) / 1.8
        p_of = lambda y: 0.2 + (y - ty[0]) / ky           # sol eksen p_w/p_a
        r_of = lambda y: 8.0 - (y - ty[0]) / (ky * 0.8) * 8.0   # sağ eksen
        inside = [(p, c, f) for p, c, f in P
                  if p[:, 0].min() > tx[0] - 5.2 * kx and p[:, 0].max() < xr + 1
                  and p[:, 1].min() > y0 - 1 and p[:, 1].max() < y1 + 1]
        curve = [p for p, c, f in inside if f and not c and len(p) > 100]
        curve = np.concatenate(sorted(curve, key=lambda p: p[0, 0]))
        line = np.stack([x_of(curve[:, 0]), r_of(curve[:, 1])], 1)
        kinds = {'circle': [], 'square': [], 'triangle': []}
        for p, c, f in inside:
            w, h = np.ptp(p, axis=0)
            if not f or not (15 < w < 45 and 15 < h < 45):
                continue
            mid = 0.5 * (p.max(0) + p.min(0))
            if c:
                kinds['circle'].append(mid)
            elif len(p) == 5:
                kinds['square'].append(mid)
            elif len(p) == 4:
                # Aşağı bakan eşkenar üçgenin ağırlık merkezi.
                kinds['triangle'].append(p[:3].mean(0))
        profile = {}
        for npr, k in zip(NPR[tag], ('circle', 'square', 'triangle')):
            q = np.array(kinds[k])
            q = q[np.argsort(q[:, 0])]
            v = np.stack([x_of(q[:, 0]), p_of(q[:, 1])], 1)
            # Gösterge kutusundaki örnek işaretçi ilk porttan (1,60) öncedir.
            profile[str(npr)] = v[v[:, 0] > 1.55]
        out[tag] = {'line': line, 'profile': profile, 'units_per_rt': kx,
                    'stations': sorted({round(float(x_of(p[0, 0])), 3)
                                        for p, _, _ in P if len(p) == 2
                                        and p[0, 0] == p[1, 0]
                                        and abs(np.ptp(p[:, 1]) - (y1 - y0)) < 2
                                        and p[0, 0] < xr - 20})}
    return out


def top_contour(Rd, tn, te, x, length=LENGTH, re_=np.sqrt(AREA_RATIO)):
    """Yay + parabol (Bézier). Açılar rad; yarıçaplar r* cinsinden."""
    xn, rn = Rd * np.sin(tn), 1.0 + Rd * (1.0 - np.cos(tn))
    a, b = np.tan(tn), np.tan(te)
    xq = (re_ - rn + a * xn - b * length) / (a - b)
    rq = rn + a * (xq - xn)
    t = np.linspace(0.0, 1.0, 2001)
    bx = (1 - t) ** 2 * xn + 2 * t * (1 - t) * xq + t * t * length
    br = (1 - t) ** 2 * rn + 2 * t * (1 - t) * rq + t * t * re_
    return np.where(x < xn, 1.0 + Rd - np.sqrt(np.maximum(
        Rd ** 2 - np.minimum(x, xn) ** 2, 0.0)), np.interp(x, bx, br))


def main():
    from scipy.optimize import least_squares
    pdf = sys.argv[1] if len(sys.argv) > 1 else PDF
    out = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else OUT
    E = extract(pdf)
    x = np.linspace(0.05, LENGTH - 0.02, 368)
    R = np.stack([np.interp(x, e['line'][:, 0], e['line'][:, 1])
                  for e in E.values()])
    mean = R.mean(0)
    best = min((least_squares(lambda q: top_contour(*q, x) - mean, (rd, tn, te),
                              x_scale=(0.1, 0.05, 0.05),
                              bounds=((0.02, 0.2, 0.0), (3.0, 1.0, 0.4)))
                for rd in (0.2, 0.4, 0.8) for tn in (0.5, 0.65)
                for te in (0.08, 0.15)), key=lambda s: s.cost)
    Rd, tn, te = best.x
    J = np.linalg.inv(best.jac.T @ best.jac) * 2 * best.cost / (len(x) - 3)
    res = best.fun
    for tag, e in E.items():
        print(tag, 'uç', e['line'][0].round(4), e['line'][-1].round(4),
              'istasyon', e['stations'],
              {k: len(v) for k, v in e['profile'].items()})
    print('paneller arası yayılım', np.ptp(R, axis=0).max().round(4))
    print('TOP uyumu R_d %.4f θ_n %.3f° θ_e %.3f°' % (
        Rd, np.degrees(tn), np.degrees(te)), '±',
        np.degrees(np.sqrt(np.diag(J))[1:]).round(3), np.sqrt(J[0, 0]).round(4),
        'artık en büyük %.4f, RMS %.4f' % (abs(res).max(), np.sqrt((res**2).mean())))
    step = np.concatenate([np.arange(0, 2, 0.05), np.arange(2, LENGTH, 0.2),
                           [LENGTH]])
    end = {t: e['line'][-1] for t, e in E.items()}
    data = {
        'schema': 'hrma.cfd3d.kontur/1', 'kimlik': 'baars_2012_top',
        'nitelik': 'ŞEKİLDEN: vektör yolu (piksel okuması değil)',
        'kaynak': 'Baars, Tinney, Ruf, Brown, McDaniels, NASA NTRS 20120014182, '
                  's. 13 Şekil 6a-d: kontur çizgisi (sağ eksen r/r*) ve statik '
                  'basınç işaretçileri. s. 11: çizgiler "shape of the nozzle '
                  'contour" için çizilmiş.',
        'denetim': {
            'cikis_x_bolu_rt': {'metin': LENGTH, 'sekil': [
                round(float(v[0]), 4) for v in end.values()]},
            'cikis_r_bolu_rt': {'metin_kok_38': round(float(np.sqrt(AREA_RATIO)), 4),
                                'sekil': [round(float(v[1]), 4) for v in end.values()]},
            'istasyonlar': {'metin': list(STATIONS),
                            'sekil': E['a']['stations'][-4:]},
            'paneller_arasi_en_buyuk_fark_r': round(float(np.ptp(R, axis=0).max()), 5)},
        'top_uyumu': {
            'bicim': 'boğaz arkası yay + teğet parabol (ikinci derece Bézier), '
                     'uçlar metinden', 'Rd_bolu_rt': round(float(Rd), 4),
            'theta_n_derece': round(float(np.degrees(tn)), 3),
            'theta_e_derece': round(float(np.degrees(te)), 3),
            'artik_en_buyuk_r': round(float(abs(res).max()), 5),
            'artik_rms_r': round(float(np.sqrt((res ** 2).mean())), 5)},
        'yakinsak_bolum': 'KAYNAK VERMİYOR; varsayım cases_sideload.py içinde',
        'noktalar_x_r_bolu_rt': np.round(np.stack(
            [step, np.interp(step, x, mean)], 1), 4).tolist(),
        'duvar_basinci_pw_bolu_pa': {
            npr: np.round(v, 4).tolist()
            for e in E.values() for npr, v in e['profile'].items()}}
    data['noktalar_x_r_bolu_rt'][0] = [0.0, 1.0]
    data['noktalar_x_r_bolu_rt'][-1] = [LENGTH, round(float(np.sqrt(AREA_RATIO)), 4)]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), 'utf-8')


if __name__ == '__main__':
    main()
