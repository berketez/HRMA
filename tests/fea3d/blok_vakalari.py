"""V308 FEA3D-F1C — blok ağı doğrulama vakaları: TEK tanım.

Test (``test_blok_aglari.py``) ve ölçüm betikleri
(``docs/scofield/raw/OH/V308/fea3d-f1c/olcum/k3*_*.py``, ``k4*``, ``k6*``)
buradan okur. Bantlar RAPOR "Bantlar — kalem 3, 4, 6" (ölçmeden ÖNCE,
commit ed2ccebfc); burada AYNEN durur.

DOĞRULAMA GİRDİSİ (hüküm değil, yayımlanmaz): çelik E = 200 GPa, ν = 0,3.
Flanş: hibrit plan değerleri (kalem 0) var olanlarda; planda OLMAYANLAR
yuvarlak doğrulama sayısı (t1 = t2 = 12 mm, r_o = r_b + 15 mm, k = 5 mm,
m = 7 mm — standart tablo değeri DEĞİL). Plaka: hibrit plan H03.

``PLAN_*`` sözlükleri plan v2 yapısının test kopyasıdır (kalem 0 ölçümü
``k0_plan_kod_gercegi.json``'daki hibrit/sıvı alanlarıyla aynı biçim; testler
docs/ OKUMAZ).
"""

import math

import numpy as np

from hrma.fea3d.blok_aglari import FlangeGeometry, PlateGeometry
from hrma.fea3d.model import Material3D

E = 200.0e9
NU = 0.30
CELIK = Material3D(E=E, nu=NU, source='F1C doğrulama girdisi (çelik)')
F_ON_YUK = 10.0e3          # [N] ön yük (doğrulama girdisi)
P_V4 = 10.0e6              # [Pa] V4 basıncı
Q_PLAKA = 1.0e6            # [Pa] plaka basıncı

R_BORE = 51.61453562510951e-3        # hibrit plan H01 bore / H03 yarıçap
R_B = 76.6145356251095e-3            # hibrit bolt_plan_published (assumed)
T_PLAKA = 3.0e-3                     # hibrit plan H03 kalınlık

FLANS = FlangeGeometry(
    n_bolts=8, bolt_circle_radius=R_B, bolt_diameter=8.0e-3,
    hole_diameter=9.0e-3, bearing_diameter=11.6e-3, inner_radius=R_BORE,
    outer_radius=R_B + 15.0e-3, thickness_1=12.0e-3, thickness_2=12.0e-3,
    head_height=5.0e-3, nut_height=7.0e-3,
    sources=(('n_bolts', 'plan:H14.bolt_plan_published.num_bolts'),
             ('bolt_circle_radius', 'plan:assumed:'
              'STRUCTURAL_BOLT_CIRCLE_RADIUS_RULE'),
             ('bolt_diameter', 'plan:H14.recommended_bolt_size=M8'),
             ('hole_diameter', 'standard:ISO 273 medium (bolted_joint)'),
             ('bearing_diameter', 'standard:ISO 4014 d_w (bolted_joint)'),
             ('inner_radius', 'plan:H01.geometry.profile_rz_mm'),
             ('outer_radius', 'validation input (r_b + 15 mm)'),
             ('thickness_1', 'validation input'),
             ('thickness_2', 'validation input'),
             ('head_height', 'validation input'),
             ('nut_height', 'validation input')))
#: Birleşik sektör (kalem 3) ağı — denge özdeşlikleri ağdan bağımsız;
#: SuperLU tavanının altında kalan kaba ağ.
AG_K3 = {'nq': 2, 'n_ring': 2, 'n_rad': 2, 'n_core': 2, 'n_gap': 2,
         'nz_flange': 2, 'nz_head': 2}
#: V4 (kalem 6) ağı.
AG_V4 = {'nq': 2, 'n_ring': 2, 'n_rad': 2, 'nz_flange': 2}
#: Plaka (kalem 4) ağı: pasta n = 8 (yarıçapta 16 hücre), kalınlıkta 2.
AG_PLAKA = {'n': 8, 'nz': 2}

