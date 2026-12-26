"""Teknik resim: ölçülü PDF yaprakları ve 1:1 DXF.

Kesit, ölçüler ve ayrıntılar parametrik CAD planının profillerinden çizilir
(``motor_assembly.build_plan``; STEP ve STL aynı plandan çıkar). Yapraklar:
tam kesit ve parça tablosu, nozul ayrıntısı ve gaz yüzü koordinatları,
enjektör yüzü ya da pintle, soğutma kanalı kesiti, ölçü ve malzeme tablosu.

- ``generate_drawing_pdf``: A3 vektör PDF (ReportLab), antetteki ölçekte.
- ``generate_dxf``: aynı yapraklar mm cinsinden gerçek boyda, bağlı ölçü
  varlıklarıyla; eski kontur katmanları (CONTOUR, NOZZLE_WALL …) durur.

Ölçünün yanındaki kısaltma sayının kaynağını söyler: [H] hesap,
[K] kullanıcı, [S] standart, [Y] yerleşim, [T] tipik.

İki üretici de dosya YOLU döndürür. Tarayıcı ya da kaleido kullanılmaz.

Dil: ``lang='tr'`` yalnız Türkçe yazar (ondalık virgül); ``'en'`` ve dilsiz
çağrı yaprak yazılarını iki dilde, tablo değerlerini İngilizce yazar.
"""

import functools
import os
import re
from datetime import datetime

import numpy as np

from hrma.export.export_workspace import (
    atomic_produce, new_workspace, purge_stale_workspaces)
from hrma.export.rapor_sozluk import (
    VARSAYILAN_DIL, cevir, dil_baglami, etkin_dil, metin as sozluk_metni,
    olcu_metni)
from hrma.utils.input_guard import (
    finite_number, finite_positive, safe_name)

#: DXF birim başlığı: 4 = millimetre (DXF referansı, $INSUNITS tablosu).
#: ezdxf.new(..., setup=True) varsayılanı 6'dır (METRE) ve depoda hiçbir yerde
#: ezilmiyordu; üretilen geometri ise mm (ölçüldü: X aralığı 0 -> 1077.04).
#: Yani CAD yazılımı çizimi 1000× büyük ölçekliyordu — A1'deki STL hatasının
#: aynı sınıfı. Faz 4B / A2.
DXF_INSUNITS_MILLIMETERS = 4
#: ÖH V3 CAD A2 · U5 — ilişkisel ölçü varlıklarının (DIMENSION) katmanı.
DXF_DIMENSION_LAYER = 'DIMENSIONS'
#: DXF'te alt alta duran yaprakların arasındaki boşluk [mm].
DXF_SHEET_GAP_MM = 50.0


def _iki(tr, en):
    """Yaprak yazısı: Türkçe belgede yalnız Türkçe, öbürlerinde iki dil."""
    return tr if etkin_dil() == 'tr' else f'{tr} / {en}'


def _belge_dili(uretici):
    """Üreticiye ``lang`` ekler; desteklenmeyen dil ``ValueError`` verir."""
    @functools.wraps(uretici)
    def sarili(motor_results, out_path=None, lang=None):
        with dil_baglami(VARSAYILAN_DIL if lang is None else lang):
            return uretici(motor_results, out_path)
    return sarili


def _num(v, fb):
    """Sonlu sayı ya da ``fb`` yedeği — kural merkezden (OH-D27-11)."""
    return finite_number(v, fb)


class DrawingGeometryError(ValueError):
    """İmalat çizimi için zorunlu ölçü çözülemedi — çizim ÜRETİLMEZ."""


#: Ölçüsü çözülemeyen satırların çizimde ve tabloda göründüğü metin.
NOT_RESOLVED = 'NOT AVAILABLE FROM THE ANALYSIS'

# ---------------------------------------------------------------------------
# ÖH Z5S / defter P9B2-22, -28, -29: çizimin BEYAN ETMEDİĞİ üreteç kararları
# ---------------------------------------------------------------------------
#: Grain'in eksenel konumu (katı motorda) bir ÜRETEÇ YERLEŞİM kuralıdır.
#: ÖH V3 CAD A2 · H7: sabitler ARTIK burada yeniden YAZILMAZ — bu modül
#: STEP ve STL ile aynı tek tanımı (``cad_visualization``) okur; kural da
#: aynı fonksiyondur (``grain_axial_layout_mm``). Eskiden buradaki kopya
#: yığın boyunu (segment araları) görmüyordu ve çizim 1,4 mm farklı yerdeydi.
from hrma.export.cad_visualization import (  # noqa: E402,F401
    GRAIN_AXIAL_MIN_SLACK_MM, GRAIN_AXIAL_POSITION_FRACTION)
from hrma.export.motor_geometry import (  # noqa: E402
    EXPORT_AXIS, EXPORT_AXIS_NOTE)
#: Eksen sözleşmesi (P9B2-28). ÖH V3 CAD A2 (A1 devri D-A2-4): bu metin ÖH
#: D26'dan beri YANLIŞTI — "the STL meshes ... are built about +Z - rotate
#: them 90 deg about Y" diyordu, oysa D26 STL paketini dosyaya yazarken +X'e
#: çeviriyor (``cad_visualization.export_stl_files``). İmalat çizimindeki
#: künye artık tek kaynaktan (``motor_geometry.EXPORT_AXIS_NOTE``) kurulur.
AXIS_CONVENTION_NOTE = (
    'AXIS CONVENTION: ' + EXPORT_AXIS_NOTE[len('axis convention: '):]
    + ' This drawing uses the same axis (+' + EXPORT_AXIS + ', left to '
    'right).')
#: PDF ölçü tablosunun eksen satırı — aynı tek kaynaktan.
AXIS_CONVENTION_ROW = (
    'motor axis = +' + EXPORT_AXIS + ' in this drawing, in the STEP solids '
    'and in the STL files (x = 0 at the injector face)')


#: V301 CAD-2 kalem 6: DXF lüle dış duvarının katmanı. Kamara dış duvarı
#: ``OUTLINE``da kalır (``WALL THICKNESS`` ölçüsü ve bekçileri o katmanın
#: kamaraya ait olduğunu okur); lüle duvarı ayrı katmanda çizilir.
DXF_NOZZLE_WALL_LAYER = 'NOZZLE_WALL'
#: V301 CAD-2 kalem 8: iki katmanlı rejeneratif cidarın katman sınırları
#: (astar dış yüzü = kanal tabanı; kanal katmanı dış yüzü = dış kabuk iç yüzü).
DXF_WALL_LAYERS_LAYER = 'WALL_LAYERS'


#: Ablatif astar kesimlerinin DXF katmanı (yalnız ablatif sıvıda).
DXF_LINER_LAYER = 'ABLATIVE_LINER'


def _nozzle_wall_note_dxf(profile):
    """DXF lüle et satırı (V301 CAD-2 kalem 6) — çizilen duvarın kaynağı.

    ``profile``: ``cad_visualization.nozzle_wall_profile(..., unit='mm')``.
    Satır ``NOZZLE WALL:`` ile başlar (bekçi önekiyle bulur) ve
    ``WALL THICKNESS`` ile BAŞLAMAZ (kardeş bekçi o önekten kamara cidarını
    okur).
    """
    design = profile['wall_design']
    return ('NOZZLE WALL: outer profile DRAWN in this view on layer '
            f"{DXF_NOZZLE_WALL_LAYER} (outer = inner contour + "
            f"{profile['wall']:.2f} mm at the same axial stations, "
            'cad_visualization.nozzle_wall_profile - the same profile the '
            'STEP and STL nozzle solids use); wall source: '
            f"{design['source']}. The WALL THICKNESS dimension above belongs "
            'to the chamber only')


def _nozzle_wall_note(motor_results, plan):
    """Ölçü tablosunun lüle eti satırı: çizilen et ve kaynağı.

    Kanallı motorda lüle ayrı parça değildir (astar ve ceket çıkışa kadar
    tek parçadır); et onların satırındadır."""
    from hrma.export.cad_visualization import _nozzle_wall_design
    if not plan['parts']:
        return 'not drawn: the chamber wall is not published'
    if not any(p['role'] == 'nozzle_housing' for p in plan['parts']):
        return ('no separate nozzle part: the channelled liner and the jacket '
                'run in one piece to the nozzle exit')
    design = _nozzle_wall_design(motor_results)
    return (f"{design['thickness_m'] * 1000.0:.2f} mm, drawn in this "
            f"drawing and in the STEP and STL files [{design['source']}]")


def _grain_layout(motor_results, chamber_length_mm, grain_length_mm):
    """Tane yığını planı + ön yüz — STEP ve STL ile TEK kaynak.

    ÖH V3 CAD A1 · H3 / A2 · H7. Döner ``(yığın, yerleşim)``:
    ``cad_visualization.grain_stack_plan`` (segment sayısı, boyu, boşluğu)
    ve ``grain_axial_layout_mm`` (çözücü konumu ya da beyanlı üreteç
    kuralı). Yayımlanan düzen çizilemiyorsa çizim de ÜRETİLMEZ
    (``DrawingGeometryError``; uç 422 ``incomplete_export_inputs`` verir).
    """
    from hrma.export.cad_visualization import (
        GrainLayoutError, grain_axial_layout_mm, grain_stack_plan)
    yigin = grain_stack_plan(motor_results, grain_length_mm)
    try:
        yer = grain_axial_layout_mm(motor_results, chamber_length_mm,
                                    yigin['stack_mm'])
    except GrainLayoutError as hata:
        raise DrawingGeometryError(str(hata)) from hata
    return yigin, yer


def _grain_section_gate(motor_results, artefact):
    """ÖH V3 CAD A2 · H1 — çizilemeyen tane kesiti çizime de girmez.

    Uç kapısı (app.py) aynı hükmü 422 + i18n ile verir; bu, uçtan geçmeyen
    doğrudan çağrılar için ikinci kapıdır (``step_export`` ile aynı).
    """
    from hrma.export.cad_visualization import (
        grain_gate_message, grain_section_refusals)
    red = grain_section_refusals(motor_results)
    if red:
        raise DrawingGeometryError(grain_gate_message(red, artefact))


def _nozzle_angle_source(motor_results):
    """Lüle açılarının KAYNAK beyanı — çözücünün kendi alanından.

    ÖH Z5S / defter P9B2-10. Ölçüldü (27 Ağustos 2026, Ø100 mm katı motor):
    çözücü ``nozzle_angles['angles_source'] = 'conical_default_30_15'``
    yayımlıyor, yani "bu 30°/15° bir ÜRETEÇ VARSAYIMIDIR, kullanıcı girdisi
    değildir" diyor. İmalat çizimi bu beyanı düşürüp yalnız
    ``conical; conv 30.0 deg, div 15.0 deg`` basıyordu — imalatçı, açının
    tasarım kararı mı yoksa varsayılan mı olduğunu göremiyordu.

    Künye KAZANILIR: beyan varsa aynen taşınır, "default" diyorsa okuyucuya
    açıkça söylenir, hiç beyan yoksa "kullanıcı girdisi" İDDİA EDİLMEZ.
    """
    angles = (motor_results or {}).get('nozzle_angles') or {}
    declared = angles.get('angles_source')
    if not isinstance(declared, str) or not declared.strip():
        return ('angle source NOT STATED by this analysis run (no '
                'nozzle_angles.angles_source)')
    declared = declared.strip()
    if 'default' in declared.lower():
        return (f'angles_source = "{declared}" - GENERATOR DEFAULT angles, '
                'NOT a user input and NOT an optimised contour')
    return f'angles_source = "{declared}"'


def _nozzle_div_angle_meaning(noz_type):
    """``div`` sütununun o lüle ailesinde NE ANLAMA geldiğini söyler.

    ÖH D15 (defter P9B2-09): çan lülede ıraksak açı sabit değildir; tablodaki
    sayı BOĞAZ açısıdır ve çıkışta açı küçülür. Aynı ayrım CAD sözlüğünde
    ``divergence_angle_meaning`` alanında zaten yayımlanıyordu; imalat
    çiziminde yoktu.
    """
    from hrma.export.cad_visualization import _nozzle_family
    if _nozzle_family(noz_type) == 'bell':
        return 'throat angle; the wall angle decreases toward the exit'
    return 'constant half angle'


def _nozzle_angle_source_tag(motor_results):
    """Açı satırının yanına basılan KISA künye.

    Uzun beyan ayrı bir tablo satırında yaşar; buradaki kısa etiket sayının
    TAM YANINDA durur, çünkü imalatçının gördüğü ilk şey sayıdır. Etiket
    bilerek kısa tutulur (<= 22 karakter): tablo satırı sarmalanırsa
    kendisinden sonraki satırların yaprak dağılımı kayar ve kardeş bekçiler
    başka yaprağa bakmaya başlar.
    """
    angles = (motor_results or {}).get('nozzle_angles') or {}
    declared = angles.get('angles_source')
    if not isinstance(declared, str) or not declared.strip():
        return '[SOURCE NOT STATED]'
    declared = declared.strip()
    if 'default' in declared.lower():
        return '[GENERATOR DEFAULT]'
    return '[src: ' + declared[:14] + ']'


def _motor_claims_injector(motor_results):
    """Bu sonuç bir enjektör parçası İDDİA EDİYOR mu?

    ÖH Z5S / defter P9B2-30. Katı motorda enjektör YOKTUR; buna rağmen çizim
    paketi her koşuda "SHEET 2 - INJECTOR FACE PATTERN" yaprağını basıyor ve
    üzerine ``Injector render failed: ... (injector_design missing)`` yazıyordu
    (ölçüldü, Ø100 mm katı motor). Bu bir HATA değil, OLMAYAN bir parçadır:
    hata mesajı basmak yerine yaprak hiç üretilmez.

    Kapı ``step_export.generate_step_assembly`` ile AYNI soruyu sorar (sonuç
    bir enjektör bloğu taşıyor mu) — böylece aynı koşuda STEP'te plaka varken
    çizimde yaprak eksik (ya da tersi) olamaz. Blok BOŞ olsa bile iddia
    sayılır: o hâlde plan gerçekten çözülemedi demektir ve yaprak, dürüst
    başarısızlık notuyla basılır.
    """
    md = motor_results or {}
    return any(isinstance(md.get(key), dict)
               for key in ('injector_design', 'injector', 'injector_results'))


def _prepare(motor_results):
    """Girdiyi METRE'ye indirger ve çizim ölçülerini (mm) çıkarır.

    Faz 5B / H4-1 ve H4-2. İki ayrı kusur burada kapanır:

    * Birim: ``_dims_mm`` girdiyi KOŞULSUZ metre kabul edip 1000 ile
      çarpıyordu. Ölçüldü (HEAD 9d3728e): ``/calculate_solid`` yanıtı
      doğrudan verilince ``Ø_chamber = 100000.0 mm`` (gerçek 100.0),
      ``Ø_throat = 47927.25 mm`` (gerçek 47.93); sıvıda kamara 99192.1 mm
      iken boğaz/çıkış doğruydu — tek çizimde iki farklı ölçek. Artık birim
      ``motor_geometry.normalise_export_geometry`` ile AÇIKÇA çözülür ve
      nozul konturu da aynı normalize sözlükten örneklenir (kontur
      örnekleyicisi de metre bekliyor: ölçüldü, ham katı girdide z aralığı
      0..174 848 mm çıkıyordu).
    * Grain: eski kod grain boyu/portu için SABİT YEDEK taşıyordu
      (0.24 m / 0.03 m / 0.05 m). Sıvı çift yakıtlı motorda grain YOKTUR;
      yedekler devreye girip imalat çizimine 240 mm boyunda, Ø30→50 mm
      portlu UYDURMA bir katı yakıt bloğu koyuyordu. Artık grain yalnız
      sonuçta gerçekten varsa çizilir.

    Döner: ``(normalize_motor_data, dims)``.
    """
    from hrma.export.motor_geometry import normalise_export_geometry

    md, report = normalise_export_geometry(motor_results)

    def mm(key):
        """Metre alanını mm'ye çevirir; kapı merkezden (OH-D27-11)."""
        f = finite_positive(md.get(key))
        return None if f is None else f * 1000.0

    grain = report['grain']
    dims = {
        'L': mm('chamber_length'),
        'D_ch': mm('chamber_diameter'),
        'd_t': mm('throat_diameter'),
        'd_e': mm('exit_diameter'),
        'eps': _num(md.get('expansion_ratio'), None),
        'grain': ({'L_g': grain['length'] * 1000.0,
                   'd_p0': grain['port_initial'] * 1000.0,
                   'd_pf': (grain['port_final'] * 1000.0
                            if grain['port_final'] is not None else None),
                   'source': grain['source']}
                  if grain is not None else None),
        'grain_reason': report['grain_reason'],
        'units': report['fields'],
    }
    return md, dims


def _dims_mm(motor_results):
    """Çizimlerde kullanılan ana boyutları (mm) tek yerden çıkarır.

    Çözülemeyen ölçü ``None`` döner — uydurma yedek ÜRETİLMEZ. Grain verisi
    yoksa ``dims['grain'] is None`` ve ``dims['grain_reason']`` nedeni söyler.
    """
    return _prepare(motor_results)[1]


def _mm_text(value, pattern='{:.1f}'):
    """Ölçüyü 'x.x mm' olarak yazar; çözülemediyse açık beyan basar."""
    if value is None:
        return NOT_RESOLVED
    return pattern.format(value) + ' mm'


def _unit_note(units):
    """Alan-başına birim çözümünü tek satırlık beyana çevirir."""
    labels = {
        'motor_geometry': 'normalised motor_geometry (SI)',
        'declared:m': 'declared m',
        'declared:mm': 'declared mm',
        'si': 'inferred m',
        'mm': 'inferred mm',
        'missing': 'not available',
    }
    seen = []
    for key in ('chamber_diameter', 'chamber_length', 'throat_diameter',
                'exit_diameter'):
        src = units.get(key)
        if src is None:
            continue
        text = labels.get(src, src)
        if text not in seen:
            seen.append(text)
    if not seen:
        return NOT_RESOLVED
    return ('all dimensions printed in mm; input resolved as '
            + ', '.join(seen))


def _require_drawable(dims):
    """Kamara çapı/boyu olmadan imalat çizimi üretilmez (fail-closed)."""
    missing = [name for name, key in (('chamber_diameter', 'D_ch'),
                                      ('chamber_length', 'L'))
               if dims[key] is None]
    if missing:
        raise DrawingGeometryError(
            'cannot draw a manufacturing view without ' + ' and '.join(missing)
            + '; the analysis result does not carry it (checked '
              'motor_geometry, the declared length_units and the top-level '
              'fields). Run the analysis again instead of receiving a drawing '
              'built from generator defaults.')


class DrawingRendererUnavailable(RuntimeError):
    """Teknik çizim sayfası ÇİZİLEMEDİ: grafik çizici yok / zaman aşımı.

    ÖH D16 / P16B4-16. ÖLÇÜLDÜ (taban 6fde52b, aynı İYİ gövde, aynı uç):

        kaleido sağlam  -> HTTP 200, 129.300 B, 3 sayfa, kesit ÇİZİLİ
        kaleido bozuk   -> HTTP 200,   5.122 B, 3 sayfa, kesit YOK  (25x)

    Bozuk koşumda belge içine ``Cross-section render failed: ...`` notu
    DÜŞÜYOR (bu iyi ve korunur) — ama dosya yine "teknik çizim PDF'i" adıyla,
    HTTP 200 ile, başarılı bir indirme olarak iniyordu. Beyan kusuru
    gidermez: çizimi olmayan bir çizim paketi YAYIMLANMAZ. Süreç bir kez
    düştükten sonra ömrü boyunca bozuk kaldığı için kullanıcı "tekrar dene"
    ile de düzeltemiyordu; sessiz 5 KB yerine adı konmuş bir hata gerekir.
    """


