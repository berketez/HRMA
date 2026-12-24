#!/usr/bin/env python3
"""2B akış çözücüsünün sağlamlık ölçümü (kart SK-2): ürün kodunu DEĞİŞTİRMEZ.

    PYTHONPATH=. python3 tools/c1_saglamlik_olcum.py sensor --cikti DIZIN
    PYTHONPATH=. python3 tools/c1_saglamlik_olcum.py korunum --cikti DIZIN
    PYTHONPATH=. python3 tools/c1_saglamlik_olcum.py dondurma --cikti DIZIN
    PYTHONPATH=. python3 tools/c1_saglamlik_olcum.py cpp-sensor --yapi SITE --etiket AD --cikti DIZIN

sensor      şok sensörü eşiği 0,04; 0,08; 0,16 (Python; alt eşik hep yarısı)
cpp-sensor  aynı tarama, eşiği değiştirilmiş KOPYADAN derlenen çekirdekle
korunum     akı tekliği: Σ(kalıntı × hacim) = sınır akıları (iki yol)
dondurma    dondurma ⟷ dondurmasız ⟷ satır-örtük ⟷ C++ Newton–Krylov

Bütçe önceden: koşu başına ≤ 180 s (``c1_kabul_olcum.RUN_BUDGET_S``).
"""
import argparse
import contextlib
import importlib.util
import json
import pathlib
import sys
import time

import numpy as np

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))
sys.path.insert(0, str(KOK / 'tools'))

import c1_kabul_olcum as kabul  # noqa: E402

THRESHOLDS = (0.04, 0.08, 0.16)


@contextlib.contextmanager
def degistir(modul, **degerler):
    """Modül sabitlerini ölçüm boyunca değiştirir, sonra geri koyar."""
    eski = {k: getattr(modul, k) for k in degerler}
    try:
        for k, v in degerler.items():
            setattr(modul, k, v)
        yield
    finally:
        for k, v in eski.items():
            setattr(modul, k, v)


class Izleyici:
    """Koşu boyunca en küçük ρ ve p (çözücünün her adımda çağırdığı yerden)."""

    def __init__(self, steady):
        self.asil = steady._section_averages
        self.min_rho = self.min_p = np.inf
        self.adim = 0

    def __call__(self, U, grid, gamma):
        w = kabul.prim(U, gamma)
        self.min_rho = min(self.min_rho, float(w[..., 0].min()))
        self.min_p = min(self.min_p, float(w[..., 3].min()))
        self.adim += 1
        return self.asil(U, grid, gamma)


def python_kos(vaka, **ek):
    from hrma.cfd import steady
    from tests.cfd import conftest as ct
    v = ct.EULER_REFERANS_VAKALARI[vaka]
    grid = ct.lule_gridi(v['ni'], v['nj'])
    iz = Izleyici(steady)
    with degistir(steady, _section_averages=iz):
        run = steady.solve_steady_axisym(grid, **dict(v['cozucu'], **ek))
    satir = kabul.python_verdict(run)
    satir.update(kosu_min_rho=iz.min_rho, kosu_min_p=iz.min_p,
                 izlenen_adim=iz.adim)
    return satir


def _ozet(ad, s):
    print(ad, {k: s.get(k) for k in (
        'status', 'reason', 'iterations', 'residual', 'blocking',
        'mass_flow_kg_s', 'shock_column', 'shock_sensor_cells',
        'limiter_frozen_at', 'kosu_min_p', 'runtime_s', 'seconds')
        if k in s}, flush=True)


def olc_sensor(cikti, vakalar):
    from hrma.cfd import euler_core
    sonuc = {'yuk_basta': kabul.yuk(), 'kosular': {}}
    for vaka in vakalar:
        for esik in THRESHOLDS:
            with degistir(euler_core, SHOCK_SENSOR_THRESHOLD=esik,
                          SHOCK_SENSOR_THRESHOLD_LOW=0.5 * esik):
                s = python_kos(vaka)
            _ozet(f'{vaka} θ={esik}', s)
            sonuc['kosular'][f'{vaka}@{esik}'] = s
            sonuc['yuk_sonda'] = kabul.yuk()
            kabul.yaz(cikti, 'sensor_python.json', sonuc)


