"""V310 T6 — temas arayüzüne indirgenmiş çözüm ⟷ aktif küme yolu.

Ölçütler: docs/scofield/raw/OH/V310/bit-gerilme-sure/OLCUT.md (S2–S4).
"""
import dataclasses

import numpy as np
import pytest

from hrma.fea3d import cases_flange as cf
from hrma.fea3d import contact3d as c3
from hrma.fea3d import contact_condensed as cc
from hrma.fea3d.assembly_modal import default_material
from hrma.fea3d.blok_aglari import FlangeGeometry
from hrma.fea3d.model import Group
from hrma.fea3d.solve3d import (SolverError, SolverLimitError,
                                UnsupportedFeatureError)
from hrma.fea3d.surface import face_node_ids
from tests.fea3d import civata_vakalari as cv

G = FlangeGeometry(16, 0.0685, 0.008, 0.009, 0.016, 0.0445, 0.0805, 0.0225,
                   0.019, 0.0053, 0.0068)
CELIK = default_material('steel', 'flans')
FI = 15921.0
AG = {'nq': 2, 'n_rad': 2}
YUK = [1900.0, 6400.0, 9000.0]


@pytest.fixture(scope='module')
def model():
    # yük içeriden girer: flanş döner, temas kümesi yükle değişir (kaldıraç)
    return cf.concentric_flange_model(G, CELIK, CELIK, FI, YUK, AG,
                                      ('radius', 0.0475))[0]


@pytest.fixture(scope='module')
def hizli(model):
    return c3.solve_steps(model, method=c3.CONDENSED_PATH)


# --- tümleyicilik problemi ------------------------------------------------------

@pytest.mark.parametrize('tohum', range(6))
def test_tumleyicilik_nnls_ile_ayni(tohum):
    """Bağımsız yol: M = LLᵀ için N, ‖Lᵀx + L⁻¹q‖ en küçüğüdür (x ≥ 0)."""
    from scipy.optimize import nnls
    r = np.random.default_rng(tohum)
    m = 40
    A = r.normal(size=(m, m))
    M = A @ A.T + 0.05 * np.eye(m)              # kötü koşullu, güçlü bağlaşım
    q = r.normal(size=m)
    L = np.linalg.cholesky(M)
    beklenen, _ = nnls(L.T, -np.linalg.solve(L, q), maxiter=10000)
    N, w, act, _ = cc.solve_complementarity(M, q, 1e-10, 1e-10,
                                            r.random(m) < 0.5)
    assert N == pytest.approx(beklenen, abs=1e-6 * max(1, beklenen.max()))
    assert N.min() >= -1e-10 and w.min() >= -1e-10
    assert np.abs(N * w).max() < 1e-9 and np.all(N[~act] == 0)


def test_salinan_kume_de_biter():
    """Aktif kümeyi olduğu gibi çevirmek bu matriste sonsuza dek döner;
    tek pivot kuralı çözümü bulur."""
    r = np.random.default_rng(3)
    for _ in range(4000):
        A = r.normal(size=(5, 5))
        M, q = A @ A.T + 1e-3 * np.eye(5), r.normal(size=5)
        act, gorulen = np.zeros(5, bool), set()
        while act.tobytes() not in gorulen:
            gorulen.add(act.tobytes())
            N = np.zeros(5)
            i = np.flatnonzero(act)
            if i.size:
                N[i] = np.linalg.solve(M[np.ix_(i, i)], -q[i])
            w = q + M @ N
            yanlis = np.where(act, N < 0, w < 0)
            if not yanlis.any():
                break
            act = act ^ yanlis
        else:
            break
    else:
        pytest.fail('salınan örnek bulunamadı')
    N, w, _, _ = cc.solve_complementarity(M, q, 1e-12, 1e-12)
    assert N.min() >= -1e-12 and (q + M @ N).min() >= -1e-9
    assert np.abs(N * (q + M @ N)).max() < 1e-9


# --- iki yol aynı problem (S2) ---------------------------------------------------

def _yan_yuklu(carpan):
    """Cıvata + manşon (kapalı formu ``test_temas``ta); çekme, baş yüzünün
    yalnız yarısından girer: cıvata eğilir, baş temasının bir bölümü açılır."""
    _, ek = cv.vaka_b()
    m, ek = cv.vaka_b(F_A=carpan * ek['F_sep'])
    yuz = np.asarray(m.groups['B_Z1'].ids)
    c = m.nodes[face_node_ids(m.elements, yuz)[:, :3]].mean(axis=1)
    g = dict(m.groups, B_Z1=Group('face', yuz[c[:, 0] > cv.B_A / 2]))
    return dataclasses.replace(m, groups=g), ek


