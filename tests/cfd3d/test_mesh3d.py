"""mesh3d: metrikler, eşleyici, denetim ve adlı retler."""
import copy
import itertools
import math

import numpy as np
import pytest

from hrma.cfd3d import io as mio
from hrma.cfd3d import mesh3d as m3
from hrma.cfd3d import nozzle_mesh as nm
from hrma.cfd3d.mesh3d import MeshError
from tests.cfd3d.ortak import KONTUR, euler_flux_tensor, freestream


def kutu(ni=4, nj=3, nk=5, bozulma=0.0, tohum=3):
    g = np.stack(np.meshgrid(np.linspace(0, 1, ni + 1), np.linspace(0, .7, nj + 1),
                             np.linspace(0, .9, nk + 1), indexing='ij'), -1)
    rng = np.random.default_rng(tohum)
    return g + bozulma * rng.uniform(-1, 1, g.shape) / max(ni, nj, nk)


def gauss_volume(X):
    """Üç doğrusal eşlemenin 2×2×2 Gauss hacmi (Jakobiyen ≤ 2. derece: tam)."""
    g = (0.5 - 0.5 / math.sqrt(3), 0.5 + 0.5 / math.sqrt(3))
    c = {(a, b, d): X[a:X.shape[0] - 1 + a, b:X.shape[1] - 1 + b,
                      d:X.shape[2] - 1 + d]
         for a, b, d in itertools.product((0, 1), repeat=3)}
    v = 0.0
    for u, w, t in itertools.product(g, repeat=3):
        J = [0.0, 0.0, 0.0]
        for (a, b, d), P in c.items():
            f = (u if a else 1 - u, w if b else 1 - w, t if d else 1 - t)
            s = (2 * a - 1, 2 * b - 1, 2 * d - 1)
            J[0] = J[0] + s[0] * f[1] * f[2] * P
            J[1] = J[1] + f[0] * s[1] * f[2] * P
            J[2] = J[2] + f[0] * f[1] * s[2] * P
        v = v + np.einsum('...a,...a', np.cross(J[0], J[1]), J[2]) / 8.0
    return v


def test_hacim_gauss_karesiyle_ayni():
    X = kutu(bozulma=0.6)
    v = m3.cell_volumes(X)
    assert v.min() > 0
    np.testing.assert_allclose(v, gauss_volume(X), rtol=1e-12)


def test_yuz_vektoru_yonleri_ve_kapanis():
    si, sj, sk = m3.face_vectors(kutu())
    for s, d in ((si, 0), (sj, 1), (sk, 2)):
        assert (s[..., d] > 0).all()
        assert np.abs(np.delete(s, d, axis=-1)).max() < 1e-17
    assert m3.closure(kutu(bozulma=0.6)) <= 1e-14


# ------------------------------------------------------- K10: eşleyici

def yonelimler():
    """Sağ elli 24 dizin yerleşimi: (yön sırası, ters çevrilecek yönler)."""
    out = []
    for p in itertools.permutations(range(3)):
        for f in itertools.product((1, -1), repeat=3):
            M = np.zeros((3, 3))
            for q in range(3):
                M[q, p[q]] = f[q]
            if round(np.linalg.det(M)) == 1:
                out.append((p, f))
    return out


def yeniden_dizinle(X, yon):
    p, f = yon
    X = X.transpose(*p, 3)
    return X[::f[0], ::f[1], ::f[2]]


def yaniltilmis(mesh, tohum, bol=True):
    """Blokları böl (T kavşağı), her parçayı rastgele yeniden dizinle; yama
    etiketini düğüm konumundan değil eski yüz kaydından yeniden kurmak yerine
    açık kalan bütün yüzler tek etikete bağlanır."""
    rng = np.random.default_rng(tohum)
    Y = yonelimler()
    parts = []
    for b in mesh['blocks']:
        X = b['nodes']
        cut = [(X, b['name'])]
        if bol:
            ax = int(rng.integers(3))
            n = X.shape[ax] - 1
            if n >= 4:
                c = int(rng.integers(1, n))
                a = [slice(None)] * 4
                a[ax] = slice(0, c + 1)
                d = [slice(None)] * 4
                d[ax] = slice(c, None)
                cut = [(X[tuple(a)], b['name'] + 'A'), (X[tuple(d)], b['name'] + 'B')]
        parts += [m3.make_block(n, yeniden_dizinle(P, Y[int(rng.integers(24))]))
                  for P, n in cut]
    _, covered = m3.find_interfaces(parts)
    tags = {(parts[ib]['name'], m3.FACES[jf]): ('dis', 'farfield')
            for (ib, jf), m in covered.items() if not m.all()}
    return m3.assemble(parts, tags)


