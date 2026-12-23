"""3B doğrusal statik çözüm — SuperLU varsayılan, CG/GMRES ikinci yol (F1a kalem 4).

YOLLAR
------
* ``'superlu'`` (VARSAYILAN): ``scipy.sparse.linalg.spsolve`` (SuperLU,
  ``use_umfpack=False``; sütun sıralaması ``PERMC_SPEC``). Doğrudan çözüm.
* ``'cg_jacobi'``: eşlenik gradyan + Jacobi (köşegen) ön koşullayıcı. K_ff
  simetrik pozitif tanımlı olduğundan CG uygundur; ön koşullayıcı simetrik.
* ``'gmres_ilu'``: GMRES + eksik LU (``spilu``). ILU simetrik değildir
  (B2 Ş14h) — bu yüzden CG ile DEĞİL GMRES ile eşlenir.
Hiçbir yol başarısızlıkta ötekine SESSİZCE düşmez: tekil matris, yakınsamama
ya da kalıntı kapısı → isimli hata.

ÖLÇÜLEN ÖLÇEKLEME (``SOLVER_LIMITS``; işlemci süresi, verimlilik çekirdeği)
-------------------------------------------------------------------------
SuperLU 3B tet10'da hızla kötüleşir: 12,8 k DOF 5,3 s → 26,7 k 39 s → 36 k
72 s → 53,7 k 194 s (≈ N^2,4; dolgu 3B ayrıştırmanın doğası). CG + Jacobi
12,8 k 2,6 s → 68 k 17 s → 110 k 33 s → 184 k 69 s (≈ N^1,3). Yani ürün
varsayılanı (SuperLU) yalnız ~27 k DOF'a kadar bütçededir; V1 kabul ağı
(68 k) ve flanş sektörü sınıfının (T-2 A1 §3: 12–57 k) üst ucu CG yolundadır.
Varsayılan seçimi ana model kararıdır (rapor §10).

SEÇİM KURALI (ana model kararı, 19 Eki; plan §9.2; V308 FEA3D kalem 2)
---------------------------------------------------------------------
Varsayılan ``method='auto'`` BEYANLI boyut kuralıdır (``select_method``):
``model.n_dof ≤ SOLVER_MAX_DOF['superlu']`` (ölçülmüş SuperLU tavanı,
26 691) → ``'superlu'`` (doğrudan); üstü ``SOLVER_MAX_DOF['cg_jacobi']``'ye
(110 349) kadar → ``'cg_jacobi'`` (yakınsama kapılı); daha büyüğü
``SolverLimitError``. Sıra ``AUTO_ORDER``'da; tavanlar yalnız
``SOLVER_LIMITS``'ten okunur (tek yer). Yanıtın ``info``'sunda gerçekten
koşan ``method``, istenen ``method_requested``, seçim gerekçesi
``method_selection`` ve bağıl kalıntı ``residual_rel`` yer alır. CG
yakınsamazsa ``SolverNotConvergedError`` — sonuç DÖNMEZ (yayımlanmaz);
SuperLU'ya ya da kaba ağa sessiz düşüş yoktur.

KAPILAR (fail-closed)
---------------------
* DOF tavanı ``SOLVER_MAX_DOF[yöntem]`` — ÖLÇÜLMÜŞ değerdir (``SOLVER_LIMITS``;
  ölçüm betiği ve tablo ``docs/scofield/raw/OH/V31/fea3d/rapor.md`` §4).
  Aşılırsa ``SolverLimitError`` ("ağ sınırı"), toplama BAŞLAMADAN.
* Kısıtsız model, elemana bağlı olmayan düğüm ya da herhangi bir bağlı
  bileşende 6 rijit cisim modunu tutmayan kısıt kümesi → ``SolverError``
  (çözümden ÖNCE; tekil ama tutarlı sistemde doğrudan çözücü keyfi çözüm
  döndürebiliyor — ölçüldü).
* SuperLU ``MatrixRankWarning`` → ``SolverError`` (tekil).
* Kalıntı ‖K_ff u − f_f‖/‖f_f‖ > ``DIRECT_RESIDUAL_TOL`` → ``SolverError``.
* Bu kartın çözücüsü yalnız ``static`` adımı ve basınç / düğüm kuvveti /
  gövde kuvveti + yer değiştirme kısıtını uygular. Adımda aralık,
  ısıl/termoelastik iş varsa ``UnsupportedFeatureError`` (F1b-2/F3/F4).
* MPC'li model (ayna / çevrimsel) ``hrma.fea3d.constraints3d``'ye yönlenir
  (V308 FEA3D kalem 3: master-slave eleme, MPC'li rijit mod kapısı). Ön
  yük kesiti (``Pretension``) ya da aralık teması (``Step.active_gaps``)
  taşıyan adım ``hrma.fea3d.contact3d``'ye gider (V308 FEA3D-F1B2: kesit
  düğüm kopyalama + bağ, aktif küme Signorini yinelemesi; çok adımlı
  kilit için ``contact3d.solve_steps``).
"""

