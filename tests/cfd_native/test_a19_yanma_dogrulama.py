"""A19: sınırlayıcının pozitifliği, iş parçacığından bağımsızlık, enjektör yüzü,
deney verisi ve ölçüt dosyasının tutarlılığı.

Kök (23 Ara 2026): van Albada sınırlayıcısının ε terimi, türü hiç taşımayan hücrede
de eğim veriyordu; yüzde Y > 0, hücreden dışarı tür akısı, sonraki aşamada Y < 0.
Düzeltme hızı (rx_diffusion.hpp) şüphesi ``test_difuzyon_bos_hucreden_tur_cekmez``
ile çürütüldü.
"""

import json
import pathlib
import sys

import numpy as np
import pytest

KOK = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK / 'native' / 'cfd' / 'tools' / 'yanma'))

pytest.importorskip('cantera')
import gercek_ortak as go  # noqa: E402
from tests.cfd_native.test_euler_ortak import cekirdek  # noqa: E402
from tests.cfd_native.test_rx_ortak import cozucu, durum, eksenel_ag, gaz  # noqa: E402

VERI = KOK / 'data' / 'cfd_reaktif'
CH4, N2O = 'ch4o2_skeletal17', 'n2o_c2h4_skeletal21'


# --- 1. Kök: sınırlayıcının pozitifliği --------------------------------------

@pytest.mark.parametrize('akis', ('double_flux', 'conservative', 'ausm_up'))
@pytest.mark.parametrize('viskoz', (True, False))
def test_ilk_asama_negatif_kutle_kesri_uretmez(akis, viskoz):
    """Karışım kesrinde alev levhası: bir ileri Euler aşaması (CFL 0,4) Y'yi pozitif bırakır.

    Onarımdan önce van_albada ile en küçük Y −2,6e-12 … −2,2e-10'du (sınır −1e-12).
    """
    import gercek_alev as ga
    ag, c = ga.kur(60, flux_form=akis, limiter='van_albada', viscous=viskoz)
    U, RY = ga.baslangic(ag, c)
    r, dt = c.residual(U, RY), c.local_dt(U, RY, 0.4)
    yeni = (RY + dt[..., None] * r['drhoY']) / (U[..., 0] + dt * r['dU'][..., 0])[..., None]
    assert yeni.min() >= -1e-18, yeni.min()


def test_bolmeli_viskoz_gercek_kimya_kosar():
    """Dünkü kusur: 0. adımda RxSpeciesError. Şimdi alev 200 adım yürür ve sönmez."""
    import gercek_alev as ga
    ag, c = ga.kur(60)                                     # ausm_up + van_albada + viskoz
    U, RY = ga.baslangic(ag, c)
    d = c.advance(U, RY, 200, cfl=0.4)
    w = c.primitives(d['U'], d['rhoY'])
    assert d['steps'] == 200 and d['max_sum_y_error'] < 1e-12
    assert 2500.0 < w['T'].max() < 3300.0 and (w['Y'] >= 0).all()


