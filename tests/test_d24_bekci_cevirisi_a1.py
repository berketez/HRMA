# -*- coding: utf-8 -*-
"""ÖH Dalga-24 · kulvar bekci-cevirisi · aşama 1/1 — bekçilerin bekçisi.

Bu dosya ürün davranışını değil BEKÇİLERİN KENDİSİNİ savunur: bir iddianın
kusuru gerçekten gördüğünü, bir tarayıcının kör noktasının büyümediğini,
bir envanterin gevşemediğini.

Kapsanan kalemler
-----------------
OH-D23-09  monotonluk iddiası alt-dizeyle değil YÖNÜYLE okunur
OH-D23-11  bayat metin / kanıt hijyeni demeti (kapısız 'skip' künyesi,
           saf-Python sözleşmesini yutan modül atlaması, bayat yorum,
           rapordaki ölçümle çelişen sayı)
OH-D23-12  rota tarayıcısı literal-kör değil (değişken / f-string /
           birleştirme çözülür, çözülemeyenin tavanı kilitli)
OH-D23-22  i18n anahtarı EN bloğunun İÇİNE yazılır (dosya sonuna eklenen
           anahtar bekçinin kestiği EN sözlüğünde görünmez)
OH-D23-01  iddiasız test nüfusu (ilk dilim) — tavan ölçülen sayıya çekilir
P15B3-10   sarsım matrisi üç ucun ötesine geçer (uç kataloğu sürülür)

Her iddia, savunduğu kusuru gördüğü TERS MUTASYONLA doğrulanmıştır; kanıt
``docs/scofield/raw/OH/D24/bekci-cevirisi/a1/mutasyon_*.json``.
"""

import ast
import io
import os

import pytest

import tests.test_d16_kati_a1 as d16
import tests.test_d18_bekci_cevirisi_a1 as d18
from tests.bagimlilik_kapisi import kurulu_mu
from tests.support.kanit import kanit_gerekli

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: STEP üreten düğümlerin kapısı. CI'ın ana ``pytest`` işi build123d'yi
#: BİLEREK kurmaz; bu düğümler orada atlanır, ``step-export`` işinde koşar.
#: Kurulum sorusu find_spec ile sorulur (``tests/bagimlilik_kapisi.py``):
#: ``step_export.BUILD123D_AVAILABLE`` ``except Exception`` ile kurulduğu
#: için "kurulu değil" gerekçesine dayanak olamaz
#: (``test_ci_kapsam_kapisi.py::TestAtlamaGerekcesiDurust``).
_STEP_GEREKLI = pytest.mark.skipif(
    not kurulu_mu('build123d'),
    reason='build123d kurulu değil (STEP üretimi atlanır)')


# ===========================================================================
# OH-D23-09 — monotonluk iddiasının YÖNÜ okunur
# ===========================================================================
class TestOHD2309MonotonlukYonu:
    """Eski bekçi ``'monoton' in parca`` yazıyordu; 'monoton' 'monotonic'in
    ALT DİZESİ olduğu için metin tam TERSİNİ söylese de geçiyordu."""

    def test_olumlu_iddia_OLUMSUZ_sayilmaz(self):
        olumlu, olumsuz = d16.monotonluk_iddialari(
            'but the trend is monotonic (0.11 at 10 mm)')
        assert olumlu, 'monotonluk VAAT eden cümle olumlu sayılmadı'
        assert not olumsuz

    def test_olumsuz_iddia_taninir(self):
        for metin in ('but the trend is not monotonic (0.11)',
                      'ölçülen eğilim monoton değil (0,11)',
                      'the trend is NOT MONOTONIC'):
            olumlu, olumsuz = d16.monotonluk_iddialari(metin)
            assert olumsuz, metin
            assert not olumlu, metin

    def test_alt_dize_denetimi_yeterli_olsaydi_ayirt_edemezdi(self):
        """Eski iddianın neden fail-open olduğunun kaydı."""
        ters = 'but the trend is monotonic'
        assert 'monoton' in ters          # eski iddia GEÇERDİ
        olumlu, _ = d16.monotonluk_iddialari(ters)
        assert olumlu                     # yeni iddia GEÇMEZ

    def test_bilinmeyen_baglam_OLUMLU_sayilir_fail_closed(self):
        olumlu, olumsuz = d16.monotonluk_iddialari('monotonluk gözlendi')
        assert olumlu and not olumsuz


