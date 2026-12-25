"""Sağlayıcı CLI'larını bulma, sürüm denetimi ve alt süreç ortamı.

Yol yalnız SABİT aday dizinlerden ve HRMA sürecinin kendi ``PATH``'inden
gelir; istekten gelen hiçbir metin yola, argümana ya da ortama girmez. HRMA
bu ikilileri paketlemez ve indirmez.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

from hrma.ai_bridge import limits

#: Resmî kurulum sayfaları (sabit; arayüz yalnız bunları açtırabilir).
INSTALL_PAGES = {
    'claude': 'https://code.claude.com/docs/en/setup',
    'codex': 'https://learn.chatgpt.com/docs/codex/cli',
}

_VERSION = re.compile(r'(?<![\d.])(\d{1,5})\.(\d{1,5})\.(\d{1,5})(?![\d.])')

#: HRMA bir Claude Code / Codex oturumunun İÇİNDEN açılmışsa o oturumun
#: işaretleri alt sürece geçmez (yuvalanmış oturum sanılmasın). Kimlik ve
#: sağlayıcı seçimi değişkenlerine (ANTHROPIC_*, CLAUDE_CODE_USE_*,
#: CLAUDE_CONFIG_DIR, CODEX_HOME …) DOKUNULMAZ: HRMA hiçbir giriş yöntemini
#: kaldırmaz ya da kısıtlamaz (code.claude.com/docs/en/legal-and-compliance).
_NESTED_SESSION_VARS = (
    'CLAUDECODE', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_SESSION_ID',
    'CLAUDE_CODE_CHILD_SESSION', 'CLAUDE_CODE_SSE_PORT',
    'CLAUDE_CODE_MESSAGING_SOCKET', 'CLAUDE_CODE_MESSAGING_TOKEN',
    'CLAUDE_CODE_EXECPATH', 'CLAUDE_CODE_SESSION_ATTENDED',
    'CLAUDE_CODE_STARTER_READS_FOLDER_SETTINGS', 'CLAUDE_CODE_CHILD_NOTES_DIR',
    'CLAUDE_PID', 'CLAUDE_EFFORT',
    'CODEX_SANDBOX', 'CODEX_SANDBOX_NETWORK_DISABLED', 'CODEX_THREAD_ID',
    # Sağlayıcının ayrıntılı günlüğü sohbet içeriğini stderr'e taşımasın.
    'RUST_LOG', 'DEBUG',
)

#: Yalnız Claude sürecine eklenen sabitler
#: (code.claude.com/docs/en/env-vars, 22 Ara 2026).
_CLAUDE_ENV = {
    # Kullanıcının claude.ai bağlayıcıları (posta, takvim …) sohbete açılmaz.
    'ENABLE_CLAUDEAI_MCP_SERVERS': 'false',
    # Kişisel CLAUDE.md ve otomatik hafıza HRMA sohbetine karışmaz.
    'CLAUDE_CODE_DISABLE_CLAUDE_MDS': '1',
    'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '1',
    # Araç sayısı az; araç arama katmanı gereksiz.
    'ENABLE_TOOL_SEARCH': 'false',
    'DISABLE_AUTOUPDATER': '1',
    'MCP_TOOL_TIMEOUT': str(limits.MCP_TOOL_TIMEOUT_S * 1000),
}


class ProviderUnavailable(Exception):
    """Sağlayıcı başlatılamaz; ``code`` arayüzde adlı metne çevrilir."""

    def __init__(self, code: str, detail: str = ''):
        super().__init__(code)
        self.code = code
        self.detail = detail


def _candidate_dirs(provider: str) -> List[str]:
    """Bilinen kurulum dizinleri, sonra HRMA'nın kendi PATH'i.

    Finder'dan açılan uygulamanın PATH'i ``/usr/bin:/bin:/usr/sbin:/sbin``
    olduğu için yalnız PATH'e bakmak yetmez.
    """
    home = os.path.expanduser('~')
    if os.name == 'nt':
        local = os.environ.get('LOCALAPPDATA') or os.path.join(home, 'AppData', 'Local')
        dirs = [os.path.join(home, '.local', 'bin'),
                os.path.join(local, 'Programs', 'OpenAI', 'Codex', 'bin'),
                os.path.join(local, 'Microsoft', 'WinGet', 'Links')]
    else:
        dirs = [os.path.join(home, '.local', 'bin'),
                '/opt/homebrew/bin', '/usr/local/bin',
                os.path.join(home, '.npm-global', 'bin'),
                os.path.join(home, '.bun', 'bin')]
    dirs += (os.environ.get('PATH') or '').split(os.pathsep)
    out: List[str] = []
    for d in dirs:
        # Göreli ve boş girdiler ATLANIR: çalışma dizinine bırakılmış bir
        # 'claude' dosyası çalıştırılamaz.
        if d and os.path.isabs(d) and d not in out:
            out.append(d)
    return out


def _safe_executable(path: str) -> bool:
    """Düz dosya mı, çalıştırılabilir mi, başkası üzerine yazabilir mi?"""
    try:
        real = os.path.realpath(path)
        st = os.stat(real)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode) or not os.access(real, os.X_OK):
        return False
    if os.name == 'nt':
        return True
    try:
        parent = os.stat(os.path.dirname(real))
    except OSError:
        return False
    return not (st.st_mode | parent.st_mode) & stat.S_IWOTH


def find_executable(provider: str) -> List[str]:
    """Çalıştırılacak argv ön eki (bugün tek öğe: mutlak yol)."""
    if provider not in limits.PROVIDERS:
        raise ValueError('unknown provider')
    insecure = batch = False
    for directory in _candidate_dirs(provider):
        if os.name == 'nt':
            # .cmd/.bat ÇALIŞTIRILMAZ: Windows bunları cmd.exe ile açar ve
            # argümanlar kabukta yeniden yorumlanır (CVE-2024-27980 sınıfı).
            path = os.path.join(directory, provider + '.exe')
            batch = batch or any(os.path.isfile(os.path.join(directory, provider + ext))
                                 for ext in ('.cmd', '.bat'))
        else:
            path = os.path.join(directory, provider)
        if not os.path.isfile(path):
            continue
        if _safe_executable(path):
            return [path]
        insecure = True
    if insecure:
        raise ProviderUnavailable('insecure_executable')
    if batch:
        raise ProviderUnavailable('batch_launcher_only')
    raise ProviderUnavailable('not_installed')


def build_env(provider: str, prefix: List[str],
              base: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = dict(os.environ if base is None else base)
    for name in _NESTED_SESSION_VARS:
        env.pop(name, None)
    # npm ile kurulan CLI yanındaki 'node'u PATH'ten bulur.
    dirs = [os.path.dirname(prefix[0])] + _candidate_dirs(provider)
    env['PATH'] = os.pathsep.join(dict.fromkeys(d for d in dirs if os.path.isabs(d)))
    env['NO_COLOR'] = '1'
    if os.name != 'nt':
        env['TERM'] = 'dumb'
    if provider == 'claude':
        env.update(_CLAUDE_ENV)
    return env


def run_fixed(argv: List[str], env: Dict[str, str], cwd: str,
              timeout_s: float) -> Tuple[int, str]:
    """Kısa, etkileşimsiz komut: ``(çıkış kodu, stdout)``. stderr ATILIR."""
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env, cwd=cwd,
                              timeout=timeout_s, shell=False, check=False,
                              creationflags=flags)
    except subprocess.TimeoutExpired:
        raise ProviderUnavailable('cli_timeout') from None
    except OSError as exc:
        raise ProviderUnavailable('cli_start_failed', exc.__class__.__name__) from None
    return done.returncode, done.stdout[:65536].decode('utf-8', 'replace')


def read_version(prefix: List[str], env: Dict[str, str], cwd: str) -> Tuple[int, ...]:
    code, out = run_fixed(prefix + ['--version'], env, cwd, limits.VERSION_TIMEOUT_S)
    match = _VERSION.search(out)
    if code != 0 or not match:
        raise ProviderUnavailable('version_unreadable')
    return tuple(int(g) for g in match.groups())


def python_for_stdio() -> str:
    """MCP alt süreci için konsollu yorumlayıcı.

    Windows paketinde HRMA ``pythonw.exe`` ile çalışır; onun stdio'su yoktur.
    """
    exe = sys.executable or ''
    if os.name == 'nt' and os.path.basename(exe).lower() == 'pythonw.exe':
        exe = os.path.join(os.path.dirname(exe), 'python.exe')
    if not exe or not os.path.isfile(exe):
        raise ProviderUnavailable('mcp_python_missing')
    return exe
