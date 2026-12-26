"""Örnek .hrma projelerini GERÇEK SAYFADAN üretir (v3.0.5, V301/ÖRNEK).

Neden sayfa (ÖLÇÜLDÜ 27 Eki 2026, V301/KABUL + V301/UÇUŞ raporları): örnekler
eskiden şablon varsayılanlarından kurulan bir aynayla (``calculate_payload`` +
``tests/support/form_defaults.form_yuku``) üretiliyordu. Ayna, sayfanın
Hesapla'da gönderdiği gövdeden üç örneğin üçünde de sapıyordu (katı 16, sıvı 7,
hibrit 28 alan; hibritte ``calculate_trajectory`` ayna False ⟷ sayfa True).
Kullanıcıya görünen sonuçları:

  * proje şeridi bayat Isp gösteriyordu (hibrit 236,0 s ⟷ Hesapla 210,1 s);
  * Fırlatma Sahası örnek DOSYADAN sayfadakinden farklı motor uçuruyordu
    (katı kuru kütle 3,090 ⟷ 3,734 kg, çap 83 ⟷ 89 mm), çünkü dosya sayfanın
    gönderdiği alanların bir kısmını taşımıyordu.

Ayna kaldırıldı; tek kaynak sayfanın kendisidir:

  1. TOHUM — tasarımı tanımlayan alanlar uygulamanın kataloglarından kurulur
     (``build_examples``; sayı uydurulmaz) ve KOPYA proje dizinine
     ``hrma/utils/projects.py::save_project`` ile yazılır.
  2. SAYFA — kendi sunucusu (``HRMA_PROJECTS_DIR`` = kopya dizin) ve gerçek
     tarayıcı (Playwright, headless, 3B kapalı) ile örnek ``?project=<ad>``
     olarak açılır, Hesapla düğmesinin çağırdığı sayfa işlevi koşar ve
     tarayıcının hesap ucuna gönderdiği POST gövdesi kaydedilir.
  3. KAYIT — proje şeridinin KENDİ belgesi (``HRMAProjectBar._buildPayload``)
     şeridin Kaydet isteğiyle (``POST /api/projects/save``, overwrite)
     yazılır. ``inputs.fields`` sayfanın bütün alanlarını, ``results_summary``
     sayfanın kendi özetini (``computed_with_version`` dahil) taşır.
  4. SABİT NOKTA — kaydedilen belge yeniden açılıp Hesapla'ya basılır; gövde
     ve belge bir önceki turla AYNI olana dek (en çok ``TUR_SINIRI`` tur).
     Örnek dosya = sabit noktadaki belge; hasat = o belgenin gövdesi.
  5. DENETİM — aynı gövde test istemcisiyle de koşulur (HTTP 200) ve özetin
     her sayısı yanıttaki karşılığıyla BİT-AYNI olmalıdır
     (``tests/test_example_projects.ozet_referansi``: project_bar.js eşlemesi).
  6. YAZIM — .hrma bayt bayt ``examples/``e kopyalanır, karması dağıtılmış
     sürümler listesine eklenir, gövde ``tests/support/kabul_sayfa_yukleri.py``
     hasadına yazılır. ``tests/test_example_projects.py`` ve
     ``tests/test_v301_kabul.py`` bu gövdeyle koşar (test ve üretici aynı
     yol); hasadın bugünkü sayfayla aynılığını
     ``tests/test_v301_kabul_ui.py::test_u1_hesap_govdesi_hasatla_ayni`` bekler.

Yan etki yok: üretici ``examples/``i proje dizini olarak KULLANMAZ (ürün orada
``.seeded_v1`` / ``.examples_refresh.json`` damgası yazardı). Kopya dizin
``HRMA_ORNEK_CALISMA`` altında (verilmezse sistemin geçici dizininde) açılır.

Kullanım (depo kökünden; Playwright + Chrome for Testing gerekir):
    python3 examples/generate_examples.py            # üç örnek
    python3 examples/generate_examples.py hybrid     # yalnız hibrit
Ortam: ``HRMA_ORNEK_PORT`` (sunucu portu, varsayılan 8821),
``HRMA_ORNEK_CALISMA`` (kopya proje dizini ve sunucu günlüğünün kökü).
"""

import contextlib
import copy
import datetime
import fcntl
import hashlib
import io
import json
import math
import os
import pathlib
import pprint
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent
REPO_ROOT = EXAMPLES_DIR.parent
sys.path.insert(0, str(REPO_ROOT))

from tests.support.form_defaults import (         # noqa: E402
    sayisal_varsayilanlar)
from tests.test_example_projects import (          # noqa: E402
    ENDPOINTS, HEADERS, NAMES, ozet_referansi)

#: KATI örnekte ``.hrma``nın TAŞIMASI ZORUNLU form varsayılanları.
#:
#: ÖH D35 · OH-ON-03 (ÖLÇÜLDÜ 22 Eylül 2026,
#: ``docs/scofield/raw/OH/D35/onemli-kati-cad/a1/10_once.json`` A bölümü):
#: dosyada OLMAYAN alanlar sayfanın ``value=`` varsayılanıyla gidiyor ve
#: yayımlanan sayıyı oynatıyordu (Isp 140,109 ⟷ 125,401 s). v3.0.5'ten beri
#: örnek dosya sayfanın BÜTÜN alanlarını taşır (proje şeridinin belgesi); bu
#: liste tohumda da açıkça bulunur ve ``tests/test_d35_onemli_kati_cad_a1.py``
#: adlarını sınar. DEĞERLER BURADA YAZILMAZ (Doktrin 4): ``solid.html``in kendi
#: ``value=`` öznitelikleri ``tests.support.form_defaults`` ile okunur.
KATI_ORNEGE_TASINAN_FORM_ALANLARI = (
    'combustion_efficiency',   # c* verimi
    'nozzle_efficiency',       # lüle verimi
    'cf_efficiency',           # Cf verimi
    'kinetic_efficiency',      # kinetik verim
    'initial_temp',            # itici başlangıç sıcaklığı [K]
)


from hrma.constants import P_SEA_LEVEL_PA, PA_PER_BAR  # noqa: E402
from hrma.engines.hybrid_rocket_engine import (    # noqa: E402
    HYBRID_CHAMBER_MATERIAL_DEFAULT, TANK_TEMPERATURE_DEFAULT_K)

#: Hibrit örneğin N2O tank sıcaklığı [K]. Özellik ucu, ``oxidizer_temp``
#: alanı ve tank basıncının doyma değeri AYNI sıcaklıktan okunur (tek kaynak).
#: ÖH D37 A2 hibrit · 10. tur (HB9 devir 45): motorun ve ucun TEK varsayılanı
#: ``TANK_TEMPERATURE_DEFAULT_K`` (293,15 K) içe aktarılır.
HIBRIT_TANK_SICAKLIGI_K = TANK_TEMPERATURE_DEFAULT_K

#: Form alanı ``tank_pressure``in adımı 0,1 bar (advanced.html ``step="0.1"``):
#: doyma basıncı bu haneye yuvarlanır.
TANK_BASINCI_ONDALIK = 1

#: V307/AĞIRLIK-MERKEZİ-2 (Berke kararı, 18 Kas) — SIVI ÖRNEK ARACIN FAYDALI
#: YÜKÜ. Örnek araç girdisi: aviyonik + kurtarma + yük, tek noktasal kütle
#: (HRMA seçimi; gerçek bir aracın verisi değil, kaynaklı "tipik" değer
#: değil). Neden: bileşen ağırlık merkezinde yalın araç (motor 63 kg + tanklar +
#: 45 kg yedek itici kıçta) kanat kuralını 4·d açıklıkta sağlayamıyor ve uç
#: ``fin_rule_not_met`` ile reddediyor (yalın araç için doğru davranış).
#: Gerçek araç önden yüklüdür: yük bölmesi Ø0,50 m ogive burnun hemen
#: arkasında, kütle merkezi burun ucundan 0,75 m. ÖLÇÜLDÜ
#: (docs/scofield/raw/OH/V307/agirlik-merkezi-2/sivi_yuk.json, panel isteği):
#: 60 kg → en düşük marj 1,008 kal (eşiğin hemen üstü, hedef 1,5 tutmuyor);
#: 100 kg → 1,512 (açıklık 1,221 m); 120 kg → 1,512 (açıklık 0,970 m, kalkış
#: 563,5 kg, apoje 44,2 km); 150 kg → 1,510 (0,735 m). 120 kg hedefi rahat
#: sağlayan en küçük yuvarlak değerdir. Değer sayfanın 6-DOF aracında ELLE
#: YAZILMIŞ girdi olarak (``inputs.dynamic.flight.sixdof``) taşınır; motor
#: hesabı onu ezmez.
SIVI_ORNEK_FAYDALI_YUK_KG = 120.0
SIVI_ORNEK_FAYDALI_YUK_ISTASYON_M = 0.75

