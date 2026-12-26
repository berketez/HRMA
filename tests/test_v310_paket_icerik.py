"""3.1.0 paket içeriği bekçisi: ürün dosyası pakete girmezse, ürün pakette olmayan
bir modülü içe aktarırsa ya da beyansız bir alt süreç açarsa KIRMIZI.

Paket düzeni dondurulmuş değildir: gömülü Python + ``libs/`` + ``app/``
(``packaging/build_mac_app.sh``, ``packaging/build_win_payload.sh``). Bu dosya
paket ÜRETMEZ; betiklerin kendi kopyalama satırlarını geçici bir ağaçta koşturur
ve kaynağı AST ile tarar. Gerçek paketin denetimi derleme betiklerinin içindedir
(``paket_icerik.py``, ``kitaplik_yerlestir.py denetle``, ``paket_duman.py``).
"""
import ast
import importlib.util
import pathlib
import plistlib
import re
import shutil
import subprocess
import sys
import zipfile

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
PAKET = KOK / 'packaging'
MAC, WIN = PAKET / 'build_mac_app.sh', PAKET / 'build_win_payload.sh'
BETIKLER = {'mac': (MAC, 'RES'), 'win': (WIN, 'W')}


def _modul(ad):
    tarif = importlib.util.spec_from_file_location(f'v310_{ad}', PAKET / f'{ad}.py')
    modul = importlib.util.module_from_spec(tarif)
    tarif.loader.exec_module(modul)
    return modul


icerik = _modul('paket_icerik')
kitaplik = _modul('kitaplik_yerlestir')


def _kod(yol):
    """Betiğin yorum satırları atılmış, devam satırları birleştirilmiş hâli."""
    satirlar = [s for s in yol.read_text(encoding='utf-8').splitlines()
                if not s.lstrip().startswith('#')]
    return '\n'.join(satirlar).replace('\\\n', ' ')


def _izlenen():
    try:
        return icerik.izlenen(KOK)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip('git yok: izlenen dosya kümesi okunamıyor')


# ---------------------------------------------------------------------------
# 1) Her ürün dosyası pakete girer (betiklerin kendi satırlarıyla)
# ---------------------------------------------------------------------------

def _kopyala(betik, hedef_adi, kaynak, hedef):
    """Betiğin ``$SRC``tan ``app/``ye kopyalayan satırlarını olduğu gibi koşar."""
    satirlar = [s.strip() for s in _kod(betik).splitlines()
                if re.match(r'\s*(rsync|cp)\b', s) and '"$SRC/' in s
                and f'"${hedef_adi}/app/"' in s]
    assert satirlar, f'{betik.name}: kaynak kopyalama satırı bulunamadı'
    (hedef / 'app').mkdir(parents=True)
    subprocess.run(['bash', '-euc', '\n'.join(satirlar)], check=True, capture_output=True,
                   env={'PATH': '/usr/bin:/bin:/opt/homebrew/bin', 'SRC': str(kaynak),
                        hedef_adi: str(hedef)})
    return hedef / 'app'


def _golge(kok, yollar):
    """Aynı yollarda küçük dosyalar: içerik değil KAPSAM sınanır."""
    for y in yollar:
        d = kok / y
        d.parent.mkdir(parents=True, exist_ok=True)
        d.write_text(y, encoding='utf-8')


@pytest.fixture(scope='module')
def golge(tmp_path_factory):
    if shutil.which('rsync') is None:
        pytest.skip('rsync yok')
    yollar = _izlenen()
    kok = tmp_path_factory.mktemp('golge')
    _golge(kok, yollar)
    return kok, yollar


@pytest.mark.parametrize('platform', sorted(BETIKLER))
def test_her_urun_dosyasi_pakete_girer(platform, golge, tmp_path):
    kok, yollar = golge
    betik, hedef_adi = BETIKLER[platform]
    app = _kopyala(betik, hedef_adi, kok, tmp_path)
    paket = {p.relative_to(app).as_posix() for p in app.rglob('*') if p.is_file()}
    assert len(yollar) > 2000
    assert sorted(yollar - paket) == [], 'ürün dosyası pakete girmiyor'


