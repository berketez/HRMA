# hrma/cfd_validity.py — "bu akış alanına güvenebilir miyim" sorusunun tek cevabı
"""2B nozul CFD sonucunun geçerlilik kararı (kart SK-3).

TEK SÖZLÜK. Durum kelimeleri ve kapı ``hrma.utils.result_validity``dedir
(``ok`` | ``not_converged`` | ``rejected`` | ``not_evaluated``). Bu modül ikinci
bir sözlük kurmaz: CFD'ye özgü ÖLÇÜLERİ o dört durumdan birine indirir,
sonucu ``validity`` damgası olarak yazar ve kullanıcı için iki kelimeye çevirir:
``usable`` yalnız ``ok``tur, kalan her şey ``diagnostic_only``dir. Bu yüzden
``result_validity.gate`` ve dışa aktarım uçları aynı kararı kendiliğinden verir.

``diagnostic_only`` ALAN SİLİNMEZ: yayımlanır, ama tasarımda kullanılamaz diye
işaretlenir ve hiçbir sonraki hesap onu girdi almaz.

TETİKLER (bir tanesi yeter)
* yakınsamadı, hüküm verilmedi, sonuç alanı eksik ya da sonlu değil;
* alan fiziksel değil: basınç oda basıncının üstünde ya da net debi ters yönde;
* sürtünmesiz koşuda nozulun içinde geri akış var: kapalı girdabı sürtünmesiz
  denklem belirlemez;
* çıkışta geri akış: sınırdan içeri giren gazın durumu bilinmiyor;
* ses üstü çıkışta uygulanmayan ortam basıncı: çözücü ses üstü hücrede geri
  basıncı kullanmaz. Ortam basıncı çıkıştaki dik şokun arkasındaki basıncı
  aşarsa şok nozulun içine girer ve hesaplanan dolu akış gerçekleşmez;
* ortam basıncında ayrılma öngörülüyor: çözüm dolu akıştır, ayrılmış akışı
  çözmez;
* sürtünmesiz koşuda çıkışta ses altı hücre var ama geri basınç verilmemiş;
* geri basınçlı, şoksuz ve çıkışı ses altı koşuda toplam basınç kaybı akışı süren
  basınç farkının ``PRESSURE_ERROR_LIMIT``ini aşıyor (sürtünmesizde bu kayıp ağ
  hatasıdır; sürtünmelide ağ payı ile sürtünme payı ayrılamaz);
* debi katsayısı 1'in üstünde ya da bu ağın değeri üç ağın sınırından
  ``GRID_DIFFERENCE_LIMIT``ten çok ayrı;
* kütle dengesizliği ``MASS_IMBALANCE_LIMIT`` üstünde.

Modül çözücüyü değiştirmez ve yeni akış hesabı yapmaz; alanı okur.
"""

from __future__ import annotations

import math

import numpy as np

from hrma.utils import result_validity as rv

__all__ = ['USABLE', 'DIAGNOSTIC_ONLY', 'SCHEMA', 'assess_run', 'attach',
           'withhold_unresolved_wall',
           'verdict_of', 'gate', 'wall_profile_refusal', 'outlet_backflow',
           'normal_shock_exit_pressure']

SCHEMA = 'hrma-cfd-validity/1'
USABLE = 'usable'
DIAGNOSTIC_ONLY = 'diagnostic_only'

#: |ṁ_giriş − ṁ_çıkış| / ṁ_giriş sınırı. BİZİM KARARIMIZ: debinin ağ
#: belirsizliği için kabul edilen %0,1 (native/cfd/tools/dogrulama/KABUL_2B.md
#: G2); korunum açığı ağ hatasından büyük olan alan 1B ile kıyaslanamaz.
MASS_IMBALANCE_LIMIT = 1.0e-3

#: Şoksuz akışta toplam basınç hatası / (P₀ − P_b) sınırı. Çıkış ses altıysa
#: hızı p₀ − P_b belirler: u ∝ √(p₀ − P_b), yani dṁ/ṁ ≈ ½·Δp₀/(P₀ − P_b)
#: (Bernoulli; P_b → P₀ sınırı). %2 kayıp = debide %1. ÖLÇÜLDÜ (26 Ara 2026,
#: "kullanılabilir" sayılan 27 geri basınçlı koşu): sınırı aşan 23'ünde debi,
#: 1B × C_D değerinin %0,8–56 altında; aşmayan 4'ünde en çok %2,5 (bunun 1–2
#: puanı 15° çıkışın gerçek etkisi).
PRESSURE_ERROR_LIMIT = 0.02

#: Debi katsayısının üst sınırı. İzantropik akışta ρu en büyük değerini M = 1'de
#: alır (türetim: d(ρu)/dM = 0), yani birim boğaz alanından düzgün sesli akıştan
#: çoğu geçemez: C_D ≤ 1. %0,2 BİZİM ayrıklaştırma payımızdır (ÖLÇÜLDÜ: daralma 1,05–1,2'de 1,0013).
DISCHARGE_COEFFICIENT_LIMIT = 1.002
#: Yayımlanan ağın debi katsayısı ile üç ağın sınırı arasındaki en büyük fark.
#: BİZİM KARARIMIZ. ÖLÇÜLDÜ: ε = 1,5–150'de en çok %2,3; boğaza göre 120 kat
#: uzun nozulda %21.
GRID_DIFFERENCE_LIMIT = 0.05

