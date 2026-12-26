"""Formüller sayfasının bekçisi: HER kutu ya sayıyla sınanır ya da gerekçeli tanımdır.

Sınamalar bölümlere göre beş dosyadadır (``test_v310_formul_{akis,kati_hibrit,
sivi_ucus,yapi,yeni_ucus}.py``); her biri kutunun LaTeX'ini okuyup birimli hesaplar ve
programla ya da bağımsız türetmeyle kıyaslar. Bu dosya:

* sayfa ⟷ kayıt eşliğini sayar (yeni kutu sınanmadan eklenirse kırmızı);
* düzeltilen kutuların ESKİ metninde sınamanın kırmızı olduğunu gösterir;
* her kutuyu kendiliğinden bozar: sınama bozuk metni yakalamıyorsa kutuyu okumuyordur.
"""
import re
import warnings

import pytest

from tests import (test_v310_formul_akis, test_v310_formul_kati_hibrit,  # noqa: F401  kayıt için
                   test_v310_formul_sivi_ucus, test_v310_formul_yapi,
                   test_v310_formul_yeni_ucus)
from tests.support.formul_latex import KAYIT, SAYFA, Kutu, bozmalar, sayfa_kutulari

#: 3.0.7'de ve 3.1.0 tabanında (6c9bb48dc) yazan, bu denetimde yanlış bulunan metinler.
ESKI = {
    ('s2_3', 1): r'L_{bell} = 0.8 L_{con}',
    ('s2_3', 2): r'\theta_n = \arcsin\left(\frac{1}{M_e}\right)',
    ('s2_4', 1): r'\eta_{nozzle} = \frac{C_{F,actual}}{C_{F,ideal}} = \frac{1 + \cos(\alpha)}{2}',
    ('s2_4', 2): r'\eta_{nozzle} = 0.98',
    ('s3_2', 2): r'r = \frac{O/F}{(O/F)_{stoic}}',
    ('s3_3', 1): r'T_c = \frac{\sum n_i \, \Delta H^0_{f,\,reactants} - \sum n_j \, \Delta H^0_{f,\,products}}{\sum n_j \, C_{p,j}}',
    ('s3_3', 2): r'T_{flame} = T_0 + \frac{Q_{combustion}}{\dot{m} C_p}',
    ('s4_1', 2): r'\dot{r} = a_0 P_c^n \exp\left(-\frac{E_a}{RT_s}\right)',
    ('s4_2', 1): r'A_b(t) = A_{b0} + \alpha \cdot \dot{r} \cdot t',
    ('s5_2', 3): r'NPSH_r = \frac{v_1^2}{2g} + \frac{P_1 - P_{vapor}}{\rho g}',
    ('s5_3', 1): r'q = h(T_{gas} - T_{wall})',
    ('s8_3', 1): r'\sigma_{thermal} = E \alpha \Delta T',
    ('s9_3', 3): r'\Delta v_{steering} = \int_0^{t_{burn}} |\dot{\theta}| v dt',
    ('s10_1', 1): r'SF = \frac{\sigma_{yield}}{P_{max} \cdot K_{stress}}',
    ('s10_2', 2): r'P_{overpressure} = \frac{K_{blast}}{D^3} \cdot m_{TNT}',
    ('s11_3', 2): r'C_{machining} = \frac{V_{material}}{MRR} \cdot R_{labor}',
    ('s12_2', 2): r'\alpha = \frac{\ln(C_2/C_1)}{\ln(Q_1/Q_2)}',
    ('s13_1', 2): r'\alpha = \frac{1}{2\omega_n} \frac{d\omega_n}{dt}',
    ('s13_2', 3): r'\eta_{2-phase} = \eta_{gas} \cdot \left(1 - \frac{\phi}{1+\phi} \cdot \frac{1-\xi}{\xi^2}\right)',
    ('s13_3', 1): r'\frac{dp_c}{dt} = \frac{\gamma R T_c}{V_c} \left(\dot{m}_{gen} - \dot{m}_{nozzle}\right)',
    ('s13_3', 2): r'\tau_{response} = \frac{V_c}{A_t c^*}',
    ('s14_1', 1): r'I_{sp}(P_c, O/F) = I_{sp,base} \cdot f_{pressure}(P_c) \cdot f_{mixture}(O/F)',
    ('s14_3', 1): r'q_w(x,t) = q_{base} \cdot f_{axial}(x) \cdot f_{temporal}(t)',
    ('s14_3', 2): r'f_{axial}(x) = 1 + 2\exp\left(-\frac{(x-x_{throat})^2}{L_{ref}^2}\right)',
    ('s14_3', 3): r'f_{temporal}(t) = \left(1 + 0.5(1-e^{-t/\tau})\right)',
    ('s14_4', 3): r'\alpha_{growth} = \frac{\gamma-1}{2c} \frac{dq/dt}{q/T}',
    ('s14_6', 2): r'\eta_{combustion} = 1 - \frac{T_{adiabatic} - T_{actual}}{T_{adiabatic}}',
}

