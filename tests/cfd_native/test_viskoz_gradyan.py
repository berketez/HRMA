# -*- coding: utf-8 -*-
"""V31 VİSKOZ — Green–Gauss hücre gradyanı ve düzeltmeli yüz gradyanı.

Ölçütlerin kaynağı: (a) kâhin hrma/cfd/gradients.py (KAHIN_TOL), (b) doğrusal
alanda gradyanın TANIM gereği tam olması, (c) pürüzsüz eşlemeli ızgarada
ikinci mertebe, (d) (−1)^i modunun kompakt farkla görülmesi (2ε/Δz).
"""

from __future__ import annotations

import pytest

from tests.cfd_native.test_viskoz_ortak import (KAHIN_TOL, YAPILAR, _c, bagil,
                                                islemci, izgaralar,
                                                mertebeler, olcum)

#: Doğrusal alan φ = C + A z + B r: durma ölçütü 1e-12 (bağıl güncelleme);
#: kalan hata onun birkaç katıdır, bir mertebe pay bırakıldı.
#: DÜZELTME (ilk koşumdan sonra): kümelenmiş ızgarada (ilk hücre 20 µm) bu
#: sayı YUVARLAMANIN altında kalıyor — ölçülen 1,2e-11, kâhin de aynı.
#: Bir hücrede yuvarlama eps·|φ|·Σ|S|/A'dır; ölçüt ikisinin büyüğüdür
#: (_dogrusal_tol). Dik/eğik/lüle ızgaralarında 1e-11 aynen durur.
DOGRUSAL_TOL = 1.0e-11
#: Düzgün alan: |∇φ|·h/|φ| (yalnız Σ S kapanışının yuvarlaması).
DUZGUN_TOL = 1.0e-14
A, B, C = 3.0, -7.0, 1.25


def _dogrusal_tol(grid, phi, egim):
    """maks(DOGRUSAL_TOL, 8·eps·maks|φ|·maks(Σ|S|/A)/|∇φ|)."""
    import numpy as np
    n = lambda s: np.linalg.norm(s, axis=-1)
    i, j = n(grid.face_i_planar), n(grid.face_j_planar)
    cevre = i[1:] + i[:-1] + j[:, 1:] + j[:, :-1]
    taban = (np.finfo(float).eps * np.max(np.abs(phi))
             * np.max(cevre / grid.area_planar)) / egim
    return max(DOGRUSAL_TOL, 8.0 * float(taban)), float(taban)


def _kenarlar(grid, f):
    from hrma.cfd.gradients import BoundaryFaceValues, face_midpoints
    mi, mj = face_midpoints(grid)
    d = {'i_lo': f(mi[0, :, 0], mi[0, :, 1]),
         'i_hi': f(mi[-1, :, 0], mi[-1, :, 1]),
         'j_lo': f(mj[:, 0, 0], mj[:, 0, 1]),
         'j_hi': f(mj[:, -1, 0], mj[:, -1, 1])}
    return {k: _c(v) for k, v in d.items()}, BoundaryFaceValues


