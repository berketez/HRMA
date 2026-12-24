"""Formüller sayfası: başarım, nozul ve yanma kutuları (1, 2, 3, 14.2, 14.5, 14.6).

Her işlev bir kutunun LaTeX'ini okuyup birimli hesaplar ve programın kendi
işleviyle ya da bağımsız türetmeyle kıyaslar. Kayıt ve bekçi:
``tests/support/formul_latex.py`` ve ``tests/test_v310_formul_sayisal.py``.
"""
import math

import pytest

from hrma.analysis.engine_transient import vandenkerckhove
from hrma.analysis.nozzle_flow_1d import (area_ratio_from_mach, ideal_thrust_coefficient,
                                          isentropic_ratios, normal_shock_relations)
from hrma.constants import G_0
from hrma.engines.nozzle_design import NozzleDesigner
from hrma.stability.chamber import cstar_from_rt
from tests.support.formul_latex import Dizi, Islev, Nicelik, boyut, esit, kosu, q, sina, sinama, tanim, yakin

SUTTON = 'Sutton & Biblarz 9. baskı '
# (γ, R [J/kgK], T_c [K], p_c, p_e, p_a [Pa]): LOX/RP-1 benzeri, N2O/HTPB benzeri
GAZ = ((1.20, 350.0, 3400.0, 7.0e6, 4.7e4, 101325.0), (1.25, 320.0, 3000.0, 2.0e6, 1.2e5, 9.0e4))


def icf(g, pe_pc, eps, pa_pc):
    return ideal_thrust_coefficient(g, pe_over_pc=pe_pc, pa_over_pc=pa_pc, expansion_ratio=eps)


def _gaz(n):
    g, r, tc, pc, pe, pa = n
    m = math.sqrt(2 / (g - 1) * ((pc / pe) ** ((g - 1) / g) - 1))
    eps, cs = area_ratio_from_mach(m, g), cstar_from_rt(r * tc, g)
    at = 1.3e-3
    md = pc * at / cs
    ve = math.sqrt(2 * g * r * tc / (g - 1) * (1 - (pe / pc) ** ((g - 1) / g)))
    e = {r'\gamma': g, 'R': q(r, 'J/kg/K'), 'T_c': q(tc, 'K'), 'p_c': q(pc, 'Pa'), 'p_e': q(pe, 'Pa'),
         'p_a': q(pa, 'Pa'), 'c^*': q(cs, 'm/s'), r'\Gamma': vandenkerckhove(g), 'A_t': q(at, 'm^2'),
         'A_e': q(eps * at, 'm^2'), r'\dot{m}': q(md, 'kg/s'), 'M_e': m, 'g_0': q(G_0, 'm/s^2'), 'C_d': 1.0}
    return e, dict(g=g, r=r, tc=tc, pc=pc, pe=pe, pa=pa, m=m, eps=eps, cs=cs, at=at, md=md, ve=ve)


# --- 1 ---------------------------------------------------------------------
@sinama('s1_1', 1, GAZ, program='nozzle_flow_1d.ideal_thrust_coefficient', kaynak=SUTTON + 'Denk. 2-5, 2-6')
def _(k, n):
    e, a = _gaz(n)
    cf = icf(a['g'], a['pe'] / a['pc'], a['eps'], a['pa'] / a['pc'])
    f = cf * a['pc'] * a['at']                     # itki programdan
    e |= {'F': q(f, 'N'), 'v_e': q(f / a['md'], 'm/s')}   # etkin egzoz hızı F/ṁ
    esit(k, e, q(cf * a['cs'] / G_0, 's'))


@sinama('s1_1', 2, GAZ, program='nozzle_flow_1d.ideal_thrust_coefficient (p_e = p_a)', kaynak=SUTTON + 'Denk. 3-30, 3-32')
def _(k, n):
    e, a = _gaz(n)
    oran = a['pe'] / a['pc']
    esit(k, e, q(a['cs'] * icf(a['g'], oran, a['eps'], oran) / G_0, 's'))


@sinama('s1_2', 1, GAZ, program='stability/chamber.cstar_from_rt', kaynak=SUTTON + 'Denk. 2-17, 3-32')
def _(k, n):
    e, a = _gaz(n)
    esit(k, e, q(a['cs'], 'm/s'))


