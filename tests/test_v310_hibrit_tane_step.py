"""Hibrit yakıt bloğunun STEP dosyası (``/api/hybrid-grain``, ``kind = step``).

build123d ister; CI'de ``step-export`` işinde koşar.
"""
import json
import time
from pathlib import Path

import pytest

pytest.importorskip('build123d')

GOVDE = json.loads((Path(__file__).parent / 'ui/veri/govde_hybrid.json')
                   .read_text('utf-8'))


@pytest.mark.parametrize('sekil,olcu', [
    ('wagon_wheel', dict(count=6, center_port_ratio=1.0, fillet_radius_mm=3)),
    ('double_d', dict(fillet_radius_mm=3)),
])
def test_step_dosyasi_hacmi_kapali_bicimle_ayni(sekil, olcu, tmp_path):
    from hrma.app import app
    c = app.test_client()
    y = c.post('/calculate', json=GOVDE).get_json()
    r = c.post('/api/hybrid-grain', json=dict(
        kind='step', motor={k: y[k] for k in (
            'motor', 'injector', 'data_sources')},
        options=dict(shape=sekil, residual_web_mm=2.0, **olcu)))
    assert r.status_code == 202, r.get_json()
    b, son = r.get_json(), time.monotonic() + 120
    assert c.get(b['file_url']).status_code in (200, 409)   # erken istek adlı
    while c.get(b['poll_url']).get_json()['state'] == 'running':
        assert time.monotonic() < son
        time.sleep(0.1)
    q = c.get(b['result_url']).get_json()
    assert q['status'] == 'ok', q
    # katı, kesit alanı x boy: iki ayrı yoldan hacim
    assert q['solid_volume_mm3'] == pytest.approx(
        q['section_volume_mm3'], rel=1e-6)
    dosya = c.get(b['file_url'])
    assert dosya.status_code == 200 and len(dosya.data) == q['bytes']
    assert dosya.data.startswith(b'ISO-10303-21')
    # dosya geri okunur: tek katı, aynı hacim, mm
    from build123d import import_step
    yol = tmp_path / 'blok.step'
    yol.write_bytes(dosya.data)
    k = import_step(str(yol))
    assert len(k.solids()) == 1
    assert k.volume == pytest.approx(q['solid_volume_mm3'], rel=1e-6)
