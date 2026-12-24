# hrma/stability/chamber_acoustics_fem.py — gerçek oda konturunda akustik kipler
"""Eksenel simetrik Helmholtz özdeğer çözücüsü (oda + yakınsak, m = 0…3).

``hrma.analysis.acoustic_modes`` odayı düz silindir sayar. Bu modül gerçek dış
hattı alır: silindir + yakınsak + boğaz (ya da herhangi bir r = R(x) > 0 eğrisi)
ve eksen boyunca ya da alanda DEĞİŞEN ses hızını.

Denklem (durgun ortalama akış, eşit ortalama basınç ⇒ ρa² = γP sabit):

    ∇·(a² ∇p) + ω² p = 0 ,   p(x, r, θ) = p(x, r)·cos(mθ)

    Kaynak: Culick, F.E.C., "Unsteady Motions in Combustion Chambers for
    Propulsion Systems", AGARDograph AG-AVT-039 (2006), durgun gaz sınırı;
    aynı denklem ρ'dan bağımsız olarak süreklilik + momentum + p' = a²ρ'
    toplamından türer. Kaynağın sayfası bu depoda DOĞRULANMADI; denklem
    aşağıdaki kapalı formlarla sınanır (tests/test_v36_kararsizlik_akustik.py).

Zayıf biçim (cidarda ∂p/∂n = 0 kendiliğinden sağlanır):

    ∫ a² [p_x q_x + p_r q_r + (m²/r²) p q] r dr dx = ω² ∫ p q r dr dx

Ayrıklaştırma: r = η·R(x) eşlemesiyle dikdörtgene taşınan bölgede yüksek
mertebeli (Gauss-Lobatto düğümlü) sonlu eleman. m ≥ 1'de eksende p = 0.
Boğaz kesiti rijit (varsayılan, akışın kapattığı uç) ya da basınç düğümü
(``downstream='open'``) alınır; gerçek uç empedansı ikisinin arasındadır ve
``nozzle_admittance`` ile verilir. Ortalama akışın kaydırması (1 − M²) katılmaz.

Yüzey kayıpları pertürbasyonla: cidarda u_n = y·p/(ρa) ise büyüme hızı

    α = −½ · ∫ a·Re(y)·p² dS / ∫ p² dV        [1/s], negatif = sönüm

(Silindir, boyuna kip, uçta y = M(γ+1)/2 ⇒ α = −(a/L)·M(γ+1)/2; bu,
``hrma.stability.damping``deki Culick & Yang 1990 bağıntısının aynısıdır.)
"""

import math

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import eigsh

__all__ = [
    'ChamberContour', 'solve_chamber_modes', 'surface_growth_1_s',
    'cylinder_nozzle_contour', 'FEM_NOT_MODELLED',
]

#: Kontur kırığı sayılan eğim sıçraması [rad]. Sayısal ağ kararıdır (eleman
#: kenarı kırığa oturtulur), fiziksel sabit değildir.
_KINK_ANGLE_RAD = math.radians(2.0)
#: Komşu nokta aralığı bu kattan çok değişiyorsa nokta yine eleman kenarıdır
#: (uzun düz bölüm ile sık örneklenmiş yay aynı parçaya düşmez). Sayısal ağ
#: kararıdır.
_SPACING_RATIO = 3.0

FEM_NOT_MODELLED = {
    'mean_flow': (
        'Mean flow is NOT included in the eigenvalue problem: the gas is at '
        'rest. The (1 - M^2) convective shift of longitudinal modes and the '
        'convection of entropy/vorticity are outside this solver.'),
    'nozzle_end': (
        'The throat plane is closed (rigid) or open (pressure node); the real '
        'end condition is the nozzle admittance, see '
        'hrma.stability.nozzle_admittance.'),
    'combustion': (
        'No combustion driving: this solver says where the modes are, not '
        'whether they grow. See hrma.stability.n_tau.'),
    'non_axisymmetric_geometry': (
        'Baffles, ports and injector posts break the axisymmetry and are NOT '
        'part of the solved domain.'),
}


def _gauss_lobatto(order):
    """[-1, 1] üzerinde order+1 Gauss-Lobatto-Legendre düğümü."""
    if order == 1:
        return np.array([-1.0, 1.0])
    poly = np.polynomial.legendre.Legendre.basis(order)
    inner = np.sort(np.real(poly.deriv().roots()))
    return np.concatenate(([-1.0], inner, [1.0]))


