"""V310 / UZAY-ONARIM bekçileri — kanat kuralı, halka perde, sürükleme.

22 Ara 2026 uzay denemesinin uçuş bulguları (kanıt:
docs/scofield/raw/OH/V310/uzay-onarim/):

(2) Mach 5'i geçen araçta kanat kuralının reddi doğrudur (model yayımlanmış
    Aerobee 150A basınç merkeziyle tutuyor); ret artık açığı ve onu kapatan en
    küçük safrayı yazar. Bugün boyutlanan araçta sayı değişmez.
(4) Önerilen halka perde dizisi tanka işlenip yeniden uçulabilir; pencere
    kapanır; verilmezse çözüm bit-aynı.
(5) Mach 2 üstü sürükleme yayımlanmış roketlerin bandında (isteğe bağlı).
"""

import json
import math
import pathlib

import numpy as np
import pytest

from hrma.analysis import launch_site_flight as L
from hrma.analysis import six_dof_slosh as S
from hrma.analysis import six_dof_trajectory as T
from hrma.analysis import slosh_analysis as SA
from tests.test_six_dof_slosh import _arac as _arac_girdisi
from tests.test_six_dof_slosh import _tank

KOK = pathlib.Path(__file__).resolve().parent.parent



def _arac(**ek):
    return T.SixDOFTrajectory(**_arac_girdisi(**ek))


# Uzay denemesinin Mach 5,26'lık aracı (22 kN, 50 s; ölçüm m5a).
D5 = 0.546
AERO5 = dict(body_diameter=D5, nose_length=0.5, body_length=4.29,
             nose_type='ogive', fin_count=4, fin_root_chord=0.728,
             fin_tip_chord=0.364, fin_span=0.0, fin_sweep=0.2912,
             fin_position=None)
XCG5 = (2.3795328728563034, 2.656825767917999)
MACH5 = 5.259944833621706


def _marj_min(aero, mach_max, x=XCG5):
    return min(min(aero.static_margin(x[0], m), aero.static_margin(x[1], m))
               for m in L._mach_izgarasi(mach_max)[1])


