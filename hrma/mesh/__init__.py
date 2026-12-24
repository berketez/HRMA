"""hrma.mesh — ağ kimliği (imza) ve ağ kalite ölçütleri.

ÖH V31 H2 · ag-uc çekirdeği (A4-4'ün çekirdek yarısı; ``/api/mesh/*`` uçları
ve çözüm yanıtlarına ``mesh.signature`` alanları H1-b sonrası ayrı kartta).

* ``hrma.mesh.signature``        K3m-0 — platformdan bağımsız SHA-256 ağ imzası
* ``hrma.mesh.quality_metrics``  K3m-4 — skewness, orthogonal quality,
                                 element quality (ANSYS tanımları, kaynaklı)
* ``hrma.mesh.topology``         yerel düğüm/kenar/yüz numaralandırması (tek tanım)

Paket ithali hafiftir (yalnız numpy); ``hrma.fea`` / ``hrma.cfd`` / ``hrma.app``
İTHAL EDİLMEZ.
"""

from hrma.mesh._girdi import (EmptySetError, MeshError, MeshQualityError,
                              MeshSignatureError, UnsupportedMetricError)
from hrma.mesh.signature import MeshSignature, mesh_signature

__all__ = [
    'MeshError', 'EmptySetError', 'MeshSignatureError', 'MeshQualityError',
    'UnsupportedMetricError', 'MeshSignature', 'mesh_signature',
]
