"""Parça listesi (BOM) ve paket README'si — dışa aktarılan katılardan.

CAD geçişi (CV-8, 23 Ara 2026). STEP, STL ve çizimle AYNI ``ExportBundle``
okunur: hacim katının kendisinden (uyarlamalı integral), malzeme ve ölçüler
plan kaydından gelir. Burada ölçü ya da malzeme TÜRETİLMEZ:

* Yoğunluğu bilinmeyen parçanın kütlesi boştur ve nedeni ``mass_reason``dadır;
  toplam da o zaman eksik sayılır (``mass_complete``).
* Çizilmeyen parçalar ``not_modelled`` listesinde nedeniyle durur; liste
  motorun tamamını tarif eder.
* Her ölçünün yanında kaynak kısaltması vardır (``SOURCE_TAGS``); çizimdeki
  kısaltmalar da bu tablodan okunur.
"""

import csv
import io
import json

PARTS_LIST_SCHEMA = 'hrma.parts_list/1'

#: Plan kaynak türü -> çizimde ve listede görünen kısaltma (B1 §3.8).
SOURCE_TAGS = {
    'solver': 'H', 'user': 'K', 'standard': 'S', 'assumed': 'Y',
    'typical': 'T',
}
#: Kısaltmaların açıklaması (TR, EN).
SOURCE_TAG_TEXT = {
    'H': ('hesap: çözücünün yayımladığı değer',
          'solver: value published by the analysis'),
    'K': ('kullanıcı: girdide verilen değer', 'user: value given as input'),
    'S': ('standart: standart tablosu', 'standard: standard table'),
    'Y': ('yerleşim: HRMA yerleşim kuralı, hesap değil',
          'placement: HRMA layout rule, not a calculation'),
    'T': ('tipik: genel uygulama değeri', 'typical: common practice value'),
}

#: CSV sütunları; sıra sabittir.
CSV_COLUMNS = ('item', 'name', 'file', 'class', 'material', 'density_kg_m3',
               'volume_mm3', 'mass_kg', 'length_mm', 'outer_diameter_mm',
               'dimensions', 'source_types', 'note')

#: Sınıf adlarının kullanıcı metni (TR, EN).
CLASS_TEXT = {
    'pressure_boundary': ('basınç sınırı', 'pressure boundary'),
    'structural': ('yapısal', 'structural'),
    'seal': ('conta', 'seal'),
    'fastener': ('bağlantı elemanı', 'fastener'),
    'propellant': ('yakıt', 'propellant'),
    'thermal': ('ısıl koruma', 'thermal protection'),
    'appearance': ('görünüş', 'appearance'),
}


def source_tag(source):
    """Kaynak kaydının kısaltması; tanınmayan tür ``'?'`` (sessiz geçmez)."""
    return SOURCE_TAGS.get((source or {}).get('kind'), '?')


def dimension_rows(part):
    """Parça kaydının ölçüleri: ``[{name, value, unit, tag, source}]``."""
    satirlar = []
    for ad, d in (part.get('dims') or {}).items():
        if not isinstance(d, dict) or d.get('value') is None:
            continue
        kaynak = d.get('source') or {}
        birim = next((b for son, b in (('_mm', 'mm'), ('_deg', 'deg'))
                      if ad.endswith(son)), None)
        satirlar.append({
            'name': ad[:-len(birim) - 1] if birim else ad,
            'value': d['value'], 'unit': birim,
            'tag': source_tag(kaynak),
            'source': kaynak.get('field') or kaynak.get('rule')
            or kaynak.get('table') or kaynak.get('typical')})
    for h in (part.get('geometry') or {}).get('holes') or ():
        satirlar.append({
            'name': f"{h['circuit']}_holes", 'value': h['d_mm'], 'unit': 'mm',
            'count': h['n'], 'tag': 'H', 'source': h.get('diameter_field')})
    return satirlar


def parts_list(bundle, motor_data=None):
    """Dışa aktarılan motorun parça listesi (JSON'a uygun sözlük); hacimler
    katıların kendisinden."""
    return _parts_list(
        bundle.plan, bundle.parts, bundle.volumes,
        {ad: k for k, v in bundle.components.items() for ad, _k in v},
        motor_data)