@sinama('s1_2', 2, GAZ, program='stability/chamber.gamma_function', kaynak='NASA SP-8051 Γ tanımı')
def _(k, n):
    from hrma.stability.chamber import gamma_function
    e, a = _gaz(n)
    esit(k, e, q(a['cs'], 'm/s'))
    esit(k, e, q(gamma_function(a['g'])), denklem=1)


@sinama('s1_3', 1, GAZ, program='nozzle_flow_1d.ideal_thrust_coefficient', kaynak=SUTTON + 'Denk. 3-30')
def _(k, n):
    e, a = _gaz(n)
    cf = icf(a['g'], a['pe'] / a['pc'], a['eps'], a['pa'] / a['pc'])
    esit(k, e | {'F': q(cf * a['pc'] * a['at'], 'N')}, q(cf))


@sinama('s1_3', 2, GAZ, program='nozzle_flow_1d.ideal_thrust_coefficient (p_a = 0 ⟷ p_a)', kaynak=SUTTON + 'Denk. 3-30')
def _(k, n):
    e, a = _gaz(n)
    vak, cf = (icf(a['g'], a['pe'] / a['pc'], a['eps'], p) for p in (0.0, a['pa'] / a['pc']))
    esit(k, e | {'C_{F,vac}': vak}, q(cf))


@sinama('s1_4', 1, ((900.0, 12.0), (5.0e4, 80.0)), kaynak=SUTTON + 'Denk. 2-1')
def _(k, n):
    f0, tb = n                                     # F = F0 sin²(πt/t_b): ortalama F0/2
    egri = Islev(lambda t: q(f0 * math.sin(math.pi * t.v / tb) ** 2, 'N'))
    esit(k, {'F': egri, 't_b': q(tb, 's'), r'\bar{F}': q(f0 / 2, 'N')}, q(f0 * tb / 2, 'N*s'), rel=1e-9)


@sinama('s1_4', 2, ((210.0, 14.0), (330.0, 5200.0)), kaynak=SUTTON + 'Denk. 2-4')
def _(k, n):
    isp, m = n
    esit(k, {'I_{sp}': q(isp, 's'), 'g_0': q(G_0, 'm/s^2'), 'm_{prop}': q(m, 'kg')}, q(isp * G_0 * m, 'N*s'))


@sinama('s1_4', 3, ((14.0, 1.4), (5200.0, 61.0)), kaynak='kütle dengesi: m = ∫ṁ dt')
def _(k, n):
    m, md = n
    esit(k, {'m_{prop}': q(m, 'kg'), r'\dot{m}_{avg}': q(md, 'kg/s')}, q(m / md, 's'))


@sinama('s1_5', 1, GAZ, program='engine_transient.vandenkerckhove', kaynak=SUTTON + 'Denk. 3-23, 3-24')
def _(k, n):
    e, a = _gaz(n)
    t, p, ro = isentropic_ratios(1.0, a['g'])
    e |= {r'\rho^*': q(ro * a['pc'] / a['r'] / a['tc'], 'kg/m^3'), 'a^*': q(math.sqrt(a['g'] * a['r'] * t * a['tc']), 'm/s')}
    esit(k, e, q(a['md'], 'kg/s'))


@sinama('s1_5', 2, GAZ, program='nozzle_flow_1d.isentropic_ratios(M=1)', kaynak=SUTTON + 'Denk. 3-21')
def _(k, n):
    e, a = _gaz(n)
    esit(k, e, q(isentropic_ratios(1.0, a['g'])[2] * a['pc'] / (a['r'] * a['tc']), 'kg/m^3'))


@sinama('s1_5', 3, GAZ, program='engine_transient.nozzle_mass_flow (boğulmuş)', kaynak=SUTTON + 'Denk. 3-24')
def _(k, n):
    from hrma.analysis.engine_transient import nozzle_mass_flow
    e, a = _gaz(n)
    esit(k, e | {'C_d': 0.98}, q(0.98 * nozzle_mass_flow(a['pc'], a['r'] * a['tc'], a['g'], a['at'], 0.0), 'kg/s'))


