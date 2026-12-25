"""F1d — gmsh köprüsü: G1–G8 (bantlar ölçmeden önce
``docs/scofield/raw/OH/V310/montaj-titresim/OLCUT.md``'de)."""

import hashlib
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

gmsh = pytest.importorskip('gmsh', reason='gmsh kurulu değil: köprü koşamaz')

import hrma.fea3d.mesh_gmsh as mg                              # noqa: E402
from hrma.fea3d.benchmarks import modal_analytic as ma         # noqa: E402
from hrma.fea3d.benchmarks.modal_cases import (BEAM, E, NU, RHO, beam_model,
                                               box_model)      # noqa: E402
from hrma.fea3d.mesh_primitives import (MeshLimitError,        # noqa: E402
                                        structured_cylinder_sector)
from hrma.fea3d.modal3d import solve_modal                     # noqa: E402
from hrma.fea3d.model import DisplacementBC, Group             # noqa: E402

KOK = Path(__file__).resolve().parents[2]
R, T, L = 0.100, 0.002, 0.200


def _step(yol, kur):
    gmsh.initialize(interruptible=False)
    gmsh.option.setNumber('General.Terminal', 0)
    try:
        kur(gmsh.model.occ)
        gmsh.model.occ.synchronize()
        gmsh.write(str(yol))
    finally:
        gmsh.finalize()
    return yol


def _boru(occ, ri=R - T / 2, ro=R + T / 2, uz=L, x0=0.0):
    d = occ.addCylinder(1e3 * x0, 0, 0, 1e3 * uz, 0, 0, 1e3 * ro)
    i = occ.addCylinder(1e3 * x0, 0, 0, 1e3 * uz, 0, 0, 1e3 * ri)
    return occ.cut([(3, d)], [(3, i)])[0]


@pytest.fixture(scope='module')
def kutu(tmp_path_factory):
    y = tmp_path_factory.mktemp('g') / 'kutu.step'
    return _step(y, lambda o: o.addBox(0, 0, 0, *(1e3 * v for v in BEAM)))


@pytest.fixture(scope='module')
def boru(tmp_path_factory):
    return _step(tmp_path_factory.mktemp('g') / 'boru.step', _boru)


def kabuk_frekansi(m, n, R=R, h=T, L=L, E=E, nu=NU, rho=RHO):
    """Kesme diyaframlı ince silindir kabuğun en düşük f(m, n)'i [Hz].

    Love–Kirchhoff kabuk enerjisi (Love–Timoshenko eğrilikleri); u = A cos
    λx cos nθ, v = B sin λx sin nθ, w = C sin λx cos nθ kesin çözüm biçimi →
    3×3 özdeğer. Kaynak: A. W. Leissa, Vibration of Shells, NASA SP-288
    (1973) Böl. 2 (sayfa doğrulanmadı); denklem burada enerjiden türetildi."""
    lam = m * math.pi / L
    C, D = E * h / (1 - nu ** 2), E * h ** 3 / (12 * (1 - nu ** 2))
    ex, et = np.array([-lam, 0, 0]), np.array([0, n / R, 1 / R])
    g = np.array([-n / R, lam, 0])
    kx = np.array([0, 0, lam ** 2])
    kt = np.array([0, n / R ** 2, n ** 2 / R ** 2])
    ta = np.array([0, 2 * lam / R, 2 * lam * n / R])

    def q(a, b, c, k):
        return k * (np.outer(a, a) + np.outer(b, b) + nu * (
            np.outer(a, b) + np.outer(b, a)) + (1 - nu) / 2 * np.outer(c, c))
    K = q(ex, et, g, C) + q(kx, kt, ta, D)
    return math.sqrt(np.linalg.eigvalsh(K)[0] / (rho * h)) / (2 * math.pi)


