"""Bağımsız kâhin: çizilen nozul gövdesinin kesiti T6 eksenel simetrik elemanla.

Köprünün ağ kurucusu (``mesh_axisym``) ve çözücüsü (``structural_axisym``, Q4)
burada YOKTUR; yalnız numpy/scipy. Kesit planın çokgeninden (mm) shapely ile
okunur, et boyunca eşlenir, her göz iki ikinci derece üçgene bölünür.
Birimler: mm, N, MPa."""
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve

_G = np.array([[2 / 3, 1 / 6], [1 / 6, 2 / 3], [1 / 6, 1 / 6]])


def _sekil(a, b):
    c = 1 - a - b
    return (np.array([a * (2 * a - 1), b * (2 * b - 1), c * (2 * c - 1),
                      4 * a * b, 4 * b * c, 4 * c * a]),
            np.array([[4 * a - 1, 0, 1 - 4 * c, 4 * b, -4 * b, 4 * (c - a)],
                      [0, 4 * b - 1, 1 - 4 * c, 4 * a, 4 * (c - b), -4 * a]]))


def kesit(cokgen_mm, z):
    """Çokgenin z'lerdeki (iç, dış) yarıçapı; düşey kenarda iç yarı alınır."""
    from shapely.geometry import LineString, Polygon
    q = Polygon(cokgen_mm)
    son = max(p[0] for p in cokgen_mm)
    r = []
    for v in np.clip(z, 1e-6, son - 1e-6):
        b = q.intersection(LineString([(v, 0.0), (v, 1e4)])).bounds
        r.append((b[1], b[3]))
    return np.asarray(r).T


def coz(z, r_ic, r_dis, E, nu, p_ic, kat=6, donmez=False,
        genlesmez=False):
    """İç yüzde p_ic(z) [MPa], ön yüz (z[0]) mesnetli, radyal serbest.

    ``donmez`` True: ön yüzün bütün düğümlerinde u_z = 0 (rijit flanşa
    dayanan yüz). False: tepki düzgün yayılı çekmedir, tek düğüm tutulur
    (yüz dönebilir). ``genlesmez`` True: ayrıca ön yüzde u_r = 0. Serbest ve
    genleşmez yüz, gerçek flanş halkasının iki ucudur.

    Dönüş: ``{z, w, s, vm}`` Gauss noktalarında (s: rr, zz, θθ, rz) ve toplam
    eksenel yük / mesnet tepkisi [N]."""
    zi = np.empty(2 * len(z) - 1)
    zi[0::2], zi[1::2] = z, 0.5 * (z[1:] + z[:-1])
    ri, ro = np.interp(zi, z, r_ic), np.interp(zi, z, r_dis)
    s = np.linspace(0, 1, 2 * kat + 1)
    X = np.stack([ri[:, None] + (ro - ri)[:, None] * s,
                  np.repeat(zi[:, None], len(s), 1)], axis=2)
    nr = len(s)
    X = X.reshape(-1, 2)
    e = []
    for i in range(0, len(zi) - 1, 2):
        for j in range(0, nr - 1, 2):
            n = lambda a, b: (i + a) * nr + j + b            # noqa: E731
            e += [(n(0, 0), n(0, 2), n(2, 2), n(0, 1), n(1, 2), n(1, 1)),
                  (n(0, 0), n(2, 2), n(2, 0), n(1, 1), n(2, 1), n(1, 0))]
    e = np.asarray(e)
    D = E / ((1 + nu) * (1 - 2 * nu)) * np.array([
        [1 - nu, nu, nu, 0], [nu, 1 - nu, nu, 0], [nu, nu, 1 - nu, 0],
        [0, 0, 0, (1 - 2 * nu) / 2]])
    ne, K, BB, zg, w = len(e), 0.0, [], [], []
    Q = X[e]
    for a, b in _G:
        N, dN = _sekil(a, b)
        J = np.einsum('ik,ekj->eij', dN, Q)
        det = np.linalg.det(J)
        assert det.min() > 0, 'ters eleman'
        G = np.einsum('eij,jk->eik', np.linalg.inv(J), dN)
        r = Q[:, :, 0] @ N
        B = np.zeros((ne, 4, 12))
        B[:, 0, 0::2], B[:, 1, 1::2] = G[:, 0], G[:, 1]
        B[:, 2, 0::2] = N / r[:, None]
        B[:, 3, 0::2], B[:, 3, 1::2] = G[:, 1], G[:, 0]
        ww = det / 6
        K = K + np.einsum('eji,jk,ekl,e->eil', B, D, B, ww * 2 * np.pi * r)
        BB.append(B)
        zg.append(Q[:, :, 1] @ N)
        w.append(ww)
    dof = np.stack([2 * e, 2 * e + 1], axis=2).reshape(ne, 12)
    nd = 2 * len(X)
    A = sparse.coo_matrix((K.ravel(), (
        np.repeat(dof, 12, 1).ravel(), np.tile(dof, (1, 12)).ravel())),
        shape=(nd, nd)).tocsr()
    F = np.zeros(nd)
    for i in range(0, len(zi) - 1, 2):              # Simpson
        dr, dz = ri[i + 2] - ri[i], zi[i + 2] - zi[i]
        for k, c in ((i, 1 / 6), (i + 1, 4 / 6), (i + 2, 1 / 6)):
            q = float(p_ic(zi[k])) * c * 2 * np.pi * ri[k]
            F[2 * k * nr] += q * dz
            F[2 * k * nr + 1] -= q * dr
    tut = 2 * np.arange(nr) + 1
    top = float(F[1::2].sum())
    if not donmez:
        rf = X[:nr, 0]
        t_z = -top / (np.pi * (rf[-1] ** 2 - rf[0] ** 2))
        for j in range(0, nr - 1, 2):
            dr = rf[j + 2] - rf[j]
            for k, c in ((j, 1 / 6), (j + 1, 4 / 6), (j + 2, 1 / 6)):
                F[2 * k + 1] += t_z * c * 2 * np.pi * rf[k] * dr
        tut = np.array([2 * kat + 1])
    if genlesmez:
        tut = np.concatenate([tut, 2 * np.arange(nr)])
    ser = np.setdiff1d(np.arange(nd), tut)
    u = np.zeros(nd)
    u[ser] = spsolve(A[ser][:, ser].tocsc(), F[ser])
    sg = np.concatenate([np.einsum('ij,ejk,ek->ei', D, B, u[dof])
                         for B in BB])
    vm = np.sqrt(0.5 * ((sg[:, 0] - sg[:, 1]) ** 2 + (sg[:, 1] - sg[:, 2])
                        ** 2 + (sg[:, 2] - sg[:, 0]) ** 2)
                 + 3 * sg[:, 3] ** 2)
    return {'z': np.concatenate(zg), 'w': np.concatenate(w), 's': sg,
            'vm': vm, 'eksenel_n': top,
            'mesnet_n': float((A[tut] @ u - F[tut])[tut % 2 == 1].sum())}


def istasyon_ort(sonuc, deger, z, yari):
    """|z − z0| < yari bandında alan ağırlıklı ortalama."""
    i = np.abs(sonuc['z'] - z) < yari
    return float(np.sum(sonuc['w'][i] * deger[i]) / np.sum(sonuc['w'][i]))