def test_karsilastirma_eksigi_ve_fazlayi_durdurur(tmp_path, capsys):
    """Derlemedeki denetim: üç kusurun üçü de çıkış 1; aynı ağaç 0."""
    kaynak, app = tmp_path / 'kaynak', tmp_path / 'app'
    _golge(kaynak, ['hrma/a.py', 'hrma/data/b.json', 'data/c.npz', 'examples/d.hrma'])
    subprocess.run(['git', 'init', '-q', str(kaynak)], check=True)
    subprocess.run(['git', '-C', str(kaynak), 'add', '.'], check=True)
    shutil.copytree(kaynak, app, ignore=shutil.ignore_patterns('.git'))
    _golge(app, ['launcher.py', 'licenses/x.txt', 'hrma/static/docs/kilavuz/k.tex',
                 'hrma/__pycache__/a.pyc'])
    komut = ['--kaynak', str(kaynak), '--app', str(app)]
    assert icerik.main(komut) == 0, capsys.readouterr().out
    _golge(app, ['data/propellant_cache/n2o.json'])
    assert icerik.main(komut) == 1 and 'izlenmiyor' in capsys.readouterr().out
    (app / 'data/propellant_cache/n2o.json').unlink()
    (app / 'hrma/a.py').write_text('yarım', encoding='utf-8')
    assert icerik.main(komut) == 1 and 'boyu farklı' in capsys.readouterr().out
    (app / 'hrma/a.py').unlink()
    assert icerik.main(komut) == 1 and 'pakette YOK: hrma/a.py' in capsys.readouterr().out


@pytest.mark.parametrize('platform', sorted(BETIKLER))
def test_derleme_betigi_agaci_depoyla_karsilastirir(platform):
    betik, hedef_adi = BETIKLER[platform]
    kod = _kod(betik)
    denetim = kod.index(f'paket_icerik.py" --kaynak "$SRC" --app "${hedef_adi}/app"')
    assert kod.index('"$SRC/examples"') < denetim < kod.index('build_info.py" yaz')


def test_pakete_gereksiz_dosya_girmez():
    """Test, kanıt, önbellek, yedek ve derleme artığı ürün dizinlerinde izlenmez."""
    kotu = re.compile(r'(^|/)(tests?|__pycache__|\.lake|\.pytest_cache|kanit|node_modules)/'
                      r'|(^|/)(test_[^/]*\.py|conftest\.py|\.DS_Store)$'
                      r'|\.(log|orig|rej|bak|patch|pyc|tmp|dmg|exe)$')
    assert sorted(y for y in _izlenen() if kotu.search(y)) == []


# ---------------------------------------------------------------------------
# 2) İçe aktarılan her modül pakette
# ---------------------------------------------------------------------------

#: Pakete kurulan dağıtım -> ürünün içe aktarabileceği üst modüller. Bir dağıtım
#: eklenince buraya da yazılır (aşağıdaki küme eşitliği söyler).
DAGITIM_MODULLERI = {
    'flask': ('flask', 'jinja2', 'werkzeug'), 'flask-cors': ('flask_cors',),
    'numpy': ('numpy',), 'scipy': ('scipy',), 'plotly': ('plotly',),
    'matplotlib': ('matplotlib', 'mpl_toolkits'), 'pandas': ('pandas',),
    'trimesh': ('trimesh',), 'manifold3d': ('manifold3d',), 'ezdxf': ('ezdxf',),
    'kaleido': ('kaleido',), 'reportlab': ('reportlab',), 'openpyxl': ('openpyxl',),
    'pillow': ('PIL',), 'requests': ('requests',), 'beautifulsoup4': ('bs4',),
    'aiohttp': ('aiohttp',), 'lxml': ('lxml',), 'coolprop': ('CoolProp',),
    'cantera': ('cantera',), 'waitress': ('waitress',),
    'cadquery-ocp-novtk': ('OCP',), 'ocpsvg': ('ocpsvg',), 'svgpathtools': ('svgpathtools',),
    'anytree': ('anytree',), 'trianglesolver': ('trianglesolver',), 'sympy': ('sympy',),
    'scikit-learn': ('sklearn',), 'webcolors': ('webcolors',), 'lib3mf': ('lib3mf',),
    'typing-extensions': ('typing_extensions',), 'ipython': ('IPython',),
    'shapely': ('shapely',),
    # 2. aşama (derleme betikleri kurar)
    'build123d': ('build123d',), 'ocp-gordon': ('ocp_gordon',), 'rocketcea': ('rocketcea',),
    'pywebview': ('webview',), 'gmsh': ('gmsh',),
    'hrma-cfd-native': ('hrma_cfd_native',), 'hrma-liquid-native': ('hrma_liquid_native',),
}
#: Yalnız bir platformun paketinde olan modüller (pyobjc, pythonnet).
PLATFORM_MODULLERI = {'AppKit': 'macOS', 'Foundation': 'macOS', 'clr': 'Windows', 'System': 'Windows'}
#: Pakette OLMAYAN, ürünün yokluğunu karşıladığı modüller: ad -> (yer, neden).
#: Hepsi ``ImportError`` yakalayan bir ``try`` içinde olmak zorundadır.
PAKETTE_YOK = {
    'numba': ('hrma/cfd/kernels.py', 'yedek NumPy yolu; sonuç kernel_backend ile beyanlı'),
    'defusedxml': ('hrma/importers/ork_import.py', 'ek katman; XXE koruması onsuz da kapalı'),
    'gunicorn': ('hrma/run.py', 'Linux sunucusu; paket waitress ile koşar'),
    'FreeCAD': ('hrma/export/cad_export.py', 'eski dışa aktarım yolu; build123d kullanılır'),
    'Part': ('hrma/export/cad_export.py', 'FreeCAD ile gelir'),
    'Mesh': ('hrma/export/cad_export.py', 'FreeCAD ile gelir'),
    'Draft': ('hrma/export/cad_export.py', 'FreeCAD ile gelir'),
}


