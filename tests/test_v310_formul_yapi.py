"""Formüller sayfası: yapı (8), emniyet (10), imalat (11), maliyet (12), eniyileme (13.4), 14.1."""
import math
from statistics import NormalDist

import numpy as np
import pytest

from hrma.analysis.pressure_vessel import PressureVesselAnalyzer
from hrma.analysis.safety_analysis import SafetyAnalyzer, kinney_graham_overpressure_kpa
from hrma.analysis.structural_analysis import StructuralAnalyzer, nozzle_throat_wall_sizing
from tests.support.formul_latex import Dizi, Islev, esit, kosu, q, sina, sinama, tanim, yakin

SUTTON = 'Sutton & Biblarz 9. baskı '


# --- 8 ---------------------------------------------------------------------
def _yapi(t, pc=20.0, d=0.150):
    s = StructuralAnalyzer().analyze_structure(
        {'chamber_pressure': pc, 'chamber_diameter': d, 'chamber_length': 0.5, 'throat_diameter': 0.03, 'nozzle_type': 'conical',
         'chamber_temperature': 3000}, material='steel_4130', actual_wall_thickness=t)
    return s['chamber_analysis'], s


INCE, KALIN = (0.003, 0.006), (0.012, 0.020)


def _cidar(t, d=0.150, pc=20.0):
    return {'P': q(1.5 * pc * 1e5, 'Pa'), 'r': q(d / 2, 'm'), 't': q(t, 'm')}


@sinama('s8_1', 1, INCE, program="structural_analysis.analyze_structure 'thin_wall_pressure_hoop_MPa'", kaynak=SUTTON + 'Denk. 15-1')
def _(k, t):
    esit(k, _cidar(t), q(_yapi(t)[0]['thin_wall_pressure_hoop_MPa'] * 1e6, 'Pa'))


@sinama('s8_1', 2, INCE, program="structural_analysis.analyze_structure 'longitudinal_stress'", kaynak=SUTTON + 'Denk. 15-1')
def _(k, t):
    esit(k, _cidar(t), q(_yapi(t)[0]['longitudinal_stress'] * 1e6, 'Pa'))


def _lame(r, a, b, p):
    """Lamé: (radyal, çevresel) gerilme."""
    A, B = p * a * a / (b * b - a * a), p * a * a * b * b / (b * b - a * a)
    return A - B / r ** 2, A + B / r ** 2


@sinama('s8_1', 3, KALIN, program='structural_analysis: σ_r = −p (kalın cidar von Mises)', kaynak='Lamé sınır koşulu; Timoshenko & Goodier Böl. 28')
def _(k, t):
    p = 3.0e6
    assert _lame(0.075 + t, 0.075, 0.075 + t, p)[0] == pytest.approx(0.0, abs=1e-6)     # dış yüzey
    esit(k, {'P': q(p, 'Pa')}, q(_lame(0.075, 0.075, 0.075 + t, p)[0], 'Pa'))


@sinama('s8_1', 4, KALIN, sinif='yeni', program="structural_analysis.analyze_structure 'lame_peak_pressure_hoop_MPa'", kaynak='Lamé; Roark 9. baskı Tablo 13.5')
def _(k, t):
    c, _s = _yapi(t)
    assert c['thin_wall_valid'] is (t / 0.075 < 0.1) is False
    assert c['pressure_hoop_stress'] == c['lame_peak_pressure_hoop_MPa']
    e = {'P': q(3.0e6, 'Pa'), 'r_o': q(0.075 + t, 'm'), 'r_i': q(0.075, 'm')}
    esit(k, e, q(c['lame_peak_pressure_hoop_MPa'] * 1e6, 'Pa'))


