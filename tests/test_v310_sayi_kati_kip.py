"""Karar K4: katı motorda birinci teğetsel kip (1T) gerçek boşluktan.

Bağımsız hesap: aşağıdaki ``bagimsiz_1t`` ürünün eşlemeli yüksek mertebeli
elemanını kullanmaz; fiziksel (x, r) düzleminde kendi kurduğu karesel üçgen
ağla aynı özdeğer problemini çözer.
"""
import json
import math
import os

import numpy as np
import pytest
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import eigsh

from hrma.engines.solid_rocket_engine import SolidRocketEngine
from hrma.stability import solid_cavity as sc

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KARAR_HZ = 4336.0          # KARARLAR.md K4 (örnek motor, KNDX BATES 75 mm)
YALITIMLI_HZ = 4646.0      # B29: aynı boşluk, arka yüz çizilen yalıtım
YALITIMLI_R_M = 0.039577   # B29 ölçümündeki arka gaz yarıçapı (39,577 mm)
ALFA_1T = 1.8411837813406593   # J'_1'in ilk kökü

# Yedi noktalı üçgen kuralı (derece 5; Radon 1948 / Dunavant 1985)
_S = math.sqrt(15.0)
_A, _B = (6 - _S) / 21, (6 + _S) / 21
_WA, _WB = (155 - _S) / 1200, (155 + _S) / 1200
_L = np.array([[1 / 3] * 3] + [[1 - 2 * _A, _A, _A], [_A, 1 - 2 * _A, _A],
              [_A, _A, 1 - 2 * _A], [1 - 2 * _B, _B, _B],
              [_B, 1 - 2 * _B, _B], [_B, _B, 1 - 2 * _B]])
_W = np.array([9 / 40, _WA, _WA, _WA, _WB, _WB, _WB])


def bagimsiz_1t(x, r, a, nx=240, nr=14):
    """m = 1 için en küçük özfrekans [Hz]; karesel (P2) üçgen elemanlar."""
    x, r = np.asarray(x, float), np.asarray(r, float)
    adim = (x[-1] - x[0]) / nx
    xs = np.concatenate([np.linspace(p, q, max(2, int(math.ceil(
        (q - p) / adim))) + 1)[:-1] for p, q in zip(x[:-1], x[1:])]
        + [x[-1:]])
    # P2: ara düğümler için iki kat sık düğüm ızgarası
    xi = np.interp(np.arange(2 * len(xs) - 1) / 2.0, np.arange(len(xs)), xs)
    ri = np.interp(xi, x, r)
    et = np.linspace(0.0, 1.0, 2 * nr + 1)
    N = len(et)
    X, R = np.repeat(xi[:, None], N, 1), ri[:, None] * et[None, :]
    # düz kenarlı eleman: ara düğüm köşelerin ortasında
    idx = np.arange(X.size).reshape(X.shape)
    i, j = np.meshgrid(np.arange(0, len(xi) - 2, 2), np.arange(0, N - 2, 2),
                       indexing='ij')
    i, j = i.ravel(), j.ravel()
    A, B, C, D = idx[i, j], idx[i + 2, j], idx[i + 2, j + 2], idx[i, j + 2]
    ab, bc, cd, da, ac = (idx[i + 1, j], idx[i + 2, j + 1], idx[i + 1, j + 2],
                          idx[i, j + 1], idx[i + 1, j + 1])
    T = np.vstack([np.column_stack([A, B, C, ab, bc, ac]),
                   np.column_stack([A, C, D, ac, cd, da])])
    px, pr = X.ravel(), R.ravel()
    x1, x2, x3 = (px[T[:, k]] for k in range(3))
    r1, r2, r3 = (pr[T[:, k]] for k in range(3))
    det = (x2 - x1) * (r3 - r1) - (x3 - x1) * (r2 - r1)
    assert np.all(det > 0)
    gx = np.stack([r2 - r3, r3 - r1, r1 - r2], 1) / det[:, None]
    gr = np.stack([x3 - x2, x1 - x3, x2 - x1], 1) / det[:, None]
    K = np.zeros((len(T), 6, 6))
    M = np.zeros_like(K)
    for w, (a1, a2, a3) in zip(_W, _L):
        n = np.array([a1 * (2 * a1 - 1), a2 * (2 * a2 - 1), a3 * (2 * a3 - 1),
                      4 * a1 * a2, 4 * a2 * a3, 4 * a3 * a1])
        d = np.array([[4 * a1 - 1, 0, 0], [0, 4 * a2 - 1, 0],
                      [0, 0, 4 * a3 - 1], [4 * a2, 4 * a1, 0],
                      [0, 4 * a3, 4 * a2], [4 * a3, 0, 4 * a1]])
        dx, dr = gx @ d.T, gr @ d.T
        rg = r1 * a1 + r2 * a2 + r3 * a3
        q = 0.5 * det * w
        K += (q * rg)[:, None, None] * (dx[:, :, None] * dx[:, None, :]
                                        + dr[:, :, None] * dr[:, None, :])
        K += (q / rg)[:, None, None] * np.outer(n, n)
        M += (q * rg)[:, None, None] * np.outer(n, n)
    s = np.repeat(T, 6, 1).ravel(), np.tile(T, (1, 6)).ravel()
    boy = (X.size, X.size)
    K = coo_matrix((K.ravel(), s), boy).tocsr()
    M = coo_matrix((M.ravel(), s), boy).tocsr()
    acik = np.setdiff1d(np.unique(T), idx[:, 0])         # eksende p = 0
    lam = eigsh(K[acik][:, acik], k=1, M=M[acik][:, acik], sigma=0.0,
                return_eigenvectors=False)[0]
    return a * math.sqrt(lam) / (2 * math.pi)


