"""ÖH V308 CAD-CV1 — CAD montaj planı şema v2 (``hrma.cad_assembly.v2``).

Tasarım: ``docs/tasarim/cad-v2/B1_tasarim.md`` §2 (TEK KAYNAK), kart B3 CV-1.
Kanıt: ``docs/scofield/raw/OH/V308/cad-cv1/`` (RAPOR, ters mutasyon).

Bekçiler:
  * üst alanlar (``schema_version``, ``rules_version``, ``source_result_id``,
    ``units``, ``sources{}``, ``geometry_signature``);
  * parça kaydı (``class``, ``load_bearing``, ``face_tags``, ``volume_mm3``);
  * kaynak türleri ``standard`` / ``typical`` ve ``TYPICAL_VALUES``;
  * ``reason_code`` sözlüğü; L06 ve ``checks.channel_fit`` çözücünün
    ``cooling_system.channel_count_fit``ini OKUR (bayat "kodda yok" metni yok);
  * D1-D6 değişmezleri (D5: ``PYTHONHASHSEED`` 0 / 1 / rastgele);
  * ``hrma.constants.CAD_LIMITS`` (aralıklar tanımlandıkları yerden; aşım
    adlı ret, istek değeri yansıtılmaz).

Örnek gövdeler UYGULAMANIN FORM yolundan üretilir (``test_cad_montaj_a1``
deseni) ve motor başına YALNIZ gerekince hesaplanır. Bu dosya docs/ kanıtı
OKUMAZ.
"""

import copy
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest

from hrma.export import motor_assembly as ma
from hrma.export.motor_assembly import (AssemblyPlanError, CadLimitError,
                                        PlanInvariantError, build_plan,
                                        check_invariants, validate_geometry)

from hrma.constants import MOTOR_TYPES

KOK = pathlib.Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Düzenek: FORM yolu, motor başına tembel
# ---------------------------------------------------------------------------
def _form_yaniti(c, yol, m):
    """Örneğin FORM yolu yanıtı (``test_cad_montaj_a1._form_yaniti`` ile aynı
    sözleşme; ``yol`` çağrı yerinde LİTERAL — rota tarayıcısı)."""
    from tests.support.form_defaults import form_yuku
    from tests.test_example_projects import (ENDPOINTS, HEADERS,
                                             load_example_doc)
    assert yol == ENDPOINTS[m], (m, yol, ENDPOINTS[m])
    alanlar = load_example_doc(m)['inputs']['fields']
    r = c.post(yol, json=form_yuku(m, alanlar), headers=HEADERS)
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    g = r.get_json()
    assert 'error' not in g, g.get('error')
    return g


class _Yanitlar(dict):
    """Motor başına yanıt; yalnız istenince hesaplanır (ters mutasyon
    koşuları tek motora dokunur)."""

    def __missing__(self, m):
        from hrma.app import app
        c = app.test_client()
        if m == 'hybrid':
            y = _form_yaniti(c, '/calculate', 'hybrid')
        elif m == 'solid':
            y = _form_yaniti(c, '/calculate_solid', 'solid')
        elif m == 'liquid':
            y = _form_yaniti(c, '/calculate_liquid', 'liquid')
        else:
            raise KeyError(m)
        self[m] = y
        return y


@pytest.fixture(scope='module')
def yanitlar():
    return _Yanitlar()


def _govde(yanitlar, m):
    """İhraç ucunun aldığı gövde + (hibritte) enjektör paneli."""
    y = yanitlar[m]
    if m == 'hybrid':
        return copy.deepcopy(y['motor']), copy.deepcopy(y.get('injector'))
    return copy.deepcopy(y['motor_geometry']), None


def _plan(yanitlar, m):
    g, inj = _govde(yanitlar, m)
    return build_plan(g, m, injector=inj)


def _govde_inj(yanitlar, m):
    """``check_invariants`` için gövde (enjektör paneli içine konmuş)."""
    g, inj = _govde(yanitlar, m)
    if inj is not None:
        g.setdefault('injector', inj)
    return g


def _parca(plan, pid):
    return next(p for p in plan['parts'] if p['id'] == pid)


def _cizilmeyen(plan, pid):
    return next(n for n in plan['not_modelled'] if n['id'] == pid)


HEX16 = re.compile(r'^[0-9a-f]{16}$')


