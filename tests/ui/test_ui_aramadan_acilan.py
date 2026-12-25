"""Aramadan açılan hibrit motor "eski girdiye ait" diye açılmaz (3.1.0).

24 Ara 2026 incelemesi: arama projeyi oksitleyici yoğunluğu olmadan kaydeder; yoğunluk
ve viskozite forma sunucudan sonradan dolar. Hesap onları beklemeden gidiyordu, sonuç
gelir gelmez form değişmiş sayılıyordu. Kullanıcı hiçbir şeye dokunmadı.
"""
import json
from urllib.parse import quote

from hrma.app import app
from tests.ui.test_ui_ilk_kullanici import ac, metin
from tools import gorsel_kapi as gk


def test_dokunulmayan_motor_guncel_ve_kaydedilmis_acilir(tarayici):
    # aramanın kaydettiği biçim: örnek motorun alanları, oksitleyici özellikleri yok
    c = app.test_client()
    b = c.get('/api/projects/load/Example Hybrid N2O-HTPB 3kN').get_json()['project']
    al = {k: v for k, v in b['inputs']['fields'].items()
          if k not in ('oxidizer_density', 'oxidizer_viscosity')}
    ad = 'Aramadan gelen motor'
    r = c.post('/api/projects/save', json={'name': ad, 'overwrite': True, 'payload': {
        'format': 'hrma-project', 'format_version': 1, 'motor_type': 'hybrid', 'name': ad,
        'inputs': {'fields': al}}})
    assert r.status_code == 200
    s = ac(tarayici, '/yeni')
    # özellik yanıtı hesaptan sonra gelecek kadar geç: yavaş makinede olan sıra
    s.route('**/api/oxidizer-properties', lambda y: (s.wait_for_timeout(1500), y.continue_()))
    istek = []
    s.on('request', lambda q: q.url.endswith('/calculate') and istek.append(q.post_data))
    s.evaluate("""async ([ad]) => { const d = await import('/static/ui/js/analiz/devir.js');
        await d.uygulamayaKoy({ tur: 'hybrid', ad, degisen: {} }); }""", [ad])
    s.goto(f'{s.taban}/yeni/hibrit?project={quote(ad)}')
    s.wait_for_function(gk.BITTI, timeout=240000)
    s.wait_for_timeout(2500)
    assert len(istek) == 1
    # hesaba giden yoğunluk formda duran yoğunluktur
    form = float(s.input_value('#oxidizer_density'))
    assert json.loads(istek[0])['oxidizer_density'] == form
    assert not s.locator('#bayat .bayatlik').count(), metin(s, '#bayat')
    assert s.locator('.ust .kd').is_hidden()             # "düzenlendi" yazmaz
    s.context.close()
