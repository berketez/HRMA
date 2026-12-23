"""tests/ui ortak düzeni: geçici proje dizinli gerçek sunucu + Chrome.

Playwright ya da Chrome for Testing kurulu değilse tarayıcı testleri atlanır
(``HRMA_TEST_CHROME`` ile yol verilebilir).
"""
import glob
import os
import shutil
import threading
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[2]
CHROME = os.environ.get('HRMA_TEST_CHROME') or next(iter(sorted(glob.glob(
    str(Path.home() / 'Library/Caches/ms-playwright/chromium-*/*/*.app'
        '/Contents/MacOS/Google Chrome for Testing')), reverse=True)), None)


@pytest.fixture(scope='module')
def tarayici(tmp_path_factory):
    api = pytest.importorskip('playwright.sync_api')
    if not CHROME:
        pytest.skip('Chrome for Testing kurulu değil')
    from werkzeug.serving import make_server
    projeler = tmp_path_factory.mktemp('projeler')
    for p in (KOK / 'examples').glob('*.hrma'):
        shutil.copy(p, projeler / p.name)
    eski = os.environ.get('HRMA_PROJECTS_DIR')
    os.environ['HRMA_PROJECTS_DIR'] = str(projeler)
    from hrma.app import app
    sunucu = make_server('127.0.0.1', 0, app, threaded=True)
    threading.Thread(target=sunucu.serve_forever, daemon=True).start()
    try:
        with api.sync_playwright() as pw:
            # iki sayfa da burada çizim yapmaz: WebGL kapalı, işlemci yakmaz
            b = pw.chromium.launch(executable_path=CHROME,
                                   args=['--disable-3d-apis'])
            yield b, 'http://127.0.0.1:%d' % sunucu.server_port
            b.close()
    finally:
        sunucu.shutdown()
        if eski is None:
            os.environ.pop('HRMA_PROJECTS_DIR', None)
        else:
            os.environ['HRMA_PROJECTS_DIR'] = eski
