"""Türkçe kullanma kılavuzunun 3.1.0 metni (V310/KILAVUZ-TR).

Kılavuz ekranı anlatır; bu yüzden sınamalar metni ekranın ve programın
kendisiyle karşılaştırır:

* metinde tırnaklanan arayüz adı uygulamanın sözlüğünde var mı,
* metindeki bağıntı programın yayımladığı sayılarla kapanıyor mu,
* uygulama bölümlerindeki sayı aynı örneğin hesap yanıtından mı,
* yeni hesaplar bölümündeki kimlikler modüllerde var mı,
* her yeni şeklin çekim kaydı var mı.

Metnin yazıldığı ölçütler: docs/scofield/raw/OH/V310/kilavuz-tr/OLCUT.md.
"""
import html
import json
import math
import re
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
KILAVUZ = KOK / 'docs/user_guide'
TEX = KILAVUZ / 'HRMA-Kullanma-Kilavuzu-TR.tex'
PLAN = KILAVUZ / 'goruntu_plani.json'
G0 = 9.80665
P0 = 101325.0

#: 3.1.0 ekranlarına göre yazılan bölümler. Eski sayfanın panelleri
#: (sec:guverte) ve sürüm geçmişi (sec:v307 ve öncesi) bunların dışındadır.
YENI = ('sec:ilk15', 'sec:uyg-hibrit', 'sec:uyg-kati', 'sec:uyg-sivi',
        'sec:akis', 'sec:arayuz', 'sec:hibrit', 'sec:kati', 'sec:sivi',
        'sec:cea', 'sec:analiz', 'sec:saha', 'sec:belgeler',
        'sec:disaaktarim', 'sec:hesaplar', 'sec:v310')

METIN = TEX.read_text(encoding='utf-8')


def bolum(etiket, metin=None):
    metin = METIN if metin is None else metin
    m = re.search(r'\\section\{[^\n]*\}\\label\{%s\}' % re.escape(etiket),
                  metin)
    assert m, 'bölüm yok: ' + etiket
    s = re.compile(r'\n\\(?:section\{|part\*|appendix)').search(
        metin, m.end())
    return metin[m.start():s.start() if s else len(metin)]


def duz(s):
    """LaTeX yazımından ekrandaki yazıma."""
    for a, b in (('\\allowbreak{}', ''), ('\\_', '_'), ('\\%', '%'),
                 ('$-$', '−'), ('$\\varepsilon$', 'ε'), ('\\ldots{}', '…'),
                 ('\\ldots', '…'), ('~', ' '), ('\\&', '&')):
        s = s.replace(a, b)
    return ' '.join(s.split())


def tr(v, d):
    """Kılavuzun sayı yazımı: ondalık virgül, beş basamaktan başlayan grup."""
    t = '%.*f' % (d, v)
    tam, _, on = t.partition('.')
    if len(tam) > 4:
        tam = re.sub(r'\B(?=(\d{3})+$)', r'\\,', tam)
    return tam + (',' + on if on else '')


# ---------------------------------------------------------------- belge yapısı

def test_ekran_okuyucusu_belgeyi_eksiksiz_okur():
    from hrma.ui_belge import kilavuz_belgesi
    d = kilavuz_belgesi('tr', TEX)
    assert d['bilinmeyen'] == []
    assert d['cozulmeyen'] == []
    assert len(d['bolumler']) >= 30


def test_bos_yer_tutucu_yok():
    govde = re.sub(r'(?<!\\)%.*', '', METIN)
    bulunan = re.findall(r'(?i)TODO|FIXME|XXX|yazılacak|doldurulacak|'
                         r'bağlama sonrası|yapım aşamasında|@@|lorem', govde)
    assert bulunan == []


# ---------------------------------------------------------------- üslup

YASAK = {
    'eğitim amacı': r'(?i)eğitim amaçlı|eğitsel',
    'ilke cümlesi': r'(?i)uydur(?:maz|ma\b|ulmaz|ulan)|bilmediği (?:bir )?sayı|'
                    r'sayı icat',
    'pazarlama': r'(?i)mükemmel|benzersiz|devrim niteliğinde|dünyanın ilk|'
                 r'profesyonel sınıf|kusursuz',
    'terim': r'(?i)\blüle',
    'ASCII Türkçe': r'\b(?:Turkce|icin|degil|guncel|sicaklik|yakit|asagi|'
                    r'olcum|deger|cikis)\b',
}


@pytest.mark.parametrize('ad', sorted(YASAK))
@pytest.mark.parametrize('etiket', YENI)
def test_uslup_kurallari(etiket, ad):
    govde = re.sub(r'\\kod\{[^}]*\}|\\texttt\{(?:[^{}]|\{\})*\}|'
                   r'\\(?:ref|label)\{[^}]*\}|(?<!\\)%.*', '', bolum(etiket))
    # girdi tabloları ürünün kendi açıklama metnidir
    govde = re.sub(r'\\begin\{longtable\}(?:(?!\\end\{longtable\}).)*'
                   r'Hesaba etkisi.*?\\end\{longtable\}', '', govde,
                   flags=re.S)
    assert re.findall(YASAK[ad], govde) == []


@pytest.mark.parametrize('etiket', YENI)
def test_unlem_ve_retorik_soru_yok(etiket):
    govde = re.sub(r'\\ui\{(?:[^{}]|\{[^{}]*\})*\}|\$[^$]*\$|(?<!\\)%.*|'
                   r'\\\[.*?\\\]', '', bolum(etiket), flags=re.S)
    govde = re.sub(r'\\begin\{longtable\}(?:(?!\\end\{longtable\}).)*'
                   r'Hesaba etkisi.*?\\end\{longtable\}', '', govde,
                   flags=re.S)
    assert '!' not in govde
    assert '?' not in govde


# ---------------------------------------------------------------- arayüz adları

