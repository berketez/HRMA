#!/usr/bin/env python3
# tools/cfd_native_platform_olcum.py — yerel çekirdeklerin platform aracı (A15; N-0c, P1a, P1)
"""Derleme, sınama, ölçüm ve pakete koyma: CI ile paket betiklerinin ortak gövdesi.

    python tools/cfd_native_platform_olcum.py liste [--parca i/n]
    python tools/cfd_native_platform_olcum.py testler --parca i/n [-- pytest seçenekleri]
    python tools/cfd_native_platform_olcum.py olc --out <dizin> [--yapilar ref,fast|dagitilan]
    python tools/cfd_native_platform_olcum.py paketle --platform macos|windows \\
        --dizin <tekerlek dizini> --libs <paket libs/> --build-info <BUILD_INFO.json>

``liste``    yerel derleme isteyen test dosyaları; KAYNAKTAN türetilir (elle liste
             yok): ``tests.cfd_native.derle``'yi doğrudan ya da başka bir ``tests``
             modülü üzerinden kullanan her ``test_*.py``.
``testler``  o kümenin bir parçasını ``HRMA_NATIVE_ZORUNLU=1`` ile koşar (önkoşul
             eksikliği atlama değil HATA).
``olc``      iki çekirdeği derler, üç kısa vakayı koşar, ``platform_olcum.json``
             ve tekerlekleri yazar. Ölçülemeyen alan ``None`` + neden.
``paketle``  tekerleği denetler (etiket, sürüm, kaynak özeti, yapı, bağımlılıklar)
             ve pakete koyar. Çıkış: 0 kondu, 3 tekerlek YOK (paket çekirdeksiz;
             ``BUILD_INFO.json``'a yazılır), 1 tekerlek var ama YANLIŞ.

PYTEST EKLENTİSİ. ``-p tools.cfd_native_platform_olcum`` ve
``HRMA_NATIVE_TESTLERI=haric`` birlikteyken aynı küme toplanmaz: CI'ın ana işi
yerel derleme yapmaz, süresi ve atlama bütçesi değişmez. Küme iki yerde de
aynı işlevden geldiği için yeni bir dosya "ne orada ne burada" kalamaz.
"""

from __future__ import annotations

import argparse
import ast
import functools
import json
import os
import pathlib
import platform
import re
import struct
import subprocess
import sys
import time
import warnings
import zipfile

KOK = pathlib.Path(__file__).resolve().parents[1]
#: Çekirdek → (eklenti, kaynak dizini). hrma/cfd_native CORES ile aynı (bekçi var).
CEKIRDEKLER = {'cfd': ('hrma_cfd_native', 'native/cfd'),
               'liquid': ('hrma_liquid_native', 'native/liquid')}
#: Paket platformu → beklenen tekerlek etiketi (macOS alt sürümü derle.sh'de).
ETIKET = {'macos': 'cp312-cp312-macosx_11_0_arm64', 'windows': 'cp312-cp312-win_amd64'}
#: Windows eklentisinin isteyebileceği DLL'ler: gömülü Python'un kendisi, Windows
#: 10+ parçaları. VCRUNTIME140* gömülü Python'dadır; MSVCP140 DEĞİLDİR.
IZINLI_DLL = re.compile(r'^(python3\d*|kernel32|ntdll|ucrtbase|api-ms-win-[\w-]+|'
                        r'vcruntime140(_1)?)\.dll$', re.I)
KUNYE = re.compile(rb'HRMA-KUNYE api=(\d+) core=(\S*) build=(\w+) digest=([0-9a-f]{64})')
HARIC_DEGISKENI = 'HRMA_NATIVE_TESTLERI'


# --- yerel derleme isteyen testler ------------------------------------------

