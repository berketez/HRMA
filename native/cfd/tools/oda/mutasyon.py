#!/usr/bin/env python3
"""Ters mutasyon (KABUL O16): kaynak GEÇİCİ kopyada bozulur, ilgili sınama düşmeli.

    python mutasyon.py GEÇİCİ_DİZİN [--yalniz M3 ...] [--out sonuc.json]
Depodaki dosyalara dokunmaz; ``hrma/``, ``tests/cfd`` ve gereken veriler kopyalanır.
"""
import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

KOK = pathlib.Path(__file__).resolve().parents[4]
CEK, KAR = 'tests/cfd/test_chamber_cekirdek.py', 'tests/cfd/test_chamber_karisim.py'
CORE, POST, GRID, TABLO, SKALER = (f'hrma/cfd/{a}.py' for a in (
    'chamber_core', 'chamber_post', 'chamber_grid', 'cea_table', 'mixture_fraction'))
M = {
    'M1 giriş yoğunluğu çözülen basınca göre yenilenmiyor': (CORE, '        flow.match_inlet_density()\n', '', f'{CEK}::test_giris_momentumu_esdeger'),
    'M2 duvar üflemesi %1 eksik': (CORE, 'wall.update(mdot=self.wall_mdot,', 'wall.update(mdot=0.99 * self.wall_mdot,', f'{CEK}::test_ufleyen_silindir_taylor_culick'),
    'M3 türbülanslı Schmidt sayısı kullanılmıyor': (CORE, 'Sc_t=schmidt', 'Sc_t=0.9', f'{CEK}::test_schmidt_karismayi_degistirir_dengeyi_degistirmez'),
    'M4 η paydasında 2 çarpanı yok': (POST, 'worst = 2.0 * mean', 'worst = 1.0 * mean', f'{KAR}::test_karisim_verimi_iki_uc'),
    'M5 Z birinci mertebede': (SKALER, 'r = view.rate(x, None if second_order else flow.first)', 'r = view.rate(x, flow.first)', f'{KAR}::test_z_tasinimi_bessel_serisi'),
    'M6 tabloda O/F ters': (TABLO, 'self.pc_bar, (1.0 - z) / z)', 'self.pc_bar, z / (1.0 - z))', f'{KAR}::test_tablo_dugumleri_tek_tek_cagriyla_bit_ayni'),
    'M7 eleman girişi kütleyi korumuyor': (POST, '(1.0 - share) * (flow.Zin - mean)', '(1.0 - share) * (flow.Zin - 0.5)', f'{KAR}::test_eleman_girisi_kutleyi_korur'),
    'M8 port yarıçapı yerine çapı': (GRID, 'port = 0.5 * float(', 'port = 1.0 * float(', f'{CEK}::test_motor_yanitindan_debi_ve_geometri'),
    'M9 ısı bölgesi durağan sıcaklığa değil statiğe bakıyor': (CORE, '- kin) + kin', '- kin)', f'{CEK}::test_isi_bolgesi_durgun_sicakligi_oda_sicakligina_goturur'),
    'M10 karışma boyu ilk geçişi sayıyor': (POST, 'last_bad[-1] + 1', 'np.flatnonzero(ok)[0]', f'{KAR}::test_karisma_boyu_geri_dusen_egriyi_saymaz'),
    'M11 türbülans akışa verilmiyor': (CORE, '            q.set_mu_t(mu_t)', '            q.set_mu_t(0.0 * mu_t)', f'{CEK}::test_turbulans_akisa_gecer'),
    'M12 tablo akışa sızıyor': (POST, '    Z, info = solve_mixture_fraction(flow)\n', "    if table is not None:\n        flow.U = flow.U * (1.0 + 1e-9 * table.data[10, 0] / 1000.0)\n    Z, info = solve_mixture_fraction(flow)\n", f'{KAR}::test_tablo_bozulunca_akis_bit_ayni'),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('gecici')
    ap.add_argument('--yalniz', nargs='*')
    ap.add_argument('--out')
    a = ap.parse_args()
    d = pathlib.Path(a.gecici)
    for alt in ('hrma', 'native/cfd/tools/oda', 'data/cfd_referans'):
        if not (d / alt).exists():
            shutil.copytree(KOK / alt, d / alt, ignore=shutil.ignore_patterns('__pycache__', 'static', 'templates'))
    (d / 'tests/cfd').mkdir(parents=True, exist_ok=True)
    for alt in (CEK, KAR):
        shutil.copy(KOK / alt, d / alt)
    site = KOK / 'native/cfd/build' / os.environ.get('HRMA_NATIVE_BUILD', 'fast') / 'site'
    ortam = dict(os.environ, PYTHONPATH=os.pathsep.join([str(d), str(site)]), PYTHONDONTWRITEBYTECODE='1')
    sonuc = {}
    for ad, (dosya, eski, yeni, dugum) in M.items():
        if a.yalniz and ad.split()[0] not in a.yalniz:
            continue
        kaynak = (KOK / dosya).read_text(encoding='utf-8')
        assert kaynak.count(eski) == 1, (ad, kaynak.count(eski))
        (d / dosya).write_text(kaynak.replace(eski, yeni), encoding='utf-8')
        t = time.time()
        r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', dugum], cwd=d, env=ortam,
                           capture_output=True, text=True, timeout=280)
        (d / dosya).write_text(kaynak, encoding='utf-8')
        son = [s for s in r.stdout.splitlines() if s.strip()][-1] if r.stdout.strip() else r.stderr[-200:]
        sonuc[ad] = dict(yakalandi=r.returncode == 1, son=son, dugum=dugum, sure_s=round(time.time() - t, 1))
        print(('YAKALANDI ' if r.returncode == 1 else 'KAÇTI     ') + ad, '|', son, flush=True)
        if a.out:
            pathlib.Path(a.out).write_text(json.dumps(sonuc, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
