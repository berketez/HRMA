# tests/cfd_native — GERÇEK KİMYALI YANMA: ön koşullama (W1–W3), karşı akışlı alev (A1, A2)
"""Ölçütler: ``native/cfd/tools/yanma/YANMA_GERCEK_KABUL.md``.

W sınamaları tek gazlıdır (tepkimesiz). A1'in uzun koşusu burada YAPILMAZ:
``gercek_alev.py``'nin kayıtlı alanı bugünkü kodla sürdürülür (sabit nokta mı?)
ve Cantera'yla yeniden kıyaslanır; kayıt Cantera'dan başlatılmamıştır.
"""

from __future__ import annotations

import re
import subprocess
import sys

import numpy as np
import pytest

from tests.cfd_native import KOK, METIN, calistir_ortami, derle
from tests.cfd_native.test_euler_ortak import EKLENTI_DEGISKENI, YAPI_DEGISKENI, eklenti_yolu
from tests.cfd_native.test_rx_ortak import PERIYODIK, cozucu, durum, duzlemsel_ag, gaz

YANMA = KOK / 'native' / 'cfd' / 'tools' / 'yanma'
sys.path.insert(0, str(YANMA))

GAZ = gaz([28.0], [1.4])
T0, P0 = 300.0, 1.0e5


def kanal(ni=40, nj=12):
    """Ortası %20 daralan düzlemsel kanal (yarısı), kayma duvarı."""
    z = np.linspace(0, 4, ni + 1)
    h = 1 - 0.2 * np.exp(-((z - 2) / 0.5) ** 2)
    return duzlemsel_ag(np.repeat(z[:, None], nj + 1, 1), h[:, None] * np.linspace(0, 1, nj + 1)[None, :])


def kanal_kosusu(mach, adim, cfl=1.0, tol=1e-8, akis='ausm_up', **ek):
    ag = kanal()
    R = GAZ['R'][0]
    u, rho = mach * np.sqrt(1.4 * R * T0), P0 / (R * T0)
    ayar = dict(u_ref=u, limiter='van_albada') if akis == 'ausm_up' else dict(low_mach_fix=True)
    c = cozucu(ag, gas=GAZ, flux_form=akis, shock_sensor=False, **ayar,
               inlet=dict(kind='mass_flux', G=np.full(ag.nj, rho * u), T=np.full(ag.nj, T0), Y=np.ones((ag.nj, 1))),
               outlet=dict(kind='pressure', pb=P0), wall=dict(kind='slip'))
    U, Y = durum(c, ag, P0, T0, u, 0.0, [1.0])
    d = c.steady(U, Y, adim, cfl=cfl, chemistry=False, tol=tol, rho_scale=rho * u / 4,
                 energy_scale=rho * u * 3.5 * R * T0 / 4, **ek)
    r = np.maximum(d['rho_residual'], d['energy_residual'])
    ilk = lambda q: int(np.argmax(r < q)) if (r < q).any() else None
    return c.primitives(d['U'], d['rhoY']), d, ilk, u


def test_w1_on_kosullama_kararli_cozumu_degistirmez():
    a, da, _, u = kanal_kosusu(0.1, 20000, precondition=True)
    b, db, _, _ = kanal_kosusu(0.1, 60000, cfl=0.6, precondition=False)
    assert da['converged'] and db['converged']
    assert np.abs(a['uz'] - b['uz']).max() / u <= 1e-6
    assert np.abs(a['T'] - b['T']).max() / T0 <= 1e-6
    assert np.abs(a['p'] - b['p']).max() / P0 <= 1e-6


def test_w2_mach_001_adim_sayisi():
    """Aynı kalıntıya (1e-2) en az 5 kat az adım; ön koşullu koşu 1e-8'e de iner."""
    _, da, ilk_a, _ = kanal_kosusu(0.01, 20000, precondition=True)
    _, _, ilk_b, _ = kanal_kosusu(0.01, 20000, cfl=0.6, precondition=False)
    assert da['converged']
    n = ilk_b(1e-2)
    assert ilk_a(1e-2) * 5 <= (20000 if n is None else n), (ilk_a(1e-2), n)
    # Adım sayısı Mach'tan bağımsız: ön koşullamanın tanımı.
    _, dc, _, _ = kanal_kosusu(0.1, 20000, precondition=True)
    assert 0.6 <= da['steps'] / dc['steps'] <= 1.6, (da['steps'], dc['steps'])


