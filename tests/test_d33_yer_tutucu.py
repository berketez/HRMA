# -*- coding: utf-8 -*-
"""ÖH D33 · OH-D33-48 — FORM YER TUTUCUSU: ÇEVRİLİ OLACAK VE ALANA SIĞACAK.

Neden bu dosya var
------------------
OH-D33-47 (emsal, ``954177c6``) katı sayfasında İKİ yer tutucu buldu: ikisi
de Türkçe arayüzde İngilizce duruyordu ve ikisi de alandan taşıp sözcük
ortasından kırpılıyordu. O onarım iki alanı kapattı ama SINIFI kapatmadı;
kapanış notu da bunu adıyla yazdı ("bu iki alan buzdağının görünen kısmı").

Bu süpürme dalgasında şablonların TAMAMI ölçüldü (Playwright, sistem
Chrome'u, 1440x900, hem ``en`` hem ``tr`` kipinde, gerçek sunucu):

* 60 yer tutucunun 7'sinde çeviri anahtarı YOKTU ve hepsi ``liquid.html``
  içindeydi; Türkçe arayüzde İngilizce duruyorlardı.
* 22 yer tutucu-alan çifti (dil ayrı sayılırsa) alandan TAŞIYORDU. En kötüsü
  ``#chamber_pressure``: 286 piksellik alanda 1024,8 piksellik metin, yani
  görünen kısım dörtte birden azdı.

Ölçümün fiziği
--------------
Girdi alanları tek aralıklı (monospace) 14 piksellik yazı tipiyle çiziliyor
(``14px "JetBrains Mono", "SF Mono", Consolas, monospace``). Ölçülen ilerleme
genişliği HER karakter için 8,4 piksel; 122 karakterlik dize tam 1024,8
piksel ölçtü (122 x 8,4). Bu yüzden bütçe KARAKTER cinsinden yazılabiliyor ve
bu bekçinin tarayıcıya ihtiyacı yok: alanın ölçülen iç genişliği burada
durur, kural ``karakter x 8,4 <= iç genişlik`` olarak uygulanır.

Bekçinin kuralı METİN DEĞİL KURALDIR: hangi cümlenin yazılacağını değil,
(a) her yer tutucunun bir çeviri anahtarına bağlı olmasını, (b) anahtarın
sayfanın yüklediği sözlükte EN+TR olarak bulunmasını, (c) şablondaki yedek
metnin EN sözlük girdisiyle birebir aynı olmasını, (d) iki dildeki metnin de
ölçülen alana sığmasını şart koşar. Yeni bir yer tutucu eklenip ölçülmezse
bekçi KIRMIZI verir (fail-closed): ölçülmemiş alan "sığıyor" sayılmaz.
"""
import re
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
SABLONLAR = KOK / 'hrma' / 'templates'
JS_DIZINI = KOK / 'hrma' / 'static' / 'js'

#: Ölçülen tek aralıklı ilerleme genişliği (piksel/karakter). 14px yazı tipi;
#: canvas ``measureText`` her dizede tam ``8.4 * uzunluk`` döndürdü.
PIKSEL_KARAKTER = 8.4

