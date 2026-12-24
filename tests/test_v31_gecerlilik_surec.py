"""job_process: ayrı süreçte iş, süre / bellek / iptal sınırı, yetim kalmama.

Ölçüt: docs/scofield/raw/OH/V310/gecerlilik/OLCUT.md, bölüm S. İşler bu
dosyanın kendi işlevleridir; çocuk süreç bu modülü adıyla yükler.
"""

import ctypes
import json
import os
import signal
import subprocess
import sys
import threading
import time

import pytest

from hrma.utils import job_process as jp
from hrma.utils.job_runner import JobCancelled, JobRunner

posix = pytest.mark.skipif(os.name == 'nt', reason='POSIX süreç grubu')

#: Sınanan işlerin üst süresi (s); işler çok daha önce biter ya da öldürülür.
SURE = 60.0


# ---------------------------------------------------------------- işler
def job_square(x):
    return {'square': x * x}


def job_counted(steps, progress):
    progress('hazırlık')
    for i in range(steps):
        progress('adım', done=i + 1, total=steps, detail={'i': i})
    progress('dosya yazılıyor', done=3)
    return steps


def job_raises():
    print('günlüğe yazılan satır')
    raise ValueError('bozuk girdi')


def job_exits(code):
    os._exit(code)


def job_aborts():
    os.abort()


def job_non_finite():
    return {'values': [1.5, float('inf'), 1e-320], 'text': 'nozul çıkışı'}


def job_holds_gil(seconds, pid_file=None):
    if pid_file:
        _announce(pid_file)
    # PyDLL çağrı süresince GIL'i BIRAKMAZ: OCC'nin uzun boolean'ı gibi.
    ctypes.PyDLL(None).sleep(int(seconds))


def job_with_grandchild(pid_file, ignore_term=False, seconds=SURE):
    if ignore_term:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    child = subprocess.Popen(
        [sys.executable, '-c',
         'import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);'
         f'print("hazır",flush=True);time.sleep({seconds})'],
        stdout=subprocess.PIPE)
    child.stdout.readline()
    _announce(pid_file)
    time.sleep(seconds)


def job_allocates(megabytes):
    held = []
    for _ in range(megabytes):
        held.append(bytearray(os.urandom(1024)) * 1024)
        time.sleep(0.002)
    return len(held)


def job_reports_environment():
    return {'threads': os.environ.get('OMP_NUM_THREADS'),
            'cwd_in_path': '' in sys.path, 'stdin': sys.stdin.read(),
            'no_bytecode': sys.dont_write_bytecode}


def _announce(pid_file):
    with open(pid_file + '.yeni', 'w', encoding='ascii') as handle:
        handle.write(str(os.getpgrp()))
    os.replace(pid_file + '.yeni', pid_file)


# ------------------------------------------------------------ yardımcılar
def _target(function):
    return f'{__name__}:{function.__name__}'


