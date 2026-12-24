"""V1 Lamé doğrulama vakası — TEK tanım (test + ölçüm betiği buradan okur).

Vaka (T-2 B2 §5.2 V1 ve A1 §4 ccx ölçümüyle AYNI geometri, parametre
tutarlılığı): kalın cidarlı silindir çeyreği r_i = 50 mm, r_o = 60 mm,
L = 100 mm; iç basınç p = 10 MPa; E = 200 GPa, ν = 0,30. Sınır koşulları:
θ = 0 düzleminde u_y = 0, θ = 90° düzleminde u_x = 0 (ayna simetrisi),
z = 0'da u_z = 0, z = L serbest (açık uç: σ_z = 0).

Analitik çözüm (Timoshenko & Goodier, *Theory of Elasticity* 3. bs., §28
— kalın cidarlı silindir; depo künyesi L-1, sayfa birincil metinden bu
turda doğrulanmadı): A = p a²/(b² − a²), B = p a² b²/(b² − a²),
σ_r = A − B/r², σ_θ = A + B/r², σ_z = 0;
u_r = [(1 − ν) A r + (1 + ν) B / r] / E   (düzlem gerilme / açık uç),
ε_z = −2νA/E sabit → u_z doğrusal, z = 0 kısıtıyla UYUMLU: çözüm boy
boyunca kesin Lamé'dir, uç etkisi yoktur.
Kıyas kümesi A1 §4 ile aynı: iç yüzey düğümleri, 0,25 L ≤ z ≤ 0,75 L.

Boyut denetimi: σ [Pa] = p [Pa]·(boyutsuz yarıçap oranları); u_r [m] =
(σ [Pa]/E [Pa])·r [m]. Sayısal çapa: σ_θ(a) = p (b² + a²)/(b² − a²) =
55,4545 MPa; u_r(a) = 14,6136 µm (A1 §4 ile aynı sayılar).
"""

import math

import numpy as np

from hrma.fea3d.mesh_primitives import structured_cylinder_sector
from hrma.fea3d.model import (DisplacementBC, Group, Material3D, Model3D,
                              ModelInputs, ModelMeta, PressureLoad, Step)

R_I = 0.050      # m
R_O = 0.060      # m
L = 0.100        # m
P = 10.0e6       # Pa
E = 200.0e9      # Pa
NU = 0.30
#: Kabul (B2 §5.2 V1 + H2 brifi): h ≤ 3,5 mm ağda iç yüzey vM ve σ_θ en
#: büyük bağıl hatası ≤ %0,5; u_r en büyük bağıl hatası ≤ %0,05.
H_KABUL = 3.5e-3
VM_TOL = 5e-3
UR_TOL = 5e-4
#: Orta bant (uç etkisinden uzak; A1 §4 ile aynı tanım).
BANT = (0.25, 0.75)
#: Ağ merdiveni — ORANTILI inceltme (her yönde aynı çarpan: 1 → 2 → 3 → 4 →
#: 5; hücre şekli seviyeler arasında aynı kalır, GCI'nın şartı). Celik 2008
#: r ≥ 1,3: eleman sayısı oranının küp kökü 2 / 1,5 / 1,33 / 1,25 — son çift
#: < 1,3 olduğu için o üçlünün GCI'sı ``refinement_ok = False`` (bilgi).
MERDIVEN = ((1, 3, 3), (2, 6, 6), (3, 9, 9), (4, 12, 12), (5, 15, 15))


def lame_A_B(a=R_I, b=R_O, p=P):
    A = p * a * a / (b * b - a * a)
    return A, A * b * b


def sigma_r(r):
    A, B = lame_A_B()
    return A - B / r ** 2


def sigma_theta(r):
    A, B = lame_A_B()
    return A + B / r ** 2


def u_r(r):
    A, B = lame_A_B()
    return ((1.0 - NU) * A * r + (1.0 + NU) * B / r) / E


def von_mises_ic():
    """İç yüzeyde σ_r = −p, σ_θ, σ_z = 0 için von Mises."""
    sr, st = sigma_r(R_I), sigma_theta(R_I)
    return math.sqrt(sr * sr + st * st - sr * st)


