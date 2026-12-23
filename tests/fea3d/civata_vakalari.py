"""V308 FEA3D-F1B2 — ön yük + aralık teması analitik vakaları (TEK tanım).

Testler (``test_onyuk.py``, ``test_temas.py``, ``test_ccx_civata.py``) ve
ölçüm betikleri buradan okur. Kabul bantları ``RAPOR.md`` §3'te ÖLÇMEDEN
ÖNCE yazıldı; burada ``BANT`` olarak AYNEN durur, gevşetilmez.

BRİF SAPMASI (ana model onayı, 19 Kas): ``Material3D`` ν ∈ (0, 0,5) ister,
ν = 0 reddedilir. Bunun yerine ν > 0 + YANAL SERBEST mesnet (simetri
düzlemlerinde yalnız normal yer değiştirme, uçlarda yalnız eksenel): tek
eksenli gerilme alanı u = (−νεx, −νεy, εz) doğrusaldır, izoparametrik tet10
onu TAM temsil eder → 1B çözüm yine yuvarlama düzeyinde kesindir.

VAKALAR
-------
* (a) ``vaka_a``: tek silindir (içi boş çeyrek silindir: ilkel r_i > 0
  ister), iki uç eksenel tutulu, orta kesitte ön yük. σ_zz = F_i / A_h
  (A_h: ağın kesit alanı; analitik daire alanından farkı geometrik
  ayrıklaştırmadır, ayrıca yazılır).
* (b) ``vaka_b``: cıvata + manşon. Temaslı vakalar DÜZ yüzlü kutu ilkeliyle
  kurulur: ölçüldü (RAPOR §1), eğri silindir yüzünde düzgün çekişin tutarlı
  düğüm kuvvetlerinde köşe ağırlıkları ters işaretli (+1,6e-8 / −6,1e-7);
  temas çiftleri orada kurulursa tam 1B çözümde bazı köşe çiftleri çekme
  taşır ve Signorini onları bırakır (çözüm 1B olmaktan çıkar). Kutu yüzü
  afin olduğundan köşe ağırlığı tam 0'dır. Cıvata = çeyrek kutu (a × a),
  manşon = c katı ölçekli çeyrek kutu (kesit c²·a²), yan yana; üst bağ
  (cıvata başı ↔ manşon üstü) aynı ızgara indeksli düğüm-düğüm temas
  çiftleri, g0 = 0 (ana model onayı: rijit plaka yerine). Manşon yüzü
  cıvata yüzünün ölçekli kopyası olduğundan tutarlı düğüm kuvvetleri
  orantılıdır → bağ, 1B rijit plakayla özdeş sonuç verir.
* (c) ``vaka_c``: çubuk (çeyrek kutu) + rijit durdurucu (bütün düğümleri
  tutulu kutu), aralık g0, uca düzgün çekiş F.
"""

from __future__ import annotations

import math

import numpy as np

from hrma.fea3d.assembly3d import pressure_load
from hrma.fea3d.mesh_primitives import (structured_box,
                                        structured_cylinder_sector)
from hrma.fea3d.model import (DisplacementBC, GapPairs, Group, Material3D,
                              Model3D, ModelInputs, ModelMeta, PressureLoad,
                              Pretension, Step)
from hrma.mesh.topology import TET_FACES

#: Doğrulama girdileri (analitik vaka; malzeme değerleri ders kitabı tipik
#: çelik/alüminyum mertebesi — sonuç E'ye ORANLI karşılaştırılır, değerin
#: kendisi hükme girmez).
E_CELIK, NU_CELIK = 200e9, 0.3
E_AL, NU_AL = 70e9, 0.33
DOGRULAMA_KUNYESI = 'V308 FEA3D-F1B2 analitik doğrulama girdisi (hüküm değil)'

# (a) silindir (ilk kurgu; bant a1 eğri elemanda tutmadı → RAPOR §3.1) ve
# (a′) kare kesitli çubuk (çeyrek kutu)
A_RI, A_RO, A_L = 0.004, 0.008, 0.04
A_AG = (2, 3, 4)
A_K = 0.004
A_KAG = (2, 2, 4)
A_FI = 1.0e4          # N (çeyrek kesit)
A_D = 2.0e-5          # m (kısalma)

