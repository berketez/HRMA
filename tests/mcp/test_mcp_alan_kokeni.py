"""MCP: kayıtlı projenin alan kökeni okunur, hesaba ve kayda aynen gider."""


import pytest

from hrma.mcp.schema import validate
from hrma.mcp.tools import (TOOLS_BY_NAME, ResultStore, ToolContext,
                            call_tool)

ALANLAR = {'thrust': 3000, 'burn_time': 8, 'chamber_pressure': 30,
           'plate_thickness': 12}


class Sunucu:
    """HRMA'nın üç ucu; gönderilen gövdeleri saklar."""

    def __init__(self, dinamik=None):
        self.inputs = {'fields': dict(ALANLAR)}
        if dinamik is not None:
            self.inputs['dynamic'] = dinamik
        self.gonderilen = {}

    def get_json(self, yol, sure):
        return {'project': {'motor_type': 'hybrid', 'inputs': self.inputs},
                'name': 'Deneme', 'source': 'user'}

    def post_json(self, yol, govde, sure):
        self.gonderilen[yol] = govde
        return {'status': 'success'}, 20


def _veri(sonuc):
    assert not sonuc.get('isError'), sonuc
    return sonuc['structuredContent']


@pytest.fixture
def kur(tmp_path):
    def f(dinamik=None):
        s = Sunucu(dinamik)
        return s, ToolContext(s, ResultStore(), str(tmp_path))
    return f


def test_loaded_project_reports_field_sources(kur):
    s, ctx = kur({'field_sources': {'plate_thickness': 'user',
                                    'n_holes_override': 'başka'}})
    v = _veri(call_tool(ctx, 'hrma_load_project', {'name': 'Deneme'}))
    assert v['field_sources'] == {'plate_thickness': 'user'}
    assert v['fields'] == ALANLAR


def test_old_project_has_no_sources(kur):
    s, ctx = kur()
    v = _veri(call_tool(ctx, 'hrma_load_project', {'name': 'Deneme'}))
    assert v['field_sources'] == {}


def test_sources_reach_the_calculation_and_the_saved_file(kur):
    s, ctx = kur()
    koken = {'plate_thickness': 'user'}
    v = _veri(call_tool(ctx, 'hrma_calculate_motor', {
        'motor_type': 'hybrid', 'fields': ALANLAR, 'field_sources': koken}))
    assert s.gonderilen['/calculate']['plate_thickness_source'] == 'user'
    call_tool(ctx, 'hrma_save_project', {'name': 'Yeni',
                                         'result_id': v['result_id']})
    kayit = s.gonderilen['/api/projects/save']['payload']['inputs']
    assert kayit['dynamic']['field_sources'] == koken
    # beyan yoksa istek de kayıt da eskisi gibidir
    v = _veri(call_tool(ctx, 'hrma_calculate_motor', {
        'motor_type': 'hybrid', 'fields': ALANLAR}))
    assert 'plate_thickness_source' not in s.gonderilen['/calculate']
    call_tool(ctx, 'hrma_save_project', {'name': 'Yeni',
                                         'result_id': v['result_id']})
    assert s.gonderilen['/api/projects/save']['payload']['inputs'] == {
        'fields': ALANLAR}


def test_unknown_source_word_is_rejected():
    sema = TOOLS_BY_NAME['hrma_calculate_motor']['inputSchema']
    assert validate({'motor_type': 'hybrid', 'fields': {},
                     'field_sources': {'thrust': 'tahmin'}}, sema, '$')
    assert not validate({'motor_type': 'hybrid', 'fields': {},
                         'field_sources': {'thrust': 'user'}}, sema, '$')
