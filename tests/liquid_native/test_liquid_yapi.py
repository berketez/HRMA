# -*- coding: utf-8 -*-
"""Yapılandırmalar (ASan/UBSan/tuzak), girdi reddi, ref ⟷ fast, ürün yalıtımı."""

import subprocess
import sys

import pytest

from tests.liquid_native import KOK, arac_yukle, olcum

MODUL = 'tests.liquid_native.test_liquid_yapi'
SU = {'rho_l': 998.2, 'rho_g': 1.204, 'mu_l': 1.002e-3, 'mu_g': 1.82e-5, 'sigma': 0.0728}
G = [[0.0, 0.0, -9.80665, 0.0]]


def _araclar():
    return arac_yukle('native_path').load(), arac_yukle('tank_geometry')


def _hepsi(x, y, z):
    import numpy as np
    return np.ones(np.broadcast(x, y, z).shape, dtype=bool)


def _eksenel_bosalma(m, tg):
    """Kubbeli tank + boru + debi + üst basınç açıklığı; gaz çıkışa ulaşır."""
    import numpy as np
    r, n = 0.05, 16
    dx = r / n
    govde = tg.domed_cylinder(r, 0.1, 0.025)
    y0 = 6 * dx
    g = tg.build(lambda x, y, z: govde(x, y - y0, z) | ((x < 4 * dx) & (y < y0 + 0.02)),
                 (r, 32 * dx, 1.0), (n, 32, 1), geometry='axisymmetric')
    rr = (np.arange(n) + 0.5) * dx
    g.add_opening(1, 0, 'flow', (rr < 4 * dx).astype(float)[None, None], [0.0, 1e-3],
                  [0.0, 0.05])
    g.add_opening(1, 1, 'pressure', np.ones((1, 1, n)), [0.0])
    return g, tg.make_solver(m, g, g.fill_level(y0 + 0.045), SU, G, {'dt_max': 1e-3})


def _uc_boyut(m, tg):
    """3B yarım silindir, halka perde, yüzey gerilimi, yanal uyarı."""
    import numpy as np
    r, n = 0.05, 8
    dx = r / n
    g = tg.build(lambda x, y, z: tg.domed_cylinder(r, 0.1, 0.0)(x - r, y, z),
                 (2 * r, 0.1, r), (2 * n, 16, n), depth=2.0)
    nz, ny, nx = g.shape
    x, _, z = g.centers
    halka = np.hypot(x[None] - r, z[:, None]) > 0.75 * r
    maske = np.zeros((nz, ny + 1, nx), bool)
    maske[:, 8] = halka
    tg.close_faces(g, 1, maske)
    t = np.linspace(0, 0.2, 41)
    a = np.stack([t, 3 * np.sin(20 * t), -9.8 + 0 * t, 0 * t], 1)
    return g, tg.make_solver(m, g, g.fill_level(0.065), SU, a, {'dt_max': 2e-3})


def olc_eksenel_bosalma():
    import numpy as np
    m, tg = _araclar()
    g, s = _eksenel_bosalma(m, tg)
    s.advance(0.45)
    h, o = s.history(), s.openings_out
    v0 = float((g.fill_level(6 * 0.05 / 16 + 0.045) * g.cm).sum()) * g.volume() / g.cm.sum()
    cikan = sum(x[0] for x in o)
    return {'gaz': float(h['gas_out'][-1]), 'denge': abs(v0 - h['liquid_volume'][-1] - cikan) / v0,
            'toplam': abs(sum(o[0]) + sum(o[1])) / sum(o[0]),
            'c': float(np.abs(s.c).max()), 'cmin': float(s.c.min()),
            'v': float(h['liquid_volume'][-1]), 'cg': float(h['cg_y'][-1])}


def olc_uc_boyut():
    m, tg = _araclar()
    g, s = _uc_boyut(m, tg)
    s.advance(0.2)
    h = s.history()
    return {'kayma': float(abs(h['liquid_volume'][-1] / h['liquid_volume'][0] - 1)),
            'cmax': float(s.c.max()), 'cmin': float(s.c.min()),
            'fx': float(h['force_x'][-1]), 'cg': float(h['cg_x'][-1]),
            'fz_kesim': float(abs(h['momentum_z'][-1]))}


