#!/usr/bin/env python3
# iskelet_uret.py — ayrıntılı mekanizmadan tür eleyerek iskelet mekanizması.
"""Duyarlılık temelli eleme (yöntem ailesi: DRGASA; T. Lu, C. K. Law, Combust. Flame 146
(2006) 472; X. L. Zheng, T. Lu, C. K. Law, Proc. Combust. Inst. 31 (2007) 367 — makaleler
okunmadı, "kaynak doğrulanmadı"; burada doğrudan deneme-yanılma sürümü).

Her tür sırayla (toplam akısı en küçükten başlayarak) çıkarılır; içinde geçtiği tepkimeler
de çıkar. KABUL.md K15 eleme koşullarında gecikme hatası LIMIT'i ve son sıcaklık farkı
T_LIMIT'i aşmıyorsa çıkarma kalıcıdır. İkinci tur geri kalanları yeniden dener.
Hız sabitleri DEĞİŞTİRİLMEZ (yeniden ayar yok).

Kullanım (eklenti PYTHONPATH'te): python iskelet_uret.py ch4o2|n2o_c2h4 <çıktı dizini>
"""
import copy
import itertools
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

import hrma_cfd_native as native                                    # noqa: E402

from hrma.chemistry import load_mechanism, native_mechanism          # noqa: E402

#: ad → (kaynak mekanizma, yakıt, yakıcı, 1 mol yakıt için stokiyometrik yakıcı, elenmeyecek türler)
CASES = {
    'ch4o2': ('ch4o2_gri30', 'CH4', 'O2', 2.0,
              {'CH4', 'O2', 'CO2', 'H2O', 'CO', 'H2', 'OH', 'H', 'O', 'N2'}),
    'n2o_c2h4': ('n2o_c2h4_gri30', 'C2H4', 'N2O', 6.0,
                 {'C2H4', 'N2O', 'N2', 'O2', 'CO2', 'H2O', 'CO', 'H2', 'OH', 'H', 'O', 'NO'}),
}
TAG = sys.argv[1]
SOURCE, FUEL, OXIDIZER, STOICH, KEEP = CASES[TAG]
SELECT = list(itertools.product((2e6, 1e7), (1300.0, 1700.0), (0.6, 1.0, 1.6)))
VERIFY = list(itertools.product((5e6, 2e7), (1200.0, 1500.0, 2000.0), (0.8, 1.3)))
LIMIT, T_LIMIT = 0.10, 10.0
MARGIN = 0.8           # eleme sınırın %80'inde durur; sınama koşullarına pay


def reduce(doc, drop):
    d = copy.deepcopy(doc)
    d['species'] = [s for s in d['species'] if s['name'] not in drop]
    d['reactions'] = [r for r in d['reactions'] if not (set(r['reactants']) | set(r['products'])) & drop]
    for r in d['reactions']:
        if 'efficiencies' in r:
            r['efficiencies'] = {s: v for s, v in r['efficiencies'].items() if s not in drop}
    return d


def evaluate(doc, cases, reference=None):
    c = native.chem.Chemistry(native_mechanism(doc))
    c.rtol, c.atol = 1e-4, 1e-11
    names = [c.species_name(i) for i in range(c.num_species)]
    W = np.array([s['weight'] for s in native_mechanism(doc)['species']])
    out = []
    for k, (p, T, phi) in enumerate(cases):
        Y = np.zeros(len(names))
        Y[names.index(FUEL)], Y[names.index(OXIDIZER)] = phi, STOICH
        Y *= W
        Y /= Y.sum()
        R = c.gas_constant(Y)
        rho, e = p / (R * T), c.enthalpy(T, Y) - R * T
        t_end = 1.0e-2 if reference is None else 3.0 * reference[k][0]
        r = c.ignition_delay(rho, e, Y, T, t_end, 0.02)
        T_end = c.advance(rho, e, Y, T, 1.0e-2)[0]
        out.append((r['delay'], T_end))
    return out


def errors(doc, cases, reference):
    try:
        q = evaluate(doc, cases, reference)
    except RuntimeError:
        return np.inf, np.inf
    return (max(abs(a[0] / b[0] - 1) for a, b in zip(q, reference)),
            max(abs(a[1] - b[1]) for a, b in zip(q, reference)))


def main():
    full = load_mechanism(SOURCE)
    ref = evaluate(full, SELECT)
    drop = set()
    # Sıra: her türün TEK başına çıkarılmasının hatası (küçükten büyüğe).
    single = {}
    for s in [x['name'] for x in full['species']]:
        if s not in KEEP:
            single[s] = errors(reduce(full, {s}), SELECT, ref)
    order = sorted(single, key=lambda s: single[s][0] / LIMIT + single[s][1] / T_LIMIT)
    for turn in (1, 2):
        for s in order:
            if s in drop:
                continue
            d, t = errors(reduce(full, drop | {s}), SELECT, ref)
            if d <= MARGIN * LIMIT and t <= MARGIN * T_LIMIT:
                drop.add(s)
                print(f'tur {turn}: −{s} (gecikme %{100 * d:.2f}, ΔT {t:.2f} K)', flush=True)
    doc = reduce(full, drop)
    d, t = errors(doc, SELECT, ref)
    dv, tv = errors(doc, VERIFY, evaluate(full, VERIFY))
    n = len(doc['species'])
    doc['name'] = f'{TAG}_skeletal{n}'
    doc['description'] = (f'{FUEL}/{OXIDIZER} iskelet: {SOURCE} içinden {len(drop)} tür elenerek ({n} tür, '
                          f"{len(doc['reactions'])} tepkime); hız sabitleri değiştirilmedi.")
    doc['notes'] = full.get('notes', []) + [
        f'Tam mekanizmaya göre en büyük fark: eleme koşullarında gecikme %{100 * d:.1f}, son sıcaklık {t:.1f} K; '
        f'elemede kullanılmayan sınama koşullarında gecikme %{100 * dv:.1f}, son sıcaklık {tv:.1f} K '
        '(koşullar: native/cfd/tools/kimya/KABUL.md, K15-K16; araç: iskelet_uret.py).']
    print(f"{n} tür, {len(doc['reactions'])} tepkime: eleme %{100 * d:.2f} / {t:.2f} K; "
          f'sınama %{100 * dv:.2f} / {tv:.2f} K; kalan {[s["name"] for s in doc["species"]]}')
    (pathlib.Path(sys.argv[2]) / f"{doc['name']}.json").write_text(dumps(doc), encoding='utf-8')


def dumps(doc):
    body = json.dumps({k: v for k, v in doc.items() if k not in ('species', 'reactions')},
                      ensure_ascii=False, indent=1)[:-2]
    rows = lambda q: ',\n'.join('  ' + json.dumps(x, ensure_ascii=False) for x in q)   # noqa: E731
    return body + ',\n "species": [\n' + rows(doc['species']) + '\n ],\n "reactions": [\n' + \
        rows(doc['reactions']) + '\n ]\n}\n'


if __name__ == '__main__':
    main()
