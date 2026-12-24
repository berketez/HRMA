"""SAYI/H1 — kanal genişliği ve hız hedefi iki sıvı sayfasında da aynı gövdeyi üretir."""
import json

from tests.ui.test_ui_sivi_govde import ORNEK, _govde, yaz


def test_kanal_alanlari_iki_sayfada_ayni(tarayici):
    adim = [yaz('cooling_channel_width', '2.4'),
            yaz('coolant_velocity_target', '30')]
    eski = _govde(tarayici, False, ORNEK, adim)
    yeni = _govde(tarayici, True, ORNEK, adim)
    assert eski == yeni
    g = json.loads(eski)
    assert float(g['cooling_channel_width']) == 2.4
    assert float(g['coolant_velocity_target']) == 30.0


def test_ornek_projenin_kanali_iki_sayfada_gider(tarayici):
    g = [json.loads(_govde(tarayici, y, ORNEK, [])) for y in (False, True)]
    assert g[0] == g[1]
    assert float(g[0]['cooling_channel_width']) == 2.0
    assert not g[0].get('closeout_thickness')
