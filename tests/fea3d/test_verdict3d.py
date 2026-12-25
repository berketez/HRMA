"""verdict3d — 3B hüküm satırları (V308 FEA3D-F2A kalem 4–6).

Kapı sırası: ham tepe → bilgi yöntemi → vaka sınıfı → GCI kapısı → izin
verilen değer → hüküm (SF, GCI üst sınırında). Birleştirme kuralı SEÇİLMEZ.
Ters mutasyonlar (RAPOR §E) bu dosyanın ilk kırmızılarıyla kayıtlı.
"""

import math

import numpy as np
import pytest

from hrma.fea3d import solve3d, verdict3d as v3
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.mesh_primitives import structured_box
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, PressureLoad, Step)
from hrma.fea3d.recovery3d import recover_stresses
from tests.support.esikler import PLATFORM_GURULTU_TABANI_REL

SIGMA = 50.0e6          # Pa, kutu tek eksenli çekme (test girdisi)


def _gci_acik(gci=0.01, deger=100.0e6):
    return {'status3d': 'converged_asymptotic', 'gate_open': True,
            'GCI_fine21': gci, 'values': [deger, 0.9 * deger, 0.8 * deger]}


def _izin(sf=2.0):
    return v3.allowable_from_materials_db('steel_4130', sf, 293.15)


def _satir(**kw):
    a = dict(quantity='scl_membrane_bending', value=100.0e6,
             evaluation_method='scl_linearization',
             stress_point='element_interior',
             case_class='thick_plate_bending', gci=_gci_acik(),
             allowable=_izin(), model_material_source='materials_db:steel_4130')
    a.update(kw)
    return v3.build_verdict_row(**a)


