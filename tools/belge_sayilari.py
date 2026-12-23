#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Belgelerdeki sayıları koddan üretir ve denetler (kart G-1).

Belgede sayı elle yazılmaz, işaretin içine yazılır::

    <!--s:malzeme-->24<!--/s--> engineering materials

İşaretler GitHub'da görünmez. Betik anahtarın değerini koddan ölçer, işaretin
içini yeniler. Değeri ucuza ölçülemeyen iddia belgeye hiç yazılmaz.

Kullanım (depo kökünden)::

    python3 tools/belge_sayilari.py             # belgeleri günceller
    python3 tools/belge_sayilari.py --denetle   # yazmaz; eski sayı varsa çıkış 1
    python3 tools/belge_sayilari.py --liste     # bütün anahtarlar ve bugünkü değerleri
    python3 tools/belge_sayilari.py --json      # aynı liste, JSON (kılavuz ve rapor için)

Anahtarlar:

* sabit adlar: ``malzeme``, ``rota``, ``test_dosyasi`` … (``--liste``);
* ``kor:<motor>/<büyüklük>/<katman>:<n|bias|medape|rms>``: VALIDATION_STATUS
  otomatik bloğundaki satır, ör. ``kor:liquid/isp_vac/main:medape``.
  Motor adındaki boşluk yazılmaz: ``solid[sugar]``;
* ``bagli:<modül>``: modül çalışan programdan ulaşılıyor mu (evet / henüz
  değil). Ölçüt, ``hrma.app``ten başlayan içe aktarma zinciridir (gecikmeli
  içe aktarmalar dahil). "evet" o hesabın DOĞRULANDIĞINI söylemez;
* ``gecer:<dizge>``: aynı zincirdeki bir modül bu dizgeyi (seçenek adı)
  kullanıyor mu; Python modülü olmayan parçalar için.
* ``yerel:<çekirdek>``: aynı zincirdeki bir modül yerel çekirdeği
  ``load('<çekirdek>')`` ile yüklüyor mu. Yükleyicinin kendi listesi ve sınama
  vakaları (``hrma/cfd_native``) sayılmaz: adı orada geçmek kullanmak değildir.

Seçenekler: ``taban=1000`` sayıyı aşağı yuvarlar ve ``+`` ekler (her yeni testte
belge değişmesin diye); ``mutlak=1`` işareti atar.

Sürüm adı ve korelasyon bloğu değişince önce onlar üretilir, sonra bu betik koşar.

