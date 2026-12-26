"""result_validity: dört durum, tek okuyucu, tek kapı.

Ölçüt: docs/scofield/raw/OH/V310/gecerlilik/OLCUT.md, bölüm G. Canlı
koşular katı motorun kendisiyledir (hızlı); üç motorun ve uçların canlı
tablosu kanıt dizinindedir.
"""

import copy
import contextlib
import io
import json
import pathlib

import pytest

from hrma.engines import hybrid_rocket_engine as hybrid_mod
from hrma.engines import liquid_rocket_engine as liquid_mod
from hrma.engines import solid_rocket_engine as solid_mod
from hrma.utils import result_validity as rv

ROOT = pathlib.Path(__file__).resolve().parents[1]
ENGINES = {'hybrid': hybrid_mod, 'liquid': liquid_mod, 'solid': solid_mod}

#: tests/test_faz4_motor_kapilari.py KATI_TABAN_YAKINSAMA ile aynı motor;
#: n = 0,88 yedek çözücü kapalıyken 2. kademe yakınsamama üretir.
SOLID_BASE = dict(grain_type='bates', propellant_type='apcp',
                  chamber_diameter=100, grain_length=500,
                  chamber_pressure=40, burn_rate_a=0.005)


def _solid(**changes):
    with contextlib.redirect_stdout(io.StringIO()):
        with contextlib.redirect_stderr(io.StringIO()):
            return solid_mod.SolidRocketEngine(
                **dict(SOLID_BASE, **changes)).calculate_performance()


@pytest.fixture(scope='module')
def solid_ok():
    return _solid(core_diameter=76, burn_rate_n=0.35)


@pytest.fixture(scope='module')
def solid_second_tier():
    """Yanma normal bitti, bazı adımlar toleransı tutmadı (kart H1-c)."""
    patch = pytest.MonkeyPatch()
    engine = solid_mod.SolidRocketEngine
    patch.setattr(engine, '_check_port_throat', lambda self: None)
    patch.setattr(engine, '_equilibrium_pressure_fallback',
                  lambda self, *a, **k: None)
    try:
        # 3.1.0 (Z1 K4): a = 0,005 hızı 100 mm/s tavanına dayıyordu ve artık
        # reddediliyor; aynı 2. kademe hâli a = 0,0015, n = 0,80 ile üretilir.
        yield _solid(core_diameter=30, burn_rate_n=0.80, burn_rate_a=0.0015)
    finally:
        patch.undo()


@pytest.fixture(scope='module')
def solid_no_solution():
    patch = pytest.MonkeyPatch()
    patch.setattr(solid_mod.SolidRocketEngine, '_check_port_throat',
                  lambda self: None)
    try:
        yield _solid(core_diameter=30, burn_rate_n=1.0)
    finally:
        patch.undo()


def _motor(status='CALCULATED', **extra):
    return dict({'design_summary': {'status': status}}, **extra)


def _warned(code):
    return _motor(design_warnings=[{'code': code, 'severity': 'warning'}])


# ------------------------------------------------------------------- sözlük
@pytest.mark.parametrize('name', sorted(ENGINES))
def test_motor_durum_sozlugunun_her_degeri_sinifli(name):
    module = ENGINES[name]
    values = [v for k, v in vars(module).items()
              if k.startswith('DESIGN_STATUS_') and isinstance(v, str)]
    assert len(values) == len(module.DESIGN_STATUS_SEVERITY) == 6
    for value in values:
        assert rv.normalise_word(value) in rv.VOCABULARY, value


def test_motor_durumlarinin_karsiligi():
    assert {w: rv.classify_word(w) for w in solid_mod.DESIGN_STATUS_SEVERITY} == {
        'OPTIMIZED': 'ok', 'CALCULATED': 'ok',
        'ESTIMATED_WITH_DEFAULTS': 'ok', 'TARGET_NOT_MET': 'ok',
        'UNVALIDATED_ESTIMATE': 'rejected', 'NOT_CONVERGED': 'not_converged'}


def test_sozlukte_bir_kelime_iki_durumda_degil():
    words = [w for group in rv._WORDS.values() for w in group.split()]
    assert len(words) == len(set(words))
    assert all(rv.normalise_word(w) == w for w in words)