def _duz(ad):
    return re.sub(r'[-_.]+', '-', ad).lower()


def _paket_dagitimlari():
    metin = (PAKET / 'requirements_bundle.txt').read_text(encoding='utf-8')
    pin = re.findall(r'^([A-Za-z0-9_.\-]+)==(\S+)$', metin, re.M)
    asama2 = re.findall(r'^# 2\. AŞAMA: ([A-Za-z0-9_.\-]+)==(\S+)', metin, re.M)
    serbest = [s for s in metin.splitlines() if s.strip() and not s.startswith('#')
               and not re.fullmatch(r'[A-Za-z0-9_.\-]+==\S+', s)]
    return {_duz(a): v for a, v in pin}, {_duz(a): v for a, v in asama2}, serbest


def _kaynaklar(kok=KOK):
    yield from sorted((kok / 'hrma').rglob('*.py'))
    yield kok / 'packaging' / 'launcher.py'


def _agac(yol):
    """AST + her düğümün üst düğümü."""
    agac = ast.parse(yol.read_text(encoding='utf-8'))
    ust = {c: d for d in ast.walk(agac) for c in ast.iter_child_nodes(d)}
    return agac, ust


@pytest.fixture(scope='module')
def agaclar():
    return {y.relative_to(KOK).as_posix(): _agac(y) for y in _kaynaklar()}


def _ice_aktarmalar(agac, ust):
    """``(üst modül, satır, ImportError yakalanıyor mu)``; adıyla geç yükleme dâhil."""
    for d in ast.walk(agac):
        if isinstance(d, ast.Import):
            adlar = [a.name for a in d.names]
        elif isinstance(d, ast.ImportFrom) and d.level == 0 and d.module:
            adlar = [d.module]
        elif (isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant)
              and isinstance(d.args[0].value, str)
              and _cagri_adi(d.func).rsplit('.', 1)[-1] in ('import_module', '__import__')):
            adlar = [d.args[0].value]
        else:
            continue
        korumali, p = False, d
        while p in ust:
            cocuk, p = p, ust[p]
            if isinstance(p, ast.Try) and cocuk in p.body:
                korumali |= any(h.type is None or re.search(
                    r'ImportError|ModuleNotFoundError|\bException\b', ast.unparse(h.type))
                    for h in p.handlers)
        for ad in adlar:
            yield ad.split('.')[0], d.lineno, korumali


def _cagri_adi(f):
    """``a.b.c`` ya da ``mp.get_context(…).Process``; başka biçimde boş."""
    parcalar = []
    while True:
        if isinstance(f, ast.Attribute):
            parcalar.append(f.attr)
            f = f.value
        elif isinstance(f, ast.Name):
            return '.'.join([f.id, *reversed(parcalar)])
        elif isinstance(f, ast.Call) and parcalar and parcalar[-1] in ('Process', 'Pool'):
            parcalar.append('()')
            f = f.func
        else:
            return '.'.join(['?', *reversed(parcalar)]) if parcalar else ''


def _paket_disi_ice_aktarmalar(agaclar):
    kurulu = {m for ms in DAGITIM_MODULLERI.values() for m in ms} | set(PLATFORM_MODULLERI)
    return [(ad, f'{yol}:{satir}', korumali) for yol, (a, u) in agaclar.items()
            for ad, satir, korumali in _ice_aktarmalar(a, u)
            if ad != 'hrma' and ad not in sys.stdlib_module_names and ad not in kurulu]


def test_modul_tablosu_paket_listesinin_aynisi():
    pin, asama2, serbest = _paket_dagitimlari()
    assert serbest == [], 'sürümü sabitlenmemiş bağımlılık'
    assert set(pin) | set(asama2) == set(DAGITIM_MODULLERI)


def test_ice_aktarilan_her_modul_pakette(agaclar):
    disari = _paket_disi_ice_aktarmalar(agaclar)
    beyansiz = [f'{ad} ({yer})' for ad, yer, _ in disari
                if ad not in PAKETTE_YOK or not yer.startswith(PAKETTE_YOK[ad][0] + ':')]
    assert beyansiz == [], 'pakette olmayan modül içe aktarılıyor'
    assert [f'{ad} ({yer})' for ad, yer, k in disari if not k] == [], \
        'pakette olmayan modül ImportError yakalanmadan içe aktarılıyor'
    assert {ad for ad, _, _ in disari} == set(PAKETTE_YOK), 'bayat beyan'


