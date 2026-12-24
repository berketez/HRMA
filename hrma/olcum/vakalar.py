# hrma/olcum/vakalar.py — ölçüm paketinin sabit vakaları
"""Her vaka ``() -> dict`` döndürür; süreyi ve hatayı ``paket.py`` yazar.

Koşulamayan vaka ``Atlandi`` fırlatır (neden yazılır). Sayı uydurulmaz: vaka
koşmadıysa sonuç alanı ``null`` kalır.
"""

from __future__ import annotations

import json
import pathlib

__all__ = ['VAKALAR', 'Atlandi']


class Atlandi(RuntimeError):
    """Vaka bu kurulumda koşulamaz (ör. yerel çekirdek yok)."""


def _motor(tur, uc, alanlar):
    govde = json.loads((pathlib.Path(__file__).with_name('govdeler.json')).read_text(
        encoding='utf-8'))[tur]
    from hrma.app import app
    yanit = app.test_client().post(uc, json=govde)
    v = yanit.get_json(silent=True)
    if yanit.status_code != 200 or not isinstance(v, dict):
        raise RuntimeError(f'{uc} HTTP {yanit.status_code}: {str(v)[:300]}')
    kok = v.get('motor') or v if tur == 'hybrid' else v
    sonuc = {ad: kok.get(ad) for ad in alanlar}
    eksik = [ad for ad, x in sonuc.items() if not isinstance(x, (int, float))]
    if eksik:
        raise RuntimeError(f'{uc} yanıtında sayı olmayan alan: {eksik}')
    return sonuc


def sivi_motor():
    return _motor('liquid', '/calculate_liquid',
                  ('thrust', 'isp_sea_level', 'isp_vacuum', 'chamber_pressure'))


def hibrit_motor():
    return _motor('hybrid', '/calculate', ('thrust', 'isp', 'burn_time', 'total_impulse'))


def kati_motor():
    return _motor('solid', '/calculate_solid',
                  ('total_impulse', 'burn_time', 'chamber_pressure', 'isp_sea_level'))


def _cekirdek(ad):
    from hrma import cfd_native
    try:
        return cfd_native.load(ad)
    except cfd_native.NotAvailable as exc:
        raise Atlandi(f'{exc.code}: {exc.reason_tr}') from None


def cfd_2b_python():
    """Aynı lüle, ürünün bugünkü Python çözücüsü (kaba ağ)."""
    from hrma.cfd.steady import solve_steady_axisym
    from hrma.cfd_native import vakalar as v
    g = v._grid_2d(60, 12)
    r = solve_steady_axisym(g, v.GAS['P0'], v.GAS['T0'], v.GAS['gamma'], v.GAS['R'])
    return {'cells': 720, 'kernel_backend': 'python', 'converged': bool(r['converged']),
            'mass_flow_kg_s': float(r['mass_flow_out_kg_s'])}


def cfd_2b_cpp_kaba():
    """``cfd_2b_python`` ile aynı ağ; iki çözücünün süresi karşılaştırılabilir."""
    from hrma.cfd_native import vakalar as v
    return {'kernel_backend': 'cpp', **v.nozzle_2d(_cekirdek('cfd'), 60, 12)}


def cfd_2b_cpp():
    from hrma.cfd_native import vakalar as v
    return {'kernel_backend': 'cpp', **v.nozzle_2d(_cekirdek('cfd'))}


def cfd_3b_cpp():
    from hrma.cfd_native import vakalar as v
    return {'kernel_backend': 'cpp', **v.nozzle_3d(_cekirdek('cfd'))}


def tank_cpp():
    from hrma.cfd_native import vakalar as v
    return {'kernel_backend': 'cpp', **v.tank_slosh(_cekirdek('liquid'))}


def fea_3b():
    """Cıvatalı flanş sektörü (16 × M8), kaba ağ: ön yük + servis yükü.

    Geometri tests/fea3d/test_flans_vaka.py'deki eş merkezli vaka; ön yük 15 921 N.
    """
    from hrma.fea3d import cases_flange as cf
    from hrma.fea3d.assembly_modal import default_material
    from hrma.fea3d.blok_aglari import FlangeGeometry
    geo = FlangeGeometry(16, 0.0685, 0.008, 0.009, 0.016, 0.05505, 0.08195, 0.0225,
                         0.019, 0.0053, 0.0068)
    celik, on_yuk = default_material('steel', 'flans'), 15921.0
    r = cf.flange_response(geo, celik, celik, on_yuk, [0.25 * on_yuk],
                           {'nq': 2, 'n_rad': 2, 'n_ring': 2, 'nz_flange': 2})
    return {'n_dof': r['n_dof'], 'bolt_force_n': r['steps'][1]['bolt_force_n'],
            'contact_force_n': r['steps'][1]['contact_force_n'],
            'load_share': r['steps'][1]['load_share']}


#: Sıra ekrandaki sıradır. (ad, işlev, Türkçe açıklama)
VAKALAR = (
    ('sivi_motor', sivi_motor, 'Sıvı motor hesabı (LOX/RP-1, 25 kN örnek)'),
    ('hibrit_motor', hibrit_motor, 'Hibrit motor hesabı (N2O/HTPB, 3 kN örnek)'),
    ('kati_motor', kati_motor, 'Katı motor hesabı (KNDX BATES, 75 mm örnek)'),
    ('cfd_2b_python', cfd_2b_python, '2B akış, Python çözücüsü, 720 hücre'),
    ('cfd_2b_cpp_kaba', cfd_2b_cpp_kaba, '2B akış, C++ çözücüsü, aynı 720 hücre'),
    ('cfd_2b_cpp', cfd_2b_cpp, '2B akış, C++ çözücüsü, 2880 hücre'),
    ('cfd_3b_cpp', cfd_3b_cpp, '3B akış, C++ çözücüsü, 4320 hücre'),
    ('tank_cpp', tank_cpp, 'Tankta çalkantı, C++ çözücüsü, 2304 hücre'),
    ('fea_3b', fea_3b, '3B sonlu eleman, cıvatalı flanş sektörü'),
)