# ---------------------------------------------------------------------------
# ÇİZİM MOTORU (CV-8, 23 Ara 2026): plan profilinden yaprak -> PDF ve DXF
# ---------------------------------------------------------------------------
# Her yaprak bir kez kurulur (kâğıt mm'si, A3 yatay) ve iki yazıcıya gider:
# PDF vektör olarak kâğıt ölçeğinde, DXF 1:1 gerçek ölçüde (çerçeve ölçek
# kadar büyütülür, ölçüler DIMENSION varlığıdır). Çizgilerin hepsi CAD
# planının profilidir; STEP ve STL'nin kurulduğu kayıtlarla aynıdır.

#: Kâğıt (ISO 216 A3 yatay) ve çerçeve payları (ISO 5457: sol 20, öteki 10).
SHEET_W_MM, SHEET_H_MM = 420.0, 297.0
FRAME = (20.0, 10.0, 410.0, 287.0)
#: Yazı yükseklikleri [mm] (ISO 3098-1 dizisi: 2,5 / 3,5 / 5).
TEXT_SMALL, TEXT_H, TEXT_TITLE = 2.5, 3.5, 5.0
#: Büyük harf yüksekliğinin yazı puntosuna oranı (DejaVu Sans: 0,729).
CAP_RATIO = 0.729
#: Çizgi kalınlıkları [mm] (ISO 128-2: kalın 0,5, ince 0,25).
WIDE, NARROW = 0.5, 0.25
#: Ok boyu [mm], ölçü sırası aralığı ve çizimden ilk uzaklık (ISO 129-1).
ARROW, DIM_STEP, DIM_FIRST = 3.0, 8.0, 10.0
#: Ölçü yazısının ölçü çizgisinden yüksekliği [mm].
DIM_TEXT_GAP = 1.2
#: Tercih edilen ölçekler: 1 mm kâğıt = kaç mm motor (ISO 5455; 2,5 ara ölçek).
SCALES = (0.02, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 2.5, 5.0, 10.0, 20.0, 50.0,
          100.0)
#: Yazıların arasında kalması gereken en az boşluk [mm].
TEXT_CLEARANCE = 0.4

#: Yaprak katmanı -> (DXF katmanı, renk, çizgi tipi, kalınlık).
SHEET_LAYERS = {
    'outline': ('PARTS', 7, 'CONTINUOUS', WIDE),
    'edge': ('EDGES', 8, 'CONTINUOUS', NARROW),
    'hatch': ('HATCH', 8, 'CONTINUOUS', 0.13),
    'center': ('AXES', 3, 'CENTER', NARROW),
    'dim': (DXF_DIMENSION_LAYER, 2, 'CONTINUOUS', NARROW),
    'note': ('NOTES', 7, 'CONTINUOUS', NARROW),
    'frame': ('FRAME', 7, 'CONTINUOUS', WIDE),
}
#: Uzun künye satırlarının katmanı: dosyada durur, çizimde kapalıdır.
DXF_PROVENANCE_LAYER = 'TEXT'

#: Tarama: rol -> (açı°, aralık mm, çapraz mı). Metal parçalar komşusundan
#: ayrılsın diye sırayla yön değiştirir.
HATCH_OF_ROLE = {'propellant': (0.0, 2.4, True), 'thermal': (45.0, 1.4, True)}
METAL_HATCH = ((45.0, 2.6, False), (135.0, 2.6, False), (45.0, 1.7, False),
               (135.0, 1.7, False))

#: Parça adları (TR, EN); listede olmayan ad plan adıyla yazılır.
PART_NAMES = {
    'case_tube': ('Gövde borusu', 'Case tube'),
    'forward_closure': ('Ön kapak', 'Forward closure'),
    'injector_plate': ('Enjektör plakası', 'Injector plate'),
    'injector_face_plate': ('Enjektör plakası', 'Injector plate'),
    'chamber_liner_pre': ('Ön oda astarı', 'Pre-chamber liner'),
    'chamber_liner_post': ('Arka oda astarı', 'Post-chamber liner'),
    'fuel_grain': ('Yakıt bloğu', 'Fuel grain'),
    'grain_segment': ('Yakıt dilimi', 'Grain segment'),
    'liner_tube': ('Astar borusu', 'Liner tube'),
    'insulation_tube': ('Yalıtım borusu', 'Insulation tube'),
    'nozzle_housing': ('Nozul gövdesi', 'Nozzle housing'),
    'chamber_liner_wall': ('Oda cidarı', 'Chamber wall'),
    'ablative_liner_chamber': ('Astar, oda', 'Liner, chamber'),
    'ablative_liner_convergent': ('Astar, yakınsak', 'Liner, convergent'),
    'ablative_liner_throat': ('Astar, boğaz', 'Liner, throat'),
    'ablative_liner_divergent': ('Astar, ıraksak', 'Liner, divergent'),
    'cooling_jacket': ('Soğutma ceketi', 'Cooling jacket'),
    'pintle_post': ('Pintle direği', 'Pintle post'),
}


#: Dilsiz çağrının yazılarını değiştirmeyen Türkçe adlar: Türkçe belgede
#: ``PART_NAMES``te olmayan parça ve paket README'sindeki çizilmeyen parçalar.
PART_NAMES_TR = {
    'ablative_liner': 'Ablatif astar',
    'aft_closure_nozzle_retainer': 'Arka kapak ve nozul tutucu',
    'aft_flange_nozzle_retainer': 'Arka flanş ve nozul tutucu',
    'aft_insulation': 'Arka yalıtım',
    'closure_bolts': 'Kapak cıvataları',
    'coolant_manifolds': 'Soğutucu manifoldları',
    'forward_insulation': 'Ön yalıtım',
    'fuel_manifold_ring': 'Yakıt manifold halkası',
    'head_and_nozzle_flanges': 'Kafa ve nozul flanşları',
    'igniter': 'Ateşleyici',
    'igniter_port': 'Ateşleyici girişi',
    'mount_gimbal_flange': 'Bağlantı ve gimbal flanşı',
    'nozzle_entry_liner': 'Nozul giriş astarı',
    'oring_seals': 'O-ring contalar',
    'oring_seals_and_bolts': 'O-ring contalar ve cıvatalar',
    'oxidizer_inlet_port': 'Oksitleyici girişi',
    'oxidizer_manifold_dome': 'Oksitleyici manifold kubbesi',
    'propellant_inlets': 'İtici girişleri',
    'regen_channels': 'Soğutma kanalları',
    'retaining_ring': 'Tutma segmanı',
    'throat_insert': 'Boğaz parçası',
}


def part_name_tr(name):
    """Parçanın Türkçe belgedeki adı; adı bilinmeyen parça plan adıyla."""
    return PART_NAMES_TR.get(name) or part_title(name)[0]


def part_title(name):
    """Plan adı -> (TR, EN). Dilim adındaki sıra korunur."""
    m = re.match(r'^(.*?)_(\d+)_of_(\d+)$', name)
    tr, en = PART_NAMES.get(m.group(1) if m else name,
                            (name.replace('_', ' '),) * 2)
    return ((f'{tr} {m.group(2)}/{m.group(3)}',
             f'{en} {m.group(2)}/{m.group(3)}') if m else (tr, en))


def _text_width(metin, yukseklik, kalin=False):
    """Yazının kâğıttaki genişliği [mm] (iki yazıcı da aynı yazı tipi)."""
    from reportlab.pdfbase import pdfmetrics
    from hrma.export.pdf_generator import (
        RAPOR_YAZI_TIPI, RAPOR_YAZI_TIPI_KALIN, rapor_yazi_tiplerini_kaydet)
    rapor_yazi_tiplerini_kaydet()
    return pdfmetrics.stringWidth(
        metin, RAPOR_YAZI_TIPI_KALIN if kalin else RAPOR_YAZI_TIPI,
        yukseklik / CAP_RATIO)


def _mm_label(v):
    """Ölçü sayısı: 0,01 mm çözünürlük, sondaki sıfırlar atılır."""
    return olcu_metni(f'{v:.2f}'.rstrip('0').rstrip('.'))


class DrawingSheet:
    """Tek yaprak: kâğıt mm'sinde çizim ögeleri + ölçüler.

    ``den``: ölçek paydası (motor mm / kâğıt mm). ``origin``: motor
    çerçevesinin (0, 0) noktasının kâğıttaki yeri; DXF aynı noktayı
    çizimin sıfırına koyar."""

    def __init__(self, title, den, origin):
        self.title = title                  # (TR, EN)
        self.den = float(den)
        self.origin = origin
        self.items = []
        self.texts = []                     # yerleşim denetimi için kutular
        self.problems = []

    # -- koordinat -----------------------------------------------------
    def P(self, x, y):
        return (self.origin[0] + x / self.den, self.origin[1] + y / self.den)

    # -- ögeler --------------------------------------------------------
    def poly(self, pts, layer='outline', closed=False):
        self.items.append(('poly', layer, [self.P(*p) for p in pts], closed))

    def paper_line(self, p, q, layer='note'):
        self.items.append(('poly', layer, [p, q], False))

    def circle(self, c, r, layer='outline'):
        self.items.append(('circle', layer, self.P(*c), r / self.den))

    def hatch(self, region, spec):
        """Bölgenin (shapely, motor mm) tarama çizgileri."""
        self.items.append(('lines', 'hatch', [
            (self.P(*a), self.P(*b)) for a, b in _hatch_lines(
                region, spec, self.den)]))

    def text(self, x, y, metin, h=TEXT_H, anchor='l', bold=False,
             layer='note', check=True):
        """Kâğıt koordinatında yazı; ``anchor``: l, c, r (taban çizgisi)."""
        w = _text_width(metin, h, bold)
        x0 = x - {'l': 0.0, 'c': w / 2.0, 'r': w}[anchor]
        self.items.append(('text', layer, (x0, y), metin, h, bold))
        if check:
            self.texts.append((x0, y - 0.25 * h, x0 + w, y + h, metin))

    # -- ölçüler -------------------------------------------------------
    def dim(self, p1, p2, base, vertical, label, text_at):
        """Doğrusal ölçü. ``p1``, ``p2``: motor mm; ``base``: ölçü çizgisinin
        kâğıttaki yeri (yatayda y, düşeyde x); ``text_at``: yazının kâğıttaki
        orta noktası (taban çizgisi)."""
        a, b = self.P(*p1), self.P(*p2)
        self.items.append(('dim', 'dim', p1, p2, a, b, base, vertical, label,
                           text_at))
        w = _text_width(label, TEXT_H)
        x, y = text_at
        self.texts.append((x - w / 2.0, y - 0.25 * TEXT_H, x + w / 2.0,
                           y + TEXT_H, label))

    def leader(self, target, elbow, metin, side):
        """Gösterme çizgisi: ok ``target``ta (motor mm), yazı ``elbow``da."""
        t = self.P(*target)
        w = _text_width(metin, TEXT_H)
        self.items.append(('leader', 'dim', t, elbow,
                           (elbow[0] + (w + 1.0) * side, elbow[1])))
        self.text(elbow[0] + 0.5 * side, elbow[1] + 1.0, metin,
                  anchor='l' if side > 0 else 'r', layer='dim')

    # -- denetim -------------------------------------------------------
    def overlaps(self):
        """Birbirine değen ya da çerçeveyi aşan yazılar (boş = temiz)."""
        out = list(self.problems)
        t = self.texts
        for i, a in enumerate(t):
            if (a[0] < FRAME[0] or a[1] < FRAME[1] or a[2] > FRAME[2]
                    or a[3] > FRAME[3]):
                out.append(('outside_frame', a[4], None))
            for b in t[i + 1:]:
                if (min(a[2], b[2]) - max(a[0], b[0]) > -TEXT_CLEARANCE
                        and min(a[3], b[3]) - max(a[1], b[1])
                        > -TEXT_CLEARANCE):
                    out.append(('texts_overlap', a[4], b[4]))
        return out


def _hatch_lines(region, spec, den):
    """Taranan bölgenin çizgileri (motor mm); aralık kâğıt mm'sidir."""
    from shapely.geometry import LineString
    aci, aralik, capraz = spec
    out = []
    x0, y0, x1, y1 = region.bounds
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    R = 0.5 * float(np.hypot(x1 - x0, y1 - y0))
    for a in ([aci, aci + 90.0] if capraz else [aci]):
        c, s = np.cos(np.radians(a)), np.sin(np.radians(a))
        d = aralik * den
        # Aynı parçanın bütün bölgeleri aynı fazda taranır.
        ref = -cx * s + cy * c
        k0 = int(np.ceil((ref - R) / d))
        for k in range(k0, int(np.floor((ref + R) / d)) + 1):
            t = k * d - ref
            ox, oy = cx - t * s, cy + t * c
            kes = region.intersection(LineString(
                [(ox - R * c, oy - R * s), (ox + R * c, oy + R * s)]))
            for g in getattr(kes, 'geoms', [kes]):
                if g.geom_type == 'LineString' and g.length > 0:
                    out.append((g.coords[0], g.coords[-1]))
    return out


# -- plan -> kesit bölgeleri -------------------------------------------------
class SectionPart:
    """Kesit düzlemindeki parça: üst ve alt yarı bölgeleri (shapely)."""

    def __init__(self, record, number, spec):
        from shapely.geometry import Polygon
        self.record, self.number, self.spec = record, number, spec
        #: Kesilen deliklerin ``(x0, x1, halka yarıçapı, çap, işaret)``ı.
        self.bores = []
        geo = record['geometry']
        ust = Polygon([(x, r) for x, r in geo['profile_rz_mm']]).buffer(0)
        self.envelope = ust
        self.channel = None
        alt = ust
        if geo['kind'] == 'channel_array':
            k = geo['channels']
            taban = [tuple(p) for s in k['floor_segments']
                     for p in s['points']]
            tavan = ust.bounds[3] + 1.0
            self.channel = Polygon(taban + [
                (taban[-1][0], tavan), (taban[0][0], tavan)]).buffer(
                    0).intersection(ust)
            ust = ust.difference(self.channel)
            # Alt yarıda (180°) kesit düzlemi kanala mı kaburgaya mı denk
            # geliyor: en yakın kanalın düzlemden yanal uzaklığı.
            adim = 360.0 / k['count']
            sapma = abs((180.0 - k['phase_deg'] + adim / 2.0) % adim
                        - adim / 2.0)
            r_min = min(p[1] for p in taban)
            if r_min * np.sin(np.radians(sapma)) < k['width_mm'] / 2.0:
                alt = ust
        elif geo['kind'] == 'extrude_section':
            alt = ust = self._ports(geo, ust)
        for h in geo.get('holes') or ():
            if h.get('incline_deg'):
                continue        # eğik delik kesitte elips olur; yüzde gösterilir
            for yari, acilar in (('ust', 0.0), ('alt', 180.0)):
                ofset = min(abs((acilar - h.get('phase_deg', 0.0)
                                 - 360.0 * i / h['n'] + 180.0) % 360.0
                                - 180.0) for i in range(h['n']))
                if ofset > 1e-6:
                    continue
                from shapely.geometry import box
                b = self.envelope.bounds
                self.bores.append((b[0], b[2], h['ring_r_mm'], h['d_mm'],
                                   1.0 if yari == 'ust' else -1.0))
                delik = box(b[0] - 1.0, h['ring_r_mm'] - h['d_mm'] / 2.0,
                            b[2] + 1.0, h['ring_r_mm'] + h['d_mm'] / 2.0)
                if yari == 'ust':
                    ust = ust.difference(delik)
                else:
                    alt = alt.difference(delik)
        self.upper, self.lower = ust, alt

    @staticmethod
    def _ports(geo, zarf):
        """Dairesel olmayan port: +Y ışını boyunca dolu yarıçap aralığı."""
        from shapely.geometry import LineString, Point, Polygon, box
        from shapely.ops import unary_union
        out = zarf
        for port in geo['ports']:
            sekil = unary_union([
                Point(*q['center_mm']).buffer(q['r_mm'], 256)
                if q['type'] == 'circle' else Polygon(q['points_mm'])
                for q in port['primitives']])
            isin = sekil.intersection(LineString(
                [(0.0, 0.0), (geo['outer_radius_mm'], 0.0)]))
            for g in getattr(isin, 'geoms', [isin]):
                if g.is_empty or g.geom_type != 'LineString':
                    continue
                r0, _y, r1, _y = g.bounds
                out = out.difference(box(port['x0_mm'], r0, port['x1_mm'],
                                         r1))
        return out


def _section_parts(plan):
    parcalar, metal = [], 0
    for i, p in enumerate(plan['parts'], 1):
        spec = HATCH_OF_ROLE.get(p['role'])
        if spec is None:
            spec = METAL_HATCH[metal % len(METAL_HATCH)]
            metal += 1
        parcalar.append(SectionPart(p, i, spec))
    return parcalar


def _draw_bores(sheet, part, dx=0.0):
    """Kesilen deliğin arkada görünen ağız kenarları ve ekseni."""
    for x0, x1, r, d, s in part.bores:
        for x in (x0, x1):
            sheet.poly([(x + dx, s * (r - d / 2.0)),
                        (x + dx, s * (r + d / 2.0))], 'edge')
        pay = 2.5 * sheet.den
        sheet.poly([(x0 + dx - pay, s * r), (x1 + dx + pay, s * r)],
                   'center')


def _polygons(g):
    if g.is_empty:
        return []
    return [q for q in getattr(g, 'geoms', [g]) if q.geom_type == 'Polygon'
            and q.area > 1e-9]


def _draw_section(sheet, parts, window=None):
    """Tam kesit: tarama, parça çevreleri, arkadaki kenarlar, eksen.

    ``window``: ``(x0, x1)`` verilirse o aralık çizilir ve kesik uçlar
    kırık çizgiyle kapanır."""
    from shapely.geometry import box
    from shapely.ops import unary_union
    kirp = None
    if window:
        R = max(p.envelope.bounds[3] for p in parts) + 1.0
        kirp = box(window[0], -R, window[1], R)
    gorunen = []
    for p in parts:
        for bolge, s in ((p.upper, 1.0), (p.lower, -1.0)):
            if kirp is not None:
                bolge = bolge.intersection(kirp)
            for q in _polygons(bolge):
                ayna = [(x, s * r) for x, r in q.exterior.coords]
                from shapely.geometry import Polygon
                yuz = Polygon(ayna, [[(x, s * r) for x, r in h.coords]
                                     for h in q.interiors])
                sheet.hatch(yuz, p.spec)
                sheet.poly(ayna[:-1], 'outline', closed=True)
                for h in q.interiors:
                    sheet.poly([(x, s * r) for x, r in h.coords][:-1],
                               'outline', closed=True)
        if kirp is None or p.envelope.within(kirp):
            _draw_bores(sheet, p)
        gorunen.append(p.envelope if kirp is None
                       else p.envelope.intersection(kirp))
    # Kesit düzleminin arkasında görünen çember kenarları: iç konturun
    # basamakları eksenin iki yanını birleştirir.
    birlik = unary_union([g for g in gorunen if not g.is_empty])
    for x, r in _inner_steps(birlik):
        if r > 0.0 and not (window and any(
                abs(x - xk) < 1e-6 and p.envelope.bounds[0] < xk - 1e-6
                and p.envelope.bounds[2] > xk + 1e-6
                for xk in window for p in parts)):
            sheet.poly([(x, r), (x, -r)], 'edge')
    x0, _r0, x1, r1 = birlik.bounds
    pay = 5.0 * sheet.den
    sheet.poly([(x0 - pay, 0.0), (x1 + pay, 0.0)], 'center')
    if window:
        for xk in window:
            if any(p.envelope.bounds[0] < xk - 1e-6
                   and p.envelope.bounds[2] > xk + 1e-6 for p in parts):
                r_kesik = max(q.bounds[3] for p in parts for q in _polygons(
                    p.envelope.intersection(box(xk - 1e-3, 0.0, xk + 1e-3,
                                                1e5))))
                _break_line(sheet, xk, r_kesik)
    return birlik.bounds


