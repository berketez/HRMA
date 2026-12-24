"""
hrma.fea — v2.7 analiz modülünün FEA çekirdeği (docs/V2.7_ANALIZ_MODULU.md).

Bu paket, uygulamanın zaten ürettiği eksenel simetrik geometri (kamara/lüle)
üstünde koşan sayısal çözücüleri taşır. gmsh gibi harici mesh bağımlılığı
YOKTUR; numpy + scipy.sparse yeterlidir (V2.7 dokümanı §3 ve §6 kararı).

Planlanan modül yerleşimi (yol haritasıyla birebir):

    mesh_axisym.py        (z, r) düzleminde yapısal quad mesh üreticisi
                          [mevcut]
    structural_axisym.py  Eksenel simetrik lineer elastik çözücü + yakınsama
                          sürücüsü [mevcut]
    thermal_axisym.py     Eksenel simetrik GEÇİCİ ısı iletimi çözücüsü
                          (geri Euler, Bartz konveksiyon BC, otomatik zaman
                          adımı) [mevcut; V2.7 Aşama A]
    mesh_planar.py        Tane kesiti (port → dış yarıçap) 2B düzlemsel
                          yapısal quad mesh + poligon r(θ) örnekleyicisi
                          [mevcut; V2.7 Aşama C]
    planar_grain.py       Katı yakıt tanesi kesiti için 2B DÜZLEM ŞEKİL
                          DEĞİŞTİRME çözücüsü + yakınsama sürücüsü
                          (star/finocyl/slotted eksenel simetrik değildir;
                          B-bar ile ν→0.5 kilitlenme önlemi)
                          [BU DALGA — mevcut; V2.7 Aşama C; doğrulama:
                          tests/test_fea_planar_grain.py — Lamé + simetri
                          + yoğunlaşma yönü bekçileri]

MODULE_STATUS sözlüğü bu beyanın makine tarafından okunur halidir; UI veya
köprü katmanı "termal sonuç" göstermeye kalkmadan önce buradan durumu
doğrulayabilir (sahte veri yasağı: implement edilmemiş çözücünün çıktısı
çizilmez, NOT_IMPLEMENTED beyanı gösterilir).
"""

from hrma.fea.mesh_axisym import (
    AxisymMesh,
    build_wall_mesh,
    DEFAULT_ELEMS_THROUGH_WALL,
    MIN_ELEMS_THROUGH_WALL,
)
from hrma.fea.structural_axisym import (
    Material,
    RefinementResult,
    StructuralResult,
    DEFAULT_MAX_REFINE_ROUNDS,
    DEFAULT_N_AXIAL0,
    DEFAULT_REFINE_TOL,
    REFINE_FACTOR,
    solve_linear,
    solve_pressure,
    solve_with_refinement,
    von_mises,
)
from hrma.fea.thermal_axisym import (
    AdiabaticBC,
    AmbientBC,
    ConvectionBC,
    FixedTemperatureBC,
    HeatFluxBC,
    ThermalMaterial,
    ThermalResult,
    DEFAULT_DT_TOL,
    DEFAULT_MAX_DT_HALVINGS,
    DEFAULT_N_STEPS0,
    STEFAN_BOLTZMANN_W_M2K4,
    solve_transient,
    solve_transient_auto,
)
from hrma.fea.mesh_planar import (
    PlanarSectionMesh,
    build_grain_section_mesh,
    port_radius_sampler_from_polygon,
)
from hrma.fea.planar_grain import (
    DEFAULT_N_THETA0,
    GrainRefinementResult,
    PlanarGrainResult,
    elasticity_matrix_plane_strain,
    max_principal_plane_strain,
    solve_grain_with_refinement,
    solve_plane_strain_section,
    von_mises_plane_strain,
)