@pytest.mark.parametrize('value', [
    'yeni_durum', '', '   ', 'x' * 500, None, True, 1, ['ok'], {'a': 1}])
def test_taninmayan_deger_iyimser_okunmaz(value):
    assert rv.classify_word(value) == 'not_evaluated'
    record = rv.assess({'design_summary': {'status': value}})
    assert record['status'] == 'not_evaluated'
    assert record['unrecognised'][0]['path'] == 'design_summary.status'
    json.dumps(record)


# ----------------------------------------------------------- canlı katı motor
def test_yakinsayan_kati_ok(solid_ok):
    record = rv.assess(solid_ok)
    assert record['status'] == 'ok', record
    assert record['unrecognised'] == []


def test_ikinci_kademe_yakinsamayan_kati_yakalanir(solid_second_tier):
    # Kartın tarif ettiği durum: üst düzeyde hiçbir işaret yok.
    assert 'error' not in solid_second_tier
    assert 'status' not in solid_second_tier
    assert rv.assess(solid_second_tier)['status'] == 'not_converged'


def test_cozumsuz_kati_yakinsamadi_okunur(solid_no_solution):
    # ``error`` ret, ``NOT_CONVERGED`` yakınsamama kanıtı: özgül olan kazanır.
    record = rv.assess(solid_no_solution)
    assert record['status'] == 'not_converged'


# ------------------------------------------------------------- bozuk vakalar
BAD = {
    'hibrit_tane_boyu': (_warned('warn.hybrid.grain_length_not_converged'),
                         'not_converged'),
    'hibrit_gerileme': (_warned('warn.hybrid.regression_not_converged'),
                        'not_converged'),
    'hibrit_cidar': ({'motor': _warned(
        'warn.hybrid.wall_sizing_not_converged')}, 'not_converged'),
    'sozlukte_olmayan_yakinsamama': (_warned('warn.yeni.x_not_converged'),
                                     'not_converged'),
    'kati_guvenlik_siniri': (_warned('warn.solid.safety_limit_termination'),
                             'not_converged'),
    'dogrulanmamis_kestirim': (_motor('UNVALIDATED_ESTIMATE'), 'rejected'),
    'kati_hedef_tutmadi': (_motor(
        'CALCULATED', design_point={'status': 'design_point_not_reached'}),
        'rejected'),
    'kati_hedef_okunamadi': (_motor(
        'CALCULATED', design_point={'status': 'target_not_resolved'}),
        'not_evaluated'),
    'hata_govdesi': ({'status': 'error', 'error': 'invalid_input'},
                     'rejected'),
    'cfd_yakinsamadi': ({'status': 'success', 'cfd': {
        'converged': False, 'convergence_status': 'not_converged'}},
        'not_converged'),
    'cfd_plato': ({'status': 'success', 'cfd': {
        'converged': False, 'convergence_status': 'plateau'}},
        'not_converged'),
    'cfd_iraksadi': ({'converged': False, 'convergence_status': 'diverged'},
                     'not_converged'),
    'cfd_yargilanmadi': ({'converged': None,
                          'convergence_status': 'not_evaluated'},
                         'not_evaluated'),
    'cfd_dize_dogru_sayilmaz': ({'converged': 'NOT_EVALUATED',
                                 'convergence_status': 'converged'},
                                'not_evaluated'),
    'ucus_bitmedi': ({'flight_status': {'valid': False}}, 'not_converged'),
    'alti_dof_sure_siniri': ({'summary': {'end_reason': 'time_limit'}},
                             'not_converged'),
    'alti_dof_takla': ({'summary': {'end_reason': 'tumble_detected'}},
                       'rejected'),
    'bos_govde': ({}, 'not_evaluated'),
    'govde_yok': (None, 'not_evaluated'),
    'liste': ([1, 2], 'not_evaluated'),
    'yalniz_tasima_basarisi': ({'status': 'success'}, 'not_evaluated'),
    'yalniz_geometri': ({'chamber_diameter': 0.1}, 'not_evaluated'),
}


@pytest.mark.parametrize('name', sorted(BAD))
def test_bozuk_vaka_ok_okunmaz(name):
    body, expected = BAD[name]
    record = rv.assess(body)
    assert record['status'] == expected, record
    assert record['basis']
    assert not rv.gate(body, 'step')
    json.dumps(record)