# ===========================================================================
# OH-D23-12 — rota tarayıcısı literal-kör değil
# ===========================================================================
class TestOHD2312RotaCikarimi:

    @staticmethod
    def _ilk_cagri(kaynak):
        agac = ast.parse(kaynak)
        for d in ast.walk(agac):
            if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute):
                return d
        raise AssertionError('çağrı bulunamadı')

    def test_statik_onek_dort_bicimden_de_cikarilir(self):
        ornekler = {
            "client.post(f'/api/x/{m}', json={})": '/api/x/',
            "client.post('/api/x/' + m, json={})": '/api/x/',
            "client.post('/api/x/%s' % m, json={})": '/api/x/',
            "client.post('/api/x/{}'.format(m), json={})": '/api/x/',
        }
        for kaynak, beklenen in ornekler.items():
            cagri = self._ilk_cagri(kaynak)
            assert d18._statik_onek(cagri.args[0]) == beklenen, kaynak

    def test_somut_yol_flask_kuralina_eslenir(self):
        rotalar = {'/api/export-pdf/<report_type>', '/api/export-pdf',
                   '/api/exportx'}
        assert d18._rotaya_cevir('/api/export-pdf/summary', rotalar) == {
            '/api/export-pdf/<report_type>'}

    def test_onek_gelisiguzel_yutmaz(self):
        """``/api/export-`` öneki ``/api/export-stl-zip``i EŞLEŞTİRMEZ."""
        rotalar = {'/api/export-stl-zip', '/api/export-pdf/<report_type>'}
        assert d18._rotaya_cevir('/api/export-', rotalar) == set()

    def test_sorgu_dizgeli_ve_segment_onegi_kesin_cozulur(self):
        """V307/KIRMIZI-C: iki yeni kalıp tahmin etmez.

        ``?`` içeren önekte yol TAMDIR (önek değil); ``/`` ile biten önek
        segment düzeyinde eşlenir ama kuralın kalanı değişkenle başlamalıdır.
        """
        rotalar = {'/api/map-packs/labels', '/api/map-packs/<pack_id>',
                   '/api/tile/<layer_key>/<int:z>/<int:x>/<int:y>',
                   '/api/tile/cache/clear', '/api/export-stl-zip'}
        assert d18._onekten_rotalar('/api/map-packs/labels?bbox=',
                                    rotalar) == {'/api/map-packs/labels'}
        assert d18._onekten_rotalar('/api/tile/pack_detail/', rotalar) == {
            '/api/tile/<layer_key>/<int:z>/<int:x>/<int:y>'}
        # Segment ortasında biten önek ve LİTERAL kuyruklu kural yutulmaz
        # (``/api/map-packs/<pack_id>/cancel``in kalanı değişken değil).
        rotalar.add('/api/map-packs/<pack_id>/cancel')
        assert d18._onekten_rotalar('/api/export-', rotalar) == set()
        assert d18._onekten_rotalar('/api/map-packs/labels/', rotalar) == set()
        assert d18._onekten_rotalar('/api/yok/labels?x=', rotalar) == set()

    def test_parametrize_listesinden_rota_cozulur(self):
        kaynak = (
            "import pytest\n"
            "@pytest.mark.parametrize('yol', ['/api/a', '/api/b'])\n"
            "def test_x(client, yol):\n"
            "    client.post(yol, json={})\n")
        agac = ast.parse(kaynak)
        _, kapsamlar = d18._fonksiyon_kapsamlari(agac)
        cagri = [d for d in ast.walk(agac)
                 if isinstance(d, ast.Call)
                 and isinstance(d.func, ast.Attribute)
                 and d.func.attr == 'post'][0]
        kapsam = kapsamlar[id(cagri)]
        assert kapsam['yol'] == {'/api/a', '/api/b'}

    def test_sozluk_get_cagrisi_rota_sayilmaz(self):
        """``hf.get(k, '')`` HTTP çağrısı değildir; kör-nokta sayımını
        şişirirse tavan anlamsızlaşır."""
        cagri = self._ilk_cagri("hf.get(k, '')")
        assert not d18._istemci_cagrisi_mi(cagri)

    def test_istemci_cagrisi_taninir(self):
        for kaynak in ("client.post(yol, json={})",
                       "self.c.get(yol)",
                       "s.post(yol, headers=H)"):
            assert d18._istemci_cagrisi_mi(self._ilk_cagri(kaynak)), kaynak

    def test_rota_tablosu_url_map_ile_birebir(self):
        """V310/E2: çözücünün rota tablosu Flask'ın KENDİ tablosudur.

        Kök buydu: tablo yalnız ``app.py`` süslemelerini okuyordu, 3.1.0'ın
        blueprint uçları (``/api/stress-jobs`` …) hiç görünmüyordu. Yeni bir
        blueprint süzgecin dışında kalırsa burada adıyla kırmızı olur.
        """
        from hrma.app import app
        gercek = {k.rule for k in app.url_map.iter_rules()}
        cozucu = d18._butun_rotalar()
        assert cozucu == gercek, (
            'eksik: %s / fazla: %s'
            % (sorted(gercek - cozucu), sorted(cozucu - gercek)))

    @pytest.mark.parametrize('kaynak, beklenen', [
        ("UC = '/api/analysis-jobs'\n"
         "def test_x(client):\n    client.get(UC + '/capabilities')\n",
         {'/api/analysis-jobs/capabilities'}),
        ("UC = '/api/analysis-jobs'\n"
         "def test_x(client, k):\n    client.post(f'{UC}/{k}/cancel')\n",
         {'/api/analysis-jobs/<job_id>/cancel'}),
        ("from hrma import api_gerilme as ag\n"
         "def test_x(client, ad):\n"
         "    u = f'{ag.SAVED}/{ad[\"id\"]}/open'\n    client.post(u)\n",
         {'/api/stress-results/<name>/open'}),
        ("from hrma import api_akis\n"
         "def test_x(client, tur):\n    client.post(api_akis.LEGACY[tur])\n",
         {'/api/cfd/nozzle', '/api/fea/structural', '/api/fea/thermal'}),
        ("D = {'k': ('ad', '/calculate_solid'), 's': ('b', '/calculate')}\n"
         "def test_x(client):\n"
         "    for tip, (ad, uc) in D.items():\n        client.post(uc)\n",
         {'/calculate_solid', '/calculate'}),
        ("def test_x(client, html):\n"
         "    for a in html:\n"
         "        assert a.startswith('/static/'), a\n"
         "        client.get(a)\n",
         {'/static/<path:filename>'}),
        ("def test_x(client):\n"
         "    a = client.post('/api/stress-jobs').get_json()\n"
         "    client.get(a['result_url'])\n",
         {'/api/stress-jobs/<job_id>/result'}),
    ], ids=['sabit_arti_literal', 'f_dizge', 'ithal_nitelik_yerel_ad',
            'ithal_sozluk', 'sozluk_demeti', 'onek_kosulu',
            'yanittaki_adres'])
    def test_altinci_genisleme_kaliplari(self, kaynak, beklenen):
        ortam = d18._ModulOrtami(ast.parse(kaynak))
        cagri = max(d18._rota_cagrilari(ortam.agac), key=lambda c: c.lineno)
        cozuldu, adaylar = d18._genis_cozum(ortam, cagri.args[0])
        assert cozuldu and adaylar == beklenen, (cozuldu, adaylar)

    @pytest.mark.parametrize('kaynak', [
        # değerlerden biri bilinmiyor: bilinen kardeşi onu örtemez
        "def test_x(client, a):\n"
        "    uc = '/calculate'\n    if a:\n        uc = a.yol()\n"
        "    client.post(uc)\n",
        # iki kez atanan modül sabiti belirsizdir
        "UC = '/api/cad/assembly'\nUC = '/api/stress-jobs'\n"
        "def test_x(client):\n    client.get(UC + '/x')\n",
        # bilinmeyen parça LİTERAL segmentin yerini tutamaz
        "def test_x(client, a):\n    client.get(f'/api/{a}/nozzle')\n",
        # adresi yazan uç bu dosyada hiç çağrılmıyor
        "def test_x(client, a):\n    client.get(a['result_url'])\n",
        # koşulsuz dış veri
        "def test_x(client, html):\n"
        "    for a in html:\n        client.get(a)\n",
    ], ids=['kismi_bilgi', 'cift_atama', 'literal_segment', 'sahipsiz_adres',
            'kosulsuz_dis_veri'])
    def test_altinci_genisleme_tahmin_etmez(self, kaynak):
        ortam = d18._ModulOrtami(ast.parse(kaynak))
        cagri = max(d18._rota_cagrilari(ortam.agac), key=lambda c: c.lineno)
        assert d18._genis_cozum(ortam, cagri.args[0]) == (False, set())

    def test_cozulemeyen_cagri_tavani_asilmadi(self):
        """Kör nokta BÜYÜYEMEZ (ÖK-22 yönünde sıkılaştırma)."""
        kalanlar = d18._cozulemeyen_rota_cagrilari()
        assert len(kalanlar) <= d18.COZULEMEYEN_ROTA_CAGRISI_TAVANI, (
            'çözülemeyen rota çağrısı arttı (%d > %d); ya çözücü genişletilir '
            'ya çağrı literal yazılır: %s'
            % (len(kalanlar), d18.COZULEMEYEN_ROTA_CAGRISI_TAVANI,
               kalanlar[:12]))

    def test_tavan_olculen_sayiyla_hizali(self):
        """Tavan ölçümün ÜSTÜNDE bırakılırsa sessiz af olur."""
        kalanlar = d18._cozulemeyen_rota_cagrilari()
        assert d18.COZULEMEYEN_ROTA_CAGRISI_TAVANI - len(kalanlar) <= 5, (
            'tavan ölçümden çok yüksek: %d ölçüldü, tavan %d'
            % (len(kalanlar), d18.COZULEMEYEN_ROTA_CAGRISI_TAVANI))

    def test_degiskenle_cagrilan_uc_artik_gorunuyor(self):
        """Ölçülen kazanç: literal-kör tarayıcının kaçırdığı gerçek uçlar."""
        rotalar = d18._app_rotalari()
        test = d18._testin_cagirdiklari(rotalar)
        for yol in ('/export_liquid_cad', '/export_solid_motor_cad'):
            assert yol in test, (
                '%s testte çağrılıyor ama tarayıcı görmüyor' % yol)

    def test_alias_kardesler_birlikte_sayilir(self):
        takimlar = d18._rota_takimlari()
        assert any({'/api/combustion-stability',
                    '/api/analysis/combustion-stability'} <= t
                   for t in takimlar), (
            'aynı görünüm fonksiyonunun iki rotası takım sayılmıyor')


