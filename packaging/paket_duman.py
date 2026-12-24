#!/usr/bin/env python3
"""Paketlenmiş HRMA'nın duman testi: kitaplıklar ve AÇTIĞI HER ALT SÜREÇ.

Paketin KENDİ Python'uyla koşar; kaynak ağaca ve geliştiricinin kitaplıklarına
bakmaz:

    macOS   packaging/test_bundle_mac.sh çağırır (Homebrew ve Anaconda okunamaz
            hâlde: kullanıcının Mac'inde onlar yoktur)
    Windows kurulu klasörde:  python\\python.exe app\\paket_duman.py

Paket düzeni dondurulmuş (PyInstaller) değildir: ``sys.executable`` gerçek
Python'dur, ama ``libs/`` ile ``app/`` yolunu açılış betiği ekler. Alt süreç açan
her yer o yolu kendisi taşımak zorundadır; burada her biri gerçekten açılır.
Süreç açan yerlerin listesi ``tests/test_v310_paket_icerik.py``dedir.

Çıkış: 0 hepsi geçti, 1 en az biri kaldı. Son satır tek satır JSON'dur.
"""
import argparse
import json
import math
import os
import site
import subprocess
import sys
import tempfile
import time

os.environ.setdefault('MPLBACKEND', 'Agg')
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'     # denenen paket değişmez (kod imzası)
sys.dont_write_bytecode = True

#: Alt süreç başına üst sınır (s). Yeni derlenmiş paketin ilk açılışında her yerel
#: kitaplık virüs tarayıcısından geçer: 27 modülün ilk yüklenmesi 566 s ölçüldü
#: (24 Ara 2026, dolu makine); sınır takılmaya karşıdır, hız ölçütü değildir.
SURE_S = float(os.environ.get('HRMA_DUMAN_SURE_S', 1200))

#: Ürünün çalışırken içe aktardığı, pakete kurulan modüller. Eksik olanı HRMA
#: çoğu yerde sessizce yedekle karşılar; burada yokluk HATADIR.
MODULLER = ('numpy', 'scipy', 'pandas', 'matplotlib', 'plotly', 'kaleido', 'flask',
            'flask_cors', 'waitress', 'requests', 'aiohttp', 'bs4', 'lxml', 'PIL',
            'openpyxl', 'reportlab', 'ezdxf', 'shapely', 'trimesh', 'manifold3d',
            'CoolProp', 'cantera', 'rocketcea.cea_obj', 'build123d', 'ocp_gordon',
            'gmsh', 'webview')


def yollari_kur(app, libs):
    """``launcher._setup_paths`` ile aynı sıra: önce app/, sonra libs/."""
    site.addsitedir(libs)
    for yol in (libs, app):
        if yol in sys.path:
            sys.path.remove(yol)
        sys.path.insert(0, yol)


def d_kitapliklar():
    import importlib
    eksik = []
    for ad in MODULLER:
        try:
            importlib.import_module(ad)
        except Exception as hata:                      # noqa: BLE001 - rapora yazılır
            eksik.append(f'{ad}: {type(hata).__name__}: {str(hata)[:200]}')
    if eksik:
        raise RuntimeError('; '.join(eksik))
    return f'{len(MODULLER)} modül'


def d_rocketcea():
    """LOX/LH2, 100 bar, O/F 6: c* 2200–2450 m/s olmalı (CEA; Sutton Tablo 5-5 bandı)."""
    from rocketcea.cea_obj import CEA_Obj
    c = CEA_Obj(oxName='LOX', fuelName='LH2').get_Cstar(Pc=1450.0, MR=6.0) * 0.3048
    if not 2200.0 < c < 2450.0:
        raise RuntimeError(f'c* = {c}')
    return f'LOX/LH2 c* = {c:.1f} m/s'


def d_gmsh():
    """Kenarı 1 olan küpün ağ hacmi 1 olmalı (düz yüz: ağ hacmi kesindir)."""
    import gmsh
    import numpy as np
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber('General.Terminal', 0)
        gmsh.model.occ.addBox(0, 0, 0, 1, 1, 1)
        gmsh.model.occ.synchronize()
        gmsh.model.mesh.generate(3)
        etiket, xyz, _ = gmsh.model.mesh.getNodes()
        konum = dict(zip(etiket.tolist(), np.asarray(xyz).reshape(-1, 3)))
        _, dugum = gmsh.model.mesh.getElementsByType(4)
    finally:
        gmsh.finalize()
    t = np.array([konum[k] for k in dugum.tolist()]).reshape(-1, 4, 3)
    hacim = abs(np.einsum('ij,ij->i', np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]),
                          t[:, 3] - t[:, 0])).sum() / 6.0
    if len(t) < 6 or abs(hacim - 1.0) > 1e-9:
        raise RuntimeError(f'{len(t)} dörtyüzlü, hacim {hacim!r}')
    return f'{len(t)} dörtyüzlü, hacim {hacim:.12f}'


def d_is_sureci():
    """3B akış, gerilme, oda ve tasarım araması bu yoldan ayrı süreçte koşar."""
    from hrma.utils.job_process import run_in_process
    s = run_in_process('hrma.cfd_native:status', {}, timeout_s=SURE_S)
    if set(s) != {'cfd', 'liquid'}:
        raise RuntimeError(f'beklenmeyen dönüş: {s!r}')
    return 'çekirdekler: ' + ', '.join(f'{k} {v["status"]}' for k, v in s.items())


