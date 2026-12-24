#!/usr/bin/env python3
"""Paketteki ``app/`` ağacı depodaki ürün dosyalarının AYNISI mı?

    python3 packaging/paket_icerik.py --kaynak <depo kökü> --app <paket app/>

Derleme betikleri kaynakları kopyalar kopyalamaz çağırır. İki yönlü ve
fail-closed: git'te izlenen bir ürün dosyası pakette yoksa ya da boyutu farklıysa
da, izlenmeyen bir dosya pakete girdiyse de derleme durur.

NEDEN: ``rsync`` çalışma ağacını kopyalar, depoyu değil. ``.gitignore``daki dosya
``git status``ta görünmez ama pakete girer. ÖLÇÜLDÜ (24 Ara 2026, ana ağaç):
``data/`` altında 297 önbellek dosyası ve 9 yayıncı PDF'i (AIAA dâhil) duruyor;
o ağaçtan derlenen paket bunları dağıtırdı.
"""
import argparse
import pathlib
import subprocess
import sys

#: Pakete BÜTÜN olarak giren ürün dizinleri (derleme betiklerinin rsync satırları).
URUN_DIZINLERI = ('hrma', 'data', 'examples')
#: Depoda aynı yolda bulunmayan, derlemenin ``app/`` içine koyduğu dosyalar.
URETILEN = ('launcher.py', 'paket_duman.py', 'BUILD_INFO.json', 'hrma_olcum.bat', 'LICENSE')
URETILEN_DIZIN = ('licenses/', 'hrma/static/docs/kilavuz/')


def izlenen(kaynak):
    """git'in izlediği ürün dosyaları; okunamazsa hata (ölçü kurulamaz)."""
    cikti = subprocess.run(['git', '-C', str(kaynak), 'ls-files', '-z', '--', *URUN_DIZINLERI],
                           capture_output=True, check=True).stdout
    return {y for y in cikti.decode('utf-8').split('\0') if y}


def karsilastir(kaynak, app):
    """→ ``(eksik, fazla, farklı boy)``; yollar depoya göredir."""
    kaynak, app = pathlib.Path(kaynak), pathlib.Path(app)
    beklenen = izlenen(kaynak)
    paket = {p.relative_to(app).as_posix() for p in app.rglob('*')
             if p.is_file() and '__pycache__' not in p.parts}
    fazla = {y for y in paket - beklenen
             if y not in URETILEN and not y.startswith(URETILEN_DIZIN)}
    farkli = {y for y in beklenen & paket if (kaynak / y).is_file()
              and (kaynak / y).stat().st_size != (app / y).stat().st_size}
    return sorted(beklenen - paket), sorted(fazla), sorted(farkli)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--kaynak', type=pathlib.Path, required=True)
    ap.add_argument('--app', type=pathlib.Path, required=True)
    a = ap.parse_args(argv)
    try:
        sonuc = karsilastir(a.kaynak, a.app)
        n = len(izlenen(a.kaynak))
    except (OSError, subprocess.CalledProcessError) as hata:
        print(f'HATA (paket içeriği): ölçülemedi, git okunamadı: {hata}')
        return 1
    if not n:
        print('HATA (paket içeriği): depoda izlenen ürün dosyası yok')
        return 1
    if any(sonuc):
        for ad, liste in zip(('pakette YOK', 'depoda izlenmiyor ama pakette', 'boyu farklı'), sonuc):
            for y in liste[:20]:
                print(f'  {ad}: {y}')
            if len(liste) > 20:
                print(f'  … {ad}: toplam {len(liste)}')
        print('HATA (paket içeriği): paket ağacı depodaki ürün dosyalarıyla aynı değil')
        return 1
    print(f'      paket içeriği depoyla aynı: {n} ürün dosyası')
    return 0


if __name__ == '__main__':
    sys.exit(main())
