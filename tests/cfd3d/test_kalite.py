"""quality: ölçüler bilinen geometride doğru, kapı adlı ret veriyor."""
import math

import numpy as np
import pytest

from hrma.cfd3d import mesh3d as m3
from hrma.cfd3d import quality as q
from hrma.cfd3d.mesh3d import MeshError


def kutu(x, y, z, kayma=0.0):
    g = np.stack(np.meshgrid(x, y, z, indexing='ij'), -1)
    g[..., 0] += kayma * g[..., 1]
    return g


def tek(X):
    b = [m3.make_block('a', X)]
    return m3.assemble(b, {('a', f): ('d', 'farfield') for f in m3.FACES})


def geo(oran, n=6):
    return np.concatenate([[0.0], np.cumsum(oran ** np.arange(n))])


@pytest.mark.parametrize('yon', range(3))
@pytest.mark.parametrize('oran', [1.3, 1 / 1.3])
def test_buyume_iki_yonde_de_gorulur(yon, oran):
    e = [np.arange(5.0)] * 3
    e[yon] = geo(oran)
    r = q.report(tek(kutu(*e)))['blocks']['a']
    want = [1.0, 1.0, 1.0]
    want[yon] = 1.3
    np.testing.assert_allclose(r['growth'], want, rtol=1e-12)
    np.testing.assert_allclose(r['turn_deg'], 0.0, atol=1e-5)


def test_buyume_dilim_sinirinda_kaybolmaz(monkeypatch):
    """Rapor i dilimleriyle yürür; dilim sınırındaki sıçrama da ölçülür."""
    x = np.concatenate([np.arange(4.0), 3.0 + 2.0 * np.arange(1, 4)])
    X = kutu(x, np.arange(4.0), np.arange(4.0))
    for step in (1, 2, 3):
        monkeypatch.setattr(q, 'slabs', lambda b, c, s=step: (
            (i, min(6, i + s)) for i in range(0, 6, s)))
        assert q.report(tek(X))['total']['growth_i'] == pytest.approx(2.0)


def test_aci_ve_en_boy():
    # x'e y ile kayma 1/√3: k yüzlerinde köşe açıları 60° ve 120°.
    X = kutu(np.arange(4.0), np.arange(4.0), np.arange(4.0), 1 / math.sqrt(3))
    t = q.report(tek(X))['total']
    assert t['min_angle_deg'] == pytest.approx(60.0, abs=1e-9)
    assert t['max_angle_deg'] == pytest.approx(120.0, abs=1e-9)
    assert t['aspect_max'] == pytest.approx(2 / math.sqrt(3))
    t = q.report(tek(kutu(np.arange(4.0), .1 * np.arange(4.0),
                          2 * np.arange(4.0))))['total']
    assert t['aspect_max'] == pytest.approx(20.0)


def test_zikzak_donmesi():
    X = kutu(np.arange(4.0), np.arange(4.0), np.arange(6.0))
    X[:, 2, 3, 1] += 0.2
    r = q.report(tek(X))['blocks']['a']
    assert r['turn_deg'][2] == pytest.approx(2 * math.degrees(math.atan(.2)))


@pytest.mark.parametrize('ters', [False, True])
def test_arayuz_buyumesi(ters):
    a = kutu(np.arange(4.0), np.arange(4.0), np.arange(5.0))
    b = kutu(3.0 + 2.5 * np.arange(4.0), np.arange(4.0), np.arange(5.0))
    if ters:                                    # b: i ve k ters dizili
        b = b[::-1, :, ::-1]
    bl = [m3.make_block('a', a), m3.make_block('b', b)]
    _, cov = m3.find_interfaces(bl)
    M = m3.assemble(bl, {(bl[i]['name'], m3.FACES[j]): ('d', 'farfield')
                         for (i, j), c in cov.items() if not c.all()})
    m3.validate(M)
    assert q.report(M)['total']['growth_interface'] == pytest.approx(2.5)


@pytest.mark.parametrize('X,kod', [
    (kutu(geo(1.3), np.arange(4.0), np.arange(4.0)), 'quality_growth'),
    (kutu(np.arange(4.0), np.arange(4.0), np.arange(4.0), 2.0),
     'quality_min_angle'),
    (kutu(np.arange(4.0), .05 * np.arange(4.0), np.arange(4.0)),
     'quality_aspect')])
def test_kapi_adli_ret(X, kod):
    M = tek(X)
    with pytest.raises(MeshError) as e:
        q.gate(M)
    assert e.value.code == kod
    assert M['meta']['quality']['cells'] == m3.cell_count(M)


def test_kapi_eksen_ve_enine_esigi_ayri():
    """Gevşek enine eşik (demet) duvara dik büyümeyi geçirmez."""
    lim = {'growth_cross': 1.5}
    q.gate(tek(kutu(np.arange(4.0), np.arange(4.0), geo(1.3))), limits=lim)
    with pytest.raises(MeshError) as e:
        q.gate(tek(kutu(np.arange(4.0), geo(1.3), np.arange(4.0))), limits=lim)
    assert e.value.code == 'quality_growth'
