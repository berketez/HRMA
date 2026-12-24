# tests/cfd_native — GERÇEK KİMYALI YANMA: bağlama (G1, G2), CJ hızı (C1), kararlı kip kimyası
"""``RxSolver`` (chem::Chemistry ile) sınamaları.

Ölçütler: ``native/cfd/tools/yanma/YANMA_GERCEK_KABUL.md`` (sonuçlardan önce
yazıldı). Başvuru Cantera'dır, AYNI mekanizma dosyasından.
"""

from __future__ import annotations

import re
import subprocess
import sys

import numpy as np
import pytest

from tests.cfd_native import KOK, METIN, calistir_ortami, derle
from tests.cfd_native.test_euler_ortak import (
    EKLENTI_DEGISKENI, YAPI_DEGISKENI, cekirdek, eklenti_yolu,
)
from tests.cfd_native.test_rx_ortak import KAPALI, PERIYODIK, tup

sys.path.insert(0, str(KOK / 'native' / 'cfd' / 'tools' / 'yanma'))
import gercek_cj  # noqa: E402
import gercek_ortak as go  # noqa: E402

H2 = 'h2o2_gri30'
CH4 = 'ch4o2_skeletal17'


def _oge(ad, rhoY):
    """Hücre başına öğe kütlesi (kg/m³)."""
    g = go.cantera_gaz(ad)
    A = np.array([[g.atomic_weight(e) * g.n_atoms(s, e) / g.molecular_weights[s]
                   for s in range(g.n_species)] for e in range(g.n_elements)])
    return rhoY @ A.T


# --- G1: hücre kimyası ------------------------------------------------------

def test_g1_kapali_kutuda_tutusma_siki_cozumle_ayni():
    k, _ = go.mekanizma(H2)
    ag = tup(4, 0.004)
    c = go.cozucu(ag, H2, **KAPALI)
    Y0 = go.kutle_kesri(H2, H2=2 * 2.016, O2=31.998)
    U, RY = go.durum(c, ag, 1.0e5, 1100.0, 0.0, 0.0, Y0)
    d = c.advance(U, RY, 100000, cfl=0.5, global_dt=True, t_end=2.0e-4)
    assert d['reached_t_end']
    w = c.primitives(d['U'], d['rhoY'])
    rho = U[0, 0, 0]
    e = U[0, 0, 3] / rho
    s = k.advance(rho, e, Y0.copy(), 1100.0, 2.0e-4)
    T = float(s[0])
    assert T > 2500.0
    assert np.abs(w['T'] / T - 1).max() <= 1e-3, (w['T'].ravel(), T)
    a, b = _oge(H2, RY).sum((0, 1)), _oge(H2, d['rhoY']).sum((0, 1))
    var = a > 0
    assert np.abs(b[var] / a[var] - 1).max() <= 1e-12


def test_ayni_girdi_ayni_sonuc():
    """Adım ipucu ve T(e) tahmini çağrılar arasında taşınmaz: sonuç geçmişe bağlı değil.

    Araya bilerek çok farklı sıcaklıkta bir çağrı girer (kök bulmanın son bitleri
    ilk tahmine bağlıdır; 22 Ara'da bu sınama ref'te kırmızıydı).
    """
    n = 48
    ag = tup(n, 0.001 * n)
    c = go.cozucu(ag, H2, **KAPALI)
    Y0 = go.kutle_kesri(H2, H2=2 * 2.016, O2=31.998)
    U, RY = go.durum(c, ag, 1.0e5, np.linspace(700, 2500, n)[:, None], 0.0, 0.0, Y0)
    V, Q = go.durum(c, ag, 1.0e5, np.linspace(3400, 300, n)[:, None], 0.0, 0.0, Y0)
    a = c.advance(U, RY, 10, cfl=0.5)
    r = c.residual(U, RY)
    c.primitives(V, Q)
    b = c.advance(U, RY, 10, cfl=0.5)
    c.primitives(V, Q)
    q = c.residual(U, RY)
    assert np.array_equal(a['U'], b['U']) and np.array_equal(a['rhoY'], b['rhoY'])
    assert np.array_equal(r['dU'], q['dU']) and np.array_equal(r['drhoY'], q['drhoY'])


# --- G2: fail-closed ---------------------------------------------------------

def test_g2_tasinimsiz_mekanizma_ve_aralik_disi():
    ag = tup(4, 0.004)
    with pytest.raises(ValueError, match='taşınım'):
        go.cozucu(ag, 'cea_chon_nasa9', viscous=True, **PERIYODIK)
    with pytest.raises(ValueError, match='rtol'):
        go.cozucu(ag, H2, rtol=0.0, **PERIYODIK)
    c = go.cozucu(ag, H2, **PERIYODIK)
    Y0 = go.kutle_kesri(H2, H2O=1.0)
    U, RY = go.durum(c, ag, 1.0e5, 1000.0, 0.0, 0.0, Y0)
    V = U.copy()
    V[2, 0, 3] += V[2, 0, 0] * 3.0e7            # T veri aralığının çok üstü
    with pytest.raises(cekirdek().RxNonPhysicalStateError, match='i=2'):
        c.advance(V, RY, 1)