# ---------------------------------------------------------------------------
# Kalem 1 — üst alanlar
# ---------------------------------------------------------------------------
class TestUstAlanlar:
    @pytest.mark.parametrize('m', MOTOR_TYPES)
    def test_ust_alanlar(self, yanitlar, m):
        from hrma import __version__
        p = _plan(yanitlar, m)
        assert p['schema'] == 'hrma.cad_assembly.v2'
        assert re.fullmatch(r'\d+\.\d+\.\d+', p['schema_version'])
        assert p['schema_version'] == ma.SCHEMA_VERSION
        assert HEX16.match(p['rules_version'])
        assert p['rules_version'] == ma.rules_version()
        assert p['source_result_id'] is None
        assert 'H1-d' in p['source_result_id_reason']
        assert p['units'] == {'length': 'mm', 'angle': 'deg', 'mass': 'kg',
                              'pressure': 'bar', 'temperature': 'K'}
        assert 'unit' not in p          # v1 alanı v2'de ``units``
        assert p['hrma_version'] == __version__
        assert p['generator'] == ma.GENERATOR_ID
        assert HEX16.match(p['plan_signature'])
        assert HEX16.match(p['geometry_signature'])
        assert isinstance(p['sources'], dict) and p['sources']

    def test_kural_surumu_kurala_duyarli_sekle_degil(self, yanitlar,
                                                     monkeypatch):
        # Tipik değer tablosu değişirse rules_version ve plan_signature
        # değişir; şekil aynı kaldığı için geometry_signature SABİT (B1 §2.2).
        taban = _plan(yanitlar, 'liquid')
        yeni = copy.deepcopy(ma.TYPICAL_VALUES)
        yeni['EDGE_BREAK_CHAMFER']['value_mm'] = 0.6
        monkeypatch.setattr(ma, 'TYPICAL_VALUES', yeni)
        p = _plan(yanitlar, 'liquid')
        assert p['rules_version'] != taban['rules_version']
        assert p['plan_signature'] != taban['plan_signature']
        assert p['geometry_signature'] == taban['geometry_signature']

    def test_kural_sayisi_tanim_yerinden(self, monkeypatch):
        # ASSUMED kuralının SAYISI tanımlandığı modülden okunur: sabit
        # değişince sürüm değişir (künye metni aynı kalsa bile).
        from hrma.export import step_export as se
        taban = ma.rules_version()
        monkeypatch.setattr(se, 'INJECTOR_RING_RADIUS_FRACTIONS', (0.71, 0.38))
        assert ma.rules_version() != taban