#: kod -> (durum, TR, EN). Metin yer tutucuları ``params`` anahtarlarıdır.
REASONS = {
    'cfd.not_converged': (
        rv.STATE_NOT_CONVERGED,
        'Çözüm yakınsamadı: son kalıntı {residual}, hedef {tolerance}.',
        'The solution did not converge: final residual {residual}, target '
        '{tolerance}.'),
    'cfd.not_evaluated': (
        rv.STATE_NOT_EVALUATED,
        'Çözücü yakınsama hükmü vermedi: son kalıntı {residual}, hedef '
        '{tolerance}. Şemanın kendi kalıntısı {scheme_residual}.',
        'The solver gave no convergence verdict: final residual {residual}, '
        'target {tolerance}. The residual of the scheme itself is '
        '{scheme_residual}.'),
    'cfd.field_missing': (
        rv.STATE_NOT_EVALUATED,
        'Denetim için gereken alan sonuçta yok: {field}.',
        'A field needed for the check is missing from the result: {field}.'),
    'cfd.field_not_finite': (
        rv.STATE_REJECTED,
        'Alanda sonlu olmayan ya da pozitif olmayan değer var: {field}.',
        'The field holds a value that is not finite or not positive: '
        '{field}.'),
    'cfd.field_unphysical': (
        rv.STATE_REJECTED,
        # Bozuk sayılar metne yazılmaz; ``params``ta durur.
        'Alan fiziksel değil: basınç oda basıncını aşıyor, debi ters yönde ya '
        'da boğazın geçirebileceğinden büyük. Hiçbir sayı kullanılamaz.',
        'The field is not physical: the pressure exceeds the chamber pressure, '
        'the flow runs backwards or the mass flow exceeds what the throat can '
        'pass. No number can be used.'),
    'cfd.total_pressure_error': (
        rv.STATE_REJECTED,
        'Toplam basınçtaki ağ hatası, akışı süren basınç farkına göre '
        '%{percent} (sınır %{limit_percent}). Geri basınç oda basıncına bu '
        'kadar yakınken debi yanlış çıkar; sayı kullanılamaz.',
        'The grid error in total pressure is {percent}% of the pressure '
        'difference that drives the flow (limit {limit_percent}%). With the '
        'back pressure this close to the chamber pressure the mass flow comes '
        'out wrong, so the numbers cannot be used.'),
    'cfd.total_pressure_unresolved': (
        rv.STATE_REJECTED,
        'Toplam basınç kaybı, akışı süren basınç farkına göre %{percent} '
        '(sınır %{limit_percent}). Bunun ne kadarı sürtünme, ne kadarı ağ '
        'hatası, bu ağda ayrılamaz; debi kullanılamaz.',
        'The total pressure loss is {percent}% of the pressure difference that '
        'drives the flow (limit {limit_percent}%). This grid cannot separate '
        'the part from friction and the part from grid error, so the mass flow '
        'cannot be used.'),
    'cfd.grid_too_coarse': (
        rv.STATE_REJECTED,
        'Ağ bu nozul için kaba: debi üç ağın sınırından %{percent} ayrı '
        '(sınır %{limit_percent}). Boğaz yeterince çözülmedi.',
        'The grid is too coarse for this nozzle: the mass flow differs by '
        '{percent}% from the three-grid limit (allowed {limit_percent}%). The '
        'throat is not resolved.'),
    'cfd.inviscid_backflow': (
        rv.STATE_REJECTED,
        'Nozulun içinde {cells} hücrede gaz geri dönüyor. Sürtünmesiz çözüm bu '
        'bölgeyi belirleyemez; gerçek akış burada cidardan ayrılır. Sayı '
        'verilmez.',
        'Gas turns back in {cells} cells inside the nozzle. An inviscid '
        'solution cannot determine that region; the real flow separates from '
        'the wall there. No number is given.'),
    'cfd.outlet_backflow': (
        rv.STATE_REJECTED,
        'Çıkışta {cells}/{total} hücrede gaz geri giriyor. Giren gazın durumu '
        'bilinmediği için çıkış değerleri geçersiz.',
        'Gas enters through {cells} of {total} outlet cells. The state of that '
        'gas is not known, so the exit values are not valid.'),
    'cfd.ambient_not_applied': (
        rv.STATE_REJECTED,
        'Ortam basıncı {ambient_bar} bar; çıkış ses üstü olduğu için çözüme '
        'girmedi. {limit_bar} bar üstünde şok nozulun içine girer, yani bu '
        'dolu akış gerçekleşmez.',
        'The ambient pressure is {ambient_bar} bar; the exit is supersonic, so '
        'it did not enter the solution. Above {limit_bar} bar a shock moves '
        'into the nozzle, so this full flow does not occur.'),
    'cfd.separation_not_solved': (
        rv.STATE_REJECTED,
        'Bu ortam basıncında akış {z_mm} mm\'de duvardan ayrılıyor '
        '({criterion}). Çözüm dolu akıştır; bu noktadan sonraki değerler ve '
        'itki geçersiz.',
        'At this ambient pressure the flow separates from the wall at {z_mm} '
        'mm ({criterion}). The solution is full flow; the values after that '
        'point and the thrust are not valid.'),
    'cfd.outlet_pressure_missing': (
        rv.STATE_REJECTED,
        'Çıkışta {cells}/{total} hücre ses altı ama geri basınç verilmedi. Bu '
        'hücrelerde basıncı belirleyen bilgi yok.',
        'The exit has {cells} of {total} subsonic cells but no back pressure '
        'was given. Nothing sets the pressure in those cells.'),
    'cfd.mass_imbalance': (
        rv.STATE_REJECTED,
        'Giren ve çıkan debi arasında %{percent} fark var (sınır '
        '%{limit_percent}).',
        'Inlet and outlet mass flow differ by {percent}% (limit '
        '{limit_percent}%).'),
}