# ---------------------------------------------------------------------------
# Kapılar
# ---------------------------------------------------------------------------
class TestKapilar:
    def test_hepsi_acik_hukum_ve_sf(self):
        r = _satir()
        assert r.status == v3.VERDICT and r.reason is None
        assert r.safety_factor == pytest.approx(460e6 / 100e6, rel=1e-14)
        assert r.safety_factor_at_gci_bound == pytest.approx(
            460e6 / (100e6 * 1.01), rel=1e-14)
        assert r.allowable == pytest.approx(
            230e6, rel=PLATFORM_GURULTU_TABANI_REL)
        assert r.verdict == 'PASS'
        assert r.allowable_source['material'] == 'steel_4130'

    def test_hukum_gci_ust_sinirinda(self):
        """SF 2,3 → hedef 2,0 geçer; GCI %20 ile sınır SF 1,917 → FAIL."""
        g20, g10 = _gci_acik(0.20, 200e6), _gci_acik(0.10, 200e6)
        assert _satir(value=200e6, gci=g20).verdict == 'FAIL'
        assert _satir(value=200e6, gci=g10).verdict == 'PASS'

    @pytest.mark.parametrize('nokta', ['gauss', 'node_spr', 'node_average'])
    def test_ham_tepe_hukum_vermez(self, nokta):
        r = _satir(evaluation_method='raw_peak', stress_point=nokta)
        assert r.status == v3.NO_VERDICT
        assert r.reason == 'raw_peak_von_mises' and r.verdict is None
        assert r.safety_factor is None

    def test_hacim_ortalamasi_bilgi(self):
        r = _satir(evaluation_method='volume_average', stress_point='gauss')
        assert r.status == v3.NO_VERDICT
        assert r.reason == 'evaluation_info_only'

    @pytest.mark.parametrize('sinif', ['flange_bolt_sector', 'uydurma_sinif'])
    def test_dogrulanmamis_vaka_sinifi(self, sinif):
        r = _satir(case_class=sinif)
        assert r.status == v3.NO_VERDICT
        assert r.reason == 'unvalidated_case_class'

    @pytest.mark.parametrize('gci', [
        None, {'status3d': 'divergent', 'gate_open': False},
        {'status3d': 'not_asymptotic', 'gate_open': False, 'GCI_fine21': 0.1},
        {'status3d': 'converged_asymptotic', 'gate_open': False},
        {'status3d': 'not_monotonic', 'gate_open': True}])
    def test_gci_kapisi(self, gci):
        r = _satir(gci=gci)
        assert r.status == v3.NO_VERDICT
        assert r.reason == 'singular_or_unconverged'

    @pytest.mark.parametrize('izin', [
        None, v3.allowable_from_materials_db('steel_4130', None, 293.15),
        v3.allowable_from_materials_db('steel_4130', 2.0, None),
        v3.allowable_from_materials_db('steel_4130', 2.0, 600.0),
        v3.allowable_from_materials_db('yok_boyle_malzeme', 2.0, 293.15),
        v3.allowable_from_materials_db('steel_4130', float('nan'), 293.15)])
    def test_izin_verilen_deger_yok(self, izin):
        r = _satir(allowable=izin)
        assert r.status == v3.NO_VERDICT
        assert r.reason == 'allowable_unavailable'
        assert r.reason_detail

    @pytest.mark.parametrize('degerler', [None, [], [101.0e6, 1.0, 1.0]])
    def test_gci_bu_degere_ait_olmali(self, degerler):
        g = _gci_acik()
        g['values'] = degerler
        r = _satir(gci=g)
        assert r.status == v3.NO_VERDICT
        assert r.reason == 'gci_value_mismatch'

    @pytest.mark.parametrize('kunye', [None, 'NAFEMS LE10',
                                       'materials_db:ss_304'])
    def test_model_malzemesi_izinle_ayni_olmali(self, kunye):
        r = _satir(model_material_source=kunye)
        assert r.status == v3.NO_VERDICT
        assert r.reason == 'allowable_unavailable'
        assert 'künye' in r.reason_detail

    def test_kapi_sirasi_ham_tepe_once(self):
        """Ham tepe + doğrulanmamış sınıf + kapalı GCI: neden ham tepedir."""
        r = _satir(evaluation_method='raw_peak', stress_point='gauss',
                   case_class='flange_bolt_sector', gci=None)
        assert r.reason == 'raw_peak_von_mises'

    def test_bicim_hatalari(self):
        with pytest.raises(v3.Verdict3DError):
            _satir(evaluation_method='peak_but_nice')
        with pytest.raises(v3.Verdict3DError):
            _satir(stress_point='somewhere')
        with pytest.raises(v3.Verdict3DError):
            _satir(value=float('inf'))
        with pytest.raises(v3.Verdict3DError):
            _satir(value=True)


class TestMerdivenVeIzin:
    def test_dogrulanmis_siniflar(self):
        for sinif in ('pressure_wall_no_hole', 'thick_plate_bending',
                      'membrane_stress_concentration'):
            ok, d = v3.case_class_validation(sinif)
            assert ok and not d['missing'], d
        ok, d = v3.case_class_validation('flange_bolt_sector')
        assert not ok and set(d['missing']) == {'V4', 'V6'}

    def test_kanit_dosyalari_var(self):
        import os
        kok = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        for v, k in v3.VALIDATION_LADDER.items():
            if k['status'] == 'passed':
                assert os.path.isfile(os.path.join(kok, k['evidence'])), v

    def test_izin_materials_db_tek_kaynak(self):
        from hrma.data.materials_db import get_material
        izin, neden = _izin(2.5)
        assert neden is None
        assert izin['yield_strength_Pa'] == get_material('steel_4130')[
            'yield_strength']
        assert izin['allowable_Pa'] == pytest.approx(
            izin['yield_strength_Pa'] / 2.5, rel=1e-15)