# --- 2 ---------------------------------------------------------------------
@sinama('s2_1', 1, GAZ, program='nozzle_flow_1d.area_ratio_from_mach', kaynak=SUTTON + 'Denk. 3-14')
def _(k, n):
    e, a = _gaz(n)
    esit(k, e, q(a['eps']))


@sinama('s2_1', 2, GAZ, program='nozzle_flow_1d.isentropic_ratios', kaynak=SUTTON + 'Denk. 3-13')
def _(k, n):
    e, a = _gaz(n)
    esit(k, e, q(isentropic_ratios(a['m'], a['g'])[1]))
    esit(k, e, q(a['pe'] / a['pc']), yan=0)


KONI = ((0.02, 10.0, 15.0), (0.06, 45.0, 12.0))


def _koni(n):
    rt, eps, der = n
    return {'R_t': q(rt, 'm'), 'R_e': q(rt * math.sqrt(eps), 'm'), r'\varepsilon': eps, r'\alpha': math.radians(der)}


@sinama('s2_2', 1, KONI, program='nozzle_design.NozzleDesigner._design_conical_nozzle', kaynak=SUTTON + 'Böl. 3.4')
def _(k, n):
    e = _koni(n)
    rt, eps, der = n
    boy = NozzleDesigner()._design_conical_nozzle(2 * rt, 2 * rt * math.sqrt(eps), eps)['divergent']['length'] / 1000  # mm
    if der == 15.0:                                # programın yarı açısı 15°
        esit(k, e, q(boy, 'm'))
    r1, r2 = rt, rt * math.sqrt(eps)               # dik üçgen: tan α = Δr/L
    esit(k, e, q((r2 - r1) * math.cos(math.radians(der)) / math.sin(math.radians(der)), 'm'))


@sinama('s2_2', 2, KONI, kaynak='2.2 birinci kutunun R_t ile bölünmesi')
def _(k, n):
    e = _koni(n)
    rt, eps, der = n
    boy = rt * (math.sqrt(eps) - 1) / math.tan(math.radians(der))
    esit(k, e | {'L_{con}': q(boy, 'm')}, q(boy / rt))


@sinama('s2_3', 1, ((0.02, 10.0), (0.05, 40.0)), sinif='düzeltildi',
        program='nozzle_design.NozzleDesigner._design_bell_nozzle', kaynak='NASA SP-125 Denk. 4-7, s. 90',
        not_='eski kutu boğaz yayını atlıyordu; yay R₁ = 1,5 R_t')
def _(k, n):
    rt, eps = n
    boy = NozzleDesigner()._design_bell_nozzle(2 * rt, 2 * rt * math.sqrt(eps), eps)['divergent']['length'] / 1000  # mm
    e = _koni((rt, eps, 15.0)) | {'R_1': q(1.5 * rt, 'm')}
    esit(k, e, q(boy, 'm'))
    esit(k, e, q(1.5 * rt, 'm'), denklem=1)


@sinama('s2_3', 2, (2.0, 3.6), sinif='düzeltildi', kaynak='NACA Report 1135, Mach açısı tanımı',
        not_='eski kutu Mach açısına θ_n (duvar açısı) diyordu; duvar açıları Rao çizelgesinden')
def _(k, m):
    assert k.denklem(0)[0] == r'\mu_e', 'Mach açısı duvar açısı θ_n değildir'
    # Mach konisi: ses dalgası a·t yarıçaplı küre, kaynak V·t uzakta → sin μ = a/V
    esit(k, {'M_e': m}, q(math.atan2(1.0, math.sqrt(m * m - 1.0))))


@sinama('s2_4', 1, GAZ, sinif='düzeltildi', program='nozzle_design.NozzleDesigner.lambda_from_angle',
        kaynak=SUTTON + 'Denk. 3-34 (s. 75: λ yalnız momentum terimine)',
        not_='eski kutu λ\'yı bütün C_F oranı diye yazıyordu; p_e ≠ p_a iken yanlış')
def _(k, n):
    e, a = _gaz(n)
    lam = NozzleDesigner.lambda_from_angle(15.0)
    esit(k, {r'\alpha': math.radians(15.0)}, q(lam), denklem=1)
    pr = a['pe'] / a['pc']
    mom = icf(a['g'], pr, a['eps'], pr)
    basinc = icf(a['g'], pr, a['eps'], a['pa'] / a['pc']) - mom
    esit(k, e | {r'\lambda_{div}': lam, 'C_{F,mom}': mom}, q(lam * mom + basinc))


