#!/usr/bin/env python3
"""Kılavuzda tırnakla yazılmış ekran adlarını ``\\ui{}`` yapar (kapanış zinciri).

3.1.0'ın yeni paragrafları bu adları tırnakla (``Ad'') yazdı, çünkü sözlük
anahtarları o dalda henüz yoktu. Dallar birleşince::

    python tools/ui_adlari.py          # denetler, yazmaz
    python tools/ui_adlari.py --yaz    # iki kitabı yeniler

Adı iki dilin sözlüğünde de bulunanı ``\\ui{}`` yapar; zaten ``\\ui{}`` olanı
olduğu gibi bırakır (ikinci koşu hiçbir şeyi değiştirmez). Sözlükte ya da
metinde bulunamayanı adıyla söyler, hiçbir şey yazmaz ve 1 ile çıkar: ekrandaki
ad değişmiştir, metin ekrandaki adla düzeltilir.
"""
import re
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))

KITAP = ('HRMA-Kullanma-Kilavuzu-TR.tex', 'HRMA-User-Guide-EN.tex')
AD = (
    ('Gövde kütlesi', 'Airframe mass'),
    ('yalnız motor, gövde yok', 'engine only, no airframe'),
    ('Motora uygula', 'Apply to the motor'),
    ('Yakıt şekli', 'Fuel grain shape'),
    ('Elektrikli Pompa Çevrimi', 'Electric Pump Cycle'),
    ('Yayımlanmış değerlerle doldur', 'Fill with published values'),
    ('Açık Genleştirici Çevrim', 'Expander Bleed Cycle'),
    ('Türbin Düzeni', 'Turbine Arrangement'),
    ('Ceketten Geçen Yakıt', 'Fuel Through the Cooling Jacket'),
    ('Türbin Giriş Sıcaklığı', 'Turbine Inlet Temperature'),
    ('Oda Sayısı', 'Number of Chambers'),
    ('Arka birleşim', 'Aft joint'),
)


def cevir(metin, ad):
    """``(yeni metin, çevrilen, zaten \\ui olan)``; ad iki satıra bölünebilir."""
    ic = r'\s+'.join(re.escape(k) for k in ad.split())
    var = len(re.findall(r'\\ui\{%s\}' % ic, metin))
    metin, n = re.subn("``(%s)''" % ic, lambda m: '\\ui{%s}' % m.group(1), metin)
    return metin, n, var


def calistir(yollar, sozlukte, yaz=False):
    """``sozlukte(ad) -> bool``. Dönüş: ``(çevrilen sayısı, sorunlar)``."""
    metin = [y.read_text(encoding='utf-8') for y in yollar]
    cevrilen, sorun = 0, []
    for cift in AD:
        for i, ad in enumerate(cift):
            if not sozlukte(ad):
                sorun.append('sözlükte yok: ' + ad)
                continue
            metin[i], n, var = cevir(metin[i], ad)
            cevrilen += n
            if not n + var:
                sorun.append('%s içinde yok: %s' % (yollar[i].name, ad))
    if yaz and not sorun:
        for y, m in zip(yollar, metin):
            y.write_text(m, encoding='utf-8')
    return cevrilen, sorun


def main(argv):
    from tests import test_v310_kilavuz_tr as TR
    sozluk = TR._ekran_sozlugu()
    n, sorun = calistir([TR.KILAVUZ / k for k in KITAP],
                        lambda ad: TR._ekranda(ad, sozluk), '--yaz' in argv)
    print('%d ad \\ui{} %s, %d sorun' % (
        n, 'yapıldı' if '--yaz' in argv and not sorun else 'yapılacak', len(sorun)))
    for s in sorun:
        print('  SORUN', s)
    return 1 if sorun else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