def _tests_ithalleri(yol, kok):
    """(``derle``'yi doğrudan kullanıyor mu, ithal ettiği tests.* modül dosyaları)."""
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', SyntaxWarning)      # taranan dosyanın kendi sorunu
        agac = ast.parse(yol.read_text(encoding='utf-8'))
    dogrudan, moduller = False, set()

    def ekle(modul):
        p = kok.joinpath(*modul.split('.'))
        if p.with_suffix('.py').is_file():
            moduller.add(p.with_suffix('.py'))
        elif (p / '__init__.py').is_file():
            moduller.add(p / '__init__.py')
    for d in ast.walk(agac):
        if isinstance(d, ast.ImportFrom):
            modul = d.module or ''
            if d.level:
                paket = yol.relative_to(kok).parts[:-1]
                paket = paket[:len(paket) - (d.level - 1)]
                modul = '.'.join([*paket, *([modul] if modul else [])])
            if not modul.startswith('tests'):
                continue
            for ad in d.names:
                if modul == 'tests.cfd_native' and ad.name == 'derle':
                    dogrudan = True
                ekle(f'{modul}.{ad.name}')
            if modul != 'tests.cfd_native':
                ekle(modul)
        elif isinstance(d, ast.Import):
            for ad in d.names:
                if ad.name.startswith('tests.'):
                    ekle(ad.name)
    return dogrudan, moduller


@functools.lru_cache(maxsize=None)
def yerel_test_dosyalari(kok=KOK):
    """Yerel derleme isteyen test dosyaları (depo köküne göre, sıralı)."""
    kok = pathlib.Path(kok)
    onbellek = {}

    def ister(yol, yigin=()):
        if yol in onbellek:
            return onbellek[yol]
        if yol in yigin:
            return False
        dogrudan, moduller = _tests_ithalleri(yol, kok)
        sonuc = dogrudan or any(ister(m, (*yigin, yol)) for m in moduller)
        onbellek[yol] = sonuc
        return sonuc
    dosyalar = []
    for yol in sorted((kok / 'tests').rglob('test_*.py')):
        conftest = [d / 'conftest.py' for d in yol.parents
                    if d != kok / 'tests' and (kok / 'tests') in d.parents]
        if ister(yol) or any(c.is_file() and ister(c) for c in conftest):
            dosyalar.append(yol.relative_to(kok).as_posix())
    return tuple(dosyalar)


def pytest_ignore_collect(collection_path, config):
    """Ana CI işi: yerel derleme isteyen dosyalar toplanmaz (ayrı işte koşar)."""
    if os.environ.get(HARIC_DEGISKENI) != 'haric' or collection_path.suffix != '.py':
        return None
    try:
        goreli = collection_path.resolve().relative_to(KOK).as_posix()
    except ValueError:
        return None
    return True if goreli in yerel_test_dosyalari() else None


