"""Portta CFD gerilemesi neden düşük: farkı çarpanlarına ayırır (kayıtlı koşulardan).

ṙ_CFD/ṙ_Marxman = [sürtünme: τ/(G u_e) ÷ üflemeli kuram] × [benzeşim: St ÷ τ/(G u_e)] × …
Üflemeli kuram: C_f/2 = 0,0296 Re_z^−0,2 · 1,2 B^−0,77 (Marxman bağıntısının sürtünme kısmı; Mishra
kitabı Denk. 9.15'in türetilişi, docs/arastirma/2026-09-30/kitaplar/mishra_notlar.md).
Isı tarafı: gerilme ısısının (h_v) kökü olup olmadığı: ṙ ∝ (Δh)^0,23 h_v^−0,23.

    python port_kok.py ÇIKTI.json ad=KOŞU.json …
"""

import json
import pathlib
import sys

import numpy as np

import gercek_port as gp


def carpan(s, mu):
    G, z = gp.G_OX, s['z_m']
    B = s['B_kutle']
    cf = 0.0296 * (G * z / mu) ** -0.2 * 1.2 * B ** -0.77
    tau = s['tau_w_Pa'] / (G * s['u_e_m_s'])
    st = s['q_w_MW_m2'] * 1e6 / (G * B * gp.H_V)
    return dict(z_m=z, surtunme_orani=tau / cf, benzesim=st / tau, u_e_giris=s['u_e_m_s'] / gp.akislar()['u'], q_MW_m2=s['q_w_MW_m2'],
                rdot_mm_s=s['rdot_mm_s'], marxman_orani=s['oran_marxman'])


def main():
    mu, yasa = gp.akislar()['mu'], 1e3 * gp.A_MOTOR * gp.G_OX ** gp.N_MOTOR
    oz = dict(rdot_yasa_mm_s=yasa, q_yasa_MW_m2=yasa * 1e-3 * gp.RHO_F * gp.H_V / 1e6, kosular={})
    for a in sys.argv[2:]:
        ad, dosya = a.split('=')
        j = json.loads(pathlib.Path(dosya).read_text(encoding='utf-8'))
        r = j['rdot_ort_mm_s']
        oz['kosular'][ad] = dict(ag=f"{j['nz']}x{j['nr']}", turb=j.get('turb', 'mixing_length_bl'), adim=j['adim'], rdot_ort_mm_s=r, yasaya_oran=r / yasa,
                                 gereken_hv_orani=(r / yasa) ** (1 / 0.23), kutle_dengesi=j['kutle_dengesi'], karbon_dengesi=j['karbon_dengesi'],
                                 kalinti=j['kalinti'], ufleme_sapmasi=j['ufleme_sapmasi'], istasyon=[carpan(s, mu) for s in j['istasyonlar']])
        k = oz['kosular'][ad]
        print(f"{ad:10s} {k['ag']} {k['turb']:17s} adım {k['adim']} ṙ {r:.3f} mm/s  yasa oranı {k['yasaya_oran']:.2f}  kütle {k['kutle_dengesi']:+.1e} karbon {k['karbon_dengesi']:+.1e}")
        for s in k['istasyon']:
            print('   z %.2f  sürtünme/kuram %.2f  benzeşim %.2f  u_e/u_g %.1f  q %.2f  ṙ %.3f  Marxman oranı %.2f' % tuple(s[q] for q in ('z_m', 'surtunme_orani', 'benzesim', 'u_e_giris', 'q_MW_m2', 'rdot_mm_s', 'marxman_orani')))
    pathlib.Path(sys.argv[1]).write_text(json.dumps(oz, indent=1, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
