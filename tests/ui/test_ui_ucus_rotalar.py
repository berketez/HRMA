"""Uçuş ekranının rotaları, kural betiği, sözlüğü ve 6-DOF durum serisi."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from hrma import ui_ucus as U
from hrma.app import app

KOK = Path(__file__).resolve().parents[2]
JS = KOK / 'hrma/static/ui/js/ucus'


@pytest.fixture(scope='module')
def istemci():
    return app.test_client()


@pytest.fixture(scope='module')
def betikler(istemci):
    return {t: istemci.get(f'/yeni/ucus/kurallar/{t}.js') for t in U.SAYFA}


def test_sayfa_acilir_ve_eski_uclar_degismez(istemci):
    r = istemci.get('/yeni/ucus')
    assert r.status_code == 200 and b'data-ekran="ucus"' in r.data
    assert istemci.get('/yeni/ucus/kurallar/uzay.js').status_code == 404
    kurallar = {str(k) for k in app.url_map.iter_rules()
                if k.endpoint.startswith('ui_ucus.')}
    assert kurallar == {'/yeni/ucus', '/yeni/ucus/kurallar/<tur>.js'}


@pytest.mark.parametrize('tur', list(U.SAYFA))
def test_kural_betigi_calisir_soz_dizimi(betikler, tur, tmp_path):
    r = betikler[tur]
    assert r.status_code == 200 and r.mimetype == 'text/javascript'
    if shutil.which('node') is None:
        pytest.skip('node yok')
    d = tmp_path / 'k.js'
    d.write_bytes(r.data)
    c = subprocess.run(['node', '--check', str(d)], capture_output=True)
    assert c.returncode == 0, c.stderr.decode()[:400]


@pytest.mark.parametrize('tur, islev', [
    ('solid', 'async function computeTrajectory() {'),
    ('liquid', 'async function computeTrajectory() {'),
    ('hybrid', 'async function calculateTrajectory() {')])
def test_kurallar_eski_sayfadan_kelimesi_kelimesine(istemci, betikler, tur,
                                                    islev):
    """Uçuş işlevi eski kaynakta geçen metnin aynısıdır (kopya değil)."""
    m = betikler[tur].get_data(as_text=True)
    kaynak = (KOK / 'hrma/static/js/app.js').read_text('utf-8') \
        if tur == 'hybrid' else istemci.get('/' + tur).get_data(as_text=True)
    bas = m.index(islev)
    girinti = '' if tur == 'hybrid' else ' ' * 8
    son = m.index('\n' + girinti + '}\n', bas) + len(girinti) + 2
    assert son - bas > 3000 and m[bas:son] in kaynak


@pytest.mark.parametrize('tur', list(U.SAYFA))
def test_yorunge_alanlari_eski_sayfanin_varsayilanlari(istemci, tur):
    html = istemci.get('/' + tur).get_data(as_text=True)
    l = U.yorunge_alanlari(html, tur)
    assert [a['alan'] for a in l] == list(U.ALANLAR[tur])
    for a in l:
        etiket = re.search(r'<input[^>]*\bid="%s"[^>]*>' % a['alan'], html)
        v = re.search(r'\bvalue="([^"]*)"', etiket.group(0))
        assert a['nitelik'].get('value') == (v and v.group(1)), a['alan']
        assert a['etiket']['anahtar'] and a['etiket']['metin'].strip()


def test_eski_sayfa_degisirse_yarim_kural_cikmaz(istemci):
    html = istemci.get('/solid').get_data(as_text=True)
    with pytest.raises(RuntimeError, match='computeTrajectory'):
        U.kurallar('solid', html.replace('async function computeTrajectory(',
                                         'async function baskaAd('))
    with pytest.raises(RuntimeError, match='traj_ref_area'):
        U.kurallar('solid', html.replace('id="traj_ref_area"', 'id="x"'))
    with pytest.raises(RuntimeError, match='SixDofPanel.init'):
        U.kurallar('solid', html.replace('SixDofPanel.init({', 'baska({'))


def _sozluk():
    """Uçuş ekranının üç sözlüğü birlikte (ekran, yük, yörünge)."""
    out = [{}, {}]
    oku = lambda s: dict(re.findall(                            # noqa: E731
        r'^ {12}("[^"]+"): (".*?[^\\]"),?$', s, re.M))
    for ad in ('ucus', 'yuk', 'yorunge'):
        m = (KOK / f'hrma/static/ui/i18n/i18n_ui_{ad}.js').read_text('utf-8')
        for hedef, s in zip(out, m.split('        tr: {')):
            hedef.update({json.loads(k): json.loads(v)
                          for k, v in oku(s).items()})
    return out


def test_sozluk_iki_dilde_tam_ve_kullanilan_her_anahtar_var():
    en, tr = _sozluk()
    assert set(en) == set(tr) and len(en) > 200
    yer = lambda s: sorted(re.findall(r'\{\w+\}', s))           # noqa: E731
    assert [k for k in en if yer(en[k]) != yer(tr[k])] == []
    kaynak = '\n'.join(p.read_text('utf-8') for p in JS.glob('*.js'))
    adlar = {k for k in re.findall(r"'(ui\.(?:uc|yuk|yor)\.[\w.]+)'", kaynak)
             if not k.endswith('.')}
    # dinamik önek: kaynakta geçen sabit 'ui.uc.x.' parçaları
    assert sorted(adlar - set(en)) == []
    onek = [k for k in re.findall(r"'(ui\.(?:uc|yuk|yor)\.[\w.]*\.)'", kaynak)]
    olu = [k for k in en if k not in adlar
           and not any(k.startswith(o) for o in onek)]
    assert olu == [], 'kullanılmayan anahtar'
    assert not [v for v in tr.values() if re.search(r'\blüle', v, re.I)]


def test_ham_metin_innerhtml_ile_basilmaz():
    """Yanıt ve dosya metni ``esc`` ya da ``textContent`` ile yazılır."""
    for ad in ('ork.js', 'calkanti.js'):
        assert 'innerHTML' not in (JS / ad).read_text('utf-8'), ad


# ------------------------------------------------- 6-DOF durum serisi
@pytest.fixture(scope='module')
def ucus():
    from hrma.analysis.six_dof_trajectory import (BarrowmanAero,
                                                  SixDOFTrajectory)
    aero = BarrowmanAero(body_diameter=.1, nose_length=.4, body_length=2.,
                         fin_count=4, fin_root_chord=.2, fin_tip_chord=.1,
                         fin_span=.12, fin_sweep=.08)
    c = SixDOFTrajectory(aero=aero, dry_mass=8., propellant_mass=4.,
                         thrust=1200., burn_time=6., cd0=.45, wind_speed=0.,
                         launch_elevation_deg=80., launch_azimuth_deg=35.,
                         rail_length=5.)
    r = c.solve(t_max=300.)
    idx = np.linspace(0, len(r['time']) - 1, 200).astype(int)
    return c, r, idx, U.ucus_durumu(c, r, idx)


def test_durus_burun_ile_hiz_acisi_yayimlanan_hucum_acisi(ucus):
    """Ö5: rüzgârsız uçuşta duruş + hız → serinin hücum açısı."""
    _, r, idx, d = ucus
    q, v = np.array(d['attitude_quaternion']), np.array(d['velocity_enu_m_s'])
    w, x, y, z = q.T
    burun = np.stack([1 - 2 * (y * y + z * z), 2 * (x * y + w * z),
                      2 * (x * z - w * y)], 1)
    hiz = np.linalg.norm(v, axis=1)
    m = hiz >= 5
    aci = np.degrees(np.arctan2(
        np.linalg.norm(np.cross(burun, v), axis=1), np.abs((burun * v).sum(1))))
    assert m.sum() > 150
    assert np.abs(aci - r['alpha_deg'][idx])[m].max() <= 0.05
    # rampada: 80° yükseliş, kuzeyden 35° azimut
    e, n, u = burun[0]
    assert np.degrees(np.arcsin(u)) == pytest.approx(80, abs=1e-6)
    assert np.degrees(np.arctan2(e, n)) == pytest.approx(35, abs=1e-6)


def test_durum_marj_ivme_ve_kutle_cozucunun_kendisi(ucus):
    c, r, idx, d = ucus
    assert all(len(d[k]) == len(idx) for k in d
               if k not in ('frame', 'basis', 'max_load_factor_g',
                            'max_load_factor_time_s'))
    assert d['max_load_factor_g'] >= max(d['load_factor_g'])
    assert d['static_margin_cal'][0] == pytest.approx(
        r['static_margin_full'], abs=0.02)       # M ≈ 0'da Barrowman değeri
    assert d['mass_kg'][0] == pytest.approx(12.) and d['mass_kg'][-1] == 8.
    # süzülüşte yük çarpanı yalnız sürüklemedir: D/(m g0)
    t = r['time'][idx]
    j = int(np.argmin(np.abs(t - (c.t_burn + 2))))
    from hrma.analysis.six_dof_trajectory import drag_coefficient_mach
    cd = drag_coefficient_mach(r['mach'][idx][j], c.cd0)
    n = r['dynamic_pressure'][idx][j] * c.aero.S_ref * cd / 8. / 9.80665
    assert d['load_factor_g'][j] == pytest.approx(n, rel=0.03)


def test_durum_serisi_cozumu_degistirmez(ucus):
    c, r, idx, _ = ucus
    once = {k: np.array(v).copy() for k, v in r.items()
            if isinstance(v, np.ndarray)}
    U.ucus_durumu(c, r, idx)
    assert all(np.array_equal(once[k], r[k]) for k in once)