def olc_kahin_farki():
    import numpy as np
    from hrma.cfd.gradients import (BoundaryFaceValues, face_gradients,
                                    green_gauss_gradient,
                                    interpolate_to_faces)
    r = np.random.default_rng(20261222)
    tablo = {}
    for ad, g in izgaralar().items():
        op = islemci(g)
        z0, z1 = g.Z.min(), g.Z.max()
        f = lambda z, rr: (2.0 + np.sin(5.0 * (z - z0) / (z1 - z0))
                           * np.cos(3.0 * rr / g.R.max()))
        phi = _c(f(g.z_centers, g.r_centers)
                 * (1.0 + 0.02 * r.uniform(-1, 1, (g.ni, g.nj))))
        kenar, _ = _kenarlar(g, f)
        for kip, ad_kenar in (('dirichlet', ('i_lo', 'i_hi', 'j_lo', 'j_hi')),
                              ('karma', ('i_lo', 'j_hi')), ('acik', ())):
            k = {a: kenar[a] for a in ad_kenar}
            bc = BoundaryFaceValues(**k)
            for sup in (None, 0, 3):
                ref, bilgi = green_gauss_gradient(g, phi, bc=bc,
                                                  skew_iters=sup,
                                                  return_info=True)
                yer, b2 = op.gradient(phi, skew_iters=sup, **k)
                fark = {'gradyan': bagil(yer, ref)}
                for duz in (True, False):
                    vi, vj, gi, gj = op.face_values_and_gradients(
                        phi, _c(ref), corrected=duz, **k)
                    ri, rj = interpolate_to_faces(g, phi, ref, bc=bc)
                    hi, hj = face_gradients(g, phi, grad=ref, bc=bc,
                                            corrected=duz)
                    fark[f'yuz_{duz}'] = max(bagil(vi, ri), bagil(vj, rj),
                                             bagil(gi, hi), bagil(gj, hj))
                tablo[f'{ad}/{kip}/{sup}'] = {
                    'fark': max(fark.values()),
                    'supurme': (b2['skew_iters_used'],
                                bilgi['skew_iters_used']),
                    'hukum': (b2['converged'], bilgi['converged'])}
    return tablo


def olc_dogrusal_ve_duzgun():
    import numpy as np
    cikti = {}
    for ad, g in izgaralar().items():
        op = islemci(g)
        f = lambda z, r: C + A * z + B * r
        kenar, _ = _kenarlar(g, f)
        ref = np.array([A, B])
        olcek = float(np.hypot(A, B))
        phi = _c(f(g.z_centers, g.r_centers))
        tol, taban = _dogrusal_tol(g, phi, olcek)
        d = {'tol': tol, 'taban': taban}
        for kip, k, hiz in (('dirichlet', kenar, False), ('acik', {}, False),
                            ('dirichlet_hizli', kenar, True),
                            ('acik_hizli', {}, True)):
            grad, bilgi = op.gradient(phi, accelerated=hiz, **k)
            _, _, gi, gj = op.face_values_and_gradients(phi, grad, **k)
            d[kip] = {'hucre': float(np.max(np.abs(grad - ref))) / olcek,
                      'yuz': max(float(np.max(np.abs(gi - ref))),
                                 float(np.max(np.abs(gj - ref)))) / olcek,
                      'yakinsadi': bilgi['converged'],
                      'supurme': bilgi['skew_iters_used']}
        ham, _ = op.gradient(phi, skew_iters=0, **kenar)
        d['duzeltmesiz'] = float(np.max(np.abs(ham - ref))) / olcek
        sabit, _ = op.gradient(np.full((g.ni, g.nj), 3.7e5),
                               **{k: np.full(v.shape, 3.7e5)
                                  for k, v in kenar.items()})
        h = float(np.sqrt(np.min(g.area_planar)))
        d['duzgun'] = float(np.max(np.abs(sabit))) * h / 3.7e5
        cikti[ad] = d
    return cikti


def olc_mertebe():
    """φ = sin(kz)·cos(mr²): eğrisel duvarlı ızgarada iç bölge L2 hatası."""
    import numpy as np
    from hrma.cfd.grid_axisym import build_grid_from_wall
    k, m = 40.0, 2.0e4
    f = lambda z, r: np.sin(k * z) * np.cos(m * r * r)
    hata = []
    for n in (10, 20, 40, 80):
        z = np.linspace(0.0, 0.1, 2 * n + 1)
        g = build_grid_from_wall(z, 0.01 * (1.0 + 0.2 * np.sin(30.0 * z)), n)
        op = islemci(g)
        kenar, _ = _kenarlar(g, f)
        grad, _ = op.gradient(_c(f(g.z_centers, g.r_centers)), **kenar)
        zc, rc = g.z_centers, g.r_centers
        tam = np.stack([k * np.cos(k * zc) * np.cos(m * rc ** 2),
                        -2.0 * m * rc * np.sin(k * zc) * np.sin(m * rc ** 2)],
                       axis=-1)
        eta = rc / (0.01 * (1.0 + 0.2 * np.sin(30.0 * zc)))
        ic = (eta > 0.2) & (eta < 0.8) & (zc > 0.02) & (zc < 0.08)
        hata.append([float(np.sqrt(np.mean((grad - tam)[ic][:, c] ** 2)))
                     for c in range(2)])
    return {'hata': hata,
            'mertebe': [mertebeler([h[c] for h in hata]) for c in range(2)]}