def d_cad_iscileri():
    """CAD havuzu ``multiprocessing`` spawn açar; çocuk ana betiği yeniden yükler."""
    from hrma.export import cad_workers
    os.environ[cad_workers.WORKERS_ENV] = '2'
    with cad_workers.session(cad_workers.worker_count()) as havuz:
        if havuz is None:
            raise RuntimeError('havuz açılmadı')
        kimlik = {havuz.submit(cad_workers._ready).result(timeout=SURE_S) for _ in range(6)}
    if not kimlik or os.getpid() in kimlik:
        raise RuntimeError(f'iş ana süreçte koştu: {kimlik}')
    return f'{len(kimlik)} yan süreç yanıt verdi'


def d_mcp():
    """Yapay zekâ panelinin araç sunucusu: el sıkışma ve araç listesi."""
    from hrma.ai_bridge.wiring import mcp_command
    from hrma.mcp.tools import TOOLS
    istek = [
        {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-06-18', 'capabilities': {},
            'clientInfo': {'name': 'paket-duman', 'version': '1'}}},
        {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
        {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list', 'params': {}}]
    with tempfile.TemporaryDirectory(prefix='hrma_duman_') as d:
        s = subprocess.run(mcp_command(1, d, d), capture_output=True, encoding='utf-8',
                           input=''.join(json.dumps(x) + '\n' for x in istek),
                           timeout=SURE_S, cwd=d)
    yanit = {y.get('id'): y for y in map(json.loads, filter(str.strip, s.stdout.splitlines()))}
    araclar = [t['name'] for t in yanit.get(2, {}).get('result', {}).get('tools', ())]
    if sorted(araclar) != sorted(t['name'] for t in TOOLS):
        raise RuntimeError(f'araç listesi tutmuyor: {araclar}; stderr {s.stderr[-300:]!r}')
    return f'{len(araclar)} araç'


def d_olcum():
    """``python -m hrma.olcum``: bir vakasını kendi alt sürecinde koşar."""
    from hrma.olcum import paket
    ad = 'fea_3b'
    s = paket.vaka_kos(ad, sinir=SURE_S)
    if s['status'] == 'failed':
        raise RuntimeError(f'{ad}: {s}')
    return f'{ad}: {s["status"]}'


def d_sema():
    """Sayfaların şablonları ve kılavuz metni paketin içinden okunur."""
    from hrma.app import app
    istemci, kotu, n = app.test_client(), [], 0
    for kural in app.url_map.iter_rules():
        yol = kural.rule
        if 'GET' not in kural.methods or '<' in yol or not (
                yol == '/' or yol.startswith('/yeni') or yol.count('/') == 1):
            continue
        n += 1
        kod = istemci.get(yol, headers={'Host': '127.0.0.1'}).status_code
        if kod >= 500 or (yol.startswith('/yeni/kilavuz') and kod != 200):
            kotu.append(f'{yol} -> {kod}')
    if kotu or n < 10:
        raise RuntimeError(f'{n} sayfa, kötü: {kotu}')
    return f'{n} sayfa'


DENEMELER = (('kitapliklar', d_kitapliklar), ('rocketcea', d_rocketcea), ('gmsh', d_gmsh),
             ('is_sureci', d_is_sureci), ('cad_iscileri', d_cad_iscileri), ('mcp', d_mcp),
             ('olcum', d_olcum), ('sayfalar', d_sema))


def main(argv=None):
    burasi = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--app', default=burasi, help='paketin app/ dizini')
    ap.add_argument('--libs', help='paketin libs/ dizini (varsayılan app/../libs)')
    ap.add_argument('--yalniz', help='virgülle ayrılmış deneme adları')
    a = ap.parse_args(argv)
    app = os.path.abspath(a.app)
    libs = os.path.abspath(a.libs or os.path.join(app, os.pardir, 'libs'))
    yollari_kur(app, libs)
    # Gerçek açılışta ana betik launcher.py'dir; spawn çocuğu onu yeniden yükler.
    acilis = os.path.join(app, 'launcher.py')
    if os.path.isfile(acilis):
        sys.modules['__main__'].__file__ = acilis
    secili = set((a.yalniz or '').split(',')) - {''}
    sonuc, kaldi = {}, 0
    for ad, islev in DENEMELER:
        if secili and ad not in secili:
            continue
        t = time.perf_counter()
        try:
            durum, bilgi = 'gecti', islev()
        except Exception as hata:                      # noqa: BLE001 - rapora yazılır
            durum, bilgi, kaldi = 'kaldi', f'{type(hata).__name__}: {hata}', kaldi + 1
        sure = time.perf_counter() - t
        assert math.isfinite(sure)
        print(f'  {"GEÇTİ" if durum == "gecti" else "KALDI"}  {ad} ({sure:.1f} s): {bilgi}',
              flush=True)
        sonuc[ad] = {'status': durum, 'detail': bilgi, 'seconds': round(sure, 2)}
    print(json.dumps(sonuc, ensure_ascii=True))
    return 1 if kaldi or not sonuc else 0


if __name__ == '__main__':
    sys.exit(main())
