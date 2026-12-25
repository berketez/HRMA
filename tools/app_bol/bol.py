#!/usr/bin/env python3
"""``hrma/app.py``'yi uç ailelerine böler (mekanik; kullanım: KULLANIM.md).

    python tools/app_bol/bol.py --kok . --kuru            # yalnız ölç, yazma
    python tools/app_bol/bol.py --kok . --cikti /tmp/d    # dosyaları başka yere yaz
    python tools/app_bol/bol.py --kok . --uygula          # ağaca uygula
    python tools/app_bol/bol.py --kok . --geri            # tek dosyaya geri dön

Kural: hiçbir taşınan satır yeniden yazılmaz. Dosya üst düzey deyimlere göre
kesintisiz satır parçalarına ayrılır (``tests/support/uygulama_kaynagi.py``
``parcala``); her parça bir modüle AYNEN gider. Eklenen şey yalnız uç
modüllerinin başlığı (budanmış ithal + kayıt nesnesi) ve ``app.py``'deki
işaretli iki bloktur. Yazmadan önce geri kurma, AST, pyflakes, ithal grafiği
ve (``--calistirma``) iki ayrı süreçte url_map + ad alanı + yama köprüsü
denetlenir; biri düşerse hedefte hiçbir dosya değişmez.

Bölünmüş ağaçta yeniden koşulabilir: önce özgün metin geri kurulur, sonra
güncel harita ile yeniden bölünür.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import os
import subprocess
import symtable
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set

BURASI = Path(__file__).resolve().parent


def _yukle(ad: str, yol: Path):
    spec = importlib.util.spec_from_file_location(ad, yol)
    m = importlib.util.module_from_spec(spec)
    sys.modules[ad] = m
    spec.loader.exec_module(m)
    return m


UK = _yukle('app_bol_uygulama_kaynagi',
            BURASI.parents[1] / 'tests' / 'support' / 'uygulama_kaynagi.py')
AILELER = _yukle('app_bol_aileler', BURASI / 'aileler.py').AILELER

ORTAK = 'ortak'
LINT_DEFTERI = 'tools/iddia_lint_baseline.txt'
ROTA_DEK = {'route', 'get', 'post', 'put', 'delete', 'patch'}
KANCA_DEK = {'before_request', 'after_request', 'teardown_request',
             'teardown_appcontext', 'errorhandler', 'context_processor',
             'template_filter', 'template_global', 'template_test',
             'url_value_preprocessor', 'url_defaults', 'shell_context_processor'}
ITHAL = (ast.Import, ast.ImportFrom)
ISLEV = (ast.FunctionDef, ast.AsyncFunctionDef)


class BolmeHatasi(Exception):
    """Bölme güvenle yapılamıyor; hiçbir dosya yazılmadı."""


@dataclass
class Birim:
    """Bir parça + sınıfı, okuduğu adlar ve gideceği modül."""

    parca: object
    tur: str                       # ithal | rota | kanca | yukleme | bagli | tanim
    okunan: Set[str]
    kok_ad: Optional[str] = None   # 'bagli' için hedefin kök adı
    aileler: Set[str] = field(default_factory=set)
    cekirdek: bool = False
    hedef: Optional[str] = None    # None → app.py'de kalır


def _dek_adi(d):
    f = d.func if isinstance(d, ast.Call) else d
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
        return f.value.id, f.attr
    return None, getattr(f, 'id', getattr(f, 'attr', None))


def _kok_ad(x):
    while isinstance(x, (ast.Subscript, ast.Attribute, ast.Call)):
        x = x.func if isinstance(x, ast.Call) else x.value
    return x.id if isinstance(x, ast.Name) else None


def okunan_adlar(metin: str) -> Set[str]:
    """Parçanın modül ad alanından okuduğu adlar (yerel gölgeleme çözülür)."""
    adlar: Set[str] = set()

    def gez(t, ust):
        for s in t.get_symbols():
            if (ust and s.is_referenced()) or (not ust and s.is_global()):
                adlar.add(s.get_name())
        for c in t.get_children():
            gez(c, False)

    gez(symtable.symtable(metin, 'parca', 'exec'), True)
    return adlar


def _sinifla(p) -> Birim:
    okunan = okunan_adlar(p.metin)
    if all(isinstance(n, ITHAL) for n in p.dugumler):
        return Birim(p, 'ithal', okunan)
    if len(p.dugumler) > 1:                 # 'import x; app.register(x)'
        return Birim(p, 'yukleme', okunan)
    n = p.dugumler[0]
    if isinstance(n, ISLEV + (ast.ClassDef,)):
        dek = [_dek_adi(d) for d in n.decorator_list]
        if any(s == 'app' and a in ROTA_DEK for s, a in dek):
            return Birim(p, 'rota', okunan)
        if any(s == 'app' and a in KANCA_DEK for s, a in dek):
            return Birim(p, 'kanca', okunan)
        yabanci = [a for s, a in dek if s == 'app']
        if yabanci:
            raise BolmeHatasi(f'{n.name}: tanınmayan @app.{yabanci[0]} dekoratörü '
                              f'(satır {n.lineno}); ROTA_DEK/KANCA_DEK güncellenmeli')
        return Birim(p, 'tanim', okunan)
    if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        if p.adlar and p.adlar != ('app',):
            return Birim(p, 'tanim', okunan)
        hedefler = n.targets if isinstance(n, ast.Assign) else [n.target]
        kokler = {_kok_ad(h) for h in hedefler}
        if len(kokler) == 1 and kokler != {'app'} and None not in kokler:
            return Birim(p, 'bagli', okunan, kok_ad=kokler.pop())
        return Birim(p, 'yukleme', okunan)
    if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) \
            and isinstance(n.value.func, ast.Attribute):
        kok = _kok_ad(n.value.func)
        if kok and kok != 'app':            # _TABLO.update(...)
            return Birim(p, 'bagli', okunan, kok_ad=kok)
    return Birim(p, 'yukleme', okunan)


@dataclass
class Cozum:
    metin: str
    birimler: List[Birim]
    sahip: Dict[str, str]                   # taşınan ad → modül
    ithaller: Dict[str, tuple]              # ithal adı → (sıra, düğüm, alias)
    notlar: List[str]


def _ithal_haritasi(birimler) -> Dict[str, tuple]:
    harita: Dict[str, tuple] = {}
    for i, b in enumerate(birimler):
        for j, n in enumerate(b.parca.dugumler):
            if not isinstance(n, ITHAL):
                continue
            for a in n.names:
                if a.name == '*':
                    raise BolmeHatasi(f'satır {n.lineno}: "import *" bölünemez')
                ad = (a.asname or a.name).split('.')[0]
                harita[ad] = ((i, j), n, a)
    return harita


def _onerilen_aile(ad, birimler, tanim, aile_ozel):
    """Atanmamış görünümün en çok aileye özel yardımcı paylaştığı aile."""
    i = tanim.get(ad)
    puan: Dict[str, int] = defaultdict(int)
    for k in birimler[i].okunan if i is not None else ():
        for f in aile_ozel.get(k, ()):
            puan[f] += 1
    return sorted(puan.items(), key=lambda t: (-t[1], t[0]))[:3]


def cozumle(metin: str, ek_atama: Optional[Dict[str, str]] = None) -> Cozum:
    birimler = [_sinifla(p) for p in UK.parcala(metin)]
    tanim = {ad: i for i, b in enumerate(birimler) for ad in b.parca.adlar
             if b.tur != 'ithal'}
    ithaller = _ithal_haritasi(birimler)
    aile_of: Dict[str, str] = {}
    for f, v in AILELER.items():
        for ad in v['islevler']:
            if aile_of.setdefault(ad, f) != f:
                raise BolmeHatasi(f'{ad} iki ailede: {aile_of[ad]}, {f}')
    for ad, f in (ek_atama or {}).items():
        if f not in AILELER:
            raise BolmeHatasi(f'--ata {ad}={f}: böyle bir aile yok')
        aile_of[ad] = f

    def kapanis(i0):
        gorulen, yigin = {i0}, [i0]
        while yigin:
            for ad in birimler[yigin.pop()].okunan:
                j = tanim.get(ad)
                if j is not None and j not in gorulen and ad != 'app':
                    gorulen.add(j)
                    yigin.append(j)
        return gorulen

    atanmamis = []
    for i, b in enumerate(birimler):
        if b.tur == 'rota':
            ad = b.parca.adlar[0]
            if ad not in aile_of:
                atanmamis.append(ad)
                continue
            for j in kapanis(i):
                birimler[j].aileler.add(aile_of[ad])
        elif b.tur in ('kanca', 'yukleme'):
            for j in kapanis(i):
                birimler[j].cekirdek = True
    if atanmamis:
        ozel = {ad: b.aileler for b in birimler for ad in b.parca.adlar
                if b.tur == 'tanim'}
        oneri = '; '.join(
            f'{ad} → {_onerilen_aile(ad, birimler, tanim, ozel) or "öneri yok"}'
            for ad in atanmamis)
        raise BolmeHatasi(
            'aile haritasında olmayan görünüm işlevi (aileler.py ya da '
            f'--ata islev=aile): {oneri}')
    notlar = []
    gorunumler = {b.parca.adlar[0] for b in birimler if b.tur == 'rota'}
    for ad in sorted(set(aile_of) - gorunumler):
        notlar.append(f'haritada var, app.py\'de yok (kaldırılmış): {ad}')

    for b in birimler:
        if b.tur == 'rota':
            b.hedef = aile_of[b.parca.adlar[0]]
        elif b.tur == 'tanim' and b.aileler:
            b.hedef = (ORTAK if b.cekirdek or len(b.aileler) > 1
                       else next(iter(b.aileler)))
    sahip = {ad: b.hedef for b in birimler if b.hedef for ad in b.parca.adlar}
    for b in birimler:                      # X[...] = … X'in sahibiyle gider
        if b.tur == 'bagli' and b.kok_ad in sahip:
            b.hedef = sahip[b.kok_ad]
            disarida = {a for a in b.okunan if a in sahip and sahip[a]
                        not in (b.hedef, ORTAK)} | {
                a for a in b.okunan if a in tanim and a not in sahip}
            if disarida:
                raise BolmeHatasi(
                    f'satır {b.parca.bas}: {b.kok_ad} üzerindeki yükleme '
                    f'ataması başka modülün adını okuyor: {sorted(disarida)}')
    _ara_ithalleri_yerlestir(birimler, sahip)
    _riskleri_dogrula(birimler, sahip)
    for b in birimler:
        if b.tur == 'yukleme' and b.hedef is None:
            tasinan = sorted(a for a in b.okunan if a in sahip)
            if tasinan and not all(isinstance(n, ITHAL) for n in b.parca.dugumler):
                notlar.append(f'app.py\'de kalan yükleme deyimi (satır '
                              f'{b.parca.dugumler[0].lineno}) taşınan adı okuyor: '
                              f'{tasinan}')
    return Cozum(metin, birimler, sahip, ithaller, notlar)


def _ara_ithalleri_yerlestir(birimler, sahip):
    """Dosya ortasındaki ithal, adlarını tek modül okuyorsa yorumuyla birlikte
    o modüle gider (yorum bloğu çoğu kez hemen alttaki sabiti anlatıyor)."""
    ilk = next((i for i, b in enumerate(birimler) if b.hedef), len(birimler))
    for b in birimler[ilk:]:
        if b.tur != 'ithal':
            continue
        okuyan = {x.hedef for x in birimler if x is not b
                  and x.okunan & set(b.parca.adlar)}
        if len(okuyan) == 1 and None not in okuyan:
            b.hedef = okuyan.pop()
            sahip.update((ad, b.hedef) for ad in b.parca.adlar)


def _riskleri_dogrula(birimler, sahip):
    """Metni değiştirmeden taşınamayacak kalıplar: adıyla dur."""
    okuyan = defaultdict(set)
    for b in birimler:
        for ad in b.okunan:
            okuyan[ad].add(b.hedef)
    for b in birimler:
        for n in b.parca.dugumler:
            for x in ast.walk(n):
                if isinstance(x, ast.Global) and b.hedef:
                    raise BolmeHatasi(
                        f'satır {x.lineno}: taşınan kod "global {", ".join(x.names)}" '
                        'ile modül adını yeniden bağlıyor; öteki modüller eski '
                        'değeri görürdü. Durumu bir sözlük/nesne alanında tutun')
                if not b.hedef:
                    continue
                if isinstance(x, ast.Call) and isinstance(x.func, ast.Name) \
                        and x.func.id in ('globals', 'exec', 'eval'):
                    raise BolmeHatasi(f'satır {x.lineno}: taşınan kodda '
                                      f'{x.func.id}() var; ad alanı değişir')
                if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) \
                        and x.value.id == 'app' and not isinstance(x.ctx, ast.Load):
                    raise BolmeHatasi(f'satır {x.lineno}: taşınan kod app.{x.attr} '
                                      'alanına yazıyor')
            if b.hedef:
                izinli = {id(x.value) for x in ast.walk(n)
                          if isinstance(x, ast.Attribute)}
                for x in ast.walk(n):
                    if isinstance(x, ast.Name) and x.id == 'app' \
                            and id(x) not in izinli:
                        raise BolmeHatasi(f'satır {x.lineno}: taşınan kod çıplak '
                                          '"app" nesnesini kullanıyor')


# ---------------------------------------------------------------------------
# Üretim
# ---------------------------------------------------------------------------

def _ithal_satirlari(adlar: Set[str], ithaller) -> str:
    """Yalnız gereken adlar, özgün ithal sırasıyla."""
    grup: Dict[tuple, list] = defaultdict(list)
    dugum = {}
    for ad in adlar:
        yer, n, a = ithaller[ad]
        grup[yer].append(a)
        dugum[yer] = n
    cikan = []
    for yer in sorted(grup):
        n = dugum[yer]
        sirali = [a for a in n.names if a in grup[yer]]
        parca = [a.name + (f' as {a.asname}' if a.asname else '') for a in sirali]
        if isinstance(n, ast.Import):
            cikan += [f'import {p}\n' for p in parca]
            continue
        if n.level > 1:
            raise BolmeHatasi(f'satır {n.lineno}: iki düzeyli göreli ithal')
        modul = '.'.join(x for x in (('hrma' if n.level else ''), n.module or '') if x)
        tek = f'from {modul} import {", ".join(parca)}\n'
        if len(tek) <= 80:
            cikan.append(tek)
        else:
            cikan.append(f'from {modul} import (\n'
                         + ''.join(f'    {p},\n' for p in parca) + ')\n')
    return ''.join(cikan)


def _ad_listesi(modul: str, adlar, ek: str = '') -> str:
    return (f'from {modul} import ({ek}\n'
            + ''.join(f'    {a},\n' for a in sorted(adlar)) + ')\n')


def _uc_modulu(ad: str, idx: List[int], c: Cozum) -> tuple:
    birimler = [c.birimler[i] for i in idx]
    okunan = set().union(*(b.okunan for b in birimler))
    kendi = {a for b in birimler for a in b.parca.adlar}
    dis = {a: c.sahip[a] for a in okunan - kendi if a in c.sahip}
    ithal = {a for a in okunan - kendi if a not in dis and a in c.ithaller}
    aciklama = (AILELER[ad]['aciklama'] if ad in AILELER
                else 'birden çok uç ailesinin paylaştığı yardımcılar')
    bas = [f'"""Uç modülü: {aciklama}.\n\n'
           "``hrma/app.py``'den ``tools/app_bol`` ile taşındı. Buradaki ``app``\n"
           'Flask uygulamasının vekilidir (``hrma/uclar/_kayit.py``): ``@app.route``\n'
           'kuralı toplar, istek içindeki ``app.config`` asıl uygulamaya gider.\n'
           '"""\n', _ithal_satirlari(ithal, c.ithaller)]
    degisen = [y for y in UK.AD_DEGISIMI if y in okunan]
    alt = ['UcKaydi'] if 'app' in okunan else []
    alt += [f'{UK.AD_DEGISIMI[y][1:]} as {UK.AD_DEGISIMI[y]}' for y in degisen]
    if alt:
        bas.append(f'from hrma.uclar._kayit import {", ".join(alt)}\n')
    modul_adlari = defaultdict(set)
    for a, s in dis.items():
        modul_adlari[s].add(a)
    for s in sorted(modul_adlari):
        bas.append(_ad_listesi(f'hrma.uclar.{s}', modul_adlari[s]))
    if 'app' in okunan:
        bas.append(f'\napp = UcKaydi({ad!r})\n')
    bas.append(f'\n{UK.GOVDE_BAS}\n')
    govde = ''.join(UK.ad_degistir(b.parca.metin, UK.AD_DEGISIMI) for b in birimler)
    if not govde.endswith('\n'):
        govde += '\n'
    return ''.join(bas) + govde, set(modul_adlari)


