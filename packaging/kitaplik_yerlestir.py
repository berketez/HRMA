#!/usr/bin/env python3
"""Pakete ``pip --target`` ile DOĞRU girmeyen yerel kitaplıklar ve denetimi.

    python3 packaging/kitaplik_yerlestir.py gmsh --platform macos --libs <libs>
    python3 packaging/kitaplik_yerlestir.py gfortran --libs <libs>          # macOS
    python3 packaging/kitaplik_yerlestir.py denetle --kok <HRMA.app/Contents>
    python3 packaging/kitaplik_yerlestir.py denetle-windows --kok <win/payload>

NEDEN (24 Ara 2026, 3.1.0 paket hazırlığı)
------------------------------------------
gmsh: 3B gerilmenin CAD parçalarından kurulan ağı gmsh ister (``hrma/fea3d/
mesh_gmsh.py``). Paylaşılan kitaplığı tekerleğin ``.data/data/lib`` dizinindedir
ve ``pip install --target`` o dizini SESSİZCE atlar (``lib/`` saf Python
kökünün üst dizini sayılır): ``import gmsh`` geçer, ilk çağrı düşerdi. Bu yüzden
tekerlek doğrudan açılır, yalnız ``gmsh.py`` + kitaplık + lisans alınır
(örnekler, başlıklar ve komut satırı programı pakete girmez). Sağlama pinlidir.

gfortran: RocketCEA'nın macOS eklentisi bu makinede derlenir ve
``/opt/homebrew/opt/gcc/.../libgfortran.5.dylib`` yolunu taşır. ÖLÇÜLDÜ
(yayımlanan 3.0.7): Homebrew'u olmayan Mac'te ``from rocketcea.cea_obj import
CEA_Obj`` "Library not loaded" ile düşer. Aynı ABI'li libgfortran numpy
tekerleğinde zaten pakettedir (macOS 11 için derlenmiş); eklentinin yanına
kopyalanır ve bağlantı ``@loader_path``e çevrilir.

denetle: paketteki HER yerel ikilinin bağımlılıkları ya sistemdedir
(``/usr/lib``, ``/System``) ya da paketin içindedir (``@…``); uygulamanın açılış
ikilisi Info.plist'in beyan ettiği macOS'tan yenisini istemez. Tutmazsa çıkış 1.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import pathlib
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

GMSH_SURUM = '4.15.1'
LISANS_DIZINI = pathlib.Path(__file__).resolve().parent / 'licenses'
#: PyPI'nin yayımladığı sha256 (https://pypi.org/pypi/gmsh/4.15.1/json, 24 Ara 2026).
GMSH_SAGLAMA = {
    'macos': 'd9b0d3923730a0b50ecf73e3429d24731362ed76227f80019d8e9420d5851f09',
    'windows': 'be3a8c9e4e8203438e4e352fe3e5083ba82584ee7b4a09c8f368887a93b5fff1',
}
PIP_ETIKET = {'macos': 'macosx_12_0_arm64', 'windows': 'win_amd64'}
#: gmsh.py'nin platforma göre aradığı kitaplık adı (kendi kaynağından okunur).
_KITAPLIK_ADI = {'macos': re.compile(r'"(libgmsh\.[\d.]+\.dylib)"'),
                 'windows': re.compile(r'"(gmsh-[\d.]+\.dll)"')}
GFORTRAN_AILESI = ('libgfortran.5.dylib', 'libquadmath.0.dylib', 'libgcc_s.1.1.dylib')


class YerlestirmeHatasi(Exception):
    pass


def _kayda_ekle(dist, dosyalar):
    """Yerleştirilen dosyaları dağıtımın RECORD'una yazar (SBOM sahibini oradan okur)."""
    kayit = dist / 'RECORD'
    satirlar = kayit.read_text(encoding='utf-8').splitlines() if kayit.is_file() else []
    yeni = {}
    for d in dosyalar:
        ozet = base64.urlsafe_b64encode(hashlib.sha256(d.read_bytes()).digest())
        yol = d.relative_to(dist.parent).as_posix()
        yeni[yol] = f"{yol},sha256={ozet.rstrip(b'=').decode()},{d.stat().st_size}"
    kalan = [s for s in satirlar if s.split(',', 1)[0] not in yeni]
    kayit.write_text('\n'.join([*kalan, *yeni.values()]) + '\n', encoding='utf-8')