#: Alanların ÖLÇÜLEN iç genişliği (clientWidth - yatay dolgu), piksel.
#: Kaynak: Playwright turu, sistem Chrome'u, 1440x900, ``en`` ve ``tr``
#: kipleri; iki dilden KÜÇÜK olan değer yazıldı. Gizli sekmelerdeki alanlar
#: ölçüm sırasında ``display:block !important`` ile görünür kılındı, ölçüm
#: bitince sayfa eski hâline döndürüldü. Enjektör kollarının alanları
#: (``outer_diameter``, ``pintle_diameter``, ``n_slots``) ilgili enjektör
#: türü seçilerek ayrıca ölçüldü.
#: simple.html (1) + uzaytek.html (3) ölçüm girdileri emekli — sayfa sökümü: Berke 23 Eyl, dalga36/sokum
ALAN_GENISLIGI = {
    # V301/E1: pintle dalının yeni yer tutuculu alanları — Python Playwright
    # (headless shell 1208), 1440x900, en + tr; pintle seçilip teğet kipe
    # geçilerek ölçüldü (ölçüm: docs/scofield/raw/OH/V301/ayberk1/
    # enjektor-pintle/sonra_{en,tr}_ekran.json). Beşi de 312 px.
    ('advanced.html', 'annular_gap'): 312,
    ('advanced.html', 'pintle_radial_hole_count'): 312,
    ('advanced.html', 'pintle_radial_hole_diameter'): 312,
    ('advanced.html', 'pintle_tangential_angle'): 312,
    ('advanced.html', 'skip_distance'): 312,
    # v3.0.1 port kulvarı (20 Eki): artık et alanı — ana model ölçtü, Playwright
    # 1440x900, en + tr; kalibrasyon: aynı formdaki chamber_diameter_input
    # aynı yöntemle tablodaki 312 px'i verdi (clientWidth − yatay dolgu).
    ('advanced.html', 'residual_web_thickness'): 312,
    # V301/E2: pintle DIŞI enjektör kollarının yeni yer tutuculu alanları
    # (ön-dolu sayılar söküldü; boş = çözücü/devre boyutlandırır, beyanlı).
    # Python Playwright (headless shell 1208), 1440x900, en + tr; her tip
    # seçilerek ölçüldü (docs/scofield/raw/OH/V301/ayberk1/enjektor-genel/
    # yer_tutucu_genislik.json). Hepsi 312 px.
    ('advanced.html', 'plate_thickness'): 312,
    ('advanced.html', 'impingement_angle'): 312,
    ('advanced.html', 'element_pairs'): 312,
    ('advanced.html', 'orifice_diameter'): 312,
    ('advanced.html', 'swirl_chamber_diameter'): 312,
    # V301 ana model (26 Eki, H-PANEL birleşmesi): c* verimi alanı — Python
    # Playwright (chromium 1208, headless, WebGL kapalı), 1440x900, en + tr;
    # iç genişlik 305 px iki dilde (betik: scratchpad _ana_model/fs/genislik2.py).
    ('advanced.html', 'combustion_efficiency'): 305,
    ('advanced.html', 'swirl_angle'): 312,
    ('advanced.html', 'slot_width'): 312,
    ('advanced.html', 'slot_height'): 312,
    ('advanced.html', 'coaxial_inner_flow_fraction'): 312,
    ('advanced.html', 'ambient_temp'): 302,
    ('advanced.html', 'burn_time_impulse'): 403,
    ('advanced.html', 'chamber_diameter_input'): 312,
    ('advanced.html', 'chamber_length_override'): 302,
    ('advanced.html', 'contraction_ratio'): 312,
    ('advanced.html', 'discharge_coefficient'): 666,
    ('advanced.html', 'expansion_ratio'): 312,
    ('advanced.html', 'feed_line_inner_diameter_mm'): 312,
    ('advanced.html', 'feed_line_length_m'): 312,
    ('advanced.html', 'hole_diameter_max'): 312,
    ('advanced.html', 'hole_diameter_min'): 312,
    ('advanced.html', 'l_star'): 312,
    ('advanced.html', 'motor_description'): 646,
    ('advanced.html', 'motor_name'): 646,
    ('advanced.html', 'n_holes_override'): 302,
    ('advanced.html', 'n_slots'): 312,
    ('advanced.html', 'outer_diameter'): 312,
    ('advanced.html', 'oxidizer_density'): 312,
    ('advanced.html', 'parachute_area'): 302,
    ('advanced.html', 'parachute_cd'): 302,
    ('advanced.html', 'parachute_deploy_delay'): 302,
    ('advanced.html', 'pintle_diameter'): 312,
    ('advanced.html', 'port_count'): 312,
    ('advanced.html', 'tank_pressure'): 1334,
    ('advanced.html', 'target_velocity'): 312,
    ('advanced.html', 'thrust_impulse'): 403,
    ('liquid.html', 'chamber_diameter'): 286,
    ('liquid.html', 'chamber_pressure'): 286,
    ('liquid.html', 'closure_bolt_count'): 286,
    ('liquid.html', 'feed_line_diameter_mm'): 286,
    ('liquid.html', 'feed_line_length_m'): 286,
    # V301/T-ÇAPA-D (28 Eki): L-C'nin sıvı pintle dalının beş yer tutuculu
    # alanı — Python Playwright (chromium 1208, headless, WebGL kapalı),
    # enjektör tipi 'pintle' seçilerek, en + tr; iç genişlik = clientWidth −
    # yatay dolgu. 1440x900'de beşi de 286 px (kalibrasyon: aynı formdaki
    # chamber_diameter aynı yöntemle tablodaki 286'yı verdi); 1280x800'de
    # beşi ve chamber_diameter 248 px (tablo 1440 ölçümünü taşır). Ölçüm:
    # docs/scofield/raw/OH/V301/tcapa-d/olcum/pintle_genislik.{py,json}.
    ('liquid.html', 'pintle_diameter'): 286,
    ('liquid.html', 'annular_gap'): 286,
    ('liquid.html', 'pintle_radial_hole_count'): 286,
    ('liquid.html', 'pintle_radial_hole_diameter'): 286,
    ('liquid.html', 'skip_distance'): 286,
    ('liquid.html', 'feed_line_wall_thickness'): 286,
    # 3.1.0 T2 (24 Ara 2026): elektrikli pompa, açık genleştirici ve oda
    # sayısının 17 alanı. Python Playwright (Chrome for Testing), en + tr;
    # alanlar yalnız ilgili çevrim (ve seri türbin düzeni) seçilince görünür,
    # öyle ölçüldü. 1440x900'de hepsi 286 px (aynı yöntemle chamber_diameter
    # tablodaki 286'yı verdi), 1280x800'de 246, 720x900'de 257 px. Ölçüm:
    # docs/scofield/raw/OH/V310/kirmizi-sivi-arayuz/olcum/genislik.{py,json}.
    ('liquid.html', 'chamber_count'): 286,
    ('liquid.html', 'electric_motor_efficiency'): 286,
    ('liquid.html', 'electric_inverter_efficiency'): 286,
    ('liquid.html', 'electric_motor_power_density'): 286,
    ('liquid.html', 'electric_inverter_power_density'): 286,
    ('liquid.html', 'electric_pump_power_density'): 286,
    ('liquid.html', 'battery_specific_energy'): 286,
    ('liquid.html', 'battery_specific_power'): 286,
    ('liquid.html', 'battery_pack_factor'): 286,
    ('liquid.html', 'battery_segment_count'): 286,
    ('liquid.html', 'bleed_turbine_inlet_temp'): 286,
    ('liquid.html', 'bleed_turbine_inlet_pressure'): 286,
    ('liquid.html', 'bleed_turbine_efficiency'): 286,
    ('liquid.html', 'oxidizer_turbine_expansion_ratio'): 286,
    ('liquid.html', 'oxidizer_turbine_efficiency'): 286,
    ('liquid.html', 'oxidizer_pump_discharge_pressure'): 286,
    ('liquid.html', 'fuel_pump_discharge_pressure'): 286,
    ('liquid.html', 'fuel_density'): 286,
    ('liquid.html', 'fuel_viscosity'): 286,
    ('liquid.html', 'gimbal_actuator_arm'): 286,
    ('liquid.html', 'gimbal_bolt_circle'): 286,
    ('liquid.html', 'gimbal_bolt_count'): 286,
    ('liquid.html', 'gimbal_ring_offset'): 286,
    ('liquid.html', 'mixture_ratio'): 286,
    ('liquid.html', 'oxidizer_density'): 286,
    ('liquid.html', 'oxidizer_viscosity'): 286,
    ('liquid.html', 'temp_range_min'): 286,
    ('liquid.html', 'thrust'): 286,
    ('liquid.html', 'traj_burn_time'): 241,
    ('liquid.html', 'valve_closure_time_ms'): 286,
    ('solid.html', 'burn_rate_a'): 286,
    ('solid.html', 'burn_rate_n'): 286,
    ('solid.html', 'case_thickness'): 286,
    ('solid.html', 'closure_bolt_count'): 286,
    ('solid.html', 'parachute_area'): 206,
    ('solid.html', 'parachute_cd'): 206,
    ('solid.html', 'parachute_deploy_delay'): 206,
    ('solid.html', 'propellant_name'): 286,
    ('solid.html', 'two_phase_loss'): 286,
    # V301 ana model (26 Eki, K-B birleşmesi): K-A/K-B'nin yer tutuculu
    # alanları — Python Playwright (chromium 1208, headless, WebGL kapalı),
    # 1440x900, en + tr; finocyl ve wagon alanları tane tipi seçilerek
    # görünür kılınıp ölçüldü (iç genişlik = clientWidth − yatay dolgu; iki
    # dilde aynı). Betik: scratchpad _ana_model/fs/genislik.py.
    ('solid.html', 'chamber_diameter'): 286,
    ('solid.html', 'chamber_volume'): 286,
    ('solid.html', 'erosion_factor'): 286,
    ('solid.html', 'erosive_k'): 286,
    ('solid.html', 'temp_coeff'): 286,
    ('solid.html', 'finned_length_fraction'): 278,
    ('solid.html', 'wagon_hole_count'): 386,
    ('solid.html', 'wagon_hole_diameter'): 386,
    ('solid.html', 'wagon_pitch_diameter'): 386,
    # V306 (6 Kas, ana model): V306/TANE C1-K5 (yıldız/yarık alanları, 'auto
    # (solver default)') ve C1-K1 (boğaz/çıkış/genleşme, 'after Calculate')
    # yeni yer tutucuları — Python Playwright (chromium 1208 headless, WebGL
    # kapalı), 1440x900, en + tr; fin_* 'finocyl', slot_* 'slotted' seçilerek;
    # iç genişlik = clientWidth − yatay dolgu. Kalibrasyon: chamber_diameter
    # aynı yöntemle tablodaki 286'yı verdi; 1280x800'de 241/336/248. Ölçüm:
    # docs/scofield/raw/OH/V306/ana-model/olcum/kati_yer_tutucu_genislik.{py,json}.
    ('solid.html', 'fin_width'): 278,
    ('solid.html', 'fin_length'): 278,
    ('solid.html', 'slot_width'): 386,
    ('solid.html', 'slot_depth'): 386,
    ('solid.html', 'throat_diameter'): 286,
    ('solid.html', 'exit_diameter'): 286,
    ('solid.html', 'expansion_ratio'): 286,
    # V307/KIRMIZI-A (16 Kas): 3.0.7 kulvarlarının yeni yer tutuculu alanları —
    # Python Playwright (chromium 1208, headless, WebGL kapalı), 1440x900, en +
    # tr (iki dilde aynı); iç genişlik = clientWidth − yatay dolgu; alan
    # sayfanın kendi denetimiyle görünür kılındı (sıvı: tasarım ortamı
    # seçicisi 'altitude' / 'pressure'). Kalibrasyon: aynı formdaki
    # chamber_diameter aynı yöntemle tablodaki 286'yı verdi. 1280x800'de sıvı
    # ikisi 248, Fırlatma Sahası alanları 106/238 (değişmez). Fırlatma Sahası
    # girdileri 13 px yazı tipiyle çiziliyor (7,8 px/karakter); tablonun 8,4
    # px/karakter bütçesi orada daha temkinli kalır. Ölçüm:
    # docs/scofield/raw/OH/V307/kirmizi-a/olc_alan_genisligi.py + alan_genisligi.json.
    # SIVI-ORTAM (2e5bb68fd): tasarım irtifası / tasarım ortam basıncı.
    # V307/DİL-EKRAN (kalem 7, KIRMIZI-A AÇIK): bu iki alan 1280x800'de 248 px
    # (alan_genisligi.json); bağlayıcı olan dar genişlik bekçiye yazıldı. Eski
    # EN yer tutucular 31/30 karakterle (260,4/252 px) burada kırpılıyordu.
    ('liquid.html', 'design_ambient_altitude_m'): 248,
    ('liquid.html', 'design_ambient_pressure_bar'): 248,
    # FS-UÇUŞ-2 (0ed65709a): kanat geometrisi kuralı ('rule' / 'kural') ve
    # paraşütlü iniş ('—'; motor sayfalarının yörünge panelindeki aynı üç
    # paraşüt girdisi).
    ('launch_site.html', 'ls-a-finspan'): 106,
    ('launch_site.html', 'ls-a-finroot'): 106,
    ('launch_site.html', 'ls-a-fintip'): 106,
    ('launch_site.html', 'ls-a-finsweep'): 238,
    ('launch_site.html', 'ls-a-chutearea'): 106,
    ('launch_site.html', 'ls-a-chutecd'): 106,
    ('launch_site.html', 'ls-a-chutedelay'): 238,
    # V310/E10 (23 Ara): 3.1.0'ın beş isteğe bağlı hibrit girdisi (tank tam
    # dolma sıcaklığı; kapak cıvatası, besleme hattı cidarı, vana kapanma
    # süresi, ateşleme penceresi). Python Playwright, 1440x900 ve 1280x800, en +
    # tr: 305 / 367 px, dil fark etmiyor; dar olanı yazıldı. Aynı koşuda komşu
    # iki alan (``feed_line_length_m``, ``feed_line_inner_diameter_mm``) da 305
    # veriyor, tablodaki 312 eski form düzeninindir. Ölçüm:
    # docs/scofield/raw/OH/V310/kirmizi-ekran-belge/betik/olc_d33.py +
    # alan_genisligi.json.
    ('advanced.html', 'max_tank_temperature_k'): 305,
    ('advanced.html', 'closure_bolt_count'): 305,
    ('advanced.html', 'feed_line_wall_thickness_mm'): 305,
    ('advanced.html', 'valve_closure_time_ms'): 305,
    ('advanced.html', 'ignition_window_s'): 305,
}