def _kabuk_modlari(mesh, eksen, n_ist=(2, 4, 6), k=8):
    """Çeyrek kabuk (S, S), uçlarda diyafram → {n: f}, m = 1 süzgeciyle."""
    X = mesh.nodes
    a, b = [d for d in range(3) if d != eksen]
    s = X[:, eksen]
    tol = 1e-9
    g = {'UC': Group('node', np.flatnonzero((s < tol) | (s > L - tol))),
         'A0': Group('node', np.flatnonzero(np.abs(X[:, a]) < tol)),
         'B0': Group('node', np.flatnonzero(np.abs(X[:, b]) < tol))}
    m = box_model(mesh, (DisplacementBC('uc', 'UC', (a, b)),
                         DisplacementBC('a0', 'A0', (a,)),
                         DisplacementBC('b0', 'B0', (b,))), g)
    r = solve_modal(m, k, max_dof=60_000)
    r_ = np.hypot(X[:, a], X[:, b])
    th = np.arctan2(X[:, b], X[:, a])
    ur = (r.modes[:, :, a] * X[:, a] + r.modes[:, :, b] * X[:, b]) / r_
    out = {}
    for n in n_ist:
        sekil = np.sin(math.pi * s / L) * np.cos(n * th)
        c = np.abs(ur @ sekil) / (np.linalg.norm(ur, axis=1)
                                  * np.linalg.norm(sekil))
        i = int(np.argmax(c))
        if c[i] > 0.95:
            out[n] = float(r.frequencies_hz[i])
    return out


def test_G1_G3_kutu_kapali_form_ve_blok_ag(kutu):
    # h_max gevşek: eleman boyunu et kalınlığı (50 mm / 2) belirlemeli
    m = mg.mesh_step_solid(kutu, 'solid_1', h_max_m=0.2, face_selectors={
        'KOK': lambda y: y['type'] == 'Plane' and y['bbox_m'][3] < 1e-6})
    r = solve_modal(box_model(m, (DisplacementBC('kok', 'N_KOK',
                                                 (0, 1, 2)),)), 10)
    Lx, b, h = BEAM
    A = b * h
    kap = ma.cowper_rectangle(NU)
    bek = [ma.timoshenko_beam('cantilever', n, Lx, A, I, E, NU, RHO, kap)
           for n in (1, 2) for I in (h * b ** 3 / 12, b * h ** 3 / 12)]
    f = r.frequencies_hz
    # eğilme modları: x–y ve x–z; burulmayı etkin kütleden ayır
    egilme = f[r.effective_mass_ratio[:, 1:3].max(axis=1) > 1e-2]
    assert np.max(np.abs(egilme[:4] / np.sort(bek) - 1)) <= 0.01
    eks = f[r.effective_mass_ratio[:, 0] > 0.5]
    assert eks[0] == pytest.approx(math.sqrt(E / RHO) / (4 * Lx), rel=0.01)
    blok = solve_modal(beam_model((24, 2, 3)), 6).frequencies_hz
    assert np.max(np.abs(f[:6] / blok - 1)) <= 0.01
    assert m.info['volume_deviation'] <= mg.VOLUME_REL_TOL
    assert m.info['through_fraction_ge_n'] >= 0.99
    assert m.info['min_gamma'] >= mg.MIN_GAMMA
    assert m.info['min_scaled_jacobian'] >= mg.MIN_SCALED_JACOBIAN


def test_G2_G3_silindir_kabuk(boru):
    rm = mg.mesh_revolved(boru, ('solid_1',), h_m=L / 24, n_quarter=24,
                          cut_angle_deg=10.0)
    r = np.hypot(rm.mesh.nodes[:, 1], rm.mesh.nodes[:, 2])
    assert r.min() == pytest.approx(R - T / 2, abs=1e-9)   # orta düğüm yayda
    assert r.max() == pytest.approx(R + T / 2, abs=1e-9)
    f = _kabuk_modlari(rm.mesh, 0)
    blok = _kabuk_modlari(structured_cylinder_sector(
        R - T / 2, R + T / 2, L, 1, 24, 24), 2)
    assert set(f) == {2, 4, 6} == set(blok)
    for n in (2, 4, 6):
        assert f[n] == pytest.approx(kabuk_frekansi(1, n), rel=0.01)
        assert f[n] == pytest.approx(blok[n], rel=0.01)


