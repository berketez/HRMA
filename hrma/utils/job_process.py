"""Uzun hesabı ayrı süreçte koşturur ve gerçekten durdurabilir (kart H1-e).

NEDEN. ``job_runner`` iş parçacığı kullanıyor ve CPython'da iş parçacığı
öldürülemez: süresi dolan ya da iptal edilen CFD/FEA/OCC hesabı arka planda
koşmaya devam eder, çekirdeği ve belleği tutar (``job_runner`` belge dizesi
bunu açıkça beyan ediyor). Burada iş kendi süreç grubunda koşar; süre, bellek
ve iptal sınırı işletim sistemi düzeyinde uygulanır.

SÖZLEŞME.

- İş, ``'paket.modul:islev'`` adıyla verilir; anahtar sözcük argümanları ve
  dönüş değeri JSON'a yazılabilir olmalıdır (numpy dizileri listeye çevrilir).
  Büyük veri dosyaya yazılıp yolu döndürülür. Pickle kullanılmaz.
- İşlev imzasında ``progress`` varsa ``progress(stage, done=None, total=None,
  detail=None)`` geri çağrısı verilir. YÜZDE UYDURULMAZ: kesir yalnız iş
  gerçek bir sayaç bildirirse (``done`` ve ``total``) hesaplanır; süreden
  kestirim yapılmaz. Sayaç yoksa kesir ``None``dır.
- Süre sınırı ZORUNLU bağımsız değişkendir; varsayılanı yoktur.
- Sonucun geçerliliği bu modülün konusu değildir: ``done`` yalnız "iş bitti"
  demektir. Hüküm ``result_validity`` ile kurulur.

TEMİZ ÖLDÜRME, iki yönde.

- Ana süreç işi öldürür: POSIX'te ``killpg`` (önce SIGTERM, ``grace_s`` sonra
  SIGKILL), Windows'ta Job Object. Torunlar da (yerel çözücü ikilisi) gruba
  dâhildir. Kendi oturumunu açan (``setsid``) torun gruptan çıkar; işler
  bunu yapmamalıdır.
- Ana süreç ölürse iş de ölür: uygulama kapanışı ``os._exit`` ile olduğundan
  ``atexit`` çalışmaz. Çocuğun standart girişi ana sürece bağlı bir borudur;
  boru kapanınca POSIX'te küçük bir kabuk bekçisi bütün grubu öldürür (iş
  GIL'i bırakmayan bir C çağrısında olsa bile), Windows'ta Job Object'in
  KILL_ON_JOB_CLOSE bayrağı aynı işi görür.

PAKET. Yayımlanan uygulama gömülü Python'dur (``sys.executable`` gerçek
yorumlayıcı; ``libs/`` yolu çalışırken eklenir), bu yüzden ``sys.path`` işe
dosyayla taşınır: Windows gömülü Python'u ``._pth`` nedeniyle ``PYTHONPATH``
okumaz. PyInstaller ile dondurulmuş bir uygulamada ``sys.executable``
uygulamanın kendisidir; giriş betiği ilk satırda ``dispatch_child()``
çağırmalıdır. Çağırmadıysa iş BAŞLATILMAZ: yoksa her iş uygulamanın yeni bir
penceresini açardı.

Modül yalnız standart kitaplığa ve ``job_runner``a dayanır; ağır ithalat
yapmaz.
"""

import ctypes
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback

from hrma import BLAS_THREAD_ENV_VARS
from hrma.utils.job_runner import (JobCancelled, STATE_CANCELLED, STATE_DONE,
                                   STATE_ERROR, STATE_RUNNING)

# Ortak durum adları kuyruktan gelir; aşağıdaki üçü yalnız süreç düzeyinde
# ayırt edilebilir (kuyruk bunları 'error' olarak görür, kod raporda durur).
STATE_TIMED_OUT = 'timed_out'
STATE_MEMORY_LIMIT = 'memory_limit_exceeded'
STATE_CRASHED = 'crashed'                   # süreç sonuç bırakmadan öldü
PROCESS_END_STATES = (STATE_DONE, STATE_ERROR, STATE_CANCELLED,
                      STATE_TIMED_OUT, STATE_MEMORY_LIMIT, STATE_CRASHED)

CHILD_FLAG = '--hrma-job-child'

