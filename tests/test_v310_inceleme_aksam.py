"""Yayın öncesi inceleme, 24 Ara 2026 akşamı: motor arama ve CEA kıyası.

- Motor arama katı adayları kayıpsız hesaplıyordu: formda 125,3 s olan örnek motor
  aramada 140,0 s görünürdü.
- Arama, arka kapağı hiçbir düzenle tutturulamayan katı motoru "bütün kısıtlardan
  geçti" diye öneriyordu.
- CEA kıyası, elle verilen genişleme oranını (7,40) CEA'nın en uygun oranıyla
  (5,67) "aynı" sayıyordu.
"""
import json
import re
from pathlib import Path

import pytest

from hrma.design_space import candidates, config, constraints

KOK = Path(__file__).resolve().parents[1]


def test_arama_formun_kayiplariyla_hesaplar():
    form = (KOK / 'hrma/templates/solid.html').read_text('utf-8')
    for ad, deger in config.SOLID_FORM_EFFICIENCIES.items():
        m = re.search(r'id="%s"[^>]*\bvalue="([\d.]+)"' % ad, form)
        assert m and float(m.group(1)) == deger, ad


def test_kati_aday_istegi_kayiplari_tasir():
    kaynak = (KOK / 'hrma/design_space/candidates.py').read_text('utf-8')
    govde = kaynak.split('def _solid_request', 1)[1].split('\ndef ', 1)[0]
    assert '**C.SOLID_FORM_EFFICIENCIES' in govde
    assert candidates.C is config


def _birlesim(blok, screening=False):
    class Istek:
        safety_factor = 2.0
        ambient_pressure_bar = 1.01325
    r = {'structural_analysis': {} if blok is None else
         {'aft_closure_joint': blok}}
    return {k['name']: k for k in constraints._solid(r, Istek(), screening)}.get(
        'structure.aft_joint')


def test_arka_kapagi_tutturulamayan_kati_onerilmez():
    k = _birlesim({'status': 'not_evaluated', 'reason': 'no bolt pattern'})
    assert k['status'] == constraints.FAIL and 'no bolt pattern' in k['reason']
    assert _birlesim({'status': 'sized', 'designation': '12 x M8'})[
        'status'] == constraints.PASS
    # Eleme koşusunda birleşim boyutlanmaz: hüküm yok, sessiz geçiş de yok
    assert _birlesim({'status': 'not_evaluated'}, screening=True) is None
    assert _birlesim(None)['status'] == constraints.NOT_EVALUATED


@pytest.fixture(scope='module')
def kati():
    from hrma.app import app
    g = json.loads((KOK / 'examples').joinpath(
        'Example Solid KNDX BATES 75mm.hrma').read_text('utf-8'))
    alan = {k: v for k, v in g['inputs']['fields'].items() if v not in ('', None)}
    ist = app.test_client()

    def kos(**ek):
        y = ist.post('/calculate_solid', json=dict(alan, **ek))
        assert y.status_code == 200, y.get_data(as_text=True)[:300]
        return y.get_json()
    return kos


def test_elle_verilen_genisleme_orani_ayni_sayilmaz(kati):
    s = {r['quantity']: r for r in kati(fixed_expansion_ratio=9.5)[
        'cea_comparison']['rows']}
    eps = s['expansion_ratio_optimum']
    assert eps['hrma'] == pytest.approx(9.5) and abs(eps['delta_pct']) > 5
    assert eps['relation'] == 'given_vs_optimum'
    assert s['chamber_temperature']['relation'] == 'identical_source'


def test_en_uygun_oranla_calisan_motor_ayni_kalir(kati):
    s = {r['quantity']: r for r in kati()['cea_comparison']['rows']}
    assert s['expansion_ratio_optimum']['relation'] == 'identical_source'
    assert s['expansion_ratio_optimum']['delta_pct'] == pytest.approx(0, abs=1e-6)