def test_G5_belirlenimcilik_ayri_surec(boru, kutu):
    kod = ('import sys,hashlib;sys.path.insert(0,%r)\n'
           'import hrma.fea3d.mesh_gmsh as g\n'
           'a=g.mesh_revolved(%r,("solid_1",),h_m=.02,n_quarter=4,'
           'cut_angle_deg=10.).mesh\n'
           'b=g.mesh_step_solid(%r,"solid_1",h_max_m=.04)\n'
           'h=hashlib.sha256()\n'
           'for m in (a,b):\n  h.update(m.nodes.tobytes());'
           'h.update(m.elems.tobytes())\n'
           'print(h.hexdigest())') % (str(KOK), str(boru), str(kutu))
    o = [subprocess.run([sys.executable, '-c', kod], capture_output=True,
                        text=True, timeout=120, check=True).stdout.strip()
         for _ in range(2)]
    assert len(o[0]) == hashlib.sha256().digest_size * 2 and o[0] == o[1]


def test_iki_parca_uyumlu_ag_ve_adlar(tmp_path):
    y = _step(tmp_path / 'iki.step', lambda o: (
        _boru(o, 0.03, 0.04, 0.05), _boru(o, 0.03, 0.06, 0.01, 0.05)))
    rm = mg.mesh_revolved(y, ('solid_1', 'solid_2'), h_m=0.01, n_quarter=4,
                          cut_angle_deg=5.0, refine=1)
    assert list(rm.interfaces) == [('solid_1', 'solid_2')]
    ids = rm.interfaces[('solid_1', 'solid_2')]
    assert np.allclose(rm.mesh.nodes[ids, 0], 0.05, atol=1e-9)
    assert np.all(rm.node_xr[ids, 1] <= 0.04 + 1e-9)
    assert {'P_solid_1', 'P_solid_2', 'ALL'} <= set(rm.mesh.groups)
    V = math.pi * ((0.04 ** 2 - 0.03 ** 2) * 0.05
                   + (0.06 ** 2 - 0.03 ** 2) * 0.01)
    assert sum(rm.volumes_m3.values()) == pytest.approx(V, rel=1e-4)


def test_retler(boru, kutu, tmp_path):
    with pytest.raises(mg.GmshMeshError, match='STEP dosyasında yok'):
        mg.mesh_step_solid(kutu, 'nozul', h_max_m=0.02)
    with pytest.raises(mg.GmshMeshError, match='seçicisi hiçbir yüz'):
        mg.mesh_step_solid(kutu, 'solid_1', h_max_m=0.04, face_selectors={
            'YOK': lambda y: y['type'] == 'Sphere'})
    with pytest.raises(MeshLimitError):
        mg.mesh_step_solid(kutu, 'solid_1', h_max_m=0.025, max_nodes=100)

    def delikli(o):
        g = _boru(o, 0.03, 0.06, 0.01)
        d = [(3, o.addCylinder(-1, 45 * math.cos(a), 45 * math.sin(a), 12, 0,
                               0, 4)) for a in np.arange(4) * math.pi / 2]
        o.cut(g, d)
    y = _step(tmp_path / 'delik.step', delikli)
    with pytest.raises(mg.NotRevolvedError, match='dönel değil'):
        mg.mesh_revolved(y, ('solid_1',), h_m=0.01, n_quarter=4,
                         cut_angle_deg=45.0)
    rm = mg.mesh_revolved(y, ('solid_1',), h_m=0.01, n_quarter=4,
                          cut_angle_deg=45.0, filled_holes={
                              'solid_1': mg.FilledHoles(4, 0.008, 0.010)})
    assert rm.info['filled_volume_m3']['solid_1'] > 0


