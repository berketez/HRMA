# -*- coding: utf-8 -*-
"""Teknik ve tam raporun grafikleri: yanıttan, sunucuda.

Katı ve sıvı raporun grafiklerini bugüne kadar eski motor sayfalarının
(``solid.html``, ``liquid.html``) çizim betikleri tarayıcıda kuruyor, istek
``charts`` dizisiyle taşıyordu. Bu modül aynı figürleri aynı yanıt
alanlarından kurar; böylece rapor eski sayfalara bağlı kalmaz.

``report_figures(sonuç, 'solid' | 'liquid', lang)`` Plotly figür metinleri
döndürür; PDF kurucusu onları bugünkü yolundan geçirir
(``chart_render.figure_png``: kaleido, takılırsa matplotlib). Yanıtta verisi
olmayan figür listeye girmez, yerine veri uydurulmaz.

Eskiden farkı (bilerek):
  * Yazı boyu baskıya göre: 1600 px genişlik sayfada ~6,5 inç yer tutar;
    12 px'lik ekran yazısı 3,5 punto basılıyordu. Burada en küçük yazı 26 px.
  * Sıvıda "irtifa" grafiği iki kez gömülüyordu (aynı veri, iki sekme): bir kez.
  * Örnek silindirlerden kurulan üç boyutlu şekil yerine CAD planının gerçek
    parçalarının kesiti (``motor_assembly.build_plan``, STEP ile aynı profil).
"""
import json
import re
from typing import Dict, List, Optional

from hrma.utils.input_guard import finite_number as _num

#: Baskı yazı boyları [px]; PDF grafiği 1600 px genişlikte çizilir.
FONT_PX = 26
TITLE_PX = 32
LINE_PX = 5
#: ISA deniz seviyesi basıncı [bar]; ``isp_sea_level`` bu ortamdadır.
P_SEA_BAR = 1.01325

_OX, _FUEL, _GRAY = '#0b7285', '#c2410c', '#5c6166'

_TEXT = {
    'en': {
        'thrust_t': 'Thrust vs Time', 'thrust': 'Thrust', 'thrust_n': 'Thrust (N)',
        'pressure_t': 'Chamber Pressure vs Time', 'pressure': 'Pressure',
        'pressure_bar': 'Pressure (bar)', 'time_s': 'Time (s)',
        'hold': 'Held at burn-rate regime boundary {p} bar',
        'isp_t': 'Specific Impulse vs Altitude', 'isp': 'Isp (delivered) (s)',
        'isp_own': 'This motor (fixed nozzle)',
        'isp_best': 'Another nozzle, the optimum at each altitude',
        'altitude': 'Altitude (km)', 'engine_t': 'Engine Performance vs Altitude',
        'isp_n': 'Isp (delivered, at altitude)', 'thrust_kn': 'Thrust (kN)',
        'nozzle_t': 'Nozzle Parameters vs Altitude',
        'cf': 'Thrust coefficient C<sub>F</sub> (main chamber nozzle)',
        'eta': 'Nozzle efficiency', 'mach': 'Exit Mach number',
        'ratio': 'C<sub>F</sub>, nozzle efficiency (ratio)',
        'flow_t': 'Engine Flow Diagram', 'ox_tank': 'Oxidizer tank',
        'fuel_tank': 'Fuel tank', 'ox_pump': 'Oxidizer pump',
        'fuel_pump': 'Fuel pump', 'injector': 'Injector', 'chamber': 'Chamber',
        'nozzle': 'Nozzle', 'by_pump': 'from the pump', 'by_tank': 'from the tank',
        'section_t': 'Motor Axial Section (solver geometry)',
        'cad_t': 'Motor Axial Section (CAD model)', 'axial': 'Axial position (mm)',
        'radius': 'Radius (mm)', 'not_published': 'not published'},
    'tr': {
        'thrust_t': 'İtki - Zaman', 'thrust': 'İtki', 'thrust_n': 'İtki (N)',
        'pressure_t': 'Oda Basıncı - Zaman', 'pressure': 'Basınç',
        'pressure_bar': 'Basınç (bar)', 'time_s': 'Zaman (s)',
        'hold': 'Yanma hızı rejim sınırında tutuluyor, {p} bar',
        'isp_t': 'Özgül İtki - İrtifa', 'isp': 'Isp (teslim edilen) (s)',
        'isp_own': 'Bu motor (nozulu sabit)',
        'isp_best': 'Başka nozul: her irtifada en uygunu',
        'altitude': 'İrtifa (km)', 'engine_t': 'İrtifaya Göre Motor Performansı',
        'isp_n': 'Isp (teslim edilen, irtifada)', 'thrust_kn': 'İtki (kN)',
        'nozzle_t': 'İrtifaya Göre Nozul Parametreleri',
        'cf': 'İtki katsayısı C<sub>F</sub> (ana oda nozulu)',
        'eta': 'Nozul verimi', 'mach': 'Çıkış Mach sayısı',
        'ratio': 'C<sub>F</sub>, nozul verimi (oran)',
        'flow_t': 'Motor Akış Şeması', 'ox_tank': 'Oksitleyici tankı',
        'fuel_tank': 'Yakıt tankı', 'ox_pump': 'Oksitleyici pompası',
        'fuel_pump': 'Yakıt pompası', 'injector': 'Enjektör', 'chamber': 'Oda',
        'nozzle': 'Nozul', 'by_pump': 'pompadan', 'by_tank': 'tanktan',
        'section_t': 'Motor Eksenel Kesiti (çözücü geometrisi)',
        'cad_t': 'Motor Eksenel Kesiti (CAD modeli)', 'axial': 'Eksenel konum (mm)',
        'radius': 'Yarıçap (mm)', 'not_published': 'yayımlanmadı'}}

