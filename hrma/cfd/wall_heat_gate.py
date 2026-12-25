# -*- coding: utf-8 -*-
"""Duvar ısı akısının gösterme kuralı (2B sürtünmeli, türbülanslı çözüm).

Karar K15 duvar ısısını kapatmıştı: türbülanslı koşu yakınsamıyordu. Koşu artık
yakınsıyor (iki yönlü SA adımı + Anderson hızlandırması) ve ölçülen ısı akısıyla
kıyaslandı: Back, Massier ve Gier, JPL TR 32-415 Rev.1, Tablo B-3
(``data/validation/nozzle_back_massier_gier_1964.json``). Ölçütler koşudan önce
yazıldı: ``native/cfd/tools/duvar_isisi/KABUL.md`` (K ve Ek 1). Sayılar o dizindeki
``cikti/*.json`` dosyalarından gelir; ``tests/cfd/test_g7_duvar_isisi_kapi.py``
aşağıdaki sabitleri o dosyalardan yeniden hesaplar.

Üç hüküm:

``result``      deneyin sınadığı aralıkta, yakınsak ve duvarı çözülmüş koşu: sayı ± band.
                BUGÜN ÇIKMAZ: band sınaması tutmadı (``BAND_PERCENT``).
``indicative``  koşu sağlam ama band yok ya da motor deneyin aralığı dışında: sayı "yön
                gösterici" etiketiyle; başka hesaba girmez.
``withheld``    koşu yakınsamadı ya da duvar ağı yetersiz: sayı YOK, neden adıyla.

``PUBLISH_WALL_HEAT_FLUX`` kapalı olduğu sürece hüküm ``withheld``dir (neden
``publication_disabled``); açmak bağlama adımıdır.
"""

from __future__ import annotations

import math

#: Ekrana çıkış anahtarı. Kural hazır, bağlama ana modelin kararıdır.
PUBLISH_WALL_HEAT_FLUX = False

#: Sınanan model ve sınır mertebesi: kural yalnız bu ikisi için ölçüldü. SST
#: (koşu 268) yakınsak bölümde ölçümün en çok %57 altında kaldı.
TURBULENCE_MODEL = 'sa_neg'
BOUNDARY_ORDER = 2

#: Yakınsama: ortalama akış ve türbülans kalıntısı (KABUL.md).
RESIDUAL_LIMIT = 1.0e-6
#: Boğaz çevresinde ilk hücre merkezinin y⁺'ı (KABUL.md I1).
Y_PLUS_LIMIT = 2.0
#: Son iki ağ arasında tepe akının değişimi, yüzde (KABUL.md I4).
GRID_CHANGE_LIMIT_PERCENT = 5.0

#: BAND YOK. Önceden yazılan kural (KABUL.md Ek 2): ±%25 (koşu 268'in en büyük farkı
#: %22,5), hiç görülmemiş koşu 278 ve 275'te tapaların en az %90'ında tutmalıydı.
#: 278'de 21 tapanın 18'inde tuttu (%86), en büyük fark +%39. Kural tutmadığı için
#: hiçbir motorda ``result`` çıkmaz ve ± band yazılmaz; ölçülen sapma aralığı yazılır.
BAND_PERCENT = None

#: Deneyin aralığındaki üç koşuda (268, 278, 275; 63 tapa) hesap ⟷ ölçüm farkının en
#: küçüğü ve en büyüğü, yüzde, dışa yuvarlanmış.
TEST_DEVIATION_PERCENT = (-16, 39)
#: HRMA'nın Bartz bağıntısının aynı 63 tapadaki farkı (ölçülen T_w ve debiyle;
#: ``native/cfd/tools/duvar_isisi/bartz_deney.py``). Bartz her tapada ölçümün üstündedir.
BARTZ_DEVIATION_PERCENT = (13, 145)
#: Aynı üç koşunun boğaz Re_D'si (4ṁ/πDμ(T0)) ve ölçülen T_w/T_0 aralığı; K: 268'in
#: yakınsak bölümündeki en büyük ν/u²·du/dz. K'sı iki kat olan koşu 262'de (5 bar) hesap,
#: boğaz öncesinde ölçümün üstünde kaldı: deneyde sınır tabaka kısmen laminerleşiyor.
VALID_REYNOLDS = (1.78e6, 2.94e6)
VALID_WALL_TO_TOTAL = (0.47, 0.72)
VALID_ACCELERATION_MAX = 5.0e-6


