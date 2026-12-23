"""NAFEMS LE10 kalın plaka (V2) — RAPOR §A.1 ön kayıtlı bant (V308 FEA3D-F2A).

Bant ölçmeden önce yazıldı (commit d4f07fa7b): L4 (12, 24, 12) ağında
|σ_yy,SPR(D)/(−5,38 MPa) − 1| ≤ 0,02. ÖLÇÜLDÜ: −5,3442 MPa (−%0,67).
GCI (L2–L3–L4): SPR(D) converged_asymptotic (p 1,13, GCI %2,2); ham tepe
vM (çizgi desteği tekilliği) divergent — kapı kapalı (ön kayıtlı tahmin).
Süre (yüklü makinede, temkinli): üç seviye ~25 s.
"""

import pytest

from hrma.fea3d import gci3d, verdict3d
from hrma.fea3d.benchmarks import nafems_le10 as le10


@pytest.fixture(scope='module')
def merdiven():
    return [le10.solve_level(*n, keep=True) for n in le10.GCI_LEVELS]


def _gci(sev, nicelik):
    return gci3d.gci_ladder(
        [{'n_cells': s['n_elems'], 'value': s[nicelik], 'solver_ok': True,
          'residual_rel': s['residual_rel']} for s in sev], dim=3)


def test_on_kayit_sabitleri():
    """Sabitler RAPOR §A.1 ile aynı (ölçmeden önce yazılan tanım)."""
    assert le10.REF_SIGMA_YY_D == -5.38e6
    assert le10.BAND_REL == 0.02
    assert le10.LADDER == ((4, 8, 4), (6, 12, 6), (9, 18, 9), (12, 24, 12))
    assert le10.ACCEPT_LEVEL == (12, 24, 12)
    assert le10.GCI_LEVELS == le10.LADDER[1:]
    assert (le10.E, le10.NU, le10.THICKNESS, le10.PRESSURE) == \
        (210.0e9, 0.3, 0.6, 1.0e6)
    assert le10.POINT_D == (2.0, 0.0, 0.3)


def test_kabul_seviyesi_ve_D_noktasi(merdiven):
    kabul = merdiven[-1]
    assert tuple(kabul['level']) == le10.ACCEPT_LEVEL
    assert kabul['n_dof'] == 91875 and kabul['method'] == 'cg_jacobi'
    assert kabul['node_D_xyz'] == pytest.approx(list(le10.POINT_D),
                                                abs=1e-15)


def test_kabul_bandi(merdiven):
    s = merdiven[-1]['sigma_yy_D_spr_Pa']
    assert s < 0.0, s                         # üst yüzde basma
    assert abs(s / le10.REF_SIGMA_YY_D - 1.0) <= le10.BAND_REL, s


def test_gci_D_kapisi_acik(merdiven):
    g = _gci(merdiven, 'sigma_yy_D_spr_Pa')
    assert g['status3d'] == 'converged_asymptotic' and g['gate_open'], g
    # GCI_fine21 bilgi alanıdır (RAPOR §A.1: kabul ölçütü değil); ölçülen
    # %2,24 — bant genişliği %2'den büyük, RAPOR'da AÇIK.
    assert g['GCI_fine21'] > 0.0


@pytest.mark.parametrize('nicelik', ['raw_peak_vm_nodal_Pa',
                                     'raw_peak_vm_gauss_Pa'])
def test_ham_tepe_vm_kapisi_kapali(merdiven, nicelik):
    """Ön kayıtlı tahmin: dış yüz orta çizgi desteği tekil — ham tepe vM
    yakınsamaz, gci3d kapısı AÇILMAZ (ölçülen sınıf: divergent)."""
    g = _gci(merdiven, nicelik)
    assert not g['gate_open'], g
    assert g['status3d'] != gci3d.GATE_OPEN_STATUS


#: RAPOR §A.3 ön kayıtlı tahmin: dış eğri yüzdeki çizgi desteğinden geçen
#: kalınlık SCL'sinin membran + eğilme değeri yakınsar (ham tepe
#: yakınsamazken). ÖLÇÜLDÜ: 10,022 / 10,188 / 10,229 MPa, p 2,94, GCI %0,38.
SCL_DIS = ((3.25, 0.0, -0.3), (3.25, 0.0, 0.3))


@pytest.fixture(scope='module')
def scl_dis(merdiven):
    out = []
    for s in merdiven:
        model, _, r, _, _ = s['_objects']
        out.append(verdict3d.linearize_scl(model, r.displacement, *SCL_DIS))
    return out


def test_scl_tekil_destekte_kapi_acik(merdiven, scl_dis):
    g = gci3d.gci_ladder(
        [{'n_cells': s['n_elems'], 'value': c['vm_membrane_bending_max'],
          'solver_ok': True, 'residual_rel': s['residual_rel']}
         for s, c in zip(merdiven, scl_dis)])
    assert g['status3d'] == 'converged_asymptotic' and g['gate_open'], g


def test_hukum_satiri_entegrasyon(merdiven, scl_dis):
    """Gerçek LE10 çözümünde satırlar: ham tepe (Gauss + düğüm) hükümsüz;
    SCL satırı bütün kapılardan geçer ama model malzemesi NAFEMS doğrulama
    girdisi (materials_db kaydı değil) → izin verilen değer YOK (fail-closed;
    E/ν ile akma aynı kayıttan gelmeli)."""
    model, _, _, spr, _ = merdiven[-1]['_objects']
    for satir in verdict3d.raw_peak_rows(spr, 'thick_plate_bending'):
        assert satir.reason == 'raw_peak_von_mises'
    g = gci3d.gci_ladder(
        [{'n_cells': s['n_elems'], 'value': c['vm_membrane_bending_max'],
          'solver_ok': True, 'residual_rel': s['residual_rel']}
         for s, c in zip(merdiven, scl_dis)])
    satir = verdict3d.build_verdict_row(
        quantity='scl_membrane_bending_equivalent',
        value=scl_dis[-1]['vm_membrane_bending_max'],
        evaluation_method='scl_linearization',
        stress_point='element_interior', case_class='thick_plate_bending',
        gci=g, allowable=verdict3d.allowable_from_materials_db(
            'steel_4130', 2.0, 293.15),
        model_material_source=model.materials['nafems'].source)
    assert satir.status == verdict3d.NO_VERDICT
    assert satir.reason == 'allowable_unavailable', satir