#: CAD parça adları (``motor_assembly`` ``name``): EN, TR, renk
_PARTS = {
    'case_tube': ('Case tube', 'Kasa borusu', '#8a8f94'),
    'chamber_liner_wall': ('Chamber wall', 'Oda cidarı', '#8a8f94'),
    'forward_closure': ('Front closure', 'Ön kapak', '#5c6166'),
    'aft_closure': ('Aft closure', 'Arka kapak', '#5c6166'),
    'liner_tube': ('Liner', 'Astar', '#b08968'),
    'insulation_tube': ('Insulation', 'Yalıtım', '#d9c7a0'),
    'grain_segment': ('Grain', 'Tane', '#c2410c'),
    'fuel_grain': ('Grain', 'Tane', '#c2410c'),
    'nozzle_housing': ('Nozzle', 'Nozul', '#3f4449'),
    'throat_insert': ('Throat insert', 'Boğaz parçası', '#1f2326'),
    'injector_plate': ('Injector plate', 'Enjektör plakası', '#0b7285')}


def _tint(color) -> str:
    """Kutunun açık dolgusu: aynı renk, %12 örtücülük."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return f'rgba({r},{g},{b},0.12)'


def _dig(source, path):
    for key in path.split('.'):
        source = source.get(key) if isinstance(source, dict) else None
    return source


def _fmt(value, digits, unit, lang) -> str:
    value = _num(value)
    if value is None:
        return '—'
    text = f'{value:.{digits}f}'
    return (text.replace('.', ',') if lang == 'tr' else text) + ' ' + unit


def _layout(title, x_title, y_title, lang, **extra) -> Dict:
    axis = {'tickfont': {'size': FONT_PX}, 'automargin': True,
            'showline': True, 'ticks': 'outside'}
    out = {'title': {'text': title, 'font': {'size': TITLE_PX}},
           'font': {'size': FONT_PX}, 'showlegend': False,
           'separators': ',.' if lang == 'tr' else '.,',
           'margin': {'l': 120, 'r': 60, 't': 100, 'b': 110},
           'xaxis': dict(axis, title={'text': x_title,
                                      'font': {'size': FONT_PX}}),
           'yaxis': dict(axis, title={'text': y_title,
                                      'font': {'size': FONT_PX}})}
    out.update(extra)
    return out


def _line(x, y, name, color, **extra) -> Dict:
    out = {'type': 'scatter', 'mode': 'lines', 'x': x, 'y': y, 'name': name,
           'line': {'color': color, 'width': LINE_PX}}
    out.update(extra)
    return out


def _curve(curve, field, end_field):
    """Zaman eğrisi + çözücünün tükeniş kapanışı (``burnout_end``)."""
    x, y = list(curve.get('time') or []), list(curve.get(field) or [])
    if not x or len(x) != len(y):
        return None
    end = curve.get('burnout_end') or {}
    if _num(end.get('time_s')) is not None and _num(end.get(end_field)) is not None:
        x.append(end['time_s'])
        y.append(end[end_field])
    return x, y


def _solid_curves(result, lang) -> List[Dict]:
    t, curve = _TEXT[lang], result.get('thrust_curve')
    if not isinstance(curve, dict):
        return []
    out = []
    for field, end, title, name, y_title, color in (
            ('thrust', 'thrust_n', t['thrust_t'], t['thrust'], t['thrust_n'], _OX),
            ('pressure', 'pressure_bar', t['pressure_t'], t['pressure'],
             t['pressure_bar'], _FUEL)):
        points = _curve(curve, field, end)
        if points is None:
            continue
        layout = _layout(title, t['time_s'], y_title, lang)
        layout['shapes'], layout['annotations'] = [], []
        for hold in curve.get('regime_boundary_hold') or []:
            t0, t1 = _num(hold.get('t_start_s')), _num(hold.get('t_end_s'))
            if t0 is None or t1 is None:
                continue
            layout['shapes'].append(
                {'type': 'rect', 'xref': 'x', 'yref': 'paper', 'x0': t0,
                 'x1': t1, 'y0': 0, 'y1': 1, 'layer': 'below',
                 'fillcolor': 'rgba(194,65,12,0.14)', 'line': {'width': 0}})
            layout['annotations'].append(
                {'xref': 'x', 'yref': 'paper', 'x': t1, 'y': 0.06,
                 'xanchor': 'right', 'yanchor': 'bottom', 'showarrow': False,
                 'font': {'size': FONT_PX, 'color': '#7c2d12'},
                 'bgcolor': 'rgba(255,255,255,0.85)',
                 'text': t['hold'].format(
                     p=_fmt(hold.get('pressure_bar'), 1, '', lang).strip())})
        out.append({'data': [_line(*points, name, color)], 'layout': layout})
    return out


def _altitude(result, *fields):
    rows = result.get('altitude_performance')
    if isinstance(rows, dict):
        rows = rows.get('altitude_performance')
    rows = [r for r in rows or [] if isinstance(r, dict)
            and _num(r.get('altitude')) is not None]
    if len(rows) < 2:
        return None
    km = [r['altitude'] / 1000 for r in rows]
    return km, [[_num(r.get(f)) for r in rows] for f in fields]


def _solid_isp(result, lang) -> List[Dict]:
    """Motorun kendi eğrisi ve her irtifada yeniden seçilen nozulunki.

    ``altitude_performance`` satırlarının her biri BAŞKA bir nozuldur (o
    irtifanın en uygun genişleme oranı). Tek başına çizilince motorun özgül
    itkisi sanılıyordu: örnek motorda 50 km'de 175 s, oysa vakum değeri 141,5 s.
    Sabit nozulda Isp ortam basıncıyla doğrusaldır; iki ucu yayımlanan deniz
    seviyesi ve vakum değerleridir. Nozul deniz seviyesinde ayrılıyorsa bu
    doğrusallık yoktur, motorun eğrisi çizilmez.
    """
    t, data = _TEXT[lang], _altitude(result, 'specific_impulse', 'pressure')
    if data is None or all(v is None for v in data[1][0]):
        return []
    km, (best, bar) = data
    mark = dict(mode='lines+markers', marker={'size': 13})
    lines, vac, sea = [], _num(result.get('isp_vacuum')), _num(
        result.get('isp_sea_level'))
    split = (result.get('nozzle_flow_separation') or {}).get('separated')
    if None not in (vac, sea, *bar) and not split:
        lines.append(_line(km, [vac - (vac - sea) * p / P_SEA_BAR
                                for p in bar], t['isp_own'], '#0f766e', **mark))
    other = _line(km, best, t['isp_best'], _GRAY, **mark)
    other['line']['dash'] = 'dash'
    return [{'data': lines + [other], 'layout': _legend(
        _layout(t['isp_t'], t['altitude'], t['isp'], lang))}]


def _legend(layout) -> Dict:
    layout['showlegend'] = True
    layout['legend'] = {'orientation': 'h', 'x': 0, 'y': -0.2,
                        'font': {'size': FONT_PX}}
    layout['margin'] = {'l': 120, 'r': 130, 't': 100, 'b': 200}
    return layout


def _second_axis(title) -> Dict:
    return {'overlaying': 'y', 'side': 'right', 'showgrid': False,
            'tickfont': {'size': FONT_PX}, 'automargin': True,
            'title': {'text': title, 'font': {'size': FONT_PX}}}


def _liquid_altitude(result, lang) -> List[Dict]:
    t, out = _TEXT[lang], []
    data = _altitude(result, 'specific_impulse', 'thrust')
    if data and any(v is not None for v in data[1][0]):
        km, (isp, thrust) = data
        kn = [None if v is None else v / 1000 for v in thrust]
        layout = _legend(_layout(t['engine_t'], t['altitude'], t['isp'], lang,
                                 yaxis2=_second_axis(t['thrust_kn'])))
        # Debi sabitse itki = Isp × sabit: iki eksen aynı orana kilitlenir,
        # üst üste düşme ölçek rastlantısı değil özdeşliktir (eski sayfanın
        # kuralı). Oran nokta nokta sabit değilse eksenler serbest kalır.
        k = [b / a for a, b in zip(isp, kn) if a and b is not None]
        full = [v for v in isp if v is not None]
        if k and max(k) - min(k) <= 1e-6 * max(k):
            pad = (max(full) - min(full)) * 0.06 or abs(max(full)) * 0.05
            lo, hi = min(full) - pad, max(full) + pad
            layout['yaxis']['range'] = [lo, hi]
            layout['yaxis2']['range'] = [lo * k[0], hi * k[0]]
        out.append({'data': [
            _line(km, isp, t['isp_n'], _OX, yaxis='y'),
            _line(km, kn, t['thrust_kn'], _FUEL, mode='markers', yaxis='y2',
                  marker={'size': 22, 'color': 'rgba(0,0,0,0)',
                          'line': {'color': _FUEL, 'width': 4}})],
            'layout': layout})
    data = _altitude(result, 'thrust_coefficient', 'nozzle_efficiency',
                     'exit_mach_number')
    if data and any(v is not None for s in data[1] for v in s):
        km, (cf, eta, mach) = data
        mark = dict(mode='lines+markers', marker={'size': 13})
        eta_line = _line(km, eta, t['eta'], '#0f766e', yaxis='y', **mark)
        eta_line['line']['dash'] = 'dot'
        out.append({'data': [_line(km, cf, t['cf'], _OX, yaxis='y', **mark),
                             eta_line,
                             _line(km, mach, t['mach'], '#b91c1c', yaxis='y2',
                                   **mark)],
                    'layout': _legend(_layout(
                        t['nozzle_t'], t['altitude'], t['ratio'], lang,
                        yaxis2=_second_axis(t['mach'])))})
    return out


def _flow_diagram(result, lang) -> List[Dict]:
    """Besleme → enjektör → oda → nozul; kutular iz olarak çizilir."""
    t, feed = _TEXT[lang], result.get('feed_system')
    if not isinstance(feed, dict):
        return []
    flows, drops = feed.get('mass_flow_rates') or {}, feed.get('pressure_drops') or {}
    pumped = bool(feed.get('turbopump'))
    data, notes = [], []

    def box(x0, y0, x1, y1, color, title, value='', path=None):
        px, py = path or ([x0, x1, x1, x0, x0], [y0, y0, y1, y1, y0])
        data.append({'type': 'scatter', 'mode': 'lines', 'x': px, 'y': py,
                     'fill': 'toself', 'fillcolor': _tint(color),
                     'line': {'color': color, 'width': 3}, 'name': title})
        notes.append({'x': (x0 + x1) / 2, 'y': (y0 + y1) / 2,
                      'text': title + (f'<br>{value}' if value else ''),
                      'showarrow': False, 'align': 'center',
                      'font': {'size': FONT_PX, 'color': '#1b1f23'}})

    def arrow(x0, y0, x1, y1, color, text='', dy=0.34):
        notes.append({'x': x1, 'y': y1, 'ax': x0, 'ay': y0, 'axref': 'x',
                      'ayref': 'y', 'text': '', 'showarrow': True,
                      'arrowhead': 2, 'arrowsize': 1.2, 'arrowwidth': 4,
                      'arrowcolor': color})
        if text:
            notes.append({'x': (x0 + x1) / 2, 'y': (y0 + y1) / 2 + dy,
                          'text': text, 'showarrow': False,
                          'font': {'size': FONT_PX - 2, 'color': color}})

    for y, side, color, tank, pump, flow, out_bar in (
            (7.2, 'oxidizer_tank', _OX, 'ox_tank', 'ox_pump', 'oxidizer',
             drops.get('pump_discharge_pressure_ox')),
            (2.8, 'fuel_tank', _FUEL, 'fuel_tank', 'fuel_pump', 'fuel',
             drops.get('pump_discharge_pressure_fuel'))):
        box(0.0, y - 0.75, 2.5, y + 0.75, color, t[tank], _fmt(
            _dig(feed, f'tanks.{side}.pressure'), 1, 'bar', lang))
        amount, turn = _fmt(flows.get(flow), 2, 'kg/s', lang), 1 if y > 5 else -1
        if pumped:
            box(4.0, y - 0.75, 6.7, y + 0.75, _GRAY, t[pump],
                _fmt(out_bar, 0, 'bar', lang))
            arrow(2.5, y, 4.0, y, color, amount, 1.0 * turn)
        arrow(6.7 if pumped else 2.5, y, 8.0, y - 0.7 * turn, color)
    fed = drops.get('pump_discharge_pressure_ox') if pumped else _dig(
        feed, 'tanks.oxidizer_tank.pressure')
    fed_text = t['not_published'] if _num(fed) is None else (
        _fmt(fed, 0 if pumped else 1, 'bar', lang) + '<br>'
        + t['by_pump' if pumped else 'by_tank'])
    box(8.0, 3.0, 9.9, 7.0, '#a16207', t['injector'], fed_text)
    box(10.4, 4.0, 12.3, 6.0, '#c2410c', t['chamber'],
        _fmt(result.get('chamber_pressure'), 0, 'bar', lang))
    box(12.6, 4.0, 14.4, 6.0, '#0f766e', t['nozzle'], path=(
        [12.6, 12.6, 14.4, 14.4, 12.6], [4.55, 5.45, 6.2, 3.8, 4.55]))
    arrow(9.9, 5.0, 10.4, 5.0, '#a16207')
    arrow(12.3, 5.0, 12.6, 5.0, '#c2410c')
    layout = _layout(t['flow_t'], '', '', lang, annotations=notes)
    layout['xaxis'] = {'visible': False, 'range': [-0.2, 14.6]}
    layout['yaxis'] = {'visible': False, 'range': [1.2, 8.8]}
    layout['margin'] = {'l': 20, 'r': 20, 't': 100, 'b': 20}
    return [{'data': data, 'layout': layout}]


#: Rapor sözlüğünde deseni olmayan iki metnin Türkçesi
_SECTION_TR = ((re.compile(r'^Final port Ø(\d+)\.(\d) mm$'), r'Son port Ø\1,\2 mm'),
               (re.compile(r'^(\w+) contour: '), r'\1 konturu: '))


def _section_text(text, lang):
    if lang == 'tr' and isinstance(text, str):
        for pattern, new in _SECTION_TR:
            text = pattern.sub(new, text)
    return text


def _outer_radius(figure, name) -> Optional[float]:
    """Adı verilen izlerin en büyük yarıçapı (figürün kendi verisinden)."""
    values = [v for trace in figure['data'] if trace.get('name') == name
              for v in (trace.get('y') or []) if _num(v) is not None]
    return max(values) if values else None


def _solver_section(result, lang) -> List[Dict]:
    """Çözücü geometrisinin eksenel kesiti: yanıtın kendi figürü.

    İz verisi aynen kalır; yazı ve çizgi boyu baskıya büyütülür, büyüyen
    yazının çizime bindiği iki not (boğaz çapı, ıraksak açısı) yer değiştirir.
    Kalan metinler İngilizcedir, PDF kurucusu rapor diline sözlükle çevirir.
    """
    raw = _dig(result, 'plots.motor')
    if not isinstance(raw, str) or not raw:
        return []
    try:
        figure = json.loads(raw)
    except ValueError:
        return []
    layout = figure.get('layout') if isinstance(figure, dict) else None
    if not isinstance(layout, dict) or not figure.get('data'):
        return []
    layout.pop('template', None)
    layout['title'] = {'text': _TEXT[lang]['section_t'],
                       'font': {'size': TITLE_PX}}
    layout['font'] = {'size': FONT_PX}
    for name in ('xaxis', 'yaxis'):
        axis = layout.setdefault(name, {})
        axis['tickfont'] = {'size': FONT_PX}
        axis['automargin'] = True
        if isinstance(axis.get('title'), dict):
            axis['title']['font'] = {'size': FONT_PX}
            axis['title'].pop('standoff', None)
    chamber = _outer_radius(figure, 'Chamber wall') or 0.0
    nozzle = _outer_radius(figure, 'Nozzle') or 0.0
    for note in layout.get('annotations') or []:
        note['font'] = dict(note.get('font') or {}, size=FONT_PX,
                            color='#1b1f23')
        note.pop('bgcolor', None)
        text = note.get('text') or ''
        if text.startswith('Ø<sub>t'):
            # geniş nozulda boğazın sağındaki boşluğa, dar nozulda üstüne
            inside = nozzle > 1.2 * chamber
            note.update({'textangle': 0, 'xanchor': 'left',
                         'xshift': 14 if inside else 0,
                         'y': 0.0 if inside else 0.8 * chamber,
                         'yanchor': 'bottom', 'yshift': 0})
        elif 'contour:' in text or 'divergent:' in text:
            note.update({'xref': 'paper', 'yref': 'paper', 'x': 1.0, 'y': 1.0,
                         'xanchor': 'right', 'yanchor': 'bottom',
                         'xshift': 0, 'yshift': 0, 'showarrow': False})
        note['text'] = _section_text(text, lang)
    for trace in figure['data']:
        trace['name'] = _section_text(trace.get('name'), lang)
    layout.pop('width', None)
    layout.pop('height', None)
    layout['legend'] = {'orientation': 'h', 'x': 0, 'y': -0.2,
                        'font': {'size': FONT_PX}}
    layout['margin'] = {'l': 120, 'r': 60, 't': 100, 'b': 200}
    return [figure]


def _cad_section(result, motor_type, lang) -> List[Dict]:
    """CAD planının (STEP ile aynı profil) eksenden geçen kesiti."""
    t = _TEXT[lang]
    try:
        from hrma.export.motor_assembly import build_plan
        parts = build_plan(result, motor_type).get('parts') or []
    except Exception:                                     # noqa: BLE001
        return []            # plan kurulamıyorsa kesit yoktur, uydurulmaz
    data, seen = [], set()
    for part in parts:
        points = _dig(part, 'geometry.profile_rz_mm')
        if not points or len(points) < 3:
            continue
        name = str(part.get('name') or '')
        key = next((k for k in _PARTS if name == k or name.startswith(k)), None)
        en, tr, color = _PARTS.get(key, (name.replace('_', ' '),) * 2 + (_GRAY,))
        label = tr if lang == 'tr' else en
        x, r = [p[0] for p in points], [p[1] for p in points]
        # iki yarı tek iz: aralarındaki boş nokta poligonları ayırır
        data.append({'type': 'scatter', 'mode': 'lines', 'fill': 'toself',
                     'x': x + x[:1] + [None] + x + x[:1],
                     'y': r + r[:1] + [None] + [-v for v in r + r[:1]],
                     'fillcolor': color, 'line': {'color': '#1b1f23', 'width': 1.5},
                     'name': label, 'legendgroup': label,
                     'showlegend': label not in seen})
        seen.add(label)
    if not data:
        return []
    layout = _legend(_layout(t['cad_t'], t['axial'], t['radius'], lang))
    layout['yaxis'].update({'scaleanchor': 'x', 'scaleratio': 1})
    ends = [v for trace in data for v in trace['x'] if v is not None]
    pad = 0.03 * (max(ends) - min(ends))
    layout['xaxis']['range'] = [min(ends) - pad, max(ends) + pad]
    return [{'data': data, 'layout': layout}]


def report_figures(result: Dict, motor_type: str, lang: str = 'en') -> List[str]:
    """Raporun grafikleri, sırasıyla Plotly JSON metni olarak."""
    lang = lang if lang in _TEXT else 'en'
    if not isinstance(result, dict):
        return []
    if motor_type == 'solid':
        figures = (_solid_curves(result, lang) + _solver_section(result, lang)
                   + _cad_section(result, motor_type, lang)
                   + _solid_isp(result, lang))
    elif motor_type == 'liquid':
        figures = (_solver_section(result, lang) + _liquid_altitude(result, lang)
                   + _flow_diagram(result, lang)
                   + _cad_section(result, motor_type, lang))
    else:
        return []
    return [json.dumps(f, ensure_ascii=False) for f in figures]