def plan_parts_list(plan, motor_data=None):
    """Aynı liste, katı kurmadan: hacimler planın kendi hacmidir.

    Eğri kenarlı parçada plan hacmi kiriş yaklaşımıdır (ölçülen en büyük
    fark 1,2e-4); çizimdeki tabloda üç basamak yazıldığı için fark görünmez.
    İndirilen CSV ve JSON her zaman ``parts_list``tendir."""
    return _parts_list(plan, plan['parts'],
                       {p['name']: p['volume_mm3'] for p in plan['parts']},
                       {}, motor_data)


def _parts_list(plan, parcalar, hacimler, dosya, motor_data):
    from hrma.export.assembly_mass import part_density
    satirlar, toplam, tam = [], 0.0, True
    for i, p in enumerate(parcalar, 1):
        hacim = hacimler[p['name']]
        rho, rho_kaynak = part_density(p, plan['motor_type'], motor_data)
        kutle = None if rho is None else hacim * 1e-9 * rho
        if kutle is None:
            tam = False
        else:
            toplam += kutle
        olculer = dimension_rows(p)
        kutu = p['bbox_mm']
        malzeme = p.get('material') if isinstance(p.get('material'), dict) \
            else {}
        satirlar.append({
            'item': i, 'id': p['id'], 'name': p['name'],
            'file': dosya.get(p['name']), 'class': p['class'],
            'material': malzeme.get('key'),
            'material_source': malzeme.get('field'),
            'density_kg_m3': rho,
            'density_source': (rho_kaynak.get('field')
                               if rho is not None else None),
            'volume_mm3': hacim, 'mass_kg': kutle,
            'mass_reason': None if kutle is not None else
            f'no mass: the result does not publish {rho_kaynak}',
            'length_mm': kutu['x_mm'][1] - kutu['x_mm'][0],
            'outer_diameter_mm': 2.0 * kutu['r_mm'][1],
            'dimensions': olculer,
            'source_types': sorted({o['tag'] for o in olculer}),
            'declared': list(p.get('declared') or ())})
    return {
        'schema': PARTS_LIST_SCHEMA,
        'motor_type': plan['motor_type'],
        'plan_signature': plan['plan_signature'],
        'units': {'length': 'mm', 'volume': 'mm3', 'mass': 'kg',
                  'density': 'kg/m3'},
        'rows': satirlar,
        'total_mass_kg': toplam if tam else None,
        'mass_of_known_parts_kg': toplam,
        'mass_complete': tam,
        'source_tags': {k: {'tr': v[0], 'en': v[1]}
                        for k, v in SOURCE_TAG_TEXT.items()},
        'not_modelled': [
            {'id': n['id'], 'name': n['name'], 'class': n.get('class'),
             'reason_code': n['reason_code'], 'reason': n['reason']}
            for n in plan['not_modelled']],
        'status': 'complete' if all(
            not is_gap(n) for n in plan['not_modelled']) else 'partial',
    }