from __future__ import annotations

import inspect
import time
import warnings
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.sparse.csgraph import connected_components

from hrma.fea3d.assembly3d import (assemble_stiffness, body_force_load,
                                   nodal_force_load, pressure_load)
from hrma.fea3d.elements_tet10 import elasticity_matrix
from hrma.fea3d.model import (BodyForceLoad, DisplacementBC, Model3D,
                              NodalForceLoad, PressureLoad)

__all__ = [
    'SOLVER_METHODS', 'AUTO_METHOD', 'AUTO_ORDER', 'DEFAULT_METHOD',
    'select_method', 'PERMC_SPEC', 'DIRECT_RESIDUAL_TOL',
    'ITERATIVE_RTOL', 'SOLVER_BUDGET', 'SOLVER_LIMITS', 'SOLVER_MAX_DOF',
    'SolverError',
    'SolverLimitError', 'SolverNotConvergedError', 'UnsupportedFeatureError',
    'StaticResult3D', 'solve_static', 'solve_linear_system',
]

SOLVER_METHODS = ('superlu', 'cg_jacobi', 'gmres_ilu')
#: Boyuta göre beyanlı seçim (``select_method``). Ürün varsayılanı.
AUTO_METHOD = 'auto'
#: ``'auto'`` seçim sırası: ilk tavanı modeli kapsayan yöntem seçilir.
#: Doğrudan çözüm önce (kalıntısı makine hassasiyetinde, yakınsama riski
#: yok); üstü CG + Jacobi (ölçülmüş tavanı en yüksek yol). GMRES + ILU
#: ölçülen tavanı (12 789) SuperLU'nunkinden küçük olduğu için sırada YOK.
AUTO_ORDER = ('superlu', 'cg_jacobi')
DEFAULT_METHOD = AUTO_METHOD
#: SuperLU sütun sıralaması — scipy varsayılanı COLAMD. ÖLÇÜLDÜ (rapor §4,
#: 12 292 serbest DOF, işlemci süresi, yük ~33): COLAMD 7,5 s; MMD_AT_PLUS_A
#: + simetrik kip 13,9 s; COLAMD + simetrik kip 6,9 s; RCM + NATURAL 8,3 s;
#: geometrik iç içe bölme + NATURAL 16,1 s — varsayılan en iyiler arasında,
#: ek ayar getirisi ölçüm gürültüsü içinde.
PERMC_SPEC = 'COLAMD'
#: Doğrudan çözüm kalıntı kapısı (bağıl). Ölçülen SuperLU kalıntıları
#: 1e-14..1e-12 mertebesinde (rapor §4); 1e-8 yuvarlama dışı bozulmayı yakalar.
DIRECT_RESIDUAL_TOL = 1e-8
#: Yinelemeli yolların bağıl kalıntı hedefi.
ITERATIVE_RTOL = 1e-10
#: CG'de gerçek kalıntıyı hedefe indiren en çok yenileme adımı.
CG_REFINE_MAX = 5
#: GMRES/ILU ayarları (beyanlı; ölçümle seçildi — rapor §4).
ILU_DROP_TOL = 1e-5
ILU_FILL_FACTOR = 20
GMRES_RESTART = 100

