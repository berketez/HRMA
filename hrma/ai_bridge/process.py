"""Alt süreç yöneticisi: başlatma, sınırlı okuma, ağacın tamamını kapatma.

* Kabuk YOK: ``argv`` listesi, ``shell=False``.
* stdout satır satır (ya da giriş CLI'ı için parça parça) okunur; tek satır
  ``MAX_LINE_BYTES``'ı aşarsa atılır ve bildirilir.
* stderr okunur ve ATILIR (içinde hesap bilgisi / sohbet metni olabilir);
  yalnız bayt sayısı tutulur.
* Kapatma: stdin kapat → bekle → SIGTERM → bekle → SIGKILL; süreç grubu VE
  gruptan ayrılmış torunlar (Codex MCP sunucularını ayrı grupta açabilir).
  Windows: Job Object (KILL_ON_JOB_CLOSE). Windows yolu DENENMEDİ.
"""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from hrma.ai_bridge import limits


def _process_table() -> List[Tuple[int, int, str]]:
    """``(pid, ppid, başlangıç zamanı)``; başlangıç PID yeniden kullanımını ayırır."""
    try:
        out = subprocess.run(['/bin/ps', '-axo', 'pid=,ppid=,lstart='],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=5, check=False,
                             env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'}).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    table = []
    for line in out.decode('ascii', 'replace').splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            table.append((int(parts[0]), int(parts[1]), parts[2].strip()))
    return table


def _descendants(root: int) -> Dict[int, str]:
    table = _process_table()
    children: Dict[int, List[int]] = {}
    started = {}
    for pid, ppid, start in table:
        children.setdefault(ppid, []).append(pid)
        started[pid] = start
    out: Dict[int, str] = {}
    todo = [root]
    while todo:
        for pid in children.get(todo.pop(), []):
            if pid not in out and pid != root:
                out[pid] = started[pid]
                todo.append(pid)
    return out


class _WindowsJob:
    """Süreç ağacını tek nesneye bağlar; tutamaç kapanınca ağaç ölür.

    DENENMEDİ (geliştirme makinesi macOS). ``AssignProcessToJobObject``
    başarısızsa ``taskkill /T`` yedeği kullanılır.
    """

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class _Basic(ctypes.Structure):
            _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64),
                        ('PerJobUserTimeLimit', ctypes.c_int64),
                        ('LimitFlags', wintypes.DWORD),
                        ('MinimumWorkingSetSize', ctypes.c_size_t),
                        ('MaximumWorkingSetSize', ctypes.c_size_t),
                        ('ActiveProcessLimit', wintypes.DWORD),
                        ('Affinity', ctypes.c_size_t),
                        ('PriorityClass', wintypes.DWORD),
                        ('SchedulingClass', wintypes.DWORD)]

        class _Io(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in
                        ('ReadOperationCount', 'WriteOperationCount',
                         'OtherOperationCount', 'ReadTransferCount',
                         'WriteTransferCount', 'OtherTransferCount')]

        class _Extended(ctypes.Structure):
            _fields_ = [('BasicLimitInformation', _Basic), ('IoInfo', _Io),
                        ('ProcessMemoryLimit', ctypes.c_size_t),
                        ('JobMemoryLimit', ctypes.c_size_t),
                        ('PeakProcessMemoryUsed', ctypes.c_size_t),
                        ('PeakJobMemoryUsed', ctypes.c_size_t)]

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel = kernel
        self._handle = kernel.CreateJobObjectW(None, None)
        info = _Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        kernel.SetInformationJobObject(self._handle, 9, ctypes.byref(info),
                                       ctypes.sizeof(info))

    def assign(self, process_handle: int) -> bool:
        return bool(self._kernel.AssignProcessToJobObject(self._handle, process_handle))

    def terminate(self) -> None:
        if self._handle:
            self._kernel.TerminateJobObject(self._handle, 1)
            self._kernel.CloseHandle(self._handle)
            self._handle = None