PLAKA = PlateGeometry(R_BORE, T_PLAKA, sources=(
    ('radius', 'plan:H03.geometry.profile_rz_mm'),
    ('thickness', 'plan:H03.geometry.profile_rz_mm')))

BANT = {'denge': 1e-8, 'P1': 0.03, 'P2': 0.03, 'V4_u': 1e-8, 'V4_s': 1e-8,
        'V4_vm': 0.01}


def kirchhoff_mindlin(a=R_BORE, t=T_PLAKA, q=Q_PLAKA, E_=E, nu=NU):
    """(w_K, w_M, σ_kenar) — Roark 11.2 durum 10b + Mindlin kayma terimi."""
    D = E_ * t ** 3 / (12.0 * (1.0 - nu * nu))
    w_k = q * a ** 4 / (64.0 * D)
    w_m = w_k * (1.0 + 16.0 * t * t / (5.0 * a * a * (1.0 - nu)))
    return w_k, w_m, 0.75 * q * a * a / (t * t)


# --- plan v2 test kopyaları (kalem 0 alanları; biçim aynı) -----------------
def _dim(v, kind='solver', **k):
    return {'value': v, 'source': {'kind': kind, **k}}


PLAN_HIBRIT = {
    'schema': 'hrma.cad_assembly.v2', 'plan_signature': 'c330af5ea20c6140',
    'parts': [
        {'id': 'H01', 'geometry': {'kind': 'revolve', 'profile_axes': [
            'x', 'r'], 'profile_rz_mm': [[0.0, 51.61453562510951],
                                         [745.33, 51.61453562510951],
                                         [745.33, 56.61453562510951],
                                         [0.0, 56.61453562510951]]}},
        {'id': 'H03', 'geometry': {
            'kind': 'revolve', 'profile_axes': ['x', 'r'],
            'profile_rz_mm': [[0.0, 0.0], [3.0, 0.0],
                              [3.0, 51.61453562510951],
                              [0.0, 51.61453562510951]],
            'holes': [{'circuit': 'oxidizer', 'n': 8,
                       'd_mm': 2.437186246154434,
                       'ring_r_mm': 36.130174937576655,
                       'count_field': 'injector_design_detail.ox_circuit.'
                                      'n_orifices',
                       'diameter_field': 'injector_design_detail.ox_circuit.'
                                         'orifice_d_mm',
                       'ring_source': {'kind': 'assumed', 'rule':
                                       'INJECTOR_RING_RADIUS_FRACTIONS'}}]}},
    ],
    'not_modelled': [
        {'id': 'H12', 'reason_code': 'calc_not_available',
         'replaced_by': 'F-CAD-2'},
        {'id': 'H14', 'reason_code': 'calc_not_available',
         'replaced_by': 'F-CAD-2 / F-CAD-3', 'bolt_plan_published': {
             'num_bolts': 8, 'num_bolts_field':
                 'structural_analysis.fastener_analysis.num_bolts',
             'recommended_bolt_size': 'M8',
             'bolt_circle_radius_mm': _dim(
                 76.6145356251095, 'assumed',
                 rule='STRUCTURAL_BOLT_CIRCLE_RADIUS_RULE')}},
    ],
}

PLAN_SIVI = {
    'schema': 'hrma.cad_assembly.v2', 'plan_signature': '87c520c0862c7a06',
    'parts': [{'id': 'L05', 'geometry': {'kind': 'revolve', 'profile_rz_mm': [
        [0.0, 66.52], [266.39, 66.52], [266.39, 72.02], [0.0, 72.02]]}}],
    'not_modelled': [
        {'id': 'L01', 'reason_code': 'calc_not_available',
         'replaced_by': 'F-CAD-9',
         'reason': 'injector plate thickness is not published'},
        {'id': 'L12', 'reason_code': 'calc_not_available',
         'replaced_by': 'F-CAD-2'},
        {'id': 'L15', 'reason_code': 'calc_not_available',
         'closure_joint': {'status': 'not_sized', 'bolt_count': None}},
    ],
}


