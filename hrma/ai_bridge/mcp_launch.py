"""HRMA MCP sunucusunu panel için başlatan küçük betik (alt süreç).

``python -m hrma.mcp`` ile AYNI sunucudur; iki fark:

1. Yol kurulumu kendisindedir: sağlayıcı süreci HRMA'nın ``sys.path``'ini
   bilmez. Paketli uygulamada ``libs`` ``.pth`` dosyalarıyla birlikte eklenir
   (``packaging/launcher.py::_setup_paths`` ile aynı kural).
2. Yazan araçlar (``readOnlyHint`` doğru OLMAYAN her araç) yalnız kullanıcı
   HRMA panelinde onayladıysa çalışır (``tickets.py``).

Bütün argümanlar HRMA'nın kendi değerleridir; istekten gelen metin taşımaz.
"""
import os
import site
import sys


def _setup_paths() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    # Betiğin kendi dizini standart kitaplığı gölgelemesin.
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or os.getcwd()) != here]
    root = os.path.dirname(os.path.dirname(here))
    libs = os.path.join(os.path.dirname(root), 'libs')
    if os.path.isdir(libs):
        site.addsitedir(libs)
        if libs in sys.path:
            sys.path.remove(libs)
        sys.path.insert(0, libs)
    if root in sys.path:
        sys.path.remove(root)
    sys.path.insert(0, root)


def install_gate(tools_module, ticket_dir: str, ttl_s: float) -> list:
    """Yazan araçların işleyicisini bilet denetimiyle sarar; adlarını döndürür."""
    from hrma.ai_bridge.tickets import consume_ticket

    gated = []
    for tool in tools_module.TOOLS:
        if tool.get('annotations', {}).get('readOnlyHint') is True:
            continue
        name = tool['name']
        original = tools_module.HANDLERS[name]

        def handler(ctx, args, _name=name, _original=original):
            if not consume_ticket(ticket_dir, _name, args, ttl_s):
                return tools_module.tool_error(
                    'approval_missing',
                    'HRMA did not record a user approval for this exact call. '
                    'Nothing was written. Ask the user, then call the tool again.',
                    {'tool': _name})
            return _original(ctx, args)

        tools_module.HANDLERS[name] = handler
        gated.append(name)
    return gated


def main(argv=None) -> int:
    _setup_paths()
    import argparse

    from hrma.ai_bridge import limits
    from hrma.mcp import __main__ as mcp_main
    from hrma.mcp import tools

    ap = argparse.ArgumentParser(prog='hrma-ai-mcp')
    ap.add_argument('--port', required=True)
    ap.add_argument('--projects-dir', required=True)
    ap.add_argument('--ticket-dir', required=True)
    args = ap.parse_args(argv)
    install_gate(tools, args.ticket_dir, limits.TICKET_TTL_S)
    return mcp_main.main(['--port', args.port, '--projects-dir', args.projects_dir])


if __name__ == '__main__':
    sys.exit(main())
