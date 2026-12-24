#!/usr/bin/env python3
# mekanizma_uret.py — hrma/chemistry/data/*.json dosyalarını üretir.
"""Mekanizma JSON üreteci (geliştirme aracı; ÜRÜN bunu çalıştırmaz).

Girdiler (bu makinede kurulu, elle değiştirilmemiş dosyalar):
  * GRI-Mech 3.0 + NASA TM-4513 yüksek sıcaklık ısıl verisi:
    ``cantera/data/gri30_highT.yaml`` (Cantera 3.1.0 dağıtımı).
  * NASA Glenn ısıl veri tabanı: ``rocketcea/thermo.inp`` (NASA/TP-2002-211556).
  * Wang (2001) Tablo 2 ve Tablo 3; NASA CR-201543 Tablo II.2.1 ve II.2.2:
    taranmış sayfadan elle aktarıldı (aşağıda).

Kullanım: python mekanizma_uret.py [çıktı dizini]
Bütün sayılar kaynaktaki basamak sayısıyla taşınır; birim çevrimi okuyucuda.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

import cantera
import rocketcea
import yaml

HERE = pathlib.Path(__file__).resolve()
OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parents[4] / 'hrma' / 'chemistry' / 'data'

SOURCES = {
    'GRI30': 'G. P. Smith, D. M. Golden, M. Frenklach, N. W. Moriarty, B. Eiteneer, M. Goldenberg, '
             'C. T. Bowman, R. K. Hanson, S. Song, W. C. Gardiner Jr., V. V. Lissianski, Z. Qin, '
             'GRI-Mech 3.0 (30 Temmuz 1999), http://combustion.berkeley.edu/gri-mech/version30/text30.html; '
             'Cantera 3.1.0 dağıtımındaki gri30_highT.yaml dosyasından.',
    'TM4513': 'B. J. McBride, S. Gordon, M. A. Reno, NASA TM-4513 (1993), '
              'https://ntrs.nasa.gov/citations/19940013151; 1000 K üstü kollar J. Shepherd (Caltech) '
              'tarafından uyarlandı (gri30_highT.yaml başlığı).',
    'TP211556': 'B. J. McBride, M. J. Zehe, S. Gordon, NASA/TP-2002-211556 (2002), NASA Glenn '
                'katsayıları; CEA thermo.inp (9/09/04), RocketCEA dağıtımından.',
    'WANG2001': 'T.-S. Wang, "Thermophysics Characterization of Kerosene Combustion", J. Thermophys. '
                'Heat Transfer 15(2), 2001, s. 140-147; NASA NTRS 20010067435. Tablo 2 (C12H24 ısıl '
                'katsayıları, s. 141) ve Tablo 3 (yarı küresel mekanizma, s. 143).',
    'CR201543': 'C. L. Merkle, S. Venkateswaran, K. K. Kuo vd., "Fundamental Phenomena on Fuel '
                'Decomposition and Boundary-Layer Combustion Processes with Applications to Hybrid Rocket '
                'Motors", son rapor, Kısım II, NASA CR-201543 (30 Haziran 1996), NTRS 19960050012: '
                'denklem 2.18-2.19 (s. II.11), Tablo II.2.1 (s. II.10), Tablo II.2.2 (s. II.13).',
    'KRITIK': 'Lennard-Jones KESTİRİMİ, kritik değerlerden: ε/k = 0,77 T_c, σ = 2,44 (T_c/p_c)^(1/3) Å (atm). '
              'Bağıntı: R. B. Bird, W. E. Stewart, E. N. Lightfoot, Transport Phenomena, denklem 1.4-11 '
              '(kitap elde yok: kaynak doğrulanmadı). Kritik değerler: 1,3-butadien 425 K, 43,2 bar '
              '(Tsonopoulos ve Ambrose, J. Chem. Eng. Data 41 (1996) 645; NIST WebBook, 22 Ara 2026); '
              'C12H24 yerine n-dodekan 658,1 K, 18,17 bar (CoolProp 6.8.0).',
    'IUPAC2018': 'IUPAC/CIAAW standart atom kütleleri 2018 (kısaltılmış değerler); Ar 39.95.',
}
LICENSE_GRI = ('Hız ve taşınım verisi: Cantera 3.1.0 dağıtımından, BSD-3-Clause (Copyright (c) 2021 Cantera; '
               'Copyright (c) 2001-2009 California Institute of Technology). GRI-Mech 3.0\'ın kendi readme '
               'dosyasında "GRI DISCLAIMER / LEGAL NOTICE" bölümü vardır; tam metnine 22 Ara 2026\'da '
               'ulaşılamadı (kaynak doğrulanmadı): yayından önce teyit edilmeli. NASA ısıl verisi ABD devlet '
               'eseridir (17 U.S.C. 105).')
LICENSE_NASA = 'ABD devlet eseri (17 U.S.C. 105): NASA NTRS üzerinden kamuya açık.'

WEIGHTS = {'H': 1.008, 'C': 12.011, 'N': 14.007, 'O': 15.999, 'Ar': 39.95}

class _Loader(yaml.SafeLoader):
    """YAML 1.1'in 'NO' → False dönüşümü kapalı (NO bir türdür)."""