#: Alan düzeyi nedenler: bütün sonucu değil, yalnız o alanı bağlar.
FIELD_REASONS = {
    'cfd.coefficient_full_flow': (
        'Bu katsayı geri basınçsız, dolu akışın üç ağından gelir; bu koşuya '
        'ait değildir.',
        'This coefficient comes from three grids of full flow without back '
        'pressure; it does not belong to this run.'),
    'cfd.wall_heat_flux_unverified': (
        'Duvar ısısı ölçümle sınanamadı ve ağla yakınsadığı gösterilemedi; '
        'sayı olarak gösterilmez.',
        'The wall heat flux could not be tested against measurement and grid '
        'convergence could not be shown; it is not shown as a number.'),
    'cfd.wall_not_resolved': (
        'Cidar tabakası bu ağda çözülmedi (en büyük y⁺ {y_plus}, gereken ≤ '
        '{limit}). Sürtünme, cidar kayma gerilmesi ve ısı akısı olduğundan '
        'çok küçük çıkardı; bu yüzden verilmez.',
        'The wall layer is not resolved on this grid (largest y⁺ {y_plus}, '
        'needed ≤ {limit}). Friction, wall shear and heat flux would come out '
        'far too low, so they are not given.'),
    'cfd.resolution_not_evaluated': (
        'Ağ belirsizliği hesaplanamadı: {why}',
        'The grid uncertainty could not be computed: {why}'),
}

_PLAIN_FIELDS = ('mass_flow', 'thrust_vacuum', 'flow_field', 'section_average',
                 'section_mach', 'wall_pressure', 'separation')


# ---------------------------------------------------------------------------
# Ölçüler
# ---------------------------------------------------------------------------
def _number(value):
    """Sonlu gerçek sayı ya da ``None`` (bool sayı değildir)."""
    if isinstance(value, (bool, np.bool_)) or value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


#: Alanın en büyük basıncı / oda durma basıncı üst sınırı. Sürtünmesiz, ısı
#: alışverişsiz kararlı akışta durma basıncı akım çizgisi boyunca artmaz, statik
#: basınç onu aşamaz (NACA Report 1135, Denk. 44 ve 99); %1 BİZİM ayrıklaştırma
#: payımızdır (ÖLÇÜLDÜ, 60×12, yakınsayan koşularda en çok 1,0003).
PRESSURE_RATIO_LIMIT = 1.01


def unphysical(run):
    """Fiziksel olmayan alanın ölçüleri ya da ``None``.

    ``p > P₀`` (``PRESSURE_RATIO_LIMIT``) ya da giriş/çıkış debisi ≤ 0. Sonlu
    olmayan alan ``cfd.field_not_finite``in işidir; burada sonsuz oran döner.
    """
    p = np.asarray((run.get('fields') or {}).get('pressure_Pa', np.nan),
                   dtype=float)
    P0 = _number((run.get('inputs') or {}).get('P0_Pa'))
    if P0 is None or P0 <= 0.0:
        return None
    top = float(np.max(p)) / P0 if np.all(np.isfinite(p)) else math.inf
    flows = [_number(run.get(k)) for k in ('mass_flow_in_kg_s',
                                           'mass_flow_out_kg_s')]
    if top <= PRESSURE_RATIO_LIMIT and not any(
            m is not None and m <= 0.0 for m in flows):
        return None
    return {'pressure_ratio': top, 'inlet_kg_s': flows[0],
            'outlet_kg_s': flows[1]}


def outlet_backflow(u_z, u_r, face_i_exit):
    """Çıkış yüzünden içeri akan hücre sayısı (u·S < 0, son sütun)."""
    s = np.asarray(face_i_exit, dtype=float)
    normal = (np.asarray(u_z, dtype=float)[-1] * s[:, 0]
              + np.asarray(u_r, dtype=float)[-1] * s[:, 1])
    return int(np.sum(normal < 0.0))


def normal_shock_exit_pressure(p, u_z, u_r, rho, face_i_exit, gamma):
    """Çıkış düzlemindeki dik şokun arkasındaki ortalama basınç [Pa].

    p₂/p₁ = 1 + 2γ/(γ+1)·(M₁² − 1) (NACA Report 1135, Denk. 93; aynı bağıntı
    ``hrma.flow.quasi1d.normal_shock_relations``de). Hücre hücre, yüze dik
    Mach'la hesaplanır ve yüz alanıyla ortalanır. Ses altı hücre katılmaz;
    ses üstü hücre yoksa ``None``.
    """
    s = np.asarray(face_i_exit, dtype=float)
    area = np.hypot(s[:, 0], s[:, 1])
    p, uz, ur, rho = (np.asarray(a, dtype=float)[-1]
                      for a in (p, u_z, u_r, rho))
    mach_sq = ((uz * s[:, 0] + ur * s[:, 1]) / area) ** 2 * rho / (gamma * p)
    fast = mach_sq > 1.0
    if not np.any(fast):
        return None
    behind = p * (1.0 + 2.0 * gamma / (gamma + 1.0) * (mach_sq - 1.0))
    return float(np.sum((behind * area)[fast]) / np.sum(area[fast]))


