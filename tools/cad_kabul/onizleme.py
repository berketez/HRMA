#!/usr/bin/env python3
"""Sabit kameralardan önizleme + nesne kimliği kareleri (pyvista; CV-10).

    python tools/cad_kabul/onizleme.py <ağ.npz> <çıktı dizini> [görünüm ...]

Her görünüm iki kare yazar: ``<ad>.png`` (ışıklı) ve ``<ad>_kimlik.png``
(her pikselde parçanın sırası; kesit kapağı ayrı işaretli). Denetimler yalnız
kimlik karesini okur. ``<ad>.json`` kamerayı taşır: etiketler aynı kamerayla
oturtulur. Yazılımsal GL bulunursa durur (yüklü makinede saatler sürer).
"""

import json
import pathlib
import sys
import warnings

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gorunum import FIT, H, VIEWS, W, look  # noqa: E402

warnings.filterwarnings('ignore')
BACK = np.array([247, 248, 250], np.uint8)
CAP_BIT = 128


def camera(nokta, yon, kaplama=FIT):
    """Dik izdüşüm kamerası: ``{'o','sag','ust','yon','mm_px'}``."""
    yon = np.array(yon, float) / np.linalg.norm(yon)
    ust = np.array([0., 1., 0.])
    sag = np.cross(ust, yon)
    sag /= np.linalg.norm(sag)
    ust = np.cross(yon, sag)
    a, b = nokta @ sag, nokta @ ust
    mm_px = max((a.max() - a.min()) / W, (b.max() - b.min()) / H) / kaplama
    o = sag * (a.max() + a.min()) / 2 + ust * (b.max() + b.min()) / 2
    return {'o': o, 'sag': sag, 'ust': ust, 'yon': yon, 'mm_px': mm_px}


def project(kam, p):
    p = np.asarray(p, float) - kam['o']
    return np.stack([W / 2 + p @ kam['sag'] / kam['mm_px'],
                     H / 2 - p @ kam['ust'] / kam['mm_px']], axis=-1)


def encode(i, kapak=False):
    """Parça sırası -> RGB (R: sıra, G: üst bayt + kapak biti)."""
    k = i + 1
    return (k & 255, (k >> 8) | (CAP_BIT if kapak else 0), 77)


def decode(png):
    """``(sıra ya da -1, kapak mı)`` dizileri."""
    from PIL import Image
    a = np.asarray(Image.open(png).convert('RGB')).astype(int)
    ok = a[:, :, 2] == 77
    k = a[:, :, 0] + 256 * (a[:, :, 1] & (CAP_BIT - 1)) - 1
    return np.where(ok, k, -1), ok & ((a[:, :, 1] & CAP_BIT) > 0)


def select(d, bilgi, ad):
    """Görünümün ağları: ``[(sıra, noktalar, üçgenler, kapak)]`` + kadraj."""
    tur, _yon, kadraj, _tr, _en = VIEWS[ad]
    anahtar = 'tam' if tur == 'patlak' else tur
    out = []
    for i, p in enumerate(bilgi['parts']):
        if f'{i}_{anahtar}_v' not in d:
            continue
        v, t = d[f'{i}_{anahtar}_v'], d[f'{i}_{anahtar}_t']
        if not len(t) or (kadraj == 'plaka' and p['role'] != 'injector_plate'):
            continue
        if tur == 'patlak':
            v = v + np.array(p['offset'], np.float32)
        out.append((i, v.astype(float), t.astype(np.int64),
                    d[f'{i}_{anahtar}_k']))
    if not out:
        return [], None
    if kadraj == 'kafa':
        # Baş taraf: gövde boyunun ilk %30'u, tam yükseklik.
        xs = np.concatenate([v[:, 0] for _i, v, _t, _k in out])
        x0, x1 = xs.min(), xs.max()
        r = max(np.abs(v[:, 1]).max() for _i, v, _t, _k in out)
        x1 = min(x0 + max(0.30 * (x1 - x0), 1.6 * r), x1)
        n = np.array([[a, b, 0.] for a in (x0, x1) for b in (-r, r)])
    elif kadraj == 'kapak':
        n = np.concatenate([v[t[k].ravel()] for _i, v, t, k in out if k.any()]
                           or [np.concatenate([v for _i, v, _t, _k in out])])
    else:
        n = np.concatenate([v for _i, v, _t, _k in out])
    return out, n


def _mesh(pv, v, t):
    return pv.PolyData(v, np.hstack(
        [np.full((len(t), 1), 3), t]).ravel())


def _light(pv, pl):
    for konum, g in (((-.5, 1.2, 1.0), .70), ((1.0, .4, .9), .42),
                     ((.1, -1., .5), .22)):
        pl.add_light(pv.Light(position=[c * 5000 for c in konum],
                              focal_point=(0, 0, 0), intensity=g,
                              light_type='scene light'))
    pl.add_light(pv.Light(light_type='headlight', intensity=.34))