def _wait_until(condition, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return bool(condition())


def _open_descriptors():
    return len(os.listdir('/dev/fd'))


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / 'isler'
    folder.mkdir()
    return str(folder)


# ------------------------------------------------------------------ temel
def test_sonuc_doner_ve_dizin_kalmaz(root):
    assert jp.run_in_process(_target(job_square), {'x': 7}, timeout_s=SURE,
                             work_root=root) == {'square': 49}
    assert os.listdir(root) == []


def test_sonlu_olmayan_sayi_ve_turkce_metin_aynen_doner(root):
    out = jp.run_in_process(_target(job_non_finite), timeout_s=SURE,
                            work_root=root)
    assert out['values'] == [1.5, float('inf'), 1e-320]
    assert out['text'] == 'nozul çıkışı'


def test_is_kendi_istisnasini_adiyla_bildirir(root):
    job = jp.ProcessJob(_target(job_raises), timeout_s=SURE, work_root=root)
    assert job.wait(SURE)
    with pytest.raises(jp.JobProcessError) as caught:
        job.result()
    assert caught.value.code == jp.STATE_ERROR
    assert str(caught.value) == 'ValueError: bozuk girdi'
    report = caught.value.report
    assert 'job_raises' in report['traceback']
    assert 'günlüğe yazılan satır' in report['log_tail']
    json.dumps(report)


@pytest.mark.parametrize('target', ['yok_boyle_modul:f', 'os:yok_boyle', 'os'])
def test_bulunamayan_hedef_hatadir(root, target):
    job = jp.ProcessJob(target, timeout_s=SURE, work_root=root)
    assert job.wait(SURE) and job.state == jp.STATE_ERROR


@posix
@pytest.mark.parametrize('function,arguments,expected', [
    (job_exits, {'code': 3}, 'exit code 3'),
    (job_aborts, {}, 'signal SIGABRT'),
])
def test_coken_is_adiyla_crashed(root, function, arguments, expected):
    job = jp.ProcessJob(_target(function), arguments, timeout_s=SURE,
                        work_root=root)
    assert job.wait(SURE)
    assert job.state == jp.STATE_CRASHED
    assert job.report()['exit'] == expected
    assert os.listdir(root) == []


def test_sure_siniri_zorunlu():
    with pytest.raises(TypeError):
        jp.ProcessJob(_target(job_square), {'x': 1})
    with pytest.raises(ValueError):
        jp.ProcessJob(_target(job_square), {'x': 1}, timeout_s=0)


def test_cocuk_ortami(root, monkeypatch):
    monkeypatch.setattr(sys, 'dont_write_bytecode', True)
    out = jp.run_in_process(_target(job_reports_environment), timeout_s=SURE,
                            threads=2, work_root=root)
    assert out == {'threads': '2', 'cwd_in_path': False, 'stdin': '',
                   'no_bytecode': True}


# --------------------------------------------------------------- ilerleme
def test_ilerleme_satirlari_isin_yazdiginin_aynisi(root):
    job = jp.ProcessJob(_target(job_counted), {'steps': 5}, timeout_s=SURE,
                        work_root=root)
    assert job.wait(SURE) and job.result() == 5
    lines = job.progress_records()
    assert [(r['stage'], r['done'], r['total']) for r in lines] == (
        [('hazırlık', None, None)]
        + [('adım', i, 5) for i in range(1, 6)]
        + [('dosya yazılıyor', 3, None)])
    # Toplam bildirilmeyen son satırda kesir uydurulmaz.
    assert job.progress()['fraction'] is None
    assert job.report()['progress_count'] == 7


@pytest.mark.parametrize('record,expected', [
    ({'done': 1, 'total': 4}, 0.25),
    ({'done': 0, 'total': 4}, 0.0),
    ({'done': 5, 'total': 4}, None),
    ({'done': 1, 'total': 0}, None),
    ({'done': None, 'total': 4}, None),
    ({'done': True, 'total': 4}, None),
    ({'done': 1, 'total': float('nan')}, None),
    ({}, None),
])
def test_kesir_yalniz_tutarli_sayactan(record, expected):
    assert jp.progress_fraction(record) == expected


# ------------------------------------------------------------ durdurma
@posix
def test_iptal_torunu_ve_sigterm_yok_sayani_oldurur(root, tmp_path):
    pid_file = str(tmp_path / 'grup')
    job = jp.ProcessJob(_target(job_with_grandchild),
                        {'pid_file': pid_file, 'ignore_term': True},
                        timeout_s=SURE, grace_s=0.5, work_root=root)
    assert _wait_until(lambda: os.path.exists(pid_file), 30)
    assert len(jp.group_pids(job.pid)) >= 2
    started = time.monotonic()
    assert job.cancel()
    assert job.wait(5.0), 'iptal 5 s içinde bitmedi'
    assert time.monotonic() - started <= 5.0
    assert job.state == jp.STATE_CANCELLED
    assert jp.group_pids(job.pid) == [] == job.report()['survivors']
    assert job.cancel() is False
    assert os.listdir(root) == []


@posix
def test_sure_siniri_gil_birakmayan_isi_de_oldurur(root):
    job = jp.ProcessJob(_target(job_holds_gil), {'seconds': SURE},
                        timeout_s=2.0, grace_s=0.5, work_root=root)
    assert job.wait(2.0 + 0.5 + 2.0), 'süre sınırı uygulanmadı'
    assert job.state == jp.STATE_TIMED_OUT
    assert jp.group_pids(job.pid) == []
    with pytest.raises(jp.JobProcessError) as caught:
        job.result()
    assert caught.value.code == jp.STATE_TIMED_OUT


@posix
def test_bellek_siniri_oldurur_ve_tepeyi_yazar(root):
    limit = 150 * 1024 ** 2
    job = jp.ProcessJob(_target(job_allocates), {'megabytes': 1500},
                        timeout_s=SURE, memory_limit_bytes=limit,
                        work_root=root)
    assert job.wait(SURE)
    report = job.report()
    assert job.state == jp.STATE_MEMORY_LIMIT, report
    assert limit < report['peak_memory_bytes'] < 1500 * 1024 ** 2
    assert jp.group_pids(job.pid) == []


@posix
@pytest.mark.parametrize('gil', [False, True])
def test_ana_surec_olurse_is_de_olur(root, tmp_path, gil):
    """Ana süreç SIGKILL yer (``atexit`` çalışmaz, uygulama ``os._exit``)."""
    pid_file = str(tmp_path / 'grup')
    call = ({'function': 'job_holds_gil',
             'arguments': {'seconds': SURE, 'pid_file': pid_file}} if gil else
            {'function': 'job_with_grandchild',
             'arguments': {'pid_file': pid_file, 'ignore_term': True}})
    script = (
        'import json,sys,time\n'
        'sys.path[:] = json.loads(sys.argv[1])\n'
        'from hrma.utils.job_process import ProcessJob\n'
        f'ProcessJob({__name__!r} + ":" + {call["function"]!r},\n'
        f'           {call["arguments"]!r}, timeout_s={SURE},\n'
        f'           work_root={root!r})\n'
        f'time.sleep({SURE})\n')
    parent = subprocess.Popen(
        [sys.executable, '-c', script, json.dumps([p for p in sys.path if p])])
    try:
        assert _wait_until(lambda: os.path.exists(pid_file), 30)
        with open(pid_file, encoding='ascii') as handle:
            group = int(handle.read())
        assert jp.group_pids(group)
    finally:
        parent.kill()
        parent.wait()
    assert _wait_until(lambda: not jp.group_pids(group), 5.0), (
        f'ana süreç öldü, {jp.group_pids(group)} yaşıyor')


@posix
def test_elli_ardisik_is_iz_birakmaz(root):
    # Isınma: ilk iş libproc'u ve zaman damgası dosyalarını açar.
    jp.run_in_process(_target(job_square), {'x': 0}, timeout_s=SURE,
                      work_root=root)
    before, groups = _open_descriptors(), []
    for i in range(50):
        job = jp.ProcessJob(_target(job_square), {'x': i}, timeout_s=SURE,
                            work_root=root)
        assert job.wait(SURE)
        assert job.result() == {'square': i * i}
        groups.append(job.pid)
    assert _open_descriptors() == before
    assert [g for g in groups if jp.group_pids(g)] == []
    # Toplanmamış çocuk (zombi) yok. Aynı oturumda başka bir testin YAŞAYAN
    # çocuğu olabilir (Linux CI dilimi): o hâlde sonuç (0, 0)'dır.
    try:
        assert os.waitpid(-1, os.WNOHANG) == (0, 0)
    except ChildProcessError:
        pass
    assert os.listdir(root) == []
    assert not [t for t in threading.enumerate()
                if t.name == 'hrma-job-supervisor']


# ------------------------------------------------------------ kuyruk köprüsü
@posix
def test_kuyruk_iptali_sureci_gercekten_oldurur(root, tmp_path):
    pid_file = str(tmp_path / 'grup')
    runner = JobRunner(max_workers=1)
    ident = runner.submit(jp.run_in_process, _target(job_with_grandchild),
                          {'pid_file': pid_file}, timeout_s=SURE, grace_s=0.5,
                          work_root=root)
    assert _wait_until(lambda: os.path.exists(pid_file), 30)
    with open(pid_file, encoding='ascii') as handle:
        group = int(handle.read())
    assert runner.cancel(ident) and runner.wait(ident, 5.0)
    assert runner.status(ident)['state'] == 'cancelled'
    assert jp.group_pids(group) == []


@posix
def test_kuyrugun_sure_siniri_sureci_gercekten_oldurur(root, tmp_path):
    """Bugünkü iş parçacığı kuyruğu süresi dolan hesabı arkada bırakıyor."""
    pid_file = str(tmp_path / 'grup')
    runner = JobRunner(max_workers=1, job_timeout_seconds=3.0)
    ident = runner.submit(jp.run_in_process, _target(job_with_grandchild),
                          {'pid_file': pid_file}, timeout_s=SURE, grace_s=0.5,
                          work_root=root)
    assert _wait_until(lambda: os.path.exists(pid_file), 30)
    with open(pid_file, encoding='ascii') as handle:
        group = int(handle.read())
    assert _wait_until(lambda: runner.status(ident)['timed_out'], 10.0)
    assert _wait_until(lambda: not jp.group_pids(group), 5.0)


def test_kuyruga_kesir_yalniz_gercek_sayactan_gider(root):
    seen = []
    jp.run_in_process(_target(job_counted), {'steps': 3}, timeout_s=SURE,
                      work_root=root, progress_callback=seen.append)
    assert all(0.0 <= f <= 1.0 for f in seen)


def test_ilerleme_cagrisi_istisna_atarsa_surec_olur(root, tmp_path):
    def _cancelled(_fraction):
        raise JobCancelled('dur')
    with pytest.raises(JobCancelled):
        jp.run_in_process(_target(job_counted_then_waits), timeout_s=SURE,
                          work_root=root, progress_callback=_cancelled)
    assert os.listdir(root) == []


def job_counted_then_waits(progress):
    progress('adım', done=1, total=2)
    time.sleep(SURE)


# ----------------------------------------------------- dondurulmuş uygulama
def test_dondurulmus_uygulamada_kanca_yoksa_is_baslamaz(root, monkeypatch):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(jp, '_frozen_hook_ready', False)
    monkeypatch.setattr(jp.subprocess, 'Popen', lambda *a, **k: pytest.fail(
        'kanca yokken süreç açıldı'))
    with pytest.raises(jp.JobProcessError) as caught:
        jp.ProcessJob(_target(job_square), {'x': 1}, timeout_s=SURE,
                      work_root=root)
    assert caught.value.code == 'frozen_hook_missing'
    assert os.listdir(root) == []


def test_dondurulmus_uygulamada_kanca_varsa_komut(monkeypatch):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(jp, '_frozen_hook_ready', False)
    jp.dispatch_child(['HRMA'])
    assert jp.child_command('/x/spec.json') == [
        sys.executable, jp.CHILD_FLAG, '/x/spec.json']


# ------------------------------------------------ Windows (yapı sınaması)
def test_windows_job_object_yapisi():
    """Bu makinede koşturulamaz; yapı boyutu ve bayraklar sınanır.

    64 bit JOBOBJECT_EXTENDED_LIMIT_INFORMATION 144 bayttır; boyut yanlışsa
    ``SetInformationJobObject`` ERROR_BAD_LENGTH döndürür.
    """
    assert ctypes.sizeof(jp._BasicLimits) == 64
    assert ctypes.sizeof(jp._ExtendedLimits) == 144
    assert jp._windows_limits(None).BasicLimitInformation.LimitFlags == 0x2000
    limits = jp._windows_limits(10 ** 9)
    assert limits.BasicLimitInformation.LimitFlags == 0x2200
    assert limits.JobMemoryLimit == 10 ** 9
