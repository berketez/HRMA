"""TUM hükmü, Spalart–Allmaras koşularından: kilitli ölçüt, yeni kayıt dosyası.

Ölçüt ve değerlendirme A19'undur (``../yanma/tum_hukum.py``, eşikler değişmedi). Eski
kayıt (karışım uzunluğu, ``tum_tek_eleman.json``) yerinde durur; ürün bu dosyayı okur:
    data/cfd_reaktif/sonuc/tum_tek_eleman_sa.json
    data/cfd_reaktif/ornek/tum_72x48_sa_alan.npz      ekran örneği (Z, R, T, Y, adim)

    python tum_satir_hukum.py KOŞU_DİZİNİ [RESİM.png]      (tum_satir.py çıktısı)
"""

import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'yanma'))
import tum_hukum as th  # noqa: E402

NEDEN = '2B eşit alanlı kesit, taşınan ν̃ (Spalart–Allmaras), ışınımsız; kör test yayılımı içinde'
ALANLAR = ('nz', 'nr', 'Pr_t', 'adim', 'q_ort_MW_m2', 'F1', 'F2', 'F3', 'F4', 'S1', 'S2', 'S3', 'S5', 'T_en_yuksek_K',
           'geri_donus_boyu_mm', 'z_bogazdan_m', 'q_MW_m2', 'p_bar')


def main():
    dizin = pathlib.Path(sys.argv[1])
    olcut = json.loads((th.VERI / 'olcut_reaktif.json').read_text(encoding='utf-8'))

    def oku(ag, pr):
        f = dizin / f'tum_{ag[0]}x{ag[1]}_pr{pr:g}.json'
        s = json.loads(f.read_text(encoding='utf-8')) if f.exists() else None
        assert s is None or s['turbulans'] == 'sa', f
        return s
    ag, anma = olcut['kosu']['aglar'], olcut['kosu']['Pr_t_Sc_t']['anma']
    orta, kaba = oku(ag['orta'], anma), oku(ag['kaba'], anma)
    sup = {p: s for p in olcut['kosu']['Pr_t_Sc_t']['supurme'] if (s := oku(ag['orta'], p) or oku(ag['kaba'], p))}
    h = th.verdict(olcut, orta, kaba, sup)
    if h['hukum'] == 'sağlandı (sınırlı)':
        h['neden'] = NEDEN
    profil = lambda s: None if s is None else {k: s[k] for k in ALANLAR}
    cikti = dict(sema='hrma-reaktif-sonuc/1', vaka='tum_tek_eleman', olcut='data/cfd_reaktif/olcut_reaktif.json',
                 turbulans='sa', ilerletme='radyal satır örtük, sıfırdan', **h,
                 kosular=dict(orta=profil(orta), kaba=profil(kaba),
                              **{f'pr{p:g}': profil(s) for p, s in sup.items() if s is not orta and s is not kaba}))
    (th.VERI / 'sonuc' / 'tum_tek_eleman_sa.json').write_text(json.dumps(cikti, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    k = np.load(dizin / f"tum_{ag['orta'][0]}x{ag['orta'][1]}_pr{anma:g}.npz")
    np.savez_compressed(th.VERI / 'ornek' / 'tum_72x48_sa_alan.npz', Z=k['Z'], R=k['R'], T=k['T'], Y=k['Y'].round(9), adim=k['adim'])
    if len(sys.argv) > 2:
        th.ciz(cikti, sys.argv[2])
    print(h['hukum'], '|', h['neden'])
    for s in h['satirlar']:
        print(f"{s['no']} {'tuttu' if s['tuttu'] else 'KALDI'}  {s['olculen']}  {s.get('en_cok', s.get('en_az', s.get('aralik')))}")
    print(json.dumps(h.get('supurme'), ensure_ascii=False))


if __name__ == '__main__':
    main()