#: Bütçe (B2 §2.1.1 hedefi: ≤ 60 s, ≤ 8 GB). Süre İŞLEMCİ süresidir: duvar
#: süresi paylaşılan makinenin dış yüküne bağlıdır ve ayrıca kaydedilir.
SOLVER_BUDGET = {'cpu_s': 60.0, 'peak_rss_mb': 8192.0}

_DURDU = 'işlemci süresi ölçüm tavanında (300 s) durduruldu — alt sınır'

#: ÖLÇÜLMÜŞ çözücü sınırları — ölçüm betiği
#: ``docs/scofield/raw/OH/V31/fea3d/olcum/olc_cozucu_sinirlari.py``, ham
#: çıktı aynı dizinde ``cozucu_sinirlari.json``. Ölçülmeyen tavan YAZILMAZ:
#: yöntemin ``max_dof``'u bütçeye sığan EN BÜYÜK ÖLÇÜLMÜŞ DOF'tur; bütçeye
#: sığan ölçümü olmayan yöntemin tavanı 0'dır (ürün çağrısında kullanılamaz).
SOLVER_LIMITS = {
    '_basis': ('19 Eki 2026, Apple M4 Max (14 çekirdek, 36 GB), scipy 1.13.1 '
               '/ numpy 1.26.4, BLAS 2 iş parçacığı, taskpolicy -b (arka plan '
               'QoS — verimlilik çekirdekleri), paylaşılan makine (yük '
               'ortalaması load_1min). Ağ: V1 Lamé çeyrek silindiri '
               '(tests/fea3d/lame_v1.py), yapısal Kuhn tet10. cpu_s = toplama '
               '+ yük + çözüm işlemci süresi; RSS gözcüsü 4 GB (paylaşılan '
               'makine güvenlik sınırı), işlemci gözcüsü 300 s.'),
    'budget': SOLVER_BUDGET,
    'superlu': {
        'max_dof': 26691,
        'measurements': (
            {'n_dof': 12789, 'cpu_s': 5.3, 'wall_s': 6.2, 'peak_rss_mb': 268,
             'load_1min': 46, 'within_budget': True},
            {'n_dof': 26691, 'cpu_s': 39.1, 'wall_s': 69.1, 'peak_rss_mb': 544,
             'load_1min': 46, 'within_budget': True},
            {'n_dof': 36015, 'cpu_s': 72.2, 'wall_s': 128.2, 'peak_rss_mb': 670,
             'load_1min': 47, 'within_budget': False},
            {'n_dof': 53703, 'cpu_s': 193.7, 'wall_s': 348.5,
             'peak_rss_mb': 1082, 'load_1min': 47, 'within_budget': False},
            {'n_dof': 184437, 'cpu_s': 300.0, 'wall_s': 517.0,
             'peak_rss_mb': 1317, 'load_1min': 35, 'stopped': _DURDU,
             'within_budget': False},
        ),
    },
    'cg_jacobi': {
        'max_dof': 110349,
        'measurements': (
            {'n_dof': 12789, 'cpu_s': 2.6, 'wall_s': 4.0, 'peak_rss_mb': 144,
             'load_1min': 47, 'iterations': 1569, 'within_budget': True},
            {'n_dof': 53703, 'cpu_s': 15.1, 'wall_s': 66.0, 'peak_rss_mb': 390,
             'load_1min': 45, 'iterations': 2234, 'within_budget': True},
            {'n_dof': 68145, 'cpu_s': 17.0, 'wall_s': 41.7, 'peak_rss_mb': 423,
             'load_1min': 34, 'iterations': 2008, 'within_budget': True},
            {'n_dof': 110349, 'cpu_s': 33.3, 'wall_s': 83.3, 'peak_rss_mb': 583,
             'load_1min': 34, 'iterations': 2462, 'within_budget': True},
            {'n_dof': 184437, 'cpu_s': 68.7, 'wall_s': 190.9, 'peak_rss_mb': 936,
             'load_1min': 53, 'iterations': 3037, 'within_budget': False},
        ),
    },
    'gmres_ilu': {
        'max_dof': 12789,
        'measurements': (
            {'n_dof': 12789, 'cpu_s': 4.4, 'wall_s': 7.0, 'peak_rss_mb': 221,
             'load_1min': 45, 'iterations': 6, 'within_budget': True},
            {'n_dof': 53703, 'cpu_s': 123.0, 'wall_s': 166.6, 'peak_rss_mb': 912,
             'load_1min': 35, 'iterations': 10, 'within_budget': False},
            {'n_dof': 184437, 'cpu_s': 300.0, 'wall_s': 493.0,
             'peak_rss_mb': 1175, 'load_1min': 35, 'stopped': _DURDU,
             'within_budget': False},
        ),
    },
}
#: Yöntem başına ürün DOF tavanı.
SOLVER_MAX_DOF = {m: int(SOLVER_LIMITS[m]['max_dof']) for m in SOLVER_METHODS}


