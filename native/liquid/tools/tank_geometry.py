# native/liquid/tools/tank_geometry.py — tank şekli → kesirli hacim/yüzey açıklığı
"""Tank geometrisini çözücünün ``cm`` / ``fm`` dizilerine çevirir.

Eksen sözleşmesi: y tank ekseni (düşey). Eksenel simetride x = r; 3B'de x
yanal uyarı yönü, z öteki yanal yön (z = 0 simetri düzlemi: yarım tank).

``inside(x, y, z)`` akışkan bölgesinde True döner. Kesirler alt örneklemeyle
(orta nokta) ölçülür; hata ~ (1/ns)^1,5 hücre. ``cm < CM_MIN`` hücreler katı
sayılır ve yüzeyleri kapatılır (küçük hücre Courant sınırı); atılan hacim
``Grid.dropped`` alanında beyan edilir.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

#: Akışkan kesri bundan küçük kesik hücre katı sayılır (sayısal eşik, fizik
#: katsayısı değil).
CM_MIN = 0.15


@dataclass
class Grid:
    spacing: tuple
    cm: np.ndarray                 # metrik dahil
    fm: list                       # [fmx, fmy(, fmz)] metrik dahil
    theta: np.ndarray              # akışkan kesri (metriksiz)
    geometry: str
    depth: float
    dropped: float = 0.0           # katı sayılan küçük hücrelerin hacim kesri
    openings: list = field(default_factory=list)

    @property
    def shape(self):
        return self.cm.shape

    @property
    def centers(self):
        nz, ny, nx = self.shape
        dx, dy, dz = self.spacing
        return ((np.arange(nx) + 0.5) * dx, (np.arange(ny) + 0.5) * dy,
                (np.arange(nz) + 0.5) * dz)

    def volume(self):
        dx, dy, dz = self.spacing
        dv = dx * dy * (dz if self.shape[0] > 1 else 1.0)
        return float(self.cm.sum() * dv * self.depth)

    def fill_level(self, y0):
        """Düz yüzey y = y0 altı sıvı (hücre içi kesirli)."""
        nz, ny, nx = self.shape
        c = np.clip(y0 / self.spacing[1] - np.arange(ny), 0.0, 1.0)
        return np.broadcast_to(c[None, :, None], (nz, ny, nx)).copy()

    def fill_surface(self, eta):
        """y = eta(x, z) altı sıvı; sütun içinde kesirli, x'te 8 alt örnek."""
        nz, ny, nx = self.shape
        dx, dy, dz = self.spacing
        s = (np.arange(8) + 0.5) / 8
        c = np.zeros((nz, ny, nx))
        x = (np.arange(nx)[:, None] + s) * dx
        for k in range(nz):
            h = np.asarray(eta(x, (k + 0.5) * dz), dtype=float)
            c[k] = np.clip(h[None] / dy - np.arange(ny)[:, None, None],
                           0.0, 1.0).mean(-1)
        return c

    def level_for_volume(self, volume):
        lo, hi = 0.0, self.shape[1] * self.spacing[1]
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            v = float((self.fill_level(mid) * self.cm).sum()) * (
                self.volume() / float(self.cm.sum()))
            lo, hi = (mid, hi) if v < volume else (lo, mid)
        return 0.5 * (lo + hi)

    def add_opening(self, direction, side, kind, mask, values, times=(0.0,),
                    c_in=0.0, area_fraction=1.0):
        """Alan sınırındaki duvarda açıklık açar.

        mask: yüzey düzleminde (z, y, x) dizisi (yön uzunluğu 1), açık kesir.
        """
        mask = np.asarray(mask, dtype=float) * area_fraction
        idx = [slice(None)] * 3
        ax = 2 - direction
        idx[ax] = slice(0, 1) if side == 0 else slice(-1, None)
        fm = self.fm[direction]
        cell = self.cm[tuple(idx)]
        fm[tuple(idx)] = np.where(cell > 0.0, mask * _face_metric(self, direction, side),
                                  0.0)
        self.openings.append({
            'dir': direction, 'side': side, 'kind': kind,
            'mask': (fm[tuple(idx)] > 0.0).astype(float),
            'times': [float(t) for t in np.atleast_1d(times)],
            'values': [float(v) for v in np.atleast_1d(values)],
            'c_in': float(c_in)})


def _face_metric(grid, direction, side):
    if grid.geometry != 'axisymmetric':
        return 1.0
    nx = grid.shape[2]
    if direction == 0:
        return 0.0 if side == 0 else nx * grid.spacing[0]
    return ((np.arange(nx) + 0.5) * grid.spacing[0])[None, None, :]