#: SIGTERM ile SIGKILL arası bekleme (s).
DEFAULT_GRACE_S = 2.0
#: Gözcünün yoklama aralığı (s): süreç bitişi, iptal, süre, ilerleme satırı.
_POLL_S = 0.05
#: Bellek ölçüm aralığı (s); ölçüm sistem çağrısıdır, alt süreç açmaz.
_MEMORY_POLL_S = 0.25
#: SIGKILL sonrası grubun boşalması için beklenen en uzun süre (s).
_REAP_WAIT_S = 5.0
#: Bellekte tutulan ilerleme satırı sayısı (eskiler düşer, sayaç düşmez).
_PROGRESS_KEPT = 200
#: Hata raporuna giren günlük kuyruğu (bayt).
_LOG_TAIL_BYTES = 8000
#: İşin günlüğü diskte en çok bu kadar yer tutar (bayt; HRMA seçimi): saatlerce
#: süren bir çözücünün yinelenen uyarıları diski doldurmasın.
_LOG_LIMIT_BYTES = 32 * 1024 ** 2
#: Çocuk içi süre bekçisinin payı (s): asıl sınırı ana süreç uygular, bu
#: yalnız ana sürecin de çocuğun da kilitlendiği durumun son çaresidir.
_CHILD_WATCHDOG_MARGIN_S = 30.0

#: BLAS'ın okuduğu adlar tek yerde (``hrma/__init__.py``); burada ötekiler eklenir.
_THREAD_VARIABLES = BLAS_THREAD_ENV_VARS + (
    'MKL_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'NUMBA_NUM_THREADS')

_WINDOWS = os.name == 'nt'

# Yorumlayıcıyı işe hazırlayan önyükleme. ``-P`` ile koşar: çalışma dizini
# (kullanıcının Belgeler/HRMA klasörü) modül arama yoluna girmez.
_BOOTSTRAP = (
    'import json,sys;'
    's=json.load(open(sys.argv[1],encoding="utf-8"));'
    'sys.path[:]=s["sys_path"];'
    'from hrma.utils.job_process import child_main;'
    'child_main(sys.argv[1])')

_frozen_hook_ready = False


class JobProcessError(RuntimeError):
    """İş sonuç üretmedi. ``code`` bir durum adıdır, ``report`` tam kayıt."""

    def __init__(self, code, message, report=None):
        super().__init__(message)
        self.code = code
        self.report = report or {}


# ---------------------------------------------------------------------------
# Bellek ölçümü (süreç grubu toplamı, bayt)
# ---------------------------------------------------------------------------
class _RusageInfoV0(ctypes.Structure):
    # <sys/resource.h> struct rusage_info_v0
    _fields_ = [('ri_uuid', ctypes.c_uint8 * 16)] + [
        (name, ctypes.c_uint64) for name in (
            'ri_user_time', 'ri_system_time', 'ri_pkg_idle_wkups',
            'ri_interrupt_wkups', 'ri_pageins', 'ri_wired_size',
            'ri_resident_size', 'ri_phys_footprint',
            'ri_proc_start_abstime', 'ri_proc_exit_abstime')]


_PROC_PGRP_ONLY = 2     # <sys/proc_info.h>
_RUSAGE_INFO_V0 = 0     # <sys/resource.h>
_libproc = None


def _darwin_group_pids(pgid):
    global _libproc
    if _libproc is None:
        _libproc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    buffer = (ctypes.c_int * 4096)()
    size = _libproc.proc_listpids(_PROC_PGRP_ONLY, ctypes.c_uint32(pgid),
                                  buffer, ctypes.sizeof(buffer))
    return [p for p in buffer[:max(0, size) // ctypes.sizeof(ctypes.c_int)]
            if p > 0]


def _linux_group_pids(pgid):
    found = []
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        try:
            with open(f'/proc/{name}/stat', encoding='ascii',
                      errors='replace') as handle:
                fields = handle.read().rpartition(')')[2].split()
        except OSError:
            continue
        # ')' sonrası: durum, ppid, pgrp, ... ; zombi bellek tutmaz.
        if fields[0] != 'Z' and int(fields[2]) == pgid:
            found.append(int(name))
    return found


def group_pids(pgid):
    """Süreç grubunun canlı üyeleri; platform ölçemiyorsa ``None``."""
    if sys.platform == 'darwin':
        return _darwin_group_pids(pgid)
    if sys.platform.startswith('linux'):
        return _linux_group_pids(pgid)
    return None


def group_memory_bytes(pgid):
    """Grubun bellek toplamı; ölçülemiyorsa ``None``.

    macOS'ta ``ri_phys_footprint`` (Etkinlik İzleyicisi'nin "Bellek" sayısı;
    sıkıştırılmış sayfaları da sayar), Linux'ta yerleşik küme.
    """
    if sys.platform == 'darwin':
        total = 0
        for pid in _darwin_group_pids(pgid):
            usage = _RusageInfoV0()
            if _libproc.proc_pid_rusage(pid, _RUSAGE_INFO_V0,
                                        ctypes.byref(usage)) == 0:
                total += usage.ri_phys_footprint
        return total
    if sys.platform.startswith('linux'):
        total, page = 0, os.sysconf('SC_PAGE_SIZE')
        for pid in _linux_group_pids(pgid):
            try:
                with open(f'/proc/{pid}/statm', encoding='ascii') as handle:
                    total += int(handle.read().split()[1]) * page
            except (OSError, IndexError):
                continue
        return total
    return None


# ---------------------------------------------------------------------------
# Windows Job Object
#
# Yapılar <winnt.h>'den. DWORD burada c_uint32'dir: ctypes.wintypes.DWORD
# Windows dışında 8 bayt olur ve yapı boyutu bu makinede sınanamazdı.
# ---------------------------------------------------------------------------
class _BasicLimits(ctypes.Structure):
    _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64),
                ('PerJobUserTimeLimit', ctypes.c_int64),
                ('LimitFlags', ctypes.c_uint32),
                ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t),
                ('ActiveProcessLimit', ctypes.c_uint32),
                ('Affinity', ctypes.c_size_t),
                ('PriorityClass', ctypes.c_uint32),
                ('SchedulingClass', ctypes.c_uint32)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [('BasicLimitInformation', _BasicLimits),
                ('IoInfo', ctypes.c_uint64 * 6),
                ('ProcessMemoryLimit', ctypes.c_size_t),
                ('JobMemoryLimit', ctypes.c_size_t),
                ('PeakProcessMemoryUsed', ctypes.c_size_t),
                ('PeakJobMemoryUsed', ctypes.c_size_t)]


