"""Açılıştaki üç motorun kaydını ürünün kendisinden üretir.

Girdi: ``veri/govde_<tür>.json`` — örnek proje eski sayfada açılıp Hesapla'ya
basılınca GÖNDERİLEN istek gövdesi (tarayıcıdan yakalandı). Çıktı:
``hrma/static/ui/veri/ornek_cad.json``. Her motor hesap ucundan ve
``build_plan``'dan geçer; dosyada elle yazılmış ölçü yoktur. Neden hazır
durur: hibrit hesabı ~25 s sürer, açılış ekranı onu bekleyemez.

Çalıştırma: ``python -m tests.ui.ornek_cad_uret``
"""
import json
import pathlib

BURASI = pathlib.Path(__file__).resolve().parent
CIKTI = BURASI.parents[1] / 'hrma/static/ui/veri/ornek_cad.json'
MOTORLAR = {
    'sivi': ('liquid', '/calculate_liquid', 'Example Liquid LOX-RP1 25kN'),
    'hibrit': ('hybrid', '/calculate', 'Example Hybrid N2O-HTPB 3kN'),
    'kati': ('solid', '/calculate_solid', 'Example Solid KNDX BATES 75mm'),
}


def _al(o, yol):
    for k in yol.split('.'):
        o = o[int(k)] if isinstance(o, list) else o[k]
    return o


def _yuvarla(v):
    if isinstance(v, float):
        return round(v, 4)
    if isinstance(v, list):
        return [_yuvarla(x) for x in v]
    if isinstance(v, dict):
        return {k: _yuvarla(x) for k, x in v.items()}
    return v


def _cikis(tur, y, plan):
    """Çıkış durumu: hepsi yanıtın kendi alanları."""
    n = _al(y, 'nozzle_design.performance')
    c = {'me': n['exit_mach'], 'pe': n['exit_pressure'],
         've': n['exit_velocity'], 'te': n.get('exit_temperature_k') or 0}
    if tur == 'sivi':
        c.update(gamma=_al(y, 'combustion_analysis.stability_analysis'
                              '.acoustic_modes.inputs.gamma'),
                 tc=y['chamber_temperature'], de=y['exit_diameter_mm'],
                 teta=_al(y, 'nozzle_angles.exit_angle_deg'))
    elif tur == 'hibrit':
        c.update(gamma=_al(y, 'combustion_analysis.performance.chamber_gamma'),
                 tc=_al(y, 'acoustic_modes.inputs.chamber_temperature'),
                 de=_al(y, 'motor_geometry.exit_diameter') * 1000,
                 teta=_al(y, 'motor_geometry.nozzle_angles'
                             '.divergent_half_angle_deg'))
    else:
        lule = next(p for p in plan['parts'] if p['name'] == 'nozzle_housing')
        c.update(gamma=_al(y, 'acoustic_modes.inputs.gamma'),
                 tc=_al(y, 'acoustic_modes.inputs.chamber_temperature'),
                 de=_al(lule, 'dims.exit_diameter_mm.value'),
                 teta=_al(y, 'motor_geometry.nozzle_angles'
                             '.divergent_half_angle_deg'))
    return {k: float(v) for k, v in c.items()}


def kayit(tur, istemci):
    from hrma.export.motor_assembly import build_plan
    motor, uc, ad = MOTORLAR[tur]
    govde = (BURASI / 'veri' / f'govde_{motor}.json').read_text()
    r = istemci.post(uc, data=govde, content_type='application/json')
    assert r.status_code == 200, (uc, r.status_code, r.get_data()[:300])
    y = r.get_json()
    y = y.get('motor', y) if motor == 'hybrid' else y
    plan = build_plan(y, motor)
    assert plan['status'] == 'ok', plan['status']
    o = {'ad': ad, 'imza': plan['plan_signature'],
         'cikis': _cikis(tur, y, plan), 'gaz': None,
         'parcalar': [_yuvarla({k: p[k] for k in ('name', 'role', 'geometry',
                                                  'material') if p.get(k)})
                      for p in plan['parts']
                      if p['geometry']['kind'].startswith('revolve')]}
    if tur == 'sivi':
        c = y['cooling_system']
        lc, ly, li = (y['chamber_length_mm'], c['convergent_length'],
                      c['divergent_length'])
        o['gaz'] = [_yuvarla([
            lc + s['x_fraction_of_section'] * ly
            if s['section'] == 'convergent'
            else lc + ly + s['x_fraction_of_section'] * li,
            s['static_temperature_K']]) for s in c['nozzle_station_profile']]
    return o


def main():
    from hrma.app import app
    istemci = app.test_client()
    o = {tur: kayit(tur, istemci) for tur in MOTORLAR}
    CIKTI.write_text(json.dumps(o, ensure_ascii=False,
                                separators=(',', ':')) + '\n')
    print(CIKTI, CIKTI.stat().st_size, 'bayt',
          {k: v['imza'] for k, v in o.items()})


if __name__ == '__main__':
    main()