# ---------------------------------------------------------------------------
# Kalem 2 — parça kaydı
# ---------------------------------------------------------------------------
class TestParcaKaydi:
    @pytest.mark.parametrize('m', MOTOR_TYPES)
    def test_sinif_yuk_hacim(self, yanitlar, m):
        p = _plan(yanitlar, m)
        katalog = {k[0]: k[4] for k in ma.PART_CATALOG[m]}
        for q in p['parts']:
            assert q['class'] == katalog[q['id'].split('-')[0]], q['id']
            assert q['class'] in ma.PART_CLASSES
            assert q['load_bearing'] is (q['class'] != 'appearance')
            assert q['volume_mm3'] == ma.part_volume_mm3(q)
            assert q['volume_mm3'] > 0.0
        for n in p['not_modelled']:
            assert n['class'] == katalog[n['id'].split('-')[0]], n['id']

    @pytest.mark.parametrize('m', MOTOR_TYPES)
    def test_kenar_etiketi_her_kenarda(self, yanitlar, m):
        for q in _plan(yanitlar, m)['parts']:
            geo = q['geometry']
            # Eğri profilde etiket kenar parçası başınadır (B1 §2.4).
            assert len(geo['edge_tags']) == len(
                geo['segments'] if geo['kind'] == 'revolve_curve'
                else geo['profile_rz_mm'])
            yuz = {}
            for i, et in enumerate(geo['edge_tags']):
                for e in et:
                    yuz.setdefault(e, []).append(i)
            assert q['face_tags'] == yuz

    @pytest.mark.parametrize('m', MOTOR_TYPES)
    def test_sifir_bosluklu_temas_karsilikli_mating(self, yanitlar, m):
        # Beyan edilen ve ÖLÇÜLEN sıfır boşluklu her yüz teması, iki parçada
        # da karşılıklı MATING_ etiketi olarak görünür (veriden türeyen etiket).
        p = _plan(yanitlar, m)
        cizilen = {q['id']: q for q in p['parts']}
        sayac = 0
        for c in p['contacts']:
            if c['a'] not in cizilen or c['b'] not in cizilen:
                continue
            if c['ok'] is not True or c['gap_mm'] != 0.0:
                continue
            assert 'MATING_' + c['b'] in cizilen[c['a']]['face_tags'], c
            assert 'MATING_' + c['a'] in cizilen[c['b']]['face_tags'], c
            sayac += 1
        assert sayac >= 2

    @pytest.mark.parametrize('m, kasa, lule', [('hybrid', 'H01', 'H10'),
                                               ('solid', 'S01', 'S09'),
                                               ('liquid', 'L05', 'L10')])
    def test_basinc_ve_sicak_gaz_yuzleri(self, yanitlar, m, kasa, lule):
        p = _plan(yanitlar, m)
        k = _parca(p, kasa)
        # Kasa deliği (kenar 0: r = rc) iç basınç taşır.
        assert 'INNER_PRESSURE' in k['geometry']['edge_tags'][0]
        # Hibritte delik tane ve astarlarla tamamen örtülü: sıcak gaz yok,
        # basınç örtüden iletilir.
        assert ('HOT_GAS' in k['geometry']['edge_tags'][0]) is (m != 'hybrid')
        # Lülenin iç konturunun her kenar parçası gaz yolunda, başkası değil:
        # iç kontur çıkış doğrusuna kadar olan parçalardır.
        q = _parca(p, lule)
        seg = q['geometry']['segments']
        x_cikis = max(x for s in seg for x, _r in s['points'])
        cikis = next(i for i, s in enumerate(seg) if s['type'] == 'line'
                     and {n[0] for n in s['points']} == {x_cikis})
        assert q['face_tags']['HOT_GAS'] == q['face_tags']['INNER_PRESSURE']
        assert q['face_tags']['HOT_GAS'] == list(range(cikis))

    def test_etiket_kurali_birim(self):
        # İki dikdörtgen ortak kenar: karşılıklı MATING; gaz bölgesi yok
        # (kasa çizilmedi) -> HOT_GAS / INNER_PRESSURE yok.
        k = ma._Kurucu('solid')
        k.parca('S02', ma._dikdortgen(-3.0, 0.0, 0.0, 6.0), {})
        k.parca('S01', ma._dikdortgen(0.0, 10.0, 5.0, 6.0), {})
        ma._yuz_etiketleri(k, 1e-3)
        a, b = k.parts
        assert a['face_tags'] == {'MATING_S01': [1]}
        assert b['face_tags'] == {'MATING_S02': [3]}


