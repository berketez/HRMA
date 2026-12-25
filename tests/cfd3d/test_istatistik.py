# -*- coding: utf-8 -*-
"""3.1.0 CFD 3B · zamana bağlı akış istatistikleri (``hrma.cfd3d.stats``).

ÖLÇÜTLER Z9–Z11: ``docs/scofield/raw/OH/V310/cfd3b-zaman/KABUL.md`` (koşumdan önce
yazıldı). Sentetik sinyaller bilinen cevaplı sınama girdisidir, akış verisi değildir.
"""

from __future__ import annotations

import pathlib
import subprocess

import numpy as np
import pytest

from hrma.cfd3d import nozzle_mesh as nm
from hrma.cfd3d import stats as st

KOK = pathlib.Path(__file__).resolve().parents[2]
OLCUT = 'data/cfd3d_referans/a5/olcut_a5.json'
YUZDE = 0.01


@pytest.fixture(scope='module')
def olcut_yolu(tmp_path_factory):
    """Kilitli dosya ağaçtaysa oradan; yoksa git geçmişindeki kilit commit'inden."""
    if (KOK / OLCUT).exists():
        return KOK / OLCUT
    g = subprocess.run(['git', 'show', f'96ce1d450:{OLCUT}'], capture_output=True, cwd=KOK)
    if g.returncode != 0:
        pytest.skip('kanıt yok: kilitli olcut_a5.json bu ağaçta ve git geçmişinde bulunmuyor')
    p = tmp_path_factory.mktemp('a5') / 'olcut_a5.json'
    p.write_bytes(g.stdout)
    return p


# --- Z10: St tanımı kilitli dosyadan -----------------------------------------------

M20 = dict(npr=30.35, T0=300.0, gamma=1.4, design_mach=5.58, exit_diameter=2 * 0.11743)


def test_strouhal_kilitli_tanim(olcut_yolu, tmp_path):
    c = st.load_criteria(olcut_yolu)
    s = st.jet_scales(c, **M20)
    y = c['tanimlar']['strouhal']['yeniden_uretim']
    assert round(float(st.strouhal(316.0, s)), 4) == y['St_316Hz']['deger'] == 0.0375
    assert round(float(st.strouhal(1000.0, s)), 4) == y['St_1000Hz']['deger'] == 0.1187
    # Boğaz çapı / çıkış hızıyla kurulan yanlış tanımın oranı da kilitte yazılı.
    h = 0.2 * 5.58 ** 2
    ue = np.sqrt(1.4 * s['gas_constant'] * 300.0) * 5.58 / np.sqrt(1 + h)
    yanlis = (2 * 0.019 / ue) / (s['D_j'] / s['U_j'])
    assert 1 / yanlis == pytest.approx(y['tanim_orani']['deger'], abs=1e-3)
    # Tek baytı değişmiş kilit reddedilir.
    b = tmp_path / 'bozuk.json'
    b.write_bytes(pathlib.Path(olcut_yolu).read_bytes().replace(b'"surum"', b'"surum "', 1)
                  + b' ')
    with pytest.raises(st.StatsError, match='criteria_digest_mismatch'):
        st.load_criteria(b)
    with pytest.raises(st.StatsError, match='criteria_missing'):
        st.load_criteria(tmp_path / 'yok.json')
    with pytest.raises(st.StatsError, match='bad_input'):
        st.jet_scales(c, **dict(M20, npr=0.9))


def test_pencere_hukmu(olcut_yolu):
    k4 = st.load_criteria(olcut_yolu)['olcutler']['K4']
    n = k4['N_donem']['deger']
    f = k4['vaka_degerleri']['martelli_2020_tic']['f_min']['deger']
    v = st.window_verdict(0.065, f, n)
    assert v['passed'] and v['required_s'] == pytest.approx(0.0633, abs=1e-4)
    assert not st.window_verdict(0.05, f, n)['passed']        # kilit: 15,8 dönem yetmez


# --- Z9: bilinen cevaplı sinyal -------------------------------------------------------

def test_tepe_ve_rms():
    dt, n = 1e-5, 100_000                                      # 1 s
    t = np.arange(n) * dt
    r = np.random.default_rng(7)
    f0, genlik, ort = 742.3, 1300.0, 1.0e5                     # frekans çözünürlüğe oturmaz
    x = ort + genlik * np.sin(2 * np.pi * f0 * t + 0.3) + r.normal(0, 130.0, n)
    m, s = st.mean_rms(x)
    assert abs(m / ort - 1) <= YUZDE
    assert abs(s / np.hypot(genlik / np.sqrt(2), 130.0) - 1) <= YUZDE
    w = st.welch(x, dt)
    assert w['segments'] == 12
    for gosterim in ('psd', 'premultiplied'):
        p = st.spectral_peak(w, display=gosterim)
        assert abs(p['frequency_hz'] / f0 - 1) <= YUZDE and not p['at_band_edge']
        assert p['uncertainty_hz'] == pytest.approx(0.5 * w['resolution'])
    # Parseval: spektrumun integrali varyanstır.
    assert abs(np.sqrt(np.sum(w['psd']) * w['resolution']) / s - 1) <= YUZDE
    assert st.spectral_peak(w, band=(2000.0, 4000.0))['frequency_hz'] > 1990.0


