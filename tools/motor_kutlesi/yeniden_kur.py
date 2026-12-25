"""Motor kütlesi kalibrasyonunu TEK komutla bugünkü ağaçta yeniden kurar ve sınar.

Kullanım (depo kökünden):
    python tools/motor_kutlesi/yeniden_kur.py CIKTI_DIZINI [--isci 3] [--yazma]

1. Yayımlanmış motorların her biri ve S5.92 (19,6 kN) ``/calculate_liquid``e yayımlanan
   girdileriyle verilir; çizilen oda + nozul, pompa gücü ve CAD'in tarttığı baş taraf okunur.
   Soğutma devresi yayım kapısı bir motorun kütlesini geri çekerse yalnız bu ölçümde açılır
   (``cooling_gate_open`` satırda yazar); ürün o motorda kütle göstermez.
2. ``hrma/data/engine_mass_records.json`` içinde ``calibration`` ve
   ``small_engine_check.measured`` yeniden yazılır (``--yazma``: yazmadan sınar).
3. Katsayı, geçişin uçları ve bırak-bir-aile hatası basılır. Ölçüt (Y7, 25 Ara 2026):
   ortanca <= %14,7 ve HM-7 +/- %20. Tutmazsa çıkış kodu 1. S5.92 hiçbir uyuma girmez;
   hatası ayrıca basılır.

Süre: 3 işçiyle 3,5 dakika (yüklü makinede 10).
"""
import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ['BROWSER'] = 'echo'
KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK))
KAYIT = KOK / 'hrma/data/engine_mass_records.json'
ORTANCA_SINIR, HM7_SINIR = 0.147, 0.20
KUCUK = 'S5.92'
#: S5.92'nin genişleme oranı basılmamıştır; yayımlanan 327 s vakum özgül itkisini veren değer (327,2 s).
KUCUK_GENISLEME = 88.0
#: Sınav motoru: çevrimi bu sürümde kapanır, uyuma alınmaz.
DIS_SINAV = ('RL10A-3',)


def govdeler(d):
    out = {}
    for m in d['engines']:
        g = {'fuel_type': m['fuel'], 'oxidizer_type': m['oxidizer'], 'engine_cycle': m['cycle'], 'thrust': m['thrust_n'],
             'chamber_pressure': m['chamber_pressure_pa'] / 1e5, 'mixture_ratio': m['mixture_ratio'],
             'nozzle_expansion_ratio': m['expansion_ratio'], 'design_ambient_mode': m['design_ambient']}
        if m.get('preburner'):
            g['preburner_type'] = m['preburner']
        out[m['id']] = g
    k = d['small_engine_check']
    out[KUCUK] = {'fuel_type': k['fuel'], 'oxidizer_type': k['oxidizer'], 'engine_cycle': k['cycle'],
                  'thrust': k['thrust_vacuum_n'], 'chamber_pressure': k['chamber_pressure_pa'] / 1e5,
                  'mixture_ratio': k['mixture_ratio'], 'nozzle_expansion_ratio': KUCUK_GENISLEME,
                  'design_ambient_mode': 'vacuum'}
    return out


def olc(govde):
    """Tek motorun ölçümü: kalemlerin girdisi ve baş taraf [kg]."""
    from hrma.app import app
    from hrma.engines.liquid_rocket_engine import LiquidRocketEngine as Motor
    from hrma.export.assembly_weights import drawn_head_end_mass
    kapi, bildir, son = Motor._cooling_circuit_publication_gate, Motor.declare_drawn_head_end_mass, {}

    def sar(self, results):
        m = drawn_head_end_mass(results)
        son.update(bas=m, oda=self.chamber_count)
        return bildir(self, results)
    Motor.declare_drawn_head_end_mass = sar
    try:
        for acik in (False, True):
            son.clear()
            Motor._cooling_circuit_publication_gate = (lambda self, results: None) if acik else kapi
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                r = app.test_client().post('/calculate_liquid', json=govde, headers={'X-Requested-With': 'test'})
            y = r.get_json(silent=True) or {}
            cs = y.get('component_sizing') or {}
            et, cm = cs.get('engine_total') or {}, cs.get('component_masses') or {}
            if r.status_code != 200 or cm.get('total_dry_mass') is not None:
                break
    finally:
        Motor._cooling_circuit_publication_gate, Motor.declare_drawn_head_end_mass = kapi, bildir
    if r.status_code != 200 or cm.get('total_dry_mass') is None:
        return {'http': r.status_code, 'error': y.get('error') or 'no engine mass published'}
    kalem = dict(cm, **{k: v for k, v in (et.get('items_kg') or {}).items() if v is not None})
    tp = (y.get('detailed_feed_system') or {}).get('turbopump_analysis') or {}
    bas = son.get('bas') or {}
    return {'http': 200, 'cooling_gate_open': acik, 'isp_vacuum': y['isp_vacuum'],
            'items_kg': {k: kalem.get(k) for k in ('combustion_chamber', 'nozzle_assembly', 'turbopump_assembly',
                                                   'feed_system', 'gimbal_assembly')},
            'pumps': {k: [tp[k]['design_power'], tp[k]['rotational_speed']] for k in ('oxidizer_pump', 'fuel_pump')},
            'volume_flow_m3_s': y['oxidizer_flow'] / y['oxidizer_density'] + y['fuel_flow'] / y['fuel_density'],
            'mass_flow_kg_s': y['total_mass_flow'], 'thrust_vacuum_n': y['thrust_vacuum'],
            'head_end_kg': bas['mass_kg'] * son['oda'] if bas.get('status') == 'drawn' else None,
            'head_end_missing': [q['id'] for q in bas.get('missing') or ()], 'head_end_reason': bas.get('reason'),
            'published_total_kg': cm['total_dry_mass']}


