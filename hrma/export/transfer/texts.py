# -*- coding: utf-8 -*-
"""Pakette görünen metinlerin TR/EN çiftleri (manifest ve OKU_BENI).

Kural: iki dil aynı anahtardan gelir; sayı ve alan adı elle yazılmaz.
"""


def bi(tr, en):
    return {'tr': tr, 'en': en}


#: Dosya rolü → içerik açıklaması.
ROLES = {
    'geometry': bi('CAD geometrisi', 'CAD geometry'),
    'structural_model': bi('Yapısal model: ağ, malzeme, basınç, mesnet',
                           'Structural model: mesh, material, pressure, support'),
    'structural_mesh': bi('Yapısal ağ (malzeme ve yük yok)',
                          'Structural mesh (no material or load)'),
    'thermal_model': bi('Termal model: ağ, malzeme, film yükü',
                        'Thermal model: mesh, material, film load'),
    'thermal_run_settings': bi('Termal çözüm ayarları', 'Thermal run settings'),
    'structural_load': bi('Eleman yüzü başına basınç', 'Pressure per element face'),
    'thermal_load': bi('Gaz tarafı ısıl yük', 'Gas-side thermal load'),
    'boundary_conditions': bi('Sınır koşulları', 'Boundary conditions'),
    'analysis_wall': bi('Analizde kullanılan cidar', 'Wall used in the analysis'),
    'materials': bi('Malzeme özellikleri', 'Material properties'),
    'material_cards': bi('Malzeme kartları', 'Material cards'),
    'result': bi('HRMA sonucu', 'HRMA result'),
    'solid_model': bi('3B gerilme modeli: ağ, malzeme, yük, mesnet',
                      '3D stress model: mesh, material, load, support'),
    'solid_mesh': bi('3B ağ ve malzeme (temas, ön yük, mesnet ve yük yok)',
                     '3D mesh and material (no contact, preload, support or load)'),
}

NOT_RUN = bi('bu oturumda koşulmadı', 'not run in this session')
ANSYS_UNTESTED = bi('ANSYS bu ortamda yok; içe aktarma denenmedi',
                    'ANSYS is not available here; import not tested')
MATML_UNTESTED = bi(
    'MatML 3.1 şemasına uyar; ANSYS özellik adları doğrulanmadı, içe aktarma denenmedi',
    'conforms to the MatML 3.1 schema; ANSYS property names not verified, import not '
    'tested')
NASTRAN_UNTESTED = bi('Nastran bu ortamda yok; içe aktarma denenmedi',
                      'Nastran is not available here; import not tested')
SOLVED_WITH_CCX = bi('örnek motorlarda CalculiX 2.23 ile çözüldü',
                     'solved with CalculiX 2.23 on the example motors')
SOLID_SOLVED_WITH_CCX = bi(
    'örnek motorlarda CalculiX 2.23 ile çözüldü; HRMA sonucuyla kıyaslandı',
    'solved with CalculiX 2.23 on the example motors and compared with the HRMA result')
CONTACT_ONLY_INP = bi(
    'cıvata ön yükü, temas ve dilim simetrisi yalnız .inp dosyasındadır; .cdb ve .bdf '
    'yalnız ağı ve malzemeyi taşır. Üç dosyada da cıvata gövdesi ön yük kesitinde '
    'ayrıktır (üst üste düğüm çiftleri)',
    'bolt preload, contact and sector symmetry are only in the .inp file; the .cdb and '
    '.bdf files carry the mesh and the material only. In all three files the bolt is '
    'split at its preload section (coincident node pairs)')
VTU_READ_BACK = bi('VTK ve meshio ile bit-aynı geri okundu',
                   'read back bit-identical with VTK and meshio')

