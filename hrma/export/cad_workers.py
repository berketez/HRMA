"""Tam montajın katı, ağ ve çakışma işlerini yan süreçlere dağıtır.

3.1.0 (G5, 24 Ara 2026). Ölçüm: ``docs/scofield/raw/OH/V310/son-cad/``.

NEDEN. OCC çağrıları Python kilidini bırakmaz (ölçüldü: üç pompa parçası
sırayla 26,5 s, üç iş parçacığında 26,3 s). Turbopompalı sıvı motorda
işin tamamı tek çekirdekte 453 s sürüyordu; işlerin hepsi birbirinden
bağımsızdır (parça başına katı ve ağ, çift başına ortak hacim).

KURALLAR
--------
* **Sonuç havuzdan bağımsızdır.** Yan süreç aynı işlevi aynı girdiyle koşar;
  katı ``BinTools`` ikilisiyle taşınır (kayan noktalı sayı kaybı yok).
  Havuz yoksa (``active()`` ``None``) her çağıran işini kendisi yapar.
* Havuz YALNIZ montajın kendi çocuk sürecinde açılır (``api_cad``). Yan
  süreçler o sürecin grubundadır: iptal, süre ve bellek sınırı hepsini
  birlikte kapsar (``job_process``). Ana süreç ölürse yan süreç de çıkar.
* Dondurulmuş (PyInstaller) uygulamada havuz açılmaz; yayımlanan paket gömülü
  Python'dur.
* Süreç sayısı çekirdekten ve bellekten: ``worker_count``.
"""

import os
import pickle
import shutil
import sys
import tempfile
import threading

__all__ = ['CadPool', 'active', 'session', 'worker_count',
           'solid_bytes', 'solid_from_bytes']

#: Süreç sayısını elle veren ortam değişkeni (0: havuz yok).
WORKERS_ENV = 'HRMA_CAD_WORKERS'
#: En çok yan süreç: en uzun tek parça toplam işin yaklaşık yirmide biridir;
#: bundan çok süreç bekleyen süreç olur.
MAX_WORKERS = 7
#: Yan süreç başına ayrılan bellek [bayt] (sıvı ve uzay motorunda ölçülen en
#: yüksek yerleşik bellek 0,96 GB). İşin bellek sınırı da bu kadar artar.
WORKER_MEMORY_BYTES = 1024 ** 3
#: Ana montaj sürecine ve işletim sistemine bırakılan bellek [bayt].
RESERVED_MEMORY_BYTES = 8 * 1024 ** 3

_havuz = None


# ---------------------------------------------------------------------------
# Kaynaklar
# ---------------------------------------------------------------------------
def _physical_memory_bytes():
    """Makinenin belleği; okunamazsa ``None``."""
    try:
        return os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
    except (AttributeError, ValueError, OSError):
        pass
    try:
        import ctypes

        class _Durum(ctypes.Structure):
            _fields_ = [('uzunluk', ctypes.c_ulong), ('yuk', ctypes.c_ulong)] \
                + [(ad, ctypes.c_ulonglong) for ad in (
                    'toplam', 'bos', 'sayfa', 'sayfa_bos', 'sanal',
                    'sanal_bos', 'ek')]
        d = _Durum()
        d.uzunluk = ctypes.sizeof(d)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(d)):
            return int(d.toplam)
    except (AttributeError, OSError):
        pass
    return None