# ---------------------------------------------------------------------------
# Değerlendirme yöntemleri
# ---------------------------------------------------------------------------
@pytest.fixture(scope='module')
def kutu():
    """2×1×3 mm kutu, ayna mesnetler, üst yüze −σ basınç (çekme): kesin
    tek eksenli σ_zz = σ (tet10 doğrusal alanı tam temsil eder)."""
    m = structured_box(2e-3, 1e-3, 3e-3, 2, 1, 3)
    groups = {k: Group(*v) for k, v in m.groups.items()}
    model = Model3D(
        nodes=m.nodes, elements=m.elems, element_type='tet10', groups=groups,
        materials={'s': Material3D(E=200e9, nu=0.3, source='test girdisi')},
        sections={'ALL': 's'},
        bcs=(DisplacementBC('x0', 'N_X0', (0,)),
             DisplacementBC('y0', 'N_Y0', (1,)),
             DisplacementBC('z0', 'N_Z0', (2,))),
        loads=(PressureLoad('cek', 'Z1', -SIGMA),),
        steps=(Step('s', 'static', ('cek',), ('displacement', 'stress')),),
        meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
        mesh_generator=m.generator, mesh_params=m.params)
    r = solve3d.solve_static(model)
    _, idx = model.element_materials()
    alan = recover_stresses(model.nodes, model.elements, r.displacement,
                            elasticity_matrix(200e9, 0.3)[None], idx)
    return model, r, alan


class TestYontemler:
    def test_scl_eksenel_membran_kesin_egilme_sifir(self, kutu):
        model, r, _ = kutu
        s = v3.linearize_scl(model, r.displacement, (0.7e-3, 0.3e-3, 0.0),
                             (0.7e-3, 0.3e-3, 3e-3))
        assert s['vm_membrane'] == pytest.approx(SIGMA, rel=1e-9)
        assert s['vm_membrane_bending_max'] == pytest.approx(SIGMA, rel=1e-9)
        assert np.max(np.abs(s['bending_local'])) < 1e-9 * SIGMA

    def test_scl_enine_tegetsel_bilesen(self, kutu):
        """x doğrultulu SCL: σ_zz SCL'ye dik düzlemde → membran σ, eğilme 0."""
        model, r, _ = kutu
        s = v3.linearize_scl(model, r.displacement, (0.0, 0.5e-3, 1.1e-3),
                             (2e-3, 0.5e-3, 1.1e-3))
        mg = s['membrane_global_voigt']
        assert mg[2] == pytest.approx(SIGMA, rel=1e-9)
        assert s['vm_membrane_bending_max'] == pytest.approx(SIGMA, rel=1e-9)

    def test_scl_ag_disi_adli_hata(self, kutu):
        model, r, _ = kutu
        with pytest.raises(v3.Verdict3DError):
            v3.linearize_scl(model, r.displacement, (0.0, 0.0, 0.0),
                             (0.0, 0.0, 5e-3))
        with pytest.raises(v3.Verdict3DError):
            v3.linearize_scl(model, r.displacement, (1e-3,) * 3, (1e-3,) * 3)

    def test_hacim_ortalamasi_duzgun_alanda_kesin(self, kutu):
        model, _, alan = kutu
        a = v3.volume_average_von_mises(model, alan, (1e-3, 0.5e-3, 1.5e-3),
                                        0.8e-3)
        assert a['vm_average'] == pytest.approx(SIGMA, rel=1e-9)
        assert a['n_gauss_points'] > 0
        with pytest.raises(v3.Verdict3DError):
            v3.volume_average_von_mises(model, alan, (1.0, 1.0, 1.0), 1e-4)
        with pytest.raises(v3.Verdict3DError):
            v3.volume_average_von_mises(model, alan, (0, 0, 0), 0.0)

    def test_ham_tepe_satirlari_ayri_ve_hukumsuz(self, kutu):
        _, _, alan = kutu
        g, d = v3.raw_peak_rows(alan, 'thick_plate_bending')
        assert g.stress_point == 'gauss' and d.stress_point == 'node_spr'
        assert g.value == pytest.approx(float(alan.von_mises_gauss.max()))
        assert d.value == pytest.approx(float(alan.von_mises_nodal.max()))
        for s in (g, d):
            assert s.status == v3.NO_VERDICT
            assert s.reason == 'raw_peak_von_mises'


