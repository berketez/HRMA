"""hrma.fea3d — kendi 3B yapısal FEA çözücümüz (tet10; ÖH V31 H2, F1a).

Ürün yolu (H2 planı; ``docs/scofield/raw/OH/D37/ana-plan/v3_1_v3_2_plani.md`` §3):
ağ (``mesh_primitives``; F1c blok ağları; F1d gmsh) → ``model.Model3D`` →
``assembly3d`` (tet10 4 noktalı Gauss, CSR) → ``solve3d`` (SuperLU; ikinci
yol CG/GMRES) → ``recovery3d`` (düğüm gerilmesi, von Mises) → ``surface``.
CalculiX (ccx) yalnız bağımsız doğrulama ikinci yoludur (F1b), ürün
bağımlılığı değildir (karar §27-11); ``binaries`` dış ikilileri bulur ve
yoksa ``not_available`` + neden döner.

Bu paket ``hrma.app`` / ``hrma.fea`` İTHAL ETMEZ; ithali hafiftir (numpy,
scipy). Uç (F5) ve hüküm satırları (F2a) sonraki kartlardadır.
"""