# ===========================================================================
# OH-D23-11 — bayat metin / kanıt hijyeni demeti (dört yarı)
# ===========================================================================
_RELEASE_TEST = os.path.join(KOK, 'tests', 'test_release_notes_language.py')
_BLOWDOWN_JS = os.path.join(KOK, 'hrma', 'static', 'js', 'blowdown_panel.js')
_D18_RAPOR = os.path.join(KOK, 'docs', 'scofield', 'raw', 'OH', 'D18',
                          'kati', 'a1', 'rapor.md')
_D18_OLCUM = os.path.join(KOK, 'docs', 'scofield', 'raw', 'OH', 'D18',
                          'kati', 'a1', 'sonra.json')


def _metin(yol):
    return io.open(yol, encoding='utf-8').read()


class TestOHD2311BayatMetinDemeti:

    def test_a_kunye_olmayan_bir_kapiyi_anlatmaz(self):
        """Künye 'atlanıyor' derse ORTADA BİR KAPI OLMALI.

        Ölçülen kusur: künye "yama gelene kadar skip" diyordu, kapı ÖH D18
        ile kaldırılmıştı. Bayat künye, sınanan bir sözleşmeyi sınanmıyor
        gibi gösterir.
        """
        from hrma.utils import update_checker
        agac = ast.parse(_metin(_RELEASE_TEST))
        kunye = (ast.get_docstring(agac) or '').lower()
        yama_var = hasattr(update_checker, 'split_notes_by_language')
        vaat = ('o güne kadar skip' in kunye
                or 'o gune kadar skip' in kunye)
        assert not (vaat and yama_var), (
            'künye "yama gelene kadar atlanır" diyor ama yama ZATEN '
            'uygulanmış (split_notes_by_language var): bölüm atlanmıyor, '
            'sözleşme sınanıyor — künye bayat')
        # İkinci yarı: vaat varsa gerçekten bir kapı da olmalı.
        kapili = [d.name for d in agac.body
                  if isinstance(d, ast.FunctionDef)
                  and any('skipif' in ast.dump(s) or 'node_gerekir'
                          in ast.dump(s) for s in d.decorator_list)]
        assert not (vaat and not kapili), (
            'künye atlama vaat ediyor ama hiçbir kapı yok: %s' % kapili)

    def test_b_modul_duzeyi_node_kapisi_yok(self):
        """Node kapısı SAF-PYTHON sözleşmesini yutmamalı.

        Modül düzeyi ``pytestmark`` node yoksa dosyadaki her şeyi
        atlıyordu — P13B1-09'un 'yama geri alınamaz' bekçisi dâhil.
        Node kurulu olmayan bir makinede sunucu yaması sessizce geri
        alınabilirdi.
        """
        metin = _metin(_RELEASE_TEST)
        assert 'pytestmark = pytest.mark.skipif' not in metin, (
            'modül düzeyi skipif geri geldi: node yoksa saf-Python '
            'sözleşme testleri de atlanır (fail-open)')

    @pytest.mark.parametrize('ad', [
        'test_yayin_notu_iki_dilli_kaynak_olarak_okunabiliyor',
        'test_sunucu_dil_ayirma_yamasi_geri_alinamaz',
        'test_sunucu_dil_bolumlerini_ayri_gonderir',
        'test_gercek_surum_notu_sinira_sigar',
        'test_kirpma_satir_sinirinda_ve_beyanli',
    ])
    def test_b_saf_python_testleri_kapisiz(self, ad):
        """Bu beş test node ÇALIŞTIRMAZ; her makinede koşmalı."""
        agac = ast.parse(_metin(_RELEASE_TEST))
        bulunan = [d for d in agac.body
                   if isinstance(d, ast.FunctionDef) and d.name == ad]
        assert bulunan, '%s kayboldu' % ad
        suslemeler = ast.dump(ast.Module(body=bulunan[0].decorator_list,
                                         type_ignores=[]))
        assert 'skipif' not in suslemeler and 'node_gerekir' not in suslemeler, (
            '%s node kapısına alınmış ama node çalıştırmıyor' % ad)

    def test_c_js_yorumu_geri_cekilmis_atfi_sabitlemez(self):
        """``blowdown_panel.js`` künyeyi ikinci kez yazmamalı.

        Ürün künyeyi ``CHUG_THRESHOLD_CITATION`` tek kaynağından alır ve o
        kaynak SP-8089 atfını AÇIKÇA geri çeker. Yorumun eski atfı sabit
        yazması, bayatlayacak ikinci bir künye kopyasıdır.
        """
        assert 'chugging risk (SP-8089)' not in _metin(_BLOWDOWN_JS), (
            'blowdown_panel.js geri çekilmiş SP-8089 atfını yeniden '
            'sabitliyor')

    def test_d_rapordaki_sayilar_olcumle_celiskisiz(self):
        """Kanıt hijyeni: raporun aktardığı sayı ölçüm dosyasını tutmalı."""
        import json
        import re
        olcum = json.load(io.open(kanit_gerekli(_D18_OLCUM), encoding='utf-8'))
        beklenen = {k: v['total_kg']
                    for k, v in olcum['P2B4-04']['yogunluk'].items()}
        m = re.search(r'([\d,]+) / ([\d,]+) / ([\d,]+) kg', _metin(kanit_gerekli(_D18_RAPOR)))
        assert m, 'raporun yoğunluk satırı bulunamadı'
        for yazili, anahtar in zip(m.groups(), ('200.0', '1200.0', '3000.0')):
            sayi = float(yazili.replace(',', '.'))
            assert abs(sayi - beklenen[anahtar]) < 5e-4, (
                'rapor %s kg yazıyor, ölçüm %.6f kg (yoğunluk %s)'
                % (yazili, beklenen[anahtar], anahtar))


