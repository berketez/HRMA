#!/usr/bin/env python3
"""``hrma/app.py`` METNİNİ okuyan testleri ortak yardımcıya çevirir.

    python tools/app_bol/goc.py --kok . --kuru      # liste + sayım, yazma
    python tools/app_bol/goc.py --kok . --uygula

Nasıl çalışır: dosyada ``app.py`` yolu, ``hrma.app``'in ``__file__``'ı ya da
``inspect.getsource(<hrma.app modülü>)`` geçiyorsa dosya "okuyucu"dur. O
dosyadaki okuma ÇAĞRILARI yardımcıya çevrilir:

    X.read_text(...)      → uygulama_kaynagi.oku(X, ...)
    X.read_bytes()        → uygulama_kaynagi.oku_bayt(X)
    open(X, ...)          → uygulama_kaynagi.ac(X, ...)
    inspect.getsource(m)  → uygulama_kaynagi.kaynak(m)
    os.walk(X)            → uygulama_kaynagi.yuru(X)
    X.rglob('*.py')       → uygulama_kaynagi.tara(X, '*.py')

Yardımcı ``hrma/app.py`` dışındaki her yolda asıl çağrının aynısını yapar;
bölünmemiş ağaçta ``app.py`` için de öyle. Bu yüzden dosya başına elle tarif
gerekmez ve göç bölünmeden ÖNCE, sonuç değiştirmeden yapılabilir. Başka
dosyayı okuduğu metinden belli olan çağrıya dokunulmaz. Çevrilmiş dosyada
yeniden koşmak değişiklik yapmaz.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import Counter
from pathlib import Path

ADI = 'uygulama_kaynagi'
ITHAL = f'from tests.support import {ADI}\n'
APP_YOLU = re.compile(r'(^|/)app\.py$')
#: Yardımcının ve bölücünün kendisi; ``app.py`` yolunu bilerek taşırlar.
HARIC = {'tests/support/uygulama_kaynagi.py', 'tests/test_v310_app_bolme.py'}
#: Kaynağı kendisi değil bir dış araç okuyan testler mekanik çevrilemez; burada
#: tek tek yazılır. "Eski" parça dosyada yoksa (ve göç daha önce
#: yapılmamışsa) betik adıyla durur.
ELLE_TARIF = {
    'tests/test_d20_altyapi_a1.py': [(
        "    return sorted((i['dosya'], i['sabit'], i['deger'], i['tur'])\n",
        "    return sorted((uygulama_kaynagi.mantiksal(i['dosya']), i['sabit'],\n"
        "                   i['deger'], i['tur'])\n")],
    'tests/test_d27_app_api_a3.py': [(
        """             '--', 'hrma/app.py'], capture_output=True, text=True)
        sayi = int((p.stdout.strip() or '0').split(':')[-1] or 0)
""",
        """             '--', 'hrma/app.py', 'hrma/uclar'], capture_output=True, text=True)
        sayi = sum(int(s.rsplit(':', 1)[-1]) for s in p.stdout.split())
