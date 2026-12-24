"""Hibrit motorun maliyeti: imalat dökümü x birim fiyat, belirsizlik bandıyla.

ÖH V310 HİBRİT-İMALAT (22 Ara 2026). Alan adları katı motorun
``_calculate_cost_analysis`` çıktısıyla aynıdır (``material_costs_usd``,
``manufacturing_costs_usd``, ``development_costs_usd``, ``cost_per_flight``,
``basis``). Fiyatı ya da süresi bulunamayan kalem ``not_priced`` kalır; o
durumda toplam alanı ``None``dır ve yalnız fiyatlanan kısmın ara toplamı
(``priced_subtotal_usd``) bandıyla yayımlanır.

Band: her satırın alt/üst ucu tek tek denenir (öteki satırlar anmada), çıkan
sapmalar bağımsız sayılıp kareleri toplanır. En kötü hâl (bütün satırlar aynı
yönde) ayrı alandadır.
"""

import math

from hrma.analysis import hybrid_manufacturing as hm
from hrma.data import manufacturing_rates as mr

SCHEMA_ID = 'hrma.hybrid_cost.v1'

#: ``material_costs_usd`` kalemleri: katı motorunkiler + ``injector``.
MATERIAL_KEYS = ('insulation', 'nozzle', 'propellant', 'case_materials',
                 'injector', 'hardware')


def _part_cost(t, book):
    """``(malzeme USD ya da None, {kova: USD}, eksik satırlar)``."""
    eksik, malzeme = [], 0.0
    if t.reason:
        return None, {}, [t.reason]
    if t.material_rate:
        try:
            kg = t.material_qty
            if t.route == 'hand_tig':
                kg = kg * book('tig_filler_factor')
            malzeme = kg * (book(t.material_rate)
                            if t.material_rate in mr.RATES
                            else _yok(t.material_rate))
        except hm.RateMissing as e:
            malzeme = None
            eksik.append(e.name)
    elif t.category != 'shop':
        malzeme = None
        eksik.append(f'price of {t.material}')
    kova = {}
    for o in t.ops:
        try:
            kur, is_ = o.billed_hours(book)
            usd = (kur + is_ * t.quantity) * book(o.rate)
            kova[o.bucket] = kova.get(o.bucket, 0.0) + usd
        except hm.RateMissing as e:
            eksik.append(e.name)
    return malzeme, kova, eksik


def _yok(ad):
    raise hm.RateMissing(ad)


def _subtotal(kalemler, book):
    """Fiyatlanan kısmın toplamı [USD]."""
    top = 0.0
    for t in kalemler:
        m, kova, _e = _part_cost(t, book)
        top += (m or 0.0) + sum(kova.values())
    return top


def _round(v, n=2):
    return None if v is None else round(v, n)


def priced_band(kalemler, book=None):
    """Fiyatlanan ara toplamın bandı ve satır duyarlıkları.

    ``low``/``high``: satır sapmalarının kareler toplamı; ``worst_low`` /
    ``worst_high``: her satır kendi elverişsiz ucunda. Kullanıcının kendi
    değerleri (``book.user``) sabittir: bant yalnız tablo satırlarından."""
    book = book or hm.RateBook()
    ben = book.user

    def defter(ek):
        return hm.RateBook(ek, user=ben)
    anma = _subtotal(kalemler, book)
    adlar = sorted(n for n in book.used
                   if n in mr.RATES and n not in ben
                   and mr.rate(n)['value'] is not None)
    ust, alt, satir, kotu_ust, kotu_alt = 0.0, 0.0, [], {}, {}
    for n in adlar:
        r = mr.rate(n)
        fark = {v: _subtotal(kalemler, defter({n: v})) - anma
                for v in (r['low'], r['high'])}
        buyuk, kucuk = max(0.0, *fark.values()), min(0.0, *fark.values())
        ust, alt = ust + buyuk ** 2, alt + kucuk ** 2
        kotu_ust[n] = max(fark, key=fark.get)
        kotu_alt[n] = min(fark, key=fark.get)
        satir.append({'rate': n, 'down_usd': _round(kucuk),
                      'up_usd': _round(buyuk),
                      'confidence': r['confidence']})
    satir.sort(key=lambda s: (s['down_usd'] - s['up_usd'], s['rate']))
    return {
        'low': _round(anma - math.sqrt(alt)), 'nominal': _round(anma),
        'high': _round(anma + math.sqrt(ust)),
        'worst_low': _round(_subtotal(kalemler, defter(kotu_alt))),
        'worst_high': _round(_subtotal(kalemler, defter(kotu_ust))),
        'basis': 'one rate at a time between its low and high value, root sum '
                 'of squares; worst case moves every rate together'
                 + ('; the rates you entered are held fixed' if ben else ''),
        'drivers': satir[:8]}