# ===========================================================================
# OH-D23-22 — i18n anahtarı BLOK İÇİNE yazılır; bekçi kesiti de blok kadar
# ===========================================================================
class TestOHD2322I18nBlokKesiti:
    """Dalga briefinin "electron/sivi anahtarı dosya SONUNA blok olarak
    eklenebilir" istisnası, bekçinin kesitiyle çelişiyordu: EN kesiti
    ``tr: {`` işaretinde bitiyor (sona eklenen anahtar EN'de görünmez),
    TR kesiti dosya sonuna kadar gidiyor (sözlük kapandıktan SONRA yazılan,
    tarayıcıya HİÇ ulaşmayan anahtarı 'çevirisi var' sayıyor)."""

    def test_blok_disinda_anahtar_yok(self):
        import tests.test_engine_warning_i18n as i18n
        disarida = i18n._blok_disi_anahtarlar()
        assert not disarida, (
            'i18n_common.js içinde en/tr bloklarının DIŞINDA warn.* '
            'anahtarı var; oraya yazılan anahtar ya yanlış dile düşer ya '
            'hiç yüklenmez: %s' % disarida)

    def test_sona_eklenen_anahtar_TR_sayilmaz(self):
        """Kesit sözleşmesi: TR bloğu sözlük nesnesiyle BİTER.

        Eski dilim (``js[tr_start:]``) dosya sonuna kadar gidiyordu ve
        ``I18N.register`` çağrısından sonra yazılan bir anahtarı TR
        çevirisi sayıyordu — ölçüldü (once_ohd23_22.json).
        """
        import tests.test_engine_warning_i18n as i18n
        js, (en_ara, _), (tr_ara, _) = i18n._blok_araliklari()
        assert tr_ara[1] < len(js), 'TR bloğu dosya sonuna kadar gidiyor'
        kuyruk = js[tr_ara[1]:]
        assert 'I18N.register' in kuyruk or 'register(' in kuyruk, (
            'TR bloğunun kapanışı yanlış yerde bulunmuş')
        assert not i18n.KEY_RE.findall(kuyruk), (
            'sözlük kapandıktan sonra warn.* anahtarı var (tarayıcıya '
            'ulaşmaz): %s' % i18n.KEY_RE.findall(kuyruk)[:5])

    def test_iki_dil_ayni_sayida_anahtar_tasir(self):
        """Blok kesiti doğruysa iki sözlük eşit büyüklükte olmalı."""
        import tests.test_engine_warning_i18n as i18n
        en, tr = i18n._dicts()
        assert len(en) == len(tr), (
            'EN %d, TR %d anahtar — kesit kaymış olabilir'
            % (len(en), len(tr)))
        assert len(en) >= 300, 'sözlük kesiti çöktü: %d' % len(en)

    def test_yer_tutucu_icindeki_susler_blogu_bitirmez(self):
        """``'{shown} / {total}'`` gibi metinler parantez sayımını bozmaz."""
        import tests.test_engine_warning_i18n as i18n
        _, (_, en_metin), (_, tr_metin) = i18n._blok_araliklari()
        assert '{shown}' in tr_metin or '{shown}' in en_metin, (
            'yer tutuculu satır kesitin içinde kalmadı')


# ===========================================================================
# OH-D23-01 — iddiasız test nüfusu (ilk dilim; nüfus SIFIRA indi)
# ===========================================================================
import tests.test_d22_bekci_cevirisi_a1 as d22  # noqa: E402