_JOB_EXTENDED_LIMIT_INFORMATION = 9
_LIMIT_JOB_MEMORY = 0x00000200
_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_NO_WINDOW = 0x08000000


def _windows_limits(memory_limit_bytes):
    """Job Object sınır yapısı (platformdan bağımsız kurulur, sınanabilir)."""
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = _LIMIT_KILL_ON_JOB_CLOSE
    if memory_limit_bytes is not None:
        limits.BasicLimitInformation.LimitFlags |= _LIMIT_JOB_MEMORY
        limits.JobMemoryLimit = int(memory_limit_bytes)
    return limits


class _WindowsJob:
    """Çocuğu ve torunlarını tutan Job Object; tanıtıcı kapanınca hepsi ölür."""

    def __init__(self, process, memory_limit_bytes):
        self._api = api = ctypes.WinDLL('kernel32', use_last_error=True)
        handle = ctypes.c_void_p
        api.CreateJobObjectW.restype = handle
        api.CreateJobObjectW.argtypes = [handle, ctypes.c_wchar_p]
        api.SetInformationJobObject.argtypes = [
            handle, ctypes.c_int, handle, ctypes.c_uint32]
        api.AssignProcessToJobObject.argtypes = [handle, handle]
        api.TerminateJobObject.argtypes = [handle, ctypes.c_uint32]
        api.QueryInformationJobObject.argtypes = [
            handle, ctypes.c_int, handle, ctypes.c_uint32, handle]
        api.CloseHandle.argtypes = [handle]
        self._handle = api.CreateJobObjectW(None, None)
        if not self._handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _windows_limits(memory_limit_bytes)
        if not (api.SetInformationJobObject(
                    self._handle, _JOB_EXTENDED_LIMIT_INFORMATION,
                    ctypes.byref(limits), ctypes.sizeof(limits))
                and api.AssignProcessToJobObject(
                    self._handle, int(process._handle))):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def peak_memory_bytes(self):
        limits = _ExtendedLimits()
        if self._api.QueryInformationJobObject(
                self._handle, _JOB_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(limits), ctypes.sizeof(limits), None):
            return int(limits.PeakJobMemoryUsed)
        return None

    def terminate(self):
        self._api.TerminateJobObject(self._handle, 1)

    def close(self):
        if self._handle:
            self._api.CloseHandle(self._handle)
            self._handle = None