#: Bozulsa da sonucu değiştirmeyen yerler (elle bakıldı): (bölüm, sıra) → bozma adları.
ESDEGER = {
    ('s3_5', 2): ('iki kat',),                             # 0 · 2 = 0
    ('s9_4', 2): ('işaret@55',),                           # üç noktanın önündeki işaret
    ('s10_3', 2): ('iki kat',),                            # ikinci parça yalnız λ simgesi
    ('s11_1', 1): ('işaret@43',),                          # üç noktanın önündeki işaret
}

SAYISAL = sorted(k for k, v in KAYIT.items() if v.f is not None)
TANIM = sorted(k for k, v in KAYIT.items() if v.f is None)


def _kos(kutu):
    """Kayıtlı sınamayı verilen (belki bozuk) kutuda bütün noktalarda koşar."""
    kayit = KAYIT[kutu.bolum, kutu.sira]
    for n in kayit.noktalar:
        kayit.f(kutu, n)


def _kirmizi(kutu):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        try:
            _kos(kutu)
        except Exception:                                  # noqa: BLE001  sınama kırmızı
            return True
    return False


def _eksik_fazla(metin=None):
    sayfa = {(k.bolum, k.sira) for k in sayfa_kutulari(metin)}
    return sayfa - set(KAYIT), set(KAYIT) - sayfa


def test_her_kutu_kayitli():
    eksik, fazla = _eksik_fazla()
    assert not eksik, f'sınanmayan kutu: {sorted(eksik)} — sinama() ya da tanim() ile kaydet'
    assert not fazla, f'sayfada olmayan kayıt: {sorted(fazla)}'
    ham = re.sub(r'<!--.*?-->', '', SAYFA.read_text(encoding='utf-8'), flags=re.S)
    assert len(re.findall(r'class="formula-box', ham)) == len(KAYIT) == len(SAYISAL) + len(TANIM)


def test_yeni_kutu_bekciyi_kirmizi_yapar():
    """Ortaya, sona ve yeni bölüme eklenen kutu: üçü de sayılır."""
    s = SAYFA.read_text(encoding='utf-8')
    kutu = '<div class="formula-box">\n $x = y$\n </div>\n'
    for isaret in ('<h3 data-i18n="fx.s2_1.h"', '<h3 data-i18n="fx.s7_2.h"', '<!-- Footer -->'):
        i = s.index(isaret)
        assert _eksik_fazla(s[:i] + kutu + s[i:])[0]
    i = s.index('<!-- Footer -->')
    assert _eksik_fazla(s[:i] + '<h3 data-i18n="fx.s15_1.h">15.1</h3>\n' + kutu + s[i:])[0] == {('s15_1', 1)}


@pytest.mark.parametrize('b,i', TANIM)
def test_tanim_kutusunun_metni(b, i):
    """Sayısal karşılığı olmayan kutu: metni değişirse kayıt yeniden düşünülür."""
    k = {(x.bolum, x.sira): x for x in sayfa_kutulari()}[b, i]
    assert k.yalin == KAYIT[b, i].metin, KAYIT[b, i].not_


def test_duzeltilenlerin_listesi_tam():
    assert {k for k, v in KAYIT.items() if v.sinif == 'düzeltildi'} == set(ESKI)


@pytest.mark.parametrize('b,i', sorted(ESKI))
def test_eski_metin_kirmizi(b, i):
    assert _kirmizi(Kutu(b, i, f'${ESKI[b, i]}$')), f'{b}#{i}: sınama yanlış metni geçiriyor'


@pytest.mark.parametrize('b,i', SAYISAL)
def test_bozulan_kutu_kirmizi(b, i):
    k = {(x.bolum, x.sira): x for x in sayfa_kutulari()}[b, i]
    kacan = [ad for ad, ham in bozmalar(k.ham) if not _kirmizi(Kutu(b, i, ham))]
    assert set(kacan) <= set(ESDEGER.get((b, i), ())), f'{b}#{i} yakalanmayan bozma: {kacan} ({k.yalin})'


def test_latex_tasiyan_ceviri_notu_yeniden_diziliyor():
    """i18n düz metin yazınca 5.3 notundaki $…$ ham kalıyordu (8 bakışın 6'sında görüldü).

    LaTeX taşıyan çeviri düğümü ``data-i18n-html`` olmalı; sayfa onu MathJax
    hazır olunca, açılışta ve dil değişince yeniden dizmeli.
    """
    s = SAYFA.read_text(encoding='utf-8')
    dugum = re.findall(r'<(\w+)\b([^>]*\bdata-i18n="fx\.[^"]+"[^>]*)>(.*?)</\1>', s, re.S)
    assert len(dugum) > 500
    latexli = [oz for _t, oz, ic in dugum if re.search(r'\$[^$<]*\\[^$]*\$', ic) and 'formula-box' not in ic]
    assert latexli and all('data-i18n-html' in oz for oz in latexli), latexli
    assert 'defaultPageReady().then(window.hrmaTypesetNotes)' in s
    assert 'onChange(function () { syncTitle(); syncDecimals(); window.hrmaTypesetNotes(); })' in s
