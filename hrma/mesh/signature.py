"""Ağ imzası (K3m-0) — platformdan bağımsız, belirlenimci SHA-256 kimliği.

ÖH V31 H2 · ag-uc çekirdeği. Sözleşme: ``docs/tasarim/ag-gorunumu/B1_tasarim.md``
§2 ("ağ B1 §2") + 3B eki (``docs/tasarim/3b-yol-haritasi/B1_tasarim.md``
h1: imza şemasında ``kind`` alanı, tet ağı).

NE KANITLAR, NE KANITLAMAZ
--------------------------
İmza "ekrandaki / dışa aktarılan ağ = çözücünün kurduğu ağ" iddiasını
kanıtlar. Ağın YETERLİ olduğunu kanıtlamaz (onu yakınsama bloğu söyler).

TANIM (şema ``hrma.mesh.signature.v1``)
---------------------------------------
B1 §2 tanımı ``sha256(generator ‖ canonical_json(params) ‖ nodes<f8 ‖
elems<i8)[:16]`` idi. Bu gerçekleme aynı içeriği kapsar ve iki noktada
SIKILAŞTIRIR (yayımlanmış imza henüz yok — uçlar H1-b sonrası kartta — bu
yüzden geriye uyum sorunu doğmaz):

1. **Çerçeveleme.** Ham ‖ birleştirmesi belirsizdir: ``"ab" ‖ "c"`` ile
   ``"a" ‖ "bc"`` aynı baytları, ``nodes (N,3)`` ile aynı baytlı
   ``(3N/2, 2)`` dizisi aynı özeti verir. Burada her bölüm
   ``etiket ‖ uint64-LE uzunluk ‖ yük`` olarak yazılır ve dizi bölümleri
   ŞEKLİ de taşır. Sabit bir alan önekiyle (``_MAGIC``) başlanır.
2. **Kapsam.** ``kind`` (eleman türü), adlı fiziksel gruplar (düğüm /
   eleman / yüz kümeleri) ve ``plan_signature`` (CAD montaj planı imzası,
   ``hrma.export.motor_assembly.plan_signature``) da özete girer. Yok
   olan isteğe bağlı alan AÇIK "yok" işaretiyle yazılır; ``None`` ile boş
   değer aynı özeti vermez.

``generator`` üreticinin TAM ADIDIR (ör. ``'hrma.fea3d.mesh_primitives.
structured_cylinder_sector'``), kaynak METNİ değildir: kaynak metni
satır sonu dönüşümü (Windows'ta git ``autocrlf``) ile platforma göre
değişir, imzayı platforma bağlardı.

Kanonik baytlar:

* düğümler ``'<f8'`` (küçük-endian IEEE-754 binary64), C sırası; ``-0.0``
  ``+0.0``'a çevrilir (aynı sayı, iki bit deseni); NaN / ±inf REDDEDİLİR;
* eleman / grup indeksleri ``'<i8'``;
* parametreler kanonik JSON (sıralı anahtar, boşluksuz, ``ensure_ascii=False``,
  NaN yasak; ``hrma.export.motor_assembly.canonical_json`` ile aynı ayar —
  bekçi testte). Python ``float`` metni en kısa geri-dönüşlü gösterimdir,
  IEEE platformlarında aynıdır;
* grup kümeleri SIRALANIR (küme anlamı: üye sırası imzayı değiştirmez);
  tekrar eden üye isimli hatadır. Düğüm ve eleman SIRASI ise imzaya
  girer (bağlantı düzeni çözümün parçasıdır).

Büyük dizi tek seferde kopyalanmaz: satır blokları halinde kanonikleştirilip
özete beslenir (bellek O(blok)). Özet ``hashlib.sha256``, kısa imza ilk 16
onaltılık karakter (``SIGNATURE_HEX_LENGTH``, B1 §2 ``[:16]``); 64 karakterlik
tam özet de döner.

Hata sınıfları (fail-closed; sessiz yedek yok; ``hrma.mesh._girdi``):
``MeshSignatureError`` ve ``EmptySetError`` (boş ağ / boş grup); ikisi de
``MeshError`` (``ValueError``) altındadır.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from dataclasses import dataclass
from typing import Mapping, Optional

import numpy as np

from hrma.mesh._girdi import (EmptySetError, MeshSignatureError,
                              baglanti_dizisi, dugum_dizisi, tamsayi_dizi)
from hrma.mesh.topology import NODES_PER_ELEMENT, faces_of

__all__ = [
    'SIGNATURE_SCHEMA', 'SIGNATURE_HEX_LENGTH', 'GROUP_KINDS', 'MESH_KINDS',
    'MeshSignatureError', 'EmptySetError', 'MeshSignature',
    'canonical_json', 'mesh_signature', 'is_signature',
]

#: Şema kimliği — tanım değişirse sürüm artar (eski imzalar karşılaştırılmaz).
SIGNATURE_SCHEMA = 'hrma.mesh.signature.v1'
#: Kısa imza uzunluğu (onaltılık karakter; ağ B1 §2 ``[:16]``). CAD montaj
#: planının ``hrma.export.motor_assembly.SIGNATURE_HEX_LENGTH`` değeriyle
#: aynıdır; o modül ``hrma.export`` paketinin ağır ``__init__``ini
#: tetiklediği için buradan ithal edilmez — eşitlik
#: ``tests/test_ag_imzasi.py`` bekçisinde.
SIGNATURE_HEX_LENGTH = 16
#: Grup türleri. ``face`` üyeleri ``(eleman, yerel_yüz)`` çiftidir.
GROUP_KINDS = ('node', 'element', 'face')
#: Ağ türü -> eleman başına düğüm (``None``: yapılandırılmış ızgara —
#: bağlantı yerine ``grid_shape`` imzalanır, B1 §2 CFD satırı).
MESH_KINDS = {
    'cfd_grid': None,          # hrma.app._cfd_build_grid köşe ızgarası
    'wall_quad': 4,            # hrma.fea.mesh_axisym.build_wall_mesh
    'planar_quad': 4,          # hrma.fea.mesh_planar (tane kesiti)
    **NODES_PER_ELEMENT,       # tri3 … hex20 (3B: tet10 F1a)
}
#: ``wall_quad`` / ``planar_quad`` yüzleri (kenarları) ``quad4`` ile aynıdır.
_YUZ_TURU = {'wall_quad': 'quad4', 'planar_quad': 'quad4'}

_MAGIC = b'HRMA-MESH-SIGNATURE\x00'
#: Kanonikleştirme blok boyu (satır). Belleği sınırlar; sonucu değiştirmez
#: (bekçi: blok boyu 1 ile varsayılan aynı özeti verir).
_BLOK_SATIR = 65536
_AD_DESENI = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,63}$')
_URETICI_DESENI = re.compile(r'^[A-Za-z_][A-Za-z0-9_.]{0,199}$')
_IMZA_DESENI = re.compile(r'^[0-9a-f]{%d}$' % SIGNATURE_HEX_LENGTH)


@dataclass(frozen=True)
class MeshSignature:
    """İmza sonucu.

    ``signature`` 16 onaltılık karakter (yayımlanan çip), ``digest`` 64
    karakterlik tam SHA-256. ``covered`` özete giren bölümlerin adları
    (sırasıyla) — tüketici neyin kanıtlandığını buradan okur.
    """
    signature: str
    digest: str
    schema: str
    kind: str
    generator: str
    n_nodes: int
    n_elems: Optional[int]
    group_names: tuple
    plan_signature: Optional[str]
    covered: tuple

    def as_dict(self):
        return {
            'signature': self.signature, 'digest': self.digest,
            'schema': self.schema, 'kind': self.kind,
            'generator': self.generator, 'n_nodes': self.n_nodes,
            'n_elems': self.n_elems, 'groups': list(self.group_names),
            'plan_signature': self.plan_signature,
            'covered': list(self.covered),
        }


def is_signature(value) -> bool:
    """``value`` 16 karakterlik küçük harf onaltılık imza mı?"""
    return isinstance(value, str) and bool(_IMZA_DESENI.match(value))


def _json_varsayilan(obj):
    """numpy skalerlerini JSON yerlisine çevirir; gerisi hata."""
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    raise TypeError(f'JSON\'a çevrilemeyen parametre türü: {type(obj).__name__}')


def canonical_json(obj) -> str:
    """Kararlı JSON: sıralı anahtar, boşluksuz, NaN yasak.

    Ayarlar ``hrma.export.motor_assembly.canonical_json`` ile aynıdır;
    yalnız numpy skalerleri (``np.int64`` gibi) yerli türe çevrilir.
    """
    try:
        return json.dumps(obj, sort_keys=True, separators=(',', ':'),
                          ensure_ascii=False, allow_nan=False,
                          default=_json_varsayilan)
    except (TypeError, ValueError) as exc:
        raise MeshSignatureError(
            f'parametreler kanonik JSON\'a çevrilemedi: {exc}') from exc


class _Ozet:
    """Çerçeveli SHA-256 besleyici: her bölüm etiket + uzunluk + yük."""

    def __init__(self):
        self._h = hashlib.sha256()
        self._h.update(_MAGIC)
        self.bolumler = []

    def _cerceve(self, etiket, uzunluk):
        e = etiket.encode('ascii')
        self._h.update(struct.pack('<Q', len(e)))
        self._h.update(e)
        self._h.update(struct.pack('<Q', int(uzunluk)))

    def bayt(self, etiket, veri: bytes):
        self._cerceve(etiket, len(veri))
        self._h.update(veri)
        self.bolumler.append(etiket)

    def metin(self, etiket, s: Optional[str]):
        if s is None:
            self.bayt(etiket + ':absent', b'')
        else:
            self.bayt(etiket, s.encode('utf-8'))

    def dizi(self, etiket, a: np.ndarray, dtype: str):
        """Diziyi şekliyle birlikte blok blok yazar (kopya O(blok))."""
        sekil = tuple(int(x) for x in a.shape)
        self.bayt(etiket + ':shape',
                  struct.pack('<Q', len(sekil))
                  + b''.join(struct.pack('<Q', x) for x in sekil))
        itemsize = np.dtype(dtype).itemsize
        toplam = itemsize * int(np.prod(sekil, dtype=np.int64))
        self._cerceve(etiket, toplam)
        satir = a.shape[0] if a.ndim else 1
        for i in range(0, satir, _BLOK_SATIR):
            blok = np.ascontiguousarray(a[i:i + _BLOK_SATIR], dtype=dtype)
            if blok.dtype.kind == 'f':
                blok = blok + 0.0          # -0.0 -> +0.0 (IEEE: -0 + 0 = +0)
                blok = np.ascontiguousarray(blok, dtype=dtype)
            self._h.update(blok.tobytes(order='C'))
        self.bolumler.append(etiket)

    def bitir(self):
        return self._h.hexdigest()


def _dugumler(nodes) -> np.ndarray:
    return dugum_dizisi(nodes, MeshSignatureError)


def _tamsayi_dizi(x, ad) -> np.ndarray:
    return tamsayi_dizi(x, ad, MeshSignatureError)


def _elemanlar(elems, kind, n_nodes) -> np.ndarray:
    return baglanti_dizisi(elems, MESH_KINDS[kind], n_nodes, repr(kind),
                           MeshSignatureError)


def _grup_uyeleri(ad, gkind, ids, kind, n_nodes, n_elems) -> np.ndarray:
    a = _tamsayi_dizi(ids, f'{ad!r} grubu')
    if gkind == 'face':
        if a.ndim != 2 or a.shape[1] != 2:
            raise MeshSignatureError(
                f'{ad!r} yüz grubu (k, 2) [eleman, yerel_yüz] olmalı; '
                f'şekil {a.shape}')
    elif a.ndim != 1:
        raise MeshSignatureError(
            f'{ad!r} {gkind} grubu tek boyutlu olmalı; şekil {a.shape}')
    if a.shape[0] == 0:
        raise EmptySetError(f'{ad!r} grubu boş — boş küme imzalanmaz '
                            '(T-2 A1 §4: boş simetri kümesi rijit cisim '
                            'çözümü üretmişti)')
    if gkind == 'node':
        sinir = n_nodes
    elif n_elems is None:
        raise MeshSignatureError(
            f'{ad!r}: {kind!r} ağında eleman yok; {gkind} grubu tanımsız')
    else:
        sinir = n_elems
    birinci = a if a.ndim == 1 else a[:, 0]
    if birinci.min() < 0 or birinci.max() >= sinir:
        raise MeshSignatureError(
            f'{ad!r} grubunda aralık dışı üye: [{int(birinci.min())}, '
            f'{int(birinci.max())}], sınır {sinir}')
    if gkind == 'face':
        n_yuz = len(faces_of(_YUZ_TURU.get(kind, kind)))
        if a[:, 1].min() < 0 or a[:, 1].max() >= n_yuz:
            raise MeshSignatureError(
                f'{ad!r}: yerel yüz numarası 0..{n_yuz - 1} dışında')
        sira = np.lexsort((a[:, 1], a[:, 0]))
        a = a[sira]
        tekrar = np.any(np.all(a[1:] == a[:-1], axis=1)) if len(a) > 1 else False
    else:
        a = np.sort(a)
        tekrar = bool(np.any(a[1:] == a[:-1])) if len(a) > 1 else False
    if tekrar:
        raise MeshSignatureError(f'{ad!r} grubunda tekrar eden üye var')
    return a


def _gruplar(groups, kind, n_nodes, n_elems):
    if groups is None:
        return []
    if not isinstance(groups, Mapping):
        raise MeshSignatureError('groups bir eşleme {ad: (tür, üyeler)} olmalı')
    out = []
    for ad in sorted(groups):
        if not isinstance(ad, str) or not _AD_DESENI.match(ad):
            raise MeshSignatureError(
                f'grup adı geçersiz: {ad!r} (harfle başlar, [A-Za-z0-9_], '
                '≤ 64 karakter — CalculiX küme adı kuralına uyumlu)')
        deger = groups[ad]
        try:
            gkind, ids = deger
        except (TypeError, ValueError):
            gkind = getattr(deger, 'kind', None)
            ids = getattr(deger, 'ids', None)
        if not isinstance(gkind, str) or gkind not in GROUP_KINDS:
            raise MeshSignatureError(
                f'{ad!r} grup türü {gkind!r}; izinli: {GROUP_KINDS}')
        out.append((ad, gkind, _grup_uyeleri(ad, gkind, ids, kind,
                                               n_nodes, n_elems)))
    return out


def mesh_signature(*, kind: str, nodes, generator: str, elems=None,
                   grid_shape=None, params=None, groups=None,
                   plan_signature: Optional[str] = None) -> MeshSignature:
    """Ağın imzasını hesaplar.

    Args:
        kind: ağ türü (``MESH_KINDS``; 3B FEA için ``'tet10'``).
        nodes: (N, 2) ya da (N, 3) koordinat dizisi [m].
        generator: ağı üreten fonksiyonun tam adı.
        elems: (E, k) bağlantı (``cfd_grid`` dışındaki türlerde zorunlu).
        grid_shape: ``(ni, nj)`` — yalnız ``cfd_grid`` (B1 §2: CFD'de
            ``elems`` yerine ızgara boyutu).
        params: üretici parametreleri (JSON'a çevrilebilir; ``None`` = yok).
        groups: ``{ad: (tür, üyeler)}``; tür ``'node' | 'element' | 'face'``.
            Nesne de verilebilir (``.kind``, ``.ids`` öznitelikleri).
        plan_signature: CAD montaj planı imzası (16 onaltılık) ya da ``None``.

    Returns:
        ``MeshSignature``.

    Raises:
        EmptySetError: düğüm/eleman yok ya da bir grup boş.
        MeshSignatureError: diğer geçersiz girdiler.
    """
    if kind not in MESH_KINDS:
        raise MeshSignatureError(
            f'bilinmeyen ağ türü {kind!r}; bilinenler: {sorted(MESH_KINDS)}')
    if not isinstance(generator, str) or not _URETICI_DESENI.match(generator):
        raise MeshSignatureError(
            f'generator tam nitelikli bir ad olmalı (ör. '
            f'"hrma.fea3d.mesh_primitives.structured_cylinder_sector"); '
            f'verilen: {generator!r}')
    if plan_signature is not None and not is_signature(plan_signature):
        raise MeshSignatureError(
            f'plan_signature {SIGNATURE_HEX_LENGTH} karakterlik küçük harf '
            f'onaltılık olmalı; verilen: {plan_signature!r}')
    X = _dugumler(nodes)
    n_nodes = int(X.shape[0])

    if MESH_KINDS[kind] is None:
        if elems is not None:
            raise MeshSignatureError(f'{kind!r} ağında elems verilmez; '
                                     'grid_shape kullanılır')
        try:
            ni, nj = (int(v) for v in grid_shape)
        except (TypeError, ValueError):
            raise MeshSignatureError(
                f'{kind!r} için grid_shape=(ni, nj) zorunlu') from None
        if ni < 1 or nj < 1:
            raise EmptySetError(f'ızgara boş: (ni, nj) = ({ni}, {nj})')
        if n_nodes != (ni + 1) * (nj + 1):
            raise MeshSignatureError(
                f'köşe düğüm sayısı (ni+1)(nj+1) = {(ni + 1) * (nj + 1)} '
                f'olmalı; verilen {n_nodes}')
        E = None
        n_elems = ni * nj
        izgara = np.array([ni, nj], dtype=np.int64)
    else:
        if grid_shape is not None:
            raise MeshSignatureError(f'{kind!r} ağında grid_shape verilmez')
        if elems is None:
            raise MeshSignatureError(f'{kind!r} ağında elems zorunlu')
        E = _elemanlar(elems, kind, n_nodes)
        n_elems = int(E.shape[0])
        izgara = None

    gruplar = _gruplar(groups, kind, n_nodes, None if E is None else n_elems)
    params_metin = None if params is None else canonical_json(params)

    oz = _Ozet()
    oz.metin('schema', SIGNATURE_SCHEMA)
    oz.metin('kind', kind)
    oz.metin('generator', generator)
    oz.metin('params', params_metin)
    oz.metin('plan_signature', plan_signature)
    oz.dizi('nodes', X, '<f8')
    if E is not None:
        oz.dizi('elems', E, '<i8')
    else:
        oz.dizi('grid_shape', izgara, '<i8')
    oz.bayt('groups:count', struct.pack('<Q', len(gruplar)))
    for ad, gkind, uyeler in gruplar:
        oz.metin('group:name', ad)
        oz.metin('group:kind', gkind)
        oz.dizi('group:ids', uyeler, '<i8')
    ozet = oz.bitir()
    return MeshSignature(
        signature=ozet[:SIGNATURE_HEX_LENGTH], digest=ozet,
        schema=SIGNATURE_SCHEMA, kind=kind, generator=generator,
        n_nodes=n_nodes, n_elems=n_elems,
        group_names=tuple(g[0] for g in gruplar),
        plan_signature=plan_signature, covered=tuple(oz.bolumler))