Fail-closed: bilinmeyen anahtar, kapanmamış işaret, okunamayan kaynak, belgesi
olmayan yol → çıkış 1, hiçbir belge yazılmaz.
"""

from __future__ import annotations

import argparse
import ast
import importlib
import json
import os
import re
import subprocess
import sys
from functools import cached_property
from pathlib import Path

KOK = Path(__file__).resolve().parents[1]

#: İşaret taşıyabilen belgeler ve sayı biçiminin dili.
BELGELER = {
    'README.md': 'en',
    'docs/VALIDATION_STATUS.md': 'en',
    'docs/kapsam/ne-yapar.md': 'tr',
    'docs/kapsam/ne-yapmaz.md': 'tr',
    'formal/README.md': 'tr',
}

ISARET = re.compile(r'<!--s:(?P<anahtar>[^\s>]+)(?P<secenek>(?: [a-z]+=[^\s>]+)*)-->'
                    r'(?P<metin>.*?)<!--/s-->', re.S)
DURUM = {'en': {True: 'yes', False: 'not yet'}, 'tr': {True: 'evet', False: 'henüz değil'}}
OTOMATIK_BLOK = ('<!-- AUTO-CORRELATION:BEGIN -->', '<!-- AUTO-CORRELATION:END -->')
KOR_ALANLARI = {'n': 3, 'bias': 4, 'medape': 5, 'rms': 6}
ROTA_BEZEKLERI = {'route', 'get', 'post', 'put', 'delete', 'patch'}
LEAN_BILDIRIM = re.compile(
    r'^\s*(?:@\[[^\]]*\]\s*)*(?:(?:private|protected|noncomputable|nonrec)\s+)*'
    r'(?:theorem|lemma)\s', re.M)


class BelgeHatasi(Exception):
    """Ölçüm ya da belge bozuk; hiçbir şey yazılmaz."""


class Olcum:
    """Koddan ölçülen değerler. Her değer bir kez ölçülür."""

    def __init__(self, kok: Path = KOK):
        self.kok = Path(kok)
        self.bellek: dict[str, object] = {}

    # -- kaynak ağacı -------------------------------------------------------
    def oku(self, yol: str) -> str:
        try:
            return (self.kok / yol).read_text(encoding='utf-8')
        except OSError as exc:
            raise BelgeHatasi(f'kaynak okunamadı: {yol} ({exc.strerror})') from exc

    @cached_property
    def moduller(self) -> dict[str, Path]:
        sonuc = {}
        for yol in sorted((self.kok / 'hrma').rglob('*.py')):
            parca = yol.relative_to(self.kok).with_suffix('').parts
            sonuc['.'.join(parca[:-1] if parca[-1] == '__init__' else parca)] = yol
        if 'hrma.app' not in sonuc:
            raise BelgeHatasi('hrma/app.py yok: depo kökünden çalıştırın')
        return sonuc

    @cached_property
    def _agaclar(self) -> dict[str, ast.Module]:
        return {}

    def agac(self, modul: str) -> ast.Module:
        if modul not in self._agaclar:
            self._agaclar[modul] = ast.parse(self.moduller[modul].read_text(encoding='utf-8'))
        return self._agaclar[modul]

    def _bagimliliklar(self, modul: str) -> set[str]:
        """Modülün içe aktardığı (ya da adını/dosyasını dizge olarak verdiği) modüller."""
        yol = self.moduller[modul]
        paket = modul if yol.name == '__init__.py' else modul.rpartition('.')[0]
        adlar: set[str] = set()
        for n in ast.walk(self.agac(modul)):
            if isinstance(n, ast.Import):
                adlar.update(a.name for a in n.names)
            elif isinstance(n, ast.ImportFrom):
                taban = n.module or ''
                if n.level:
                    ust = paket.split('.')
                    ust = ust[:len(ust) - (n.level - 1)]
                    taban = '.'.join(ust + ([taban] if taban else []))
                adlar.add(taban)
                adlar.update(f'{taban}.{a.name}' for a in n.names)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                # Ayrı süreç: 'hrma.cfd3d.run3d:run' ya da aynı pakette 'mcp_launch.py'.
                if re.fullmatch(r'hrma(\.\w+)+(:\w+)?', n.value):
                    adlar.add(n.value.partition(':')[0])
                elif re.fullmatch(r'\w+\.py', n.value):
                    adlar.add(f'{paket}.{n.value[:-3]}')
        sonuc = {modul.rpartition('.')[0]} & set(self.moduller)
        for ad in adlar:
            while ad and ad not in self.moduller:
                ad = ad.rpartition('.')[0]
            if ad:
                sonuc.add(ad)
        return sonuc

    @cached_property
    def ulasilan(self) -> set[str]:
        """``hrma.app``ten başlayan içe aktarma zincirindeki modüller."""
        gorulen: set[str] = set()
        yigin = ['hrma.app']
        while yigin:
            m = yigin.pop()
            if m not in gorulen:
                gorulen.add(m)
                yigin.extend(self._bagimliliklar(m) - gorulen)
        return gorulen

    def bagli(self, modul: str) -> bool:
        if modul not in self.moduller:
            raise BelgeHatasi(f'bagli:{modul}: böyle bir modül yok')
        return modul in self.ulasilan

    def gecer(self, dizge: str) -> bool:
        return any((isinstance(n, ast.Constant) and n.value == dizge)
                   or (isinstance(n, ast.Import) and any(a.name == dizge for a in n.names))
                   for modul in self.ulasilan for n in ast.walk(self.agac(modul)))

    def yerel(self, cekirdek: str) -> bool:
        if cekirdek not in self.sabit('hrma.cfd_native', 'CORES'):
            raise BelgeHatasi(f'yerel:{cekirdek}: böyle bir çekirdek yok')
        return any(isinstance(n, ast.Call) and n.args
                   and getattr(n.func, 'attr', getattr(n.func, 'id', '')) == 'load'
                   and isinstance(n.args[0], ast.Constant) and n.args[0].value == cekirdek
                   for modul in self.ulasilan if not modul.startswith('hrma.cfd_native')
                   for n in ast.walk(self.agac(modul)))

    @cached_property
    def rotalar(self) -> list[str]:
        """Programın adresleri, statik dosya adresi hariç (bezeklerden okunur).

        ``url_map`` ile eşitliği ``tests/test_belge_tutarliligi.py`` sınar.
        """
        sonuc = []
        for modul in sorted(self.ulasilan):
            for n in ast.walk(self.agac(modul)):
                if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for b in n.decorator_list:
                    if (isinstance(b, ast.Call) and isinstance(b.func, ast.Attribute)
                            and b.func.attr in ROTA_BEZEKLERI and b.args):
                        sonuc.append(ast.unparse(b.args[0]))
        return sonuc

    def sabit(self, modul: str, ad: str):
        """Modülün üst düzey sabiti, modülü çalıştırmadan."""
        for n in self.agac(modul).body:
            hedefler = (n.targets if isinstance(n, ast.Assign)
                        else [n.target] if isinstance(n, ast.AnnAssign) else [])
            if any(getattr(h, 'id', None) == ad for h in hedefler):
                return ast.literal_eval(n.value)
        raise BelgeHatasi(f'{modul} içinde {ad} sabiti yok')

    def deger(self, modul: str, ad: str):
        """Hesaplanan sabit: modül içe aktarılır."""
        if str(self.kok) not in sys.path:
            sys.path.insert(0, str(self.kok))
        try:
            return getattr(importlib.import_module(modul), ad)
        except (ImportError, AttributeError) as exc:
            raise BelgeHatasi(f'{modul}.{ad} okunamadı: {exc}') from exc

    # -- testler ------------------------------------------------------------
    @cached_property
    def _testler(self) -> tuple[int, int]:
        dosyalar = sorted((self.kok / 'tests').rglob('test_*.py'))
        islev = sum(len(re.findall(r'^\s*(?:async\s+)?def test_', d.read_text(encoding='utf-8'),
                                   re.M)) for d in dosyalar)
        if not dosyalar or not islev:
            raise BelgeHatasi('tests/ altında test bulunamadı')
        return len(dosyalar), islev

    # -- doğrulama ----------------------------------------------------------
    @cached_property
    def kayitlar(self) -> dict[str, int]:
        dizin = self.kok / 'hrma' / 'data' / 'validation_records'
        sonuc = {t: len(list((dizin / t).glob('*.json'))) for t in ('hybrid', 'liquid', 'solid')}
        if not all(sonuc.values()):
            raise BelgeHatasi(f'doğrulama kaydı eksik: {sonuc}')
        return sonuc

    @cached_property
    def blok(self) -> str:
        metin = self.oku('docs/VALIDATION_STATUS.md')
        bas, son = OTOMATIK_BLOK
        if metin.count(bas) != 1 or metin.count(son) != 1:
            raise BelgeHatasi('VALIDATION_STATUS.md otomatik blok işaretleri tek değil')
        return metin.split(bas, 1)[1].split(son, 1)[0]

    def _git(self, *arg: str) -> str | None:
        try:
            r = subprocess.run(['git', '-C', str(self.kok), *arg], capture_output=True,
                               text=True, encoding='utf-8', timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout if r.returncode == 0 else None

    def blogu_tasiyor(self, sha: str) -> bool:
        return (re.fullmatch(r'[0-9a-f]{40}', sha) is not None and self.blok in
                (self._git('show', f'{sha}:docs/VALIDATION_STATUS.md') or ''))

    @cached_property
    def kor_commit(self) -> str | None:
        """Otomatik bloğun bugünkü hâlini depoya getiren commit.

        Blok yeni üretilmiş ve henüz commit'lenmemişse HEAD (üretildiği taban);
        commit'ten sonra betik bir kez daha koşar. Git geçmişi yoksa ya da sığsa
        ölçülemez → None: belgedeki değer kalır.
        """
        if (self._git('rev-parse', '--is-shallow-repository') or '').strip() != 'false':
            return None
        gecmis = (self._git('log', '--format=%H', '--', 'docs/VALIDATION_STATUS.md') or '').split()
        bulunan = None
        for sha in gecmis:
            if not self.blogu_tasiyor(sha):
                break
            bulunan = sha
        return bulunan or (self._git('rev-parse', 'HEAD') or '').strip() or None

    @cached_property
    def htpb_cifti(self) -> tuple[str, str]:
        """HTPB gerileme çifti, r[mm/s] = a·G^n, G g/cm²·s."""
        c = self.sabit('hrma.data.propellant_database', 'HYBRID_REGRESSION_COEFFICIENTS')['htpb']
        return f"{c['a'] * 1e3 * 10 ** c['n']:.3f}", f"{c['n']:.3f}"

    def _bloktan(self, desen: str) -> str:
        m = re.search(desen, self.blok)
        if not m:
            raise BelgeHatasi(f'otomatik blokta {desen!r} yok')
        return m.group(1)

    @cached_property
    def korelasyon(self) -> dict[str, list[str]]:
        sonuc = {}
        for satir in self.blok.splitlines():
            h = [x.strip() for x in satir.strip().strip('|').split('|')]
            if satir.startswith('|') and len(h) == 9 and h[3].isdigit():
                motor = re.sub(r'\s+', '', h[0])
                buyukluk = h[1].partition(' (')[0]
                sonuc[f'{motor}/{buyukluk}/{h[2]}'] = h
        if not sonuc:
            raise BelgeHatasi('otomatik blokta korelasyon satırı yok')
        return sonuc

    def kor(self, anahtar: str):
        satir, _, alan = anahtar.rpartition(':')
        if satir not in self.korelasyon or alan not in KOR_ALANLARI:
            raise BelgeHatasi(f'kor:{anahtar}: otomatik blokta böyle bir satır ya da alan yok')
        ham = self.korelasyon[satir][KOR_ALANLARI[alan]]
        if ham == '-':
            raise BelgeHatasi(f'kor:{anahtar}: blokta sayı yok (tek gözlem)')
        return ham

    # -- biçimsel defter ----------------------------------------------------
    @cached_property
    def lean(self) -> dict[str, int]:
        kayit = json.loads(self.oku('formal/registry.json'))['entries']
        dosyalar = sorted((self.kok / 'formal' / 'LeanLab').glob('*.lean'))
        icerik = re.findall(r'^import LeanLab\.(\w+)\s*$', self.oku('formal/LeanLab.lean'), re.M)
        if sorted(icerik) != [d.stem for d in dosyalar]:
            raise BelgeHatasi('formal/LeanLab.lean, LeanLab/ altındaki her dosyayı içe aktarmıyor')
        return {'kayit': len(kayit), 'teorem': len({e['theorem'] for e in kayit}),
                'dosya': len(dosyalar),
                'bildirim': sum(len(LEAN_BILDIRIM.findall(d.read_text(encoding='utf-8')))
                                for d in dosyalar)}


#: Sabit adlı anahtarlar: ad → (ölçüm, açıklama).
ANAHTARLAR = {
    'surum': (lambda o: o.sabit('hrma', '__version__'), 'programın sürümü'),
    'rota': (lambda o: len(o.rotalar), 'HTTP adresi (statik dosyalar hariç)'),
    'yeni_ekran': (lambda o: sum(1 for r in o.rotalar
                                 if re.fullmatch(r"'/yeni(/[a-z-]+)?'", r)), 'yeni arayüzün sayfaları'),
    'test_dosyasi': (lambda o: o._testler[0], 'test dosyası'),
    'test_islevi': (lambda o: o._testler[1], 'yazılı test işlevi (parametre çoğaltması hariç)'),
    'malzeme': (lambda o: len(o.deger('hrma.data.materials_db', 'MATERIALS')), 'malzeme kaydı'),
    'kati_itici': (lambda o: len(o.deger('hrma.data.propellants_db', 'PROPELLANTS')), 'katı itici'),
    'hibrit_yakit': (lambda o: len(o.sabit('hrma.engines.combustion_analysis',
                                           'SUPPORTED_HYBRID_FUEL_KEYS')), 'çözülen hibrit yakıt'),
    'tane_tipi': (lambda o: len(o.sabit('hrma.engines.solid_rocket_engine',
                                        'SUPPORTED_GRAIN_TYPES')), 'katı tane kesiti'),
    'hibrit_port_ailesi': (lambda o: len(o.deger('hrma.analysis.hybrid_port_geometry', 'SHAPES')),
                           'hibrit port ailesi'),
    'enjektor_tipi': (lambda o: len(o.sabit('hrma.engines.injector_design', '_VALID_TYPES')),
                      'enjektör elemanı tipi'),
    'sivi_cevrim': (lambda o: len(o.sabit('hrma.engines.cycle_power_balance', '_VALID_CYCLES')),
                    'güç dengesi çözülen sıvı çevrimi'),
    'uq_fast': (lambda o: o.sabit('hrma.analysis.uncertainty', 'FAST'), 'belirsizlik: hızlı kademe'),
    'uq_engineering': (lambda o: o.sabit('hrma.analysis.uncertainty', 'ENGINEERING'),
                       'belirsizlik: mühendislik kademesi'),
    'uq_high': (lambda o: o.sabit('hrma.analysis.uncertainty', 'HIGH_FIDELITY'),
                'belirsizlik: yüksek kademe'),
    'kati_mc': (lambda o: o.sabit('hrma.app', 'SOLID_MC_DEFAULT_SAMPLES'), 'katı Monte Carlo örneği'),
    'mcp_arac': (lambda o: len(o.deger('hrma.mcp.tools', 'TOOLS')), 'MCP aracı'),
    'formul_kutusu': (lambda o: len(re.findall(r'class="formula-box',
                                               o.oku('hrma/templates/formulas.html'))),
                      'Formüller sayfasındaki kutu'),
    'dogrulama_kaydi': (lambda o: sum(o.kayitlar.values()), 'deney veri tabanı kaydı'),
    'dogrulama_hibrit': (lambda o: o.kayitlar['hybrid'], 'hibrit deney kaydı'),
    'dogrulama_kati': (lambda o: o.kayitlar['solid'], 'katı deney kaydı'),
    'dogrulama_sivi': (lambda o: o.kayitlar['liquid'], 'sıvı motor kaydı'),
    'kor_skorlu': (lambda o: int(o._bloktan(r'with at least one scored quantity: (\d+)')),
                   'tahminle kıyaslanan kayıt'),
    'kor_tarih': (lambda o: o._bloktan(r'- Generated: (\d{4}-\d{2}-\d{2})'),
                  'korelasyon koşusunun tarihi'),
    'kor_ozet': (lambda o: o._bloktan(r'content hash: `([0-9a-f]{64})`')[:12],
                 'deney veri tabanı özeti (ilk 12 hane)'),
    'kor_commit': (lambda o: o.kor_commit, 'otomatik bloğu taşıyan commit'),
    'htpb_a': (lambda o: o.htpb_cifti[0], 'HTPB gerileme katsayısı a (mm/s, g/cm²·s)'),
    'htpb_n': (lambda o: o.htpb_cifti[1], 'HTPB gerileme üssü n'),
    'lean_kayit': (lambda o: o.lean['kayit'], 'biçimsel defter kaydı'),
    'lean_teorem': (lambda o: o.lean['teorem'], 'defterdeki ayrı teorem'),
    'lean_dosya': (lambda o: o.lean['dosya'], 'Lean dosyası'),
    'lean_bildirim': (lambda o: o.lean['bildirim'], 'theorem/lemma bildirimi'),
    'bicim_ice_aktarma': (lambda o: ', '.join(dict.fromkeys(
        (*o.sabit('hrma.importers.api', 'ALLOWED_MOTOR_FILE_EXTENSIONS'),
         *o.sabit('hrma.importers.api', 'ALLOWED_ORK_EXTENSIONS'),
         *o.sabit('hrma.importers.step_api', 'ALLOWED_EXTENSIONS')))),
        'motor/araç dosyası içe aktarma uzantıları'),
}


def olc(o: Olcum, anahtar: str):
    if anahtar not in o.bellek:
        o.bellek[anahtar] = _olc(o, anahtar)
    return o.bellek[anahtar]


def _olc(o: Olcum, anahtar: str):
    if anahtar in ANAHTARLAR:
        return ANAHTARLAR[anahtar][0](o)
    on, _, kalan = anahtar.partition(':')
    if on == 'kor':
        return o.kor(kalan)
    if on == 'bagli' and kalan:
        return o.bagli(kalan)
    if on == 'gecer' and kalan:
        return o.gecer(kalan)
    if on == 'yerel' and kalan:
        return o.yerel(kalan)
    raise BelgeHatasi(f'bilinmeyen anahtar: {anahtar}')


def bicimle(deger, dil: str, secenek: dict[str, str]) -> str:
    bilinmeyen = set(secenek) - {'taban', 'mutlak'}
    if bilinmeyen:
        raise BelgeHatasi(f'bilinmeyen seçenek: {sorted(bilinmeyen)}')
    if isinstance(deger, bool):
        return DURUM[dil][deger]
    if isinstance(deger, int):
        ek = ''
        if 'taban' in secenek:
            taban = int(secenek['taban'])
            deger, ek = deger // taban * taban, '+'
        return f'{deger:,}'.replace(',', ',' if dil == 'en' else ' ') + ek
    metin = str(deger)
    if re.fullmatch(r'[+-]?\d+(\.\d+)?', metin):
        if secenek.get('mutlak') == '1':
            metin = metin.lstrip('+-')
        metin = metin.replace('-', '−')
        if dil == 'tr':
            metin = metin.replace('.', ',')
    return metin


def isle(metin: str, dil: str, o: Olcum) -> tuple[str, list[str]]:
    """(güncel metin, eski sayıların listesi). İşaret bozuksa BelgeHatasi."""
    acik, kapali = metin.count('<!--s:'), metin.count('<!--/s-->')
    bulunan = list(ISARET.finditer(metin))
    if not acik == kapali == len(bulunan):
        raise BelgeHatasi(f'işaretler eşleşmiyor: {acik} açılış, {kapali} kapanış, '
                          f'{len(bulunan)} okunabilen')
    eskiler = []

    def yeni(m: re.Match) -> str:
        secenek = dict(p.split('=', 1) for p in m['secenek'].split())
        ham = olc(o, m['anahtar'])
        # Yalnız git geçmişi ölçülemeyebilir (sığ klon); o değer olduğu gibi kalır.
        # Yayın dalında aynı blok başka bir commit'le de gelir: beyan edilen commit
        # bloğu gerçekten taşıyorsa doğrudur.
        koru = ham is None or (m['anahtar'] == 'kor_commit' and o.blogu_tasiyor(m['metin']))
        deger = m['metin'] if koru else bicimle(ham, dil, secenek)
        if deger != m['metin']:
            satir = metin.count('\n', 0, m.start()) + 1
            eskiler.append(f'{satir}: {m["anahtar"]} belgede {m["metin"]!r}, kodda {deger!r}')
        return f'<!--s:{m["anahtar"]}{m["secenek"]}-->{deger}<!--/s-->'

    return ISARET.sub(yeni, metin), eskiler


def calistir(kok: Path = KOK, yaz: bool = True) -> list[str]:
    """Bütün belgeleri işler. ``yaz`` ise günceller; eski sayıları döndürür."""
    o = Olcum(kok)
    ciktilar, eskiler = {}, []
    for yol, dil in BELGELER.items():
        metin = o.oku(yol)
        try:
            ciktilar[yol], fark = isle(metin, dil, o)
        except BelgeHatasi as exc:
            raise BelgeHatasi(f'{yol}: {exc}') from exc
        eskiler += [f'{yol}:{f}' for f in fark]
        if ciktilar[yol] == metin:
            del ciktilar[yol]
    if yaz:
        for yol, metin in ciktilar.items():
            hedef = kok / yol
            gecici = hedef.with_name(hedef.name + '.tmp')
            gecici.write_text(metin, encoding='utf-8')
            os.replace(gecici, hedef)
    return eskiler


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--denetle', action='store_true', help='yazmaz; eski sayı varsa çıkış 1')
    ap.add_argument('--liste', action='store_true', help='anahtarlar ve bugünkü değerleri')
    ap.add_argument('--json', action='store_true', help='anahtarlar ve değerleri, JSON')
    ap.add_argument('--kok', type=Path, default=KOK, help='başka bir ağaç')
    arg = ap.parse_args(argv)
    kok = arg.kok.resolve()
    try:
        if arg.liste or arg.json:
            o = Olcum(kok)
            degerler = {a: olc(o, a) for a in ANAHTARLAR}
            degerler.update({f'kor:{s}:{alan}': h[i] for s, h in o.korelasyon.items()
                             for alan, i in KOR_ALANLARI.items() if h[i] != '-'})
            if arg.json:
                print(json.dumps(degerler, ensure_ascii=False, indent=1))
            else:
                for a, d in degerler.items():
                    print(f'{a:44} {d!s:>12}  {ANAHTARLAR[a][1] if a in ANAHTARLAR else ""}')
            return 0
        eskiler = calistir(kok, yaz=not arg.denetle)
    except BelgeHatasi as exc:
        print(f'HATA: {exc}')
        return 1
    if arg.denetle and eskiler:
        print(f'ESKİ SAYI: {len(eskiler)} yer. Düzeltme: python3 tools/belge_sayilari.py')
        for e in eskiler:
            print('  ' + e)
        return 1
    print(f'TAMAM: {len(BELGELER)} belge kodla aynı.' if not eskiler
          else f'GÜNCELLENDİ: {len(eskiler)} sayı.\n  ' + '\n  '.join(eskiler))
    return 0


if __name__ == '__main__':
    sys.exit(main())
