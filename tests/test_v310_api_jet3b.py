"""3B jet ve demet işi: girdi kapısı, CAD dudağı, ölçüler, hüküm, uçlar.

Ölçütler: docs/scofield/raw/OH/V310/bagla-jet3b/KABUL_B20.md (J1–J17). Yerel
çekirdek (``hrma_cfd_native``) isteyen sınamalar o yoksa atlanır.
"""
import copy
import json
import math
import time
from pathlib import Path

import numpy as np
import pytest

from hrma import api_jet3b as aj
from hrma import cfd_native
from hrma import constants as hc
from hrma.app import app
from hrma.cfd3d import mesh3d, plume3d
from hrma.utils import job_process, result_identity
from tests.test_v310_api_akis import kontur

KOK = Path(__file__).resolve().parents[1]
UC = aj.PREFIX
cekirdekli = pytest.mark.skipif(
    not cfd_native.available('cfd'),
    reason='hrma_cfd_native yüklü değil (native/cfd/derle.sh)')
HESAP = {'hybrid': '/calculate', 'solid': '/calculate_solid',
         'liquid': '/calculate_liquid'}
YASAK = ('base_pressure_pa', 'side_load_n', 'base_pressure_over_ambient')


def govde(**ek):
    """Sınama konturu (gerçek motorun değil), hafif az genleşmiş."""
    return dict({'nozzle_contour': {'points': kontur()}, 'P0_Pa': 2.0e6,
                 'T0_K': 2800.0, 'gamma': 1.2, 'R_J_per_kgK': 350.0,
                 'n_nozzle': 1, 'altitude_m': 0.0, 'level': 'coarse'}, **ek)


def dudak(kalinlik=2.0e-3, yaricap=None):
    r = kontur()[-1][1] if yaricap is None else yaricap
    return {'thickness_m': kalinlik, 'inner_radius_m': r, 'part': 'nozzle'}


@pytest.fixture(scope='module')
def istemci():
    return app.test_client()


@pytest.fixture(scope='module')
def motorlar(istemci):
    out = {}
    for tur, yol in HESAP.items():
        g = json.loads((KOK / f'tests/ui/veri/govde_{tur}.json').read_text(
            encoding='utf-8'))
        y = istemci.post(yol, json=g)
        assert y.status_code == 200, y.get_data(as_text=True)[:300]
        y = y.get_json()
        out[tur] = y.get('motor') or y
    return out


def istek(motor, tur, **ek):
    """Ekranın gönderdiği gövde (gaz ve kontur motorun yanıtından)."""
    from hrma.cfd3d.nozzle_mesh import contour_from_response
    m = motor
    # Katı yanıtı mol kütlesi yayımlamıyor; ekran formdaki değeri yollar.
    mol = m.get('molecular_weight') or 24.0
    return {'request': dict({
        'nozzle_contour': {'points': np.asarray(
            contour_from_response(m)).tolist()},
        'P0_Pa': m['chamber_pressure'] * 1e5, 'T0_K': m['chamber_temperature'],
        'gamma': m['gamma'], 'R_J_per_kgK': hc.R_UNIVERSAL / mol,
        'n_nozzle': 1, 'altitude_m': 0.0, 'level': 'coarse'}, **ek),
        'motor': {'motor_type': tur, 'results': m},
        'source_identity': m.get('identity')}


