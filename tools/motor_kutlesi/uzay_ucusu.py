"""Uzay denemesi: motor kütlesi değişince apoje kaç km değişir?

Kullanım: python tools/motor_kutlesi/uzay_ucusu.py ISTEK.json MOTOR_YANITI.json CIKTI.json
Çalkantı bloğu çıkarılır (uzay denemesi raporundaki 119,9 km de çalkantısız referans koşudur). Aynı 6-DOF isteği yalnız kuru kütle ve kütle yerleşimindeki ``engine_dry`` kalemi değiştirilerek yeniden koşulur.
"""
import contextlib
import copy
import io
import json
import os
import sys
from pathlib import Path

os.environ['BROWSER'] = 'echo'
KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK))
CIKTI = Path(sys.argv[3]).resolve()
os.environ.setdefault('HRMA_PROJECTS_DIR', str(CIKTI.parent / 'projeler'))
from hrma.analysis import engine_mass_model as emm  # noqa: E402
from hrma.app import app  # noqa: E402


def uc(istemci, istek, motor_kg, govdeye=False):
    """``govdeye``: fark kütle merkezini kaydırmasın diye gövdeye yayılır (kanatçık kuralı kuyruk ağırlığında kapanmıyor)."""
    b = copy.deepcopy(istek)
    b.pop('calkanti', None)
    kalem = next(k for k in b['mass_layout']['inert'] if k['key'] == 'engine_dry')
    fark = motor_kg - kalem['mass_kg']
    if not govdeye:
        kalem['mass_kg'] = motor_kg
        b['mass_layout']['dry_total_kg'] += fark
    b['dry_mass'] += fark
    with contextlib.redirect_stdout(io.StringIO()):
        r = istemci.post('/api/six-dof-analysis', json=b, headers={'X-Requested-With': 'test'})
    d = r.get_json() or {}
    o = d.get('summary') or {}
    return {'motor_kg': motor_kg, 'kuru_kutle_kg': b['dry_mass'], 'http': r.status_code, 'apoje_km': None if o.get('apogee') is None else o['apogee'] / 1e3,
            'en_yuksek_mach': o.get('max_mach'), 'bitis': o.get('end_reason'), 'hata': None if r.status_code == 200 else str(d)[:300]}


def main():
    istek = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    motor = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
    motor = motor.get('results', motor)
    bugun = next(k for k in istek['mass_layout']['inert'] if k['key'] == 'engine_dry')['mass_kg']
    cm = motor['component_sizing']['component_masses']
    tp = emm.estimate_from_results(motor)['turbopump']
    kalan = bugun - cm['turbopump_assembly']
    durum = {'bugun': bugun, 'sp8107': kalan + tp['mass_kg'], 'sp8107_alt_uc': kalan + tp['low_kg'], 'sp8107_ust_uc': kalan + tp['high_kg'],
             'yayimlanan_S5.92_kutlesi': emm.load_records()['small_engine_check']['dry_mass_kg']}
    s = {'turbopompa': tp, 'bugun_kalemler': cm, 'ucus': {}}
    istemci = app.test_client()
    for ad, m in durum.items():
        u = uc(istemci, istek, m)
        if u['apoje_km'] is None:
            u = dict(uc(istemci, istek, m, govdeye=True), motorda_iken=u['hata'], not_='fark gövdeye yayıldı')
        s['ucus'][ad] = u
        print(f"{ad:26s} motor {m:6.2f} kg  apoje {u['apoje_km']} km  Mach {u['en_yuksek_mach']}  {u['hata'] or u.get('not_', '')}", flush=True)
        CIKTI.write_text(json.dumps(s, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