# --- gmsh -----------------------------------------------------------------------

def gmsh_indir(platform, hedef):
    subprocess.run(
        [sys.executable, '-m', 'pip', 'download', '--no-deps', '--only-binary=:all:',
         '--platform', PIP_ETIKET[platform], '--python-version', '3.12',
         '--dest', str(hedef), f'gmsh=={GMSH_SURUM}'], check=True)
    bulunan = sorted(pathlib.Path(hedef).glob('gmsh-*.whl'))
    if len(bulunan) != 1:
        raise YerlestirmeHatasi(f'gmsh tekerleği tek değil: {[b.name for b in bulunan]}')
    return bulunan[0]


def _tek(uyeler, kosul, ne):
    bulunan = [u for u in uyeler if kosul(u)]
    if len(bulunan) != 1:
        raise YerlestirmeHatasi(f'tekerlekte {ne} tek değil: {bulunan}')
    return bulunan[0]


def gmsh_yerlestir(tekerlek, platform, libs, saglama=None):
    """Tekerleği ``libs`` altına açar; yerleştirilen kitaplığın yolunu döndürür."""
    tekerlek, libs = pathlib.Path(tekerlek), pathlib.Path(libs)
    if not libs.is_dir():
        raise YerlestirmeHatasi(f'libs dizini yok: {libs}')
    beklenen = GMSH_SAGLAMA[platform] if saglama is None else saglama
    ozet = hashlib.sha256(tekerlek.read_bytes()).hexdigest()
    if ozet != beklenen:
        raise YerlestirmeHatasi(f'gmsh tekerleğinin sağlaması tutmuyor: {ozet} '
                                f'(beklenen {beklenen})')
    with zipfile.ZipFile(tekerlek) as z:
        uyeler = [u for u in z.namelist() if not u.endswith('/')]
        ad = lambda u: u.rsplit('/', 1)[-1]                       # noqa: E731
        modul = _tek(uyeler, lambda u: ad(u) == 'gmsh.py', 'gmsh.py')
        kaynak = z.read(modul).decode('utf-8')
        istenen = _KITAPLIK_ADI[platform].findall(kaynak)
        if len(istenen) != 1:
            raise YerlestirmeHatasi(f'gmsh.py kitaplık adı okunamadı: {istenen}')
        kitaplik = _tek(uyeler, lambda u: ad(u) == istenen[0], istenen[0])
        meta = _tek(uyeler, lambda u: re.fullmatch(r'gmsh-[^/]+\.dist-info/METADATA', u),
                    'METADATA')
        dist = libs / meta.split('/')[0]
        (dist / 'licenses').mkdir(parents=True, exist_ok=True)
        (libs / 'lib').mkdir(exist_ok=True)
        hedefler = {modul: libs / 'gmsh.py', kitaplik: libs / 'lib' / istenen[0],
                    meta: dist / 'METADATA'}
        for uye, hedef in hedefler.items():
            hedef.write_bytes(z.read(uye))
    # Lisans metni tekerleğin share/ dizinindedir; depodaki kopyası (4.15.1) konur.
    for ad_ in ('LICENSE', 'CREDITS'):
        shutil.copyfile(LISANS_DIZINI / f'gmsh-{ad_}.txt', dist / 'licenses' / f'{ad_}.txt')
    (dist / 'RECORD').unlink(missing_ok=True)
    _kayda_ekle(dist, [*hedefler.values(), *sorted((dist / 'licenses').iterdir())])
    hedefler[kitaplik].chmod(0o755)
    return hedefler[kitaplik]


# --- RocketCEA'nın Fortran çalışma zamanı ----------------------------------------

