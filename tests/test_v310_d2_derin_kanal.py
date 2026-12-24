"""T15 bağımsız denetim: hedefi sığ kanalla tutan motor derin kanala geçmez.

Bulgu: iki terimli astar gerilmesinin aralığı 4 mm'den 6 mm'ye çıkınca arama
(düşümü en küçük kanal) HM-7 sınıfı 62,6 kN motorda 3,99 mm yerine 6,00 mm
seçti: cidar 692 -> 766 K, nozul 120 -> 164 kg, motor 219 -> 263 kg
(yayımlanan 155 kg). Derin kanalın yeni gerilmesi aramaya ancak onsuz hiçbir
kanal hedefleri tutmuyorsa girer.
"""
import contextlib
import io

from tests.test_v310_kanal_cidar import _yanit
from tests.test_v310_kutle_kalem_ayari import HM7


def test_hedefi_sig_kanalla_tutan_motor_agirlasmaz():
    with contextlib.redirect_stdout(io.StringIO()):
        y = _yanit(thrust=62600.0, **HM7)
    c, s = y['cooling_system'], y['cooling_system']['channel_selection']
    assert s['status'] == 'meets_targets'
    assert c['channel_height_mm'] <= 4.0 + 1e-9
    assert c['wall_temperature_solved_K'] <= s['targets']['hot_wall_K']
    # yayımlanan kuru kütle 155 kg; motor modelinin kabul bandı +%50
    assert y['component_sizing']['component_masses']['total_dry_mass'] < 232.5