# ---------------------------------------------------------------------------
# V310 MONTAJ FEA (C6): kavşak inceltmesi, parça başına kesit açısı
# ---------------------------------------------------------------------------
def test_grading_kavsakta_ince_ortada_kaba(boru):
    g = mg.Grading(0.004, 0.3)
    k = dict(h_m=0.030, n_quarter=4, cut_angle_deg=0.3)
    ince = mg.mesh_revolved(boru, ['solid_1'], grading={'solid_1': g}, **k)
    x = np.unique(np.round(ince.node_xr[:, 0], 6))
    # köşe düğümleri + orta düğümler: eleman boyu = iki adım
    bas, orta = x[2] - x[0], np.max(x[2:] - x[:-2])
    assert bas <= 0.004 * 1.35 and 0.018 <= orta <= 0.0301
    # iç ve dış çevre hizalı: her köşe istasyonu iki yarıçapta da var
    r_ic = ince.node_xr[:, 1] < R - 0.4 * T
    r_dis = ince.node_xr[:, 1] > R + 0.4 * T
    a, b = (np.unique(np.round(ince.node_xr[m, 0], 6)) for m in (r_ic, r_dis))
    assert np.allclose(a, b, atol=1e-6)
    # aile: r = 2 → eksenel eleman sayısı ~2 kat
    iki = mg.mesh_revolved(boru, ['solid_1'], h_m=0.015, n_quarter=4,
                           cut_angle_deg=0.3, grading={'solid_1': g.scaled(2)})
    x2 = np.unique(np.round(iki.node_xr[iki.node_xr[:, 1] < R - 0.4 * T, 0],
                            6))
    assert 1.8 <= (x2.size - 1) / (a.size - 1) <= 2.1
    assert 'grading' in ince.mesh.params
    duz = mg.mesh_revolved(boru, ['solid_1'], **k)
    assert 'grading' not in duz.mesh.params           # eski ağ kaydı aynı


def test_parca_basina_kesit_acisi(boru):
    k = dict(h_m=0.030, n_quarter=4)
    a = mg.mesh_revolved(boru, ['solid_1'], cut_angle_deg=37.0, **k)
    b = mg.mesh_revolved(boru, ['solid_1'], cut_angle_deg={'solid_1': 37.0},
                         **k)
    assert np.allclose(a.mesh.nodes, b.mesh.nodes, atol=1e-9)
    assert np.array_equal(a.mesh.elems, b.mesh.elems)
    with pytest.raises(mg.GmshMeshError, match='her parçayı'):
        mg.mesh_revolved(boru, ['solid_1'], cut_angle_deg={}, **k)
    with pytest.raises(mg.GmshMeshError, match='growth > 0'):
        mg.Grading(0.01, 0.0)
    with pytest.raises(mg.GmshMeshError, match='grading'):
        mg.mesh_revolved(boru, ['solid_1'], cut_angle_deg=0.3,
                         grading={'yok': mg.Grading(0.01, 0.1)}, **k)


def basincli_kabuk(m, n, p, izleyen=True):
    """``kabuk_frekansi`` + iç basınç p: N_x = pR/2, N_θ = pR gerilme enerjisi
    ve (``izleyen``) −p·V₂ hacim terimi; ince halka sınırı burkulmada
    p = −3EI/R³ (izleyen) / −4EI/R³ (sabit yön), n = 2."""
    lam, h = m * math.pi / L, T
    Nx, Nt = p * R / 2, p * R
    kare = lambda *v: np.outer(v, v)                        # noqa: E731
    K = Nx * (kare(lam, 0, 0) + kare(0, lam, 0) + kare(0, 0, lam)) + Nt * (
        kare(n / R, 0, 0) + kare(0, n / R, 1 / R) + kare(0, 1 / R, n / R))
    if izleyen:
        K = K - p * np.array([[0, 0, -lam], [0, 1 / R, n / R],
                              [-lam, n / R, 1 / R]])
    C, D = E * h / (1 - NU ** 2), E * h ** 3 / (12 * (1 - NU ** 2))
    ex, et = np.array([-lam, 0, 0]), np.array([0, n / R, 1 / R])
    g = np.array([-n / R, lam, 0])
    kx = np.array([0, 0, lam ** 2])
    kt = np.array([0, n / R ** 2, n ** 2 / R ** 2])
    ta = np.array([0, 2 * lam / R, 2 * lam * n / R])

    def q(a, b, c, k):
        return k * (np.outer(a, a) + np.outer(b, b) + NU * (
            np.outer(a, b) + np.outer(b, a)) + (1 - NU) / 2 * np.outer(c, c))
    K = K + q(ex, et, g, C) + q(kx, kt, ta, D)
    return math.sqrt(np.linalg.eigvalsh(K)[0] / (RHO * h)) / (2 * math.pi)