def test_iki_betik_ayni_surumleri_kurar():
    """Betiklerdeki her ``ad==sürüm`` tekildir ve 2. aşama beyanıyla aynıdır."""
    pin, asama2, _ = _paket_dagitimlari()
    gorulen = {}
    for betik, _ in BETIKLER.values():
        for ad, surum in re.findall(r'(?<![\w.])([A-Za-z][A-Za-z0-9_.\-]*)==([0-9][\w.]*)', _kod(betik)):
            gorulen.setdefault(_duz(ad), set()).add(surum)
    assert {ad: s for ad, s in gorulen.items() if len(s) != 1} == {}
    assert {ad: s for ad, s in gorulen.items()
            if ad in asama2 and s != {asama2[ad]}} == {}
    assert asama2['gmsh'] == kitaplik.GMSH_SURUM
    ci = (KOK / '.github/workflows/tests.yml').read_text(encoding='utf-8')
    assert set(re.findall(r'gmsh==([\d.]+)', ci)) == {kitaplik.GMSH_SURUM}, \
        'sınanan gmsh ile gönderilen gmsh ayrı'


# ---------------------------------------------------------------------------
# 3) Süreç açan her yer beyanlı ve paket düzeninde denenmiş
# ---------------------------------------------------------------------------

#: ``dosya::işlev`` -> paket düzenindeki davranış. ``duman:<ad>``: Python alt
#: süreci, ``packaging/paket_duman.py``nin o denemesinde gerçekten açılır.
#: ``dış``: Python değil, işletim sisteminin ya da kullanıcının programı.
SUREC_ACANLAR = {
    'hrma/utils/job_process.py::_launch': 'duman:is_sureci',
    'hrma/utils/job_process.py::_guard_against_orphaning': 'dış: /bin/sh bekçisi (POSIX)',
    'hrma/export/cad_workers.py::__init__': 'duman:cad_iscileri',
    'hrma/ai_bridge/process.py::__init__': 'dış: kullanıcının Codex / Claude programı',
    'hrma/ai_bridge/process.py::_process_table': 'dış: /bin/ps',
    'hrma/ai_bridge/process.py::_stop_windows': 'dış: taskkill (Windows)',
    'hrma/ai_bridge/executables.py::run_fixed': 'dış: sağlayıcı programının --version çağrısı',
    'hrma/olcum/paket.py::vaka_kos': 'duman:olcum',
    'hrma/olcum/paket.py::_komut': 'dış: işletim sistemi bilgisi',
    'hrma/export/chart_render.py::_kill_stuck_kaleido': 'dış: taskkill (Windows)',
    'hrma/fea3d/binaries.py::probe_ccx': 'dış: CalculiX; pakette yok, neden döner',
    'hrma/fea3d/ccx_run.py::run_ccx': 'dış: CalculiX; pakette yok, adlı hata',
    'hrma/utils/self_install.py::_helper_alive': 'dış: ps',
    'hrma/utils/self_install.py::launch_helper': 'dış: güncelleme yardımcısı (kabuk / cmd)',
    'hrma/utils/update_checker.py::_open_installer': 'dış: open (macOS)',
    'hrma/app.py::user_guide_open': 'dış: open / xdg-open',
    'hrma/install.py::install_requirements': 'paket dışı: kaynaktan kurulum betiği',
    'hrma/run_windows.py::install_missing_packages': 'paket dışı: kaynaktan çalıştırma betiği',
    'hrma/run_windows.py::clear_screen': 'paket dışı: kaynaktan çalıştırma betiği',
}
_SUREC = re.compile(
    r'^(subprocess|sp|_sp)\.(run|Popen|call|check_call|check_output|getoutput|getstatusoutput)$'
    r'|^os\.(system|popen|exec\w+|spawn\w+|posix_spawnp?|fork)$'
    r'|^asyncio\.create_subprocess_\w+$|(^|\.)ProcessPoolExecutor$'
    r'|^(mp|multiprocessing)(\.get_context\.\(\))?\.(Process|Pool)$')


def _surec_acanlar(agaclar):
    bulunan = {}
    for yol, (agac, ust) in agaclar.items():
        if not yol.startswith('hrma/'):
            continue
        for d in ast.walk(agac):
            if isinstance(d, ast.Call) and _SUREC.search(_cagri_adi(d.func)):
                p = d
                while p in ust and not isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    p = ust[p]
                bulunan.setdefault(f'{yol}::{getattr(p, "name", "<modül>")}', []).append(d.lineno)
    return bulunan