def build(inside, size, cells, *, geometry='cartesian', depth=None, ns=16):
    """``inside`` → :class:`Grid`. Alan sınırındaki bütün yüzeyler kapalıdır."""
    nx, ny, nz = cells
    lx, ly, lz = size
    dx, dy = lx / nx, ly / ny
    dz = lz / nz if nz > 1 else 1.0
    if nz > 1:
        ns = min(ns, 6)
    s = (np.arange(ns) + 0.5) / ns
    xs = ((np.arange(nx)[:, None] + s) * dx).ravel()
    ys = ((np.arange(ny)[:, None] + s) * dy).ravel()
    zs = ((np.arange(nz)[:, None] + s) * dz).ravel() if nz > 1 else np.array([0.0])
    xf = np.arange(nx + 1) * dx
    yf = np.arange(ny + 1) * dy
    zf = np.arange(nz + 1) * dz

    def frac(x, y, z, shape, axes):
        zz, yy, xx = np.meshgrid(z, y, x, indexing='ij', sparse=True)
        v = np.broadcast_to(np.asarray(inside(xx, yy, zz), dtype=bool),
                            (len(z), len(y), len(x))).astype(np.float32)
        full = []
        for n, a in zip(shape, axes):
            full += [n, a]
        return v.reshape(full).mean(axis=(1, 3, 5)).astype(float)

    nsz = ns if nz > 1 else 1
    theta = frac(xs, ys, zs, (nz, ny, nx), (nsz, ns, ns))
    ax = frac(xf, ys, zs, (nz, ny, nx + 1), (nsz, ns, 1))
    ay = frac(xs, yf, zs, (nz, ny + 1, nx), (nsz, 1, ns))
    fm = [ax, ay]
    if nz > 1:
        fm.append(frac(xs, ys, zf, (nz + 1, ny, nx), (1, ns, ns)))
    small = theta < CM_MIN
    dropped = float(theta[small].sum() / theta.sum())
    theta = np.where(small, 0.0, theta)
    solid = theta <= 0.0
    for d, f in enumerate(fm):
        a = 2 - d
        lo = [slice(None)] * 3
        hi = [slice(None)] * 3
        lo[a], hi[a] = slice(None, -1), slice(1, None)
        f[tuple(lo)][solid] = 0.0
        f[tuple(hi)][solid] = 0.0
        first = [slice(None)] * 3
        last = [slice(None)] * 3
        first[a], last[a] = 0, -1
        f[tuple(first)] = 0.0
        f[tuple(last)] = 0.0
    # Tümü kapanan hücre katıdır.
    openness = sum(np.take(f, range(0, n), 2 - d) + np.take(f, range(1, n + 1), 2 - d)
                   for d, (f, n) in enumerate(zip(fm, (nx, ny, nz))))
    theta = np.where(openness > 0.0, theta, 0.0)
    if geometry == 'axisymmetric':
        rc = (np.arange(nx) + 0.5) * dx
        cm = theta * rc
        fm = [fm[0] * xf, fm[1] * rc]
        depth = 2.0 * math.pi
    else:
        cm = theta.copy()
        depth = 1.0 if depth is None else depth
    return Grid((dx, dy, dz), cm, fm, theta, geometry, depth, dropped)


def close_faces(grid, direction, mask):
    """Sıfır kalınlıklı perde: mask True olan yüzeyleri kapatır."""
    grid.fm[direction][np.broadcast_to(mask, grid.fm[direction].shape)] = 0.0


def domed_cylinder(radius, length, dome_height):
    """Toplam boyu ``length`` olan silindir + iki elips kubbe (iç ölçü).

    dome_height = 0 düz kapak; radius/2 = 2:1 elips. y = 0 alt kubbenin dibi.
    """
    def inside(x, y, z):
        r2 = (x * x + z * z) / radius ** 2
        if dome_height <= 0.0:
            return (r2 <= 1.0) & (y >= 0.0) & (y <= length)
        cap = dome_height * np.sqrt(np.clip(1.0 - r2, 0.0, None))
        return ((r2 <= 1.0) & (y >= dome_height - cap)
                & (y <= length - dome_height + cap))
    return inside


def make_solver(native, grid, c0, fluids, accel, controls=None):
    """:class:`Grid` + başlangıç → ``LiquidSolver``."""
    accel = np.atleast_2d(np.asarray(accel, dtype=float))
    c = np.where(grid.cm > 0.0, c0, 0.0)
    return native.LiquidSolver(
        spacing=tuple(grid.spacing), cm=grid.cm, fm=grid.fm, c0=c,
        fluids=fluids, accel=accel, openings=grid.openings,
        controls=dict(controls or {}), geometry=grid.geometry, depth=grid.depth)