# (b) cıvata + manşon
B_A, B_L, B_C = 0.004, 0.03, 2.0
B_AG = (2, 2, 4)
B_FI = 1.0e4          # N (çeyrek)
B_XS = 3.0 * 0.004    # manşon kutusunun x başlangıcı (yan yana, örtüşmez)

# (c) çubuk + durdurucu
C_A, C_L, C_H, C_G0 = 0.004, 0.04, 0.008, 1.0e-5
C_AG = (2, 2, 4)

#: Ön kayıtlı kabul bantları (RAPOR §3; ÖLÇMEDEN ÖNCE yazıldı).
BANT = {'kesin': 1e-8, 'ceza_oran': 0.2, 'ceza_ust': 1e-2}

OUTS = ('displacement', 'stress', 'reaction', 'contact', 'section_force')


def kesit_yuzleri(nodes, elems, z0, ust=True, tol=1e-12):
    """z = z0 düzlemindeki yüzler; ``ust`` ise üst yandaki elemanların."""
    X = np.asarray(nodes)
    E = np.asarray(elems)
    olcek = float(np.ptp(X[:, 2])) or 1.0
    satir = []
    for f, kose in enumerate(TET_FACES):
        zk = X[E[:, list(kose)], 2]
        duz = np.all(np.abs(zk - z0) <= tol * olcek, axis=1)
        zc = X[E[:, :4], 2].mean(axis=1)
        yan = zc > z0 if ust else zc < z0
        e = np.flatnonzero(duz & yan)
        satir.append(np.stack([e, np.full_like(e, f)], axis=1))
    yuz = np.concatenate(satir, axis=0)
    return yuz[np.lexsort((yuz[:, 1], yuz[:, 0]))]


def yuz_alani(nodes, elems, yuz):
    """Ağın yüz alanı (birim basınç kuvvetinin büyüklüğü; tri6 için tam)."""
    F = pressure_load(nodes, elems, yuz, 1.0).reshape(-1, 3)
    return float(np.linalg.norm(F.sum(axis=0)))


def _model(nodes, elems, groups, materials, sections, gen, params, **kw):
    return Model3D(nodes=nodes, elements=elems, element_type='tet10',
                   groups=groups, materials=materials, sections=sections,
                   meta=ModelMeta(None, None, None),
                   inputs=ModelInputs(design_cycles=None),
                   mesh_generator=gen, mesh_params=params, **kw)


def _celik():
    return Material3D(E=E_CELIK, nu=NU_CELIK, source=DOGRULAMA_KUNYESI)


# ---------------------------------------------------------------------------
# (a) tek silindir
# ---------------------------------------------------------------------------
def vaka_a(kind='force', value=None, ust_tutulu=True, geometri='kutu',
           ag=None, onyuk=True, uc_d=None):
    """Orta kesitte ön yük. ``geometri``: 'kutu' (a′, kabul vakası) ya da
    'silindir' (a; eğri eleman, eşdeğer ön yüksüz çözümle kıyas).

    ``onyuk=False`` + ``uc_d``: ön yük YOK, üst uca u_z = uc_d (eşdeğer
    çözüm: kısalma d'li ön yüklü çözümle aynı gerilme). Dönüş (model, ek)."""
    if geometri == 'silindir':
        m = structured_cylinder_sector(A_RI, A_RO, A_L, *(ag or A_AG))
        adlar = ('N_SYM_A', 'N_SYM_B', 'N_Z0', 'N_ZL')
        A = math.pi / 4.0 * (A_RO ** 2 - A_RI ** 2)
    else:
        m = structured_box(A_K, A_K, A_L, *(ag or A_KAG))
        adlar = ('N_Y0', 'N_X0', 'N_Z0', 'N_Z1')
        A = A_K * A_K
    g = {k: Group(*v) for k, v in m.groups.items()}
    yuz = kesit_yuzleri(m.nodes, m.elems, A_L / 2.0, ust=True)
    g['KESIT'] = Group('face', yuz)
    deger = (A_FI if kind == 'force' else A_D) if value is None else value
    bcs = [DisplacementBC('sim_y', adlar[0], (1,)),
           DisplacementBC('sim_x', adlar[1], (0,)),
           DisplacementBC('alt', adlar[2], (2,))]
    if ust_tutulu:
        bcs.append(DisplacementBC('ust', adlar[3], (2,),
                                  0.0 if uc_d is None else uc_d))
    mpcs = (Pretension('onyuk', 'KESIT', kind, deger),) if onyuk else ()
    model = _model(m.nodes, m.elems, g, {'celik': _celik()}, {'ALL': 'celik'},
                   m.generator, m.params, bcs=tuple(bcs), mpcs=mpcs,
                   steps=(Step('onyuk', 'static', (), OUTS),))
    A_h = yuz_alani(m.nodes, m.elems, yuz)
    return model, {'A_h': A_h, 'A': A, 'L': A_L, 'E': E_CELIK,
                   'value': deger, 'geometri': geometri}