_Loader.yaml_implicit_resolvers = {
    k: [(t, r) for t, r in v if t != 'tag:yaml.org,2002:bool']
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()}


def _bool(x):
    return x is True or str(x).lower() == 'true'


GRI = yaml.load((pathlib.Path(cantera.__file__).parent / 'data' / 'gri30_highT.yaml').read_text(), Loader=_Loader)
GRI_SPECIES = {s['name']: s for s in GRI['species']}


NASA_GAS = {s['name']: s for s in yaml.load(
    (pathlib.Path(cantera.__file__).parent / 'data' / 'nasa_gas.yaml').read_text(),
    Loader=_Loader)['species']}
P_ATM = 101325.0   # CHEMKIN/GRI-Mech standart hâl basıncı geleneği


def _side(text):
    """'2 O + M' → {'O': 2}, üçüncü cisim var mı."""
    out, third = {}, False
    text = re.sub(r'\(\+\s*M\)', '', text)
    for tok in text.split(' + '):
        tok = tok.strip()
        if not tok:
            continue
        if tok == 'M':
            third = True
            continue
        m = re.fullmatch(r'(?:(\d+(?:\.\d+)?)\s+)?(\S+)', tok)
        n = float(m.group(1)) if m.group(1) else 1.0
        out[m.group(2)] = out.get(m.group(2), 0.0) + n
    return out, third


def gri_species(name):
    s = GRI_SPECIES[name]
    t = s['transport']
    comp = {k: v for k, v in s['composition'].items()}
    if name in ('N2', 'AR'):
        # gri30_highT'de bu iki türün aralığı 300-5000 K; asıl TM-4513 verisi 200-6000 K.
        s = NASA_GAS['N2' if name == 'N2' else 'Ar']
    thermo = {'form': 'NASA7', 'ranges_K': s['thermo']['temperature-ranges'],
              'coefficients': s['thermo']['data'], 'source': 'TM4513', 'note': str(s.get('note', ''))}
    if thermo['ranges_K'][0] > 200.0:
        # Uydurması 300 K'de başlayan ara ürünler (C3H8, HCCO, ...) 298,15 K girişi ve soğuk jeti
        # kapatmasın: alt aralık çokterimi 200 K'e uzatılır. AÇIK beyan; sessiz uzatma değil.
        thermo['extended_lower_K'] = 200.0
    if thermo['ranges_K'][-1] < 6000.0:
        # Sabit hacimde N2O/yakıt tutuşmasının geçici tepesi 5000 K'i aşıyor. Bu türlerin (HCCOH,
        # HCNN, HCNO, HOCN, HNCO, C3H7, C3H8, CH2CHO) cp/R'si 6000 K'de klasik sınırın (3n − 2)
        # altında ve düzgün (ölçüldü, 22 Ara 2026); o sıcaklıkta derişimleri zaten eser.
        thermo['extended_upper_K'] = 6000.0
    return {
        'name': name, 'composition': comp,
        'thermo': thermo,
        'transport': {'geometry': t['geometry'], 'diameter_A': t['diameter'],
                      'well_depth_K': t['well-depth'], 'dipole_D': t.get('dipole', 0.0),
                      'polarizability_A3': t.get('polarizability', 0.0),
                      'z_rot_298': t.get('rotational-relaxation', 0.0), 'source': 'GRI30'},
    }