def _yapi_yukle(site):
    yol = next(pathlib.Path(site).rglob('hrma_cfd_native*.so'), None)
    if yol is None:
        yol = next(pathlib.Path(site).rglob('__init__.py'))
    spec = importlib.util.spec_from_file_location('hrma_cfd_native', yol)
    m = importlib.util.module_from_spec(spec)
    sys.modules['hrma_cfd_native'] = m
    spec.loader.exec_module(m)
    return m


def cpp_kos(vaka, native, tol=None, settle=None, Pb='vaka'):
    from tests.cfd import conftest as ct
    v = ct.EULER_REFERANS_VAKALARI[vaka]
    c = v['cozucu']
    grid = ct.lule_gridi(v['ni'], v['nj'])
    gas = {k: c[k] for k in ('P0', 'T0', 'gamma', 'R')}
    U, r, m, sure = kabul.native_solve(
        grid, gas, c['Pb'] if Pb == 'vaka' else Pb, tol or c['tol_res'],
        settle or max(c['settle_tol'], 1e-10), kabul.RUN_BUDGET_S / 2,
        native=native)
    w = kabul.prim(U, c['gamma'])
    return {'converged': bool(r['converged']), 'reason': r['reason'],
            'residual': float(r['residual']), 'residual_calls': r['calls_total'],
            'mass_flow_kg_s': float(m['mass_flow_out_kg_s']),
            'shock_column': kabul.shock_column(w[..., 3]),
            'min_rho': float(w[..., 0].min()),
            'min_pressure': float(w[..., 3].min()), 'seconds': sure}


def olc_cpp_sensor(cikti, site, etiket, vakalar):
    native = _yapi_yukle(site)
    sonuc = {'yapi': etiket, 'kosular': {}}
    for vaka in vakalar:
        s = cpp_kos(vaka, native)
        _ozet(f'{vaka} {etiket}', s)
        sonuc['kosular'][vaka] = s
    kabul.yaz(cikti, f'sensor_cpp_{etiket}.json', sonuc)


# ---------------------------------------------------------------------------
def conservation_defect(rate, volume, inflow, outflow):
    """|Σ rate·V − (giren − çıkan)| / giren. Yüz akısı tekse yuvarlama düzeyi.

    ``rate`` (ni, nj) dU/dt'nin bir bileşeni; iç yüzler ancak iki hücre AYNI
    akıyı kullanırsa toplamda sadeleşir.
    """
    return abs(float(np.sum(rate * volume)) - (inflow - outflow)) / abs(inflow)


def _alan(vaka):
    """Yakınsamamış, şok sensörü açık bir alan: donmuş referansın kendisi."""
    from tests.cfd import conftest as ct
    v = ct.EULER_REFERANS_VAKALARI[vaka]
    U = np.load(KOK / 'data' / 'cfd_referans' / f'euler_{vaka}.npz')['U']
    return ct.lule_gridi(v['ni'], v['nj']), U, v['cozucu']