@sinama('s2_4', 2, (10.0, 50.0), sinif='düzeltildi',
        program="nozzle_design.NozzleDesigner.divergence_efficiency_from_expansion('bell')",
        kaynak=SUTTON + 'Denk. 3-34', not_='eski kutu sabit 0,98 yazıyordu')
def _(k, eps):
    _, te, _ = NozzleDesigner._rao_bell_angles(eps)
    assert te == {10.0: 14.0, 50.0: 9.0}[eps]      # 2.3 notundaki iki açı
    esit(k, {r'\theta_e': math.radians(te)}, q(NozzleDesigner.divergence_efficiency_from_expansion('bell', eps)))


@sinama('s2_5', 1, (1.15, 1.3), program='nozzle_flow_1d.area_ratio_from_mach (en küçük alan)', kaynak=SUTTON + 'Böl. 3.3')
def _(k, g):
    m = k.deger({}).v
    a0 = area_ratio_from_mach(m, g)
    assert a0 == pytest.approx(1.0, abs=1e-12)
    assert a0 < area_ratio_from_mach(m * 1.01, g) and a0 < area_ratio_from_mach(m * 0.99, g)


@sinama('s2_5', 2, (1.15, 1.35), program='nozzle_flow_1d.isentropic_ratios(M=1)', kaynak=SUTTON + 'Denk. 3-20, 3-22')
def _(k, g):
    t, p, _ = isentropic_ratios(1.0, g)
    e = {r'\gamma': g, 'T_t': q(t * 3000, 'K'), 'T_c': q(3000.0, 'K'), 'p_t': q(p * 5e6, 'Pa'), 'p_c': q(5e6, 'Pa')}
    for yan in (0, 1):
        esit(k, e, q(t), yan=yan)
        esit(k, e, q(p), denklem=1, yan=yan)


@sinama('s2_5', 3, GAZ, program='acoustic_modes.sound_speed', kaynak=SUTTON + 'Denk. 3-10')
def _(k, n):
    from hrma.analysis.acoustic_modes import sound_speed
    e, a = _gaz(n)
    tt = isentropic_ratios(1.0, a['g'])[0] * a['tc']
    esit(k, e | {'T_t': q(tt, 'K')}, q(sound_speed(a['g'], a['r'], tt), 'm/s'))


@sinama('s2_6', 1, GAZ, program='enerji dengesi: v = M·√(γRT_e)', kaynak=SUTTON + 'Denk. 3-15b')
@sinama('s2_6', 2, GAZ, program='enerji dengesi: v = M·√(γRT_e)', kaynak=SUTTON + 'Denk. 3-15b, 3-32')
def _(k, n):
    e, a = _gaz(n)
    te = isentropic_ratios(a['m'], a['g'])[0] * a['tc']
    esit(k, e, q(a['m'] * math.sqrt(a['g'] * a['r'] * te), 'm/s'))


# --- 3 ---------------------------------------------------------------------
tanim('s3_1', 1, r'\nu_F F + \nu_O O \rightarrow \nu_P P',
      'Tepkime şeması: sayı üretmez; katsayıların denkliği 3.5 ikinci kutuda (Σν·M = 0) sınanır.')


@sinama('s3_2', 1, ((7.4, 2.9), (6.0, 1.0)), program='hybrid.json mdot_ox/mdot_f', kaynak=SUTTON + 'Denk. 6-1')
def _(k, n):
    esit(k, {r'\dot{m}_o': q(n[0], 'kg/s'), r'\dot{m}_f': q(n[1], 'kg/s')}, q(n[0] / n[1]))


@sinama('s3_2', 2, ((7.0, 8.67), (2.56, 3.40)), sinif='düzeltildi',
        program="combustion_analysis.py 'equivalence_ratio': of_stoich / of_ratio",
        kaynak='NASA RP-1311 I, Denk. 9.19 (φ)', not_='eski kutu tersini (O/F ÷ stokiyometrik) yazıyor, yine eşdeğerlik oranı diyordu')