def _ekran_sozlugu():
    """Uygulamanın gösterebildiği metinler: sözlükler ve sayfa kaynakları."""
    dosyalar = (list((KOK / 'hrma/static/ui/i18n').glob('*.js'))
                + list((KOK / 'hrma/static/js').glob('*.js'))
                + [KOK / 'packaging/launcher.py'])
    metinler = set()
    for d in dosyalar:
        t = d.read_text(encoding='utf-8', errors='replace')
        t = re.sub(r'\\u([0-9a-fA-F]{4})',
                   lambda m: chr(int(m.group(1), 16)), t)
        for m in re.finditer(r"'((?:[^'\\\n]|\\.)*)'|"
                             r'"((?:[^"\\\n]|\\.)*)"', t):
            v = m.group(1) if m.group(1) is not None else m.group(2)
            v = v.replace("\\'", "'").replace('\\"', '"')
            metinler.add(' '.join(html.unescape(v).split()))
    kalip = []
    for s in metinler:
        # yalnız sabit bölümü bir şey söyleyen kalıplar ("{n} uyarı, {b} bilgi")
        if re.search(r'\{\w+\}', s) and \
                len(re.sub(r'\{\w+\}|\W', '', s)) >= 4:
            kalip.append(re.sub(r'\\\{\w+\\\}', '[^.;]+?', re.escape(s)))
    return metinler, re.compile('(?:%s)$' % '|'.join(kalip))


@pytest.fixture(scope='module')
def sozluk():
    return _ekran_sozlugu()


def _adlar(govde):
    return {duz(m.group(1)) for m in re.finditer(
        r'\\ui\{((?:[^{}]|\{[^{}]*\})*)\}', govde)}


def _ekranda(ad, sozluk):
    metinler, kalip = sozluk
    if ad in metinler or ad + '.' in metinler or ad.rstrip('.') in metinler:
        return True
    # alan adı ekranda birimiyle yazılabilir: "Gövde kuru kütlesi (kg)"
    if any(m.startswith(ad + ' (') for m in metinler):
        return True
    return kalip.match(ad) is not None


@pytest.mark.parametrize('etiket', YENI)
def test_metindeki_arayuz_adlari_ekranda_var(etiket, sozluk):
    yok = sorted(a for a in _adlar(bolum(etiket)) if not _ekranda(a, sozluk))
    assert yok == []


def test_ekranda_olmayan_ad_yakalanir(sozluk):
    assert not _ekranda('Motoru Fırlat Düğmesi', sozluk)
    assert not _ekranda('TASARIMCIYI AÇ VE BAŞLA', sozluk)


ESKI = ('TASARIMCIYI AÇ', 'SON PROJELER', 'PERFORMANS ÖZETİ', 'MOTOR TASARIMI',
        'TASARIM RAPORU', 'Sonuçları Dışa Aktar', 'Motor Performansını Hesapla',
        'DIŞA AKTARMA VE CAD', 'CAD İçe Aktar (STEP)', 'Analiz Güvertesi',
        'ANALİZ GÜVERTESİ', 'Analiz Merkezi', 'UÇURULAN ARAÇ', 'proje şeridi',
        'Tasarımcı sayfası', 'tasarımcı sayfası')


@pytest.mark.parametrize('etiket', YENI)
def test_eski_ekranin_adlari_kalmadi(etiket):
    govde = bolum(etiket)
    assert [e for e in ESKI if e in govde] == []


# ---------------------------------------------------------------- görüntü planı

def _planli():
    return json.loads(PLAN.read_text(encoding='utf-8'))


def _sekiller():
    # makro tanımındaki #1 sayılmaz
    return [y for y in re.findall(r'\\ekran\{([^}]*)\}', METIN)
            if not y.startswith('#')]


def test_her_seklin_goruntusu_ya_da_cekim_kaydi_var():
    planli = {k['dosya'] for k in _planli()['goruntuler']}
    eksik = [y for y in _sekiller()
             if y not in planli and not (KILAVUZ / y).exists()]
    assert eksik == []


def test_plandaki_her_goruntu_metinde_kullanilir():
    plan = _planli()
    kullanilan = set(_sekiller())
    assert [k['ad'] for k in plan['goruntuler']
            if k['dosya'] not in kullanilan] == []
    adlar = [k['ad'] for k in plan['goruntuler']]
    assert len(adlar) == len(set(adlar))


def test_plan_betigin_bildigi_adimlardan_kurulu():
    import importlib.util
    s = importlib.util.spec_from_file_location(
        'kilavuz_goruntu', KOK / 'tools/kilavuz_goruntu.py')
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    plan = m.plani_oku(PLAN)
    for k in plan['goruntuler']:
        assert k['genislik'] > 0 and k['yukseklik'] > 0
        assert k.get('ornek') is None or k['ornek'] in plan['ornekler']
        assert k.get('surdur', 0) < len(k['adimlar'])
    for ad in plan['ornekler'].values():
        assert (KOK / 'examples' / (ad + '.hrma')).exists()


# ---------------------------------------------------------------- hesap yanıtı