class TestOHD2301IddiasizNufus:
    """Kalemin başlığı 426 diyordu; o sayı D22 ölçütüyle (yalnız
    ``ast.Assert``) ölçülmüştü ve ölçüt kördü. ÖLÇÜLDÜ (once/sonra
    _ohd23_01.json): aynı ağaçta D22 ölçütü 430, D23 ölçütü 56, D24
    ölçütü (yardımcı delegasyonu çözülünce) 0."""

    def test_olcut_modul_ici_yardimciyi_cozer(self):
        kaynak = (
            'def _dogrula(x):\n'
            '    assert x > 0\n\n'
            'def test_x():\n'
            '    _dogrula(1)\n')
        agac = ast.parse(kaynak)
        tablo = d22._modul_fonksiyonlari(agac)
        test = [d for d in agac.body
                if isinstance(d, ast.FunctionDef) and d.name == 'test_x'][0]
        assert d22._iddia_tasiyor(test, tablo), (
            'iddiasını modül içi yardımcıya delege eden test iddiasız '
            'sayıldı')
        assert not d22._iddia_tasiyor(test, {}), (
            'tablo verilmeyince ölçüt yine de "iddia var" diyor — '
            'delegasyon kredisi kaynaksız veriliyor')

    def test_olcut_iddiasiz_yardimciyi_kredilendirmez(self):
        """Fail-closed: gövdesinde iddia OLMAYAN yardımcı kredi vermez."""
        kaynak = ('def _yaz(x):\n'
                  '    print(x)\n\n'
                  'def test_x():\n'
                  '    _yaz(1)\n')
        agac = ast.parse(kaynak)
        test = [d for d in agac.body
                if isinstance(d, ast.FunctionDef) and d.name == 'test_x'][0]
        assert not d22._iddia_tasiyor(test, d22._modul_fonksiyonlari(agac))

    def test_olcut_dongude_takilmaz(self):
        """Karşılıklı çağıran iki yardımcı sonsuz özyineleme yapmamalı."""
        kaynak = ('def _a(x):\n    return _b(x)\n\n'
                  'def _b(x):\n    return _a(x)\n\n'
                  'def test_x():\n    _a(1)\n')
        agac = ast.parse(kaynak)
        test = [d for d in agac.body
                if isinstance(d, ast.FunctionDef) and d.name == 'test_x'][0]
        assert not d22._iddia_tasiyor(test, d22._modul_fonksiyonlari(agac))

    def test_destek_modulu_yardimcilari_da_cozulur(self):
        """``tests/support`` içindeki ortak iddia çekirdeği görünmeli."""
        tablo = d22._destek_fonksiyonlari()
        assert 'json_capasi' in tablo, (
            'tests/support yardımcıları tabloya girmiyor')

    def test_iki_tavan_da_olculen_sayiyla_hizali(self):
        """Tavan ölçümün ÜSTÜNDE bırakılırsa sessiz af olur."""
        _, iddiasiz = d22._iddiasiz_test_nufusu()
        _, delegesiz = d22._iddiasiz_test_nufusu(delegasyon=False)
        assert d22.IDDIASIZ_NUFUS_TAVANI == 0, (
            'iddiasız nüfus tavanı sıfırdan yükseltilmiş: %d'
            % d22.IDDIASIZ_NUFUS_TAVANI)
        assert len(iddiasiz) == 0, sorted(iddiasiz)[:10]
        assert d22.IDDIASIZ_DELEGESIZ_TAVANI - len(delegesiz) <= 3, (
            'delegesiz tavan ölçümden yüksek: %d ölçüldü, tavan %d'
            % (len(delegesiz), d22.IDDIASIZ_DELEGESIZ_TAVANI))

    def test_dogrulama_bayraklari_iddiaya_bagli(self):
        """test_solid_rocket_validation artık 'passed'i SINIYOR."""
        yol = os.path.join(KOK, 'tests', 'test_solid_rocket_validation.py')
        metin = _metin(yol)
        assert metin.count('_bayraklari_dogrula(') >= 5, (
            'doğrulama bayrakları yine yalnız ekrana basılıyor')


# ===========================================================================
# P15B3-10 — sarsım matrisi üç ucun ötesine geçer (kalan yarı)
# ===========================================================================
#
# Kalemin ölçülen hâli: ``shake`` kampanyanın en verimli aracı ama tests/
# ağacında ``shake.run(...)`` YALNIZ ``/calculate`` üstünde koşuyordu (D23
# ölçümü). Engelin kökü tek bir eksiklikti — her uç için GEÇERLİ taban yük —
# ve o katalog D23'te (P10B4-16) birleşti. Bu aşamada matris FİİLEN koştu:
# ÖLÇÜLDÜ (sonra_p15b3_10.json) — katalogdaki 66 ölçülebilir ucun 66'sında
# sarsım matrisi hatasız koştu, toplam 380,6 sn, 14 ölü girdi bulundu.
#
# Bekçinin bütçesi: 380 sn bir test süiti için fazladır. Bölme SESSİZ
# DEĞİLDİR — ağır uçlar ADIYLA ve ÖLÇÜLEN SÜRESİYLE aşağıda durur, sayıları
# kilitlidir (büyümesi = kapsamın sessizce daralması).

#: ÖLÇÜLEN süresi 3 sn'yi aşan uçlar (sonra_p15b3_10.json). Bekçi bunları
#: her koşumda sarsmaz; kapsam BEYANI olarak adıyla durur ve liste
#: BÜYÜYEMEZ. Ölçüm aracı (``tools/wiring_map.measure_endpoint``) hepsini
#: koşabilir ve kampanya ölçümlerinde koştu.
AGIR_UCLAR = {
    '/api/correlation-report': 140.8,
    '/parametric-analysis': 43.0,
    '/api/transient-analysis': 42.7,
    '/api/uncertainty-analysis': 42.4,
    '/calculate': 28.9,
    '/api/quick-geometry': 22.9,
    '/calculate_liquid': 16.4,
    '/api/fea/planar-grain': 9.3,
    '/api/solid-monte-carlo': 8.1,
    '/api/find-optimum-of': 6.8,
    '/api/advanced-performance-analysis': 4.6,
    '/api/cfd/nozzle': 3.4,
}

#: ÖLÇÜLEN ölü girdiler (sarsıldığında çıktının HİÇBİR yaprağını
#: değiştirmeyen alanlar). Bu bir AF DEĞİL borç kaydıdır: liste
#: BÜYÜYEMEZ, yeni ölü girdi kırmızıdır. Küçülmesi beklenen yöndür.
#: Sahipleri kendi kulvarlarındadır (motor dosyaları), bu kulvar ölçer
#: ve kilitler.
#:
#: ÖH D26 fix-25a — ``/api/analysis/wall-profile`` satırından ``burn_time``
#: ve ``mdot_total`` DÜŞÜRÜLDÜ (4 -> 2; nüfus 14 -> 12, küçülme yönü).
#: DİKKAT: bu alanlar "canlı oldu" diye düşmedi — ölçüm aksini söylüyor.
#: Sarsıldıklarında değişen TEK yaprak kendi yankılarıdır
#: (``.inputs_not_used[0].submitted`` / ``[1].submitted``), yani ``shake``
#: onları artık ``dead_inputs`` yerine ``echo_only_inputs`` sayıyor ve
#: envanter yalnız ``dead_inputs``a bakıyordu. Sebep D25 app-api a4 /
#: P16B3-18: uç, YUTTUĞU girdiyi ARTIK ADIYLA İLAN EDİYOR
#: (``inputs_not_used``). Borç kaybolmadı, TEST tarafı defterden ÜRÜN
#: beyanına taşındı ve orada kendi ölçümlü bekçileri var
#: (``tests/test_d25_app_api_a4.py::TestP16B318YutulanGirdi``: beyanın
#: gerekçesi ``burn_time`` 1/10/300 için wall_profile'ın BİT-AYNI kaldığı
#: ölçülerek sınanıyor; ``mdot_total`` yalnız boğaz verildiğinde yutuluyor,
#: boğazsız hâlde ETKİLİ olduğu için beyan edilmiyor). Fail-closed korunur:
#: beyan sökülür de alanlar sessiz ölüye dönerse ``yeni`` kapısı kırmızı
#: verir.
OLU_GIRDI_ENVANTERI = {
    '/analyze_structural_safety': ('burn_time',),
    '/api/analysis/wall-profile': ('chamber_length', 'expansion_ratio'),
    # ``BOGUS_KEY`` katalog yükünün KASITLI sahte alanı (uç bilinmeyen
    # anahtarı yutuyor mu diye konmuş); ölü olması DOĞRU davranıştır.
    '/api/gimbal-mount': ('BOGUS_KEY',),
    '/api/solid-monte-carlo': ('chamber_diameter', 'core_diameter',
                               'expansion_ratio', 'grain_length',
                               'n_samples'),
    '/calculate': ('hole_diameter_max', 'hole_diameter_min'),
    '/calculate_liquid': ('stoichiometric_of',),
}