#: Ölçülen dosya süreleri (s, junit; kaynak SURE_KAYNAGI). Yalnız dengeleme içindir;
#: listede olmayan dosya ortanca alır, hiçbir dosya düşmez.
SURE_KAYNAGI = 'Apple M4 Max, 23 Ara 2026, nice 15, makine paylaşımlı'
SURELER = {
    'tests/cfd/dogrulama_v310/test_lule_ve_koni_2b.py': 2.6,
    'tests/cfd/dogrulama_v310/test_mms_2b.py': 8.8,
    'tests/cfd_native/test_e3_aki.py': 143.3,
    'tests/cfd_native/test_e3_cozucu.py': 44.4,
    'tests/cfd_native/test_e3_geometri.py': 1.1,
    'tests/cfd_native/test_e3_ortak.py': 0.5,
    'tests/cfd_native/test_euler_carbuncle.py': 3.9,
    'tests/cfd_native/test_euler_dogrulama.py': 12.9,
    'tests/cfd_native/test_euler_hiz.py': 0.2,
    'tests/cfd_native/test_euler_kahin.py': 0.4,
    'tests/cfd_native/test_euler_ortak.py': 0.2,
    'tests/cfd_native/test_euler_yapilar.py': 6.2,
    'tests/cfd_native/test_iskelet.py': 89.9,
    'tests/cfd_native/test_jet_viskoz.py': 11.8,
    'tests/cfd_native/test_mb_ambient.py': 11.6,
    'tests/cfd_native/test_mb_exchange.py': 2.3,
    'tests/cfd_native/test_mb_grid.py': 1.4,
    'tests/cfd_native/test_mb_plume.py': 10.9,
    'tests/cfd_native/test_n3_cozucu.py': 67.5,
    'tests/cfd_native/test_n3_sa.py': 9.4,
    'tests/cfd_native/test_n3_viskoz.py': 20.4,
    'tests/cfd_native/test_ortuk_blok.py': 1.1,
    'tests/cfd_native/test_ortuk_denetim.py': 0.9,
    'tests/cfd_native/test_ortuk_jakobiyen.py': 1.9,
    'tests/cfd_native/test_ortuk_kararli.py': 29.2,
    'tests/cfd_native/test_ortuk_krylov.py': 0.6,
    'tests/cfd_native/test_ortuk_ortak.py': 0.4,
    'tests/cfd_native/test_ortuk_satir.py': 5.8,
    'tests/cfd_native/test_rx_gercek_alev.py': 43.4,
    'tests/cfd_native/test_rx_gercek_cj.py': 145.3,
    'tests/cfd_native/test_rx_gercek_port.py': 7.8,
    'tests/cfd_native/test_rx_ortak.py': 0.0,
    'tests/cfd_native/test_rx_tasinim.py': 37.7,
    'tests/cfd_native/test_rx_uygulama.py': 4.6,
    'tests/cfd_native/test_rx_yanma.py': 113.7,
    'tests/cfd_native/test_sa_kalinti.py': 15.7,
    'tests/cfd_native/test_sa_kaynak.py': 2.6,
    'tests/cfd_native/test_sst_kaynak.py': 0.7,
    'tests/cfd_native/test_surucu_cokblok.py': 12.4,
    'tests/cfd_native/test_surucu_tekblok.py': 49.5,
    'tests/cfd_native/test_viskoz_duvar.py': 5.9,
    'tests/cfd_native/test_viskoz_gradyan.py': 6.2,
    'tests/cfd_native/test_viskoz_kalinti.py': 19.4,
    'tests/cfd_native/test_viskoz_ortak.py': 8.1,
    'tests/chemistry/test_advance.py': 40.6,
    'tests/chemistry/test_equilibrium.py': 4.1,
    'tests/chemistry/test_ignition.py': 23.6,
    'tests/chemistry/test_thermo_kinetics.py': 14.9,
    'tests/chemistry/test_transport.py': 8.0,
    'tests/liquid_native/test_liquid_dogrulama.py': 58.1,
    'tests/liquid_native/test_liquid_plic.py': 18.0,
    'tests/liquid_native/test_liquid_yapi.py': 34.0,
}