#: Üç örneğin yeni ekranlardan gönderilen hesap gövdesi (tarayıcıdan yakalandı,
#: 23 Ara 2026; açıklama metni ve sonuca girmeyen beyan alanları çıkarıldı).
GOVDE = json.loads(r'''
{"/calculate":{"atmospheric_pressure":1.01325,"of_ratio":6,"chamber_pressure":30,
"thrust":3000,"burn_time":10,"total_impulse":30000,"calculate_trajectory":true,
"vehicle_mass_dry":25,"vehicle_reference_area_m2":0.017671,"drag_coefficient":0.5,
"launch_angle":90,"launch_altitude":0,"wind_speed":0,"wind_direction":0,"l_star":1,
"nozzle_type":"conical","combustion_type":"infinite","mass_flux_chamber":250,
"fuel_type":"htpb","fuel_density":920,"regression_a":6.399e-05,"regression_n":0.554,
"oxidizer_type":"n2o","oxidizer_phase":"liquid","oxidizer_density":785.1,
"oxidizer_viscosity":6.817e-05,"oxidizer_temp":293.15,"injector_type":"showerhead",
"target_velocity":30,"chamber_material":"steel_304","plate_thickness":3},
"/calculate_solid":{"propellant_name":"KNDX - Potassium Nitrate/Dextrose 65/35",
"propellant_type":"kndx","density":1850,"erosive_m":0.8,"grain_count":3,
"web_thickness":21.5,"grain_type":"bates","outer_diameter":75,"core_diameter":32,
"grain_length":360,"grain_gap":2,"insulation_thickness":3,"star_points":6,
"star_radius":15,"fin_count":4,"fin_width":8,"fin_length":20,"slot_count":6,
"slot_width":4,"slot_depth":20,"inhibit_front":false,"inhibit_rear":false,
"inhibit_outer":true,"grain_support":"cartridge_loaded","case_material":"steel",
"yield_strength_source":"material","safety_factor":2.5,"liner_thickness":2,
"liner_density":1200,"initial_temp":298,"closure_bolt_count":null,
"closure_bolt_size":"M8","closure_bolt_class":"8.8","throat_diameter":18.4,
"exit_diameter":47.82,"expansion_ratio":6.89,"convergent_angle":45,
"divergent_angle":15,"nozzle_efficiency":0.95,"nozzle_material":"graphite",
"chamber_pressure":40,"burn_rate_a":0.0007876,"burn_rate_n":0.688,
"burn_rate_preset":"kndx","combustion_efficiency":0.95,"cf_efficiency":0.98,
"overall_efficiency":0.92,"discharge_coeff":0.98,"kinetic_efficiency":0.97,
"ignition_delay":50,"igniter_pressure_fraction":0.15,"atm_pressure":101.325,
"ambient_temp":298,"humidity":60,"wind_speed":0,"propellant_mass":2.407,
"case_mass":1.945,"nozzle_mass":0.065,"insulation_mass":0.43,"avionics_mass":0.2,
"closure_mass":0.71,"liner_mass":0.269,"dry_mass":3.42,"wet_mass":5.826,
"pressure_sensor_range":10,"sampling_freq":1000,"load_cell_capacity":5000,
"calibration_factor":1,"data_collection_time":10,"filter_cutoff":100,
"uncertainty_level":2},
"/calculate_liquid":{"fuel_type":"rp1","oxidizer_type":"lox",
"oxidizer_density":1141.16,"oxidizer_viscosity":0.0001947,"mixture_ratio":2,
"of_min":2,"of_max":3.2,"combustion_efficiency":97,"engine_cycle":"gas_generator",
"thrust":25000,"chamber_pressure":50,"turbopump_efficiency":75,
"generator_gas_temp":900,"turbine_inlet_pressure":150,"turbine_expansion_ratio":4,
"injector_type":"unlike_impinging","injector_pressure_drop":20,
"discharge_coefficient":0.7,"injector_elements":100,"characteristic_length":1.2,
"contraction_ratio":4,"chamber_wall_thickness":1,"chamber_material":"cucrzr",
"chamber_roughness":3.2,"cooling_type":"regenerative","nozzle_expansion_ratio":12,
"nozzle_type":"bell_80","coolant_flow_percent":100,"film_cooling_percent":0,
"coolant_inlet_temp":300,"max_wall_temp":800,"min_throttle":40,
"max_burn_duration":30,"safety_factor":2.5,"engine_life_cycles":10}}''')


@pytest.fixture(scope='module')
def hesap():
    from hrma.app import app
    app.config['TESTING'] = True
    istemci = app.test_client()
    bellek = {}

    def f(uc, **degisen):
        anahtar = (uc, tuple(sorted(degisen.items())))
        if anahtar not in bellek:
            r = istemci.post(uc, json=dict(GOVDE[uc], **degisen))
            y = r.get_json()
            assert r.status_code == 200 or degisen, y
            bellek[anahtar] = y
        return bellek[anahtar]
    return f


@pytest.fixture(scope='module')
def hibrit(hesap):
    return hesap('/calculate')['motor']


@pytest.fixture(scope='module')
def kati(hesap):
    return hesap('/calculate_solid')


@pytest.fixture(scope='module')
def sivi(hesap):
    return hesap('/calculate_liquid')


def gecer(etiket, *parcalar):
    govde = ' '.join(bolum(etiket).split())
    yok = [p for p in parcalar if ' '.join(p.split()) not in govde]
    assert yok == []


# ---------------------------------------------------------------- bağıntılar

def test_bagimti_debi_ve_ozgul_itki(hibrit, sivi):
    assert hibrit['mdot_total'] == pytest.approx(
        3000 / (hibrit['isp'] * G0), rel=1e-9)
    assert hibrit['isp'] == pytest.approx(
        hibrit['c_star'] * hibrit['cf'] / G0, rel=1e-9)
    assert sivi['total_mass_flow'] == pytest.approx(
        25000 / (sivi['isp_sea_level'] * G0), rel=1e-9)
    gecer('sec:ilk15', r'3000/(209{,}7 \times 9{,}80665) = 1{,}459$')
    gecer('sec:uyg-hibrit',
          r'\frac{1423{,}5 \times 1{,}4449}{9{,}80665} = 209{,}7')
    gecer('sec:uyg-sivi', r'$25000/(254{,}8 \times 9{,}80665) = 10{,}01$')
    assert 3000 / (209.7 * G0) == pytest.approx(1.459, abs=5e-4)
    assert 1423.5 * 1.4449 / G0 == pytest.approx(209.7, abs=0.05)
    assert 25000 / (254.8 * G0) == pytest.approx(10.01, abs=5e-3)


