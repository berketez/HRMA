"""A8 ASTAR ÖMRÜ — elastoplastik çözücü (``hrma.fea3d.plasticity3d``).

Ölçütler docs/scofield/raw/OH/V310/astar-omru/OLCUT.md K1–K3 (sonuçtan önce
yazıldı): tek eksenli çevrim kapalı çözümü, Hill plastik cephesi, tutarlı
teğet ve Newton'un ikinci derece yakınsaması.
"""

import math

import numpy as np
import pytest

from hrma.fea3d.plasticity3d import (ElastoPlasticTable, LoadPoint,
                                     PlasticityError, SectionModel,
                                     equivalent_strain_range, return_map,
                                     solve_path, uniaxial_cycle)

E, NU, SY = 100e9, 0.33, 100e6


def malzeme(C=2e9, g=0.0, sy=SY, eth=((0.0, 0.0), (1000.0, 0.0))):
    return ElastoPlasticTable('deneme', E, NU, eth, sy, C, g)


def test_tek_eksenli_cift_dogrulu_genlik():
    """K1: ±%1'de gerilme genliği = σ_y + H·(ε_a − σ_y/E) (H: teğet modül)."""
    C = 2e9
    H = E * C / (E + C)
    s, pl = uniaxial_cycle(malzeme(C), [0.01, -0.01, 0.01, -0.01, 0.01], 300.)
    # Çift doğrulu, simetrik çevrim: Δσ/2 = σ_y + H·(ε_a − σ_y/E)
    bek = SY + H * (0.01 - SY / E)
    assert abs((s[-1] - s[-2]) / 2 / bek - 1) < 1e-6
    assert abs(s[-1] + s[-2]) < 1e-6 * SY          # simetrik oturma


def test_tek_eksenli_armstrong_frederick_oturmus_genlik():
    """K1b: Δσ/2 = σ_y + (C/γ)·tanh(γ·Δε_p/2). Örtük Euler: sık adım."""
    C, g = 30e9, 600.0
    yol = [0.01]
    for k in range(6):
        yol += list(np.linspace(0.01, -0.01, 201)[1:])
        yol += list(np.linspace(-0.01, 0.01, 201)[1:])
    s, pl = uniaxial_cycle(malzeme(C, g), yol, 300.)
    son, ps = s[-400:], pl[-400:]
    gen = (son.max() - son.min()) / 2
    dep = ps.max() - ps.min()
    bek = SY + C / g * math.tanh(g * dep / 2)
    assert abs(gen / bek - 1) < 0.01


def test_esdeger_aralik_tek_eksenli_deneyin_okudugu_aralik():
    """Δε_eş tek eksenli hâlde boyuna toplam aralığa EŞİT (elastik pay dahil)."""
    m = malzeme()
    for a in (0.0005, 0.01):
        _, pl = uniaxial_cycle(m, [a, -a], 300.)
        s, _ = uniaxial_cycle(m, [a, -a], 300.)
        ee = s / E
        eps = np.zeros((2, 1, 6))
        eps[:, 0, 0] = [a, -a]
        eps[:, 0, 1] = eps[:, 0, 2] = -NU * ee - 0.5 * pl
        sig = np.zeros((2, 1, 6))
        sig[:, 0, 0] = s
        r, cift = equivalent_strain_range(eps, sig, E, NU)
        assert abs(r[0] / (2 * a) - 1) < 1e-9
        assert tuple(cift[0]) == (0, 1)


@pytest.mark.parametrize('g', [0.0, 400.0])
def test_tutarli_teget_sayisal_turev(g):
    """K3: dσ/dε ⟷ merkezî fark, rastgele hâller (≤ 1e-5 bağıl)."""
    rng = np.random.default_rng(3)
    m = malzeme(20e9, g)
    n = 40
    eps = rng.normal(0, 3e-3, (n, 6))
    ep = rng.normal(0, 5e-4, (n, 6))
    al = rng.normal(0, 5e-4, (n, 6))
    for a in (ep, al):
        a[:, :3] -= a[:, :3].mean(axis=1)[:, None]
    pr = m.at(np.full(n, 300.0))
    _, _, _, dp, D = return_map(eps, ep, al, pr)
    assert np.count_nonzero(dp > 0) > 30
    h = 1e-7
    S = np.empty((n, 6, 6))
    for j in range(6):
        d = np.zeros(6)
        d[j] = h
        S[:, :, j] = (return_map(eps + d, ep, al, pr, False)[0]
                      - return_map(eps - d, ep, al, pr, False)[0]) / (2 * h)
    ic = np.abs(np.linalg.norm(D - S, axis=(1, 2)) / np.linalg.norm(
        S, axis=(1, 2)))
    assert np.median(ic) < 1e-7 and ic.max() < 1e-5