def test_toplam_entalpi_kararli_akista_sabit():
    """Sürtünmesiz, ısısız kararlı akış: h + ½u² girişinkidir (Mach 0,3).

    Yüzde ρ, p, u ayrı kurulduğundan eşitlik ayrıklaştırma hatası kadar bozulur
    (ölçülen en çok 1,2e-3, eğri duvar hücresinde); kinetik enerji unutulursa
    sapma ½Δu²/(c_p T) ≥ 1e-2 olur.
    """
    w, d, _, _ = kanal_kosusu(0.3, 30000, precondition=True, tol=1e-9)
    assert d['converged']
    cp = GAZ['cp'][0]
    H = cp * w['T'] + 0.5 * (w['uz'] ** 2 + w['ur'] ** 2)
    giris = d['flux_in'][3] / d['flux_in'][0] + cp * 298.15 - GAZ['hf'][0]
    assert np.ptp(0.5 * w['uz'] ** 2) / (cp * T0) >= 1e-2          # sınama duyarlı
    assert np.abs(H / giris - 1).max() <= 3e-3, (H.min(), H.max(), giris)


@pytest.mark.parametrize('u, v', [(30.0, 0.0), (30.0, 12.0), (900.0, -40.0)])
def test_w3_duzgun_akis_kesin(u, v):
    """Eğri ağda düzgün akış (sesaltı ve sesüstü), iki tür: kalıntı sıfır.

    MUSCL şablonu iki hücre uzanır: duvara iki sıradan yakın hücreler eğri duvarı
    görür (akış orada düzgün değildir), dışarıda bırakılır.
    """
    g = gaz([28.0, 4.0], [1.4, 5.0 / 3.0], hf=[0.0, 1.0e6])
    ag = kanal(12, 6)
    c = cozucu(ag, gas=g, flux_form='ausm_up', u_ref=30.0, limiter='van_albada', **PERIYODIK)
    U, Y = durum(c, ag, P0, T0, u, v, [0.3, 0.7])
    d = c.residual(U, Y)
    rho, a = U[0, 0, 0], 700.0
    olcek = np.array([rho * a, rho * a ** 2, rho * a ** 2, rho * a ** 3])
    ic = (slice(2, -2), slice(2, -2))
    assert np.abs(d['dU'][ic] / olcek).max() <= 1e-12
    assert np.abs(d['drhoY'][ic]).max() / (rho * a) <= 1e-12


# --- A1, A2: kayıtlı karşı akışlı alev -------------------------------------------

def test_a1_a2_karsi_akisli_alev_cantera():
    import gercek_alev as ga
    import gercek_ortak as go
    kayit = np.load(YANMA / 'cikti' / 'gercek_alev_60_alan.npz')
    ag, c = ga.kur(60)
    assert np.allclose(ag.Z, kayit['Z'], atol=0, rtol=1e-12)
    U, RY = np.ascontiguousarray(kayit['U']), np.ascontiguousarray(kayit['RY'])
    d = c.steady(U, RY, 300, cfl=0.8, precondition=False, jacobian_interval=5, step_offset=1000, **ga.olcek())
    w = c.primitives(d['U'], d['rhoY'])
    s = ga.kiyas(ag, w, ga.cantera_cozumu())
    assert max(d['rho_residual'][-1], d['species_residual'][-1]) <= 1e-3      # hâlâ kararlı
    assert abs(s['T_hata']) <= 0.02, s
    for tur, k in s['turler'].items():
        assert abs(k['hata']) <= 0.05, (tur, k)
    assert abs(s['z_tepe_mm'] - s['z_tepe_cantera_mm']) <= s['hucre_mm'] + 0.02 * 1e3 * ga.L
    kutle, oge = ga.oge_dengesi(d)
    assert abs(kutle) <= 1e-3 and max(abs(v) for v in oge.values()) <= 1e-3, (kutle, oge)
    # Kararlı alanda sıfırlanan negatif Y yuvarlama ölçeğinde kalır.
    assert d['limited_cells'] == 0 and d['lowest_y'] >= -1e-8
    assert go.mekanizma(ga.MEK)[0].num_species == 17


@pytest.mark.parametrize('yapi, ifade, en_az', [
    ('debug', '(w3 or a1) and not alt_surec', 4),
    ('fast', '(w1 or w3 or a1) and not alt_surec', 5),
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