def total_pressure_error(rho, u_z, u_r, p, face_i, P0, Pb, gamma):
    """Şoksuz akışta toplam basıncın çıkışa kadar kaybolan payı / (P₀ − P_b);
    şok varsa ``None``.

    Sürtünmesiz akışta toplam basınç yalnız şokta düşer (NACA Report 1135,
    Denk. 99); başka yerdeki düşüş (ya da artış) ayrıklaştırma hatasıdır. Kesit
    değeri debi ağırlıklıdır.

    Şok, kesit Mach'ının 1'i geçip geri inmesidir. O zaman debiyi çıkış değil
    boğaz belirler ve bu ölçü sorulmaz (ÖLÇÜLDÜ, 17 şoklu koşu: debi 1B × C_D'den
    en çok %0,3 ayrı); yerine debi üç ağın sınırıyla kıyaslanır
    (``GRID_DIFFERENCE_LIMIT``). Şok 1B'ye göre içeride olduğu hâlde alanda
    yoksa kaybın bütünü hatadır.
    """
    rho, uz, ur, p = (np.asarray(a, dtype=float) for a in (rho, u_z, u_r, p))
    f = np.asarray(face_i, dtype=float)
    s = 0.5 * (f[:-1] + f[1:])
    dm = rho * (uz * s[..., 0] + ur * s[..., 1])
    mach_sq = (uz * uz + ur * ur) * rho / (gamma * p)
    total = p * (1.0 + 0.5 * (gamma - 1.0) * mach_sq) ** (
        gamma / (gamma - 1.0))
    flow = dm.sum(axis=1)
    total = (dm * total).sum(axis=1) / flow
    mach = (dm * np.sqrt(mach_sq)).sum(axis=1) / flow
    if np.any((mach[:-1] > 1.0) & (mach[1:] <= 1.0)):
        return None
    return float(P0 - total[-1]) / float(P0 - Pb)


# ---------------------------------------------------------------------------
# Metin
# ---------------------------------------------------------------------------
def _text(value, lang):
    """Parametrenin ekrandaki yazımı; Türkçede ondalık virgül."""
    if value is None:
        return 'ölçülmedi' if lang == 'tr' else 'not measured'
    if isinstance(value, str) or isinstance(value, int):
        return str(value)
    out = f'{value:.1e}' if value != 0.0 and abs(value) < 1.0e-3 \
        else f'{value:.4g}'
    return out.replace('.', ',') if lang == 'tr' else out


def _render(template, params, lang):
    return template.format(**{k: _text(v, lang) for k, v in params.items()})


def _reason(code, **params):
    state, tr, en = REASONS[code]
    text = {'tr': _render(tr, params, 'tr'), 'en': _render(en, params, 'en')}
    return {'code': code, 'severity': 'warning', 'state': state,
            'params': params, 'fallback': text['en'], 'text': text}


def _field_note(code, **params):
    tr, en = FIELD_REASONS[code]
    why = params.pop('why', None)
    tr_params, en_params = dict(params), dict(params)
    if why is not None:
        tr_params['why'], en_params['why'] = why['tr'], why['en']
    text = {'tr': _render(tr, tr_params, 'tr'),
            'en': _render(en, en_params, 'en')}
    return {'code': code, 'params': params, 'fallback': text['en'],
            'text': text}


# ---------------------------------------------------------------------------
# Karar
# ---------------------------------------------------------------------------
def _convergence_reasons(run):
    """Çözücünün hükmü; durum kelimesini ``result_validity`` okur."""
    head = {k: run[k] for k in ('converged', 'convergence_status') if k in run}
    record = rv.assess(head, 'cfd')
    if record['status'] == rv.STATE_OK:
        return record, []
    params = dict(
        status=str(run.get('convergence_status') or 'no record'),
        residual=_number(run.get('final_residual_of_returned_field')),
        tolerance=_number((run.get('inputs') or {}).get('tol_res')))
    if record['status'] == rv.STATE_NOT_EVALUATED:
        return record, [_reason(
            'cfd.not_evaluated',
            scheme_residual=_number(run.get('scheme_residual_norm')),
            **params)]
    return record, [_reason('cfd.not_converged', **params)]


def _field_reasons(run, grid, ambient, back_pressure):
    """Alanın kendisinden ölçülen tetikler + ölçüler."""
    reasons, measured = [], {'outlet_backflow_cells': None,
                             'outlet_cells_total': None,
                             'normal_shock_limit_pa': None,
                             'total_pressure_error': None,
                             'shock_in_nozzle': None}
    fields = run.get('fields') or {}
    names = ('rho_kg_m3', 'u_z_m_s', 'u_r_m_s', 'pressure_Pa')
    missing = [n for n in names if fields.get(n) is None]
    gamma = _number((run.get('inputs') or {}).get('gamma'))
    if gamma is None:
        missing.append('inputs.gamma')
    if missing or grid is None:
        reasons.append(_reason('cfd.field_missing',
                               field=', '.join(missing) or 'grid'))
        return reasons, measured
    rho, uz, ur, p = (np.asarray(fields[n], dtype=float) for n in names)
    bad = [n for n, a in zip(names, (rho, uz, ur, p))
           if not np.all(np.isfinite(a))]
    bad += [n for n, a in (('rho_kg_m3', rho), ('pressure_Pa', p))
            if n not in bad and np.any(a <= 0.0)]
    if bad:
        reasons.append(_reason('cfd.field_not_finite', field=', '.join(bad)))
        return reasons, measured
    broken = unphysical(run)
    if broken:
        reasons.append(_reason('cfd.field_unphysical', **broken))
        return reasons, measured
    reversed_cells = int(np.sum(uz[:-1] < 0.0))
    if reversed_cells and not run.get('viscous'):
        reasons.append(_reason('cfd.inviscid_backflow',
                               cells=reversed_cells))
    exit_faces = np.asarray(grid.face_i[-1], dtype=float)
    total = int(exit_faces.shape[0])
    cells = outlet_backflow(uz, ur, exit_faces)
    measured.update(outlet_backflow_cells=cells, outlet_cells_total=total)
    if cells:
        reasons.append(_reason('cfd.outlet_backflow', cells=cells,
                               total=total))
    limit = normal_shock_exit_pressure(p, uz, ur, rho, exit_faces, gamma)
    measured['normal_shock_limit_pa'] = limit
    P0 = _number((run.get('inputs') or {}).get('P0_Pa'))
    Pb = _number(back_pressure)
    if Pb is not None and P0 is not None and P0 > Pb \
            and _subsonic_exit(run):
        error = total_pressure_error(rho, uz, ur, p, grid.face_i, P0, Pb,
                                     gamma)
        measured['total_pressure_error'] = error
        measured['shock_in_nozzle'] = error is None
        if error is not None and not abs(error) <= PRESSURE_ERROR_LIMIT:
            reasons.append(_reason(
                'cfd.total_pressure_unresolved' if run.get('viscous')
                else 'cfd.total_pressure_error', percent=100.0 * abs(error),
                limit_percent=100.0 * PRESSURE_ERROR_LIMIT))
    outside = max((v for v in (_number(ambient), _number(back_pressure))
                   if v is not None), default=None)
    if outside is None:
        reasons.append(_reason('cfd.field_missing',
                               field='inputs.P_ambient_Pa'))
    subsonic = (run.get('outlet_bc') or {}).get('subsonic_cells')
    all_fast = subsonic == 0
    if limit is not None and outside is not None and outside > limit \
            and all_fast:
        reasons.append(_reason('cfd.ambient_not_applied',
                               ambient_bar=outside / 1.0e5,
                               limit_bar=limit / 1.0e5))
    if subsonic and back_pressure is None and not run.get('viscous'):
        reasons.append(_reason('cfd.outlet_pressure_missing',
                               cells=int(subsonic), total=total))
    return reasons, measured


