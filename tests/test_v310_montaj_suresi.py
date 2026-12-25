"""Tam montajın yan süreç havuzu (G5): sayı kuralı, bellek sınırı, iş süreci
içinde açılma, katı taşımanın kayıpsızlığı. Süre burada ÖLÇÜLMEZ: makinenin
yüküne bağlıdır; ölçüm ``docs/scofield/raw/OH/V310/son-cad/olcum``dadır."""
import pytest

from hrma import api_cad
from hrma.export import cad_workers as cw
from hrma.export import shared_solids as ss

GB = 1024 ** 3


def test_surec_sayisi_cekirdek_ve_bellekten(monkeypatch):
    monkeypatch.delenv(cw.WORKERS_ENV, raising=False)
    assert cw.worker_count(cores=14, memory_bytes=36 * GB) == cw.MAX_WORKERS
    assert cw.worker_count(cores=6, memory_bytes=36 * GB) == 4
    assert cw.worker_count(cores=14, memory_bytes=8 * GB) == 0
    assert cw.worker_count(cores=14, memory_bytes=12 * GB) == 4
    assert cw.worker_count(cores=2, memory_bytes=36 * GB) == 0
    monkeypatch.setattr(cw.sys, 'frozen', True, raising=False)
    assert cw.worker_count(cores=14, memory_bytes=36 * GB) == 0


def test_ortam_degiskeni_ve_bellek_siniri(monkeypatch):
    monkeypatch.setenv(cw.WORKERS_ENV, '3')
    assert api_cad._memory_limit('liquid') == \
        api_cad.ASSEMBLY_MEMORY_LIMIT_BYTES + 3 * cw.WORKER_MEMORY_BYTES
    assert api_cad._memory_limit('solid') == \
        api_cad.ASSEMBLY_MEMORY_LIMIT_BYTES
    monkeypatch.setenv(cw.WORKERS_ENV, '0')
    with cw.session(cw.worker_count()) as havuz:
        assert havuz is None and cw.active() is None


def test_havuz_is_surecinin_icinde_acilir():
    """Uygulama montajı ``job_process`` çocuğunda koşar; havuz oradan açılır."""
    pytest.importorskip('build123d')
    from hrma.utils.job_process import run_in_process
    r = run_in_process('hrma.export.cad_workers:pool_check', {'workers': 2},
                       timeout_s=300)
    assert r == {'workers': 2, 'other_process': True}


def test_kati_ikiliyle_kayipsiz_tasinir():
    b = pytest.importorskip('build123d')
    k = (b.Cylinder(7.3, 11.1) - b.Cylinder(2.7, 20.0)).solids()[0]
    # Aynı geometrinin iki yerleşimi: tek ikilide bir kez yazılır.
    ks = [k, ss.moved(k, 40.0, 0.0, 0.0)]
    ikili = ss.solids_bytes(ks)
    q, r = ss.solids_from_bytes(ikili)
    assert q.volume == k.volume and q.is_valid
    assert len(q.faces()) == len(k.faces())
    assert ss.product_count([q, r]) == 1
    assert r.center().X - q.center().X == pytest.approx(40.0, abs=1e-9)
    assert len(ikili) < 1.2 * len(ss.solids_bytes([k]))