def _line(t, book):
    m, kova, eksik = _part_cost(t, book)
    tam = not eksik
    top = (m or 0.0) + sum(kova.values())
    band = priced_band([t], hm.RateBook(user=book.user))
    return {'id': t.id, 'name': t.name, 'material': t.material,
            'mass_kg': t.mass_kg, 'quantity': t.quantity,
            'material_usd': _round(m),
            'work_usd': {k: _round(v) for k, v in kova.items()},
            'total_usd': _round(top) if tam else None,
            'priced_subtotal_usd': _round(top),
            'band_usd': {k: band[k] for k in ('low', 'high')},
            'status': 'ok' if tam else 'not_priced',
            'missing_rates': sorted(set(eksik)),
            'price_rate': t.material_rate}


BASIS = ('Parametric estimate from the part list: bought stock mass x unit '
         'price plus operation hours x shop rate. Shared unit prices come '
         'from SOLID_COST_PARAMS. Not a quotation. Items without a published '
         'price or time are not_priced and the totals stay empty.')


def _rate_row(ad, ben):
    """Yayımlanan birim satırı; kullanıcının değeri kaynağıyla karışmaz."""
    r = mr.rate(ad)
    if ad not in ben:
        return dict(r, origin='table')
    return dict(r, value=ben[ad], low=None, high=None, source='user input',
                date=None, confidence=None, origin='user',
                table_value=r['value'], table_source=r['source'])


