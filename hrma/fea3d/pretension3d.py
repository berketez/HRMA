"""Cıvata ön yük kesiti — düğüm kopyalama + bağ (V308 FEA3D-F1B2 kalem 1).

``Model3D.mpcs`` içindeki ``Pretension`` burada çözücüye bağlanır.

YÖNTEM (beyanlı: ``PRETENSION_METHOD``)
---------------------------------------
Kaynak fikir: CalculiX 2.23 kılavuzu §7.107 ``*PRE-TENSION SECTION`` (s. 577–
579; http://www.dhondt.de/ccx_2.23.pdf, 19 Kas 2026 okundu): kesit yüzeyinin
düğümleri kopyalanır, kopyalar ile asıllar arasında doğrusal MPC kurulur ve
bir referans DOF'u (bizde s) kuvveti ya da fark yer değiştirmesini taşır;
normal yüz elemanlarından DIŞA bakıyorsa pozitif değer ÇEKMEdir. ANSYS
PRETS179 aynı fikirdedir (birincil kaynaktan okunmadı).

1. Kesit = ``section_group`` yüzleri (A yanının elemanlarına ait). Normal n
   = bu yüzlerin dış normallerinin ortalaması (A → B). Yüzler ve bütün kesit
   düğümleri tek düzlemde olmalı (``PRETENSION_PLANE_REL_TOL``).
2. Kesit düğümleri (köşe + kenar ortası) kopyalanır. Kesit düğümüne değen
   her eleman ağırlık merkezinin düzleme göre yanından sınıflanır; A
   yanındakiler (yüze sahip olsun olmasın) kopyalara bağlanır. Böylece
   kılavuzdaki "yüzeyde, yüzü olmayan elemanın kenar/köşesi bulunmamalı"
   kuralının yol açtığı gerilme yığılması burada oluşmaz.
3. Bağ, düğüm çifti başına 3 satır: u_A − u_B − n·s = 0. Normal yönde fark
   yer değiştirmesi s (kısalma), teğet yönde süreklilik. s ek DOF'tur:
   kuvvet kipinde serbest + genelleştirilmiş kuvvet F_i; yer değiştirme
   kipinde s = d; kilit kipinde s = önceki adımın s'si.
4. Kesit kuvveti T = Σ_A (K u − F)_A · n (A kopyalarındaki kısıt kuvveti;
   kopyalara başka hiçbir kısıt değmez, o yüzden tektir). Kuvvet kipinde
   T = F_i bir denge kapısıdır.

ÇÖZÜMDE (``contact3d``) kopyalar ``u_A = u_B + n·s`` ile DOĞRUDAN elenir
(P dönüşümü); kesit ne kadar büyük olursa olsun MPC bileşen tavanına
takılmaz. Rijit mod kapısı artırılmış ağda bağ satırlarıyla koşar.

FAIL-CLOSED
-----------
Düzlemsel olmayan kesit, düzlemi kesen (iki yana taşan) eleman, B yanında
elemanı olmayan (dış yüz) kesit, gövdeyi ikiye ayırmayan kesit, iki kesitin
ortak düğümü; kesit düğümünde normal yönde bileşeni olan sınır koşulu,
düğüm kuvveti, aralık çifti, n'ye dik olmayan ayna normali → isimli
``PretensionError`` (sessiz düzeltme yok).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components

from hrma.fea3d.model import (CyclicSymmetry, DisplacementBC, MirrorSymmetry,
                              Model3D, NodalForceLoad, Pretension)
from hrma.fea3d.solve3d import SolverError
from hrma.fea3d.surface import face_node_ids, face_normals

__all__ = ['PRETENSION_METHOD', 'PRETENSION_PLANE_REL_TOL',
           'PRETENSION_DIRECTION_TOL', 'PRETENSION_FORCE_REL_TOL',
           'check_constraints_on_cut', 'elimination_map',
           'PretensionError', 'PretensionSection',
           'PretensionMesh', 'build_pretension_mesh', 'tie_rows',
           'section_forces']

#: Beyanlı yöntem adı (yanıtta ``info['pretension'][ad]['method']``).
PRETENSION_METHOD = 'section_node_duplication_tie'
#: Düzlemsellik kapısı (bağıl, model sınır kutusu köşegenine göre) — MPC
#: geometri kapısıyla AYNI değer (``constraints3d.MPC_GEOMETRY_REL_TOL``);
#: yapısal ağda kesit düğümü sapması ~1e-16 ölçülür.
PRETENSION_PLANE_REL_TOL = 1e-9
#: Yön kosinüsü kapısı (boyutsuz): eş düzlemli yüzlerin normalleri bu
#: tolerans içinde aynı olmalı; kesit düğümündeki sınır koşulu / ayna
#: normalinin kesit normali yönündeki bileşeni bunun üstündeyse ret.
PRETENSION_DIRECTION_TOL = 1e-9
#: Kuvvet kipinde kesit kuvveti denge kapısı: |T − F_i| ≤ tol·max(|F_i|,
#: kuvvet ölçeği). Doğrudan çözücü kalıntısı ~1e-14; CG hedefi 1e-10.
PRETENSION_FORCE_REL_TOL = 1e-7


class PretensionError(SolverError):
    """Ön yük kesiti kurulamadı (geometri, topoloji, çakışan kısıt)."""


@dataclass(frozen=True)
class PretensionSection:
    """Kurulmuş kesit. ``cut``: asıl (B yanı) düğümler; ``copy``: kopyalar
    (A yanı, artırılmış numara); ``s_index``: ek DOF sırası (0..)."""
    name: str
    kind: str
    value: float
    normal: np.ndarray
    point: np.ndarray
    cut: np.ndarray
    copy: np.ndarray
    s_index: int
    n_faces: int
    n_elements_reconnected: int


@dataclass(frozen=True)
class PretensionMesh:
    """Artırılmış ağ: ilk ``n_nodes_model`` düğüm modelinkiyle AYNI."""
    nodes: np.ndarray
    elements: np.ndarray
    sections: tuple
    n_nodes_model: int

    @property
    def n_nodes(self):
        return int(self.nodes.shape[0])

    @property
    def n_extra(self):
        return len(self.sections)

    @property
    def n_dof(self):
        return 3 * self.n_nodes + self.n_extra

    def s_dof(self, k):
        return 3 * self.n_nodes + int(k)

    def cut_mask(self):
        m = np.zeros(self.n_nodes_model, dtype=bool)
        for sec in self.sections:
            m[sec.cut] = True
        return m


def _olcek(X):
    return float(np.linalg.norm(X.max(axis=0) - X.min(axis=0))) or 1.0


def _bilesen_sayisi(E, N):
    kullanilan = np.unique(E.reshape(-1))
    r = np.repeat(E[:, 0], E.shape[1] - 1)
    c = E[:, 1:].reshape(-1)
    G = sp.coo_matrix((np.ones(r.size), (r, c)), shape=(N, N))
    n, et = connected_components(G, directed=False)
    return int(np.unique(et[kullanilan]).size)


def build_pretension_mesh(model: Model3D) -> PretensionMesh:
    """Modelin ön yük kesitlerini kurar (kopya düğümler + yeniden bağlama)."""
    X0 = model.nodes
    N0 = model.n_nodes
    E = model.elements.copy()
    tol = PRETENSION_PLANE_REL_TOL * _olcek(X0)
    yeni_dugum = []
    sonraki = N0
    kesitler = []
    kullanilan_kesit = np.zeros(N0, dtype=bool)
    onyukler = [m for m in model.mpcs if isinstance(m, Pretension)]
    bil_once = _bilesen_sayisi(E, N0)
    for k, m in enumerate(onyukler):
        yuz = model.groups[m.section_group].ids
        fn = face_node_ids(model.elements, yuz)
        cut = np.unique(fn)
        if np.any(kullanilan_kesit[cut]):
            raise PretensionError(f'{m.name}: başka bir ön yük kesitiyle '
                                  'ortak düğüm — kesitler ayrık olmalı')
        nrm = face_normals(X0, model.elements, yuz)
        n = nrm.mean(axis=0)
        uz = float(np.linalg.norm(n))
        if not uz > 0.0:
            raise PretensionError(f'{m.name}: kesit normali tanımsız '
                                  '(yüz normalleri birbirini götürüyor)')
        n = n / uz
        if float(np.max(np.linalg.norm(nrm - n, axis=1))) > \
                PRETENSION_DIRECTION_TOL:
            raise PretensionError(f'{m.name}: kesit yüzleri düzlemsel değil '
                                  'ya da yönleri tutarsız (yüz normalleri '
                                  'ortalamadan sapıyor; kesit tek düzlem ve '
                                  'tek yanlı yüzler olmalı)')
        p = X0[cut].mean(axis=0)
        sapma = np.abs((X0[cut] - p) @ n)
        if float(sapma.max()) > tol:
            kac = int(np.count_nonzero(sapma > tol))
            raise PretensionError(f'{m.name}: {kac} kesit düğümü düzlemde '
                                  'değil (en büyük '
                                  f'sapma {float(sapma.max()):.3e} m)')
        degen = np.isin(E, cut).any(axis=1)
        e_idx = np.flatnonzero(degen)
        kose = X0[model.elements[e_idx, :4]]
        yan = (kose - p) @ n                     # (k, 4)
        if np.any((yan > tol).any(axis=1) & (yan < -tol).any(axis=1)):
            raise PretensionError(f'{m.name}: kesit düzlemini kesen (iki yana '
                                  'taşan) eleman var — ağ kesite uyumlu değil')
        merkez = yan.mean(axis=1)
        a_yani = merkez < 0.0
        sahip = np.unique(yuz[:, 0])
        if not np.all(np.isin(sahip, e_idx[a_yani])):
            raise PretensionError(f'{m.name}: yüz grubunun elemanı A yanında '
                                  'değil (iç tutarsızlık)')
        if not np.any(~a_yani):
            raise PretensionError(
                f'{m.name}: kesitin B yanında eleman yok (dış yüz) — ön yük '
                'kesiti gövdenin İÇİNDE, iki yanı elemanlı bir düzlem olmalı')
        kopya = sonraki + np.arange(cut.size)
        harita = np.full(N0, -1, dtype=np.int64)
        harita[cut] = kopya
        A_el = e_idx[a_yani]
        alt = E[A_el]
        degis = harita[alt] >= 0
        alt[degis] = harita[alt[degis]]
        E[A_el] = alt
        yeni_dugum.append(X0[cut])
        sonraki += cut.size
        kullanilan_kesit[cut] = True
        bil_sonra = _bilesen_sayisi(E, sonraki)
        if bil_sonra != bil_once + 1:
            raise PretensionError(
                f'{m.name}: kesit gövdeyi ikiye ayırmıyor (bileşen sayısı '
                f'{bil_once} → {bil_sonra}); kesit yüzleri gövdenin bütün '
                'kesitini kapsamalı')
        bil_once = bil_sonra
        kesitler.append(PretensionSection(
            name=m.name, kind=m.kind, value=float(m.value), normal=n,
            point=p, cut=cut, copy=kopya, s_index=k, n_faces=int(yuz.shape[0]),
            n_elements_reconnected=int(A_el.size)))
    X = np.vstack([X0] + yeni_dugum) if yeni_dugum else X0.copy()
    return PretensionMesh(nodes=X, elements=E, sections=tuple(kesitler),
                          n_nodes_model=N0)


def check_constraints_on_cut(model: Model3D, pm: PretensionMesh, step,
                             gaps=()):
    """Kesit düğümüne değen diğer kısıt/yük kapıları (bkz. modül notu).

    Teğet yönde sınır koşulu ve n'ye dik ayna normali YALNIZ asıl (B)
    düğüme uygulanır; kopya bağ ile aynı değeri alır (u_A = u_B + n·s,
    n'ye dik bileşende s etkisi yok) — "iki kopyaya da uygula" ile özdeş."""
    if not pm.sections:
        return
    sahip = np.full(pm.n_nodes_model, -1, dtype=np.int64)
    for sec in pm.sections:
        sahip[sec.cut] = sec.s_index
    nrm = {sec.s_index: sec.normal for sec in pm.sections}
    ad = {sec.s_index: sec.name for sec in pm.sections}
    for b in model.bcs:
        if not isinstance(b, DisplacementBC):
            continue
        ids = model.groups[b.node_group].ids
        k = sahip[ids]
        for s_i in np.unique(k[k >= 0]):
            for d in b.dofs:
                if abs(nrm[s_i][d]) > PRETENSION_DIRECTION_TOL:
                    raise PretensionError(
                        f'{b.name}: {ad[s_i]} kesit düğümünde kesit normali '
                        f'yönünde bileşeni olan sınır koşulu (DOF {d}) — '
                        'hangi yana uygulanacağı belirsiz')
    for m in model.mpcs:
        if isinstance(m, MirrorSymmetry):
            ids = model.groups[m.node_group].ids
            k = sahip[ids]
            mn = m.plane_normal / np.linalg.norm(m.plane_normal)
            for s_i in np.unique(k[k >= 0]):
                if abs(float(mn @ nrm[s_i])) > PRETENSION_DIRECTION_TOL:
                    raise PretensionError(
                        f'{m.name}: ayna normali {ad[s_i]} kesit normaline '
                        'dik değil — kesit düğümünde ayna kısıtı belirsiz')
        elif isinstance(m, CyclicSymmetry):
            k = sahip[m.pairs]
            if np.any(k >= 0):
                raise PretensionError(
                    f'{m.name}: çevrimsel çift ön yük kesiti düğümüne değiyor '
                    '— bu kartta desteklenmiyor (F1c)')
    for y_ad in step.active_loads:
        y = model.load(y_ad)
        if isinstance(y, NodalForceLoad):
            if np.any(sahip[model.groups[y.node_group].ids] >= 0):
                raise PretensionError(
                    f'{y.name}: düğüm kuvveti ön yük kesiti düğümüne '
                    'değiyor — hangi yana etkidiği belirsiz')
    for g in gaps:
        if np.any(sahip[g.pairs] >= 0):
            raise PretensionError(
                f'{g.name}: aralık çifti ön yük kesiti düğümüne değiyor — '
                'hangi yana bağlı olduğu belirsiz')


def tie_rows(pm: PretensionMesh):
    """Bağ satırları (artırılmış DOF numarasıyla): u_A − u_B − n·s = 0.

    Dönüş (C csr, b, köken)."""
    sat, sut, deg, koken = [], [], [], []
    taban = 0
    for sec in pm.sections:
        k = sec.cut.size
        sdof = pm.s_dof(sec.s_index)
        for r in range(3):
            satir = taban + 3 * np.arange(k) + r
            sat += [satir, satir, satir]
            sut += [3 * sec.copy + r, 3 * sec.cut + r, np.full(k, sdof)]
            deg += [np.ones(k), -np.ones(k), np.full(k, -sec.normal[r])]
        koken += [sec.name] * (3 * k)
        taban += 3 * k
    if not taban:
        return sp.csr_matrix((0, pm.n_dof)), np.zeros(0), ()
    s = np.concatenate(sat)
    c = np.concatenate(sut)
    v = np.concatenate(deg)
    nz = v != 0.0
    C = sp.coo_matrix((v[nz], (s[nz], c[nz])), shape=(taban, pm.n_dof))
    return C.tocsr(), np.zeros(taban), tuple(koken)


def elimination_map(pm: PretensionMesh):
    """P: artırılmış DOF ← v = [u_model (3N0), s (n_extra)].

    u_A = u_B + n·s kopyalar için; diğer düğümler ve s birim."""
    N0 = pm.n_nodes_model
    nv = 3 * N0 + pm.n_extra
    sat = [np.arange(3 * N0)]
    sut = [np.arange(3 * N0)]
    deg = [np.ones(3 * N0)]
    for sec in pm.sections:
        sv = 3 * N0 + sec.s_index
        for r in range(3):
            sat += [3 * sec.copy + r]
            sut += [3 * sec.cut + r]
            deg += [np.ones(sec.cut.size)]
            if sec.normal[r] != 0.0:
                sat += [3 * sec.copy + r]
                sut += [np.full(sec.cut.size, sv)]
                deg += [np.full(sec.cut.size, sec.normal[r])]
        sat += [np.array([pm.s_dof(sec.s_index)])]
        sut += [np.array([sv])]
        deg += [np.ones(1)]
    P = sp.coo_matrix((np.concatenate(deg), (np.concatenate(sat),
                                              np.concatenate(sut))),
                      shape=(pm.n_dof, nv))
    return P.tocsr()


def section_forces(pm: PretensionMesh, r_aug):
    """Kesit kuvveti T_k = Σ_A (K u − F)_A · n (çekme pozitif)."""
    R = np.asarray(r_aug)[:3 * pm.n_nodes].reshape(-1, 3)
    return np.array([float(np.sum(R[sec.copy] @ sec.normal))
                     for sec in pm.sections])