# ---------------------------------------------------------------------------
# Komut satırı
# ---------------------------------------------------------------------------
def child_command(spec_path):
    """İşi koşturan komut; dondurulmuş uygulamada kanca yoksa hata."""
    if getattr(sys, 'frozen', False):
        if not _frozen_hook_ready:
            raise JobProcessError(
                'frozen_hook_missing',
                'this packaged program cannot start a separate job process: '
                'its entry point does not call job_process.dispatch_child()')
        return [sys.executable, CHILD_FLAG, spec_path]
    flags = ['-P', '-X', 'utf8']
    if sys.dont_write_bytecode:
        # İmzalı .app içine __pycache__ yazılmaz (launcher ``_muhru_koru``).
        flags.append('-B')
    return [sys.executable, *flags, '-c', _BOOTSTRAP, spec_path]


def dispatch_child(argv=None):
    """Dondurulmuş uygulamanın giriş betiğinde İLK çağrı.

    Süreç bir iş için açıldıysa işi koşturur ve çıkar (geri dönmez); değilse
    kancanın kurulu olduğunu kaydedip döner.
    """
    global _frozen_hook_ready
    argv = sys.argv if argv is None else argv
    if len(argv) == 3 and argv[1] == CHILD_FLAG:
        child_main(argv[2])
    _frozen_hook_ready = True


# ---------------------------------------------------------------------------
# Çocuk süreç
# ---------------------------------------------------------------------------
def _jsonable(value):
    if hasattr(value, 'tolist'):        # numpy dizi ve skalerleri
        return value.tolist()
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    raise TypeError(f'{type(value).__name__} is not JSON serialisable')


def _write_atomic(path, payload):
    """Yarım yazılmış sonuç okunmasın: önce yanına yaz, sonra yer değiştir.

    NaN ve ±Inf aynen taşınır (Python JSON uzantısı): bu bir iç kanaldır,
    yayımlayan uç kendi temizliğini yapar.
    """
    partial = path + '.partial'
    with open(partial, 'w', encoding='utf-8') as handle:
        json.dump(payload, handle, default=_jsonable, ensure_ascii=False)
    os.replace(partial, path)


def _guard_against_orphaning():
    """Ana süreç ölürse grubu öldüren bekçi; standart girişi devralır.

    POSIX'te kabuk süreci: boru EOF verince ``kill -9`` bütün gruba gider ve
    bunun için çocuğun GIL'ine gerek yoktur. Windows'ta Job Object yeter;
    iş parçacığı ikinci hattır.
    """
    if not _WINDOWS:
        try:
            subprocess.Popen(
                ['/bin/sh', '-c', f'read _; kill -9 -{os.getpgrp()}'],
                stdin=0, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            _guard_thread(os.dup(0))
    else:
        _guard_thread(os.dup(0))
    # İşin kendisi (ve başlattığı ikililer) bekçinin borusunu okumasın.
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)


def _guard_thread(descriptor):
    def _wait():
        try:
            while os.read(descriptor, 1):
                pass
        except OSError:
            pass
        if not _WINDOWS:
            os.killpg(os.getpgrp(), signal.SIGKILL)
        os._exit(1)
    threading.Thread(target=_wait, name='hrma-job-guard', daemon=True).start()


class _ProgressWriter:
    """İşin ilerleme satırlarını dosyaya yazar; sayaç yoksa kesir de yoktur."""

    def __init__(self, path):
        self._handle = open(path, 'a', encoding='utf-8')
        self._started = time.monotonic()
        self._lock = threading.Lock()

    def __call__(self, stage, done=None, total=None, detail=None):
        line = json.dumps(
            {'stage': str(stage), 'done': done, 'total': total,
             'detail': detail,
             'elapsed_s': round(time.monotonic() - self._started, 3)},
            default=_jsonable, ensure_ascii=False)
        with self._lock:
            self._handle.write(line + '\n')
            self._handle.flush()


