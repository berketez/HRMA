# hrma/olcum/paket.py — vakaları koşar, donanımı okur, JSON + metin özeti yazar
"""``python -m hrma.olcum --out <dizin>`` (ya da ``HRMA_OLCUM_OUT``).

* Çıktı dizini ZORUNLUDUR; paket kendiliğinden masaüstüne ya da başka yere yazmaz.
* Her vaka ayrı süreçte koşar: biri çökerse ya da süre sınırını aşarsa ötekiler
  sürer, neden yazılır. Her vaka aynı süreçte iki kez çağrılır: ilk süre
  (içe aktarma ve ısınma dahil) ve ikinci süre (yalnız hesap).
* Ölçülemeyen alan ``null`` + ``*_basis`` (neden). Kullanıcı adı, bilgisayar adı
  ve dosya yolu yazılmaz: dosya başkasına gönderilmek içindir.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import pathlib
import platform
import re
import subprocess
import sys
import tempfile
import time

from hrma.olcum.vakalar import VAKALAR, Atlandi

SEMA = 'hrma-olcum/1'
#: Bir vakanın üst süresi (s). Bu Mac'te en uzun vaka saniyeler sürer; pay,
#: yavaş ve yüklü bilgisayar içindir.
VAKA_SURE_SINIRI = 900
_IM = '@@OLCUM@@'


# --- donanım --------------------------------------------------------------------

def _komut(*a, sure=20):
    try:
        s = subprocess.run(a, capture_output=True, text=True, timeout=sure,
                           encoding='utf-8', errors='replace')
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (s.stdout.strip() or None) if s.returncode == 0 else None


def _tam(metin):
    return int(metin) if metin and metin.strip().isdigit() else None


def _windows_bellek_ve_yuk():
    """(RAM bayt, 1 s'lik işlemci kullanımı %) — Win32 çağrılarıyla."""
    import ctypes

    class Bellek(ctypes.Structure):
        _fields_ = [('n', ctypes.c_ulong), ('yuk', ctypes.c_ulong)] + [
            (f'a{i}', ctypes.c_ulonglong) for i in range(7)]
    b = Bellek()
    b.n = ctypes.sizeof(b)
    ram = b.a0 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(b)) else None

    def an():
        t = [ctypes.c_ulonglong() for _ in range(3)]      # boşta, çekirdek, kullanıcı
        ctypes.windll.kernel32.GetSystemTimes(*map(ctypes.byref, t))
        return t[0].value, t[1].value + t[2].value
    b0, t0 = an()
    time.sleep(1.0)
    b1, t1 = an()
    return ram, (100.0 * (1 - (b1 - b0) / (t1 - t0)) if t1 > t0 else None)