# ---------------------------------------------------------------------------
# V305/C1 (28 Eki) — ``/calculate_solid`` taban yükü artık katı örneğin GERÇEK
# sayfa gövdesi (``uc_katalogu``: 'examples/*.hrma (kati)', 106 alan; V301/
# ÖRNEK 5fa435893 + KABUL hasadı). Sayfa Hesapla'da her paneldeki alanı bu
# uca gönderir; eski taban (dar API gövdesi) bu alanları hiç taşımadığı için
# matris onları görmüyordu. Ölçüldü: 37 alan bu uçta ölü. Hepsi ADIYLA iki
# beyan katmanından birine girer; ikisi de fail-closed:
#
#   (1) ÜRÜN BEYANI (23 alan) — motor taban yanıtında ``unwired_inputs`` ile
#       hangi alanı NEDEN kullanmadığını söyler (``computed_by_solver``,
#       ``structural_output``, ``test_bench_only``, ``informational``,
#       ``overridden_by_material``, ``geometry_not_modelled``). Sayfa ölçümü
#       (``tools/wiring_map.measure_page``) aynı beyanı ``declared_unwired``
#       diye zaten okuyor; uç ölçümü okumuyordu. Beyan STATİK DEĞİL, her
#       koşumda yanıttan okunur. Beyanlı ama bu uçta CANLI alan kırmızıdır
#       (beyan çürümesi). Beyan yalnız ``URUN_BEYANI_OKUNAN_UCLAR``da okunur.
#   (2) BAŞKA TÜKETİCİ (17 alan; V306 +mc_n_samples, V310 +gövde ve yük, ``BASKA_TUKETICI_BEYANI``) — ürünün beyan
#       etmediği alanlar bu uçta değil başka yerde tüketilir; tüketici ADIYLA
#       yazılır ve ``test_baska_tuketici_beyani_olculuyor`` onu ÖLÇER (tane
#       tipine bağlı alanlar o tipte, yörünge alanları yörünge ucunda canlı).
#       Burada canlanan alan listede kalamaz (``olu_a`` kapısı).
# ---------------------------------------------------------------------------
URUN_BEYANI_OKUNAN_UCLAR = ('/calculate_solid',)

#: Alan -> (tüketici, ölçüm bağlamı). Bağlam ``None`` ise uç tüketicisi yoktur
#: ve gerekçe metindedir (ölçülecek ikinci uç yok).
BASKA_TUKETICI_BEYANI = {
    '/calculate_solid': {
        # Yörünge paneli: solid.html computeTrajectory() bu dört alanı
        # /api/trajectory-analysis'e initial_mass / final_mass /
        # drag_coefficient / reference_area adıyla gönderir.
        'traj_initial_mass': ('/api/trajectory-analysis', 'initial_mass'),
        'traj_final_mass': ('/api/trajectory-analysis', 'final_mass'),
        'traj_drag_coeff': ('/api/trajectory-analysis', 'drag_coefficient'),
        'traj_ref_area': ('/api/trajectory-analysis', 'reference_area'),
        # V306/HIZ kalem 2 (b94e913e0, M-KATI-35): Monte Carlo panelinin
        # 'Örnek Sayısı' alanı. solid.html runSolidMonteCarlo() onu
        # getElementById('mc_n_samples') ile okur ve YALNIZ
        # /api/solid-monte-carlo gövdesine n_samples adıyla koyar;
        # collectAllParameters() (Hesapla gövdesi) onu TAŞIMAZ. Bu uçta
        # görünmesinin tek nedeni taban yükün örnek PROJE dosyası olması:
        # project_bar.js serializeFields() id'li her alanı kaydeder (proje
        # açılınca kullanıcının örnek sayısı geri gelir — davranış korunur).
        'mc_n_samples': ('/api/solid-monte-carlo', 'n_samples'),
        # Devre dışı gösterge (solid.html: disabled, data-derived-from=
        # "thrust_curve"): kullanıcı GİREMEZ, itki eğrisinden doldurulur;
        # yörünge gövdesi de onu göndermez. Yutulan kullanıcı değeri yok.
        'traj_burn_time': (None, 'disabled derived display field'),
        # 3.1.0 (G1): gövde kütlesi ve faydalı yük. Hesapla gövdesi taşımaz;
        # flight_handoff.js seedVehicleMass() ikisini motorun kuru kütlesine
        # ekler ve toplamı yukarıda ölçülen traj_initial_mass / traj_final_mass
        # alanlarına yazar (uçuş ucuna o yoldan gider).
        'airframe_mass': (None, 'seedVehicleMass'),
        'payload_mass': (None, 'seedVehicleMass'),
        # Tane FEA panelinin istemci tarafı ağ çizimi onay kutusu
        # (hrma/static/js/fea_panel.js gShowMesh); hesap girdisi değil.
        'grainfea_show_mesh': (None, 'client-side FEA mesh overlay toggle'),
        # Tane tipine bağlı kesit alanları: taban tane BATES, bu alanlar
        # yalnız kendi tiplerinde canlı (aynı uç, grain_type bağlamı).
        'star_points': ('/calculate_solid', {'grain_type': 'star'}),
        'star_radius': ('/calculate_solid', {'grain_type': 'star'}),
        'fin_count': ('/calculate_solid', {'grain_type': 'finocyl',
                                           'fin_length': 10}),
        'fin_width': ('/calculate_solid', {'grain_type': 'finocyl',
                                           'fin_length': 10}),
        'fin_length': ('/calculate_solid', {'grain_type': 'finocyl',
                                            'fin_length': 10}),
        'slot_count': ('/calculate_solid', {'grain_type': 'slotted',
                                            'slot_depth': 10}),
        'slot_width': ('/calculate_solid', {'grain_type': 'slotted',
                                            'slot_depth': 10}),
        'slot_depth': ('/calculate_solid', {'grain_type': 'slotted',
                                            'slot_depth': 10}),
    },
}