# ------------------------------------------------------------------ girdi kapısı
@pytest.mark.parametrize('degis,kod,alan', [
    ({'n_nozzle': 0}, 'invalid_input', 'n_nozzle'),
    ({'n_nozzle': 9}, 'invalid_input', 'n_nozzle'),
    ({'n_nozzle': 2.5}, 'invalid_input', 'n_nozzle'),
    ({'n_nozzle': True}, 'invalid_input', 'n_nozzle'),
    ({'n_nozzle': None}, 'missing_input', 'n_nozzle'),
    ({'n_nozzle': 3}, 'missing_input', 'spacing_over_de'),
    ({'n_nozzle': 3, 'spacing_over_de': 1.2}, 'invalid_input',
     'spacing_over_de'),
    ({'altitude_m': None}, 'missing_input', 'altitude_m'),
    ({'ambient_pressure_pa': 1e5}, 'missing_input', 'altitude_m'),
    ({'altitude_m': -1.0}, 'invalid_input', 'altitude_m'),
    ({'altitude_m': float('nan')}, 'invalid_input', 'altitude_m'),
    ({'level': 'fine'}, 'invalid_input', 'level'),
    ({'duration': 'forever'}, 'invalid_input', 'duration'),
    ({'P0_Pa': None}, 'missing_input', 'P0_Pa'),
    ({'gamma': 'x'}, 'invalid_input', 'gamma'),
    ({'nozzle_contour': None}, 'missing_input', 'nozzle_contour'),
    ({'altitude_m': 70000.0}, 'expansion_beyond_checked', 'altitude_m'),
    ({'altitude_m': None, 'ambient_pressure_pa': 1.95e6}, 'subsonic_jet',
     'ambient_pressure_pa'),
])
def test_girdi_adli_ret(degis, kod, alan):
    with pytest.raises(aj.Refused) as h:
        aj.read_request(govde(**degis), dudak())
    assert (h.value.code, h.value.field) == (kod, alan)


def test_degen_duvar_ve_tutmayan_cikis_reddedilir():
    with pytest.raises(aj.Refused) as h:
        aj.read_request(govde(n_nozzle=3, spacing_over_de=1.31), dudak(8.0e-3))
    assert h.value.code == 'nozzles_overlap'
    with pytest.raises(aj.Refused) as h:
        aj.read_request(govde(), dudak(yaricap=1.02 * kontur()[-1][1]))
    assert h.value.code == 'cad_exit_mismatch'


def test_irtifa_ve_basinc_ayni_ortami_verir():
    a = aj.read_request(govde(altitude_m=8000.0), dudak())
    b = aj.read_request(govde(altitude_m=None, ambient_pressure_pa=a[
        'ambient_pressure_pa']), dudak())
    assert a['ambient_pressure_pa'] == hc.isa_pressure_geometric(8000.0)
    assert b['air_temperature_k'] == pytest.approx(a['air_temperature_k'],
                                                   rel=1e-9)
    # tek gazlı havanın yoğunluğu gerçek havanınkidir
    rho = a['ambient_pressure_pa'] / (350.0 * a['ambient_model_temperature_k'])
    assert rho == pytest.approx(a['ambient_pressure_pa'] / (
        hc.R_STAR_ICAO / hc.M_AIR * a['air_temperature_k']), rel=1e-12)
    # ateşleme ekranının formülü: 1,306·D_j·√(M_j² − 1)
    assert a['prandtl_pack_cell_over_de'] == pytest.approx(
        1.306 * a['jet_diameter_over_de'] * math.sqrt(a['jet_mach'] ** 2 - 1),
        rel=1e-3)


# --------------------------------------------------------------------- CAD dudağı
def test_dudak_cad_planinin_cikis_etidir(motorlar):
    """J14: üç motorda çıkış alnının eti; iç yarıçap motorun çıkışıdır."""
    from hrma.export.motor_assembly import build_plan
    for tur, m in motorlar.items():
        d = aj.cad_exit_wall(m, tur)
        r = 0.5 * m['exit_diameter'] * (1.0 if m['exit_diameter'] < 1 else 1e-3)
        assert d['inner_radius_m'] == pytest.approx(r, rel=1e-6), tur
        parca = next(p for p in build_plan(m, tur)['parts']
                     if p['name'] == d['part'])
        profil = parca['geometry']['profile_rz_mm']
        son = max(q[0] for q in profil)
        alin = [q[1] for q in profil if q[0] == son]
        assert d['thickness_m'] * 1e3 == pytest.approx(max(alin) - min(alin))
        assert 0.5e-3 < d['thickness_m'] < 0.2 * r + 5e-3


def test_plansiz_motor_adli_ret(istemci, motorlar):
    b = istek(motorlar['liquid'], 'liquid')
    b['motor'] = {'motor_type': 'liquid', 'results': {'identity': 1}}
    y = istemci.post(UC, json=b)
    assert y.status_code == 422
    assert y.get_json()['error'] in ('cad_plan_rejected', 'cad_exit_wall_missing')
    del b['motor']
    y = istemci.post(UC + '/estimate', json=b)
    assert (y.status_code, y.get_json()['error']) == (400, 'missing_input')