def gfortran_yerlestir(libs):
    """RocketCEA eklentisini paketin içindeki libgfortran'a bağlar (macOS)."""
    libs = pathlib.Path(libs)
    eklentiler = sorted((libs / 'rocketcea').glob('py_cea*.so'))
    if len(eklentiler) != 1:
        raise YerlestirmeHatasi(f'rocketcea eklentisi tek değil: {eklentiler}')
    so = eklentiler[0]
    kaynak = libs / 'numpy' / '.dylibs'
    hedef = so.parent / '.dylibs'
    degisen = []
    for bagimlilik in dis_bagimliliklar(so):
        ad = bagimlilik.rsplit('/', 1)[-1]
        if ad not in GFORTRAN_AILESI:
            raise YerlestirmeHatasi(f'{so.name}: tanınmayan dış bağımlılık {bagimlilik}')
        hedef.mkdir(exist_ok=True)
        for aile in GFORTRAN_AILESI:           # libgfortran ötekileri @loader_path ile ister
            if not (kaynak / aile).is_file():
                raise YerlestirmeHatasi(f'numpy tekerleğinde {aile} yok ({kaynak})')
            shutil.copy2(kaynak / aile, hedef / aile)
        subprocess.run(['install_name_tool', '-change', bagimlilik,
                        f'@loader_path/.dylibs/{ad}', str(so)], check=True)
        degisen.append(ad)
    if degisen:                                # değişen ikilinin imzası yenilenir (arm64)
        subprocess.run(['codesign', '--force', '-s', '-', str(so)], check=True,
                       capture_output=True)
        for dist in libs.glob('rocketcea-*.dist-info'):
            _kayda_ekle(dist, [so, *sorted(hedef.iterdir())])
    return degisen


# --- denetim --------------------------------------------------------------------

_DYLIB_KOMUTLARI = (0xc, 0x80000018, 0x8000001f, 0x80000023)   # LOAD, WEAK, REEXPORT, UPWARD
_ARM64 = 0x0100000c


def _arm64_basligi(yol):
    """arm64 Mach-O'nun yükleme komutları ``[(komut, veri), …]``; Mach-O değilse None."""
    with open(yol, 'rb') as f:
        bas = f.read(4096)
        if len(bas) < 32:
            return None
        if bas[:4] == b'\xca\xfe\xba\xbe':                        # evrensel ikili
            n = struct.unpack('>I', bas[4:8])[0]
            if n > 16:
                return None                                       # Java sınıfı da aynı imza
            dilim = {struct.unpack('>I', bas[8 + 20*i:12 + 20*i])[0]:
                     struct.unpack('>I', bas[16 + 20*i:20 + 20*i])[0] for i in range(n)}
            if _ARM64 not in dilim:
                return []
            f.seek(dilim[_ARM64])
            bas = f.read(32)
            konum = dilim[_ARM64]
        else:
            konum = 0
        if bas[:4] != b'\xcf\xfa\xed\xfe':
            return None
        adet, boy = struct.unpack('<II', bas[16:24])
        f.seek(konum + 32)
        govde = f.read(boy)
    komutlar, o = [], 0
    for _ in range(adet):
        komut, uzunluk = struct.unpack('<II', govde[o:o + 8])
        komutlar.append((komut, govde[o:o + uzunluk]))
        o += uzunluk
    return komutlar


def dis_bagimliliklar(yol):
    """Paketin dışına (sistem dizinleri hariç) mutlak yolla bağlanan kitaplıklar."""
    dis = []
    for komut, veri in _arm64_basligi(yol) or ():
        if komut in _DYLIB_KOMUTLARI:
            konum = struct.unpack('<I', veri[8:12])[0]
            ad = veri[konum:].split(b'\0')[0].decode('utf-8', 'replace')
            if not ad.startswith(('/usr/lib/', '/System/', '@')):
                dis.append(ad)
    return dis


