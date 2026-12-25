# hrma/cfd_native — yerel (C++) çekirdeklerin TEK içe aktarma kapısı
"""Yerel çekirdekleri bulur, denetler, yükler; yüklenemezse NEDENİNİ söyler.

İki çekirdek vardır: ``'cfd'`` (akış: 2B, 3B, yanma, kimya; ``native/cfd``) ve
``'liquid'`` (tank içi iki fazlı sıvı; ``native/liquid``). Ürün modülü şöyle
kullanır (tek satır)::

    from hrma.cfd_native import load
    native = load('cfd')            # modül; yoksa NotAvailable (nedenle)

Uç yazan taraf ``NotAvailable``'ı yakalar ve ``exc.block()`` ile sözleşmedeki
yanıt bloğunu döndürür (``status: not_evaluated``). **Sessizce Python çözücüsüne
düşme yoktur**: kapı ``None`` döndürmez, uyarı basıp geçmez.

Arama sırası
------------
1. ``sys.path`` — kurulu uygulamada ``libs/`` (tekerlek oraya kurulur);
   geliştirmede ``PYTHONPATH`` ile verilen derleme dizini de buradan bulunur.
2. Yalnız depo içinde: ``native/<çekirdek>/build/<yapı>/site``. Yapı
   ``HRMA_NATIVE_BUILD`` ile seçilir, varsayılan ``DEFAULT_BUILD`` (dağıtılan
   yapıyla aynı). ``sys.path`` değişmez.

Denetimler (``reason_code``)
----------------------------
=====================  ====================================================
``not_installed``      pakette/yolda yok, depo da değil
``not_built``          depoda derlenmemiş (``derle.sh`` komutu söylenir)
``abi_mismatch``       dosya var, bu Python'un (cp312) dosyası değil
``load_failed``        içe aktarma hata verdi (bozuk, imzasız, eksik kitaplık)
``stamp_missing``      künyesiz (kapıdan önceki) derleme
``api_mismatch``       bağlama arayüzü sürümü ``CORE_API``'den farklı
``debug_build``        denetimli yapı; ürün kullanmaz (açıkça istenmedikçe)
``stale_build``        depo kaynakları derlemeden sonra değişmiş
=====================  ====================================================

Künye (``_kunye``) ``native/*/CMakeLists.txt``'te üretilir. Pakette kaynak ağacı
yoktur; oradaki bayatlık denetimini paket betiği derleme anında yapar
(``packaging/build_*.sh``, ``hrma.cfd_native.tekerlek``).

Bu modülün ithali hafiftir: numpy ve eklenti ancak ``load`` ile yüklenir.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.machinery
import importlib.util
import os
import pathlib
import sys

__all__ = ['CORES', 'CORE_API', 'DEFAULT_BUILD', 'EXTENSION_NAME', 'NotAvailable',
           'available', 'build_info', 'load', 'reason', 'source_digest', 'status']

#: Çekirdek → (eklenti modülü, depo içi kaynak dizini).
CORES = {
    'cfd': ('hrma_cfd_native', 'native/cfd'),
    'liquid': ('hrma_liquid_native', 'native/liquid'),
}
#: Akış çekirdeğinin eklenti adı (native/cfd/pyproject.toml ``project.name``).
EXTENSION_NAME = CORES['cfd'][0]
#: Bağlama arayüzünün sürümü; native/*/CMakeLists.txt ``HRMA_NATIVE_API`` ile eşit.
CORE_API = 1
#: Dağıtılan yapı (ref | fast). Tek kaynak: paket betikleri de buradan okur.
DEFAULT_BUILD = 'ref'
#: Geliştirmede başka yapı seçen ortam değişkeni (debug | ref | fast).
BUILD_VARIABLE = 'HRMA_NATIVE_BUILD'

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_durum = {}        # çekirdek → (modül | None, NotAvailable | None)


class NotAvailable(RuntimeError):
    """Yerel çekirdek yüklenemedi. ``str()`` Türkçe nedendir.

    ``code`` makine okur; ``reason_tr`` / ``reason_en`` kullanıcı metnidir.
    """

    def __init__(self, core, code, reason_tr, reason_en):
        super().__init__(reason_tr)
        self.core, self.code = core, code
        self.reason_tr, self.reason_en = reason_tr, reason_en

    def block(self) -> dict:
        """Bağlantı sözleşmesindeki yanıt bloğu (hesap yapılmadı, neden belli)."""
        return {
            'status': 'not_evaluated',
            'basis': f'native core unavailable: {self.code}',
            'source': None,
            'reason_tr': self.reason_tr,
            'reason_en': self.reason_en,
            'warnings': [{'code': 'native_core_unavailable', 'severity': 'warning',
                          'params': {'core': self.core, 'reason_code': self.code},
                          'fallback': self.reason_en}],
        }


def _tanim(core):
    try:
        return CORES[core]
    except KeyError:
        raise ValueError(f'bilinmeyen çekirdek: {core!r} ({", ".join(CORES)})') from None


def source_digest(source_dir) -> str:
    """``src/*.cpp`` + ``src/*.hpp`` özeti; kural native/*/CMakeLists.txt ile aynı."""
    satirlar = []
    src = pathlib.Path(source_dir) / 'src'
    for yol in sorted([*src.glob('*.cpp'), *src.glob('*.hpp')], key=lambda p: p.name):
        icerik = yol.read_bytes().replace(b'\r\n', b'\n')
        satirlar.append(f'{yol.name}:{hashlib.sha256(icerik).hexdigest()}\n')
    return hashlib.sha256(''.join(satirlar).encode('utf-8')).hexdigest()


def _yapi():
    return os.environ.get(BUILD_VARIABLE) or DEFAULT_BUILD


def _eklenti_dosyalari(dizin, ad):
    """Dizindeki eklenti dosyaları: (bu Python'un yükleyebildiği, yükleyemediği)."""
    uyan, uymayan = [], []
    dizin = pathlib.Path(dizin)
    if dizin.is_dir():
        for yol in sorted(dizin.glob(ad + '.*')):
            if yol.suffix not in ('.so', '.pyd'):
                continue
            son_ek = yol.name[len(ad):]
            (uyan if son_ek in importlib.machinery.EXTENSION_SUFFIXES else uymayan).append(yol)
    return uyan, uymayan


def _bul(core, ad, kaynak):
    """Eklentiyi içe aktarır; bulunamazsa nedenli ``NotAvailable`` fırlatır."""
    surum = '%d.%d' % sys.version_info[:2]
    try:
        return importlib.import_module(ad)
    except ModuleNotFoundError as exc:
        if exc.name != ad:
            raise
        ayrinti = str(exc)
    engelli = ad in sys.modules            # sys.modules[ad] = None: bilerek kapalı
    depo = _ROOT / kaynak
    yabanci = []
    if not engelli:
        for giris in sys.path:
            yabanci += _eklenti_dosyalari(giris or '.', ad)[1]
        if (depo / 'src').is_dir():
            uyan, uymayan = _eklenti_dosyalari(depo / 'build' / _yapi() / 'site', ad)
            if uyan:
                spec = importlib.util.spec_from_file_location(ad, uyan[0])
                modul = importlib.util.module_from_spec(spec)
                sys.modules[ad] = modul
                try:
                    spec.loader.exec_module(modul)
                except BaseException:
                    sys.modules.pop(ad, None)
                    raise
                return modul
            yabanci += uymayan
    if yabanci:
        raise NotAvailable(
            core, 'abi_mismatch',
            f'{ad} var ama bu Python ({surum}) için derlenmemiş: {yabanci[0].name}. '
            f'Yerel çekirdek cp312 ister.',
            f'{ad} is present but not built for this Python ({surum}): {yabanci[0].name}. '
            f'The native core needs cp312.')
    if (depo / 'src').is_dir():
        raise NotAvailable(
            core, 'not_built',
            f'{ad} içe aktarılamadı (ModuleNotFoundError: {ayrinti}). Yerel çekirdek '
            f'derlenmemiş: {kaynak}/derle.sh {_yapi()} (çıktı '
            f'{kaynak}/build/<yapılandırma>/site; eklenti cp312, bu Python {surum}).',
            f'{ad} could not be imported ({ayrinti}). The native core is not built: '
            f'run {kaynak}/derle.sh {_yapi()} (cp312 extension, this Python is {surum}).')
    raise NotAvailable(
        core, 'not_installed',
        f'{ad} içe aktarılamadı (ModuleNotFoundError: {ayrinti}). Bu kurulum yerel '
        f'çekirdeği içermiyor (eklenti cp312, bu Python {surum}).',
        f'{ad} could not be imported ({ayrinti}). This installation does not include '
        f'the native core (cp312 extension, this Python is {surum}).')


def _denetle(core, ad, kaynak, modul):
    """Yüklenen modülün künyesi; sorun varsa ``NotAvailable``."""
    kunye = getattr(modul, '_kunye', None)
    if not isinstance(kunye, dict) or not callable(getattr(modul, 'build_info', None)):
        raise NotAvailable(
            core, 'stamp_missing',
            f'{ad} künyesiz bir derleme (sürümü ve kaynağı bilinmiyor); kullanılmaz. '
            f'Yeniden derleyin: {kaynak}/derle.sh {_yapi()}.',
            f'{ad} carries no build stamp (unknown version and source), so it is not used. '
            f'Rebuild it: {kaynak}/derle.sh {_yapi()}.')
    if kunye.get('api') != CORE_API:
        raise NotAvailable(
            core, 'api_mismatch',
            f'{ad} arayüz sürümü {kunye.get("api")}, program {CORE_API} bekliyor; '
            f'çekirdek ve program farklı sürümlerden.',
            f'{ad} has interface version {kunye.get("api")} but the program expects '
            f'{CORE_API}; core and program come from different versions.')
    yapi = modul.build_info().get('build')
    if yapi == 'debug' and os.environ.get(BUILD_VARIABLE) != 'debug':
        raise NotAvailable(
            core, 'debug_build',
            f'{ad} hata ayıklama yapısı (debug); ürün kullanmaz. '
            f'Bilerek istiyorsanız {BUILD_VARIABLE}=debug verin.',
            f'{ad} is a debug build, which the product does not use. '
            f'Set {BUILD_VARIABLE}=debug if you really want it.')
    depo = _ROOT / kaynak
    if (depo / 'src').is_dir() and kunye.get('source_digest') != source_digest(depo):
        raise NotAvailable(
            core, 'stale_build',
            f'{ad} bayat: {kaynak}/src derlemeden sonra değişti. '
            f'Yeniden derleyin: {kaynak}/derle.sh {_yapi()}.',
            f'{ad} is stale: {kaynak}/src changed after it was built. '
            f'Rebuild it: {kaynak}/derle.sh {_yapi()}.')


def _yukle(core):
    ad, kaynak = _tanim(core)
    if core not in _durum:
        try:
            modul = _bul(core, ad, kaynak)
            _denetle(core, ad, kaynak, modul)
        except NotAvailable as exc:
            _durum[core] = (None, exc)
        except Exception as exc:                  # noqa: BLE001 - fail-closed
            _durum[core] = (None, NotAvailable(
                core, 'load_failed',
                f'{ad} içe aktarılırken HATA ({type(exc).__name__}: {exc}); '
                f'yerel çekirdek KULLANILMAZ.',
                f'{ad} failed to load ({type(exc).__name__}: {exc}); '
                f'the native core is not used.'))
        else:
            _durum[core] = (modul, None)
    return _durum[core]


def load(core='cfd'):
    """Denetlenmiş eklenti modülü; yüklenemezse ``NotAvailable`` (nedenle)."""
    modul, hata = _yukle(core)
    if modul is None:
        raise NotAvailable(core, hata.code, hata.reason_tr, hata.reason_en)
    return modul


def available(core='cfd') -> bool:
    """Çekirdek yüklenebiliyor ve denetimlerden geçiyor mu."""
    return _yukle(core)[0] is not None


def reason(core='cfd'):
    """Yüklenemiyorsa Türkçe neden; yükleniyorsa ``None``."""
    hata = _yukle(core)[1]
    return None if hata is None else hata.reason_tr


def build_info(core='cfd') -> dict:
    """Derleme bilgisi + künye (``api``, ``core_version``, ``source_digest``,
    ``python_abi``, ``path``); çekirdek yoksa ``NotAvailable``."""
    modul = load(core)
    return {**modul.build_info(), **modul._kunye,
            'path': getattr(modul, '__file__', None)}


def status() -> dict:
    """Bütün çekirdeklerin JSON'a uygun durumu (tanılama ve ayarlar ekranı için)."""
    sonuc = {}
    for core in CORES:
        hata = _yukle(core)[1]
        sonuc[core] = ({'status': 'ok', **build_info(core)} if hata is None
                       else {**hata.block(), 'reason_code': hata.code})
    return sonuc