def test_dudak_istemciden_alinmaz(istemci, motorlar, monkeypatch):
    """Gövdedeki kalınlık sayılmaz; iş sürecine giden CAD'inkidir."""
    giden = {}

    def sahte(body, lip, source):
        giden.update(lip=lip)
        raise aj._Busy(1)
    monkeypatch.setattr(aj, '_start', sahte)
    b = istek(motorlar['liquid'], 'liquid', lip_thickness_m=0.05)
    b['motor']['lip_thickness_m'] = 0.05
    assert istemci.post(UC, json=b).status_code == 503
    assert giden['lip'] == aj.cad_exit_wall(motorlar['liquid'], 'liquid')


# ------------------------------------------------------------ ölçüler (çekirdeksiz)
@pytest.fixture(scope='module')
def jet():
    case = aj.read_request(govde(), dudak())
    return case, aj.build_mesh(case)


def _alan(mesh, case, sinir_de, basinc=None):
    """Yarıçapı ``sinir_de`` olan jet: içi oda gazı, dışı hava (kesin bilinen)."""
    gas, pa = case['gas'], case['ambient_pressure_pa']
    x_e, de = mesh['meta']['x_exit_m'], mesh['meta']['exit_diameter_m']
    out = []
    for b in mesh['blocks']:
        c = plume3d.cell_centres(b['nodes'])
        r = np.hypot(c[..., 1], c[..., 2]) / de
        w = 1.0 / (1.0 + np.exp((r - sinir_de) / 0.02))
        T = case['ambient_model_temperature_k']
        T = T + w * (gas['T0'] - T)
        p = np.full(r.shape, pa) if basinc is None else pa * basinc(
            (c[..., 0] - x_e) / de)
        q = np.zeros((5,) + r.shape)
        q[0], q[4] = p / (gas['R'] * T), p
        out.append(q)
    return out


def test_jet_siniri_bilinen_yaricapi_bulur(jet):
    case, mesh = jet
    s = aj.jet_boundary(mesh, _alan(mesh, case, 0.72), case)
    r = np.array([q[1] for q in s])
    # hücre ~0,1 D_e: ara değerle sınır bundan ince bulunmalı
    assert len(s) > 20 and np.abs(r - 0.72).max() < 0.03
    assert s[0][0] < 0.1 and s[-1][0] > 2.0


def _hucreler(ilk, boy, kac=3, once=()):
    """Bilinen eksen basıncı: ``ilk``te ve sonra her ``boy``da tepe (1,9), arada
    dip (0,5); ``once``: (yer, yükseklik) nozul içi dalgalar."""
    def p(x):
        q = np.full(np.shape(x), 0.5)
        for k in range(kac):
            q = q + 1.4 * np.exp(-((x - ilk - k * boy) / (0.16 * boy)) ** 2)
        for yer, h in once:
            q = q + h * np.exp(-((x - yer) / 0.1) ** 2)
        return q + 0.3 * np.exp(-(x / 0.2) ** 2)          # çıkıştan inen kol
    return p


def test_hucre_boyu_iki_kapanis_arasidir(jet):
    case, mesh = jet
    L = aj.domain(case)['jet_length']
    ilk, boy = aj.lip_wave_position(case) + 0.35, 0.40 * L
    assert ilk + boy < L - 0.4 < ilk + 2 * boy
    c = aj.first_cell(mesh, _alan(mesh, case, 0.5, _hucreler(ilk, boy)), case)
    assert c['shock'] == pytest.approx(ilk, abs=0.05)
    assert c['length'] == c['by_peaks'] == pytest.approx(boy, abs=0.06)
    # tepesi olmayan alanda boy uydurulmaz
    duz = aj.first_cell(mesh, _alan(mesh, case, 0.5, lambda x: 0 * x + 1), case)
    assert duz['length'] is None and duz['shock'] is None and duz['dip'] is None