def olc_ullage_basinci():
    """Üstte 50,5 → 31,6 bar düşen ullage basıncı (N₂O koşusunun uçları):
    alan her an p_ullage + hidrostatik, sıvı yerinden oynamaz."""
    import numpy as np
    m, tg = _araclar()
    g = tg.build(_hepsi, (0.1, 0.2, 1.0), (8, 16, 1))
    g.add_opening(1, 1, 'pressure', np.ones((1, 1, 8)), [5.05e6, 3.16e6], [0.0, 0.2])
    s = tg.make_solver(m, g, g.fill_level(0.1), SU, G, {'dt_max': 5e-3})
    s.advance(0.1)
    p = s.p[0]
    dy = 0.2 / 16
    beklenen = (5.05e6 + 3.16e6) / 2 + 9.80665 * (
        998.2 * (0.1 - dy / 2) + 1.204 * 0.1)
    return {'taban': float(p[0].max() - p[0].min()), 'hata': float(p[0, 0] - beklenen),
            'hiz': float(s.history()['speed_max'].max()),
            'kuvvet': float(s.history()['force_y'][-1])}


def olc_poiseuille():
    """Yapışan duvar (no_slip) + laminer viskozite: düzlem ve boru Poiseuille,
    u_ort = g H²/(12 ν) ve g R²/(8 ν)."""
    import numpy as np
    m, tg = _araclar()
    su = {'rho_l': 1000.0, 'rho_g': 1000.0, 'mu_l': 0.1, 'mu_g': 0.1, 'sigma': 0.0}
    out = {}
    for ad, geo, ref in (('duzlem', 'cartesian', 0.1 * 0.01 ** 2 / (12 * 1e-4)),
                         ('boru', 'axisymmetric', 0.1 * 0.01 ** 2 / (8 * 1e-4))):
        n = 16
        g = tg.build(_hepsi, (0.01, 0.005, 1.0), (n, 8, 1), geometry=geo)
        for yan in (0, 1):
            g.add_opening(1, yan, 'pressure', np.ones((1, 1, n)), [0.0], c_in=1.0)
        s = tg.make_solver(m, g, np.ones(g.shape), su, [[0, 0, -0.1, 0]],
                           {'dt_max': 1e-2, 'no_slip': True})
        s.advance(4.0)
        v = -s.velocity(1)[0, 4]
        w = (np.arange(n) + 0.5) if geo == 'axisymmetric' else np.ones(n)
        out[ad] = float((v * w).sum() / w.sum() / ref - 1)
    return out


def olc_kuvvet_moment():
    """Tam dolu, durgun tank, eğik ivme: F = m g, M = r_km × F."""
    import numpy as np
    m, tg = _araclar()
    r, n = 0.05, 12
    ic = tg.domed_cylinder(r, 0.1, 0.025)
    sekiller = {
        'kutu': tg.build(_hepsi, (0.1, 0.1, 0.05), (8, 8, 4)),
        'kubbeli': tg.build(lambda x, y, z: ic(x - r, y, z - r), (2 * r, 0.1, 2 * r),
                            (2 * n, 2 * n, 2 * n))}
    out = {}
    ivme = np.array([3.0, -9.8, 1.5])
    for ad, g in sekiller.items():
        s = tg.make_solver(m, g, np.ones(g.shape), SU, [[0, *ivme]], {'dt_max': 1e-3})
        s.advance(2e-3)
        h = s.history()
        f = np.array([h['force_' + e][-1] for e in 'xyz'])
        mo = np.array([h['moment_' + e][-1] for e in 'xyz'])
        km = np.array([h['cg_' + e][-1] for e in 'xyz'])
        fr = h['mass'][-1] * ivme
        mr = np.cross(km, fr)
        out[ad] = [float(np.abs(f - fr).max() / np.abs(fr).max()),
                   float(np.abs(mo - mr).max() / np.abs(mr).max()),
                   float(h['speed_max'][-1])]
    return out