def alt_macos(yol):
    """İkilinin istediği en eski macOS ``(ana, ara)``; yazmıyorsa None."""
    for komut, veri in _arm64_basligi(yol) or ():
        if komut in (0x32, 0x24):                  # LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX
            v = struct.unpack('<I', veri[12:16] if komut == 0x32 else veri[8:12])[0]
            return v >> 16, (v >> 8) & 0xff
    return None


def _ikililer(kok):
    for yol in sorted(kok.rglob('*')):
        if yol.is_file() and not yol.is_symlink() and (
                yol.suffix in ('.so', '.dylib') or (not yol.suffix and yol.stat().st_mode & 0o111)
                or '.dylib' in yol.name):
            yield yol


def denetle(icerik):
    """``HRMA.app/Contents`` (ya da libs/) ağacı → (hatalar, bilgi satırları)."""
    icerik = pathlib.Path(icerik)
    hatalar, sayac, n = [], {}, 0
    beyan = None
    plist = icerik / 'Info.plist'
    if plist.is_file():
        beyan = tuple(int(x) for x in plistlib.loads(plist.read_bytes())[
            'LSMinimumSystemVersion'].split('.')[:2])
    for yol in _ikililer(icerik):
        if _arm64_basligi(yol) is None:
            continue
        n += 1
        rel = yol.relative_to(icerik)
        hatalar += [f'{rel} paket dışı kitaplık istiyor: {d}' for d in dis_bagimliliklar(yol)]
        alt = alt_macos(yol)
        if alt and beyan and alt > beyan:
            if rel.parts[0] == 'MacOS':
                hatalar.append(f'{rel} macOS {alt[0]}.{alt[1]} istiyor, Info.plist '
                               f'{beyan[0]}.{beyan[1]} beyan ediyor')
            sayac.setdefault(alt, set()).add('/'.join(rel.parts[1:3]))
    if not n:
        hatalar.append(f'{icerik}: hiç yerel ikili bulunamadı — denetim ölçü kuramadı')
    bilgi = [f'{n} yerel ikili okundu'] + [
        f'macOS {a}.{b} için derlenmiş (beyan {beyan[0]}.{beyan[1]}): {", ".join(sorted(k))}'
        for (a, b), k in sorted(sayac.items())]
    return hatalar, bilgi


#: Windows'un kendi kitaplıkları (paketteki 534 ikilinin istediği sistem dosyaları,
#: 24 Ara 2026, ve OpenGL/GDI ailesi). Listede olmayan ad UYARI üretir, durdurmaz:
#: Mac'te Windows'un dosya listesi yoktur, son söz Windows'taki duman testinindir.
WINDOWS_KITAPLIKLARI = frozenset((
    'kernel32 user32 advapi32 shell32 ole32 oleaut32 gdi32 ws2_32 msvcrt ntdll comdlg32 comctl32 '
    'opengl32 glu32 version winmm crypt32 bcrypt rpcrt4 iphlpapi psapi imm32 setupapi shlwapi '
    'secur32 userenv dbghelp dbgeng mscoree ucrtbase gdiplus uxtheme dwrite d3d9 d3d11 d3d12 dxgi '
    'd2d1 dxva2 netapi32 wldap32 normaliz propsys cfgmgr32 powrprof wintrust mpr credui ncrypt '
    'dnsapi winhttp wininet urlmon oleacc dwmapi usp10 mfplat mf mfreadwrite hid cabinet wsock32 '
    'pdh avrt bcryptprimitives msimg32 wtsapi32 fontsub msi ksuser kernelbase rstrtmgr fwpuclnt '
    'dhcpcsvc wevtapi tbs winusb dcomp cryptui sensapi shcore combase').split())


