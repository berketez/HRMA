"""CAD'den ölçü al: oda astarı odanın kendisi sayılmaz (V310/H2).

HRMA'nın hibrit STEP paketinde ``chamber_liner_pre`` gövde borusunun önüne
geçiyor, astarın iç çapı ile eti oda çapı ve cidar diye forma yazılıyordu.
"""
from hrma.importers import step_import as si


def test_astar_ve_yalitim_oda_sayilmaz():
    for ad in ('chamber_liner_pre', 'chamber_liner_post', 'chamber insulation',
               'case_insulator'):
        assert si._chamber_name_rank(ad) is None, ad


def test_oda_ve_govde_borusu_oda_kalir():
    # künye metnindeki "liner" sözcüğü odayı elemez: yalnız ikinci sözcüğe bakılır
    for ad in ('chamber', 'case_tube', 'chamber__wall_2_40_mm_-_liner_1_5_mm',
               'combustion_chamber'):
        assert si._chamber_name_rank(ad) is not None, ad
