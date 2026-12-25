"""Sabit kameralar, malzeme görünüşü ve parça adları (tek yer; CV-10).

Kameralar motor eksenine göredir (x: enjektörden çıkışa). Renkler yalnız
görünüştür; hiçbir hesaba girmez.
"""

import re

W, H = 1600, 900
#: Gövdenin sınır kutusu karenin bu oranına oturtulur (G2: kenar payı >= %3).
FIT = 0.90

#: ad -> (ağ türü, bakış yönü, neyi kadrajlar, TR, EN)
VIEWS = {
    'izometrik': ('tam', (-.60, .42, .80), 'hepsi', 'İzometrik', 'Isometric'),
    'yan': ('tam', (0., 0., 1.), 'hepsi', 'Yan görünüş', 'Side view'),
    'yarim_kesit': ('yarim', (-.16, .16, 1.), 'hepsi', 'Yarım kesit',
                    'Half section'),
    'patlatilmis': ('patlak', (-.80, .36, .50), 'hepsi', 'Patlatılmış',
                    'Exploded'),
    'kafa': ('yarim', (-.22, .20, 1.), 'kafa', 'Baş taraf, kesit',
             'Head end, section'),
    'enjektor_yuzu': ('tam', (1., .10, .14), 'plaka',
                      'Enjektör yüzü, yanma odasından', 'Injector face'),
    'enine_kesit': ('enine', (1., 0., 0.), 'kapak', 'Enine kesit',
                    'Cross-section'),
}
#: Bütün gövdeyi göstermesi gereken görünümler (G2).
WHOLE = ('izometrik', 'yan', 'yarim_kesit', 'patlatilmis')

#: malzeme -> (renk, metalik, pürüz): önizleme ve Blender aynı tabloyu okur.
MATERIAL = {
    'cucrzr': ('#c07a4c', 1.0, .32), 'inconel_718': ('#a7acb3', 1.0, .34),
    'steel': ('#8d949c', 1.0, .36), 'ss_304': ('#b9bec4', 1.0, .30),
    'steel_4130': ('#7d858e', 1.0, .40), 'graphite': ('#3d4045', 0.0, .55),
    'kndx': ('#d9ccaa', 0.0, .80), 'htpb': ('#5f4c42', 0.0, .70),
    'carbon_phenolic': ('#2f2b2a', 0.0, .60),
    'ablative': ('#8a5a33', 0.0, .75), 'epdm': ('#39454c', 0.0, .75)}
ROLE = {
    'injector_plate': ('#c3c8ce', 1.0, .28), 'propellant': ('#d9ccaa', 0., .8),
    'thermal': ('#7d5636', 0., .75), 'throat_insert': ('#3d4045', 0., .55),
    'seal': ('#b8322b', 0., .50), 'fastener': ('#c9ced4', 1.0, .30),
    'igniter': ('#b39245', 1.0, .35)}
DEFAULT = ('#9aa5b1', 1.0, .36)
#: Rolü malzemesinden önce gelen parçalar (küçük parça seçilsin diye).
ROLE_FIRST = ('seal', 'fastener', 'igniter')


def look(part):
    r = ROLE.get(part['role'])
    m = MATERIAL.get((part.get('material') or '').lower())
    return ((r if part['role'] in ROLE_FIRST else None) or m or r or DEFAULT)