# ---------------------------------------------------------------------------
# (b) cıvata + manşon
# ---------------------------------------------------------------------------
def _birlestir(parcalar):
    """[(önek, Tet10Mesh)] → düğüm, eleman, gruplar (önekli), kaydırma."""
    X, E, G, kay = [], [], {}, {}
    n = 0
    for onek, m in parcalar:
        X.append(m.nodes)
        E.append(m.elems + n)
        for ad, (tur, ids) in m.groups.items():
            ids = np.asarray(ids)
            if tur == 'face':
                ids = np.stack([ids[:, 0] + sum(e.shape[0] for e in E[:-1]),
                                ids[:, 1]], axis=1)
            elif tur == 'element':
                ids = ids + sum(e.shape[0] for e in E[:-1])
            else:
                ids = ids + n
            G[onek + ad] = Group(tur, ids)
        kay[onek] = n
        n += m.nodes.shape[0]
    return np.vstack(X), np.vstack(E), G, kay


def vaka_b(F_A=None, fi=B_FI, ag=B_AG, penalty=None):
    """Cıvata + manşon; adım 1 ön yük (kuvvet), adım 2 kilit + F_A."""
    civ = structured_box(B_A, B_A, B_L, *ag)
    man = structured_box(B_C * B_A, B_C * B_A, B_L, *ag,
                         origin=(B_XS, 0.0, 0.0))
    X, E, g, kay = _birlestir([('B_', civ), ('M_', man)])
    nb = kay['M_']
    yuz = kesit_yuzleri(civ.nodes, civ.elems, B_L / 2.0, ust=True)
    g['KESIT'] = Group('face', yuz)
    i = np.asarray(civ.groups['N_Z1'][1])
    j = np.asarray(man.groups['N_Z1'][1]) + nb
    # aynı ızgara indeksi: manşon düğümü = cıvata düğümünün ölçekli kopyası
    assert np.allclose((X[j, :2] - [B_XS, 0.0]), B_C * X[i, :2], rtol=0,
                       atol=1e-15)
    gap = GapPairs('bas', np.stack([i, j], axis=1), (0.0, 0.0, -1.0), 0.0,
                   penalty_stiffness=penalty)
    loads = ()
    steps = [Step('onyuk', 'static', (), OUTS, active_gaps=True)]
    if F_A is not None:
        loads = (PressureLoad('FA', 'B_Z1', -F_A / (B_A * B_A)),)
        steps.append(Step('dis_yuk', 'static', ('FA',), OUTS,
                          active_gaps=True, pretension_mode='lock'))
    model = _model(
        X, E, g, {'celik': _celik(),
                  'al': Material3D(E=E_AL, nu=NU_AL,
                                   source=DOGRULAMA_KUNYESI)},
        {'B_ALL': 'celik', 'M_ALL': 'al'},
        'tests.fea3d.civata_vakalari.vaka_b',
        {'a': B_A, 'L': B_L, 'c': B_C, 'xs': B_XS, 'ag': list(ag)},
        bcs=(DisplacementBC('b_x', 'B_N_X0', (0,)),
             DisplacementBC('b_y', 'B_N_Y0', (1,)),
             DisplacementBC('b_z', 'B_N_Z0', (2,)),
             DisplacementBC('m_x', 'M_N_X0', (0,)),
             DisplacementBC('m_y', 'M_N_Y0', (1,)),
             DisplacementBC('m_z', 'M_N_Z0', (2,))),
        loads=loads, mpcs=(Pretension('onyuk', 'KESIT', 'force', fi),),
        gaps=(gap,), steps=tuple(steps))
    k_b = E_CELIK * B_A ** 2 / B_L
    k_p = E_AL * (B_C * B_A) ** 2 / B_L
    phi = k_b / (k_b + k_p)
    return model, {'k_b': k_b, 'k_p': k_p, 'phi': phi, 'F_i': fi,
                   'F_sep': fi / (1.0 - phi), 'i': i, 'j': j,
                   's1': fi / k_b + fi / k_p}