def uret(c: Cozum) -> tuple:
    """(dosyalar, ithal grafiği). Dosya yolları depo köküne göredir."""
    moduller: Dict[str, List[int]] = defaultdict(list)
    for i, b in enumerate(c.birimler):
        if b.hedef:
            moduller[b.hedef].append(i)
    if not moduller:
        raise BolmeHatasi('taşınacak hiçbir deyim yok')
    sira = [m for m in (ORTAK, *AILELER) if m in moduller]
    dosyalar, graf = {}, {}
    for m in sira:
        dosyalar[f'{UK.UC_DIZINI}/{m}.py'], graf[m] = _uc_modulu(m, moduller[m], c)
    dosyalar[f'{UK.UC_DIZINI}/__init__.py'] = (
        '"""Uç aileleri: ``hrma/app.py``\'nin rotaları ve yardımcıları."""\n')
    dosyalar[f'{UK.UC_DIZINI}/_kayit.py'] = (
        BURASI / 'kayit_kaynagi.py').read_text(encoding='utf-8')

    blok_a = [f'{UK.BLOK_BAS}: taşınan adlar hrma.app üzerinden de okunur\n']
    for m in sira:
        adlar = {a for i in moduller[m] for a in c.birimler[i].parca.adlar}
        blok_a.append(f'from hrma.uclar import {m} as _uc_{m}  # noqa: E402\n')
        blok_a.append(_ad_listesi(f'hrma.uclar.{m}', adlar, '  # noqa: E402,F401'))
    blok_a.append(f'{UK.BLOK_SON}\n')
    blok_b = [f'{UK.BLOK_BAS}: rotalar Flask\'a, yamalar uç modüllerine\n',
              'from hrma.uclar._kayit import uclari_bagla as _uclari_bagla'
              '  # noqa: E402\n',
              '_uclari_bagla(__name__, app, (\n',
              *(f'    _uc_{m},\n' for m in sira), '))\n', f'{UK.BLOK_SON}\n']
    ilk = min(i for i, b in enumerate(c.birimler) if b.hedef)
    ilk_rota = min(i for i, b in enumerate(c.birimler) if b.tur == 'rota')
    app_yeri = next((i for i, b in enumerate(c.birimler)
                     if b.parca.adlar == ('app',)), None)
    if app_yeri is None or app_yeri > ilk_rota:
        raise BolmeHatasi('app = Flask(...) ilk rotadan önce bulunamadı')
    yeni = []
    for i, b in enumerate(c.birimler):
        if i == ilk:
            yeni += blok_a
        if i == ilk_rota:
            yeni += blok_b
        if not b.hedef:
            yeni.append(b.parca.metin)
    dosyalar[UK.APP_GORELI] = ''.join(yeni)
    dosyalar[UK.SIRA_GORELI] = json.dumps({
        'aciklama': 'hrma/app.py üst düzey deyimlerinin özgün sırası '
                    '(tools/app_bol yazar; tests/support/uygulama_kaynagi.py okur)',
        'sira': [b.parca.anahtar for b in c.birimler],
    }, ensure_ascii=False, indent=0) + '\n'
    return dosyalar, graf