def _urun_beyani(istemci, yol):
    """Ucun taban yanıtındaki ``unwired_inputs`` beyanı (alan kümesi).

    Çağrı LİTERAL rota ile yazılır (TestOHD2312RotaCikarimi tavanı:
    değişken rota çözülemeyen çağrı sayılır); tek okunan uç katı ucudur.
    """
    import contextlib
    from tests.support import uc_katalogu
    assert yol == '/calculate_solid' == uc_katalogu.kayit(yol).cagri_yolu, (
        'ürün beyanı yalnız katı ucunda okunur; yeni uç literal çağrıyla '
        'eklenmeli')
    with contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(io.StringIO()):
        r = istemci.post('/calculate_solid',
                         json=uc_katalogu.taban_yuk('/calculate_solid'))
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    beyan = (r.get_json() or {}).get('unwired_inputs') or {}
    return {a for alanlar in beyan.values() for a in (alanlar or [])}


def _hafif_uclar():
    from tests.support import uc_katalogu
    return [y for y in uc_katalogu.olculebilir_uclar()
            if y not in AGIR_UCLAR]


def _hafif_uc_parametreleri():
    """``_hafif_uclar`` aynen; YALNIZ ``/api/export-step`` build123d'ye kapılı.

    O ucun sarsım matrisinin taban çağrısı STEP üretir: build123d yoksa uç
    501 döner ve matris koşamaz. Öteki uçların hepsi her ortamda koşar.
    """
    return [pytest.param(y, marks=_STEP_GEREKLI) if y == '/api/export-step'
            else y for y in _hafif_uclar()]