def plan_kopyasi_ozdes_mi(k0_json):
    """Ölçüm betiği için: test kopyası ⟷ gerçek plan alanları (kalem 0)."""
    h = k0_json['hybrid']['parts']
    return (math.isclose(h['H03']['geometry']['profile_rz_mm'][2][1],
                         PLAN_HIBRIT['parts'][1]['geometry']['profile_rz_mm']
                         [2][1], rel_tol=0, abs_tol=0)
            and h['H14']['bolt_plan_published']['num_bolts'] == 8
            and np.isclose(h['H14']['bolt_plan_published'][
                'bolt_circle_radius_mm']['value'], R_B * 1e3, rtol=0,
                atol=1e-12))


# ---------------------------------------------------------------------------
# Çözüm kurucuları (test + ölçüm aynı tanımı kullanır)
# ---------------------------------------------------------------------------
def k3_model(preload=F_ON_YUK):
    """Birleşik sektör: flanş 1 alt yüzü (somun halkası dışı) u_z = 0."""
    import dataclasses

    from hrma.fea3d.blok_aglari import flange_bolt_sector, flange_sector_model
    from hrma.fea3d.model import DisplacementBC
    m = flange_bolt_sector(FLANS, **AG_K3)
    G = dict(m.groups)
    G['FL1_N_DESTEK'] = ('node', np.setdiff1d(G['FL1_N_Z0'][1],
                                              G['FL1_N_NUT_SEAT'][1]))
    m = dataclasses.replace(m, groups=G)
    return flange_sector_model(
        m, CELIK, CELIK, preload_force=preload,
        bcs=(DisplacementBC('destek', 'FL1_N_DESTEK', (2,)),)), m


def k3_olc(model, r):
    T = r.info['pretension']['on_yuk']['section_force']
    N = r.info['contact']['ara_yuz']['total_force']
    a = r.info['contact']['ara_yuz']['active']
    return {'F1_T_rel': abs(T / F_ON_YUK - 1.0),
            'F2_N_rel': abs(N / F_ON_YUK - 1.0),
            'F3_Rz_rel': abs(float(r.reaction[:, 2].sum())) / F_ON_YUK,
            'n_active': int(a.sum()), 'n_pairs': int(a.size),
            'contact_iterations': r.info['contact_iterations'],
            'shortening_m': float(r.info['pretension_shortening'][0]),
            'n_dof': model.n_dof, 'method': r.info['method']}


def plaka_model():
    """Deliksiz çeyrek plaka: ayna BC (SYM_A: θ = −45° düzlemi, SYM_B:
    +45°) — pasta dilimi θ ∈ [−45°, 45°] olduğu için ayna eğik düzlemlerde
    ``MirrorSymmetry``; dış yüz (OUTER) bütün DOF tutulu; Z1'de q."""
    from hrma.fea3d.blok_aglari import injector_plate_sector
    from hrma.fea3d.model import (DisplacementBC, Group, MirrorSymmetry,
                                  Model3D, ModelInputs, ModelMeta,
                                  PressureLoad, Step)
    m = injector_plate_sector(PLAKA, **AG_PLAKA)
    h = math.pi / 4.0
    nA = (math.sin(-h), -math.cos(-h), 0.0)     # θ = −45° düzlem normali
    nB = (-math.sin(h), math.cos(h), 0.0)
    model = Model3D(
        nodes=m.nodes, elements=m.elems, element_type='tet10',
        groups={k: Group(*v) for k, v in m.groups.items()},
        materials={'celik': CELIK}, sections={'PLATE_ALL': 'celik'},
        bcs=(DisplacementBC('kenet', 'PLATE_N_OUTER', (0, 1, 2)),),
        loads=(PressureLoad('q', 'PLATE_Z1', Q_PLAKA),),
        mpcs=(MirrorSymmetry('ayna_a', 'PLATE_N_SYM_A', (0, 0, 0), nA),
              MirrorSymmetry('ayna_b', 'PLATE_N_SYM_B', (0, 0, 0), nB)),
        steps=(Step('q', 'static', ('q',), ('displacement', 'reaction')),),
        meta=ModelMeta(PLAN_HIBRIT['plan_signature'], None, None),
        inputs=ModelInputs(None), mesh_generator=m.generator,
        mesh_params=m.params)
    return model, m


