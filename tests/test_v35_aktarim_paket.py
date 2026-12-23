# -*- coding: utf-8 -*-
"""V3.5 AKTARIM — malzeme, sonuç alanı, manifest ve ZIP (K11–K16)."""
import copy
import csv
import hashlib
import io
import json
import re
import zipfile

import numpy as np
import pytest

from hrma.data.materials_db import MATERIALS
from hrma.export.transfer import materials, tables, texts, vtu
from hrma.export.transfer.manifest import MANIFEST_SCHEMA
from hrma.export.transfer.model import TransferInputError
from hrma.export.transfer.package import (GeometryFile, PackageRequest,
                                          build_package)
from tests.support.kanit import kanit_gerekli
from tests.test_v35_aktarim_deste import (KOK, TestEnjeksiyon, kamara_boyu,
                                          silindir, yanit)

XSD = KOK / 'docs' / 'tasarim' / 'aktarim-paketi' / 'kaynak' / 'matml31.xsd'
SAAT = '2026-12-22T14:00:00+03:00'


def istek(motor='hybrid', **degisen):
    kw = dict(motor_type=motor, motor_name=f'Test {motor}', generated_at=SAAT,
              structural=yanit(f'{motor}_fea_structural_response'),
              chamber_length_m=kamara_boyu(motor))
    if motor == 'hybrid':
        kw.update(thermal=yanit('hybrid_fea_thermal_response'),
                  wall_profile=yanit('hybrid_wall_profile_response'))
    kw.update(degisen)
    return PackageRequest(**kw)


@pytest.fixture(scope='module')
def hibrit():
    return build_package(istek())


def satir(paket, son):
    return next(r for r in paket.manifest['files'] if r['path'].endswith(son))


def tablo(paket, son):
    yol = satir(paket, son)['path']
    return list(csv.DictReader(io.StringIO(paket.files[yol].decode('utf-8'))))


class TestMalzeme:
    def test_matml_sema_ve_degerler(self):
        """K11: 24 kaydın tamamı XSD geçerli ve materials_db ile tam eşit."""
        etree = pytest.importorskip('lxml.etree')
        belge = etree.fromstring(materials.matml(list(MATERIALS)).encode('utf-8'))
        sema = etree.XMLSchema(etree.parse(str(kanit_gerekli(XSD))))
        assert sema.validate(belge), sema.error_log.last_error
        ns = {'m': 'http://www.matml.org'}
        ad = {d.get('id'): d.findtext('m:Name', namespaces=ns)
              for d in belge.iterfind('.//m:PropertyDetails', ns)}
        etiket = {v[0]: k for k, v in materials.PROPERTIES.items()}
        assert len(belge.findall('m:Material', ns)) == len(MATERIALS)
        for mat in belge.iterfind('m:Material', ns):
            kayit = MATERIALS[mat.get('id')[4:]]
            for p in mat.iterfind('.//m:PropertyData', ns):
                deger = p.findtext('m:Data', namespaces=ns)
                alan = etiket.get(ad[p.get('property')])
                if alan:
                    assert float(deger) == float(kayit[alan]), (mat.get('id'), alan)
                else:
                    t = p.findtext('m:ParameterValue/m:Data', namespaces=ns).split(',')
                    assert dict(zip(map(float, t), map(float, deger.split(',')))) == {
                        float(k): float(v) for k, v in kayit['derating_curve'].items()}

    def test_notr_tablo_ve_akma_uyarisi(self):
        sutun = dict(materials.table_columns(['cucrzr']))
        bul = {(f, t): v for f, t, v in zip(
            sutun['hrma_field'], sutun['temperature_K'], sutun['value'])}
        assert bul[('yield_strength', None)] == MATERIALS['cucrzr']['yield_strength']
        for t, v in MATERIALS['cucrzr']['k_curve'].items():
            assert bul[('k_curve', float(t))] == v
        kart = materials.abaqus_include(['cucrzr'])
        assert not re.search(r'^\*PLASTIC', kart, re.M)
        assert re.findall(r'^\*[A-Z ]+', kart, re.M) == [
            '*MATERIAL', '*ELASTIC', '*DENSITY', '*EXPANSION', '*CONDUCTIVITY',
            '*SPECIFIC HEAT']

    def test_bilinmeyen_malzeme_yakina_dusmez(self):
        assert materials.resolve('steel_9999') is None
        assert materials.resolve('Inconel 718 (aged)')[0] == 'inconel_718'
        with pytest.raises(TransferInputError, match='unknown_material'):
            materials.matml(['steel_9999'])