def ornek_hat():
    """Örnek motorun boşluğu, kayıtlı ölçülerden (yanıttan okunmadı)."""
    with open(os.path.join(KOK, 'tests', 'support',
                           'v310_kati_bosluk.json')) as f:
        return json.load(f)


def govde():
    with open(os.path.join(KOK, 'hrma', 'olcum', 'govdeler.json'),
              encoding='utf-8') as f:
        return json.load(f)['solid']


@pytest.fixture(scope='module')
def yanit():
    from hrma.app import app
    r = app.test_client().post('/calculate_solid', json=govde())
    assert r.status_code == 200
    return r.get_json()


# --- Yayımlanan sayı -------------------------------------------------------

def test_published_1t_is_the_decision_value(yanit):
    a = yanit['acoustic_modes']
    kip = a['first_tangential_mode']
    assert kip['status'] == 'computed'
    # B29: arka boşluk çizilen yalıtımın içidir (çıplak kasada KARAR_HZ).
    # Kip arka boşlukta oturur, frekansı f = α·a/(2πR) ile 1/R ölçeklenir:
    # arka yalıtım 2,923 → 3,029 mm olunca R 39,577 → 39,470 mm ve
    # 4646 · 39,577/39,470 = 4658,6 Hz. Çözüm ayrıca bağımsızdır (aşağıda).
    R = kip['cavity']['aft_gas_radius_m']
    assert 0.0390 < R < 0.0400
    assert kip['frequency_hz'] == pytest.approx(
        YALITIMLI_HZ * YALITIMLI_R_M / R, rel=1e-3)
    # silindir değeri yalnız adıyla durur
    assert kip['equivalent_cylinder_frequency_hz'] == pytest.approx(
        ALFA_1T * a['sound_speed_m_s']
        / (math.pi * a['equivalent_cavity']['diameter_m']), rel=1e-9)
    assert kip['equivalent_cylinder_frequency_hz'] > 1.5 * kip['frequency_hz']


def test_every_reader_sees_the_same_1t(yanit):
    a = yanit['acoustic_modes']
    f = a['first_tangential_mode']['frequency_hz']
    satir = [m for m in a['modes'] if m['label'] == '1T']
    assert [m['frequency_hz'] for m in satir] == [f]
    assert satir[0]['frequency_basis'] == 'cavity_contour'
    assert a['mode_pool']['lowest_transverse_mode']['frequency_hz'] == f
    yuksek = a['stability_report']['high_frequency']
    assert yuksek['lowest_transverse_mode']['frequency_hz'] == f
    assert '1T' in yuksek['modes_in_screech_band']
    fr = [m['frequency_hz'] for m in a['modes']]
    assert fr == sorted(fr)
    assert a['mode_pool']['returned_n_modes'] == len(fr)
    assert {m['frequency_basis'] for m in a['modes']
            if m['label'] not in ('1T', '1L')} == {'equivalent_cylinder'}


def test_other_modes_did_not_move(yanit):
    a = yanit['acoustic_modes']
    c, L = a['sound_speed_m_s'], a['equivalent_cavity']['length_m']
    boyuna = [m for m in a['modes'] if m['type'] == 'longitudinal']
    assert len(boyuna) == 10
    for m in boyuna:
        if m['label'] == '1L':      # B29: 1L gerçek boşluktan
            assert m['frequency_basis'] == 'cavity_contour'
            assert m['frequency_hz'] < 0.8 * c / (2 * L)
            continue
        assert m['frequency_hz'] == pytest.approx(
            m['indices']['longitudinal_q'] * c / (2 * L), rel=1e-12)


# --- Bağımsız hesap --------------------------------------------------------

def test_independent_solver_agrees(yanit):
    h = ornek_hat()
    f = bagimsiz_1t(h['x_m'], h['r_m'], h['sound_speed_m_s'])
    assert f == pytest.approx(KARAR_HZ, rel=1e-3)
    # Yayımlanan sayı, yayımlanan (yalıtımlı) hattın bağımsız çözümüdür.
    kip = yanit['acoustic_modes']['first_tangential_mode']
    x, r = np.array(kip['cavity']['contour_m']).T
    g = bagimsiz_1t(x, r, yanit['acoustic_modes']['sound_speed_m_s'])
    assert kip['frequency_hz'] == pytest.approx(g, rel=1e-3)


def test_independent_solver_closed_form():
    f = bagimsiz_1t([0, 0.3], [0.05, 0.05], 1000.0, nx=30, nr=10)
    assert f == pytest.approx(ALFA_1T * 1000 / (2 * math.pi * 0.05), rel=1e-5)