@sinama('s8_2', 1, INCE, program="structural_analysis.analyze_structure 'hoop_safety_factor'", kaynak='NASA SP-8025 (akmaya göre emniyet)')
def _(k, t):
    c, s = _yapi(t)
    oda = StructuralAnalyzer().materials['steel_4130']['yield_strength']
    kd = c['yield_strength_used_MPa'] * 1e6 / oda
    e = {'k_{derate}': Islev(lambda T: q(kd)), r'\sigma_{yield,\,20^\circ C}': q(oda, 'Pa'), 'T_{wall}': q(s['design_parameters']['wall_temperature_K'], 'K')}
    ak = k.deger(e, denklem=1)
    yakin(ak, q(c['yield_strength_used_MPa'] * 1e6, 'Pa'))
    esit(k, {r'\sigma_{yield}': Islev(lambda T: ak), 'T_{wall}': e['T_{wall}'], r'\sigma_{working}': q(c['hoop_stress'] * 1e6, 'Pa')}, q(c['hoop_safety_factor']))


@sinama('s8_2', 2, INCE, program="structural_analysis.analyze_structure 'hoop_stress'", kaynak='üst üste koyma; STRUCTURAL_DESIGN_PRESSURE_FACTOR = 1,5')
def _(k, t):
    from hrma.analysis.structural_analysis import STRUCTURAL_DESIGN_PRESSURE_FACTOR as f
    c, s = _yapi(t)
    pd = k.deger({'K_{design}': f, 'P_c': q(20e5, 'Pa')}, denklem=1)
    yakin(pd, q(s['design_parameters']['design_pressure'] * 1e5, 'Pa'))
    # Uç, 1,5 payı ile hedef katsayının büyüğünü alır (çarpmaz)
    for hedef in (1.0, 1.25, 1.5, 2.5):
        yakin(k.deger({'SF_{target}': q(hedef)}, denklem=2), q(max(1.0, f / hedef)))
    esit(k, {'P_{design}': pd, 'r': q(0.075, 'm'), 't': q(t, 'm'), r'\sigma_{thermal}': q(c['thermal_hoop_stress'] * 1e6, 'Pa')}, q(c['hoop_stress'] * 1e6, 'Pa'))


@sinama('s8_2', 3, INCE, program="structural_analysis.analyze_structure 'von_mises_stress'", kaynak='von Mises, düzlem gerilme')
def _(k, t):
    c, _s = _yapi(t)
    a, b = c['hoop_stress'] * 1e6, c['longitudinal_stress'] * 1e6
    esit(k, {r'\sigma_1': q(a, 'Pa'), r'\sigma_2': q(b, 'Pa')}, q(c['von_mises_stress'] * 1e6, 'Pa'))
    T = np.diag([a, b, 0.0]); s = T - np.trace(T) / 3 * np.eye(3)
    esit(k, {r'\sigma_1': q(a, 'Pa'), r'\sigma_2': q(b, 'Pa')}, q(math.sqrt(1.5 * np.sum(s * s)), 'Pa'))


@sinama('s8_3', 1, ((60.0, 'steel_4130'), (210.0, 'copper')), sinif='düzeltildi', program='structural_analysis._thermal_hoop_stress', kaynak='Timoshenko & Goodier; Roark 9. baskı Böl. 16',
        not_='eski kutu EαΔT\'ye "serbest genleşme" diyordu; serbest genleşmede gerilme sıfırdır, program EαΔT/(2(1−ν)) kullanır')
def _(k, n):
    a = StructuralAnalyzer()
    m = a.materials[n[1]]
    e = {'E': q(m['elastic_modulus'], 'Pa'), r'\alpha': q(m['thermal_expansion'], '1/K'), r'\nu': m['poisson_ratio'], r'\Delta T': q(n[0], 'K')}
    esit(k, e, q(a._thermal_hoop_stress(m, n[0])['thermal_hoop_stress'], 'Pa'))
    # bağımsız: doğrusal gradyanlı, eğilmesi tutulmuş levha: σ = EαΔT/(1−ν)·(z/t), yüzeyde z = t/2
    esit(k, e, q(m['elastic_modulus'] * m['thermal_expansion'] * n[0] / (1 - m['poisson_ratio']) * 0.5, 'Pa'))


