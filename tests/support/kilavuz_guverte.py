"""Kılavuzun eski sayfa bölümündeki (``sec:guverte``) ölçülmüş sayılar (V310/H11).

``kilavuz_sayilari.py`` dört örnek bölümünün cümlelerini bağlar; bu modül aynı
araçla güverte bölümünün kalanını bağlar: tank tablosunun yoğunluk ve doluluğu
ile yanma kararlılığı örneği. Örnekler artık kayıtlı örnek motordandır (eski
metin 60 bar'lık, gövdesi kayıtlı olmayan bir motoru anlatıyordu).

``sahipsiz`` bölümde ne bir kalıba, ne formdan üretilen tabloya, ne de
``SABIT``e ait sayı bırakır. ``docs/user_guide/guverte_sayilari.py`` metni yeniler.
"""
import math
import re

from tests.support import kilavuz_sayilari as K

ETIKET = 'sec:guverte'

#: (bölüm, Türkçe kalıp, İngilizce kalıp); ``K.SATIR`` ile aynı biçim
SATIR = (
    (ETIKET, r"kg LOX, <g.rho:2>~kg/m\textsuperscript{3}, doluluk <g.dol:4>,",
     r"kg LOX, <g.rho:2>~kg/m\textsuperscript{3}, fill <g.dol:4>,"),
    (ETIKET, r"hat ataleti yokken <g.chug0:1>~Hz ve büyüme oranı $-$<g.sonum0:1>~1/s, motorun <g.hat:1>~m'lik oksitleyici hattıyla <g.chug1:1>~Hz ve $-$<g.sonum1:1>~1/s",
     r"<g.chug0:1>~Hz and growth rate $-$<g.sonum0:1>~1/s without line inertance, <g.chug1:1>~Hz and $-$<g.sonum1:1>~1/s with the <g.hat:1>~m oxidizer line of the engine"),
)

#: Bölümde hesaptan gelmeyen sayılar ve nereden geldikleri. İki dilde ortaktır.
SABIT = {
    'standart, kitap ve biçim adı': '8 14 33 420 1.40 3.2 080 5012 5020 6055.09 8009 8073 2000 32 256 6061 5',
    'tehlike bölümü adı (HD 1.1)': '1.1',
    'model ve yük durumu adı (1B, 3B, 6-DOF, 1 g, RP-1, F-1)': '1 3 6',
    'puan ve matris ölçeği (1--5, 5×5)': '1 5',
    'panel varsayılanı: 8 × M8, sınıf 8.8': '8 8.8',
    'form ve dosya sınırı': '32 16 60',
    'örnek dosyanın burun yönü': '0,0,1 0.0.1',
    'bağıntının kendi bandı: ön yük saçılımı, perde sönümü, doğrusal aerodinamik': '25 2 15',
    'koddaki sabit (``KOD``)': '1.05 1.67 1.20 180 340 0.35 1.5 293.15 1.2 10 200 1000 3000 11 29 30 0.005'
                              ' 0.995 0.2 9.80665',
}


def KOD():
    """Bölümde geçen ve koddan okunabilen sabitler: ``{yazım: değer}``."""
    from hrma import constants as c
    from hrma.analysis import (calkanti_arayuz as ca, heat_transfer_analysis as ht, quantity_distance as qd,
                               safety_analysis as sa, slosh_tablo as st, thermal_protection as tp, uncertainty as un)
    from hrma.analysis.structural_analysis import STRUCTURAL_DESIGN_PRESSURE_FACTOR
    return {'1.05': ht.GAMMA_BAND_MIN, '1.67': ht.GAMMA_BAND_MAX,
            '180': c.AMBIENT_TEMPERATURE_BAND_K[0], '340': c.AMBIENT_TEMPERATURE_BAND_K[1],
            '0.35': tp.RECESSION_VALID_MAX_MM_S, '1.5': STRUCTURAL_DESIGN_PRESSURE_FACTOR,
            '10': 100 * sa.LIQUID_TNT_TABLE_E5[('lox', 'rp1')]['static_test_stand'],
            '200': un.FAST, '1000': un.ENGINEERING, '3000': un.HIGH_FIDELITY,
            '30': qd.HRMA_FLOOR_M,
            '11': ca.GEFF_ARALIK_NOKTA_SAYISI, '29': len(st.DOLULUK_IZGARASI),
            '0.005': st.DOLULUK_IZGARASI[0], '0.995': st.DOLULUK_IZGARASI[-1]}


def _maske(metin):
    """Formdan üretilen tablolar (``OTO`` blokları) bu denetimin dışındadır."""
    return re.sub(r'% <<OTO:.*?% <<OTO-SON:[^\n]*', lambda m: re.sub(r'\d', ' ', m.group(0)), metin, flags=re.S)


class _Tablo:
    """``K``nin işlevlerini bölümün iki tablosuyla (oradaki ve buradaki) koşar."""

    def __enter__(self):
        self.eski = K.SATIR, dict(K.SABIT)
        K.SATIR = K.SATIR + SATIR
        K.SABIT[ETIKET] = ' '.join(SABIT.values())

    def __exit__(self, *_):
        K.SATIR = self.eski[0]
        K.SABIT.clear()
        K.SABIT.update(self.eski[1])


def yanlislar(metin, dil, d):
    with _Tablo():
        return K.yanlislar(metin, dil, d, (ETIKET,))


def sahipsiz(metin, dil):
    with _Tablo():
        return K.sahipsiz(_maske(metin), dil, ETIKET)


def yenile(metin, dil, d):
    """(yeni metin, değişenler, bulunamayan cümleler); yalnız bu bölüm."""
    eski = K.SATIR
    K.SATIR = tuple(x for x in eski if x[0] == ETIKET) + SATIR
    try:
        return K.yenile(metin, dil, d)
    finally:
        K.SATIR = eski


def degerler(hesap):
    """``{'g.rho': …}``; örnek sıvı motorun yanıtı ve HRMA'nın chug çevrimi."""
    from hrma.stability.chug import assess_chug, feed_inertance_time_constant
    y = hesap('/calculate_liquid')
    cev = y['combustion_analysis']['stability_analysis']['chug_loop']
    hat = y['feed_system']['feed_lines']['oxidizer_main']
    dp = cev['dp_ratio_j'] * y['chamber_pressure'] * 1e5
    tau_f = feed_inertance_time_constant(
        hat['length'], math.pi / 4 * hat['diameter'] ** 2,
        hat['per_line_mass_flow_kg_s'], dp)
    son = assess_chug(dp_ratio_j=cev['dp_ratio_j'], tau_s=cev['tau_s'],
                      tau_c_s=cev['tau_c_s'], tau_f_s=tau_f)
    # cümledeki hükümler: büyüme işareti değişirse sayı değil cümle değişmiştir
    if max(cev['growth_rate_1_s'], son['growth_rate_1_s']) >= 0:
        raise ValueError('yanma kararlılığı örneğinin hükmü değişti: hatsız %+.1f, hatla %+.1f 1/s; '
                         'cümle yeniden yazılmalı' % (cev['growth_rate_1_s'], son['growth_rate_1_s']))
    tank = y['propellant_tanks']['oxidizer_tank']
    return {'g.rho': y['oxidizer_density'], 'g.dol': tank['slosh']['tank_profile']['fill_fraction'],
            'g.sonum0': -cev['growth_rate_1_s'], 'g.sonum1': -son['growth_rate_1_s'],
            'g.chug0': cev['frequency_hz'], 'g.chug1': son['frequency_hz'], 'g.hat': hat['length']}
