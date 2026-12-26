#!/usr/bin/env python3
# ters_mutasyon.py — K14: çekirdek bilerek bozulur, sınamalar yakalıyor mu?
"""Kaynak ağacına DOKUNMAZ: ``native/cfd`` verilen çalışma dizinine kopyalanır, her
bozma orada derlenir ve ``tests/chemistry`` (ref düğümleri) o eklentiyle koşar.

Kullanım: python ters_mutasyon.py <boş çalışma dizini> [ad parçası: yalnız eşleşen bozmalar]
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys

NATIVE = pathlib.Path(__file__).resolve().parents[2]
ROOT = NATIVE.parents[1]

MUTATIONS = [
    ('Troe genişlik katsayısı 1,27 → 1,25', 'chem_kinetics.hpp', 'n = 0.75 - 1.27 * L', 'n = 0.75 - 1.25 * L'),
    ('Denge sabitinde Δν işareti', 'chem_kinetics.hpp', 'kf[r] + dg - q.dn * lnC0', 'kf[r] + dg + q.dn * lnC0'),
    ('Üçüncü cisim taban verimi yok', 'chem_kinetics.hpp', 'double M = q.eff_default * total;', 'double M = 0.0 * total;'),
    ('Jacobian: ters hız türevinde Δν yok', 'chem_kinetics.hpp', '(dh - q.dn) * iT', 'dh * iT'),
    ('Jacobian: p^m çarpanının türevi yok', 'chem_kinetics.hpp', 'dqdT += rate * q.pressure_exponent * iT;', ''),
    ('Entalpi çokteriminde T² katsayısı', 'chem_thermo.hpp', 'a5[s] * (T2 * kThird) + a6[s] * (T3 * 0.25)', 'a5[s] * (T2 * 0.5) + a6[s] * (T3 * 0.25)'),
    ('e(T) ayracı veri sınırında erken kabul (bugünkü gerçek hata)', 'chem_thermo.hpp', 'lo_seen && hi_seen && hi - lo', 'hi - lo'),
    ('RODAS a21: 1,544 → 1,545', 'chem_integrator.hpp', '1.544000000000000,', '1.545000000000000,'),
    ('Aşama sıcaklığı e yerine sabit', 'chem_integrator.hpp', '        T = Tn;\n', ''),
    ('Denge: basınç terimi yarım', 'chem_equilibrium.hpp', ': std::log(second / pref);', ': 0.5 * std::log(second / pref);'),
    ('Taşınım: Wilke üssü 1/4 → 1/2', 'chem_transport.hpp', 'std::pow(W[j] / W[k], 0.25)', 'std::pow(W[j] / W[k], 0.5)'),
    ('Negatif kütle kesri sessizce kabul', 'chem_integrator.hpp', 'Y[s] < -kNegativeTolerance || Y[s] > 1.0', 'Y[s] > 1.0'),
]


def build(work):
    env = dict(os.environ, HRMA_NATIVE_BUILD_ROOT=str(work / 'build'), HRMA_NATIVE_JOBS='2')
    r = subprocess.run(['bash', str(work / 'cfd' / 'derle.sh'), 'ref'], env=env, capture_output=True, text=True)
    return r.returncode == 0, r.stderr[-800:]


def run(work):
    # Bozuk çekirdek yakınsamayıp dakikalarca adım atabilir: ölçüm süresi kısıtlı, ilk kırmızıda dur.
    env = dict(os.environ, HRMA_KIMYA_SITE=str(work / 'build' / 'ref' / 'site'), HRMA_KIMYA_SURE='90')
    r = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', '--tb=no',
                        '-k', 'not debug and not fast']
                       + [f'tests/chemistry/test_{t}.py' for t in
                          ('thermo_kinetics', 'equilibrium', 'transport', 'advance', 'ignition')],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    failed = [x.split('::')[1].split(' ')[0] for x in r.stdout.splitlines() if x.startswith('FAILED')]
    return r.returncode, failed, r.stdout.splitlines()[-1]


def main():
    work = pathlib.Path(sys.argv[1]).resolve()
    if work.exists() and any(work.iterdir()):
        # Eski dizinde nesne dosyası son bozmadan kalır, kopyalanan kaynağın zamanı eskidir:
        # derleyici yenilemez ve "temel" koşu bozuk çekirdekle yapılır (yaşandı, 22 Ara 2026).
        sys.exit(f'çalışma dizini boş olmalı: {work}')
    work.mkdir(parents=True, exist_ok=True)
    shutil.copytree(NATIVE, work / 'cfd', dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('build', 'tools', '__pycache__'))
    ok, err = build(work)
    if not ok:
        sys.exit('temel derleme başarısız: ' + err)
    code, failed, last = run(work)
    print(f'temel: {last}', flush=True)
    if code != 0:
        sys.exit(f'temel koşu kırmızı: {failed}')
    result = []
    chosen = [m for m in MUTATIONS if len(sys.argv) < 3 or sys.argv[2] in m[0]]
    for name, file, old, new in chosen:
        path = work / 'cfd' / 'src' / file
        text = path.read_text(encoding='utf-8')
        if old not in text:
            sys.exit(f'bozma yeri bulunamadı: {name}')
        path.write_text(text.replace(old, new), encoding='utf-8')
        ok, err = build(work)
        failed = run(work)[1] if ok else ['DERLENMEDİ ' + err[-200:]]
        path.write_text(text, encoding='utf-8')
        result.append({'mutation': name, 'caught': bool(failed), 'by': failed})
        print(('YAKALANDI ' if failed else 'KAÇTI     ') + name + ' ← ' + ', '.join(failed), flush=True)
    (work / 'sonuc.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f"{sum(r['caught'] for r in result)}/{len(result)} yakalandı")


if __name__ == '__main__':
    main()