# ---------------------------------------------------------------------------
# (2) kanat basınç merkezi ve kural
# ---------------------------------------------------------------------------
class TestKanatKurali:
    """Mach 5 aracının reddi DOĞRUDUR; kural artık açığı ve çareyi yazar."""

    #: Aerobee 150A taşıyıcı (inç) — geometri ve yayımlanmış basınç merkezi:
    #: docs/.../aerobee_basinc_merkezi.py (Pressly ve ark. Ek A Şek. 3).
    AEROBEE = dict(body_diameter=15.0, nose_length=87.8, body_length=289.0,
                   nose_type='ogive', fin_count=4, fin_root_chord=38.96,
                   fin_tip_chord=28.0, fin_span=16.13, fin_sweep=16.13)
    AEROBEE_CP = {3.0: 227.2016, 3.5: 221.4851, 4.0: 217.0649,
                  4.5: 213.1606, 5.0: 209.8666, 5.5: 206.8920}

    def test_basinc_merkezi_yayimlanmis_roketle_tutar(self):
        """Kural fazla tutucu değil: M 3–5,5'te yayımla ±0,15 kalibre."""
        a = T.BarrowmanAero(**self.AEROBEE)
        for m, x in self.AEROBEE_CP.items():
            assert abs(a.at_mach(m)[1] - x) / 15.0 < 0.15, m

    def _sahte_ucus(self, monkeypatch, mach):
        class Sahte:
            def __init__(self, aero=None, **k):
                self.aero = aero

            def solve(self, t_max=None):
                return {'max_mach': mach,
                        'mach': np.array([0.5, 2.0, mach, 1.0]),
                        'dynamic_pressure': np.array([1e4, 9e4, 2.7e4, 10.0])}
        monkeypatch.setattr(T, 'SixDOFTrajectory', Sahte)

    KUTLE = dict(dry_mass=243.0, propellant_mass=420.0)

    def test_saglanamayan_kural_reddedilir_ve_careyi_yazar(self, monkeypatch):
        self._sahte_ucus(monkeypatch, MACH5)
        aero, solver, res, k = L._fly_with_span_rule_rigid(
            dict(AERO5), dict(self.KUTLE), 100.0, *XCG5)
        assert aero is None and res is None and k['status'] == 'not_met'
        c = k['remedy']
        # Açık: 4 çap açıklıktaki en düşük marj eşiğin altında.
        a = T.BarrowmanAero(**dict(AERO5, fin_span=4.0 * D5))
        assert c['lowest_margin_cal'] == pytest.approx(_marj_min(a, MACH5))
        assert 0.0 < c['lowest_margin_cal'] < T.STATIC_MARGIN_MIN_CAL
        assert c['lowest_margin_state'] == 'empty'
        assert c['lowest_margin_mach'] == pytest.approx(MACH5)
        # Dinamik basınç orada anlamlı: Mach aralığı kısılmadı.
        assert c['dynamic_pressure_ratio_at_max_mach'] == pytest.approx(0.3)
        # Veteri uzatmak bu gövdede kapatmıyor (kanat öne taşınıyor).
        assert c['longer_chords_reach_threshold'] is False
        # Çare gerçekten kapatır: safra konmuş ağırlık merkeziyle AYNI ölçüt.
        x_b, mb = c['nose_ballast_station_m'], c['nose_ballast_kg']
        assert x_b == AERO5['nose_length'] and 0.0 < mb < 20.0
        yeni = [(m * x + mb * x_b) / (m + mb) for m, x in (
            (663.0, XCG5[0]), (243.0, XCG5[1]))]
        r = L.fin_span_for_static_margin(AERO5, *yeni, mach_max=MACH5)
        assert r['min_fin_span_m'] is not None
        # Yarısı yetmez (çare en küçüğe yakın).
        az = [(m * x + 0.5 * mb * x_b) / (m + 0.5 * mb) for m, x in (
            (663.0, XCG5[0]), (243.0, XCG5[1]))]
        assert L.fin_span_for_static_margin(
            AERO5, *az, mach_max=MACH5)['min_fin_span_m'] is None

    def test_bugun_boyutlanan_aracta_sayi_ve_kayit_ayni(self, monkeypatch):
        self._sahte_ucus(monkeypatch, 3.0)
        aa = dict(AERO5)
        _a, _s, _r, k = L._fly_with_span_rule_rigid(aa, {}, 100.0, *XCG5)
        beklenen = L.fin_span_for_target(AERO5, *XCG5, mach_max=3.0)
        assert k['flights'][-1]['fin_span_m'] == beklenen['min_fin_span_m']
        assert set(k) == {'target_margin_cal', 'margin_target_used_cal',
                          'target_met', 'status', 'mach_range_max', 'flights'}
        assert aa == AERO5

    def test_kanadin_kutlesi_ve_suruklemesi_modelde_yok_yazar(self):
        a = T.BarrowmanAero(**dict(AERO5, fin_span=2.0))
        b = L.fin_geometry_block(a, *XCG5, {}, None, MACH5)
        assert 'mass and the drag of the fins are not modelled' in \
            b['not_modelled']

    def test_kanatsiz_aracta_care_yok(self):
        k = L._fly_with_span_rule_rigid(dict(AERO5, fin_root_chord=0.0), {},
                                        100.0, *XCG5)[3]
        assert k['reason'] == 'no_fins_to_size' and 'remedy' not in k