def gri_reactions(names):
    keep = set(names)
    out = []
    for i, r in enumerate(GRI['reactions'], 1):
        eq = r['equation']
        rev = '<=>' in eq
        lhs, rhs = eq.split('<=>' if rev else '=>')
        a, third = _side(lhs)
        b, _ = _side(rhs)
        if not (set(a) | set(b)) <= keep:
            continue
        kind = r.get('type', 'elementary')
        d = {'equation': eq, 'reactants': a, 'products': b, 'reversible': rev,
             'source': 'GRI30', 'source_id': f'GRI-3.0 tepkime {i}'}
        k = lambda q: {'A': q['A'], 'b': q['b'], 'Ea': q['Ea']}
        if kind == 'falloff':
            d['type'] = 'falloff'
            d['rate'] = k(r['high-P-rate-constant'])
            d['low'] = k(r['low-P-rate-constant'])
            if 'Troe' in r:
                t = r['Troe']
                d['troe'] = [t['A'], t['T3'], t['T1']] + ([t['T2']] if 'T2' in t else [])
        else:
            d['type'] = 'three_body' if (kind == 'three-body' or third) else 'elementary'
            d['rate'] = k(r['rate-constant'])
        if 'default-efficiency' in r:
            d['default_efficiency'] = r['default-efficiency']
        if 'efficiencies' in r:
            d['efficiencies'] = {s: v for s, v in r['efficiencies'].items() if s in keep}
        if _bool(r.get('duplicate')):
            d['duplicate'] = True
        out.append(d)
    return out


def critical_transport(Tc, pc_bar, note):
    sigma = 2.44 * (Tc / (pc_bar * 1e5 / P_ATM)) ** (1 / 3)
    return {'geometry': 'nonlinear', 'diameter_A': round(sigma, 3), 'well_depth_K': round(0.77 * Tc, 1),
            'dipole_D': 0.0, 'polarizability_A3': 0.0, 'z_rot_298': 1.0, 'source': 'KRITIK',
            'note': note}


def nasa9(name, alias=None):
    """rocketcea/thermo.inp'ten bir gaz türü (iki aralık, 7 katsayı + b1, b2)."""
    text = (pathlib.Path(rocketcea.__file__).parent / 'thermo.inp').read_text(errors='replace').splitlines()
    i = next(k for k, ln in enumerate(text) if ln.split(' ')[0] == name)
    head = text[i + 1]
    nr = int(head[:2])
    comp = {}
    for k in range(5):
        fld = head[10 + 8 * k: 18 + 8 * k]
        el, n = fld[:2].strip(), float(fld[2:] or 0)
        if el and n:
            comp[{'AR': 'Ar'}.get(el, el)] = n
    ranges, coef = [], []
    p = i + 2
    for _ in range(nr):
        lo, hi = float(text[p][:11]), float(text[p][11:22])
        vals = []
        for ln in (text[p + 1], text[p + 2]):
            vals.append([ln[16 * j:16 * j + 16] for j in range(5)])
        f = lambda s: float(s.replace('D', 'E')) if s.strip() else 0.0
        a = [f(x) for x in vals[0]] + [f(vals[1][0]), f(vals[1][1])]
        b = [f(vals[1][3]), f(vals[1][4])]
        if not ranges:
            ranges.append(lo)
        ranges.append(hi)
        coef.append(a + b)
        p += 3
    return {'name': alias or name, 'composition': comp,
            'thermo': {'form': 'NASA9', 'ranges_K': ranges, 'coefficients': coef,
                       'source': 'TP211556', 'note': text[i].strip()}}


