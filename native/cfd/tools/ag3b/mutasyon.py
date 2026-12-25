# -*- coding: utf-8 -*-
"""Ters mutasyon: kaynakta tek satırı bellekte bozup 3B ağ testlerini koşar.

    python native/cfd/tools/ag3b/mutasyon.py            # hepsi, özet tablo
    python native/cfd/tools/ag3b/mutasyon.py a32        # yalnız demet (A32)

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


PM, PO, M3 = P + 'plume_mesh.py', P + 'port_mesh.py', P + 'mesh3d.py'
#: A32: ad → (dosya, eski, yeni, test süzgeci); test_a32_demet.py içinde.
A32 = {
    'a32_kontrol': (PM, "BASE = ('base_plate', 'slip_wall')", "BASE = ('base_plate', 'slip_wall')", 'taban or plan or ilk_hucre'),
    'a32_sabit_ilk_hucre': (PM, "np.arange(1.0, m + 1.0), L)", "np.arange(0.0, float(m)), L)", 'ilk_hucre'),
    'a32_dilim_donusu': (PM, "rotation_deg=360.0 / N if periodic", "rotation_deg=180.0 / N if periodic", 'sifirinci and 3'),
    'a32_dilim_sayisi': (PM, "range(1 if periodic else N)", "range(N)", 'sifirinci and 3'),
    'a32_dudak_istege_bagli': (PM, "    if given is None:\n", "    if given is None:\n        given = 0.01\n    if False:\n", 'adli_ret'),
    'a32_acilma_yok': (PM, "self.dx = max(L / n, min(want, (L + FLARE_SLOPE * run) / n))", "self.dx = L / n", 'uzak'),
    'a32_tavan_yok': (PM, "return FAR_ASPECT * ((1.0 - w)", "return 3.0 * FAR_ASPECT * ((1.0 - w)", 'uzak'),
    'a32_levha_her_yer': (PM, "BASE if base_plate and tail != 'far' else UP", "BASE if base_plate else UP", 'taban'),
    'a32_yumusatma_kapali': (PM, "if self.smooth else None)", "if False else None)", 'halka_yumusatmasi'),
    'a32_dudak_hucresi': (PM, "    if ratio >= 4.0:\n", "    if ratio >= 0.0:\n", 'dudak_hucresi'),
    'a32_cidar_hucresi': (PO, "d_far=first_cell, open_far=False", "d_far=None, open_far=False", 'port_kesiti'),
    'a32_vagon_yan_yuz': (PO, "0.5 * first_cell / r_port))", "0.5 * first_cell / r_hub))", 'vagon_kesiti'),
    'a32_vagon_cidar': (PO, "smooth_layers(m, np.array(r1 - r0), d, d)[0]", "smooth_layers(m, np.array(r1 - r0), d, 2 * d)[0]", 'vagon_kesiti'),
    'a32_gobek_payi': (P + 'nozzle_mesh.py', "half, theta_even = 0.5 * wedge, theta is None", "half, theta_even = 0.5 * wedge, True", 'vagon_kesiti'),
    'a32_cikis_T': (M3, "PATCH_OPTIONAL = {'outlet_pressure': ('T',)}", "PATCH_OPTIONAL = {}", 'cikista'),
}
MUT.update({k: v[:3] for k, v in A32.items()})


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
    if len(sys.argv) == 2 and sys.argv[1] in MUT:
        import pytest

        import hrma.cfd3d  # noqa: F401
        install(sys.argv[1])
        if sys.argv[1] in A32:
            sys.exit(pytest.main(['-q', '-x', '-p', 'no:cacheprovider',
                                  '--no-header', '-k', A32[sys.argv[1]][3],
                                  str(ROOT / 'tests/cfd3d/test_a32_demet.py')]))
        sys.exit(pytest.main(['-q', '-x', '-p', 'no:cacheprovider', '--no-header',
                              '-k', 'not demet and not dort_daire and not vagon',
                              str(ROOT / 'tests/cfd3d')]))
    os.chdir(ROOT)
    caught = 0
    secilen = A32 if sys.argv[1:] == ['a32'] else MUT
    for name in secilen:
        r = subprocess.run([sys.executable, __file__, name], capture_output=True,
                           text=True, timeout=300)
        red = r.returncode == 1
        if name.endswith('kontrol'):
            print(name, '(bozulmamış):', 'YEŞİL' if r.returncode == 0 else
                  'KIRMIZI *** düzenek bozuk', flush=True)
            continue
        caught += red
        line = [x for x in r.stdout.splitlines() if x.startswith(('FAILED', 'ERROR'))]
        print(f'{name:18s} {"YAKALANDI" if red else "KAÇTI ***"}  '
              f'{line[0][:110] if line else r.stdout[-200:]}', flush=True)
    print(f'{caught}/{sum(not k.endswith("kontrol") for k in secilen)} yakalandı')