def cost_analysis(tk, total_impulse_ns=None, rates=None):
    """``MotorTakeoff`` -> ``cost_analysis`` bloğu. ``rates``: kullanıcının
    birim fiyat ve süreleri (``hybrid_manufacturing.check_user_rates``)."""
    ben = hm.check_user_rates(rates)
    book = hm.RateBook(user=ben)
    hepsi = tk.parts + tk.shop
    parca = [_line(t, book) for t in tk.parts]
    isler = [_line(t, book) for t in tk.shop]
    takim = [_line(t, book) for t in tk.tooling]
    cizilmeyen = [p['id'] for p in tk.missing_parts] + \
        [p['id'] for p in tk.rejected_parts]

    # --- malzeme ---
    mal, mal_ara = {}, 0.0
    fiyatsiz = []
    for k in MATERIAL_KEYS:
        satir = [(t, _part_cost(t, book)[0]) for t in tk.parts
                 if t.category == k]
        yok = [t.id for t, v in satir if v is None]
        ara = sum(v for _t, v in satir if v is not None)
        mal_ara += ara
        mal[k] = None if yok else _round(ara)
        fiyatsiz += yok
    fiyatsiz += cizilmeyen
    mal['total_materials'] = None if fiyatsiz else _round(mal_ara)
    mal['priced_subtotal_usd'] = _round(mal_ara)
    mal['unpriced_items'] = fiyatsiz
    y = next((t for t in tk.parts if t.category == 'propellant'), None)
    mal['propellant_cost_basis'] = (
        f'{mr.rate(y.material_rate)["value"]:.2f} USD/kg, '
        + mr.rate(y.material_rate)['source']
        if y and y.material_rate in mr.RATES else
        'not_priced: no unit price row for this fuel')
    mal['case_mass_kg'] = _round(sum(
        t.mass_kg or 0.0 for t in tk.parts
        if t.category == 'case_materials'), 4)
    mal['case_cost_basis'] = ('bought stock of tube, flanges and weld filler; '
                              'unit price by material family')

    # --- işçilik ---
    man, man_ara, eksik_kova = {}, 0.0, {}
    for k in hm.BUCKETS:
        ara = 0.0
        for t in hepsi:
            for o in t.ops:
                if o.bucket != k:
                    continue
                try:
                    kur, is_ = o.billed_hours(book)
                    ara += (kur + is_ * t.quantity) * book(o.rate)
                except hm.RateMissing as e:
                    eksik_kova.setdefault(k, set()).add(e.name)
        man_ara += ara
        man[k] = None if k in eksik_kova else _round(ara)
        man.setdefault('priced_subtotals_usd', {})[k] = _round(ara)
    reddedilen = [t.id for t in tk.parts if t.reason]
    man['unpriced_items'] = {k: sorted(v) for k, v in eksik_kova.items()}
    man['total_manufacturing'] = None if (
        eksik_kova or reddedilen or cizilmeyen) else _round(man_ara)
    man['priced_subtotal_usd'] = _round(man_ara)

    # --- bir kerelik ---
    tk_usd = _subtotal(tk.tooling, book)
    tk_eksik = any(ln['status'] != 'ok' for ln in takim)
    dev = {'design': None, 'testing': None, 'certification': None,
           'tooling': None if tk_eksik else _round(tk_usd),
           'total_development': None, 'priced_subtotal_usd': _round(tk_usd),
           'unpriced_items': ['design', 'testing', 'certification']
           + (['tooling'] if tk_eksik else []),
           'basis': 'only the fuel tooling is computed; design, test and '
                    'certification have no published rate'}

    band = priced_band(hepsi, hm.RateBook(user=ben))
    tam = mal['total_materials'] is not None \
        and man['total_manufacturing'] is not None
    ara = mal_ara + man_ara
    ns = total_impulse_ns if isinstance(total_impulse_ns, (int, float)) \
        and not isinstance(total_impulse_ns, bool) \
        and math.isfinite(total_impulse_ns) and total_impulse_ns > 0 else None
    eksik = sorted({e for ln in parca + isler for e in ln['missing_rates']})
    return {
        'schema': SCHEMA_ID, 'status': 'ok', 'complete': tam,
        'material_costs_usd': mal, 'manufacturing_costs_usd': man,
        'development_costs_usd': dev,
        'cost_per_flight': {
            'recurring_cost_usd': _round(ara) if tam else None,
            'recurring_cost_status': 'ok' if tam else 'not_priced',
            'cost_per_ns_impulse': _round(ara / ns, 4) if tam and ns
            else None,
            'priced_subtotal_usd': _round(ara),
            'band_usd': band},
        'parts': parca, 'shop_work': isler, 'tooling': takim,
        'not_priced': {
            'parts_not_drawn': cizilmeyen,
            'missing_rates': [{'rate': n, 'reason': (
                mr.RATES.get(n) or {}).get('note') or 'no row in '
                'manufacturing_rates', 'items': sorted(
                    ln['id'] for ln in parca + isler
                    if n in ln['missing_rates'])} for n in eksik]},
        'rates': [_rate_row(n, ben) for n in sorted(book.used)
                  if n in mr.RATES],
        'user_rates': ben,
        'warnings': [{
            'code': 'cost_total_incomplete', 'severity': 'warning',
            'params': {'missing_rates': eksik, 'parts': cizilmeyen},
            'fallback': 'The total is not published: '
                        f'{len(eksik)} prices or times have no source'
                        + (f' and {len(cizilmeyen)} part(s) are not drawn'
                           if cizilmeyen else '')}] if not tam else [],
        'source': 'hrma.data.manufacturing_rates; shared prices from '
                  'SOLID_COST_PARAMS',
        'band_source': mr.AACE_SOURCE,
        'basis': BASIS}


def analyze_hybrid(motor_data, injector=None, plan=None, rates=None):
    """Tek giriş: ``/calculate`` yanıtının ``motor`` ve ``injector`` blokları
    -> ``{'manufacturing_analysis', 'cost_analysis'}``. ``plan`` verilirse
    ``size_full_motor`` yeniden koşulmaz (~11 s). ``rates``: kullanıcının
    kendi birim fiyat ve süreleri; boş satırları doldurur, dolu satırın
    yerine geçer."""
    from hrma.export.assembly_model import AssemblyError
    try:
        if not isinstance(motor_data, dict):
            raise hm.PlanError('motor_result_missing',
                               'the solver result is not a dictionary')
        if plan is None:
            from hrma.export.assembly_full import size_full_motor
            plan = size_full_motor(motor_data, 'hybrid', injector=injector)
        ben = hm.check_user_rates(rates)
        tk = hm.take_off(plan, motor_data)
        return {'manufacturing_analysis': hm.manufacturing_analysis(
                    tk, hm.RateBook(user=ben)),
                'cost_analysis': cost_analysis(
                    tk, motor_data.get('total_impulse'), ben)}
    except (hm.PlanError, AssemblyError, ValueError, LookupError,
            TypeError) as e:
        kod = getattr(e, 'code', None) or 'part_list_not_available'
        r = hm.rejected_block(kod, str(e) or type(e).__name__)
        return {'manufacturing_analysis': r,
                'cost_analysis': dict(r, schema=SCHEMA_ID, source=__name__)}


__all__ = ['analyze_hybrid', 'cost_analysis', 'priced_band']
