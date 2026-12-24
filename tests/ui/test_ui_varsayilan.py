"""Boş bırakılan alanların satırı (24 Ara 2026): "Soğutma none; Oda çapı 0 mm" yazıyordu.

Beklenti sunucunun ``defaults_applied`` listesinden kurulur: HRMA'nın kendisinin
hesapladığı alan (``not_supplied_solver_derives``, değeri 0) sayı olarak
yazılmaz, kullanılmayan varsayılan (``applied: false``) hiç yazılmaz, seçim
kutusunun değeri ekrandaki seçenek adıyla yazılır.
"""
import re

import pytest

from tests.ui.test_ui_ilk_kullanici import ac, hesapla

UC = {'hibrit': '/calculate', 'kati': '/calculate_solid', 'sivi': '/calculate_liquid'}
#: boş sıvı formu bu üçü girilmeden hesaplanmaz (422, neyin eksik olduğu yazar)
GIRILEN = {'sivi': (('thrust', '20000'), ('chamber_pressure', '45'), ('mixture_ratio', '2.2'))}


@pytest.mark.parametrize('tur', sorted(UC))
@pytest.mark.parametrize('dil', ['en', 'tr'])
def test_varsayilan_satiri_okunur(tarayici, tur, dil):
    s = ac(tarayici, '/yeni/' + tur, dil)
    yanit = []
    s.on('response', lambda r: yanit.append(r) if r.url.endswith(UC[tur]) else None)
    for ad, deger in GIRILEN.get(tur, ()):
        s.fill('#' + ad, deger)
    hesapla(s)
    j = yanit[-1].json()
    liste = [k for k in (j.get('defaults_applied') or (j.get('motor') or {}).get('defaults_applied') or [])
             if k.get('applied') is not False]
    satir = s.evaluate("""() => { const d = document.querySelector('[data-varsayilan]');
        return d && [...d.querySelectorAll('p')].map(p => p.textContent); }""")
    s.context.close()
    if not liste:
        assert satir is None
        return
    hesap = [k for k in liste if k.get('reason') == 'not_supplied_solver_derives']
    deger = [k for k in liste if k.get('reason') != 'not_supplied_solver_derives']
    metin = ' | '.join(satir)
    print(tur, dil, metin)
    assert len(satir) == bool(hesap) + bool(deger)
    if hesap:
        assert satir[-1].count(';') == len({k['field'] for k in hesap}) - 1
        assert not re.search(r'\d', satir[-1].split(':', 1)[1])
    assert not re.search(r'\b(none|undefined|null|NaN)\b', metin), metin
    assert '_' not in metin, metin