def _break_line(sheet, x, r):
    """Kısmi görünüşün kesik ucu (ISO 128-3 zikzak)."""
    h = 3.0 * sheet.den
    z = 1.2 * sheet.den
    sheet.poly([(x, r + h), (x, h), (x - z, h / 3.0), (x + z, -h / 3.0),
                (x, -h), (x, -r - h)], 'edge')


def _inner_steps(birlik):
    """Gaz yolundaki basamaklar: ``[(x, küçük yarıçap)]``."""
    basamak = set()
    for q in _polygons(birlik):
        nok = list(q.exterior.coords)
        for (xa, ra), (xb, rb) in zip(nok, nok[1:]):
            if abs(xa - xb) <= 1e-6 and abs(ra - rb) > 1e-3:
                r = min(ra, rb)
                # Yalnız eksene bakan basamak: altında malzeme yoktur.
                from shapely.geometry import LineString
                if r > 1e-6 and not birlik.buffer(-1e-6).intersects(
                        LineString([(xa, 0.0), (xa, r - 1e-3)])):
                    basamak.add((round(xa, 6), round(r, 6)))
    return sorted(basamak)


def _fit_scale(genislik, yukseklik, w, h):
    """Görünüşü ``w x h`` mm kâğıda sığdıran en büyük standart ölçek."""
    gerek = max(genislik / w, yukseklik / h)
    return next((s for s in SCALES if s >= gerek), gerek)


def _scale_text(den):
    return (f'1:{_mm_label(den)}' if den >= 1.0
            else f'{_mm_label(1.0 / den)}:1')


# -- ölçü yerleşimi ----------------------------------------------------------
def _stack_dims(sheet, dims, base, vertical, sign):
    """Ölçüleri üst üste sıralara dizer; aynı sırada yazılar değmez.

    ``dims``: ``[(p1, p2, etiket)]`` (motor mm); ``base``: ilk sıranın kâğıt
    koordinatı; ``sign``: sıraların ilerlediği yön."""
    siralar = []
    e = 1 if vertical else 0
    for p1, p2, etiket in sorted(dims, key=lambda d: abs(d[0][e] - d[1][e])):
        a, b = sorted((sheet.P(*p1)[e], sheet.P(*p2)[e]))
        w = _text_width(etiket, TEXT_H)
        if vertical:
            # Yazı yatay durur ve ölçü çizgisinin yanındadır: sıra genişliği
            # yazı kadardır, bu yüzden her düşey ölçü kendi sırasını alır.
            siralar.append([(a, b, w)])
            yer = base + sign * sum(
                max(q[2] for q in s) + 6.0 for s in siralar[:-1])
            sheet.dim(p1, p2, yer, True, etiket,
                      (yer + sign * (w / 2.0 + 1.5), (a + b) / 2.0
                       - TEXT_H / 2.0))
            continue
        if b - a < w + 2 * ARROW + 1.0:     # sığmıyor: yazı sağ dışarıda
            orta = b + ARROW + 2.0 + w / 2.0
            aralik = (a - ARROW - 2.0, orta + w / 2.0 + 1.0)
        else:
            orta = (a + b) / 2.0
            aralik = (a - 1.0, b + 1.0)
        for i, s in enumerate(siralar):
            if all(aralik[0] > q[1] or aralik[1] < q[0] for q in s):
                break
        else:
            siralar.append([])
            i = len(siralar) - 1
        siralar[i].append(aralik)
        y = base + sign * DIM_STEP * i
        sheet.dim(p1, p2, y, False, etiket, (orta, y + DIM_TEXT_GAP))
    return len(siralar)


def _dim_label(plan_part, ad, onek=''):
    """``Ø103,23 [H]``: değer ve kaynak kısaltması plan kaydından."""
    from hrma.export.bom_export import source_tag
    d = (plan_part.get('dims') or {}).get(ad)
    if not isinstance(d, dict) or d.get('value') is None:
        return None
    return f"{onek}{_mm_label(d['value'])} [{source_tag(d.get('source'))}]"


def _part_by_role(plan, *roller):
    return next((p for p in plan['parts'] if p['role'] in roller), None)


# -- yapraklar ---------------------------------------------------------------
#: Balon okunun parça boyundaki yeri (oran), parça numarasına göre.
BALLOON_AT = (0.5, 0.28, 0.72, 0.4, 0.6)


def _balloons(sheet, parts, y, x_lo, x_hi):
    """Parça numaraları: üstte eşit aralıklı balonlar, oklar kesişmez."""
    hedef = []
    for p in parts:
        q = max(_polygons(p.upper), key=lambda g: g.area, default=None)
        if q is None:
            continue
        # İç içe uzun parçaların okları üst üste binmesin: her parça kendi
        # boyunun başka bir yerinden gösterilir.
        lo, _r, hi, _r1 = q.bounds
        n = q.intersection(_strip(lo + (hi - lo) * BALLOON_AT[
            p.number % len(BALLOON_AT)]))
        n = (max(_polygons(n), key=lambda g: g.area, default=q)
             .representative_point())
        hedef.append([n.x, n.y, p])
    hedef.sort(key=lambda h: (h[0], h[1]))
    n = len(hedef)
    if not n:
        return
    aralik = 11.0
    ist = [sheet.P(h[0], h[1])[0] for h in hedef]
    yer = list(ist)
    for i in range(1, n):
        yer[i] = max(yer[i], yer[i - 1] + aralik)
    kay = max(0.0, yer[-1] - x_hi)
    yer = [v - kay for v in yer]
    for i in range(n - 2, -1, -1):
        yer[i] = min(yer[i], yer[i + 1] - aralik)
    if yer[0] < x_lo:
        yer = [x_lo + aralik * i for i in range(n)]
    for (x, r, p), bx in zip(hedef, yer):
        t = sheet.P(x, r)
        sheet.items.append(('balloon', 'note', (bx, y), 4.2, t))
        sheet.text(bx, y - TEXT_H / 2.0, str(p.number), anchor='c',
                   bold=True)


def _parts_table(sheet, plan, liste, x, y_ust, satir=5.2):
    """Parça listesi: numara, ad (TR / EN), malzeme, kütle."""
    sutun = (0.0, 10.0, 78.0, 128.0, 150.0)
    baslik = ('No', _iki('Parça', 'Part'), _iki('Malzeme', 'Material'),
              _iki('Kütle', 'Mass') + ' [kg]')
    y = y_ust
    sheet.paper_line((x, y), (x + sutun[-1] + 14.0, y), 'frame')
    for i, b in enumerate(baslik):
        sheet.text(x + sutun[i] + 1.0, y - satir + 1.5, b, TEXT_SMALL,
                   bold=True)
    y -= satir
    sheet.paper_line((x, y), (x + sutun[-1] + 14.0, y), 'frame')
    for r in liste['rows'][:9]:
        hucre = (str(r['item']), part_name_tr(r['name'])
                 if etkin_dil() == 'tr' else ' / '.join(part_title(r['name'])),
                 cevir(r['material']) or '-',
                 '-' if r['mass_kg'] is None
                 else olcu_metni(f"{r['mass_kg']:.3f}"))
        for i, m in enumerate(hucre):
            sinir = sutun[i + 1] - sutun[i] - 1.5 if i < 3 else 20.0
            while _text_width(m, TEXT_SMALL) > sinir and len(m) > 3:
                m = m[:-2].rstrip() + '…' if not m.endswith('…') \
                    else m[:-2].rstrip() + '…'
            sheet.text(x + sutun[i] + 1.0, y - satir + 1.5, m, TEXT_SMALL)
        y -= satir
        sheet.paper_line((x, y), (x + sutun[-1] + 14.0, y), 'note')
    if len(liste['rows']) > 9:
        sheet.text(x + 1.0, y - satir + 1.5,
                   _iki(f"+{len(liste['rows']) - 9} parça, tam liste CSV'de",
                        'more in the CSV list'), TEXT_SMALL)


def _general_sheet(plan, parts, liste):
    """Yaprak 1: bütün motorun tam kesiti."""
    x0 = min(p.envelope.bounds[0] for p in parts)
    x1 = max(p.envelope.bounds[2] for p in parts)
    R = max(p.envelope.bounds[3] for p in parts)
    den = _fit_scale(x1 - x0, 2 * R, 240.0, 100.0)
    cx = 215.0 - (x0 + x1) / 2.0 / den
    if _part_by_role(plan, 'propellant') is None:
        # İç çap gaz yolunda ölçülür: solda tek, sağda iki ölçü sırası.
        cx -= 14.0
    s = DrawingSheet(('TAM KESİT', 'FULL SECTION'), den, (cx, 205.0))
    _draw_section(s, parts)
    y_ust, y_alt = 205.0 + R / den, 205.0 - R / den
    _balloons(s, parts, min(y_ust + 16.0, FRAME[3] - 8.0), FRAME[0] + 12.0,
              FRAME[2] - 12.0)
    # Boylar altta: kapak, kamara, nozul, toplam.
    kasa = _part_by_role(plan, 'case', 'jacket') or plan['parts'][0]
    kapak = _part_by_role(plan, 'closure')
    alt = []
    L = kasa['dims'].get('chamber_length_mm', {}).get('value')
    if L is not None:
        alt.append(((0.0, -R), (L, -R),
                    _dim_label(kasa, 'chamber_length_mm')))
        if x1 - L > 1e-6:
            alt.append(((L, -R), (x1, -R), f'{_mm_label(x1 - L)} [H]'))
    if kapak is not None:
        alt.append(((x0, -R), (0.0, -R), _dim_label(kapak, 'thickness_mm')))
    alt.append(((x0, -R), (x1, -R), f'{_mm_label(x1 - x0)} [H]'))
    _stack_dims(s, alt, y_alt - DIM_FIRST, False, -1.0)
    # Çaplar: solda kasa, sağda nozul çıkışı.
    D = kasa['dims'].get('bore_diameter_mm', {}).get('value')
    r_dis = (kapak or kasa)['bbox_mm']['r_mm'][1]
    sol = [((x0, -r_dis), (x0, r_dis), f'Ø{_mm_label(2 * r_dis)} [H]')]
    if D is not None and _part_by_role(plan, 'propellant') is None and L:
        # Boş kamarada iç çap gaz yolunun içinde ölçülür.
        etiket = _dim_label(kasa, 'bore_diameter_mm', 'Ø')
        x_ic = s.P(0.3 * L, 0.0)[0]
        s.dim((0.3 * L, -D / 2.0), (0.3 * L, D / 2.0), x_ic, True, etiket,
              (x_ic + 1.5 + _text_width(etiket, TEXT_H) / 2.0, 205.0 + 3.0))
    elif D is not None:
        sol.insert(0, ((0.0, -D / 2.0), (0.0, D / 2.0),
                       _dim_label(kasa, 'bore_diameter_mm', 'Ø')))
    _stack_dims(s, sol, s.P(x0, 0)[0] - DIM_FIRST, True, -1.0)
    luleli = next((p for p in plan['parts']
                   if 'exit_diameter_mm' in p['dims']), None)
    if luleli is not None:
        De = luleli['dims']['exit_diameter_mm']['value']
        _stack_dims(s, [((x1, -De / 2.0), (x1, De / 2.0), _dim_label(
            luleli, 'exit_diameter_mm', 'Ø')),
            ((x1, -R), (x1, R), f'Ø{_mm_label(2 * R)} [H]')][
                :2 if R > max(r_dis, De / 2.0) + 1e-6 else 1],
            s.P(x1, 0)[0] + DIM_FIRST, True, 1.0)
    for harf, x in _channel_stations(plan):
        r = max(p.envelope.intersection(_strip(x)).bounds[3] for p in parts
                if not p.envelope.intersection(_strip(x)).is_empty)
        for i in (1.0, -1.0):
            y = i * (r + 2.0 * den)
            s.items.append(('poly', 'frame', [
                s.P(x, y), s.P(x, y + i * 5.0 * den)], False))
        s.text(s.P(x, 0)[0] + 1.5, s.P(0, r)[1] + 3.0, harf, TEXT_H,
               bold=True)
    _parts_table(s, plan, liste, FRAME[0] + 5.0, 78.0)
    return s


def _strip(x):
    from shapely.geometry import box
    return box(x - 1e-3, 0.0, x + 1e-3, 1e5)


def _channel_stations(plan):
    """Kanal kesitlerinin harfi ve yeri: kamara ortası (C), boğaz (D)."""
    astar = next((p for p in plan['parts']
                  if p['geometry']['kind'] == 'channel_array'), None)
    if astar is None:
        return []
    k = astar['geometry']['channels']
    x_oda = 0.5 * (k['x_start_mm'] + min(
        k['x_end_mm'], astar['dims']['chamber_length_mm']['value']))
    return [('C', x_oda), ('D', _throat(astar)[0])]


def _throat(luleli):
    """Boğaz istasyonu: gaz yüzünün en küçük yarıçaplı noktası (x, r)."""
    return min(((x, r) for x, r in luleli['geometry']['profile_rz_mm']
                if r > 0.0), key=lambda p: p[1])


def _nozzle_sheet(plan, parts):
    """Yaprak 2: nozul kısmi kesiti, boğaz ve çıkış ölçüleri."""
    luleli = next((p for p in plan['parts']
                   if 'throat_diameter_mm' in p['dims']), None)
    if luleli is None:
        return None
    kasa = _part_by_role(plan, 'case', 'jacket')
    L = (kasa or luleli)['dims'].get('chamber_length_mm', {}).get('value')
    x1 = max(p.envelope.bounds[2] for p in parts)
    xt, rt = _throat(luleli)
    if L is None:
        L = luleli['bbox_mm']['x_mm'][0]
    x0 = L - 0.12 * (x1 - L)
    R = max(p.envelope.bounds[3] for p in parts)
    den = _fit_scale(x1 - x0, 2 * R, 230.0, 160.0)
    s = DrawingSheet(('AYRINTI A: NOZUL', 'DETAIL A: NOZZLE'), den,
                     (205.0 - (x0 + x1) / 2.0 / den, 175.0))
    _draw_section(s, parts, window=(x0, x1))
    y_alt = s.P(0.0, -R)[1]
    alt = [((L, -R), (x1, -R), f'{_mm_label(x1 - L)} [H]')]
    if xt - L > 1e-6:
        alt = [((L, -R), (xt, -rt), f'{_mm_label(xt - L)} [H]'),
               ((xt, -rt), (x1, -R), f'{_mm_label(x1 - xt)} [H]')] + alt
    _stack_dims(s, alt, y_alt - DIM_FIRST, False, -1.0)
    # Boğaz: ölçü çizgisi gaz yolunda, yazı eksenin üstünde.
    etiket = _dim_label(luleli, 'throat_diameter_mm', 'Ø')
    ust = s.P(0.0, R)[1]
    s.leader((xt, rt), (s.P(xt, 0)[0] + 14.0, ust + 6.0),
             f"{_iki('boğaz', 'throat')} {etiket}", 1)
    De = luleli['dims'].get('exit_diameter_mm', {}).get('value')
    if De:
        _stack_dims(s, [((x1, -De / 2.0), (x1, De / 2.0), _dim_label(
            luleli, 'exit_diameter_mm', 'Ø'))], s.P(x1, 0)[0] + DIM_FIRST,
            True, 1.0)
    D = (kasa or luleli)['dims'].get('bore_diameter_mm', {}).get('value')
    if D:
        _stack_dims(s, [((L, -D / 2.0), (L, D / 2.0), _dim_label(
            kasa, 'bore_diameter_mm', 'Ø'))], s.P(x0, 0)[0] - DIM_FIRST,
            True, -1.0)
        # Kamara cidarı aynı ölçü çizgisinin üstünde: iç yüzden dış yüze.
        r_dis = max((p.envelope.intersection(_strip(L - 1e-2)).bounds[3]
                     for p in parts if not p.envelope.intersection(
                         _strip(L - 1e-2)).is_empty), default=D / 2.0)
        if r_dis > D / 2.0 + 1e-6:
            bx = s.P(x0, 0)[0] - DIM_FIRST
            cidar = _dim_label(kasa, 'wall_thickness_mm')
            if any(p['role'] == 'jacket' for p in plan['parts']):
                cidar = f'{_mm_label(r_dis - D / 2.0)} [H]'
            s.dim((L, D / 2.0), (L, r_dis), bx, True,
                  f'{cidar or _mm_label(r_dis - D / 2.0) + " [H]"}',
                  (bx, s.P(0, r_dis)[1] + ARROW + 4.0))
    # Et kalınlığı: çıkışta, dış yüze ok.
    et = _dim_label(luleli, 'wall_thickness_mm')
    if et and luleli['role'] == 'nozzle_housing':
        dis = max(r for x, r in luleli['geometry']['profile_rz_mm']
                  if abs(x - x1) < 1e-6)
        s.leader((x1, -dis), (s.P(x1, 0)[0] + 8.0, s.P(0, -dis)[1] - 6.0),
                 f"{_iki('et', 'wall')} {et}", 1)
    _contour_table(s, luleli, L)
    return s


#: Koordinat tablosundaki istasyon sayısı.
CONTOUR_TABLE_STATIONS = 12


def _gas_face_points(luleli, x_bas):
    """``{x: r}``: planın ``HOT_GAS`` etiketli kenarlarının noktaları.

    Dış yüz ve kanal tabanı burada olamaz: normal yönde ötelendikleri için
    istasyonları gaz yüzünden farklıdır."""
    geo = luleli['geometry']
    return {round(x, 6): r for g, e in zip(geo.get('segments') or (),
                                           geo.get('edge_tags') or ())
            if 'HOT_GAS' in e for x, r in g['points'] if x >= x_bas - 1e-6}