def donanim():
    d = dict(os=platform.system(), os_version=platform.release(), machine=platform.machine(),
             logical_cores=os.cpu_count(), cpu=None, physical_cores=None,
             performance_cores=None, efficiency_cores=None, ram_gb=None,
             load=None, load_basis=None)
    ram = None
    if sys.platform == 'darwin':
        def ctl(ad):
            return _komut('sysctl', '-n', ad)
        d['os_version'] = platform.mac_ver()[0]
        d['cpu'], ram = ctl('machdep.cpu.brand_string'), _tam(ctl('hw.memsize'))
        d['physical_cores'] = _tam(ctl('hw.physicalcpu'))
        d['performance_cores'] = _tam(ctl('hw.perflevel0.physicalcpu'))
        d['efficiency_cores'] = _tam(ctl('hw.perflevel1.physicalcpu'))
    elif os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as k:
                d['cpu'] = winreg.QueryValueEx(k, 'ProcessorNameString')[0].strip()
        except OSError:
            pass
        d['physical_cores'] = _tam(_komut(
            'powershell', '-NoProfile', '-Command',
            '(Get-CimInstance Win32_Processor | Measure-Object NumberOfCores -Sum).Sum'))
        ram, yuk = _windows_bellek_ve_yuk()
        d['load'], d['load_basis'] = yuk, 'cpu_percent_1s'
    else:
        try:
            bilgi = pathlib.Path('/proc/cpuinfo').read_text(encoding='utf-8')
            d['cpu'] = next((s.split(':', 1)[1].strip() for s in bilgi.splitlines()
                             if s.startswith('model name')), None)
            ram = 1024 * int(pathlib.Path('/proc/meminfo').read_text().split()[1])
        except (OSError, ValueError, IndexError):
            pass
    if d['load'] is None and hasattr(os, 'getloadavg'):
        d['load'], d['load_basis'] = os.getloadavg()[0], 'load_average_1min'
    d['ram_gb'] = None if ram is None else round(ram / 2 ** 30, 1)
    gpu = _komut('nvidia-smi', '--query-gpu=name', '--format=csv,noheader')
    d['gpu'] = gpu.splitlines()[0] if gpu else None
    d['gpu_basis'] = 'nvidia-smi' if gpu else 'nvidia-smi yok ya da NVIDIA kart yok'
    d['gpu_used'] = False                      # HRMA hesabı ekran kartı kullanmaz
    return d


def surumler():
    from importlib import metadata

    import hrma
    s = {'hrma': getattr(hrma, '__version__', None), 'python': platform.python_version()}
    for ad in ('numpy', 'scipy', 'numba'):
        try:
            s[ad] = metadata.version(ad)
        except metadata.PackageNotFoundError:
            s[ad] = None
    yol = pathlib.Path(hrma.__file__).resolve().parents[1] / 'BUILD_INFO.json'
    try:
        b = json.loads(yol.read_text(encoding='utf-8'))
        s['build_sha'], s['build_basis'] = b.get('sha'), 'BUILD_INFO.json'
    except (OSError, ValueError):
        s['build_sha'], s['build_basis'] = None, 'BUILD_INFO.json yok (kaynak ağaçtan koşuluyor)'
    from hrma.cfd_native import status
    s['native_cores'] = {c: {k: v for k, v in d.items() if k in (
        'status', 'reason_code', 'reason_tr', 'build', 'compiler', 'core_version',
        'source_digest', 'python_abi', 'fp_contract')} for c, d in status().items()}
    return s


# --- vakalar --------------------------------------------------------------------

def _sayilar_sonlu(sonuc):
    kotu = [k for k, v in sonuc.items() if isinstance(v, float) and not math.isfinite(v)]
    if kotu:
        raise RuntimeError(f'sonlu olmayan sonuç: {kotu}')
    return sonuc


def vaka_cocuk(ad):
    """Alt süreç gövdesi: vakayı iki kez koşar, tek satır JSON basar."""
    islev = {a: f for a, f, _ in VAKALAR}[ad]
    d = dict(status='ok', reason=None, first_s=None, second_s=None, result=None)
    try:
        t = time.perf_counter()
        d['result'] = _sayilar_sonlu(islev())
        d['first_s'] = time.perf_counter() - t
        t = time.perf_counter()
        ikinci = islev()
        d['second_s'] = time.perf_counter() - t
        sure = ('wall_time_s',)
        d['repeat_identical'] = ({k: v for k, v in ikinci.items() if k not in sure}
                                 == {k: v for k, v in d['result'].items() if k not in sure})
    except Atlandi as exc:
        d.update(status='skipped', reason=str(exc))
    except Exception as exc:                               # noqa: BLE001 - rapora yazılır
        d.update(status='failed', reason=f'{type(exc).__name__}: {exc}'[:600], result=None)
    print(_IM + json.dumps(d, ensure_ascii=False), flush=True)