def olc_tam_yarim():
    """Tam silindir ⟷ yarım (z = 0 simetri): kuvvet, moment, ağırlık merkezi."""
    import numpy as np
    m, tg = _araclar()
    r, n = 0.05, 8
    dx = r / n
    ic = tg.domed_cylinder(r, 0.1, 0.0)
    t = np.linspace(0, 0.3, 61)
    a = np.stack([t, 3 * np.sin(20 * t), -9.8 + 0 * t, 0 * t], 1)
    out = []
    for tam in (False, True):
        zk = r if tam else 0.0
        g = tg.build(lambda x, y, z: ic(x - r, y, z - zk), (2 * r, 0.1, (2 if tam else 1) * r),
                     (2 * n, 16, (2 if tam else 1) * n), depth=1.0 if tam else 2.0)
        s = tg.make_solver(m, g, g.fill_level(0.065), dict(SU, sigma=0.0), a,
                           {'dt_max': 2e-3, 'div_tol': 1e-10})
        s.advance(0.3)
        h = s.history()
        out.append([float(np.abs(h['force_x']).max()), float(h['force_x'][-1]),
                    float(np.abs(h['moment_z']).max()), float(h['cg_x'][-1]),
                    float(h['liquid_volume'][-1])])
    return {'yarim': out[0], 'tam': out[1], 'dx': dx}


def olc_numpy_sagsalim():
    """Kayan nokta tuzağı çekirdek kapsamı dışına sızmaz."""
    import numpy as np
    m, tg = _araclar()
    _, s = _uc_boyut(m, tg)
    s.advance(0.01)
    with np.errstate(all='ignore'):
        return bool(np.isnan(np.float64(0.0) / np.float64(0.0)))


def olc_girdi_reddi():
    import numpy as np
    m, tg = _araclar()

    def dene(**k):
        g = tg.build(_hepsi, (1.0, 1.0, 1.0), (8, 8, 1))
        c = g.fill_level(0.5)
        su, a, kontrol = dict(SU), [list(r) for r in G], {}
        if 'c' in k:
            c[0, 2, 2] = k['c']
        su.update(k.get('su', {}))
        if 'a' in k:
            a = k['a']
        if k.get('acik'):
            g.fm[1][0, 0, 3] = 1.0
        if k.get('kati'):
            g.cm[0, 3, 3] = 0.0
        if k.get('fazla'):
            su['renk'] = 1.0
        if k.get('eksik'):
            del su['sigma']
        kontrol.update(k.get('kontrol', {}))
        try:
            m.LiquidSolver(spacing=g.spacing, cm=g.cm[:, :, :k.get('kes')], fm=g.fm, c0=c,
                           fluids=su, accel=np.array(a, float), controls=kontrol)
        except (ValueError, RuntimeError) as e:
            return type(e).__name__ + ': ' + str(e)
        return 'KABUL'
    return {
        'temiz': dene(),
        'nan': dene(c=float('nan')), 'kesir_disi': dene(c=1.2),
        'yogunluk': dene(su={'rho_l': 1.0, 'rho_g': 2.0}), 'eksi': dene(su={'mu_l': -1.0}),
        'acik_sinir': dene(acik=True), 'kati_yani': dene(kati=True),
        'fazla_alan': dene(fazla=True), 'eksik_alan': dene(eksik=True),
        'ivme_nan': dene(a=[[0, 0, float('nan'), 0]]),
        'ivme_sirasiz': dene(a=[[1, 0, 0, 0], [0, 0, 0, 0]]),
        'boyut': dene(kes=7), 'cfl': dene(kontrol={'cfl': 2.0})}


@pytest.mark.parametrize('cfg', ['debug', 'ref', 'fast'])
def test_eksenel_bosalma_dengesi(cfg):
    s = olcum(cfg, MODUL, 'olc_eksenel_bosalma')
    assert s['gaz'] > 0.0                          # gaz çıkışa ulaştı
    assert s['denge'] <= 1e-6 and s['toplam'] <= 1e-6
    assert 0.0 <= s['cmin'] and s['c'] <= 1.0


@pytest.mark.parametrize('cfg', ['debug', 'ref', 'fast'])
def test_uc_boyut_perdeli_calkanti(cfg):
    s = olcum(cfg, MODUL, 'olc_uc_boyut')
    assert s['kayma'] <= 1e-6
    assert 0.0 <= s['cmin'] and s['cmax'] <= 1.0


