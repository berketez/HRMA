"""Montaj parça listesi: tür, adet, malzeme, kütle, standart gösterimi.

ÖH V308 PARÇA-MONTAJ (22 Ara 2026). Aynı biçimli ve aynı malzemeli parçalar
(tane segmentleri, eş manifoldlar) tek satırda toplanır. Delik, oluk ve kanal
satır açmaz; ebeveyninin ``features`` alanında durur. Çizilmeyen katalog
parçaları ``missing`` listesinde, kendi neden koduyla yazılır: liste eksiksiz
motoru tarif eder, eksik parça sessizce düşmez.
"""

import csv
import io
import re

from hrma.export.motor_assembly import canonical_json

#: Addaki sıra eki (``grain_segment_2_of_3`` -> ``grain_segment``,
#: ``propellant_inlet_fuel_1`` -> ``propellant_inlet_fuel``).
_SIRA_EKI = re.compile(r'(_\d+_of_\d+|_\d+)$')

#: CSV sütunları (sıra sabittir; arayüz ve dosya aynı sırayı okur).
CSV_COLUMNS = ('item', 'name', 'class', 'group', 'designation', 'quantity',
               'material', 'unit_mass_kg', 'total_mass_kg')


def _shape_key(m):
    """Eksen boyunca ötelemeden bağımsız biçim anahtarı."""
    geo = m.record['geometry']
    if m.placed is not None:        # yerleşimden bağımsız: yerel profil
        k = m.placed[0]
        s0 = k.bounds[0]
        return canonical_json([m.kind, [[round(x - s0, 6), round(r, 6)]
                                        for x, r in k.exterior.coords]])
    if m.section is not None and m.family is None and not m.envelope:
        x0 = m.section.bounds[0]
        return canonical_json([
            m.kind, [[round(x - x0, 6), round(r, 6)]
                     for x, r in m.section.exterior.coords],
            sorted([round(h.x0 - x0, 6), round(h.x1 - x0, 6),
                    round(h.ring_r, 6), round(h.d, 6),
                    round(h.angle_deg, 6), h.incline_deg, h.tangential_deg]
                   for h in m.holes),
            [[k['count'], k['width_mm'], k['depth_mm']]
             for k in m.channels]])
    g = {k: v for k, v in geo.items() if k not in ('placement', 'x0', 'x1')}
    if m.envelope:
        x0 = m.section.bounds[0]
        g['length'] = round(m.section.bounds[2] - x0, 6)
        if geo.get('ports'):    # CV-11 kaydı: konumdan bağımsız yazılır
            g = {'kind': m.kind, 'length': g['length'],
                 'outer_radius_mm': geo['outer_radius_mm'],
                 'ports': [[round(p['x0_mm'] - x0, 6),
                            round(p['x1_mm'] - x0, 6), p['primitives']]
                           for p in geo['ports']]}
    return canonical_json(g)


def standard_designation(m):
    """``ISO 4014 - M8 x 40 - 8.8`` gibi; kayıttaki gösterim esastır."""
    if m.family is None:
        return None
    geo = m.record['geometry']
    std = str(geo['standard']).strip()
    ad = str(geo.get('designation') or '').strip()
    if ad.startswith(std):
        return ad
    return f'{std} - {ad}' if ad else std


def _features(m):
    out = []
    for h in m.holes:
        if h.inner_d:
            continue
        out.append(('hole', h.circuit, round(h.d, 6)))
    say = {}
    for k in out:
        say[k] = say.get(k, 0) + 1
    liste = [{'type': 'hole', 'circuit': c, 'diameter_mm': d, 'count': n}
             for (_t, c, d), n in say.items()]
    liste += [{'type': 'hole', 'circuit': 'axis_bore', 'diameter_mm': d,
               'count': 1} for d, _x0, _x1 in m.axis_bores]
    liste += [{'type': 'groove', 'feature': g['feature'],
               'form': g['type']} for g in m.grooves]
    liste += [{'type': 'channel_array', 'feature': k['feature'],
               'count': k['count'], 'width_mm': k['width_mm'],
               'depth_mm': k['depth_mm']} for k in m.channels]
    return liste


def bill_of_materials(models, mass, not_modelled=None):
    """``{'rows', 'missing', 'solid_count', ...}``."""
    satirlar, yer = [], {}
    for m in models.values():
        mal = m.record.get('material')
        mal = mal.get('key') if isinstance(mal, dict) else None
        sinif = m.cls
        ad = _SIRA_EKI.sub('', m.name)
        anahtar = (ad, m.record.get('role'), mal, _shape_key(m))
        k = mass['parts'][m.id]
        birim = None if k['mass_kg'] is None else k['mass_kg'] / m.count
        if anahtar in yer:
            s = yer[anahtar]
            s['quantity'] += m.count
            s['part_ids'].append(m.id)
            if s['total_mass_kg'] is not None and k['mass_kg'] is not None:
                s['total_mass_kg'] += k['mass_kg']
            continue
        s = {'item': len(satirlar) + 1, 'name': ad, 'part_ids': [m.id],
             'class': sinif, 'role': m.record.get('role'),
             'group': m.record.get('group'),
             'designation': standard_designation(m),
             'quantity': m.count, 'material': mal,
             'unit_mass_kg': birim, 'total_mass_kg': k['mass_kg'],
             'features': _features(m)}
        yer[anahtar] = s
        satirlar.append(s)
    eksik = [{'id': n['id'], 'name': n.get('name'), 'class': n.get('class'),
              'reason_code': n.get('reason_code'), 'reason': n.get('reason'),
              'inputs': (n.get('required_inputs')
                         or n.get('fields_looked_for') or []),
              'replaced_by': n.get('replaced_by')}
             for n in (not_modelled or ())]
    return {'rows': satirlar, 'missing': eksik,
            'solid_count': sum(s['quantity'] for s in satirlar),
            'complete': not eksik}


def _hucre(v):
    """CSV hücresi: hesap tablosunda formül sayılacak metin kaçırılır."""
    if v is None:
        return ''
    if isinstance(v, str) and v[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + v
    return v


def bom_csv(bom):
    """Parça listesinin CSV metni (UTF-8, ``CSV_COLUMNS`` sırası)."""
    out = io.StringIO()
    y = csv.writer(out, lineterminator='\n')
    ek = any('dimensions' in s for s in bom['rows'])    # ek gruplar varsa
    y.writerow(CSV_COLUMNS + (('dimensions',) if ek else ()))
    for s in bom['rows']:
        y.writerow([_hucre(s[c]) for c in CSV_COLUMNS] + ([_hucre(
            '; '.join(_olcu(o) for o in s.get('dimensions') or ()))]
            if ek else []))
    return out.getvalue()


def _olcu(o):
    """``wall = 1.19 mm [H]``; kısaltmalar ``bom_export.SOURCE_TAG_TEXT``."""
    birim = f" {o['unit']}" if o['unit'] else ''
    return f"{o['name']} = {o['value']:.6g}{birim} [{o['tag']}]"