def vaka_kos(ad, sinir=VAKA_SURE_SINIRI):
    bos = dict(first_s=None, second_s=None, result=None)
    with tempfile.TemporaryDirectory(prefix='hrma_olcum_') as d:   # hesap yan dosyaları
        try:
            s = subprocess.run([sys.executable, '-m', 'hrma.olcum', '--vaka', ad],
                               capture_output=True, timeout=sinir, cwd=d, encoding='utf-8',
                               errors='replace', env=_cocuk_ortami())
        except subprocess.TimeoutExpired:
            return dict(status='failed', reason=f'süre sınırı aşıldı ({sinir} s)', **bos)
    satir = [x for x in s.stdout.splitlines() if x.startswith(_IM)]
    if not satir:
        return dict(status='failed', reason=f'alt süreç çıkış {s.returncode}, sonuç basmadı',
                    stderr_tail=[x[:200] for x in s.stderr.splitlines()[-5:]], **bos)
    return json.loads(satir[-1][len(_IM):])


def _cocuk_ortami():
    """Alt süreç bu sürecin modül yollarını görür (paketli kurulumda libs/ ve app/)."""
    kok = str(pathlib.Path(__file__).resolve().parents[2])
    yollar = [kok, *[y for y in sys.path if y and y != kok]]
    return dict(os.environ, PYTHONPATH=os.pathsep.join(yollar), PYTHONUTF8='1',
                PYTHONDONTWRITEBYTECODE='1', MPLBACKEND='Agg')


# --- çıktı ----------------------------------------------------------------------

def kisisel_iz_sil(x):
    """Hata iletilerindeki ev dizini, kullanıcı ve bilgisayar adını siler (özyinelemeli)."""
    if isinstance(x, dict):
        return {k: kisisel_iz_sil(v) for k, v in x.items()}
    if isinstance(x, list):
        return [kisisel_iz_sil(v) for v in x]
    if not isinstance(x, str):
        return x
    ev = pathlib.Path.home()
    for iz, yerine in ((str(ev), '~'), (ev.as_posix(), '~')):
        x = x.replace(iz, yerine)
    for iz, yerine in ((ev.name, '<kullanıcı>'), (platform.node(), '<bilgisayar>')):
        if len(iz) > 2:
            x = re.sub(rf'(?<!\w){re.escape(iz)}(?!\w)', yerine, x)
    return x


def ozet(belge):
    h, s = belge['hardware'], belge['versions']
    satir = [f'HRMA ölçümü — {belge["measured_at"]}',
             f'Bilgisayar : {h["cpu"] or "işlemci adı okunamadı"}, {h["logical_cores"]} mantıksal '
             f'çekirdek, {h["ram_gb"] or "?"} GB bellek, {h["os"]} {h["os_version"]}',
             f'Sürüm      : HRMA {s["hrma"]}, Python {s["python"]}',
             'Ekran kartı: ' + (h['gpu'] or 'okunamadı') + ' (HRMA hesapta kullanmaz)', '']
    for ad, k in belge['cases'].items():
        durum = (f'{k["first_s"]:8.2f} s  {k["second_s"]:8.2f} s' if k['status'] == 'ok'
                 else {'skipped': 'ATLANDI', 'failed': 'HATA'}[k['status']])
        satir.append(f'{ad:18s}{durum}   {k["title"]}')
        if k['reason']:
            satir.append(' ' * 18 + k['reason'][:200])
    satir += ['', 'Sütunlar: ilk koşu (açılış dahil), ikinci koşu (yalnız hesap).']
    return '\n'.join(satir) + '\n'