def plaka_olc(model, r):
    from hrma.engines.injector_design import injector_plate_structural
    X, U, R = model.nodes, r.displacement, r.reaction
    a, t = PLAKA.radius, PLAKA.thickness
    eksen = np.flatnonzero(np.hypot(X[:, 0], X[:, 1]) <= 1e-12 * a)
    w_fe = float(np.max(np.abs(U[eksen, 2])))
    w_k, w_m, s_k = kirchhoff_mindlin()
    dis = model.groups['PLATE_N_OUTER'].ids
    th = np.arctan2(X[dis, 1], X[dis, 0])
    Rr = R[dis, 0] * np.cos(th) + R[dis, 1] * np.sin(th)
    M = float(np.sum(Rr * (X[dis, 2] - t / 2.0))) / (a * math.pi / 2.0)
    s_nom = 6.0 * abs(M) / (t * t)
    ref = injector_plate_structural(Q_PLAKA / 1e5, 2.0 * a,
                                    {'yield_strength': 1.0e9},
                                    plate_thickness_m=t)
    s_ref = ref['bending_stress_MPa'] * 1e6
    alan = math.pi * a * a / 4.0
    return {'w_fe_m': w_fe, 'w_kirchhoff_m': w_k, 'w_mindlin_m': w_m,
            'P1_w_rel_mindlin': abs(w_fe / w_m - 1.0),
            'w_rel_kirchhoff_bilgi': w_fe / w_k - 1.0,
            'sigma_nom_edge_Pa': s_nom, 'sigma_ref_Pa': s_ref,
            'sigma_closed_form_Pa': s_k,
            'P2_sigma_rel': abs(s_nom / s_ref - 1.0),
            'ref_rounding_rel': abs(s_ref / s_k - 1.0),
            'P3_Rz_rel_bilgi': float(R[:, 2].sum()) / (Q_PLAKA * alan) - 1.0,
            'n_axis_nodes': int(eksen.size), 'n_dof': model.n_dof,
            'method': r.info['method']}