def _subsonic_exit(run):
    """Çıkışı geri basınç belirliyor mu. Sürtünmeli koşuda dolu akışın duvar
    tabakası da ses altıdır: orada çıkışın BÜTÜNÜ ses altı olmalıdır."""
    exit_ = run.get('outlet_bc') or {}
    cells = exit_.get('subsonic_cells')
    if run.get('viscous'):
        return bool(cells) and cells == exit_.get('cells_total')
    return bool(cells)


def _coefficient_reasons(run, performance, resolution, shock):
    """Bu koşunun debi katsayısı: fiziksel sınır ve üç ağın sınırından fark.

    Ağ farkı yalnız boğulmuş, sürtünmesiz koşuda sorulur: boğulmamış akışın
    debisini geri basınç belirler, sürtünmenin payı da ağ farkı değildir.
    """
    cd = _number((performance or {}).get('discharge_coefficient_2d'))
    if cd is None:
        return []
    if cd > DISCHARGE_COEFFICIENT_LIMIT:
        return [_reason('cfd.field_unphysical', discharge_coefficient=cd)]
    if run.get('viscous') or (
            (run.get('outlet_bc') or {}).get('subsonic_cells') and not shock):
        return []
    q = ((resolution or {}).get('quantities') or {}).get(
        'discharge_coefficient_2d') or {}
    # Dizi tekdüze değilse sınır yazılmaz; o zaman en ince ağın değeri okunur.
    reference = _number(q.get('value')) or _number(q.get('finest_grid_value'))
    if not reference or abs(cd / reference - 1.0) <= GRID_DIFFERENCE_LIMIT:
        return []
    return [_reason('cfd.grid_too_coarse',
                    percent=100.0 * abs(cd / reference - 1.0),
                    limit_percent=100.0 * GRID_DIFFERENCE_LIMIT)]


def _separation_reason(separation):
    s = separation or {}
    if s.get('applicable') is False or s.get('separated') is not True:
        return []
    z = _number(s.get('separation_z_m'))
    return [_reason('cfd.separation_not_solved',
                    z_mm=None if z is None else 1.0e3 * z,
                    criterion=str(s.get('criterion') or '?').split('_')[0]
                    .capitalize())]


def assess_run(run, *, grid, ambient_pressure_pa, back_pressure_pa=None,
               separation=None, resolution=None, performance=None):
    """``result_validity`` bloğu.

    Args:
        run: ``solve_steady_axisym`` sonucu.
        grid: o koşunun ``AxisymGrid``i.
        ambient_pressure_pa / back_pressure_pa: mutlak basınçlar; geri basınç
            verilmediyse ``None``.
        separation: ``assess_separation`` bloğu.
        resolution: ``cfd_section_mach.resolution_statement`` çıktısı.
        performance: bu koşunun kendi debi katsayısı
            (``cfd_section_mach.nozzle_coefficients``).

    Dönen: ``verdict`` (``usable`` | ``diagnostic_only``), ``status`` (dört
    durumdan biri), ``reasons[]`` (kod, parametre, iki dilde metin), ölçüler ve
    ``fields`` (alan başına karar).
    """
    record, reasons = _convergence_reasons(run)
    extra, measured = _field_reasons(run, grid, ambient_pressure_pa,
                                     back_pressure_pa)
    reasons += extra
    imbalance = _number(run.get('mass_balance_rel'))
    if imbalance is None:
        reasons.append(_reason('cfd.field_missing', field='mass_balance_rel'))
    elif abs(imbalance) > MASS_IMBALANCE_LIMIT:
        reasons.append(_reason('cfd.mass_imbalance',
                               percent=100.0 * abs(imbalance),
                               limit_percent=100.0 * MASS_IMBALANCE_LIMIT))
    if not any(r['code'] == 'cfd.field_unphysical' for r in reasons):
        reasons += _coefficient_reasons(run, performance, resolution,
                                        measured['shock_in_nozzle'])
    reasons += _separation_reason(separation)
    status = rv.worst(record['status'], *(r['state'] for r in reasons))
    verdict = USABLE if status == rv.STATE_OK else DIAGNOSTIC_ONLY
    return {
        'schema': SCHEMA,
        'verdict': verdict,
        'status': status,
        'reasons': reasons,
        'basis': '; '.join(r['code'] for r in reasons) or record['basis'],
        'final_residual': _number(
            run.get('final_residual_of_returned_field')),
        'residual_tolerance': _number((run.get('inputs') or {}).get(
            'tol_res')),
        'mass_imbalance': imbalance,
        'mass_imbalance_limit': MASS_IMBALANCE_LIMIT,
        **measured,
        'fields': _field_verdicts(run, verdict, reasons, resolution),
    }