def test_ikinci_kapanis_alan_disindaysa_dipten_okunur(jet):
    """Hibrit örneğin durumu: ikinci tepe alan sonunda, iki dip içeride."""
    case, mesh = jet
    L = aj.domain(case)['jet_length']
    ilk = aj.lip_wave_position(case) + 0.35
    boy = L - 0.4 - ilk + 0.25                             # ikinci tepe sınırın dışında

    def p(x):
        return 1.0 - 0.6 * np.cos(2 * np.pi * (x - ilk + 0.5 * boy) / boy)
    c = aj.first_cell(mesh, _alan(mesh, case, 0.5, p), case)
    assert c['by_peaks'] is None and c['shock'] == pytest.approx(ilk, abs=0.05)
    if ilk - 0.5 * boy > 0.1:
        assert c['length'] == c['by_dips'] == pytest.approx(boy, abs=0.08)
    else:                                                  # ilk dip nozulun içinde
        assert c['length'] is None


def test_nozul_ici_tepe_sok_sayilmaz(jet):
    case, mesh = jet
    yer = aj.lip_wave_position(case)
    L = aj.domain(case)['jet_length']
    ilk, boy = yer + 0.35, 0.40 * L
    c = aj.first_cell(mesh, _alan(mesh, case, 0.5, _hucreler(
        ilk, boy, once=((0.5 * yer, 0.8),))), case)
    assert c['shock'] == pytest.approx(ilk, abs=0.05)
    assert c['length'] == pytest.approx(boy, abs=0.06)


def test_dudak_dalgasi_mach_cizgisi_ve_egik_sok(jet):
    """Az genleşmişte Mach çizgisi; fazla genleşmişte p oranını veren eğik şok."""
    case = jet[0]
    m, g = case['exit_mach'], case['gas']['gamma']
    x = aj.lip_wave_position(dict(case, expansion_ratio=1.4))
    assert x == pytest.approx(0.5 / math.tan(math.asin(1 / m)), rel=1e-12)
    x = aj.lip_wave_position(dict(case, expansion_ratio=0.5))
    sin2 = 0.25 / (x * x + 0.25)
    assert 1 + 2 * g / (g + 1) * (m * m * sin2 - 1) == pytest.approx(2.0, rel=1e-12)
    assert x < aj.lip_wave_position(dict(case, expansion_ratio=1.0))
    # basınç dik şokun verebileceğinden büyükse dalga çıkışta durur
    assert aj.lip_wave_position(dict(case, expansion_ratio=1e-3)) == 0.0


def test_pencereler_ayni_tanimla_okunur():
    q = lambda a, b: {'cell_by_peaks': a, 'cell_by_dips': b}      # noqa: E731
    u = [q(2.6, 3.0), q(None, 3.1), q(2.7, 3.05)]
    assert aj.same_basis(u) == 'cell_by_dips'
    assert [v['first_cell_length_over_de'] for v in u] == [3.0, 3.1, 3.05]
    u = [q(2.6, None), q(2.65, 3.1), q(2.7, None)]
    assert aj.same_basis(u) == 'cell_by_peaks'
    u = [q(2.6, None), q(None, 3.1), q(2.7, 3.0)]
    assert aj.same_basis(u) is None
    assert all(v['first_cell_length_over_de'] is None for v in u)


def test_dudak_basinci_yalniz_dudaktan(jet):
    case, mesh = jet
    alan = _alan(mesh, case, 0.5)
    for q in alan:
        q[4][:] = 1.0
    dudaklar = [p for p in mesh['patches'] if p['name'] == 'lip']
    assert dudaklar
    for p in dudaklar:
        (a0, a1), (b0, b1) = p['range']
        alan[p['block']][4][0, a0:a1, b0:b1] = 7.0e4
    assert aj.lip_pressure(mesh, alan) == pytest.approx(7.0e4, rel=1e-12)


def test_dudak_alani_cad_kalinliginin_halkasidir(jet):
    case, mesh = jet
    top = 0.0
    for p in mesh['patches']:
        if p['name'] == 'lip':
            (a0, a1), (b0, b1) = p['range']
            s = mesh3d.face_vectors(mesh['blocks'][p['block']]['nodes'][:2])[0]
            top += np.linalg.norm(s[0, a0:a1, b0:b1], axis=-1).sum()
    r, t = case['exit_diameter_m'] / 2, case['lip_thickness_m']
    n = 12 * aj.LEVELS['coarse']['single'] / 2       # çokgen kesir düzeltmesi
    halka = math.pi * ((r + t) ** 2 - r ** 2) / aj.SINGLE_SECTOR
    assert top == pytest.approx(halka, rel=2 * (math.pi / n) ** 2)


