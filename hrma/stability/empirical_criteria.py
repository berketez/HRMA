# hrma/stability/empirical_criteria.py — yayımlanmış deneyim ölçütleri
"""Kararsızlık için deneyim ölçütleri, yalnız kendi veri bandında.

Her ölçüt ``status``, ``value``, ``threshold``, ``satisfied``, ``basis``,
``source`` ve ``source_status`` taşır. Bant dışında ya da girdi eksikken
``status='not_evaluated'`` ve sayılar None'dır: uydurma dış değerleme yok.

``source_status``
    'verified'        birincil belgenin sayfası okundu
    'secondary_only'  yalnız ikincil anlatım okundu (kaynak doğrulanmadı)

Bunlar tarama ölçütüdür; hiçbiri kararlı/kararsız hükmü değildir.
"""

import math

from hrma.stability.chamber import _positive

__all__ = ['hewitt_criterion', 'compartment_frequency_rule',
           'evaluate_criteria', 'HEWITT_STROUHAL']

#: Hewitt ölçütünün Strouhal sayısı f·d/U. İKİNCİL kaynak: RocketIsp belgesi
#: "Combustion Stability" (okundu 2026-12-22), Hulka, AIAA 2008-5113 (NTRS
#: 20090001888) Şekil 6'yı kaynak gösterir. Birincil belge okunmadı.
HEWITT_STROUHAL = 0.2

_IMPINGING = ('unlike_impinging', 'like_on_like')


def _empty(name, reason, source, source_status):
    return {'criterion': name, 'status': 'not_evaluated', 'value': None,
            'threshold': None, 'satisfied': None, 'basis': reason,
            'source': source, 'source_status': source_status}


def hewitt_criterion(element_type, orifice_diameter_m, injection_velocity_m_s,
                     mode_frequencies_hz):
    """Hewitt d/V: sürdürülebilen en yüksek titreşim frekansı.

        f_H = 0,2·U/d   (benzemeze çarpışan, tek delik)
        f_H = 0,1·U/d   (benzer-benzere; etkin çap iki kat)

    f_H'nin altında kalan enine kipler yanmanın yanıt verebileceği kiplerdir;
    kural f_H ≤ f_3T'dir. d ve U az uçucu iticinindir (çoğunlukla yakıt).

    Args:
        element_type: 'unlike_impinging' ya da 'like_on_like'. Başka eleman
            (eşeksenel, duş başlığı, burgaçlı) için etkin çap tanımı
            yayımlanmamıştır: sonuç boş döner.
        mode_frequencies_hz: {'1T': …, '2T': …, '3T': …} [Hz]; '3T' zorunlu.
    """
    name = 'hewitt_d_over_v'
    source = ('Hewitt correlation as described in the RocketIsp documentation '
              '(Combustion Stability), citing Hulka, AIAA 2008-5113, Fig. 6')
    if element_type not in _IMPINGING:
        return _empty(name, f'Element type {element_type!r} is outside the '
                      'impinging liquid/liquid data set of the correlation.',
                      source, 'secondary_only')
    if orifice_diameter_m is None or injection_velocity_m_s is None:
        return _empty(name, 'Orifice diameter and injection velocity of the '
                      'less volatile propellant are required.', source,
                      'secondary_only')
    f3t = (mode_frequencies_hz or {}).get('3T')
    if f3t is None:
        return _empty(name, 'The third tangential frequency is required.',
                      source, 'secondary_only')
    d = _positive('orifice_diameter_m', orifice_diameter_m)
    u = _positive('injection_velocity_m_s', injection_velocity_m_s)
    strouhal = HEWITT_STROUHAL * (0.5 if element_type == 'like_on_like'
                                  else 1.0)
    f_h = strouhal * u / d
    return {
        'criterion': name, 'status': 'ok',
        'value': f_h, 'value_unit': 'hz',
        'threshold': _positive('3T', f3t),
        'satisfied': f_h <= f3t,
        'diameter_over_velocity_s': d / u,
        'modes_below_limit': sorted(k for k, v in mode_frequencies_hz.items()
                                    if v is not None and v <= f_h),
        'scatter_status': 'not_published_in_the_source_read',
        'basis': ('Highest frequency the injector can sustain, '
                  f'f = {strouhal:g} U/d; the rule asks f <= f_3T. Screening '
                  'rule only.'),
        'source': source, 'source_status': 'secondary_only',
    }


def compartment_frequency_rule(compartment_width_m, sound_speed_m_s):
    """Bölme gözünün enine rezonansı > 5000 Hz (SP-8113 s. 14).

    Göz, w genişliğinde iki rijit cidar arası yarım dalga sayılır: f = a/2w.
    Belge 9000 Hz üstünde göz kipi de gözlendiğini yazar; ölçüt kesin değildir.
    """
    name = 'baffle_compartment_frequency'
    source = 'NASA SP-8113 (1974) p. 14'
    if compartment_width_m is None:
        return _empty(name, 'No baffle compartment is defined.', source,
                      'verified')
    f = (_positive('sound_speed_m_s', sound_speed_m_s)
         / (2.0 * _positive('compartment_width_m', compartment_width_m)))
    return {'criterion': name, 'status': 'ok', 'value': f, 'value_unit': 'hz',
            'threshold': 5000.0, 'satisfied': f > 5000.0,
            'basis': ('Rule of thumb: little likelihood of instability if the '
                      'compartment transverse resonance exceeds 5000 Hz; '
                      'compartment modes above 9000 Hz have occurred.'),
            'source': source, 'source_status': 'verified'}


def evaluate_criteria(element_type=None, orifice_diameter_m=None,
                      injection_velocity_m_s=None, mode_frequencies_hz=None,
                      compartment_width_m=None, sound_speed_m_s=None):
    """Bütün ölçütleri sırayla değerlendirir (liste)."""
    rows = [hewitt_criterion(element_type, orifice_diameter_m,
                             injection_velocity_m_s, mode_frequencies_hz)]
    if sound_speed_m_s is None or not math.isfinite(sound_speed_m_s):
        rows.append(_empty('baffle_compartment_frequency',
                           'Sound speed is required.',
                           'NASA SP-8113 (1974) p. 14', 'verified'))
    else:
        rows.append(compartment_frequency_rule(compartment_width_m,
                                               sound_speed_m_s))
    return rows