def _(k, n):
    of, st = n
    fi = k.deger({'O/F': of, '(O/F)_{stoic}'.replace('(O/F)', 'O/F'): st}).v
    # yakıt/oksitleyici oranının stokiyometrik değere oranı; > 1 yakıtça zengin
    assert fi == pytest.approx((1 / of) / (1 / st), rel=1e-12) and fi > 1.0


def _kantera():
    ct = pytest.importorskip('cantera')
    return ct.Solution('gri30.yaml')


#: (girenler, ürünler) mol; tam yanma, ayrışma yok (3000 K altında kalan karışımlar)
YANMA = (({'CH4': 1, 'O2': 2, 'N2': 7.52}, {'CO2': 1, 'H2O': 2, 'N2': 7.52}),
         ({'H2': 2, 'O2': 1, 'N2': 3.76}, {'H2O': 2, 'N2': 3.76}))


@sinama('s3_3', 1, YANMA, sinif='düzeltildi', program='bağımsız: Cantera HP, donmuş ürün',
        kaynak='NASA RP-1311 I, Böl. 4.1 (atanmış entalpi)', not_='eski kutu T_ref terimini atlıyordu: 298 K düşük')
def _(k, n):
    gir, urun = n
    gas = _kantera()
    gas.TPX = 298.15, 101325.0, gir
    h = gas.enthalpy_mass
    gas.TPX = 1500.0, 101325.0, urun
    gas.HP = h, 101325.0                           # bileşim sabit: donmuş
    tc = gas.T
    st = lambda s: gas.species(s).thermo
    cp = [(st(s).h(tc) - st(s).h(298.15)) / (tc - 298.15) / 1000 for s in urun]
    e = {'T_{ref}': q(298.15, 'K'), 'C_{p,j}': Dizi([q(c, 'J/mol/K') for c in cp]),
         'n_i': Dizi([q(v) for v in gir.values()]), 'n_j': Dizi([q(v) for v in urun.values()]),
         r'\Delta H^0_{f,i}': Dizi([q(st(s).h(298.15) / 1000, 'J/mol') for s in gir]),
         r'\Delta H^0_{f,j}': Dizi([q(st(s).h(298.15) / 1000, 'J/mol') for s in urun])}
    assert 2000 < tc < 2700 and all(30 < c < 57 for c in cp)
    esit(k, e, q(tc, 'K'), rel=1e-6)


@sinama('s3_3', 2, YANMA, sinif='düzeltildi', program='bağımsız: Cantera HP, donmuş ürün',
        kaynak='enerji dengesi', not_='eski kutuda Q [J/kg] ile ṁ birlikteydi: boyut uymuyordu')
def _(k, n):
    gir, urun = n
    gas = _kantera()
    gas.TPX = 298.15, 101325.0, gir
    h, y = gas.enthalpy_mass, sum(gas[s].Y[0] for s in ('CH4', 'H2'))
    gas.TPX = 298.15, 101325.0, urun
    isi = (h - gas.enthalpy_mass) / y              # kg yakıt başına alt ısıl değer
    assert 8e6 < isi < 1.2e8                       # sayfadaki aralık 8-120 MJ/kg
    h0 = gas.enthalpy_mass
    gas.HP = h, 101325.0
    e = {'T_0': q(298.15, 'K'), r'\dot{m}_f': q(3.0 * y, 'kg/s'), r'\dot{m}': q(3.0, 'kg/s'),
         'Q_{combustion}': q(isi, 'J/kg'), 'C_p': q((h - h0) / (gas.T - 298.15), 'J/kg/K')}
    esit(k, e, q(gas.T, 'K'), rel=1e-9)


@sinama('s3_3', 3, (278.15, 298.15), program='oxidizer_inlet.n2o_inlet_state', kaynak='NASA RP-1311 I, Böl. 4.1; Lemmon & Span 2006')
def _(k, t):
    pytest.importorskip('CoolProp')
    from CoolProp.CoolProp import PropsSI

    from hrma.engines import oxidizer_inlet as oi
    d = oi.n2o_inlet_state(t)
    g = d['gas_reference_formation_enthalpy_kJ_mol'] * 1e3
    e = {r'\Delta H^0_{f,\,g}': Islev(lambda _t: q(g, 'J/mol')),
         'h_{ig}': Islev(lambda _t: q(oi.n2o_ideal_gas_molar_enthalpy_ref_j_mol(), 'J/mol')),
         r'h_{sat,\,l}': Islev(lambda x: q(PropsSI('Hmolar', 'T', x.v, 'Q', 0, oi.COOLPROP_N2O_FLUID), 'J/mol')),
         'T': q(t, 'K')}
    tex = k.denklem(0)[1].replace(r'298.15\,\mathrm{K}', '298.15')
    from tests.support.formul_latex import hesapla
    yakin(hesapla(tex, e), q(d['formation_enthalpy_kJ_mol'] * 1e3, 'J/mol'), 1e-9)


