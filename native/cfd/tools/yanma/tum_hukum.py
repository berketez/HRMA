"""RX-3b hükmü: TUM koşu kayıtları + kilitli ölçüt → data/cfd_reaktif/sonuc/tum_tek_eleman.json.

    python tum_hukum.py KOŞU_DİZİNİ [RESİM.png]
Koşu dizininde tum_<ağ>_pr<Pr_t>.json dosyaları beklenir. Eksik koşu, eksik ölçüt satırı ya da
sonlu olmayan sayı hükmü "değerlendirilmedi"ye düşürür (fail-closed).
"""

import json
import math
import pathlib
import sys

KOK = pathlib.Path(__file__).resolve().parents[4]
VERI = KOK / 'data' / 'cfd_reaktif'
SATIRLAR = {'sayisal': ('S1', 'S2', 'S3', 'S4', 'S5'), 'fizik': ('F1', 'F2', 'F3', 'F4')}


def passes(row, value):
    """Ölçüt satırı tutuyor mu; değer yoksa ya da sonlu değilse tutmaz."""
    if value is None or not math.isfinite(value):
        return False
    if 'en_cok' in row:
        return value <= row['en_cok']
    if 'en_az' in row:
        return value >= row['en_az']
    lo, hi = row['aralik']
    return lo <= value <= hi


def verdict(criteria, nominal, coarse, sweep):
    """nominal, coarse: orta ve kaba ağ (anma Pr_t); sweep: {Pr_t: koşu}. Dönüş: hüküm sözlüğü."""
    rows = {r['no']: r for g in SATIRLAR for r in criteria.get(g, [])}
    eksik = [n for g in SATIRLAR.values() for n in g if n not in rows]
    if eksik:
        return dict(hukum='değerlendirilmedi', neden=f'ölçüt satırı eksik: {", ".join(eksik)}', satirlar=[])
    if nominal is None or coarse is None:
        return dict(hukum='değerlendirilmedi', neden='koşulmadı', satirlar=[])
    v = {k: nominal.get(k) for k in rows}
    fark = lambda a: abs(nominal[a] / coarse[a] - 1)
    v['S4'] = max(fark('q_ort_MW_m2'), fark('F3'))
    satir = [dict(no=n, ne=rows[n]['ne'], olculen=v[n], tuttu=passes(rows[n], v[n]),
                  **{k: rows[n][k] for k in ('en_cok', 'en_az', 'aralik') if k in rows[n]}) for n in rows]
    tuttu = {s['no']: s['tuttu'] for s in satir}
    istenen = [float(p) for p in criteria['kosu']['Pr_t_Sc_t']['supurme']]
    kosulan = {float(p): s for p, s in sweep.items()}
    bant = {str(p): dict(F2=kosulan[p]['F2'], F3=kosulan[p]['F3'], ag=f"{kosulan[p]['nz']}x{kosulan[p]['nr']}", S3=kosulan[p]['S3'],
                         tuttu=all(passes(rows[n], kosulan[p][n]) for n in ('F2', 'F3'))) for p in istenen if p in kosulan}
    kalan = [n for n in SATIRLAR['sayisal'] if not tuttu[n]]
    if kalan:
        neden = {'S1': 'yakınsamadı', 'S2': 'yakınsamadı', 'S3': 'yakınsamadı', 'S4': 'ağdan bağımsız değil', 'S5': 'ağ duvarda kaba'}
        h = dict(hukum='değerlendirilmedi', neden=', '.join(dict.fromkeys(neden[n] for n in kalan)) + f' ({", ".join(kalan)})')
    elif len(bant) < len(istenen):
        h = dict(hukum='değerlendirilmedi', neden='Pr_t/Sc_t süpürmesi koşulmadı')
    elif all(tuttu[n] for n in SATIRLAR['fizik']) and all(b['tuttu'] for b in bant.values()):
        h = dict(hukum='sağlandı (sınırlı)', neden='2B eşit alanlı kesit, karışım uzunluğu, ışınımsız; kör test yayılımı içinde')
    else:
        h = dict(hukum='sağlanmadı', neden=', '.join(n for n in SATIRLAR['fizik'] if not tuttu[n]) or 'süpürmenin ucu')
    return dict(h, satirlar=satir, supurme=bant)