def test_varsayilanla_doldurulan_ve_hedefi_tutmayan_cekinceyle_gecer():
    for status in ('ESTIMATED_WITH_DEFAULTS', 'TARGET_NOT_MET'):
        decision = rv.gate(_motor(status), 'step')
        assert decision and decision.action == 'allow'
        assert [c['code'] for c in decision.record['caveats']] == [
            status.lower()]


def test_ceket_yakinsamamasi_motoru_gecersiz_yapmaz():
    record = rv.assess(_warned('warn.liquid.jacket_cycle_not_converged'))
    assert record['status'] == 'ok'
    assert record['caveats'][0]['scope'] == 'cooling_circuit'


def test_alt_blok_durumu_motoru_gecersiz_yapmaz():
    body = _motor(igniter_sizing={'status': 'NOT_MODELLED'},
                  zones=[{'status': 'out_of_band'}])
    assert rv.assess(body)['status'] == 'ok'
    assert rv.block_states(body) == [
        ('design_summary.status', 'CALCULATED', 'ok'),
        ('igniter_sizing.status', 'NOT_MODELLED', 'not_evaluated'),
        ('zones[0].status', 'out_of_band', 'rejected')]


def test_ilistirilmis_cfd_blogu_motoru_aklamaz():
    attached = {'converged': True, 'convergence_status': 'converged'}
    for body in (_motor('NOT_CONVERGED', cfd=attached),
                 {'motor': _motor('NOT_CONVERGED'), 'cfd': attached},
                 _motor('NOT_CONVERGED', fea={'status': 'ok'}),
                 _motor('NOT_CONVERGED', flight_status={'valid': True})):
        assert rv.assess(body)['status'] == 'not_converged'


def test_baska_modulun_validity_metni_damga_sayilmaz():
    body = _motor(validity='Konik lüle verisi')
    assert rv.assess(body)['status'] == 'ok'
    body = {'validity': {'status': 'ok'}}       # şemasız
    assert rv.assess(body)['status'] == 'not_evaluated'


# ------------------------------------------------------------------- damga
def test_sayfanin_gonderdigi_geometri_blogu_damgasiz_okunamaz(solid_ok):
    """solid.html ve liquid.html STEP/DXF/PDF için YALNIZ bu bloğu yollar."""
    geometry = {'chamber_diameter': 0.1}
    result = dict(copy.deepcopy(solid_ok), motor_geometry=geometry)
    result.pop('validity', None)
    assert not rv.gate(geometry, 'step')
    rv.stamp(result)
    travelled = json.loads(json.dumps(result['motor_geometry']))
    assert rv.gate(travelled, 'step').status == 'ok'
    # .eng gövdesi geometriyi iç blok olarak taşır.
    assert rv.gate({'thrust': 1.0, 'motor_geometry': travelled}, 'eng')


def test_yakinsamayan_kati_damgasi_geometriyle_gider(solid_second_tier):
    result = dict(copy.deepcopy(solid_second_tier),
                  motor_geometry={'chamber_diameter': 0.1})
    rv.stamp(result)
    decision = rv.gate(result['motor_geometry'], 'step')
    assert decision.refusal('STEP')['error'] == 'design_not_converged'


def test_damga_ham_kaniti_aklamaz(solid_second_tier):
    forged = dict(solid_second_tier, validity={
        'schema': rv.VALIDITY_SCHEMA, 'status': 'ok', 'caveats': []})
    assert rv.assess(forged)['status'] == 'not_converged'
    broken = _motor(validity={'schema': rv.VALIDITY_SCHEMA, 'status': 'süper'})
    assert rv.assess(broken)['status'] == 'not_evaluated'


def test_damga_hibritte_ic_bloklara_da_yazilir():
    body = {'motor': _motor(motor_geometry={'a': 1})}
    rv.stamp(body)
    assert body['motor']['validity']['status'] == 'ok'
    assert body['motor']['motor_geometry']['validity']['status'] == 'ok'
    # İkinci damga birikmez ve durumu değiştirmez.
    first = copy.deepcopy(body['validity']['caveats'])
    rv.stamp(body)
    assert body['validity']['status'] == 'ok'
    assert body['validity']['caveats'] == first