def test_bagimti_bogaz_alani_akis_katsayisiyla(hibrit, kati, sivi):
    """A_t = m c*/(C_D P_c); C_D'siz yazım %2 sapar."""
    cd = 0.98
    at = math.pi / 4 * hibrit['throat_diameter'] ** 2
    assert hibrit['mdot_total'] * hibrit['c_star'] / (cd * 30e5) == \
        pytest.approx(at, rel=1e-6)
    i = kati['thrust_curve']['time'].index(0.8000000000000005) \
        if 0.8000000000000005 in kati['thrust_curve']['time'] else 80
    ats = math.pi / 4 * (kati['throat_diameter'] / 1e3) ** 2
    assert kati['thrust_curve']['mass_flow'][i] * kati['c_star'] / (
        cd * ats) == pytest.approx(
            kati['thrust_curve']['pressure'][i] * 1e5, rel=1e-5)
    atl = math.pi / 4 * sivi['throat_diameter'] ** 2
    ana = sivi['mass_flow_ledger']['main_injector_mass_flow_kg_s']
    assert ana * sivi['c_star'] / (cd * 50e5) == pytest.approx(atl, rel=1e-6)
    gecer('sec:akis', r'$A_t = \dot m\,c^*/(C_D\,P_c)$')
    gecer('sec:ekb', r'$c^* = P_c\,C_D\,A_t/\dot m$')
    # C_F'nin iki tanımı: hibritte etkin, sıvıda geometrik boğaz alanı
    assert hibrit['cf'] * 30e5 * cd * at == pytest.approx(3000, rel=1e-6)
    ozd = sivi['isp_identity']
    assert ozd['thrust_coefficient_sea_level'] * 50e5 * atl == pytest.approx(
        ana * ozd['isp_sea_level_s'] * G0, rel=1e-6)


def test_bagimti_kati_denge_basinci(kati):
    e = kati['thrust_curve']
    ate = 0.98 * math.pi / 4 * (kati['throat_diameter'] / 1e3) ** 2
    for ab, m, p in zip(e['burn_area'], e['mass_flow'], e['pressure']):
        kn, r = ab / ate, m / (1850 * ab)
        assert kn * 1850 * r * kati['c_star'] / 1e5 == pytest.approx(
            p, rel=5e-6)
    i = min(range(len(e['time'])), key=lambda k: abs(e['time'][k] - 0.8))
    kn = [ab / ate for ab in e['burn_area']]
    r = e['mass_flow'][i] / (1850 * e['burn_area'][i])
    gecer('sec:uyg-kati', r'P_c = K_n\,\rho_p\,r\,c^*',
          '$K_n$ %s, $r$ %s~mm/s ve $c^*$ %s~m/s ile $P_c$ %s~bar' % (
              tr(kn[i], 1), tr(r * 1e3, 2), tr(kati['c_star'], 1),
              tr(e['pressure'][i], 1)),
          "%s'den tepeye çıkar ve %s'a iner" % (tr(kn[0], 0), tr(kn[-1], 0)))


def test_bagimti_cember_gerilmesi(hibrit, kati):
    c = hibrit['structural_analysis']['chamber_analysis']
    ri = hibrit['chamber_diameter'] / 2 * 1e3
    ro = ri + c['wall_thickness_used_mm']
    p = 4.5
    assert p * (ri ** 2 + ro ** 2) / (ro ** 2 - ri ** 2) == pytest.approx(
        c['hoop_stress'], rel=1e-9)
    assert p * 2 * ri / (2 * c['wall_thickness_used_mm']) == pytest.approx(
        c['thin_wall_pressure_hoop_MPa'], rel=1e-9)
    assert 4.5 * (51.62 ** 2 + 57.09 ** 2) / (57.09 ** 2 - 51.62 ** 2) == \
        pytest.approx(44.8, abs=0.05)
    gecer('sec:uyg-hibrit', r'\frac{51{,}62^2 + 57{,}09^2}'
                            r'{57{,}09^2 - 51{,}62^2} = 44{,}8')
    # katı: ince cidar, çalışma basıncı 40 bar, iç çap 85 mm, 2 mm
    assert 4.0 * 85.0 / (2 * 2.0) == pytest.approx(85.0)


def test_bagimti_yakit_debisi_ve_gerileme(hibrit):
    d = hibrit['port_diameter_initial']
    ham = json.dumps(hibrit['grain_design'])
    assert 'port_diameter_initial_mm' in ham
    d = hibrit['grain_design']['port_diameter_initial_mm'] / 1e3
    r = 6.399e-05 * 250 ** 0.554
    assert r == pytest.approx(hibrit['regression_rate'], rel=1e-9)
    assert 920 * math.pi * d * hibrit['grain_length'] * r == pytest.approx(
        hibrit['of_shift']['blowdown']['mdot_fuel_kg_s'][0], rel=1e-6)


def test_bagimti_karisim_orani_kaymasi(hibrit):
    n = 0.554
    b = hibrit['of_shift']['blowdown']
    q = [m ** (1 - n) * d ** (2 * n - 1) for m, d in zip(
        b['mdot_ox_kg_s'], hibrit['port_history']['port_diameter'])]
    for x, of in zip(q, b['of_ratio']):
        assert 6.0 * x / q[0] == pytest.approx(of, rel=1e-9)
    son = b['mdot_ox_kg_s'][-1] / (
        math.pi / 4 * hibrit['port_history']['port_diameter'][-1] ** 2)
    gecer('sec:uyg-hibrit', r'\dot m_{ox}^{\,1-n}\,D_p^{\,2n-1}',
          "%s'den %s~kg/s'ye" % (tr(b['mdot_ox_kg_s'][0], 3),
                                 tr(b['mdot_ox_kg_s'][-1], 3)),
          "yanma sonunda %s'e iner" % tr(son, 0))


def test_bagimti_vakum_itkisi(hibrit):
    ae = math.pi / 4 * hibrit['exit_diameter'] ** 2
    vak = 3000 + P0 * ae
    assert vak / (hibrit['mdot_total'] * G0) == pytest.approx(
        hibrit['vacuum_isp'], rel=1e-6)


def test_bagimti_karakteristik_hiz_sicaklik_ve_mol_kutlesi():
    """KNDX, 40 bar: c* = sqrt(R T/M)/Γ; metin sqrt(T/M) ölçeğini söyler."""
    g, t, m = 1.1206, 1696.0, 42.145
    gam = math.sqrt(g) * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1)))
    assert math.sqrt(8314.462618 / m * t) / gam == pytest.approx(
        914.5, rel=2e-3)