def _contour_table(sheet, luleli, x_bas):
    """Gaz yüzünün koordinatları: planın eğri noktalarından seçilen
    istasyonlar (ara değer üretilmez)."""
    nok = _gas_face_points(luleli, x_bas)
    if len(nok) < CONTOUR_TABLE_STATIONS:
        return
    xs = sorted(nok)
    xt, _rt = _throat(luleli)
    # Eşit aralıklı hedefe en yakın plan noktası; düz (konik) bölümde ara
    # nokta yoktur, iki ucu yeter.
    sec = {min(xs, key=lambda x: abs(x - (xs[0] + (xs[-1] - xs[0]) * i
                                          / (CONTOUR_TABLE_STATIONS - 1))))
           for i in range(CONTOUR_TABLE_STATIONS)}
    sec.add(min(xs, key=lambda x: abs(x - xt)))
    x0, y = FRAME[0] + 5.0, FRAME[1] + 40.0
    en = 15.2
    sheet.text(x0 + 1.0, y + 2.0,
               _iki('Gaz yüzü koordinatları', 'gas face coordinates')
               + ' [mm], x = 0 ' + _iki('enjektör yüzü', 'injector face'),
               TEXT_SMALL, bold=True)
    sutun = sorted(sec)
    for i, (ad, deger) in enumerate((('x', lambda v: v),
                                     ('r', lambda v: nok[v]))):
        sheet.paper_line((x0, y), (x0 + 7.0 + en * len(sutun), y), 'frame')
        sheet.text(x0 + 1.5, y - 5.0, ad, TEXT_SMALL, bold=True)
        for j, v in enumerate(sutun):
            sheet.text(x0 + 7.0 + en * (j + 0.5), y - 5.0,
                       olcu_metni(f'{deger(v):.2f}'), TEXT_SMALL, 'c')
        y -= 7.0
    sheet.paper_line((x0, y), (x0 + 7.0 + en * len(sutun), y), 'frame')


def _havsa_notu(plaka, motor_results):
    """Çizilmeyen havşa: ölçülü delik boyu plakanın etinden kısaysa notu.

    Hibritte debi, basınç düşümü ve plakanın dayanımı ölçülü kısmı kısa,
    arkadan havşalı delikle hesaplanır (``plate_structural.hole_pattern``);
    çizim ve STEP deliği plaka boyunca düz geçirir. Notsuz çizimden imal
    edilen plaka başka debi verir. Havşa çiziliyorsa ya da hesapta yoksa boş.
    """
    blok = ((motor_results or {}).get('injector_design') or {})
    desen = (blok.get('plate_structural') or {}).get('hole_pattern') or {}
    delikler = plaka['geometry'].get('holes') or []
    boy, oran = desen.get('orifice_length_mm'), desen.get('counterbore_ratio')
    if not (desen.get('counterbored') and delikler and boy and oran) or any(
            h.get('counterbore') for h in delikler):
        return []
    xs = [p[0] for p in plaka['geometry']['profile_rz_mm']]
    derin = max(xs) - min(xs) - boy
    if derin <= 0.0:
        return []
    cap = ', '.join(f"Ø{_mm_label(oran * d)}" for d in sorted(
        {h['d_mm'] for h in delikler}))
    tr = [f'Delikler besleme tarafından {cap} × {_mm_label(derin)} havşalanır [H]; '
          f'ölçülü delik boyu {_mm_label(boy)} [H].',
          'Havşa bu kesitte ve STEP dosyasında çizilmez. Debi havşalı deliğe göre '
          'hesaplandı.']
    en = [f'Counterbore the holes from the feed side {cap} × {_mm_label(derin)} [H]; '
          f'metering length {_mm_label(boy)} [H].',
          'The counterbore is not drawn in this section or in the STEP file. The flow '
          'rate is calculated for the counterbored hole.']
    return tr if etkin_dil() == 'tr' else tr + en


def _film_notu(motor_results):
    """Bu yaprakta çizilmeyen film delikleri (``part_injector_film``).

    Notsuz çizimden imal edilen plaka filmsiz kalır. Film yoksa boş."""
    f = ((motor_results or {}).get('injection_system') or {}).get(
        'film_holes') or {}
    if f.get('status') != 'ok':
        return []
    plaka = ((motor_results or {}).get('injector_plate_structural')
             or {}).get('film_holes') or {}
    n, d = int(f['count']), _mm_label(f['diameter_mm'])
    tr = [f'Film soğutma delikleri bu yaprakta çizilmez: {n} × Ø{d} [H].']
    en = [f'The film cooling holes are not drawn on this sheet: {n} × Ø{d} [H].']
    if plaka.get('status') == 'not_drawn':
        tr.append('Bu plakada yerleri yok; plaka filmi veremez (nedeni parça '
                  'listesinde).')
        en.append('They do not fit this plate, so it gives no film (reason in '
                  'the parts list).')
    else:
        tr.append('Yerleri ve besleme oluğu tam montaj STEP dosyasındadır.')
        en.append('Their position and feed groove are in the full assembly '
                  'STEP file.')
    return tr if etkin_dil() == 'tr' else tr + en


def _injector_sheet(plan, motor_results):
    """Yaprak 3: enjektör yüzü (kamaradan bakış) ve plaka kesiti."""
    plaka = _part_by_role(plan, 'injector_plate')
    if plaka is None:
        return None
    profil = plaka['geometry']['profile_rz_mm']
    xs = [p[0] for p in profil]
    rs = [p[1] for p in profil]
    xa, xb, R, r_ic = min(xs), max(xs), max(rs), min(rs)
    den = _fit_scale(2 * R, 2 * R, 150.0, 150.0)
    s = DrawingSheet(('AYRINTI B: ENJEKTÖR YÜZÜ', 'DETAIL B: INJECTOR FACE'),
                     den, (140.0, 180.0))
    s.circle((0.0, 0.0), R)
    if r_ic > 0.0:
        s.circle((0.0, 0.0), r_ic)
    pay = 6.0 * den
    s.poly([(-R - pay, 0.0), (R + pay, 0.0)], 'center')
    # Altta kısa: çap ölçüsünün yazısına değmez.
    s.poly([(0.0, -R - 0.3 * pay), (0.0, R + pay)], 'center')
    delikler = plaka['geometry'].get('holes') or []
    from hrma.export.bom_export import source_tag
    for i, h in enumerate(delikler):
        s.circle((0.0, 0.0), h['ring_r_mm'], 'center')
        for k in range(h['n']):
            a = np.radians(h.get('phase_deg', 0.0) + 360.0 * k / h['n'])
            s.circle((h['ring_r_mm'] * np.cos(a), h['ring_r_mm'] * np.sin(a)),
                     h['d_mm'] / 2.0)
        # Gösterme çizgisi sağ üstteki deliğe; yazılar sağda alt alta.
        k = min(range(h['n']), key=lambda q: abs(
            (h.get('phase_deg', 0.0) + 360.0 * q / h['n'] - 40.0 + 180.0)
            % 360.0 - 180.0))
        a = np.radians(h.get('phase_deg', 0.0) + 360.0 * k / h['n'])
        devre = {'oxidizer': _iki('oksitleyici', 'oxidizer'),
                 'fuel': _iki('yakıt', 'fuel')}.get(h['circuit'],
                                                    h['circuit'])
        egim = (f", {_mm_label(abs(h['incline_deg']))}° "
                + _iki('eğik', 'inclined')
                if h.get('incline_deg') else '')
        y = 262.0 - 14.0 * i
        s.leader((h['ring_r_mm'] * np.cos(a), h['ring_r_mm'] * np.sin(a)),
                 (232.0, y), f"{h['n']} × Ø{_mm_label(h['d_mm'])} [H] "
                 f'{devre}{egim}', 1)
        s.text(233.0, y - 5.0, _iki('daire', 'circle') + ' Ø'
               f"{_mm_label(2 * h['ring_r_mm'])} "
               f"[{source_tag(h.get('ring_source'))}]", TEXT_H, layer='dim')
    _stack_dims(s, [((-R, -R), (R, -R), f'Ø{_mm_label(2 * R)} [H]')],
                s.P(0, -R)[1] - DIM_FIRST, False, -1.0)
    # Plaka kesiti: yüzün sağında, aynı ölçekte (eksen yatay).
    kes = SectionPart(plaka, 1, METAL_HATCH[0])
    x_kes = (330.0 - s.origin[0]) * den - (xa + xb) / 2.0
    for bolge, isaret in ((kes.upper, 1.0), (kes.lower, -1.0)):
        from shapely.geometry import Polygon
        for q in _polygons(bolge):
            nok = [(x + x_kes, isaret * r) for x, r in q.exterior.coords]
            s.hatch(Polygon(nok), kes.spec)
            s.poly(nok[:-1], closed=True)
    _draw_bores(s, kes, x_kes)
    s.poly([(xa + x_kes - pay, 0.0), (xb + x_kes + pay, 0.0)], 'center')
    et = _dim_label(plaka, 'thickness_mm')
    if et:
        _stack_dims(s, [((xa + x_kes, -R), (xb + x_kes, -R), et)],
                    s.P(0, -R)[1] - DIM_FIRST, False, -1.0)
    s.text(s.P(x_kes + (xa + xb) / 2.0, 0)[0], s.P(0, R)[1] + 9.0,
           _iki('plaka kesiti', 'plate section'), TEXT_H, 'c')
    s.text(140.0, s.P(0, R)[1] + 9.0,
           _iki('odadan bakış', 'seen from the chamber'), TEXT_H, 'c')
    for i, satir in enumerate(_havsa_notu(plaka, motor_results)
                              + _film_notu(motor_results)):
        s.text(26.0, 84.0 - 5.0 * i, satir, TEXT_SMALL)
    return s


def _pintle_sheet(motor_results):
    """Yaprak 3 (pintle): direk, anülüs ve uç delikleri kanonik geometriden."""
    from hrma.export.cad_visualization import (
        PintleCADError, pintle_cad_geometry, pintle_type_claimed)
    if not pintle_type_claimed(motor_results):
        return None
    try:
        g = pintle_cad_geometry(motor_results)
    except PintleCADError:
        return None
    if g['not_drawn_reason']:
        return None
    R = (g['plate_r'] if g['plate_t'] is not None
         else motor_results['chamber_diameter'] * 500.0)
    den = _fit_scale(2 * R, 2 * R, 150.0, 150.0)
    s = DrawingSheet(('AYRINTI B: PINTLE ENJEKTÖR',
                      'DETAIL B: PINTLE INJECTOR'), den, (140.0, 180.0))
    pay = 6.0 * den
    s.circle((0.0, 0.0), R)
    s.circle((0.0, 0.0), g['bore'] / 2.0)
    s.circle((0.0, 0.0), g['d_post'] / 2.0)
    s.poly([(-R - pay, 0.0), (R + pay, 0.0)], 'center')
    # Altta kısa: çap ölçüsünün yazısına değmez.
    s.poly([(0.0, -R - 0.3 * pay), (0.0, R + pay)], 'center')
    r = g['d_post'] / 2.0
    for i in range(g['n_holes']):
        a = 2 * np.pi * i / g['n_holes']
        s.poly([(r * np.cos(a), r * np.sin(a)),
                ((r - g['hole_depth']) * np.cos(a),
                 (r - g['hole_depth']) * np.sin(a))], 'edge')
    a = np.radians(35.0)
    satir = [(r, f"{_iki('direk', 'post')} Ø{_mm_label(g['d_post'])} [H]"),
             (g['bore'] / 2.0, f"{_iki('anülüs', 'annulus')} "
              f"Ø{_mm_label(g['bore'])} [H]")]
    for i, (q, metin) in enumerate(satir):
        s.leader((q * np.cos(a), q * np.sin(a)), (232.0, 262.0 - 14.0 * i),
                 metin, 1)
    if g['n_holes']:
        s.text(233.0, 234.0, f"{g['n_holes']} × Ø{_mm_label(g['d_hole'])} "
               '[H] ' + _iki('uç deliği', 'tip holes'), TEXT_H, layer='dim')
    s.text(233.0, 226.0, _iki(
        'Eşdeğer orifis planı delinmez.',
        'The equivalent orifice plan is not drilled.'), TEXT_SMALL)
    _stack_dims(s, [((-R, -R), (R, -R), f'Ø{_mm_label(2 * R)} [H]')],
                s.P(0, -R)[1] - DIM_FIRST, False, -1.0)
    return s


def _channel_sheet(plan):
    """Yaprak 4: soğutma kanalının kamara ve boğaz kesitleri (üçer kanal)."""
    from shapely.geometry import Point, Polygon, box
    from shapely.ops import unary_union
    astar = next((p for p in plan['parts']
                  if p['geometry']['kind'] == 'channel_array'), None)
    if astar is None:
        return None
    ceket = _part_by_role(plan, 'jacket')
    k = astar['geometry']['channels']
    n, w = k['count'], k['width_mm']

    def yaricaplar(profil, x):
        from shapely.geometry import LineString
        kes = Polygon([(a, b) for a, b in profil]).buffer(0).intersection(
            LineString([(x, 0.0), (x, 1e4)]))
        b = kes.bounds
        return b[1], b[3]
    (_h1, x_oda), (_h2, xt) = _channel_stations(plan)
    taban = [tuple(p) for s_ in k['floor_segments'] for p in s_['points']]
    kesitler = []
    for x, ad in ((x_oda, ('KESİT C-C: ODA', 'SECTION C-C: CHAMBER')),
                  (xt, ('KESİT D-D: BOĞAZ', 'SECTION D-D: THROAT'))):
        ri, ro = yaricaplar(astar['geometry']['profile_rz_mm'], x)
        rf = float(np.interp(x, [p[0] for p in taban], [p[1] for p in taban]))
        rj = (yaricaplar(ceket['geometry']['profile_rz_mm'], x)[1]
              if ceket is not None else ro)
        kesitler.append((x, ad, ri, rf, ro, rj))
    en = max(2.0 * q[5] * np.sin(np.radians(1.62 * 360.0 / n))
             for q in kesitler)
    boy = max(q[5] - q[2] * np.cos(np.radians(1.62 * 360.0 / n))
              for q in kesitler)
    den = _fit_scale(en, boy, 210.0, 55.0)
    s = DrawingSheet(('AYRINTI: SOĞUTMA KANALLARI',
                      'DETAIL: COOLANT CHANNELS'), den, (0.0, 0.0))
    for j, (x, ad, ri, rf, ro, rj) in enumerate(kesitler):
        # Kesit +Y yönünde üç kanal gösterir; kanal ekseni düşeydir.
        cx, cy = 150.0, 222.0 - 108.0 * j
        dx, dy = cx * den, cy * den - (ri + rj) / 2.0
        yarim = np.radians(1.5 * 360.0 / n)
        dilim = Polygon([(0.0, 0.0)] + [
            (3 * rj * np.sin(t), 3 * rj * np.cos(t))
            for t in np.linspace(-yarim, yarim, 9)])

        def halka(a, b):
            return Point(0.0, 0.0).buffer(b, 512).difference(
                Point(0.0, 0.0).buffer(a, 512)).intersection(dilim)
        from shapely import affinity
        kanal = unary_union([affinity.rotate(
            box(-w / 2.0, rf, w / 2.0, 2 * ro), -360.0 * i / n,
            origin=(0.0, 0.0)) for i in (-1, 0, 1)])
        astar_yz = halka(ri, ro).difference(kanal)
        for bolge, spec in ((astar_yz, METAL_HATCH[0]),
                            (halka(ro, rj) if rj > ro else None,
                             METAL_HATCH[1])):
            if bolge is None:
                continue
            for q in _polygons(bolge):
                q = affinity.translate(q, dx, dy)
                s.hatch(q, spec)
                s.poly(list(q.exterior.coords)[:-1], closed=True)
        s.poly([(dx, dy + ri - 4 * den), (dx, dy + rj + 4 * den)], 'center')
        ust = (dy + rj) / den
        s.text(cx, ust + 26.0, _iki(*ad), TEXT_H, 'c', bold=True)
        s.text(cx, ust + 20.0, f'x = {_mm_label(x)} mm, {n} '
               + _iki('kanal', 'channels'), TEXT_H, 'c')
        # Kanal genişliği üstte, derinlik ve cidarlar sağda.
        s.dim((dx - w / 2.0, dy + ro), (dx + w / 2.0, dy + ro), ust + 8.0,
              False, _dim_label(astar, 'channel_width_mm') or '',
              (cx + w / den / 2.0 + ARROW + 3.0 + _text_width(
                  _dim_label(astar, 'channel_width_mm') or '', TEXT_H) / 2.0,
               ust + 8.8))
        sag = dx + rj * np.sin(yarim)
        satirlar = [
            ((0.0, ri), (0.0, rf), f'{_mm_label(rf - ri)} [H]',
             _iki('sıcak cidar', 'hot wall')),
            ((0.0, rf), (0.0, ro), _dim_label(astar, 'channel_depth_mm')
             or f'{_mm_label(ro - rf)} [H]', _iki('kanal', 'channel'))]
        if rj > ro:
            satirlar.append(((0.0, ro), (0.0, rj), f'{_mm_label(rj - ro)} [H]',
                             _iki('ceket', 'jacket')))
        kaburga = 2.0 * rf * np.sin(np.pi / n) - w
        alt = (dy + ri * np.cos(yarim)) / den - 9.0
        for i, (_p, _q, deger, ad_) in enumerate(reversed(satirlar)):
            orta = (_p[1] + _q[1]) / 2.0
            hx = dx + (0.0 if 'kanal' in ad_ else (w * 0.9))
            s.leader((hx, dy + orta * (1.0 if 'kanal' in ad_ else np.cos(
                np.arcsin(min(1.0, (hx - dx) / orta))))),
                (sag / den + 8.0, (dy + rj) / den + 2.0 - 11.0 * i),
                f'{deger} {ad_}', 1)
        s.text(cx, alt, _iki('kaburga dibi', 'rib root')
               + f' {_mm_label(kaburga)} [H]', TEXT_H, 'c', layer='dim')
        s.text(cx, alt - 6.0, _iki('gaz yüzü', 'gas face')
               + f' Ø{_mm_label(2 * ri)} [H]', TEXT_H, 'c', layer='dim')
    return s


def build_sheets(plan, motor_results, liste):
    """Bütün çizim yaprakları, sırayla."""
    parts = _section_parts(plan)
    yaprak = [_general_sheet(plan, parts, liste), _nozzle_sheet(plan, parts),
              _pintle_sheet(motor_results)
              or _injector_sheet(plan, motor_results),
              _channel_sheet(plan)]
    return [y for y in yaprak if y is not None]


def _title_block(sheet, ad, sira, toplam, tarih, plan):
    """Antet (sağ alt) + çerçeve + kaynak kısaltmaları."""
    from hrma.export.bom_export import SOURCE_TAG_TEXT
    x0, y0, x1, y1 = FRAME
    kose = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    sheet.items.append(('poly', 'frame', kose, True))
    bx, by = x1 - 170.0, y0 + 40.0
    sheet.items.append(('poly', 'frame', [(bx, y0), (bx, by), (x1, by)],
                        False))
    for y in (y0 + 10.0, y0 + 25.0):
        sheet.paper_line((bx, y), (x1, y))
    for x in (bx + 45.0, bx + 85.0, bx + 125.0):
        sheet.paper_line((x, y0), (x, y0 + 10.0))
    t = sheet.text
    t(bx + 3.0, y0 + 31.0, ad, TEXT_TITLE, bold=True)
    t(x1 - 3.0, y0 + 34.0, 'HRMA ön tasarım çizimi', TEXT_SMALL, 'r')
    if etkin_dil() == 'tr':
        t(bx + 3.0, y0 + 15.5, sheet.title[0], TEXT_H, bold=True)
    else:
        t(x1 - 3.0, y0 + 29.0, 'preliminary design drawing', TEXT_SMALL, 'r')
        t(bx + 3.0, y0 + 18.5, sheet.title[0], TEXT_H, bold=True)
        t(bx + 3.0, y0 + 12.5, sheet.title[1], TEXT_H)
    t(x1 - 3.0, y0 + 18.5, 'plan ' + plan['plan_signature'], TEXT_SMALL, 'r')
    t(x1 - 3.0, y0 + 12.5, _iki('genel tolerans belirtilmedi',
                                'no general tolerance given'), 2.0, 'r')
    for x, bas, deger in (
            (bx, _iki('Ölçek', 'Scale'), _scale_text(sheet.den)),
            (bx + 45.0, _iki('Tarih', 'Date'), tarih),
            (bx + 85.0, _iki('Birim', 'Unit'), 'mm'),
            (bx + 125.0, _iki('Yaprak', 'SHEET'), f'{sira}/{toplam}')):
        t(x + 2.0, y0 + 6.5, bas, 2.0)
        t(x + 2.0, y0 + 1.8, deger, TEXT_H, bold=True)
    kisa = {'H': _iki('hesap', 'calculated'), 'K': _iki('kullanıcı', 'user'),
            'S': _iki('standart', 'standard'),
            'Y': _iki('yerleşim', 'placement'), 'T': _iki('tipik', 'typical')}
    assert set(kisa) == set(SOURCE_TAG_TEXT)
    t(x0 + 5.0, y0 + 2.5, '   '.join(f'[{k}] {v}' for k, v in kisa.items()),
      2.0)