def test_yirmi_dort_yonelim():
    assert len(yonelimler()) == 24


@pytest.mark.parametrize('tohum', range(6))
def test_eslestirici_rastgele_yonelim_ve_bolme(tohum):
    base = nm.nozzle_mesh(KONTUR['solid'], n_core=8, check=False)
    M = yaniltilmis(base, tohum)
    v = m3.validate(M)
    assert len(M['blocks']) == 10
    assert v['interface_gap_m'] == 0.0
    # Dış yüzey değişmedi: yama yüz hücresi sayısı aynı, iç yüzlerin hepsi eşli.
    def n_faces(m):
        return sum((r[0][1] - r[0][0]) * (r[1][1] - r[1][0])
                   for r in (p['range'] for p in m['patches']))
    assert n_faces(M) == n_faces(base)
    for i in M['interfaces']:
        assert round(np.linalg.det(m3.transform_matrix(i['transform']))) == 1
    hucre, sinir = freestream(M, euler_flux_tensor(2.0, (1, .4, -.3)))
    assert hucre <= 1e-13 and sinir <= 1e-13


def test_transform_bagimsiz_yoldan():
    """Yüz hücresi başına: a'nın komşu düğüm farkı, b'de transform yönündeki
    farkla aynı vektördür (dizin aritmetiğiyle, interface_nodes'a girmeden)."""
    M = yaniltilmis(nm.nozzle_mesh(KONTUR['liquid'], n_core=8, check=False), 11)
    for itf in M['interfaces']:
        A, B = (M['blocks'][itf[s]['block']]['nodes'] for s in 'ab')
        a1, a2 = m3.face_axes(itf['a']['face'])
        an, sa = m3.split_face(itf['a']['face'])
        bn, sb = m3.split_face(itf['b']['face'])
        ia = [0, 0, 0]
        ia[an] = 0 if sa < 0 else A.shape[an] - 1
        ia[a1], ia[a2] = (itf['a']['range'][q][0] for q in (0, 1))
        # b'de aynı düğüm: transform işaretiyle aralığın uygun ucu
        ib = [0, 0, 0]
        ib[bn] = 0 if sb < 0 else B.shape[bn] - 1
        baxes = m3.face_axes(itf['b']['face'])
        for d in (a1, a2):
            t = itf['transform'][d]
            r = itf['b']['range'][baxes.index(abs(t) - 1)]
            ib[abs(t) - 1] = r[0] if t > 0 else r[1]
        assert np.array_equal(A[tuple(ia)], B[tuple(ib)])
        for d in (a1, a2):
            t = itf['transform'][d]
            ja, jb = list(ia), list(ib)
            ja[d] += 1
            jb[abs(t) - 1] += 1 if t > 0 else -1
            assert np.array_equal(A[tuple(ja)], B[tuple(jb)])
        # normal: a'dan dışarı = b'ye içeri
        t = itf['transform'][an]
        assert abs(t) - 1 == bn and np.sign(t) * sa == -sb


# ------------------------------------------------------- K9: adlı retler

def iki_kutu():
    X = kutu()
    Y = X + np.array([1.0, 0, 0])
    b = [m3.make_block('a', X), m3.make_block('b', Y)]
    _, c = m3.find_interfaces(b)
    tags = {(b[i]['name'], m3.FACES[j]): ('dis', 'farfield')
            for (i, j), m in c.items() if not m.all()}
    return m3.assemble(b, tags)


def _set(path, value):
    def f(M):
        o = M
        for k in path[:-1]:
            o = o[k]
        o[path[-1]] = value
    return f


def _edit_nodes(fn):
    def f(M):
        M['blocks'][0]['nodes'] = fn(M['blocks'][0]['nodes'])
    return f


def _nan(X):
    X = X.copy()
    X[1, 1, 1, 0] = np.nan
    return X


def _move(X, at, d):
    X = X.copy()
    X[at] += d
    return X


