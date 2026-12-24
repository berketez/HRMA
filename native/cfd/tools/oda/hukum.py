#!/usr/bin/env python3
"""Doğrulama hükmü: kayıtlı koşulardan ölçüt ⟷ ölçülen (KABUL O1–O4, O12–O14).

    python hukum.py            → data/cfd_referans/chamber/hukum.json
Hüküm sayılardan HESAPLANIR; elle yazılmaz.
"""
import json
import pathlib

KOK = pathlib.Path(__file__).resolve().parents[4]
VERI = KOK / 'data/cfd_referans/chamber'
oku = lambda ad: json.loads((VERI / ad).read_text(encoding='utf-8'))


def satirlar():
    tc, sk = oku('taylor_culick.json'), oku('skaler_bessel.json')
    ag, iki = [x for x in tc if 'L2' in x], [x for x in tc if x.get('vaka') == 'ufleme_2_kat'][0]
    enb = [max(x['L2'].values()) for x in ag]
    s = [dict(no='O1', olcut='L2 ≤ 0,02, ağla azalır', olculen=enb, tuttu=len(ag) == 3 and enb[-1] <= 0.02 and enb[0] > enb[1] > enb[2]),
         dict(no='O2', olcut='profil ≤ 0,01; debi oranı ≤ 1e-6', olculen=[iki['profil_farki'], iki['debi_orani_hatasi']],
              tuttu=iki['profil_farki'] <= 0.01 and abs(iki['debi_orani_hatasi']) <= 1e-6),
         dict(no='O3 (Taylor–Culick)', olcut='≤ 1e-6', olculen=[x['kutle'] for x in ag], tuttu=all(abs(x['kutle']) <= 1e-6 for x in ag)),
         dict(no='O4', olcut='L2 ≤ 0,02; mertebe ≥ 1,5', olculen=[x['L2'] for x in sk] + [x['mertebe'] for x in sk[1:]],
              tuttu=sk[-1]['L2'] <= 0.02 and all(x['mertebe'] >= 1.5 for x in sk[1:]))]
    for dosya in sorted(VERI.glob('tum_*.json')):
        for ad, v in oku(dosya.name).items():
            kunye = f"{dosya.stem}, {ad.replace('_', ' ')}"
            y = v['yakinsadi']
            s += [dict(no='O12', vaka=kunye, olcut='≤ 0,03', olculen=v['O12'], tuttu=y and v['O12'] <= 0.03),
                  dict(no='O13', vaka=kunye, olcut='16,02–18,60 bar', olculen=v['O13'], tuttu=y and 16.02 <= v['O13'] <= 18.60),
                  dict(no='O14', vaka=kunye, olcut='oran 0,7–1,3; sıra ≥ 0,8', olculen=[v['O14_oran'], v['O14_sira']],
                       tuttu=y and 0.7 <= v['O14_oran'] <= 1.3 and v['O14_sira'] >= 0.8)]
    return s


if __name__ == '__main__':
    s = satirlar()
    (VERI / 'hukum.json').write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding='utf-8')
    for x in s:
        print('tuttu ' if x['tuttu'] else 'KALDI ', x['no'], x.get('vaka', ''), '|', x['olcut'], '|', x['olculen'])
