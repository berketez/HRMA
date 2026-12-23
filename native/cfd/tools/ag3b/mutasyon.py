# -*- coding: utf-8 -*-
"""Ters mutasyon: kaynakta tek satırı bellekte bozup 3B ağ testlerini koşar.

    python native/cfd/tools/ag3b/mutasyon.py            # hepsi, özet tablo

Dosyaya YAZMAZ: bozulmuş modül ``sys.modules``'e bellekten konur. Beklenen:
her mutasyonda en az bir test kırmızı.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[4]
P = 'hrma/cfd3d/'
MUT = {
    # Bozulmamış kontrol: düzenek kendi başına kırmızı üretmemeli.
    'kontrol': (P + 'quality.py', '    r = a / b\n', '    r = a / b\n'),
    'normal_isareti': (P + 'mesh3d.py', 't[na] = -sa * sb * (nb + 1)', 't[na] = sa * sb * (nb + 1)'),
    'enine_isaret': (P + 'mesh3d.py', 't[a1] = r1 * (', 't[a1] = -r1 * ('),
    'takas_yonu': (P + 'mesh3d.py', "'range': [r_q, r_p] if sw else [r_p, r_q]}", "'range': [r_p, r_q]}"),
    'yuz_yonu': (P + 'mesh3d.py', 'sj = _diag_cross(X[:-1, :, :-1], X[:-1, :, 1:], X[1:, :, 1:], X[1:, :, :-1])',
                 'sj = _diag_cross(X[:-1, :, :-1], X[1:, :, :-1], X[1:, :, 1:], X[:-1, :, 1:])'),
    'hacim_terimi': (P + 'mesh3d.py', 'v += _det(d71, d50, d74 + d30)', 'v += _det(d71, d50, d74)'),
    'kapsama_tek_yan': (P + 'mesh3d.py', "for itf in mesh['interfaces'] for s in 'ab']", "for itf in mesh['interfaces'] for s in 'a']"),
    'donme_yonu': (P + 'mesh3d.py', 'y, z = c * y - s * z, s * y + c * z', 'y, z = c * y + s * z, c * z - s * y'),
    'kose_acisi': (P + 'nozzle_mesh.py', '(2.0 * math.sqrt(3.0))', '(2.0 * math.sqrt(2.0))'),
    'teta_yonu': (P + 'nozzle_mesh.py', "z = radii[:, :, b] * (s * sec['sin'][b])", "z = radii[:, :, b] * (-s * sec['sin'][b])"),
    'cekirdek_kenari': (P + 'nozzle_mesh.py', 'y[:, 0] = rw[:, None] * edge[:, 0]', 'y[:, 0] = rw[:, None] * edge[:, 0] * (1 + 1e-9)'),
    'katman_ucu': (P + 'nozzle_mesh.py', '_log_sum_layers((1.0 - t) * a + t * b, w, L)', '_log_sum_layers(t * a + (1.0 - t) * b, w, L)'),
    'bogaz_istasyonu': (P + 'nozzle_mesh.py', '[x[it]], (x[it] + right)[1:]', '[x[it] + 1e-6], (x[it] + right)[1:]'),
    'zikzak': (P + 'nozzle_mesh.py', "    r = rw[:, None, None] - s[..., ::-1]\n", "    s = s.copy()\n    s[:, ::3, 1:-1] *= 1.02\n    r = rw[:, None, None] - s[..., ::-1]\n"),
    'dudak_yaricapi': (P + 'plume_mesh.py', 'out[:, 0], out[:, n_lip], out[:, -1] = r_in, r_out, far', 'out[:, 0], out[:, n_lip], out[:, -1] = r_in, r_out * 1.001, far'),
    'arayuz_buyumesi': (P + 'quality.py', '    return np.maximum(r, 1.0 / r)', '    return r'),
    'ozet_denetimi': (P + 'io.py', 'if _digest(blocks) != want:', 'if False:'),
}


def install(name):
    path, old, new = MUT[name]
    src = (ROOT / path).read_text(encoding='utf-8')
    if src.count(old) != 1:
        raise SystemExit(f'{name}: hedef satır {src.count(old)} kez bulundu')
    mod = path[:-3].replace('/', '.')
    spec = importlib.util.spec_from_file_location(mod, ROOT / path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[mod] = m
    exec(compile(src.replace(old, new), str(ROOT / path), 'exec'), m.__dict__)
    setattr(sys.modules[mod.rsplit('.', 1)[0]], mod.rsplit('.', 1)[1], m)


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    if len(sys.argv) == 2:
        import pytest

        import hrma.cfd3d  # noqa: F401
        install(sys.argv[1])
        sys.exit(pytest.main(['-q', '-x', '-p', 'no:cacheprovider', '--no-header',
                              '-k', 'not demet and not dort_daire and not vagon',
                              str(ROOT / 'tests/cfd3d')]))
    os.chdir(ROOT)
    caught = 0
    for name in MUT:
        r = subprocess.run([sys.executable, __file__, name], capture_output=True,
                           text=True, timeout=300)
        red = r.returncode == 1
        if name == 'kontrol':
            print('kontrol (bozulmamış):', 'YEŞİL' if r.returncode == 0 else
                  'KIRMIZI *** düzenek bozuk', flush=True)
            continue
        caught += red
        line = [x for x in r.stdout.splitlines() if x.startswith(('FAILED', 'ERROR'))]
        print(f'{name:18s} {"YAKALANDI" if red else "KAÇTI ***"}  '
              f'{line[0][:110] if line else r.stdout[-200:]}', flush=True)
    print(f'{caught}/{len(MUT) - 1} yakalandı')