# ------------------------------------------------------------------------- hüküm
def _pencere(**ek):
    return dict({'first_cell_length_over_de': 3.0, 'first_shock_over_de': 2.0,
                 'jet_boundary_radius_over_de': 0.6, 'lip_pressure_pa': 9.0e4,
                 'jets_merge_over_de': 1.0}, **ek)


def test_oturmayan_buyukluk_sayisiz(jet):
    case, _ = jet
    q = aj.judge([_pencere(), _pencere(lip_pressure_pa=9.3e4)], _pencere(), case)
    assert q['lip_pressure_pa']['value'] is None
    assert q['lip_pressure_pa']['reason'] == 'not_settled'
    assert q['first_cell_length_over_de'] == {
        'value': 3.0, 'reason': None, 'window_change_rel': 0.0}
    assert 'jets_merge_over_de' not in q                 # tek jette yok
    q = aj.judge([_pencere(first_cell_length_over_de=None), _pencere()],
                 _pencere(), case)
    assert q['first_cell_length_over_de']['reason'] == 'not_in_domain'


def test_ilk_sokun_oturmasi_kendi_degerine_olculur(jet):
    """%2 sınırı ilk şokun kendi uzaklığına uygulanır, daha büyük hücre boyuna değil."""
    case = jet[0]
    for kayma, sayi in ((0.019, True), (0.021, False)):
        q = aj.judge([_pencere(), _pencere(first_shock_over_de=2.0 * (1 + kayma))],
                     _pencere(), case)['first_shock_over_de']
        assert q['window_change_rel'] == pytest.approx(kayma)
        assert (q['value'] is not None) is sayi


def test_ara_durumdaki_alandan_hicbir_sayi_cikmaz(jet):
    """Biri %10'dan çok oynadıysa durgun görünen büyüklük de yazılmaz."""
    q = aj.judge([_pencere(), _pencere(first_cell_length_over_de=3.6)],
                 _pencere(), jet[0])
    assert q['lip_pressure_pa']['window_change_rel'] == 0.0
    assert all(v['value'] is None and v['reason'] == 'not_settled'
               for v in q.values())


def test_ayrilma_bekleniyorsa_hicbir_sayi_yok(jet):
    case = dict(jet[0], expansion_ratio=0.2, separation_ratio=0.35, n_nozzle=3)
    q = aj.judge([_pencere(), _pencere()], _pencere(), case)
    assert len(q) == len(aj.QUANTITIES) == 5
    assert all(v['value'] is None and v['reason'] == 'separation_expected'
               for v in q.values())


def test_uzun_kosu_yalniz_sureyi_degistirir(jet):
    """U1–U2: aynı ağ, adım ve kapı; verilmezse tek jette olağan, demette uzun süre."""
    case, _ = jet
    assert case['duration'] == 'standard'
    for n in (1, 3):
        ek = {'spacing_over_de': 1.5} if n > 1 else {}
        assert aj.read_request(govde(n_nozzle=n, **ek), dudak())['duration'] == (
            'long' if n > 1 else 'standard')
        k, u = (aj.read_request(govde(n_nozzle=n, duration=d, **ek), dudak())
                for d in ('standard', 'long'))
        assert u.pop('duration') == 'long' and k.pop('duration') == 'standard'
        assert all(np.array_equal(k[q], u[q]) for q in k)       # yalnız süre
        kat = aj.total_steps(dict(u, duration='long')) / aj.total_steps(k)
        assert 3.0 <= kat <= 4.0
        assert aj.expected_calls(dict(u, duration='long')) > 2.5 * aj.expected_calls(k)
    # kapı süreden bağımsızdır: %2,5 oynayan büyüklük uzun koşuda da sayısız
    q = aj.judge([_pencere(), _pencere(lip_pressure_pa=9.23e4)], _pencere(),
                 dict(case, duration='long'))
    assert q['lip_pressure_pa']['value'] is None