# ---------------------------------------------------------------------------
# (4) halka perde dizisi
# ---------------------------------------------------------------------------
class TestPerde:

    def _perde(self, **ek):
        return dict({'width_ratio': 0.3,
                     'halka_yukseklikleri_m': [0.8, 0.6, 0.4]}, **ek)

    def test_sonum_depodaki_bagintidan(self):
        tk = _tank()
        duz = _arac(slosh_tanks=[dict(tk)])._slosh.parametreler(1.0, 1.0, 20.0)
        prm = _arac(slosh_tanks=[dict(tk, bafl=self._perde())])._slosh \
            .parametreler(1.0, 1.0, 20.0)
        ek = SA.halka_bafl_dizisi_sonumu(
            tk['tablo'].geometri['R_ref_m'], prm[0]['h'], [0.8, 0.6, 0.4],
            0.3, SA._MILES_DEFAULT_AMPLITUDE_RATIO)
        assert ek > 0.0
        assert prm[0]['zeta'] == pytest.approx(duz[0]['zeta'] + ek, rel=1e-12)
        assert prm[0]['m1'] == duz[0]['m1'] and prm[0]['w1sq'] == duz[0]['w1sq']

    def test_verilmezse_ozet_alani_yok_ve_cozum_bit_ayni(self):
        a = _arac(slosh_tanks=[_tank()]).solve(t_max=6.0)
        b = _arac(slosh_tanks=[dict(_tank(), bafl=None)]).solve(t_max=6.0)
        assert np.array_equal(a['position'], b['position'])
        assert np.array_equal(a['slosh_eta'], b['slosh_eta'], equal_nan=True)
        for o in (a, b):
            assert 'perdeler' not in o['slosh_stability']['tanklar'][0]

    def test_ozet_perdeyi_ve_sinirini_yazar(self):
        o = _arac(slosh_tanks=[dict(_tank(), bafl=self._perde())]).solve(
            t_max=6.0)
        t = o['slosh_stability']['tanklar'][0]
        assert t['perdeler']['halka_sayisi'] == 3
        assert 'FIXED design wave amplitude' in t['perdeler']['basis']
        assert t['perdeler']['zeta_max_yanma'] > 0.0

    @pytest.mark.parametrize('bozuk,kod', [
        ({'width_ratio': 0.0}, 'ARALIK'),
        ({'width_ratio': 1.2}, 'ARALIK'),
        ({'width_ratio': float('nan')}, None),
        ({'halka_yukseklikleri_m': []}, 'BOYUT'),
        ({'halka_yukseklikleri_m': [0.2, 99.0]}, 'BAFL_TANK_DISI'),
        ({'halka_yukseklikleri_m': [0.0, 0.2]}, 'BAFL_TANK_DISI'),
        ({'halka_yukseklikleri_m': [0.2, 0.2]}, 'BAFL_YUKSEKLIK_TEKRAR'),
        ({'halka_sayisi': 9}, 'BAFL_SAYI_CELISKISI'),
        ({'genlik_orani': 0.5}, 'ARALIK'),
        ({'renk': 1}, 'ALAN_BILINMEYEN'),
    ])
    def test_bozuk_girdi_adli_ret(self, bozuk, kod):
        with pytest.raises(S.SloshBaglamaHatasi) as e:
            _arac(slosh_tanks=[dict(_tank(), bafl=self._perde(**bozuk))])
        if kod:
            assert e.value.kod == kod
        assert str(e.value.alan).startswith('slosh_tanks[0].bafl')

    def test_eksik_alan_ve_silindir_olmayan_tank_reddi(self):
        with pytest.raises(S.SloshBaglamaHatasi) as e:
            _arac(slosh_tanks=[dict(_tank(), bafl={'width_ratio': 0.3})])
        assert e.value.kod == 'ALAN_EKSIK'
        with pytest.raises(S.SloshBaglamaHatasi) as e:
            S.bafl_kapisi(self._perde(), 'x.bafl', False, 1.0)
        assert e.value.kod == 'GEOMETRI_SILINDIR_DEGIL'

    def test_oneri_tanka_islenince_pencere_kapanir(self):
        """Uzay denemesinin tankları: önerilen 9 halka ile YENİDEN uçuş."""
        kanit = json.loads(
            (KOK / 'tests/fixtures/v310_uzay_onarim/perde_ozet.json')
            .read_text(encoding='utf-8'))
        assert kanit['yok']['pencere_sayisi'] >= 1
        for d in ('nominal', 'tutucu'):
            assert kanit[d]['pencere_sayisi'] == 0
            assert kanit[d]['halka_sayisi'] == 9
            assert kanit[d]['genel_hukum'] == S.HUKUM_KARARLI

    def test_oneri_cevirici(self):
        on = {'genlik_orani': 0.05, 'nominal': {'tanklar': [
            {'tank_id': 'yakit', 'oneri': {
                'width_ratio': 0.4, 'halka_yukseklikleri_m': [0.2, 0.1],
                'halka_sayisi': 2, 'width_m': 0.1}},
            {'tank_id': 'oksitleyici', 'oneri': None}]}}
        g = S.bafl_girdisi_oneriden(on)
        assert g == {'yakit': {'width_ratio': 0.4, 'halka_sayisi': 2,
                               'halka_yukseklikleri_m': [0.2, 0.1],
                               'genlik_orani': 0.05}}
        assert S.bafl_girdisi_oneriden(None) == {}
        with pytest.raises(ValueError):
            S.bafl_girdisi_oneriden(on, 'orta')