def _lagrange_table(nodes, pts):
    """Lagrange tabanı ve türevi: (len(pts), len(nodes)) iki tablo."""
    n = len(nodes)
    val = np.ones((len(pts), n))
    der = np.zeros((len(pts), n))
    for j in range(n):
        for k in range(n):
            if k == j:
                continue
            fac = (pts - nodes[k]) / (nodes[j] - nodes[k])
            der[:, j] = der[:, j] * fac + val[:, j] / (nodes[j] - nodes[k])
            val[:, j] = val[:, j] * fac
    return val, der


class ChamberContour:
    """Dış hat r = R(x) [m]; kırıklar eleman kenarına oturur.

    Args:
        x_m, r_m: artan x'li noktalar. Komşu parçaların açısı 2°'den çok
            sıçrıyorsa ya da nokta aralığı 3 kattan çok değişiyorsa nokta
            eleman kenarıdır; kenarlar arası parça parça tekdüze kübik eğriyle
            (PCHIP; 2 noktada doğru) geçilir. Eğri verilen noktaların
            arasından TAŞMAZ. 3.1.0'dan önce serbest kübik eğriydi: 105 mm düz
            kasa + sık örneklenmiş nozulda 13,6 mm taşıyor, 1T'yi 7305 yerine
            7818 Hz veriyordu.
        radius_fn: verilirse (R, dR/dx) döndüren işlev; ``x_m`` yalnız
            kırık listesidir. Analitik biçimler (küre, koni) için.
    """

    def __init__(self, x_m, r_m=None, radius_fn=None):
        x = np.asarray(x_m, dtype=float)
        if x.ndim != 1 or len(x) < 2 or not np.all(np.isfinite(x)):
            raise ValueError('contour x_m needs at least two finite points.')
        if np.any(np.diff(x) <= 0):
            raise ValueError('contour x_m must be strictly increasing.')
        self.x_start_m, self.x_end_m = float(x[0]), float(x[-1])
        self._fn = radius_fn
        if radius_fn is not None:
            self.breaks = x
            self._segments = None
            return
        r = np.asarray(r_m, dtype=float)
        if r.shape != x.shape or not np.all(np.isfinite(r)) or np.any(r <= 0):
            raise ValueError('contour r_m must be finite, positive and match '
                             'x_m in length.')
        slope, step = np.arctan(np.diff(r) / np.diff(x)), np.diff(x)
        kink = [0] + [i for i in range(1, len(x) - 1)
                      if abs(slope[i] - slope[i - 1]) > _KINK_ANGLE_RAD
                      or not 1.0 / _SPACING_RATIO
                      < step[i] / step[i - 1] < _SPACING_RATIO]
        kink.append(len(x) - 1)
        self.breaks = x[kink]
        self._segments = []
        for a, b in zip(kink[:-1], kink[1:]):
            xs, rs = x[a:b + 1], r[a:b + 1]
            self._segments.append(
                PchipInterpolator(xs, rs) if len(xs) > 2 else
                (xs[0], rs[0], (rs[1] - rs[0]) / (xs[1] - xs[0])))

    @property
    def length_m(self):
        return self.x_end_m - self.x_start_m

    def evaluate(self, x, segment):
        """(R, dR/dx); ``segment`` elemanın ait olduğu kırık aralığı."""
        if self._fn is not None:
            return self._fn(x)
        seg = self._segments[segment]
        if isinstance(seg, tuple):                  # düz bölüm
            x0, r0, slope = seg
            return r0 + slope * (np.asarray(x) - x0), np.full(
                np.shape(x), slope)
        return seg(x), seg(x, 1)