def worker_count(cores=None, memory_bytes=None):
    """Açılacak yan süreç sayısı; 0: iş tek süreçte sürer.

    Bir çekirdek ana sürece, bir çekirdek ekrana ve kullanıcıya kalır."""
    ham = os.environ.get(WORKERS_ENV)
    if ham is not None:
        try:
            return max(0, min(64, int(ham)))
        except ValueError:
            return 0
    if getattr(sys, 'frozen', False):
        return 0
    cores = os.cpu_count() if cores is None else cores
    memory_bytes = _physical_memory_bytes() if memory_bytes is None \
        else memory_bytes
    n = min(MAX_WORKERS, (cores or 1) - 2)
    if memory_bytes is not None:
        n = min(n, int((memory_bytes - RESERVED_MEMORY_BYTES)
                       // WORKER_MEMORY_BYTES))
    return n if n >= 2 else 0


# ---------------------------------------------------------------------------
# Katı taşıma
# ---------------------------------------------------------------------------
def solid_bytes(solid):
    """Katının BinTools ikilisi (sayılar tam)."""
    import io

    from OCP.BinTools import BinTools
    b = io.BytesIO()
    BinTools.Write_s(getattr(solid, 'wrapped', solid), b)
    return b.getvalue()


def solid_from_bytes(data):
    """``solid_bytes``ın tersi: ``build123d.Solid``."""
    import io

    from build123d import Solid
    from OCP.BinTools import BinTools
    from OCP.TopoDS import TopoDS, TopoDS_Shape
    s = TopoDS_Shape()
    BinTools.Read_s(s, io.BytesIO(data))
    return Solid(TopoDS.Solid_s(s))


# ---------------------------------------------------------------------------
# Yan süreç
# ---------------------------------------------------------------------------
_bellek = {}
_klasor = [None]


def _start_worker(folder):
    """Yan sürecin açılışı: ana süreç ölürse çık, OCC'yi önden yükle."""
    import multiprocessing as mp
    from multiprocessing.connection import wait
    _klasor[0] = folder
    ana = mp.parent_process()

    def bekci():
        wait([ana.sentinel])
        os._exit(1)
    if ana is not None:
        threading.Thread(target=bekci, daemon=True).start()
    import build123d  # noqa: F401 - ilk iş beklemesin


def load(key):
    """Havuz klasörüne yazılmış nesne; süreç başına bir kez okunur."""
    if key not in _bellek:
        with open(os.path.join(_klasor[0], key + '.pkl'), 'rb') as f:
            _bellek[key] = pickle.load(f)
    return _bellek[key]


def load_solids(key):
    """Yazılmış katı listesi (``CadPool.put_solids``)."""
    ad = 'solid:' + key
    if ad not in _bellek:
        _bellek[ad] = [solid_from_bytes(b) for b in load(key)]
    return _bellek[ad]


# ---------------------------------------------------------------------------
# Ana süreç
# ---------------------------------------------------------------------------
class CadPool:
    """Yan süreç havuzu; ``with session(n) as havuz``."""

    def __init__(self, workers, folder):
        import multiprocessing as mp
        from concurrent.futures import ProcessPoolExecutor
        self.workers = workers
        self.folder = folder
        self._sayac = 0
        self._katilar = {}
        self._ex = ProcessPoolExecutor(
            workers, mp_context=mp.get_context('spawn'),
            initializer=_start_worker, initargs=(folder,))
        # Süreçler şimdi açılsın: boyutlama sürerken OCC yüklenir.
        for _ in range(workers):
            self._ex.submit(_ready)

    def put(self, obj, name='nesne'):
        """Nesneyi yan süreçlerin okuyacağı dosyaya yazar; anahtarı döner."""
        self._sayac += 1
        key = f'{name}-{self._sayac}'
        yol = os.path.join(self.folder, key + '.pkl')
        with open(yol + '.yarim', 'wb') as f:
            pickle.dump(obj, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(yol + '.yarim', yol)
        return key

    def solids_key(self, name, solids):
        """Katı listesinin anahtarı; aynı liste bir kez yazılır."""
        kayit = self._katilar.get(id(solids))
        if kayit is None:
            key = self.put([solid_bytes(k) for k in solids], 'kati')
            # Liste tutulur: kimliği (id) başka nesneye geçmesin.
            kayit = self._katilar[id(solids)] = (key, solids, name)
        return kayit[0]

    def submit(self, fn, *args):
        return self._ex.submit(fn, *args)

    def close(self):
        self._ex.shutdown(wait=False, cancel_futures=True)
        # Bitmemiş iş (hata yolunda) klasörü tutmasın.
        for p in list((getattr(self._ex, '_processes', None) or {}).values()):
            if p.is_alive():
                p.terminate()


def _ready():
    return os.getpid()


def active():
    """Açık havuz ya da ``None``."""
    return _havuz


class session:
    """Havuzu açar ve kapatır. ``workers`` 0 ise ya da süreç açılamazsa
    ``None`` verir: iş tek süreçte sürer."""

    def __init__(self, workers):
        self.workers = workers
        self.pool = None

    def __enter__(self):
        global _havuz
        if self.workers and _havuz is None:
            klasor = tempfile.mkdtemp(prefix='hrma-cad-')
            try:
                self.pool = _havuz = CadPool(self.workers, klasor)
            except (OSError, RuntimeError, ValueError):
                shutil.rmtree(klasor, ignore_errors=True)
        return self.pool

    def __exit__(self, *hata):
        global _havuz
        if self.pool is not None:
            _havuz = None
            self.pool.close()
            shutil.rmtree(self.pool.folder, ignore_errors=True)
        return False


# ---------------------------------------------------------------------------
# İşler (yan süreçte koşar; ana süreçte de aynı işlev çağrılabilir)
# ---------------------------------------------------------------------------
def engine_part_job(models_key, part_id):
    """Motor parçasının katıları ve ilk kademe ağı (tek katıda)."""
    from hrma.export import assembly_solids, glb_export
    m = load(models_key)[part_id]
    k = assembly_solids.build_part_solid(m)
    ag = glb_export.prepare_meshes(m, k[0], (0,)) if len(k) == 1 else None
    return [solid_bytes(q) for q in k], ag


def pump_parts_job(unit_key, part_ids, placement, classes, levels):
    """Turbopompa parçaları: yerel katı, yerindeki kutu ve ağlar.

    ``part_ids`` aynı kurulum grubudur (ötelenen ikinci çark birincinin
    katısından gelir), sırası birimin sırasıdır."""
    from types import SimpleNamespace

    from hrma.export import cad_turbopump as ctp
    from hrma.export import glb_export
    from hrma.export.cad_feed_system import _transform
    unit = load(unit_key)
    secim = set(part_ids)
    alt = dict(unit, parts=[p for p in unit['parts'] if p['id'] in secim])
    yerel = ctp.build_unit_solids(alt)
    out = []
    for p, rapor in zip(alt['parts'], alt['build_report']):
        ks = yerel[p['id']]
        yerinde = [_transform(k, placement['R'], placement['t']) for k in ks]
        kose = []
        for k in yerinde:
            b = k.bounding_box(optimal=len(ks) == 1)
            kose.append([getattr(getattr(b, u), e) for u in ('min', 'max')
                         for e in 'XYZ'])
        ag = None
        if len(ks) == 1:        # yerleşimli bağlantı elemanı ve bilya ucuz
            yari = 0.5 * max(kose[0][i + 3] - kose[0][i] for i in range(3))
            ag = glb_export.prepare_meshes(SimpleNamespace(
                mesh_r=yari, family=None, cls=classes[p['id']],
                folded=False), yerinde[0], levels)
        out.append((p['id'], [solid_bytes(k) for k in ks], kose, ag, rapor))
    return out


def common_volumes_job(pairs):
    """``[(anahtar a, sıra a, anahtar b, sıra b), ...]`` → ortak hacim ve
    yüzey (``_occ_common``)."""
    from hrma.export.assembly_interference import _occ_common
    return [_occ_common(load_solids(a)[i], load_solids(b)[j])
            for a, i, b, j in pairs]


def part_pair_job(models_key, solid_keys, a, b, tol):
    """Motorun iki parçasının ortak hacmi (dilim kısaltması dahil)."""
    from hrma.export import assembly_interference, assembly_solids
    modeller = load(models_key)
    katilar = {}
    for i in (a, b):
        ks = katilar[i] = load_solids(solid_keys[i])
        if not hasattr(ks[0], 'meridian_shape'):
            assembly_solids.remember_shape_bounds(modeller[i], ks)
    return assembly_interference._occ_pair(modeller[a], modeller[b],
                                           katilar, tol)


def envelope_pair_job(unit_key, rotating, stationary):
    """Dönen parçanın süpürülen zarfı ⟷ duran parça: ortak hacim."""
    from hrma.analysis.turbopump_housing import meridional_polygons
    from hrma.export import cad_turbopump as ctp
    from hrma.export.assembly_interference import occ_common_volume
    ad = f'zarf {unit_key} {rotating}'
    if ad not in _bellek:
        unit = load(unit_key)
        pol = 'cokgen ' + unit_key
        if pol not in _bellek:
            _bellek[pol] = meridional_polygons(unit)
        isim = next(p['name'] for p in unit['parts']
                    if p['id'] == rotating)
        _bellek[ad] = ctp.swept_envelope_solids(_bellek[pol][rotating], isim)
    return float(occ_common_volume(_bellek[ad], load_solids(stationary),
                                   0.0)[0])


def solid_pair_job(a, b):
    """İki katı kümesinin ortak hacmi."""
    from hrma.export.assembly_interference import occ_common_volume
    return float(occ_common_volume(load_solids(a), load_solids(b), 0.0)[0])


def pool_check(workers=2):
    """Havuzun bu süreçte açılıp iş aldığının denetimi (sınama ve teşhis)."""
    with session(workers) as havuz:
        if havuz is None:
            return {'workers': 0, 'other_process': False}
        return {'workers': havuz.workers, 'other_process':
                havuz.submit(_ready).result() != os.getpid()}