#: ``not_published`` öğeleri.
ITEMS = {
    'geometry': bi('CAD geometrisi (STEP, DXF)', 'CAD geometry (STEP, DXF)'),
    'nastran_deck': bi('Nastran destesi (.bdf)', 'Nastran deck (.bdf)'),
    'structural': bi('yapısal model ve sonuçları', 'structural model and its results'),
    'structural_mesh': bi('yapısal ağ', 'structural mesh'),
    'structural_deck': bi('yapısal model destesi', 'structural model deck'),
    'thermal': bi('termal model ve sonuçları', 'thermal model and its results'),
    'thermal_mesh': bi('termal ağ', 'thermal mesh'),
    'thermal_deck': bi('termal model destesi', 'thermal model deck'),
    'gas_side': bi('gaz tarafı ısıl yük tablosu', 'gas-side thermal load table'),
    'von_mises': bi('von Mises gerilmesi alanı', 'von Mises stress field'),
    'safety_factor': bi('emniyet katsayısı alanı', 'safety factor field'),
    'safety_factor_vtu': bi('emniyet katsayısı alanı (VTU)', 'safety factor field (VTU)'),
    'displacement': bi('yer değiştirme ve gerilme bileşenleri alanı',
                       'displacement and stress component fields'),
    'heat_flux': bi('ısı akısı alanı', 'heat flux field'),
    'temperature': bi('son andaki sıcaklık alanı', 'final temperature field'),
    'temperature_history': bi('düğüm sıcaklık geçmişi', 'nodal temperature history'),
    'material': bi('malzeme kartı', 'material card'),
    'solid_channel': bi('soğutma kanalı 3B modeli', '3D model of the cooling channel'),
    'solid_plate': bi('enjektör plakası 3B modeli', '3D model of the injector plate'),
    'solid_dome': bi('kubbe 3B modeli', '3D model of the dome'),
    'solid_flange': bi('cıvatalı flanş 3B modeli', '3D model of the bolted flange'),
    'solid_gimbal': bi('gimbal kulağı 3B modeli', '3D model of the gimbal lug'),
    'solid_contact': bi('temas ve ön yük (.cdb, .bdf)', 'contact and preload (.cdb, .bdf)'),
}

GEOMETRY_NOT_GIVEN = bi(
    'bu pakette yok; STEP ve DXF dosyaları "Dışa aktar" menüsünden ayrı iner',
    'not in this package; download the STEP and DXF files from the Export menu')
FIELD_MISSING = bi('analiz yanıtı bu alanı yayımlamıyor',
                   'the analysis response does not publish this field')
NO_YIELD = bi('hiçbir düğümde tanımlı değil', 'not defined at any node')


def partly_defined(count):
    return bi(f'{count} düğümde tanımsız; CSV tablosunda bu hücreler boş',
              f'undefined at {count} node(s); these cells are empty in the CSV table')


def unknown_material(name):
    return bi(f'{name!r} malzeme veritabanında yok',
              f'{name!r} is not in the material database')


#: Ret kodu → Türkçe neden (İngilizcesi hatanın kendi cümlesidir).
REJECTIONS_TR = {
    'two_layer_not_supported': (
        'çözülen model iki katmanlı termoelastik cidardır; kanal katmanının eleman '
        'başına yönlü rijitliği ve sıcaklığı yayımlanmadığı için deste yazılmaz. Ağ ve '
        'sonuç alanları pakettedir'),
    'missing_field': 'gerekli alan yanıtta yok',
    'invalid_field': 'alan okunamadı ya da sınır dışında',
    'missing_response': 'analiz yanıtı yok',
    'not_modelled': 'analiz çözülmüş bir ağ üretmedi',
    'invalid_mesh': 'ağ verisi tutarsız',
    'inverted_element': 'ağda ters eleman var',
    'mesh_size': 'ağ boyutu sınırın dışında',
    'missing_material': 'malzeme yayımlanmamış',
    'missing_material_property': 'gerekli malzeme özelliği yayımlanmamış',
    'unknown_support': 'mesnet kipi tanınmıyor',
    'support_mismatch': 'yayımlanan mesnet kipi çözücününkiyle uyuşmuyor',
    'unsupported_load': 'bu yük türü desteye yazılmıyor',
    'pressure_resultant_mismatch': (
        'yayımlanan yük modeli çözücünün uyguladığı bileşkeyi vermiyor'),
    'end_face_not_flat': 'uç kesit eksene dik değil; uç kuvveti yazılamadı',
    'outer_ambient_not_supported': 'dış yüzey adyabatik değil; bu koşul yazılmıyor',
    'temperature_dependent_not_supported': 'sıcaklığa bağlı özellikler yazılmıyor',
    'wall_profile_mismatch': 'gaz profili termal koşunun kullandığı profil değil',
    'non_uniform_time_step': 'zaman adımı sabit değil',
    'unexpected_unit': 'beklenmeyen birim',
    'case_not_built': '3B vaka bu motordan yeniden kurulamadı',
    'mesh_not_reproduced': (
        'yeniden kurulan ağ kayıtlı sonucun ağı değil; 3B gerilmeyi yeniden koşun'),
    'stress_result_broken': 'kayıtlı 3B sonucun alan dosyası bozuk',
    'part_not_supported': 'bu parçanın modeli aktarılmıyor',
    'unsupported_constraint': 'bu bağ türü desteye yazılmıyor',
    'deck_not_written': '3B deste yazılamadı',
    'analysis_refused': 'bu motorda analiz koşmadı',
}


def rejection(error):
    """``TransferInputError`` → iki dilli neden (okunan alanın adıyla)."""
    return bi(f"{REJECTIONS_TR.get(error.code, 'yazılamadı')} ({error.item})",
              f'{error.reason} ({error.item})')