def cylinder_nozzle_contour(chamber_radius_m, cylinder_length_m,
                            throat_radius_m, convergent_length_m=None,
                            half_angle_deg=None, throat_curvature_ratio=None,
                            points_per_arc=25):
    """Silindir + koni + (varsa) boğaz yayı; boğaz düzleminde biter.

    ``convergent_length_m`` ve ``half_angle_deg``ten en az biri zorunludur;
    ikisi de yoksa hata (uydurma varsayılan yok). Yalnız uzunluk verilirse ve
    yay istenmezse düz koni kurulur. ``throat_curvature_ratio`` = R_c/r_t.

    Returns:
        (x_m, r_m) dizileri, x = 0 enjektör yüzü.
    """
    rc, lc, rt = (float(chamber_radius_m), float(cylinder_length_m),
                  float(throat_radius_m))
    if not (rc > rt > 0 and lc > 0):
        raise ValueError('need chamber_radius_m > throat_radius_m > 0 and '
                         'cylinder_length_m > 0.')
    if half_angle_deg is None and convergent_length_m is None:
        raise ValueError('give convergent_length_m or half_angle_deg; the '
                         'convergent shape is not defaulted.')
    if half_angle_deg is None:
        x = [0.0, lc, lc + float(convergent_length_m)]
        return np.array(x), np.array([rc, rc, rt])
    th = math.radians(float(half_angle_deg))
    curv = float(throat_curvature_ratio or 0.0) * rt
    drop_arc = curv * (1.0 - math.cos(th))
    if drop_arc > rc - rt:            # yay koniyi tamamen yutuyor
        th = math.acos(1.0 - (rc - rt) / curv)
        drop_arc = rc - rt
    cone_len = (rc - rt - drop_arc) / math.tan(th) if th > 0 else 0.0
    x, r = [0.0, lc], [rc, rc]
    if cone_len > 1e-9 * rc:
        x.append(lc + cone_len)
        r.append(rt + drop_arc)
    if curv > 0:
        x_th = lc + cone_len + curv * math.sin(th)
        for phi in np.linspace(th, 0.0, points_per_arc)[1:]:
            x.append(x_th - curv * math.sin(phi))
            r.append(rt + curv * (1.0 - math.cos(phi)))
    return np.array(x), np.array(r)


def _sound_speed_sq(sound_speed_m_s):
    """a²(x, r) işlevi: sayı, (x, a) çifti ya da işlev."""
    if callable(sound_speed_m_s):
        return lambda x, r: np.asarray(sound_speed_m_s(x, r), float) ** 2
    if isinstance(sound_speed_m_s, (tuple, list)):
        xs, as_ = (np.asarray(v, dtype=float) for v in sound_speed_m_s)
        if np.any(as_ <= 0) or np.any(np.diff(xs) <= 0):
            raise ValueError('sound speed profile needs increasing x and '
                             'positive a.')
        return lambda x, r: np.interp(x, xs, as_) ** 2
    a = float(sound_speed_m_s)
    if not (math.isfinite(a) and a > 0):
        raise ValueError(f'sound speed must be positive (got {a!r}).')
    return lambda x, r: np.full(np.shape(x), a * a)


def _mode_label(m, radial_nodes, axial_nodes):
    parts = []
    if m:
        parts.append(f'{m}T')
    if radial_nodes:
        parts.append(f'{radial_nodes}R')
    if axial_nodes:
        parts.append(f'{axial_nodes}L')
    return ''.join(parts) or 'bulk'


def _sign_changes(values):
    v = values[np.abs(values) > 1e-3 * np.max(np.abs(values))]
    return int(np.sum(np.sign(v[1:]) != np.sign(v[:-1])))