def parcala(dosyalar, n):
    """Dosyaları süreye göre n parçaya dengeler (en uzun önce, en boş parçaya)."""
    degerler = sorted(SURELER.values()) or [1.0]
    ortanca = degerler[len(degerler) // 2]
    parcalar = [[0.0, []] for _ in range(n)]
    for d in sorted(dosyalar, key=lambda d: (-SURELER.get(d, ortanca), d)):
        p = min(parcalar, key=lambda q: q[0])
        p[0] += SURELER.get(d, ortanca)
        p[1].append(d)
    return [(round(t, 1), sorted(l)) for t, l in parcalar]


def _parca(metin):
    m = re.fullmatch(r'(\d+)/(\d+)', metin)
    if not m or not 1 <= int(m.group(1)) <= int(m.group(2)):
        raise argparse.ArgumentTypeError(f"'i/n' beklenir (1 ≤ i ≤ n): {metin}")
    return int(m.group(1)), int(m.group(2))


def _secilen(parca):
    dosyalar = yerel_test_dosyalari()
    if not dosyalar:
        raise SystemExit('HATA: yerel derleme isteyen test dosyası bulunamadı')
    return (None, list(dosyalar)) if parca is None else parcala(dosyalar, parca[1])[parca[0] - 1]


def testler(parca, ek):
    sure, dosyalar = _secilen(parca)
    if not dosyalar:
        raise SystemExit('HATA: bu parça boş; parça sayısı dosya sayısını aşıyor')
    print(f'yerel testler: parça {parca}, {len(dosyalar)} dosya, '
          f'beklenen süre {sure} s ({SURE_KAYNAGI})', flush=True)
    ortam = dict(os.environ, HRMA_NATIVE_ZORUNLU='1')
    ortam.pop(HARIC_DEGISKENI, None)
    return subprocess.run([sys.executable, '-m', 'pytest', *dosyalar, '-q', '-rs', *ek],
                          cwd=KOK, env=ortam).returncode


# --- ikili okuma --------------------------------------------------------------

def pe_bagimliliklari(veri):
    """PE (.pyd/.dll) içe aktarma tablosundaki DLL adları. Biçim: Microsoft PE/COFF
    belirtimi (başlık, bölüm tablosu, ithal dizini 1)."""
    if veri[:2] != b'MZ':
        raise ValueError('PE dosyası değil (MZ yok)')
    pe = struct.unpack_from('<I', veri, 0x3C)[0]
    if veri[pe:pe + 4] != b'PE\0\0':
        raise ValueError('PE imzası yok')
    bolum_n, opt_boy = struct.unpack_from('<H', veri, pe + 6)[0], struct.unpack_from('<H', veri, pe + 20)[0]
    opt = pe + 24
    dizin = opt + {0x20B: 112, 0x10B: 96}[struct.unpack_from('<H', veri, opt)[0]]
    ithal = struct.unpack_from('<I', veri, dizin + 8)[0]
    bolumler = [struct.unpack_from('<IIII', veri, opt + opt_boy + 40 * i + 8) for i in range(bolum_n)]

    def konum(rva):
        for sanal_boy, sanal, ham_boy, ham in bolumler:
            if sanal <= rva < sanal + max(sanal_boy, ham_boy):
                return ham + rva - sanal
        raise ValueError(f'RVA bölümde değil: {rva:#x}')
    adlar, k = [], konum(ithal) if ithal else None
    while k is not None:
        ad = struct.unpack_from('<I', veri, k + 12)[0]
        if ad == 0:
            break
        b = konum(ad)
        adlar.append(veri[b:veri.index(b'\0', b)].decode('ascii'))
        k += 20
    return adlar


def kunye_oku(veri):
    """Eklenti ikilisindeki HRMA-KUNYE dizgisi (yüklemeden); yoksa ``None``."""
    m = KUNYE.search(veri)
    return None if m is None else dict(
        api=int(m.group(1)), core_version=m.group(2).decode(), build=m.group(3).decode(),
        source_digest=m.group(4).decode())


# --- pakete koyma ---------------------------------------------------------------

def _kapi():
    if str(KOK) not in sys.path:
        sys.path.insert(0, str(KOK))
    import hrma.cfd_native as kapi
    return kapi


def _proje_surumu(kaynak):
    metin = (KOK / kaynak / 'pyproject.toml').read_text(encoding='utf-8')
    return re.search(r'^version = "([^"]+)"', metin, re.M).group(1)


def tekerlek_denetle(yol, core, hedef):
    """Tekerleğin hataları (boş liste = sağlam) ve künyesi."""
    kapi, (ad, kaynak) = _kapi(), CEKIRDEKLER[core]
    hata, kunye = [], None
    beklenen = f'{ad}-{_proje_surumu(kaynak)}-{ETIKET[hedef]}.whl'
    if yol.name != beklenen:
        hata.append(f'ad {yol.name}, beklenen {beklenen}')
    try:
        with zipfile.ZipFile(yol) as z:
            ikili = [n for n in z.namelist() if n.startswith(ad + '.') and n.endswith(('.so', '.pyd'))]
            if len(ikili) != 1:
                return [*hata, f'tekerlekte tek eklenti beklenir, bulunan {ikili}'], None
            veri = z.read(ikili[0])
    except (OSError, zipfile.BadZipFile) as exc:
        return [*hata, f'tekerlek okunamadı: {exc}'], None
    kunye = kunye_oku(veri)
    if kunye is None:
        return [*hata, 'eklentide HRMA-KUNYE yok (eski derleme)'], None
    beklenenler = dict(api=kapi.CORE_API, core_version=_proje_surumu(kaynak),
                       build=kapi.DEFAULT_BUILD, source_digest=kapi.source_digest(KOK / kaynak))
    hata += [f'{k}: tekerlekte {kunye[k]}, bu ağaçta {v}'
             for k, v in beklenenler.items() if kunye[k] != v]
    if hedef == 'windows':
        try:
            dll = pe_bagimliliklari(veri)
        except (ValueError, KeyError, struct.error) as exc:
            return [*hata, f'PE okunamadı: {exc}'], kunye
        kunye['dll'] = dll
        fazla = [d for d in dll if not IZINLI_DLL.match(d)]
        if fazla:
            hata.append(f'kullanıcı makinesinde bulunmayabilecek DLL: {fazla}')
    return hata, kunye


def _build_info_yaz(yol, kayit):
    veri = json.loads(yol.read_text(encoding='utf-8'))
    veri['native_cores'] = kayit
    yol.write_text(json.dumps(veri, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                   encoding='utf-8')


def _imzali(core, libs):
    """arm64 macOS imzasız eklentiyi yüklemez. Bağlayıcı ad-hoc imza atar; burada
    ölçülür, bozuksa yenilenir, yine tutmazsa paket durur."""
    so = next(libs.glob(CEKIRDEKLER[core][0] + '.*.so'))

    def imza(*a):
        return subprocess.run(['codesign', *a, str(so)], capture_output=True, text=True)
    if imza('--verify', '--strict').returncode:
        imza('--force', '--sign', '-')
    s = imza('--verify', '--strict')
    print(f'      imza {"doğrulandı" if s.returncode == 0 else "TUTMADI: " + s.stderr.strip()}: {so.name}')
    return s.returncode == 0


def paketle(hedef, dizin, libs, build_info):
    kayit, kurulacak, yanlis, eksik = {}, [], [], []
    for core, (ad, _) in CEKIRDEKLER.items():
        bulunan = sorted(dizin.glob(f'{ad}-*.whl')) if dizin.is_dir() else []
        if not bulunan:
            eksik.append(core)
            kayit[core] = {'status': 'absent',
                           'basis': f'no wheel in {dizin.name}/ when the package was built'}
            continue
        if len(bulunan) > 1:
            yanlis.append(f'{core}: birden çok tekerlek {[b.name for b in bulunan]}')
            continue
        hata, kunye = tekerlek_denetle(bulunan[0], core, hedef)
        yanlis += [f'{core}: {h}' for h in hata]
        kurulacak.append(bulunan[0])
        kayit[core] = {'status': 'bundled', 'wheel': bulunan[0].name, **(kunye or {})}
    if yanlis:
        print('HATA (yerel çekirdek): tekerlek var ama bu ağaca ait değil ya da bozuk:')
        for y in yanlis:
            print('   -', y)
        return 1
    if eksik and kurulacak:
        print(f'HATA (yerel çekirdek): yarım küme — {eksik} tekerleği yok, diğeri var.')
        return 1
    if eksik:
        print('!' * 78)
        print('!! BU PAKET YEREL ÇEKİRDEKSİZ ÇIKIYOR: C++ akış (2B/3B/yanma) ve tank')
        print(f'!! çözücüsü {hedef} kullanıcısına ULAŞMAZ. Aranan dizin: {dizin}')
        print('!! Program bu hesapları "bu kurulum yerel çekirdeği içermiyor" diye reddeder.')
        print('!' * 78)
        _build_info_yaz(build_info, kayit)
        return 3
    etiket = ETIKET[hedef].split('-', 2)[2]
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--target', str(libs), '--no-deps',
                    '--no-index', '--disable-pip-version-check', '--upgrade', '--platform', etiket,
                    '--python-version', '3.12', '--implementation', 'cp', '--only-binary=:all:',
                    '--no-warn-script-location', *map(str, kurulacak)], check=True)
    if hedef == 'macos' and not all(_imzali(core, libs) for core in kayit):
        return 1
    _build_info_yaz(build_info, kayit)
    for core, k in kayit.items():
        print(f'      yerel çekirdek {core}: {k["wheel"]} (yapı {k["build"]}, '
              f'kaynak özeti {k["source_digest"][:12]} = bu ağaç)')
    return 0