#: Çeviri anahtarı ARANMAYAN yer tutucular ve GEREKÇESİ.
#: Muafiyet bir kaçış kapısı değildir: aşağıdaki iki desen dil taşımaz,
#: dolayısıyla çevrilecek bir şey yoktur. ``test_muafiyet_gercekten_dilsiz``
#: bu listeyi kuralın kendisine karşı ölçer; prosa bir metin muafiyet
#: kapsamına giremez.
#:
#: 1. SALT SAYI ÖRNEĞİ — ``'1'``, ``'0.78'``, ``'293.15'``. Alanın beklediği
#:    büyüklüğün örnek değeri; rakam her iki dilde de aynıdır. (Ondalık
#:    ayracı ayrı bir kalemdir ve ``i18n.js::ondalikAyraci`` tek kaynağına
#:    bağlıdır; yer tutucudaki örnek sayı kullanıcıya okunan bir SONUÇ
#:    değildir.)
#: 2. UZUN TİRE — ``'—'``. "Değer yok / boş bırakılabilir" anlamındaki
#:    tipografik im; sözcük içermez, çevrilecek dili yoktur.
SAYI_ORNEGI = re.compile(r'^\d+(?:[.,]\d+)?$')
UZUN_TIRE = '—'


def _muaf_mi(metin):
    return bool(SAYI_ORNEGI.match(metin)) or metin == UZUN_TIRE


