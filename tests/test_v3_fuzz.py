"""V3 SG-1 — API fuzz düzeneği bekçileri (karar §28-33; §27-11).

Düzenek ``tools/fuzz_api.py``: ürünün bütün uçları tohumlu rastgele ve sınır
değer girdileriyle Flask ``test_client`` üzerinden sınanır. Bu dosya üç şeyi
kilitler:

1. **Hızlı kip süitte** — alt süreçte (kalkanlar ve geçici dizinler süreç
   genelinde kurulduğu için pytest sürecine sızmasın), sabit tohum, uç
   başına ``FAST_CASES_PER_ENDPOINT`` vaka, toplam ≤ ``MODE_WALL_BUDGET_S``.
   Bulgu SIFIR olmalı; her (kural, metod) planda ve vaka almış olmalı.
   TAM kip elle: ``HRMA_FUZZ_KIP=tam pytest tests/test_v3_fuzz.py``.
2. **Kalkan ve kâhinler ısırır** — kalkan öz sınaması (ağ, süreç, dosya)
   alt süreçte; kâhinler bilinen kötü yanıtı yakalar.
3. **Küçültülmüş fuzz vakaları** — düzeltilen bulguların regresyonu
   (rapor: ``docs/scofield/raw/OH/V3/guvenlik/sg1/rapor.md``).

Bu dosya ``docs/`` okumaz (docs'suz yayın dalında da koşar).
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FUZZ_TOOL = ROOT / 'tools' / 'fuzz_api.py'


def _load_tool():
    spec = importlib.util.spec_from_file_location('hrma_fuzz_api', FUZZ_TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fuzz = _load_tool()

SELF_HOST = f'127.0.0.1:{fuzz.FUZZ_SELF_PORT}'


def _mode():
    mode = os.environ.get(fuzz.FUZZ_MODE_ENV, 'hizli')
    assert mode in fuzz.FUZZ_MODES, mode
    return mode


def _child_env():
    env = dict(os.environ)
    env.pop('PYTEST_CURRENT_TEST', None)
    env['PYTHONPATH'] = str(ROOT) + os.pathsep + env.get('PYTHONPATH', '')
    return env


# ---------------------------------------------------------------------------
# 1) Hızlı kip: bütün yüzey, bulgu sıfır
# ---------------------------------------------------------------------------

@pytest.fixture(scope='module')
def fuzz_sonucu(tmp_path_factory):
    mode = _mode()
    work = tmp_path_factory.mktemp('fuzz')
    out = work / 'sonuc.json'
    budget = fuzz.MODE_WALL_BUDGET_S[mode]
    proc = subprocess.run(
        [sys.executable, str(FUZZ_TOOL), '--kip', mode,
         '--gecici-kok', str(work), '--cikti', str(out)],
        cwd=str(work), env=_child_env(), capture_output=True, text=True,
        timeout=budget * 3 + 120)
    assert out.is_file(), (proc.returncode, proc.stderr[-2000:])
    return proc.returncode, json.loads(out.read_text(encoding='utf-8'))


class TestFuzzKipi:
    def test_bulgu_yok(self, fuzz_sonucu):
        code, result = fuzz_sonucu
        bulgular = result['bulgular']
        ozet = [(b['tur'], b.get('uc'), b.get('sinif'), b.get('alt'),
                 b.get('status'), b.get('ayrinti', '')[:120])
                for b in bulgular[:20]]
        assert bulgular == [], ozet
        assert code == 0

    def test_her_kural_metod_planda(self, fuzz_sonucu):
        """Kapsam bütçeden BAĞIMSIZ (3.0.7 SÜREÇ kalem 9): plan sonucun
        kendi alanıdır, koşu kesilse de eksiksiz yazılır. Eskiden plan
        koşulan uçlardan (``uclar``) çıkarılıyordu ve yüklü makinede bütçe
        koşuyu kestiğinde /calculate_solid, /launch-site … "planda yok"
        görünüyordu (16 Kas, yük 15-50)."""
        from hrma.app import app
        _, result = fuzz_sonucu
        planned = {(u['rule'], u['method']) for u in result['plan']}
        expected = set()
        for rule in app.url_map.iter_rules():
            for method in rule.methods or ():
                if method not in ('HEAD', 'OPTIONS'):
                    expected.add((rule.rule, method))
        assert expected - planned == set()

    def test_uc_basina_vaka_sayisi(self, fuzz_sonucu):
        _, result = fuzz_sonucu
        per = result['_meta']['uc_basina_vaka']
        expected = (fuzz.FAST_CASES_PER_ENDPOINT if _mode() == 'hizli'
                    else fuzz.FULL_CASES_PER_ENDPOINT)
        assert per >= expected
        # Planın dışlanmayan HER kaydı koşuldu ve tam vaka aldı (kesilen
        # koşuda koşulmayan uç da eksik sayılır).
        kosulan = {(u['rule'], u['method']): u.get('vaka', 0)
                   for u in result['uclar']}
        eksik = [(u['rule'], u['method'], kosulan.get((u['rule'], u['method'])))
                 for u in result['plan']
                 if u['kip'] != 'dislandi'
                 and kosulan.get((u['rule'], u['method']), 0) < per]
        assert eksik == []
        assert result['_meta']['plan_tamam'] is True
        assert result['_meta']['kesildi'] is False

    def test_dislanan_her_uc_gerekceli(self, fuzz_sonucu):
        _, result = fuzz_sonucu
        for u in result['uclar']:
            if u['kip'] in ('dislandi', 'agir', 'yan_etkili'):
                assert u.get('gerekce'), u

    def test_sure_butcesi_ve_tohum(self, fuzz_sonucu):
        """Bütçe işin MALİYETİNİ ölçer (3.0.7 SÜREÇ kalem 9).

        Süreç CPU süresi her yerde bütçe altında olmalı. Duvar saati yalnız
        adanmış koşucuda (CI, ``CI=true``) sert sınırdır: paylaşılan yerel
        makinede aynı kod yük 15-50 altında 88,8-116 s sürdü — o sayı makinenin
        yükünü ölçer, kodun değil."""
        _, result = fuzz_sonucu
        meta = result['_meta']
        assert meta['tohum'] == fuzz.FUZZ_DEFAULT_SEED
        assert meta['cpu_s'] <= fuzz.MODE_CPU_BUDGET_S[_mode()], meta['cpu_s']
        if os.environ.get('CI') == 'true':
            assert meta['sure_s'] <= fuzz.MODE_WALL_BUDGET_S[_mode()], meta['sure_s']

    def test_kesme_yalniz_elle_istenince(self, tmp_path):
        """``--sure-butcesi`` elle verilince koşu kesilir ve ``butce``
        bulgusu yazılır; plan yine EKSİKSİZ raporlanır."""
        out = tmp_path / 'kesik.json'
        subprocess.run(
            [sys.executable, str(FUZZ_TOOL), '--kip', 'hizli', '--vaka', '1',
             '--uc', '^/api/(fea|cfd)', '--sure-butcesi', '0.000001',
             '--gecici-kok', str(tmp_path), '--cikti', str(out)],
            cwd=str(tmp_path), env=_child_env(), capture_output=True,
            text=True, timeout=300)
        result = json.loads(out.read_text(encoding='utf-8'))
        # Sınanan kesmedir. İlk istek yüklü makinede 2 s'yi aşabilir (23 Ara,
        # yük 33); o ölçüt ``test_bulgu_yok``undur, burada sayılmaz.
        turler = [b['tur'] for b in result['bulgular']]
        assert turler.count('butce') == 1
        assert set(turler) <= {'butce', 'kararlilik_sure'}
        assert result['_meta']['kesildi'] is True
        assert result['_meta']['plan_tamam'] is False
        assert len(result['uclar']) < len(result['plan'])

    def test_depo_agacina_yazilmadi(self, fuzz_sonucu):
        _, result = fuzz_sonucu
        meta = result['_meta']
        assert meta['depo_agaci_fark'] == {'degisen_ya_da_yeni': [],
                                           'silinen': []}
        assert meta['kalkan']['dosya_engellenen'] == 0


# ---------------------------------------------------------------------------
# 2) Kalkan ve kâhinler ısırır
# ---------------------------------------------------------------------------

class TestKalkanOzSinama:
    def test_ag_surec_dosya_engellenir(self, tmp_path):
        out = tmp_path / 'kalkan.json'
        proc = subprocess.run(
            [sys.executable, str(FUZZ_TOOL), '--kalkan-oz-sinama',
             '--gecici-kok', str(tmp_path), '--cikti', str(out)],
            cwd=str(tmp_path), env=_child_env(), capture_output=True,
            text=True, timeout=120)
        result = json.loads(out.read_text(encoding='utf-8'))
        assert result == {k: True for k in result}, result
        assert set(result) >= {'socket_create_connection', 'socket_connect',
                               'urllib', 'subprocess', 'os_system',
                               'os_exit', 'dosya_disari_yazma',
                               'dosya_disari_silme', 'ic_yazma_serbest',
                               'disari_dosya_olusmadi'}
        assert proc.returncode == 0

    @pytest.mark.parametrize('address,local', [
        (('127.0.0.1', 80), True), (('::1', 80, 0, 0), True),
        (('localhost', 1), True), ('/tmp/x.sock', True),
        (('203.0.113.1', 9), False), (('172.65.90.24', 443), False),
        (('example.com', 443), False), (None, False),
    ])
    def test_yerel_adres_ayrimi(self, address, local):
        assert fuzz.Shield.is_local_address(address) is local

    def test_surec_olayi_yalniz_yuk_ulasirsa_bulgu(self):
        sabit = {'olay': 'subprocess.Popen', 'arg': "('fc-list', ['fc-list'])"}
        assert fuzz.shield_event_problem(sabit) is None
        yuklu = {'olay': 'subprocess.Popen',
                 'arg': f"('open', ['{fuzz.SENTINEL}'])"}
        assert fuzz.shield_event_problem(yuklu) == 'komut_enjeksiyonu'
        assert fuzz.shield_event_problem(
            {'olay': 'socket.connect', 'hedef': 'x'}) is None
        assert fuzz.shield_event_problem(
            {'olay': 'open', 'yol': '/x'}) == 'yan_etki'


def _turler(**kw):
    base = dict(status=200, content_type='application/json', raw=b'{}',
                path='/api/x', method='POST', case_class='bozuk_json',
                elapsed_s=0.01, rss_growth=0)
    base.update(kw)
    return [t for t, _ in fuzz.classify_response(**base)]


class TestKahinler:
    def test_temiz_yanit_bulgusuz(self):
        assert _turler() == []

    def test_500_yakalanir_501_503_bilincli(self):
        assert 'http_500' in _turler(status=500)
        assert 'http_500' not in _turler(status=503)
        assert 'http_500' not in _turler(status=501)

    def test_nan_sizintisi(self):
        assert 'json_gecersiz' in _turler(raw=b'{"a": NaN}')
        assert 'json_gecersiz' in _turler(raw=b'{"a": -Infinity}')

    def test_sablon_degerlendirmesi(self):
        raw = (f'{{"a": "{fuzz.SENTINEL}49{fuzz.SENTINEL_END}"}}').encode()
        assert 'yansima' in _turler(raw=raw)

    def test_html_kacissiz_betik(self):
        raw = f'<p><script>alert("{fuzz.SENTINEL}")</script>'.encode()
        assert 'yansima' in _turler(content_type='text/html', raw=raw,
                                    method='GET', path='/')
        kacisli = json.dumps({'a': f'<script>alert("{fuzz.SENTINEL}")'})
        assert 'yansima' not in _turler(raw=kacisli.encode())

    def test_sure_sinirlari(self):
        sinir = fuzz.VALIDATION_TIME_LIMIT_S
        assert 'kararlilik_sure' in _turler(status=400, elapsed_s=sinir + 1)
        assert 'kararlilik_sure' not in _turler(status=200,
                                                elapsed_s=sinir + 1)
        assert 'kararlilik_sure' in _turler(
            status=200, elapsed_s=fuzz.VALID_EDGE_TIME_LIMIT_S + 1)

    def test_bellek_ve_json_olmayan_hata(self):
        assert 'bellek' in _turler(
            rss_growth=fuzz.MEMORY_PEAK_LIMIT_BYTES + 1)
        assert 'json_olmayan_hata' in _turler(status=400,
                                              content_type='text/html')

    def test_vakalar_deterministik(self):
        entry = {'rule': '/api/altitude-to-pressure', 'method': 'POST',
                 'classes': list(fuzz.JSON_FIELD_CLASSES), 'kip': 'tam',
                 'seed': {'altitude': 1000}, 'fields': ['altitude']}
        a = [c.summary() for c in fuzz.generate_cases(entry, 8, 7, 0)]
        b = [c.summary() for c in fuzz.generate_cases(entry, 8, 7, 0)]
        assert a == b
        assert {c['govde_bas'] for c in a} != {
            c.summary()['govde_bas']
            for c in fuzz.generate_cases(entry, 8, 8, 0)}


# ---------------------------------------------------------------------------
# 3) Küçültülmüş fuzz vakaları — düzeltilen bulguların regresyonu
# ---------------------------------------------------------------------------

from hrma import app as app_module  # noqa: E402
from hrma.security import json_parse  # noqa: E402

#: Ayrıştırıcı özyineleme sınırını aşan derinlik (fuzz vakası; ≈200 KB,
#: gövde kapısının bütçesi altında).
DERIN = fuzz.EXTREME_DEEP_JSON_LEVELS
#: float64'e sığmayan tam sayı (``float()`` OverflowError).
TASAN_TAM_SAYI = '1' + '0' * 400


@pytest.fixture
def istemci(monkeypatch):
    """Gerçek sunucu ayarı: işlenmemiş hata HTML 500 olarak döner."""
    monkeypatch.setitem(app_module.app.config, 'TESTING', False)
    monkeypatch.setitem(app_module.app.config, 'PROPAGATE_EXCEPTIONS', False)
    return app_module.app.test_client()


def _gonder(istemci, yol, govde):
    if not isinstance(govde, (bytes, str)):
        govde = json.dumps(govde, allow_nan=True)
    return istemci.post(yol, data=govde, content_type='application/json',
                        headers={'Host': SELF_HOST})


def _json_400(r, kod=400):
    ham = r.get_data()
    assert r.status_code == kod, (r.status_code, ham[:200])
    assert r.is_json, ham[:200]
    assert fuzz.strict_json_problem(ham) is None
    return r.get_json()


class TestF01DerinJson:
    """ÖNCE: 100 000 düzeyli gövde 55 uçta HTML 500 (RecursionError)."""

    @pytest.mark.parametrize('tur', ['list', 'dict'])
    @pytest.mark.parametrize('yol', ['/api/altitude-to-pressure',
                                     '/api/burn-rate/resolve',
                                     '/api/flow-analysis'])
    def test_kapi_400(self, istemci, yol, tur):
        r = _gonder(istemci, yol, fuzz._deep_text(DERIN, tur))
        assert _json_400(r)['error'] == 'json_nesting_too_deep'

    @pytest.mark.parametrize('yol', ['/api/import/ork',
                                     '/api/import/motor-file',
                                     '/api/projects/save'])
    def test_kendi_kapili_uc_buyuk_derin_govde_500_degil(self, istemci, yol):
        """Kapının okumadığı (> 1 MiB) uçlarda ``app.json`` sağlayıcısı."""
        seviye = app_module._JSON_BODY_GATE_MAX_BYTES  # gövde > 2 × kapı
        r = _gonder(istemci, yol, fuzz._deep_text(seviye, 'list'))
        govde = _json_400(r)
        # Ucun KENDİ adlı ret iletisi; derin yük iletiye yankılanmaz
        # (test_d22 iddiasız nüfus bekçisi: iddia test gövdesinde durur).
        assert isinstance(govde.get('error'), str) and govde['error']
        assert '[[[' not in govde['error']

    def test_saglayici_kayitli(self):
        assert isinstance(app_module.app.json, json_parse.StrictJSONProvider)


class TestF02KapiUstuNesneOlmayanGovde:
    """ÖNCE: 1 MiB üstü dizi gövde 51 uçta 500 (SG-2 devri C11-1)."""

    GOVDE = b'[' + b'1,' * (app_module._JSON_BODY_GATE_MAX_BYTES // 2) + b'1]'

    @pytest.mark.parametrize('yol', ['/api/advanced-performance-analysis',
                                     '/api/comparative-analysis',
                                     '/api/regen-cooling',
                                     '/api/six-dof-analysis',
                                     '/api/correlation-report'])
    def test_kapi_400(self, istemci, yol):
        assert len(self.GOVDE) > app_module._JSON_BODY_GATE_MAX_BYTES
        r = _gonder(istemci, yol, self.GOVDE)
        assert _json_400(r)['error'] == 'body_not_an_object'

    def test_kendi_kapili_uclar_adiyla(self):
        assert app_module._OWN_LENGTH_GATE_ENDPOINTS == frozenset({
            'importers_api.import_ork', 'importers_api.import_motor_file',
            'projects_api.api_projects_save'})


class TestF03TasanTamSayi:
    """ÖNCE: ``10**400`` 26 uçta 500 ('int too large to convert to float')."""

    @pytest.mark.parametrize('yol,alan', [
        ('/api/altitude-to-pressure', 'altitude'),
        ('/analyze_safety', 'thrust'),
        ('/api/flow-analysis', 'molecular_weight'),
        ('/calculate', 'wall_thickness'),
    ])
    def test_kapi_400(self, istemci, yol, alan):
        govde = '{"%s": %s}' % (alan, TASAN_TAM_SAYI)
        assert _json_400(_gonder(istemci, yol, govde))['error'] == \
            'number_out_of_range'

    def test_sinir_degerleri(self):
        en_buyuk = str(int(sys.float_info.max))
        assert len(en_buyuk) == json_parse.FLOAT_MAX_INT_DIGITS
        assert json_parse.loads_strict('[%s]' % en_buyuk)[0] == int(en_buyuk)
        with pytest.raises(json_parse.JSONNumberOutOfRange):
            json_parse.loads_strict('[%s0]' % en_buyuk)
        with pytest.raises(json_parse.JSONNumberOutOfRange):
            json_parse.loads_strict(b'{"a": -%s}' % TASAN_TAM_SAYI.encode())
        # Dize içindeki uzun rakam dizisi sayı değildir.
        assert json_parse.loads_strict(
            '{"a": "%s"}' % TASAN_TAM_SAYI) == {'a': TASAN_TAM_SAYI}

    def test_hatalar_valueerror_alt_sinifi(self):
        assert issubclass(json_parse.JSONNumberOutOfRange, ValueError)
        assert issubclass(json_parse.JSONNestingTooDeep, ValueError)


class TestF04F12UcTipKapilari:
    """ÖNCE: her vaka HTTP 500 + ham Python metni (fuzz tam koşusu)."""

    def test_f04_advanced_analysis_cooling_type(self, istemci):
        govde = {'motor_data': {'chamber_pressure': 30.0,
                                'chamber_temperature': 3000.0,
                                'chamber_diameter': 0.12,
                                'chamber_length': 0.4, 'burn_time': 10.0,
                                'mdot_total': 1.2},
                 'analysis_types': ['heat_transfer'],
                 'material_type': 'steel', 'wall_thickness': 0.005,
                 'cooling_type': {'a': 1}}
        g = _json_400(_gonder(istemci, '/api/advanced-analysis', govde))
        assert g['invalid_fields'][0]['field'] == 'cooling_type'

    def test_f05_flight_vehicle_results(self, istemci):
        govde = {'source': 'results', 'motor_type': 'hybrid',
                 'results': '../../../../etc/passwd'}
        g = _json_400(_gonder(istemci, '/api/flight-vehicle', govde))
        assert g['invalid_fields'][0] == {'field': 'results',
                                          'reason': 'not_an_object',
                                          'received_type': 'str'}

    def test_f06_get_fuel_properties(self, istemci):
        g = _json_400(_gonder(istemci, '/api/get-fuel-properties',
                              {'fuel_type': [1, 2], 'temperature': 2000}))
        assert g['invalid_fields'][0]['field'] == 'fuel_type'
        assert 'NASA CEA' not in g['message']

    def test_f07_find_optimum_of(self, istemci):
        govde = {'motor_type': 'hybrid', 'oxidizer': 'n2o',
                 'fuel': {'a': 1}, 'chamber_pressure': 20.0}
        g = _json_400(_gonder(istemci, '/api/find-optimum-of', govde))
        assert g['invalid_fields'][0]['field'] == 'fuel'

    def test_f08_bolted_joint_sonsuz_civata(self, istemci):
        govde = ('{"pressure_bar": 40.0, "seal_diameter_mm": 100.0, '
                 '"bolt_count": 1e999, "member_material": "aluminum_6061"}')
        g = _json_400(_gonder(istemci, '/api/bolted-joint', govde))
        assert 'bolt_count' in g['error']

    @pytest.mark.parametrize('yol', ['/api/analysis/combustion-stability',
                                     '/api/combustion-stability'])
    def test_f09_mod_yankisi_kati_json(self, istemci, yol):
        g = _json_400(_gonder(istemci, yol, '{"mode": NaN}'))
        assert g['invalid_fields'][0]['submitted'] is None

    @pytest.mark.parametrize('alan,deger', [('analysis_results', 'metin'),
                                            ('charts', 5)])
    def test_f10_export_pdf(self, istemci, alan, deger):
        govde = {'motor_data': {'motor_type': 'hybrid', 'motor_name': 'BARE',
                                'thrust': 1000.0, 'burn_time': 5.0},
                 'analysis_results': {}, 'charts': []}
        govde[alan] = deger
        g = _json_400(_gonder(istemci, '/api/export-pdf/complete', govde))
        assert g['invalid_fields'][0]['field'] == alan

    def test_f11_export_xlsx_uzun_ad(self, istemci):
        govde = {'filename': 'A' * 300,
                 'sheets': [{'name': 'S', 'headers': ['a'], 'rows': [[1]]}]}
        g = _json_400(_gonder(istemci, '/api/export-xlsx', govde))
        assert g['invalid_fields'][0]['field'] == 'filename'

    def test_f11_propellant_uzun_ad(self, istemci):
        govde = {'propellant_type': 'oxidizer', 'propellant_name': 'A' * 300}
        g = _json_400(_gonder(istemci, '/api/get-propellant-properties',
                              govde))
        assert g['invalid_fields'][0]['field'] == 'propellant_name'

    def test_f11_chart_pdf_uzun_baslik(self):
        """Görünüm doğrudan çağrılır: bu uç ürün yüzünden hiç çağrılmıyor
        (test_d18 P13B2-08 envanteri); HTTP üzerinden sınamak onu 'yalnız
        testin tanımladığı uç' borcuna çevirirdi. Fuzz düzeneği ucu HTTP
        üzerinden zaten sınıyor (``tools/fuzz_api.py``)."""
        govde = {'chart_data': '{"data":[],"layout":{}}',
                 'chart_title': 'A' * 300, 'motor_name': 'T'}
        with app_module.app.test_request_context(
                method='POST', json=govde, headers={'Host': SELF_HOST}):
            yanit, kod = app_module.export_chart_as_pdf()
        assert kod == 400
        g = yanit.get_json()
        assert g['invalid_fields'][0]['field'] == 'chart_title'

    @pytest.mark.parametrize('deger', ["'; DROP TABLE t;--", {'a': 1}])
    def test_f12_thermal_protection(self, istemci, deger):
        govde = {'mode': 'ablative', 'material': 'silica_phenolic',
                 'design_margin': deger, 'burn_time_s': 10,
                 'h_gas_W_m2K': 3000, 'T_recovery_K': 3200,
                 'q_net_W_m2': 2000000.0}
        g = _json_400(_gonder(istemci, '/api/thermal-protection', govde))
        assert g['invalid_fields'][0]['field'] == 'design_margin'

    def test_f12_dizi_aki_hala_gecer(self):
        assert app_module._TP_FIELD_TYPES['q_net_W_m2'] == 'number_or_array'
        assert app_module._TP_FIELD_TYPES['store_history'] is None

    def test_f15_kararlilik_tasmasi_422(self, istemci):
        govde = {'mode': 'chug', 'dp_ratio_j': 0.2, 'tau_s': 0.001,
                 'tau_c_s': 1e308}
        g = _json_400(_gonder(istemci, '/api/analysis/combustion-stability',
                              govde), kod=422)
        assert g['error'] == 'not_numerically_evaluable'


# ---------------------------------------------------------------------------
# 4) İş uçları (``hrma/api_*.py``): derinlik tavanı ve biçim kapısı (3.1.0, E11)
# ---------------------------------------------------------------------------
# ÖNCE (23 Ara 2026, 16 uca 1701 istek): 8 uçta 10 seçim alanına liste ya da
# nesne yazılınca HTML 500 (``unhashable type``). Fuzz bunu 1000 düzeylik
# gövdeyle bulmuştu; tek düzeylik ``{"a": 1}`` de aynı sonucu veriyordu.

def _is_uclari():
    """(kural, modül) — görünümü ``hrma.api_*`` olan, gövde alan her uç."""
    uygulama = app_module.app
    return sorted(
        (kural.rule, uygulama.view_functions[kural.endpoint].__module__)
        for kural in uygulama.url_map.iter_rules()
        if 'POST' in kural.methods
        and uygulama.view_functions[kural.endpoint].__module__.startswith(
            app_module._api_govde.JOB_MODULE_PREFIX))


#: Gövdesini okumayan iş uçları: iptal yalnız adresteki kimliğe bakar.
IPTAL_SONEKI = '/cancel'


class _SurecAcmayanIs:
    """``ProcessJob`` yerine: bitmiş görünen, süreç açmayan iş. Sınanan şey
    uçların girdi kapısıdır; hesap burada koşmaz."""
    state = 'done'

    def __init__(self, _hedef, _girdi=None, *, timeout_s=None, **_):
        self.timeout_s = timeout_s

    def report(self):
        return {'state': self.state, 'elapsed_s': 0.0, 'progress': None,
                'timeout_s': self.timeout_s, 'peak_memory_bytes': None,
                'message': None}

    def progress(self):
        return None

    def wait(self, *_):
        return True

    def cancel(self):
        return False

    def result(self):
        return {'result': {'status': 'ok', 'feasible': []},
                'http_status': 200, 'interferences': []}


@pytest.fixture(scope='module')
def is_tohumlari():
    """Her iş ucunun geçerli gövdesi; motorlar ürünün kendi uçlarından."""
    from tests.test_v310_api_jet3b import istek
    from tests.test_v310_api_kararlilik import BASLATMA
    from tests.test_v310_api_yanma import PORT
    istemci, motor, girdi = app_module.app.test_client(), {}, {}
    for tur, yol in (('hybrid', '/calculate'), ('solid', '/calculate_solid'),
                     ('liquid', '/calculate_liquid')):
        girdi[tur] = json.loads((ROOT / 'tests' / 'ui' / 'veri'
                                 / f'govde_{tur}.json').read_text('utf-8'))
        r = istemci.post(yol, json=girdi[tur], headers={'Host': SELF_HOST})
        assert r.status_code == 200, r.get_data()[:200]
        motor[tur] = r.get_json()
    sivi, kati = motor['liquid'], motor['solid']
    kimlik = sivi['identity']
    jet = istek(sivi, 'liquid', duration='standard')
    pompa = {'motor_data': sivi, 'motor_type': 'liquid', 'mount': {},
             'source_identity': kimlik}
    return {
        '/api/parametric-sweeps': {
            'motor_type': 'solid', 'request': girdi['solid'],
            'axes': [{'field': 'chamber_pressure', 'start': 30, 'end': 50,
                      'steps': 3}],
            'hold': None, 'limits': None, 'source_identity': kati['identity']},
        '/api/analysis-jobs': {
            'kind': 'flow3d', 'source_identity': kimlik,
            'request': dict(jet['request'], domain='full', model='inviscid')},
        '/api/stress-jobs/parts': {'motor_type': 'solid', 'results': kati},
        '/api/stress-jobs': {
            'part': 'flange', 'level': 'coarse', 'motor_type': 'solid',
            'results': kati, 'inputs': {}, 'plan_signature': 'eski'},
        '/api/stress-results': {'source_identity': kimlik},
        '/api/stress-results/<name>/open': {'source_identity': kimlik},
        '/api/cad/assembly': {
            'motor_type': 'liquid', 'motor_data': sivi, 'injector': {},
            'mount': {}, 'extra_groups': False, 'reuse': False,
            'project_name': 'a'},
        '/api/combustion-jobs': {'request': PORT, 'source_identity': kimlik},
        '/api/tasarim-uzayi': {
            'requirement': {
                'ambient_pressure_bar': 1.01325, 'safety_factor': 2.0,
                'thrust_n': 1300.0, 'burn_time_s': 2.3,
                'motor_classes': ['solid'], 'propellants': ['kndx']},
            'stage': 'wide', 'architectures': None, 'start_points': None,
            'objectives': None, 'weights': None, 'seed': 1},
        '/api/tasarim-uzayi/<job_id>/motor': {'candidate_id': 'yok'},
        '/api/stability-jobs': {
            'analysis': 'transient', 'motor_type': 'liquid', 'results': sivi,
            'inputs': dict(BASLATMA), 'source_identity': kimlik},
        '/api/chamber-flow-jobs': {
            'results': sivi, 'level': 'coarse', 'time_point': 'start',
            'schmidt': 0.7},
        '/api/plume-jobs/estimate': jet, '/api/plume-jobs': jet,
        '/api/turbopump-design': pompa,
        '/api/cycle-graph': {'motor_data': sivi},
        '/api/turbopump-design/jobs': dict(pompa, weigh_solids=False),
        # Aktarım ve hibrit tane (B26, B22). ``generated_at``,
        # ``source_identity`` ve ``status`` iş sürecinin kendi yükünün
        # adlarıdır: istemciden gelirse de sunucuyu düşürmemelidir.
        '/api/cae-transfer/options': {'motor_type': 'solid', 'results': kati},
        '/api/cae-transfer': {
            'motor_type': 'solid', 'results': kati,
            'models': ['wall_structural'], 'formats': ['abaqus'], 'unit': 'm',
            'motor_name': 'a', 'saved': None,
            'wall_requests': {'structural': {'motor_results': kati}},
            'generated_at': None, 'source_identity': kati['identity']},
        '/api/hybrid-grain': {
            'kind': 'ports', 'motor': motor['hybrid'],
            'options': {'of_basis': 'initial', 'residual_web_mm': None,
                        'shapes': {'single_circular': {}}},
            'source_identity': motor['hybrid']['identity'], 'status': None},
    }


@pytest.fixture
def is_istemcisi(istemci, monkeypatch, tmp_path):
    """Süreç açmayan istemci; iş kayıtları ve geçici dizin sınamaya özel."""
    import tempfile
    from hrma.utils import job_process
    gercek = job_process.ProcessJob
    for ad, modul in list(sys.modules.items()):
        if not ad.startswith('hrma'):
            continue
        if getattr(modul, 'ProcessJob', None) is gercek:
            monkeypatch.setattr(modul, 'ProcessJob', _SurecAcmayanIs)
        if ad.startswith(app_module._api_govde.JOB_MODULE_PREFIX):
            for kayit in ('_jobs', '_isler', '_entries'):
                if isinstance(getattr(modul, kayit, None), dict):
                    monkeypatch.setattr(modul, kayit, {})
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    return istemci


def _alan_yollari(govde):
    """Üst düzey alanlar + seçim taşıyan alt nesnelerin alanları."""
    for ad, deger in govde.items():
        yield (ad,)
        if ad in ('request', 'inputs', 'mount', 'motor', 'requirement') \
                and isinstance(deger, dict):
            yield from ((ad, ic) for ic in deger)


def _degistir(govde, yol, deger):
    govde = dict(govde)
    govde[yol[0]] = (deger if len(yol) == 1
                     else _degistir(govde[yol[0]], yol[1:], deger))
    return govde


def _adres(kural):
    return kural.replace('<name>', 'yok').replace('<job_id>', 'yok')


class TestIsUclariBicimKapisi:

    #: Yanlış biçimler; derin olan ayrıştırıcının sınırının altındadır.
    BICIMLER = {'nesne': {'a': 1}, 'liste': [1], 'ic_liste': [[1]],
                'nesne_listesi': [{'a': {}}], 'metin': 'abc', 'dogru': True,
                'sayi': 3}

    def test_her_is_ucunun_tohumu_var(self, is_tohumlari):
        """Yeni uç tohumsuz giremez: tohumu olmayan uç taranmamış demektir."""
        govdeli = {k for k, _ in _is_uclari() if not k.endswith(IPTAL_SONEKI)}
        assert govdeli == set(is_tohumlari)

    def test_okunan_her_ust_alan_tohumda(self, is_tohumlari):
        """Uç modülünün gövdeden okuduğu ad hiçbir tohumda yoksa o alan
        taranmıyordur. Adlar kaynaktan (``body.get('x')``, ``body['x']``)."""
        import ast
        eksik = {}
        for modul in sorted({m for _, m in _is_uclari()}):
            agac = ast.parse(pathlib.Path(
                sys.modules[modul].__file__).read_text('utf-8'))
            okunan = set()
            for d in ast.walk(agac):
                if isinstance(d, ast.Call) and isinstance(
                        d.func, ast.Attribute) and d.func.attr == 'get' \
                        and getattr(d.func.value, 'id', '') == 'body' \
                        and d.args and isinstance(d.args[0], ast.Constant):
                    okunan.add(d.args[0].value)
                elif isinstance(d, ast.Subscript) and getattr(
                        d.value, 'id', '') == 'body' and isinstance(
                        d.slice, ast.Constant):
                    okunan.add(d.slice.value)
            tohumlu = {ad for kural, m in _is_uclari() if m == modul
                       for yol in _alan_yollari(is_tohumlari.get(kural, {}))
                       for ad in yol}
            if okunan - tohumlu:
                eksik[modul] = sorted(okunan - tohumlu)
        assert not eksik, eksik

    def test_yanlis_bicim_hicbir_iste_500_vermez(self, is_istemcisi,
                                                 is_tohumlari):
        """Her alan × her biçim. 501 (çekirdek kurulu değil) ve 503 (meşgul)
        ucun kendi adlı yanıtıdır, arıza değildir."""
        bulgu, sayi = [], 0
        for kural, tohum in is_tohumlari.items():
            for yol in _alan_yollari(tohum):
                for ad, deger in self.BICIMLER.items():
                    r = _gonder(is_istemcisi, _adres(kural),
                                _degistir(tohum, yol, deger))
                    sayi += 1
                    if r.status_code == 500 or not r.is_json:
                        bulgu.append((kural, '.'.join(yol), ad,
                                      r.status_code))
        assert sayi > 1000, sayi
        assert not bulgu, bulgu

    @pytest.mark.parametrize('kural,alan', [
        ('/api/parametric-sweeps', 'motor_type'),
        ('/api/stress-jobs/parts', 'motor_type'),
        ('/api/combustion-jobs', 'request.level'),
        ('/api/chamber-flow-jobs', 'level'),
        ('/api/plume-jobs', 'request.level'),
        ('/api/plume-jobs', 'request.duration'),
        ('/api/cae-transfer', 'motor_type'),
        ('/api/hybrid-grain', 'kind')])
    def test_ret_alani_adiyla_soyler(self, is_istemcisi, is_tohumlari, kural,
                                     alan):
        g = _json_400(_gonder(is_istemcisi, kural, _degistir(
            is_tohumlari[kural], tuple(alan.split('.')), {'a': 1})))
        assert (g['error'], g['field']) == ('invalid_input', alan)
        assert g['invalid_fields'] == [{
            'field': alan, 'reason': 'not_a_single_value',
            'received_type': 'dict'}]

    @pytest.mark.parametrize('alan,deger,ret', [
        ('architectures', [['x']], 'architectures[0]'),
        ('objectives', ['isp_s', {}], 'objectives[1]'),
        ('start_points', [{}, 3], 'start_points[1]')])
    def test_liste_ogesi_adiyla(self, is_istemcisi, is_tohumlari, alan, deger,
                                ret):
        yol = '/api/tasarim-uzayi'
        g = _json_400(_gonder(is_istemcisi, yol, dict(
            is_tohumlari[yol], **{alan: deger})))
        assert g['field'] == ret

    @pytest.mark.parametrize('kural,kap', [
        ('/api/chamber-flow-jobs', ('results',)),
        ('/api/plume-jobs', ('motor', 'results')),
        ('/api/turbopump-design/jobs', ('motor_data',))])
    def test_bozuk_motor_blogu_adiyla(self, is_istemcisi, is_tohumlari,
                                      kural, kap):
        """Motor yanıtının bozuk kopyası: blok metin ya da liste. Oda içi
        akış ve jet uçları burada 500 veriyordu (2784 istek, 12 vaka)."""
        bloklar = app_module._api_govde.RESULT_OBJECTS
        for ad in (*bloklar, 'port_count'):
            for bozuk in ('abc', [1]):
                g = _json_400(_gonder(is_istemcisi, kural, _degistir(
                    is_tohumlari[kural], (*kap, ad), bozuk)))
                assert g['field'] == '.'.join((*kap, ad))
        # Hibritte motor bir düzey içeridedir; boş blok (``null``) ret değildir.
        kapi = app_module._api_govde.shape_error
        ic = {'results': {'motor': {'port_history': [1]}}}
        assert kapi(ic)[0]['field'] == 'results.motor.port_history'
        assert kapi({'results': {'motor': dict.fromkeys(bloklar)}}) is None

    def test_urunun_kendi_motorlari_kapidan_gecer(self, is_tohumlari):
        for kural, tohum in is_tohumlari.items():
            assert app_module._api_govde.shape_error(tohum) is None, kural

    def test_kapi_yeni_uca_kendiliginden_uygulanir(self):
        """Kapı kayıt istemez: ``hrma.api_*`` modülündeki her görünüm
        kapsamdadır, öteki görünümler değildir."""
        def yeni_uc():
            """yarın yazılacak uç"""
        yeni_uc.__module__ = 'hrma.api_yarin'
        ret = app_module._api_govde.job_body_refusal(yeni_uc, {'level': []})
        assert ret is not None and ret[1] == 400
        yeni_uc.__module__ = 'hrma.app'
        assert app_module._api_govde.job_body_refusal(
            yeni_uc, {'level': []}) is None


def test_montaj_ucu_hatali_istekte_cad_cekirdegini_yuklemez():
    """``/api/cad/assembly``e gelen ilk istek build123d'yi sunucu sürecine
    yüklüyordu: boş ``extra_groups`` reddi 5,7 s sürdü (fuzz süre kâhini).
    Taze süreçte sınanır; ölçüt süre değil, yüklenen modüldür."""
    kod = (
        "import json, sys\n"
        "import hrma.app as m\n"
        "c = m.app.test_client()\n"
        "out = []\n"
        "for g in ({'extra_groups': ''}, {'motor_type': 'jet'},\n"
        "          {'motor_type': 5}, {'motor_type': ' Solid '},\n"
        "          {'motor_type': 'solid', 'injector': [1]}):\n"
        "    r = c.post('/api/cad/assembly', json=g,\n"
        "               headers={'Host': '127.0.0.1'})\n"
        "    out.append([r.status_code, (r.get_json() or {}).get('error')])\n"
        "print('SONUC' + json.dumps([out, 'build123d' in sys.modules]))\n")
    p = subprocess.run([sys.executable, '-c', kod], cwd=ROOT,
                       env=_child_env(), capture_output=True, text=True,
                       timeout=300)
    satir = [x for x in p.stdout.splitlines() if x.startswith('SONUC')]
    assert satir, p.stderr[-800:]
    yanit, yuklu = json.loads(satir[-1][5:])
    assert [k for k, _ in yanit[:3]] == [422] * 3
    assert {h for _, h in yanit[:3]} == {'invalid_motor_type'}
    # Tanınan tür (boşluk ve büyük harf dâhil) tür denetiminden geçer.
    assert yanit[3][0] == 422 and yanit[3][1] != 'invalid_motor_type'
    assert yanit[4] == [422, 'invalid_export_inputs']
    assert not yuklu, 'hatalı istek CAD çekirdeğini sunucuya yükledi'


class TestDerinlikTavani:
    """Ayrıştırıcının geçirdiği ama Python'un gezemediği derinlik (1000)."""

    @staticmethod
    def _govde_alan_kurallar():
        kapisiz = app_module._NON_JSON_BODY_ENDPOINTS
        return sorted({
            (k.rule, m) for k in app_module.app.url_map.iter_rules()
            for m in ('POST', 'PUT', 'PATCH') if m in k.methods
            and k.endpoint not in kapisiz})

    def test_kayitli_her_uc_1000_duzeyi_adiyla_reddeder(self, istemci):
        """Uç listesi uygulamadan okunur: yarın eklenen uç da sınanır."""
        kurallar = self._govde_alan_kurallar()
        assert len(kurallar) > 80, len(kurallar)
        govde = fuzz._deep_text(fuzz.DEEP_JSON_LEVELS, 'dict')
        import re
        kacan = []
        for kural, metod in kurallar:
            r = istemci.open(re.sub(r'<[^>]+>', '1', kural), method=metod,
                             data=govde, content_type='application/json',
                             headers={'Host': SELF_HOST})
            hata = (r.get_json(silent=True) or {}).get('error')
            if (r.status_code, hata) != (400, 'json_nesting_too_deep'):
                kacan.append((kural, metod, r.status_code, hata))
        assert not kacan, kacan

    @pytest.mark.parametrize('yol', ['/api/import/ork',
                                     '/api/import/motor-file',
                                     '/api/projects/save'])
    def test_kendi_boyut_kapili_uc_buyuk_govdede_de_reddeder(self, istemci,
                                                             yol):
        """Gövde kapısının okumadığı > 1 MiB gövde ``app.json``dan geçer."""
        dolgu = 'x' * app_module._JSON_BODY_GATE_MAX_BYTES
        govde = '{"dolgu": "%s", "derin": %s}' % (
            dolgu, fuzz._deep_text(fuzz.DEEP_JSON_LEVELS, 'dict'))
        g = _json_400(_gonder(istemci, yol, govde))
        assert isinstance(g.get('error'), str) and g['error']

    @pytest.mark.parametrize('tur', ['list', 'dict'])
    def test_sinirin_iki_yani(self, tur):
        """Tavan düzeyinde gövde okunur, bir fazlası okunmaz."""
        sinir = app_module.JSON_BODY_MAX_DEPTH
        oku = app_module.app.json.loads
        assert oku(fuzz._deep_text(sinir, tur))
        with pytest.raises(json_parse.JSONNestingTooDeep):
            oku(fuzz._deep_text(sinir + 1, tur))

    def test_mesru_govdeler_tavanin_cok_altinda(self, is_tohumlari):
        """En derin meşru gövde (motor yanıtını taşıyan iş isteği) tavanın
        yarısını bile bulmaz; tavan ürünün kendi istemcisini kesemez."""
        yarim = app_module.JSON_BODY_MAX_DEPTH // 2
        for kural, tohum in is_tohumlari.items():
            assert not app_module._json_too_deep(tohum, yarim), kural
