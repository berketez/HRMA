"""Ekran metinlerinin dili (V310/T25): sözlüklerin kaynağından taranır.

Üç kural, iki dil:

* Vurgu için büyük harf yok: büyük harfle yazılan her sözcük ya aşağıdaki
  kısaltma listesindedir (gerekçesiyle) ya da ihlaldir.
* Tek hitap "siz": Türkçe metinde "gir", "seç", "senin" yok. Düğme adları
  ("Hesapla", "Tümünü seç") emir kipinde kalır; onlar cümle değildir.
* Terim tekliği: aynı büyüklüğün ekranda tek adı var.

Ölçütler: docs/scofield/raw/OH/V310/bit-metin-dili/OLCUTLER.md.
"""
import re
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
JS = KOK / 'hrma' / 'static' / 'js'
UI = KOK / 'hrma' / 'static' / 'ui'

ORTAK_SOZLUKLER = [JS / ('i18n_%s.js' % a) for a in ('common', 'pages', 'advanced', 'charts')] + [
    UI / 'js' / 'kati' / 'sivi_sozluk.js']
HEPSI = sorted([*JS.glob('i18n*.js'), *(UI / 'i18n').glob('*.js'), *(UI / 'js').rglob('*sozluk*.js')])
#: Taranan sözlükler. Kalan sözlüklerin metni yamalar/01 ile düzelir; o yama bu satırı HEPSI yapar.
KAPSAM = HEPSI

# --- izin verilen büyük harfli sözcükler (grup: gerekçe) ---------------------
KISALTMALAR = {
    'kurum, standart ve belge adı': (
        'HRMA NASA CEA SP CR TP TM TN TR AIAA ASME ASM BPVC UG UHA PG VIII IV II ISO DIN EN NIST NFPA MIL HDBK '
        'STD DTL MMPDS AGARD JPL JANNAF CPIA NACA NTRS AFRPL AEDC DOT ADR ERG CFR OSHA UFC TDU SDS '
        'IUPAC CIAAW BIPM IEC ISA USSA HQ UN ESO NG AK KME ITER LE GRI TUM NHNE GIBS WELD GSFC VIIRS '
        'AMS ASTM ATJ IG AWS CUBIT NISTIR JANAF ATI VI CC BY ELA LP LC SLC EUROCAE US ABD NPP ATEX HAZMAT EOD HMK HPDP CMA '
        'DESR TB BM'),
    'teknik kısaltma': (
        'CAD FEA CFD CNC TIG GCI SPR BATES MEOP MAWP MDP NPSH TMR UTS YS SF CG KM CP SMD LFI UQ API RMS '
        'RMSE NRMSE APE CFL AR CF CD MR PR DOF RASP RSE ORK TWR TVC GNC ASL MSL SRB SPI SI DEM EOS '
        'REFPROP HPFTP HPOTP FFSC TCA NBP DBTT RT FD QD TNT IDLH TWA PPE SCBA KKD EHS İSG MTBF MRR NPV AFFF '
        'NC UCS OD AI JIT BC FKM NK MN DN CH SS PLY XYZ AT RD RS OK LOG HD CV '
        'FEM SCL EKK ZZ KR MS NPS BRDB ENG DB OOM SIGKILL CDF SRD ID JPP HEOS CDA'),
    'madde adı': (
        'LOX LH RP HTPB PBAN APCP AP AN HMX MMH UDMH NTO KNDX KNSB KNSU KNER KN PMMA PE ABS PLA EPDM '
        'AISI OFHC TZM INCONEL MX CO OH'),
    'dosya biçimi, birim, işletim sistemi adı': (
        'STEP STL DXF PDF CSV JSON PNG ZIP URL HTTP SHA ASCII UTF README ANSYS CATIA MW MJ MB KB UTC USD RPM '
        'CON PRN AUX NUL UW BF BL'),
}
IZIN = {s for g in KISALTMALAR.values() for s in g.split()}