# ---------------------------------------------------------------------------
# Şablon ayrıştırma
# ---------------------------------------------------------------------------
ETIKET = re.compile(r'<(?:input|textarea|select)\b[^>]*>', re.S | re.I)
#: ``data-i18n-placeholder`` ile karışmasın diye önünde boşluk şartı var.
YER_TUTUCU = re.compile(r'(?:^|\s)placeholder\s*=\s*"([^"]*)"')
ANAHTAR = re.compile(r'(?:^|\s)data-i18n-placeholder\s*=\s*"([^"]*)"')
KIMLIK = re.compile(r'(?:^|\s)id\s*=\s*"([^"]*)"')
SOZLUK_IMI = re.compile(r'<script\s+src="/static/js/(i18n[^"]*\.js)"')


def _sablon_yer_tutuculari():
    """Her şablondaki yer tutucuları (dosya, satır, kimlik, anahtar, metin)."""
    kayitlar = []
    for yol in sorted(SABLONLAR.glob('*.html')):
        govde = yol.read_text(encoding='utf-8')
        for m in ETIKET.finditer(govde):
            etiket = m.group(0)
            yt = YER_TUTUCU.search(etiket)
            if not yt:
                continue
            anahtar = ANAHTAR.search(etiket)
            kimlik = KIMLIK.search(etiket)
            kayitlar.append({
                'dosya': yol.name,
                'satir': govde[:m.start()].count('\n') + 1,
                'kimlik': kimlik.group(1) if kimlik else '',
                'anahtar': anahtar.group(1) if anahtar else None,
                'metin': yt.group(1),
            })
    return kayitlar