def _aim(pl, kam, nokta):
    boy = float(np.ptp(nokta, axis=0).max()) * 4 + 100
    f = kam['o'] + kam['yon'] * float((nokta @ kam['yon']).mean())
    pl.camera.focal_point = tuple(f)
    pl.camera.position = tuple(f + kam['yon'] * boy)
    pl.camera.up = tuple(kam['ust'])
    pl.camera.parallel_projection = True
    pl.camera.parallel_scale = kam['mm_px'] * H / 2
    pl.camera.clipping_range = (boy * .01, boy * 2.5)


def _plotter(pv, renk, aa):
    pl = pv.Plotter(off_screen=True, window_size=(W, H), lighting='none')
    pl.set_background(tuple(int(q) for q in renk))
    if aa:
        pl.enable_anti_aliasing('ssaa')
    else:
        pl.disable_anti_aliasing()
        pl.ren_win.SetMultiSamples(0)
    return pl


def hatch(rgb, sira, kapak):
    """Kesit yüzüne 45° tarama: yön ve sıklık parçadan parçaya değişir."""
    y, x = np.mgrid[0:H, 0:W]
    s = np.where(sira % 2 == 0, 1, -1)
    adim = 9 + 2 * (sira % 3)
    cizgi = kapak & (((x + s * y) % adim) == 0)
    out = rgb.astype(float)
    out[cizgi] *= .72
    return out.astype(np.uint8)


def render(npz, cikti, adlar=None):
    import pyvista as pv
    from PIL import Image
    d = dict(np.load(npz))
    bilgi = json.loads(str(d['bilgi']))
    cikti = pathlib.Path(cikti)
    cikti.mkdir(parents=True, exist_ok=True)
    yazilan = []
    for ad in adlar or VIEWS:
        ogeler, nokta = select(d, bilgi, ad)
        if not ogeler:
            continue
        kam = camera(nokta, VIEWS[ad][1],
                     .96 if VIEWS[ad][2] in ('kafa', 'kapak') else FIT)
        # 1) kimlik karesi
        pl = _plotter(pv, (0, 0, 0), False)
        for i, v, t, k in ogeler:
            for sec, kp in ((~k, False), (k, True)):
                if sec.any():
                    pl.add_mesh(_mesh(pv, v, t[sec]), lighting=False,
                                color=tuple(q / 255 for q in encode(i, kp)))
        _aim(pl, kam, nokta)
        pl.show(auto_close=False)
        gl = [s.split(':', 1)[1].strip() for s in
              pl.render_window.ReportCapabilities().splitlines()
              if 'renderer string' in s]
        if not gl or any(a in gl[0].lower() for a in (
                'llvmpipe', 'swiftshader', 'osmesa', 'softpipe')):
            raise SystemExit(f'yazılımsal GL: {gl}')
        pl.screenshot(str(cikti / f'{ad}_kimlik.png'))
        pl.close()
        sira, kapak = decode(cikti / f'{ad}_kimlik.png')
        # 2) ışıklı kare
        pl = _plotter(pv, BACK, True)
        _light(pv, pl)
        for i, v, t, k in ogeler:
            renk, metal, _p = look(bilgi['parts'][i])
            q = _mesh(pv, v, t[~k])
            if q.n_cells:
                pl.add_mesh(q.clean().compute_normals(
                    split_vertices=True, feature_angle=22), color=renk,
                    specular=.45 * metal + .05, specular_power=20,
                    ambient=.20, diffuse=.82, smooth_shading=True)
            if k.any():
                pl.add_mesh(_mesh(pv, v, t[k]), color=renk, ambient=.62,
                            diffuse=.42, specular=0.)
            e = _mesh(pv, v, t).clean().extract_feature_edges(
                feature_angle=28, boundary_edges=False,
                non_manifold_edges=False, manifold_edges=False)
            if e.n_cells:
                pl.add_mesh(e, color='#15191e', line_width=1.1)
        _aim(pl, kam, nokta)
        pl.show(auto_close=False)
        rgb = np.asarray(pl.screenshot(None, return_img=True))[:, :, :3]
        pl.close()
        Image.fromarray(hatch(rgb, sira, kapak)).save(
            cikti / f'{ad}.png', optimize=True)
        (cikti / f'{ad}.json').write_text(json.dumps(
            {k: (v.tolist() if hasattr(v, 'tolist') else v)
             for k, v in kam.items()}))
        yazilan.append(ad)
        print(pathlib.Path(npz).stem, ad, flush=True)
    return yazilan


if __name__ == '__main__':
    render(sys.argv[1], sys.argv[2], sys.argv[3:] or None)
