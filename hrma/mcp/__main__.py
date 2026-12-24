"""``python -m hrma.mcp`` — HRMA MCP stdio sunucusu.

Port seçimi (öncelik sırası):
  1. ``--port N``
  2. ``HRMA_PORT`` ortam değişkeni (``hrma/run.py`` ile aynı ad)
  3. ilk araç çağrısında ``hrma.run.PORT_RANGE`` (8080–8090) taraması;
     yalnız HRMA biçiminde yanıt veren port kabul edilir.

Proje dizini: ``--projects-dir`` > ``HRMA_PROJECTS_DIR`` >
``hrma.utils.projects.projects_dir()`` (HRMA ile aynı kural). Dışa
aktarılan dosyalar yalnız ``<proje dizini>/mcp_exports/`` altına yazılır.
"""
from __future__ import annotations

import argparse
import os
import sys


def _port(value: str) -> int:
    try:
        p = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f'port must be an integer: {value!r}') from None
    if not 1 <= p <= 65535:
        raise argparse.ArgumentTypeError(f'port out of range: {p}')
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m hrma.mcp',
                                 description='HRMA MCP server (stdio).')
    ap.add_argument('--port', type=_port, default=None,
                    help='Port of the running HRMA app on 127.0.0.1.')
    ap.add_argument('--projects-dir', default=None,
                    help='HRMA projects folder (default: same rule as HRMA).')
    args = ap.parse_args(argv)

    from hrma.mcp.http_client import HrmaClient
    from hrma.mcp.server import run_stdio
    from hrma.mcp.tools import ResultStore, ToolContext

    port = args.port
    if port is None and os.environ.get('HRMA_PORT'):
        try:
            port = _port(os.environ['HRMA_PORT'])
        except argparse.ArgumentTypeError as exc:
            print(f'hrma-mcp: HRMA_PORT invalid: {exc}', file=sys.stderr)
            return 2
    projects = args.projects_dir or os.environ.get('HRMA_PROJECTS_DIR') or None
    if port is not None:
        ctx = ToolContext(HrmaClient(port), ResultStore(), projects)
    else:
        from hrma.run import PORT_RANGE  # tek kaynak: HRMA'nın port aralığı
        ctx = ToolContext(None, ResultStore(), projects, port_candidates=PORT_RANGE)
    print(f'hrma-mcp: ready (target {ctx.target()})', file=sys.stderr)
    return run_stdio(ctx)


if __name__ == '__main__':
    sys.exit(main())
