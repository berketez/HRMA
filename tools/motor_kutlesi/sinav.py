"""Ölçüt sınavı (OLCUT.md + OLCUT_EK_1.md): bugünkü model ⟷ ikinci biçim (güç ve tork kipi) ⟷ yalın itki yasası.

Kullanım: python tools/motor_kutlesi/sinav.py OLCUM_13.json OLCUM_VEKIL.json CIKTI.json
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK))
from hrma.analysis import engine_mass_model as emm  # noqa: E402


def ozet(model, gercek):
    ln = np.log(np.asarray(model, float) / np.asarray(gercek, float))
    e = np.expm1(ln)
    return {'n': len(ln), 'medyan_mutlak_hata': float(np.median(np.abs(e))), 'medyan_hata': float(np.median(e)),
            'ln_sd': float(np.std(ln, ddof=1)), 'en_dusuk': float(e.min()), 'en_yuksek': float(e.max())}


def itki_yasasi(rows):
    """ln M = a + n·ln F, bırak-bir-aile."""
    out = []
    for r in rows:
        tr = [q for q in rows if q['family'] != r['family']]
        n, a = np.polyfit([math.log(q['thrust_vacuum_n']) for q in tr], [math.log(q['dry_mass_kg']) for q in tr], 1)
        out.append(math.exp(a + n * math.log(r['thrust_vacuum_n'])))
    return out


def aile_onyukleme(rows, a, b, n=4000, tohum=20261222):
    """Aile düzeyinde yeniden örnekleme: iki modelin medyan mutlak hata farkı (a − b), %90 aralık."""
    rng = np.random.default_rng(tohum)
    aile = sorted({r['family'] for r in rows})
    idx = {f: [i for i, r in enumerate(rows) if r['family'] == f] for f in aile}
    a, b = np.abs(np.asarray(a)), np.abs(np.asarray(b))
    d = []
    for _ in range(n):
        sec = [i for f in rng.choice(aile, len(aile)) for i in idx[f]]
        d.append(np.median(a[sec]) - np.median(b[sec]))
    return [float(x) for x in np.percentile(d, [5, 50, 95])]


def yanit(s):
    """Ölçüm satırını ``estimate_from_results`` girdisine çevirir."""
    return {'detailed_feed_system': {'feed_system_type': 'turbopump', 'turbopump_analysis': {
                k: {'design_power': s['pump_power_kw'][k], 'rotational_speed': s['pump_speed_rpm'][k]} for k in ('oxidizer_pump', 'fuel_pump')}},
            'component_sizing': {'component_masses': s['component_masses']},
            **{k: s[k] for k in ('oxidizer_flow', 'fuel_flow', 'oxidizer_density', 'fuel_density', 'thrust_vacuum')},
            'fuel_type': s['request']['fuel_type']}


def turbopompa(d, bugun, loo):
    out = []
    pumps = {r['assembly']: r for r in emm._pump_rows(None)}
    for ad, birimler in (('F-1', ['F-1']), ('H-1', ['H-1']), ('RS-25', ['SSME HPOTP', 'SSME HPFTP'])):
        if ad not in loo:
            continue
        m = sum(pumps[b]['mass_kg'] for b in birimler)
        out.append({'motor': ad, 'yayimlanan_kg': m, 'bugun_kg': bugun[ad]['component_masses']['turbopump_assembly'], 'yeni_kg': loo[ad]['turbopump_kg'],
                    'yayimlanan_guc_kw': sum(pumps[b]['power_w'] for b in birimler) / 1e3, 'hrma_guc_kw': sum(bugun[ad]['pump_power_kw'].values()),
                    'yayimlanan_tork_nm': sum(pumps[b]['torque_nm'] for b in birimler),
                    'hrma_tork_nm': sum(bugun[ad]['pump_power_kw'][k] * 1e3 / (bugun[ad]['pump_speed_rpm'][k] * math.pi / 30) for k in ('oxidizer_pump', 'fuel_pump'))})
    for o in out:
        o['bugun_hata'], o['yeni_hata'] = o['bugun_kg'] / o['yayimlanan_kg'] - 1, o['yeni_kg'] / o['yayimlanan_kg'] - 1
    return out


def main():
    bugun, vekil = (json.loads(Path(p).read_text(encoding='utf-8')) for p in sys.argv[1:3])
    d = emm.load_records()
    rows = emm._calibration_rows()
    m = [r['dry_mass_kg'] for r in rows]
    eski = [bugun[r['engine']]['component_masses']['total_dry_mass'] for r in rows]
    B, F = ozet(eski, m), ozet(itki_yasasi(rows), m)
    s = {'bugun': B, 'itki_yasasi': F, 'kokler': [], 'kip': {}}
    print('bugün', {k: round(v, 3) for k, v in B.items()}, '\nitki yasası', {k: round(v, 3) for k, v in F.items()})
    for r, e in zip(rows, eski):
        c = bugun[r['engine']]['component_masses']
        s['kokler'].append({'motor': r['engine'], 'yayimlanan_kg': r['dry_mass_kg'], 'hazne': c['combustion_chamber'], 'nozul': c['nozzle_assembly'],
                            'turbopompa': c['turbopump_assembly'], 'hat_vana': c['feed_system'], 'toplam': e, 'hata': e / r['dry_mass_kg'] - 1})
    kutle = {e['id']: e['dry_mass_kg'] for e in d['engines']}
    for kip in emm.TURBOPUMP_BASES:
        L = emm.leave_one_family_out(kip)
        loo = {r['engine']: r for r in L['rows']}
        Y = ozet([loo[r['engine']]['predicted_kg'] for r in rows], m)
        lop, tp, dis = emm.leave_one_pump_out(kip), turbopompa(d, bugun, loo), []
        for ad, v in vekil.items():
            if v.get('http') != 200 or None in v['pump_power_kw'].values():
                dis.append({'motor': ad, 'hata': None, 'neden': v.get('error') or 'pompa gücü yok'})
                continue
            q = emm.estimate_from_results(yanit(v), basis=kip)
            dis.append({'motor': ad, 'yayimlanan_kg': kutle[ad], 'model_kg': q['dry_mass_kg'], 'alt': q['dry_mass_low_kg'], 'ust': q['dry_mass_high_kg'],
                        'turbopompa_kg': q['turbopump']['mass_kg'], 'hata': q['dry_mass_kg'] / kutle[ad] - 1})
        dh = [abs(x['hata']) for x in dis if x['hata'] is not None]
        medtp = [float(np.median([abs(x[k]) for x in tp])) for k in ('bugun_hata', 'yeni_hata')]
        kor = [dict(birim=r['assembly'], yayimlanan_kg=r['mass_kg'], **{k: emm.turbopump_mass(r['power_w'], r['torque_nm'], kip)[k] for k in ('mass_kg', 'low_kg', 'high_kg', 'validity')})
               for r in emm._pump_rows(False)]
        ol = {'K1': Y['medyan_mutlak_hata'] <= 0.5 * B['medyan_mutlak_hata'] and Y['medyan_mutlak_hata'] <= 0.25, 'K2': Y['ln_sd'] < B['ln_sd'],
              'K3': abs(Y['medyan_hata']) <= 0.10, 'K4/K11': lop['inside'] >= 10, 'K5': Y['medyan_mutlak_hata'] <= F['medyan_mutlak_hata'],
              'K6': medtp[1] < medtp[0], 'K9': len(rows) >= 12, 'K10': bool(dh) and float(np.median(dh)) <= 0.35}
        s['kip'][kip] = {'ozet': Y, 'motorlar': L['rows'], 'katsayi': emm.hardware_fit(kip), 'birak_bir_pompa': lop, 'turbopompa_uctan_uca': tp,
                         'turbopompa_medyan_mutlak_hata': {'bugun': medtp[0], 'yeni': medtp[1]}, 'dis_kume': dis,
                         'dis_kume_medyan_mutlak_hata': float(np.median(dh)) if dh else None, 'kor_birimler': kor, 'olcut': ol}
        print(f'\n== {kip}', {k: round(v, 3) for k, v in Y.items()}, '\n  katsayı', emm.hardware_fit(kip))
        for r in L['rows']:
            print(f"  {r['engine']:8s} yay {r['dry_mass_kg']:6.0f} | tp {r['turbopump_kg']:6.0f} + donanım {r['chamber_and_hardware_kg']:6.0f} = {r['predicted_kg']:6.0f} ({r['error']:+.0%}) | çizilen oda {r['drawn_thrust_chamber_kg']:6.0f} | {r['variable']} {r['coefficient']:.4g}")
        print('  turbopompa', [(x['motor'], round(x['bugun_hata'], 2), round(x['yeni_hata'], 2)) for x in tp])
        print('  dış küme', [(x['motor'], None if x['hata'] is None else round(x['hata'], 2)) for x in dis], s['kip'][kip]['dis_kume_medyan_mutlak_hata'])
        print('  ölçüt', ol)
    m_ = np.array(m)
    hata = {'bugun': np.array(eski) / m_ - 1, 'itki_yasasi': np.array(itki_yasasi(rows)) / m_ - 1}
    for kip in emm.TURBOPUMP_BASES:
        L = {r['engine']: r['error'] for r in s['kip'][kip]['motorlar']}
        hata[kip] = np.array([L[r['engine']] for r in rows])
        rms = emm.leave_one_family_out(kip)['log_rms']
        yari = float(emm.student_t.ppf(0.95, emm.leave_one_family_out(kip)['families'] - 1)) * rms
        ic = int(np.sum(np.abs(np.log1p(hata[kip])) <= yari))
        s['kip'][kip]['toplam_araligi'] = {'carpan': math.exp(yari), 'icinde': ic, 'n': len(rows)}
    s['fark_araligi_%90'] = {f'{a} - {b}': aile_onyukleme(rows, hata[a], hata[b]) for a, b in (('torque', 'power'), ('torque', 'itki_yasasi'), ('power', 'itki_yasasi'), ('torque', 'bugun'), ('power', 'bugun'))}
    print('\naralık', {k: s['kip'][k]['toplam_araligi'] for k in s['kip']}, '\nfark', s['fark_araligi_%90'])
    Path(sys.argv[3]).write_text(json.dumps(s, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