def _resolve(target):
    module_name, _, attribute = target.partition(':')
    if not module_name or not attribute:
        raise ValueError(
            f"job target must look like 'package.module:function', "
            f'got {target!r}')
    import importlib
    value = importlib.import_module(module_name)
    for part in attribute.split('.'):
        value = getattr(value, part)
    if not callable(value):
        raise TypeError(f'{target} is not callable')
    return value


def child_main(spec_path):
    """Çocuk sürecin gövdesi; süreci sonlandırır, geri dönmez."""
    with open(spec_path, encoding='utf-8') as handle:
        spec = json.load(handle)
    folder = os.path.dirname(spec_path)
    # El sıkışma: Windows'ta Job Object'e bağlanma süreç açıldıktan SONRA
    # olur; iş o zamana kadar hiçbir torun açmasın.
    if os.read(0, 1) != b'g':
        os._exit(1)
    _guard_against_orphaning()
    import faulthandler
    faulthandler.enable()
    faulthandler.dump_traceback_later(
        spec['timeout_s'] + spec['grace_s'] + _CHILD_WATCHDOG_MARGIN_S,
        exit=True)
    code = 0
    try:
        function = _resolve(spec['target'])
        arguments = dict(spec['arguments'])
        import inspect
        if ('progress' not in arguments
                and 'progress' in inspect.signature(function).parameters):
            arguments['progress'] = _ProgressWriter(
                os.path.join(folder, 'progress.jsonl'))
        _write_atomic(os.path.join(folder, 'result.json'),
                      {'result': function(**arguments)})
    except BaseException as exc:    # noqa: BLE001 - ana sürece adıyla bildirilir
        code = 70                   # sysexits.h EX_SOFTWARE
        _write_atomic(os.path.join(folder, 'error.json'), {
            'type': type(exc).__name__, 'message': str(exc),
            'traceback': traceback.format_exc()})
    sys.stdout.flush()
    sys.stderr.flush()
    # Yorumlayıcı kapanışı OCC/OpenMP yıkıcılarında asılabiliyor; sonuç
    # diskte, süreç hemen biter.
    os._exit(code)


# ---------------------------------------------------------------------------
# Ana süreç tarafı
# ---------------------------------------------------------------------------
def progress_fraction(record):
    """Gerçek sayaçtan kesir; sayaç yoksa ya da tutarsızsa ``None``."""
    done, total = record.get('done'), record.get('total')
    for value in (done, total):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
    if not total > 0 or not 0 <= done <= total:
        return None
    return done / total