@sinama('s3_4', 1, ((1423.47, 1599.40), (1738.30, 1792.06)), program="motor.c_star_efficiency.eta_c_star", kaynak=SUTTON + 'Denk. 2-17 (c* oranı)')
def _(k, n):
    esit(k, {'c^*_{actual}': q(n[0], 'm/s'), 'c^*_{theoretical}': q(n[1], 'm/s')}, q(n[0] / n[1]))


SICAK = ((2700.0, 3300.0), (2950.0, 3000.0))


@sinama('s3_4', 2, SICAK, program='stability/chamber.cstar_from_rt oranı', kaynak=SUTTON + 'Denk. 3-32 (c* ∝ √T_c)')
def _(k, n):
    ta, tad = n
    p = k.denklem(0)
    assert len(p) == 3 and p[2] == '1' and r'\leq 1' in k.tex[0]
    esit(k, {'T_{c,actual}': q(ta, 'K'), 'T_{c,adiabatic}': q(tad, 'K')},
         q(cstar_from_rt(350 * ta, 1.2) / cstar_from_rt(350 * tad, 1.2)), yan=1)


@sinama('s3_5', 1, (2500.0, 3200.0), program='bağımsız: Cantera denge bileşimi', kaynak='NASA RP-1311 I, Böl. 2.3')
def _(k, t):
    gas = _kantera()                               # 2H2 + O2 = 2H2O, denge bileşiminden
    gas.TPX = t, 3e6, {'H2': 2.2, 'O2': 1}
    gas.equilibrate('TP')
    ad, nu = ('H2', 'O2', 'H2O'), (-2, -1, 2)
    dg = sum(n * (gas.species(s).thermo.h(t) - t * gas.species(s).thermo.s(t)) for s, n in zip(ad, nu)) / 1000
    e = {'P_i': Dizi([q(gas[s].X[0] * gas.P, 'Pa') for s in ad]), 'P^0': q(gas.reference_pressure, 'Pa'),
         r'\nu_i': Dizi([q(x) for x in nu]), r'\Delta G^0': q(dg, 'J/mol'), 'R_u': q(8.31446261815324, 'J/mol/K'), 'T': q(t, 'K')}
    esit(k, e, q(math.exp(-dg / 8.31446261815324 / t)), rel=1e-5)


@sinama('s3_5', 2, (((-2, -1, 2), (2.01588, 31.9988, 18.01528)), ((-1, -2, 1, 2), (16.04246, 31.9988, 44.0095, 18.01528))),
        kaynak='kütle korunumu (Lavoisier)')
def _(k, n):
    nu, m = n
    yakin(k.deger({r'\nu_i': Dizi([q(x) for x in nu]), 'M_i': Dizi([q(x / 1000, 'kg/mol') for x in m])}, yan=0),
          Nicelik(k.deger({}).v, boyut('kg/mol')), abs_=1e-9)


# --- 14.2, 14.5, 14.6 -------------------------------------------------------
@sinama('s14_2', 1, ((1.4, 0.4), (1.2, 3.1)), program='nozzle_flow_1d.area_ratio_from_mach', kaynak='NACA Report 1135')
def _(k, n):
    ar = area_ratio_from_mach(n[1], n[0])
    for yan in (0, 1):
        esit(k, {r'\gamma': n[0], 'M': n[1], 'A': q(ar * 2e-3, 'm^2'), 'A^*': q(2e-3, 'm^2')}, q(ar), yan=yan)