def test_surec_acan_her_yer_beyanli(agaclar):
    bulunan = _surec_acanlar(agaclar)
    assert {k: v for k, v in bulunan.items() if k not in SUREC_ACANLAR} == {}, \
        'beyansız süreç açma: paket düzeninde nasıl davrandığı denenmeli'
    assert sorted(set(SUREC_ACANLAR) - set(bulunan)) == [], 'bayat beyan'


def test_python_alt_surecleri_duman_testinde_acilir():
    duman = _modul('paket_duman')
    denemeler = {ad for ad, _ in duman.DENEMELER}
    istenen = {d.split(':', 1)[1] for d in SUREC_ACANLAR.values() if d.startswith('duman:')}
    # MCP'yi sağlayıcı programı açar; komutu HRMA kurar (ai_bridge/wiring.py).
    assert istenen | {'mcp', 'gmsh', 'rocketcea', 'kitapliklar'} <= denemeler
    # Paketin kurduğu bütün modüller duman testinde gerçekten içe aktarılır.
    kosulan = {m.split('.')[0] for m in duman.MODULLER}
    for dagitim in ('gmsh', 'rocketcea', 'cantera', 'build123d', 'coolprop', 'kaleido'):
        assert kosulan & set(DAGITIM_MODULLERI[dagitim]), dagitim
    kod = _kod(PAKET / 'test_bundle_mac.sh')
    assert re.search(r'sandbox-exec -p "\$YALITIM" "\$PY" -B "\$RES/app/paket_duman.py" \|\| .*exit 1', kod)
    for dizin in ('/opt/homebrew', '/opt/anaconda3', '/usr/local'):
        assert f'(subpath "{dizin}")' in kod
    assert 'fallback devrede' not in kod
    for betik, hedef_adi in BETIKLER.values():
        assert f'cp "$B/paket_duman.py" "${hedef_adi}/app/paket_duman.py"' in _kod(betik)


# ---------------------------------------------------------------------------
# 4) Ürün, pakete girmeyen depo dizinine bakmaz
# ---------------------------------------------------------------------------

DEPO_DIZINLERI = {'docs', 'tools', 'packaging', 'native', 'tests', 'formal', '.github',
                  'requirements.txt', 'INSTALL.md', 'README.md', 'CHANGELOG.md'}
#: ``dosya: yol`` -> pakette neden sorun değil.
PAKET_DISI_YOLLAR = {
    'hrma/ui_belge.py: docs': 'kılavuz kaynağı; kilavuz_paketle() pakete kopyalar',
    'hrma/cfd_native/reactive.py: native': 'geliştirici koşu çıktısı; ürün verisi data/cfd_reaktif/ornek',
    'hrma/cfd_native/reactive.py: tools': 'üstteki yolun devamı',
    'hrma/validation/status_report.py: docs': 'geliştirici aracı; hiçbir uç çağırmaz',
    'hrma/install.py: requirements.txt': 'kaynaktan kurulum betiği',
    'hrma/run_windows.py: requirements.txt': 'kaynaktan kurulum betiği',
}


def _paket_disi_yollar(agaclar):
    bulunan = {}
    for yol, (agac, _) in agaclar.items():
        if not yol.startswith('hrma/'):
            continue
        for d in ast.walk(agac):
            if isinstance(d, ast.Call) and _cagri_adi(d.func).rsplit('.', 1)[-1] in (
                    'join', 'open', 'Path', 'PurePath', 'joinpath', 'isfile', 'isdir', 'exists'):
                parcalar = list(d.args)
            elif isinstance(d, ast.BinOp) and isinstance(d.op, ast.Div):
                sol = d.left
                while isinstance(sol, ast.BinOp) and isinstance(sol.op, ast.Div):
                    sol = sol.right
                parcalar = [sol, d.right]
            else:
                continue
            onceki = None
            for p in parcalar:
                deger = p.value if isinstance(p, ast.Constant) and isinstance(p.value, str) else None
                if deger and onceki != 'static' and deger.split('/')[0] in DEPO_DIZINLERI:
                    bulunan.setdefault(f'{yol}: {deger.split("/")[0]}', d.lineno)
                onceki = deger
    return bulunan


def test_urun_paket_disi_yola_bakmaz(agaclar):
    bulunan = _paket_disi_yollar(agaclar)
    assert {k: v for k, v in bulunan.items() if k not in PAKET_DISI_YOLLAR} == {}, \
        'ürün, pakete girmeyen bir depo yolunu açıyor'
    assert sorted(set(PAKET_DISI_YOLLAR) - set(bulunan)) == [], 'bayat beyan'


def test_kilavuz_kaynagi_pakete_konur():
    for betik, hedef_adi in BETIKLER.values():
        assert re.search(rf'kilavuz_paketle.*"\${hedef_adi}/app/hrma/static/docs/kilavuz"', _kod(betik))