@sinama('s8_3', 2, INCE, program="structural_analysis.analyze_structure 'hoop_stress'", kaynak='üst üste koyma')
def _(k, t):
    c, _s = _yapi(t)
    e = {r'\sigma_{pressure}': q(c['pressure_hoop_stress'] * 1e6, 'Pa'), r'\sigma_{thermal}': q(c['thermal_hoop_stress'] * 1e6, 'Pa')}
    esit(k, e, q(c['hoop_stress'] * 1e6, 'Pa'))          # program çekme yüzeyini alır: artı
    esit(k, e, q((c['pressure_hoop_stress'] - c['thermal_hoop_stress']) * 1e6, 'Pa'), pm=-1.0)


# --- 10 --------------------------------------------------------------------
@sinama('s10_1', 1, ((3.0e6, 0.02, 4.0e8, 'conical'), (7.5e6, 0.035, 2.5e8, 'bell')), sinif='düzeltildi', program='structural_analysis.nozzle_throat_wall_sizing',
        kaynak='Roark; ince cidar + gerilme yığılması', not_='eski kutuda r/t yoktu: emniyet katsayısı r/t kat (10-20) büyük çıkıyordu')
def _(k, n):
    p, r, sy, tip = n
    s = nozzle_throat_wall_sizing(p, r, sy, 4.0, tip)
    esit(k, {r'\sigma_{yield}': q(sy, 'Pa'), 't': q(s['required_throat_thickness_m'], 'm'), 'K_{stress}': s['stress_concentration_factor'],
             'P_{max}': q(p, 'Pa'), 'r': q(r, 'm')}, q(4.0))
    assert s['stress_concentration_factor'] == {'conical': 2.0, 'bell': 1.5}[tip]        # 10.1 açıklaması


@sinama('s10_1', 2, ((0.05, 0.004), (0.09, 0.006)), program='pressure_vessel.PressureVesselAnalyzer.actual_burst_pressure', kaynak='AIAA S-080 (patlama katsayısı)')
def _(k, n):
    from hrma.analysis.pressure_vessel import AIAA_BURST_FACTOR, AIAA_PROOF_FACTOR
    assert (AIAA_BURST_FACTOR, AIAA_PROOF_FACTOR) == (2.0, 1.5)
    pb = PressureVesselAnalyzer.actual_burst_pressure(4.35e8, 6.7e8, *n)
    esit(k, {'P_{burst}': q(pb, 'Pa'), 'P_{operating}': q(6e6, 'Pa')}, q(pb / 6e6))


@sinama('s10_2', 1, (0.5, 5.04, 100.0, 30000.0), program='quantity_distance.quantity_distances', kaynak='DESR 6055.09 Tablo V3.E3.T1 ve V3.E3.T2',
        not_='eski kutu yalnız D = K·W^(1/3) idi: parça mesafesi yoktu (12 kg barutta yerleşik bina 30 m)')
def _(k, w):
    # Katsayılar m ve kg cinsindendir; kutudaki not bunu yazar, sınama boyutsuz koşar.
    s = SafetyAnalyzer()._calculate_qd_requirements(w)
    v = s['inhabited_building']
    assert [s[a]['k_factor'] for a in ('personnel_facility', 'explosives_facility', 'ammunition_storage')] == [9.52, 7.14, 4.36]
    d = [k.deger({'m_{explosive}': w}, denklem=i).v for i in (1, 2)]
    parca = 381.0 if w > 204.1 else d[w >= 45.4]           # açıklamadaki geçerlilik aralığı
    assert v['fragment_distance_m'] == pytest.approx(parca, rel=1e-9)
    esit(k, {'D_{frag}': parca, 'K_{hazard}': 15.87, 'm_{explosive}': w}, q(v['distance_m']))


@sinama('s10_2', 2, ((3.0, 5.0), (40.0, 12.0)), sinif='düzeltildi', program='safety_analysis.kinney_graham_overpressure_kpa', kaynak='Kinney & Graham 1985, Böl. 5',
        not_='eski kutu K·m/D³ yalnız çok yakın alan sınırıydı ve K verilmemişti; programda o model yok')