class TestSclLame:
    """RAPOR §A.3 bandı (ölçmeden önce yazıldı): V1 Lamé (3, 9, 9) ağında
    SCL membran ve membran+eğilme eşdeğer gerilmesi analitikten ≤ %0,5.
    ÖLÇÜLDÜ: +%0,015 / +%0,013."""

    def test_bant(self):
        import os
        import sys
        sys.path.insert(0, os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        from fea3d import lame_v1 as v1
        a, b, p = v1.R_I, v1.R_O, v1.P
        A, B = v1.lame_A_B()
        t = b - a
        I_r = A * t + B * (1.0 / b - 1.0 / a)
        I_t = A * t - B * (1.0 / b - 1.0 / a)
        assert I_t == pytest.approx(p * a, rel=1e-12)       # denge
        I_rt = A * (b * b - a * a) / 2.0 + B * math.log(b / a)
        s_rm, s_tm = I_r / t, I_t / t
        s_tb = 6.0 / t ** 2 * ((0.5 * t + a) * I_t - I_rt)

        def vm(sr, st):
            return math.sqrt(sr * sr + st * st - sr * st)
        model, _ = v1.model_kur(3, 9, 9)
        r = solve3d.solve_static(model)
        c = s_ = math.sqrt(0.5)
        z = 0.5 * v1.L
        s = v3.linearize_scl(model, r.displacement, (a * c, a * s_, z),
                             (b * c, b * s_, z))
        assert abs(s['vm_membrane'] / vm(s_rm, s_tm) - 1.0) <= 0.005
        beklenen = max(vm(s_rm, s_tm + s_tb), vm(s_rm, s_tm - s_tb))
        assert abs(s['vm_membrane_bending_max'] / beklenen - 1.0) <= 0.005


# ---------------------------------------------------------------------------
# Birleştirme (kural SEÇİLMEZ)
# ---------------------------------------------------------------------------
class TestBirlestirme:
    KF = {'name': 'ASME VIII-1 UG-34', 'safety_factor': 3.0,
          'verdict': 'PASS', 'source': 'structural_analysis (test girdisi)'}

    def test_varsayilan_kural_yok_ikisi_de_yayimlanir(self):
        assert v3.COMBINATION_RULE is None
        satir = _satir(value=200e6, gci=_gci_acik(0.2, 200e6))
        o = v3.combine_with_closed_form(satir, self.KF)
        assert o['both_published'] and o['combined_verdict'] is None
        assert o['combination_rule'] is None and not o['rule_decided']
        assert 'B1 §7' in o['reason']
        assert o['conflict'] is True                  # 3B FAIL ⟷ UG-34 PASS
        assert o['local_3d']['verdict'] == 'FAIL'
        assert o['closed_form']['verdict'] == 'PASS'

    @pytest.mark.parametrize('kural,beklenen', [
        ('a_local_3d_governs', 'FAIL'), ('b_minimum_sf', 'FAIL'),
        ('c_closed_form_governs', 'PASS')])
    def test_kararsiz_kural_birlesik_hukum_yazmaz(self, kural, beklenen):
        satir = _satir(value=200e6, gci=_gci_acik(0.2, 200e6))
        o = v3.combine_with_closed_form(satir, self.KF, rule=kural)
        assert o['combined_verdict'] is None and not o['rule_decided']
        assert o['combined_verdict_if_rule'] == beklenen

    def test_hukumsuz_3b_satiri(self):
        o = v3.combine_with_closed_form(
            _satir(case_class='flange_bolt_sector'), self.KF)
        assert o['combined_verdict'] is None and o['conflict'] is False
        assert o['sf_ratio_3d_over_closed_form'] is None

    def test_bicim(self):
        with pytest.raises(v3.Verdict3DError):
            v3.combine_with_closed_form({'x': 1}, self.KF)
        with pytest.raises(v3.Verdict3DError):
            v3.combine_with_closed_form(_satir(), {'name': 'UG-34'})
        with pytest.raises(v3.Verdict3DError):
            v3.combine_with_closed_form(_satir(), self.KF, rule='en_iyisi')