def lint_defteri(kok: Path, dosyalar: Dict[str, str]) -> Optional[str]:
    """``tools/iddia_lint_baseline.txt``: uygulama satırlarının kayıtları yeni
    dosyalarına taşınır. Anahtar (yol, kural, satır karması) olduğundan satır
    aynı kalsa da yol değişince kapı kırmızıya dönerdi. Karma ``iddia_lint``in
    kendi işleviyle hesaplanır; hiçbir satıra uymayan kayıt olduğu gibi kalır."""
    defter, arac = kok / LINT_DEFTERI, kok / 'tools' / 'iddia_lint.py'
    if not (defter.is_file() and arac.is_file()):
        return None
    karma = _yukle('app_bol_iddia_lint', arac)._line_hash
    yer: Dict[str, List[str]] = defaultdict(list)
    for yol, m in dosyalar.items():
        if yol.endswith('.py'):
            for h in {karma(s) for s in m.splitlines()}:
                yer[h].append(yol)
    cikan = []
    for s in defter.read_text(encoding='utf-8').splitlines(keepends=True):
        alan = [x.strip() for x in s.split('|')]
        if len(alan) >= 4 and not s.startswith('#') and (
                alan[0] == UK.APP_GORELI or alan[0].startswith(UK.UC_DIZINI + '/')):
            for yol in sorted(yer.get(alan[2], [alan[0]])):
                yeni = s.replace(alan[0], yol, 1)
                if yeni not in cikan:
                    cikan.append(yeni)
        else:
            cikan.append(s)
    return ''.join(cikan)


