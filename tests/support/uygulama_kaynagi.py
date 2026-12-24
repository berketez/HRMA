"""Uygulama kaynağı: ``hrma/app.py`` METNİNİ okuyan testlerin tek giriş noktası.

Neden var
---------
``hrma/app.py`` ``tools/app_bol`` ile uç ailelerine bölünür
(``hrma/uclar/*.py`` + ince ``app.py``). Yüzü aşkın test bu dosyayı METİN
olarak okuyor: dize arıyor, AST ile yürüyor, iki işlev arasındaki dilimi
alıyor. Dosyayı doğrudan okuyan test bölünmeden sonra ya kırılır ya da
aradığı dize başka dosyada olduğu için SESSİZCE boşa düşer.

Bu modül bölünmüş dosyalardan **özgün sıradaki tek metni** geri kurar.
Bölünme günü bu metin eski ``app.py`` ile bayt bayt aynıdır
(``tests/test_v310_app_bolme.py`` sınar), dolayısıyla dilim, pencere ve
"şu işlevden bu işleve kadar" okumaları da aynı kalır. ``hrma/uclar``
yoksa (bölünmemiş ağaç) metin dosyanın kendisidir.

Okuyucular için API
-------------------
* ``metin()`` / ``agac()``      — bütün uygulama kaynağı (metin / AST).
* ``oku(yol, ...)``             — ``Path(yol).read_text(...)`` yerine. Yol
  ``hrma/app.py`` ise birleşik metin, başka her dosyada dosyanın kendisi.
* ``ac(yol, kip, ...)``         — ``open(yol, ...)`` yerine; aynı kural
  (yalnız okuma kipleri birleştirilir, yazma kipi reddedilir).
* ``tara`` / ``yuru``           — ``rglob``/``glob`` ve ``os.walk`` yerine:
  uç modülleri ayrıca dönmez (metinleri ``app.py`` altında sayılır).
* ``mantiksal(yol)``            — uç modülünün göreli yolu → ``hrma/app.py``
  (yola göre anahtarlı kilit tabloları için).
* ``kaynak(nesne)``             — ``inspect.getsource(nesne)`` yerine; nesne
  ``hrma.app`` modülüyse birleşik metin.
* ``sembol(ad)``                — modül düzeyi tanımın metni (tek değilse
  adlı hata).
* ``dosyalar()``                — uygulama kaynağının bütün dosyaları.

Araç tarafı (``tools/app_bol`` aynı işlevleri kullanır; tek uygulama)
--------------------------------------------------------------------
``parcala(metin)`` kesintisiz satır parçaları verir: her satır (yorum ve
boş satır dahil) TAM BİR parçaya aittir; bir deyimin önündeki yorum ve boş
satırlar o deyimle gider. ``birlestir(kok)`` bölünmüş ağaçtan özgün metni
kurar.

Bölünmeden SONRA eklenen deyim sıra dosyasında yoktur; aynı dosyadaki bir
önceki deyimin ardına yerleşir. Silinen deyim atlanır. Yani metin her
zaman bugünkü koddur, yalnız sırası özgün dosyanınkidir.
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import io
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

KOK = Path(__file__).resolve().parents[2]

APP_GORELI = 'hrma/app.py'
UC_DIZINI = 'hrma/uclar'
SIRA_GORELI = 'tests/support/uygulama_sirasi.json'

#: ``app.py`` içindeki üretilmiş blokların sınırları (birleşik metne girmez).
BLOK_BAS = '# >>> app_bol'
BLOK_SON = '# <<< app_bol'
#: Uç modülünde başlığın bittiği, taşınan metnin başladığı satır.
GOVDE_BAS = "# === hrma/app.py'den taşınan bölüm (tools/app_bol) ==="

#: Taşınan metindeki TEK mekanik değişim: dosyanın kendisine bakan adlar.
AD_DEGISIMI = {'__file__': '_APP_DOSYASI', '__name__': '_APP_MODUL_ADI'}
_AD_GERI = {v: k for k, v in AD_DEGISIMI.items()}


class UygulamaKaynagiHatasi(Exception):
    """Uygulama kaynağı okunamıyor ya da aranan şey tek değil."""


# ---------------------------------------------------------------------------
# Parçalama
# ---------------------------------------------------------------------------

@dataclass
class Parca:
    """Kesintisiz satır aralığı ve içindeki üst düzey deyim(ler)."""

    bas: int                      # 1 tabanlı, dahil
    son: int                      # dahil
    dugumler: List[ast.stmt] = field(repr=False)
    metin: str = field(repr=False)
    adlar: Tuple[str, ...] = ()
    anahtar: str = ''


def bagli_adlar(n: ast.AST) -> List[str]:
    """Modül düzeyi deyimin bağladığı adlar (koşullu bloklar dahil)."""
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [n.name]
    if isinstance(n, (ast.Import, ast.ImportFrom)):
        return [(a.asname or a.name).split('.')[0] for a in n.names]
    adlar: List[str] = []
    yigin = [n]
    while yigin:
        x = yigin.pop(0)
        if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                          ast.Import, ast.ImportFrom)) and x is not n:
            adlar.extend(bagli_adlar(x))
            continue
        if isinstance(x, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp,
                          ast.GeneratorExp)):
            continue
        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store):
            adlar.append(x.id)
        if isinstance(x, ast.ExceptHandler) and x.name:
            pass                      # blok sonunda silinir; modül adı değil
        yigin.extend(ast.iter_child_nodes(x))
    return list(dict.fromkeys(adlar))


def parcala(metin: str) -> List[Parca]:
    """Metni üst düzey deyimlere göre kesintisiz satır parçalarına ayırır.

    ``''.join(p.metin for p in parcala(m)) == m`` her zaman doğrudur.
    Aynı satırı paylaşan deyimler (``import x; f(x)``) tek parçadır.
    """
    satirlar = metin.splitlines(keepends=True)
    # ``str.splitlines`` form besleme gibi ayraçlarda da böler; ast yalnız
    # satır sonlarını sayar. İkisi ayrışırsa satır numaraları kayar: dur.
    if len(satirlar) != len(io.StringIO(metin).readlines()):
        raise UygulamaKaynagiHatasi(
            'kaynakta satır sonu dışında bir satır ayracı var (\\f, \\x1c, '
            '\\u2028 …); parçalama satır numaralarına güvenemez')
    parcalar: List[Parca] = []
    onceki = 0
    for n in ast.parse(metin).body:
        ilk = min([n.lineno] + [d.lineno for d in
                                getattr(n, 'decorator_list', [])])
        if parcalar and ilk <= onceki:          # aynı satırı paylaşıyor
            p = parcalar[-1]
            p.dugumler.append(n)
            p.son = onceki = max(onceki, n.end_lineno)
        else:
            parcalar.append(Parca(onceki + 1, n.end_lineno, [n], ''))
            onceki = n.end_lineno
    if not parcalar:
        return [Parca(1, len(satirlar), [], metin, (), '')] if metin else []
    parcalar[-1].son = len(satirlar)
    sayac: Counter = Counter()
    for p in parcalar:
        p.metin = ''.join(satirlar[p.bas - 1:p.son])
        p.adlar = tuple(dict.fromkeys(
            a for n in p.dugumler for a in bagli_adlar(n)))
        if p.adlar and not all(isinstance(n, (ast.Import, ast.ImportFrom))
                               for n in p.dugumler):
            temel = ','.join(p.adlar)
        else:
            iz = '|'.join(ast.dump(n) for n in p.dugumler)
            temel = 'deyim:' + hashlib.sha1(
                _geri_ad_dump(iz).encode('utf-8')).hexdigest()[:12]
        sayac[temel] += 1
        p.anahtar = temel if sayac[temel] == 1 else f'{temel}#{sayac[temel]}'
    return parcalar


def _geri_ad_dump(iz: str) -> str:
    for yeni, eski in _AD_GERI.items():
        iz = iz.replace(f"id='{yeni}'", f"id='{eski}'")
    return iz


def ad_degistir(metin: str, esleme: Dict[str, str]) -> str:
    """Metindeki AD düğümlerini (dize ve yorum hariç) eşlemeye göre değiştirir."""
    if not any(e in metin for e in esleme):
        return metin
    satirlar = metin.splitlines(keepends=True)
    yerler = []
    for x in ast.walk(ast.parse(metin)):
        if isinstance(x, ast.Name) and x.id in esleme:
            satir = satirlar[x.lineno - 1].encode('utf-8')
            k0 = len(satir[:x.col_offset].decode('utf-8'))
            yerler.append((x.lineno - 1, k0, x.id))
    for i, k0, ad in sorted(yerler, reverse=True):
        s = satirlar[i]
        assert s[k0:k0 + len(ad)] == ad, (i, k0, ad)
        satirlar[i] = s[:k0] + esleme[ad] + s[k0 + len(ad):]
    return ''.join(satirlar)


# ---------------------------------------------------------------------------
# Birleştirme
# ---------------------------------------------------------------------------

def blok_ayikla(metin: str) -> str:
    """``app.py`` metninden üretilmiş blokları (ithal + kayıt) çıkarır."""
    cikan, icinde = [], False
    for s in metin.splitlines(keepends=True):
        if s.startswith(BLOK_BAS):
            if icinde:
                raise UygulamaKaynagiHatasi('iç içe app_bol bloğu')
            icinde = True
        elif s.startswith(BLOK_SON):
            if not icinde:
                raise UygulamaKaynagiHatasi('açılmamış app_bol bloğu kapanıyor')
            icinde = False
        elif not icinde:
            cikan.append(s)
    if icinde:
        raise UygulamaKaynagiHatasi('app_bol bloğu kapanmamış')
    return ''.join(cikan)


def govde_metni(metin: str, ad: str) -> str:
    """Uç modülünün taşınan bölümü (başlıksız), özgün adlarla."""
    isaret = GOVDE_BAS + '\n'
    if metin.count(isaret) != 1:
        raise UygulamaKaynagiHatasi(
            f'{ad}: gövde işareti {metin.count(isaret)} kez geçiyor (1 olmalı)')
    return ad_degistir(metin.split(isaret, 1)[1], _AD_GERI)


def uc_dosyalari(kok: Path = KOK) -> List[Path]:
    """Taşınan bölüm taşıyan uç modülleri (``_`` ile başlayanlar altyapıdır)."""
    dizin = Path(kok) / UC_DIZINI
    if not dizin.is_dir():
        return []
    return [y for y in sorted(dizin.glob('*.py')) if not y.name.startswith('_')]


def bolunmus_mu(kok: Path = KOK) -> bool:
    return bool(uc_dosyalari(kok))


def birlestir(kok: Path = KOK) -> str:
    """Bölünmüş ağaçtan özgün sıradaki tek metin; bölünmemişse dosyanın kendisi."""
    kok = Path(kok)
    app_metni = (kok / APP_GORELI).read_text(encoding='utf-8')
    uclar = uc_dosyalari(kok)
    if not uclar:
        return app_metni
    sira_yolu = kok / SIRA_GORELI
    if not sira_yolu.is_file():
        raise UygulamaKaynagiHatasi(
            f'{UC_DIZINI} var ama sıra dosyası yok: {SIRA_GORELI}')
    sira = json.loads(sira_yolu.read_text(encoding='utf-8'))['sira']
    yer = {k: i for i, k in enumerate(sira)}
    parcalar = []                        # (sıra, alt sıra, metin)
    kaynaklar = [(APP_GORELI, blok_ayikla(app_metni))]
    kaynaklar += [(y.relative_to(kok).as_posix(),
                   govde_metni(y.read_text(encoding='utf-8'), y.name))
                  for y in uclar]
    gorulen: Dict[str, str] = {}
    for dosya, m in kaynaklar:
        son, alt = -1, 0
        for p in parcala(m):
            if p.anahtar in yer:
                if p.anahtar in gorulen:
                    raise UygulamaKaynagiHatasi(
                        f'{p.anahtar!r} iki dosyada tanımlı: '
                        f'{gorulen[p.anahtar]}, {dosya}')
                gorulen[p.anahtar] = dosya
                son, alt = yer[p.anahtar], 0
            else:
                alt += 1                 # sonradan eklenen: öncekinin ardına
            parcalar.append((son, alt, dosya, p.metin))
    parcalar.sort(key=lambda t: t[:3])
    cikan = []
    for *_, m in parcalar:
        if cikan and not cikan[-1].endswith('\n'):
            cikan.append('\n')
        cikan.append(m)
    return ''.join(cikan)


# ---------------------------------------------------------------------------
# Okuyucu API'si
# ---------------------------------------------------------------------------

_ONBELLEK: Dict[Path, Tuple[tuple, str]] = {}


def dosyalar(kok: Path = KOK) -> Tuple[Path, ...]:
    """Uygulama kaynağının bütün dosyaları (önce ``app.py``)."""
    dizin = Path(kok) / UC_DIZINI
    ek = sorted(dizin.glob('*.py')) if dizin.is_dir() else []
    return (Path(kok) / APP_GORELI, *ek)


def metin(kok: Path = KOK) -> str:
    """Bütün uygulama kaynağı, özgün sırada tek metin (dosya damgasıyla
    önbelleklenir; dosya değişirse yeniden kurulur)."""
    kok = Path(kok).resolve()
    izlenen = [*dosyalar(kok), kok / SIRA_GORELI]
    damga = tuple((str(y), y.stat().st_mtime_ns, y.stat().st_size)
                  for y in izlenen if y.exists())
    kayit = _ONBELLEK.get(kok)
    if kayit and kayit[0] == damga:
        return kayit[1]
    m = birlestir(kok)
    _ONBELLEK[kok] = (damga, m)
    return m


def agac(kok: Path = KOK) -> ast.Module:
    """Birleşik metnin TAZE ağacı (çağıran değiştirebilir)."""
    return ast.parse(metin(kok), filename=APP_GORELI)


def _app_koku(yol) -> Optional[Path]:
    """Yol bir ağacın ``hrma/app.py``siyse o ağacın kökü, değilse None."""
    try:
        y = Path(yol)
    except TypeError:                    # dosya tanıtıcısı vb.
        return None
    if y.name != 'app.py':
        return None
    y = y.resolve()
    if y.parent.name == 'hrma' and (y.parent / 'uclar').is_dir():
        return y.parent.parent
    return None


def oku(yol, *arg, **kw) -> str:
    """``Path(yol).read_text(...)`` eşdeğeri; ``hrma/app.py`` için birleşik."""
    kok = _app_koku(yol)
    return metin(kok) if kok else Path(yol).read_text(*arg, **kw)


def oku_bayt(yol) -> bytes:
    """``Path(yol).read_bytes()`` eşdeğeri; ``hrma/app.py`` için birleşik."""
    kok = _app_koku(yol)
    return metin(kok).encode('utf-8') if kok else Path(yol).read_bytes()


def ac(yol, kip: str = 'r', *arg, **kw):
    """``open(yol, kip, ...)`` eşdeğeri; ``hrma/app.py`` için birleşik metnin
    okuma akışı. Uygulama kaynağına bu yoldan yazılmaz."""
    kok = _app_koku(yol)
    if not kok:
        return open(yol, kip, *arg, **kw)
    if set(kip) - set('rbtU'):
        raise UygulamaKaynagiHatasi(f'uygulama kaynağı yazma kipiyle açılamaz: {kip}')
    m = metin(kok)
    return io.BytesIO(m.encode('utf-8')) if 'b' in kip else io.StringIO(m)


def _uc_yolu_mu(yol) -> bool:
    p = Path(yol).parts
    return any(p[i:i + 2] == ('hrma', 'uclar') for i in range(len(p) - 1))


def tara(dizin, desen: str, alt_dizinler: bool = True) -> List[Path]:
    """``Path(dizin).rglob(desen)`` (ya da ``glob``) yerine: uç modülleri ayrı
    dosya olarak DÖNMEZ, çünkü metinleri ``hrma/app.py`` altında okunur.
    Dosya yoluyla anahtarlı tabloların (``'hrma/app.py': 38``) sayımı böylece
    ikiye bölünmez, aynı satır iki kez de sayılmaz."""
    d = Path(dizin)
    return [y for y in (d.rglob(desen) if alt_dizinler else d.glob(desen))
            if not _uc_yolu_mu(y)]


def yuru(dizin, *arg, **kw):
    """``os.walk`` yerine; ``tara`` ile aynı kural."""
    for kok, dizinler, adlar in os.walk(dizin, *arg, **kw):
        if Path(kok).name == 'hrma' and 'uclar' in dizinler:
            dizinler.remove('uclar')
        yield kok, dizinler, adlar


def mantiksal(yol) -> str:
    """Uç modülünün yolunu ``hrma/app.py``ye çevirir, ötekilere dokunmaz.
    Ağacı kendisi tarayan araçların (``tools/sabit_envanteri.py``) dosya
    yoluyla anahtarlı kilitleri için."""
    return re.sub(r'^hrma/uclar/\w+\.py$', APP_GORELI, str(yol))


def kaynak(nesne) -> str:
    """``inspect.getsource`` eşdeğeri; nesne ``hrma.app`` modülüyse birleşik."""
    if inspect.ismodule(nesne):
        kok = _app_koku(getattr(nesne, '__file__', None) or '')
        if kok:
            return metin(kok)
    return inspect.getsource(nesne)


def sembol(ad: str, kok: Path = KOK) -> str:
    """Modül düzeyi tanımın metni (dekoratörler dahil, önündeki yorum hariç)."""
    m = metin(kok)
    s = m.splitlines(keepends=True)
    bulunan = []
    for n in ast.parse(m).body:
        if ad in bagli_adlar(n):
            ilk = min([n.lineno] + [d.lineno for d in
                                    getattr(n, 'decorator_list', [])])
            bulunan.append(''.join(s[ilk - 1:n.end_lineno]))
    if len(bulunan) != 1:
        raise UygulamaKaynagiHatasi(f'{ad!r} {len(bulunan)} yerde tanımlı (1 olmalı)')
    return bulunan[0]


_ROTA_DEK = re.compile(r'^@app\.(?:route|get|post|put|delete|patch)\(', re.M)


def rota_sayisi(kok: Path = KOK) -> int:
    """Uygulama kaynağındaki modül düzeyi rota dekoratörü sayısı."""
    return len(_ROTA_DEK.findall(metin(kok)))