@sinama('s14_2', 2, GAZ, program='nozzle_design.NozzleDesigner.mach_from_pressure_ratio', kaynak='NACA Report 1135')
def _(k, n):
    _e, a = _gaz(n)
    m = k.deger({r'\gamma': a['g'], 'P_c': q(a['pc'], 'Pa'), 'P_e': q(a['pe'], 'Pa')})
    yakin(q(isentropic_ratios(m.yalin(), a['g'])[1]), q(a['pe'] / a['pc']))


@sinama('s14_2', 3, ((1.4, 1.5), (1.25, 3.0)), program='nozzle_flow_1d.normal_shock_relations', kaynak='NACA Report 1135 Denk. 93-99')
def _(k, n):
    esit(k, {r'\gamma': n[0], 'M_1': n[1]}, q(normal_shock_relations(n[1], n[0])[0]))


BAS = ((4.0e5, 3.0e4, 1.1e5), (9.0e5, 1.2e4, 2.6e5))


@sinama('s14_5', 1, BAS, kaynak='momentum dengesinin toplam yazımı (Shapiro, etki katsayıları)')
def _(k, n):
    a = ('injection', 'acceleration', 'friction')
    esit(k, {rf'\Delta P_{{{x}}}': q(v, 'Pa') for x, v in zip(a, n)}, q(math.fsum(n), 'Pa'))


@sinama('s14_5', 2, ((1000.0, 2.0e6, 0.75), (1140.0, 1.1e6, 0.65)), program='injector_design.spi_mass_flow (K = 1/C_d²)',
        kaynak='NASA SP-125 Böl. 4; ' + SUTTON + 'Böl. 8')
def _(k, n):
    from hrma.engines.injector_design import spi_mass_flow
    ro, dp, cd = n
    v = spi_mass_flow(cd, 1e-4, ro, dp) / ro / 1e-4        # delik alanına göre ortalama hız
    esit(k, {r'\rho': q(ro, 'kg/m^3'), 'V': q(v, 'm/s'), 'K_{loss}': 1 / cd ** 2}, q(dp, 'Pa'))


@sinama('s14_5', 3, ((3.0, 40.0, 90.0), (6.5, 120.0, 310.0)), program='bağımsız: sabit kesitte momentum P + ρV²', kaynak='NACA Report 1135; Rayleigh akışı')
def _(k, n):
    ro, v1, v2 = n
    ro2 = ro * v1 / v2
    esit(k, {r'\rho': q(ro, 'kg/m^3'), 'V': q(v1, 'm/s'), 'V_1': q(v1, 'm/s'), 'V_2': q(v2, 'm/s')},
         q(ro2 * v2 ** 2 - ro * v1 ** 2, 'Pa'))


@sinama('s14_6', 1, ((0.97, 0.98, 0.995, 0.96), (0.89, 0.985, 0.99, 0.93)),
        program="liquid.json efficiency_breakdown ('multiplicatively')", kaynak=SUTTON + 'Böl. 3.5')
def _(k, n):
    ad = ('combustion', 'nozzle', 'kinetic', 'mixing')
    esit(k, {rf'\eta_{{{a}}}': v for a, v in zip(ad, n)}, q(math.prod(n)))


@sinama('s14_6', 2, SICAK, sinif='düzeltildi', program='stability/chamber.cstar_from_rt oranı', kaynak=SUTTON + 'Denk. 2-17, 3-32',
        not_='eski kutu T/T_ad yazıyordu; 3.4 ile çelişiyordu (c* ∝ √T)')
def _(k, n):
    ta, tad = n
    c = [cstar_from_rt(350 * t, 1.2) for t in n]
    esit(k, {'T_{actual}': q(ta, 'K'), 'T_{adiabatic}': q(tad, 'K'), 'c^*_{actual}': q(c[0], 'm/s'), 'c^*_{ideal}': q(c[1], 'm/s')},
         q(c[0] / c[1]))


@sinama('s14_6', 3, ((0.06, 1.62), (0.11, 1.45)), kaynak=SUTTON + 'Böl. 3.5: ζ_F = C_F,gerçek/C_F,ideal')
def _(k, n):
    kayip, cf = n
    esit(k, {'K_{losses}': kayip, 'C_f': cf}, q((cf - kayip) / cf))


@pytest.mark.parametrize('b,i,nokta', kosu(__name__))
def test_kutu(b, i, nokta):
    sina(b, i, nokta)