BUYUK = 'A-ZÇĞİÖŞÜ'
HARF = 'A-Za-zÇĞİÖŞÜçğıöşü'
ATLA = re.compile(r'\{[^}]*\}|<code>.*?</code>|<[^>]*>|&#?\w+;|https?://\S+|\S+\.(?:py|js|md|json|html|pdf|eng)\b')
SOZCUK = re.compile(r"(?<![%s0-9_.])([%s]{2,})(?![%s0-9_])" % (HARF, BUYUK, HARF))

# --- "sen" kipi ----------------------------------------------------------------
EMIR = ('gir seç aç bak dene yaz kullan bırak ekle çalıştır oku düşür artır azalt büyüt küçült değiştir belirt '
        'yükle kaydet tıkla doğrula incele denetle düzelt kapat indir başlat tekrarla yenile hesapla ayarla '
        'güncelle gönder karşılaştır düzenle kaldır sürükle döndür yakınlaş uzaklaş uçur işaretle temizle sıfırla '
        'genişlet daralt bekle durdur izle yerleştir kullanma girme seçme yazma bırakma değiştirme açma').split()
SEN_EKI = re.compile(r"(?<![%s])(sen|senin|sana|seni|sende|senden|istersen|[%s]+[ıiuü]yorsun|[%s]+(?:bilir|ecek|acak)s[ıi]n|"
                     r"kendi [%s]+(?:ın|in|un|ün) (?:yoksa|varsa))(?![%s])" % ((HARF,) * 5), re.I)
CUMLE_EMRI = re.compile(r"(?<![%s'’.\-])(%s)(?=[.;!]|$)" % (HARF, '|'.join(EMIR)), re.I)
#: Cümle değil, düğme ya da kısa işlem adı: emir kipinde kalır.
DUGME_EN_COK_SOZCUK = 6
#: Noktalı ya da uzun olduğu hâlde emir sayılmayan metinler (anahtar: gerekçe).
EMIR_ISTISNA = {
    'panel.correlation.refreshTip': 'düğme ipucu: düğmenin yaptığı iş',
    'panel.comparative.title': 'bölüm başlığı, iki düğmenin adı',
    'ui.az.g3.kayitAc': 'kayıtlı koşu düğmesi',
}

# --- terim tekliği ---------------------------------------------------------------
TERIM = {
    'tr': {
        r'\bkamara': 'oda', r'\blüle': 'nozul', r'\bhazne': 'oda', r'\bpropelan': 'itici',
        r'özgül (?:impuls|darbe)': 'özgül itki', r'toplam itki(?!si)': 'toplam impuls',
        r'(?:güvenlik|emniyet) faktör': 'emniyet katsayısı', r'güvenlik katsayı': 'emniyet katsayısı',
        r'(?<![\w-])(?:asgari|tasarım|çember) EK\b': 'emniyet katsayısı', r'yanma zamanı': 'yanma süresi',
        r'püskürtücü': 'enjektör', r'başparmak': 'kaba kural', r'genleşme oranı': 'genişleme oranı',
        r'kalıntı et\b': 'artık et',
    },
    'en': {r'factor of safety': 'safety factor', r'\bcolor\b': 'colour'},
}


# --- sözlük okuyucu ----------------------------------------------------------------
def _belirtec(s):
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif s.startswith('//', i):
            j = s.find('\n', i)
            i = n if j < 0 else j
        elif s.startswith('/*', i):
            j = s.find('*/', i)
            i = n if j < 0 else j + 2
        elif c in '\'"`':
            j = i + 1
            while j < n and s[j] != c:
                j += 2 if s[j] == '\\' else 1
            yield 'str', re.sub(r'\\u([0-9a-fA-F]{4})|\\(.)', lambda m: chr(int(m.group(1), 16))
                                if m.group(1) else {'n': ' '}.get(m.group(2), m.group(2)), s[i + 1:j])
            i = j + 1
        else:
            m = re.match(r'[A-Za-z_$][\w$]*', s[i:])
            yield ('ad', m.group()) if m else ('im', c)
            i += m.end() if m else 1