def bolum_sayilari(h):
    """Hücre boyu ≤ h olacak en küçük (n_r, n_θ, n_z) — θ yayı dış yarıçapta."""
    return (math.ceil(round((R_O - R_I) / h, 9)),
            math.ceil(round(R_O * (math.pi / 2.0) / h, 9)),
            math.ceil(round(L / h, 9)))


def model_kur(n_r, n_theta, n_z, max_nodes=None, plan_signature=None,
              kuhn='uniform'):
    m = structured_cylinder_sector(R_I, R_O, L, n_r, n_theta, n_z,
                                   max_nodes=max_nodes, kuhn=kuhn)
    groups = {k: Group(*v) for k, v in m.groups.items()}
    model = Model3D(
        nodes=m.nodes, elements=m.elems, element_type='tet10', groups=groups,
        materials={'celik': Material3D(E=E, nu=NU,
                                       source='V1 Lamé vakası (A1 §4)')},
        sections={'ALL': 'celik'},
        bcs=(DisplacementBC('simetri_a', 'N_SYM_A', (1,)),
             DisplacementBC('simetri_b', 'N_SYM_B', (0,)),
             DisplacementBC('taban', 'N_Z0', (2,))),
        loads=(PressureLoad('ic_basinc', 'INNER', P),),
        steps=(Step('statik', 'static', ('ic_basinc',),
                    ('displacement', 'stress', 'von_mises')),),
        meta=ModelMeta(plan_signature, None, None),
        inputs=ModelInputs(design_cycles=None),
        mesh_generator=m.generator, mesh_params=m.params)
    return model, m


def kiyas(model, sonuc, alan):
    """İç yüzey orta bant düğümlerinde hata ölçüleri (sözlük)."""
    X = model.nodes
    ic = model.groups['N_INNER'].ids
    z = X[ic, 2]
    secili = ic[(z >= BANT[0] * L) & (z <= BANT[1] * L)]
    th = np.arctan2(X[secili, 1], X[secili, 0])
    c, s = np.cos(th), np.sin(th)
    U = sonuc.displacement[secili]
    ur = U[:, 0] * c + U[:, 1] * s
    S = alan.nodal[secili]
    sxx, syy, sxy = S[:, 0], S[:, 1], S[:, 3]
    sth = sxx * s * s + syy * c * c - 2.0 * sxy * s * c
    srr = sxx * c * c + syy * s * s + 2.0 * sxy * s * c
    vm = alan.von_mises_nodal[secili]
    st_a, ur_a, vm_a = sigma_theta(R_I), u_r(R_I), von_mises_ic()
    return {
        'n_nodes_compared': int(secili.size),
        'sigma_theta_max_rel_err': float(np.max(np.abs(sth / st_a - 1.0))),
        'von_mises_max_rel_err': float(np.max(np.abs(vm / vm_a - 1.0))),
        'u_r_max_rel_err': float(np.max(np.abs(ur / ur_a - 1.0))),
        'u_r_mean_rel_err': float(abs(ur.mean() / ur_a - 1.0)),
        'sigma_r_inner_max_abs_err_over_p': float(np.max(np.abs(srr + P)) / P),
        'sigma_theta_mean_Pa': float(sth.mean()),
        'von_mises_mean_Pa': float(vm.mean()),
        'u_r_mean_m': float(ur.mean()),
        'von_mises_max_Pa': float(vm.max()),
    }


#: V308 FEA3D kalem 4 — çevrimsel sektör vakası. Eksen etrafındaki rijit
#: dönme çevrimsel kısıtla KALKMAZ (u(θ+α) = R(α)u(θ) dönmeyi korur); onu
#: tek düğümde (iç yarıçap, θ0, z = 0) çevresel yer değiştirme = 0 kaldırır.
#: Kesin Lamé çözümünde u_θ ≡ 0 olduğundan bu kısıt çözümle UYUMLUDUR.
SEKTOR_EKSEN_NOKTASI = (0.0, 0.0, 0.0)
SEKTOR_EKSEN_YONU = (0.0, 0.0, 1.0)


