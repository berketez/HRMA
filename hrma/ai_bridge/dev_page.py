"""Panelin tek başına deneme sayfası (ürün sayfalarına bağlı DEĞİL).

    python -m hrma.ai_bridge.dev_page --hrma-port 8080 [--port 8970]

``--hrma-port``: açık duran HRMA'nın portu; asistanın araçları ona bağlanır.
Kullanıcının kendi ``claude`` / ``codex`` kurulumunu ve hesabını kullanır:
burada gönderilen her ileti gerçek kullanım kotasından düşer.
"""
from __future__ import annotations

import argparse
import os
import signal
import sys

from flask import Flask, Response

from hrma.ai_bridge.manager import Bridge
from hrma.ai_bridge.routes import create_blueprint, token_meta_tag
from hrma.security.origin_gate import SELF_PORT_CONFIG_KEY

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'static')

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{token}
<title>HRMA — AI panel</title>
<link rel="icon" href="data:,">
<link rel="stylesheet" href="/static/css/fonts.css">
<link rel="stylesheet" href="/static/css/theme.css">
<link rel="stylesheet" href="/static/css/ai_bridge.css">
<style>
body {{ margin: 0; }}
main {{ box-sizing: border-box; height: 100vh; max-width: 900px; margin: 0 auto; padding: 16px; }}
#lang {{ position: fixed; right: 12px; bottom: 12px; }}
@media (max-width: 1100px) {{ #lang {{ position: static; padding: 0 16px 16px; }} }}
</style>
</head>
<body>
<main id="panel"></main>
<div id="lang"></div>
<script src="/static/js/i18n.js"></script>
<script src="/static/js/ai_bridge_panel.js"></script>
<script>
HRMAAiBridge.mount(document.getElementById('panel')).open();
if (window.I18N && I18N.mountSwitcher) I18N.mountSwitcher(document.getElementById('lang'));
</script>
</body>
</html>
"""


def create_app(bridge: Bridge, port: int) -> Flask:
    app = Flask('hrma_ai_dev', static_folder=STATIC, static_url_path='/static')
    app.config[SELF_PORT_CONFIG_KEY] = port
    app.register_blueprint(create_blueprint(bridge))

    @app.get('/')
    def page():
        return Response(_PAGE.format(token=token_meta_tag(bridge)), mimetype='text/html',
                        headers={'Cache-Control': 'no-store',
                                 'Referrer-Policy': 'no-referrer',
                                 'X-Frame-Options': 'DENY'})
    return app


def serve(bridge: Bridge, port: int) -> int:
    # SIGTERM da 'finally'den geçsin: alt süreçler ve geçici dizin kalmaz.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print(f'HRMA AI panel: http://127.0.0.1:{port}', file=sys.stderr)
    try:
        create_app(bridge, port).run(host='127.0.0.1', port=port, debug=False,
                                     threaded=True, use_reloader=False)
    finally:
        bridge.shutdown()
    return 0


def _port(value: str) -> int:
    port = int(value)
    if not 1024 <= port <= 65535:
        raise argparse.ArgumentTypeError('port must be 1024-65535')
    return port


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m hrma.ai_bridge.dev_page')
    ap.add_argument('--hrma-port', type=_port, required=True)
    ap.add_argument('--port', type=_port, default=8970)
    args = ap.parse_args(argv)
    return serve(Bridge(hrma_port=args.hrma_port), args.port)


if __name__ == '__main__':
    sys.exit(main())