def karsilastir(yol_a, yol_b):
    """İki ölçüm dosyasını yan yana yazar: süre oranı ve en büyük bağıl sonuç farkı."""
    a, b = (json.loads(pathlib.Path(y).read_text(encoding='utf-8')) for y in (yol_a, yol_b))
    print(f'A: {a["hardware"]["cpu"]} · HRMA {a["versions"]["hrma"]}\n'
          f'B: {b["hardware"]["cpu"]} · HRMA {b["versions"]["hrma"]}')
    print(f'{"vaka":18s}{"A (s)":>10s}{"B (s)":>10s}{"B/A":>8s}  en büyük bağıl sonuç farkı')
    for ad in a['cases']:
        x, y = a['cases'][ad], b['cases'].get(ad, {'status': 'yok', 'reason': None})
        if x['status'] != 'ok' or y['status'] != 'ok':
            print(f'{ad:18s} A {x["status"]}, B {y["status"]}: {y["reason"] or x["reason"]}')
            continue
        # Süre ve yineleme sayısı sonuç değildir (yuvarlama yolu platforma bağlıdır).
        disi = ('wall_time_s', 'residual', 'residual_calls', 'mass_imbalance', 'volume_drift')
        fark = max((abs(v - y['result'][k]) / max(abs(v), 1e-300), k)
                   for k, v in x['result'].items() if isinstance(v, (int, float))
                   and not isinstance(v, bool) and k not in disi)
        print(f'{ad:18s}{x["second_s"]:10.2f}{y["second_s"]:10.2f}'
              f'{y["second_s"] / x["second_s"]:8.2f}  {fark[0]:.1e} ({fark[1]})')
    return 0


def main(argv=None):
    for akis in (sys.stdout, sys.stderr):                  # Windows konsolu
        if hasattr(akis, 'reconfigure'):
            akis.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(prog='python -m hrma.olcum', description=__doc__.splitlines()[0])
    ap.add_argument('--out', default=os.environ.get('HRMA_OLCUM_OUT'),
                    help='çıktı dizini (zorunlu; ya da HRMA_OLCUM_OUT)')
    ap.add_argument('--yalniz', help='virgülle ayrılmış vaka adları')
    ap.add_argument('--karsilastir', nargs=2, metavar=('A.json', 'B.json'))
    ap.add_argument('--vaka', help=argparse.SUPPRESS)
    s = ap.parse_args(argv)
    if s.vaka:
        vaka_cocuk(s.vaka)
        return 0
    if s.karsilastir:
        return karsilastir(*s.karsilastir)
    if not s.out:
        ap.error('--out <dizin> verin (paket kendiliğinden bir yere yazmaz)')
    secili = [a for a, _, _ in VAKALAR]
    if s.yalniz:
        istenen = s.yalniz.split(',')
        if set(istenen) - set(secili):
            ap.error(f'bilinmeyen vaka: {sorted(set(istenen) - set(secili))}; olanlar {secili}')
        secili = [a for a in secili if a in istenen]
    cikti = pathlib.Path(s.out)
    cikti.mkdir(parents=True, exist_ok=True)
    simdi = datetime.datetime.now().astimezone()
    print('HRMA ölçümü başladı. Bilgisayarı bu sırada başka işte kullanmayın.', flush=True)
    belge = dict(schema=SEMA, measured_at=simdi.strftime('%Y-%m-%d %H:%M %z'),
                 hardware=donanim(), versions=surumler(), cases={})
    for i, ad in enumerate(secili, 1):
        baslik = {a: b for a, _, b in VAKALAR}[ad]
        print(f'[{i}/{len(secili)}] {baslik} ...', end=' ', flush=True)
        k = belge['cases'][ad] = {'title': baslik, **vaka_kos(ad)}
        print(f'{k["first_s"]:.2f} s' if k['status'] == 'ok' else k['status'], flush=True)
    belge = kisisel_iz_sil(belge)
    govde = f'hrma_olcum_{platform.system().lower()}_{simdi:%Y%m%d_%H%M}'
    (cikti / f'{govde}.json').write_text(
        json.dumps(belge, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    (cikti / f'{govde}.txt').write_text(ozet(belge), encoding='utf-8')
    print('\n' + ozet(belge) + f'\nGönderilecek dosya: {cikti / (govde + ".json")}')
    return 1 if any(k['status'] == 'failed' for k in belge['cases'].values()) else 0