def select_method(n_dof, measurement_max_dof=None):
    """``'auto'`` kuralı: (yöntem, seçim bilgisi). Tavan aşılırsa
    ``SolverLimitError`` (toplama başlamadan; ağ sınırı).

    ``measurement_max_dof`` yalnız ÖLÇÜM betiği / test içindir: sıradaki son
    yöntemin tavanı yerine geçer (tavanın üstünü ölçmek için); yöntem
    seçimi aynı kuraldır."""
    if isinstance(n_dof, bool) or not isinstance(n_dof, (int, np.integer)) \
            or n_dof < 1:
        raise SolverError(f'n_dof ≥ 1 tamsayı olmalı: {n_dof!r}')
    n = int(n_dof)
    tavanlar = {m: SOLVER_MAX_DOF[m] for m in AUTO_ORDER}
    if measurement_max_dof is not None:
        tavanlar[AUTO_ORDER[-1]] = int(measurement_max_dof)
    for m in AUTO_ORDER:
        if n <= tavanlar[m]:
            return m, {'rule': 'n_dof ≤ ölçülmüş tavan; sıra ' +
                       ' → '.join(AUTO_ORDER), 'n_dof': n,
                       'max_dof': tavanlar, 'selected': m,
                       'measurement_max_dof': measurement_max_dof}
    raise SolverLimitError(
        f'model {n} DOF — en yüksek ölçülmüş tavan '
        f'{max(tavanlar.values())} DOF ({"/".join(AUTO_ORDER)}); ağ sınırı '
        '(sahte kaba ağ yok, F5 gri + "ağ sınırı" der)')


class SolverError(RuntimeError):
    """Çözüm üretilemedi (tekil, kalıntı kapısı, kısıtsız model)."""


class SolverLimitError(SolverError):
    """Model ölçülmüş DOF tavanını aşıyor ("ağ sınırı")."""


class SolverNotConvergedError(SolverError):
    """Yinelemeli yol hedef kalıntıya inemedi."""


class UnsupportedFeatureError(SolverError):
    """Adım bu kartın çözücüsünün desteklemediği bir özellik içeriyor."""


@dataclass
class StaticResult3D:
    """Statik çözüm. ``displacement`` (N, 3) [m]; ``reaction`` (N, 3) [N]
    (yalnız sabit DOF'larda sıfırdan farklı); ``info`` yöntem, boyut, süre,
    kalıntı."""
    displacement: np.ndarray
    reaction: np.ndarray
    info: dict = field(default_factory=dict)


def _desteklenen_mi(model: Model3D, step):
    if step.kind != 'static':
        raise UnsupportedFeatureError(
            f'{step.name}: {step.kind!r} adımı bu sürümün çözücüsünde yok '
            '(F1a yalnız static; ısıl F3/F4)')
    if step.active_gaps:
        raise UnsupportedFeatureError(
            f'{step.name}: aralık teması temel çözücüde yok; '
            'hrma.fea3d.contact3d.solve_static_general kullanılır')
    if model.mpcs:
        raise UnsupportedFeatureError(
            'MPC (ön yük / çevrimsel / ayna) temel çözücüde yok; '
            'hrma.fea3d.contact3d.solve_static_general kullanılır; model '
            f'MPC taşıyor: {[m.name for m in model.mpcs]}')
    for ad in step.active_loads:
        y = model.load(ad)
        if not isinstance(y, (PressureLoad, NodalForceLoad, BodyForceLoad)):
            raise UnsupportedFeatureError(f'{ad}: {type(y).__name__} bu '
                                          'çözücüde yok')