def _(k, n):
    w, d = n
    z = k.deger({'D': q(d, 'm'), 'm_{TNT}': q(w, 'kg')}, denklem=1)
    yakin(z, q(d / w ** (1 / 3), f'm*kg^{-1 / 3}'))
    pk = kinney_graham_overpressure_kpa(z.v)
    yakin(k.deger({'P_{overpressure}': q(pk * 1e3, 'Pa'), 'P_0': q(101325.0, 'Pa')}, yan=0), q(pk / 101.325))
    esit(k, {'Z': z.v}, q(pk / 101.325))    # sabitler m/kg^(1/3)


@sinama('s10_3', 1, ((0.01, 0.002, 0.03), (0.1, 0.2, 0.05, 0.001)), kaynak='bağımsız olayların olasılığı')
def _(k, n):
    # bütün altkümeler üzerinden: en az biri arızalı
    top = sum(math.prod(p if (b >> i) & 1 else 1 - p for i, p in enumerate(n)) for b in range(1, 2 ** len(n)))
    esit(k, {'n': len(n), 'P_i': Dizi([q(p) for p in n])}, q(top))


@sinama('s10_3', 2, (1e-3, 0.4), kaynak='sabit arıza hızı: ∫₀^∞ e^(−λt) dt')
def _(k, lam):
    x = np.linspace(0, 60 / lam, 200001)
    from scipy.integrate import simpson
    esit(k, {r'\lambda': q(lam, '1/s')}, q(float(simpson(np.exp(-lam * x), x=x)), 's'), rel=1e-9)


# --- 11, 12 ------------------------------------------------------------------
@sinama('s11_1', 1, ((0.05, 0.02, 0.1), (0.2, 0.01, 0.05)), kaynak='bağımsız normal sapmaların varyans toplamı')
def _(k, n):
    var = sum(NormalDist(0, t / 3).variance for t in n)
    parca = k.denklem(0)[1].replace(r'\pm', '')
    from tests.support.formul_latex import hesapla
    yakin(hesapla(parca, {'T_1': q(n[0], 'm'), 'T_2': q(n[1], 'm'), 'T_n': q(n[2], 'm')}), q(3 * math.sqrt(var), 'm'))


@sinama('s11_1', 2, ((10.05, 9.95, 0.0125), (30.02, 29.98, 0.004)), kaynak='yeterlilik indisi tanımı (ISO 22514)')
def _(k, n):
    u, l, s = n
    cp = k.deger({'USL': q(u, 'm'), 'LSL': q(l, 'm'), r'\sigma': q(s, 'm')}).yalin()
    d = NormalDist((u + l) / 2, s)                        # merkezli süreçte dışarıda kalan pay
    assert d.cdf(l) == pytest.approx(NormalDist().cdf(-3 * cp), rel=1e-6)


@sinama('s11_2', 1, ((1.6e-6, 4e-3), (0.4e-6, 0.8e-3)), kaynak='ISO 4287 Ra tanımı')
def _(k, n):
    g, L = n                                              # genliği g olan sinüs profil: Ra = 2g/π
    y = Islev(lambda x: q(g * math.sin(2 * math.pi * 5 * x.v / L), 'm'))
    esit(k, {'L': q(L, 'm'), 'y': y}, q(2 * g / math.pi, 'm'), rel=5e-4)


tanim('s11_2', 2, r'C_f = f(\text{Re}, \frac{\varepsilon}{D}) ; \varepsilon',
      'Bağımlılık bildirimi: işlev verilmiyor (Moody çizelgesi). Boru sürtünmesi programda valve_feedline ve liquid_network içindedir.')


def _topla(bolum, sira, adlar, birimler='USD', kaynak='toplama tanımı', program=''):
    @sinama(bolum, sira, (1.0, 2.7), kaynak=kaynak, program=program)
    def _(k, carp):
        v = [carp * (137.0 + 41.0 * i ** 2) for i in range(len(adlar))]
        esit(k, {a: q(x, birimler) for a, x in zip(adlar, v)}, q(math.fsum(v), birimler))