# -------------------------------------------------------------------------- uçlar
def test_sure_siniri_kosunun_boyundan(istemci, motorlar, monkeypatch):
    sinir = {}

    class Sahte:
        pid, state = 0, 'done'

        def __init__(self, *a, **k):
            sinir['t'] = k['timeout_s']

        def cancel(self):
            return False
    monkeypatch.setattr(aj, 'ProcessJob', Sahte)
    for sure in ('standard', 'long'):
        b = istek(motorlar['liquid'], 'liquid', duration=sure)
        y = istemci.post(UC, json=b)
        assert y.status_code == 202, y.get_json()
        assert y.get_json()['time_limit_s'] == sinir['t'] == aj.TIME_LIMIT_S[sure]
    c = istemci.get(UC + '/capabilities').get_json()['durations']
    assert set(c) == set(aj.TIMES)
    assert c['long']['steps']['cluster'] > 3 * c['standard']['steps']['cluster']


def test_uclar_bilinmeyen_is_ve_gecersiz_govde(istemci):
    for yontem, yol in (('get', ''), ('post', '/cancel'), ('get', '/result'),
                        ('get', '/field')):
        y = getattr(istemci, yontem)(f'{UC}/yok{yol}', **(
            {'json': {}} if yontem == 'post' else {}))
        assert (y.status_code, y.get_json()['error']) == (404,
                                                          'unknown_plume_job')
    for g in ([], {'request': 3}, {'request': {}}):
        y = istemci.post(UC, json=g)
        assert y.status_code == 400 and y.get_json()['error']
    y = istemci.get(UC + '/capabilities').get_json()
    assert y['available'] is cfd_native.available('cfd')
    assert y['max_expansion'] == aj.MAX_EXPANSION


def test_bozuk_kaynak_kimligi_reddedilir(istemci, motorlar):
    b = istek(motorlar['liquid'], 'liquid')
    b['source_identity'] = dict(motorlar['liquid']['identity'], result_id='0')
    y = istemci.post(UC, json=b)
    assert (y.status_code, y.get_json()['field']) == (400, 'source_identity')


@cekirdekli
def test_tahmin_agi_kosununkiyle_ayni(istemci, motorlar):
    """J7: tahmin edilen hücre sayısı koşunun kurduğu ağınkidir."""
    for tur, ek in (('hybrid', {}), ('solid', {}),
                    ('liquid', {'n_nozzle': 5, 'spacing_over_de': 1.5})):
        b = istek(motorlar[tur], tur, **ek)
        y = istemci.post(UC + '/estimate', json=b)
        assert y.status_code == 200, y.get_json()
        y = y.get_json()
        lip = aj.cad_exit_wall(motorlar[tur], tur)
        mesh = aj.build_mesh(aj.read_request(b['request'], lip))
        assert y['cells'] == mesh3d.cell_count(mesh)
        assert y['case']['lip_thickness_m'] == lip['thickness_m']
        assert y['seconds'] > 0 and y['memory_bytes'] > aj.BYTES_BASE


@pytest.fixture(scope='module')
def kisa(request):
    """Kısa koşu: aynı yol, az zaman adımı (sayılar sonuç diye okunmaz)."""
    m = pytest.MonkeyPatch()
    m.setattr(aj, 'TIMES', {'standard': {'single': (9.0, 1.5),
                                         'cluster': (12.0, 1.5)}})
    yield
    m.undo()


@cekirdekli
@pytest.mark.parametrize('n', [1, 3])
def test_kosu_sozlesmesi_kutle_ve_alan(kisa, tmp_path, n):
    ek = {'spacing_over_de': 1.6} if n > 1 else {}
    adim = []
    # ``kisa`` yalnız olağan süreyi kısaltır; demetin varsayılanı uzundur (Y9).
    r = aj.run_jet(govde(n_nozzle=n, duration='standard', **ek), dudak(),
                   field_path=str(tmp_path / 'f.bin'),
                   progress=lambda *a: adim.append(a))
    y = r['result']
    assert r['http_status'] == 200 and y['status'] == 'ok', y
    assert abs(y['mass']['exit_to_inlet_rel']) <= aj.MASS_BALANCE_LIMIT
    assert abs(y['mass']['to_choked_1d_rel']) <= 0.04
    # J13: taban basıncı ve yan yük hiçbir yerde sayı değil
    metin = json.dumps(y)
    assert not any(a in metin for a in YASAK)
    assert y['withheld'] == {'base_pressure': 'qualitative_image_only',
                             'side_load': 'not_validated'}
    assert y['confidence']['validated_for_hot_gas'] is False
    f = y['field']
    assert (tmp_path / 'f.bin').stat().st_size == 4 * f['values']
    assert not list(tmp_path.glob('*.part'))
    # sayaç gerçek: biten zaman adımı artar, son satır toplamdır
    s = [a for a in adim if a[0] == 'march']
    adimlar = aj.total_steps({'n_nozzle': n})
    assert [a[1] for a in s] == sorted(a[1] for a in s)
    assert s[-1][1:3] == (adimlar, adimlar)
    assert y['time']['steps'] == adimlar == {1: 80, 3: 100}[n]
    assert y['sectors'] == (6 if n == 1 else n)