def _kisitlar(model: Model3D, bos_izin=False):
    """(sabit DOF dizisi, değerleri). Aynı DOF'a çelişen değer → hata.

    ``bos_izin`` yalnız MPC yolu içindir: rijit modları MPC de kaldırabilir;
    yeterlilik orada MPC'li rijit mod kapısıyla denetlenir."""
    deger = {}
    for b in model.bcs:
        if not isinstance(b, DisplacementBC):
            continue
        for n in model.groups[b.node_group].ids:
            for d in b.dofs:
                k = 3 * int(n) + d
                if k in deger and deger[k] != b.value:
                    raise SolverError(f'DOF {k} için çelişen kısıt değerleri '
                                      f'({deger[k]} ve {b.value})')
                deger[k] = b.value
    if not deger and not bos_izin:
        raise SolverError('hiç yer değiştirme kısıtı yok — rijit cisim '
                          'hareketi serbest, çözüm tanımsız')
    sabit = np.array(sorted(deger), dtype=np.int64)
    return sabit, np.array([deger[k] for k in sabit], dtype=float)


#: Rijit cisim kapısı: sabit DOF'larda 6 rijit modun (ölçekli) matrisinin en
#: küçük / en büyük tekil değer oranı bu değerin altındaysa mod serbesttir.
RIGID_MODE_REL_TOL = 1e-10


def _rijit_mod_denetimi(model: Model3D, sabit: np.ndarray):
    """Her bağlı bileşende sabit DOF'lar 6 rijit modu da tutmalı.

    Tutmuyorsa K_ff tekildir; tekil ama TUTARLI yükte doğrudan çözücü
    keyfi bir çözüm döndürebilir (ölçüldü: x yönünde tek kısıtlı kutuda
    SuperLU hata vermeden küçük kalıntılı çözüm üretti) — o yüzden kısıt
    kümesi çözümden ÖNCE denetlenir.
    """
    N = model.n_nodes
    E = model.elements
    kullanilan = np.zeros(N, dtype=bool)
    kullanilan[E.reshape(-1)] = True
    if not kullanilan.all():
        raise SolverError(f'{int(np.count_nonzero(~kullanilan))} düğüm hiçbir '
                          'elemana bağlı değil — rijitliği yok, çözüm tanımsız')
    r = np.repeat(E[:, 0], E.shape[1] - 1)
    c = E[:, 1:].reshape(-1)
    G = sp.coo_matrix((np.ones(r.size), (r, c)), shape=(N, N))
    n_bilesen, etiket = connected_components(G, directed=False)
    dugum = sabit // 3
    yon = sabit % 3
    for k in range(n_bilesen):
        uye = etiket == k
        X = model.nodes[uye]
        merkez = X.mean(axis=0)
        olcek = float(np.max(np.linalg.norm(X - merkez, axis=1))) or 1.0
        sec = uye[dugum]
        R = np.zeros((int(np.count_nonzero(sec)), 6))
        if R.shape[0]:
            xs = (model.nodes[dugum[sec]] - merkez) / olcek
            d = yon[sec]
            R[np.arange(R.shape[0]), d] = 1.0
            # dönme ω_j × x'in d bileşeni
            for j in range(3):
                e = np.zeros(3)
                e[j] = 1.0
                R[:, 3 + j] = np.cross(e, xs)[np.arange(R.shape[0]), d]
            sv = np.linalg.svd(R, compute_uv=False)
            serbest_mod = int(np.count_nonzero(sv < RIGID_MODE_REL_TOL * sv[0])
                              + max(0, 6 - sv.size))
        else:
            serbest_mod = 6
        if serbest_mod:
            raise SolverError(
                f'yetersiz kısıt: bağlı bileşen {k} ({int(uye.sum())} düğüm) '
                f'için {serbest_mod} rijit cisim modu serbest — K_ff tekil, '
                'çözüm tanımsız')


def _rtol_adi():
    imza = inspect.signature(spla.cg).parameters
    return 'rtol' if 'rtol' in imza else 'tol'