BOZUK = {
    'bad_schema': _set(['schema'], 'hrma-mesh3d/2'),
    'bad_length_unit': _set(['length_unit'], 'mm'),
    'no_blocks': _set(['blocks'], []),
    'duplicate_block_name': _set(['blocks', 1, 'name'], 'a'),
    'bad_block_shape': _edit_nodes(lambda X: X[..., :2]),
    'bad_dtype': _edit_nodes(lambda X: X.astype(np.float32)),
    'not_contiguous': _edit_nodes(lambda X: np.asfortranarray(X)),
    'non_finite_node': _edit_nodes(_nan),
    'bad_face_name': _set(['patches', 0, 'face'], 'i'),
    'bad_block_index': _set(['patches', 0, 'block'], 7),
    'bad_range': _set(['patches', 0, 'range'], [[0, 99], [0, 1]]),
    'bad_record': _set(['interfaces', 0, 'a'], {'block': 0}),
    'uncovered_face': lambda M: M['patches'].pop(),
    'overlapping_face': lambda M: M['patches'].append(copy.deepcopy(M['patches'][0])),
    'unknown_patch_kind': _set(['patches', 0, 'kind'], 'duvar'),
    'bad_patch_params': _set(['patches', 0, 'params'], {'p': -1.0}),
    'bad_transform': _set(['interfaces', 0, 'transform'], [1, 1, 3]),
    'left_handed_transform': _set(['interfaces', 0, 'transform'], [1, 2, -3]),
    'bad_rotation': _set(['interfaces', 0, 'rotation_deg'], float('nan')),
    'interface_node_mismatch': _edit_nodes(
        lambda X: _move(X, (-1, 1, 1), 1e-9)),
    'interface_shape_mismatch': _set(['interfaces', 0, 'b', 'range'],
                                     [[0, 2], [0, 5]]),
    'nonpositive_volume': _edit_nodes(lambda X: _move(X, (1, 1, 1), 0.6)),
}


def test_saglam_ag_gecer():
    v = m3.validate(iki_kutu())
    assert v['interfaces'] == 1 and v['interface_gap_m'] == 0.0


@pytest.mark.parametrize('kod', sorted(BOZUK))
def test_bozuk_ag_adli_ret(kod):
    M = iki_kutu()
    BOZUK[kod](M)
    if kod == 'interface_shape_mismatch':          # kapsama denetimi önce düşer
        with pytest.raises(MeshError) as e:
            m3.interface_nodes(M, M['interfaces'][0])
    else:
        with pytest.raises(MeshError) as e:
            m3.validate(M)
    assert e.value.code == kod


def test_yanlis_isaretli_transform_dugumde_yakalanir():
    M = iki_kutu()
    M['interfaces'][0]['transform'] = [1, -2, -3]  # determinant +1, yanlış
    with pytest.raises(MeshError) as e:
        m3.validate(M)
    assert e.value.code == 'interface_node_mismatch'


def test_sol_elli_blok_ret():
    X = kutu()[:, :, ::-1]
    b = [m3.make_block('a', X)]
    M = m3.assemble(b, {('a', f): ('d', 'farfield') for f in m3.FACES})
    with pytest.raises(MeshError) as e:
        m3.validate(M)
    assert e.value.code == 'nonpositive_volume'


def test_kurucu_retleri():
    b = [m3.make_block('a', kutu())]
    full = {('a', f): ('d', 'farfield') for f in m3.FACES}
    for tags, kod in (({k: v for k, v in full.items() if k[1] != 'j+'},
                       'uncovered_face'),
                      ({**full, ('z', 'i-'): ('d', 'farfield')},
                       'unknown_tag')):
        with pytest.raises(MeshError) as e:
            m3.assemble(b, tags)
        assert e.value.code == kod
    uc = [m3.make_block(n, kutu() + np.array([s, 0, 0]))
          for n, s in (('a', 0.0), ('b', 1.0), ('c', 1.0))]
    with pytest.raises(MeshError) as e:
        m3.find_interfaces(uc)
    assert e.value.code == 'interface_ambiguous'


def test_disk_gidis_donus(tmp_path):
    M = nm.nozzle_mesh(KONTUR['hybrid'], n_core=8, sector=3, check=False)
    mio.save_mesh(M, tmp_path / 'ag')
    N = mio.load_mesh(tmp_path / 'ag.json')
    assert N['interfaces'] == M['interfaces'] and N['patches'] == M['patches']
    for a, b in zip(M['blocks'], N['blocks']):
        assert a['name'] == b['name'] and np.array_equal(a['nodes'], b['nodes'])
    X = M['blocks'][0]['nodes'].copy()
    X[1, 1, 1, 0] += 1e-6
    M['blocks'][0]['nodes'] = X
    np.savez(tmp_path / 'ag.npz', **{f'block_{i}': b['nodes']
                                     for i, b in enumerate(M['blocks'])})
    with pytest.raises(MeshError) as e:
        mio.load_mesh(tmp_path / 'ag')
    assert e.value.code == 'digest_mismatch'
    with pytest.raises(MeshError) as e:
        mio.load_mesh(tmp_path / 'yok')
    assert e.value.code == 'unreadable_mesh'
