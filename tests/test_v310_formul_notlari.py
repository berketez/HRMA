"""Formüller sayfasının notları programın kullandığı kuralı söyler (3.1.0).

24 Ara 2026 incelemesi: 2.3 çan açılarının Rao çizelgesinden okunduğunu yazıyordu, sıvı
motor sabit 8,5° ve yaysız boy kullanıyor; 8.2 tasarım basıncını 1,5·Pc veriyordu, üç
motorun cidar hesabı 1,0·Pc kullanıyor. Sayılar programın kendi sabitlerinden kurulur.
"""
import math
import re
from pathlib import Path

import pytest

from hrma.analysis.structural_analysis import STRUCTURAL_DESIGN_PRESSURE_FACTOR
from hrma.engines.hybrid_rocket_engine import (
    HYBRID_DESIGN_PRESSURE_FACTOR, structural_design_margin)
from hrma.engines.liquid_rocket_engine import NOZZLE_TYPE_GEOMETRY

KOK = Path(__file__).resolve().parents[1]
S = (KOK / 'hrma/static/js/i18n_formulas.js').read_text(encoding='utf-8')


def _not(k):
    en, tr = re.findall(r"'%s': '((?:[^'\\]|\\.)*)'" % re.escape(k), S)
    return en.replace("\\'", "'"), tr.replace("\\'", "'")


def test_can_notu_sivi_motorun_kuralini_verir():
    g, eps = NOZZLE_TYPE_GEOMETRY['bell_80'], 12.0
    a = math.radians(15.0)
    yaysiz = g['length_fraction'] * (math.sqrt(eps) - 1) / math.tan(a)
    yayli = yaysiz + g['length_fraction'] * 1.5 * (1 / math.cos(a) - 1) / math.tan(a)
    pay = 100 * (1 - yaysiz / yayli)
    en, tr = _not('fx.s2_3.info')
    assert f"θ_n = {g['half_angle']:.0f}°" in en and f"θ_n = {g['half_angle']:.0f}°" in tr
    assert f"θ_e = {g['exit_angle']}°" in en
    assert ('θ_e = %s°' % g['exit_angle']).replace('.', ',') in tr
    assert f'{pay:.0f}% shorter' in en and f'%{pay:.0f} kısa' in tr


@pytest.mark.parametrize('dil', (0, 1))
def test_tasarim_basinci_notu_motorlarin_katsayisini_verir(dil):
    # Notun kuralı: pay ile hedef çarpılmaz, büyük olan geçer; hedef payı aşınca gerilme
    # oda basıncında alınır. Beklenen sayı işlevin kendisinden okunur.
    assert HYBRID_DESIGN_PRESSURE_FACTOR == 1.0
    pay = STRUCTURAL_DESIGN_PRESSURE_FACTOR
    assert structural_design_margin(2 * pay) == (1.0, 2 * pay)
    assert structural_design_margin(pay / 2) == (1.0, pay)
    m = _not('fx.s8_2.model_note')[dil]
    yazi = f'{pay:g}' if dil == 0 else f'{pay:g}'.replace('.', ',')
    assert m.count(yazi) == 2, m
    assert ('are not multiplied, the larger one governs' if dil == 0
            else 'çarpılmaz, büyük olan geçer') in m
    assert ('chamber pressure' if dil == 0 else 'oda basıncında') in m


def test_sayfa_ve_sozluk_ayni_notu_tasir():
    h = (KOK / 'hrma/templates/formulas.html').read_text(encoding='utf-8')
    for k in ('fx.s2_3.info', 'fx.s8_2.model_note'):
        ic = re.search(r'data-i18n="%s">(.*?)</span>' % re.escape(k), h, re.S).group(1)
        assert ic.replace('&amp;', '&') == _not(k)[0], k


def test_sivi_motorun_boyu_yaysizdir():
    kaynak = (KOK / 'hrma/engines/liquid_rocket_engine.py').read_text(encoding='utf-8')
    assert "self.L_nozzle = l_conical_15 * geom['length_fraction']" in kaynak


def test_turkce_metinde_ondalik_virgulle_yazilir():
    """Türkçe sözlükte noktalı sayı yalnız bölüm ve denklem numarası ya da binlik ayraçtır (DIL-01)."""
    tr = S[S.index("tr: {") if "tr: {" in S else S.index("'tr'"):]
    kalan = []
    for k, v in re.findall(r"'(fx\.[^']+)': '((?:[^'\\]|\\.)*)'", tr):
        if k.endswith('.h'):
            continue
        for x in re.finditer(r'\d+(?:\.\d+)+', v):
            once, son = v[max(0, x.start() - 10):x.start()], v[x.end():x.end() + 8]
            if re.search(r'(Bölüm |Böl\. |§|Denk\. |DoD |DESR )$', once) or re.match(r' bölüm', son):
                continue
            if re.fullmatch(r'\d{1,3}(?:\.000)+', x.group(0)):
                continue
            kalan.append((k, x.group(0)))
    assert [q for q in kalan if not q[0].startswith('fx.s10_2')] == []