def _arrow(p, yon):
    """Dolu ok başı (15°, ISO 129-1): uç ``p``de, ``yon`` ucun yönü."""
    x, y = p
    ux, uy = yon
    e = ARROW * np.tan(np.radians(8.0))
    return [(x, y), (x - ARROW * ux + e * uy, y - ARROW * uy - e * ux),
            (x - ARROW * ux - e * uy, y - ARROW * uy + e * ux)]


def _dim_lines(item):
    """Ölçünün kâğıttaki çizgileri ve ok başları: ``(çizgiler, oklar)``."""
    (_t, _l, _p1, _p2, a, b, base, dusey, etiket, yer) = item
    e = 1 if dusey else 0
    a, b = (a, b) if a[e] <= b[e] else (b, a)
    if dusey:
        pa, pb = (base, a[1]), (base, b[1])
        uz = [((a[0] + np.sign(base - a[0]) * 1.0, a[1]),
               (base + np.sign(base - a[0]) * 1.5, a[1])),
              ((b[0] + np.sign(base - b[0]) * 1.0, b[1]),
               (base + np.sign(base - b[0]) * 1.5, b[1]))]
    else:
        pa, pb = (a[0], base), (b[0], base)
        uz = [((a[0], a[1] + np.sign(base - a[1]) * 1.0),
               (a[0], base + np.sign(base - a[1]) * 1.5)),
              ((b[0], b[1] + np.sign(base - b[1]) * 1.0),
               (b[0], base + np.sign(base - b[1]) * 1.5))]
    birim = (0.0, 1.0) if dusey else (1.0, 0.0)
    ters = (-birim[0], -birim[1])
    dar = b[e] - a[e] < 2 * ARROW + 1.0
    if dar:     # oklar dışarıdan
        d = ARROW + 2.0
        cizgi = [((pa[0] - d * birim[0], pa[1] - d * birim[1]), pa),
                 (pa, pb), (pb, (pb[0] + d * birim[0], pb[1] + d * birim[1]))]
        oklar = [_arrow(pa, birim), _arrow(pb, ters)]
    else:
        cizgi = [(pa, pb)]
        oklar = [_arrow(pa, ters), _arrow(pb, birim)]
    return uz + cizgi, oklar


def _sheet_to_pdf(c, sheet):
    """Yaprağı ReportLab tuvaline basar (vektör)."""
    from reportlab.lib.units import mm as MM
    from hrma.export.pdf_generator import (RAPOR_YAZI_TIPI,
                                           RAPOR_YAZI_TIPI_KALIN)

    def kalem(katman):
        _ad, _renk, tip, kal = SHEET_LAYERS[katman]
        c.setLineWidth(kal * MM)
        c.setDash([6 * MM, 1.2 * MM, 0.8 * MM, 1.2 * MM]
                  if tip == 'CENTER' else [])
        c.setStrokeGray(0.45 if katman == 'hatch' else 0.0)

    def cizgi(p, q):
        c.line(p[0] * MM, p[1] * MM, q[0] * MM, q[1] * MM)

    def ucgen(nok, dolu=True):
        y = c.beginPath()
        y.moveTo(nok[0][0] * MM, nok[0][1] * MM)
        for p in nok[1:]:
            y.lineTo(p[0] * MM, p[1] * MM)
        y.close()
        c.drawPath(y, stroke=0, fill=1 if dolu else 0)
    c.setFillGray(0.0)
    c.setLineJoin(1)
    for it in sheet.items:
        kalem(it[1])
        if it[0] == 'poly':
            y = c.beginPath()
            y.moveTo(it[2][0][0] * MM, it[2][0][1] * MM)
            for p in it[2][1:]:
                y.lineTo(p[0] * MM, p[1] * MM)
            if it[3]:
                y.close()
            c.drawPath(y)
        elif it[0] == 'lines':
            for p, q in it[2]:
                cizgi(p, q)
        elif it[0] == 'circle':
            c.circle(it[2][0] * MM, it[2][1] * MM, it[3] * MM)
        elif it[0] == 'text':
            c.setFont(RAPOR_YAZI_TIPI_KALIN if it[5] else RAPOR_YAZI_TIPI,
                      it[4] / CAP_RATIO * MM)
            c.drawString(it[2][0] * MM, it[2][1] * MM, it[3])
        elif it[0] == 'dim':
            cizgiler, oklar = _dim_lines(it)
            for p, q in cizgiler:
                cizgi(p, q)
            for o in oklar:
                ucgen(o)
            c.setFont(RAPOR_YAZI_TIPI, TEXT_H / CAP_RATIO * MM)
            c.drawCentredString(it[9][0] * MM, it[9][1] * MM, it[8])
        elif it[0] == 'leader':
            cizgi(it[2], it[3])
            cizgi(it[3], it[4])
            v = np.array(it[2]) - np.array(it[3])
            ucgen(_arrow(it[2], tuple(v / np.hypot(*v))))
        elif it[0] == 'balloon':
            (bx, by), r, hedef = it[2], it[3], it[4]
            v = np.array(hedef) - np.array((bx, by))
            v = v / np.hypot(*v)
            c.circle(bx * MM, by * MM, r * MM)
            cizgi((bx + r * v[0], by + r * v[1]), hedef)
            c.circle(hedef[0] * MM, hedef[1] * MM, 0.5 * MM, fill=1)
    c.setDash([])
    c.setStrokeGray(0.0)


def _sheet_to_dxf(msp, sheet, dy):
    """Yaprağı model uzayına 1:1 ölçüde koyar; ``dy``: dikey kaydırma [mm]."""
    N = sheet.den

    def M(p):
        return ((p[0] - sheet.origin[0]) * N,
                (p[1] - sheet.origin[1]) * N + dy)

    def oz(katman):
        ad, _renk, tip, _k = SHEET_LAYERS[katman]
        return {'layer': ad, 'linetype': tip}

    def dolu(nok, katman):
        msp.add_solid([M(nok[0]), M(nok[1]), M(nok[2])],
                      dxfattribs=oz(katman))
    for it in sheet.items:
        a = oz(it[1])
        if it[0] == 'poly':
            msp.add_lwpolyline([M(p) for p in it[2]], close=it[3],
                               dxfattribs=a)
        elif it[0] == 'lines':
            for p, q in it[2]:
                msp.add_line(M(p), M(q), dxfattribs=a)
        elif it[0] == 'circle':
            msp.add_circle(M(it[2]), it[3] * N, dxfattribs=a)
        elif it[0] == 'text':
            msp.add_mtext(it[3], dxfattribs={
                **a, 'char_height': it[4] * N, 'insert': M(it[2]),
                'attachment_point': 7, 'style': 'HRMA'})
        elif it[0] == 'dim':
            _t, _l, p1, p2, _a, _b, base, dusey, etiket, yer = it
            taban = M((base, 0.0) if dusey else (0.0, base))
            onek = 'Ø' if etiket.startswith('Ø') else ''
            ek = etiket[etiket.index(' ['):]
            msp.add_linear_dim(
                base=taban, p1=(p1[0], p1[1] + dy), p2=(p2[0], p2[1] + dy),
                angle=90.0 if dusey else 0.0, text=f'{onek}<>{ek}',
                location=M((yer[0], yer[1] + TEXT_H / 2.0)),
                text_rotation=0.0, dimstyle='EZDXF', override={
                    # EZDXF biçimi metre çizip santimetre yazar (dimlfac
                    # 100); burada çizim birimi mm'dir ve ölçü mm yazılır.
                    'dimlfac': 1.0,
                    'dimdsep': ord(',' if etkin_dil() == 'tr' else '.'),
                    'dimtxt': TEXT_H * N, 'dimasz': ARROW * N,
                    'dimexe': 1.5 * N, 'dimexo': 1.0 * N, 'dimblk': '',
                    'dimdec': 2, 'dimzin': 8, 'dimgap': 0.6 * N,
                    'dimtxsty': 'HRMA', 'dimtmove': 2, 'dimtad': 0},
                dxfattribs={'layer': DXF_DIMENSION_LAYER}).render()
        elif it[0] == 'leader':
            msp.add_lwpolyline([M(it[2]), M(it[3]), M(it[4])], dxfattribs=a)
            v = np.array(it[2]) - np.array(it[3])
            dolu(_arrow(it[2], tuple(v / np.hypot(*v))), it[1])
        elif it[0] == 'balloon':
            (bx, by), r, hedef = it[2], it[3], it[4]
            v = np.array(hedef) - np.array((bx, by))
            v = v / np.hypot(*v)
            msp.add_circle(M((bx, by)), r * N, dxfattribs=a)
            msp.add_line(M((bx + r * v[0], by + r * v[1])), M(hedef),
                         dxfattribs=a)
            msp.add_circle(M(hedef), 0.5 * N, dxfattribs=a)


def _nozzle_material_rows(sonuc):
    """Nozulun malzeme satırları.

    ``nozzle_material`` kullanıcının seçimidir ve boğaz ekinindir (ör.
    grafit). Eti çizilen basınç gövdesininki olan nozulda gövdenin metali
    ayrı yazılır; tek satır, 7,5 mm'lik çelik gövdeyi grafit gösteriyordu.
    """
    from hrma.export.cad_visualization import NOT_AVAILABLE_SPEC
    from hrma.export.nozzle_body import is_drawn
    kokler = [k for k in (sonuc, sonuc.get('motor_geometry'))
              if isinstance(k, dict)]
    secim = next((k[ad] for k in kokler
                  for ad in ('nozzle_material', 'throat_material')
                  if k.get(ad)), NOT_AVAILABLE_SPEC)
    for ng in (k.get('nozzle_geometry') for k in kokler):
        if is_drawn(ng):
            govde = ng['nozzle_construction'].get('housing') or {}
            return [('Nozzle body material',
                     govde.get('material') or govde.get('material_key')
                     or NOT_AVAILABLE_SPEC),
                    ('Throat insert material', secim)]
    return [('Nozzle material', secim)]


def _pintle_schedule_value(motor_results, spec):
    """V301 bilinen C2 — ölçü tablosunun pintle satırı (çizimle aynı
    çözümleyiciden). Eşdeğer orifis planı adıyla 'delinmez' diye yazılır;
    kanonik geometri çizilemiyorsa adlı gerekçe basılır."""
    from hrma.export.cad_visualization import (
        NOT_AVAILABLE_SPEC, PintleCADError, pintle_cad_geometry)
    try:
        geo = pintle_cad_geometry(motor_results)
    except PintleCADError as exc:
        return f'{NOT_AVAILABLE_SPEC} - {exc.invalid_fields[0]["reason"]}'
    parca = [f"post d{geo['d_post']:.2f} mm",
             f"annulus bore d{geo['bore']:.2f} mm"]
    if geo['n_holes']:
        parca.append(f"{geo['n_holes']} x d{geo['d_hole']:.2f} mm tip holes "
                     f"at L_s {geo['skip']:.2f} mm")
    else:
        parca.append('no tip holes')
    if spec.get('n_orifices') and spec.get('orifice_diameter_mm'):
        parca.append(f"equivalent plan {spec['n_orifices']} x "
                     f"d{spec['orifice_diameter_mm']:.2f} mm NOT drilled")
    return '; '.join(parca)


def _schedule_rows(motor_results, d, plan=None):
    """Ölçü ve malzeme tablosunun (etiket, değer) satırları.

    ``generate_drawing_pdf``ten AYRILDI (ÖH Z2): sayfa sayısı satırlardan
    çıkarılıyor ve antetteki "SHEET x/y" ilk yaprakta doğru yazılabilsin diye
    satırların çizimden ÖNCE kurulması gerekiyor.
    """
    # Cidar kalınlığı, malzeme ve enjektör satırları ÇÖZÜCÜ sonucundan gelir
    # (eski tablo sabit malzeme adları yazıyordu ve enjektör hiç yoktu).
    from hrma.export.cad_visualization import (
        NOT_AVAILABLE_SPEC, _chamber_material, _chamber_wall_design,
        _injector_spec, _nozzle_exit_angle_deg, _nozzle_family,
        _nozzle_half_angles, _wall_sf_basis_text, pintle_type_claimed)

    if plan is None:
        plan = _drawing_plan(motor_results, motor_results)[0] or {'parts': []}
    wall_design = _chamber_wall_design(motor_results)
    from hrma.export.step_export import drawn_wall_source
    wall_m = wall_design['thickness_m']
    wall_src = drawn_wall_source(wall_design, plan)
    _mat_key, mat_name, _rho = _chamber_material(motor_results)
    spec = _injector_spec(motor_results)
    conv_deg, div_deg, noz_type = _nozzle_half_angles(motor_results)
    exit_deg = _nozzle_exit_angle_deg(motor_results)

    # Grain satırları YALNIZ gerçekten grain'i olan motorda basılır. Sıvı
    # motorda eskiden sabit yedeklerden gelen "Grain length 240.0 mm /
    # Port diameter 30.0→50.0 mm" satırları gerçek ölçülerle aynı tabloda,
    # dayanak beyanı olmadan duruyordu (Faz 5B / H4-1).
    grain = d['grain']
    # ÖH Z5S / P9B2-22: eksenel konum bir ÜRETEÇ kuralıdır; sayı yıllardır
    # basılıyordu ama nereden geldiği hiçbir çıktıda yazmıyordu. Satır
    # tablonun SONUNA eklenir (aşağıdaki ``tail_rows``): araya girseydi
    # kendisinden sonraki satırların yaprak dağılımı kayardı ve kardeş
    # bekçiler (ör. enjektör satırını 3. yaprakta arayan
    # test_export_real_data) sessizce başka yaprağa bakardı.
    tail_rows = []
    # ÖH D15 / P9B2-09: çıkış açısı satırı da TABLONUN SONUNA eklenir. Araya
    # girdiğinde ölçüldü (31 Ağustos 2026): kendisinden sonraki satırların
    # yaprak dağılımı kaydı ve enjektör satırını 3. yaprakta arayan kardeş
    # bekçi (``test_export_real_data::test_drawing_pdf_uses_solver_injector``)
    # sessizce başka yaprağa baktı — Z5S'in aynı dosyadaki uyarısının birebir
    # tekrarı.
    tail_rows.append(
        ('Nozzle exit half angle',
         (f"{exit_deg:.1f} deg - this is the angle that sets the divergence "
          f"loss ((1+cos {exit_deg:.1f})/2); machine the contour to it. The "
          f"divergence half angle above is the {_nozzle_div_angle_meaning(noz_type)}")
         if exit_deg is not None
         else ('same as the divergence half angle - '
               + _nozzle_div_angle_meaning(noz_type)
               if _nozzle_family(noz_type) != 'bell'
               else NOT_AVAILABLE_SPEC)))
    if grain is not None:
        grain_rows = [
            ('Grain length', _mm_text(grain['L_g'])),
            ('Port diameter (initial)', _mm_text(grain['d_p0'])),
            ('Port diameter (final)', _mm_text(grain['d_pf'])),
        ]
        # ÖH V3 CAD A1 · H3 / A2 · H7: yerleşim STEP/STL/DXF ile TEK
        # fonksiyondan (çözücü konumu ya da beyanlı üreteç kuralı).
        if d['L']:
            _yigin, yer = _grain_layout(motor_results, d['L'], grain['L_g'])
            tail_rows.append(('Grain axial position', yer['note']))
    else:
        grain_rows = [('Solid grain', d['grain_reason'] or NOT_AVAILABLE_SPEC)]

    # V310/T23: ablatifte cidarın çapı gaz çapı değildir; ayrı satır.
    from hrma.export.ablative_shell import shell_sections
    ablatif = shell_sections(plan)
    if ablatif is not None:
        tail_rows.append(('Metal shell inner diameter',
                          f"{ablatif['bore_mm']:.2f} mm - the shell lies "
                          'outside the ablative liner'))

    # ÖH Z2 (defter P9B2-07): cidar satırının yanında ÖNERİ ve emniyet
    # katsayısının DURUMU da yazar. Ölçüldü: yapısal analiz 23,18 mm
    # önerirken çizim 5,00 mm gösteriyor, "önerilen" sözcüğü çıktının
    # hiçbir yerinde geçmiyordu — imalatçı farkı göremiyordu.
    wall_rows = [
        ('Chamber wall thickness',
         f"{wall_m * 1000:.2f} mm  [{wall_src}]" if wall_m else NOT_AVAILABLE_SPEC),
    ]
    if wall_design['recommended_mm'] is not None:
        wall_rows.append(
            ('Structural sizing recommends',
             f"{wall_design['recommended_mm']:.2f} mm"))
    sf = wall_design['safety_factor']
    measured = wall_design['safety_factor_is_measured']
    if measured is not None and sf is not None:
        wall_rows.append(
            ('Safety factor at the drawn wall',
             f"{sf:.2f}"
             + ('' if sf >= 1.0 else '  ** BELOW 1.0 - THE DRAWN WALL FAILS **')
             + ('' if measured else '  (NOT a verification)')))
    else:
        wall_rows.append(('Safety factor at the drawn wall',
                          'NOT PUBLISHED BY THIS ANALYSIS'))
    if measured is not True:
        wall_rows.append(
            ('Safety factor basis',
             wall_design['safety_factor_basis']
             or _wall_sf_basis_text(wall_design)))
    if wall_design['note']:
        wall_rows.append(('Wall thickness note', wall_design['note']))

    return [
        ('Chamber inner diameter', _mm_text(d['D_ch'])),
        ('Chamber length', _mm_text(d['L'])),
    ] + wall_rows + grain_rows + [
        ('Throat diameter', _mm_text(d['d_t'], '{:.2f}')),
        ('Exit diameter', _mm_text(d['d_e'], '{:.2f}')),
        ('Expansion ratio',
         f"{d['eps']:.2f}" if d['eps'] is not None else NOT_AVAILABLE_SPEC),
        # ÖH Z5S / P9B2-10: açıların KAYNAK künyesi sayının YANINDA (kısa) ve
        # tablonun sonunda (tam beyan) yaşar; çözücünün "varsayılan" sözü
        # artık düşürülmüyor.
        # ÖH D15 / P9B2-09: çan lülede tek açı YETMEZ. Ölçüldü (bell_80,
        # 10 kN RP1/LOX): satır 'div 30.0 deg' diyordu — o BOĞAZ açısıdır;
        # yayımlanan Isp ise çıkıştaki 8,5 dereceye demirli
        # ((1+cos 8,5)/2 = 0,9945079 = divergence_efficiency). Künyeye bakıp
        # 30 derecelik düz koni üreten atölye -%6,18 itki alır. Çıkış açısı
        # artık ADIYLA basılır ve div'in ne anlama geldiği yazılır.
        ('Nozzle type / half angles',
         f"{noz_type}; conv "
         f"{('%.1f deg' % conv_deg) if conv_deg else 'n/a'}, div "
         f"{('%.1f deg' % div_deg) if div_deg else 'n/a'} "
         + _nozzle_angle_source_tag(motor_results)),
        (('Injector (pintle)', _pintle_schedule_value(motor_results, spec))
         if pintle_type_claimed(motor_results) else
         ('Injector orifices',
          (f"{spec['n_orifices']} x d{spec['orifice_diameter_mm']:.2f} mm "
           f"({spec['type'] or 'type n/a'})")
          if (spec['n_orifices'] and spec['orifice_diameter_mm'])
          else NOT_AVAILABLE_SPEC)),
        ('Injector pressure drop',
         f"{spec['pressure_drop_bar']:.2f} bar" if spec['pressure_drop_bar']
         else NOT_AVAILABLE_SPEC),
        ('Chamber material', mat_name or NOT_AVAILABLE_SPEC),
        *_nozzle_material_rows(motor_results or {}),
        ('Injector material',
         (motor_results or {}).get('injector_material') or NOT_AVAILABLE_SPEC),
        ('Pressure test requirement', 'Hybrid and solid: 1.5 x MEOP hydrostatic before firing (AIAA S-080A). Liquid engine: 1.20 x MDP hydrostatic before firing (NASA-STD-5012C)'),
        # Birim sözleşmesi çizimin ÜSTÜNDE beyan edilir: imalatçı ölçülerin
        # hangi girdi biriminden çevrildiğini görebilmeli (Faz 5B / H4-2).
        ('Input length units', _unit_note(d['units'])),
        # ÖH Z5S / P9B2-29 ve -28: BEYAN satırları TABLONUN SONUNA eklenir.
        # Yeri rastgele değil — araya girseler yukarıdaki satırların yaprak
        # dağılımı kayardı (``_paginate_rows`` sığdıkça doldurur).
        ('Nozzle angle source', _nozzle_angle_source(motor_results)),
        # ÖH V3 CAD A2: iki satır da artık GERÇEĞİ söyler. Lüle eti satırı
        # sabit "declared generator rule, not from a structural or thermal
        # analysis" diyordu; A1 · H2'den beri hibrit STEP lülesi çözücünün
        # yayımladığı eti çizer (DXF notuyla tek kaynak). Eksen satırı STL
        # paketinin hâlâ +Z'de olduğunu söylüyordu (D-A2-4).
        ('Nozzle wall thickness', _nozzle_wall_note(motor_results, plan)),
        ('Axis convention', AXIS_CONVENTION_ROW),
    ] + tail_rows