KAYITLAR = _sablon_yer_tutuculari()
#: Süpürmenin ölçtüğü sayı. Şablona yeni yer tutucu girerse bu bekçi onu
#: kendiliğinden kapsar (liste elle tutulmaz), ama ölçüm tablosuna
#: yazılmadıkça ``test_alan_genisligi_olculmus`` kırmızı verir.
assert KAYITLAR, 'şablonlarda hiç yer tutucu bulunamadı — ayrıştırıcı bozuk'


def _kimlik(kayit):
    return '%s:%d:%s' % (kayit['dosya'], kayit['satir'],
                         kayit['kimlik'] or '(kimliksiz)')


CEVRILECEKLER = [k for k in KAYITLAR if not _muaf_mi(k['metin'])]
MUAFLAR = [k for k in KAYITLAR if _muaf_mi(k['metin'])]


# ---------------------------------------------------------------------------
# Sözlük ayrıştırma
# ---------------------------------------------------------------------------
def _sayfanin_sozlukleri(dosya):
    """Şablonun KENDİ yüklediği i18n dosyaları (elle tutulan eşleme yok)."""
    govde = (SABLONLAR / dosya).read_text(encoding='utf-8')
    return [JS_DIZINI / ad for ad in SOZLUK_IMI.findall(govde)]


def _sozluk_degerleri(anahtar, dosyalar):
    """Anahtarın sözlüklerdeki değerleri; sıra EN, TR (dosyadaki sıra)."""
    desen = re.compile(r"'%s':\s*'((?:[^'\\]|\\.)*)'" % re.escape(anahtar))
    degerler = []
    for yol in dosyalar:
        if not yol.exists():
            continue
        for m in desen.finditer(yol.read_text(encoding='utf-8')):
            degerler.append(m.group(1).replace("\\'", "'").replace('\\\\', '\\'))
    return degerler