def solve_chamber_modes(contour, sound_speed_m_s, azimuthal_m=0, n_modes=6,
                        order=6, n_axial=10, n_radial=3, downstream='rigid'):
    """Verilen çevresel harmonik için en düşük ``n_modes`` kipi.

    Args:
        contour: ``ChamberContour`` ya da (x_m, r_m) çifti.
        sound_speed_m_s: sayı, (x_m, a_m_s) profili ya da a(x, r) işlevi.
        azimuthal_m: çevresel harmonik (0…3 sınanmıştır).
        order, n_axial, n_radial: ağ. ``n_axial`` toplam eleman sayısı
            hedefidir; her kırık aralığı en az bir eleman alır.
        downstream: 'rigid' (∂p/∂n = 0) ya da 'open' (p = 0).

    Returns:
        dict: ``status``, ``modes`` listesi (``frequency_hz``, ``label``,
        ``azimuthal_m``, ``radial_nodes``, ``axial_nodes``), yüzey
        integralleri için ``_field``; m = 0'ın sıfır frekanslı hacim kipi
        elenir ve ``bulk_residual_hz`` alanında beyan edilir.
    """
    if not isinstance(contour, ChamberContour):
        contour = ChamberContour(*contour)
    if not (isinstance(azimuthal_m, int) and azimuthal_m >= 0):
        raise ValueError('azimuthal_m must be an integer >= 0.')
    if downstream not in ('rigid', 'open'):
        raise ValueError("downstream must be 'rigid' or 'open'.")
    m = azimuthal_m
    a_sq = _sound_speed_sq(sound_speed_m_s)

    # Eksenel elemanlar: kırık aralıklarına boyla orantılı.
    edges, seg_of = [contour.breaks[0]], []
    for s, (a, b) in enumerate(zip(contour.breaks[:-1], contour.breaks[1:])):
        count = max(1, int(round(n_axial * (b - a) / contour.length_m)))
        edges.extend(np.linspace(a, b, count + 1)[1:])
        seg_of.extend([s] * count)
    nx, nr = len(seg_of), int(n_radial)
    nodes = _gauss_lobatto(order)
    gp, gw = np.polynomial.legendre.leggauss(order + 3)
    phi, dphi = _lagrange_table(nodes, gp)
    nloc = order + 1
    nxn, nrn = nx * order + 1, nr * order + 1

    rows, cols, kv, mv = [], [], [], []
    for ex in range(nx):
        xa, xb = edges[ex], edges[ex + 1]
        jx = 0.5 * (xb - xa)
        xg = xa + jx * (gp + 1.0)
        big_r, slope = contour.evaluate(xg, seg_of[ex])
        if np.any(big_r <= 0):
            raise ValueError('contour radius must stay positive.')
        dx = dphi / jx
        for er in range(nr):
            jr = 0.5 / nr
            eta = (er + 0.5 * (gp + 1.0)) / nr
            de = dphi / jr
            xx = np.repeat(xg[:, None], len(eta), 1)
            c2 = a_sq(xx, eta[None, :] * big_r[:, None])
            w = gw[:, None] * gw[None, :] * jx * jr
            rr, sl = big_r[:, None], slope[:, None]
            c_xx = w * c2 * eta * rr ** 2
            c_xe = -w * c2 * eta ** 2 * rr * sl
            c_ee = w * c2 * (eta ** 3 * sl ** 2 + eta)
            c_0 = w * c2 * m * m / eta
            c_m = w * eta * rr ** 2
            # p = φ_i(x)·φ_j(η): çarpanlı toplama
            kxx = np.einsum('ab,ai,ak,bj,bl->ijkl', c_xx, dx, dx, phi, phi,
                            optimize=True)
            kxe = np.einsum('ab,ai,ak,bj,bl->ijkl', c_xe, dx, phi, phi, de,
                            optimize=True)
            kee = np.einsum('ab,ai,ak,bj,bl->ijkl', c_ee, phi, phi, de, de,
                            optimize=True)
            k00 = np.einsum('ab,ai,ak,bj,bl->ijkl', c_0, phi, phi, phi, phi,
                            optimize=True)
            mm = np.einsum('ab,ai,ak,bj,bl->ijkl', c_m, phi, phi, phi, phi,
                           optimize=True)
            ke = kxx + kxe + kxe.transpose(2, 3, 0, 1) + kee + k00
            ix = ex * order + np.arange(nloc)
            ir = er * order + np.arange(nloc)
            idx = (ix[:, None] * nrn + ir[None, :]).ravel()
            n2 = nloc * nloc
            rows.append(np.repeat(idx, n2))
            cols.append(np.tile(idx, n2))
            kv.append(ke.reshape(n2, n2).ravel())
            mv.append(mm.reshape(n2, n2).ravel())
    size = nxn * nrn
    rows, cols = np.concatenate(rows), np.concatenate(cols)
    kmat = coo_matrix((np.concatenate(kv), (rows, cols)), (size, size)).tocsr()
    mmat = coo_matrix((np.concatenate(mv), (rows, cols)), (size, size)).tocsr()

    keep = np.ones(size, dtype=bool)
    if m >= 1:
        keep[np.arange(nxn) * nrn] = False     # eksende p = 0
    if downstream == 'open':
        keep[(nxn - 1) * nrn:] = False
    free = np.flatnonzero(keep)
    kf, mf = kmat[free][:, free], mmat[free][:, free]
    extra = 1 if (m == 0 and downstream == 'rigid') else 0
    want = min(n_modes + extra, len(free) - 2)
    scale = float(np.mean(a_sq(np.array([contour.x_start_m]),
                               np.array([0.0])))) / contour.length_m ** 2
    lam, vec = eigsh(kf, k=want, M=mf, sigma=-0.05 * scale, which='LM',
                     v0=np.ones(len(free)))
    order_idx = np.argsort(lam)
    lam, vec = lam[order_idx], vec[:, order_idx]
    bulk = None
    if extra:
        bulk = math.sqrt(abs(lam[0])) / (2.0 * math.pi)
        lam, vec = lam[1:], vec[:, 1:]

    modes, fields = [], []
    for k in range(len(lam)):
        full = np.zeros(size)
        full[free] = vec[:, k]
        grid = full.reshape(nxn, nrn)
        n_ax = _sign_changes(grid[:, -1])
        # radyal düğüm: eksenel genliğin en büyük olduğu kesitte
        row = grid[int(np.argmax(np.max(np.abs(grid), axis=1)))]
        n_rad = _sign_changes(row)
        modes.append({
            'label': _mode_label(m, n_rad, n_ax),
            'azimuthal_m': m, 'radial_nodes': n_rad, 'axial_nodes': n_ax,
            'frequency_hz': math.sqrt(max(lam[k], 0.0)) / (2.0 * math.pi),
        })
        fields.append(grid)
    return {
        'status': 'ok',
        'basis': ('Axisymmetric Helmholtz eigenvalue problem '
                  'div(a^2 grad p) + w^2 p = 0 on the chamber contour, '
                  f'spectral finite elements of order {order}, '
                  f'{nx} x {nr} elements, {len(free)} unknowns; throat plane '
                  f'{downstream}.'),
        'modes': modes,
        'bulk_residual_hz': bulk,
        'not_modelled': dict(FEM_NOT_MODELLED),
        'source': 'hrma.stability.chamber_acoustics_fem',
        '_field': {'grids': fields, 'phi': phi, 'nodes': nodes, 'nr': nr,
                   'order': order, 'mass': mmat, 'gp': gp, 'gw': gw,
                   'a_sq': a_sq, 'contour': contour, 'edges': edges,
                   'seg_of': seg_of},
    }