class TestP15B310SarsimKapsami:

    @pytest.fixture(scope='class')
    def istemci(self):
        from hrma.app import app
        app.config['TESTING'] = True
        return app.test_client()

    def test_katalog_ucun_otesine_gecti(self):
        """Kalemin ölçtüğü hâl: 75 POST ucundan 3-4'ü sarsılıyordu."""
        from tests.support import uc_katalogu
        olculebilir = uc_katalogu.olculebilir_uclar()
        # Adıyla kaldırılan uçlar (küme ölçüsü; SAYI değişmez): ölü takma yol
        # /api/analysis/thermal-protection D30 app-api-uc a1'de silindi (OH-D29-13 +
        # P7B1-22, 0dd609b7); kardeşi /api/thermal-protection katalogda kalır.
        ADLI_KALDIRILAN = {'/api/analysis/thermal-protection': 'OH-D29-13 (D30 uc a1 0dd609b7)'}
        assert not (set(ADLI_KALDIRILAN) & set(olculebilir)), 'kaldırıldı denen uç katalogda duruyor'
        assert '/api/thermal-protection' in olculebilir, 'kardeş uç katalogdan düştü'
        assert len(olculebilir) + len(ADLI_KALDIRILAN) >= 66, (
            'katalog daraldı: %d ölçülebilir uç (+%d adlı kaldırılan)' % (len(olculebilir), len(ADLI_KALDIRILAN)))
        # Silinen takma yol hafif uçtu; adlı kaldırılan kümesiyle birlikte sayılır (SAYI düşürülmez).
        assert len(_hafif_uclar()) + len(ADLI_KALDIRILAN) >= 54, (
            'bekçinin her koşumda sarstığı uç sayısı düştü: %d (+%d adlı kaldırılan)'
            % (len(_hafif_uclar()), len(ADLI_KALDIRILAN)))

    def test_agir_uc_listesi_buyumez(self):
        """Ağır uç listesi kapsamın DIŞINDA kalanların beyanıdır.

        Büyümesi, bekçinin sessizce daha az uç sarsması demektir.
        """
        from tests.support import uc_katalogu
        katalog = set(uc_katalogu.olculebilir_uclar())
        assert len(AGIR_UCLAR) <= 12, (
            'ağır uç listesi büyüdü: %d' % len(AGIR_UCLAR))
        yabanci = sorted(set(AGIR_UCLAR) - katalog)
        assert not yabanci, (
            'ağır uç listesi katalogda olmayan uç taşıyor (bayat): %s'
            % yabanci)

    @pytest.mark.parametrize('yol', _hafif_uc_parametreleri())
    def test_ucun_sarsim_matrisi_kosuyor(self, istemci, yol):
        """Her hafif uçta matris koşar ve ÖLÜ GİRDİ envanteri aşılmaz."""
        import contextlib
        from tools import wiring_map
        if yol == '/api/export-stl' and not kurulu_mu('build123d'):
            # 3.1.0: taban çağrı birleşik gövde ister. Çekirdeksiz dilimde
            # sözleşme adlı rettir (atlanmaz); matris step-export işinde.
            from tests.support import uc_katalogu
            from tests.test_d15_app_api_a3 import assert_tek_govde_stl
            assert_tek_govde_stl(istemci.post(
                '/api/export-stl', json=uc_katalogu.taban_yuk(yol),
                headers=uc_katalogu.headers()))
            return
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            rapor = wiring_map.measure_endpoint(istemci, yol)
        beklenen = set(OLU_GIRDI_ENVANTERI.get(yol, ()))
        # V305/C1: başka tüketicili alanlar (ölçümlü beyan) burada ölü
        # OLMALI; canlanırsa aşağıdaki ``olu_a`` kapısı kırmızı verir.
        beklenen |= set(BASKA_TUKETICI_BEYANI.get(yol, {}))
        urun_beyani = (_urun_beyani(istemci, yol)
                       if yol in URUN_BEYANI_OKUNAN_UCLAR else set())
        canli_beyan = sorted(urun_beyani & set(rapor.live_inputs))
        assert not canli_beyan, (
            '%s: ürün bu alanları unwired_inputs ile kullanılmıyor diye '
            'beyan ediyor ama sarsım sonucu değiştiriyor (beyan çürümesi): '
            '%s' % (yol, canli_beyan))
        yeni = sorted(set(rapor.dead_inputs) - beklenen - urun_beyani)
        assert not yeni, (
            '%s: YENİ ölü girdi (kullanıcı değeri giriyor, sonuca hiç '
            'girmiyor): %s' % (yol, yeni))
        olu_a = sorted(beklenen - set(rapor.dead_inputs))
        assert not olu_a, (
            '%s: ölü girdi envanteri ölü satır taşıyor (bu alanlar artık '
            'canlı, listeden çıkarın): %s' % (yol, olu_a))

    @pytest.mark.parametrize('yol, alan', sorted(
        (y, a) for y, d in BASKA_TUKETICI_BEYANI.items() for a in d))
    def test_baska_tuketici_beyani_olculuyor(self, istemci, yol, alan):
        """V305/C1: beyan edilen tüketici alanı GERÇEKTEN tüketiyor.

        Bağlamlı tüketici: taban yük + bağlam 200 döner ve alan sarsılınca
        (sayaçlar +1, ötekiler ×1,1) yanıt değişir. Tüketicisi olmayan iki
        alan (gösterge, istemci onay kutusu) için sayfa gerçeği ölçülür.
        """
        import contextlib
        import json as _json
        import pathlib
        import re
        from tests.support import uc_katalogu
        tuketici, baglam = BASKA_TUKETICI_BEYANI[yol][alan]
        kok = pathlib.Path(KOK)
        sayfa = (kok / 'hrma' / 'templates' / 'solid.html').read_text(
            encoding='utf-8')
        if tuketici is None:
            if alan == 'traj_burn_time':
                assert re.search(r'id="traj_burn_time"[^>]*\bdisabled\b'
                                 r'[^>]*data-derived-from="thrust_curve"',
                                 sayfa), 'gösterge artık devre dışı değil'
            elif baglam == 'seedVehicleMass':
                fh = (kok / 'hrma' / 'static' / 'js' / 'flight_handoff.js'
                      ).read_text(encoding='utf-8')
                g = fh[fh.index('function seedVehicleMass('):]
                g = g[:g.index('\n    }\n')]
                assert "oku('%s')" % alan in g
                assert 'traj_initial_mass' in g and 'traj_final_mass' in g
                assert 'id="%s"' % alan in sayfa
                assert 'FH.seedVehicleMass(' in sayfa
                hesap = sayfa[sayfa.index('function collectAllParameters('):]
                hesap = hesap[:hesap.index('async function calculateSolid(')]
                assert alan not in hesap, (
                    'Hesapla gövdesi %s alanını taşıyor' % alan)
            else:
                fea = (kok / 'hrma' / 'static' / 'js' / 'fea_panel.js'
                       ).read_text(encoding='utf-8')
                assert 'id="%s"' % alan in fea and 'gShowMesh' in fea
            return
        if isinstance(baglam, dict):
            taban = dict(uc_katalogu.taban_yuk(yol), **baglam)
            anahtar = alan
        elif tuketici == '/api/solid-monte-carlo':
            # runSolidMonteCarlo(): alan okunur, n_samples adıyla YALNIZ
            # Monte Carlo isteğine konur; Hesapla gövdesi onu taşımaz.
            mc = sayfa[sayfa.index('async function runSolidMonteCarlo('):]
            mc = mc[:mc.index("fetch('/api/solid-monte-carlo'")]
            assert "getElementById('%s')" % alan in mc, (
                'Monte Carlo akışı %s alanını okumuyor' % alan)
            assert 'data.%s = ' % baglam in mc, (
                'Monte Carlo isteği %s anahtarını taşımıyor' % baglam)
            hesap = sayfa[sayfa.index('function collectAllParameters('):]
            hesap = hesap[:hesap.index('async function calculateSolid(')]
            assert alan not in hesap, (
                'Hesapla gövdesi %s alanını taşıyor — artık bu uçta '
                'beyan edilemez' % alan)
            taban = uc_katalogu.taban_yuk(tuketici)
            anahtar = baglam
        else:
            # computeTrajectory() YORUNGE_ALAN_KIMLIGI eşlemesi.
            assert "%s: '%s'" % (baglam, alan) in sayfa, (
                'sayfa %s alanını %s anahtarıyla göndermiyor' % (alan,
                                                                 baglam))
            taban = uc_katalogu.taban_yuk(tuketici)
            anahtar = baglam

        def _post(govde):
            # Literal rotalar (çözülemeyen rota çağrısı tavanı, d18).
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                if tuketici == '/api/trajectory-analysis':
                    r = istemci.post('/api/trajectory-analysis', json=govde)
                elif tuketici == '/api/solid-monte-carlo':
                    r = istemci.post('/api/solid-monte-carlo', json=govde)
                else:
                    assert tuketici == '/calculate_solid', tuketici
                    r = istemci.post('/calculate_solid', json=govde)
            assert r.status_code == 200, r.get_data(as_text=True)[:300]
            return _json.dumps(r.get_json(), sort_keys=True, default=str)

        once = _post(taban)
        sarsik = dict(taban)
        deger = taban[anahtar]
        # Sayaçlar (+1): tam sayı bekleyen alan ×1,1 ile 422 olurdu
        # (n_samples bandı tam sayı ister, 20 → 21).
        sarsik[anahtar] = (deger + 1 if anahtar.endswith(
            ('_count', 'points', 'n_samples')) else deger * 1.1)
        assert _post(sarsik) != once, (
            '%s: beyan edilen tüketici %s alanı (%s) tüketmiyor'
            % (alan, tuketici, anahtar))

    def test_baska_tuketici_beyani_buyumez(self):
        """Beyan bir borç kaydı değil ama SINIRLI: büyümesi kırmızıdır."""
        toplam = sum(len(v) for v in BASKA_TUKETICI_BEYANI.values())
        # 14 -> 15 (V306/ONARIM-ALTYAPI kalem 1): mc_n_samples ADIYLA ve
        # ölçülen tüketiciyle (test_baska_tuketici_beyani_olculuyor) girdi;
        # tavan sayıyla eşit tutulur, sonraki her ekleme yine KIRMIZI.
        # 15 -> 17 (3.1.0): airframe_mass ve payload_mass, tüketicisi adıyla.
        assert toplam <= 17, 'başka tüketici beyanı büyüdü: %d' % toplam

    def test_olu_girdi_envanteri_bayat_uc_tasimaz(self):
        from tests.support import uc_katalogu
        katalog = set(uc_katalogu.olculebilir_uclar())
        yabanci = sorted(set(OLU_GIRDI_ENVANTERI) - katalog)
        assert not yabanci, (
            'ölü girdi envanteri katalogda olmayan uç taşıyor: %s' % yabanci)
        toplam = sum(len(v) for v in OLU_GIRDI_ENVANTERI.values())
        assert toplam <= 14, 'ölü girdi nüfusu büyüdü: %d' % toplam