""")],
}
OKUMA_KIPI = re.compile(r'^[rbtU]+$')


def _konumlar(metin: str):
    satir = metin.splitlines(keepends=True)
    bas = [0]
    for s in satir:
        bas.append(bas[-1] + len(s))

    def yer(no, bayt):
        s = satir[no - 1]
        return bas[no - 1] + (bayt if s.isascii() else
                              len(s.encode('utf-8')[:bayt].decode('utf-8')))
    return yer


def _belge_dizeleri(agac):
    return {id(n.body[0].value) for n in ast.walk(agac)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef,
                              ast.AsyncFunctionDef))
            and n.body and isinstance(n.body[0], ast.Expr)}


class Okuyucu:
    def __init__(self, metin: str):
        self.metin = metin
        self.agac = ast.parse(metin)
        self.yer = _konumlar(metin)
        self.modul_adlari = {'hrma.app'}
        self.islev_adlari = set()
        self.atama = {}
        for n in ast.walk(self.agac):
            if isinstance(n, ast.Import):
                self.modul_adlari |= {a.asname for a in n.names
                                      if a.name == 'hrma.app' and a.asname}
            elif isinstance(n, ast.ImportFrom) and n.module == 'hrma':
                self.modul_adlari |= {a.asname or 'app' for a in n.names
                                      if a.name == 'app'}
            elif isinstance(n, ast.ImportFrom) and n.module == 'hrma.app':
                self.islev_adlari |= {a.asname or a.name for a in n.names}
            elif isinstance(n, ast.Assign) and len(n.targets) == 1 \
                    and isinstance(n.targets[0], ast.Name):
                self.atama.setdefault(n.targets[0].id, []).append(n.value)
        # Parametre, döngü değişkeni, çoklu atama …: değeri metinden bilinmez.
        atanan = {id(n.targets[0]) for n in ast.walk(self.agac)
                  if isinstance(n, ast.Assign) and len(n.targets) == 1}
        self.belirsiz = {n.arg for n in ast.walk(self.agac)
                         if isinstance(n, ast.arg)} | {
            n.id for n in ast.walk(self.agac) if isinstance(n, ast.Name)
            and isinstance(n.ctx, ast.Store) and id(n) not in atanan}
        belge = _belge_dizeleri(self.agac)
        self.izler = [n for n in ast.walk(self.agac) if id(n) not in belge
                      and self._iz_mi(n)]

    def parca(self, n) -> str:
        return ast.get_source_segment(self.metin, n) or ''

    def _iz_mi(self, n) -> bool:
        if isinstance(n, ast.Constant):
            return isinstance(n.value, str) and bool(APP_YOLU.search(n.value))
        if isinstance(n, ast.Attribute) and n.attr == '__file__':
            return self.parca(n.value) in self.modul_adlari
        if isinstance(n, ast.Call) and n.args and self._ad(n.func) in (
                'getsource', 'getsourcelines', 'getsourcefile', 'getfile'):
            a = n.args[0]
            return (self.parca(a) in self.modul_adlari
                    or 'hrma.app' in self.metin and isinstance(a, ast.Name)
                    and a.id not in self.islev_adlari and a.id not in self.atama)
        return False

    @staticmethod
    def _ad(f):
        return getattr(f, 'attr', getattr(f, 'id', None))

    def _baska_dosya(self, n, derinlik=0) -> bool:
        """İfadenin ``app.py`` OLMADIĞI metinden kesin mi?"""
        dizeler = [x.value for x in ast.walk(n) if isinstance(x, ast.Constant)
                   and isinstance(x.value, str) and '.' in x.value]
        uzantili = [d for d in dizeler if re.search(r'[^./]\.[A-Za-z0-9]{1,6}$', d)]
        if uzantili:
            return not any(APP_YOLU.search(d) for d in uzantili)
        if isinstance(n, ast.Name) and derinlik < 3 and n.id in self.atama \
                and n.id not in self.belirsiz:
            return all(self._baska_dosya(v, derinlik + 1) for v in self.atama[n.id])
        return False

    def duzeltmeler(self):
        """[(bas, son, yeni metin)] ve türlere göre sayım."""
        cikan, sayim, elle = [], Counter(), []
        m = self.metin
        for n in ast.walk(self.agac):
            if not isinstance(n, ast.Call):
                continue
            f, ad = n.func, self._ad(n.func)
            bas = self.yer(n.lineno, n.col_offset)
            f0, f1 = self.yer(f.lineno, f.col_offset), self.yer(f.end_lineno, f.end_col_offset)
            sahip = self.parca(f.value) if isinstance(f, ast.Attribute) else ''
            if sahip == ADI:
                continue
            if isinstance(f, ast.Attribute) and (
                    ad in ('read_text', 'read_bytes')
                    or ad in ('rglob', 'glob') and sahip != 'glob' and n.args
                    and not (isinstance(n.args[0], ast.Constant) and not str(
                        n.args[0].value).endswith(('.py', '*')))):
                if ad.startswith('read') and self._baska_dosya(f.value):
                    continue
                if ad == 'read_bytes' and (n.args or n.keywords):
                    elle.append((n.lineno, self.parca(n)))
                    continue
                nokta = m.rindex('.', f0, f1)
                ac = m.index('(', f1)
                hedef = {'read_text': 'oku', 'read_bytes': 'oku_bayt'}.get(ad, 'tara')
                cikan.append((bas, bas, f'{ADI}.{hedef}('))
                cikan.append((nokta, ac + 1, ', ' if n.args or n.keywords else ''))
                if ad == 'glob':
                    son = self.yer(n.end_lineno, n.end_col_offset) - 1
                    cikan.append((son, son, ', alt_dizinler=False'))
                sayim[ad] += 1
            elif (isinstance(f, ast.Name) and ad == 'open'
                  or isinstance(f, ast.Attribute) and ad == 'open' and sahip == 'io'):
                kip = next((k.value for k in n.keywords if k.arg == 'mode'),
                           n.args[1] if len(n.args) > 1 else None)
                if kip is not None and not (isinstance(kip, ast.Constant)
                                            and OKUMA_KIPI.match(str(kip.value))):
                    continue
                if n.args and not self._baska_dosya(n.args[0]):
                    cikan.append((f0, f1, f'{ADI}.ac'))
                    sayim['open'] += 1
            elif ad == 'walk' and re.fullmatch(r'_*os', sahip):
                cikan.append((f0, f1, f'{ADI}.yuru'))
                sayim['os.walk'] += 1
            elif ad == 'getsource' and n.args and isinstance(n.args[0], (ast.Name, ast.Attribute)) \
                    and (self.parca(n.args[0]) in self.modul_adlari
                         or isinstance(n.args[0], ast.Name)
                         and n.args[0].id not in self.islev_adlari):
                cikan.append((f0, f1, f'{ADI}.kaynak'))
                sayim['getsource'] += 1
            elif ad in ('getsourcelines', 'getlines', 'getline') and any(
                    i in ast.walk(n) for i in self.izler):
                elle.append((n.lineno, self.parca(n)))
            elif ad in ('run', 'check_output', 'Popen') and re.search(
                    r"""['"](git|grep|rg)['"]""", self.parca(n)) and 'grep' in self.parca(n):
                elle.append((n.lineno, ' '.join(self.parca(n).split())[:120]))
        return cikan, sayim, elle