# ---------------------------------------------------------------------------
# 5) Bozma denemeleri: dört bekçi de kopyada kırmızıya döner
# ---------------------------------------------------------------------------

def _kopya_agaci(tmp_path, kod):
    yol = tmp_path / 'yeni.py'
    yol.write_text(kod, encoding='utf-8')
    return {'hrma/yeni.py': _agac(yol)}


def test_bozma_pakete_girmeyen_dosya(golge, tmp_path):
    kok, yollar = golge
    bozuk = tmp_path / 'betik.sh'
    metin = MAC.read_text(encoding='utf-8')
    eski = "rsync -a --exclude='__pycache__' \"$SRC/hrma\""
    assert metin.count(eski) == 1
    bozuk.write_text(metin.replace(eski, eski.replace(' "$SRC', " --exclude='data' \"$SRC")),
                     encoding='utf-8')
    app = _kopyala(bozuk, 'RES', kok, tmp_path / 'p')
    eksik = {y for y in yollar if not (app / y).is_file()}
    assert eksik and all(y.startswith('hrma/') and '/data/' in y for y in eksik)


@pytest.mark.parametrize('kod, ad', [
    ('import meshio', 'meshio'),
    ('def f():\n    from pypardiso import spsolve', 'pypardiso'),
    ("import importlib\nm = importlib.import_module('pyvista.core')", 'pyvista')])
def test_bozma_pakette_olmayan_modul(tmp_path, kod, ad):
    disari = _paket_disi_ice_aktarmalar(_kopya_agaci(tmp_path, kod))
    assert [d[0] for d in disari] == [ad] and disari[0][2] is False


@pytest.mark.parametrize('kod', [
    'import subprocess, sys\ndef isle():\n    subprocess.Popen([sys.executable, "-m", "hrma.x"])',
    'import multiprocessing as mp\ndef isle():\n    mp.get_context("spawn").Process(target=isle).start()',
    'from concurrent.futures import ProcessPoolExecutor\ndef isle():\n    ProcessPoolExecutor(2)',
    'import os\ndef isle():\n    os.system("ls")'])
def test_bozma_beyansiz_surec(tmp_path, kod):
    assert list(_surec_acanlar(_kopya_agaci(tmp_path, kod))) == ['hrma/yeni.py::isle']


@pytest.mark.parametrize('kod', [
    "import os\nopen(os.path.join(KOK, 'docs', 'x.json'))",
    "import pathlib\n(pathlib.Path(K) / 'tools' / 'veri' / 'x.csv').read_text()",
    "open('native/cfd/x.bin')"])
def test_bozma_paket_disi_yol(tmp_path, kod):
    assert len(_paket_disi_yollar(_kopya_agaci(tmp_path, kod))) == 1


# ---------------------------------------------------------------------------
# 6) Yerel kitaplıklar: gmsh, gfortran, açılış ikilisi
# ---------------------------------------------------------------------------

def _gmsh_tekerlegi(yol, kitaplik_adi='libgmsh.4.15.dylib', dizin='lib'):
    with zipfile.ZipFile(yol, 'w') as z:
        z.writestr('gmsh.py', 'libname = "gmsh-4.15.dll"\nlibname = "libgmsh.4.15.dylib"\n')
        z.writestr(f'gmsh-4.15.1.data/data/{dizin}/{kitaplik_adi}', b'ikili')
        z.writestr('gmsh-4.15.1.data/data/share/doc/gmsh/examples/api/t1.py', 'import gmsh')
        z.writestr('gmsh-4.15.1.data/data/include/gmsh.h', '/* */')
        z.writestr('gmsh-4.15.1.dist-info/METADATA', 'Name: gmsh\nVersion: 4.15.1\n')
        z.writestr('gmsh-4.15.1.dist-info/RECORD', '')
    return kitaplik.hashlib.sha256(yol.read_bytes()).hexdigest()


@pytest.mark.parametrize('platform, ad, dizin', [
    ('macos', 'libgmsh.4.15.dylib', 'lib'), ('windows', 'gmsh-4.15.dll', 'Lib')])
def test_gmsh_kitapligi_aranan_yere_konur(tmp_path, platform, ad, dizin):
    libs = tmp_path / 'libs'
    libs.mkdir()
    saglama = _gmsh_tekerlegi(tmp_path / 'g.whl', ad, dizin)
    assert kitaplik.gmsh_yerlestir(tmp_path / 'g.whl', platform, libs, saglama) == libs / 'lib' / ad
    assert sorted(p.relative_to(libs).as_posix() for p in libs.rglob('*') if p.is_file()) == sorted([
        'gmsh.py', f'lib/{ad}', 'gmsh-4.15.1.dist-info/METADATA', 'gmsh-4.15.1.dist-info/RECORD',
        'gmsh-4.15.1.dist-info/licenses/LICENSE.txt', 'gmsh-4.15.1.dist-info/licenses/CREDITS.txt'])
    kayit = (libs / 'gmsh-4.15.1.dist-info/RECORD').read_text(encoding='utf-8')
    assert f'lib/{ad},sha256=' in kayit