def _field_verdicts(run, verdict, reasons, resolution):
    codes = [r['code'] for r in reasons]
    out = {name: {'verdict': verdict, 'reasons': list(codes), 'notes': []}
           for name in _PLAIN_FIELDS}

    def mark(name, note, base=verdict):
        out[name] = {'verdict': DIAGNOSTIC_ONLY,
                     'reasons': (list(codes) if base != USABLE else [])
                     + [note['code']], 'notes': [note]}
    viscous = run.get('viscous')
    if isinstance(viscous, dict):
        from hrma.cfd.wall_output import Y_PLUS_WALL_RESOLVED
        y_plus = _number(viscous.get('wall_y_plus_max'))
        if y_plus is None or y_plus > Y_PLUS_WALL_RESOLVED:
            mark('wall_shear', _field_note('cfd.wall_not_resolved',
                                           y_plus=y_plus,
                                           limit=Y_PLUS_WALL_RESOLVED))
        else:
            out['wall_shear'] = {'verdict': verdict, 'reasons': list(codes),
                                 'notes': []}
        mark('wall_heat_flux', _field_note('cfd.wall_heat_flux_unverified'))
    # 2B katsayılar bu koşudan değil, üç ağlık aileden gelir: hükümleri
    # ailenin kendi beyanıdır, bu koşunun yakınsaması onları bağlamaz.
    quantities = (resolution or {}).get('quantities') or {}
    partial = _subsonic_exit(run)
    for name in ('discharge_coefficient_2d', 'isp_ratio_2d_to_1d'):
        if partial:
            mark(name, _field_note('cfd.coefficient_full_flow'), base=USABLE)
        elif (quantities.get(name) or {}).get('status') == rv.STATE_OK:
            out[name] = {'verdict': USABLE, 'reasons': [], 'notes': []}
        else:
            why = (resolution or {}).get('reason') or {
                'tr': 'üç ağın değerleri tekdüze yakınsamıyor.',
                'en': 'the values on the three grids do not converge '
                      'monotonically.'}
            mark(name, _field_note('cfd.resolution_not_evaluated', why=why),
                 base=USABLE)
    return out


# ---------------------------------------------------------------------------
# Yanıta bağlama
# ---------------------------------------------------------------------------
def _stamp(block):
    """``result_validity`` sözlüğünde damga; kapı ve uçlar bunu okur."""
    evidence = [{'path': f"result_validity.{r['code']}",
                 'value': r['text']['en'][:200], 'state': r['state']}
                for r in block['reasons']]
    evidence.append({'path': 'result_validity.status',
                     'value': block['status'], 'state': block['status']})
    return {'schema': rv.VALIDITY_SCHEMA, 'status': block['status'],
            'basis': block['basis'], 'kind': 'cfd', 'recorded': True,
            'evidence': evidence, 'caveats': [], 'unrecognised': []}


def _performance(run, grid, throat_radius_m):
    """Bu koşunun kendi debisi, vakum itkisi ve 1B karşılıkları."""
    from hrma.cfd_section_mach import nozzle_coefficients
    f, k = run['fields'], run['inputs']
    state = np.stack([np.asarray(f[n], dtype=float) for n in (
        'rho_kg_m3', 'u_z_m_s', 'u_r_m_s', 'pressure_Pa')], axis=-1)
    return nozzle_coefficients(
        state, grid.face_i[-1], P0=k['P0_Pa'], T0=k['T0_K'], gamma=k['gamma'],
        R=k['R_J_kgK'], throat_radius_m=throat_radius_m,
        face_state=k.get('boundary_order') == 2)


def _section_block(run, grid, throat_radius_m):
    """Akı ağırlıklı kesit Mach'ı; 1B ile kıyas bu alanla yapılır."""
    from hrma.cfd_section_mach import SONIC_BAND, section_mach
    from hrma.flow.quasi1d import mach_from_area_ratio
    f, gamma = run['fields'], run['inputs']['gamma']
    s = section_mach(f['rho_kg_m3'], f['u_z_m_s'], f['u_r_m_s'],
                     f['pressure_Pa'], grid.face_i, gamma)
    area, throat = s['area_m2'], math.pi * float(throat_radius_m) ** 2
    i_t = int(np.argmin(area))
    isentropic = [float(mach_from_area_ratio(max(a / throat, 1.0), gamma,
                                             supersonic=i > i_t))
                  for i, a in enumerate(area)]
    shock = bool(run.get('shock_sensor_cells'))
    mach = s['mach']
    volume = np.asarray(run['section_average']['mach'], dtype=float)
    return {
        'status': 'ok' if np.all(np.isfinite(mach)) else 'not_evaluated',
        'z_m': np.asarray(run['section_average']['z_m'], dtype=float).tolist(),
        'mach': mach.tolist(),
        'mach_subsonic_root': s['mach_subsonic_root'].tolist(),
        'mach_supersonic_root': s['mach_supersonic_root'].tolist(),
        'sonic_ambiguous': s['sonic_ambiguous'].tolist(),
        'sonic_band': SONIC_BAND,
        'mach_1d_isentropic': None if shock else isentropic,
        'mach_1d_status': 'not_evaluated' if shock else 'ok',
        'exit': {
            'mach': float(mach[-1]),
            'mach_volume_weighted': float(volume[-1]),
            'mach_1d_isentropic': None if shock else isentropic[-1],
            'difference_to_1d_percent': None if shock else 100.0 * float(
                mach[-1] / isentropic[-1] - 1.0)},
        'definition': 'flux_weighted_cmme',
        'basis': ('Mach number of the uniform flow with the same mass, axial '
                  'momentum and energy flux as the section (CMME, VULCAN-CFD '
                  '7.2 theory manual, section 7). section_average.mach is '
                  'volume weighted and is not the number to compare with 1D. '
                  'Near the sonic section the two roots are close; both are '
                  'given.'),
    }


