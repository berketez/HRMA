"""Katı motorun kendini yalanlayan metinleri ve vagon tanesinin ince eti."""
import itertools
import math
import os
import re
import shutil
import subprocess

import numpy as np
import pytest

from hrma.engines.solid_rocket_engine import SolidRocketEngine

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _oku(*yol):
    with open(os.path.join(KOK, 'hrma', *yol), encoding='utf-8') as f:
        return f.read()


# --- kanal/boğaz oranı -------------------------------------------------------

@pytest.mark.parametrize('kod', ['warn.solid.port_to_throat_low',
                                 'warn.solid.sized_port_to_throat_low'])
def test_kanal_bogaz_metni_oranla_celismez(kod):
    """Uyarı 2'nin altında çıkar; 1,98'de kanal boğazdan GENİŞTİR. Boğulma
    yalnız 1'in altı için söylenir."""
    en, tr = re.findall(rf"'{re.escape(kod)}': '(.*)',",
                        _oku('static', 'js', 'i18n_common.js'))
    assert 'tighter than' not in en and 'dar olduğu' not in tr
    assert 'below a ratio of 1 the port chokes' in en
    assert '1’in altına inerse' in tr


def _oran(basinc=40.0, boy=500.0, cekirdek=30.0):
    m = SolidRocketEngine('bates', 'apcp', 90.0, boy, cekirdek, basinc)
    return m._port_flow_area(0.0) / m._design_throat_area()[0]


def test_kanal_bogaz_onerisi_orani_buyutur():
    """Önerilen iki değişiklik oranı büyütür. Eski metnin önerisi (oda
    basıncını düşürmek) boğazı büyütüp oranı KÜÇÜLTÜYORDU."""
    taban = _oran()
    assert _oran(cekirdek=36.0) > taban and _oran(boy=400.0) > taban
    assert _oran(basinc=25.0) < taban
    en, tr = re.findall(r"'warn.solid.port_to_throat_low': '(.*)',",
                        _oku('static', 'js', 'i18n_common.js'))
    assert 'lower the chamber pressure' not in en
    assert 'basıncını düşürün' not in tr


# --- vagon tekerleği: en ince et ----------------------------------------------

@pytest.mark.parametrize('n,d,bolum', [(6, 15.0, 45.0), (6, 20.0, 45.0),
                                       (8, 12.0, 50.0), (4, 18.0, 60.0)])
def test_vagon_en_ince_et(n, d, bolum):
    """Bağımsız hesap: delik çemberleri örneklenir, en küçük uzaklık alınır."""
    m = SolidRocketEngine('wagon_wheel', 'apcp', 90.0, 400.0, 30.0, 40.0,
                          overrides={'wagon_hole_count': n,
                                     'wagon_hole_diameter': d,
                                     'wagon_pitch_diameter': bolum})
    merkez = [(0.0, 0.0)] + [
        (bolum / 2 * math.cos(2 * math.pi * k / n),
         bolum / 2 * math.sin(2 * math.pi * k / n)) for k in range(n)]
    a = np.linspace(0, 2 * np.pi, 721)
    cember = [np.stack([x + d / 2 * np.cos(a), y + d / 2 * np.sin(a)], 1)
              for x, y in merkez]
    arasi = min(np.min(np.linalg.norm(p[:, None] - q[None], axis=2))
                for p, q in itertools.combinations(cember, 2))
    disa = min(45.0 - np.max(np.hypot(p[:, 0], p[:, 1])) for p in cember)
    assert 1000 * m._wagon_min_web_m(m._wagon_params()) == pytest.approx(
        min(arasi, disa), abs=0.01)


def test_vagon_eti_yanitta_ve_ekranda():
    m = SolidRocketEngine('wagon_wheel', 'apcp', 90.0, 400.0, 30.0, 40.0,
                          overrides={'wagon_hole_count': 6,
                                     'wagon_hole_diameter': 15.0,
                                     'wagon_pitch_diameter': 45.0})
    g = m.calculate_performance()['grain_design']
    assert g['wagon_wheel']['min_web_mm'] == pytest.approx(7.5)
    assert 'ww.min_web_mm' in _oku('static', 'ui', 'js', 'kati', 'kati.js')


# --- Fırlatma Sahası araç notu -------------------------------------------------

@pytest.mark.skipif(shutil.which('node') is None, reason='node kurulu değil')
def test_saha_notunda_alan_adi_dile_gore():
    """Not, sayfa çevrilmeden önce kurulur: etiketin o anki yazısı İngilizcedir;
    ad anahtarından okunmalıdır."""
    s = _oku('templates', 'launch_site.html')
    a = s.index('    function alanEtiketi(id) {')
    govde = s[a:s.index('\n    }\n', a) + 6]
    js = """
      const lab = { textContent: ' Wind speed (m/s) ',
                    getAttribute: a => a === 'data-i18n' ? 'site.windSpeed' : null };
      const el = () => ({ closest: () => ({ querySelector: () => lab }) });
      const t = (k, y) => k === 'site.windSpeed' ? 'Rüzgâr hızı (m/s)' : y;
      %s
      process.stdout.write(alanEtiketi('ls-a-windspeed'));""" % govde
    r = subprocess.run(['node'], input=js, capture_output=True, text=True,
                       encoding='utf-8', timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout == 'Rüzgâr hızı (m/s)'