_topla('s11_3', 1, ('C_{material}', 'C_{labor}', 'C_{overhead}', 'C_{tooling}'), program='hybrid_cost (parça ve işlem toplamı; ayrı genel gider satırı yok)')
_topla('s12_1', 1, ('C_{design}', 'C_{testing}', 'C_{tooling}', 'C_{certification}'))


@sinama('s11_3', 2, ((2.0e-4, 1.5e-8, 60 / 3600), (9.0e-4, 4.0e-8, 85 / 3600)), sinif='düzeltildi', program='hybrid_manufacturing._rough (hacim ÷ kesme debisi)', kaynak='talaş debisi tanımı',
        not_='değişken V_material yazıyordu; kaldırılan hacimdir')
def _(k, n):
    v, mrr, u = n
    assert 'V_{removed}' in k.tex[0]
    esit(k, {'V_{removed}': q(v, 'm^3'), 'MRR': q(mrr, 'm^3/s'), 'R_{labor}': q(u, 'USD/s')}, q(v / mrr * u, 'USD'))


@sinama('s12_1', 2, ((12, 3e3, 800.0, 150.0), (30, 9e3, 2.2e3, 400.0)), kaynak='toplama tanımı')
def _(k, n):
    say, a, b, c = n
    esit(k, {'N_{tests}': say, 'C_{hardware}': q(a, 'USD'), 'C_{facility}': q(b, 'USD'), 'C_{instrumentation}': q(c, 'USD')}, q(sum([a, b, c] * say), 'USD'))


@sinama('s12_2', 1, ((400.0, 1000.0, 0.105, 8), (90.0, 250.0, 0.3, 64)), kaynak='Wright öğrenme eğrisi; NASA SP-8107 (yüzde 93 eğrisi)')
def _(k, n):
    m, l, al, adet = n
    x = l
    for _i in range(int(math.log2(adet))):                # her iki katta 2^(−α)
        x *= 2 ** -al
    esit(k, {'C_{materials}': q(m, 'USD'), 'C_{labor}': q(l, 'USD'), 'Q': adet, r'\alpha': al}, q(m + x, 'USD'))


@sinama('s12_2', 2, ((0.93, 2), (0.80, 8)), sinif='düzeltildi', kaynak='NASA SP-8107: yüzde 93 eğrisi', not_='birim maliyet yerine işçilik payı: malzeme sabit olduğu için toplam maliyet oranı α vermez; açıklamadaki %10-30 da yanlıştı')
def _(k, n):
    oran, kat = n
    c1, c2 = 1000.0, 1000.0 * oran ** math.log2(kat)
    al = k.deger({'C_{labor,1}': q(c1, 'USD'), 'C_{labor,2}': q(c2, 'USD'), 'Q_1': 5.0, 'Q_2': 5.0 * kat})
    yakin(al, q(-math.log2(oran)))
    if oran == 0.93:
        assert f'{al.v:.3f}' == '0.105'                   # sayfadaki açıklama
        assert (round(100 * (1 - 2 ** -0.1)), round(100 * (1 - 2 ** -0.3))) == (7, 19)


@sinama('s12_3', 1, ((4e5, 12, 9e3), (2e6, 200, 3.1e3)), kaynak='toplama tanımı')
def _(k, n):
    d, adet, u = n
    esit(k, {'C_{dev}': q(d, 'USD'), 'Q': adet, 'C_{unit}': q(u, 'USD'), 'C_{operations}': q(5e4, 'USD'), 'C_{disposal}': q(8e3, 'USD')},
         q(d + sum([u] * adet) + 5e4 + 8e3, 'USD'))


@sinama('s12_3', 2, (((-1e6, 4e5, 4e5, 5e5), 0.08), ((-2e5, 0.0, 1.4e5, 1.4e5), 0.12)), kaynak='bugünkü değer tanımı')
def _(k, n):
    cf, r = n
    top = 0.0
    for x in reversed(cf):                                # Horner: her yıl geriye iskonto
        top = top / (1 + r) + x
    esit(k, {'n': len(cf) - 1, 'CF_t': Dizi([q(x, 'USD') for x in cf], ilk=0), 'r': r}, q(top, 'USD'))