class TestSonucAlanlari:
    def test_vtu_iki_okuyucuyla_bit_ayni(self, tmp_path, hibrit):
        """K12: meshio ve pyvista geri okuması yayımlanan diziyle bit-aynı."""
        meshio = pytest.importorskip('meshio')
        pyvista = pytest.importorskip('pyvista')
        yanitlar = {'structural': ('von_mises_Pa', 'von_mises_pa', istek().structural),
                    'thermal': ('temperature_final_K', 'temperature_final_K', istek().thermal)}
        for ad, (dizi, alan, y) in yanitlar.items():
            yol = tmp_path / f'{ad}.vtu'
            yol.write_bytes(hibrit.files[f'results/{ad}_result.vtu'])
            bek = np.array(y['fea']['fields'][alan])
            m, p = meshio.read(yol), pyvista.read(yol)
            assert np.array_equal(m.point_data[dizi], bek)
            assert np.array_equal(np.asarray(p.point_data[dizi]), bek)
            dugum = np.array(y['fea']['mesh']['nodes'])
            assert np.array_equal(m.points[:, 0], dugum[:, 1])
            assert m.cells[0].type == 'quad' and p.n_cells == y['fea']['mesh']['n_elems']
            # Dönel değil düzlem alanı: VTK'nin kendi hücre boyu hesabı > 0.
            assert p.compute_cell_sizes()['Area'].min() > 0

    def test_dugum_tablosu_bit_ayni(self, hibrit):
        fea = istek().structural['fea']
        t = tablo(hibrit, 'structural_nodal.csv')
        assert [float(r['von_mises_Pa']) for r in t] == fea['fields']['von_mises_pa']
        assert [float(r['safety_factor']) for r in t] == fea['fields']['safety_factor']
        boy = kamara_boyu('hybrid')
        for r, (z, y) in zip(t, fea['mesh']['nodes']):
            assert (float(r['z_hrma_m']), float(r['r_m'])) == (z, y)
            assert float(r['x_cad_mm']) == pytest.approx(1000 * (z + boy), abs=1e-9)

    def test_gaz_tarafi_birim_cevrimi(self, hibrit):
        """M6: MW/m² → W/m² çevrimi ve sütun birimleri."""
        wp = istek().wall_profile['wall_profile']
        t = tablo(hibrit, 'gas_side_thermal.csv')
        for k in (0, 18, 39):
            assert float(t[k]['q_design_W_m2']) == pytest.approx(wp['q_MW'][k] * 1e6, rel=1e-15)
            assert float(t[k]['h_g_W_m2K']) == wp['h_g'][k]
            assert float(t[k]['z_hrma_m']) == pytest.approx(wp['x_mm'][k] / 1000, rel=1e-15)

    def test_beklenmeyen_birim_tabloyu_dusurur(self):
        i = istek(thermal=None, structural=None)
        i.wall_profile['wall_profile']['units']['q_MW'] = 'kW/m^2'
        with pytest.raises(TransferInputError, match='no_exportable_artifacts'):
            build_package(i)

    def test_kismen_tanimsiz_emniyet_katsayisi_doldurulmaz(self):
        i = istek('solid')
        i.structural['fea']['fields']['safety_factor'][7] = None
        p = build_package(i)
        assert b'Name="safety_factor"' not in p.files['results/structural_result.vtu']
        assert tablo(p, 'structural_nodal.csv')[7]['safety_factor'] == ''
        assert 'safety_factor_vtu' in {r['code'] for r in p.manifest['not_published']}

    def test_yayimlanmayan_alan_dosyaya_girmez(self):
        """M7: von_mises_pa silinince VTU dizisi yok, neden listede."""
        i = istek('solid')
        del i.structural['fea']['fields']['von_mises_pa']
        p = build_package(i)
        assert b'von_mises' not in p.files['results/structural_result.vtu']
        assert 'von_mises' in {r['code'] for r in p.manifest['not_published']}

    @pytest.mark.parametrize('kotu', [[1.0, float('nan')], [1.0], [1.0, None]])
    def test_vtu_bozuk_dizi_reddedilir(self, kotu):
        with pytest.raises((ValueError, TypeError)):
            vtu.write_vtu(silindir(), [('a_Pa', kotu)])

    def test_hukum_verilmediyse_emniyet_katsayisi_yok(self):
        i = istek('solid')
        i.structural['fea']['meta']['hukum']['verildi'] = False
        s = json.loads(build_package(i).files['results/structural_scalars.json'])
        assert s['min_safety_factor'] is None and s['verdict_given'] is False
        assert s['von_mises_nodal_max_pa'] > 0