# ---------------------------------------------------------------------------
# Kalem 3 — kaynak türleri, TYPICAL_VALUES
# ---------------------------------------------------------------------------
class TestKaynakTurleri:
    def test_typical_tablosu_kunyeli_ve_yuksuz(self):
        assert set(ma.TYPICAL_VALUES) == {'EDGE_BREAK_CHAMFER',
                                          'OUTER_CORNER_FILLET'}
        for ad, s in ma.TYPICAL_VALUES.items():
            assert s['value_mm'] > 0.0, ad
            assert s['citation'] and 'ISO 13715' in s['citation']
            assert s['confidence'] == 'page_not_verified'
            assert s['text'].endswith('not used in any load calculation')

    def test_standard_ve_typical_adli(self):
        with pytest.raises(AssemblyPlanError):
            ma._dim(13.0, 'standard', ref='ISO_4014')   # tablo yok (CV-3)
        with pytest.raises(AssemblyPlanError):
            ma._dim(0.5, 'typical', ref='YOK')
        d = ma._dim(0.5, 'typical', ref='EDGE_BREAK_CHAMFER')
        assert d['source'] == {'kind': 'typical',
                               'typical': 'EDGE_BREAK_CHAMFER'}
        assert set(ma.SOURCE_KINDS) >= {'standard', 'typical'}

    def test_ek_parcada_typical_kalinlik_reddedilir(self, yanitlar):
        g, _inj = _govde(yanitlar, 'liquid')
        ek = [{'group': '70_test', 'parts': [{
            'id': 'X01', 'name': 'probe', 'role': 'case',
            'class': 'pressure_boundary',
            'geometry': {'kind': 'revolve',
                         'profile_rz_mm': [[2000, 0], [2010, 0], [2010, 5],
                                           [2000, 5]]},
            'dims': {'thickness_mm': {'value': 0.5, 'source': {
                'kind': 'typical', 'typical': 'EDGE_BREAK_CHAMFER'}}}}]}]
        with pytest.raises(AssemblyPlanError):
            build_plan(g, 'liquid', extra_groups=ek)
        # Görünüş parçasında (yük taşımaz) aynı tipik değer geçer (D2).
        ek[0]['parts'][0]['class'] = 'appearance'
        ek[0]['parts'][0]['dims'] = {'chamfer_mm': ek[0]['parts'][0][
            'dims']['thickness_mm']}
        p = build_plan(g, 'liquid', extra_groups=ek)
        x = _parca(p, 'X01')
        assert x['load_bearing'] is False
        assert x['dims']['chamfer_mm']['source']['kunye_id'] == \
            'typical:EDGE_BREAK_CHAMFER'
        assert p['sources']['typical:EDGE_BREAK_CHAMFER']['text'] == \
            ma.TYPICAL_VALUES['EDGE_BREAK_CHAMFER']['text']


    def test_ek_parca_bicimi_ve_cagiranin_sozlugu(self, yanitlar):
        # Bozuk profil (negatif yarıçap) çağıranın BİÇİM hatasıdır; geçerli
        # ek parçanın sözlüğü plan kurulurken DEĞİŞTİRİLMEZ (künye kimliği
        # ve kenar etiketleri kopyaya yazılır).
        g, _inj = _govde(yanitlar, 'liquid')
        ek = [{'group': '70_test', 'parts': [{
            'id': 'X02', 'name': 'probe', 'role': 'feed',
            'geometry': {'kind': 'revolve',
                         'profile_rz_mm': [[2000, -1], [2010, 0], [2010, 5],
                                           [2000, 5]]},
            'dims': {}}]}]
        with pytest.raises(AssemblyPlanError):
            build_plan(g, 'liquid', extra_groups=ek)
        ek[0]['parts'][0]['geometry']['profile_rz_mm'][0] = [2000, 0]
        ek[0]['parts'][0]['dims'] = {'length_mm': {'value': 10.0, 'source': {
            'kind': 'assumed', 'rule': 'TEST'}}}
        once = copy.deepcopy(ek)
        p = build_plan(g, 'liquid', extra_groups=ek)
        assert ek == once
        x = _parca(p, 'X02')
        assert x['class'] is None and x['load_bearing'] is True
        assert x['dims']['length_mm']['source']['kunye_id'] == 'rule:TEST'
        assert p['sources']['rule:TEST']['confidence'] == 'rule_not_in_table'


# ---------------------------------------------------------------------------
# Kalem 4 — reason_code sözlüğü; L06 / channel_fit veriden
# ---------------------------------------------------------------------------
#: Örnek ihraç gövdelerinde her çizilmeyen kaydın kodu (elle; RAPOR tablosu).
BEKLENEN_KOD = {
    'hybrid': {'H04': 'calc_not_available', 'H05': 'calc_status_not_sized',
               'H09c': 'calc_status_not_sized', 'H11': 'calc_not_available',
               'H12': 'calc_not_available', 'H13': 'calc_not_available',
               'H14': 'calc_not_available', 'H15': 'calc_status_not_sized'},
    'solid': {'S03': 'calc_not_available', 'S04': 'calc_not_available',
              'S06': 'field_missing', 'S07': 'field_missing',
              'S08a': 'field_missing', 'S08b': 'field_missing',
              'S10': 'calc_not_available', 'S12': 'calc_not_available',
              'S13': 'calc_not_available', 'S14': 'calc_not_available'},
    'liquid': {'L01': 'calc_not_available', 'L02': 'calc_not_available',
               'L03': 'calc_not_available', 'L04': 'calc_not_available',
               # Dış kabuk eti yanıtta VAR ve çizilen yığının içinde (CAD
               # dalga 2): "hesaplanmadı" demek bayat künyeydi.
               'L06': 'field_missing', 'L07': 'superseded',
               'L08': 'calc_not_available', 'L09': 'field_missing',
               'L12': 'calc_not_available', 'L13': 'not_in_scope_v31',
               'L14': 'field_missing', 'L15': 'calc_not_available'},
}