def satir(m, s):
    o, f = s['pumps']['oxidizer_pump'], s['pumps']['fuel_pump']
    r = {'engine': m['id'], 'family': m['family'], 'fuel': m['fuel'], 'dry_mass_kg': m['dry_mass_kg'],
         'drawn_thrust_chamber_kg': round(s['items_kg']['combustion_chamber'] + s['items_kg']['nozzle_assembly'], 4),
         'head_end_kg': None if s['head_end_kg'] is None else round(s['head_end_kg'], 4),
         'oxidizer_pump_w': round(o[0] * 1e3, 1), 'fuel_pump_w': round(f[0] * 1e3, 1),
         'oxidizer_pump_rpm': round(o[1], 2), 'fuel_pump_rpm': round(f[1], 2),
         'volume_flow_m3_s': round(s['volume_flow_m3_s'], 8), 'mass_flow_kg_s': round(s['mass_flow_kg_s'], 5),
         'thrust_vacuum_n': round(s['thrust_vacuum_n'], 1)}
    return dict(r, cooling_gate_open=True) if s['cooling_gate_open'] else r


def yaz(d, S):
    """Ölçümden kaydı kurar. Uyumun motor listesi değişmez; yeni kapanan motor adıyla söylenir."""
    uyumda = [r['engine'] for r in d['calibration']['rows']]
    eksik = [a for a in uyumda if S[a]['http'] != 200 or S[a].get('items_kg') is None]
    if eksik:
        sys.exit(f'HATA: uyumun motorları ölçülemedi: {eksik}; kayıt yazılmadı')
    motor = {m['id']: m for m in d['engines']}
    d['calibration']['rows'] = [satir(motor[a], S[a]) for a in uyumda]
    d['calibration']['basis'] = (
        'HRMA 3.1.0 POST /calculate_liquid with the published thrust, chamber pressure, area ratio, mixture ratio and cycle: drawn '
        'chamber + nozzle mass, pump shaft powers and the head end weighed in the full CAD assembly '
        '(tools/motor_kutlesi/yeniden_kur.py)')
    d['calibration']['skipped'] = atlanan = []
    for a, m in motor.items():
        if a in uyumda:
            continue
        if S[a]['http'] != 200:
            atlanan.append({'engine': a, 'reason': f"HRMA 3.1.0 refused the request: {S[a]['error']}"})
        else:
            atlanan.append({'engine': a, 'reason': 'not in the fit: outside exam; HRMA 3.1.0 closes this cycle'
                            if a in DIS_SINAV else 'not in the fit: HRMA 3.1.0 now closes this cycle, not reviewed yet',
                            'published_kg': m['dry_mass_kg'], 'predicted_kg': None, 'measured': satir(m, S[a])})
    k = S[KUCUK]
    if k['http'] != 200 or k['head_end_kg'] is None:
        sys.exit(f'HATA: {KUCUK} ölçülemedi: {k}; kayıt yazılmadı')
    d['small_engine_check']['measured'] = {
        'items_kg': round(sum(k['items_kg'].values()), 4), 'head_end_kg': round(k['head_end_kg'], 4),
        'expansion_ratio_used': KUCUK_GENISLEME, 'isp_vacuum_s': round(k['isp_vacuum'], 2),
        'basis': 'HRMA 3.1.0 POST /calculate_liquid with the published inputs; the area ratio is the one that gives the published '
                 'vacuum specific impulse (tools/motor_kutlesi/yeniden_kur.py). Not in any fit: only the lower end of the blend '
                 'is read from it'}
    return d


