"""Kılavuzdaki örnek motor sayılarını bugünkü programdan yeniler (V310/G10).

    python docs/user_guide/ornek_sayilari.py              # denetler, yazmaz
    python docs/user_guide/ornek_sayilari.py --yaz        # iki kitabı yeniler
    python docs/user_guide/ornek_sayilari.py --yaz --analizsiz   # hızlı

Tek komuttur; elle düzeltme gerektirmez:

1. üç örnek proje kendi ekranında açılır, Hesapla'nın gönderdiği gövde alınır
   (``ornek_govdeleri.py``; form ya da örnek değişince kendiliğinden izler),
2. motorlar o gövdeyle çözülür,
3. akış, yapısal ve ısıl analizler analiz ekranında koşar,
4. ``tests/support/kilavuz_sayilari.py``deki kalıplarla iki dilin sayıları
   yenilenir. Hangi cümlede hangi değerin durduğu yalnız orada yazılıdır;
   sınamalar aynı tabloyu okur.

Bir cümle bulunamazsa betik hiçbir şey yazmaz, adını söyler ve 1 ile çıkar:
sayı değil cümle değişmiştir, kalıbı da değiştirilir. Tarayıcı yoksa gövdeler
ve analizler son kayıttan okunur; betik bunu yazar.
"""
import argparse
import json
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KOK), str(Path(__file__).resolve().parent)]

KITAP = {'tr': 'HRMA-Kullanma-Kilavuzu-TR.tex', 'en': 'HRMA-User-Guide-EN.tex'}


def _yaz(yol, nesne):
    yol.write_text(json.dumps(nesne, ensure_ascii=False, indent=1,
                              sort_keys=True) + '\n', encoding='utf-8')


def kos(yaz=False, analiz=True):
    import ornek_govdeleri as G
    from tests.support import kilavuz_sayilari as K
    tarayici, eski = G.tarayici_var(), json.loads(K.GOVDE.read_text('utf-8'))
    govde = G.yakala() if tarayici else eski
    print('gövdeler: %s' % (
        'kayıttan (tarayıcı yok)' if not tarayici else 'ekranla aynı'
        if govde == eski else 'ekrandan yenilendi: ' + ', '.join(
            '%s %s' % (u, sorted(k for k in set(govde[u]) | set(eski[u])
                                 if govde[u].get(k) != eski[u].get(k)))
            for u in govde if govde[u] != eski[u])))
    hesap = K.hesap_kur(govde)
    d = K.degerler(hesap)
    kayit, bayat = K.analiz(), False
    if tarayici and analiz:
        ekran = G.analizler(hesap, lambda e, a, k: print('  %s %s: %s' % (
            e, a, k['hukum'])))
        kayit = {'motor': K.motor_izi(hesap), 'ekran': ekran,
                 'degerler': K.analiz_degerleri(ekran)}
        d.update({'a.' + a: v for a, v in kayit['degerler'].items()})
    else:
        bayat = not K.ayni_motor(kayit['motor'], K.motor_izi(hesap))
        print('analizler: son kayıttan%s' % (
            '; MOTOR DEĞİŞMİŞ, analizler yeniden koşmalı' if bayat else ''))
    kayitsiz = sorted(K.adlar() - set(d))
    if kayitsiz:
        print('analiz kaydında yok, analizler koşmalı: ' + ', '.join(kayitsiz))
        return True
    metin, sorunlu, degisen = {}, bayat, 0
    for dil, ad in KITAP.items():
        yol = KOK / 'docs/user_guide' / ad
        metin[yol], fark, sorun = K.yenile(yol.read_text('utf-8'), dil, d)
        bos = [(e,) + s for e in K.SABIT for s in K.sahipsiz(metin[yol], dil, e)]
        print('== %s: %d sayı değişti, %d sorun' % (
            ad, len(fark), len(sorun) + len(bos)))
        for x in fark:
            print('   %-16s %s → %s' % x)
        for x in sorun:
            print('   SORUN %s: %s: %s' % x)
        for x in bos:
            print('   SAHİPSİZ SAYI %s: %s: %s' % x)
        sorunlu, degisen = sorunlu or bool(sorun or bos), degisen + len(fark)
    if yaz and not sorunlu:
        for yol, m in metin.items():
            yol.write_text(m, encoding='utf-8')
        _yaz(K.GOVDE, govde)
        _yaz(K.ANALIZ, kayit)
        print('yazıldı: iki kitap, gövdeler, analiz kaydı')
    return sorunlu or (not yaz and degisen > 0)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--yaz', action='store_true', help='kitapları yeniler')
    ap.add_argument('--analizsiz', action='store_true',
                    help='CFD/FEA koşmaz, son analiz kaydını okur')
    a = ap.parse_args()
    sys.exit(1 if kos(a.yaz, not a.analizsiz) else 0)