def _finite(summary, key):
    value = summary.get(key) if isinstance(summary, dict) else None
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def verdict(finest, previous, *, planned_grids, solved_grids, turbulence_model,
            boundary_order, enabled=None):
    """Bir motorun duvar ısı akısı gösterilir mi? Döner: status, band_percent,
    reasons (makine adları), validity (ölçü ⟷ sınır).

    ``finest``, ``previous``: ``wall_heat.solve_level`` özetleri (son iki ağ).
    Eksik ya da sonlu olmayan ölçü "tuttu" sayılmaz: nedeniyle ``withheld``.
    """
    enabled = PUBLISH_WALL_HEAT_FLUX if enabled is None else bool(enabled)
    reasons, validity = [], []

    def check(name, value, low, high, code, bucket):
        ok = value is not None and (low is None or value >= low) and (
            high is None or value <= high)
        validity.append({'name': name, 'value': value, 'low': low, 'high': high, 'ok': ok})
        if not ok:
            bucket.append(code)

    keys = ('residual', 'turbulence_residual', 'y_plus_throat_max', 'peak_heat_flux_W_m2',
            'reynolds_throat', 'wall_to_total_temperature', 'wall_to_total_temperature_max',
            'acceleration_max')
    value = {k: float(finest[k]) if _finite(finest, k) else None for k in keys}
    if not enabled:
        reasons.append('publication_disabled')
    if turbulence_model != TURBULENCE_MODEL or boundary_order != BOUNDARY_ORDER:
        reasons.append('model_not_validated')
    check('residual', value['residual'], None, RESIDUAL_LIMIT, 'not_converged', reasons)
    check('turbulence_residual', value['turbulence_residual'], None, RESIDUAL_LIMIT,
          'turbulence_not_converged', reasons)
    check('y_plus', value['y_plus_throat_max'], None, Y_PLUS_LIMIT, 'wall_not_resolved', reasons)
    change = None
    if solved_grids < planned_grids:
        reasons.append('grid_sequence_incomplete')
    if _finite(previous, 'peak_heat_flux_W_m2') and value['peak_heat_flux_W_m2']:
        change = 100.0 * abs(previous['peak_heat_flux_W_m2'] / value['peak_heat_flux_W_m2'] - 1.0)
    check('grid_change_percent', change, None, GRID_CHANGE_LIMIT_PERCENT, 'grid_dependent',
          reasons)
    if not isinstance(finest, dict) or finest.get('separated') is not False:
        reasons.append('flow_separated')      # ayrılmada SA ve deney kıyası geçersiz

    outside = []
    check('reynolds_throat', value['reynolds_throat'], *VALID_REYNOLDS,
          'reynolds_outside_test_range', outside)
    # Duvar sıcaklığı eğri olabilir: en soğuk ve en sıcak yeri ayrı denetlenir.
    check('wall_to_total_temperature', value['wall_to_total_temperature'],
          VALID_WALL_TO_TOTAL[0], None, 'wall_temperature_outside_test_range', outside)
    check('wall_to_total_temperature_max', value['wall_to_total_temperature_max'],
          None, VALID_WALL_TO_TOTAL[1], 'wall_hotter_than_test_range', outside)
    check('acceleration_max', value['acceleration_max'], None, VALID_ACCELERATION_MAX,
          'strong_acceleration', outside)
    if BAND_PERCENT is None:
        outside.append('band_not_established')
    if reasons:
        status, band = 'withheld', None
    elif outside:
        status, band = 'indicative', None
    else:
        status, band = 'result', float(BAND_PERCENT)
    return {'status': status, 'band_percent': band, 'reasons': reasons + outside,
            'test_deviation_percent': list(TEST_DEVIATION_PERCENT),
            'bartz_test_deviation_percent': list(BARTZ_DEVIATION_PERCENT), 'validity': validity}