#: Plan adı -> (TR, EN). Listede olmayan ad ``missing_names`` ile yakalanır.
NAMES = {
    'chamber_liner_wall': ('Oda astarı', 'Chamber liner'),
    'cooling_jacket': ('Soğutma ceketi', 'Cooling jacket'),
    'injector_face_plate': ('Enjektör plakası', 'Injector plate'),
    'fuel_gallery_cover': ('Yakıt galerisi kapağı', 'Fuel gallery cover'),
    'coolant_inlet_manifold': ('Soğutucu giriş manifoldu',
                               'Coolant inlet manifold'),
    'oxidizer_manifold_dome': ('Oksitleyici kubbesi', 'Oxidizer dome'),
    'fuel_manifold_ring': ('Yakıt manifold halkası', 'Fuel manifold ring'),
    'head_end_flange': ('Baş flanşı', 'Head flange'),
    'head_end_flange_weld': ('Baş flanşı kaynağı', 'Head flange weld'),
    'dome_flange': ('Kubbe flanşı', 'Dome flange'),
    'head_end_bolts': ('Baş cıvataları', 'Head bolts'),
    'head_end_nuts': ('Baş somunları', 'Head nuts'),
    'head_end_washers': ('Baş pulları', 'Head washers'),
    'propellant_inlet_oxidizer': ('Oksitleyici girişi', 'Oxidizer inlet'),
    'propellant_inlet_fuel': ('Yakıt girişi', 'Fuel inlet'),
    'igniter_port': ('Ateşleyici ağzı', 'Igniter port'),
    'oring_head_flange': ('Flanş contası', 'Flange seal'),
    'oring_oxidizer_dome': ('Kubbe contası', 'Dome seal'),
    'mount_stub': ('Bağlantı borusu', 'Mount stub'),
    'mount_gimbal_flange': ('Bağlantı flanşı', 'Mount flange'),
    'case_tube': ('Gövde borusu', 'Case tube'),
    'injector_plate': ('Enjektör plakası', 'Injector plate'),
    'chamber_liner_pre': ('Ön oda astarı', 'Pre-chamber liner'),
    'chamber_liner_post': ('Arka oda astarı', 'Post-chamber liner'),
    'fuel_grain': ('Yakıt bloğu', 'Fuel grain'),
    'nozzle_housing': ('Nozul gövdesi', 'Nozzle housing'),
    'throat_insert_insulator': ('Boğaz yalıtımı', 'Throat insulator'),
    'throat_insert_ring': ('Grafit boğaz halkası', 'Graphite throat ring'),
    'nozzle_entry_liner': ('Nozul giriş astarı', 'Nozzle entry liner'),
    'exit_cone_liner': ('Çıkış konisi astarı', 'Exit cone liner'),
    'case_forward_flange': ('Ön gövde flanşı', 'Forward case flange'),
    'case_forward_flange_weld': ('Ön flanş kaynağı', 'Forward flange weld'),
    'case_aft_flange': ('Arka gövde flanşı', 'Aft case flange'),
    'case_aft_flange_weld': ('Arka flanş kaynağı', 'Aft flange weld'),
    'forward_closure_bolts': ('Ön cıvatalar', 'Forward bolts'),
    'forward_closure_nuts': ('Ön somunlar', 'Forward nuts'),
    'forward_closure_washers': ('Ön pullar', 'Forward washers'),
    'aft_flange_nozzle_retainer': ('Nozul tutucu flanş',
                                   'Nozzle retainer flange'),
    'aft_closure_bolts': ('Arka cıvatalar', 'Aft bolts'),
    'aft_closure_nuts': ('Arka somunlar', 'Aft nuts'),
    'aft_closure_washers': ('Arka pullar', 'Aft washers'),
    'oxidizer_inlet_port': ('Oksitleyici girişi', 'Oxidizer inlet'),
    'igniter': ('Ateşleyici', 'Igniter'),
    'oring_nozzle_flange': ('Nozul flanşı contası', 'Nozzle flange seal'),
    'oring_nozzle_housing': ('Nozul gövdesi contası', 'Nozzle housing seal'),
    'oring_forward_closure': ('Ön kapak contası', 'Forward closure seal'),
    'oring_nozzle': ('Nozul contası', 'Nozzle seal'),
    'forward_closure': ('Ön kapak', 'Forward closure'),
    'liner_tube': ('Astar borusu', 'Liner tube'),
    'insulation_tube': ('Yalıtım borusu', 'Insulation tube'),
    'grain_segment': ('Yakıt dilimi', 'Grain segment'),
    'forward_insulation': ('Ön yalıtım', 'Forward insulation'),
    'aft_insulation': ('Arka yalıtım', 'Aft insulation'),
    'aft_closure_nozzle_retainer': ('Arka kapak', 'Aft closure'),
    'case_forward_end_ring': ('Ön uç halkası', 'Forward end ring'),
    'case_forward_ring_groove': ('Segman oluğu', 'Retaining ring groove'),
    'case_forward_end_ring_weld': ('Ön halka kaynağı', 'Forward ring weld'),
    'retaining_ring': ('Segman', 'Retaining ring'),
}

#: Etikette yazılacak ana ölçü: ilk bulunan alan. (alan, TR, EN)
KEY_DIMS = (('nominal_diameter_mm', 'M', 'M'),
            ('wall_thickness_mm', 'et', 'wall'),
            ('hot_wall_mm', 'et', 'wall'), ('thickness_mm', 'et', 'thk'),
            ('wall_mm', 'et', 'wall'), ('section_diameter_mm', 'kesit', 'section'),
            ('outer_diameter_mm', 'Ø', 'Ø'), ('length_mm', 'boy', 'length'),
            ('leg_mm', 'dikiş', 'leg'), ('throat_mm', 'dikiş', 'throat'))


def base_name(name):
    """``(kök ad, sıra eki)``: ``throat_insert_ring_1_of_2`` -> kök, 1/2."""
    m = re.match(r'^(.*?)_(\d+)_of_(\d+)$', name)
    if m:
        return m.group(1), f' {m.group(2)}/{m.group(3)}'
    m = re.match(r'^(.*?)_(\d+)$', name)
    return (m.group(1), f' {m.group(2)}') if m else (name, '')


def title(name, dil=0):
    kok, ek = base_name(name)
    return NAMES.get(kok, (kok.replace('_', ' '),) * 2)[dil] + ek


def missing_names(plan):
    return sorted({base_name(p['name'])[0] for p in plan['parts']
                   if base_name(p['name'])[0] not in NAMES})
