#!/usr/bin/env python3
"""``tools/kapanis.sh``in küçük adımları.

    python tools/kapanis_yardimci.py on       # ön denetim: araç, çekirdek, belge
    python tools/kapanis_yardimci.py isaret   # sözlüklerden kulvar işaretleri
    python tools/kapanis_yardimci.py govde    # hasattaki gövdeler tüketicilerine
    python tools/kapanis_yardimci.py degisen  # zincirin değiştirdiği dosyalar
"""
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))

SOZLUKLER = (
    'hrma/static/js/i18n_common.js', 'hrma/static/js/i18n_pages.js',
    'hrma/static/js/i18n_charts.js', 'hrma/static/js/i18n_report.js',
    'hrma/static/ui/i18n/i18n_ui.js', 'hrma/static/ui/i18n/i18n_ui_analiz.js')
#: Birleşmede satır çakışmasın diye konan boş yorum satırları.
ISARET = re.compile(r'(?m)^[ \t]*/\* kulvar [A-Z]+\d+ \*/[ \t]*\n')

#: Zincirin okuduğu ya da yazdığı belgeler. ``docs/`` seyrek çıkarılmış ağaçta
#: eksik olabilir; ön denetim yolu ve açma komutunu yazar.
BELGELER = (
    'docs/user_guide', 'docs/kapsam', 'docs/VALIDATION_STATUS.md',
    'docs/scofield/raw/OH/D31/fix34/a/post_uclari.json',
    'docs/scofield/raw/OH/V310/kirmizi-kapi/betik/post_uc_tazele.py',
    'docs/scofield/raw/OH/V310/belge-sayi/once_sonra.py',
    'docs/scofield/raw/OH/V310/bit-surum-notu/betik/tablolari_yenile.py',
    'docs/scofield/raw/OH/V310/kilavuz-tr', 'docs/scofield/raw/OH/V310/kilavuz-en')


def isaret(kok=KOK):
    toplam = 0
    for f in SOZLUKLER:
        y = Path(kok) / f
        m, n = ISARET.subn('', y.read_text(encoding='utf-8'))
        if n:
            y.write_text(m, encoding='utf-8')
        toplam += n
    print('%d kulvar işareti silindi' % toplam)
    return 0


def govde(kok=KOK):
    """Örneklerin hesap gövdesi tek yerdedir (hasat); kopyaları yenilenir."""
    ad = {}
    yol = Path(kok) / 'tests/support/kabul_sayfa_yukleri.py'
    exec(compile(yol.read_text(encoding='utf-8'), str(yol), 'exec'), ad)
    yukler = ad['SAYFA_YUKLERI']
    olcum = Path(kok) / 'hrma/olcum/govdeler.json'
    for tur, g in yukler.items():
        y = Path(kok) / ('tests/ui/veri/govde_%s.json' % tur)
        _json_yaz(y, g)
    _json_yaz(olcum, yukler)
    print('%d gövde: tests/ui/veri/govde_*.json, hrma/olcum/govdeler.json'
          % len(yukler))
    return 0


def _json_yaz(yol, nesne):
    """Dosyanın bugünkü girintisi ve sonundaki satır korunur (fark küçük kalır)."""
    eski = yol.read_text(encoding='utf-8')
    if json.loads(eski) == nesne:
        return
    m = re.match(r'[{\[]\n( +)', eski)
    metin = json.dumps(
        nesne, ensure_ascii='\\u' in eski, indent=len(m.group(1)) if m else None,
        separators=None if m or '": ' in eski else (',', ':'))
    yol.write_text(metin + ('\n' if eski.endswith('\n') else ''),
                   encoding='utf-8')


def on():
    sorun = []
    for d in BELGELER:
        if not (KOK / d).exists():
            sorun.append('%s yok; seyrek ağaçta: git -C %s sparse-checkout add %s'
                         % (d, KOK, d if d.count('.') == 0 else os.path.dirname(d)))
    for arac in ('xelatex', 'git'):
        if not shutil.which(arac):
            sorun.append(arac + ' bulunamadı')
    for modul in ('playwright', 'numpy', 'PIL', 'CoolProp', 'cantera',
                  'rocketcea', 'build123d', 'gmsh'):
        r = subprocess.run([sys.executable, '-c',
                            'import importlib.util as u, sys; '
                            'sys.exit(u.find_spec(%r) is None)' % modul])
        if r.returncode:
            sorun.append('Python modülü yok: ' + modul)
    if not sorun:
        sys.path.insert(0, str(KOK / 'docs/user_guide'))
        from ornek_govdeleri import tarayici_var
        if not tarayici_var():
            sorun.append('Chrome for Testing yok (HRMA_TEST_CHROME ile yol verilir)')
        from hrma import cfd_native
        try:
            print('C++ çekirdeği:', cfd_native.load('cfd').__file__)
        except cfd_native.NotAvailable as exc:
            sorun.append('C++ çekirdeği yüklenmiyor (%s: %s); KAPANIS_NATIVE ile '
                         'dizinini verin' % (exc.code, exc.reason_tr))
    for s in sorun:
        print('ÖN DENETİM:', s)
    if sorun:
        return 1
    # Zinciri durdurmaz, ama yirmi dakika sonra öğrenmek yerine şimdi söyler.
    import hrma
    print('sürüm: %s (sürüm adı zincirden ÖNCE yazılır; örneklere, kılavuza ve '
          'README tablosuna bu ad girer)' % hrma.__version__)
    sys.path.insert(0, str(KOK / 'docs/scofield/raw/OH/V310/belge-sayi'))
    import once_sonra
    eksik = once_sonra.kapsam_eksigi(KOK)
    if eksik:
        print('UYARI: sürüm notunun KAPSAM tablosunda olmayan SAYI adımı var; '
              '"sürüm notu" adımı bunlar yazılana kadar durur:')
        for x in eksik:
            print('  ', x)
    return 0


def _bildirilen():
    metin = (KOK / 'tools/kapanis.sh').read_text(encoding='utf-8')
    kalip = []
    for s in re.search(r"ADIMLAR='(.*?)'", metin, re.S).group(1).splitlines():
        kalip += s.split('|')[3].split()
    return kalip


def degisen():
    """``git status``: zincirin bildirdiği ve bildirmediği değişen dosyalar."""
    s = subprocess.run(['git', '-c', 'core.quotePath=false', 'status',
                        '--porcelain', '--untracked-files=normal'], cwd=KOK,
                       capture_output=True, text=True, check=True).stdout
    dosya = [x[3:].strip('"') for x in s.splitlines()]
    kalip = _bildirilen()
    disi = [d for d in dosya if not any(
        d.startswith(k) if k.endswith('/') else fnmatch.fnmatch(d, k)
        for k in kalip)]
    print('değişen dosya: %d; zincirin listesinde olmayan: %d' % (
        len(dosya), len(disi)))
    for d in disi:
        print('  ?', d)
    return 0


if __name__ == '__main__':
    KIP = {'on': on, 'isaret': isaret, 'govde': govde, 'degisen': degisen}
    if len(sys.argv) != 2 or sys.argv[1] not in KIP:
        raise SystemExit(__doc__)
    sys.exit(KIP[sys.argv[1]]())