class TestManifest:
    @pytest.mark.parametrize('motor', ['hybrid', 'solid', 'liquid'])
    def test_sema_sha_sayim(self, motor):
        """K13: şema geçerli; toplamlar ve sayımlar dosyanın kendisinden."""
        jsonschema = pytest.importorskip('jsonschema')
        p = build_package(istek(motor))
        jsonschema.Draft202012Validator.check_schema(MANIFEST_SCHEMA)
        jsonschema.Draft202012Validator(MANIFEST_SCHEMA).validate(p.manifest)
        mesh = istek(motor).structural['fea']['mesh']
        with zipfile.ZipFile(io.BytesIO(p.zip_bytes)) as z:
            assert z.testzip() is None
            assert set(z.namelist()) == set(p.files)
            manifest = json.loads(z.read('manifest.json'))
            assert z.comment.decode() == 'manifest_sha256=' + hashlib.sha256(
                z.read('manifest.json')).hexdigest()
            for r in manifest['files']:
                veri = z.read(r['path'])
                assert (len(veri), hashlib.sha256(veri).hexdigest()) == (r['bytes'], r['sha256'])
            sums = z.read('SHA256SUMS.txt')
            assert manifest['package_sha256'] == hashlib.sha256(sums).hexdigest()
            listede = dict(reversed(s.split('  ')) for s in sums.decode().splitlines())
            assert set(listede) == set(z.namelist()) - {'manifest.json', 'SHA256SUMS.txt'}
            assert all(hashlib.sha256(z.read(k)).hexdigest() == v for k, v in listede.items())
        for son in ('_structural.inp', '_structural.cdb', 'structural_result.vtu'):
            c = satir(p, son)['counts']
            assert (c['nodes'], c['elements']) == (mesh['n_nodes'], mesh['n_elems'])

    def test_kaynak_yollari_yanitta_var(self, hibrit):
        i = istek()
        kok = {'/api/fea/structural': i.structural, '/api/fea/thermal': i.thermal,
               '/api/analysis/wall-profile': i.wall_profile}
        for r in hibrit.manifest['files']:
            if r['source']['endpoint'] not in kok:
                continue
            for yol in r['source']['fields']:
                d = i.wall_profile if yol.startswith('wall_profile') else kok[
                    r['source']['endpoint']]
                for k in yol.split('.'):
                    d = d[k]
                assert d is not None, (r['path'], yol)

    def test_deneysel_ve_yayimlanmayan_beyani(self, hibrit):
        for son in ('.cdb', '.mac', '.xml'):
            r = satir(hibrit, son)
            assert r['status'] == 'experimental' and 'denenmedi' in r['experimental_reason']['tr']
        assert not any(k.endswith('.bdf') for k in hibrit.files)
        assert 'nastran_deck' in {r['code'] for r in hibrit.manifest['not_published']}

    def test_tutarlilik_farki_beyan_edilir(self, hibrit):
        r = next(c for c in hibrit.manifest['consistency'] if 'fea_mm' in c)
        assert (r['fea_mm'], r['status']) == (5.0, 'declared_mismatch')
        assert hibrit.manifest['known_model_limits']

    def test_oku_beni_iki_dil(self, hibrit):
        tr, en = (hibrit.files[f].decode() for f in ('OKU_BENI.md', 'README.md'))
        assert tr.count('\n## ') == en.count('\n## ') == 6
        assert 'nozul' in tr and 'lüle' not in tr.lower()
        assert tr.count('İçe aktarma denenmedi') >= 3
        assert not re.search('[çğışöüÇĞİŞÖÜ]', en)
        for r in hibrit.manifest['files']:
            assert f"`{r['path']}`" in tr and f"`{r['path']}`" in en

    def test_belirlenimci(self, hibrit):
        """K15: aynı girdi ve saat → aynı ZIP."""
        assert build_package(istek()).zip_bytes == hibrit.zip_bytes
        assert hibrit.filename == 'Test_hybrid_HRMA_engineering_package_20261222-1400.zip'

    def test_geometri_dosyasi_aynen_tasinir(self):
        g = GeometryFile('geometry/step/X_assembly.stp', b'ISO-10303-21;', 'STEP AP242',
                         ['cad_assembly.parts'])
        p = build_package(istek('solid', geometry=[g]))
        assert p.files[g.path] == g.data and satir(p, '.stp')['units'] == 'mm'
        assert 'geometry' not in {r['code'] for r in p.manifest['not_published']}