def solve_linear_system(A, b, method='superlu'):
    """K_ff u = f_f. Dönüş (u, bilgi). Hata → isimli istisna.

    ``method`` somut bir yol olmalı (``SOLVER_METHODS``); ``'auto'``
    çözümü ``solve_static`` model DOF'una göre verir."""
    if method not in SOLVER_METHODS:
        raise SolverError(f'bilinmeyen yöntem {method!r}; {SOLVER_METHODS}')
    bilgi = {'method': method}
    t0 = time.perf_counter()
    if method == 'superlu':
        with warnings.catch_warnings():
            warnings.simplefilter('error', spla.MatrixRankWarning)
            try:
                u = spla.spsolve(A.tocsc(), b, permc_spec=PERMC_SPEC,
                                 use_umfpack=False)
            except (spla.MatrixRankWarning, RuntimeError) as exc:
                raise SolverError(f'SuperLU: tekil ya da bozuk matris ({exc})'
                                  ) from exc
        bilgi['permc_spec'] = PERMC_SPEC
    else:
        sayac = {'n': 0}

        def say(_):
            sayac['n'] += 1
        kw = {_rtol_adi(): ITERATIVE_RTOL, 'atol': 0.0}
        if method == 'cg_jacobi':
            d = A.diagonal()
            if np.any(d <= 0.0):
                raise SolverError('Jacobi: köşegende pozitif olmayan terim')
            M = spla.LinearOperator(A.shape, matvec=lambda x: x / d)
            u, durum = spla.cg(A, b, M=M, maxiter=20 * A.shape[0],
                               callback=say, **kw)
            # Kalıntı yenileme: CG'nin ÖZYİNELEMELİ kalıntısı 1e-10'a inse de
            # gerçek kalıntı b − A u yuvarlamayla geride kalabilir (ince
            # plaka, ince ağ: 1,4e-9 ölçüldü). Kapı gevşetilmez; gerçek
            # kalıntı sağ taraf yapılıp düzeltme çözülür (yinelemeli
            # iyileştirme; Higham, Accuracy and Stability of Numerical
            # Algorithms, 2. bs., Böl. 12).
            nb0 = float(np.linalg.norm(b))
            yenileme = 0
            while durum == 0 and nb0 > 0.0 and yenileme < CG_REFINE_MAX:
                r = b - A @ u
                oran = float(np.linalg.norm(r)) / nb0
                if oran <= ITERATIVE_RTOL:
                    break
                kw2 = {_rtol_adi(): max(0.1 * ITERATIVE_RTOL / oran, 1e-12),
                       'atol': 0.0}
                d_u, durum = spla.cg(A, r, M=M, maxiter=20 * A.shape[0],
                                     callback=say, **kw2)
                yeni = u + d_u
                if not np.linalg.norm(b - A @ yeni) < np.linalg.norm(r):
                    break                  # ulaşılabilir doğruluk tabanı
                u = yeni
                yenileme += 1
            bilgi['refinements'] = yenileme
        else:
            try:
                ilu = spla.spilu(A.tocsc(), drop_tol=ILU_DROP_TOL,
                                 fill_factor=ILU_FILL_FACTOR)
            except RuntimeError as exc:
                raise SolverError(f'ILU kurulamadı: {exc}') from exc
            M = spla.LinearOperator(A.shape, matvec=ilu.solve)
            u, durum = spla.gmres(A, b, M=M, restart=GMRES_RESTART,
                                  maxiter=50, callback=say,
                                  callback_type='pr_norm', **kw)
            bilgi.update(ilu_drop_tol=ILU_DROP_TOL,
                         ilu_fill_factor=ILU_FILL_FACTOR,
                         gmres_restart=GMRES_RESTART)
        bilgi['iterations'] = sayac['n']
        if durum != 0:
            raise SolverNotConvergedError(
                f'{method}: {sayac["n"]} yinelemede hedef kalıntı '
                f'{ITERATIVE_RTOL:g}\'ye inilemedi (durum {durum})')
    bilgi['time_solve_s'] = time.perf_counter() - t0
    if not np.all(np.isfinite(u)):
        raise SolverError(f'{method}: çözümde NaN/sonsuz')
    nb = np.linalg.norm(b)
    kalinti = float(np.linalg.norm(A @ u - b) / nb) if nb > 0 else \
        float(np.linalg.norm(A @ u))
    bilgi['residual_rel'] = kalinti
    sinir = DIRECT_RESIDUAL_TOL if method == 'superlu' else 10.0 * ITERATIVE_RTOL
    if not kalinti <= sinir:
        raise SolverError(f'{method}: bağıl kalıntı {kalinti:.3e} > {sinir:g}')
    return u, bilgi