def ciz(cikti, dosya):
    """Deney, kör test zarfı, iki ağ ve Pr_t süpürmesi bir arada."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    d = json.loads((VERI / 'deney' / 'tum_tek_eleman.json').read_text(encoding='utf-8'))
    k = cikti['kosular']
    fig, eks = plt.subplots(2, 1, figsize=(10, 9), constrained_layout=True, sharex=True)
    for e, alan, deney, ad in ((eks[0], 'q_MW_m2', d['duvar_isi_akisi'], 'duvar ısı akısı (MW/m²)'), (eks[1], 'p_bar', d['duvar_basinci'], 'duvar basıncı (bar)')):
        zk, K = 1e3 * np.array(d['kor_test']['z_bogazdan_m']), np.array(list(d['kor_test'][alan].values()))
        e.fill_between(zk, K.min(axis=0), K.max(axis=0), color='0.88', label='kör test, 8 kod (zarf)')
        e.plot(1e3 * np.array(deney['z_bogazdan_m']), deney[alan], 'ks', ms=3.5, label='deney (şekilden okundu)')
        for ad2, renk, cizgi in (('kaba', '#1f4e79', '--'), ('orta', '#b03a2e', '-'), ('pr0.6', '#c98a00', '-')):
            s = k.get(ad2)
            if s:
                e.plot(1e3 * np.array(s['z_bogazdan_m']), s[alan], cizgi, color=renk, lw=1.7, label=f"HRMA {s['nz']}×{s['nr']}, Pr_t = Sc_t = {s['Pr_t']:g}")
        e.set_ylabel(ad)
    eks[0].set_ylim(0, 14)
    eks[1].set_ylim(14, 20)
    eks[1].set_xlim(-305, 12)
    eks[1].set_xlabel('boğazdan uzaklık (mm)')
    eks[0].legend(frameon=False, fontsize=9, loc='upper left')
    eks[0].set_title(f"TUM tek eleman GCH₄/GOX: {cikti['hukum']}")
    fig.savefig(dosya, dpi=130)


def main():
    dizin = pathlib.Path(sys.argv[1])
    olcut = json.loads((VERI / 'olcut_reaktif.json').read_text(encoding='utf-8'))
    oku = lambda ag, pr: json.loads(f.read_text(encoding='utf-8')) if (f := dizin / f'tum_{ag[0]}x{ag[1]}_pr{pr:g}.json').exists() else None
    ag, anma = olcut['kosu']['aglar'], olcut['kosu']['Pr_t_Sc_t']['anma']
    orta, kaba = oku(ag['orta'], anma), oku(ag['kaba'], anma)
    sup = {p: s for p in olcut['kosu']['Pr_t_Sc_t']['supurme'] if (s := oku(ag['orta'], p) or oku(ag['kaba'], p))}
    h = verdict(olcut, orta, kaba, sup)
    profil = lambda s: None if s is None else {k: s[k] for k in ('nz', 'nr', 'Pr_t', 'adim', 'q_ort_MW_m2', 'F1', 'F2', 'F3', 'F4', 'S1', 'S2', 'S3', 'S5', 'T_en_yuksek_K',
                                                                'geri_donus_boyu_mm', 'z_bogazdan_m', 'q_MW_m2', 'p_bar')}
    cikti = dict(sema='hrma-reaktif-sonuc/1', vaka='tum_tek_eleman', olcut='data/cfd_reaktif/olcut_reaktif.json', **h,
                 kosular=dict(orta=profil(orta), kaba=profil(kaba), **{f'pr{p:g}': profil(s) for p, s in sup.items() if s is not orta and s is not kaba}))
    (VERI / 'sonuc').mkdir(exist_ok=True)
    (VERI / 'sonuc' / 'tum_tek_eleman.json').write_text(json.dumps(cikti, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    if len(sys.argv) > 2:
        ciz(cikti, sys.argv[2])
    print(h['hukum'], '|', h['neden'])
    for s in h['satirlar']:
        print(f"{s['no']} {'tuttu' if s['tuttu'] else 'KALDI'}  {s['olculen']}  {s.get('en_cok', s.get('en_az', s.get('aralik')))}  {s['ne']}")
    print(json.dumps(h.get('supurme'), ensure_ascii=False))


if __name__ == '__main__':
    main()