def korunum_satiri(vaka, esik=None, native=None, boz=0.0):
    """Bir alanda iki yolun korunum açığı. ``boz``: yüz akısı mutasyonu."""
    from hrma.cfd import euler_core
    grid, U, c = _alan(vaka)
    # Alanı köke göre %1 boz: kalıntı büyür, sınama yuvarlamayla geçilemez.
    dalga = 1.0 + 0.01 * np.sin(7.0 * np.arange(U.shape[0]))[:, None, None]
    U = U * dalga
    kw = {} if esik is None else dict(SHOCK_SENSOR_THRESHOLD=esik,
                                      SHOCK_SENSOR_THRESHOLD_LOW=0.5 * esik)
    with degistir(euler_core, **kw):
        rate, aux = euler_core.residual_axisym(
            U, grid, c['gamma'], c['R'], c['P0'], c['T0'], Pb=c['Pb'],
            boundary_order=2)
    if boz:
        rate = np.array(rate)
        rate[U.shape[0] // 2, :, 0] += boz * np.abs(rate[..., 0]).max()
    out = {'vaka': vaka, 'esik': esik, 'sensor_hucre': int(
        aux.get('shock_sensor_cells', -1)), 'python': {
        'kutle': conservation_defect(rate[..., 0], grid.volume,
                                     aux['mass_flow_in_kg_s'],
                                     aux['mass_flow_out_kg_s']),
        'enerji': conservation_defect(rate[..., 3], grid.volume,
                                      aux['energy_flux_in_W'],
                                      aux['energy_flux_out_W'])}}
    if native is not None:
        s = native.solver.AxisymSolver(
            grid, gamma=c['gamma'], R=c['R'], P0=c['P0'], T0=c['T0'],
            Pb=c['Pb'], boundary_order=2)
        r2, m = s.residual(np.ascontiguousarray(U))
        r2 = np.asarray(r2)
        # Çekirdek enerji akısını yayımlamıyor; giriş/çıkış enerji akıları
        # Python yolundan alınır (iki yolun akıları ≤ 1e-12 aynı, C1 ölçütü B2).
        out['cpp'] = {
            'kutle': conservation_defect(r2[..., 0], grid.volume,
                                         m['mass_flow_in_kg_s'],
                                         m['mass_flow_out_kg_s']),
            'enerji': conservation_defect(r2[..., 3], grid.volume,
                                          aux['energy_flux_in_W'],
                                          aux['energy_flux_out_W'])}
    return out


def olc_korunum(cikti):
    from hrma.cfd_native import load
    native = load('cfd')
    satirlar = []
    for vaka in ('sok_60x12', 'sok_120x24', 'izantropik_120x24'):
        for esik in (None, 0.04, 0.16, 1.0e9):      # 1e9: sensör kapalı
            s = korunum_satiri(vaka, esik, native if esik is None else None)
            print(s, flush=True)
            satirlar.append(s)
    satirlar.append(dict(korunum_satiri('sok_60x12', None, None, boz=1e-6),
                         mutasyon='bir sütunun kütle akısı 1e-6 oranında farklı'))
    print(satirlar[-1], flush=True)
    kabul.yaz(cikti, 'korunum.json', {'satirlar': satirlar})


def olc_dondurma(cikti, yollar):
    from hrma.cfd import steady
    from hrma.cfd_native import load
    vaka = 'izantropik_120x24'
    ad = f"dondurma_{'_'.join(yollar)}.json"
    sonuc = {'vaka': vaka, 'yuk_basta': kabul.yuk(), 'kosular': {}}
    for yol in yollar:
        t0 = time.perf_counter()
        if yol == 'cpp':
            s = cpp_kos(vaka, load('cfd'))
        elif yol == 'dondurmasiz':
            with degistir(steady, PLATEAU_DESCENT_DECADES=np.inf,
                          PLATEAU_PERSIST_WINDOWS=10 ** 6):
                s = python_kos(vaka)
        elif yol == 'ortuk':
            s = python_kos(vaka, time_integrator='line_implicit_j')
        else:
            s = python_kos(vaka)
        s['duvar_saati_s'] = time.perf_counter() - t0
        _ozet(yol, s)
        sonuc['kosular'][yol] = s
        sonuc['yuk_sonda'] = kabul.yuk()
        kabul.yaz(cikti, ad, sonuc)


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('olcum', choices=('sensor', 'cpp-sensor', 'korunum',
                                     'dondurma'))
    a.add_argument('--cikti', required=True)
    a.add_argument('--yapi')
    a.add_argument('--etiket')
    a.add_argument('--vaka', nargs='*')
    a.add_argument('--yol', nargs='*',
                   default=['varsayilan', 'dondurmasiz', 'ortuk', 'cpp'])
    n = a.parse_args(argv)
    vakalar = n.vaka or ['sok_60x12']
    if n.olcum == 'sensor':
        olc_sensor(n.cikti, vakalar)
    elif n.olcum == 'cpp-sensor':
        olc_cpp_sensor(n.cikti, n.yapi, n.etiket, n.vaka or list(kabul.CASES))
    elif n.olcum == 'korunum':
        olc_korunum(n.cikti)
    else:
        olc_dondurma(n.cikti, n.yol)


if __name__ == '__main__':
    main()