def test_gmsh_yanlis_ya_da_eksik_tekerlek_durdurur(tmp_path):
    libs = tmp_path / 'libs'
    libs.mkdir()
    saglama = _gmsh_tekerlegi(tmp_path / 'g.whl', 'libbaska.dylib')
    with pytest.raises(kitaplik.YerlestirmeHatasi, match='sağlaması tutmuyor'):
        kitaplik.gmsh_yerlestir(tmp_path / 'g.whl', 'macos', libs)
    with pytest.raises(kitaplik.YerlestirmeHatasi, match='libgmsh'):
        kitaplik.gmsh_yerlestir(tmp_path / 'g.whl', 'macos', libs, saglama)
    assert not list(libs.rglob('*.py'))


def test_betikler_yerel_kitapliklari_sirasiyla_yerlestirir():
    mac, win = _kod(MAC), _kod(WIN)
    assert mac.index('/rocketcea" "$RES/libs/"') < mac.index('kitaplik_yerlestir.py" gfortran')
    assert mac.index('kitaplik_yerlestir.py" gmsh --platform macos') < mac.index('lisans_paketle.py"')
    assert (mac.index('cekirdek_adimi "$RES/libs"') < mac.index('denetle --kok "$APP/Contents"')
            < mac.index('codesign --force --no-strict'))
    assert (win.index('kitaplik_yerlestir.py" gmsh --platform windows') < win.index('lisans_paketle.py"')
            < win.index('kitaplik_yerlestir.py" denetle-windows --kok "$W"'))


@pytest.mark.skipif(sys.platform != 'darwin' or not shutil.which('clang'), reason='macOS + clang')
def test_dis_kitaplik_yakalanir_ve_pakete_baglanir(tmp_path):
    """Homebrew yoluna bağlı eklenti: denetim kırmızı; onarımdan sonra yeşil ve yüklenir."""
    import ctypes
    libs, dis = tmp_path / 'libs', tmp_path / 'brew'
    for d in (libs / 'rocketcea', libs / 'numpy/.dylibs', dis):
        d.mkdir(parents=True)
    (tmp_path / 'f.c').write_text('int yedi(void){return 7;}')
    (tmp_path / 'c.c').write_text('int yedi(void); int sor(void){return yedi();}')
    so = libs / 'rocketcea/py_cea.cpython-312-darwin.so'

    def clang(*a):
        subprocess.run(['clang', '-arch', 'arm64', *map(str, a)], check=True, capture_output=True)
    clang('-dynamiclib', '-o', dis / 'libgfortran.5.dylib', tmp_path / 'f.c',
          '-install_name', dis / 'libgfortran.5.dylib')
    clang('-bundle', '-Wl,-headerpad_max_install_names', '-o', so, tmp_path / 'c.c',
          dis / 'libgfortran.5.dylib')
    for ad in kitaplik.GFORTRAN_AILESI:
        shutil.copy2(dis / 'libgfortran.5.dylib', libs / 'numpy/.dylibs' / ad)
    hatalar, _ = kitaplik.denetle(libs)
    assert [h for h in hatalar if h.startswith('rocketcea/')] and str(dis) in hatalar[0]
    assert kitaplik.gfortran_yerlestir(libs) == ['libgfortran.5.dylib']
    assert kitaplik.dis_bagimliliklar(so) == []
    assert kitaplik.gfortran_yerlestir(libs) == [], 'ikinci koşu bir şey değiştirmemeli'
    shutil.rmtree(dis)                                  # Homebrew'suz Mac
    assert ctypes.CDLL(str(so)).sor() == 7


@pytest.mark.skipif(sys.platform != 'darwin' or not shutil.which('clang'), reason='macOS + clang')
def test_acilis_ikilisi_beyan_edilen_macosta_acilir(tmp_path):
    """Betiğin kendi derleme satırı: ikilinin istediği macOS = Info.plist'in beyanı."""
    kod = _kod(MAC)
    beyan = re.search(r'LSMinimumSystemVersion</key><string>([\d.]+)<', kod).group(1)
    icerik_ = tmp_path / 'HRMA.app' / 'Contents'
    (icerik_ / 'MacOS').mkdir(parents=True)
    (icerik_ / 'Info.plist').write_bytes(plistlib.dumps({'LSMinimumSystemVersion': beyan}))
    shutil.copy(PAKET / 'hrma_stub.c', tmp_path)
    satirlar = re.findall(r'^(ALT_MACOS=.*|clang .*hrma_stub.*|cp "\$B/hrma_stub".*)$', kod, re.M)
    assert len(satirlar) == 3
    subprocess.run(['bash', '-euc', '\n'.join(satirlar)], check=True, capture_output=True,
                   env={'PATH': '/usr/bin:/bin', 'B': str(tmp_path), 'APP': str(icerik_.parent)})
    ikili = icerik_ / 'MacOS' / 'HRMA'
    assert kitaplik.alt_macos(ikili) == tuple(map(int, beyan.split('.')))
    assert kitaplik.denetle(icerik_)[0] == []
    subprocess.run(['clang', '-arch', 'arm64', '-mmacosx-version-min=14.2', '-o', str(ikili),
                    str(tmp_path / 'hrma_stub.c')], check=True, capture_output=True)
    assert ['macOS 14.2 istiyor' in h for h in kitaplik.denetle(icerik_)[0]] == [True]


