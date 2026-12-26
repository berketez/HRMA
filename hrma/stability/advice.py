# hrma/stability/advice.py — yanma titreşimi için kullanıcıya tek cümle
"""Kip tablosundan "hangi kip, hangi çare, ne kadar emin" cümlesi (TR + EN).

Hüküm VERMEZ: cümle büyüme hızı aralığını, çareyi ve güven düzeyini söyler.
Güven düzeyleri (en yükseği 'moderate'; 'high' yoktur, çünkü n–τ bağıntısının
saçılımı ±%50'dir ve sınama ateşlemeli testtir — SP-194 s. 280, 285)::

    moderate     anma aralığı ve saçılım bandı aynı işarette
    low          anma aralığı tek işaretli, bant sıfırı kapsıyor
    very_low     anma aralığı da sıfırı kapsıyor
    none         büyüme hesaplanmadı (veri yok)

Çareler: enine kipte enjektör çevresinde ayarlı oyuk ve bölme (SP-194 §8,
SP-8113); boyuna kipte yanmayı oda boyunca yaymak ya da yakınsağı uzatmak
(SP-194 §4.2.2.3, Şek. 4.2.2e-f); her ikisinde itici gecikmesini kaydırmak
(delik çapı, SP-194 §6.3.4).
"""

import math

from hrma.stability.dampers import size_quarter_wave

__all__ = ['stability_advice', 'CONFIDENCE_LEVELS']

CONFIDENCE_LEVELS = ('none', 'very_low', 'low', 'moderate')

_CONF = {
    'none': ('hesaplanmadı', 'not evaluated'),
    'very_low': ('çok düşük', 'very low'), 'low': ('düşük', 'low'),
    'moderate': ('orta', 'moderate')}


def _num(value, tr):
    # Binlik ayırıcı yazılmaz: TR'de "2.179" iki virgül yedi okunur, ekranın
    # öbür sayıları da dört basamağa kadar ayırıcısızdır.
    s = f'{value:+.0f}'
    return s.replace('-', '−')


def _hz(value, tr):
    s = f'{value / 1000.0:.1f}'
    return (s.replace('.', ',') if tr else s) + ' kHz'


def _confidence(row):
    lo, hi = row['growth_rate_min_1_s'], row['growth_rate_max_1_s']
    a, b = (row['growth_rate_nominal_min_1_s'],
            row['growth_rate_nominal_max_1_s'])
    if a < 0.0 < b:
        return 'very_low'
    return 'low' if lo < 0.0 < hi else 'moderate'


def _empty(tr, en, code):
    return {'status': 'not_evaluated', 'mode': None, 'frequency_hz': None,
            'confidence': 'none', 'remedies': [], 'code': code,
            'text_tr': tr, 'text_en': en}