class ManagedProcess:
    """Tek sağlayıcı süreci ve okuma iş parçacıkları.

    Okuma :meth:`start` ile başlar: çağıran önce nesneyi kendi durumuna
    yazar, böylece ilk satır ya da erken çıkış sahipsiz kalmaz.
    """

    def __init__(self, argv: List[str], cwd: str, env: Dict[str, str],
                 on_output: Callable[['ManagedProcess', bytes], None],
                 on_exit: Callable[['ManagedProcess', int], None],
                 on_oversize: Optional[Callable[[], None]] = None,
                 chunked: bool = False,
                 max_line: int = limits.MAX_LINE_BYTES):
        if not isinstance(argv, list) or not argv \
                or not all(isinstance(a, str) and '\x00' not in a for a in argv):
            raise ValueError('argv must be a list of strings')
        self._on_output = on_output
        self._on_exit = on_exit
        self._on_oversize = on_oversize
        self._max_line = max_line
        self._write_lock = threading.Lock()
        self._stop_lock = threading.Lock()
        self._job = None
        self.stderr_bytes = 0
        kwargs: dict = {}
        if os.name == 'nt':
            kwargs['creationflags'] = (subprocess.CREATE_NO_WINDOW
                                       | subprocess.CREATE_NEW_PROCESS_GROUP)
        else:
            kwargs['start_new_session'] = True
        self.popen = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, cwd=cwd, env=env, shell=False,
            close_fds=True, bufsize=-1, **kwargs)
        if os.name == 'nt':
            try:
                job = _WindowsJob()
                if job.assign(int(self.popen._handle)):
                    self._job = job
            except (OSError, AttributeError):
                self._job = None
        reader = self._read_chunks if chunked else self._read_lines
        self._reader = threading.Thread(target=self._run_reader, args=(reader,),
                                        name='hrma-ai-stdout', daemon=True)
        self._drain = threading.Thread(target=self._drain_stderr,
                                       name='hrma-ai-stderr', daemon=True)

    def start(self) -> None:
        self._reader.start()
        self._drain.start()

    # -- okuma -------------------------------------------------------------
    def _run_reader(self, reader) -> None:
        try:
            reader()
        except (OSError, ValueError):
            pass
        code = self.popen.wait()
        self._on_exit(self, code)

    def _read_lines(self) -> None:
        stream = self.popen.stdout
        while True:
            line = stream.readline(self._max_line + 1)
            if not line:
                return
            if len(line) > self._max_line and not line.endswith(b'\n'):
                while True:
                    rest = stream.readline(self._max_line + 1)
                    if not rest or rest.endswith(b'\n'):
                        break
                if self._on_oversize is not None:
                    self._on_oversize()
                continue
            line = line.strip()
            if line:
                self._on_output(self, line)

    def _read_chunks(self) -> None:
        fd = self.popen.stdout.fileno()
        while True:
            data = os.read(fd, 4096)
            if not data:
                return
            self._on_output(self, data)

    def _drain_stderr(self) -> None:
        try:
            fd = self.popen.stderr.fileno()
            while True:
                data = os.read(fd, 65536)
                if not data:
                    return
                self.stderr_bytes += len(data)
        except (OSError, ValueError):
            return

    # -- yazma -------------------------------------------------------------
    def write(self, data: bytes) -> bool:
        with self._write_lock:
            try:
                self.popen.stdin.write(data)
                self.popen.stdin.flush()
                return True
            except (OSError, ValueError):
                return False

    @property
    def alive(self) -> bool:
        return self.popen.poll() is None

    # -- kapatma -----------------------------------------------------------
    def _wait(self, seconds: float) -> bool:
        try:
            self.popen.wait(timeout=max(seconds, 0.0))
            return True
        except subprocess.TimeoutExpired:
            return False

    def stop(self, grace_s: float = limits.STOP_GRACE_S) -> None:
        """Süreci ve bütün torunlarını bitirir; dönüşte hiçbiri yaşamaz."""
        with self._stop_lock:
            if os.name == 'nt':
                self._stop_windows(grace_s)
            else:
                self._stop_posix(grace_s)

    def _close_stdin(self) -> None:
        # Yazan iş parçacığı dolu boruda asılıysa kilit beklenmez.
        got = self._write_lock.acquire(timeout=0.2)
        try:
            if got:
                self.popen.stdin.close()
        except OSError:
            pass
        finally:
            if got:
                self._write_lock.release()

    def _stop_posix(self, grace_s: float) -> None:
        root = self.popen.pid
        tree = _descendants(root) if self.alive else {}
        self._close_stdin()
        self._wait(grace_s)
        for sig, wait_s in ((signal.SIGTERM, grace_s), (signal.SIGKILL, grace_s)):
            if self.alive:
                tree.update(_descendants(root))
            survivors = self._survivors(tree)
            if not self.alive and not survivors and not self._group_alive(root):
                return
            self._signal_group(root, sig)
            for pid in survivors:
                self._signal(pid, sig)
            deadline = time.monotonic() + wait_s
            self._wait(wait_s)
            while time.monotonic() < deadline:
                if not self._survivors(tree) and not self._group_alive(root):
                    break
                time.sleep(0.05)

    @staticmethod
    def _survivors(tree: Dict[int, str]) -> List[int]:
        if not tree:
            return []
        now = {pid: start for pid, _ppid, start in _process_table()}
        return [pid for pid, start in tree.items() if now.get(pid) == start]

    @staticmethod
    def _signal(pid: int, sig: int) -> None:
        try:
            os.kill(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    @staticmethod
    def _group_alive(pgid: int) -> bool:
        try:
            os.killpg(pgid, 0)
            return True
        except (ProcessLookupError, PermissionError):
            return False

    @staticmethod
    def _signal_group(pgid: int, sig: int) -> None:
        try:
            os.killpg(pgid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def _stop_windows(self, grace_s: float) -> None:
        self._close_stdin()
        self._wait(grace_s)
        if self._job is not None:
            self._job.terminate()
        elif self.alive:
            root = os.environ.get('SystemRoot') or r'C:\Windows'
            subprocess.run([os.path.join(root, 'System32', 'taskkill.exe'),
                            '/T', '/F', '/PID', str(self.popen.pid)],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10, check=False,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        self._wait(grace_s)