# ---------------------------------------------------------------------------
# Kurallar
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('kayit', CEVRILECEKLER, ids=_kimlik)
def test_yer_tutucu_ceviri_anahtarina_bagli(kayit):
    """Dil taşıyan her yer tutucu ``data-i18n-placeholder`` taşımalı."""
    assert kayit['anahtar'], (
        '%s: yer tutucu %r çeviri anahtarına BAĞLI DEĞİL — Türkçe arayüzde '
        'İngilizce durur (I18N.apply yalnız data-i18n-placeholder taşıyan '
        'düğümü çevirir, i18n.js:515).' % (_kimlik(kayit), kayit['metin']))


@pytest.mark.parametrize('kayit', CEVRILECEKLER, ids=_kimlik)
def test_anahtar_sayfanin_sozlugunde_iki_dilde_var(kayit):
    """Anahtar, sayfanın yüklediği sözlükte EN+TR olarak bulunmalı."""
    if not kayit['anahtar']:
        pytest.skip('anahtar yok — kardeş bekçi kırmızı verir')
    degerler = _sozluk_degerleri(kayit['anahtar'],
                                 _sayfanin_sozlukleri(kayit['dosya']))
    assert len(degerler) == 2, (
        '%s: %s anahtarı sayfanın sözlüklerinde %d kez geçti (EN+TR için tam '
        '2 beklenir). Eksikse kullanıcı öbür dilin metnini okur.'
        % (_kimlik(kayit), kayit['anahtar'], len(degerler)))


@pytest.mark.parametrize('kayit', CEVRILECEKLER, ids=_kimlik)
def test_sablon_yedegi_EN_sozlukle_ayni(kayit):
    """Şablondaki yedek metin ile EN sözlük girdisi AYRIŞAMAZ.

    Ekrana sözlük çizilir (``I18N.apply``); şablon metni yalnız betik
    çalışmazsa görünür. İkisi ayrışırsa iki ayrı gerçek doğar: birini
    düzeltmek kullanıcıya ulaşmayabilir (bkz. ``test_d33_3_sablon_sozluk``).
    """
    if not kayit['anahtar']:
        pytest.skip('anahtar yok — kardeş bekçi kırmızı verir')
    degerler = _sozluk_degerleri(kayit['anahtar'],
                                 _sayfanin_sozlukleri(kayit['dosya']))
    if len(degerler) != 2:
        pytest.skip('sözlük borcu ayrı bekçinin işi')
    assert degerler[0] == kayit['metin'], (
        '%s: şablon yedeği %r, EN sözlük girdisi %r — AYRIŞIK.'
        % (_kimlik(kayit), kayit['metin'], degerler[0]))


@pytest.mark.parametrize('kayit', KAYITLAR, ids=_kimlik)
def test_alan_genisligi_olculmus(kayit):
    """Fail-closed: ölçülmemiş alan "sığıyor" sayılmaz."""
    anahtar = (kayit['dosya'], kayit['kimlik'])
    assert anahtar in ALAN_GENISLIGI, (
        '%s alanının iç genişliği ÖLÇÜLMEMİŞ. Yeni yer tutucu eklendiyse '
        'tarayıcıda ölçülüp ALAN_GENISLIGI tablosuna yazılmalı: metnin '
        'sığıp sığmadığı tahmin edilemez.' % (_kimlik(kayit),))