def surface_growth_1_s(solution, mode_index, specific_admittance_real,
                       surface, x_range_m=None):
    """Yüzey geçirgenliğinin büyüme hızına katkısı [1/s] (negatif = sönüm).

    Args:
        solution: ``solve_chamber_modes`` çıktısı.
        specific_admittance_real: Re(y), y = ρa·u_n/p (dışarı akış pozitif).
        surface: 'wall' (yan cidar), 'injector' (x başı) ya da 'throat'.
        x_range_m: yalnız 'wall' için kaplı bölge (x0, x1); None = bütün boy.
            Eleman aralığın ucunda bölünür (kesin integral).
    """
    fld = solution['_field']
    grid = fld['grids'][mode_index]
    vol = float(grid.ravel() @ (fld['mass'] @ grid.ravel()))
    order, nodes, gp, gw = (fld['order'], fld['nodes'], fld['gp'], fld['gw'])
    contour, edges, seg_of, nr = (fld['contour'], fld['edges'],
                                  fld['seg_of'], fld['nr'])
    total = 0.0
    if surface == 'wall':
        lo, hi = x_range_m if x_range_m is not None else (edges[0], edges[-1])
        for ex, seg in enumerate(seg_of):
            xa, xb = edges[ex], edges[ex + 1]
            a0, b0 = max(xa, lo), min(xb, hi)
            if b0 <= a0:
                continue
            xg = a0 + 0.5 * (b0 - a0) * (gp + 1.0)
            tab, _ = _lagrange_table(nodes, 2.0 * (xg - xa) / (xb - xa) - 1.0)
            p_wall = tab @ grid[ex * order:ex * order + order + 1, -1]
            big_r, slope = contour.evaluate(xg, seg)
            a = np.sqrt(fld['a_sq'](xg, big_r))
            total += float(np.sum(gw * 0.5 * (b0 - a0) * a * p_wall ** 2
                                  * big_r * np.sqrt(1.0 + slope ** 2)))
    elif surface in ('injector', 'throat'):
        first = surface == 'injector'
        x_end = edges[0] if first else edges[-1]
        radius = float(contour.evaluate(np.array([x_end]),
                                        seg_of[0 if first else -1])[0][0])
        row = grid[0 if first else -1]
        for er in range(nr):
            eta = (er + 0.5 * (gp + 1.0)) / nr
            p = fld['phi'] @ row[er * order:er * order + order + 1]
            a = np.sqrt(fld['a_sq'](np.full(len(eta), x_end), eta * radius))
            total += float(np.sum(gw * 0.5 / nr * a * p ** 2 * eta
                                  * radius ** 2))
    else:
        raise ValueError("surface must be 'wall', 'injector' or 'throat'.")
    return -0.5 * float(specific_admittance_real) * total / vol