def write(fname, name, desc, species, reactions, licence, units, notes=(), pref=P_ATM, extra=None):
    els = [e for e in ('H', 'C', 'N', 'O', 'Ar') if any(e in s['composition'] for s in species)]
    used = {s['thermo']['source'] for s in species} | {s['transport']['source'] for s in species if 'transport' in s}
    used |= {r['source'] for r in reactions} | {'IUPAC2018'}
    doc = {'format': 'hrma-kimya-1', 'name': name, 'description': desc, 'license': licence,
           'sources': {k: SOURCES[k] for k in sorted(used)}, 'notes': list(notes),
           'units': units, 'reference_pressure_Pa': pref,
           'elements': [{'symbol': e, 'weight': WEIGHTS[e], 'source': 'IUPAC2018'} for e in els],
           'species': species, 'reactions': reactions}
    doc.update(extra or {})
    if extra:
        used |= {v['source'] for v in extra.values()}
        doc['sources'] = {k: SOURCES[k] for k in sorted(used)}
    OUT.mkdir(parents=True, exist_ok=True)
    body = json.dumps({k: v for k, v in doc.items() if k not in ('species', 'reactions')},
                      ensure_ascii=False, indent=1)[:-2]
    lines = [body + ',', ' "species": [']
    lines += ['  ' + json.dumps(s, ensure_ascii=False) + (',' if i < len(species) - 1 else '')
              for i, s in enumerate(species)]
    lines += [' ],', ' "reactions": [']
    lines += ['  ' + json.dumps(r, ensure_ascii=False) + (',' if i < len(reactions) - 1 else '')
              for i, r in enumerate(reactions)]
    lines += [' ]', '}']
    text = '\n'.join(lines) + '\n'
    assert json.loads(text) == json.loads(json.dumps(doc))
    (OUT / fname).write_text(text, encoding='utf-8')
    print(f'{fname}: {len(species)} tür, {len(reactions)} tepkime, {len(text)} bayt')


WET_N = ['H2', 'H', 'O', 'O2', 'OH', 'H2O', 'HO2', 'H2O2', 'CO', 'CO2', 'HCO', 'N', 'NH', 'NNH', 'NO',
         'NO2', 'N2O', 'HNO', 'N2']
CEA = [(n, n) for n in ('H2', 'H', 'O', 'O2', 'OH', 'H2O', 'HO2', 'H2O2', 'O3', 'C', 'CO', 'CO2', 'HCO',
                        'CH4', 'CH3', 'CH2', 'CH', 'C2H4', 'C2H6', 'C2H', 'N', 'N2', 'NO', 'NO2',
                        'N2O', 'NH', 'NH2', 'NH3', 'HNO', 'HCN', 'CN', 'HNCO', 'COOH')]
CEA += [('C2H2,acetylene', 'C2H2'), ('HCHO,formaldehy', 'CH2O'), ('C4H6,butadiene', 'C4H6')]


def c4h6_reactions():
    """CR-201543 1. adım (kmol, m³, s; E/R K) + GRI alt kümesi. Birim takımı dosyada tek
    olduğundan CR-201543 A'sı mol-cm³-s'ye, GRI Ea'sı K'ye burada çevrilir."""
    k = 4.184 / 8.31446261815324
    out = [{'equation': 'C4H6 + 3.5 O2 => 4 CO + 3 H2O', 'reactants': {'C4H6': 1.0, 'O2': 3.5},
            'products': {'CO': 4.0, 'H2O': 3.0}, 'reversible': False, 'type': 'elementary',
            'rate': {'A': 1.3496e13, 'b': 0, 'Ea': 1.5108e4}, 'orders': {'C4H6': 1.0, 'O2': 1.0},
            'source': 'CR201543', 'source_id': 'Tablo II.2.2 satır 1; denklem 2.18-2.19',
            'note': 'Raporda A = 1,3496e10 (kmol, m³, s çıkarımı); burada mol-cm³-s: ×1e3.'}]
    for r in gri_reactions(WET_N):
        for key in ('rate', 'low'):
            if key in r:
                r[key] = dict(r[key], Ea=r[key]['Ea'] * k)
        r['note'] = 'Ea cal/mol → K (4,184/8,31446...)'
        out.append(r)
    return out


CAL = {'length': 'cm', 'quantity': 'mol', 'time': 's', 'activation': 'cal/mol'}
KEL = {'length': 'cm', 'quantity': 'mol', 'time': 's', 'activation': 'K'}

H2O2 = ['H2', 'H', 'O', 'O2', 'OH', 'H2O', 'HO2', 'H2O2', 'N2', 'AR']
ALL = [s['name'] for s in GRI['species']]
NO_N = [n for n in ALL if 'N' not in GRI_SPECIES[n]['composition'] or n == 'N2']