def test_welch_guven_araligi_kapsamasi():
    """Beyaz gürültünün bilinen yoğunluğu %95 aralığa kaç kez düşüyor (Z9b)."""
    r = np.random.default_rng(11)
    dt, sigma, icinde, toplam = 1e-3, 2.0, 0, 0
    gercek = 2 * sigma ** 2 * dt
    for _ in range(400):
        w = st.welch(r.normal(0, sigma, 4096), dt)
        k = slice(4, -4, 5)
        icinde += int(np.sum((w['lower'][k] <= gercek) & (gercek <= w['upper'][k])))
        toplam += len(w['psd'][k])
    oran = icinde / toplam
    print(f'BİLGİ kapsama {oran:.4f}, serbestlik {w["dof"]:.2f}, sinama {toplam}')
    assert 0.90 <= oran <= 0.98
    assert w['dof'] < 24                                       # örtüşme bedava değil: 2K = 24


def test_gecis_sonu():
    r = np.random.default_rng(3)
    x = 5.0 * np.exp(-np.arange(4000) / 120.0) + r.normal(0, 0.3, 4000)
    d = st.transient_end(x)
    assert 240 <= d <= 900
    assert abs(x[d:].mean()) < 0.03
    assert st.transient_end(np.linspace(0, 1, 400)) is None    # durağanlaşmadı


# --- Z9 (kipler), Z11 (kuvvet) ---------------------------------------------------------

@pytest.fixture(scope='module')
def koni():
    x = np.linspace(0.0, 0.2, 41)
    m = nm.duct_mesh(x, 0.03 + 0.2 * x, n_core=12)
    return m, st.WallMap(m, [q for q, p in enumerate(m['patches']) if p['kind'] == 'slip_wall'])


def test_cevresel_kipler_ve_yan_kuvvet(koni):
    m, w = koni
    assert w.shape == (40, 48)
    n, dt, f0 = 6000, 1e-5, 900.0
    t = np.arange(n) * dt
    gen = np.array([400.0, 300.0, 200.0, 100.0, 50.0])
    faz = np.array([0.2, 0.7, -0.4, 1.1, 2.0])
    # m = 1 dönen: p = A cos(θ − ωt − φ); ötekiler duran.
    th, om = w.theta, 2 * np.pi * f0
    p = np.zeros((n, 48)) + 1e5
    for k in range(5):
        p += gen[k] * (np.cos(th[None] - om * t[:, None] - faz[1]) if k == 1
                       else np.cos(k * th[None] - faz[k]) * np.cos(om * t[:, None]))
    M = w.modes(np.broadcast_to(p[:, None, :], (n, 40, 48)))
    kip = np.abs(M[0, 0]) * np.array([1, 2, 2, 2, 2])
    kip[0] -= 1e5 + gen[0] * (np.cos(faz[0]) - 1)
    assert np.max(np.abs(kip / gen - 1)) <= YUZDE
    # Dönüş yönü: p̂₁ ~ e^{−iωt} (artan θ yönünde dönen).
    assert np.mean(np.diff(np.unwrap(np.angle(M[:, 0, 1])))) == pytest.approx(-om * dt, rel=1e-6)
    pay = st.mode_shares(M)[0]
    e = np.array([(gen[0] * np.cos(faz[0])) ** 2 / 2, gen[1] ** 2 / 2, *(gen[2:] ** 2 / 4)])
    assert np.max(np.abs(pay / (e / e.sum()) - 1)) <= YUZDE
    # Kapalı biçim: F = πA∫r dx (cos, sin)(ωt + φ); koni r = 0,03 + 0,2x.
    F = w.side_force_from_mode(M[..., 1])
    tam = np.pi * gen[1] * 0.2 * 0.05
    aci = om * t + faz[1]
    assert np.max(np.hypot(F[:, 0] - tam * np.cos(aci), F[:, 1] - tam * np.sin(aci))) <= YUZDE * tam
    # Bütün alanın integraliyle aynı; eksenel kuvvet çıkış − giriş alanı.
    b = np.broadcast_to(p[0], (40, 48))
    assert np.allclose(w.force(b)[1:], F[0], atol=1e-9 * 1e5)
    assert w.force(np.ones((40, 48)))[0] == pytest.approx(-np.pi * (0.07 ** 2 - 0.03 ** 2), rel=YUZDE)
    # Tek noktanın RMS'i × alan yan yük değildir: m = 0 ağırlıklı alanda kuvvet sıfırdır.
    assert np.abs(w.force(1e5 + 400.0 * np.ones((40, 48)))[1:]).max() < 1e-8

    r = st.side_force_report(F, dt, start=0)
    assert r['status'] == 'ok' and r['warnings'][0]['code'] == 'unvalidated_quantity'
    assert abs(r['rms_total_n'] / tam - 1) <= YUZDE
    assert abs(r['peak']['frequency_hz'] / f0 - 1) <= YUZDE
    alan = np.sum(r['spectrum']['psd']) * r['spectrum']['resolution']
    assert abs(np.sqrt(alan) / tam - 1) <= YUZDE


def test_sektor_ve_eksik_duvar_ret(koni):
    m, _ = koni
    q = [i for i, p in enumerate(m['patches']) if p['kind'] == 'slip_wall']
    with pytest.raises(st.StatsError, match='wall_not_closed'):
        st.WallMap(m, q[:3])
    r = st.side_force_report(np.outer(np.linspace(0, 1, 400), [1.0, 0.0]), 1e-5)
    assert r['status'] == 'not_evaluated' and r['rms_n'] is None
    with pytest.raises(st.StatsError, match='not_finite'):
        st.mean_rms([1.0, np.nan, 2.0])
