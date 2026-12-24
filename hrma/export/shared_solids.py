"""Tekrar eden katı: tek geometri + yerleşim (STEP, süreçler arası taşıma).

3.1.0 (H7, 24 Ara 2026). Ölçüm: ``docs/scofield/raw/OH/V310/bit-cad/``.

NEDEN. Örnek sıvı motorun montajındaki katıların çoğu cıvata, somun, pul ve
bilyadır; her biri ayrı geometri olarak kopyalanıyor, STEP'e ayrı parça
olarak yazılıyor ve geri okumada ayrı ayrı ölçülüyordu. CAD programında da
aynı cıvata onlarca ayrı parça dosyası demekti.

KURAL
-----
* Yerleşim ``TopLoc_Location``dır: yerleştirilen katı örneğin geometrisini
  (``TShape``) paylaşır, koordinatları kopyalanmaz.
* STEP'te paylaşılan geometri TEK ``PRODUCT``tır; her yerleşim montaj
  bağıntısıdır (``NEXT_ASSEMBLY_USAGE_OCCURRENCE``) ve YAPRAK ADINI o taşır.
  Yaprak adları, sayısı ve ağaç değişmez.
* Tek katılı parçada ürün adı yaprak adıdır; tekrar edende parçanın adıdır.

OCC yalnız işlevlerin içinde ithal edilir (H3-B14 bellek kuralı).
"""

import re

__all__ = ['assembly_document', 'instance_of', 'moved', 'placed',
           'product_count', 'solids_bytes', 'solids_from_bytes']


def _located(kati, trsf):
    from build123d import Solid
    from OCP.TopLoc import TopLoc_Location
    # Rijit hareket: matrisin yuvarlamasından gelen ölçek payı düşülür.
    trsf.SetScaleFactor(1.0)
    return Solid(getattr(kati, 'wrapped', kati).Moved(
        TopLoc_Location(trsf)))


def moved(kati, dx, dy, dz):
    """Ötelenmiş yerleşim; geometri paylaşılır."""
    from OCP.gp import gp_Trsf, gp_Vec
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(float(dx), float(dy), float(dz)))
    return _located(kati, t)


def placed(kati, R, t):
    """``x -> R x + t`` yerleşimi (``R`` dönme matrisi)."""
    from OCP.gp import gp_Trsf
    g = gp_Trsf()
    g.SetValues(*[float(v) for i in range(3) for v in (*R[i], t[i])])
    return _located(kati, g)


def turned(kati, angle_rad):
    """Motor (X) ekseni etrafında döndürülmüş yerleşim."""
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), float(angle_rad))
    return _located(kati, t)


def instance_of(kati):
    """Yerleşimsiz örnek (``TopoDS_Shape``): paylaşılan geometrinin kendisi."""
    from OCP.TopLoc import TopLoc_Location
    return getattr(kati, 'wrapped', kati).Located(TopLoc_Location())


class ShapeIndex:
    """Paylaşılan geometri başına tek kayıt; anahtar OCC'nin kendi kimliği."""

    def __init__(self):
        from OCP.TopTools import TopTools_IndexedMapOfShape
        self._harita = TopTools_IndexedMapOfShape()
        self._deger = {}

    def key(self, kati):
        return self._harita.Add(instance_of(kati))

    def get(self, kati, hesapla):
        """Örnek başına bir kez ``hesapla(örnek)``."""
        k = self.key(kati)
        if k not in self._deger:
            self._deger[k] = hesapla(instance_of(kati))
        return self._deger[k]


def _part_name(leaf):
    """``head_bolt_03`` → ``head_bolt`` (``node_names`` numarası)."""
    return re.sub(r'_\d{2,}$', '', leaf)


def product_count(solids):
    """Listedeki ayrı geometri sayısı."""
    x = ShapeIndex()
    return len({x.key(k) for k in solids})