def test_bagimti_irtifa_donusumu():
    from hrma import constants as c
    for h in (1000.0, 20000.0, 50000.0):
        assert h * 6356766.0 / (6356766.0 + h) == pytest.approx(
            c.geometric_to_geopotential(h), rel=1e-12)
    for h, yuzde in ((20000.0, 1), (50000.0, 5)):
        fark = 100 * (1 - c.isa_pressure(h) / c.isa_pressure_geometric(h))
        assert round(fark) == yuzde


def test_bagimti_ayrilma_enjektor_orani_ve_toplam_impuls(sivi):
    n = sivi['design_ambient']['sea_level']
    assert n['separation_pressure_ratio'] == 0.40
    assert 0.40 * P0 / 1e5 == pytest.approx(0.405, abs=5e-4)
    e = sivi['injection_system']['injector_design_detail']
    assert e['ox_circuit']['dp_pc_ratio'] == pytest.approx(20 / 50, rel=1e-9)
    assert sivi['total_impulse'] == pytest.approx(25000 * 30, rel=1e-9)


def test_bagimti_pompa_gucu_ve_batarya():
    from hrma.engines.electric_pump_cycle import (
        DRIVE_PARAMETER_SETS, solve_electric_pump_cycle)
    s = solve_electric_pump_cycle(50.0, 10.006, 1.892, 'rp1',
                                  burn_time_s=100.0, drive='yu_2020')
    assert s.converged
    pompa = s.shafts[0]['pumps'][0]
    guc = pompa['mdot_kg_s'] * pompa['dp_bar'] * 1e5 / (1141.0 * 0.75)
    assert guc == pytest.approx(pompa['power_W'], rel=1e-9)
    d = DRIVE_PARAMETER_SETS['yu_2020']
    d = d if isinstance(d, dict) else d.__dict__
    pb = s.electric_drive['battery_power_W']
    e = d['battery_specific_energy_wh_kg'] * 3600
    p = d['battery_specific_power_kw_kg'] * 1e3
    m = d['battery_pack_mass_factor'] * max(pb / p, pb * 100.0 / e)
    assert m == pytest.approx(s.battery['mass_kg'], rel=1e-9)
    assert s.battery['limited_by'] == 'power'
    gecer('sec:hesaplar',
          r'$\dot m$ %s~kg/s, $\Delta p$ %s~bar' % (
              tr(pompa['mdot_kg_s'], 3), tr(pompa['dp_bar'], 0)),
          '$P_p$ %s~kW' % tr(guc / 1e3, 1),
          'bataryasıyla %s~s' % tr(e / p, 1),
          "batarya %s~kg, besleme sistemi %s~kg" % (
              tr(s.battery['mass_kg'], 1),
              tr(s.feed_system_mass['total_kg'], 1)))


def test_bagimti_sonum_aygitlari():
    from hrma.stability.dampers import (helmholtz_frequency_hz,
                                        quarter_wave_frequency_hz)
    a, s, v, le = 1100.0, 2e-4, 5e-5, 0.02
    assert a / (2 * math.pi) * math.sqrt(s / (v * le)) == pytest.approx(
        helmholtz_frequency_hz(a, s, le, v), rel=1e-12)
    assert 1000 / (4 * 0.05) == pytest.approx(
        quarter_wave_frequency_hz(1000.0, 0.05), rel=1e-12)
    assert 1000 / (4 * (0.05 + 0.004)) == pytest.approx(
        quarter_wave_frequency_hz(1000.0, 0.05, 0.004), rel=1e-12)
    gecer('sec:hesaplar', '50~mm derinlik', '5000~Hz')


def test_bagimti_calkanti_sarkaci(hibrit):
    """L_1 = g/(2π f_1)²; sıvı örneğin iki tankı ve hibrit."""
    for f, boy in ((1.3901, 0.1286), (1.4616, 0.1163)):
        assert G0 / (2 * math.pi * f) ** 2 == pytest.approx(boy, abs=1e-4)
    t = hibrit['oxidizer_tank_slosh']['slosh']['fill_sweep']
    for f, boy in zip(t['f1_hz'], t['pendulum_length']):
        assert G0 / (2 * math.pi * f) ** 2 == pytest.approx(boy, rel=1e-6)


def test_bagimti_saint_robert(hesap):
    """r = a P^n; erozif terim kapalı ve tane referans sıcaklığındayken."""
    y = hesap('/calculate_solid', burn_rate_preset='custom', erosive_k=0,
              erosive_k_override=True, initial_temp=298.15)
    a, n = y['burn_rate_coefficient'], y['burn_rate_exponent']
    e = y['thrust_curve']
    oran = [m / (1850 * ab) / (a * p ** n) for m, ab, p in zip(
        e['mass_flow'], e['burn_area'], e['pressure'])]
    assert max(oran) == pytest.approx(1.0, rel=5e-3)
    assert min(oran) == pytest.approx(1.0, rel=5e-3)


def test_bagimti_bogaz_isi_akisi_ussu():
    """Bartz: h ∝ (P_c/c*)^0,8."""
    from hrma.analysis.heat_transfer_analysis import HeatTransferAnalyzer
    gaz = {'gas_viscosity': 9e-5, 'gas_cp': 2200.0, 'prandtl': 0.6,
           'gamma': 1.2}
    f = HeatTransferAnalyzer._bartz_coefficient
    h = [f(None, 0.03, pc, cs, gaz, 3200.0, 1200.0, 1.0)
         for pc, cs in ((30e5, 1400.0), (60e5, 1400.0), (30e5, 2800.0))]
    assert h[1] / h[0] == pytest.approx(2 ** 0.8, rel=1e-12)
    assert h[2] / h[0] == pytest.approx(0.5 ** 0.8, rel=1e-12)


def test_bagimti_karakteristik_uzunluk(hibrit, sivi):
    at = math.pi / 4 * hibrit['throat_diameter'] ** 2
    assert hibrit['chamber_volume_actual_m3'] / at == pytest.approx(
        hibrit['l_star_achieved'], rel=1e-9)
    gecer('sec:uyg-hibrit', '%s~m gerçekleşen' % tr(
        hibrit['l_star_achieved'], 2))
    v = sivi['component_sizing']['component_dimensions']['chamber_volume']
    assert v * 1e-6 / (math.pi / 4 * sivi['throat_diameter'] ** 2) == \
        pytest.approx(1.2, rel=1e-6)