class TestFailClosed:
    def test_bayat_imza_reddedilir(self, hibrit):
        """M12: imzanın bir karakteri farklıysa paket çıkmaz."""
        imza = satir(hibrit, '_structural.inp')['mesh_signature']
        assert build_package(istek(expected_signatures={'structural_mesh': imza}))
        bozuk = ('0' if imza[0] != '0' else '1') + imza[1:]
        with pytest.raises(TransferInputError) as h:
            build_package(istek(expected_signatures={'structural_mesh': bozuk}))
        assert h.value.code == 'stale_result'

    @pytest.mark.parametrize('degisen, kod', [
        ({'motor_type': 'ion'}, 'invalid_motor_type'),
        ({'generated_at': 'dün'}, 'invalid_time'),
        ({'generated_at': '1970-01-01T00:00:00'}, 'invalid_time'),
        ({'structural': None}, 'no_exportable_artifacts'),
        ({'structural': {'status': 'error'}}, 'no_exportable_artifacts'),
        ({'chamber_length_m': -1.0}, 'invalid_field'),
        ({'geometry': [GeometryFile('../../etc/x', b'a', 'x', ['y'])]}, 'invalid_path'),
        ({'geometry': [GeometryFile('geometry/../x', b'a', 'x', ['y'])]}, 'invalid_path'),
    ])
    def test_adli_ret(self, degisen, kod):
        with pytest.raises(TransferInputError) as h:
            build_package(istek('solid', **degisen))
        assert h.value.code == kod

    def test_cerceve_ispatsizsa_hrma_ekseninde_kalir(self):
        p = build_package(istek('solid', chamber_length_m=None))
        t = p.manifest['frames']['transform']
        assert t['L_k_m'] is None and t['reason']
        assert satir(p, '_structural.inp')['frame'] == 'hrma_analysis'
        assert {r['x_cad_mm'] for r in tablo(p, 'structural_nodal.csv')} == {''}

    def test_bozuk_agac_yalniz_adli_ret_verir(self):
        """Okunan her alan ve üst düğümü bozulunca: paket ya da adlı ret."""
        taban = istek('solid')
        okunan = {f for r in build_package(taban).manifest['files']
                  if r['source']['endpoint'] == '/api/fea/structural'
                  for f in r['source']['fields']}
        yollar = {tuple(f.split('.')[:n]) for f in okunan
                  for n in range(1, f.count('.') + 2)}
        yollar |= {('fea', *k.split('.')) for k in (
            'two_layer', 'warnings', 'nozzle_wall', 'meta.not_modelled',
            'mesh.layers', 'engine_layout', 'meta.girdiler.kamara_uzantisi')}
        assert len(yollar) > 45
        for yol in sorted(yollar):
            for deger in ('*DLOAD\n', [None], 10 ** 400):
                paket_ya_da_ret(taban, 'structural', yol, deger)

    @pytest.mark.parametrize('govde, alanlar', [
        ('thermal', ('fea.history.times_s', 'fea.scalars.density_kg_m3', 'fea.mesh.elems',
                     'fea.meta.cozucu.sinir_kosullari', 'fea.fields', 'fea.convergence')),
        ('wall_profile', ('wall_profile.x_mm', 'wall_profile.h_g', 'wall_profile.units',
                          'wall_profile.T_recovery', 'wall_profile.q_MW'))])
    def test_bozuk_termal_girdi(self, govde, alanlar):
        """Bozuk alana dayanan dosya ÇIKMAZ ve nedeni manifestte adıyla yazar;
        sağlam kalan dosyalar çıkar, bozuk metin hiçbirine sızmaz."""
        taban = istek(structural=None)
        saglam = build_package(taban)
        eski = {k['code'] for k in saglam.manifest['not_published']}
        for yol in alanlar:
            for deger in ('*DLOAD\n', [None], {}, None, 10 ** 400):
                p = paket_ya_da_ret(taban, govde, yol.split('.'), deger)
                assert p is not None, (yol, deger)
                yeni = {k['code'] for k in p.manifest['not_published']} - eski
                assert yeni == BOZUK_TERMAL_BEYAN[yol], (yol, deger, yeni)
                eksilen = set(saglam.files) - set(p.files)
                assert bool(eksilen) == bool(yeni), (yol, deger, eksilen)
                assert set(p.files) <= set(saglam.files), (yol, deger)
                assert not [f for f, b in p.files.items() if b'*DLOAD' in b
                            and b'*DLOAD' not in saglam.files[f]], (yol, deger)
                if not yeni:            # pakete girmeyen alan: paket bit-aynı
                    assert p.files == saglam.files, (yol, deger)