def assemble_model(model: Model3D):
    """(K CSR, malzeme D listesi, eleman→malzeme) — kısıt uygulanmamış."""
    anahtar, idx = model.element_materials()
    D_list = np.stack([elasticity_matrix(model.materials[k].E,
                                         model.materials[k].nu)
                       for k in anahtar])
    K = assemble_stiffness(model.nodes, model.elements, (D_list, idx))
    return K, D_list, idx


def load_vector(model: Model3D, step) -> np.ndarray:
    F = np.zeros(model.n_dof)
    for ad in step.active_loads:
        y = model.load(ad)
        if isinstance(y, PressureLoad):
            F += pressure_load(model.nodes, model.elements,
                               model.groups[y.face_group].ids, y.pressure)
        elif isinstance(y, NodalForceLoad):
            F += nodal_force_load(model.n_nodes,
                                  model.groups[y.node_group].ids, y.force)
        else:
            F += body_force_load(model.nodes, model.elements,
                                 model.groups[y.element_group].ids,
                                 y.force_density)
    return F


def solve_static(model: Model3D, step_name=None, method=DEFAULT_METHOD,
                 max_dof=None) -> StaticResult3D:
    """``static`` adımını çözer. ``step_name`` yoksa ilk adım.

    ``max_dof`` yalnız ÖLÇÜM betiği içindir (tavanı ölçmek için tavanın
    üstüne çıkmak gerekir); ürün çağrısı vermez → ``SOLVER_MAX_DOF``.
    """
    if not isinstance(model, Model3D):
        raise SolverError('model bir Model3D olmalı')
    step = model.steps[0] if step_name is None else model.step(step_name)
    if model.mpcs or step.active_gaps:
        from hrma.fea3d.constraints3d import solve_static_mpc
        return solve_static_mpc(model, step.name, method, max_dof)
    _desteklenen_mi(model, step)
    istenen = method
    secim = None
    if method == AUTO_METHOD:
        method, secim = select_method(model.n_dof, max_dof)
    if method not in SOLVER_METHODS:
        raise SolverError(f'bilinmeyen yöntem {method!r}; '
                          f'{(AUTO_METHOD,) + SOLVER_METHODS}')
    tavan = SOLVER_MAX_DOF[method] if max_dof is None else int(max_dof)
    if model.n_dof > tavan:
        raise SolverLimitError(
            f'model {model.n_dof} DOF — {method} için ölçülmüş tavan {tavan} '
            'DOF; ağ sınırı (sahte kaba ağ yok, F5 gri + "ağ sınırı" der)')
    t0 = time.perf_counter()
    K, _, _ = assemble_model(model)
    t_top = time.perf_counter() - t0
    F = load_vector(model, step)
    sabit, deger = _kisitlar(model)
    _rijit_mod_denetimi(model, sabit)
    serbest = np.setdiff1d(np.arange(model.n_dof), sabit, assume_unique=True)
    u = np.zeros(model.n_dof)
    u[sabit] = deger
    K_ff = K[serbest][:, serbest]
    f_f = F[serbest] - (K[serbest][:, sabit] @ deger if np.any(deger) else 0.0)
    u_f, bilgi = solve_linear_system(K_ff, f_f, method=method)
    u[serbest] = u_f
    R = K @ u - F
    R[serbest] = 0.0
    bilgi.update({'method_requested': istenen, 'method_selection': secim,
                  'step': step.name, 'n_dof': model.n_dof,
                  'n_free': int(serbest.size), 'n_fixed': int(sabit.size),
                  'nnz': int(K.nnz), 'time_assembly_s': t_top,
                  'mesh_signature': model.mesh_signature_computed})
    return StaticResult3D(displacement=u.reshape(-1, 3),
                          reaction=R.reshape(-1, 3), info=bilgi)
