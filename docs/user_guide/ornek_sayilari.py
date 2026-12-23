"""Kılavuzdaki örnek motor sayılarını bugünkü hesaptan yeniler (V310/E10).

    python docs/user_guide/ornek_sayilari.py            # denetler, yazmaz
    python docs/user_guide/ornek_sayilari.py --yaz      # iki dili de yeniler

Hangi cümlede hangi sayının durduğu tek yerde yazılıdır: kılavuz sınamalarının
``gecer(bölüm, 'metin %s~s' % değer)`` satırları (``tests/test_v310_kilavuz_tr.py``
ve ``_en.py``). Bu betik o sınamaları koşar; metinde bulunmayan parçayı,
sayıların yerine joker koyarak arar ve yalnız sayıları değiştirir. Aynı sayının
örnek bölümlerindeki öbür geçişleri (aynı birimle) de yenilenir. Sınamanın
bağıntı sağlaması tutmazsa ya da cümle bulunamazsa betik hiçbir şey yazmaz,
adını söyler ve 1 ile çıkar: sayı değil cümle değişmiştir, elle bakılır.
"""
import argparse
import inspect
import math
import re
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
SAYI = re.compile(r'\d+(?:(?:\\,|\{,\}|\{\.\}|[.,])\d+)*')
ORNEK_BOLUMLERI = ('sec:ilk15', 'sec:uyg-hibrit', 'sec:uyg-kati', 'sec:uyg-sivi')


def _deger(t):
    """Kılavuz yazımındaki sayının değeri (iki dil)."""
    t = t.replace('\\,', '').replace('{,}', ',').replace('{.}', '.')
    return float(t.replace(',', '.'))


def _kalip(parca):
    """Parçanın, sayıları joker ve boşlukları esnek düzenli ifadesi."""
    duz = lambda s: r'\s+'.join(re.escape(q) for q in re.split(r'\s+', s))  # noqa: E731
    p, son = '', 0
    for m in SAYI.finditer(parca):
        p += duz(parca[son:m.start()]) + '(' + SAYI.pattern + ')'
        son = m.end()
    return re.compile(p + duz(parca[son:]))


class Yenileyici:
    """Bir dilin sınama modülünde ``gecer``in yerine geçer."""

    def __init__(self, modul, yol):
        self.m, self.yol, self.degisen, self.sorun = modul, yol, [], []
        self.ilk = modul.METIN
        modul.gecer = self

    def __call__(self, etiket, *parcalar):
        for p in parcalar:
            self._parca(etiket, p)

    def _yaz(self, eski, yeni):
        """``METIN``i değiştirir; Türkçe modülün metnini İngilizce kullanmaz."""
        assert self.m.METIN.count(eski) == 1
        self.m.METIN = self.m.METIN.replace(eski, yeni)

    def _parca(self, etiket, p):
        bolum = self.m.bolum(etiket)
        if ' '.join(p.split()) in ' '.join(bolum.split()):
            return
        yeni = [m.group(0) for m in SAYI.finditer(p)]
        aday = list(_kalip(p).finditer(bolum))
        # aynı kalıba uyan birden çok cümle varsa sayıca en yakın olanı
        uzak = lambda m: sum(abs(math.log(                       # noqa: E731
            (_deger(a) or 1e-9) / (_deger(b) or 1e-9)))
            for a, b in zip(m.groups(), yeni))
        aday.sort(key=uzak)
        if not aday or (len(aday) > 1
                        and uzak(aday[1]) - uzak(aday[0]) < 1e-6):
            self.sorun.append('%s: cümle bulunamadı (%d aday): %s' % (
                etiket, len(aday), p[:160]))
            return
        m, son, metin = aday[0], bolum, ''
        i = 0
        for k, y in enumerate(yeni, 1):
            metin += son[i:m.start(k)] + y
            i = m.end(k)
        self._yaz(bolum, metin + son[i:])
        for e, y in zip(m.groups(), yeni):
            if e != y:
                self.degisen.append((etiket, e, y))
                self._es_gecisler(e, y)

    def _es_gecisler(self, eski, yeni):
        """Aynı sayının örnek bölümlerindeki öbür geçişleri. İki basamaklı
        sayılar başka bir büyüklük olabilir; en az üç rakam aranır."""
        if len(re.sub(r'\D', '', eski)) < 3 or '.' not in eski and \
                ',' not in eski:
            return
        for e in ORNEK_BOLUMLERI:
            b = self.m.bolum(e)
            for bicim in (lambda s: s, lambda s: s.replace(',', '{,}')
                          .replace('\\{,}', '\\,'),
                          lambda s: s.replace('.', '{.}')):
                a, y = bicim(eski), bicim(yeni)
                k = re.compile(r'(?<![\d,.}])' + re.escape(a)
                               + r'(?![\d]|[,.]\d|\{[,.]\})')
                n = k.sub(lambda _: y, b)
                if n != b:
                    self._yaz(b, n)
                    b = n


def _vakalar(f):
    """Sınamanın parametre kümeleri (``pytest.mark.parametrize``)."""
    kume = [{}]
    for m in getattr(f, 'pytestmark', []):
        if m.name == 'parametrize':
            adlar = [a.strip() for a in m.args[0].split(',')]
            kume = [dict(k, **dict(zip(adlar, v if len(adlar) > 1 else [v])))
                    for k in kume for v in m.args[1]]
    return kume


def kos(yaz=False):
    sys.path.insert(0, str(KOK))
    from tests import test_v310_kilavuz_tr as TR
    from tests import test_v310_kilavuz_en as EN
    hesap = TR.hesap_kur()
    ortak = {'hesap': hesap, 'hibrit': hesap('/calculate')['motor'],
             'kati': hesap('/calculate_solid'),
             'sivi': hesap('/calculate_liquid')}
    toplam = []
    for m, ad in ((TR, 'HRMA-Kullanma-Kilavuzu-TR.tex'),
                  (EN, 'HRMA-User-Guide-EN.tex')):
        y = Yenileyici(m, KOK / 'docs/user_guide' / ad)
        toplam.append(y)
        for f in [v for k, v in vars(m).items() if k.startswith('test_')
                  and inspect.isfunction(v)
                  and v.__module__ == m.__name__]:
            if 'gecer(' not in inspect.getsource(f):
                continue
            for k in _vakalar(f):
                arg = {a: ortak[a] if a in ortak else k[a]
                       for a in inspect.signature(f).parameters}
                try:
                    f(**arg)
                except AssertionError as e:
                    y.sorun.append('%s: sağlama tutmadı: %s' % (
                        f.__name__, str(e).splitlines()[0][:160] if str(e)
                        else 'satır %d' % e.__traceback__.tb_next.tb_lineno))
    for y in toplam:
        print('== %s: %d sayı değişti, %d sorun' % (
            y.yol.name, len(y.degisen), len(y.sorun)))
        for e, a, b in y.degisen:
            print('   %-16s %s → %s' % (e, a, b))
        for s in y.sorun:
            print('   SORUN', s)
    sorunlu = any(y.sorun for y in toplam)
    if yaz and not sorunlu:
        for y in toplam:
            if y.m.METIN != y.ilk:
                y.yol.write_text(y.m.METIN, encoding='utf-8')
                print('yazıldı:', y.yol)
    return sorunlu or (not yaz and any(y.degisen for y in toplam))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--yaz', action='store_true')
    sys.exit(1 if kos(ap.parse_args().yaz) else 0)