def sinav(d):
    """Kaydı modele verip ölçütleri basar; (tutuyor mu, kayıt)."""
    from hrma.analysis import engine_mass_model as emm
    emm.RECORDS_PATH = yol = Path(d['_gecici'])
    for ad in dir(emm):
        if hasattr(getattr(emm, ad), 'cache_clear'):
            getattr(emm, ad).cache_clear()
    kayit = json.loads(yol.read_text(encoding='utf-8'))
    f, loo, ar = emm.item_factor_fit(), emm.leave_one_family_out_items(), emm.item_total_range()
    for q in kayit['calibration']['skipped']:
        if q.get('measured'):
            r = q['measured']
            q['predicted_kg'] = round(emm.calibrated_total(emm._row_items_kg(r), r['thrust_vacuum_n'], r['head_end_kg'] or 0.0)[
                'dry_mass_kg'], 1)
    k = kayit['small_engine_check']
    km = emm.calibrated_total(k['measured']['items_kg'], k['thrust_vacuum_n'], k['measured']['head_end_kg'])['dry_mass_kg']
    hm = next(r for r in emm._calibration_rows() if r['engine'] == 'HM-7')
    hm_m = emm.calibrated_total(emm._row_items_kg(hm), hm['thrust_vacuum_n'], hm['head_end_kg'])['dry_mass_kg']
    print(f"katsayı c = {f['factor']:.4f}; geçiş {f['blend_from_n'] / 1e3:.1f} -> {f['blend_to_n'] / 1e3:.1f} kN; "
          f"{f['engines']} motor, {f['families']} aile")
    print('motor      yayımlanan  kalemler  baş taraf  aile dışarıda     hata')
    bas = {r['engine']: r.get('head_end_kg') for r in emm._calibration_rows()}
    for r in loo['rows']:
        print(f"{r['engine']:10s} {r['dry_mass_kg']:9.0f} {r['items_kg']:9.0f} "
              f"{'-' if bas[r['engine']] is None else format(bas[r['engine']], '.0f'):>10s} {r['predicted_kg']:14.0f} "
              f"{100 * r['error']:+7.1f}%")
    print(f"ortanca |hata| {100 * loo['median_abs_error']:.1f}% (sınır {100 * ORTANCA_SINIR:.1f}); yanlılık "
          f"{100 * loo['median_error']:+.1f}%; aralıkta {ar['inside']}/{ar['count']}")
    print(f"HM-7 {hm_m:.1f} kg <-> {hm['dry_mass_kg']} ({100 * (hm_m / hm['dry_mass_kg'] - 1):+.1f}%)")
    print(f"S5.92 {km:.1f} kg <-> {k['dry_mass_kg']} ({100 * (km / k['dry_mass_kg'] - 1):+.1f}%), uyumda değil")
    for q in kayit['calibration']['skipped']:
        if q.get('measured'):
            print(f"{q['engine']} {q['predicted_kg']} kg <-> {q['published_kg']} "
                  f"({100 * (q['predicted_kg'] / q['published_kg'] - 1):+.1f}%), uyumda değil")
    return (loo['median_abs_error'] <= ORTANCA_SINIR and abs(hm_m / hm['dry_mass_kg'] - 1) <= HM7_SINIR), kayit


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('dizin', type=Path)
    p.add_argument('--isci', type=int, default=3)
    p.add_argument('--yazma', action='store_true', help='kaydı değiştirmeden sına')
    p.add_argument('--parca', help=argparse.SUPPRESS)
    a = p.parse_args()
    dizin = a.dizin.expanduser().resolve()
    dizin.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('HRMA_PROJECTS_DIR', str(dizin / 'projeler'))
    Path(os.environ['HRMA_PROJECTS_DIR']).mkdir(parents=True, exist_ok=True)
    d = json.loads(KAYIT.read_text(encoding='utf-8'))
    G = govdeler(d)
    if a.parca:
        i, n = map(int, a.parca.split('/'))
        S = {}
        for ad in list(G)[i::n]:
            t = time.time()
            S[ad] = olc(G[ad])
            print(ad, S[ad]['http'], f'{time.time() - t:.0f} s', flush=True)
        (dizin / f'parca_{i}.json').write_text(json.dumps(S, indent=1), encoding='utf-8')
        return 0
    isler = [subprocess.Popen([sys.executable, __file__, str(dizin), '--parca', f'{i}/{a.isci}']) for i in range(a.isci)]
    if any([q.wait() for q in isler]):
        sys.exit('HATA: bir ölçüm süreci düştü; kayıt yazılmadı')
    S = {}
    for i in range(a.isci):
        S.update(json.loads((dizin / f'parca_{i}.json').read_text(encoding='utf-8')))
    (dizin / 'olcum.json').write_text(json.dumps(S, ensure_ascii=False, indent=1), encoding='utf-8')
    d, gecici = yaz(d, S), dizin / 'engine_mass_records.json'
    gecici.write_text(json.dumps(d, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    tuttu, kayit = sinav({'_gecici': gecici})
    gecici.write_text(json.dumps(kayit, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    if not a.yazma:
        KAYIT.write_text(gecici.read_text(encoding='utf-8'), encoding='utf-8')
        print('yazıldı:', KAYIT)
    print('ÖLÇÜT TUTTU' if tuttu else 'ÖLÇÜT TUTMADI')
    return 0 if tuttu else 1


if __name__ == '__main__':
    sys.exit(main())