# --- 13.4, 14.1 --------------------------------------------------------------
tanim('s13_4', 1, r'\max f(x) ; g_i(x) \leq 0 ; h_j(x) = 0', 'Problem tanımı: sayı üretmez; koşulları ikinci kutu sınanır.')


@sinama('s13_4', 2, (0, 1), kaynak='Karush–Kuhn–Tucker; λ ≥ 0 en büyükleme işaretiyle', not_='toplam indisleri ve λ_i ≥ 0, λ_i g_i = 0 koşulları eklendi')
def _(k, b):
    # max −(x−2)² − (y−1,5)²;  g1: x² + y² ≤ 1,  g2: −x ≤ 0 (etkin değil),  h: y − x/2 = 0
    from scipy.optimize import minimize
    s = minimize(lambda v: (v[0] - 2) ** 2 + (v[1] - 1.5) ** 2, [0.5, 0.2], constraints=[
        {'type': 'ineq', 'fun': lambda v: 1 - v @ v}, {'type': 'eq', 'fun': lambda v: v[1] - v[0] / 2}], tol=1e-14)
    x, y = s.x
    gf, g1, g2, h = (np.array(v) for v in ((-2 * (x - 2), -2 * (y - 1.5)), (2 * x, 2 * y), (-1.0, 0.0), (-0.5, 1.0)))
    lam, mu = np.linalg.solve(np.column_stack([g1, h]), gf)
    e = {r'\lambda_i': Dizi([q(lam), q(0.0)]), r'\nabla g_i': Dizi([q(g1[b]), q(g2[b])]), r'\mu_j': Dizi([q(mu)]), r'\nabla h_j': Dizi([q(h[b])])}
    esit(k, e, q(gf[b]), rel=1e-6, abs_=1e-6)
    assert lam > 0 and abs(mu) > 0.1 and k.denklem(1)[1] == '0' and k.denklem(2) == [r'\lambda_i g_i', '0']


@sinama('s14_1', 1, ((50.0, 2.4), (90.0, 2.8)), sinif='düzeltildi', program='visualization._surface_node_isp', kaynak=SUTTON + 'Denk. 3-33; NASA CEA',
        not_='eski üç kutu kaynaksız iki şekil işleviydi (0,15·ln…exp…, 1−0,3(…)²); programda yoktu')
def _(k, n):
    CEA = pytest.importorskip('rocketcea.cea_obj').CEA_Obj
    from hrma.constants import G_0
    from hrma.engines.cea_bridge import get_matched_expansion_isp
    from hrma.visualization.visualization import _surface_exit_pressure_bar, _surface_node_isp
    pc, of = n
    isp = _surface_node_isp('rocketcea', None, {'rp1': 100}, 'lox', of, pc)
    eps = get_matched_expansion_isp('rp1', 'lox', pc, of, _surface_exit_pressure_bar())['expansion_ratio']
    c, psi = CEA(oxName='LOX', fuelName='RP-1'), pc * 14.503773773
    cs = c.get_Cstar(psi, of) * 0.3048
    cf = c.get_PambCf(Pamb=14.695949, Pc=psi, MR=of, eps=eps)[0]      # CEA'nın kendi C_F'i
    e = {'c^*': Islev(lambda p, r: q(cs, 'm/s')), 'C_F': Islev(lambda p, r: q(cf)), 'P_c': q(pc * 1e5, 'Pa'), 'O/F': of, 'g_0': q(G_0, 'm/s^2')}
    assert k.denklem(1) == ['p_e', 'p_a']
    esit(k, e, q(isp, 's'), rel=2e-3)                                # CEA çıktısı 3-4 basamak


@pytest.mark.parametrize('b,i,nokta', kosu(__name__))
def test_kutu(b, i, nokta):
    sina(b, i, nokta)