def test_pdf_ekranin_topladigi_uyarilari_okur():
    """PDF ve sıvı ekranı aynı uyarı adreslerini okur; geçen denetim sayılmaz."""
    from hrma.export.pdf_generator import PDFReportGenerator as P
    js = (KOK / 'hrma/static/ui/js/sivi_veri.js').read_text('utf-8')
    derin = re.search(r'const DERIN = \[(.*?)\];', js, re.S).group(1)
    assert re.findall(r"'([^']+)'", derin) == list(P.WARNING_DEEP_PATHS)
    kayit = {'code': 'warn.a', 'params': {'x': 1}, 'severity': 'warning'}
    y = {'warnings': [kayit], 'design_warnings': [dict(kayit)],
         'injection_system': {'injector_design_detail': {'warnings': [
             {'code': 'warn.b', 'params': {}}]}},
         'detailed_feed_system': {'valve_feedline': {'fuel_line': {'validity': [
             {'status': 'ok', 'message': 'fine'},
             {'status': 'not_evaluated', 'message': 'water hammer'}]}}},
         'thermal_protection': {'station_march': {
             'warnings': ['PROMOTED', 'KALAN'],
             'promoted_warnings': [{'text': 'PROMOTED'}]}}}
    kod = [r[2] for r in P._collect_solver_warnings(y, y)]
    assert sorted(kod) == ['KALAN', 'warn.a', 'warn.b', 'water hammer']


def test_irtifa_grafigi_motorun_kendi_nozulunu_cizer():
    """Sabit nozulda vakuma yaklaşan özgül itki vakum değerini aşamaz."""
    from hrma.export import report_charts as R
    r = {'isp_vacuum': 141.5, 'isp_sea_level': 125.3, 'altitude_performance': [
        {'altitude': h, 'specific_impulse': i, 'pressure': p} for h, i, p in (
            (0, 127.3, 1.01325), (10000, 144.0, .265), (100000, 181.0, 3e-7))]}
    motor, baska = R._solid_isp(r, 'tr')[0]['data']
    assert motor['y'][0] == pytest.approx(125.3)
    assert motor['y'][-1] == pytest.approx(141.5) and max(motor['y']) <= 141.5
    assert 'Başka nozul' in baska['name'] and baska['y'][-1] == 181.0
    # Nozul deniz seviyesinde ayrılıyorsa doğrusal kestirim yoktur
    tek = R._solid_isp(dict(r, nozzle_flow_separation={'separated': True}), 'tr')
    assert len(tek[0]['data']) == 1


def test_belirsizlik_ekrani_yanma_hizini_oynatir():
    """Rejim tablolu barutta (KNDX) a ve n saçılımı hesaba girer.

    Motorun Monte Carlo'su bu kanala Ekim'de bağlanmıştı, Belirsizlik ekranı
    bağlanmamıştı: tepe basınç bandı üçte bir çıkıyordu (24 Ara 2026).
    """
    import json
    from hrma.analysis import uq_adapters as U
    govde = json.loads((KOK / 'hrma/olcum/govdeler.json').read_text('utf-8'))[
        'solid']
    f = U.make_solid_factory(dict(govde))
    p0 = f({})['max_pressure']
    artan = f({'burn_rate_a': 1.03})['max_pressure'] / p0
    assert 1.03 ** 2.5 < artan < 1.03 ** 4.0        # p ~ a^(1/(1-n)), n = 0,69
    assert f({'burn_rate_n_delta': 0.01})['max_pressure'] > 1.02 * p0
    assert f({'burn_rate_a': 1.0})['max_pressure'] == p0


def test_rapor_ayni_uyariyi_iki_kez_basmaz():
    """Katıda ``warnings`` ve ``design_warnings`` aynı kayıtlardır."""
    from hrma.export.pdf_generator import PDFReportGenerator as P
    w = [{'code': 'warn.solid.rigid_throat_assumption', 'params': {},
          'severity': 'warning'}]
    ad = next(k for k in dir(P) if 'declaration' in k and callable(getattr(P, k))
              and 'line' in k)
    satir = getattr(P, ad)({'warnings': w, 'design_warnings': [dict(w[0])]})
    assert len(satir) == 1, satir