def _drawing_plan(ham, motor_results):
    """Çizimin CAD planı ve parça listesi (katı kurulmaz).

    Plan STEP ve STL ile aynı işlevden, aynı girdiyle kurulur
    (``step_export.build_export_plan``); kurulamıyorsa adlı ret."""
    from hrma.export.step_export import (
        StepExportDataError, build_export_plan)
    try:
        plan, _notlar = build_export_plan(ham)
    except StepExportDataError as hata:
        if [k.get('reason') for k in hata.invalid_fields] == ['not_supplied']:
            # Yalnız cidar yayımlanmamış: parça çizilemez, gaz yolu çizilir.
            return None, None
        raise DrawingGeometryError(str(hata)) from hata
    from hrma.export.bom_export import plan_parts_list
    return plan, plan_parts_list(plan, ham)


def drawing_sheets(motor_results):
    """Motorun çizim yaprakları (``DrawingSheet`` listesi) ve planı."""
    md, d = _prepare(motor_results)
    _require_drawable(d)
    if d['grain'] is not None:
        _grain_section_gate(md, 'Technical drawing')
    plan, liste = _drawing_plan(motor_results, md)
    if plan is None:
        return ([_gas_path_sheet(md, d)],
                {'parts': [], 'plan_signature': '-'}, md, d)
    return build_sheets(plan, md, liste), plan, md, d


def _gas_path_sheet(md, d):
    """Cidarı yayımlanmayan motor: yalnız gaz yolu ve ölçüleri."""
    from hrma.export.cad_visualization import nozzle_wall_profile
    L, rc = d['L'], d['D_ch'] / 2.0
    ic = [(L + z, r) for z, r in nozzle_wall_profile(md, unit='mm')['inner']]
    x1, r1 = ic[-1]
    R = max(rc, r1)
    den = _fit_scale(x1, 2 * R, 240.0, 110.0)
    s = DrawingSheet(('GAZ YOLU (CİDAR YOK)', 'GAS PATH (NO WALL)'), den,
                     (215.0 - x1 / 2.0 / den, 195.0))
    for i in (1.0, -1.0):
        s.poly([(0.0, i * rc)] + [(x, i * r) for x, r in ic])
    s.poly([(0.0, rc), (0.0, -rc)])
    s.poly([(x1, r1), (x1, -r1)], 'edge')
    s.poly([(-5.0 * den, 0.0), (x1 + 5.0 * den, 0.0)], 'center')
    _stack_dims(s, [((0.0, -R), (L, -R), f'{_mm_label(L)} [H]'),
                    ((0.0, -R), (x1, -R), f'{_mm_label(x1)} [H]')],
                s.P(0.0, -R)[1] - DIM_FIRST, False, -1.0)
    _stack_dims(s, [((0.0, -rc), (0.0, rc), f'Ø{_mm_label(2 * rc)} [H]')],
                s.P(0.0, 0.0)[0] - DIM_FIRST, True, -1.0)
    _stack_dims(s, [((x1, -r1), (x1, r1), f'Ø{_mm_label(2 * r1)} [H]')],
                s.P(x1, 0.0)[0] + DIM_FIRST, True, 1.0)
    xt, rt = min(ic, key=lambda p: p[1])
    s.leader((xt, rt), (s.P(xt, 0.0)[0] + 12.0, s.P(0.0, R)[1] + 8.0),
             f"{_iki('boğaz', 'throat')} Ø{_mm_label(2 * rt)} [H]", 1)
    s.text(FRAME[0] + 6.0, 70.0, 'Cidar kalınlığı sonuçta yok; dış yüz ve '
           'parçalar çizilmedi. İmalat için kullanılamaz.', TEXT_H, bold=True)
    if etkin_dil() != 'tr':
        s.text(FRAME[0] + 6.0, 64.0, 'The result publishes no wall '
               'thickness; the outer profile and the parts are not drawn. '
               'Not for manufacture.', TEXT_H)
    return s


@_belge_dili
def generate_drawing_pdf(motor_results, out_path=None):
    """Teknik resim PDF'i (A3, vektör): kesit, ayrıntılar, ölçü tablosu.

    ``lang``: ``'tr'`` ya da ``'en'`` (``_belge_dili`` ekler).

    Çizim plan profilinden doğrudan PDF'e yazılır; tarayıcı tabanlı grafik
    çizicisi (kaleido) kullanılmaz, onun durması çizimi durdurmaz."""
    from reportlab.lib.units import mm as MM
    from reportlab.pdfgen import canvas as rl_canvas

    yapraklar, plan, md, d = drawing_sheets(motor_results)
    name = safe_name((md or {}).get('motor_name'))
    stamp = datetime.now().strftime('%Y-%m-%d')
    if out_path is None:
        purge_stale_workspaces()
        out_path = os.path.join(new_workspace('hrma_drawings_'),
                                f'{name}_drawings_{stamp}.pdf')
    out_path = os.path.abspath(out_path)
    yapraklar = yapraklar + _schedule_sheets(_schedule_rows(md, d, plan))
    for i, y in enumerate(yapraklar, 1):
        _title_block(y, name, i, len(yapraklar), stamp, plan)

    def _yaz(gecici):
        c = rl_canvas.Canvas(gecici, pagesize=(SHEET_W_MM * MM,
                                               SHEET_H_MM * MM))
        tr = etkin_dil() == 'tr'
        c.setTitle(f"{name} - HRMA {'teknik çizimi' if tr else 'technical drawing'}")
        c.setSubject(f"CAD plan{'ı' if tr else ''} {plan['plan_signature']}")
        for y in yapraklar:
            _sheet_to_pdf(c, y)
            c.showPage()
        c.save()
    atomic_produce(out_path, _yaz)
    return out_path


#: Ölçü tablosu: satır yüksekliği, değer sütununun yeri ve genişliği [mm].
SCHEDULE_LINE_MM = 4.6
SCHEDULE_TR_X_MM = 58.0
SCHEDULE_VALUE_X_MM = 142.0
SCHEDULE_VALUE_W_MM = 255.0
SCHEDULE_TOP_MM = 268.0
SCHEDULE_BOTTOM_MM = 56.0


#: Tablo satır adlarının Türkçesi (değerlerinki ``SCHEDULE_VALUE_TR``).
SCHEDULE_LABEL_TR = {
    'Chamber inner diameter': 'Oda iç çapı',
    'Chamber length': 'Oda boyu',
    'Chamber wall thickness': 'Oda cidar kalınlığı',
    'Structural sizing recommends': 'Yapısal hesabın önerdiği et',
    'Safety factor at the drawn wall': 'Çizilen cidarın emniyet katsayısı',
    'Safety factor basis': 'Emniyet katsayısının dayanağı',
    'Wall thickness note': 'Cidar notu',
    'Grain length': 'Yakıt bloğu boyu',
    'Port diameter (initial)': 'Port çapı (başlangıç)',
    'Port diameter (final)': 'Port çapı (son)',
    'Solid grain': 'Yakıt bloğu',
    'Throat diameter': 'Boğaz çapı',
    'Exit diameter': 'Çıkış çapı',
    'Expansion ratio': 'Genişleme oranı',
    'Nozzle type / half angles': 'Nozul tipi / yarım açılar',
    'Injector (pintle)': 'Enjektör (pintle)',
    'Injector orifices': 'Enjektör orifisleri',
    'Injector pressure drop': 'Enjektör basınç düşümü',
    'Chamber material': 'Oda malzemesi',
    'Nozzle material': 'Nozul malzemesi',
    'Nozzle body material': 'Nozul gövdesi malzemesi',
    'Throat insert material': 'Boğaz eki malzemesi',
    'Injector material': 'Enjektör malzemesi',
    'Pressure test requirement': 'Basınç deneyi gereği',
    'Input length units': 'Girdi uzunluk birimi',
    'Nozzle angle source': 'Nozul açısının kaynağı',
    'Nozzle wall thickness': 'Nozul eti',
    'Axis convention': 'Eksen kuralı',
    'Nozzle exit half angle': 'Nozul çıkış yarım açısı',
    'Grain axial position': 'Yakıt bloğunun eksendeki yeri',
}


#: Tablo değerlerinin Türkçesi: (İngilizce şablon, Türkçe şablon). Şablon
#: metnin tamamıyla eşleşir, ``{ad}`` parçaları aynı tabloyla çevrilir. İlk
#: eşleşen geçerlidir; burada olmayan metin rapor sözlüğüne gider.
SCHEDULE_VALUE_TR = (
    # -- çözülemeyen değer
    ('NOT AVAILABLE - not produced by this analysis run - {neden}',
     'YOK: çizilemedi ({neden})'),
    ('NOT AVAILABLE - not produced by this analysis run',
     'YOK: bu analiz bu değeri üretmedi'),
    (NOT_RESOLVED, 'YOK: analiz sonucunda bulunmuyor'),
    ('NOT PUBLISHED BY THIS ANALYSIS', 'BU ANALİZ YAYIMLAMADI'),
    ('not available', 'yok'),
    ('n/a', 'yok'),
    # -- kamara cidarı
    ('{et} mm  [{kaynak}]', '{et} mm [{kaynak}]'),
    ('{kaynak}; channelled liner and jacket drawn as two solids, {n} '
     'channels of {w} x {d} mm cut',
     '{kaynak}; kanallı astar ve ceket iki ayrı katı çizildi, {w} × {d} mm '
     'ölçüsünde {n} kanal açıldı'),
    ('structural analysis (as-designed wall thickness, verified against the '
     'pressure load) [{blok}]',
     'yapısal analiz (tasarım cidarı, basınç yüküne karşı doğrulandı) '
     '[{blok}]'),
    ('structural analysis (as-designed wall thickness, SIZED to the design '
     'safety factor target - NOT a pressure-load verification) [{blok}]',
     'yapısal analiz (tasarım cidarı, hedef emniyet katsayısına göre '
     'BOYUTLANDIRILDI; basınç yükü doğrulaması DEĞİLDİR) [{blok}]'),
    ('structural analysis (as-designed wall thickness; this analysis does '
     'not state whether the wall was checked against the pressure load) '
     '[{blok}]',
     'yapısal analiz (tasarım cidarı; cidarın basınç yüküne karşı denetlenip '
     'denetlenmediği analizde belirtilmiyor) [{blok}]'),
    ('structural analysis (recommended thickness) [{blok}]',
     'yapısal analiz (önerilen kalınlık) [{blok}]'),
    ('structural analysis (thickness used in the stress check) [{blok}]',
     'yapısal analiz (gerilme denetiminde kullanılan kalınlık) [{blok}]'),
    ('chamber_analysis', 'oda analizi'),
    ('case_analysis', 'gövde analizi'),
    ('chamber_structure', 'oda yapısı'),
    ('{sf}  ** BELOW 1.0 - THE DRAWN WALL FAILS **  (NOT a verification)',
     "{sf} ** 1,0'IN ALTINDA: ÇİZİLEN CİDAR DAYANMAZ ** (doğrulama DEĞİL)"),
    ('{sf}  ** BELOW 1.0 - THE DRAWN WALL FAILS **',
     "{sf} ** 1,0'IN ALTINDA: ÇİZİLEN CİDAR DAYANMAZ **"),
    ('{sf}  (NOT a verification)', '{sf} (doğrulama DEĞİL)'),
    ('safety factor computed on the drawn (as-designed) wall thickness',
     'emniyet katsayısı çizilen (tasarım) cidar kalınlığıyla hesaplandı'),
    ('{ana} The design target was {hedef} and is reported separately as '
     'design_safety_factor_target.',
     '{ana} Tasarım hedefi {hedef} idi, ayrıca yayımlanır.'),
    ('NOT a verification: the wall was sized to the design safety factor '
     'target, so the factor reported by the structural block is that target '
     'read back.',
     'Doğrulama DEĞİL: cidar hedef emniyet katsayısına göre boyutlandırıldı; '
     'yapısal hesabın verdiği katsayı o hedefin geri okunmasıdır.'),
    ('this analysis publishes no safety factor computed on the drawn wall, '
     'and it does not state whether the wall was checked against the '
     'pressure load.',
     'bu analiz çizilen cidar için hesaplanmış emniyet katsayısı '
     'yayımlamıyor; cidarın basınç yüküne karşı denetlenip denetlenmediğini '
     'de belirtmiyor.'),
    ('drawn wall is the as-designed {a} mm; the structural sizing '
     'recommends {b} mm. {hukum}',
     'çizilen cidar tasarım değeri olan {a} mm; yapısal hesap {b} mm '
     'öneriyor. {hukum}'),
    ('Safety factors reported for this motor belong to the as-designed {a} '
     'mm wall, NOT to the recommended one.',
     'Bu motorun emniyet katsayıları {a} mm tasarım cidarına aittir, '
     'önerilen cidara DEĞİL.'),
    ('The reported safety factor is the design target read back (the wall '
     'was sized to it), NOT a safety factor measured on the drawn wall.',
     'Yazılan emniyet katsayısı tasarım hedefinin geri okunmasıdır (cidar '
     'ona göre boyutlandırıldı); çizilen cidarda hesaplanmış bir katsayı '
     'DEĞİLDİR.'),
    ('This analysis publishes no safety factor measured on the drawn wall, '
     'so no safety margin is claimed for it here.',
     'Bu analiz çizilen cidarda hesaplanmış emniyet katsayısı yayımlamıyor; '
     'burada emniyet payı bildirilmez.'),
    # -- yakıt bloğu
    ('NOT MODELLED: the analysis result carries no solid grain geometry (no '
     'grain_design, grain_length or port diameter). A liquid bipropellant '
     'engine has no grain; nothing is drawn in its place.',
     'MODELLENMEDİ: analiz sonucunda katı yakıt bloğu geometrisi yok (blok '
     'boyu ve port çapı verilmemiş). Çift itici akışkanlı sıvı motorda yakıt '
     'bloğu bulunmaz; yerine bir şey çizilmedi.'),
    ('axial position from the solver layout: front face at {x} mm from the '
     'injector face = pre_chamber_length published by this run ({b}); '
     'pre_chamber_length {on} + grain {g} + post_chamber_length {arka} = '
     '{L} mm closes the chamber',
     'eksendeki yer çözücünün yerleşiminden: ön yüz enjektör yüzünden {x} mm '
     'uzakta = bu çözümün ön oda boyu ({b}); ön oda {on} + yakıt bloğu {g} + '
     'arka oda {arka} = {L} mm, oda boyuyla kapanıyor'),
    ('axial position from the solver layout: front face at {x} mm from the '
     'injector face = pre_chamber_length published by this run ({b}); '
     'post_chamber_length is not published, so the layout closure against '
     'the chamber length is not checked',
     'eksendeki yer çözücünün yerleşiminden: ön yüz enjektör yüzünden {x} mm '
     'uzakta = bu çözümün ön oda boyu ({b}); arka oda boyu yayımlanmadığı '
     'için yerleşimin oda boyuyla kapandığı denetlenmedi'),
    ('axial position ASSUMED: front face at {x} mm from the injector face, '
     'generator layout rule {k} x max({m} mm, chamber length - grain stack '
     'length), kept inside the chamber; NO solver publishes the axial '
     'position of the grain',
     'eksendeki yer VARSAYIM: ön yüz enjektör yüzünden {x} mm uzakta; '
     'program yerleşim kuralı {k} × max({m} mm, oda boyu - yakıt yığını '
     'boyu), odanın içinde tutulur; yakıt bloğunun eksendeki yerini '
     'hiçbir çözücü yayımlamıyor'),
    # -- nozul
    ('{tip}; conv {a}, div {b} [{kunye}]',
     '{tip}; yakınsak {a}, ıraksak {b} [{kunye}]'),
    ('{a} deg', '{a}°'),
    ('SOURCE NOT STATED', 'KAYNAĞI BELİRTİLMEDİ'),
    ('GENERATOR DEFAULT', 'PROGRAM VARSAYIMI'),
    ('src: {ad}', 'kaynak: {ad}'),
    ('user_input', 'kullanıcı girdisi'),
    ('conical_default_30_15', 'konik, varsayılan 30°/15°'),
    ('bell', 'çan'),
    ('bell_{n}', '%{n} çan'),
    ('angle source NOT STATED by this analysis run (no '
     'nozzle_angles.angles_source)',
     'açının kaynağı bu analizde BELİRTİLMEDİ'),
    ('angles_source = "{ad}" - GENERATOR DEFAULT angles, NOT a user input '
     'and NOT an optimised contour',
     '{ad}: PROGRAM VARSAYIMI açılar; kullanıcı girdisi ya da eniyilenmiş '
     'kontur DEĞİL'),
    ('angles_source = "{ad}"', '{ad}'),
    ('{a} deg - this is the angle that sets the divergence loss ((1+cos '
     '{b})/2); machine the contour to it. The divergence half angle above is '
     'the {anlam}',
     '{a}°: ıraksama kaybını ((1+cos {b})/2) bu açı belirler; kontur buna '
     'göre işlenir. Yukarıdaki ıraksak yarım açı: {anlam}'),
    ('same as the divergence half angle - {anlam}',
     'ıraksak yarım açıyla aynı: {anlam}'),
    ('throat angle; the wall angle decreases toward the exit',
     'boğaz açısı; cidar açısı çıkışa doğru küçülür'),
    ('constant half angle', 'sabit yarım açı'),
    ('not drawn: the chamber wall is not published',
     'çizilmedi: oda cidarı yayımlanmadı'),
    ('no separate nozzle part: the channelled liner and the jacket run in '
     'one piece to the nozzle exit',
     'ayrı nozul parçası yok: kanallı astar ve ceket nozul çıkışına kadar '
     'tek parçadır'),
    ('{et} mm, drawn in this drawing and in the STEP and STL files '
     '[{kaynak}]',
     '{et} mm; bu çizimde, STEP ve STL dosyalarında aynı et çizildi '
     '[{kaynak}]'),
    ('two-layer regenerative wall stack published by this run '
     '(structural_analysis.chamber_structure: liner {a} mm + channels {b} '
     'mm + closeout {c} mm); the cooling jacket covers the nozzle to its '
     'exit',
     'bu çözümün iki katmanlı rejeneratif cidarı (astar {a} mm + kanal {b} '
     'mm + dış kabuk {c} mm); soğutma ceketi nozulu çıkışına kadar sarar'),
    ('nozzle_geometry.wall_thickness published by this run (basis: {d}, '
     'sized to nozzle_geometry.wall_safety_factor = {sf})',
     'bu çözümün nozul eti (dayanağı: {d}; emniyet katsayısı {sf} olacak '
     'biçimde boyutlandırıldı)'),
    ('nozzle_geometry.wall_thickness published by this run (basis: {d})',
     'bu çözümün nozul eti (dayanağı: {d})'),
    ('nozzle_geometry.wall_thickness published by this run',
     'bu çözümün nozul eti'),
    ('{ana}; the throat diameter could not be resolved either, so the '
     'generator fallback {d} mm was used inside that rule',
     '{ana}; boğaz çapı da çözülemedi, kuralda program yedeği {d} mm '
     'kullanıldı'),
    ('{ana}; the two-layer jacket stack could not be resolved ({neden})',
     '{ana}; iki katmanlı ceketin katmanları çözülemedi ({neden})'),
    ('ASSUMED generator rule max({a} mm, {b} x throat diameter) - this run '
     'publishes no nozzle_geometry.wall_thickness and NO structural or '
     'thermal analysis of the nozzle was performed',
     'VARSAYILAN program kuralı: max({a} mm, {b} × boğaz çapı); bu çözüm '
     'nozul eti yayımlamıyor, nozulun yapısal ya da ısıl analizi '
     'YAPILMADI'),
    ('insert_plus_structural_housing', 'boğaz parçası + yapısal gövde'),
    ('structural_throat_rule', 'boğazda yapısal kural'),
    ('drawn_nozzle_housing', 'tam motor çizimindeki nozul gövdesi'),
    ('manufacturing_minimum', 'imalat alt sınırı'),
    # -- enjektör
    ('{n} x d{d} mm ({tip})', '{n} × Ø{d} mm ({tip})'),
    ('type n/a', 'tipi belirtilmedi'),
    ('{ana}; equivalent plan {n} x d{d} mm NOT drilled',
     '{ana}; eşdeğer plan {n} × Ø{d} mm DELİNMEZ'),
    ('post d{a} mm; annulus bore d{b} mm; no tip holes',
     'direk Ø{a} mm; anülüs deliği Ø{b} mm; uç deliği yok'),
    ('post d{a} mm; annulus bore d{b} mm; {n} x d{c} mm tip holes at L_s '
     '{s} mm',
     'direk Ø{a} mm; anülüs deliği Ø{b} mm; {n} × Ø{c} mm uç deliği, '
     'L_s = {s} mm'),
    ('injector_type_conflict', 'enjektör tipi bildirimleri çelişiyor'),
    ('pintle_geometry_not_published', 'pintle geometrisi yayımlanmadı'),
    ('not_a_finite_positive_length', 'ölçü geçerli bir uzunluk değil'),
    ('inconsistent_with_post', 'anülüs deliği direk çapıyla uyuşmuyor'),
    ('tangential_holes_not_drawable', 'teğetsel uç delikleri çizilemiyor'),
    ('unknown_tip_hole_mode', 'uç deliği düzeni tanınmıyor'),
    ('chamber_diameter_not_published', 'oda çapı yayımlanmadı'),
    ('annulus_bore_not_inside_chamber', 'anülüs deliği odaya sığmıyor'),
    ('plate_diameter_not_published', 'plaka çapı yayımlanmadı'),
    ('annulus_bore_not_inside_plate', 'anülüs deliği plakaya sığmıyor'),
    # -- genel
    ('Hybrid and solid: 1.5 x MEOP hydrostatic before firing (AIAA S-080A). Liquid engine: 1.20 x MDP hydrostatic before firing (NASA-STD-5012C)',
     'Hibrit ve katı: ateşlemeden önce 1,5 × MEOP basıncında hidrostatik deney (AIAA S-080A). Sıvı motor: ateşlemeden önce 1,20 × MDP basıncında hidrostatik deney (NASA-STD-5012C)'),
    ('all dimensions printed in mm; input resolved as {birimler}',
     'bütün ölçüler mm; girdinin birimi: {birimler}'),
    ('normalised motor_geometry (SI)', 'motor geometrisi (SI, metre)'),
    ('declared m', 'metre (bildirilmiş)'),
    ('declared mm', 'milimetre (bildirilmiş)'),
    ('inferred m', 'metre (değerden çıkarıldı)'),
    ('inferred mm', 'milimetre (değerden çıkarıldı)'),
    ('declared:m', 'metre, bildirilmiş'),
    ('declared:mm', 'milimetre, bildirilmiş'),
    ('si', 'metre, değerden çıkarıldı'),
    ('mm', 'milimetre, değerden çıkarıldı'),
    ('motor_geometry', 'motor geometrisi'),
    (AXIS_CONVENTION_ROW,
     f'motor ekseni bu çizimde, STEP ve STL dosyalarında +{EXPORT_AXIS} '
     '(x = 0 enjektör yüzü)'),
)