# --- platform ölçümü ------------------------------------------------------------

_VAKA_KODU = '''
import json, sys
sys.path.insert(0, sys.argv[1])
from hrma.cfd_native import build_info, load, vakalar as v
s = {}
for ad, core, f in (("nozzle_2d", "cfd", v.nozzle_2d), ("nozzle_3d", "cfd", v.nozzle_3d),
                    ("tank_slosh", "liquid", v.tank_slosh)):
    n = int(sys.argv[2])
    k = [f(load(core)) for _ in range(n)]
    t = sorted(x.pop("wall_time_s") for x in k)
    s[ad] = {**k[0], "repeats": n, "wall_time_min_s": t[0], "wall_time_median_s": t[n // 2],
             "repeat_identical": all(x == k[0] for x in k)}
print("SONUC" + json.dumps({"vakalar": s, "duman": v.smoke(),
                            "build_info": {c: build_info(c) for c in ("cfd", "liquid")}}))
'''


def _glibc(veri):
    s = {tuple(map(int, m.split(b'.'))) for m in re.findall(rb'GLIBC_(\d+\.\d+)', veri)}
    return '.'.join(map(str, max(s))) if s else None


def olc(cikti, yapilar, tekrar=3):
    cikti.mkdir(parents=True, exist_ok=True)
    kapi, rapor, basarisiz = _kapi(), {}, []
    for yapi in yapilar:
        r = {'derleme': {}, 'vakalar': None}
        yollar = []
        for core, (ad, kaynak) in CEKIRDEKLER.items():
            hedef = cikti / ('tekerlek' if yapi == kapi.DEFAULT_BUILD else f'tekerlek_{yapi}')
            kok = cikti / 'derleme' / core
            t = time.perf_counter()
            s = subprocess.run(['bash' if os.name != 'nt' else _bash(), f'{kaynak}/derle.sh', yapi,
                                '--tekerlek', hedef.as_posix()], cwd=KOK,
                               env=dict(os.environ, HRMA_NATIVE_BUILD_ROOT=kok.as_posix(),
                                        HRMA_NATIVE_PYTHON=os.environ.get('HRMA_NATIVE_PYTHON')
                                        or pathlib.Path(sys.executable).as_posix()))
            if s.returncode:
                r['derleme'][core] = {'status': 'failed', 'exit_code': s.returncode}
                basarisiz.append(f'{yapi}/{core} derlenmedi')
                continue
            b = json.loads((kok / yapi / 'derleme.json').read_text(encoding='utf-8'))
            ikili = [pathlib.Path(y) for y in b['eklenti'] if y.endswith(('.so', '.pyd'))][0]
            veri = ikili.read_bytes()
            r['derleme'][core] = {
                'status': 'ok', 'seconds': round(time.perf_counter() - t, 1),
                'warnings': b['derleyici_uyari_sayisi'], 'bytes': len(veri),
                'wheel': os.path.basename(b['tekerlek']),
                'dll': pe_bagimliliklari(veri) if ikili.suffix == '.pyd' else None,
                'glibc_min': _glibc(veri) if sys.platform.startswith('linux') else None}
            yollar.append(b['site'])
        if len(yollar) == len(CEKIRDEKLER):
            s = subprocess.run([sys.executable, '-c', _VAKA_KODU, str(KOK), str(tekrar)],
                               capture_output=True, text=True, encoding='utf-8', cwd=cikti,
                               env=dict(os.environ, PYTHONPATH=os.pathsep.join(yollar),
                                        PYTHONUTF8='1', HRMA_NATIVE_BUILD=yapi))
            son = [x for x in s.stdout.splitlines() if x.startswith('SONUC')]
            if son:
                r.update(json.loads(son[-1][5:]))
            else:
                r['vaka_hatasi'] = s.stderr[-2000:]
                basarisiz.append(f'{yapi}: vakalar koşmadı')
        rapor[yapi] = r
    try:
        yuk = os.getloadavg()
    except (OSError, AttributeError):
        yuk = None
    belge = {
        'schema': 'hrma-native-platform/1', 'commit': _git('rev-parse', 'HEAD'),
        'platform': platform.platform(), 'machine': platform.machine(),
        'processor': platform.processor() or None, 'cpu_count': os.cpu_count(),
        'python': sys.version.split()[0], 'load_average': yuk,
        'load_average_basis': None if yuk else 'bu sistemde yük ortalaması yok',
        'yapilar': rapor, 'failures': basarisiz}
    yol = cikti / 'platform_olcum.json'
    yol.write_text(json.dumps(belge, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(f'ölçüm: {yol}')
    for b in basarisiz:
        print('KALDI ', b)
    return 1 if basarisiz else 0


def _bash():
    """Windows'ta Git Bash: 'bash' adı System32'deki WSL başlatıcısını bulabilir."""
    import shutil
    yol = shutil.which('bash')
    if yol is None:
        raise SystemExit('HATA: bash yok (Git for Windows gerekir)')
    return yol


def _git(*a):
    try:
        s = subprocess.run(['git', *a], cwd=KOK, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return s.stdout.strip() if s.returncode == 0 else None


def main(argv=None):
    for akis in (sys.stdout, sys.stderr):                  # Windows konsolu cp1252
        if hasattr(akis, 'reconfigure'):
            akis.reconfigure(encoding='utf-8', errors='replace')
    argv = list(sys.argv[1:] if argv is None else argv)
    argv, ek = (argv[:argv.index('--')], argv[argv.index('--') + 1:]) if '--' in argv else (argv, [])
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    alt = ap.add_subparsers(dest='komut', required=True)
    for ad in ('liste', 'testler'):
        a = alt.add_parser(ad)
        a.add_argument('--parca', type=_parca)
    a = alt.add_parser('olc')
    a.add_argument('--out', type=pathlib.Path, required=True)
    a.add_argument('--yapilar', default='ref,fast',
                   help="virgülle; 'dagitilan' = hrma.cfd_native.DEFAULT_BUILD")
    a.add_argument('--tekrar', type=int, default=3)
    a = alt.add_parser('paketle')
    a.add_argument('--platform', choices=sorted(ETIKET), required=True)
    for ad in ('--dizin', '--libs', '--build-info'):
        a.add_argument(ad, type=pathlib.Path, required=True)
    s = ap.parse_args(argv)
    if s.komut == 'liste':
        print('\n'.join(_secilen(s.parca)[1]))
        return 0
    if s.komut == 'testler':
        return testler(s.parca, ek)
    if s.komut == 'olc':
        yapilar = [_kapi().DEFAULT_BUILD if y == 'dagitilan' else y
                   for y in s.yapilar.split(',') if y]
        return olc(s.out.resolve(), yapilar, s.tekrar)
    return paketle(s.platform, s.dizin, s.libs, s.build_info)


if __name__ == '__main__':
    sys.exit(main())