class TestGerekceKodu:
    @pytest.mark.parametrize('m', MOTOR_TYPES)
    def test_ornek_kodlari(self, yanitlar, m):
        p = _plan(yanitlar, m)
        assert {n['id']: n['reason_code'] for n in p['not_modelled']} == \
            BEKLENEN_KOD[m]

    def test_L06_cozucu_sigmasini_okur(self, yanitlar):
        tam = copy.deepcopy(yanitlar['liquid'])
        cf = tam['cooling_system']['channel_count_fit']
        p = build_plan(tam, 'liquid')
        n = _cizilmeyen(p, 'L06')
        assert n['reason_code'] == 'calc_not_available'
        assert n['replaced_by'].startswith('F-18b')
        for a in ('status', 'n_used', 'n_max', 'land_width_mm',
                  'hot_wall_thickness_mm'):
            assert f'{a} = {ma._sayi_metni(cf[a])}' in n['reason'], a
        assert 'not in the codebase' not in n['reason']
        ch = p['checks']['channel_fit']
        assert ch['source_field'] == 'cooling_system.channel_count_fit'
        assert ch['published'] == {a: cf[a] for a in ma.CHANNEL_FIT_KEYS}
        assert ch['ok'] is None and ch['channels_drawn'] is False
        assert 'channel_fit_basis' not in p['checks']
        assert 'channel_fit_ok' not in p['checks']

    def test_L06_ihrac_govdesinde_blok_yok(self, yanitlar):
        g, _inj = _govde(yanitlar, 'liquid')
        n = _cizilmeyen(build_plan(g, 'liquid'), 'L06')
        assert n['reason_code'] == 'field_missing'
        assert n['fields_looked_for'] == ['cooling_system.channel_count_fit']
        sayi = g['cooling_system']['cooling_channels']
        assert f'cooling_system.cooling_channels = {sayi}' in n['reason']

    @pytest.mark.parametrize('durum, kod', [
        ('does_not_fit', 'fit_failed'), ('not_sized', 'calc_status_not_sized')])
    def test_L06_cozucu_durumu(self, yanitlar, durum, kod):
        tam = copy.deepcopy(yanitlar['liquid'])
        tam['cooling_system']['channel_count_fit']['status'] = durum
        p = build_plan(tam, 'liquid')
        assert _cizilmeyen(p, 'L06')['reason_code'] == kod
        assert p['checks']['channel_fit']['reason_code'] == kod

    def test_ateslik_ve_besleme_yanittan(self, yanitlar):
        tam = copy.deepcopy(yanitlar['liquid'])
        p = build_plan(tam, 'liquid')
        n = _cizilmeyen(p, 'L14')
        durum = tam['feed_system']['control_system']['ignition_system_status']
        assert n['reason_code'] == 'calc_status_not_sized'
        assert repr(durum) in n['reason']
        assert _cizilmeyen(p, 'L09')['reason_code'] == 'not_applicable'
        cc = tam['feed_system']['control_system']
        cc['ignition_system'] = 'hypergolic'
        cc['ignition_system_status'] = None
        assert _cizilmeyen(build_plan(tam, 'liquid'), 'L14')[
            'reason_code'] == 'not_applicable'

    def test_hibrit_on_oda_sifir_alan_var(self, yanitlar):
        g, inj = _govde(yanitlar, 'hybrid')
        g['pre_chamber_length'] = 0.0
        assert _cizilmeyen(build_plan(g, 'hybrid', injector=inj), 'H06')[
            'reason_code'] == 'field_not_positive'
        g.pop('pre_chamber_length')
        assert _cizilmeyen(build_plan(g, 'hybrid', injector=inj), 'H06')[
            'reason_code'] == 'field_missing'


# ---------------------------------------------------------------------------
# Kalem 5 — D1-D6 değişmezleri, checks{} iskeleti
# ---------------------------------------------------------------------------
def _ihlalsiz(ihlal):
    return {k: v for k, v in ihlal.items() if v} == {}