@functools.lru_cache(maxsize=1)
def _schedule_value_patterns():
    """``SCHEDULE_VALUE_TR`` + iki katmanlı cidar notu, derlenmiş."""
    from hrma.export.cad_visualization import (
        TWO_LAYER_DRAWING_NOTE_EN, TWO_LAYER_DRAWING_NOTE_KEY)
    ek = (('{kaynak}; ' + TWO_LAYER_DRAWING_NOTE_EN, '{kaynak}; '
           + sozluk_metni(TWO_LAYER_DRAWING_NOTE_KEY, 'tr')),)
    return tuple((re.compile(re.sub(r'\\\{(\w+)\\\}', r'(?P<\1>.+?)',
                                    re.escape(en)), re.S), tr)
                 for en, tr in ek + SCHEDULE_VALUE_TR)


def schedule_value_tr(metin):
    """Ölçü tablosu değerinin Türkçesi.

    Karşılığı olmayan metin aynen döner ve rapor sözlüğünün
    ``cevrilmeyen_kaydi`` listesine girer."""
    metin = str(metin)
    for desen, tr in _schedule_value_patterns():
        m = desen.fullmatch(metin)
        if m:
            # Birim listesi virgülle ayrılmış adlardır, her biri ayrı çevrilir.
            return re.sub(r'\{(\w+)\}', lambda y: ', '.join(
                schedule_value_tr(p) for p in (
                    m.group(y.group(1)).split(', ')
                    if y.group(1) == 'birimler' else (m.group(y.group(1)),))),
                tr)
    ad = sozluk_metni('report.value.' + metin, 'tr')
    return ad if ad is not None else cevir(metin, 'tr')


def _schedule_sheets(rows):
    """Ölçü ve malzeme tablosu; sığmayan satır yeni yaprağa geçer."""
    tr = etkin_dil() == 'tr'
    # Türkçe yaprakta tek ad sütunu vardır, değer sütunu ona yaslanır.
    x_deger = FRAME[0] + 6.0 + SCHEDULE_TR_X_MM if tr else SCHEDULE_VALUE_X_MM
    en_cok = SCHEDULE_VALUE_W_MM + SCHEDULE_VALUE_X_MM - x_deger

    def bol(metin):
        satirlar, son = [], ''
        for k in str(metin).split():
            aday = f'{son} {k}'.strip()
            if son and _text_width(aday, TEXT_SMALL) > en_cok:
                satirlar.append(son)
                son = k
            else:
                son = aday
        return satirlar + [son]
    sayfalar, y = [[]], SCHEDULE_TOP_MM
    for ad, deger in rows:
        parca = bol(schedule_value_tr(deger) if tr else deger)
        boy = SCHEDULE_LINE_MM * len(parca) + 1.6
        if sayfalar[-1] and y - boy < SCHEDULE_BOTTOM_MM:
            sayfalar.append([])
            y = SCHEDULE_TOP_MM
        sayfalar[-1].append((y, ad, parca))
        y -= boy
    out = []
    for i, sayfa in enumerate(sayfalar, 1):
        ek = f' ({i}/{len(sayfalar)})' if len(sayfalar) > 1 else ''
        s = DrawingSheet((f'ÖLÇÜ VE MALZEME TABLOSU{ek}',
                          f'DIMENSION & MATERIAL SCHEDULE{ek}'), 1.0,
                         (0.0, 0.0))
        s.text(FRAME[0] + 6.0, SCHEDULE_TOP_MM + 7.0,
               _iki('Ölçü', 'Parameter'), TEXT_H, bold=True)
        s.text(x_deger, SCHEDULE_TOP_MM + 7.0, _iki('Değer', 'Value'),
               TEXT_H, bold=True)
        s.paper_line((FRAME[0] + 4.0, SCHEDULE_TOP_MM + 4.5),
                     (FRAME[2] - 4.0, SCHEDULE_TOP_MM + 4.5), 'frame')
        for y, ad, parca in sayfa:
            s.text(FRAME[0] + 6.0, y,
                   SCHEDULE_LABEL_TR.get(ad, ad) if tr else ad, TEXT_SMALL)
            if ad in SCHEDULE_LABEL_TR and not tr:
                s.text(FRAME[0] + 6.0 + SCHEDULE_TR_X_MM, y,
                       SCHEDULE_LABEL_TR[ad], TEXT_SMALL)
            for k, m in enumerate(parca):
                s.text(x_deger, y - SCHEDULE_LINE_MM * k, m, TEXT_SMALL)
        out.append(s)
    return out


# ---------------------------------------------------------------------------
# DXF imalat çizimi
# ---------------------------------------------------------------------------

#: ÖH D24 / OH-D23-06 — DXF'in İÇERİKTEN BAĞIMSIZ (kararsız) alanları.
#:
#: ÖLÇÜLDÜ (taban 88a29d3, ``once.json`` M2): ``/api/export-dxf`` aynı ağaçta,
#: aynı gövdeyle art arda üç kez çağrıldığında HER seferinde HTTP 200 ve
#: **45.491 bayt** dönüyor ama sha256 ÜÇÜ DE FARKLI çıkıyordu. Bu yüzden
#: hüküm çapalarında DXF ucu her koşuda "değişti" işaretleniyor, gerçek bir
#: gerileme ile kütüphane damgası ayırt edilemiyordu.
#:
#: Kararsızlığın kaynağı ölçülerek altı yere indirildi (ezdxf 1.4.4):
#:   $TDCREATE / $TDUPDATE   -> Julian gün, çağrı ANI
#:   $FINGERPRINTGUID        -> her belgede yeni rastgele GUID
#:   $VERSIONGUID            -> her YAZIMDA yeni rastgele GUID
#:   CREATED_BY_EZDXF        -> "<sürüm> @ <ISO zaman>" (belge kurulurken)
#:   WRITTEN_BY_EZDXF        -> "<sürüm> @ <ISO zaman>" (yazım anında)
#:
#: Hiçbiri ÇİZİM değildir; altısı da imalatçıya giden geometriyi etkilemez.
#: Ürün dosyasındaki gerçek zaman damgası KORUNUR (uydurma tarih yazılmaz —
#: sabit bir sahte tarih basmak, dosyayı açan kişiye yalan söylemek olurdu);
#: kıyaslayan taraf ``canonicalize_dxf_text`` ile bu altı alanı maskeler ve
#: geriye yalnız çizimin kendisi kalır.
DXF_UNSTABLE_HEADER_VARS = ('$TDCREATE', '$TDUPDATE', '$TDUCREATE',
                            '$TDUUPDATE', '$FINGERPRINTGUID', '$VERSIONGUID')
#: Maskelenen alanın yerine yazılan sabit. Bir değer DEĞİL, "burada içerikten
#: bağımsız bir damga vardı" beyanıdır.
DXF_CANONICAL_PLACEHOLDER = '<HRMA-CANONICALIZED>'


def canonicalize_dxf_text(text):
    """DXF metnini KIYASLANABİLİR hâle getirir (ÖH D24 / OH-D23-06).

    Yalnız ``DXF_UNSTABLE_HEADER_VARS`` başlık değişkenlerinin değer satırı ve
    ezdxf'in ``<sürüm> @ <ISO zaman>`` künye dizeleri sabit bir yer tutucuyla
    değiştirilir. Geometri, katman, metin ve ölçü satırlarına DOKUNULMAZ:
    çizimde gerçek bir değişiklik olursa kanonik metin de değişir, yani bu
    kanonikleştirme bir gerilemeyi GİZLEMEZ.

    Girdi ``str`` ya da ``bytes`` olabilir; dönüş girdiyle aynı türdedir.
    """
    ham_bytes = isinstance(text, (bytes, bytearray))
    s = text.decode('utf-8', 'replace') if ham_bytes else text

    satirlar = s.split('\n')
    # DXF etiket akışı satır çiftidir: grup kodu satırı, sonra değer satırı.
    # Başlık değişkeninin adı bir değer satırıdır; onu izleyen grup kodu (9
    # değil, ör. 40/5) ve ardından gelen satır o değişkenin DEĞERİdir.
    for i, satir in enumerate(satirlar):
        if satir.strip() in DXF_UNSTABLE_HEADER_VARS and i + 2 < len(satirlar):
            satirlar[i + 2] = DXF_CANONICAL_PLACEHOLDER
    s = '\n'.join(satirlar)

    # ezdxf künyesi: "1.4.4 @ 2026-09-05T07:41:20.709149+00:00"
    s = re.sub(r'^\d+\.\d+(?:\.\d+)?[a-z0-9]* @ \d{4}-\d{2}-\d{2}T[^\n]*$',
               DXF_CANONICAL_PLACEHOLDER, s, flags=re.M)
    return s.encode('utf-8') if ham_bytes else s


def register_dxf_classes_in_fixed_order(doc):
    """DXF ``CLASSES`` bölümünü yazımdan ÖNCE sabit sırayla kurar.

    ÖH V3 CAD · CADI D-T6-2. ÖLÇÜLDÜ (14 Eki, ezdxf 1.4.4, aynı belge,
    ``PYTHONHASHSEED`` 0-7): ``CLASSES`` bölümünde ``LAYOUT`` ve
    ``ACDBPLACEHOLDER`` sınıflarının yazım sırası süreçten sürece
    değişiyordu (8 tohumun 2'sinde ``LAYOUT`` önde). Kök: ezdxf
    ``ClassesSection.add_required_classes`` kullanılan varlık tiplerini bir
    KÜMEDEN (``EntityDB.dxf_types_in_use() -> set``) gezerek ekler; dize
    özetleri süreç başına rastgele tohumlandığı için sıra da rastgeledir.
    (CADI'nin F1 notu bu farkı 'OBJECTS' bölümünde sanmıştı; satır 1325/1341
    ``CLASSES`` bölümüdür, OBJECTS'teki nesne sırası tohumdan bağımsızdır.)
    İçerik aynıydı, bayt değil: aynı girdi iki indirmede farklı sha256
    veriyordu.

    Çözüm ezdxf'in kendi kuralını SABİT sırayla önceden uygular: önce sürüm
    için zorunlu sınıflar (ezdxf'in liste sırası), sonra kullanılan varlık
    tipleri ADA GÖRE sıralı. ``saveas`` aynı kuralı yeniden uygular, ama
    kayıtlı sınıfı tekrar eklemez; geriye eklenecek bir şey kalmaz. Sınıf
    kümesi değişmez (yalnız sıra sabitlenir); ezdxf'in zorunlu liste adları
    bulunamazsa (sürüm değişikliği) yalnız sıralı adım uygulanır — sıra yine
    belirlenimcidir.
    """
    doc.commit_pending_changes()
    try:
        from ezdxf.sections.classes import REQUIRED_CLASSES, REQ_R2004
        zorunlu = REQUIRED_CLASSES.get(doc.dxfversion, REQ_R2004)
    except ImportError:
        zorunlu = ()
    for ad in zorunlu:
        doc.classes.add_class(ad)
    for ad in sorted(doc.entitydb.dxf_types_in_use()):
        doc.classes.add_class(ad)


def save_dxf_deterministic(doc, path):
    """``doc.saveas(path)``; sınıf tablosu önce sabit sırayla kurulur."""
    register_dxf_classes_in_fixed_order(doc)
    doc.saveas(path)


