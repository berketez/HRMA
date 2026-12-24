"""Kılavuzun eski sayfa bölümündeki ölçülmüş sayıları bugünkü programdan yeniler (V310/H11).

    python docs/user_guide/guverte_sayilari.py         # denetler, yazmaz
    python docs/user_guide/guverte_sayilari.py --yaz   # iki kitabı yeniler

``ornek_sayilari.py`` ile aynı araç ve aynı kural: hangi cümlede hangi değerin durduğu
``tests/support/kilavuz_guverte.py``dedir; bir cümle bulunamazsa, sahipsiz sayı kalırsa ya da
örneğin hükmü değişirse hiçbir şey yazmaz ve 1 ile çıkar. Gövdeler son kayıttan okunur; önce
``ornek_sayilari.py --yaz`` koşar. Girdi tabloları için: ``kilavuz-tr`` ve ``kilavuz-en``
kanıt dizinlerindeki ``form_dokumu.py`` ile ``tablo_yaz.py``.
"""
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KOK)]

KITAP = {'tr': 'HRMA-Kullanma-Kilavuzu-TR.tex', 'en': 'HRMA-User-Guide-EN.tex'}


def main(yaz):
    from tests.support import kilavuz_guverte as G, kilavuz_sayilari as K
    hesap = K.hesap_kur()
    d = dict(K.degerler(hesap), **G.degerler(hesap))
    yeni, sorunlu, degisen = {}, False, 0
    for dil, ad in KITAP.items():
        yol = KOK / 'docs/user_guide' / ad
        yeni[yol], fark, sorun = G.yenile(yol.read_text('utf-8'), dil, d)
        bos = G.sahipsiz(yeni[yol], dil)
        print('== %s: %d sayı değişti, %d sorun' % (ad, len(fark), len(sorun) + len(bos)))
        for x in fark:
            print('   %-12s %s → %s' % x)
        for x in list(sorun) + [('sahipsiz sayı',) + s for s in bos]:
            print('   SORUN %s: %s: %s' % x)
        sorunlu, degisen = sorunlu or bool(sorun or bos), degisen + len(fark)
    if yaz and not sorunlu:
        for yol, m in yeni.items():
            yol.write_text(m, encoding='utf-8')
        print('yazıldı: iki kitap')
    return int(sorunlu or (not yaz and degisen > 0))


if __name__ == '__main__':
    sys.exit(main('--yaz' in sys.argv[1:]))