# ---------------------------------------------------------------------------
# Denetim
# ---------------------------------------------------------------------------

def _sha(m: str) -> str:
    return hashlib.sha256(m.encode('utf-8')).hexdigest()


def duragan_denetim(c: Cozum, dosyalar: Dict[str, str], graf) -> dict:
    """Geri kurma, satır/AST korunumu, ithal grafiği, pyflakes."""
    hata = []
    with tempfile.TemporaryDirectory(prefix='app_bol_') as g:
        for yol, m in dosyalar.items():
            (Path(g) / yol).parent.mkdir(parents=True, exist_ok=True)
            (Path(g) / yol).write_text(m, encoding='utf-8')
        geri = UK.birlestir(Path(g))
    if geri != c.metin:
        hata.append('geri kurulan metin özgün app.py ile aynı değil')
    if ''.join(b.parca.metin for b in c.birimler) != c.metin:
        hata.append('parçalar dosyayı kaplamıyor')
    if ast.dump(ast.parse(geri)) != ast.dump(ast.parse(c.metin)):
        hata.append('AST özgünle aynı değil')
    for m, bagli in graf.items():
        fazla = bagli - {ORTAK}
        if fazla or (m == ORTAK and bagli):
            hata.append(f'{m} başka aileden ithal ediyor: {sorted(bagli)}')
    tanimsiz, kullanilmayan = [], []
    from pyflakes import api, messages, reporter  # noqa: PLC0415
    import io                                     # noqa: PLC0415

    class _Toplayici(reporter.Reporter):
        def flake(self, m):
            if isinstance(m, messages.UndefinedName):
                tanimsiz.append(f'{m.filename}:{m.lineno} {m.message_args[0]}')
            elif isinstance(m, messages.UnusedImport) and 'uclar/' in m.filename:
                kullanilmayan.append(f'{m.filename}:{m.lineno} {m.message_args[0]}')

        def syntaxError(self, dosya, msg, *_):
            tanimsiz.append(f'{dosya}: sözdizimi: {msg}')

    t = _Toplayici(io.StringIO(), io.StringIO())
    for yol, m in dosyalar.items():
        if yol.endswith('.py'):
            api.check(m, yol, t)
    if tanimsiz:
        hata.append(f'tanımsız ad: {tanimsiz[:10]}')
    return {'hata': hata, 'geri_kurma_sha256': _sha(geri),
            'ozgun_sha256': _sha(c.metin),
            'kullanilmayan_uc_ithali': kullanilmayan}