@_belge_dili
def generate_dxf(motor_results, out_path=None):
    """2D imalat çizimi (DXF R2010): iç akış yolu + kamara + grain profili.

    Birim: MİLİMETRE — dosyaya ``$INSUNITS = 4`` olarak da yazılır (A2).
    Eşzamanlılık: ``out_path`` verilmezse her çağrı kendi geçici dizinini alır
    ve dosya atomik yazılır (D1).
    """
    import ezdxf

    # Birim TEK noktada çözülür ve kontur örnekleyicisine de NORMALİZE sözlük
    # verilir; aksi hâlde ham katı/sıvı yanıtında kontur 1000× büyük çıkıyordu
    # (ölçüldü: ham katı girdide z aralığı 0..174 848 mm, normalize edilmişte
    # 0..174.7 mm).
    yapraklar, plan, motor_results, d = drawing_sheets(motor_results)
    # Ad dosya yoluna giriyor: mutlak yol / '..' geçmesin (K-1).
    name = safe_name((motor_results or {}).get('motor_name'))
    if out_path is None:
        purge_stale_workspaces()
        out_path = os.path.join(
            new_workspace('hrma_dxf_'),
            f"{name}_profile_{datetime.now().strftime('%Y%m%d')}.dxf")
    out_path = os.path.abspath(out_path)

    doc = ezdxf.new('R2010', setup=True)
    # Geometri mm; başlık da mm demeli. ezdxf varsayılanı 6 (metre) —
    # ayarlanmadığında CAD çizimi 1000× büyük ölçeklendiriyordu.
    doc.header['$INSUNITS'] = DXF_INSUNITS_MILLIMETERS
    doc.layers.add('CONTOUR', color=1)      # kırmızı — iç akış yolu
    doc.layers.add('OUTLINE', color=5)      # mavi — dış duvarlar
    doc.layers.add('CENTERLINE', color=3)   # yeşil — eksen
    # Uzun künye satırları dosyada kalır, çizimde görünmez: okuyan yazıları
    # NOTES katmanındadır. Katmanı açan kaynağın tam metnini görür.
    doc.layers.add(DXF_PROVENANCE_LAYER, color=7).off()
    for ad, renk, tip, _kal in SHEET_LAYERS.values():
        doc.layers.add(ad, color=renk, linetype=tip)
    doc.styles.add('HRMA', font='DejaVuSans.ttf')
    doc.header['$LTSCALE'] = yapraklar[0].den
    doc.header['$PROJECTNAME'] = f"HRMA plan {plan['plan_signature']}"
    msp = doc.modelspace()

    L, rc = d['L'], d['D_ch'] / 2
    # İç akış yolu: enjektör yüzünden nozul çıkışına. V301 CAD-2 kalem 6:
    # iç kontur, et ve dış kontur STEP/STL/kütle/montaj planıyla TEK
    # kaynaktan (``cad_visualization.nozzle_wall_profile``). Eskiden DXF
    # örnekleyiciyi kendisi çağırıyor ve lüle dış duvarını hiç çizmiyordu.
    from hrma.export.cad_visualization import nozzle_wall_profile
    noz_profile = nozzle_wall_profile(motor_results, unit='mm')
    meta = noz_profile['meta']
    noz = [(L + z, r) for z, r in noz_profile['inner']]
    noz_dis = [(L + z, r) for z, r in noz_profile['outer']]
    # V310/T23: ablatif motorda kabuk astarın dışındadır; dış yüz gaz
    # konturu + et değil, plandaki kabuk ve astar kesitidir (STEP ile aynı).
    from hrma.export.ablative_shell import shell_sections
    ablatif = shell_sections(plan)

    upper = [(0.0, rc)] + noz
    lower = [(z, -r) for z, r in upper]
    msp.add_lwpolyline(upper, dxfattribs={'layer': 'CONTOUR'})
    msp.add_lwpolyline(lower, dxfattribs={'layer': 'CONTOUR'})
    # Lüle duvarı: dış kontur + giriş ve çıkış yüzleri (STEP katısının
    # kapalı kesiti: iç kontur + ters dış kontur), iki yanda.
    doc.layers.add(DXF_NOZZLE_WALL_LAYER, color=4)
    if ablatif is not None:
        doc.layers.add(DXF_LINER_LAYER, color=30)
        for s in (1, -1):
            for kesit, katman in [(ablatif['shell']['L10'],
                                   DXF_NOZZLE_WALL_LAYER)] + [
                                       (v, DXF_LINER_LAYER)
                                       for v in ablatif['liner']]:
                msp.add_lwpolyline([(x, s * r) for x, r in kesit], close=True,
                                   dxfattribs={'layer': katman})
    for s in ((1, -1) if ablatif is None else ()):
        msp.add_lwpolyline([(x, s * r) for x, r in noz_dis],
                           dxfattribs={'layer': DXF_NOZZLE_WALL_LAYER})
        for (x_i, r_i), (x_d, r_d) in ((noz[0], noz_dis[0]),
                                       (noz[-1], noz_dis[-1])):
            msp.add_lwpolyline([(x_i, s * r_i), (x_d, s * r_d)],
                               dxfattribs={'layer': DXF_NOZZLE_WALL_LAYER})

    # V301 CAD-2 kalem 8 (L-KABUK DEVİR 1a/1c): iki katmanlı rejeneratif
    # cidarın katman sınırları — kamara (0..L) ve ceketli lüle boyunca,
    # STEP/STL ile TEK çözümleyiciden (``two_layer_wall_cad_geometry``).
    katman_satiri = None
    iki = noz_profile.get('two_layer')
    if iki is None:
        from hrma.export.cad_visualization import two_layer_wall_cad_geometry
        try:
            iki = two_layer_wall_cad_geometry(motor_results)
        except ValueError as _hata:
            iki = None
            katman_satiri = ('TWO-LAYER WALL: layers NOT drawn - '
                             + str(_hata))
    if iki is not None:
        doc.layers.add(DXF_WALL_LAYERS_LAYER, color=6)
        for ofset in (iki['liner_mm'], iki['interface_mm']):
            for s_ in (1, -1):
                msp.add_lwpolyline([(0.0, s_ * (rc + ofset)),
                                    (L, s_ * (rc + ofset))],
                                   dxfattribs={'layer': DXF_WALL_LAYERS_LAYER})
                if noz_profile.get('two_layer') is not None:
                    msp.add_lwpolyline(
                        [(x, s_ * (r + ofset)) for x, r in noz],
                        dxfattribs={'layer': DXF_WALL_LAYERS_LAYER})
        katman_satiri = (
            f"TWO-LAYER WALL (layer {DXF_WALL_LAYERS_LAYER}): liner "
            f"{iki['liner_mm']:.2f} mm + channel/rib layer "
            f"{iki['channel_mm']:.2f} mm ({iki['liner']['material']}) | "
            f"closeout {iki['closeout_mm']:.2f} mm "
            f"({iki['closeout']['material']}); "
            + ('chamber and jacketed nozzle' if noz_profile.get('two_layer')
               else 'chamber only (the jacket does not reach the nozzle '
                    'exit)')
            + f"; {iki['n_channels'] if iki['n_channels'] else '-'} channels "
            + ('cut in the liner (section on layer PARTS)' if any(
                p['geometry']['kind'] == 'channel_array'
                for p in plan['parts']) else
               'NOT cut (channel/rib layer drawn as its envelope)'))

    # Kamara dış duvarı — kalınlık YALNIZ yapısal analizden gelir.
    # A8: burası da ``chamber_analysis`` anahtarını arıyor, katı/sıvı motorda
    # bulamayınca 0.045·D uydurmasına düşüyordu. Artık üç şemayı tanıyan tek
    # çözümleyici kullanılır; değer yoksa dış duvar ÇİZİLMEZ ve çizim bunu
    # yazıyla söyler (imalatçı uydurma bir et kalınlığı ölçmesin).
    from hrma.export.cad_visualization import (
        _chamber_wall_design, _wall_sf_basis_text)
    wall_design = _chamber_wall_design(motor_results)
    wall_m, wall_src = wall_design['thickness_m'], wall_design['source']
    wall = (wall_m * 1000.0) if wall_m is not None else None
    if ablatif is not None:
        for s in (1, -1):
            msp.add_lwpolyline(
                [(x, s * r) for x, r in ablatif['shell']['L05']], close=True,
                dxfattribs={'layer': 'OUTLINE'})
    elif wall is not None:
        for s in (1, -1):
            msp.add_lwpolyline(
                [(0, s * (rc + wall)), (L, s * (rc + wall))],
                dxfattribs={'layer': 'OUTLINE'})
        msp.add_lwpolyline([(0, -(rc + wall)), (0, rc + wall)],
                           dxfattribs={'layer': 'OUTLINE'})

    # ÖH V3 CAD A2 · U5 — ÖN KAPAK BEYANI. ÖLÇÜLDÜ (7 Eki CAD kontrolü,
    # ezdxf): x = 0'da tek dikey çizgi var, kapak kalınlığı bu görünüşte
    # çizilmiyor ve hiçbir yerde yazmıyordu; STEP aynı kapağı x < 0'da katı
    # olarak çiziyor. Kapağı ÇİZMEK mevcut bir bekçiyi kırar
    # (``tests/test_faz5_cizim_birim.py::TestUcDosyaAyniMotor::
    # test_dxf_axial_span_matches_the_step_solid`` DXF ⟷ STEP farkının
    # TAM kapak kadar olmasını, yani kapağın çizilmemesini sabitliyor) —
    # bu yüzden kalınlık STEP/STL ile TEK çözümleyiciden (``_front_cap_design``)
    # okunup ADIYLA yazılır, çizimi ana model kararına devredildi.
    cap = None
    cap_line = ('CLOSURE HEAD: not available - the chamber wall is not '
                'available from the analysis, so the head that closes it is '
                'not modelled')
    if wall is not None:
        from hrma.export.cad_visualization import _front_cap_design
        cap_design = _front_cap_design(motor_results, wall_mm=wall,
                                       bore_radius_mm=rc)
        cap = cap_design['thickness_mm']
        cap_line = (
            (f"CLOSURE HEAD = {cap:.2f} mm"
             + (f" (dished, {cap_design['length_mm']:.2f} mm deep overall)"
                if cap_design.get('type') == 'dished' else '')
             + ', drawn at x < 0 in the STEP and '
             'STL solids and NOT drawn in this view (the outline starts at '
             f"the head inner face x = 0) [{cap_design['source']}]")
            if cap else
            'CLOSURE HEAD: NOT RESOLVED - '
            + str(cap_design.get('source') or NOT_RESOLVED))

    # Grain profili — YALNIZ sonuçta gerçekten grain varsa çizilir.
    # H4-1: burada sabit yedekler vardı (0.24 m boy, Ø0.03→0.05 m port) ve
    # sıvı motorda devreye girip imalat çizimine olmayan bir katı yakıt
    # bloğu koyuyordu. Grain yoksa hiçbir şey çizilmez; not yazıyla düşülür.
    grain = d['grain']
    grain_position_note = None
    grain_clearance_note = None
    if grain is not None:
        # ÖH V3 CAD A1 · H3 / A2 · H7 — yığın planı ve ön yüz STEP/STL ile
        # TEK kaynaktan (``_grain_layout``). ÖLÇÜLDÜ (7 Eki CAD kontrolü,
        # örnek katı BATES): bu çizim taneyi TEK dikdörtgen olarak 36,4 mm'den
        # çiziyordu; aynı isteğin STEP'i 3 x 120 mm segmenti 2 mm aralıkla
        # 35,0 mm'den çiziyordu (A1 devri D-A2-3 / D-A2-5).
        yigin, yer = _grain_layout(motor_results, L, grain['L_g'])
        zg0 = yer['front_mm']
        seg, gap, n_seg = yigin['segment_mm'], yigin['gap_mm'], yigin['n']
        from hrma.export.cad_visualization import (
            _grain_outer_radius_m, grain_radial_clearance_note)
        r_go_m, _r_go_src = _grain_outer_radius_m(motor_results)
        r_go = (r_go_m * 1000.0) if r_go_m is not None else None
        for i_seg in range(n_seg):
            z_a = zg0 + i_seg * (seg + gap)
            z_b = z_a + seg
            for s in (1, -1):
                msp.add_lwpolyline(
                    [(z_a, s * grain['d_p0'] / 2), (z_b, s * grain['d_p0'] / 2)],
                    dxfattribs={'layer': 'OUTLINE'})
                if r_go is not None:
                    # Segmentin iki uç yüzü (port -> tane dış çapı). Uç yüz
                    # bir YANMA yüzeyidir; BATES'in nötr eğrisi bu altı
                    # cepheden gelir — çizimde de görünür.
                    for z_u in (z_a, z_b):
                        msp.add_line((z_u, s * grain['d_p0'] / 2),
                                     (z_u, s * r_go),
                                     dxfattribs={'layer': 'OUTLINE'})
        zg1 = zg0 + yigin['stack_mm']
        port_text = (f"grain {grain['L_g']:.1f} mm"
                     + (f" ({n_seg} segments x {seg:.1f} mm"
                        + (f", gap {gap:.1f} mm" if gap > 0.0 else ', flush')
                        + ')' if n_seg > 1 else '')
                     + f", port Ø{grain['d_p0']:.1f}"
                     + (f"→{grain['d_pf']:.1f} mm" if grain['d_pf'] is not None
                        else ' mm (final port not reported)'))
        grain_label = ((zg0 + zg1) / 2, port_text)
        grain_position_note = 'GRAIN AXIAL POSITION: ' + yer['note']
        if r_go is not None:
            # ÖH V3 CAD A2 · H6 — astar/yalıtım çizilmez; pay beyan edilir.
            grain_clearance_note = (
                'GRAIN RADIAL CLEARANCE: '
                + grain_radial_clearance_note(motor_results, rc, r_go))
    else:
        grain_label = (0.0, 'SOLID GRAIN: ' + (d['grain_reason'] or NOT_RESOLVED))

    # Eksen çizgisi
    z_end = noz[-1][0] if noz else L
    msp.add_line((-15, 0), (z_end + 15, 0),
                 dxfattribs={'layer': 'CENTERLINE', 'linetype': 'CENTER'})

    # Ölçü metinleri (basit, imalatçıya yeterli açıklıkta)
    y_wall = rc + (wall if wall is not None else 0.0)
    if ablatif is not None:
        y_wall = ablatif['outer_radius_mm']
    # ÖH Z2 (defter P9B2-07, kritik): cidar etiketi tek satırdı ve o satır
    # katı/sıvı motorda koşulsuz "verified against the pressure load"
    # diyordu. Ölçüldü (27 Ağustos 2026): SF 0,8463 olan (yani 1'in altında
    # kalan!) bir kabin DXF'i bu damgayı taşıyor, yapısal analizin
    # "önerilen 23,18 mm" notu ise hiçbir çıktıya basılmıyordu. Etiket artık
    # üç satır: ÇİZİLEN kalınlık + künye, yapısal ÖNERİ, ve emniyet
    # katsayısının durumu (ölçülmüşse sayı; değilse NEDEN olmadığı).
    if wall is None:
        wall_lines = ['WALL THICKNESS: NOT AVAILABLE FROM THE ANALYSIS - '
                      'outer profile not drawn']
    else:
        wall_lines = [f"WALL THICKNESS = {wall:.2f} mm [{wall_src}]"]
        if wall_design['recommended_mm'] is not None:
            delta = ('' if abs(wall - wall_design['recommended_mm']) <= 1e-6
                     else '  ** DRAWN WALL IS NOT THE RECOMMENDED ONE **')
            wall_lines.append(
                'STRUCTURAL SIZING RECOMMENDS = '
                f"{wall_design['recommended_mm']:.2f} mm{delta}")
        sf = wall_design['safety_factor']
        measured = wall_design['safety_factor_is_measured']
        if measured is not None and sf is not None:
            # Sayı her iki hâlde de basılır (1'in altındaki bir katsayıyı
            # gizlemek en tehlikeli yöndür); DOĞRULAMA iddiası ise yalnız
            # gerçekten kazanıldıysa yapılır.
            wall_lines.append(
                f"SAFETY FACTOR AT THE DRAWN WALL = {sf:.4f}"
                + ('' if sf >= 1.0 else
                   '  ** BELOW 1.0 - THE DRAWN WALL FAILS AT THIS PRESSURE **')
                + ('' if measured else '  (NOT A VERIFICATION)'))
            if measured is False:
                wall_lines.append(
                    'SAFETY FACTOR BASIS: '
                    + (wall_design['safety_factor_basis']
                       or _wall_sf_basis_text(wall_design)))
        else:
            wall_lines.append(
                'SAFETY FACTOR AT THE DRAWN WALL: NOT PUBLISHED BY THIS '
                'ANALYSIS')
            wall_lines.append(
                'SAFETY FACTOR BASIS: '
                + (wall_design['safety_factor_basis']
                   or _wall_sf_basis_text(wall_design)))

    # ÖH Z5S: çizimin BEYAN ETMEDİĞİ üreteç kararları artık dosyada yazar.
    # Sıra önemli: hiçbiri "WALL THICKNESS" ile BAŞLAMAZ — kardeş bekçi
    # (test_faz4_export_geometri) o önekten kamara cidarını okuyor ve araya
    # giren bir satır ölçüyü kaçırtırdı.
    tail_lines = [
        f"NOZZLE DIVERGENT LENGTH: {meta['divergent_length_source']}",
        # P9B2-10: açıların kaynağı çözücünün kendi beyanından.
        'NOZZLE HALF ANGLES: ' + _nozzle_angle_source(motor_results),
        # P9B2-29: "WALL THICKNESS" ölçüsü YALNIZ kamaraya ait. ÖH V3 CAD
        # A1 · H2: STEP'in lüle eti kaynağı artık gerçeği söyler. V301
        # CAD-2 kalem 6: DXF lüle duvarını çizer; satır çizileni anlatır.
        _nozzle_wall_note_dxf(noz_profile) if ablatif is None else (
            'NOZZLE WALL: the metal shell lies OUTSIDE the ablative liner '
            f'(layer {DXF_NOZZLE_WALL_LAYER}; liner sections on layer '
            f"{DXF_LINER_LAYER}); chamber shell bore Ø{ablatif['bore_mm']:.2f}"
            ' mm; the same plan as the STEP and STL solids'),
        # P9B2-28: eksen sözleşmesi.
        AXIS_CONVENTION_NOTE,
        'ALL DIMENSIONS IN MILLIMETRES ($INSUNITS=4)',
        # H4-2: geometrinin hangi girdi biriminden çevrildiği dosyada yazar.
        'INPUT UNITS: ' + _unit_note(d['units']),
    ]
    if grain_position_note is not None:
        # P9B2-22: grain'in eksenel konumu bir üreteç kuralı — beyan edilir.
        tail_lines.insert(1, grain_position_note)
    if grain_clearance_note is not None:
        tail_lines.insert(2, grain_clearance_note)
    tail_lines.insert(0, cap_line)
    if katman_satiri is not None:
        tail_lines.insert(1, katman_satiri)

    labels = [
        (L / 2, y_wall + 12, f"L_chamber = {L:.1f} mm"),
        (L + meta['z_throat'],
         (d['d_t'] / 2 if d['d_t'] is not None else rc) + 14,
         'Ø_throat = ' + _mm_text(d['d_t'], '{:.2f}')),
        (z_end, (d['d_e'] / 2 if d['d_e'] is not None else rc) + 14,
         'Ø_exit = ' + _mm_text(d['d_e'], '{:.2f}')),
        (-10, rc + 8, f"Ø_chamber = {d['D_ch']:.1f} mm"),
        (grain_label[0], -(y_wall + 16), grain_label[1]),
    ] + [
        (0.0, -(y_wall + 30 + 10 * i), text)
        for i, text in enumerate(wall_lines)
    ] + [
        (0.0, -(y_wall + 30 + 10 * (len(wall_lines) + i)), text)
        for i, text in enumerate(tail_lines)
    ]
    for x, y, text in labels:
        msp.add_text(text, dxfattribs={'layer': 'TEXT', 'height': 5.0}
                     ).set_placement((x, y))

    # Yapraklar: her biri 1:1 ölçüde, çerçevesi ölçeği kadar büyük; alt alta.
    # Birinci yaprağın kesiti motorun kendi koordinatlarındadır.
    dy, tarih = 0.0, datetime.now().strftime('%Y-%m-%d')
    for i, y in enumerate(yapraklar, 1):
        _title_block(y, name, i, len(yapraklar), tarih, plan)
        if i > 1:
            dy -= (y.den * (SHEET_H_MM - y.origin[1]) + DXF_SHEET_GAP_MM)
        _sheet_to_dxf(msp, y, dy)
        dy -= y.den * y.origin[1]

    atomic_produce(out_path,
                   lambda yol: save_dxf_deterministic(doc, yol))
    return out_path