def model_kur_sektor(n_r, n_theta, n_z, theta_span, theta0=0.0, kip='cyclic',
                     max_nodes=None, kuhn='uniform'):
    """V1 Lamé silindiri sektörü (aynı malzeme, yük, z = 0 kısıtı).

    ``kip``: ``'cyclic'`` → SYM_A ↔ SYM_B çevrimsel MPC (n = 2π/Δ tamsayı
    olmalı) + dönme düğümü; ``'mirror_mpc'`` → iki simetri yüzünde
    ``MirrorSymmetry`` (eğik düzlem); ``'mirror_bc'`` → yalnız θ0 = 0 ve
    Δ = 90° için ``DisplacementBC`` (``model_kur`` ile aynı).
    """
    from hrma.fea3d.constraints3d import cyclic_pairs_by_geometry
    from hrma.fea3d.model import CyclicSymmetry, MirrorSymmetry
    m = structured_cylinder_sector(R_I, R_O, L, n_r, n_theta, n_z,
                                   theta_span=theta_span, theta0=theta0,
                                   max_nodes=max_nodes, kuhn=kuhn)
    groups = {k: Group(*v) for k, v in m.groups.items()}
    bcs = [DisplacementBC('taban', 'N_Z0', (2,))]
    mpcs = []

    def normal(th):
        return [-math.sin(th), math.cos(th), 0.0]
    if kip == 'mirror_bc':
        if theta0 != 0.0 or abs(theta_span - math.pi / 2.0) > 1e-15:
            raise ValueError('mirror_bc yalnız θ0 = 0, Δ = 90° çeyreği içindir')
        bcs += [DisplacementBC('simetri_a', 'N_SYM_A', (1,)),
                DisplacementBC('simetri_b', 'N_SYM_B', (0,))]
    elif kip == 'mirror_mpc':
        mpcs += [MirrorSymmetry('ayna_a', 'N_SYM_A', SEKTOR_EKSEN_NOKTASI,
                                normal(theta0)),
                 MirrorSymmetry('ayna_b', 'N_SYM_B', SEKTOR_EKSEN_NOKTASI,
                                normal(theta0 + theta_span))]
    elif kip == 'cyclic':
        n_sek = round(2.0 * math.pi / theta_span)
        if abs(n_sek * theta_span - 2.0 * math.pi) > 1e-12:
            raise ValueError('çevrimsel sektör açısı 2π/n olmalı')
        ciftler = cyclic_pairs_by_geometry(
            m.nodes, m.groups['N_SYM_A'][1], m.groups['N_SYM_B'][1], n_sek,
            SEKTOR_EKSEN_NOKTASI, SEKTOR_EKSEN_YONU)
        mpcs.append(CyclicSymmetry('cevrimsel', ciftler, n_sek,
                                   SEKTOR_EKSEN_NOKTASI, SEKTOR_EKSEN_YONU))
        a = m.groups['N_SYM_A'][1]
        hedef = [R_I * math.cos(theta0), R_I * math.sin(theta0), 0.0]
        k = a[int(np.argmin(np.linalg.norm(m.nodes[a] - hedef, axis=1)))]
        groups['N_DONME'] = Group('node', np.array([k], dtype=np.int64))
        mpcs.append(MirrorSymmetry('donme', 'N_DONME', SEKTOR_EKSEN_NOKTASI,
                                   normal(theta0)))
    else:
        raise ValueError(f'bilinmeyen kip {kip!r}')
    model = Model3D(
        nodes=m.nodes, elements=m.elems, element_type='tet10', groups=groups,
        materials={'celik': Material3D(E=E, nu=NU,
                                       source='V1 Lamé vakası (A1 §4)')},
        sections={'ALL': 'celik'}, bcs=tuple(bcs),
        loads=(PressureLoad('ic_basinc', 'INNER', P),), mpcs=tuple(mpcs),
        steps=(Step('statik', 'static', ('ic_basinc',),
                    ('displacement', 'stress', 'von_mises')),),
        meta=ModelMeta(None, None, None),
        inputs=ModelInputs(design_cycles=None),
        mesh_generator=m.generator, mesh_params=m.params)
    return model, m


def silindirsel_yer_degistirme(nodes, U):
    """(u_r, u_θ, u_z) düğüm başına."""
    th = np.arctan2(nodes[:, 1], nodes[:, 0])
    c, s = np.cos(th), np.sin(th)
    return (U[:, 0] * c + U[:, 1] * s, -U[:, 0] * s + U[:, 1] * c, U[:, 2])
