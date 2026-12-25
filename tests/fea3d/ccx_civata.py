"""V308 FEA3D-F1B2 kalem 4 — HRMA ↔ CalculiX: ön yük + aralık (TEK tanım).

Test (``test_ccx_civata.py``) ve ölçüm betiği
(``docs/scofield/raw/OH/V308/fea3d-f1b2/olcum/olc_ccx.py``) buradan okur.
Bantlar ccx koşmadan ÖNCE RAPOR §5'e yazıldı (commit 065afc248); burada
AYNEN durur, gevşetilmez.
"""

import numpy as np

from hrma.fea3d import ccx_run
from hrma.fea3d.contact3d import solve_steps
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.inp3d import write_inp
from hrma.fea3d.recovery3d import gauss_stresses
from tests.fea3d import civata_vakalari as cv

#: ccx'e ve HRMA ceza yoluna yazılan yay sabiti [N/m] (ccx varsayılanıyla
#: aynı mertebe; kılavuz §7.65).
K_CCX = 1e12
#: Ön kayıtlı bantlar (RAPOR §5; bant = 2 × öngörü + 2e-6).
BANT = {
    'CA': {'D': 2e-6, 'G': 2e-6, 's': 2e-6},
    'CB1': {'D': 7e-6, 'G': 7e-6, 's': 7e-6},
    'CB2': {'D': 7e-6, 'G': 7e-6, 's': 7e-6},
    'CC2': {'D': 2e-6, 'G': 2e-6},
    'CC05': {'D': 1.27e-4, 'G': 1.27e-4},
}
#: İkinci ön kayıt (RAPOR §5.1; NLGEOM'lu, küçük şekil değiştirmeli
#: girdiler; ilk bantlar §5'te DEĞİŞMEDEN durur). Bant = 2 × (2·ε_max +
#: n·σ∞/F) + 2e-6; ε_max HRMA çözümünden (ccx'ten önce) hesaplandı.
BANT.update({
    'CB1N': {'D': 1.27e-4, 'G': 1.27e-4, 's': 1.27e-4},
    'CB2N': {'D': 1.72e-4, 'G': 1.72e-4, 's': 1.72e-4},
    'CC2N': {'D': 1.2e-5, 'G': 1.2e-5},
    'CC05N': {'D': 7e-6, 'G': 7e-6},
})
#: Küçük şekil değiştirmeli girdiler (§5.1)
N_FI = 100.0          # N
N_G0 = 1.0e-7         # m
#: ccx koşusu → kıyaslanan (vaka adı, adım sonu zamanı) listesi
KOSU = {'CA': [('CA', 1.0)], 'CB': [('CB1', 1.0), ('CB2', 2.0)],
        'CC2': [('CC2', 1.0)], 'CC05': [('CC05', 1.0)],
        'CBN': [('CB1N', 1.0), ('CB2N', 2.0)], 'CC2N': [('CC2N', 1.0)],
        'CC05N': [('CC05N', 1.0)]}


def vaka(kosu):
    if kosu == 'CA':
        return cv.vaka_a('force')[0]
    if kosu in ('CB', 'CBN'):
        fi = cv.B_FI if kosu == 'CB' else N_FI
        _, ek = cv.vaka_b(fi=fi)
        return cv.vaka_b(F_A=0.5 * ek['F_sep'], fi=fi, penalty=K_CCX)[0]
    g0 = N_G0 if kosu.endswith('N') else cv.C_G0
    _, ek = cv.vaka_c(1.0, g0=g0)
    carpan = 2.0 if kosu.startswith('CC2') else 0.5
    return cv.vaka_c(carpan * ek['F_c'], g0=g0, penalty=K_CCX)[0]


def eps_max(model, r):
    """HRMA çözümünde en büyük şekil değiştirme bileşeni (Gauss)."""
    from hrma.fea3d.recovery3d import gauss_stresses as _gs
    A = r.info['augmented']
    _, idx = model.element_materials()
    anahtar, _ = model.element_materials()
    D = np.stack([np.linalg.inv(elasticity_matrix(
        model.materials[a].E, model.materials[a].nu)) for a in anahtar])
    S = _gs(A['nodes'], A['elements'], A['displacement'],
            np.stack([elasticity_matrix(model.materials[a].E,
                                        model.materials[a].nu)
                      for a in anahtar]), idx)[0]
    e = np.einsum('eij,egj->egi', D[idx], S)
    return float(np.max(np.abs(e)))


def _hrma_alani(model, r):
    anahtar, idx = model.element_materials()
    D = np.stack([elasticity_matrix(model.materials[a].E,
                                    model.materials[a].nu) for a in anahtar])
    A = r.info['augmented']
    S = gauss_stresses(A['nodes'], A['elements'], A['displacement'], D,
                       idx)[0]
    return A['displacement'], S


def karsilastir(kosu, workdir):
    """HRMA (bütün adımlar) + ccx (aynı deste); kıyaslanan her adım için
    ölçüler ve kabul."""
    model = vaka(kosu)
    deck = write_inp(model, workdir, kosu, all_steps=True)
    ccx = ccx_run.run_ccx(workdir, kosu)
    sonuclar = solve_steps(model)
    ref = deck.info.get('reference_nodes', {})
    n_dugum = deck.info.get('n_nodes_written', model.n_nodes)
    out = {'inp_bytes': deck.info['bytes'], 'ccx': {
        k: ccx[k] for k in ('wall_s', 'version', 'n_warnings')},
        'gap_sets': deck.info.get('gap_sets'), 'vakalar': {}}
    for (ad, zaman), r in zip(KOSU[kosu], sonuclar):
        U_h, S_h = _hrma_alani(model, r)
        Uc, Sc = ccx_run.read_dat(ccx['dat'], n_dugum, model.n_elems,
                                  time=zaman)
        n_a = U_h.shape[0]
        D = float(np.max(np.abs(Uc[:n_a] - U_h)) / np.max(np.abs(U_h)))
        G = float(np.max(np.abs(Sc.mean(axis=1) - S_h.mean(axis=1))) /
                  np.max(np.abs(S_h)))
        v = {'D': D, 'G': G, 'step': r.info['step']}
        if ref:
            sh = r.info['pretension_shortening'][0]
            sc = Uc[list(ref.values())[0] - 1, 0]
            v['s'] = float(abs(sc - sh) / abs(sh))
            v['s_ccx'] = float(sc)
            v['s_hrma'] = float(sh)
        if r.info.get('contact'):
            c = list(r.info['contact'].values())[0]
            v['n_active_hrma'] = int(c['active'].sum())
            v['N_total_hrma'] = c['total_force']
        v['kabul'] = {k: v[k] <= b for k, b in BANT[ad].items()}
        out['vakalar'][ad] = v
    return out
