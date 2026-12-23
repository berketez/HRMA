"""TUM SFB/TRR40 tek eleman GCH4/GOX vakası: şekillerden sayısal veri.

Girdi iki açık rapordur (yerel PDF'ler; ağdan okunmaz):
  [TUM-08] Roth, Haidn, Riedmann vd., SFB/TRR 40 Summer Program Report 2015, s. 101–118,
           Şekil 2 (duvar basıncı) ve Şekil 4 (üst duvar ısı akısı): JPEG görüntü.
  [TUM-13] Maestro, Selle, Cuenot, aynı dizi, s. 161–: Tablo 1 (debi, sıcaklık) ve
           Şekil 2 (duvar sıcaklığı): VEKTÖR çizim, okuma hatası yok.
Deney noktaları siyah karelerin merkezi, kod eğrileri renk eşlemesiyle okunur.

    python tum_sayisallastir.py TUM08.pdf TUM13.pdf GEÇİCİ_DİZİN ÇIKTI.json [--denetim resim.png]
"""

import argparse
import json
import pathlib
import re
import subprocess

import numpy as np
from PIL import Image
from scipy import ndimage

RENK = {'IVLR': (0, 94, 168), 'CERFACS': (224, 0, 0), 'TUM-TD': (0, 158, 64), 'UniBW': (224, 0, 224),
        'JAXA': (224, 164, 0), 'TUM-LFA': (124, 150, 208), 'Airbus Rocflam3': (255, 128, 128),
        'Airbus CFX': (128, 200, 144)}


def cizgiler(gri, eksen, n, aday):
    """Kesikli ızgara çizgilerinin piksel konumu (eksen boyunca karanlık payın tepeleri)."""
    pay = (gri < 190).mean(axis=eksen)
    k = np.array([a + np.average(np.arange(-3, 4), weights=pay[a - 3:a + 4] + 1e-9) for a in aday])
    assert len(k) == n
    return k


def eksen_uydur(piksel, deger):
    a, b = np.polyfit(piksel, deger, 1)
    return a, b, float(np.abs(np.polyval((a, b), piksel) - deger).max())


def isaretler(im, sol, ust, en_dar):
    """Siyah kare merkezleri (x, y piksel)."""
    siyah = im.max(axis=2) < 70
    siyah[:, :sol] = False
    siyah[ust:, :] = False
    ic = ndimage.binary_erosion(siyah, np.ones((en_dar, en_dar)))
    etiket, n = ndimage.label(ic)
    m = np.array(ndimage.center_of_mass(ic, etiket, range(1, n + 1)))
    return m[np.argsort(m[:, 1])][:, ::-1]


def egri(im, renk, x0, x1, y0, y1):
    """Her sütunda renge yakın piksellerin ortancası; yoksa NaN."""
    fark = np.abs(im[y0:y1, x0:x1].astype(int) - np.array(renk)).max(axis=2) < 42
    y = np.full(x1 - x0, np.nan)
    for k in range(x1 - x0):
        s = np.flatnonzero(fark[:, k])
        if len(s):
            y[k] = y0 + np.median(s)
    return np.arange(x0, x1), y


def sekil(dosya, xler, xdeg, yler, ydeg, legend_ust, en_dar, izgara, z_son):
    im = np.asarray(Image.open(dosya).convert('RGB'))
    gri = im.max(axis=2)
    ax, bx, hx = eksen_uydur(cizgiler(gri, 0, len(xler), xler), xdeg)
    ay, by, hy = eksen_uydur(cizgiler(gri, 1, len(yler), yler), ydeg)
    m = isaretler(im, xler[0] - 12, legend_ust, en_dar)
    kod = {}
    for ad, r in RENK.items():
        x, y = egri(im, r, xler[0] + 2, int((z_son - bx) / ax), yler[0] + 2, legend_ust)
        iyi = np.isfinite(y)
        kod[ad] = np.interp(izgara, ax * x[iyi] + bx, ay * y[iyi] + by)
    return dict(z=ax * m[:, 0] + bx, d=ay * m[:, 1] + by, kod=kod, piksel_z=abs(ax), piksel_d=abs(ay), eksen_hata=(hx, hy)), im, m