# ---------------------------------------------------------------------------
# 7) Beklenen büyüme derlemeden önce, kalem kalem beyan edilir
# ---------------------------------------------------------------------------

def _taban_oku(dosya, anahtar, surum):
    kapi = (PAKET / 'release_gate.sh').read_text(encoding='utf-8')
    govde = re.search(r'^taban_oku\(\) \{.*?^\}$', kapi, re.M | re.S).group(0)
    return subprocess.run(
        ['bash', '-uc', f'{govde}\ntaban_oku {anahtar}'], capture_output=True, text=True, check=True,
        env={'PATH': '/usr/bin:/bin', 'PY': sys.executable, 'TABAN_DOSYA': str(dosya),
             'VERSION': surum}).stdout.strip()


def test_beklenen_ek_yalniz_adi_yazili_surumde_tabana_girer(tmp_path):
    dosya = tmp_path / 'boyut.json'
    dosya.write_text('{"dmg_bytes": 100, "exe_bytes": 80, "beklenen_ek": {"surum": "9.1.0", '
                     '"kalemler": [{"ad": "a", "dmg_bytes": 7, "exe_bytes": 5}, '
                     '{"ad": "b", "dmg_bytes": -2, "exe_bytes": 0}]}}', encoding='utf-8')
    assert [_taban_oku(dosya, a, '9.1.0') for a in ('dmg_bytes', 'exe_bytes')] == ['105', '85']
    assert [_taban_oku(dosya, a, '9.0.9') for a in ('dmg_bytes', 'exe_bytes')] == ['100', '80']


def test_beyan_edilen_buyume_olculmus_ve_bu_surumun():
    """Her kalemin ölçümü yazılı; ``beklenen_ek`` yayından sonra bayat kalmaz."""
    import json
    veri = json.loads((PAKET / 'last_release_sizes.json').read_text(encoding='utf-8'))
    ek = veri.get('beklenen_ek')
    if not ek:
        return
    demet = lambda s: tuple(map(int, s.lstrip('v').split('.')))   # noqa: E731
    assert demet(ek['surum']) > demet(veri['tag']), 'taban ilerledi, beklenen_ek kaldırılmalı'
    for k in ek['kalemler']:
        assert k['ad'] and len(k['olcum']) > 20, k
        assert isinstance(k['dmg_bytes'], int) and isinstance(k['exe_bytes'], int), k


def _pe(yol, dll):
    """Tek içe aktarma satırlı en küçük PE32+ (yalnız başlık okunur, çalıştırılmaz)."""
    import struct
    b = bytearray(0x400)
    b[:2], b[0x3c:0x40] = b'MZ', struct.pack('<I', 0x40)
    b[0x40:0x44] = b'PE\0\0'
    struct.pack_into('<HH', b, 0x44, 0x8664, 1)
    struct.pack_into('<H', b, 0x54, 240)
    struct.pack_into('<H', b, 0x58, 0x20b)
    struct.pack_into('<II', b, 0x58 + 112 + 8, 0x1000, 40)
    struct.pack_into('<8s4I', b, 0x58 + 240, b'.idata', 0x200, 0x1000, 0x200, 0x200)
    struct.pack_into('<I', b, 0x200 + 12, 0x1040)
    b[0x240:0x240 + len(dll) + 1] = dll.encode() + b'\0'
    yol.write_bytes(bytes(b))


def test_windows_ikilisinin_eksik_kitapligi_soylenir(tmp_path):
    _pe(tmp_path / 'gmsh-4.15.dll', 'libgomp-1.dll')
    _pe(tmp_path / 'a.pyd', 'KERNEL32.dll')
    uyari, n = kitaplik.denetle_windows(tmp_path)
    assert n == 2 and uyari == ['gmsh-4.15.dll pakette olmayan kitaplık istiyor: libgomp-1.dll']
    _pe(tmp_path / 'libgomp-1.dll', 'msvcrt.dll')
    assert kitaplik.denetle_windows(tmp_path) == ([], 3)