#: 3.1.0 (G1) — ÖRNEK ARAÇLARIN GÖVDESİ VE YÜKÜ. Gövde kütlesi HESAPTIR
#: (:func:`ornek_govde_kutlesi_kg`): motoru saran boru + ogive burun kabuğu +
#: dört kanat, 6061-T6 levha. Tankların kendi cidarı gövde kaplamasıdır
#: (flight_vehicle.AIRFRAME_DERIVATION_BASIS), ayrıca sayılmaz. SEÇİM olanlar
#: buradadır: burun boyu, levha kalınlıkları (gövde/kanat) ve faydalı yük
#: (aviyonik, kurtarma, yük; burnun arkasında tek noktasal kütle; sıvınınkinin
#: gerekçesi yukarıda).
ORNEK_ARAC_SECIMI = {
    'hybrid': {'burun_m': 0.5, 'levha_m': 0.002, 'kanat_levha_m': 0.005,
               'yuk_kg': 5.0, 'istasyon_m': 0.4},
    'solid': {'burun_m': 0.5, 'levha_m': 0.0015, 'kanat_levha_m': 0.004,
              'yuk_kg': 3.0, 'istasyon_m': 0.25},
    'liquid': {'burun_m': 0.5, 'levha_m': 0.002, 'kanat_levha_m': 0.006,
               'yuk_kg': SIVI_ORNEK_FAYDALI_YUK_KG,
               'istasyon_m': SIVI_ORNEK_FAYDALI_YUK_ISTASYON_M},
}
#: 3.1.0 (T8) — motordan gelen ölçüler: çap, motor boyu, kanat (kök, uç,
#: açıklık; m) ve gövde kütlesi. Elle YAZILMAZ: üretici her koşuda
#: :func:`ornek_arac_olc` ile bugünkü motordan hesaplar ve bu dosyaya yazar.
#: ``govde_kg`` hesabın 0,1 kg'a yuvarlanmışıdır; eşitliğini
#: tests/test_v310_arac_kutlesi.py bekler.
ORNEK_ARAC_YOLU = REPO_ROOT / 'tests' / 'support' / 'ornek_arac.json'


def _ornek_arac_oku():
    olcu = json.loads(ORNEK_ARAC_YOLU.read_text(encoding='utf-8'))
    return {t: {**secim, **olcu[t]} for t, secim in ORNEK_ARAC_SECIMI.items()}


ORNEK_ARAC = _ornek_arac_oku()
ORNEK_GOVDE_MALZEMESI = 'aluminum_6061'


def ornek_govde_kutlesi_kg(arac):
    """Örnek aracın gövde kütlesi [kg]: boru + burun kabuğu + dört kanat."""
    from hrma.data.materials_db import get_material
    rho = float(get_material(ORNEK_GOVDE_MALZEMESI)['density'])
    d, t, ln = arac['cap_m'], arac['levha_m'], arac['burun_m']
    boru = math.pi * (d - t) * t * arac['motor_boyu_m']
    # Teğet ogive kabuğun yüzeyi (kesik koni dilimleri).
    r = d / 2.0
    ro = (r * r + ln * ln) / (2.0 * r)
    n, yuzey, onceki = 2000, 0.0, 0.0
    for i in range(1, n + 1):
        y = math.sqrt(max(0.0, ro * ro - (ln - ln * i / n) ** 2)) + r - ro
        yuzey += math.pi * (y + onceki) * math.hypot(ln / n, y - onceki)
        onceki = y
    kok, uc, aciklik = arac['kanat_m']
    kanat = 4 * 0.5 * (kok + uc) * aciklik * arac['kanat_levha_m']
    return rho * (boru + yuzey * t + kanat)