def _ithal_yeri(o: Okuyucu, ilk_yer: int) -> int:
    """Yardımcı ithalinin gireceği karakter konumu: ilk kullanımdan önceki
    son üst düzey ithalin ardı; yoksa belge dizesinin ardı."""
    yer = 0
    for i, n in enumerate(o.agac.body):
        if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            break
        son = o.yer(n.end_lineno, n.end_col_offset)
        if son > ilk_yer:
            break
        if isinstance(n, (ast.Import, ast.ImportFrom)) or (
                i == 0 and isinstance(n, ast.Expr)):
            j = o.metin.find('\n', son)
            yer = len(o.metin) if j < 0 else j + 1
    return yer


def cevir(metin: str):
    """(yeni metin, bilgi) — dosya okuyucu değilse (metin, None)."""
    if not re.search(r'app\.py|hrma\.app|import app\b', metin):
        return metin, None
    o = Okuyucu(metin)
    if not o.izler:
        return metin, None
    duz, sayim, elle = o.duzeltmeler()
    bilgi = {'iz': len(o.izler), 'cevrilen': dict(sayim), 'elle_bakilacak': elle}
    if not duz:
        return metin, bilgi
    if ITHAL not in metin:
        yer = _ithal_yeri(o, min(b for b, _, _ in duz))
        duz.append((yer, yer, ITHAL))
    for b, s, y in sorted(duz, key=lambda t: (t[0], t[1]), reverse=True):
        metin = metin[:b] + y + metin[s:]
    ast.parse(metin)
    return metin, bilgi


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument('--kok', type=Path, default=Path(__file__).resolve().parents[2])
    kip = a.add_mutually_exclusive_group(required=True)
    kip.add_argument('--kuru', action='store_true')
    kip.add_argument('--uygula', action='store_true')
    a.add_argument('--rapor', type=Path)
    s = a.parse_args(argv)
    rapor, yeni = {}, {}
    for y in sorted((s.kok / 'tests').rglob('*.py')):
        gor = y.relative_to(s.kok).as_posix()
        if gor in HARIC:
            continue
        eski = y.read_text(encoding='utf-8')
        try:
            m, bilgi = cevir(eski)
            for once, sonra in ELLE_TARIF.get(gor, ()):
                if once in m:
                    m = m.replace(once, sonra)
                elif sonra not in m:
                    raise ValueError(f'elle tarif bayat: {once.strip()[:60]!r}')
        except (SyntaxError, ValueError) as h:
            print(f'ÇEVRİLMEDİ, hiçbir dosya yazılmadı: {gor}: {h}', file=sys.stderr)
            return 1
        if bilgi:
            rapor[gor] = bilgi | {'degisti': m != eski}
            if m != eski:
                yeni[y] = m
    if s.uygula:
        for y, m in yeni.items():
            y.write_text(m, encoding='utf-8')
    toplam = Counter()
    for b in rapor.values():
        toplam.update(b['cevrilen'])
    ozet = {'okuyucu_dosya': len(rapor), 'degisen_dosya': len(yeni),
            'cevrilen_cagri': dict(toplam),
            'yalniz_iz': sorted(k for k, b in rapor.items() if not b['degisti']),
            'elle_bakilacak': {k: b['elle_bakilacak'] for k, b in rapor.items()
                               if b['elle_bakilacak']}}
    if s.rapor:
        s.rapor.write_text(json.dumps({'ozet': ozet, 'dosyalar': rapor},
                                      ensure_ascii=False, indent=1) + '\n',
                           encoding='utf-8')
    print(json.dumps(ozet, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
