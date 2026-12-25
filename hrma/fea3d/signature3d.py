"""3B FEA ağ imzası — ``hrma.mesh.signature`` üstüne ince katman (F1a kalem 7).

``Model3D`` ağının kimliği: ``kind='tet10'``, düğümler, bağlantı, adlı
fiziksel gruplar, üretici adı + parametreleri ve CAD montaj planı imzası
(``plan_signature``) TEK özete girer (şema ``hrma.mesh.signature.v1``).
Tanım ve kanonik bayt kuralları ``hrma/mesh/signature.py`` belgesindedir;
burada ikinci bir tanım YAZILMAZ.
"""

from __future__ import annotations

from typing import Mapping, Optional

from hrma.mesh.signature import MeshSignature, mesh_signature

__all__ = ['MESH_KIND_3D', 'model_mesh_signature']

#: 3B FEA ağ türü (ağ B1 §2 3B eki: ``kind:'tet10'``).
MESH_KIND_3D = 'tet10'


def model_mesh_signature(nodes, elements, groups: Optional[Mapping], *,
                         generator: str, params=None,
                         plan_signature: Optional[str] = None) -> MeshSignature:
    """tet10 ağının imzası. ``groups`` değerleri ``(tür, üyeler)`` ya da
    ``.kind``/``.ids`` taşıyan nesne (``hrma.fea3d.model.Group``)."""
    return mesh_signature(kind=MESH_KIND_3D, nodes=nodes, elems=elements,
                          groups=groups, generator=generator, params=params,
                          plan_signature=plan_signature)