class TestDegismezler:
    @pytest.mark.parametrize('m', MOTOR_TYPES)
    def test_orneklerde_ihlal_yok(self, yanitlar, m):
        p = _plan(yanitlar, m)
        assert _ihlalsiz(check_invariants(p, _govde_inj(yanitlar, m)))
        tam = copy.deepcopy(yanitlar[m])
        if m != 'hybrid':
            assert _ihlalsiz(check_invariants(build_plan(tam, m), tam))

    def test_D1_yuk_tasiyan_kalinlikta_typical(self, yanitlar):
        p = copy.deepcopy(_plan(yanitlar, 'solid'))
        _parca(p, 'S02')['dims']['thickness_mm']['source'] = {
            'kind': 'typical', 'typical': 'EDGE_BREAK_CHAMFER',
            'kunye_id': 'typical:EDGE_BREAK_CHAMFER'}
        p['sources']['typical:EDGE_BREAK_CHAMFER'] = {}
        ihlal = check_invariants(p)
        assert any('S02.thickness_mm' in v for v in ihlal['D1'])
        assert any('S02.thickness_mm' in v for v in ihlal['D2'])

    def test_D1_adli_istisna_yalniz_kendi_parcalarinda(self, yanitlar):
        p = copy.deepcopy(_plan(yanitlar, 'solid'))
        src = _parca(p, 'S01')['dims']['wall_thickness_mm']['source']
        src.update(kind='assumed', rule='NOZZLE_WALL_GENERATOR_RULE')
        assert any('S01.wall_thickness_mm' in v
                   for v in check_invariants(p)['D1'])

    def test_D3_alan_varken_field_missing(self, yanitlar):
        g, inj = _govde(yanitlar, 'hybrid')
        p = copy.deepcopy(build_plan(g, 'hybrid', injector=inj))
        n = _cizilmeyen(p, 'H09c')
        n['reason_code'] = 'field_missing'
        n['fields_looked_for'] = ['pre_chamber_length']   # yanıtta VAR
        assert any('H09c' in v
                   for v in check_invariants(p, _govde_inj(yanitlar,
                                                           'hybrid'))['D3'])

    def test_D3_sozluk_is_kalemi_bayat_metin(self, yanitlar):
        p = copy.deepcopy(_plan(yanitlar, 'liquid'))
        _cizilmeyen(p, 'L13')['reason_code'] = 'not_anchored'
        _cizilmeyen(p, 'L08')['replaced_by'] = None
        _cizilmeyen(p, 'L03')['reason'] += ' (F-17 is not in the codebase)'
        d3 = check_invariants(p)['D3']
        for pid in ('L13', 'L08', 'L03'):
            assert any(v.startswith(pid) for v in d3), (pid, d3)

    def test_D4_kunye_sozlugu(self, yanitlar):
        p = copy.deepcopy(_plan(yanitlar, 'hybrid'))
        kimlikler = set()
        ma._kaynaklari_gez(p['parts'], lambda s: kimlikler.add(s['kunye_id']))
        assert kimlikler <= set(p['sources'])
        p['sources']['rule:KULLANILMAYAN'] = {}
        _parca(p, 'H01')['dims']['bore_diameter_mm']['source'].pop(
            'kunye_id')
        d4 = check_invariants(p)['D4']
        assert any('KULLANILMAYAN' in v for v in d4)
        assert any("kunye_id None" in v for v in d4)

    def test_D6_birim(self, yanitlar):
        p = copy.deepcopy(_plan(yanitlar, 'solid'))
        d = _parca(p, 'S01')['dims']['bore_diameter_mm']
        assert d['source']['raw_unit'] == 'm'
        assert d['value'] == d['source']['raw'] * 1000.0
        d['value'] = d['value'] + 1e-9
        p['units'] = dict(p['units'], length='m')
        d6 = check_invariants(p)['D6']
        assert any('bore_diameter_mm' in v for v in d6)
        assert any(v.startswith('units') for v in d6)

    def test_bozuk_plan_disari_cikmaz(self, yanitlar, monkeypatch):
        asil = ma._kanal_sigmasi

        def bayat(md):
            k = asil(md)
            return dict(k, reason='F-17 regen_cooling.channel_fit_limit is '
                                  'not in the codebase yet')
        monkeypatch.setattr(ma, '_kanal_sigmasi', bayat)
        g, _inj = _govde(yanitlar, 'liquid')
        with pytest.raises(PlanInvariantError) as e:
            build_plan(g, 'liquid')
        assert 'D3' in e.value.violations and e.value.violations['D3']

    def test_checks_iskeleti_sahte_ok_yok(self, yanitlar):
        c = _plan(yanitlar, 'hybrid')['checks']
        for ad in ma.CHECK_SKELETON:
            assert c[ad] == {'ok': None, 'evaluated': False,
                             'reason': ma.CHECK_SKELETON[ad]}
        assert c['channel_fit']['reason_code'] == 'not_applicable'

    def test_D5_hash_seed_bagimsiz(self, yanitlar, tmp_path):
        govdeler = {m: list(_govde(yanitlar, m)) for m in MOTOR_TYPES}
        govdeler['liquid_tam'] = [copy.deepcopy(yanitlar['liquid']), None]
        (tmp_path / 'govde.json').write_text(json.dumps(govdeler),
                                             encoding='utf-8')
        betik = (
            'import io, contextlib, json, sys\n'
            'from hrma.export.motor_assembly import build_plan\n'
            'g = json.load(open(sys.argv[1], encoding="utf-8"))\n'
            'out = {}\n'
            'for ad, (md, inj) in sorted(g.items()):\n'
            '    with contextlib.redirect_stdout(io.StringIO()):\n'
            '        p = build_plan(md, ad.split("_")[0], injector=inj)\n'
            '    out[ad] = [p["plan_signature"], p["geometry_signature"],\n'
            '               p["rules_version"], sorted(p["sources"])]\n'
            'print("IMZA " + json.dumps(out, sort_keys=True))\n')
        sonuclar = []
        for tohum in ('0', '1', 'random'):
            env = dict(os.environ, PYTHONHASHSEED=tohum)
            r = subprocess.run([sys.executable, '-c', betik,
                                str(tmp_path / 'govde.json')], cwd=str(KOK),
                               env=env, capture_output=True, text=True,
                               timeout=600)
            assert r.returncode == 0, r.stderr[-2000:]
            satir = [s for s in r.stdout.splitlines()
                     if s.startswith('IMZA ')][-1]
            sonuclar.append(json.loads(satir[5:]))
        assert sonuclar[0] == sonuclar[1] == sonuclar[2]
        p = _plan(yanitlar, 'solid')
        assert sonuclar[0]['solid'][:3] == [p['plan_signature'],
                                            p['geometry_signature'],
                                            p['rules_version']]