OLCUM_IC = r'''
import sys, json, hashlib, types, time
kok = sys.argv[1]; sys.path.insert(0, kok)
t0 = time.perf_counter()
import hrma.app as A
dt = time.perf_counter() - t0
assert A.__file__.startswith(kok), A.__file__
app = A.app
def kural(r):
    f = app.view_functions[r.endpoint]
    return [r.rule, sorted(r.methods), r.endpoint, getattr(f, '__qualname__', '?'),
            repr(sorted((r.defaults or {}).items())), bool(r.strict_slashes)]
def duz(x, d=0):
    if d > 12: return '...'
    if x is None or isinstance(x, (bool, int, float, str, bytes)): return repr(x).replace(kok, '<KOK>')
    if isinstance(x, (list, tuple)): return [type(x).__name__] + [duz(y, d+1) for y in x]
    if isinstance(x, (set, frozenset)): return ['kume'] + sorted(json.dumps(duz(y, d+1)) for y in x)
    if isinstance(x, dict): return ['sozluk'] + [[duz(k, d+1), duz(v, d+1)] for k, v in x.items()]
    if isinstance(x, types.ModuleType): return 'modul:' + x.__name__
    if isinstance(x, (types.FunctionType, type)): return 'tanim:' + x.__qualname__
    return 'nesne:' + type(x).__qualname__
adlar = {k: hashlib.sha256(json.dumps(duz(v)).encode()).hexdigest()[:16]
         for k, v in vars(A).items() if not k.startswith('__')}
from hrma.security import origin_gate
kume = {n: sorted(getattr(m, n)) for m, n in (
    (A, '_NON_JSON_BODY_ENDPOINTS'), (A, '_OWN_LENGTH_GATE_ENDPOINTS'),
    (origin_gate, 'SIDE_EFFECT_GET_ENDPOINTS')) if hasattr(m, n)}
kopru = {'denenen': 0, 'yer': 0, 'bozuk': [], 'farkli_nesne': []}
uclar = list(vars(A).get('_uc_modulleri', ()))
for ad in list(vars(A)):
    if ad.startswith('__') or ad in ('app', '_uc_modulleri', '_uc_yerleri'): continue
    ev = [m for m in uclar if ad in vars(m)]
    if not ev: continue
    eski = getattr(A, ad); isaret = object()
    kopru['farkli_nesne'] += [m.__name__ + '.' + ad for m in ev if vars(m)[ad] is not eski]
    setattr(A, ad, isaret)
    tamam = all(vars(m)[ad] is isaret for m in ev)
    setattr(A, ad, eski)
    if not tamam or any(vars(m)[ad] is not eski for m in ev): kopru['bozuk'].append(ad)
    kopru['denenen'] += 1; kopru['yer'] += len(ev)
print('\x01' + json.dumps({
    'sure_s': dt, 'url_map': sorted(kural(r) for r in app.url_map.iter_rules()),
    'kume_eksik': {n: [x for x in v if x not in app.view_functions] for n, v in kume.items()},
    'kume': {n: len(v) for n, v in kume.items()}, 'adlar': adlar, 'kopru': kopru,
    'kanca': {k: [f.__name__ for f in v] for k, v in (
        ('once', app.before_request_funcs.get(None, [])),
        ('sonra', app.after_request_funcs.get(None, [])))},
}))
'''