@pytest.mark.parametrize('kayit', KAYITLAR, ids=_kimlik)
def test_metin_alana_sigiyor(kayit):
    """EN ve TR metinlerin ikisi de ölçülen alana sığmalı."""
    anahtar_alan = (kayit['dosya'], kayit['kimlik'])
    if anahtar_alan not in ALAN_GENISLIGI:
        pytest.skip('ölçüm borcu ayrı bekçinin işi')
    genislik = ALAN_GENISLIGI[anahtar_alan]
    butce = int(genislik // PIKSEL_KARAKTER)
    if kayit['anahtar']:
        degerler = _sozluk_degerleri(kayit['anahtar'],
                                     _sayfanin_sozlukleri(kayit['dosya']))
        metinler = degerler or [kayit['metin']]
    else:
        metinler = [kayit['metin']]
    for metin in metinler:
        assert len(metin) <= butce, (
            '%s: %r yer tutucusu %d karakter; alan %d piksel, yani en çok %d '
            'karakter alıyor. Ekranda sözcük ortasından kırpılır — metin '
            'kısaltılmalı ve düşen beyan alanın İPUCU metnine taşınmalıdır '
            '(emsal: 954177c6).'
            % (_kimlik(kayit), metin, len(metin), genislik, butce))


# ---------------------------------------------------------------------------
# Betiğin çalışma anında koyduğu yer tutucu (şablon özniteliği yok)
# ---------------------------------------------------------------------------
#: ``traj_burn_time`` alanı kilitlidir; yer tutucusunu ``liquid.html``in
#: kendi betiği ``DOMContentLoaded``da koyar (ÖH D17 / P12bB1-07). Şablon
#: taraması bunu GÖREMEZ, o yüzden ayrıca kurala bağlanır.
BETIK_YER_TUTUCULARI = [
    ('liquid.html', 'traj_burn_time', 'liq.ui.burn_time_placeholder_derived'),
]


@pytest.mark.parametrize('dosya,kimlik,anahtar', BETIK_YER_TUTUCULARI)
def test_betikle_konan_yer_tutucu_sigiyor(dosya, kimlik, anahtar):
    degerler = _sozluk_degerleri(anahtar, _sayfanin_sozlukleri(dosya))
    assert len(degerler) == 2, (
        '%s anahtarı EN+TR olarak bulunamadı (%d)' % (anahtar, len(degerler)))
    genislik = ALAN_GENISLIGI[(dosya, kimlik)]
    butce = int(genislik // PIKSEL_KARAKTER)
    for metin in degerler:
        assert len(metin) <= butce, (
            '%s#%s: %r %d karakter, alan %d piksel (en çok %d karakter).'
            % (dosya, kimlik, metin, len(metin), genislik, butce))
    govde = (SABLONLAR / dosya).read_text(encoding='utf-8')
    assert govde.count("'%s'" % degerler[0]) >= 1, (
        '%s içindeki betik yedeği EN sözlük girdisi %r ile aynı değil'
        % (dosya, degerler[0]))


# ---------------------------------------------------------------------------
# Muafiyet listesinin kendisi ölçülür
# ---------------------------------------------------------------------------
@pytest.mark.parametrize('kayit', MUAFLAR, ids=_kimlik)
def test_muafiyet_gercekten_dilsiz(kayit):
    """Muafiyet kaçış kapısı olmasın: muaf metin harf taşıyamaz."""
    metin = kayit['metin']
    assert not re.search(r'[^\W\d_]', metin, re.UNICODE), (
        '%s: %r muafiyet kapsamında görünüyor ama HARF taşıyor. Muafiyet '
        'yalnız salt sayı örnekleri ve uzun tire içindir; dil taşıyan metin '
        'çeviri anahtarına bağlanmalıdır.' % (_kimlik(kayit), metin))


#: Sıvı formunun iki yeni çevrimine ve çok odaya özgü sayısal alanlar.
#: İkisi elektrikli pompada zorunludur: kutuları tire değil "zorunlu" yazar (Y9).
ZORUNLU_VERIMLER = ('electric_motor_efficiency', 'electric_inverter_efficiency')
SIVI_CEVRIM_ALANLARI = (
    'chamber_count', *ZORUNLU_VERIMLER, 'electric_motor_power_density',
    'electric_inverter_power_density', 'electric_pump_power_density',
    'battery_specific_energy', 'battery_specific_power',
    'battery_pack_factor', 'battery_segment_count',
    'bleed_turbine_inlet_temp', 'bleed_turbine_inlet_pressure',
    'bleed_turbine_efficiency', 'oxidizer_turbine_expansion_ratio',
    'oxidizer_turbine_efficiency', 'oxidizer_pump_discharge_pressure',
    'fuel_pump_discharge_pressure')


@pytest.mark.parametrize('kimlik', SIVI_CEVRIM_ALANLARI)
def test_sivi_cevrim_alaninin_ipucu_bos_halini_soyler(kimlik):
    """Uzun tireli alan: boş kalınca ne olur ya da zorunlu mu, iki dilde."""
    tireli = any(k['kimlik'] == kimlik and k['dosya'] == 'liquid.html'
                 and k['metin'] == UZUN_TIRE for k in MUAFLAR)
    assert tireli is (kimlik not in ZORUNLU_VERIMLER)
    sozluk = (JS_DIZINI / 'i18n_pages.js').read_text(encoding='utf-8')
    metin = re.findall(r"'liq\.ui\.%s_tip':\s*'((?:[^'\\]|\\.)*)'" % kimlik,
                       sozluk)
    assert len(metin) == 2, metin
    en, tr = metin
    assert 'Left blank' in en or 'Required' in en, en
    assert re.search(r'[Bb]oş|[Zz]orunlu|gerekli', tr), tr


def test_muafiyet_kumesi_beklenen_boyutta():
    """Muafiyet sessizce büyümesin: sayı değişirse gerekçesi yazılmalı.

    ÖLÇÜLEN (bu dalga): 60 yer tutucunun 17'si muaf — 14 uzun tire ve 3 salt
    sayı örneği (``1``, ``0.78``, ``293.15``). ÖH D36 sökümünden sonra 56 yer
    tutucu: sökülen dördü (simple 1, uzaytek 3) ÇEVRİLECEK sınıftaydı, muaf
    küme 17'de kaldı (tavan değişmedi).

    v3.0.1 port kulvarı (20 Eki): tavan 17 -> 18. Yeni ``residual_web_thickness``
    alanının yer tutucusu salt sayı örneği ``0``dır (boş alan = 0 mm, beyanlı
    idealizasyon; açıklaması alanın İPUCU metninde). Dil taşımaz, muaf sınıftadır.

    V307/KIRMIZI-A (16 Kas): tavan 18 -> 21. V307/FS-UÇUŞ-2 (0ed65709a, A4)
    Fırlatma Sahası araç formuna paraşütlü inişin üç girdisini ekledi:
    ``ls-a-chutearea``, ``ls-a-chutecd``, ``ls-a-chutedelay``; yer tutucuları
    uzun tire ``—`` ("boş bırakılabilir"). Bunlar motor sayfalarının yörünge
    panelindeki AYNI üç girdidir ve oradaki karşılıkları (solid.html /
    advanced.html ``parachute_area``, ``parachute_cd``,
    ``parachute_deploy_delay``) bu kümede zaten aynı gerekçeyle duruyor. Boş
    bırakılınca ne olduğu her birinin İPUCU metninde (EN+TR, i18n_launch_site.js
    ``site.help.chute*``: alan boşsa paraşüt yok, balistik iniş; Cd ve gecikme
    boşsa 2B çözücünün varsayılanı sonuçta beyanlı). Dil taşımaz (kardeş bekçi
    ``test_muafiyet_gercekten_dilsiz`` üçünü de ölçer). Küme yeniden 18'e
    inmek için bu üç alanın tireyi bırakması gerekir; tablo bunu yakalar.

    V310/E10 (23 Ara): tavan 21 -> 26. 3.1.0 hibrit formuna boş bırakılabilen
    beş girdi ekledi (``max_tank_temperature_k``, ``closure_bolt_count``,
    ``feed_line_wall_thickness_mm``, ``valve_closure_time_ms``,
    ``ignition_window_s``); yer tutucuları aynı uzun tire. Boş bırakılınca ne
    olduğu her birinin İPUCU metninde iki dilde yazar (``adv.tip.*``). Küme
    aşağıda ADLARIYLA da kilitlidir: tavanın altında kalan bir değiş tokuş da
    görünür.

    3.1.0 T2 (24 Ara): tavan 26 -> 43. Sıvı formuna elektrikli pompanın dokuz,
    açık genleştiricinin yedi sayısal girdisi ve oda sayısı eklendi
    (``SIVI_CEVRIM_ALANLARI``); on yedisinin de yer tutucusu uzun tire. Boş
    bırakılınca ne olduğu ya da alanın zorunlu olduğu İPUCU metninde iki
    dilde yazar; aşağıda adıyla sınanır.
    """
    tire = [k for k in MUAFLAR if k['metin'] == UZUN_TIRE]
    sayi = [k for k in MUAFLAR if SAYI_ORNEGI.match(k['metin'])]
    assert len(tire) + len(sayi) == len(MUAFLAR)
    assert len(MUAFLAR) <= 43, (
        'muafiyet kümesi büyümüş (%d > 43): yeni muafiyet eklenmişse '
        'gerekçesi bu dosyaya yazılmalı' % len(MUAFLAR))
    yeni = {'max_tank_temperature_k', 'closure_bolt_count',
            'feed_line_wall_thickness_mm', 'valve_closure_time_ms',
            'ignition_window_s'}
    assert yeni <= {k['kimlik'] for k in tire if k['dosya'] == 'advanced.html'}
    ipucu = (JS_DIZINI / 'i18n_advanced.js').read_text(encoding='utf-8')
    for kimlik in sorted(yeni):
        govde = (SABLONLAR / 'advanced.html').read_text(encoding='utf-8')
        parca = govde[:govde.index('id="%s"' % kimlik)]
        anahtar = re.findall(r'class="tooltip-text" data-i18n="([^"]+)"',
                             parca)[-1]
        metin = re.findall(r"'%s': '((?:[^'\\]|\\.)*)'"
                           % re.escape(anahtar), ipucu)
        assert len(metin) == 2 and 'Leave empty' in metin[0] \
            and 'boş bırak' in metin[1], (
                '%s: ipucu, boş bırakılınca ne olduğunu iki dilde söylemeli'
                % kimlik)