# ---------------------------------------------------------------------------
# Kalem 6 — CAD_LIMITS
# ---------------------------------------------------------------------------
class TestCadLimits:
    def test_tablo_sayi_yazmaz_tanim_yerinden_okur(self):
        from hrma.analysis.bolted_joint import CLOSURE_JOINT_DEFAULTS
        from hrma.constants import CAD_LIMITS
        from hrma.engines.solid_rocket_engine import SOLID_DESIGN_POINT

        def _sayi_var(o):
            if isinstance(o, dict):
                return any(_sayi_var(v) for v in o.values())
            if isinstance(o, (list, tuple)):
                return any(_sayi_var(v) for v in o)
            return isinstance(o, (int, float)) and not isinstance(o, bool)
        assert not _sayi_var(CAD_LIMITS)
        b = ma.cad_limit('bolt_count')
        assert (b['lo'], b['hi']) == tuple(
            CLOSURE_JOINT_DEFAULTS['bolt_count_range'])
        assert ma.cad_limit('grain_segment_count')['hi'] == \
            SOLID_DESIGN_POINT['max_segments']
        assert ma.cad_limit('channel_count')['bound_field'] == \
            'cooling_system.channel_count_fit.n_max'

    def test_segment_sayisi_tavani(self, yanitlar):
        from hrma.engines.solid_rocket_engine import SOLID_DESIGN_POINT
        n_max = SOLID_DESIGN_POINT['max_segments']
        g, _inj = _govde(yanitlar, 'solid')
        gd = g['grain_design']
        L = g['chamber_length'] * 1000.0
        gd['grain_gap_mm'] = 0.0
        gd['segment_length_mm'] = L / (n_max + 5)
        gd['number_of_segments'] = n_max
        p = build_plan(g, 'solid')
        assert len([q for q in p['parts'] if q['id'].startswith('S05')]) \
            == n_max
        gd['number_of_segments'] = n_max + 1
        with pytest.raises(CadLimitError) as e:
            build_plan(g, 'solid')
        assert e.value.code == 'cad_limit_exceeded'
        assert e.value.field == 'grain_design.number_of_segments'
        assert str(n_max + 1) not in str(e.value)

    def test_civata_ve_kanal_sayisi_tavani(self, yanitlar):
        from hrma.analysis.bolted_joint import CLOSURE_JOINT_DEFAULTS
        hi = CLOSURE_JOINT_DEFAULTS['bolt_count_range'][1]
        g, inj = _govde(yanitlar, 'hybrid')
        g['structural_analysis']['fastener_analysis']['num_bolts'] = hi + 1
        with pytest.raises(CadLimitError) as e:
            build_plan(g, 'hybrid', injector=inj)
        assert e.value.field == ('structural_analysis.fastener_analysis'
                                 '.num_bolts')
        tam = copy.deepcopy(yanitlar['liquid'])
        cs = tam['cooling_system']
        cs['cooling_channels'] = cs['channel_count_fit']['n_max'] + 1
        with pytest.raises(CadLimitError) as e:
            build_plan(tam, 'liquid')
        assert e.value.field == 'cooling_system.cooling_channels'
        assert str(cs['cooling_channels']) not in str(e.value)


