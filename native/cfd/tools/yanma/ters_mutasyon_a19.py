"""Ters mutasyon (A19): sınırlayıcı, ön koşullu adım, iş parçacığı ve enjektör yüzü sınamaları
bilerek bozulan kodu yakalıyor mu? Kaynak ağaç DEĞİŞMEZ; kopya tek derleme dizininde sırayla
bozulur (artımlı, `fast`). KIRMIZI beklenir.

    python ters_mutasyon_a19.py ÇALIŞMA_DİZİNİ
"""
import os
import pathlib
import shutil
import subprocess
import sys

KOK = pathlib.Path(__file__).resolve().parents[4]
MUTASYON = [
    ('sınırlayıcıda yarım eğim sınırsız', 'rx_residual.hpp', 'here + std::clamp(half, -here, here)', 'here + half', 'negatif_kutle or bos_hucrede or bolmeli_viskoz'),
    ('hız sönümü sözde adımda yok', 'rx_precond.hpp', 'kAusmKu * u * (2.0 - u / a)}', '0.0 * kAusmKu * u * (2.0 - u / a)}', 'tek_cift'),
    ('parça sınırında bir satır atlanıyor', 'rx_state.hpp', 'f(n * k / parts, n * (k + 1) / parts, w);', 'f(n * k / parts + (k > 0 ? 1 : 0), n * (k + 1) / parts, w);', 'parcacigindan'),
    ('son parçanın istisnası atılıyor', 'rx_state.hpp', '''        for (const std::exception_ptr& e : errors_) {
            if (e) std::rethrow_exception(e);
        }''', '''        for (std::size_t k = errors_.size(); k-- > 0;) {
            if (errors_[k]) std::rethrow_exception(errors_[k]);
        }''', 'istisna'),
    ('enjektör yüzü basıncı %1 yüksek', 'rx_residual.hpp', 'const double p = wall_pressure(l, un, c.gamma);', 'const double p = 1.01 * wall_pressure(l, un, c.gamma);', 'enjektor'),
    ('sayaçlar yalnız ilk parçadan', 'rx_solver.hpp', 'out.clipped += t.clipped;', 'out.clipped += (&t == &tally[0]) ? t.clipped : 0;', 'parcacigindan'),
]


def main(calisma):
    k = pathlib.Path(calisma) / 'mutasyon'
    if not k.exists():
        shutil.copytree(KOK / 'native' / 'cfd', k, ignore=shutil.ignore_patterns('build', 'cikti', 'tools'))
    src = KOK / 'native' / 'cfd' / 'src'
    kacan = 0
    for n, (ad, dosya, eski, yeni, ifade) in enumerate(MUTASYON):
        metin = (src / dosya).read_text(encoding='utf-8')
        assert metin.count(eski) == 1, (ad, metin.count(eski))
        (k / 'src' / dosya).write_text(metin.replace(eski, yeni), encoding='utf-8')
        r = subprocess.run(['bash', str(k / 'derle.sh'), 'fast'], capture_output=True, text=True)
        (k / 'src' / dosya).write_text(metin, encoding='utf-8')
        if r.returncode:
            print(f'M{n} {ad}: DERLENMEDİ', r.stderr[-300:], flush=True)
            kacan += 1
            continue
        so = next((k / 'build' / 'fast' / 'site').glob('hrma_cfd_native*.so'))
        ortam = dict(os.environ, HRMA_EULER_YAPI='fast', HRMA_EULER_EKLENTI=str(so))
        r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-k', ifade,
                            str(KOK / 'tests' / 'cfd_native' / 'test_a19_yanma_dogrulama.py')], cwd=KOK, env=ortam, capture_output=True, text=True)
        son = r.stdout.strip().splitlines()[-1]
        yakalandi = r.returncode == 1 and 'failed' in son
        kacan += not yakalandi
        print(f"M{n} {ad}: {'YAKALANDI' if yakalandi else 'KAÇTI'} | {son}", flush=True)
    print(f'{len(MUTASYON) - kacan}/{len(MUTASYON)} yakalandı')
    return kacan


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