def golge_agac(kok: Path, hedef: Path, dosyalar: Optional[Dict[str, str]] = None):
    """``kok``un içe aktarılabilir gölgesi: sembolik bağlar + yazılan dosyalar."""
    hedef.mkdir(parents=True, exist_ok=True)
    for x in kok.iterdir():
        if x.name not in ('hrma', 'tests', '.git'):
            (hedef / x.name).symlink_to(x)
    (hedef / 'hrma').mkdir()
    for x in (kok / 'hrma').iterdir():
        if x.name not in ('app.py', 'uclar', '__pycache__'):
            (hedef / 'hrma' / x.name).symlink_to(x)
    for yol, m in (dosyalar or {}).items():
        (hedef / yol).parent.mkdir(parents=True, exist_ok=True)
        (hedef / yol).write_text(m, encoding='utf-8')


def _ice_aktar(kok: Path) -> dict:
    ortam = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    ortam['PYTHONDONTWRITEBYTECODE'] = '1'
    r = subprocess.run([sys.executable, '-c', OLCUM_IC, str(kok)], cwd=kok,
                       capture_output=True, text=True, env=ortam, timeout=600)
    if r.returncode or '\x01' not in r.stdout:
        raise BolmeHatasi(f'{kok} içe aktarılamadı:\n{r.stderr[-3000:]}')
    return json.loads(r.stdout.split('\x01', 1)[1])


