"""Film soğutmalı sıvı motorda oda içi akışın film halkası (Y9-1).

Kâhinler: motorun kendi film delikleri (süreklilik), kütle ve öğe dengesi, boğaz
debisiyle orantılı oda basıncı. Akış isteyen sınama yerel çekirdek yoksa atlanır.
"""
import copy
import json
import math
from pathlib import Path

import numpy as np
import pytest

from hrma.cfd import chamber_grid as cg
from hrma.cfd import chamber_core as cc
from hrma.cfd_native import available

KOK = Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def motorlar():
    """{film yüzdesi: örnek sıvının gerçek hesap yanıtı}"""
    from hrma.app import app
    c = app.test_client()
    govde = json.loads((KOK / 'tests/ui/veri/govde_liquid.json').read_text(encoding='utf-8'))
    out = {}
    for f in (0, 10):
        y = c.post('/calculate_liquid', json=dict(govde, film_cooling_percent=f))
        assert y.status_code == 200
        out[f] = y.get_json()
    return out


def test_film_halkasi_motorun_kendi_delikleridir(motorlar):
    m = motorlar[10]
    b = cg.liquid_bands(m)
    ana, film = [q for q in b if q.stream != 'film'], [q for q in b if q.stream == 'film']
    assert len(film) == 1 and len(ana) == len(cg.liquid_bands(motorlar[0]))
    f, spec = film[0], m['injection_system']['circuit_request']['spec']
    assert f.mdot_kg_s == pytest.approx(
        m['mass_flow_ledger']['film_coolant_mass_flow_kg_s'], rel=1e-9)
    assert sum(q.mdot_kg_s for q in b) == pytest.approx(
        spec['mdot_ox'] + spec['mdot_fuel'] + f.mdot_kg_s, rel=1e-9)
    # hız: deliklerin süreklilik hızı ṁ/(ρ·n·πd²/4)
    alan = f.n_orifices * math.pi / 4 * f.d_orifice_m ** 2
    assert f.v_axial_m_s == pytest.approx(f.mdot_kg_s / (spec['rho_fuel'] * alan), rel=1e-6)
    assert f.r_m + f.d_orifice_m / 2 == pytest.approx(cg.liquid_geometry(m).face_radius)


@pytest.mark.parametrize('duzey', list(cg.LEVELS))
def test_ag_film_bandina_oturur_ve_kademelidir(motorlar, duzey):
    m = motorlar[10]
    g, b = cg.grid_for(cg.liquid_geometry(m), cg.liquid_bands(m), duzey)
    R, f = g.R[0], b[-1]
    assert f.stream == 'film' and f.r_out_m == R[-1]
    assert np.abs(R - f.r_in_m).min() < 1e-12
    h = np.diff(R)
    assert (h > 0).all()
    dis = R[1:] > b[-2].r_out_m + 1e-9              # son halkadan duvara
    q = h[dis][1:] / h[dis][:-1]
    assert q.max() < 1.1 and q.min() > .55          # ani hücre sıçraması yok
    assert (R[:-1] >= f.r_in_m - 1e-12).sum() >= 3  # film en az üç hücre


def test_film_yoksa_halka_da_yok(motorlar):
    assert cg.film_band(motorlar[0]) is None
    assert {q.stream for q in cg.liquid_bands(motorlar[0])} == {'fuel', 'oxidizer'}


def test_boyutlanmamis_film_deligi_adiyla_reddedilir(motorlar):
    for kotu in (None, {'status': 'not_evaluated', 'mass_flow_kg_s': .4}):
        m = copy.deepcopy(motorlar[10])
        m['injection_system']['film_holes'] = kotu
        with pytest.raises(cg.ChamberInputError) as e:
            cg.liquid_bands(m)
        assert e.value.code == 'no_film_holes' and e.value.text_tr and e.value.text_en


def test_film_en_dis_halkanin_ustune_dusemez():
    b = [cg.Band('fuel', .049, 1., 40., 1e-3), cg.Band('film', .0495, .1, 40., 1e-3)]
    with pytest.raises(cg.ChamberInputError) as e:
        cg.place_bands(b, .05)
    assert e.value.code == 'film_ring_overlap'


def test_modellenmeyenlerde_film_yazar():
    tr, en = cc.NOT_MODELLED['film']
    assert 'film soğutma' in tr and 'film cooling' in en


def test_eleman_karisimi_filme_uygulanmaz():
    """Film deliği çarpışan çift değildir: saf yakıt kalır, çiftlerin O/F'si değişmez."""
    from types import SimpleNamespace

    from hrma.cfd.chamber_post import element_inlet
    G, Z = np.array([2., 1., 0., .5]), np.array([0., 1., 0., 1.])
    f = SimpleNamespace(G=G, area=np.ones(4), Zin=Z, film=np.array([0, 0, 0, 1], bool))
    q = element_inlet(f, .9)
    assert q[3] == 1.0 and q[2] == 0.0
    assert (G * q).sum() == pytest.approx((G * Z).sum())             # yakıt debisi korunur
    assert q[:2] == pytest.approx([.9 / 3, .9 / 3 + .1])             # çift ortalaması 1/3
    f.film[:] = False                                                # film yoksa eski kural
    assert element_inlet(f, .9)[3] == pytest.approx(.9 * 1.5 / 3.5 + .1)


@pytest.mark.skipif(not available('cfd'), reason='hrma_cfd_native yüklü değil')
def test_filmli_kosunun_dengeleri(motorlar):
    """Boğazdaki O/F öğe dengesinden, yüzdeki basınç debi oranından bulunur."""
    pytest.importorskip('rocketcea')
    from hrma.cfd.chamber_post import solve_chamber
    s = {f: solve_chamber(m, 'coarse', threads=2, seconds=600.) for f, m in motorlar.items()}
    assert all(q['status'] == 'ok' for q in s.values())
    ox, yakit, top, bogaz = {}, {}, {}, {}
    for f, q in s.items():
        ox[f] = sum(r['mdot_kg_s'] for r in q['rings'] if r['stream'] == 'oxidizer')
        yakit[f] = sum(r['mdot_kg_s'] for r in q['rings'] if r['stream'] != 'oxidizer')
        top[f], bogaz[f] = ox[f] + yakit[f], q['geometry']['throat_radius_m']
        assert q['summary']['throat_mean_of'] == pytest.approx(ox[f] / yakit[f], rel=1e-4)
    # p ∝ ṁ·c*/A_t; oda gazı (c*) iki motorda aynı
    beklenen = top[10] / top[0] * (bogaz[0] / bogaz[10]) ** 2
    p = {f: q['summary']['face_pressure_bar'] for f, q in s.items()}
    assert p[10] / p[0] == pytest.approx(beklenen, rel=2e-3) and beklenen > 1.03
    # Bu motorun en dış halkası zaten yakıttır: cidar filmsiz de filmle de yakıt
    # doludur (karışım kesri > 0,99). Film halkası bunu bozmaz.
    def cidar(q):
        w, L = q['summary']['wall'], q['geometry']['zones_m']['cylinder'][1]
        z = np.asarray(w['z_m'])
        x, y = z[z < L], np.asarray(w['mixture_fraction'])[z < L]
        return float((.5 * (y[1:] + y[:-1]) * np.diff(x)).sum() / (x[-1] - x[0]))
    assert min(cidar(s[10]), cidar(s[0])) > 0.99
    assert cidar(s[10]) == pytest.approx(cidar(s[0]), abs=5e-3)