def b_beklenen(ek, F_A):
    """Kilit adımında 1B (rijit plaka) çözüm: cıvata kuvveti, temas
    toplamı, baş aralığı."""
    if F_A <= ek['F_sep']:
        return {'F_b': ek['F_i'] + ek['phi'] * F_A,
                'N': ek['F_i'] - (1.0 - ek['phi']) * F_A, 'gap': 0.0,
                'acik': False}
    return {'F_b': F_A, 'N': 0.0, 'gap': F_A / ek['k_b'] - ek['s1'],
            'acik': True}


# ---------------------------------------------------------------------------
# (c) çubuk + rijit durdurucu
# ---------------------------------------------------------------------------
def vaka_c(F, g0=C_G0, penalty=None, ag=C_AG):
    """Çubuk ucuna düzgün çekiş F (+z), durdurucu g0 ötede."""
    cub = structured_box(C_A, C_A, C_L, *ag)
    dur = structured_box(C_A, C_A, C_H, *ag, origin=(0.0, 0.0, C_L + g0))
    X, E, g, kay = _birlestir([('C_', cub), ('D_', dur)])
    nd = kay['D_']
    g['D_HEPSI'] = Group('node', np.arange(nd, X.shape[0]))
    i = np.asarray(cub.groups['N_Z1'][1])
    j = np.asarray(dur.groups['N_Z0'][1]) + nd
    assert np.array_equal(X[i, :2], X[j, :2])
    gap = GapPairs('durdurucu', np.stack([i, j], axis=1), (0.0, 0.0, 1.0),
                   g0, penalty_stiffness=penalty)
    model = _model(
        X, E, g, {'celik': _celik()}, {'C_ALL': 'celik', 'D_ALL': 'celik'},
        'tests.fea3d.civata_vakalari.vaka_c',
        {'a': C_A, 'L': C_L, 'h': C_H, 'g0': g0, 'ag': list(ag)},
        bcs=(DisplacementBC('c_x', 'C_N_X0', (0,)),
             DisplacementBC('c_y', 'C_N_Y0', (1,)),
             DisplacementBC('c_z', 'C_N_Z0', (2,)),
             DisplacementBC('dur', 'D_HEPSI', (0, 1, 2))),
        loads=(PressureLoad('F', 'C_Z1', -F / (C_A * C_A)),),
        gaps=(gap,),
        steps=(Step('yuk', 'static', ('F',), OUTS, active_gaps=True),))
    k = E_CELIK * C_A ** 2 / C_L
    return model, {'k': k, 'F_c': k * g0, 'g0': g0, 'i': i, 'j': j,
                   'F': F}


def c_beklenen(ek):
    F, k, g0 = ek['F'], ek['k'], ek['g0']
    if F <= ek['F_c']:
        return {'uc': F / k, 'N': 0.0}
    return {'uc': g0, 'N': F - k * g0}
