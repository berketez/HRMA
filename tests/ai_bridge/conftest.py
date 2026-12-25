"""Yapay zekâ köprüsü testlerinin düzeneği (gerçek hesap/model YOK)."""
import json
import os
import pathlib
import sys
import time

import pytest
from flask import Flask

from hrma.ai_bridge.manager import Bridge
from hrma.ai_bridge.routes import TOKEN_HEADER, create_blueprint
from tests.mcp.destek import SahteHrma

BURASI = pathlib.Path(__file__).resolve().parent

HESAP = {'design_summary': {'performance': {
    'specific_impulse_s': 209.7338, 'thrust_N': 3000.0, 'burn_time_s': 10.41}}}


def _j(veri, durum=200):
    return (durum, 'application/json', json.dumps(veri).encode())


def hesap_sunucusu():
    return SahteHrma({
        ('GET', '/api/projects'): _j({'projects': [], 'count': 0}),
        ('POST', '/calculate'): _j(HESAP),
        ('POST', '/api/projects/save'): _j({'status': 'success'})})


class Duzenek:
    """Panelin yaptığını yapan istemci: belirteç, köken, yoklama."""

    def __init__(self, kok, monkeypatch):
        self.kok = kok
        self.kayit = kok / 'kayit.jsonl'
        self.durum = kok / 'giris'
        self.durum.write_text('1')
        self.mp = monkeypatch
        monkeypatch.setenv('SAHTE_KAYIT', str(self.kayit))
        monkeypatch.setenv('SAHTE_DURUM', str(self.durum))
        monkeypatch.setenv('SAHTE_MOD', '')
        self.projeler = kok / 'projeler'
        self.projeler.mkdir()
        self.acilan = []
        self.hrma = hesap_sunucusu()
        self.hrma.__enter__()
        self.port = self.hrma.port
        self.kopru = Bridge(
            finder=lambda p: [sys.executable, str(BURASI / f'sahte_{p}.py')],
            opener=self.acilan.append, projects_root=str(self.projeler))
        app = Flask('deneme')
        app.config['HRMA_SELF_PORT'] = self.port
        app.register_blueprint(create_blueprint(self.kopru))
        self.app = app
        self.istemci = app.test_client()
        self.kok_adres = f'http://127.0.0.1:{self.port}'
        self.imlec, self.gunluk, self.olaylar = 0, '', []

    def mod(self, *adlar):
        self.mp.setenv('SAHTE_MOD', ','.join(adlar))

    def basliklar(self, **ek):
        b = {'Host': f'127.0.0.1:{self.port}', 'Origin': self.kok_adres,
             'Sec-Fetch-Site': 'same-origin', TOKEN_HEADER: self.kopru.token}
        b.update(ek)
        return {k: v for k, v in b.items() if v is not None}

    def ham(self, metod, yol, govde=None, **baslik):
        """Başlıkları bozulabilen ham istek (köken/belirteç testleri)."""
        return self.istemci.open('/api/ai-bridge' + yol, method=metod, json=govde,
                                 headers=self.basliklar(**baslik))

    def post(self, yol, **govde):
        return self.ham('POST', yol, govde)

    def yokla(self, saglayici):
        r = self.istemci.get(
            f'/api/ai-bridge/events?provider={saglayici}&after={self.imlec}&log={self.gunluk}',
            headers=self.basliklar())
        assert r.status_code == 200, r.get_data(as_text=True)
        d = r.get_json()
        if d['log'] != self.gunluk:
            self.olaylar = []
        self.gunluk, self.imlec = d['log'], d['next']
        self.olaylar += d['events']
        return d['state']

    def bekle(self, saglayici, kosul, sure=25):
        son = time.monotonic() + sure
        while time.monotonic() < son:
            durum = self.yokla(saglayici)
            if kosul(durum, self.olaylar):
                return durum
            time.sleep(0.03)
        raise AssertionError(f'zaman aşımı: {durum}\n{self.olaylar[-6:]}')

    def tur(self, saglayici, metin, sure=25):
        """İletiyi yollar ve bu turun bitmesini bekler; bitiş olayını döndürür."""
        self.yokla(saglayici)
        n = len(self.turler('turn_finished'))
        r = self.post('/message', provider=saglayici, text=metin)
        assert r.status_code == 200, r.get_data(as_text=True)
        self.bekle(saglayici, lambda d, o: len(self.turler('turn_finished')) > n, sure)
        return self.turler('turn_finished')[-1]

    def turler(self, tur):
        return [o for o in self.olaylar if o['type'] == tur]

    def kayitlar(self, tur):
        if not self.kayit.exists():
            return []
        satirlar = [json.loads(s) for s in self.kayit.read_text('utf-8').splitlines()]
        return [v for t, v in satirlar if t == tur]

    def kaydedilen_projeler(self):
        return [json.loads(g) for m, y, g in self.hrma.istekler
                if y == '/api/projects/save']

    def kapat(self):
        self.kopru.shutdown()
        self.hrma.__exit__()


def yasiyor(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


@pytest.fixture
def duzenek(tmp_path, monkeypatch):
    d = Duzenek(tmp_path, monkeypatch)
    yield d
    d.kapat()


@pytest.fixture(params=['codex', 'claude'])
def saglayici(request):
    return request.param
