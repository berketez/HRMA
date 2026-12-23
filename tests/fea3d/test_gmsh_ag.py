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