# Wang (2001) Tablo 2: C12H24 (NASA-7 biçimi). Sütun sırası alt (300-1000 K), üst (1000-5000 K).
C12H24 = {
    'name': 'C12H24', 'composition': {'C': 12, 'H': 24},
    'thermo': {'form': 'NASA7', 'ranges_K': [300.0, 1000.0, 5000.0], 'coefficients': [
        [0.39508691e+01, 0.10207987e+00, 0.13124466e-04, -0.76649284e-07, 0.34503763e-10,
         -0.52093574e+05, 0.21980951e+02],
        [0.36440206e+02, 0.54614801e-01, -0.16091151e-04, 0.21478497e-08, -0.10131180e-12,
         -0.63890109e+05, -0.15798973e+03]],
        'extended_lower_K': 200.0, 'extended_upper_K': 6000.0,
        'source': 'WANG2001', 'note': 'RP-1 tek formüllü vekil; Tablo 2, s. 141'},
}
# Wang (2001) Tablo 3: A (cm, mol, s), B, E/R (K).
_W = [
    ('H2 + O2 <=> 2 OH', 1.700e13, 0, 2.407e4), ('OH + H2 <=> H2O + H', 2.190e13, 0, 2.590e3),
    ('2 OH <=> O + H2O', 6.023e12, 0, 5.500e2), ('O + H2 <=> H + OH', 1.800e10, 1.0, 4.480e3),
    ('H + O2 <=> O + OH', 1.220e17, -0.91, 8.369e3), ('O + H + M <=> OH + M', 1.000e16, 0, 0),
    ('O2 + M <=> 2 O + M', 2.550e18, -1.0, 5.939e4), ('2 H + M <=> H2 + M', 5.000e15, 0, 0),
    ('H + OH + M <=> H2O + M', 8.400e21, -2.0, 0), ('CO + OH <=> H + CO2', 4.000e12, 0, 4.030e3),
    ('CO + O2 <=> CO2 + O', 3.000e12, 0, 2.500e4), ('CO + O + M <=> CO2 + M', 6.000e13, 0, 0)]


def wang_reactions():
    out = []
    for tag, A, E in (('parafin', 3.888e4, 1.220e4), ('naften', 2.312e7, 1.965e4)):
        out.append({'equation': 'C12H24 + 6 O2 => 12 CO + 12 H2',
                    'reactants': {'C12H24': 1.0, 'O2': 6.0}, 'products': {'CO': 12.0, 'H2': 12.0},
                    'reversible': False, 'type': 'elementary', 'rate': {'A': A, 'b': 1, 'Ea': E},
                    'orders': {'C12H24': 0.5, 'O2': 1.0}, 'pressure_exponent': 0.3,
                    'pressure_reference_Pa': 101325.0, 'duplicate': True, 'source': 'WANG2001',
                    'source_id': f'Tablo 3, {tag} küresel adımı'})
    for eq, A, b, E in _W:
        l, r = eq.split('<=>')
        a, third = _side(l)
        p, _ = _side(r)
        d = {'equation': eq, 'reactants': a, 'products': p, 'reversible': True,
             'type': 'three_body' if third else 'elementary', 'rate': {'A': A, 'b': b, 'Ea': E},
             'source': 'WANG2001', 'source_id': 'Tablo 3, ıslak CO'}
        if eq.startswith('O2 + M'):
            d['note'] = ('Tabloda "M+O+O=O2+M" yönünde basılı; E/R = 59390 K, O2 bağ enerjisine eşit, '
                         'yani hız ayrışma yönüne ait. Ayrışma yönünde kodlandı (HRMA yorumu).')
        out.append(d)
    return out