def test_straight_cylinder_limit():
    f = sc.first_tangential_mode(
        ([0.0, 0.2, 0.4], [0.04, 0.04, 0.04]), 900.0)['frequency_hz']
    assert f == pytest.approx(ALFA_1T * 900 / (2 * math.pi * 0.04), rel=1e-6)


def test_mode_identity_from_cylinder_to_cavity():
    """9 adım (ve yarısı): 1T sürekli iner, düğüm yapısı bozulmaz (başka kip değil)."""
    h = ornek_hat()
    x, r = np.array(h['x_m']), np.array(h['r_m'])
    d_es = h['equivalent_cylinder_radius_m']
    f = []
    for s in np.linspace(0.0, 1.0, 17):
        out = sc.first_tangential_mode((x, (1 - s) * d_es + s * r),
                                       h['sound_speed_m_s'])
        assert out['radial_nodes'] == 0
        f.append(out['frequency_hz'])
    assert f[0] == pytest.approx(h['equivalent_cylinder_1t_hz'], rel=1e-4)
    assert all(q < p for p, q in zip(f, f[1:]))
    # süreklilik: adım yarılanınca en büyük iniş de yaklaşık yarılanır
    # (kipler yer değiştirseydi sıçrama adımla küçülmezdi)
    kaba = max(p - q for p, q in zip(f[::2], f[2::2]))
    assert max(p - q for p, q in zip(f, f[1:])) < 0.65 * kaba


def test_mesh_is_converged():
    h = ornek_hat()
    kaba = sc.first_tangential_mode((h['x_m'], h['r_m']),
                                    h['sound_speed_m_s'])['frequency_hz']
    ince = sc.first_tangential_mode((h['x_m'], h['r_m']), h['sound_speed_m_s'],
                                    n_axial=20, n_radial=4)['frequency_hz']
    assert kaba == pytest.approx(ince, rel=1e-3)


# --- Boşluğun kuruluşu ve ret ----------------------------------------------

NOZUL = [[0.0, 0.05], [0.03, 0.02], [0.034, 0.018], [0.06, 0.03]]


def test_port_radius_from_propellant_volume():
    R, rp, L = 0.05, 0.02, 0.4
    V = math.pi * (R ** 2 - rp ** 2) * L
    assert sc.equivalent_port_radius(R, L, V) == pytest.approx(rp, rel=1e-12)
    assert sc.equivalent_port_radius(R, L, math.pi * R * R * L) == 0.0


def test_end_burner_cavity_starts_behind_the_grain():
    x, r = sc.solid_cavity_contour(0.05, 0.5, 0.4, 0.0, NOZUL)
    assert x[0] == pytest.approx(0.4) and r[0] == pytest.approx(0.05)
    assert r[-1] == pytest.approx(0.018) and np.all(np.diff(x) > 0)


@pytest.mark.parametrize('degisen', [
    dict(nozzle_points_m=None), dict(nozzle_points_m=[]),
    dict(port_radius_m=0.06), dict(case_length_m=0.4),
    dict(case_bore_radius_m=float('nan'))])
def test_unusable_cavity_is_refused(degisen):
    tam = dict(case_bore_radius_m=0.05, case_length_m=0.5, grain_length_m=0.4,
               port_radius_m=0.02, nozzle_points_m=NOZUL)
    sc.solid_cavity_contour(**tam)
    with pytest.raises(ValueError):
        sc.solid_cavity_contour(**dict(tam, **degisen))


def test_no_number_without_the_contour():
    """Boşluk yoksa 1T yok; silindirin değeri manşete geri dönmez."""
    m = SolidRocketEngine('bates', 'kndx', 75.0, 360.0, 32.0, 40.0,
                          overrides={'grain_count': 3})
    a = m._acoustic_mode_report(None)
    kip = a['first_tangential_mode']
    assert kip['status'] == 'NOT_EVALUATED' and kip['frequency_hz'] is None
    assert 'nozzle contour' in kip['reason']
    assert a['mode_pool']['lowest_transverse_mode'] is None
    assert not [q for q in a['modes'] if q['label'] == '1T']


def test_sampling_runs_skip_the_solver():
    m = SolidRocketEngine('bates', 'kndx', 75.0, 360.0, 32.0, 40.0,
                          overrides={'grain_count': 3})
    m._skip_diagnostic_models = True
    kip = m._acoustic_mode_report(None)['first_tangential_mode']
    assert kip['status'] == 'NOT_EVALUATED' and 'sampling' in kip['reason']


# --- Ekran metni -----------------------------------------------------------

def test_screen_text_in_both_languages():
    with open(os.path.join(KOK, 'hrma', 'static', 'ui', 'js', 'kati',
                           'kararlilik.js'), encoding='utf-8') as f:
        js = f.read()
    for ad in ('tegetHat', 'tegetSil', 'tegetNot', 'tegetYok'):
        assert js.count(f"'ui.kr.{ad}': '") == 2, ad
        assert js.count(f"'ui.kr.{ad}'") >= 3, ad
    assert 'a.first_tangential_mode' in js