@pytest.mark.parametrize('carpan', [0.5, 1.2, 2.5])
def test_iki_yol_ayni_sonucu_verir(carpan):
    """Flanşta aynı kıyas (dört adım, 31 299 serbestlik) kanıt dizininde:
    ``olcum/flans_yavas_yol.txt``; bağıl fark ≤ 1e-9, 249 s ⟷ 21 s."""
    m, ek = _yan_yuklu(carpan)
    yavas = c3.solve_steps(m)
    hizli = c3.solve_steps(m, method=c3.CONDENSED_PATH)
    assert len(yavas) == len(hizli) == 2
    for a, b in zip(yavas, hizli):
        x, y = (r.info['contact']['bas'] for r in (a, b))
        umax = np.abs(a.displacement).max()
        assert y['force'] == pytest.approx(x['force'], abs=1e-6 * ek['F_i'])
        assert y['gap'] == pytest.approx(x['gap'], abs=1e-6 * umax)
        p, r = (q.info['pretension']['onyuk'] for q in (a, b))
        for k in ('section_force', 'shortening'):
            assert r[k] == pytest.approx(p[k], rel=1e-6)
        assert r['mode'] == p['mode']
        ua, ub = (q.info['augmented']['displacement'] for q in (a, b))
        assert np.abs(ua - ub).max() < 1e-6 * umax
        assert np.abs(a.reaction - b.reaction).max() < 1e-6 * ek['F_i']
    if carpan == 1.2:                   # sınama boş değil: temas kısmen açık
        assert 0 < y['active'].sum() < y['active'].size


# --- flanş: koşullar ve kök (S3, S4) ----------------------------------------------

def test_temas_kosullari_ve_denge(model, hizli):
    """S4: koşullar tam alandan okunur; hiçbir çift çekmez, girmez."""
    kume = [int(r.info['contact']['ara_yuz']['active'].sum()) for r in hizli]
    assert kume[1] > kume[2] > kume[3] > 0      # yük temas kümesini değiştirir
    for p, r in zip([0.0] + YUK, hizli):
        t = r.info['contact']['ara_yuz']
        g = model.gaps[0]
        U = r.displacement
        aralik = np.einsum('kd,kd->k', g.direction,
                           U[g.pairs[:, 1]] - U[g.pairs[:, 0]])
        umax = np.abs(U).max()
        assert aralik.min() > -1e-7 * umax
        assert t['force'].min() >= -1e-9 * FI
        assert np.abs(aralik[t['force'] > 1e-6 * FI]).max() < 1e-7 * umax
        Fb = r.info['pretension']['on_yuk']['section_force']
        assert Fb == pytest.approx(p + t['total_force'], abs=1e-7 * FI)
        assert np.abs(r.reaction[:, 2]).sum() < 1e-7 * FI
        assert r.info['residual_rel'] < 1e-8


def test_bir_carpanlara_ayirma(model, monkeypatch):
    say = []
    asil = cc.spla.splu
    monkeypatch.setattr(cc.spla, 'splu',
                        lambda *a, **k: say.append(1) or asil(*a, **k))
    c = cc.CondensedContact(model)
    s = c.solve('on_yuk').shortening
    for k in (0.5, 1.0, 2.0, 4.0):
        c.solve('P0', s, scale=k)
    assert say == [1]


# --- ayrılma yükü ---------------------------------------------------------------

def test_ayrilma_yuku_koktur(model, hizli):
    c = hizli[0].info['condensed']
    s = hizli[0].info['pretension']['on_yuk']['shortening']

    def pay(p):
        t = c.solve('P0', s, scale=p / YUK[0])
        return cf.contact_summary(model, {'force': t.force, 'gap': t.gap}, G)[
            'contact_under_head_n'] / FI
    P = cf.separation_load(c, 'P0', YUK[0], s, G, 0.02, 6000.0)
    assert pay(P) == pytest.approx(0.02, abs=1e-5)
    # ilk aşımdır: altındaki her yükte pay eşiğin üstünde
    assert min(pay(k * P) for k in np.linspace(0.05, 0.98, 20)) > 0.02
    # tahmin değişince kök değişmez
    assert cf.separation_load(c, 'P0', YUK[0], s, G, 0.02, 2500.0) == \
        pytest.approx(P, rel=1e-5)
    # ölçekleme yük çarpanıdır: iki kat yük = iki kat basınçlı adım
    t = c.solve('P0', s, scale=YUK[1] / YUK[0])
    assert t.section_force == pytest.approx(hizli[2].info['pretension'][
        'on_yuk']['section_force'], rel=1e-9)
    with pytest.raises(cf.FlangeCaseError, match='bitmiyor'):
        cf.separation_load(c, 'P0', YUK[0], s, G, 0.02, P / 100)


# --- kapsam dışı model adıyla reddedilir ------------------------------------------

def test_kapsam_disi_reddedilir(model):
    g = dataclasses.replace(model.gaps[0], penalty_stiffness=1e9)
    with pytest.raises(UnsupportedFeatureError, match='cezasız'):
        cc.CondensedContact(dataclasses.replace(model, gaps=(g,)))
    m = tuple(x for x in model.mpcs if x.name != 'on_yuk')
    with pytest.raises((UnsupportedFeatureError, SolverError)):
        cc.CondensedContact(dataclasses.replace(
            model, mpcs=m, steps=(model.steps[0],)))
    with pytest.raises(SolverLimitError, match='tavan'):
        cc.CondensedContact(model, max_dof=1000)
    # cıvata bağı olmayan flanş havada kalır: tekil sistem çözülmez
    m = tuple(x for x in model.mpcs if x.name != 'bas_bagi')
    with pytest.raises(SolverError, match='rijit cisim modu'):
        cc.CondensedContact(dataclasses.replace(model, mpcs=m))
