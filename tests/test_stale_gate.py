"""Bayatlık kapısı: tek tanım, adlı nedenler (kart F5 kalem 1; OLCUT.md I1)."""
import copy
import re
from pathlib import Path

import pytest

from hrma.mesh import stale_gate
from hrma.utils import result_identity as ri

KOK = Path(__file__).resolve().parents[1]


def motor(kind='liquid', **inputs):
    return ri.attach_identity({'thrust': 1.0}, kind, inputs or {'a': 1})


def turev(m, kind='fea3d'):
    return ri.attach_identity({}, kind, {'part': 'plate'}, parent=m)


def kodlar(p):
    return [q['code'] for q in p]


def test_bugunku_motor_gecer():
    assert stale_gate.check_motor(motor(), 'liquid') == []


def test_kimliksiz_ve_degistirilmis_motor():
    assert kodlar(stale_gate.check_motor({})) == ['motor_without_identity']
    m = copy.deepcopy(motor())
    m['identity']['inputs_sha256'] = '0' * 64          # elle değişmiş blok
    assert kodlar(stale_gate.check_motor(m)) == ['motor_without_identity']


def test_baska_tur_ve_baska_surum():
    assert kodlar(stale_gate.check_motor(motor('solid'), 'liquid')) == [
        'motor_kind_mismatch']
    m = copy.deepcopy(motor())
    k = m['identity']
    k['model']['code'] = 'eski'
    k.pop('result_id')
    k['result_id'] = ri.canonical_digest(k)             # tutarlı ama eski
    p = stale_gate.check_motor(m, 'liquid')
    assert kodlar(p) == ['stale_model'] and p[0]['changed'] == ['code']


def test_plan_imzasi():
    assert stale_gate.check_plan(None, 'a' * 16) == []
    assert stale_gate.check_plan('a' * 16, 'a' * 16) == []
    p = stale_gate.check_plan('b' * 16, 'a' * 16)
    assert kodlar(p) == ['stale_plan'] and p[0]['expected'] == 'a' * 16


def test_turev_sonuc_baska_girdiye_ait():
    a, b = motor(x=1), motor(x=2)
    assert stale_gate.check_result(turev(a), a) == []
    assert kodlar(stale_gate.check_result(turev(a), b)) == ['stale_inputs']
    assert kodlar(stale_gate.check_result({}, a)) == [
        'derived_without_identity']


def test_ret_govdesi_409_ve_bos_listede_hata():
    g, http = stale_gate.refusal(stale_gate.check_motor({}))
    assert http == stale_gate.HTTP_STATUS == 409
    assert g['error'] == 'stale_result'
    assert g['code'] == g['problems'][0]['code'] in stale_gate.STALE_CODES
    with pytest.raises(ValueError):
        stale_gate.refusal([])


def test_butun_nedenlerin_ekran_metni_iki_dilde():
    m = (KOK / 'hrma/static/ui/i18n/i18n_ui_gerilme.js').read_text('utf-8')
    for k in stale_gate.STALE_CODES:
        assert len(re.findall(re.escape(f'"ui.az.g3.bayat.{k}":'), m)) == 2, k


def test_kapi_tek_yerde():
    """Kendi "bayat mı" kuralını yazan başka 3B uç yok: gerilme uçları kapıyı
    çağırır, kimlik alanlarını kendisi karşılaştırmaz."""
    m = (KOK / 'hrma/api_gerilme.py').read_text('utf-8')
    assert 'stale_gate.check_motor(' in m and 'stale_gate.check_result(' in m
    assert 'inputs_sha256' not in m and 'code_fingerprint' not in m