def duvar_sicakligi(pdf, gecici):
    svg = gecici / 'tum13_s4.svg'
    subprocess.run(['pdftocairo', '-svg', '-f', '4', '-l', '4', str(pdf), str(svg)], check=True)
    yol = [m.group(1) for m in re.finditer(r' d="([^"]*)"', svg.read_text())]
    nokta = lambda d: np.array(re.findall(r'(-?[\d.]+) (-?[\d.]+)', d), float)
    dizi = [nokta(d) for d in yol if 'C' not in d and 'Z' not in d]
    dizi = [d for d in dizi if len(d) and d[:, 0].min() > 600 and d[:, 0].max() > 1600]
    e = max(dizi, key=len)                                                  # sıcaklık eğrisi
    dik = sorted({round(d[0, 0], 3) for d in dizi if len(d) == 2 and d[0, 0] == d[1, 0] and abs(d[0, 1] - d[1, 1]) > 5000})
    yat = sorted({round(d[0, 1], 3) for d in dizi if len(d) == 2 and d[0, 1] == d[1, 1] and abs(d[0, 0] - d[1, 0]) > 9000})
    ax, bx, _ = eksen_uydur(np.array(dik[:6]), 0.05 * np.arange(6))         # 0 … 0,25 m
    ay, by, _ = eksen_uydur(np.array(yat[-5:]), 350.0 + 50.0 * np.arange(5))  # 350 … 550 K
    z, T = ax * e[:, 0] + bx, ay * e[:, 1] + by
    # Çizim kutusunun dışına taşan uçlar kesilir (z = 0 ve 0,290 m).
    zi = np.concatenate([[0.0], z[(z > 0) & (z < 0.29)], [0.29]])
    return zi, np.interp(zi, z, T)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('tum08'), p.add_argument('tum13'), p.add_argument('gecici'), p.add_argument('cikti')
    p.add_argument('--denetim')
    a = p.parse_args()
    g = pathlib.Path(a.gecici)
    subprocess.run(['pdfimages', '-j', '-f', '5', '-l', '7', a.tum08, str(g / 'tum08')], check=True)
    izgara = np.round(np.arange(-0.295, -0.0149, 0.005), 4)
    P, imp, mp = sekil(g / 'tum08-000.jpg', [137, 357, 576, 796, 1016, 1236, 1455], [-0.3, -0.25, -0.2, -0.15, -0.1, -0.05, 0.0],
                       [111, 192, 272, 352, 433, 513, 593, 674, 754], [19.5, 19, 18.5, 18, 17.5, 17, 16.5, 16, 15.5], 830, 9, izgara, -0.012)
    Q, imq, mq = sekil(g / 'tum08-002.jpg', [137, 350, 563, 776, 988, 1201, 1414], [-0.3, -0.25, -0.2, -0.15, -0.1, -0.05, 0.0],
                       [192, 353, 514, 675], [20, 15, 10, 5], 832, 9, izgara, -0.012)
    ust = (Q['d'] < 12) & (Q['z'] < -0.005)                                 # kesit çizimindeki siyahlar dışarı
    z, T = duvar_sicakligi(pathlib.Path(a.tum13), g)
    yuvarla = lambda d, n: [round(float(v), n) for v in d]
    v = json.loads(pathlib.Path(a.cikti).read_text(encoding='utf-8')) if pathlib.Path(a.cikti).exists() else {}
    v.update(
        duvar_basinci=dict(z_bogazdan_m=yuvarla(P['z'], 4), p_bar=yuvarla(P['d'], 3), okuma_payi_bar=round(1.5 * P['piksel_d'], 4),
                           okuma_payi_z_m=round(1.5 * P['piksel_z'], 5), kaynak='[TUM-08] Şekil 2, siyah kareler'),
        duvar_isi_akisi=dict(z_bogazdan_m=yuvarla(Q['z'][ust], 4), q_MW_m2=yuvarla(Q['d'][ust], 3), okuma_payi_MW_m2=round(1.5 * Q['piksel_d'], 3),
                             okuma_payi_z_m=round(1.5 * Q['piksel_z'], 5), kaynak='[TUM-08] Şekil 4, siyah kareler (üst duvar ortası)'),
        kor_test=dict(z_bogazdan_m=yuvarla(izgara, 4), p_bar={k: yuvarla(e, 3) for k, e in P['kod'].items()},
                      q_MW_m2={k: yuvarla(e, 2) for k, e in Q['kod'].items()},
                      kaynak='[TUM-08] Şekil 2 ve 4, renk eşlemesiyle; eğrilerin üst üste bindiği yerde ara değer'),
        duvar_sicakligi=dict(z_yuzden_m=yuvarla(z, 5), T_K=yuvarla(T, 2),
                             kaynak='[TUM-13] Şekil 2, vektör çizim (üst ve yan duvarın ortalaması; Celano vd. deneyinden)'),
        sayisallastirma=dict(eksen_uydurma_hatasi=dict(basinc=[round(x, 5) for x in P['eksen_hata']], isi=[round(x, 5) for x in Q['eksen_hata']]),
                             arac='native/cfd/tools/yanma/tum_sayisallastir.py'))
    pathlib.Path(a.cikti).write_text(json.dumps(v, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(len(P['z']), 'basınç noktası', v['duvar_basinci'], '\n', ust.sum(), 'ısı noktası', v['duvar_isi_akisi'], '\n', v['duvar_sicakligi'], v['sayisallastirma'])
    if a.denetim:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        fig, eks = plt.subplots(1, 2, figsize=(17, 6), constrained_layout=True)
        for e, im, m, s in ((eks[0], imp, mp, P), (eks[1], imq, mq, Q)):
            e.imshow(im)
            e.plot(m[:, 0], m[:, 1], '+', color='lime', ms=9)
            e.axis('off')
        fig.savefig(a.denetim, dpi=95)


if __name__ == '__main__':
    main()