def test_bagimti_cea_farki(hesap, sivi):
    for k in (hesap('/calculate')['cea_comparison'],
              sivi['cea_comparison']):
        n = 0
        for r in k['rows']:
            if r.get('delta_pct') is None:
                continue
            assert 100 * (r['hrma'] - r['cea']) / r['cea'] == pytest.approx(
                r['delta_pct'], abs=1e-9)
            n += 1
        assert n >= 4


def test_bagimti_irtifada_itki(hibrit):
    """F(h) = F_ref + (p_ref - p_a) A_e."""
    ae = math.pi / 4 * hibrit['exit_diameter'] ** 2
    t = hibrit['altitude_performance']['altitude_performance']
    assert len(t) >= 4
    for r in t:
        assert 3000 + (1.01325 - r['pressure']) * 1e5 * ae == pytest.approx(
            r['thrust'], rel=1e-6)


def test_bagimti_itki_katsayisi_tavani():
    """(F/A_t)/P_c, sonsuz genleşmeli vakum C_F'sini aşınca hüküm düşer."""
    from hrma.validation.validation_system import ValidationSystem
    g, at, pc = 1.17, 7e-4, 30.0
    tavan = math.sqrt(2 * g ** 2 / (g - 1)
                      * (2 / (g + 1)) ** ((g + 1) / (g - 1)))
    f = ValidationSystem().check_sutton_biblarz_criteria
    for carpan, beklenen in ((0.999, 0), (1.001, 1)):
        u = f({'thrust': carpan * tavan * pc * 1e5 * at, 'throat_area': at,
               'chamber_pressure': pc, 'gamma': g})
        assert len(u) == beklenen


def test_bagimti_lstar_bandi_inc_cevirisi():
    satirlar = re.findall(r'& (\d,\d\d)--(\d,\d\d) & (\d+)--(\d+) \\\\',
                          bolum('sec:akis'))
    assert len(satirlar) == 7
    for a, b, i, j in satirlar:
        for m, inc in ((a, i), (b, j)):
            assert float(m.replace(',', '.')) == pytest.approx(
                int(inc) * 0.0254, abs=5.1e-3)


# ---------------------------------------------------------------- örnek sayıları

def test_hibrit_ornegin_sayilari(hibrit):
    h, b = hibrit, hibrit['of_shift']['blowdown']
    e = h['motor_geometry']['thrust_curve']
    t = h['nozzle_material_analysis']['throat_thermal']
    c = h['structural_analysis']['chamber_analysis']
    gecer('sec:ilk15', '%s~s' % tr(h['isp'], 1),
          '%s~kg/s' % tr(h['mdot_total'], 2),
          "3000~N'dan %s~N'a" % tr(e['thrust'][-1], 0),
          'Ø%s~mm' % tr(h['throat_diameter'] * 1e3, 1))
    gecer('sec:uyg-hibrit',
          'gerçekleşen $c^*$ %s~m/s, kuramsal $c^*$ %s~m/s' % (
              tr(h['c_star'], 1), tr(h['c_star_theoretical'], 1)),
          'itki katsayısı %s' % tr(h['cf'], 3),
          '%s / %s~mm' % (tr(h['throat_diameter'] * 1e3, 1),
                          tr(h['exit_diameter'] * 1e3, 1)),
          '%s~mm, Ø%s~mm' % (tr(h['grain_length'] * 1e3, 1),
                             tr(h['chamber_diameter'] * 1e3, 1)),
          '%s / %s~mm' % (
              tr(h['port_history']['port_diameter'][0] * 1e3, 1),
              tr(h['port_history']['port_diameter'][-1] * 1e3, 1)),
          '%s, ortalama %s~mm/s' % (tr(h['regression_rate'] * 1e3, 2),
                                    tr(h['regression_rate_avg'] * 1e3, 2)),
          '%s~N·s, %s~s' % (tr(h['total_impulse'], 0),
                            tr(h['burn_time'], 2)),
          "6,00'dan %s'ya" % tr(b['of_ratio'][-1], 2),
          'çember gerilmesi %s~MPa, izin verilen %s~MPa, emniyet katsayısı '
          '%s' % (tr(c['hoop_stress'], 1), tr(c['allowable_stress'], 1),
                  tr(c['earned_safety_factor'], 2)),
          '& %s~K & ' % tr(t['throat_wall_temperature_K'], 0))


LD = (({}, 662.8), ({'mass_flux_chamber': 350}, 651.0),
      ({'regression_a': None, 'regression_n': None}, 708.9),
      ({'regression_a': None, 'regression_n': None,
        'mass_flux_chamber': 350}, 746.5),
      ({'regression_a': None, 'regression_n': None, 'mass_flux_chamber': 350,
        'port_count': 2}, 527.9))


@pytest.mark.parametrize('degisen,boy', LD)
def test_hibrit_blok_tablosu(hesap, degisen, boy):
    h = hesap('/calculate', **degisen)['motor']
    b, d = h['grain_length'] * 1e3, h['chamber_diameter'] * 1e3
    assert b == pytest.approx(boy, abs=0.05)
    m = h['design_summary']['key_dimensions']['dry_mass_estimate_kg']
    gecer('sec:uyg-hibrit', '%s & %s & %s & %s & %s &' % (
        tr(b, 1), tr(d, 1), tr(b / d, 2), tr(m, 2), tr(h['isp'], 1)))


def test_hibrit_sivi_besleme_suresi(hesap):
    h = hesap('/calculate')['motor']
    f = h['oxidizer_feed_phases']
    gecer('sec:ilk15',
          '\\ui{Sıvı besleme süresi} %s~s' % tr(h['liquid_feed_time_s'], 2),
          'toplam %s s' % tr(h['burn_time'], 2))
    gecer('sec:uyg-hibrit', "geçen %s~s" % tr(h['liquid_feed_time_s'], 2),
          "\\ui{Gaz kuyruğu} kalan %s~s'dir" % tr(h['gas_tail_time_s'], 2),
          "düzeyi %s~mm'ye" % tr(f['pull_through_height_m'] * 1e3, 0),
          'tankta %s~kg sıvı' % tr(f['liquid_left_kg'], 2))