# ---------------------------------------------------------------------------
# Sürtünme: aynı koşunun ikinci çıktısı, KENDİ hükmüyle
# ---------------------------------------------------------------------------
#: Son iki ağ arasında sürtünme kuvvetinin değişimi, yüzde. KARARIMIZ (koşudan önce
#: yazıldı, 25 Ara 2026); yakınsayan örneklerde ölçülen %0,5 (sıvı) ve %0,6 (hibrit).
FRICTION_GRID_CHANGE_LIMIT_PERCENT = 5.0
#: Hesaplanan sürtünme ⟷ iki bağımsız kestirim, yüzde, dışa yuvarlanmış: örnek sıvı (soğuk
#: ve sıcak cidarla) ve hibrit motor; ``tests/cfd/test_v310_yg_y5_surtunme.py`` yeniden
#: hesaplar. Düz levha: c_f* = 0,0592 Re_x^(−1/5), Eckert referans sıcaklığı. İntegral sınır
#: tabaka: ``hrma.flow.boundary_layer`` (Head, Ludwieg-Tillmann). Deney kıyası DEĞİLDİR:
#: nozulda ölçülmüş sürtünme kuvveti verisi elimizde yok.
FRICTION_ESTIMATE_DEVIATION_PERCENT = {'flat_plate': (16, 30), 'integral_layer': (8, 26)}


def friction_verdict(finest, previous, *, planned_grids, solved_grids, turbulence_model,
                     boundary_order):
    """Sürtünme kuvveti ve τ_w(z) verilir mi? Döner: status (``ok`` | ``withheld``), reasons,
    validity (ölçü ⟷ sınır).

    Isı akısının hükmünden bağımsızdır: ``PUBLISH_WALL_HEAT_FLUX`` ve deney aralığı ısı
    içindir. Eksik ya da sonlu olmayan ölçü "tuttu" sayılmaz.
    """
    reasons, validity = [], []

    def check(name, value, high, code):
        ok = value is not None and value <= high
        validity.append({'name': name, 'value': value, 'low': None, 'high': high, 'ok': ok})
        if not ok:
            reasons.append(code)

    value = {k: float(finest[k]) if _finite(finest, k) else None for k in (
        'residual', 'turbulence_residual', 'y_plus_wall_max', 'friction_force_n',
        'thrust_vacuum_n')}
    if turbulence_model != TURBULENCE_MODEL or boundary_order != BOUNDARY_ORDER:
        reasons.append('model_not_validated')
    check('residual', value['residual'], RESIDUAL_LIMIT, 'not_converged')
    check('turbulence_residual', value['turbulence_residual'], RESIDUAL_LIMIT,
          'turbulence_not_converged')
    check('y_plus', value['y_plus_wall_max'], Y_PLUS_LIMIT, 'wall_not_resolved')
    if solved_grids < planned_grids:
        reasons.append('grid_sequence_incomplete')
    change = None
    if _finite(previous, 'friction_force_n') and value['friction_force_n']:
        change = 100.0 * abs(previous['friction_force_n'] / value['friction_force_n'] - 1.0)
    check('grid_change_percent', change, FRICTION_GRID_CHANGE_LIMIT_PERCENT, 'grid_dependent')
    if not isinstance(finest, dict) or finest.get('separated') is not False:
        reasons.append('flow_separated')
    if not value['thrust_vacuum_n'] or value['thrust_vacuum_n'] <= 0.0 \
            or value['friction_force_n'] is None or value['friction_force_n'] <= 0.0:
        reasons.append('not_converged')       # itki ya da kuvvet fiziksel değil
    return {'status': 'withheld' if reasons else 'ok',
            'reasons': list(dict.fromkeys(reasons)), 'validity': validity}
