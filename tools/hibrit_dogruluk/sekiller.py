"""Rezaei 2018 Şekil 11 (regresyon yasaları) ve Şekil 13 (CEA c*) sayısallaştırıcısı.

Kullanım (şekiller telif nedeniyle depoya konmaz; açık PDF'ten çıkarılır):
    pdfimages -f 7 -l 8 -png rezaei2018.pdf fig
    python tools/hibrit_dogruluk/sekiller.py fig-000.png fig-002.png
(ilk dosya Şekil 11, ikincisi Şekil 13)

Çıktı ``sekil_noktalari.json``. Sayısallaştırma hatası bilinen değerlerle ölçülür:
Şekil 11'de denklemi basılı "Present study" eğrisi (Eş. 10), Şekil 13'te Tablo 2'nin
basılı kuramsal c* değeri (O/F 3,78 -> 1562 m/s).
"""

from __future__ import annotations

import json
import pathlib
import sys

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "sekil_noktalari.json"

# Lejant kutusu piksel sınırları (eğri aramasından dışlanır).
_LEGEND = (270, 45, 1240, 360)


def _axes(rgb):
    """Çerçeve çizgilerinin merkezinden eksen ölçeğini bulur (G 5..40, r 0..2)."""
    dark = (rgb.sum(axis=2) < 120)
    cols = np.where(dark.sum(axis=0) > 0.6 * (rgb.shape[0]))[0]
    rows = np.where(dark.sum(axis=1) > 0.6 * (rgb.shape[1]))[0]

    def _split(idx):
        cut = np.where(np.diff(idx) > 50)[0]
        return idx[: cut[0] + 1].mean(), idx[cut[-1] + 1:].mean()

    x0, x1 = _split(cols)
    y_top, y_bot = _split(rows)
    return x0, x1, y_top, y_bot


def _load(image_path):
    from PIL import Image
    return np.asarray(Image.open(image_path).convert("RGB")).astype(int)


def digitize_fig11(image_path):
    rgb = _load(image_path)
    x0, x1, y_top, y_bot = _axes(rgb)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    masks = {
        "doran2007": (r > 170) & (g < 70) & (b < 70),
        "lohner2006": (b > 170) & (r < 90) & (g < 90),
        "shan2013": (r > 170) & (b > 170) & (g < 90),
        "zakirov2006": (g > 150) & (r < 90) & (b < 90),
        "present_eq10": (r < 60) & (g < 60) & (b < 60),
    }
    lx0, ly0, lx1, ly1 = _LEGEND
    out = {}
    for name, mask in masks.items():
        mask = mask.copy()
        mask[ly0:ly1, lx0:lx1] = False
        pts = []
        for gox in np.arange(6.0, 39.6, 0.5):
            col = int(round(x0 + (gox - 5.0) / 35.0 * (x1 - x0)))
            rows = np.where(mask[int(y_top) + 12: int(y_bot) - 45, col])[0]
            # Tek ve ince bir iz (en çok 14 px); kesik çizgi boşluğu atlanır.
            if len(rows) == 0 or np.ptp(rows) > 14:
                continue
            y = rows.mean() + int(y_top) + 12
            pts.append((float(gox), float((y_bot - y) / (y_bot - y_top) * 2.0)))
        out[name] = pts
    return {"axes_px": [float(v) for v in (x0, x1, y_top, y_bot)],
            "units": "G_ox g/cm2.s, r mm/s", "curves": out}


def digitize_fig13(image_path):
    """Kuramsal (CEA) c* eğrisi: mavi düz çizgi, O/F 3..10 [m/s]."""
    rgb = _load(image_path)
    x0, x1, y_top, y_bot = _axes(rgb)
    blue = (rgb[..., 2] > 200) & (rgb[..., 0] < 80) & (rgb[..., 1] < 80)
    pts = []
    for of in np.arange(3.05, 9.96, 0.05):
        col = int(round(x0 + (of - 2.0) / 8.0 * (x1 - x0)))
        rows = np.where(blue[int(y_top) + 20: int(y_bot) - 330, col])[0]
        if len(rows) == 0 or np.ptp(rows) > 14:
            continue
        y = rows.mean() + int(y_top) + 20
        pts.append((round(float(of), 3),
                    float(800.0 + (y_bot - y) / (y_bot - y_top) * 1000.0)))
    return {"axes_px": [float(v) for v in (x0, x1, y_top, y_bot)],
            "units": "O/F, c* m/s", "cea_c_star": pts}


def fit_power_law(points):
    """Log-log en küçük kareler: (a, n)."""
    p = np.asarray(points)
    n, lna = np.polyfit(np.log(p[:, 0]), np.log(p[:, 1]), 1)
    return float(np.exp(lna)), float(n)


def max_deviation_pct(points, law):
    p = np.asarray(points)
    return float(np.max(np.abs(p[:, 1] / law.rate_mmps(p[:, 0]) - 1.0)) * 100.0)


if __name__ == "__main__":
    OUT.write_text(json.dumps({"fig11": digitize_fig11(sys.argv[1]),
                               "fig13": digitize_fig13(sys.argv[2])},
                              indent=1) + "\n",
                   encoding="utf-8")
    print("yazıldı:", OUT)