def stability_advice(assessment, motor_type, sound_speed_m_s,
                     chamber_diameter_m, particle=None):
    """Cümle ve parçaları.

    Args:
        assessment: ``n_tau.assess_high_frequency`` çıktısı ya da None.
        motor_type: 'liquid' | 'solid' | 'hybrid'.
        particle: katıda parçacık sönümü satırları [{kip, f_hz, sonum_1_s}].
    """
    if motor_type not in ('liquid', 'solid', 'hybrid'):
        raise ValueError("motor_type: 'liquid', 'solid' or 'hybrid'.")
    rows = [m for m in (assessment or {}).get('modes', [])
            if m.get('growth_rate_nominal_max_1_s') is not None]
    if not rows:
        if motor_type == 'solid':
            ek_tr = ek_en = ''
            if particle:
                q = max(particle, key=lambda z: abs(min(z['sonum_1_s'])))
                lo, hi = min(q['sonum_1_s']), max(q['sonum_1_s'])
                ek_tr = (f' Yanma ürünündeki parçacıklar {_hz(q["f_hz"], 1)}'
                         f' civarındaki kipi {_num(lo, 1)} ile {_num(hi, 1)}'
                         ' 1/s arasında söndürür.')
                ek_en = (f' Particles in the combustion products damp the '
                         f'mode near {_hz(q["f_hz"], 0)} by {_num(lo, 0)} to '
                         f'{_num(hi, 0)} 1/s.')
            return _empty(
                'Bu yakıt için ölçülmüş yanma tepkisi yok; titreşimin '
                'büyüyüp büyümeyeceği hesaplanmadı.' + ek_tr
                + ' Yakıtın tepkisi T-yakıcı deneyiyle ölçülmeli.',
                'No measured combustion response exists for this propellant, '
                'so whether a pressure oscillation would grow was not '
                'calculated.' + ek_en
                + ' The response has to be measured in a T-burner.',
                'no_response_data')
        if motor_type == 'hybrid':
            return _empty(
                'Hibrit yanması için yayımlanmış etkileşim indisi ve gecikme '
                'yok; akustik kiplerin büyümesi hesaplanmadı. Kip '
                'frekansları ve düşük frekanslı salınım ayrı satırlarda '
                'verilir; ilk ateşlemede hızlı basınç ölçümü gerekir.',
                'No published interaction index and time lag exist for '
                'hybrid combustion, so the growth of acoustic modes was not '
                'calculated. Mode frequencies and the low-frequency '
                'oscillation are given in separate rows; fast pressure '
                'measurement is needed on the first firing.',
                'no_response_data')
        basis = (assessment or {}).get('modes') or [{}]
        why = basis[0].get('status_basis') or 'no assessment was supplied'
        return _empty(
            'Akustik kiplerin büyümesi hesaplanmadı: etkileşim indisi ve '
            'gecikme bağıntısının girdisi eksik ya da veri aralığı dışında.',
            f'The growth of acoustic modes was not calculated: {why}',
            'correlation_missing')
    worst = max(rows, key=lambda m: m['growth_rate_nominal_max_1_s'])
    f = worst.get('contour_frequency_hz') or worst['cylinder_frequency_hz']
    conf = _confidence(worst)
    a, b = (worst['growth_rate_nominal_min_1_s'],
            worst['growth_rate_nominal_max_1_s'])
    lo, hi = worst['growth_rate_min_1_s'], worst['growth_rate_max_1_s']
    transverse = bool(worst['azimuthal_m'] or worst['radial_nodes'])
    settled = [m['label'] for m in rows if m['growth_rate_max_1_s'] < 0.0]
    if transverse:
        # Oyuk gazı oda gazından soğuktur: derinlik iki uçtan verilir
        deep = [1e3 * size_quarter_wave(f, sound_speed_m_s * math.sqrt(t))
                for t in (0.5, 1.0)]
        remedies = ['quarter_wave_cavity', 'baffle', 'orifice_diameter']
        care_tr = (f'enjektör çevresine bu frekansa ayarlı oyuk '
                   f'({deep[0]:.0f}–{deep[1]:.0f} mm derin) ya da enjektör '
                   'yüzüne bölme')
        care_en = (f'cavities around the injector tuned to this frequency '
                   f'({deep[0]:.0f}-{deep[1]:.0f} mm deep) or baffles on the '
                   'injector face')
    else:
        remedies = ['axial_combustion_spread', 'convergent_length',
                    'orifice_diameter']
        care_tr = ('yanmayı oda boyunca yaymak (daha iri delik) ya da '
                   'yakınsağı uzatmak')
        care_en = ('spreading combustion along the chamber (larger '
                   'orifices) or a longer convergent section')
    if b < 0.0:
        head_tr = (f'Anma değerlerinde bütün kipler sönüyor; en az payı olan '
                   f'{worst["label"]} ({_hz(f, 1)})')
        head_en = (f'At nominal values every mode decays; the smallest '
                   f'margin is {worst["label"]} ({_hz(f, 0)})')
    else:
        head_tr = (f'En çok dikkat isteyen kip {worst["label"]} '
                   f'({_hz(f, 1)})')
        head_en = (f'The mode that needs most attention is {worst["label"]} '
                   f'({_hz(f, 0)})')
    text_tr = (
        f'{head_tr}: büyüme hızı anma değerlerinde {_num(a, 1)} ile '
        f'{_num(b, 1)} 1/s, saçılımla {_num(lo, 1)} ile {_num(hi, 1)} 1/s '
        f'arasında. Çare: {care_tr}. Güven: {_CONF[conf][0]}; son söz '
        'ateşlemeli uyarma testinindir.')
    text_en = (
        f'{head_en}: growth rate {_num(a, 0)} to {_num(b, 0)} 1/s at nominal '
        f'values, {_num(lo, 0)} to {_num(hi, 0)} 1/s with scatter. Remedy: '
        f'{care_en}. Confidence: {_CONF[conf][1]}; the deciding evidence is '
        'a hot-fire disturbance test.')
    return {'status': 'ok', 'mode': worst['label'], 'frequency_hz': f,
            'growth_nominal_1_s': [a, b], 'growth_band_1_s': [lo, hi],
            'confidence': conf, 'remedies': remedies,
            'modes_decaying_over_band': settled, 'code': 'mode_ranked',
            'text_tr': text_tr, 'text_en': text_en}