def _hrma_constants(coefficients):
    """Bugünkü sabitler ve 2B değerin onlardan farkı; sabit DEĞİŞMEZ (K15)."""
    from hrma.analysis.transient_ballistics import NOZZLE_DISCHARGE_COEFFICIENT
    from hrma.constants import LAMBDA_BELL
    cd = _number(coefficients.get('discharge_coefficient_2d'))
    cd_ref = float(NOZZLE_DISCHARGE_COEFFICIENT)
    return {
        'discharge_coefficient_used': cd_ref,
        'divergence_efficiency_bell_used': float(LAMBDA_BELL),
        'discharge_coefficient_difference_percent': (
            None if cd is None else 100.0 * (cd / cd_ref - 1.0)),
        'basis': ('The motor calculation keeps these constants; the 2D values '
                  'beside them are inviscid, so wall friction would lower '
                  'them. LAMBDA_BELL multiplies only the momentum part of the '
                  'thrust, isp_ratio_2d_to_1d covers momentum and pressure.'),
    }


def attach(cfd, run, *, grid, contour, throat_radius_m, ambient_pressure_pa,
           back_pressure_pa=None):
    """Yanıtın ``cfd`` bloğuna geçerlilik ve çözünürlük alanlarını EKLER.

    Eski hiçbir alana dokunmaz. Kapı hesabının kendisi düşerse sonuç
    ``diagnostic_only`` + ``cfd.field_missing`` olur (fail-closed); koşu
    kaybolmaz.
    """
    from hrma.cfd_section_mach import compare_published, resolution_statement
    k = run.get('inputs') or {}
    resolution = resolution_statement(
        contour, P0=k.get('P0_Pa'), T0=k.get('T0_K'), gamma=k.get('gamma'),
        R=k.get('R_J_kgK'))
    try:
        performance = _performance(run, grid, throat_radius_m)
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
        performance = {'status': 'not_evaluated',
                       'basis': f'{type(exc).__name__}: {exc}'}
    try:
        section = _section_block(run, grid, throat_radius_m)
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
        section = {'status': 'not_evaluated',
                   'basis': f'{type(exc).__name__}: {exc}'}
    # Aile dolu, ses üstü çıkışlı akıştır: çıkışı ses altı olan koşunun itkisi
    # onunla kıyaslanmaz (fark ağ farkı olmazdı); debi boğazda belirlenir.
    comparable = ('mass_flow_kg_s', 'discharge_coefficient_2d')
    if not (run.get('outlet_bc') or {}).get('subsonic_cells'):
        comparable += ('thrust_vacuum_n', 'isp_ratio_2d_to_1d')
    resolution = dict(
        resolution, published_grid=compare_published(resolution, {
            n: _number(performance.get(n)) for n in comparable}),
        published_grid_includes_friction=bool(run.get('viscous')))
    block = assess_run(run, grid=grid,
                       ambient_pressure_pa=ambient_pressure_pa,
                       back_pressure_pa=back_pressure_pa,
                       separation=cfd.get('separation'), resolution=resolution,
                       performance=performance)
    q = resolution['quantities']
    cfd['result_validity'] = block
    cfd['validity'] = _stamp(block)
    cfd['outlet_backflow_cells'] = block['outlet_backflow_cells']
    cfd['resolution_statement'] = resolution
    cfd['section_mach'] = section
    cfd['nozzle_performance_2d'] = performance
    for name in ('discharge_coefficient_2d', 'isp_ratio_2d_to_1d'):
        cfd[name] = q[name]['value']
        cfd[f'{name}_gci_percent'] = q[name]['uncertainty_percent']
        cfd[f'{name}_order_observed'] = q[name]['order_observed']
        cfd[f'{name}_status'] = q[name]['status']
    cfd['nozzle_constants_1d'] = _hrma_constants(
        {n: q[n]['value'] for n in ('discharge_coefficient_2d',)})
    profile = (cfd.get('viscous') or {}).get('thermal_profile')
    if isinstance(profile, dict):
        # Isıl FEA köprüsüne giden profil hükmünü yanında taşır.
        profile['result_validity'] = {
            key: block[key] for key in ('schema', 'verdict', 'status',
                                        'reasons')}
        profile['result_validity']['fields'] = {
            'wall_heat_flux': block['fields'].get('wall_heat_flux')}
    return withhold_unresolved_wall(cfd)