def calistirma_denetimi(kok: Path, metin: str, dosyalar: Dict[str, str]) -> dict:
    """İki ayrı süreçte içe aktarır: url_map, ad alanı değerleri, yama köprüsü."""
    with tempfile.TemporaryDirectory(prefix='app_bol_') as g:
        g = Path(g).resolve()
        golge_agac(kok, g / 'once', {UK.APP_GORELI: metin})
        golge_agac(kok, g / 'sonra', {y: m for y, m in dosyalar.items()
                                      if y.startswith('hrma/')})
        a, b = _ice_aktar(g / 'once'), _ice_aktar(g / 'sonra')
    hata = []
    if a['url_map'] != b['url_map']:
        fark = [x for x in a['url_map'] if x not in b['url_map']][:5]
        hata.append(f'url_map farklı; eksik/değişen: {fark}')
    if any(b['kume_eksik'].values()) or a['kume'] != b['kume']:
        hata.append(f'uç adı kümesi eksik: {b["kume_eksik"]}')
    if a['kanca'] != b['kanca']:
        hata.append('istek kancalarının sırası değişti')
    eksik = sorted(set(a['adlar']) - set(b['adlar']))
    if eksik:
        hata.append(f'hrma.app ad alanında eksik: {eksik[:20]}')
    deger = sorted(k for k in a['adlar'] if k in b['adlar']
                   and a['adlar'][k] != b['adlar'][k])
    if deger:
        hata.append(f'modül düzeyi değer değişti: {deger[:20]}')
    if b['kopru']['bozuk'] or b['kopru']['farkli_nesne']:
        hata.append(f'yama köprüsü: {b["kopru"]}')
    return {'hata': hata, 'kural': [len(a['url_map']), len(b['url_map'])],
            'ad': [len(a['adlar']), len(b['adlar'])], 'kume': b['kume'],
            'kopru': {k: b['kopru'][k] for k in ('denenen', 'yer')},
            'ice_aktarma_s': [round(a['sure_s'], 2), round(b['sure_s'], 2)]}


# ---------------------------------------------------------------------------
# Yazma
# ---------------------------------------------------------------------------

def yaz(kok: Path, dosyalar: Dict[str, str]) -> List[str]:
    """Önce bütün dosyaları yan adla yazar, sonra yer değiştirir; hata olursa
    eskiye döner. Aracın daha önce yazdığı ve artık üretmediği dosyalar
    (haritadan düşen aile, ``--geri``de bütün uç dizini) kaldırılır."""
    eskiler = [y for y in (*UK.dosyalar(kok)[1:], kok / UK.SIRA_GORELI)
               if y.exists() and y.relative_to(kok).as_posix() not in dosyalar]
    gecici, yedek = [], {}
    try:
        for yol, m in dosyalar.items():
            h = kok / yol
            h.parent.mkdir(parents=True, exist_ok=True)
            g = h.with_name(h.name + '.app_bol_yeni')
            gecici.append((g, h))
            g.write_text(m, encoding='utf-8')
        for y in [h for _, h in gecici] + eskiler:
            yedek[y] = y.read_bytes() if y.exists() else None
        for g, h in gecici:
            os.replace(g, h)
        for y in eskiler:
            y.unlink()
    except BaseException:
        for y, b in yedek.items():
            if b is None:
                y.unlink(missing_ok=True)
            else:
                y.write_bytes(b)
        for g, _ in gecici:
            g.unlink(missing_ok=True)
        raise
    return sorted(dosyalar)