# Çözücü kiplerinin dürüst durum beyanı (bkz. modül docstring'i).
#
# P8B2-15 (ÖH D26 / fea-cfd a3) — ENVANTER ARTIK TAM VE DENETLİ.
# ÖLÇÜLDÜ (taban 7751531, ``once_a3.json``): paket altı modül taşıyordu
# (bridge, mesh_axisym, mesh_planar, planar_grain, structural_axisym,
# thermal_axisym) ama "bu beyanın makine tarafından okunur hâli" diye
# tanımlanan bu sözlükte YALNIZ DÖRDÜ vardı; ``bridge`` ve ``mesh_planar``
# hiç görünmüyordu. Eksiklik yapısal olarak görünmezdi: altı bekçinin
# altısı da anahtarı ADIYLA sorguluyordu, ``set(MODULE_STATUS)`` ile paket
# envanterini kıyaslayan tek bir denetim yoktu (savcı S1 §2.2). Yani
# "durumu buradan doğrulayabilirsin" sözleşmesi eksik anahtarda SESSİZ
# ``KeyError``a düşüyordu — çağıran modülün durumunu değil, sözlüğün
# eksikliğini öğreniyordu.
#
# Bundan sonra envanter ``assert_module_status_complete()`` ile ÖLÇÜLÜR;
# modül eklenip anahtar unutulursa ithalat anında adıyla patlar (bekçi:
# tests/test_d26_fea_cfd_a3.py).
MODULE_STATUS = {
    "bridge": "IMPLEMENTED",               # motor sözlüğü ⇄ çözücü köprüsü;
                                           # doğrulama: tests/fea/test_bridge.py
    "mesh_axisym": "IMPLEMENTED",
    "mesh_planar": "IMPLEMENTED",          # V2.7 Aşama C tane kesiti mesh'i;
                                           # doğrulama: tests/
                                           # test_fea_mesh_planar.py
    "nozzle_wall": "IMPLEMENTED",          # çizilen nozul eti; doğrulama:
                                           # tests/test_v310_cizilen_cidar.py
    "structural_axisym": "IMPLEMENTED",
    "thermal_axisym": "IMPLEMENTED",       # V2.7 Aşama A — doğrulama:
                                           # tests/fea/test_termal_dogrulama.py
    "planar_grain": "IMPLEMENTED",         # bu dalga (V2.7 Aşama C) —
                                           # doğrulama: tests/
                                           # test_fea_planar_grain.py
}


def module_status_inventory() -> dict:
    """Paketin GERÇEK modül envanteri ile MODULE_STATUS'un farkı (P8B2-15).

    Dönüş: ``{'modules': [...], 'declared': [...], 'missing': [...],
    'extra': [...]}``. ``missing`` = pakette olup beyan edilmeyen modül
    (sözleşmenin sessiz deliği); ``extra`` = beyan edilip pakette olmayan
    (bayat beyan). İkisi de boş olmalıdır.
    """
    import pkgutil
    moduller = sorted(m.name for m in pkgutil.iter_modules(__path__)
                      if not m.name.startswith("_"))
    beyan = sorted(MODULE_STATUS)
    return {
        "modules": moduller,
        "declared": beyan,
        "missing": sorted(set(moduller) - set(beyan)),
        "extra": sorted(set(beyan) - set(moduller)),
        "_basis": (
            "the package inventory MEASURED with "
            "pkgutil.iter_modules(hrma.fea.__path__) is compared as a set "
            "with the keys of MODULE_STATUS; a guard that asks for a key "
            "BY NAME cannot see a missing key (P8B2-15)."),
    }


def assert_module_status_complete() -> None:
    """MODULE_STATUS eksik/fazla anahtar taşıyorsa ADIYLA reddeder."""
    env = module_status_inventory()
    if env["missing"] or env["extra"]:
        raise AssertionError(
            "hrma.fea.MODULE_STATUS does not match the package inventory "
            "(P8B2-15). Undeclared module(s): "
            + (", ".join(env["missing"]) or "none")
            + "; declared module(s) that are not in the package: "
            + (", ".join(env["extra"]) or "none")
            + ". This table is published as the machine-readable state of "
              "the solvers; a missing key shows the caller the gap in the "
              "table, not the state of the module.")


assert_module_status_complete()

__all__ = [
    "module_status_inventory",
    "assert_module_status_complete",
    "AxisymMesh",
    "build_wall_mesh",
    "DEFAULT_ELEMS_THROUGH_WALL",
    "MIN_ELEMS_THROUGH_WALL",
    "Material",
    "RefinementResult",
    "StructuralResult",
    "DEFAULT_MAX_REFINE_ROUNDS",
    "DEFAULT_N_AXIAL0",
    "DEFAULT_REFINE_TOL",
    "REFINE_FACTOR",
    "solve_linear",
    "solve_pressure",
    "solve_with_refinement",
    "von_mises",
    "AdiabaticBC",
    "AmbientBC",
    "ConvectionBC",
    "FixedTemperatureBC",
    "HeatFluxBC",
    "ThermalMaterial",
    "ThermalResult",
    "DEFAULT_DT_TOL",
    "DEFAULT_MAX_DT_HALVINGS",
    "DEFAULT_N_STEPS0",
    "STEFAN_BOLTZMANN_W_M2K4",
    "solve_transient",
    "solve_transient_auto",
    "PlanarSectionMesh",
    "build_grain_section_mesh",
    "port_radius_sampler_from_polygon",
    "DEFAULT_N_THETA0",
    "GrainRefinementResult",
    "PlanarGrainResult",
    "elasticity_matrix_plane_strain",
    "max_principal_plane_strain",
    "solve_grain_with_refinement",
    "solve_plane_strain_section",
    "von_mises_plane_strain",
    "MODULE_STATUS",
]