def v4_modeller():
    """(sektör modeli, tam halka modeli, sektör ağı, halka ağı)."""
    from hrma.fea3d.blok_aglari import flange_ring
    from hrma.fea3d.constraints3d import cyclic_pairs_by_geometry
    from hrma.fea3d.model import (CyclicSymmetry, DisplacementBC, Group,
                                  MirrorSymmetry, Model3D, ModelInputs,
                                  ModelMeta, PressureLoad, Step)

    def kur(m, mpcs, gr):
        return Model3D(
            nodes=m.nodes, elements=m.elems, element_type='tet10',
            groups={k: Group(*v) for k, v in gr.items()},
            materials={'celik': CELIK}, sections={'FL1_ALL': 'celik'},
            bcs=(DisplacementBC('taban', 'FL1_N_Z0', (2,)),),
            loads=(PressureLoad('ic', 'FL1_INNER', P_V4),
                   PressureLoad('ust', 'FL1_MATE', P_V4)),
            mpcs=tuple(mpcs),
            steps=(Step('v4', 'static', ('ic', 'ust'),
                        ('displacement', 'stress')),),
            meta=ModelMeta(None, None, None), inputs=ModelInputs(None),
            mesh_generator=m.generator, mesh_params=m.params)
    s = flange_ring(FLANS, full=False, **AG_V4)
    o, y = (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    ciftler = cyclic_pairs_by_geometry(s.nodes, s.groups['FL1_N_SYM_A'][1],
                                       s.groups['FL1_N_SYM_B'][1],
                                       FLANS.n_bolts, o, y)
    sektor = kur(s, (CyclicSymmetry('cevrimsel', ciftler, FLANS.n_bolts, o,
                                    y),
                     MirrorSymmetry('orta', 'FL1_N_MID', o, (0, 1, 0))),
                 s.groups)
    h = flange_ring(FLANS, full=True, **AG_V4)
    gr = dict(h.groups)
    orta = np.asarray(gr['FL1_N_MID'][1])
    X = h.nodes
    tol = 1e-9 * float(np.linalg.norm(X.max(axis=0) - X.min(axis=0)))
    gr['FL1_N_Y0'] = ('node', orta[np.abs(X[orta, 1]) <= tol])
    gr['FL1_N_X0'] = ('node', orta[np.abs(X[orta, 0]) <= tol])
    halka = kur(h, (MirrorSymmetry('ayna_y', 'FL1_N_Y0', o, (0, 1, 0)),
                    MirrorSymmetry('ayna_x', 'FL1_N_X0', o, (1, 0, 0))), gr)
    return sektor, halka, s, h


def v4_olc(sektor, rs, halka, rh):
    from scipy.spatial import cKDTree

    from hrma.fea3d.elements_tet10 import von_mises
    from hrma.fea3d.recovery3d import gauss_stresses
    from hrma.fea3d.elements_tet10 import elasticity_matrix
    D = elasticity_matrix(E, NU)[None]
    _, i1 = sektor.element_materials()
    _, i2 = halka.element_materials()
    s1, _ = gauss_stresses(sektor.nodes, sektor.elements, rs.displacement,
                           D, i1)
    s2, _ = gauss_stresses(halka.nodes, halka.elements, rh.displacement, D,
                           i2)
    d, j = cKDTree(halka.nodes).query(sektor.nodes)
    c1 = sektor.nodes[sektor.elements[:, :4]].mean(axis=1)
    c2 = halka.nodes[halka.elements[:, :4]].mean(axis=1)
    de, e = cKDTree(c2).query(c1)
    vm1, vm2 = von_mises(s1).max(), von_mises(s2).max()
    return {'node_match_max_m': float(d.max()),
            'elem_match_max_m': float(de.max()),
            'V4_u_rel': float(abs(rs.displacement - rh.displacement[j]).max()
                              / abs(rh.displacement).max()),
            'V4_sigma_rel': float(abs(s1 - s2[e]).max() / abs(s2).max()),
            'V4_vm_peak_rel': float(abs(vm1 / vm2 - 1.0)),
            'vm_peak_sector_Pa': float(vm1), 'vm_peak_ring_Pa': float(vm2),
            'n_dof': {'sector': sektor.n_dof, 'ring': halka.n_dof},
            'method': {'sector': rs.info['method'],
                       'ring': rh.info['method']}}


#: V4b ccx bandı (RAPOR, öngörü ccx'ten ÖNCE commit 8938b1ee8; 2·öngörü +
#: 2e-6; öngörü D 3,33e-3 / G 5,89e-3).
BANT_CCX_V4 = {'D': 6.67e-3, 'G': 1.18e-2}


def v4_ccx(workdir):
    """V4 sektörü: HRMA ⟷ ccx 2.23 (çevrimsel + ayna → ``*EQUATION``)."""
    from hrma.fea3d import ccx_run
    from hrma.fea3d.elements_tet10 import elasticity_matrix
    from hrma.fea3d.inp3d import write_inp
    from hrma.fea3d.recovery3d import gauss_stresses
    from hrma.fea3d.solve3d import solve_static
    s, _h, _m, _mh = v4_modeller()
    r = solve_static(s)
    deck = write_inp(s, workdir, 'V4S')
    bilgi = ccx_run.run_ccx(workdir, 'V4S')
    U, S = ccx_run.read_dat(bilgi['dat'], s.n_nodes, s.n_elems)
    u = r.displacement
    _, idx = s.element_materials()
    sg, _ = gauss_stresses(s.nodes, s.elements, u,
                           elasticity_matrix(E, NU)[None], idx)
    a = sg.mean(axis=1)
    D = float(abs(U - u).max() / abs(u).max())
    G = float(abs(S.mean(axis=1) - a).max() / abs(a).max())
    return {'D_u_max_rel': D, 'G_sigma_elem_mean_max_rel': G,
            'bant': BANT_CCX_V4,
            'kabul': {'D': D <= BANT_CCX_V4['D'], 'G': G <= BANT_CCX_V4['G']},
            'n_equations': deck.info['n_equations'],
            'n_mpc_zero_dofs': deck.info['n_mpc_zero_dofs'],
            'n_dof': s.n_dof, 'inp_bytes': deck.info['bytes'],
            'ccx': {k: bilgi[k] for k in ('wall_s', 'version', 'path',
                                          'n_warnings')}}