def bol(kok: Path, ek_atama=None, calistirma=True) -> tuple:
    """(dosyalar, rapor); denetim düşerse ``BolmeHatasi``."""
    metin = UK.birlestir(kok)
    c = cozumle(metin, ek_atama)
    dosyalar, graf = uret(c)
    defter = lint_defteri(kok, dosyalar)
    if defter is not None:
        dosyalar[LINT_DEFTERI] = defter
    rapor = {
        'girdi_sha256': _sha(metin), 'girdi_satir': metin.count('\n'),
        'girdi_bolunmustu': UK.bolunmus_mu(kok),
        'dosya_satir': {y: m.count('\n') for y, m in dosyalar.items()},
        'dosya_sha256': {y: _sha(m) for y, m in dosyalar.items()},
        'parca': len(c.birimler),
        'tasinan_parca': sum(1 for b in c.birimler if b.hedef),
        'gorunum_islevi': sum(1 for b in c.birimler if b.tur == 'rota'),
        'rota_kurali': len(UK._ROTA_DEK.findall(metin)),
        'ithal_grafi': {m: sorted(v) for m, v in graf.items()},
        'ad_degisimi': [b.parca.bas for b in c.birimler if b.hedef
                        and b.okunan & set(UK.AD_DEGISIMI)],
        'notlar': c.notlar,
        'duragan': duragan_denetim(c, dosyalar, graf),
    }
    hata = list(rapor['duragan']['hata'])
    if calistirma and not hata:
        rapor['calistirma'] = calistirma_denetimi(kok, metin, dosyalar)
        hata += rapor['calistirma']['hata']
    if hata:
        raise BolmeHatasi('\n'.join(hata))
    return dosyalar, rapor


def geri(kok: Path) -> Dict[str, str]:
    """Bölünmüş ağaçtan tek ``app.py`` (bölünmeden sonra yapılmış düzeltmeler
    dahil); bağlamaya geç kalan bir dalı birleştirmek için."""
    if not UK.bolunmus_mu(kok):
        raise BolmeHatasi('ağaç bölünmüş değil')
    dosyalar = {UK.APP_GORELI: UK.birlestir(kok)}
    ast.parse(dosyalar[UK.APP_GORELI])
    defter = lint_defteri(kok, dosyalar)
    if defter is not None:
        dosyalar[LINT_DEFTERI] = defter
    return dosyalar


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument('--kok', type=Path, default=BURASI.parents[1])
    kip = a.add_mutually_exclusive_group(required=True)
    kip.add_argument('--kuru', action='store_true', help='ölç ve denetle, yazma')
    kip.add_argument('--cikti', type=Path, help='üretilen dosyaları bu dizine yaz')
    kip.add_argument('--uygula', action='store_true', help='ağaca yaz')
    kip.add_argument('--geri', action='store_true',
                     help='uç modüllerini tek app.py\'de birleştir')
    a.add_argument('--calistirmasiz', action='store_true',
                   help='iki süreçli içe aktarma denetimini atla (yalnız --kuru/--cikti)')
    a.add_argument('--ata', action='append', default=[], metavar='ISLEV=AILE')
    a.add_argument('--rapor', type=Path, help='JSON rapor yolu')
    s = a.parse_args(argv)
    if s.uygula and s.calistirmasiz:
        a.error('--uygula çalıştırma denetimi olmadan kullanılamaz')
    kok = s.kok.resolve()
    try:
        if s.geri:
            dosyalar = geri(kok)
            yaz(kok, dosyalar)
            print(json.dumps({'yazilan': {y: _sha(m) for y, m in dosyalar.items()}},
                             indent=1))
            return 0
        ek = dict(x.split('=', 1) for x in s.ata)
        dosyalar, rapor = bol(kok, ek, calistirma=not s.calistirmasiz)
    except (BolmeHatasi, UK.UygulamaKaynagiHatasi) as h:
        print(f'BÖLÜNMEDİ, hiçbir dosya yazılmadı:\n{h}', file=sys.stderr)
        return 1
    if s.cikti:
        yaz(s.cikti.resolve(), dosyalar)
    elif s.uygula:
        yaz(kok, dosyalar)
    metin = json.dumps(rapor, ensure_ascii=False, indent=1)
    if s.rapor:
        s.rapor.write_text(metin + '\n', encoding='utf-8')
    print(metin)
    return 0


if __name__ == '__main__':
    sys.exit(main())