def sozluk_oku(kaynak):
    """{'en': {anahtar: metin}, 'tr': {...}}; yorumlar okunmaz."""
    t, cikti, dil, derin, dil_derin, k = list(_belirtec(kaynak)), {'en': {}, 'tr': {}}, None, 0, 0, 0
    while k < len(t):
        tur, ad = t[k]
        if tur == 'im' and ad in '{}':
            derin += 1 if ad == '{' else -1
            if dil and derin < dil_derin:
                dil = None
        elif tur != 'im' and k + 2 < len(t) and t[k + 1] == ('im', ':'):
            if ad in cikti and t[k + 2] == ('im', '{'):
                dil, derin, k = ad, derin + 1, k + 3
                dil_derin = derin
                continue
            if dil and tur == 'str' and t[k + 2][0] == 'str':
                j, metin = k + 2, t[k + 2][1]
                while j + 2 < len(t) and t[j + 1] == ('im', '+') and t[j + 2][0] == 'str':
                    j += 2
                    metin += t[j][1]
                cikti[dil][ad] = metin
                k = j + 1
                continue
        k += 1
    return cikti


# --- kurallar ------------------------------------------------------------------------
def buyuk_harfli(metin):
    return [w for w in SOZCUK.findall(ATLA.sub(' ', metin)) if w not in IZIN]


def sen_kipi(metin):
    if SEN_EKI.search(metin):
        return SEN_EKI.findall(metin)
    if len(metin.split()) <= DUGME_EN_COK_SOZCUK and not re.search(r'[.;:!](?=\s|$)', metin.rstrip('…')):
        return []
    return [m.group(1) for m in CUMLE_EMRI.finditer(metin.strip())]


def eski_terim(metin, dil):
    return [y for k, y in TERIM[dil].items() if re.search(k, metin, re.I)]


def sunucu_beyanlari(kaynak):
    """i18n_common.js SUNUCU_METNI_TR: sunucunun İngilizce şablonu -> ekrandaki Türkçesi."""
    blok = kaynak[kaynak.index('var SUNUCU_METNI_TR = {') + len('var SUNUCU_METNI_TR = '):]
    return sozluk_oku('{tr: ' + blok.split('\n    };', 1)[0] + '}}')['tr']


@pytest.fixture(scope='module')
def sozlukler():
    s = {y: sozluk_oku(y.read_text(encoding='utf-8')) for y in KAPSAM}
    assert sum(len(d['tr']) for d in s.values()) > 8000, 'sözlük okuyucu boş döndü'
    assert all(set(d['en']) == set(d['tr']) for d in s.values())
    return s


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_vurgu_icin_buyuk_harf_yok(sozlukler, dil):
    # i18n_report.js'in İngilizcesi ekran metni değil, PDF çevirisinin sunucu cümlesiyle
    # eşleştirdiği anahtardır (hrma/export/rapor_sozluk.py): sunucununkiyle aynı kalır.
    atla = {JS / 'i18n_report.js'} if dil == 'en' else set()
    kotu = ['%s %s: %s' % (y.name, k[:50], buyuk_harfli(v)) for y, d in sozlukler.items()
            for k, v in d[dil].items() if y not in atla and buyuk_harfli(v)]
    assert not kotu, '%d metin:\n%s' % (len(kotu), '\n'.join(kotu[:25]))


def test_tek_hitap_siz(sozlukler):
    kotu = ['%s %s: %s' % (y.name, k[:50], sen_kipi(v)) for y, d in sozlukler.items()
            for k, v in d['tr'].items() if k not in EMIR_ISTISNA and sen_kipi(v)]
    assert not kotu, '%d metin:\n%s' % (len(kotu), '\n'.join(kotu[:25]))


