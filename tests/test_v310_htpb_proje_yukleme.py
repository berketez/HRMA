"""3.1.0 öncesi hibrit proje açılınca gerileme çifti (HTPB: karar K1, ABS: K12)."""

import copy

import pytest

from hrma.utils import projects

STORED = projects.LOAD_WARNING_HYBRID_HTPB_PAIR_STORED
MISSING = projects.LOAD_WARNING_HYBRID_HTPB_PAIR_MISSING
ABS_STORED = projects.LOAD_WARNING_HYBRID_ABS_PAIR_STORED
ABS_MISSING = projects.LOAD_WARNING_HYBRID_ABS_PAIR_MISSING


def _load(version='3.0.7', motor='hybrid', **fields):
    doc = {'format': 'hrma-project', 'format_version': 1, 'name': 'x',
           'motor_type': motor, 'app_version': version,
           'created_at': '2026-11-01T00:00:00Z',
           'updated_at': '2026-11-01T00:00:00Z', 'inputs': {'fields': fields}}
    before = copy.deepcopy(doc)
    loaded, records = projects.load_project_document(doc)
    assert loaded['inputs'] == before['inputs'], 'kayıtlı değer değişti'
    return [r for r in records
            if r['code'] in (STORED, MISSING, ABS_STORED, ABS_MISSING)]


@pytest.mark.parametrize('fields, code', [
    (dict(fuel_type='htpb', regression_a=3.68e-5, regression_n=0.555), STORED),
    (dict(fuel_type='htpb', regression_a='0.0000368', regression_n='0.555'),
     STORED),
    (dict(fuel_type='custom', regression_a=3.68e-5, regression_n=0.555),
     STORED),
    (dict(fuel_type='htpb'), MISSING),
    (dict(fuel_type='htpb', regression_a='', regression_n=''), MISSING),
    (dict(fuel_type='abs', regression_a=3.68e-5, regression_n=0.555),
     ABS_STORED),
    (dict(fuel_type='ABS', regression_a='0.0000368', regression_n='0.555'),
     ABS_STORED),
    (dict(fuel_type='abs'), ABS_MISSING)])
def test_old_project_is_told(fields, code):
    record, = _load(**fields)
    assert record['code'] == code
    assert record['params'] == {'saved_version': '3.0.7',
                                'changed_in': '3.1.0'}
    text = projects.load_warning_text(record)
    assert '3.0.7' in text and '3.1.0' in text


@pytest.mark.parametrize('kw', [
    dict(fuel_type='htpb', regression_a=6.399e-5, regression_n=0.554),
    dict(fuel_type='abs', regression_a=2.5e-5, regression_n=0.6),
    dict(version='3.1.0', fuel_type='abs', regression_a=3.68e-5,
         regression_n=0.555),
    dict(fuel_type='paraffin', regression_a=3.68e-5, regression_n=0.555),
    dict(fuel_type='paraffin'),
    dict(version='3.1.0', fuel_type='htpb', regression_a=3.68e-5,
         regression_n=0.555),
    dict(motor='solid')])
def test_other_projects_are_not_bothered(kw):
    assert _load(**kw) == []