def test_M12_ic_basincli_silindir(boru):
    """Δ(ω²) ⟷ kabuk kapalı formu; K_σ tek başına yetmez."""
    from hrma.fea3d import assembly_modal as am
    from hrma.fea3d.elements_tet10 import GAUSS4_POINTS, shape_functions
    from hrma.fea3d.modal3d import PrestressState
    from hrma.fea3d.surface import boundary_faces, face_node_ids
    p = 40e5
    rm = mg.mesh_revolved(boru, ['solid_1'], h_m=0.014, n_quarter=16,
                          cut_angle_deg=0.3)
    X, El = rm.mesh.nodes, rm.mesh.elems
    s, tol = X[:, 0], 1e-9
    g = {'UC': Group('node', np.flatnonzero((s < tol) | (s > L - tol))),
         'A0': Group('node', np.flatnonzero(np.abs(X[:, 1]) < tol)),
         'B0': Group('node', np.flatnonzero(np.abs(X[:, 2]) < tol))}
    m = box_model(rm.mesh, (DisplacementBC('uc', 'UC', (1, 2)),
                            DisplacementBC('a0', 'A0', (1,)),
                            DisplacementBC('b0', 'B0', (2,))), g)
    # membran gerilmesi (denge): σ_θ = p r_i/t, σ_x = p r_i²/(2 R t)
    N, _ = shape_functions(GAUSS4_POINTS)
    xg = np.einsum('ga,ead->egd', N, X[El])
    th = np.arctan2(xg[..., 2], xg[..., 1])
    ri = R - T / 2
    st, sx = p * ri / T, p * ri ** 2 / (2 * R * T)
    S = np.zeros(xg.shape[:2] + (6,))
    S[..., 0] = sx
    S[..., 1], S[..., 2] = st * np.sin(th) ** 2, st * np.cos(th) ** 2
    S[..., 5] = -st * np.sin(th) * np.cos(th)
    yuz = boundary_faces(El)
    c = X[face_node_ids(El, yuz)[:, :3]]
    ic = np.all(np.abs(np.hypot(c[..., 1], c[..., 2]) - ri) < 1e-6, axis=1)
    kp = am.pressure_stiffness(X, El, yuz[ic], p)
    assert abs(kp - kp.T).max() <= 1e-9 * abs(kp).max()
    dw = {}
    for ad, on in (('0', None), ('p', PrestressState(S, 'membran'))):
        r = solve_modal(m, 8, prestress=on, max_dof=60_000)
        dw[ad] = r
    w = am.follower_pressure_eigenvalues(dw['p'], X, El, yuz[ic], p)
    assert dw['0'].n_rigid == dw['p'].n_rigid == 1      # eksenel öteleme
    assert abs(w[0]) <= 1e-6 * w[1]
    # m = 1, n = 4 en düşük esnek mod: üç çözümde de ilk sırada
    n, f0, ritz = 4, dw['0'].frequencies_hz[1], math.sqrt(w[1]) / (2 * math.pi)
    assert f0 == pytest.approx(basincli_kabuk(1, n, 0.0), rel=0.01)
    bek = basincli_kabuk(1, n, p) ** 2 - basincli_kabuk(1, n, 0.0) ** 2
    bul = ritz ** 2 - f0 ** 2
    print('M12', bul / bek - 1, f0, ritz)
    assert bul == pytest.approx(bek, rel=0.03)
    # izlemesiz sonuç kendi kapalı formuna uyar ve düşüktür
    olu = dw['p'].frequencies_hz[1] ** 2 - f0 ** 2
    assert olu == pytest.approx(basincli_kabuk(1, n, p, False) ** 2
                                - basincli_kabuk(1, n, 0.0) ** 2, rel=0.03)
    assert olu < bul
