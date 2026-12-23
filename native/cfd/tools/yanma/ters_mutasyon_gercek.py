"""Ters mutasyon: gerçek kimyalı yanma sınamaları bilerek bozulan kodu yakalıyor mu?

Kaynak ağaç DEĞİŞMEZ: native/cfd kopyası geçici dizinde bozulur, `fast` derlenir,
ilgili sınama o eklentiyle koşar. KIRMIZI beklenir.

    python ters_mutasyon_gercek.py ÇALIŞMA_DİZİNİ [numara …]
"""
import os
import pathlib
import shutil
import subprocess
import sys

KOK = pathlib.Path(__file__).resolve().parents[4]
MUTASYON = [
    ('patlayan kip sezgisi kapalı', 'rx_solver.hpp',
     'if (k >= 2 && !(n1 <= 4.0 * n0 && dot >= 0.0)) return false;',
     'if (k >= 2 && !(n1 <= 4.0 * n0 && dot >= 0.0)) return true;',
     'test_rx_gercek_cj.py', 'duzgun_gaz'),
    ('sıcaklık tahmini ve ipucu unutulmuyor', 'rx_residual.hpp',
     'for (CellPrim& w : w_) w.T = 0.0;', '',
     'test_rx_gercek_cj.py', 'ayni_girdi'),
    ('AUSM enerji akısında kinetik enerji yok', 'rx_residual.hpp',
     '+ k.p / k.rho + 0.5 * (k.uz * k.uz + k.ur * k.ur);', '+ k.p / k.rho;',
     'test_rx_gercek_alev.py', 'toplam_entalpi'),
    ('van Driest sönümü yok', 'rx_turb.hpp',
     'const double ld = l * damping;', 'const double ld = l * (damping > -1.0 ? 1.0 : 0.0);',
     'test_rx_gercek_port.py', 'p2'),
    ('ısı salımında tür entalpisi yarım', 'rx_solver.hpp',
     'heat -= gas.enthalpy_species(static_cast<int>(q), w.T) * w.rho * dy[q];',
     'heat -= 0.5 * gas.enthalpy_species(static_cast<int>(q), w.T) * w.rho * dy[q];',
     'test_rx_gercek_cj.py', 'duzgun_gaz'),
    ('karşı girişte açık sınır basıncı %1 yüksek', 'rx_residual.hpp',
     'mass * l.ur + pf * f.sr;', 'mass * l.ur + 1.01 * pf * f.sr;',
     'test_rx_gercek_alev.py', 'a1'),
]


def main(calisma, secim=()):
    calisma = pathlib.Path(calisma)
    kacan = 0
    for n, (ad, dosya, eski, yeni, sinama, ifade) in enumerate(MUTASYON):
        if secim and n not in secim:
            continue
        k = calisma / f'm{n}'
        if not k.exists():
            shutil.copytree(KOK / 'native' / 'cfd', k, ignore=shutil.ignore_patterns('build', 'cikti', 'tools'))
        hedef = k / 'src' / dosya
        metin = (KOK / 'native' / 'cfd' / 'src' / dosya).read_text(encoding='utf-8')
        assert metin.count(eski) == 1, (ad, metin.count(eski))
        hedef.write_text(metin.replace(eski, yeni), encoding='utf-8')
        r = subprocess.run(['bash', str(k / 'derle.sh'), 'fast'], capture_output=True, text=True)
        if r.returncode:
            print(f'M{n} {ad}: DERLENMEDİ', r.stderr[-300:])
            kacan += 1
            continue
        so = next((k / 'build' / 'fast' / 'site').glob('hrma_cfd_native*.so'))
        ortam = dict(os.environ, HRMA_EULER_YAPI='fast', HRMA_EULER_EKLENTI=str(so))
        r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', '-k',
                            f'({ifade}) and not alt_surec', str(KOK / 'tests' / 'cfd_native' / sinama)],
                           cwd=KOK, env=ortam, capture_output=True, text=True, timeout=300)
        son = r.stdout.strip().splitlines()[-1]
        kirmizi = r.returncode == 1
        kacan += not kirmizi
        print(f"M{n} {ad}: {'YAKALANDI' if kirmizi else 'KAÇTI'} ({son})", flush=True)
    return kacan


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1], [int(x) for x in sys.argv[2:]]))