def withhold_unresolved_wall(cfd):
    """Cidar tabakası çözülmediyse cidar gradyanından gelen sayılar silinir.

    Sürtünme, cidar kayma gerilmesi ve ısı akısı ilk hücredeki gradyandır:
    ilk hücre sınır tabakadan kalınsa gradyan hücre boyuyla sınırlıdır. ÖLÇÜLDÜ
    (sıvı örnek, 24 Ara 2026): y⁺ 663'te sürtünme 3 N; cidarı çözülmüş ağda
    ``cfd.wall_heat`` yüzlerce N verir. Yanıtta bu yüzden sayı değil neden
    durur (``viscous.wall_withheld``); eğri de çizilemez.

    Hükmü ``fields.wall_shear`` verir (y⁺ ölçülmediyse de çözülmemiş sayılır).
    y⁺ kalır: nedenin kendisidir. Aynı gradyanın işaretini okuyan
    ``cfd_tau_w`` ayrılma üyesi de kapanır.
    """
    viscous = cfd.get('viscous')
    if not isinstance(viscous, dict) or not viscous.get('enabled'):
        return cfd
    field = ((cfd.get('result_validity') or {}).get('fields') or {}).get(
        'wall_shear') or {}
    codes = field.get('reasons') or []
    if field and 'cfd.wall_not_resolved' not in codes:
        return cfd
    note = next((n for n in field.get('notes') or []
                 if n.get('code') == 'cfd.wall_not_resolved'), None)
    if note is None:
        from hrma.cfd.wall_output import Y_PLUS_WALL_RESOLVED
        note = _field_note('cfd.wall_not_resolved', y_plus=None,
                           limit=Y_PLUS_WALL_RESOLVED)
    reason = note['text']['en']
    refused = {'available': False, 'reason': reason,
               'reason_text': dict(note['text']), 'reason_code': note['code']}
    viscous['wall_withheld'] = note
    wall = viscous.get('wall')
    if isinstance(wall, dict):
        wall['shear_Pa'] = wall['heat_flux_W_m2'] = None
    for name in ('wall_heat_W', 'axial_friction_force_on_fluid_N'):
        viscous[name] = None
    for name in ('thermal_profile', 'skin_friction', 'friction'):
        block = viscous.get(name) or {}
        # Kendi nedeniyle zaten reddedilmiş blok o nedeni korur.
        if block.get('available') is False:
            continue
        # Kaynak adı ve hüküm kalır: ısıl hesap bu profili adıyla reddeder.
        viscous[name] = dict(refused, **{
            k: block[k] for k in ('source', 'result_validity') if k in block})
    bartz = viscous.get('bartz_comparison')
    if isinstance(bartz, dict):
        # Bartz serisi bağıntıdır, bu koşunun cidar gradyanı değil: kalır.
        for name in [k for k in bartz if k == 'h_g_cfd'
                     or k.startswith('ratio_')]:
            del bartz[name]
        bartz['ratio_basis'] = reason
    separation = cfd.get('separation')
    criteria = separation.get('criteria') if isinstance(separation, dict) \
        else None
    member = criteria.get('cfd_tau_w') if isinstance(criteria, dict) else None
    if isinstance(member, dict) and member.get('available') is not False:
        from hrma.cfd.separation import _criteria_spread, _empty_member
        criteria['cfd_tau_w'] = _empty_member(
            'cfd_tau_w', member.get('basis_kind') or 'computed_wall_shear',
            reason)
        criteria['cfd_tau_w']['not_available_text'] = dict(note['text'])
        separation['criteria_spread'] = _criteria_spread(criteria)
    return cfd


# ---------------------------------------------------------------------------
# Tüketiciler
# ---------------------------------------------------------------------------
def verdict_of(cfd):
    """Saklanmış bir CFD gövdesinin kararı; kaydı olmayan ``diagnostic_only``."""
    record = rv.assess(cfd, 'cfd')
    return USABLE if record['status'] == rv.STATE_OK else DIAGNOSTIC_ONLY


def gate(cfd, consumer):
    """``result_validity.gate`` — CFD gövdesi için tek satırlık köprü."""
    return rv.gate(cfd, consumer, kind='cfd')


def wall_profile_refusal(profile):
    """CFD'den gelen duvar profili ısıl FEA'ya girebilir mi.

    ``None``: girebilir ya da profil CFD'den gelmiyor (Bartz yolu). Değilse
    ``{'code', 'fallback', 'text', 'validity'}``. Kaydı yanında taşıyan profil
    alan hükmünden (``wall_heat_flux``; karar K15), eski profil koşunun kendi
    yakınsama beyanından okunur; ikisi de yoksa ret (fail-closed).
    """
    from hrma.cfd.wall_output import THERMAL_PROFILE_SOURCE
    if not isinstance(profile, dict) \
            or profile.get('source') != THERMAL_PROFILE_SOURCE:
        return None
    block = profile.get('result_validity')
    if isinstance(block, dict):
        field = (block.get('fields') or {}).get('wall_heat_flux') or {}
        if block.get('verdict') == USABLE and field.get('verdict') == USABLE:
            return None
        notes = [n for n in list(block.get('reasons') or [])
                 + list(field.get('notes') or []) if isinstance(n, dict)]
        status = block.get('status')
    else:
        solution = profile.get('solution_basis')
        record = rv.assess(solution if isinstance(solution, dict) else {},
                           'cfd')
        if record['status'] == rv.STATE_OK:
            return None
        notes, status = [], record['status']
    text = {
        lang: ' '.join([head] + ([(n.get('text') or {}).get(lang, '')
                                  for n in notes] or [f'{tail}: {status}.']))
        for lang, head, tail in (
            ('tr', 'CFD duvar ısısı bu hesapta kullanılamaz.',
             'Koşunun kaydı'),
            ('en', 'The CFD wall heat flux cannot be used in this '
                   'calculation.', 'Record of the run'))}
    return {'code': 'cfd_diagnostic_only', 'fallback': text['en'],
            'text': text, 'status': status,
            'reason_codes': [n.get('code') for n in notes]}
