"""Ekrandaki kayıtlı port örneği: örnek motorun portu, ince ağ, ürün sürücüsüyle.

Yazdığı dosyalar ``hrma/api_yanma.py`` SAMPLES'ın okuduklarıdır:
    data/cfd_reaktif/ornek/port_36x44_sa_alan.npz   Z, R, T, Y, adim
    data/cfd_reaktif/ornek/port_36x44_sa.json       dengeler ve girdiler

    PYTHONPATH=native/cfd/build/fast/site python native/cfd/tools/rx/port_ornek.py
"""

import json
import pathlib
import sys

import numpy as np

KOK = pathlib.Path(__file__).resolve().parents[4]
sys.path.insert(0, str(KOK))
from hrma.cfd_native import load  # noqa: E402
from hrma.cfd_native import reactive as rx  # noqa: E402

#: Örnek hibrit motor (examples/, 3 kN N₂O–HTPB): hesap yanıtındaki değerler.
MOTOR = {'case': 'hybrid_port', 'level': 'fine', 'fuel': 'htpb', 'oxidizer': 'n2o', 'port_count': 1,
         'chamber_pressure_pa': 3.0e6, 'port_diameter_m': 0.0797964856078614, 'grain_length_m': 0.66275624585405,
         'oxidizer_mass_flow_kg_s': 1.250251600669944, 'oxidizer_inlet_temperature_k': 700.0}


def main():
    c = rx.HybridPort(load('cfd'), rx.parse(MOTOR), 'fine')
    c.solver.set_threads(2)
    U, RY, d, history, ok, _ = rx._solve(c, c.start(), budget_s=600.0, progress=None, field_path=None)
    assert ok, history[-1]
    w, son = c.solver.primitives(U, RY), history[-1]
    dizin = KOK / 'data' / 'cfd_reaktif' / 'ornek'
    np.savez_compressed(dizin / 'port_36x44_sa_alan.npz', Z=c.mesh.metrics[4], R=c.mesh.metrics[5],
                        T=w['T'], Y=w['Y'].astype(np.float32).astype(float).round(9), adim=son['step'])
    (dizin / 'port_36x44_sa.json').write_text(json.dumps({
        'kutle_dengesi': son['mass'], 'karbon_dengesi': son['element'], 'oge': son['element_name'],
        'enerji_dengesi': son['energy'], 'rho_kalintisi': son['residual'], 'adim': son['step'],
        'duvar_isisi_W_m2': son['wall_heat_w_m2'], 'P0_Pa': c.P, 'G_ox': c.G, 'T_ox_K': c.T_ox,
        'turbulans': c.turbulence, 'baslangic': 'çözümlemeli tahmin'}, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(son)


if __name__ == '__main__':
    main()