#: Bozuk alan → manifestin ``not_published`` listesine eklenen kodlar (23 Ara
#: 2026'da ölçüldü; 11 alan × 5 bozuk değer, hepsi aynı kümeyi verdi).
#: ``fea.convergence`` pakete girmez: bozulması hiçbir dosyayı değiştirmez.
BOZUK_TERMAL_BEYAN = {
    'fea.history.times_s': {'thermal_deck'},
    'fea.scalars.density_kg_m3': {'thermal_deck'},
    'fea.mesh.elems': {'thermal_mesh'},
    'fea.meta.cozucu.sinir_kosullari': {'thermal_deck'},
    'fea.fields': {'temperature'},
    'fea.convergence': set(),
    'wall_profile.x_mm': {'gas_side', 'thermal_deck'},
    'wall_profile.h_g': {'gas_side', 'thermal_deck'},
    'wall_profile.units': {'gas_side'},
    'wall_profile.T_recovery': {'gas_side', 'thermal_deck'},
    'wall_profile.q_MW': {'gas_side'},
}


def paket_ya_da_ret(taban, govde, yol, deger):
    """Bozuk girdi: paket çıkar ya da adlı ret verir (``None`` döner); başka
    hata sızmaz. Ret alanı ve nedeni adıyla söyler."""
    i = copy.copy(taban)
    d = copy.copy(getattr(taban, govde))
    setattr(i, govde, d)
    for k in yol[:-1]:
        d[k] = d = copy.copy(d.get(k) or {})
    d[yol[-1]] = deger
    try:
        return build_package(i)
    except TransferInputError as ret:
        assert ret.code and ret.item and ret.reason, (yol, deger, ret)
        return None


class TestEnjeksiyonPaket:
    def test_dusman_ad_ve_metin(self, hibrit):
        """K14: ad, malzeme ve uyarı metni yeni komut/yol/HTML üretemez."""
        kotu = TestEnjeksiyon.KOTU_AD
        i = istek(motor_name='../../' + kotu)
        fea = i.structural['fea']
        fea['meta']['not_modelled'] = [kotu, '<script>alert(1)</script>']
        fea['warnings'] = [{'code': kotu}]
        fea['scalars']['material_key'] = kotu
        p = build_package(i)
        for yol in p.files:
            assert re.fullmatch(r'[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*', yol) and '..' not in yol
        komut = TestEnjeksiyon._komutlar
        for tur in ('inp', 'cdb'):
            for govde in ('structural', 'thermal'):
                a = satir(p, f'_{govde}.{tur}')['path']
                b = satir(hibrit, f'_{govde}.{tur}')['path']
                yeni, eski = (komut(x.files[y].decode('ascii'), tur)
                              for x, y in ((p, a), (hibrit, b)))
                if govde == 'structural':      # malzeme adı bilinmiyor → yer tutucu ad,
                    yeni = [s for s in yeni if 'MATERIAL' not in s and 'DENS' not in s
                            and 'ALPX' not in s and 'MPTEMP' not in s and 'EXPANSION' not in s]
                    eski = [s for s in eski if 'MATERIAL' not in s and 'DENS' not in s
                            and 'ALPX' not in s and 'MPTEMP' not in s and 'EXPANSION' not in s]
                assert yeni == eski, (tur, govde)
        for f in ('OKU_BENI.md', 'README.md'):
            assert '<script' not in p.files[f].decode()
        assert 'material' in {r['code'] for r in p.manifest['not_published']}

    def test_tablo_sutun_adi_ve_formul(self):
        with pytest.raises(ValueError):
            tables.write_csv([('a,b', [1])])
        assert tables.write_csv([('a', ['=1+1', None, 2])]).splitlines()[1:] == ["'=1+1", '""', '2']


def test_her_ret_kodunun_turkcesi_var():
    """Pakete düşebilen ret kodları iki dillidir."""
    import pathlib
    kok = pathlib.Path(texts.__file__).parent
    kod = set()
    for ad in ('sources', 'model', 'published', 'materials'):
        kod |= set(re.findall(r"TransferInputError\(\s*'(\w+)'",
                              (kok / f'{ad}.py').read_text(encoding='utf-8')))
    assert kod - set(texts.REJECTIONS_TR) <= {
        'invalid_model', 'invalid_frame', 'invalid_load', 'invalid_support',
        'incomplete_model', 'invalid_step', 'unknown_material'}