# -------------------------------------------------------------------- kapı
def test_kapi_tablosu_kapali():
    for consumer, policy in rv.CONSUMERS.items():
        assert set(policy) == set(rv.STATES), consumer
        assert set(policy.values()) <= {rv.ALLOW, rv.MARK, rv.BLOCK}
        assert policy['ok'] == rv.ALLOW
        # Yakınsamayan ya da kapsam dışı sonuç hiçbir yere TEMİZ geçmez.
        assert policy['not_converged'] != rv.ALLOW
        assert policy['rejected'] != rv.ALLOW
        assert policy['not_evaluated'] != rv.ALLOW
    with pytest.raises(ValueError):
        rv.gate(_motor(), 'yazici')
    with pytest.raises(ValueError):
        rv.assess(_motor(), 'yazici')


@pytest.mark.parametrize('consumer', [
    'step', 'dxf', 'stl', 'drawings_pdf', 'cad_package', 'eng', 'flight',
    'sweep', 'cfd', 'fea', 'full_motor', 'uncertainty', 'pdf_report', 'xlsx'])
def test_yakinsamayan_motor_cikti_vermez(solid_second_tier, consumer):
    decision = rv.gate(solid_second_tier, consumer)
    body = decision.refusal('The file')
    assert body['error'] == 'design_not_converged'
    assert body['status'] == 'error'
    # Tanı alanları ret gövdesinde kalır.
    assert {e['path'] for e in body['validity']['evidence']} >= {
        'design_summary.status', 'solver_diagnostics.convergence_achieved'}


def test_kayitsiz_gecis_eylemi_yalniz_kayitsiza_uygulanir():
    old = {'chamber_diameter': 0.1}
    assert not rv.gate(old, 'step')
    decision = rv.gate(old, 'step', unrecorded='mark')
    assert decision and decision.marked
    assert decision.banner().startswith('NOT EVALUATED: ')
    for body in (_motor('NOT_CONVERGED'), _motor('yeni_durum'),
                 _motor('NOT_EVALUATED')):
        assert not rv.gate(body, 'step', unrecorded='mark')
    with pytest.raises(ValueError):
        rv.gate(old, 'step', unrecorded='allow')


def test_pdf_govdesinde_kayit_analiz_sonucundan_okunur():
    """solid.html ``motor_data``yı elle kurar; kayıt ``analysis_results``ta."""
    picked = {'max_thrust': 100.0, 'burn_time': 2.0}
    assert not rv.gate(picked, 'pdf_report', unrecorded='block')
    good, bad = _motor(), _motor('NOT_CONVERGED')
    assert rv.gate(picked, 'pdf_report', unrecorded='block',
                   also=(good,)).action == 'allow'
    assert rv.gate(picked, 'pdf_report', also=(bad,)).status == 'not_converged'
    # İki kayıt çelişirse kötüsü geçerlidir, sıra önemsiz.
    assert not rv.gate(good, 'pdf_report', also=(bad,))
    assert not rv.gate(bad, 'pdf_report', also=(good,))


def test_grafik_damgali_cizilir(solid_second_tier, solid_ok):
    decision = rv.gate(solid_second_tier, 'chart')
    assert decision and decision.marked
    assert decision.banner().startswith('NOT CONVERGED: ')
    assert decision.refusal() is None
    assert rv.gate(solid_ok, 'chart').banner() is None


def test_tarama_noktasi_dusurulur_tarama_durmaz(solid_second_tier, solid_ok):
    good = rv.sweep_point(solid_ok, 12.5)
    bad = rv.sweep_point(solid_second_tier, 12.5)
    assert good == {'value': 12.5, 'status': 'ok', 'basis': None}
    assert bad['value'] is None and bad['status'] == 'not_converged'
    assert bad['basis']


def test_en_kotu_durum():
    assert rv.worst() == 'not_evaluated'
    assert rv.worst('ok', 'ok') == 'ok'
    assert rv.worst('ok', 'bilinmez') == 'not_evaluated'
    assert rv.worst('rejected', 'not_evaluated', 'ok') == 'rejected'
    assert rv.worst('rejected', 'not_converged') == 'not_converged'