def test_hibrit_karisim_orani_yedi(hesap):
    h = hesap('/calculate', of_ratio=7)['motor']
    t = h['nozzle_material_analysis']['throat_thermal']
    assert t['throat_wall_temperature_K'] > t['allowable_temperature_K']
    gecer('sec:uyg-hibrit', '& %s~s \\\\' % tr(h['isp'], 1),
          '& %s~kg/s \\\\' % tr(h['mdot_total'], 3),
          '& %s / %s~m/s \\\\' % (tr(h['c_star_theoretical'], 0),
                                  tr(h['c_star'], 0)),
          '& %s~mm \\\\' % tr(h['grain_length'] * 1e3, 1),
          '& %s~K \\\\' % tr(t['throat_wall_temperature_K'], 0))


def test_kati_ornegin_sayilari(hesap, kati):
    for y, pc in ((kati, 40), (hesap('/calculate_solid',
                                     chamber_pressure=50), 50)):
        govde = ' '.join(bolum('sec:uyg-kati').split())
        for s in ('%s / %s~s' % (tr(y['isp_sea_level'], 1),
                                 tr(y['isp_vacuum'], 1)),
                  '%s / %s~N' % (tr(y['average_thrust'], 0),
                                 tr(y['max_thrust'], 0)),
                  '%s~s' % tr(y['burn_time'], 2),
                  '%s~kg' % tr(y['propellant_mass'], 2),
                  '%s~N·s' % tr(y['total_impulse'], 0)):
            assert s in govde, (pc, s)


def test_sivi_ornegin_sayilari(hesap, sivi):
    y = hesap('/calculate_liquid', mixture_ratio=2.1)
    m = sivi['thermal_protection']['station_march']
    gecer('sec:uyg-sivi',
          'deniz seviyesinde %s~s, vakumda %s~s' % (
              tr(sivi['isp_sea_level'], 1), tr(sivi['isp_vacuum'], 1)),
          "deniz seviyesinde %s'den %s~s'ye, vakumda %s'ten %s~s'ye" % (
              tr(sivi['isp_sea_level'], 1), tr(y['isp_sea_level'], 1),
              tr(sivi['isp_vacuum'], 1), tr(y['isp_vacuum'], 1)),
          'cidarın soğutucu tarafı %s~K, astarın sıcak yüzü %s~K' % (
              tr(m['peak_coolant_side_wall_temperature_K'], 1),
              tr(m['peak_wall_temperature_K'], 1)))
    dokulme = {w['params']['spall_K'] for w in y['warnings']
               if isinstance(w, dict) and w.get('code')
               == 'warn.liquid.deposit_spall_above_melting'} \
        if any(isinstance(w, dict) for w in y.get('warnings', [])) else set(
            re.findall(r'"spall_K": "(\d+)"', json.dumps(y)))
    assert dokulme == {'1385'}
    gecer('sec:uyg-sivi', "1385~K'e ulaşır")


def test_sivi_tasarim_ortami_sayilari(hesap):
    """ε 61: deniz seviyesinde adlı ret, vakumda tasarım."""
    ret = hesap('/calculate_liquid', nozzle_expansion_ratio=61)
    m = re.search(r'at sea level is (\d+\.\d+)', ret['message'])
    vak = hesap('/calculate_liquid', nozzle_expansion_ratio=61,
                design_ambient_mode='vacuum')
    gecer('sec:sivi', "oran %s'dur" % m.group(1).replace('.', ','),
          "motor Isp'si %s~s" % tr(vak['isp_vacuum'], 1))


# ---------------------------------------------------------------- yeni hesaplar

MODUL = {
    'sec:hesap-tane': ('hrma/analysis/hybrid_grain_sizing.py',
                       'hrma/analysis/hybrid_port_geometry.py',
                       'hrma/analysis/hybrid_port_march.py'),
    'sec:hesap-imalat': ('hrma/analysis/hybrid_cost.py',
                         'hrma/analysis/hybrid_manufacturing.py',
                         'hrma/data/manufacturing_rates.py'),
    'sec:hesap-cevrim': ('hrma/engines/electric_pump_cycle.py',
                         'hrma/engines/expander_bleed_cycle.py',
                         'hrma/engines/multi_chamber.py',
                         'hrma/engines/cycle_power_balance.py'),
    'sec:hesap-turbo': ('hrma/analysis/turbopump_design.py',
                        'hrma/analysis/turbopump_housing.py'),
    'sec:hesap-besleme': ('hrma/analysis/part_feed_lines.py',
                          'hrma/analysis/part_gimbal.py',
                          'hrma/export/cad_feed_system.py'),
    'sec:hesap-gecici': ('hrma/analysis/engine_transient.py',
                         'hrma/analysis/throttling.py',
                         'hrma/analysis/engine_restart.py'),
    'sec:hesap-kararsizlik': ('hrma/stability/n_tau.py',
                              'hrma/stability/dampers.py'),
    'sec:hesap-uzay': ('hrma/design_space/requirements.py',
                       'hrma/design_space/explorer.py'),
    'sec:hesap-ag3d': ('hrma/cfd3d/nozzle_mesh.py', 'hrma/cfd3d/plume_mesh.py',
                       'hrma/cfd3d/port_mesh.py', 'hrma/cfd3d/mesh3d.py',
                       'hrma/cfd3d/quality.py'),
}


def alt_bolum(etiket):
    govde = bolum('sec:hesaplar')
    i = govde.index(r'\label{%s}' % etiket)
    m = re.compile(r'\n\\subsection\{').search(govde, i)
    return govde[i:m.start() if m else len(govde)]


@pytest.mark.parametrize('etiket', sorted(MODUL))
def test_kimlikler_modullerde_var(etiket):
    kaynak = '\n'.join((KOK / y).read_text(encoding='utf-8')
                       for y in MODUL[etiket])
    kimlik = set()
    for k in re.findall(r'\\kod\{((?:[^{}]|\{\})*)\}', alt_bolum(etiket)):
        kimlik.update(duz(k).split('.'))
    assert len(kimlik) >= 8
    yok = sorted(k for k in kimlik
                 if not re.search(r'\b%s\b' % re.escape(k), kaynak))
    assert yok == []