def silindir(a, b, nr, nt, beta, mat, plane_strain=True):
    """Kalın silindir dilimi: yapılandırılmış üçgen ağ (kutupsal)."""
    r = np.linspace(a, b, 2 * nr + 1)
    th = np.linspace(0.0, beta, 2 * nt + 1)
    X = np.array([[x * math.cos(t), x * math.sin(t)] for x in r for t in th])
    no = lambda i, j: i * (2 * nt + 1) + j                   # noqa: E731
    T = []
    for i in range(nr):
        for j in range(nt):
            p, q = 2 * i, 2 * j
            T.append([no(p, q), no(p + 2, q), no(p + 2, q + 2),
                      no(p + 1, q), no(p + 2, q + 1), no(p + 1, q + 1)])
            T.append([no(p, q), no(p + 2, q + 2), no(p, q + 2),
                      no(p + 1, q + 1), no(p + 1, q + 2), no(p, q + 1)])
    T = np.array(T)
    ic = np.array([[no(0, 2 * j), no(0, 2 * j + 2), no(0, 2 * j + 1)]
                   for j in range(nt)])
    alt = [no(i, 0) for i in range(2 * nr + 1)]
    ust = [no(i, 2 * nt) for i in range(2 * nr + 1)]
    return SectionModel(X, T, {'IC': ic}, {'S': mat}, np.array(['S'] * len(T)),
                        mirrors=[(ust, (-math.sin(beta), math.cos(beta)))],
                        fixed=[(alt, 1)], plane_strain=plane_strain)


def hill_basinc(a, b, c):
    """Hill (1950), von Mises'e uyarlanmış Y' = 2σ_y/√3, düzlem birim uzama:
    p(c) = (Y'/2)·[2·ln(c/a) + 1 − c²/b²]."""
    return SY / math.sqrt(3) * (2 * math.log(c / a) + 1 - c * c / b / b)


def test_hill_plastik_cephe():
    """K2: verilen basınçta plastik cephe yarıçapı ≤ %1. Kapalı çözüm
    sıkıştırılamaz/Tresca-uyarlamalıdır; ν = 0,499'a yakın ν ile kıyaslanır."""
    a, b, c = 0.03, 0.06, 0.042
    mat = ElastoPlasticTable('S', E, 0.49, 0.0, SY, 0.0, 0.0)
    m = silindir(a, b, 60, 2, math.radians(5), mat)
    p = hill_basinc(a, b, c)
    r = solve_path(m, [LoadPoint(f'p{k}', 293.15, {'IC': p * k / 8})
                       for k in range(1, 9)],
                   LoadPoint('bos', 293.15))
    rg = np.hypot(m.xg[..., 0], m.xg[..., 1])
    pl = r.p[-1] > 1e-12
    cephe = 0.5 * (rg[pl].max() + rg[~pl].min())
    assert abs(cephe / c - 1) < 0.01
    # İç yüzde radyal gerilme uygulanan basınç
    assert r.info['bisections'] == 0
    # Yarıçap boyunca çevresel gerilme: plastik bölgede Y'(1 + ln r/c) − ...
    i = np.argmin(np.abs(rg - 0.036))
    x, y = m.xg.reshape(-1, 2)[i]
    s = r.sig[-1].reshape(-1, 6)[i]
    R = math.hypot(x, y)
    sth = (s[0] * y * y + s[1] * x * x - 2 * s[3] * x * y) / R**2
    Yp = 2 * SY / math.sqrt(3)
    bek = Yp * (0.5 + 0.5 * c * c / b / b - math.log(c / R))
    assert abs(sth / bek - 1) < 0.01


def test_newton_ikinci_derece_yakinsar():
    """K3: tutarlı teğet → son adımda kalıntı düşüşü ≤ 1e-2."""
    mat = malzeme(5e9, 200.0)
    m = silindir(0.03, 0.06, 20, 2, math.radians(5), mat, plane_strain=False)
    r = solve_path(m, [LoadPoint('p', 293.15, {'IC': hill_basinc(
        0.03, 0.06, 0.045)})], LoadPoint('bos', 293.15))
    h = r.info['histories'][-1]
    assert r.p.max() > 1e-4
    assert h[-1] / h[-2] < 1e-2


def test_serbest_genlesme_gerilmesiz():
    """Düzgün sıcaklıkta serbest kesit gerilmesizdir; e₀ = ε_ısıl."""
    mat = malzeme(eth=((293.15, 0.0), (793.15, 0.009)))
    m = silindir(0.03, 0.06, 4, 2, math.radians(5), mat, plane_strain=False)
    r = solve_path(m, [LoadPoint('sicak', 793.15)], LoadPoint('soguk', 293.15))
    assert np.abs(r.sig[-1]).max() < 1e-6 * SY
    assert abs(r.e0[-1] / 0.009 - 1) < 1e-10


def test_gecersiz_malzeme_reddedilir():
    with pytest.raises(PlasticityError):
        ElastoPlasticTable('x', E, 0.5, 0.0, SY, 0.0)
    with pytest.raises(PlasticityError):
        ElastoPlasticTable('x', E, 0.3, 0.0, -1.0, 0.0)
    with pytest.raises(PlasticityError):
        ElastoPlasticTable('x', [(500, E), (300, E)], 0.3, 0.0, SY, 0.0)