@pytest.mark.parametrize('cfg', ['debug', 'ref'])
def test_ullage_basinci_alana_eklenir(cfg):
    s = olcum(cfg, MODUL, 'olc_ullage_basinci')
    assert abs(s['hata']) <= 1.0 and s['taban'] <= 1.0   # Pa; ullage 4,1 MPa
    assert s['hiz'] <= 1e-4


def test_yapisan_duvar_poiseuille():
    s = olcum('ref', MODUL, 'olc_poiseuille')
    assert abs(s['duzlem']) <= 0.02 and abs(s['boru']) <= 0.02, s


def test_durgun_dolu_tankta_kuvvet_ve_moment():
    s = olcum('ref', MODUL, 'olc_kuvvet_moment')
    assert s['kutu'][0] <= 1e-6 and s['kutu'][1] <= 1e-6, s
    assert s['kubbeli'][0] <= 0.02 and s['kubbeli'][1] <= 0.02, s
    assert max(s['kutu'][2], s['kubbeli'][2]) <= 1e-6


def test_yarim_model_tam_tanka_esit():
    s = olcum('ref', MODUL, 'olc_tam_yarim')
    assert s['yarim'] == pytest.approx(s['tam'], rel=1e-3)


def test_debug_ref_bit_yakin():
    """debug (sanitizer, FMA kapalı) ⟷ ref (FMA kapalı): aynı aritmetik."""
    for ad, alanlar in (('olc_uc_boyut', ('fx', 'cg')), ('olc_eksenel_bosalma', ('v', 'cg'))):
        a, b = (olcum(c, MODUL, ad) for c in ('debug', 'ref'))
        for k in alanlar:
            assert a[k] == pytest.approx(b[k], rel=1e-9), (ad, k)


@pytest.mark.parametrize('cfg', ['debug', 'ref'])
def test_tuzak_sizmaz(cfg):
    assert olcum(cfg, MODUL, 'olc_numpy_sagsalim') is True


@pytest.mark.parametrize('ad, parca', [
    ('nan', 'hacim kesri'), ('kesir_disi', 'hacim kesri'), ('yogunluk', 'yoğunluk'),
    ('eksi', 'viskozite'), ('acik_sinir', 'açıklık tanımı olmayan'),
    ('kati_yani', 'akışkan yok'), ('fazla_alan', 'renk'), ('eksik_alan', 'sigma'),
    ('ivme_nan', 'sonlu'), ('ivme_sirasiz', 'artan'), ('boyut', 'boyutu'), ('cfl', 'cfl')])
def test_girdi_reddi(ad, parca):
    s = olcum('ref', MODUL, 'olc_girdi_reddi')
    assert s['temiz'] == 'KABUL'
    assert s[ad] != 'KABUL' and parca in s[ad], s[ad]


def test_iskelet_native_cfd_ile_ayni():
    """Kopya altyapı başlıkları ve derleme sürümleri native/cfd'den ayrışmaz."""
    cfd, sivi = KOK / 'native' / 'cfd', KOK / 'native' / 'liquid'
    for ad in ('fpe.hpp', 'registry.hpp', 'span_checked.hpp'):
        assert (cfd / 'src' / ad).read_bytes() == (sivi / 'src' / ad).read_bytes(), ad

    def surumler(kok):
        satir = (kok / 'requirements-build.txt').read_text(encoding='utf-8').splitlines()
        return [x for x in satir if x and not x.startswith('#')]
    assert surumler(cfd) == surumler(sivi) != []


def test_urun_yalitimi():
    """Ürün eklentiyi yalnız içe aktarma kapısından yükler: ad başka yerde geçmez."""
    s = subprocess.run(['git', 'grep', '-l', 'hrma_liquid_native', '--', 'hrma', 'desktop'],
                       cwd=str(KOK), capture_output=True, text=True)
    assert s.stdout.split() == ['hrma/cfd_native/__init__.py'], s.stdout
    s = subprocess.run([sys.executable, '-c',
                        'import sys, hrma.analysis.slosh_analysis; '
                        'print("hrma_liquid_native" in sys.modules)'],
                       cwd=str(KOK), capture_output=True, text=True)
    assert s.stdout.strip().endswith('False'), s.stderr[-500:]