def test_sunucu_beyanlarinin_turkcesi():
    b = sunucu_beyanlari((JS / 'i18n_common.js').read_text(encoding='utf-8'))
    assert len(b) > 500, len(b)
    kotu = ['%s: %s' % (k[:50], buyuk_harfli(v) or sen_kipi(v) or eski_terim(v, 'tr'))
            for k, v in b.items() if buyuk_harfli(v) or sen_kipi(v) or eski_terim(v, 'tr')]
    assert not kotu, '%d metin:\n%s' % (len(kotu), '\n'.join(kotu[:40]))


@pytest.mark.parametrize('dil', ('tr', 'en'))
def test_terim_tekligi(sozlukler, dil):
    kotu = ['%s %s: %s' % (y.name, k[:50], eski_terim(v, dil)) for y, d in sozlukler.items()
            for k, v in d[dil].items() if eski_terim(v, dil)]
    assert not kotu, '%d metin:\n%s' % (len(kotu), '\n'.join(kotu[:25]))


@pytest.mark.parametrize('metin,kural', (
    ('Bu sayı onay DEĞİLDİR.', buyuk_harfli), ('This value is NOT published.', buyuk_harfli),
    ('Tepe basıncı aşılırsa aralığı genişlet.', sen_kipi), ('Kendi sınırın yoksa boş bırak.', sen_kipi),
    ('Akış senin ortam basıncında ayrılıyor.', sen_kipi),
    ('Hazne cidarı', lambda m: eski_terim(m, 'tr')), ('Toplam itki', lambda m: eski_terim(m, 'tr'))))
def test_kural_ihlali_yakalar(metin, kural):
    assert kural(metin)


@pytest.mark.parametrize('metin', (
    'NASA CEA çözümü (RP-1, HTPB) STEP dosyasında', 'Tümünü seç', 'Uygula ve hesapla', '{SONUC} için MEOP',
    'Boş alanı doldurun.', 'Yanma odası sıcaklığı', 'Yatak yükü emniyet katsayısı'))
def test_kural_dogru_metni_birakir(metin):
    assert not buyuk_harfli(metin) and not sen_kipi(metin) and not eski_terim(metin, 'tr')


# --- uyarılar: en çok iki cümle ------------------------------------------------------------
#: Üç örnek ve üç yeni motorda (yalnız zorunlu alanlar) ekrana çıkan uyarı kodları.
UYARILAR = (
    'validation.dp_pc_self_pressurised hybrid.flux_outside_tested_band_htpb hybrid.chamber_liner_required '
    'hybrid.n2o_tank_max_temperature_not_given hybrid.of_shift_large hybrid.regression_coeff_user_override '
    'hybrid.chamber_grain_protected hybrid.zone_residual_web_zero hybrid.structural_casing_temperature_declared '
    'hybrid.wall_at_manufacturing_floor injector.n2o_choked_isolation injector.hydraulic_flip_risk_ox '
    'injector.doublet_momentum_out_of_band solid.erosion_exponent_extrapolated solid.rigid_throat_assumption '
    'solid.two_phase_correction_unverified_no_estimate solid.delivered_isp_excludes_two_phase_loss '
    'solid.propellant_secondary_inherited solid.piecewise_law_active liquid.turbine_pr_inconsistent '
    'liquid.turbine_single_stage_work_short liquid.throttle_flow_separation '
    'liquid.coolant_boiling_check_not_evaluated liquid.closeout_raised_for_liner '
    'liquid.channel_sized_for_wall').split()


@pytest.mark.parametrize('kod', UYARILAR)
def test_uyari_en_cok_iki_cumle(sozlukler, kod):
    d = sozlukler[JS / 'i18n_common.js']
    for dil in ('tr', 'en'):
        m = d[dil]['warn.' + kod]
        assert len(re.findall(r'[.!?](?=\s|$)', m)) <= 2, (dil, m)
        assert '—' not in m, (dil, m)
        assert not re.search(r'\b[a-z]+_[a-z_]+\b', ATLA.sub(' ', m)), ('kod adı', dil, m)