def _hucre(v):
    """CSV hücresi: hesap tablosunun formül sayacağı metin kaçırılır."""
    if v is None:
        return ''
    if isinstance(v, str) and v[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + v
    return v


def _olcu_metni(o):
    adet = f"{o['count']} x " if o.get('count') else ''
    birim = f" {o['unit']}" if o['unit'] else ''
    return f"{o['name']} = {adet}{o['value']:.6g}{birim} [{o['tag']}]"


def parts_list_csv(liste):
    """Parça listesinin CSV metni (UTF-8, ``CSV_COLUMNS``)."""
    out = io.StringIO()
    y = csv.writer(out, lineterminator='\n')
    y.writerow(CSV_COLUMNS)
    for s in liste['rows']:
        y.writerow([_hucre(v) for v in (
            s['item'], s['name'], s['file'], s['class'], s['material'],
            s['density_kg_m3'], round(s['volume_mm3'], 6), s['mass_kg'],
            round(s['length_mm'], 6), round(s['outer_diameter_mm'], 6),
            '; '.join(_olcu_metni(o) for o in s['dimensions']),
            ' '.join(s['source_types']), s['mass_reason'])])
    for n in liste['not_modelled']:
        y.writerow([_hucre(v) for v in (
            '', n['name'], '', n['class'], '', '', '', '', '', '', '', '',
            f"not modelled ({n['reason_code']}): {n['reason']}")])
    return out.getvalue()


def parts_list_json(liste):
    return json.dumps(liste, ensure_ascii=False, indent=1, allow_nan=False)


#: Eksik parça SAYILMAYAN gerekçeler: bu motorda böyle bir parça yok ya da
#: yerini çizilen başka bir parça aldı.
NOT_A_GAP = ('not_applicable', 'superseded')


def is_gap(kayit):
    """Planın çizmediği bu kayıt okuyana söylenecek bir eksik mi?

    Yerini başka parça alan kayıt eksik değildir; enjektör plakası istisna:
    elemanları düz delik olarak sığmazsa plaka yalnız tam motor montajında
    çizilir, bu pakette yoktur."""
    from hrma.export.step_export import INJECTOR_PLATE_IDS
    return (kayit['reason_code'] not in NOT_A_GAP
            or (kayit['reason_code'] == 'superseded'
                and kayit['id'] in INJECTOR_PLATE_IDS))

#: Bu pakette olmayan enjektör plakasının Türkçe gerekçesi.
PLATE_IN_ASSEMBLY_TR = ('elemanlar bu plakaya düz delik olarak sığmıyor; '
                        'plaka tam motor montajında çizilir')

#: Plan gerekçe kodu -> README'deki kısa Türkçe karşılığı.
REASON_TEXT_TR = {
    'field_missing': 'gereken değer sonuçta yok',
    'field_not_positive': 'gereken değer sıfır, eksi ya da okunamaz',
    'calc_not_available': 'boyut hesabı bu pakette yok',
    'calc_status_not_sized': 'hesap bu parçayı boyutlandırmadı',
    'not_applicable': 'bu motorda böyle bir parça yok',
    'superseded': 'yerini başka parça aldı',
    'not_in_scope_v31': 'bu sürümde çizilmiyor',
    'fit_failed': 'yerine sığmıyor',
    'input_required': 'kullanıcıdan girdi bekliyor',
    'interference': 'başka bir parçayla çakışıyor',
    'gate_refused': 'güvenlik kapısı reddetti',
}


def package_readme(liste, stl_report=None, step_schema=None,
                   unverified=(), notes=(), lang=None):
    """Paket README'si: aynı bilgi önce Türkçe, sonra İngilizce.

    ``lang='tr'``: yalnız Türkçe; parça ve malzeme adları da Türkçe yazılır,
    dosyalardaki ad ayraçta kalır.

    ``stl_report``: ``step_export.export_bundle_stl`` ölçümü; ``unverified``:
    emniyet katsayısı yayımlanmayan basınç sınırı parçaları."""
    from hrma.export.drawing_generator import part_name_tr
    from hrma.export.rapor_sozluk import cevir, olcu_metni
    yalniz_tr = lang == 'tr'

    def ad(p):
        return f'{part_name_tr(p)} ({p})' if yalniz_tr else p

    def bolum(tr):
        i = 0 if tr else 1
        t = (lambda a, b: a if tr else b)
        kutle = liste['total_mass_kg']
        s = [t('HRMA CAD PAKETİ', 'HRMA CAD PACKAGE'),
             t('Motor tipi: ', 'Motor type: ') + {
                 'solid': t('katı', 'solid'), 'hybrid': t('hibrit', 'hybrid'),
                 'liquid': t('sıvı', 'liquid')}[liste['motor_type']],
             t('CAD plan imzası: ', 'CAD plan signature: ')
             + liste['plan_signature'],
             t('Birim: milimetre. Eksen: +X, x = 0 enjektör yüzü.',
               'Unit: millimetre. Axis: +X, x = 0 at the injector face.')]
        if step_schema:
            s.append(f'STEP: {step_schema}')
        s += ['', t('PARÇALAR', 'PARTS')]
        for r in liste['rows']:
            m = (f"{r['mass_kg']:.4g} kg" if r['mass_kg'] is not None
                 else t('kütle yok: yoğunluk bilinmiyor',
                        'no mass: density unknown'))
            malzeme = (cevir(r['material'], 'tr') if yalniz_tr
                       else r['material'])
            s.append(f"  {r['item']:>2}. {ad(r['name'])} "
                     f"({CLASS_TEXT.get(r['class'], (r['class'],) * 2)[i]}, "
                     f"{malzeme or t('malzeme yok', 'no material')}, "
                     f'{m})')
        s.append(t('Toplam kütle: ', 'Total mass: ') + (
            f'{kutle:.5g} kg' if kutle is not None else
            t('hesaplanmadı; yoğunluğu bilinen parçalar ',
              'not computed; parts with a known density ')
            + f"{liste['mass_of_known_parts_kg']:.5g} kg"))
        s.append(t('Bu yalnız çizilen parçaların kütlesidir.',
                   'This covers the drawn parts only.'))
        eksik = [n for n in liste['not_modelled']
                 if is_gap(n)]
        if eksik:
            s += ['', t('ÇİZİLMEYEN PARÇALAR (motorun tamamı değildir)',
                        'PARTS NOT DRAWN (this is not the whole motor)')]
            for n in eksik:
                s.append(f"  {n['id']} {ad(n['name'])}: " + (
                    (PLATE_IN_ASSEMBLY_TR if n['reason_code'] == 'superseded'
                     else REASON_TEXT_TR.get(n['reason_code'],
                                             n['reason_code']))
                    if tr else n['reason']))
        if unverified:
            s += ['', t('EMNİYET KATSAYISI YAYIMLANMAYAN BASINÇ PARÇALARI',
                        'PRESSURE PARTS WITHOUT A PUBLISHED SAFETY FACTOR')]
            s.append(t('Bu parçaları imalattan önce ayrıca doğrulayın:',
                       'Verify these parts separately before manufacture:'))
            s += [f'  {ad(p)}' for p in unverified]
        if stl_report:
            s += ['', t('STL DOSYALARI (ölçülen)', 'STL FILES (measured)')]
            for dosya, r in stl_report.items():
                if 'not_written' in r:
                    s.append(f'  {dosya}.stl: '
                             + t('YAZILMADI: ', 'NOT WRITTEN: ')
                             + (cevir(r['not_written'], 'tr') if yalniz_tr
                                else r['not_written']))
                else:
                    s.append(f'  {dosya}.stl: '
                             + ('kapalı yüzey, ' if yalniz_tr
                                else 'watertight=yes, ')
                             + t('gövde ', 'bodies ') + f"{r['bodies']}, "
                             + t('hacim ', 'volume ')
                             + f"{r['volume_mm3']:.6g} mm3")
        s += [''] + [cevir(n[0], 'tr') if yalniz_tr else t(*n)
                     for n in notes]
        s += [t('KAYNAK KISALTMALARI', 'SOURCE TAGS')] + [
            f'  [{k}] {v[i]}' for k, v in SOURCE_TAG_TEXT.items()]
        return s
    if yalniz_tr:
        return '\n'.join(olcu_metni(m, 'tr') for m in bolum(True)) + '\n'
    return '\n'.join(bolum(True) + ['', '-' * 60, ''] + bolum(False)) + '\n'


#: Tam paketin üretici adı (MANIFEST.txt) -> Türkçesi.
PACKAGE_ITEM_TR = {
    'STL solids': 'STL katıları',
    'DXF manufacturing profile': 'DXF imalat çizimi',
    'Technical drawing PDF': "Teknik çizim PDF'i",
    'STEP solids (build123d)': 'STEP katıları (build123d)',
    'OpenRocket .eng (real thrust curve if transient present)':
        'OpenRocket .eng dosyası (geçici rejim çözüldüyse gerçek itki '
        'eğrisiyle)',
}


def package_contents_tr(manifest, failed, warning_count=0):
    """Tam paketin içindekiler listesi (README'nin Türkçe eki).

    ``manifest``: MANIFEST.txt'nin satırları; ``failed``: ``{ad: neden}``."""
    from hrma.export.rapor_sozluk import cevir
    s = ['', 'PAKETİN İÇİNDEKİLER']
    for satir in manifest:
        ad = satir.split(']', 1)[1].strip()
        dusen = next((a for a in failed if ad.startswith(a + ':')), None)
        s.append(f'  [TAMAM] {PACKAGE_ITEM_TR.get(ad, ad)}' if dusen is None
                 else f'  [YAZILMADI] {PACKAGE_ITEM_TR.get(dusen, dusen)}: '
                      + cevir(failed[dusen], 'tr'))
    if warning_count:
        s.append(f'  [TAMAM] Çözücü uyarıları: {warning_count} kayıt '
                 '(warnings/solver_warnings.json)')
    return '\n'.join(s + ['MANIFEST.txt aynı listenin programın okuduğu '
                          'hâlidir.', ''])


#: Tam montajın sorun kodları -> (TR, EN).
ASSEMBLY_PROBLEM_TEXT = {
    'interference': ('parçalar birbirinin içine giriyor',
                     'parts interfere with each other'),
    'interference_not_evaluated': (
        'bazı parça çiftlerinin çakışması ölçülemedi',
        'the interference of some part pairs could not be measured'),
    'feature_not_applied': ('bir delik ya da oluk uygulanamadı',
                            'a hole or a groove could not be applied'),
    'part_rejected': ('bir parça geçersiz olduğu için dışarıda kaldı',
                      'a part was left out because it is not valid'),
    'assembly_order_not_found': ('takma sırası bulunamadı',
                                 'no assembly order was found'),
    'holes_not_aligned': ('karşılıklı delikler hizalı değil',
                          'mating holes are not aligned'),
    'part_not_held_axially': ('bir parça eksende tutulmuyor',
                              'a part is not held along the axis'),
    'thrust_frame_load_on_flange': (
        'baş flanş birleşimi itki çerçevesinin yükünü taşımıyor',
        'the head flange joint does not carry the thrust frame load'),
    'two_designs_for_one_part': ('bir parça için iki ayrı tasarım var',
                                 'one part has two competing designs'),
}


def assembly_bom_files(montaj, ozet):
    """Tam montajın yazılı ekleri: ``{dosya adı: içerik}``."""
    from hrma.export.assembly_bom import bom_csv
    bom = montaj['bom']
    liste = {'schema': 'hrma.assembly_parts_list/1',
             'motor_type': ozet['motor_type'],
             'geometry_signature': ozet['geometry_signature'],
             'units': {'length': 'mm', 'mass': 'kg'}, **bom,
             'mass': {k: montaj['mass'][k] for k in (
                 'empty', 'loaded', 'complete', 'missing_inputs')}}

    def bolum(tr):
        i = 0 if tr else 1
        t = (lambda a, b: a if tr else b)
        kg = ozet['empty_mass_kg']
        s = [t('HRMA TAM MOTOR MONTAJI', 'HRMA FULL MOTOR ASSEMBLY'),
             t('Geometri imzası: ', 'Geometry signature: ')
             + ozet['geometry_signature'],
             t('Birim: milimetre. Eksen: +X, x = 0 enjektör yüzü. Biçim: ',
               'Unit: millimetre. Axis: +X, x = 0 at the injector face. '
               'Format: ') + 'STEP ' + ozet['step']['schema'],
             t(f"{ozet['solids']} katı; dosya geri okundu, "
               f"{ozet['step']['solids_read']} katı bulundu.",
               f"{ozet['solids']} solids; the file was read back and "
               f"{ozet['step']['solids_read']} solids were found."),
             t(f"Çakışan parça çifti: {ozet['interferences']}.",
               f"Interfering part pairs: {ozet['interferences']}."),
             t('Boş kütle: ', 'Empty mass: ') + (
                 f'{kg:.5g} kg' if kg is not None and ozet['mass_complete']
                 else t('eksik; malzemesi bilinen parçalar ',
                        'incomplete; parts with a known material ')
                 + (f'{kg:.5g} kg' if kg is not None else '-')),
             t('Dişler çizilmez; cıvata gövdesi anma çapındadır.',
               'Threads are not drawn; bolt shanks have the nominal '
               'diameter.')]
        if ozet['problems']:
            s += ['', t('AÇIK SORUNLAR', 'OPEN PROBLEMS')] + [
                '  ' + ASSEMBLY_PROBLEM_TEXT[p][i] for p in ozet['problems']]
        if ozet['not_drawn']:
            s += ['', t('ÇİZİLMEYEN PARÇALAR', 'PARTS NOT DRAWN')] + [
                f"  {n['id']} {n['name']}: " + (
                    REASON_TEXT_TR.get(n['reason_code'], n['reason_code'])
                    if tr else str(n['reason'])) for n in ozet['not_drawn']]
        return s
    return {
        'parts_list.csv': bom_csv(bom),
        'parts_list.json': json.dumps(liste, ensure_ascii=False, indent=1,
                                      allow_nan=False),
        'README.txt': '\n'.join(bolum(True) + ['', '-' * 60, '']
                                + bolum(False)) + '\n'}