# ---------------------------------------------------------------------------
# (5) süpersonik sürükleme
# ---------------------------------------------------------------------------
class TestSurukleme:
    KIYAS = KOK / 'tests/fixtures/v310_uzay_onarim/surukleme_kiyas.json'

    def test_mach2_altinda_iki_egri_ayni_ve_surekli(self):
        for m in np.linspace(0.0, 2.0, 201):
            assert T.drag_coefficient_mach(m, 0.45, 'published_decay') == \
                T.drag_coefficient_mach(m, 0.45, 'plateau')
        a = T.drag_coefficient_mach(2.0, 1.0, 'published_decay')
        b = T.drag_coefficient_mach(2.0 + 1e-6, 1.0, 'published_decay')
        assert a == pytest.approx(b, abs=1e-5)

    def test_egri_yayimlanmis_bandin_icinde(self):
        k = json.loads(self.KIYAS.read_text(encoding='utf-8'))
        assert [p[0] for p in T.CD_SUPERSONIC_DECAY] == k['M']
        f2 = T.drag_coefficient_mach(2.0, 1.0, 'published_decay')
        onceki = 1.0
        for m, (alt, ust), ort in zip(k['M'], k['band'],
                                      k['arac_ortalamasi']):
            f = T.drag_coefficient_mach(m, 1.0, 'published_decay') / f2
            assert alt - 1e-3 <= f <= ust + 1e-3, m
            assert f == pytest.approx(ort, abs=1e-3)
            assert f <= onceki
            onceki = f
        # Bugünkü plato M ≥ 2,5'te bütün araçların üstünde.
        for m, (alt, ust) in list(zip(k['M'], k['band']))[1:]:
            assert T.drag_coefficient_mach(m, 1.0, 'plateau') / f2 > ust

    def test_mach6_ustu_tutulur_ve_bilinmeyen_egri_reddi(self):
        assert T.drag_coefficient_mach(9.0, 1.0, 'published_decay') == \
            T.drag_coefficient_mach(6.0, 1.0, 'published_decay')
        with pytest.raises(ValueError):
            T.drag_coefficient_mach(3.0, 1.0, 'uydurma')

    def test_cozucu_egriyi_kullanir(self):
        kw = dict(dry_mass=20.0, propellant_mass=40.0, thrust=9000.0,
                  burn_time=10.0, cd0=0.45)
        a = T.BarrowmanAero(body_diameter=0.15, nose_length=0.5,
                            body_length=3.0, fin_count=4, fin_root_chord=0.3,
                            fin_tip_chord=0.15, fin_span=0.2, fin_sweep=0.1)
        pl = T.SixDOFTrajectory(aero=a, drag_curve='plateau', **kw).solve(300.)
        pu = T.SixDOFTrajectory(aero=a, drag_curve='published_decay',
                                **kw).solve(300.)
        assert pl['max_mach'] > 3.0
        assert pu['apogee'] > pl['apogee']
        with pytest.raises(ValueError):
            T.SixDOFTrajectory(aero=a, drag_curve='x', **kw)