# ---------------------------------------------------------------------------
# Geometri türü şeması (bu kartta yalnız revolve ve revolve_curve)
# ---------------------------------------------------------------------------
class TestGeometriSemasi:
    EGRI = {'kind': 'revolve_curve', 'profile_axes': ['x', 'r'],
            'segments': [
                {'type': 'line', 'points': [[0, 10], [5, 10]]},
                {'type': 'arc', 'points': [[5, 10], [6, 9], [7, 10]]},
                {'type': 'bspline_interp',
                 'points': [[7, 10], [9, 11], [12, 14]]},
                {'type': 'line', 'points': [[12, 14], [12, 16]]},
                {'type': 'line', 'points': [[12, 16], [0, 16]]},
                {'type': 'line', 'points': [[0, 16], [0, 10]]}],
            'edge_tags': [['HOT_GAS'], [], [], [], [], ['MATING_X01']]}

    def test_revolve_curve_gecerli(self):
        assert validate_geometry(self.EGRI) == []

    @pytest.mark.parametrize('bozma', ['acik', 'yay_iki_nokta', 'tur',
                                       'etiket_sayisi', 'etiket_adi',
                                       'eksen'])
    def test_revolve_curve_bozuk(self, bozma):
        g = copy.deepcopy(self.EGRI)
        if bozma == 'acik':
            g['segments'][-1]['points'][-1] = [0, 11]
        elif bozma == 'yay_iki_nokta':
            g['segments'][1]['points'] = [[5, 10], [7, 10]]
            g['segments'][2]['points'][0] = [7, 10]
        elif bozma == 'tur':
            g['segments'][0]['type'] = 'nurbs'
        elif bozma == 'etiket_sayisi':
            g['edge_tags'] = g['edge_tags'][:-1]
        elif bozma == 'etiket_adi':
            g['edge_tags'][0] = ['HOT']
        else:
            g['profile_axes'] = ['r', 'x']
        assert validate_geometry(g) != []

    def test_bu_kartta_olmayan_tur(self):
        assert validate_geometry({'kind': 'extrude_section'}) != []
        assert validate_geometry({'kind': 'hole_set'}) != []
        assert set(ma.GEOMETRY_KINDS) == {
            'revolve', 'revolve_curve', 'extrude_section', 'channel_array'}

    def test_kesit_cokgeni_zincirden(self):
        g = copy.deepcopy(self.EGRI)
        g['profile_rz_mm'], kenar = ma.section_polygon(g['segments'])
        assert validate_geometry(g) == []
        assert kenar == [0, 1, 1, 2, 2, 3, 4, 5]
        g['profile_rz_mm'][0] = [0.0, 10.5]
        assert validate_geometry(g) != []

    @pytest.mark.parametrize('teget', [[0.0, 0.0], [float('nan'), 1.0], 3,
                                       [1.0]])
    def test_bozuk_teget(self, teget):
        g = copy.deepcopy(self.EGRI)
        g['segments'][2]['end_tangent'] = [1.0, 0.5]
        assert validate_geometry(g) == []
        g['segments'][2]['end_tangent'] = teget
        assert validate_geometry(g) != []
