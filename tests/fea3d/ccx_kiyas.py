"""V308 FEA3D kalem 6 — HRMA ↔ CalculiX ikinci yol karşılaştırması (TEK tanım).

Test (``test_ccx_ikinci_yol.py``) ve ölçüm betiği
(``docs/scofield/raw/OH/V308/fea3d/olcum/ccx_karsilastirma.py``) buradan
okur. Bantlar ccx koşmadan ÖNCE RAPOR §Kalem 6'ya yazıldı (commit
6bb2a9de9); burada AYNEN durur, gevşetilmez.
"""

import math
import types

import numpy as np

from hrma.fea3d import ccx_run, solve3d
from hrma.fea3d.elements_tet10 import elasticity_matrix, von_mises
from hrma.fea3d.inp3d import write_inp
from hrma.fea3d.recovery3d import recover_stresses
from tests.fea3d import lame_v1 as v1

#: Ön kayıtlı bantlar (RAPOR §Kalem 6; bant = 2 × öngörü + 2e-6).
BANT = {
    'V1': {'D': 5.9e-6, 'G': 1.9e-5, 'S1': 5e-3, 'S2': 1e-2},
    'C30': {'D': 5.5e-5, 'G': 1.8e-4, 'S1': 5e-3, 'S2': 1e-2},
}


def vaka(ad):
    if ad == 'V1':
        return v1.model_kur(*v1.bolum_sayilari(v1.H_KABUL))[0]
    if ad == 'C30':
        return v1.model_kur_sektor(3, 4, 9, math.pi / 6, kip='cyclic')[0]
    raise ValueError(ad)


def _ic_bant(model, alan_nodal):
    """σ_θ ve vM, iç yüzey orta bant (``lame_v1.kiyas`` ile aynı küme)."""
    sahte = types.SimpleNamespace(
        displacement=np.zeros((model.n_nodes, 3)))
    a = types.SimpleNamespace(nodal=alan_nodal,
                              von_mises_nodal=von_mises(alan_nodal))
    X = model.nodes
    ic = model.groups['N_INNER'].ids
    z = X[ic, 2]
    sec = ic[(z >= v1.BANT[0] * v1.L) & (z <= v1.BANT[1] * v1.L)]
    th = np.arctan2(X[sec, 1], X[sec, 0])
    c, s = np.cos(th), np.sin(th)
    S = alan_nodal[sec]
    sth = S[:, 0] * s * s + S[:, 1] * c * c - 2.0 * S[:, 3] * s * c
    k = v1.kiyas(model, sahte, a)
    return sth, a.von_mises_nodal[sec], k


def karsilastir(ad, model, workdir, hrma_sonuc=None):
    """HRMA + ccx çözümleri, bütün ölçüler (sözlük)."""
    if hrma_sonuc is None:
        hrma_sonuc = solve3d.solve_static(model)
    r = hrma_sonuc
    _, idx = model.element_materials()
    D = elasticity_matrix(v1.E, v1.NU)[None]
    spr = recover_stresses(model.nodes, model.elements, r.displacement, D,
                           idx, method='spr')
    ort = recover_stresses(model.nodes, model.elements, r.displacement, D,
                           idx, method='average')
    deck = write_inp(model, workdir, ad)
    bilgi = ccx_run.run_ccx(workdir, ad)
    U_c, S_ip = ccx_run.read_dat(bilgi['dat'], model.n_nodes, model.n_elems)
    U_f, S_nod = ccx_run.read_frd(bilgi['frd'], model.n_nodes)
    u = r.displacement
    sg = spr.gauss.mean(axis=1)
    sc = S_ip.mean(axis=1)
    st_a, vm_a = v1.sigma_theta(v1.R_I), v1.von_mises_ic()
    sth_c, vm_c, _ = _ic_bant(model, S_nod)
    sth_s, vm_s, _ = _ic_bant(model, spr.nodal)
    sth_o, vm_o, _ = _ic_bant(model, ort.nodal)
    sonuc = {
        'vaka': ad, 'n_dof': model.n_dof, 'hrma_method': r.info['method'],
        'hrma_residual_rel': r.info['residual_rel'],
        'n_equations': deck.info['n_equations'], 'inp_bytes':
        deck.info['bytes'], 'ccx': {k: bilgi[k] for k in (
            'wall_s', 'version', 'path', 'dat_bytes', 'frd_bytes',
            'n_warnings', 'warnings')},
        'D_u_max_rel': float(abs(U_c - u).max() / abs(u).max()),
        'D_frd_u_max_rel': float(abs(U_f - u).max() / abs(u).max()),
        'G_sigma_elem_mean_max_rel': float(abs(sc - sg).max() /
                                           abs(sg).max()),
        'S1_ccx_sigma_theta_max_rel_err': float(abs(sth_c / st_a - 1).max()),
        'S1_ccx_vm_max_rel_err': float(abs(vm_c / vm_a - 1).max()),
        'S2_ccx_vs_spr_sigma_theta': float(abs(sth_c - sth_s).max() / st_a),
        'S2_ccx_vs_spr_vm': float(abs(vm_c - vm_s).max() / vm_a),
        'S3_ccx_vs_avg_sigma_theta': float(abs(sth_c - sth_o).max() / st_a),
        'S3_ccx_vs_avg_vm': float(abs(vm_c - vm_o).max() / vm_a),
        'hrma_spr_sigma_theta_max_rel_err': float(abs(sth_s / st_a - 1).max()),
        'hrma_spr_vm_max_rel_err': float(abs(vm_s / vm_a - 1).max()),
        'hrma_avg_sigma_theta_max_rel_err': float(abs(sth_o / st_a - 1).max()),
        'hrma_avg_vm_max_rel_err': float(abs(vm_o / vm_a - 1).max()),
        'n_compared': int(sth_c.size),
        'u_r_inner_mean_m': {
            'hrma': float(v1.silindirsel_yer_degistirme(
                model.nodes, u)[0][model.groups['N_INNER'].ids].mean()),
            'ccx': float(v1.silindirsel_yer_degistirme(
                model.nodes, U_c)[0][model.groups['N_INNER'].ids].mean()),
            'analitik': float(v1.u_r(v1.R_I))},
    }
    b = BANT[ad]
    sonuc['bant'] = b
    sonuc['kabul'] = {
        'D': sonuc['D_u_max_rel'] <= b['D'],
        'G': sonuc['G_sigma_elem_mean_max_rel'] <= b['G'],
        'S1': max(sonuc['S1_ccx_sigma_theta_max_rel_err'],
                  sonuc['S1_ccx_vm_max_rel_err']) <= b['S1'],
        'S2': max(sonuc['S2_ccx_vs_spr_sigma_theta'],
                  sonuc['S2_ccx_vs_spr_vm']) <= b['S2'],
    }
    sonuc['_diziler'] = {'u_hrma': u, 'sigma_elem_mean_hrma': sg,
                         'deck': deck}
    return sonuc