if __name__ == '__main__':
    write('h2o2_gri30.json', 'h2o2_gri30', 'H2/O2: GRI-Mech 3.0 alt kümesi (H, O, N2 ve Ar atıl).',
          [gri_species(n) for n in H2O2], gri_reactions(H2O2), LICENSE_GRI, CAL,
          ['GRI-Mech 3.0 doğal gaz yanması için eniyilendi; roket basıncında H2/O2 için ayrı doğrulama gerekir.'])
    write('ch4o2_gri30.json', 'ch4o2_gri30',
          'CH4/O2: GRI-Mech 3.0, azot kimyası çıkarılmış (N2 atıl üçüncü cisim).',
          [gri_species(n) for n in NO_N], gri_reactions(NO_N), LICENSE_GRI, CAL,
          ['GRI-Mech 3.0\'ın bilinen doğrulama aralığı: 1000-2500 K, 10 torr-10 atm, eşdeğerlik 0,1-5 (GRI '
           'sayfasından; 22 Ara 2026\'da sayfaya ulaşılamadı: kaynak doğrulanmadı). Saf O2 ve roket basıncı bu '
           'aralığın dışındadır.'])
    write('n2o_c2h4_gri30.json', 'n2o_c2h4_gri30',
          'N2O + HTPB (C2H4 piroliz gazı): GRI-Mech 3.0 tamamı; N2O ayrışması 181-185, azot kimyası dahil.',
          [gri_species(n) for n in ALL], gri_reactions(ALL), LICENSE_GRI, CAL,
          ['HTPB roket koşulunda ani ayrışır ve 1170 K dolayında başlıca ürün etilendir (W. Cai, P. Thakre, '
           'V. Yang, Combust. Sci. Technol. 180 (2008) 2143-2169, "Pyrolysis of HTPB Binder"). C2H4 GRI-3.0\'ın '
           'eniyileme hedefi değildir.'])
    write('n2o_c4h6_cr201543.json', 'n2o_c4h6_cr201543',
          'N2O + HTPB (C4H6 piroliz gazı): CR-201543 küresel C4H6 adımı + GRI-3.0 H/O/CO/N alt mekanizması.',
          [dict(nasa9('C4H6,butadiene', 'C4H6'),
                transport=critical_transport(425.0, 43.2, 'kestirim; z_rot = 1 varsayım'))]
          + [gri_species(n) for n in WET_N],
          c4h6_reactions(), LICENSE_NASA + ' ' + LICENSE_GRI, KEL,
          ['İkinci küresel adım (CO + 0,5 O2) alınmadı: CO yanması ve N2O ayrışması GRI-3.0 alt kümesiyle '
           'ayrıntılı hesaplanır. Bu birleşim HRMA\'nındır; kaynak rapor O2 ile iki küresel adım kullanır.',
           'Raporda A\'nın birimi yazılı değil. kmol-m³-s çıkarımı: Tablo II.2.2\'nin 2. satırı (2,2387e12) '
           'Westbrook-Dryer CO hızının (10^14,6, mol-cm³-s, toplam mertebe 1,75) SI karşılığıdır (10^12,35).',
           'C4H6 taşınım verisi kritik değerlerden KESTİRİMDİR.'],
          extra={'fuel_pyrolysis': {
              'law': 'm_dot = A exp(-Ta/Ts)', 'A_kg_m2_s_Ta_K': {'Cohen': [2.99e3, 8.557e3],
                                                                'Brill': [2.208e3, 6.797e3]},
              'products': {'C4H6': 1.0}, 'source': 'CR201543',
              'note': 'Tabloda birim yazılı değil; Cohen (1974) 299 g/(cm² s) = 2990 kg/(m² s) ile uyumlu.'}})
    write('cea_chon_nasa9.json', 'cea_chon_nasa9',
          'Yalnız denge: NASA Glenn (CEA) gaz türleri, C-H-O-N; tepkime yok.',
          [nasa9(n, a) for n, a in CEA], [], LICENSE_NASA, CAL,
          ['RocketCEA ile aynı ısıl veri; HRMA\'nın oda sıcaklığı hesabıyla kıyas için.'], pref=1.0e5)
    fuel = dict(C12H24, transport=critical_transport(
        658.1, 18.17, 'n-dodekan kritik değerleriyle kestirim; z_rot = 1 varsayım'))
    wet = ['H2', 'H', 'O', 'O2', 'OH', 'H2O', 'CO', 'CO2', 'N2']
    write('rp1_wang2001.json', 'rp1_wang2001',
          'RP-1/O2: Wang (2001) yarı küresel mekanizması (C12H24 vekil, iki küresel adım, ıslak CO).',
          [fuel] + [gri_species(n) for n in wet], wang_reactions(), LICENSE_NASA + ' ' + LICENSE_GRI, KEL,
          ['Tablo 3\'teki kurum oluşumu ve heterojen kurum yanması alınmadı (yoğuşuk faz yok).',
           'Küresel adımın p^0,3 çarpanında basınç atm (makalenin simge listesi).',
           'C12H24 taşınım verisi n-dodekanın kritik değerlerinden KESTİRİMDİR.'])
