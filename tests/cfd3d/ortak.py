"""3B ağ testlerinin ortak yardımcıları: gerçek HRMA konturları, serbest akım."""
import json
import math
import pathlib

import numpy as np

from hrma.cfd3d import mesh3d as m3

VERI = json.loads((pathlib.Path(__file__).parent / 'hrma_konturlari.json')
                  .read_text(encoding='utf-8'))
KONTUR = {k: np.array(v) for k, v in VERI['contours_m'].items()}
from hrma.constants import MOTOR_TYPES as MOTORLAR  # noqa: E402  tek tanım
DORT = VERI['hybrid4']


def euler_flux_tensor(mach, direction, rho=1.2, p=1.0e5, gamma=1.4):
    """Düzgün akımın akı tensörü F[denklem, yön] (Euler, mükemmel gaz)."""
    d = np.asarray(direction, float) / np.linalg.norm(direction)
    u = mach * math.sqrt(gamma * p / rho) * d
    E = p / (gamma - 1.0) + 0.5 * rho * u @ u
    F = np.zeros((5, 3))
    F[0] = rho * u
    F[1:4] = rho * np.outer(u, u) + p * np.eye(3)
    F[4] = (E + p) * u
    return F


def freestream(mesh, F):
    """(hücre kalıntısı, toplam sınır akısı), ikisi de |F|·S'ye oranlı.

    Kalıntı: altı yüzün Σ F·S'si; akı her yüzde kendi vektörüyle ayrı ayrı
    hesaplanır (kapanış özdeşliği kullanılmaz). Ölçek denklem başına |F|.
    """
    scale = np.linalg.norm(F, axis=1)
    scale = np.where(scale > 0, scale, np.linalg.norm(F))
    worst, total, area = 0.0, np.zeros(5), 0.0
    for b in mesh['blocks']:
        si, sj, sk = m3.face_vectors(b['nodes'])
        fi, fj, fk = (s @ F.T for s in (si, sj, sk))
        r = (fi[1:] - fi[:-1] + fj[:, 1:] - fj[:, :-1]
             + fk[:, :, 1:] - fk[:, :, :-1])
        ref = np.maximum.reduce([np.linalg.norm(s, axis=-1)[c] for s, c in (
            (si, np.s_[1:]), (si, np.s_[:-1]), (sj, np.s_[:, 1:]),
            (sj, np.s_[:, :-1]), (sk, np.s_[:, :, 1:]), (sk, np.s_[:, :, :-1]))])
        worst = max(worst, float((np.abs(r) / scale / ref[..., None]).max()))
    for p in mesh['patches']:
        ax, side = m3.split_face(p['face'])
        X = mesh['blocks'][p['block']]['nodes']
        s = m3.face_vectors(X)[ax]
        s = np.take(s, -1 if side > 0 else 0, axis=ax)
        (a0, a1), (b0, b1) = p['range']
        s = side * s[a0:a1, b0:b1]
        total += (s @ F.T).sum(axis=(0, 1))
        area += float(np.linalg.norm(s, axis=-1).sum())
    return worst, float((np.abs(total) / scale / area).max())


def polyhedral_volume(x, rw, m):
    """m kenarlı düzgün çokgen kesitli kesik piramitler: kapalı biçim."""
    A = 0.5 * m * math.sin(2 * math.pi / m) * rw ** 2
    h = np.diff(x)
    return float(math.fsum(h / 3.0 * (A[1:] + A[:-1] + np.sqrt(A[1:] * A[:-1]))))


def revolved_volume(contour):
    """Dönel çokgenin (kesik koniler) tam hacmi."""
    x, r = contour[:, 0], contour[:, 1]
    return float(math.fsum(math.pi / 3.0 * np.diff(x)
                           * (r[1:] ** 2 + r[:-1] ** 2 + r[1:] * r[:-1])))


def node_set(mesh, f=lambda p: p):
    """Düğüm kümesinin sıralı, −0'sız biçimi (bit kıyası için)."""
    P = np.concatenate([b['nodes'].reshape(-1, 3) for b in mesh['blocks']])
    return np.unique(f(P) + 0.0, axis=0)