def test_g2_kararli_kip_reddi():
    ag = tup(4, 0.004)
    Y0 = go.kutle_kesri(H2, H2O=1.0)
    for ayar, cagri, ileti in (
            (dict(flux_form='double_flux'), {}, 'korunumlu'),
            (dict(flux_form='conservative'), dict(precondition=True), 'ausm_up'),
            (dict(flux_form='ausm_up', u_ref=5.0), dict(jacobian_interval=0), 'jacobian'),
            (dict(flux_form='ausm_up', u_ref=5.0), dict(precond_factor=0.0), 'precond_factor')):
        c = go.cozucu(ag, H2, **ayar, **PERIYODIK)
        U, RY = go.durum(c, ag, 1.0e5, 1000.0, 1.0, 0.0, Y0)
        with pytest.raises(ValueError, match=ileti):
            c.steady(U, RY, 1, **cagri)
    for bozuk in (dict(flux_form='ausm_up'), dict(turbulence='sa'), dict(limiter='yok'),
                  dict(turbulence='mixing_length', viscous=True)):
        with pytest.raises(ValueError):
            go.cozucu(ag, H2, **bozuk, **PERIYODIK)


# --- Kararlı kip: nokta örtük kimya ------------------------------------------

@pytest.mark.parametrize('cfl', (0.8, 0.05))
def test_kararli_kip_duzgun_gaz_dengeye_gider(cfl):
    """Tutuşan düzgün karışımın sabit noktası, kendi (h, p, öğe) hâlinin dengesidir.

    Patlayan kimya kipinde (I − Δτ J) yanlış yöne giderdi: sezgi (factor_cell)
    olmadan T 1800 K'den 571 K'e DÜŞÜYORDU (22 Ara ölçümü).
    """
    ag = tup(4, 0.01)
    c = go.cozucu(ag, CH4, flux_form='ausm_up', u_ref=5.0, limiter='van_albada', **PERIYODIK)
    k, _ = go.mekanizma(CH4)
    Y0 = go.kutle_kesri(CH4, CH4=1.0, O2=4.0)
    U, RY = go.durum(c, ag, 1.0e5, 1800.0, 1.0, 0.0, Y0)
    d = c.steady(U, RY, 300, cfl=cfl, precondition=True)
    w = c.primitives(d['U'], d['rhoY'])
    T, Y = float(w['T'][0, 0]), np.ascontiguousarray(w['Y'][0, 0])
    g = go.cantera_gaz(CH4)
    g.TPY = 3000.0, float(w['p'][0, 0]), Y
    g.HP = k.enthalpy(T, Y), float(w['p'][0, 0])
    g.equilibrate('HP')
    assert T > 3100.0 and abs(T / g.T - 1) <= 1e-6, (T, g.T)
    # Sözde zamanda h ve öğe tam korunmaz (tek hücrede akış geri getirmez);
    # tutuşma sırasında sıfırlanan negatif Y öğe kaydırır. Ölçülen: öğe %1,3.
    h0 = k.enthalpy(1800.0, Y0)
    assert abs(k.enthalpy(T, Y) - h0) <= 0.06 * abs(k.enthalpy(3200.0, Y0) - h0)
    a, b = _oge(CH4, Y0), _oge(CH4, Y)
    assert np.abs(b[a > 0] / a[a > 0] - 1).max() <= 0.03, b / a
    assert d['explosive_cells'] == 0 and d['clipped_y'] == 0
    assert d['species_residual'][-1] <= 1e-9 * d['species_residual'].max()


# --- C1: Chapman–Jouguet hızı --------------------------------------------------

@pytest.mark.parametrize('bicim', ('double_flux', 'conservative'))
def test_c1_h2o2_patlama_hizi_cantera_cj(bicim):
    """Kısa alan (1200 hücre, tutuşma boyunda 4 hücre); uzun koşu gercek_cj.py'de."""
    s, _, _ = gercek_cj.patlama(bicim, n=1200, hucre=4.0)
    assert abs(s['hata']) <= 0.01, s
    assert 2800.0 < s['D_CJ_m_s'] < 2870.0


# --- debug / fast ------------------------------------------------------------

@pytest.mark.parametrize('yapi, ifade, en_az', [
    ('debug', '(g1 or g2 or ayni_girdi or duzgun_gaz) and not alt_surec', 6),
    ('fast', '(g1 or g2 or ayni_girdi or duzgun_gaz) and not alt_surec', 6),
])
def test_alt_surec_yapilari(yapi, ifade, en_az):
    bilgi = derle(yapi)
    ortam = calistir_ortami(bilgi)
    ortam.update({YAPI_DEGISKENI: yapi, EKLENTI_DEGISKENI: eklenti_yolu(bilgi),
                  'HRMA_CFD_DISABLE_NUMBA': '1', 'PYTHONPATH': str(KOK)})
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-k', ifade, __file__],
                       cwd=KOK, env=ortam, capture_output=True, timeout=600, **METIN)
    assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]
    assert 'skipped' not in r.stdout.splitlines()[-1], r.stdout[-2000:]
    assert int(re.search(r'(\d+) passed', r.stdout).group(1)) >= en_az, r.stdout[-2000:]