def assembly_document(compound):
    """``Compound`` ağacının XCAF belgesi: grup montajları, tekil ürünler,
    adlı yerleşimler.

    Yaprak: adı ve rengi yazılı katı. Paylaşılan geometrinin ürünü bir kez
    eklenir; aynı parçada iki ayrı geometri varsa (ters takılan cıvata)
    ikincisi ``ad_b`` olur."""
    from OCP.Quantity import Quantity_ColorRGBA
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFApp import XCAFApp_Application
    from OCP.XCAFDoc import (XCAFDoc_ColorType, XCAFDoc_DocumentTool,
                             XCAFDoc_ShapeTool)
    belge = TDocStd_Document(TCollection_ExtendedString('XmlOcaf'))
    uyg = XCAFApp_Application.GetApplication_s()
    uyg.NewDocument(TCollection_ExtendedString('MDTV-XCAF'), belge)
    uyg.InitDocument(belge)
    XCAFDoc_DocumentTool.SetLengthUnit_s(belge, 1.0e-3)
    st = XCAFDoc_DocumentTool.ShapeTool_s(belge.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(belge.Main())
    XCAFDoc_ShapeTool.SetAutoNaming_s(False)

    def ad(lab, metin):
        TDataStd_Name.Set_s(lab, TCollection_ExtendedString(metin))
    # Aynı geometri kaç yaprakta geçiyor, hangi parçanın adıyla?
    dizin, sayi = ShapeIndex(), {}

    def yapraklar(c):
        for k in c.children:
            if k.children:
                yield from yapraklar(k)
            else:
                yield k
    for k in yapraklar(compound):
        i = dizin.key(k)
        sayi[i] = sayi.get(i, 0) + 1
    urunler, adlar = {}, set()

    def urun(k):
        i = dizin.key(k)
        if i not in urunler:
            metin = k.label if sayi[i] == 1 else _part_name(k.label)
            taban, n = metin, 1
            while metin in adlar:
                n += 1
                metin = f'{taban}_{"abcdefghijklmnopqrstuvwxyz"[n - 1]}' \
                    if n <= 26 else f'{taban}_x{n}'
            adlar.add(metin)
            lab = st.AddShape(instance_of(k), False, False)
            ad(lab, metin)
            if k.color is not None:
                ct.SetColor(lab, Quantity_ColorRGBA(
                    k.color.wrapped.GetRGB(), k.color.wrapped.Alpha()),
                    XCAFDoc_ColorType.XCAFDoc_ColorGen)
            urunler[i] = lab
        return urunler[i]

    def montaj(c):
        lab = st.NewShape()
        ad(lab, c.label)
        for k in c.children:
            if k.children:
                b = st.AddComponent(lab, montaj(k), TopLoc_Location())
            else:
                b = st.AddComponent(lab, urun(k), k.wrapped.Location())
            ad(b, k.label)
        return lab
    montaj(compound)
    st.UpdateAssemblies()
    return belge


# ---------------------------------------------------------------------------
# Süreçler arası taşıma
# ---------------------------------------------------------------------------
def solids_bytes(solids):
    """Katı listesinin tek BinTools ikilisi: paylaşılan geometri bir kez
    yazılır (sayılar tam)."""
    import io

    from OCP.BinTools import BinTools
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for k in solids:
        b.Add(c, getattr(k, 'wrapped', k))
    akis = io.BytesIO()
    BinTools.Write_s(c, akis)
    return akis.getvalue()


def solids_from_bytes(data):
    """``solids_bytes``ın tersi; sıra korunur."""
    import io

    from build123d import Solid
    from OCP.BinTools import BinTools
    from OCP.TopoDS import TopoDS, TopoDS_Iterator, TopoDS_Shape
    s = TopoDS_Shape()
    BinTools.Read_s(s, io.BytesIO(data))
    out, i = [], TopoDS_Iterator(s)
    while i.More():
        out.append(Solid(TopoDS.Solid_s(i.Value())))
        i.Next()
    return out