def test_uc_boyutlu_vaka_modulleri_var():
    govde = alt_bolum('sec:hesap-fea3d')
    adlar = {duz(k) for k in re.findall(
        r'& \\kod\{((?:[^{}]|\{\})*)\} &', govde)}
    assert len(adlar) == 5
    for a in adlar:
        assert (KOK / 'hrma/fea3d' / (a + '.py')).exists(), a


def test_yakit_blogu_ornek_tablosu(hesap):
    """Tablodaki her sayı hesabın o basamağa yuvarlanmışıdır (yarım basamak).

    Metin eşitliği yetmiyordu: tek dairesel portta kalan yakıt πR² − πR²
    farkıdır; yuvarlama artığı platforma göre 0 ya da ±1e-15 kg çıkar ve
    Linux'ta "-0,00" yazılıyordu (CI 51343876867). Eksi artık yalnız
    yuvarlama büyüklüğünde kabul edilir.
    """
    from hrma.analysis import hybrid_grain_sizing as g
    req, yasa = g.requirement_from_motor(hesap('/calculate'),
                                         residual_web_m=0.0)
    govde = bolum('sec:hesaplar')
    for ad, sekil, par in (
            ('Tek daire', 'single_circular', {}),
            ('Daire halkası, 4 port', 'circular_ring',
             {'count': 4, 'center_port_ratio': 0, 'fillet_radius_m': 0.002}),
            ('Vagon tekerleği, 4 port', 'wagon_wheel',
             {'count': 4, 'center_port_ratio': 0, 'fillet_radius_m': 0.003})):
        b = g.size_grain(sekil, par, req, yasa).block
        assert b['status'] == 'ok'
        assert b['fuel_mass_residual_kg'] > -1e-12, ad
        satir = re.findall(r'^%s & ([^\\\n]*) \\\\$' % re.escape(ad), govde,
                           re.M)
        assert len(satir) == 1, ad
        yazili = re.split(r' & | → ', satir[0])
        hesaplanan = [b[k] for k in (
            'outer_diameter_mm', 'length_mm', 'fuel_mass_loaded_kg',
            'fuel_mass_residual_kg', 'of_ratio_initial', 'of_ratio_final')]
        assert len(yazili) == len(hesaplanan), satir
        for y, v in zip(yazili, hesaplanan):
            basamak = len(y.partition(',')[2])
            assert float(y.replace(',', '.')) == pytest.approx(
                v, rel=0, abs=0.5 * 10 ** -basamak * (1 + 1e-9)), (ad, y, v)


def test_kisma_ornegi(sivi):
    from hrma.analysis import throttling as t
    r = t.liquid_throttle(t.liquid_throttle_input(sivi),
                          method='single_valve')
    assert r['limiting'] == 'nozzle_separation'
    gecer('sec:hesaplar', "debi tasarımın \\%%%s'i, itki \\%%%s'idir" % (
        tr(100 * r['minimum_flow_fraction'], 1),
        tr(100 * r['minimum_thrust_fraction'], 1)))


def test_uc_boyutlu_ag_ornegi(sivi):
    import inspect
    from hrma.cfd3d import nozzle_mesh as nm, plume_mesh as pm, port_mesh as po
    from hrma.cfd3d import quality
    k = nm.contour_from_response(sivi)
    ag = nm.nozzle_mesh(k)
    q = ag['meta']['quality']
    with pytest.raises(nm.MeshError, match='lip_thickness_required'):
        pm.cluster_mesh(k, 6)
    demet = pm.cluster_mesh(k, 6, lip_thickness=0.0025, periodic=True)
    gecer('sec:hesaplar',
          '%d blok ve %s hücredir, en küçük açısı %s°' % (
              len(ag['blocks']), tr(q['cells'], 0), tr(q['min_angle_deg'], 1)),
          '2,5 mm dudakla %d blok ve %s hücredir' % (
              len(demet['blocks']), tr(demet['meta']['quality']['cells'], 0)))
    # tablodaki varsayılanlar ve sınırlar koddan
    v = [{a: p.default for a, p in inspect.signature(f).parameters.items()}
         for f in (nm.nozzle_mesh, pm.plume_mesh, pm.cluster_mesh,
                   po.port_mesh)]
    assert [x['n_core'] for x in v] == [32, 16, 24, 24]
    assert v[2]['spacing'] == 1.5
    assert (v[1]['jet_length'], v[2]['jet_length'], v[1]['far_radius']) == (
        10.0, 8.0, 6.0)
    assert (quality.LIMITS['growth'], quality.LIMITS['min_angle_deg'],
            quality.LIMITS['aspect'], quality.LIMITS['aspect_clustered']) == (
        1.2, 35.0, 10.0, 1000.0)


# ---------------------------------------------------------------- girdi tabloları

@pytest.mark.parametrize('tur,sayfa', (
    ('hib', 'hybrid'), ('kati', 'solid'), ('sivi', 'liquid')))
def test_girdi_tablolari_formun_alanlaridir(tur, sayfa):
    """Tablodaki her kimlik formda vardır; sınır formun sınırıdır."""
    from hrma.app import app
    app.config['TESTING'] = True
    kaynak = app.test_client().get('/' + sayfa).get_data(as_text=True)
    n = 0
    for m in re.finditer(r'\\label\{tab:%s-(\w+)\}\\\\(.*?)'
                         r'\\end\{longtable\}' % tur, METIN, re.S):
        if m.group(1) in ('cikti', 'hukum', 'ortam') and tur == 'sivi' or \
                m.group(1) in ('cikti', 'hukum'):
            continue
        for k in re.findall(r'\} & \\texttt\{((?:[^{}]|\{\})*)\} &',
                            m.group(2)):
            k = duz(k)
            assert re.search(r'id="%s"' % re.escape(k), kaynak), k
            n += 1
    assert n >= 60