def olc_cift_tek():
    """(−1)^i modu: düzeltmeli yüz türevi 2ε/Δz, düzeltmesiz neredeyse 0."""
    import numpy as np
    from hrma.cfd.grid_axisym import build_grid_from_wall
    ni = 40
    g = build_grid_from_wall(np.linspace(0.0, 0.1, ni + 1),
                             np.full(ni + 1, 0.01), 6)
    op = islemci(g)
    eps = 1.0e-3
    phi = eps * np.where(np.arange(ni) % 2 == 0, 1.0, -1.0)[:, None] \
        * np.ones((1, 6))
    grad, _ = op.gradient(_c(phi))
    cikti = {}
    for duz in (True, False):
        _, _, gi, _ = op.face_values_and_gradients(_c(phi), grad,
                                                   corrected=duz)
        cikti[str(duz)] = float(np.max(np.abs(gi[3:-3, :, 0])))
    cikti['beklenen'] = 2.0 * eps / (0.1 / ni)
    return cikti


@pytest.mark.parametrize('cfg', YAPILAR)
def test_gradyan_kahinle_ayni(cfg):
    t = olcum(cfg, __name__, 'olc_kahin_farki')
    kotu = {k: v for k, v in t.items() if v['fark'] > KAHIN_TOL}
    assert not kotu, kotu
    # Süpürme sayısı ve yakınsama hükmü de aynı: durma ölçütü taşındı.
    assert all(v['supurme'][0] == v['supurme'][1]
               and v['hukum'][0] == v['hukum'][1] for v in t.values()), t
    print(f'BİLGİ {cfg} gradyan ⟷ kâhin en büyük bağıl fark: '
          f"{max(v['fark'] for v in t.values()):.3e} ({len(t)} vaka)")


@pytest.mark.parametrize('cfg', YAPILAR)
def test_dogrusal_alanda_gradyan_tam(cfg):
    t = olcum(cfg, __name__, 'olc_dogrusal_ve_duzgun')
    for ad, d in t.items():
        for kip in ('dirichlet', 'acik', 'dirichlet_hizli', 'acik_hizli'):
            assert d[kip]['hucre'] < d['tol'], (ad, kip, d)
            assert d[kip]['yuz'] < d['tol'], (ad, kip, d)
            # Yuvarlama tabanı ölçütün altındaysa kâhin yolu da yakınsar;
            # üstündeyse 64 süpürmenin hepsi yanar ve hüküm False'tur.
            if 'hizli' in kip or d['taban'] < 1e-13:
                assert d[kip]['yakinsadi'], (ad, kip, d)
        assert d['duzgun'] < DUZGUN_TOL, (ad, d)
    # Hızlandırılmış yolun gerekçesi: uzatmalı kenarda süpürme sayısı düşer.
    assert all(d['acik_hizli']['supurme'] <= 16 < 32
               < d['acik']['supurme'] for d in t.values()), t
    # Ters kanıt: çarpık ızgarada düzeltmesiz biçim doğrusal alanı BOZAR.
    assert t['motor']['duzeltmesiz'] > 1.0e-2, t['motor']


@pytest.mark.parametrize('cfg', YAPILAR)
def test_gradyan_ikinci_mertebe(cfg):
    s = olcum(cfg, __name__, 'olc_mertebe')
    for m in s['mertebe']:
        assert m[-1] > 1.8, s


@pytest.mark.parametrize('cfg', YAPILAR)
def test_yuz_gradyani_cift_tek_modunu_gorur(cfg):
    s = olcum(cfg, __name__, 'olc_cift_tek')
    assert abs(s['True'] - s['beklenen']) < 1e-10 * s['beklenen'], s
    assert s['False'] < 1e-3 * s['beklenen'], s