def pe_bagimliliklari(yol):
    """64 bit Windows ikilisinin istediği DLL adları (küçük harf); PE değilse None."""
    b = pathlib.Path(yol).read_bytes()
    if b[:2] != b'MZ':
        return None
    pe = struct.unpack_from('<I', b, 0x3c)[0]
    if b[pe:pe + 4] != b'PE\0\0' or struct.unpack_from('<H', b, pe + 24)[0] != 0x20b:
        return None
    n, istege_bagli = struct.unpack_from('<H', b, pe + 6)[0], struct.unpack_from('<H', b, pe + 20)[0]
    bolumler = [struct.unpack_from('<4I', b, pe + 24 + istege_bagli + 40*i + 8) for i in range(n)]

    def konum(rva):
        for sanal_boy, sanal, ham_boy, ham in bolumler:
            if sanal <= rva < sanal + max(sanal_boy, ham_boy):
                return rva - sanal + ham
        raise YerlestirmeHatasi(f'{yol}: PE adresi çözülemedi')
    tablo, adlar = struct.unpack_from('<I', b, pe + 24 + 112 + 8)[0], []
    if tablo:
        o = konum(tablo)
        while True:
            ad = struct.unpack_from('<I', b, o + 12)[0]
            if not ad:
                break
            k = konum(ad)
            adlar.append(b[k:b.index(b'\0', k)].decode('ascii', 'replace').lower())
            o += 20
    return adlar


def denetle_windows(kok):
    """Payload ağacı → (uyarılar, okunan ikili sayısı)."""
    ikililer = [p for p in sorted(pathlib.Path(kok).rglob('*'))
                if p.suffix.lower() in ('.dll', '.pyd') and p.is_file()]
    eldeki, uyari, n = {p.name.lower() for p in ikililer}, [], 0
    for p in ikililer:
        adlar = pe_bagimliliklari(p)
        if adlar is None:
            continue
        n += 1
        uyari += [f'{p.relative_to(kok).as_posix()} pakette olmayan kitaplık istiyor: {ad}'
                  for ad in adlar if ad not in eldeki and not ad.startswith(('api-ms-', 'ext-ms-'))
                  and ad.rsplit('.', 1)[0] not in WINDOWS_KITAPLIKLARI]
    return uyari, n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    alt = ap.add_subparsers(dest='komut', required=True)
    g = alt.add_parser('gmsh')
    g.add_argument('--platform', choices=sorted(GMSH_SAGLAMA), required=True)
    g.add_argument('--libs', type=pathlib.Path, required=True)
    g.add_argument('--tekerlek', type=pathlib.Path, help='verilmezse PyPI\'dan iner')
    f = alt.add_parser('gfortran')
    f.add_argument('--libs', type=pathlib.Path, required=True)
    d = alt.add_parser('denetle')
    d.add_argument('--kok', type=pathlib.Path, required=True)
    w = alt.add_parser('denetle-windows')
    w.add_argument('--kok', type=pathlib.Path, required=True)
    a = ap.parse_args(argv)
    try:
        if a.komut == 'gmsh':
            with tempfile.TemporaryDirectory(prefix='hrma_gmsh_') as gecici:
                k = gmsh_yerlestir(a.tekerlek or gmsh_indir(a.platform, gecici),
                                   a.platform, a.libs)
            print(f'      gmsh {GMSH_SURUM} yerleştirildi: {k.relative_to(a.libs)} '
                  f'({k.stat().st_size} B)')
        elif a.komut == 'gfortran':
            print('      rocketcea Fortran çalışma zamanı pakete bağlandı:',
                  ', '.join(gfortran_yerlestir(a.libs)) or 'zaten paketin içinde')
        elif a.komut == 'denetle-windows':
            uyari, n = denetle_windows(a.kok)
            print(f'      {n} Windows ikilisi okundu, paket dışı kitaplık isteyen: {len(uyari)}')
            print('\n'.join('!! UYARI ' + u for u in uyari), end='\n' if uyari else '')
            return 0 if n else 1
        else:
            hatalar, bilgi = denetle(a.kok)
            print('\n'.join('      ' + b for b in bilgi))
            if hatalar:
                print('HATA (yerel kitaplık):\n  ' + '\n  '.join(hatalar))
                return 1
    except (YerlestirmeHatasi, OSError, zipfile.BadZipFile,
            subprocess.CalledProcessError) as hata:
        print(f'HATA (yerel kitaplık): {hata}')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