def _sessiz(islev, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return islev(*a, **k)


def ornek_arac_olc(client, motor_type, yanit):
    """Örnek aracın motordan gelen ölçüleri; ``yanit`` motorun hesap yanıtı.

    Çap: motorun en geniş parçasını saran gövde, mm'ye yukarı yuvarlanır.
    Kanat: 6-DOF ucunun kanat kuralı (``fin_geometry_rule='static_margin'``).
    Kanat gövde kütlesine, gövde kütlesi kanada girdiği için ikisi birlikte
    çözülür. Yuvarlama yüzünden iki komşu değer arasında gidip gelirse büyük
    açıklık kalır (statik payı küçülten uç seçilmez).
    """
    from hrma.analysis import flight_vehicle as fv
    from tests.test_v310_arac_kutlesi import _altidof
    r = _sessiz(client.post, '/api/flight-vehicle', headers=HEADERS, json={
        'source': 'results', 'motor_type': motor_type, 'results': yanit})
    if r.status_code != 200:
        raise SystemExit(f'{NAMES[motor_type]}: /api/flight-vehicle '
                         f'{r.status_code}: {r.get_data(as_text=True)[:400]}')
    v = r.get_json()['vehicle']
    a = dict(ORNEK_ARAC[motor_type])
    a['cap_m'] = math.ceil(
        v['airframe_resolved']['body_diameter_m'] * 1000 - 1e-9) / 1000
    a['motor_boyu_m'] = round(v['engine_length_m'], 4)
    yer, neden = fv.mass_layout(
        motor_type, yanit['motor'] if motor_type == 'hybrid' else yanit, v)
    if yer is None:
        raise SystemExit(f'{NAMES[motor_type]}: kütle yerleşimi yok: {neden}')
    gorulen = []
    for _ in range(8):
        butce = fv.vehicle_mass_budget(v, {'airframe_mass_kg': a['govde_kg'],
                                           'payload_mass_kg': a['yuk_kg']})
        istek = _altidof(v, butce['dry_mass_kg'] - a['yuk_kg'],
                         yuk=(a['yuk_kg'], a['istasyon_m']), mass_layout=yer,
                         fin_geometry_rule='static_margin')
        for k in ('fin_root_chord', 'fin_tip_chord', 'fin_span', 'fin_sweep'):
            istek.pop(k)
        s = _sessiz(client.post, '/api/six-dof-analysis', json=istek,
                    headers=HEADERS).get_json()
        if s.get('status') != 'success':
            raise SystemExit(
                f"{NAMES[motor_type]}: örnek araç 6-DOF'ta uçmuyor: "
                f"{s.get('error')}: {str(s.get('message'))[:400]}")
        w = s['fin_geometry']['fields']
        a['kanat_m'] = [round(w['fin_root_chord']['value'], 4),
                        round(w['fin_tip_chord']['value'], 4),
                        round(w['fin_span']['value'], 3)]
        yeni = round(ornek_govde_kutlesi_kg(a), 1)
        durum = (a['kanat_m'][2], yeni)
        if yeni == a['govde_kg']:
            break
        a['govde_kg'] = yeni
        if durum in gorulen:                 # iki komşu değer arasında
            a['kanat_m'][2], a['govde_kg'] = max(gorulen)
            break
        gorulen.append(durum)
    else:
        raise SystemExit(f'{NAMES[motor_type]}: gövde kütlesi ile kanat '
                         f'8 turda kapanmadı: {gorulen}')
    return {k: a[k] for k in ('cap_m', 'motor_boyu_m', 'kanat_m', 'govde_kg')}


def ornek_arac_yenile(client, motor_type, yanit):
    """Ölçüleri yeniler; değiştiyse True. Dosyaya :func:`ornek_arac_yaz` yazar."""
    yeni = ornek_arac_olc(client, motor_type, yanit)
    eski = {k: ORNEK_ARAC[motor_type][k] for k in yeni}
    ORNEK_ARAC[motor_type].update(yeni)
    if yeni == eski:
        return False
    print(f'{NAMES[motor_type]}: örnek araç motorla değişti: ' + ', '.join(
        f'{k} {eski[k]} → {yeni[k]}' for k in yeni if yeni[k] != eski[k]))
    return True


def ornek_arac_yaz(turler):
    """Yalnız ``turler`` güncellenir; ötekiler dosyadaki hâliyle kalır."""
    olcu = json.loads(ORNEK_ARAC_YOLU.read_text(encoding='utf-8'))
    for t in turler:
        olcu[t] = {k: ORNEK_ARAC[t][k] for k in olcu[t]}
    ORNEK_ARAC_YOLU.write_text(json.dumps(olcu, indent=1) + '\n',
                               encoding='utf-8')


def _arac_tohumu(motor_type):
    """Örneğin form alanları ve 6-DOF kurulumu (gövde + yerli faydalı yük)."""
    a = ORNEK_ARAC[motor_type]
    return ({'airframe_mass': a['govde_kg'], 'payload_mass': a['yuk_kg']},
            {'flight': {'format': 1, 'sixdof': {
                'format': 1, 'mass_mode': 'simple',
                'fields': {'sd_payload_m': repr(a['yuk_kg']),
                           'sd_payload_x': repr(a['istasyon_m'])},
                'user_typed': ['sd_payload_m', 'sd_payload_x']}}})


#: Sabit nokta turu üst sınırı. Tur 1 tohumu açar ve sayfanın tam belgesini
#: kaydeder; tur 2 o belgeyi açar ve aynı gövdeyi/belgeyi vermelidir. Sınır
#: aşılırsa sayfa kendi kaydettiği projeyi aynı motor olarak açamıyor demektir
#: (ürün hatası) — örnek YAZILMAZ.
TUR_SINIRI = 3
#: Araç → sayfa → motor → araç çevrimi üst sınırı (motor araca bağlı değildir;
#: ikinci tur yalnız sayfanın gövdesi ilk kestirimden farklıysa gerekir).
ARAC_TURU_SINIRI = 3

#: Örnek üretim sunucusunun varsayılan portu (V301 kulvar tablosu: ÖRNEK 8821).
VARSAYILAN_PORT = 8821

#: Hasat dosyası (KABUL'un gerçek sayfa gövdeleri; tests/test_v301_kabul_ui.py
#: ``_hasat_yaz`` ile aynı biçim).
HASAT_YOLU = REPO_ROOT / 'tests' / 'support' / 'kabul_sayfa_yukleri.py'


def _round_maybe(value, digits):
    return round(float(value), digits)


def n2o_doyma_basinci_bar(sicaklik_k):
    """Kendinden basınçlı N2O tankının basıncı = P_sat(T) [bar].

    ÖH D37 A2 hibrit · 9. tur (7. tur Devir 33): değer uydurulmaz, enjektör
    devresinin KULLANDIĞI doyma tablosundan okunur
    (``hrma.analysis.tank_blowdown.N2OSaturation(use_coolprop=False)``;
    tablo CoolProp 6.8.0 / Lemmon & Span 2006 EOS'tan üretilmiştir). Bağımsız
    kâhin (CoolProp ``PropsSI``) bekçide: ``tests/test_d37_hibrit_f1.py``.
    """
    from hrma.analysis.tank_blowdown import N2OSaturation
    from hrma.constants import PA_PER_BAR
    return float(N2OSaturation(use_coolprop=False).psat(float(sicaklik_k))
                 / PA_PER_BAR)


# ---------------------------------------------------------------------------
# V306/HİBRİT-NOZUL kalem 5 — örnek hibritin regresyon çifti KAYNAKLI
# ---------------------------------------------------------------------------
# ÖLÇÜLDÜ (docs/scofield/raw/OH/V306/hibrit-nozul/olcum/k5_tarama_*.json):
# katalog HTPB/N2O çiftiyle (a 3,68e-5, n 0,555) ve motorun varsayılan
# başlangıç akısıyla (350 kg/m²·s) örnek tek portlu bir boru çiziyordu: tane
# L/D 13,4, kamara L/D 14,2 > 10 — örnek kendi narinlik uyarısını
# (warn.hybrid.grain_slenderness_high) ve katsayı yanlılığı uyarısını
# (warn.hybrid.htpb_coeff_bias: depo DB'sine karşı ~−%40) üretiyordu.
# Eşik kaynaksız ama kaynaklı daha yüksek bir sınır yok; çok portlu tane CAD'de
# çizilmiyor (port_count_not_one), tek portta akı/artık et ile L/D < 10 ancak
# 4,5 mm et ya da %60 artık yakıtla oluyor. Örnek artık regresyon çiftini
# HRMA'nın doğrulama kayıtlarındaki Carmicino 2013 saf HTPB/N2O
# ateşlemelerinden alır (``hyb-carmicino2013-htpb-*``: Scaramuzzino,
# Carmicino, Festa, Viviani, Russo Sorge, 5. EUCASS 2013, Ek Tablo A1/A2;
# makale bir güç yasası katsayısı yayımlamıyor — depodaki kayıt ve araştırma
# notlarında yok): ṙ = a·G_ox^n'in ölçülen (G_ox, ṙ) çiftlerine log-log en
# küçük kareler uyarlaması (16 test, G_ox 73-259 kg/m²·s, medyan mutlak hata
# %8,8; docs/arastirma/fizik/A3-hibrit-regresyon.md kampanya tablosuyla
# aynı). Geçerlilik notu: deneyler GAZ N2O ile, örnek SIVI N2O enjeksiyonlu.
# Katalog çifti DEĞİŞMEDİ (fizik kararı; ürün varsayılanı aynı).
CARMICINO2013_HTPB_DESENI = 'hyb-carmicino2013-htpb-*.json'
#: Başlangıç oksitleyici akısı: uyarlamanın ölçüm bandının üst ucunu aşmayan
#: en büyük 50 kg/m²·s katı (HRMA seçimi; motorun varsayılan tasarım akısı
#: 350 kg/m²·s bandın dışındadır). Yanma boyunca akı düşer, bant içinde kalır.
BASLANGIC_AKISI_ADIMI = 50.0


def carmicino2013_htpb_uyarlamasi():
    """Carmicino 2013 saf HTPB/N2O kayıtlarına ṙ[m/s] = a·G_ox^n uyarlaması.

    Dönüş: ``a_SI``, ``n``, ``G_bandi`` (kg/m²·s), ``medAPE``, ``kayitlar``
    (test kimlikleri), ``oksitleyici_fazi``. Sayı elle yazılmaz: depodaki
    kayıtların ``measured.gox_kgpm2s`` ve ``measured.regression_rate_avg_mmps``
    alanlarından hesaplanır.
    """
    import math
    kok = REPO_ROOT / 'hrma' / 'data' / 'validation_records' / 'hybrid'
    nok = []
    for yol in sorted(kok.glob(CARMICINO2013_HTPB_DESENI)):
        r = json.loads(yol.read_text(encoding='utf-8'))
        m = r.get('measured') or {}
        g, rd = m.get('gox_kgpm2s'), m.get('regression_rate_avg_mmps')
        if g and rd:
            nok.append((r['test_id'], float(g), float(rd) * 1e-3,
                        r['propellants'].get('oxidizer_phase')))
    x = [math.log(g) for _, g, _, _ in nok]
    y = [math.log(rd) for _, _, rd, _ in nok]
    xm, ym = sum(x) / len(x), sum(y) / len(y)
    n = (sum((a - xm) * (b - ym) for a, b in zip(x, y))
         / sum((a - xm) ** 2 for a in x))
    a = math.exp(ym - n * xm)
    hata = sorted(abs(a * g ** n - rd) / rd for _, g, rd, _ in nok)
    k = len(hata)
    return {'a_SI': a, 'n': n,
            'G_bandi': (min(g for _, g, _, _ in nok),
                        max(g for _, g, _, _ in nok)),
            'medAPE': (hata[k // 2] if k % 2
                       else 0.5 * (hata[k // 2 - 1] + hata[k // 2])),
            'kayitlar': [t for t, _, _, _ in nok],
            'oksitleyici_fazi': sorted({f for *_, f in nok})}


def ornek_hibrit_regresyonu():
    """Örneğin tohum alanları: regression_a (4 anlamlı hane: sayfa da üstel
    gösterimde 4 hane tutar), regression_n (3 ondalık), mass_flux_chamber."""
    import math
    u = carmicino2013_htpb_uyarlamasi()
    return {'regression_a': float('%.4g' % u['a_SI']),
            'regression_n': round(u['n'], 3),
            'mass_flux_chamber': BASLANGIC_AKISI_ADIMI * math.floor(
                u['G_bandi'][1] / BASLANGIC_AKISI_ADIMI)}


#: V306/HİBRİT-NOZUL kalem 4 — kayıttan düşen alanlar. Proje şeridi sayfanın
#: BÜTÜN alanlarını kaydeder; hibrit itki/süre kipinde ``total_impulse`` öteki
#: sekmenin (Toplam İmpuls) girdisidir ve şablon varsayılanını (10000 N·s)
#: taşır. Dosyada kalırsa sayfa dışından (API) koşan kullanıcıya itki 3000 N +
#: süre 10 s + impuls 10000 N·s çelişen üçlüsü gider ve motorun I = F·t_b
#: önceliği yanma süresini 3,33 s yapar (ölçüldü, olcum/once.json
#: ``ornek_dosya``). Sayfa bu kipte I = F·t gönderir; dosya alanı gereksizdir.
#: ``param_start`` / ``param_end``: V306/HİBRİT-SAYI kalem 8 (BAYAT DEVİR 4) —
#: dosyada durursa yükleme ``change`` olayıyla "kullanıcı girdisi" sayılır ve
#: NK-57'nin tasarım-merkezli parametrik aralığı devreye girmez; örnek bu iki
#: alanı taşımaz (sayfa aralığı tasarım O/F'sinden kurar).
KAYITTAN_DUSEN_ALANLAR = {'hybrid': ('total_impulse', 'param_start',
                                     'param_end')}

#: Kayıttan düşen ``inputs`` bölümleri — BOŞ.
#: V307/S2-KALINTI (kalem 4, NK3-H + KILAVUZ): burada eskiden
#: ``{'hybrid': ('dynamic',)}`` vardı; gerekçesi "katı/sıvı örnekler de
#: taşımıyor" idi, oysa ÖLÇÜLDÜ (3.0.6 örnekleri, 519ab53ec): sıvı ve katı
#: örnek ``inputs.dynamic.flight`` TAŞIYOR, yalnız hibrit taşımıyordu. Sonuç:
#: hibrit örnek açılınca proje şeridi ve 6-DOF / Zaman Çözümlü panelleri
#: "3.0.6 öncesi bir sürümle kaydedilmiş" diyordu (dosyanın app_version'ı
#: 3.0.6). Bayatlık kaygısı da tutmuyor: ``dynamic.flight`` yalnız ELLE
#: yazılan alanları damgalar (``user_typed`` / ``trajectory_user_typed``
#: boş); damgasız alanları sayfa her motor hesabında yeniden tohumlar
#: (sixdof_panel.js ``projeDurumunuKur``, project_bar.js
#: ``restoreFlightSetup``). Üç örnek aynı belgeyi taşır.
KAYITTAN_DUSEN_BOLUMLER = {}


def kayittan_dusur(motor_type, belge):
    """Sayfanın belgesinden örneğe girmeyen alan/bölümleri çıkarır.

    ``belge`` yerinde değişir; dönen liste düşenlerin adlarıdır
    (``inputs.<bölüm>`` biçiminde bölümler). Tek yer: ``main`` bunu
    çağırır, bekçi (tests/test_v307_s2_kalinti.py) aynı işlevi sınar."""
    girdiler = belge['inputs']
    dusen = [k for k in KAYITTAN_DUSEN_ALANLAR.get(motor_type, ())
             if k in girdiler['fields']]
    for k in dusen:
        girdiler['fields'].pop(k)
    for k in KAYITTAN_DUSEN_BOLUMLER.get(motor_type, ()):
        if k in girdiler:
            girdiler.pop(k)
            dusen.append('inputs.' + k)
    return dusen


# ---------------------------------------------------------------------------
# Açıklamalar (EN + TR) — GİRDİLERDEN üretilir
# ---------------------------------------------------------------------------
# v3.0.5 (Berke 27 Eki): HRMA eğitim aracı değil, ön tasarım ve analiz
# aracıdır → "Örnek tasarım / Example design". Açıklamadaki her sayı örneğin
# kendi girdisinden biçimlenir; elle yazılmış sayı yoktur (eski sıvı metni
# girdiler değiştikten sonra da "70 bar, O/F 2.3" diyebiliyordu). Adlar
# girdinin değerine bağlı haritalardan gelir; haritada olmayan değer KeyError
# ile üretimi durdurur (açıklama sessizce yanlış kalmaz). Bekçi:
# tests/test_example_projects.py::test_aciklama_girdilerden_uretilmis.

#: Girdi değeri -> açıklamadaki ad (TR, EN).
_ACIKLAMA_ADLARI = {
    'oxidizer_type': {'n2o': ('N2O', 'N2O'), 'lox': ('LOX', 'LOX')},
    'fuel_type': {'htpb': ('HTPB', 'HTPB'), 'rp1': ('RP-1', 'RP-1')},
    'grain_type': {'bates': ('BATES', 'BATES')},
    'grain_support': {'cartridge_loaded': ('kartuş yüklü, gövdeye takılan',
                                           'cartridge-loaded, inserted into the case')},
    'engine_cycle': {'gas_generator': ('gaz jeneratörü çevrimi',
                                       'gas-generator cycle')},
    'cooling_type': {'regenerative': ('rejeneratif soğutma',
                                      'regenerative cooling')},
    'chamber_material': {'cucrzr': ('CuCrZr', 'CuCrZr')},
}

#: Ondalık hane: formun adımıyla aynı (O/F ve cidar kalınlığı 0,1 adımlı).
_ACIKLAMA_ONDALIK = {'of_ratio': 1, 'mixture_ratio': 1,
                     'chamber_wall_thickness': 1,
                     'cooling_channel_width': 1}


def _ad(alanlar, alan, dil):
    return _ACIKLAMA_ADLARI[alan][alanlar[alan]][0 if dil == 'tr' else 1]


def _sayi(alanlar, alan, dil, bolen=1.0):
    """Girdinin değeri (gerekirse birim çevrimiyle) TR/EN ondalık ayracıyla."""
    x = float(alanlar[alan]) / bolen
    ond = _ACIKLAMA_ONDALIK.get(alan)
    metin = ('%g' % x) if ond is None else ('%.*f' % (ond, x))
    return metin.replace('.', ',') if dil == 'tr' else metin


def aciklama_kur(motor_type, alanlar):
    """Örneğin açıklaması (TR / EN) — yalnız ``alanlar``dan (dosyanın girdisi)."""
    def s(alan, dil, bolen=1.0):
        return _sayi(alanlar, alan, dil, bolen)

    def a(alan, dil):
        return _ad(alanlar, alan, dil)

    if motor_type == 'hybrid':
        tr = (f"Örnek tasarım: {a('oxidizer_type', 'tr')}/{a('fuel_type', 'tr')} "
              f"hibrit motor, {s('thrust', 'tr', 1000.0)} kN itki, "
              f"{s('burn_time', 'tr')} s yanma, {s('chamber_pressure', 'tr')} bar "
              f"oda basıncı, O/F {s('of_ratio', 'tr')}. Regresyon a = "
              f"{s('regression_a', 'tr')}, n = {s('regression_n', 'tr')}: "
              f"Carmicino ve ark. saf {a('fuel_type', 'tr')}/"
              f"{a('oxidizer_type', 'tr')} ateşlemelerine (HRMA doğrulama "
              "kayıtları) log-log uyarlama; deneylerde "
              f"{a('oxidizer_type', 'tr')} gaz, bu örnekte sıvı enjekte "
              "edilir. Başlangıç "
              f"oksitleyici akısı {s('mass_flux_chamber', 'tr')} kg/m²·s, "
              "uyarlamanın ölçüm aralığının içinde.")
        en = (f"Example design: {a('oxidizer_type', 'en')}/{a('fuel_type', 'en')} "
              f"hybrid motor, {s('thrust', 'en', 1000.0)} kN thrust, "
              f"{s('burn_time', 'en')} s burn, {s('chamber_pressure', 'en')} bar "
              f"chamber pressure, O/F {s('of_ratio', 'en')}. Regression a = "
              f"{s('regression_a', 'en')}, n = {s('regression_n', 'en')}: "
              f"log-log fit to the Carmicino et al. pure "
              f"{a('fuel_type', 'en')}/{a('oxidizer_type', 'en')} firings "
              "(HRMA validation records); the tests injected gaseous "
              f"{a('oxidizer_type', 'en')}, this example injects liquid "
              f"{a('oxidizer_type', 'en')}. Initial oxidizer flux "
              f"{s('mass_flux_chamber', 'en')} kg/m²·s, inside the measured "
              "range of the fit.")
    elif motor_type == 'solid':
        ad = alanlar['propellant_name']
        tr = (f"Örnek tasarım: {ad} katı motor, {s('outer_diameter', 'tr')} mm "
              f"yakıt bloğu, {s('grain_count', 'tr')} {a('grain_type', 'tr')} "
              f"segmenti ({a('grain_support', 'tr')}), "
              f"{s('chamber_pressure', 'tr')} bar tasarım basıncı. "
              "Kasa iç çapını HRMA tane çapından türetir ve sonuçta beyan "
              "eder. Termokimya ve yanma hızı uygulamanın merkezi "
              "kataloglarındandır (propellants_db, burn_rate_db rejim "
              "fitleri).")
        en = (f"Example design: {ad} solid motor, {s('outer_diameter', 'en')} mm "
              f"grain, {s('grain_count', 'en')} {a('grain_type', 'en')} segments "
              f"({a('grain_support', 'en')}), "
              f"{s('chamber_pressure', 'en')} bar design pressure. HRMA derives "
              "the case inner diameter from the grain diameter and declares it "
              "in the results. Thermochemistry and burn rate come from the "
              "application catalogues (propellants_db, burn_rate_db regime "
              "fits).")
    elif motor_type == 'liquid':
        # Metin kabuğu HRMA'nın boyutlandırdığını, malzemesinin varsayılan
        # olduğunu yazar (SAYI/H1); ikisi girilirse yanlış olur.
        if (alanlar.get('closeout_material')
                or alanlar.get('closeout_thickness')):
            raise ValueError('sıvı örnek açıklaması boş bırakılmış dış kabuk '
                             'kalınlığı ve malzemesi bekliyor; açıklamayı '
                             'güncelleyin')
        tr = (f"Örnek tasarım: {a('oxidizer_type', 'tr')}/{a('fuel_type', 'tr')} "
              f"sıvı motor, {s('thrust', 'tr', 1000.0)} kN itki, "
              f"{s('chamber_pressure', 'tr')} bar oda basıncı, O/F "
              f"{s('mixture_ratio', 'tr')}, {a('engine_cycle', 'tr')}, "
              f"{a('cooling_type', 'tr')}; iki katmanlı cidar: "
              f"{s('chamber_wall_thickness', 'tr')} mm "
              f"{a('chamber_material', 'tr')} astar, "
              f"{s('cooling_channel_width', 'tr')} mm genişliğinde kanallar "
              "ve HRMA'nın boyutlandırdığı dış kabuk (varsayılan malzeme). "
              "Yanma süresi "
              f"{s('max_burn_duration', 'tr')} s bir örnek girdisidir (HRMA "
              "seçimi); itici kütlesi, toplam itki ve tanklar bundan "
              "hesaplanır. Yakıtın "
              f"%{s('film_cooling_percent', 'tr')} kadarı cidarı film olarak "
              "korur; cidar kurumsuz hesaplanır ve sınırın altında kalır. O/F "
              "ya da oda basıncı yükseltilirse pay kapanır.")
        en = (f"Example design: {a('oxidizer_type', 'en')}/{a('fuel_type', 'en')} "
              f"liquid engine, {s('thrust', 'en', 1000.0)} kN thrust, "
              f"{s('chamber_pressure', 'en')} bar chamber pressure, O/F "
              f"{s('mixture_ratio', 'en')}, {a('engine_cycle', 'en')}, "
              f"{a('cooling_type', 'en')}; two-layer wall: "
              f"{s('chamber_wall_thickness', 'en')} mm "
              f"{a('chamber_material', 'en')} liner, "
              f"{s('cooling_channel_width', 'en')} mm wide channels and a "
              "closeout shell sized by HRMA (default material). The burn time "
              "of "
              f"{s('max_burn_duration', 'en')} s is an example input (HRMA "
              "choice); propellant mass, total impulse and tanks are computed "
              "from it. "
              f"{s('film_cooling_percent', 'en')}% of the fuel protects the "
              "wall as a film; the wall is solved without any soot layer and "
              "stays below its limit. A higher O/F or chamber pressure uses "
              "up the margin.")
    else:
        raise ValueError(f'bilinmeyen motor türü: {motor_type!r}')
    return tr + ' / ' + en


def sayisal_varsayilanlari_secili(sayfa, adlar):
    """Adı verilen alanların ŞABLON varsayılanları (eksikse hata)."""
    tum = sayisal_varsayilanlar(sayfa)
    eksik = [ad for ad in adlar if ad not in tum]
    assert not eksik, (
        f'{sayfa} sablonunda su alanlarin sayisal varsayilani yok: {eksik}; '
        'alan kaldirildiysa KATI_ORNEGE_TASINAN_FORM_ALANLARI guncellenmeli')
    return {ad: tum[ad] for ad in adlar}


def build_examples(client):
    """Üç örneğin TOHUM belgelerini uygulama kataloglarından kur.

    Tohum yalnız tasarımı tanımlayan alanları taşır; sayfanın geri kalan
    alanları (varsayılanlar, sayfanın itici tablosundan doldurduğu
    yoğunluklar vb.) sayfada açılınca proje şeridinin belgesine girer.
    """
    from hrma.data import burn_rate_db, propellants_db

    # --- Katalog okumaları (sayı uydurmak yasak) ---------------------------
    kndx = propellants_db.get_propellant('kndx')
    # Tasarım basıncı 40 bar: KNDX rejim fitinin yayımlanmış aralığında
    # (2.57-5.93 MPa rejimi); resolve_engine_coeffs motor konvansiyonuna
    # çevirir (r[m/s] = a * P[bar]^n). Sayfadaki preset akışı da aynı ucu
    # kullanır (/api/burn-rate/resolve) ve a'yı 7, n'yi 4 haneye yazar.
    kndx_coeffs = burn_rate_db.resolve_engine_coeffs('kndx', 40.0)
    assert kndx_coeffs['in_range'], 'KNDX fiti 40 bar kapsamalı'

    resp = client.post('/api/oxidizer-properties',
                       json={'oxidizer_type': 'n2o',
                             'temperature': HIBRIT_TANK_SICAKLIGI_K},
                       headers=HEADERS)
    assert resp.status_code == 200, 'N2O özellik ucu yanıt vermedi'
    n2o = resp.get_json()['properties']

    hybrid_fields = {
        # Motor kimliği (motor_description aşağıda GİRDİLERDEN üretilir)
        'motor_name': NAMES['hybrid'],
        # Ortam: tek irtifa (deniz seviyesi). ISA deniz seviyesi basıncı
        # merkezî sabitten (3.0.7 HİBRİT-ORTAM §8-2: yuvarlanmış 1,013 bar
        # tasarımı 'deniz seviyesi dışı' sayıyordu; sayfanın varsayılanı 1,01325).
        'single_pressure': P_SEA_LEVEL_PA / PA_PER_BAR,
        # Tasarım noktası. O/F 6,0 (v3.0.5, NK-5; ana model kararı): O/F 7'de
        # lüle boğazı 3304 K ile grafitin 3300 K izin sınırını aşıyordu
        # (warn.hybrid.nozzle_material_over_temp, KRİTİK).
        'thrust': 3000.0,
        'burn_time': 10.0,
        'of_ratio': 6.0,
        'chamber_pressure': 30.0,
        # Kendinden basınçlı N2O: tank basıncı = P_sat(T_tank) (Devir 33)
        'tank_pressure': _round_maybe(
            n2o_doyma_basinci_bar(HIBRIT_TANK_SICAKLIGI_K),
            TANK_BASINCI_ONDALIK),
        # Geometri / lüle: 0 = otomatik optimum genişleme oranı
        'l_star': 1.0,
        'expansion_ratio': 0,
        'nozzle_type': 'conical',
        'combustion_type': 'infinite',
        'chamber_diameter_input': 0,
        # Yakıt: HTPB (yoğunluk sayfa varsayılanı). Regresyon çifti ve
        # başlangıç akısı V306/HİBRİT-NOZUL kalem 5: Carmicino 2013
        # uyarlaması (``ornek_hibrit_regresyonu``; künye yukarıda).
        'fuel_type': 'htpb',
        'fuel_density': 920,
        **ornek_hibrit_regresyonu(),
        # Oksitleyici (yoğunluk/viskozite: uygulamanın N2O kataloğu @T_tank)
        'oxidizer_type': 'n2o',
        'oxidizer_phase': 'liquid',
        'oxidizer_temp': HIBRIT_TANK_SICAKLIGI_K,
        'oxidizer_density': _round_maybe(n2o['density'], 1),
        'oxidizer_viscosity': float(n2o['viscosity']),
        # Enjektör (sayfa varsayılanları)
        'injector_type': 'showerhead',
        'target_velocity': 30,
        # V306/HİBRİT-NOZUL: delik çapı bandı TOHUMDA YOK — alan boş kalır ve
        # sunucunun tek kaynaklı bandı (hrma.constants.ORIFICE_D_BAND_MM,
        # 0,5-2,5 mm) uygulanır; 27 Eki'de üretilen dosya da boştu. Eski
        # 0,3/2,0 kaynaksızdı (ÖH D37 A2 F-10) ve bugünkü sayfayla dosyaya
        # yazılıp kanon planı (8 × Ø2,44 mm) 'bant dışı' gösterirdi.
        'plate_thickness': 3.0,
        # Kamara malzemesi: formun seçili seçeneği = ucun TEK varsayılanı
        # (10. tur). Örnek alanı AÇIKÇA taşır → yüklenince proje dosyası
        # damgasıyla gider; örnek = form yolu.
        'chamber_material': HYBRID_CHAMBER_MATERIAL_DEFAULT,
        # Tasarım emniyeti katı örnekle aynı (3.1.0 H8). Alan verilmezse
        # malzeme kaydının 4,0'ı geçer ve motor gereğinden ağır olur.
        'safety_factor': 2.5,
    }
    hybrid_desc = aciklama_kur('hybrid', hybrid_fields)
    hybrid_fields['motor_description'] = hybrid_desc

    solid_fields = {
        # Yakıt: merkezi katalog (hrma/data/propellants_db.py 'kndx')
        'propellant_type': 'kndx',
        'propellant_name': kndx['name'],
        'density': float(kndx['density']),
        'flame_temp': float(kndx['flame_temperature']),
        'molecular_weight': float(kndx['molecular_weight']),
        'gamma': float(kndx['gamma']),
        'char_velocity': float(kndx['c_star']),
        # Yanma hızı: merkezi rejim fiti, 40 bar'da çözülmüş (sayfadaki
        # preset akışıyla aynı hane sayısı: a 7, n 4)
        'burn_rate_a': _round_maybe(kndx_coeffs['a'], 7),
        'burn_rate_n': _round_maybe(kndx_coeffs['n'], 4),
        'burn_rate_preset': 'kndx',
        # Grain: 3 x BATES (sayfanın varsayılan tane ailesi), uçlar yanar,
        # dış yüzey inhibitörlü
        'grain_type': 'bates',
        'grain_count': 3,
        'outer_diameter': 75.0,
        'core_diameter': 32.0,
        'grain_length': 360.0,
        'web_thickness': 21.5,
        'grain_gap': 2.0,
        'inhibit_front': False,
        'inhibit_rear': False,
        'inhibit_outer': True,
        # V301/S1-6 (28 Eki): KN-şeker BATES segmentleri kalıpta (astar
        # tüpünde) dökülüp gövdeye takılır — kartuş yüklü (NASA SP-8073 §1).
        # Gövdeye yapıştırılmış varsayımı bu tanede kürleme büzülmesini
        # kısıtlıyor ve gerinimi %2,21'e (SF 0,906) çıkarıyordu.
        'grain_support': 'cartridge_loaded',
        # Oda. V301/K-A (22 Eki): ``chamber_diameter`` DAİMA kasa iç
        # çapıdır; gönderilmez — kasa tane + 2·(astar + yalıtım) türetilir ve
        # ``case_bore``da beyan edilir.
        'chamber_pressure': 40.0,
    }
    solid_fields.update(sayisal_varsayilanlari_secili(
        'solid', KATI_ORNEGE_TASINAN_FORM_ALANLARI))
    solid_desc = aciklama_kur('solid', solid_fields)

    liquid_fields = {
        # Yakıt çifti. Yoğunluklar BİLEREK yok (L-D DEVİR 2): sayfa onları
        # itici tablosundan doldurur (tek kaynak); eski 810/1141 kartın
        # yuvarlak sayılarıydı ve kullanıcı girdisi diye taşınıyordu.
        'fuel_type': 'rp1',
        'oxidizer_type': 'lox',
        # O/F (v3.0.5, V301/L-KABUK §7 geçerli noktası). stoichiometric_of
        # formdan kalktı (L-D DEVİR 2).
        'mixture_ratio': 2.0,
        'of_min': 2.0,
        'of_max': 3.2,
        'combustion_efficiency': 97,
        # Besleme. throat_diameter dışarıda: çözücünün ÇIKTISIDIR
        # (warn.liquid.throat_diameter_is_output). feed_pressure gaz
        # jeneratörü çevriminde formda gizli ve gönderilmez (L-A DEVİR 2);
        # değer L-KABUK geçerli noktasıyla aynı tutulur (Pc ile birlikte).
        'engine_cycle': 'gas_generator',
        'thrust': 25000,
        # 3.1.0 (Z1, 26 Ara 2026): cidar kurumsuz hesaplanır. 50 bar'da film
        # %20 bile cidarı 773 K'nin altında tutmuyordu; 35 bar'da ısı akısı
        # P_c^0,8 ile dörtte bir düşer.
        'chamber_pressure': 35,
        'feed_pressure': 75,
        # Türbin: genişleme oranı 3 (tek kademe bu işi taşır; 4'te taşımıyor),
        # giriş basıncı onunla uyumlu (3 × 13 bar egzoz). Jeneratör gazı
        # 900 K — soğutmasız türbin pratiğinin muhafazakar ucu (Sutton &
        # Biblarz Böl. 10).
        'turbine_expansion_ratio': 3,
        'turbine_inlet_pressure': 39,
        'generator_gas_temp': 900,
        # Enjektör (V301/L-C: 'impinging' → 'unlike_impinging'); düşüm oda
        # basıncının %40'ı: motorun kendi düşük frekanslı salınım hesabı 12
        # bara dek kararsız (büyüme +20 1/s), 14 barda kararlı (−14 1/s).
        'injector_type': 'unlike_impinging',
        'injector_pressure_drop': 14,
        'discharge_coefficient': 0.7,
        # Oda. chamber_diameter BİLEREK yok: hazne çapı daralma oranından
        # türetilir (d_c = d_t·√CR).
        # Daralma 6 (NASA SP-125 Tablo 1-3 bandı 1,3-6): kısa ve geniş oda,
        # soğutulan yüzey ve oda akısı küçülür.
        'contraction_ratio': 6,
        'characteristic_length': 1.2,
        # İki katmanlı cidar: astar CuCrZr 0,7 mm, kanal 0,9 mm (alt sınır
        # 0,889 mm, NASA NAS8-98042 s. 6). Derinliği ve sayıyı HRMA cidar
        # sınırına göre seçer; hedef 735 K, CuCrZr izninin (773 K) %5 altı.
        # Yakıtın %14'ü film: hükümdeki (film veriminin kötü ucu) gaz yüzü
        # 730 K, soğutucu yüzü 692 K (sınır 728 K). Dış kabuk boş: HRMA seçer.
        # Tarama: ajan raporu Z1, 26 Ara 2026.
        'chamber_material': 'cucrzr',
        'chamber_wall_thickness': 0.7,
        'cooling_channel_width': 0.9,
        'max_wall_temp': 735,
        'film_cooling_percent': 14,
        # Lüle / soğutma (5,3: 35 bar'da çıkış basıncı deniz seviyesinde;
        # %40 kısmada da ayrılmaz)
        'cooling_type': 'regenerative',
        'nozzle_expansion_ratio': 5.3,
        'nozzle_type': 'bell_80',
        'safety_factor': 2.5,
        # Yanma süresi: örnek girdisi (HRMA seçimi, açıklamada beyanlı). Yoksa
        # itici kütlesi / toplam itki / tank / .eng yayımlanmaz ve ısıl,
        # güvenlik panelleri adıyla reddeder (fail-closed, SV-04).
        'max_burn_duration': 30,
    }
    liquid_desc = aciklama_kur('liquid', liquid_fields)

    arac = {t: _arac_tohumu(t) for t in ORNEK_ARAC}
    for t, alanlar in (('hybrid', hybrid_fields), ('solid', solid_fields),
                       ('liquid', liquid_fields)):
        alanlar.update(arac[t][0])
    return {
        'hybrid': {
            'description': hybrid_desc,
            'fields': hybrid_fields,
            'dynamic': arac['hybrid'][1],
            'ui_state': {'environment_tab': 'single',
                         'design_tab': 'thrust_time',
                         'analysis_tab': 'single'},
        },
        'solid': {'description': solid_desc, 'fields': solid_fields,
                  'dynamic': arac['solid'][1]},
        'liquid': {'description': liquid_desc, 'fields': liquid_fields,
                   # V307/AĞIRLIK-MERKEZİ-2: 6-DOF aracının faydalı yükü
                   # (sayfanın kendi uçuş kurulumu şeması; elle yazılmış).
                   'dynamic': arac['liquid'][1]},
    }


def _dagitilmis_karmaya_ekle(dosya_adi):
    """Yeni üretilen örneğin sha256'sını dağıtılmış sürümler listesine ekler.

    v3.0.1 (26 Eki): kullanıcı dizinindeki örnek kopyası bu listedeki bir
    sürümle bayt bayt aynıysa (kullanıcı değiştirmemiş) bir sonraki sürüm
    onu güncel örnekle değiştirir (hrma/utils/projects.py
    refresh_seeded_examples). Liste güncellenmezse bu sürümün örneği
    "kullanıcı değiştirmiş" sanılır ve hiç tazelenmez.
    """
    from hrma.utils import projects as store
    yol = EXAMPLES_DIR / store.SHIPPED_EXAMPLE_HASHES_FILENAME
    belge = json.loads(yol.read_text(encoding='utf-8')) if yol.exists() else {}
    karmalar = belge.setdefault('hashes', {})
    h = hashlib.sha256((EXAMPLES_DIR / dosya_adi).read_bytes()).hexdigest()
    liste = karmalar.setdefault(dosya_adi, [])
    if h not in liste:
        liste.append(h)
        liste.sort()
    yol.write_text(json.dumps(belge, ensure_ascii=False, indent=1) + '\n',
                   encoding='utf-8')


# ---------------------------------------------------------------------------
# Sayfa (gerçek tarayıcı)
# ---------------------------------------------------------------------------
def _calisma_dizini():
    """Kopya proje dizini + sunucu günlüğü için BENZERSİZ kök."""
    kok = os.environ.get('HRMA_ORNEK_CALISMA')
    if kok:
        d = pathlib.Path(kok).expanduser() / (
            'uretim-%d-%d' % (os.getpid(), int(time.time())))
        d.mkdir(parents=True)
        return d
    return pathlib.Path(tempfile.mkdtemp(prefix='hrma-ornek-'))


def _hazir_mi(url):
    try:
        with urllib.request.urlopen(url + '/', timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


class _Sunucu:
    """``python -m hrma.run``: proje deposu kopya dizin, örnek kaynağı YOK
    (tohumlama/tazeleme kopya dizine örnek getirmez, damga yazmaz)."""

    def __init__(self, port, projeler, calisma):
        self.url = 'http://127.0.0.1:%d' % port
        if _hazir_mi(self.url):
            raise SystemExit(f'{self.url} zaten dolu — HRMA_ORNEK_PORT ile '
                             'boş bir port verin (başka sunucuya dokunulmaz)')
        env = dict(os.environ, HRMA_PORT=str(port), BROWSER='echo',
                   HRMA_PROJECTS_DIR=str(projeler),
                   HRMA_EXAMPLES_DIR=str(calisma / 'ornek-kaynagi-yok'),
                   PYTHONDONTWRITEBYTECODE='1')
        for k in ('OMP_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS',
                  'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
                  'NUMEXPR_NUM_THREADS'):
            env.setdefault(k, '2')
        env.setdefault('MPLBACKEND', 'Agg')
        self.gunluk = open(calisma / ('sunucu-%d.log' % port), 'w')
        self.proc = subprocess.Popen(
            [sys.executable, '-m', 'hrma.run'], cwd=str(REPO_ROOT), env=env,
            stdout=self.gunluk, stderr=subprocess.STDOUT)
        bitis = time.time() + 90
        while time.time() < bitis and not _hazir_mi(self.url):
            if self.proc.poll() is not None:
                self.kapat()
                raise SystemExit('sunucu açılırken düştü: ' + self.gunluk.name)
            time.sleep(0.5)
        if not _hazir_mi(self.url):
            self.kapat()
            raise SystemExit('sunucu 90 s içinde yanıt vermedi')

    def kapat(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.gunluk.close()


#: Kaydet: proje şeridinin ``apiSave(name, true)`` isteğinin birebiri
#: (hrma/static/js/project_bar.js) — gövde ``buildPayload(name)``.
_JS_KAYDET = """
async (ad) => {
  const r = await fetch('/api/projects/save', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name: ad, payload: HRMAProjectBar._buildPayload(ad),
                          overwrite: true})});
  let govde = null;
  try { govde = await r.json(); } catch (e) { govde = null; }
  return {durum: r.status, govde: govde};
}
"""


def _sayfa_turu(tarayici, url, motor_type, ad):
    """Projeyi sayfada aç → Hesapla → gövde + şeridin belgesi → Kaydet."""
    from tests.test_v301_kabul_ui import KABUL_SAYFA_ISLEVI
    yol, islev = KABUL_SAYFA_ISLEVI[motor_type]
    uc = ENDPOINTS[motor_type]
    sayfa = tarayici.new_page(viewport={'width': 1440, 'height': 900})
    sayfa.set_default_timeout(30000)
    govdeler, durumlar = [], []

    def istek(req):
        if req.method == 'POST' and req.url.replace(url, '') == uc:
            govdeler.append(req.post_data_json)

    def yanit(resp):
        if resp.url.replace(url, '') == uc:
            durumlar.append(resp.status)

    sayfa.on('request', istek)
    sayfa.on('response', yanit)
    try:
        sayfa.goto(url + yol + '?project=' + urllib.parse.quote(ad))
        sayfa.wait_for_load_state('networkidle')
        # Hazırlık kapısı: proje şeridi projeyi YÜKLEDİ (sabit bekleme yok).
        sayfa.wait_for_function(
            'window.HRMAProjectBar && HRMAProjectBar._state && '
            'HRMAProjectBar._state.name === ' + json.dumps(ad))
        sayfa.wait_for_timeout(800)
        # Taze bağlam İngilizce açılır; dil değiştirilmez (KABUL U3: hibrit
        # sayfada dil seçicisi iki girdiyi siliyor — ürün hatası, DEVİR).
        dil = sayfa.evaluate('() => window.I18N ? I18N.lang : null')
        sayfa.evaluate("() => localStorage.removeItem('hrma.flight.lastVehicle')")
        sayfa.evaluate('() => { window.__ornekBitti = false; }')
        sayfa.evaluate('async (f) => { try { await window[f](); } finally '
                       '{ window.__ornekBitti = true; } }', islev)
        sayfa.wait_for_function('() => window.__ornekBitti === true',
                                timeout=180000)
        sayfa.wait_for_function('() => window.currentResults != null',
                                timeout=180000)
        sayfa.wait_for_load_state('networkidle')
        sayfa.wait_for_timeout(1500)
        belge = sayfa.evaluate('(a) => HRMAProjectBar._buildPayload(a)', ad)
        kayit = sayfa.evaluate(_JS_KAYDET, ad)
    finally:
        sayfa.close()
    return {'govdeler': govdeler, 'durumlar': durumlar, 'belge': belge,
            'kayit': kayit, 'dil': dil}


def sayfadan_uret(motor_type, ad, tarayici, url):
    """Sabit noktaya dek tur: dönen (gövde, belge, tur sayısı)."""
    onceki = None
    for tur in range(1, TUR_SINIRI + 1):
        o = _sayfa_turu(tarayici, url, motor_type, ad)
        if o['dil'] != 'en':
            raise SystemExit(f'{ad}: sayfa {o["dil"]!r} dilinde açıldı (en '
                             'bekleniyordu)')
        if len(o['govdeler']) != 1 or o['durumlar'] != [200]:
            raise SystemExit(
                f'{ad}: tur {tur}: Hesapla {len(o["govdeler"])} istek, '
                f'durum {o["durumlar"]} (beklenen 1 istek, [200])')
        if o['kayit']['durum'] != 200:
            raise SystemExit(f'{ad}: tur {tur}: Kaydet {o["kayit"]}')
        if not (o['belge'] or {}).get('results_summary'):
            raise SystemExit(f'{ad}: tur {tur}: şeridin belgesinde '
                             'results_summary yok')
        govde = o['govdeler'][0]
        if onceki is not None and govde == onceki[0] and o['belge'] == onceki[1]:
            return govde, o['belge'], tur
        onceki = (govde, o['belge'])
    raise SystemExit(f'{ad}: {TUR_SINIRI} turda sabit noktaya ulaşılamadı — '
                     'sayfa kendi kaydettiği projeyi aynı gövdeyle açmıyor')


def _motor(client, motor_type, govde):
    resp = _sessiz(client.post, ENDPOINTS[motor_type], json=govde,
                   headers=HEADERS)
    if resp.status_code != 200:
        raise SystemExit(f'{NAMES[motor_type]}: {ENDPOINTS[motor_type]} '
                         f'{resp.status_code} — '
                         + resp.get_data(as_text=True)[:400])
    return resp.get_json()


def _ozeti_denetle(client, motor_type, ad, govde, ozet):
    """Gövde test istemcisinde 200 + özetin her sayısı yanıtla BİT-AYNI."""
    import hrma
    yanit = _motor(client, motor_type, govde)
    referans = ozet_referansi(motor_type, yanit)
    farklar = [f'{k}: özet {ozet.get(k)!r} ⟷ yanıt {v!r}'
               for k, v in referans.items()
               if v is not None and ozet.get(k) != v]
    eksik = [k for k, v in referans.items() if v is not None and k not in ozet]
    if farklar or eksik:
        raise SystemExit(f'{ad}: şeridin özeti yanıttan farklı: {farklar}; '
                         f'eksik: {eksik}')
    if ozet.get('computed_with_version') != hrma.__version__:
        raise SystemExit(f'{ad}: özet sürümü {ozet.get("computed_with_version")!r}'
                         f' ⟷ ürün {hrma.__version__}')
    return yanit


@contextlib.contextmanager
def _yazim_kilidi():
    """Üç motor ayrı süreçte aynı anda üretilebilir (tools/kapanis.sh); ortak
    dosyalar (karma listesi, hasat, araç ölçüleri) sırayla yazılır."""
    yol = pathlib.Path(tempfile.gettempdir()) / (
        'hrma-ornek-%s.kilit' % hashlib.sha256(
            str(REPO_ROOT).encode()).hexdigest()[:12])
    with open(yol, 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _hasat_yaz(govdeler):
    """Gövdeleri KABUL hasadına yaz (tests/test_v301_kabul_ui._hasat_yaz biçimi)."""
    eski = HASAT_YOLU.read_text(encoding='utf-8')
    # Dosyadan okunur (içe aktarılmış modül değil): öteki motorun süreci
    # bu arada yazmış olabilir.
    ad = {}
    exec(compile(eski, str(HASAT_YOLU), 'exec'), ad)
    yukler = ad['SAYFA_YUKLERI']
    yukler.update(govdeler)
    bas = eski[:eski.index('SAYFA_YUKLERI = ')]
    bas = re.sub(r'Hasat tarihi: \S+',
                 'Hasat tarihi: ' + datetime.date.today().isoformat(), bas)
    HASAT_YOLU.write_text(bas + 'SAYFA_YUKLERI = ' + pprint.pformat(
        yukler, indent=1, width=100, sort_dicts=True) + '\n', encoding='utf-8')


def main(secilen=None):
    """Örnekleri üret; ``secilen`` verilirse YALNIZ o motor türleri yazılır.

    9. tur (Devir 33): bir örneğin girdisi düzeltildiğinde öbür örnekler
    yeniden kaydedilmez (damga ``created_at`` / ``app_version`` değişmesin,
    md5 aynı kalsın). Tanınmayan tür adı sessizce yutulmaz.
    """
    turler = ('hybrid', 'solid', 'liquid')
    if secilen:
        bilinmeyen = [t for t in secilen if t not in turler]
        if bilinmeyen:
            raise SystemExit(f'bilinmeyen motor türü: {bilinmeyen}; '
                             f'geçerli: {list(turler)}')
        turler = tuple(t for t in turler if t in secilen)

    calisma = _calisma_dizini()
    projeler = calisma / 'projeler'
    projeler.mkdir()
    # Bu süreçteki depo da kopya dizin; örnek kaynağı yok (damga yazılmaz).
    os.environ['HRMA_PROJECTS_DIR'] = str(projeler)
    os.environ['HRMA_EXAMPLES_DIR'] = str(calisma / 'ornek-kaynagi-yok')
    # Mevcut örnekler kopyalanır: save_project overwrite'ta created_at korunur.
    for ad in NAMES.values():
        kaynak = EXAMPLES_DIR / (ad + '.hrma')
        if kaynak.exists():
            shutil.copy2(kaynak, projeler / kaynak.name)
    print('çalışma dizini:', calisma)

    from hrma.app import app
    from hrma.utils import projects as store
    app.config['TESTING'] = True
    client = app.test_client()
    # 0) Örnek araç bugünkü motordan: dosyadaki alanlar + tohum
    from hrma.analysis.flight_vehicle import page_payload
    tohum = build_examples(client)
    for motor_type in turler:
        kopya = projeler / (NAMES[motor_type] + store.FILE_EXT)
        alanlar = (json.loads(kopya.read_text(encoding='utf-8'))['inputs'][
            'fields'] if kopya.exists() else {})
        alanlar.update(tohum[motor_type]['fields'])
        ornek_arac_yenile(client, motor_type, _motor(
            client, motor_type, _sessiz(page_payload, motor_type, alanlar)))

    # 1-5) Tohum → sayfa (sabit noktaya dek) → denetim. Araç, sayfanın kendi
    # gövdesiyle çözülen motordan bir daha ölçülür; değiştiyse bir tur daha.
    from playwright.sync_api import sync_playwright
    from tests.test_v301_kabul_ui import ARGS, KABUL_CHROME_YOLU
    port = int(os.environ.get('HRMA_ORNEK_PORT', VARSAYILAN_PORT))
    sunucu = _Sunucu(port, projeler, calisma)
    sonuclar = {}
    try:
        with sync_playwright() as p:
            tarayici = p.chromium.launch(executable_path=KABUL_CHROME_YOLU,
                                         args=ARGS)
            try:
                for motor_type in turler:
                    for _ in range(ARAC_TURU_SINIRI):
                        _tohum_yaz(store, motor_type, build_examples(client))
                        govde, belge, tur = sayfadan_uret(
                            motor_type, NAMES[motor_type], tarayici, sunucu.url)
                        yanit = _ozeti_denetle(client, motor_type,
                                               NAMES[motor_type], govde,
                                               belge['results_summary'])
                        if not ornek_arac_yenile(client, motor_type, yanit):
                            break
                    else:
                        raise SystemExit(
                            f'{NAMES[motor_type]}: örnek araç '
                            f'{ARAC_TURU_SINIRI} turda motora oturmadı')
                    sonuclar[motor_type] = govde, belge, tur
            finally:
                tarayici.close()
    finally:
        sunucu.kapat()

    # 6) Yazım
    with _yazim_kilidi():
        _yaz(turler, sonuclar, projeler, store)


def _tohum_yaz(store, motor_type, ornekler):
    """Tohum belgesi kopya dizine, uygulamanın kendi deposuyla."""
    spec = ornekler[motor_type]
    inputs = {'fields': spec['fields']}
    for k in ('ui_state', 'dynamic'):
        if spec.get(k):
            inputs[k] = copy.deepcopy(spec[k])
    store.save_project(NAMES[motor_type], {
        'format': 'hrma-project', 'format_version': 1,
        'name': NAMES[motor_type], 'description': spec['description'],
        'motor_type': motor_type, 'inputs': inputs}, overwrite=True)


def _yaz(turler, sonuclar, projeler, store):
    """Sabit noktadaki belgeler ``examples/``e, gövdeler hasada."""
    govdeler = {}
    for motor_type in turler:
        name = NAMES[motor_type]
        govde, belge, tur = sonuclar[motor_type]
        dosya = projeler / (name + store.FILE_EXT)
        diskte = json.loads(dosya.read_text(encoding='utf-8'))
        for anahtar in ('inputs', 'results_summary', 'description',
                        'motor_type', 'name'):
            if diskte.get(anahtar) != belge.get(anahtar):
                raise SystemExit(f'{name}: diskteki {anahtar} şeridin '
                                 'belgesinden farklı')
        dusen = kayittan_dusur(motor_type, diskte)
        # V307/S2-KALINTI (kalem 4): örnek, sayfanın uçuş kurulumunu taşımak
        # ZORUNDA (yoksa açılışta "3.0.6 öncesi" notu çıkar) — fail-closed.
        if not ((diskte['inputs'].get('dynamic') or {}).get('flight')):
            raise SystemExit(f'{name}: belgede inputs.dynamic.flight yok — '
                             'sayfanın uçuş kurulumu (serializeFlightSetup) '
                             'örneğe girmedi')
        _elle_yazilan_denetle(motor_type, diskte)
        if dusen:
            # Ürünün kayıt biçimi (hrma/utils/projects.py save_project).
            dosya.write_text(json.dumps(diskte, ensure_ascii=False, indent=1,
                                        allow_nan=False), encoding='utf-8')
            print(f'  kayıttan düşen alan(lar): {dusen}')
        shutil.copyfile(dosya, EXAMPLES_DIR / dosya.name)
        _dagitilmis_karmaya_ekle(name + store.FILE_EXT)
        govdeler[motor_type] = govde
        print(f"{name}.hrma  yazıldı (app {diskte['app_version']}, "
              f"{len(diskte['inputs']['fields'])} alan, sabit nokta tur {tur})")
        print('  özet:', diskte['results_summary'])
    ornek_arac_yaz(turler)
    _readme_yaz()
    _hasat_yaz(govdeler)
    print('hasat yazıldı:', HASAT_YOLU.relative_to(REPO_ROOT))


def _readme_yaz():
    """``examples/README.md`` tablosu: tasarım girdiden, sonuç özetten.

    Bekçi: tests/test_example_projects.py::test_readme_tablosu_ozetlerle_ayni.
    """
    import hrma
    yol = EXAMPLES_DIR / 'README.md'
    metin = yol.read_text(encoding='utf-8')
    metin, n = re.subn(r'(`results_summary` \(v)[\d.]+( ile)',
                       lambda m: m.group(1) + hrma.__version__ + m.group(2),
                       metin)
    if n != 1:
        raise SystemExit('README tablosunun başlığı bulunamadı')
    for motor_type, ad in NAMES.items():
        belge = json.loads((EXAMPLES_DIR / (ad + '.hrma')).read_text(
            encoding='utf-8'))
        f, o = belge['inputs']['fields'], belge['results_summary']

        def s(alan, bolen=1.0):
            return _sayi(f, alan, 'tr', bolen)

        def z(alan):
            return ('%.3f' % float(o[alan])).replace('.', ',')

        if motor_type == 'hybrid':
            tasarim = (f"N2O/HTPB, {s('thrust', 1000.0)} kN, {s('burn_time')} "
                       f"s, {s('chamber_pressure')} bar, O/F {s('of_ratio')}")
            sonuc = (f"Isp {z('isp_s')} s, toplam impuls "
                     f"{z('total_impulse_Ns')} N·s")
        elif motor_type == 'solid':
            tasarim = (f"KNDX (KNO3/dekstroz 65/35), {s('grain_count')}xBATES, "
                       f"{s('outer_diameter')} mm, {s('chamber_pressure')} bar")
            sonuc = (f"tepe itki {z('peak_thrust_N')} N, yanma "
                     f"{z('burn_time_s')} s, toplam impuls "
                     f"{z('total_impulse_Ns')} N·s, Isp {z('isp_s')} s")
        else:
            kabuk = (f"{s('closeout_thickness')} mm dış kabuk"
                     if f.get('closeout_thickness') else
                     "HRMA'nın boyutlandırdığı dış kabuk")
            tasarim = (f"LOX/RP-1, {s('thrust', 1000.0)} kN, "
                       f"{s('chamber_pressure')} bar, O/F {s('mixture_ratio')}, "
                       f"{_ad(f, 'engine_cycle', 'tr')}, "
                       f"{s('chamber_wall_thickness')} mm "
                       f"{_ad(f, 'chamber_material', 'tr')} astar, {kabuk}, "
                       f"{s('max_burn_duration')} s yanma (örnek girdisi)")
            sonuc = (f"Isp(deniz) {z('isp_s')} s, Isp(vakum) "
                     f"{z('isp_vacuum_s')} s, toplam impuls "
                     f"{z('total_impulse_Ns')} N·s")
        metin, n = re.subn(
            r'(?m)^(\| `%s\.hrma` \| [^|]+ \| )[^|]*( \| )[^|]*( \|)$'
            % re.escape(ad), lambda m: m.group(1) + tasarim + m.group(2)
            + sonuc + m.group(3), metin)
        if n != 1:
            raise SystemExit(f'README tablosunda {ad} satırı yok')
    yol.write_text(metin, encoding='utf-8')


def _elle_yazilan_denetle(motor_type, belge):
    """Tohumun elle yazılmış araç alanları sayfadan aynen dönmeli; form ya da
    6-DOF paneli birini varsayılana çevirirse örnek YAZILMAZ."""
    alanlar, dinamik = _arac_tohumu(motor_type)
    bekle = dinamik['flight']['sixdof']
    panel = belge['inputs']['dynamic']['flight'].get('sixdof') or {}
    fark = [f'{k}: {v!r} → {belge["inputs"]["fields"].get(k)!r}'
            for k, v in alanlar.items() if belge['inputs']['fields'].get(k) != v]
    fark += [f'{k}: {v!r} → {(panel.get("fields") or {}).get(k)!r}'
             for k, v in bekle['fields'].items()
             if (panel.get('fields') or {}).get(k) != v]
    if sorted(panel.get('user_typed') or ()) != sorted(bekle['user_typed']):
        fark.append(f"user_typed: {panel.get('user_typed')}")
    if fark:
        raise SystemExit(f'{NAMES[motor_type]}: elle yazılmış araç alanı '
                         'sayfada değişti: ' + '; '.join(fark))


if __name__ == '__main__':
    main(sys.argv[1:])