def test_sinirlayici_bos_hucrede_egim_vermez():
    """İki tür, keskin geçiş: boş hücrenin tür dengesinde çıkış yok (taşınım tek başına)."""
    n = 12
    ag = eksenel_ag(np.linspace(0, 1, n + 1), np.linspace(0, 0.1, 3))
    c = cozucu(ag, gas=gaz([28.0, 28.0], [1.4, 1.4]), flux_form='ausm_up', u_ref=50.0, limiter='van_albada',
               shock_sensor=False, inlet=dict(kind='extrapolate'), outlet=dict(kind='extrapolate'), wall=dict(kind='slip'))
    for b in (1e-9, 1e-6, 1e-3, 0.5):                      # komşudaki pay; ε = 1e-6 çevresi en kötü
        Y = np.zeros((n, 1, 2))
        Y[n // 2:, 0, 1] = b
        Y[..., 0] = 1 - Y[..., 1]
        U, RY = durum(c, ag, 1.0e5, 300.0, 50.0, 0.0, np.repeat(Y, 2, axis=1))
        r = c.residual(U, RY)['drhoY'][: n // 2, :, 1]
        assert (r >= 0).all(), (b, r.min())


@pytest.mark.parametrize('mek', ('h2o2_gri30', CH4, N2O))
def test_difuzyon_bos_hucreden_tur_cekmez(mek):
    """Şüphelenilen yol: düzeltme hızı yüz ortalaması Y ile. Rastgele 40 × 63 yüzde yok."""
    rng = np.random.default_rng(19)
    _, ad = go.mekanizma(mek)
    n = 64
    ag = eksenel_ag(np.linspace(0, 1e-3 * n, n + 1), np.linspace(0, 1e-3, 3))
    c = go.cozucu(ag, mek, viscous=True, second_order=False, shock_sensor=False, flux_form='ausm_up', u_ref=1.0,
                  inlet=dict(kind='extrapolate'), outlet=dict(kind='extrapolate'), wall=dict(kind='slip'))
    for _ in range(40):
        Y = rng.dirichlet(np.full(len(ad), 0.15), n)
        Y[rng.random(Y.shape) < 0.5] = 0
        Y[Y.sum(1) == 0, 0] = 1
        Y /= Y.sum(1, keepdims=True)
        T = rng.uniform(300, 3300, n)
        U, RY = go.durum(c, ag, 1e6, T[:, None], 0.0, 0.0, Y[:, None, :])
        J = c.residual(U, RY)['diffusive_i'][1:-1, 0, 3:]
        ceken = np.where(Y[:-1] == 0, np.maximum(J, 0), 0) + np.where(Y[1:] == 0, np.maximum(-J, 0), 0)
        assert (ceken <= 1e-11 * np.abs(J).max(axis=1, keepdims=True)).all()


# --- 2. İş parçacığı ----------------------------------------------------------

ALANLAR = ('U', 'rhoY', 'flux_in', 'flux_out', 'flux_wall')


@pytest.mark.parametrize('n', (2, 3, 7))
def test_kararli_kip_is_parcacigindan_bagimsiz(n):
    import gercek_port as gp
    ag, c, mdot = gp.kur(12, 24)
    U, RY = gp.baslangic(ag, c, mdot)
    son = []
    for k in (1, n):
        c.set_threads(k)
        assert c.threads == k
        c.set_mu_t(np.zeros((ag.ni, ag.nj)))               # μ_t bir önceki koşudan taşınır
        d = c.steady(U, RY, 12, cfl=0.3, cfl_start=0.02, ramp_steps=100, precondition=True, jacobian_interval=5)
        son.append(d)
    a, b = son
    for alan in ALANLAR + ('mu_t', 'rho_residual', 'energy_residual', 'species_residual'):
        assert np.array_equal(a[alan], b[alan]), alan
    for alan in ('q_W_m2', 'tau_Pa', 'Y'):
        assert np.array_equal(a['wall'][alan], b['wall'][alan]), alan
    assert all(a[s] == b[s] for s in ('clipped_y', 'limited_cells', 'explosive_cells', 'lowest_y'))


def test_bolmeli_kip_is_parcacigindan_bagimsiz():
    import gercek_alev as ga
    ag, c = ga.kur(40)
    U, RY = ga.baslangic(ag, c)
    son = []
    for k in (1, 2, 5):
        c.set_threads(k)
        son.append(c.advance(U, RY, 15, cfl=0.4))
    for d in son[1:]:
        assert all(np.array_equal(d[a], son[0][a]) for a in ALANLAR)
        assert d['chemistry_steps'] == son[0]['chemistry_steps'] and d['clipped_y'] == son[0]['clipped_y']


def test_is_parcaciginda_istisna_ayni_hucreyi_bildirir():
    """İki bozuk hücre ayrı parçalarda: seri koşunun bulduğu (düşük i) bildirilir."""
    ag = eksenel_ag(np.linspace(0, 1, 13), np.linspace(0, 0.1, 5))
    c = cozucu(ag, gas=gaz([28.0], [1.4]), inlet=dict(kind='extrapolate'), outlet=dict(kind='extrapolate'))
    U, RY = durum(c, ag, 1.0e5, 300.0, 50.0, 0.0, [1.0])
    U[4, 2, 0] = U[9, 1, 0] = -1.0
    ileti = []
    for k in (1, 2, 4):
        c.set_threads(k)
        with pytest.raises(cekirdek().RxNonPhysicalStateError) as h:
            c.advance(U, RY, 1)
        ileti.append(str(h.value))
    assert 'i=4, j=2' in ileti[0] and len(set(ileti)) == 1, ileti
    for bozuk in (0, -1, 17):
        with pytest.raises(ValueError, match='iş parçacığı'):
            c.set_threads(bozuk)


# --- 2b. Ön koşullu adımın hız sönümü sınırı ------------------------------------

def test_on_kosullu_adim_tek_cift_hizi_sondurur():
    """TUM kamarasının duvar dibinde ±25 m/s'lik tek–çift u_r tohumu, ön koşullu CFL 0,8'de söner.

    AUSM⁺-up'ın K_u sönümü sözde adıma katılmazken kip ±4 m/s'de kalıyordu (viskozsuz,
    100. adımda 3,76 m/s); gerçek koşuda ±25 m/s'lik salınım kalıntıyı 64'te tutuyordu.
    Tekdüze durgun gazda kusur çıkmaz; tohum bu yüzden kamara akışına konur.
    """
    import tum_tek_eleman as tt
    ag, r = tt.ag_kur(48, 32)
    c = go.cozucu(ag, tt.MEK, flux_form='ausm_up', limiter='van_albada', shock_sensor=False, u_ref=tt.U_REF,
                  inlet=tt.giris(r), outlet=dict(kind='extrapolate'), wall=dict(kind='slip'))
    U, RY = tt.baslangic(ag, c)
    s = 25.0 * (-1.0) ** np.arange(32) * (np.arange(32) >= 18)
    U[..., 3] += 0.5 * U[..., 0] * s ** 2
    U[..., 2] += U[..., 0] * s
    d = c.steady(U, RY, 100, cfl=0.8, precondition=True, chemistry=False, jacobian_interval=5)
    u = (d['U'][..., 2] / d['U'][..., 0])[2:36, 18:]
    assert np.abs(np.diff(u, 2, axis=1)).mean() / 4 <= 0.5


def test_tum_agi_ve_giris():
    """Ağ: hacim ve boğaz alanı kapanır, serbest akış korunur; giriş debileri rapordakidir."""
    import tum_tek_eleman as tt
    for boy in ((48, 32), (72, 48)):
        ag, r = tt.ag_kur(*boy)
        z = np.linspace(0, tt.Z_SON, 200001)
        f = np.pi * tt.duvar_yaricapi(z) ** 2
        assert ag.volume.min() > 0 and abs(ag.volume.sum() / np.sum(0.5 * (f[1:] + f[:-1]) * np.diff(z)) - 1) < 1e-4
        i = int(np.argmin(np.abs(ag.Z[:, 0] - tt.Z_BOGAZ)))
        assert abs(ag.face_i[i, :, 0].sum() / (4.8e-3 * 12e-3) - 1) < 1e-12
        # Σ S_r = 2π A_düzlem: durgun gazda r momentumu kapanır.
        net = ag.face_j[:, 1:, 1] - ag.face_j[:, :-1, 1] - 2 * np.pi * ag.area_planar
        assert np.abs(net).max() <= 1e-12 * np.abs(ag.face_j[..., 1]).max()
        g = tt.giris(r)
        debi = g['G'] * ag.face_i[0, :, 0]
        assert abs(debi @ g['Y'][:, go.mekanizma(tt.MEK)[1].index('O2')] / 0.045 - 1) < 1e-12
        assert abs(debi.sum() / 0.062 - 1) < 1e-12


# --- 3. Enjektör yüzü (kütle akılı girişte G = 0) ------------------------------

@pytest.mark.parametrize('akis', ('double_flux', 'ausm_up'))
def test_enjektor_yuzu_gecirimsiz(akis):
    """G = 0 olan yüzden kütle, enerji ve tür geçmez; itki yalnız basınçtandır."""
    ag = eksenel_ag(np.linspace(0, 0.05, 11), np.linspace(0, 0.01, 7))
    G = np.array([200.0, 200.0, 0.0, 90.0, 0.0, 0.0])
    Y = np.array([[1.0, 0.0]] * 3 + [[0.0, 1.0]] * 3)
    ek = dict(u_ref=50.0) if akis == 'ausm_up' else {}
    c = cozucu(ag, gas=gaz([32.0, 16.0], [1.4, 1.3]), flux_form=akis, inlet=dict(kind='mass_flux', G=G, T=np.full(6, 280.0), Y=Y),
               outlet=dict(kind='pressure', pb=2.0e6), wall=dict(kind='slip'), **ek)
    U, RY = durum(c, ag, 2.0e6, 280.0, 0.0, 0.0, [0.5, 0.5])
    d = c.advance(U, RY, 40, cfl=0.4)
    alan = ag.face_i[0, :, 0]
    assert abs(d['flux_in'][0] / np.sum(G * alan) - 1) <= 1e-12
    assert np.allclose(d['flux_in'][4:], (G * alan) @ Y, rtol=1e-12, atol=0)
    w = c.primitives(d['U'], d['rhoY'])
    assert w['uz'][0, 0] > 1.0 and w['uz'][0, 3] > 1.0 and np.isfinite(w['p']).all()
    # Durgun gazda yüz basıncı gazınkidir: sahte itme yok.
    c2 = cozucu(ag, gas=gaz([32.0, 16.0], [1.4, 1.3]), flux_form=akis, outlet=dict(kind='wall'), wall=dict(kind='slip'),
                inlet=dict(kind='mass_flux', G=np.array([1e-300] + [0.0] * 5), T=np.full(6, 280.0), Y=Y), **ek)
    r = c2.residual(U, RY)
    assert np.abs(r['dU'][0, 1:, 1]).max() * 0.005 / 2.0e6 <= 1e-12
    for bozuk in (np.zeros(6), -G):
        with pytest.raises(ValueError, match='kütle akılı giriş'):
            cozucu(ag, gas=gaz([32.0, 16.0], [1.4, 1.3]), flux_form=akis, outlet=dict(kind='wall'),
                   inlet=dict(kind='mass_flux', G=bozuk, T=np.full(6, 280.0), Y=Y), **ek)


# --- 4. RX-0: deney verisi, ölçüt ve hüküm ------------------------------------

def _oku(ad):
    return json.loads((VERI / ad).read_text(encoding='utf-8'))


def test_tum_verisi_ic_tutarli():
    d = _oku('deney/tum_tek_eleman.json')
    zp, p = np.array(d['duvar_basinci']['z_bogazdan_m']), np.array(d['duvar_basinci']['p_bar'])
    assert len(p) == 9 and np.ptp(np.diff(zp)) <= 4 * d['duvar_basinci']['okuma_payi_z_m']      # sensörler eşit aralıklı (34 mm)
    zq, q = np.array(d['duvar_isi_akisi']['z_bogazdan_m']), np.array(d['duvar_isi_akisi']['q_MW_m2'])
    assert len(q) == 69 and (np.diff(zq) > 0).all() and 0.4 < q.min() and q.max() < 5.5          # rapor: kamarada ~5 MW/m²
    T = np.array(d['duvar_sicakligi']['T_K'])
    assert (np.diff(T) > 0).all() and 310 < T[0] < 330 and 510 < T[-1] < 520
    g, i = d['geometri'], d['isletim']
    assert abs(g['kamara_kesit_mm'][0] / g['bogaz_kesit_mm'][0] - g['daralma_orani']) < 1e-12
    # Kör test: rapor metni "bütün kodlar basıncı düşük" der (s. 105); okunan eğriler de öyle.
    z = np.array(d['kor_test']['z_bogazdan_m'])
    for ad, e in d['kor_test']['p_bar'].items():
        assert (np.array(e)[z > -0.27] < np.interp(z[z > -0.27], zp, p)).all(), ad
    assert abs(i['gox_kg_s'] / i['gch4_kg_s'] - i['O_F']) < 0.06


def test_psu_vakasi_kapali_kalir():
    d = _oku('deney/psu_go2_gh2.json')
    assert d['durum'] == 'NOT_RECONSTRUCTIBLE' and 'Boğaz çapı' in d['neden']
    k = d['kapanis']
    # İki debi ucu için gereken boğaz: A = ṁ c*/p.
    for ad in ('ortam_sicakligi_O_F_6.0', 'on_yakicili_O_F_6.6'):
        for m, cap in k[ad]['gereken_bogaz_capi_mm'].items():
            kg = float(m.split()[0]) * 0.45359237
            assert abs(cap - 1e3 * np.sqrt(4 * kg * k[ad]['c_yildiz_denge_m_s'] / k['p_Pa'] / np.pi)) < 2e-3


def _iyi_kosu(**ek):
    return dict(dict(S1=1e-3, S2=1e-3, S3=1e-3, S5=1.0, F1=0.9, F2=1.2, F3=17.5, F4=0.01, q_ort_MW_m2=4.0, nz=72, nr=48), **ek)


def test_hukum_fail_closed():
    import tum_hukum as th
    o = _oku('olcut_reaktif.json')
    iyi = _iyi_kosu()
    tam = {0.6: iyi, 0.9: iyi}
    assert th.verdict(o, iyi, iyi, tam)['hukum'] == 'sağlandı (sınırlı)'
    for alan, deger in (('S1', 0.02), ('S2', 0.02), ('S3', 0.03), ('S5', 3.0), ('S3', None), ('S1', float('nan'))):
        assert th.verdict(o, _iyi_kosu(**{alan: deger}), iyi, tam)['hukum'] == 'değerlendirilmedi', alan
    for alan, deger in (('F1', 0.5), ('F2', 2.6), ('F3', 15.0), ('F4', 0.05)):
        assert th.verdict(o, _iyi_kosu(**{alan: deger}), iyi if alan != 'F3' else _iyi_kosu(F3=15.0), tam)['hukum'] == 'sağlanmadı', alan
    assert th.verdict(o, iyi, _iyi_kosu(q_ort_MW_m2=5.0), tam)['neden'].startswith('ağdan bağımsız değil')
    assert th.verdict(o, iyi, None, tam)['neden'] == 'koşulmadı'
    assert th.verdict(o, iyi, iyi, {0.9: iyi})['hukum'] == 'değerlendirilmedi'
    assert th.verdict(o, iyi, iyi, {0.6: _iyi_kosu(F2=3.0), 0.9: iyi})['hukum'] == 'sağlanmadı'
    # Kabul satırı silinirse "sağlandı" çıkamaz.
    for grup in ('sayisal', 'fizik'):
        for k in range(len(o[grup])):
            bozuk = dict(o, **{grup: o[grup][:k] + o[grup][k + 1:]})
            assert th.verdict(bozuk, iyi, iyi, tam)['hukum'] == 'değerlendirilmedi'


def test_kayitli_hukum_olcutle_ayni():
    """data/cfd_reaktif/sonuc: kayıtlı satırlar kilitli ölçütle yeniden değerlendirilince aynı."""
    import tum_hukum as th
    s, o = _oku('sonuc/tum_tek_eleman.json'), _oku('olcut_reaktif.json')
    k = s['kosular']
    sup = {p: k.get(f'pr{p:g}') or (k['orta'] if p == o['kosu']['Pr_t_Sc_t']['anma'] else None) for p in o['kosu']['Pr_t_Sc_t']['supurme']}
    h = th.verdict(o, k['orta'], k['kaba'], {p: v for p, v in sup.items() if v})
    assert (h['hukum'], h['neden'], h['satirlar']) == (s['hukum'], s['neden'], s['satirlar'])