class ProcessJob:
    """Ayrı süreçte koşan tek iş.

    Parameters
    ----------
    target : str
        ``'paket.modul:islev'``.
    arguments : dict
        Anahtar sözcük argümanları (JSON).
    timeout_s : float
        Süre sınırı; aşılınca grup öldürülür. Zorunlu.
    memory_limit_bytes : int or None
        Grubun bellek sınırı. POSIX'te ölçülerek uygulanır (aralık
        ``_MEMORY_POLL_S``; ani tek tahsis sınırı kısa süre aşabilir),
        Windows'ta çekirdek uygular.
    grace_s : float
        SIGTERM ile SIGKILL arası bekleme.
    threads : int or None
        Verilirse çocuğun BLAS/OpenMP iş parçacığı sayısı.
    cwd, work_root : str or None
        Çocuğun çalışma dizini; iş dizinlerinin açılacağı kök.
    """

    def __init__(self, target, arguments=None, *, timeout_s,
                 memory_limit_bytes=None, grace_s=DEFAULT_GRACE_S,
                 threads=None, cwd=None, work_root=None):
        if not timeout_s > 0:
            raise ValueError('timeout_s must be > 0')
        if memory_limit_bytes is not None and not memory_limit_bytes > 0:
            raise ValueError('memory_limit_bytes must be > 0 or None')
        self.target = target
        self.timeout_s = float(timeout_s)
        self.memory_limit_bytes = memory_limit_bytes
        self.grace_s = float(grace_s)
        self._cancel = threading.Event()
        self._finished = threading.Event()
        self._lock = threading.Lock()
        self._state = STATE_RUNNING
        self._result = None
        self._message = None
        self._error = None
        self._log_tail = ''
        self._peak = None
        self._progress = []
        self._progress_count = 0
        self._elapsed = None
        self._survivors = []
        self._windows_job = None
        self._folder = tempfile.mkdtemp(prefix='hrma-job-', dir=work_root)
        try:
            self._launch(target, dict(arguments or {}), threads, cwd)
        except BaseException:
            shutil.rmtree(self._folder, ignore_errors=True)
            raise
        threading.Thread(target=self._supervise, name='hrma-job-supervisor',
                         daemon=True).start()

    # -- başlatma ----------------------------------------------------------
    def _launch(self, target, arguments, threads, cwd):
        spec_path = os.path.join(self._folder, 'spec.json')
        # '' (çalışma dizini) taşınmaz; göreli girdiler mutlaklaştırılır.
        paths = [os.path.abspath(p) for p in sys.path if p]
        with open(spec_path, 'w', encoding='utf-8') as handle:
            json.dump({'target': target, 'arguments': arguments,
                       'sys_path': paths, 'timeout_s': self.timeout_s,
                       'grace_s': self.grace_s}, handle, default=_jsonable)
        command = child_command(spec_path)
        environment = dict(os.environ)
        if threads is not None:
            environment.update(
                {name: str(int(threads)) for name in _THREAD_VARIABLES})
        options = ({'creationflags':
                    _CREATE_NEW_PROCESS_GROUP | _CREATE_NO_WINDOW}
                   if _WINDOWS else {'start_new_session': True})
        self._started = time.monotonic()
        # Ekleme kipi: ``_trim_log`` dosyayı boşaltınca çocuk baştan yazar.
        with open(os.path.join(self._folder, 'log.txt'), 'ab') as log:
            self._process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=log,
                stderr=subprocess.STDOUT, cwd=cwd, env=environment, **options)
        try:
            if _WINDOWS:
                self._windows_job = _WindowsJob(self._process,
                                                self.memory_limit_bytes)
            self._process.stdin.write(b'g')
            self._process.stdin.flush()
        except OSError as exc:
            # Çocuk el sıkışmadan öldü (gözcü 'crashed' yazar) ya da Job
            # Object kurulamadı (iş sınırsız koşmaz).
            if _WINDOWS and self._windows_job is None:
                self._process.kill()
                self._process.wait()
                self._process.stdin.close()
                raise JobProcessError(
                    'job_object_unavailable',
                    f'Windows refused the job object: {exc}') from exc

    @property
    def pid(self):
        """Çocuğun süreç kimliği; POSIX'te süreç grubunun da kimliği."""
        return self._process.pid

    # -- gözetim -----------------------------------------------------------
    def _supervise(self):
        deadline = self._started + self.timeout_s
        next_memory = 0.0
        verdict = None
        reader = _ProgressReader(os.path.join(self._folder, 'progress.jsonl'))
        while self._process.poll() is None:
            now = time.monotonic()
            self._take_progress(reader)
            if now >= next_memory:
                next_memory = now + _MEMORY_POLL_S
                self._trim_log()
                used = self._measure_memory()
                if (used is not None and self.memory_limit_bytes is not None
                        and used > self.memory_limit_bytes):
                    verdict = STATE_MEMORY_LIMIT
            if verdict is None and now >= deadline:
                verdict = STATE_TIMED_OUT
            if self._cancel.wait(0 if verdict else _POLL_S):
                verdict = STATE_CANCELLED
            if verdict is not None:
                break
        # İş kendiliğinden bitse de grupta bekçi ve olası torunlar var.
        self._kill_group(graceful=verdict is not None)
        self._elapsed = time.monotonic() - self._started
        self._take_progress(reader)
        try:
            self._conclude(verdict)
        except Exception as exc:    # noqa: BLE001 - gözcü sessiz ölmesin
            self._state = STATE_ERROR
            self._message = f'the job outcome could not be read: {exc}'
        finally:
            if self._windows_job is not None:
                self._windows_job.close()
            self._process.stdin.close()
            shutil.rmtree(self._folder, ignore_errors=True)
            self._finished.set()

    def _read_log_tail(self):
        try:
            with open(os.path.join(self._folder, 'log.txt'), 'rb') as handle:
                handle.seek(0, os.SEEK_END)
                handle.seek(max(0, handle.tell() - _LOG_TAIL_BYTES))
                text = handle.read().decode('utf-8', 'replace')
        except OSError:
            return
        self._log_tail = (self._log_tail + text)[-_LOG_TAIL_BYTES:]

    def _trim_log(self):
        """Sınırı aşan günlüğü boşaltır, son satırlarını saklar. Windows'ta
        çocuk eski konumundan yazmayı sürdürür; orada boşaltılmaz."""
        path = os.path.join(self._folder, 'log.txt')
        try:
            if _WINDOWS or os.path.getsize(path) <= _LOG_LIMIT_BYTES:
                return
            self._read_log_tail()
            os.truncate(path, 0)
        except OSError:
            pass

    def _take_progress(self, reader):
        records = reader.read()
        if records:
            with self._lock:
                self._progress_count += len(records)
                self._progress = (self._progress + records)[-_PROGRESS_KEPT:]

    def _measure_memory(self):
        used = (self._windows_job.peak_memory_bytes()
                if self._windows_job is not None
                else group_memory_bytes(self.pid))
        if used is not None:
            self._peak = max(self._peak or 0, used)
        return used

    def _kill_group(self, graceful):
        if self._windows_job is not None:
            self._windows_job.terminate()
            self._process.wait()
            return
        if graceful and self._signal_group(signal.SIGTERM):
            self._wait_group(self.grace_s)
        self._signal_group(signal.SIGKILL)
        self._process.wait()
        # SIGKILL eşzamansızdır: "bitti" denmeden torunlar da gerçekten
        # ölmüş olsun. Kesilemeyen çekirdek beklemesindeki süreç kalırsa
        # sessiz geçilmez, raporda ``survivors`` olarak yazılır.
        self._wait_group(_REAP_WAIT_S)
        self._survivors = group_pids(self.pid) or []

    def _wait_group(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and self._group_alive():
            time.sleep(0.02)

    def _signal_group(self, number):
        try:
            os.killpg(self.pid, number)
            return True
        except (ProcessLookupError, PermissionError):
            # macOS yalnız zombi kalmış gruba EPERM döndürür.
            return False

    def _group_alive(self):
        self._process.poll()        # lideri topla; zombi canlı sayılmasın
        members = group_pids(self.pid)
        return bool(members) if members is not None \
            else self._signal_group(0)

    # -- sonuç -------------------------------------------------------------
    def _read(self, name):
        try:
            with open(os.path.join(self._folder, name),
                      encoding='utf-8') as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return None

    def _conclude(self, verdict):
        self._read_log_tail()
        finished = self._read('result.json')
        error = self._read('error.json')
        if verdict == STATE_CANCELLED:
            state, message = verdict, 'the job was cancelled and its process ended'
        elif verdict == STATE_TIMED_OUT:
            state = verdict
            message = (f'the job passed its {self.timeout_s:g} s time limit '
                       'and its process was ended')
        elif verdict == STATE_MEMORY_LIMIT or (
                error is not None and error['type'] == 'MemoryError'
                and self.memory_limit_bytes is not None):
            state = STATE_MEMORY_LIMIT
            message = (f'the job passed its {self.memory_limit_bytes} byte '
                       'memory limit and its process was ended')
        elif finished is not None:
            state, message = STATE_DONE, None
            self._result = finished['result']
        elif error is not None:
            state = STATE_ERROR
            message = f"{error['type']}: {error['message']}"
        else:
            state = STATE_CRASHED
            message = ('the job process ended without a result '
                       f'({self._exit_text()})')
        self._error = error
        self._message = message
        self._state = state

    def _exit_text(self):
        code = self._process.returncode
        if code is not None and code < 0:
            try:
                return f'signal {signal.Signals(-code).name}'
            except ValueError:
                return f'signal {-code}'
        return f'exit code {code}'

    # -- genel API ---------------------------------------------------------
    @property
    def state(self):
        return self._state if self._finished.is_set() else STATE_RUNNING

    def cancel(self):
        """İşi durdurur. İş çoktan bittiyse ``False``; dönüş beklemez."""
        if self._finished.is_set():
            return False
        self._cancel.set()
        return True

    def wait(self, timeout=None):
        """İş bitip süreç grubu temizlenene dek bekler; bitti mi döndürür."""
        return self._finished.wait(timeout)

    def progress(self):
        """Son ilerleme satırı + ``fraction``; satır yoksa ``None``."""
        with self._lock:
            if not self._progress:
                return None
            last = dict(self._progress[-1])
        last['fraction'] = progress_fraction(last)
        return last

    def progress_records(self):
        """Tutulan ilerleme satırları (son ``_PROGRESS_KEPT``)."""
        with self._lock:
            return [dict(r) for r in self._progress]

    def result(self):
        """İşin dönüş değeri; sonuç yoksa ``JobProcessError``."""
        if not self._finished.is_set():
            raise JobProcessError(STATE_RUNNING, 'the job is still running')
        if self._state != STATE_DONE:
            raise JobProcessError(self._state, self._message, self.report())
        return self._result

    def report(self):
        """İşin kaydı (JSON): durum, süre, ölçülen tepe bellek, günlük kuyruğu."""
        finished = self._finished.is_set()
        return {
            'schema': 'hrma-job/1',
            'state': self.state,
            'message': self._message,
            'elapsed_s': round(self._elapsed if finished
                               else time.monotonic() - self._started, 3),
            'timeout_s': self.timeout_s,
            'memory_limit_bytes': self.memory_limit_bytes,
            'peak_memory_bytes': self._peak,
            'exit': self._exit_text() if finished else None,
            'survivors': self._survivors,
            'progress': self.progress(),
            'progress_count': self._progress_count,
            'traceback': (self._error or {}).get('traceback'),
            'log_tail': self._log_tail,
        }


class _ProgressReader:
    """İlerleme dosyasını kaldığı yerden okur; yarım satırı bekletir."""

    def __init__(self, path):
        self._path = path
        self._offset = 0

    def read(self):
        try:
            with open(self._path, 'rb') as handle:
                handle.seek(self._offset)
                data = handle.read()
        except OSError:
            return []
        end = data.rfind(b'\n') + 1
        self._offset += end
        records = []
        for line in data[:end].splitlines():
            try:
                records.append(json.loads(line))
            except ValueError:
                continue
        return records


def run_in_process(target, arguments=None, *, timeout_s,
                   memory_limit_bytes=None, grace_s=DEFAULT_GRACE_S,
                   threads=None, cwd=None, work_root=None,
                   progress_callback=None, progress_detail_callback=None,
                   cancel_event=None):
    """İşi ayrı süreçte koşturur, bitmesini bekler, sonucu döndürür.

    ``job_runner.submit(run_in_process, 'paket.modul:islev', {...},
    timeout_s=...)`` ile kullanılır: kuyruk ``progress_callback`` ve
    ``cancel_event``i ADIYLA enjekte eder, böylece ``cancel`` ve kuyruğun süre
    sınırı süreci gerçekten öldürür. ``progress_callback`` yalnız iş gerçek
    bir sayaç bildirdiğinde, ``progress_detail_callback`` işin yazdığı her yeni
    son satırda (``stage``, ``done``, ``total``, ``detail``, ``fraction``)
    çağrılır.

    İptalde ``job_runner.JobCancelled``, öteki başarısızlıklarda
    ``JobProcessError`` fırlatır.
    """
    job = ProcessJob(target, arguments, timeout_s=timeout_s,
                     memory_limit_bytes=memory_limit_bytes, grace_s=grace_s,
                     threads=threads, cwd=cwd, work_root=work_root)
    reported = None
    try:
        running = True
        while running:
            running = not job.wait(_POLL_S)
            if cancel_event is not None and cancel_event.is_set():
                job.cancel()
            last = job.progress()
            if last is None or last == reported:
                continue
            reported = last
            if progress_detail_callback is not None:
                progress_detail_callback(last)
            if progress_callback is not None and last['fraction'] is not None:
                progress_callback(last['fraction'])
    finally:
        # ``progress_callback`` iptalde istisna fırlatır; süreç her çıkış
        # yolunda ölmüş olmalı.
        if job.cancel():
            job.wait()
    if job.state == STATE_CANCELLED:
        raise JobCancelled('Job cancelled while running.')
    return job.result()