@cekirdekli
def test_iptal_iki_saniyede_sureci_oldurur(istemci, motorlar):
    """J4: istekten süreç grubunun boşalmasına ≤ 2 s; ikinci iş reddedilir."""
    b = istek(motorlar['liquid'], 'liquid')
    y = istemci.post(UC, json=b)
    assert y.status_code == 202, y.get_json()
    y = y.get_json()
    is_ = aj._find(y['job_id'])
    klasor = Path(is_.folder)
    son = time.monotonic() + 90
    while time.monotonic() < son:            # çözüm gerçekten başlasın
        p = istemci.get(y['poll_url']).get_json()['progress']
        if p and p['stage'] in ('first_order', 'newton', 'march'):
            break
        time.sleep(0.1)
    assert p['stage'] in ('first_order', 'newton', 'march'), p
    assert istemci.post(UC, json=b).get_json()['error'] == 'plume_jobs_busy'
    assert istemci.get(y['result_url']).status_code == 409
    assert istemci.get(y['field_url']).status_code == 404
    pid, basla = is_.process.pid, time.monotonic()
    assert istemci.post(y['cancel_url'], json={}).get_json()['cancel_requested'] is True
    assert is_.process.wait(5.0)
    assert time.monotonic() - basla <= 2.0
    assert not job_process.group_pids(pid)
    d = istemci.get(y['poll_url']).get_json()
    assert d['state'] == 'cancelled'
    c = istemci.get(y['result_url'])
    assert (c.status_code, c.get_json()['error']) == (409,
                                                      'plume_job_cancelled')
    assert istemci.get(y['field_url']).status_code == 404
    assert not klasor.exists()


@cekirdekli
def test_uc_yaniti_dogrudan_cagriyla_ayni(istemci, motorlar, kisa, monkeypatch):
    """J3: uç = koşu işlevi. İş süreci kısaltmayı görmez; aynı süreçte koşulur."""
    class Burada:
        pid, state = 0, 'done'

        def __init__(self, hedef, arguments, **k):
            assert hedef == 'hrma.api_jet3b:run_jet'
            assert k['timeout_s'] == aj.TIME_LIMIT_S['standard'] and k['memory_limit_bytes']
            self.y = json.loads(json.dumps(aj.run_jet(**arguments)))

        def result(self):
            return self.y

        def report(self):
            return {'state': 'done', 'elapsed_s': 1.0, 'timeout_s': 1.0,
                    'progress': None, 'peak_memory_bytes': None,
                    'message': None}

        def cancel(self):
            return False
    monkeypatch.setattr(aj, 'ProcessJob', Burada)
    b = istek(motorlar['hybrid'], 'hybrid')
    y = istemci.post(UC, json=b).get_json()
    uc = istemci.get(y['result_url']).get_json()
    alan = istemci.get(y['field_url']).get_data()
    assert len(alan) == 4 * uc['field']['values']
    lip = aj.cad_exit_wall(motorlar['hybrid'], 'hybrid')
    dogrudan = json.loads(json.dumps(aj.run_jet(
        copy.deepcopy(b['request']), lip, field_path=None,
        source_identity=result_identity.identity_of(b['source_identity']))
        ['result']))
    for q in (uc, dogrudan):
        for ad in ('timing_s', 'threads', 'field', 'identity'):
            q.pop(ad, None)
    assert uc == dogrudan
    assert uc['source_identity']['result_id'] == motorlar['hybrid']['identity'][
        'result_id']
