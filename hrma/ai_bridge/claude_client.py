"""Claude: değiştirilmemiş ``claude`` CLI'ının yapısal kipi (stream-json).

Süreç bir kez açılır, stdin'i açık tutulur; her kullanıcı iletisi tek JSON
satırıdır. Boşta kapanan sohbet ``--resume`` ile sürer. ``--bare``
KULLANILMAZ (abonelik girişini okumaz). HRMA belirteç okumaz: giriş durumu
``claude auth status`` çıkış kodu ve ``authMethod`` alanıdır.

Denetim iletileri (``control_request`` / ``control_response``): resmî Agent
SDK'nın kullandığı biçim (github.com/anthropics/claude-agent-sdk-python,
``_internal/query.py``, 22 Ara 2026).
"""
from __future__ import annotations

import json
import os
import re
import uuid
from typing import Any, Dict, Optional

from hrma.ai_bridge import limits, tool_summary, wiring
from hrma.ai_bridge.executables import ProviderUnavailable, run_fixed
from hrma.ai_bridge.process import ManagedProcess
from hrma.ai_bridge.session import ProviderSession
from hrma.ai_bridge.textsafe import StreamCleaner, clean_text, find_login_url

#: ``authMethod`` değerleri (cli-reference, ``claude auth status``).
_AUTH_KIND = {'claude.ai': 'subscription', 'oauth_token': 'subscription',
              'api_key': 'api_key', 'api_key_helper': 'api_key',
              'third_party': 'other'}
_TOOL_PREFIX = f'mcp__{wiring.SID}__'
#: "@yol" kullanıcı girdisinde dosya ekler; e-posta adresine dokunulmaz.
_MENTION = re.compile(r'(?<![\w.])@(?=\S)')


def neutral_user_text(text: str) -> str:
    """İletiyi DÜZ METNE indirger: komut (``/config …``) ve dosya anma yok."""
    text = _MENTION.sub('@ ', text)
    if text.lstrip()[:1] in ('/', '!', '#'):
        text = 'User message: ' + text
    return text


class ClaudeSession(ProviderSession):
    provider = 'claude'

    def __init__(self, host):
        super().__init__(host)
        self._conversation: Optional[str] = None
        self._persisted = False
        self._init_ok = False
        self._request_no = 0
        self._interrupt_pending = False
        self._msg_id = ''
        self._blocks: Dict[int, list] = {}
        self._streamed: set = set()
        self._calls: Dict[str, str] = {}
        self._login_proc: Optional[ManagedProcess] = None
        self._login_cleaner = StreamCleaner()

    # -- giriş durumu ------------------------------------------------------
    def _read_auth(self, port: int) -> None:
        code, out = run_fixed(self.command('auth', 'status'), self.env(),
                              self.host.workspace(), limits.AUTH_STATUS_TIMEOUT_S)
        method = None
        try:
            doc = json.loads(out)
            # Bilerek TEK alan: e-posta, kuruluş, yapılandırma dizini okunmaz.
            method = doc.get('authMethod') if isinstance(doc, dict) else None
        except ValueError:
            pass
        del out
        signed_in = code == 0 and method != 'none'
        with self.lock:
            self.auth = 'signed_in' if signed_in else 'signed_out'
            self.auth_kind = _AUTH_KIND.get(method, 'other') if signed_in else None

    # -- süreç -------------------------------------------------------------
    def _start(self, port: int) -> ManagedProcess:
        with self.lock:
            self.starting = True
            self._init_ok = False
            self._interrupt_pending = False
            self._blocks.clear()
            self._streamed.clear()
            self._calls.clear()
        try:
            command = wiring.mcp_command(port, self.host.projects_dir(),
                                         self.host.ticket_dir())
            config = self.host.write_private(
                'claude_mcp.json',
                json.dumps(wiring.claude_mcp_document(command), ensure_ascii=False))
            resume = self._persisted and self._conversation is not None
            if not resume:
                self._conversation = str(uuid.uuid4())
            argv = self.command(*wiring.claude_args(config, self._conversation, resume))
            proc = self.launch(argv, self._on_line)
            self._control({'subtype': 'initialize', 'hooks': None})
            return proc
        finally:
            with self.lock:
                self.starting = False

    def _write(self, message: Dict[str, Any]) -> bool:
        with self.lock:
            proc = self.proc
        if proc is None:
            return False
        return proc.write((json.dumps(message, ensure_ascii=False) + '\n')
                          .encode('utf-8', 'replace'))

    def _control(self, request: Dict[str, Any]) -> bool:
        with self.lock:
            self._request_no += 1
            request_id = f'hrma_{self._request_no}'
        return self._write({'type': 'control_request', 'request_id': request_id,
                            'request': request})

    def _submit(self, text: str, port: int, turn: str) -> None:
        with self.lock:
            alive = self.proc is not None and self.proc.alive
        if not alive:
            self._start(port)
        if self.turn != turn:
            return              # açılırken "yeni sohbet" dendi: ileti GİTMEZ
        sent = self._write({
            'type': 'user', 'parent_tool_use_id': None,
            'session_id': self._conversation,
            'message': {'role': 'user',
                        'content': [{'type': 'text', 'text': neutral_user_text(text)}]}})
        if not sent:
            raise ProviderUnavailable('process_exited')
        if self.interrupted:
            self._control({'subtype': 'interrupt'})

    def _send_interrupt(self) -> None:
        self._control({'subtype': 'interrupt'})

    def _forget_conversation(self) -> None:
        self._conversation = None
        self._persisted = False

    # -- gelen iletiler ----------------------------------------------------
    def _on_line(self, message: Dict[str, Any]) -> None:
        handler = {
            'system': self._on_system, 'stream_event': self._on_stream,
            'assistant': self._on_assistant, 'user': self._on_user,
            'result': self._on_result, 'control_request': self._on_control_request,
            'control_cancel_request': self._on_control_cancel,
        }.get(message.get('type'))
        if handler is not None:
            handler(message)

    def _on_system(self, message: Dict[str, Any]) -> None:
        subtype = message.get('subtype')
        if subtype == 'init':
            self._verify_init(message)
        elif subtype == 'api_retry':
            self.notice('api_retry', attempt=message.get('attempt'),
                        max=message.get('max_retries'),
                        error=message.get('error'))
        elif subtype == 'permission_denied':
            self.notice('request_declined', kind='tool')

    def _verify_init(self, message: Dict[str, Any]) -> None:
        """FAIL-CLOSED: çalışan CLI'ın araç listesi beklenenle uyuşmalı."""
        tools = message.get('tools')
        if not isinstance(tools, list):
            self.fail_closed('init_unreadable')
            return
        allowed = {wiring.claude_tool_name(t) for t in wiring.TOOL_NAMES}
        extra = [t for t in tools
                 if not isinstance(t, str)
                 or (t not in allowed and t not in wiring.CLAUDE_HARMLESS_BUILTINS)]
        if extra:
            self.fail_closed('unexpected_tools', ', '.join(str(t) for t in extra[:8]))
            return
        self._init_ok = True
        if not any(t in allowed for t in tools):
            self.notice('mcp_unavailable')

    def _gate(self) -> bool:
        """``system/init`` görülmeden model çıktısı işlenmez."""
        if self._init_ok:
            return True
        if self.proc is not None:
            self.fail_closed('init_missing')
        return False

    def _on_stream(self, message: Dict[str, Any]) -> None:
        event = message.get('event')
        if message.get('parent_tool_use_id') is not None or not isinstance(event, dict):
            return
        if not self._gate():
            return
        kind = event.get('type')
        index = event.get('index')
        if kind == 'message_start':
            msg = event.get('message')
            self._msg_id = str(msg.get('id') or '')[:80] if isinstance(msg, dict) else ''
            self._blocks.clear()
        elif kind == 'content_block_start':
            block = event.get('content_block')
            if isinstance(block, dict) and block.get('type') == 'text':
                self._blocks[index] = []
        elif kind == 'content_block_delta' and index in self._blocks:
            delta = event.get('delta')
            if isinstance(delta, dict) and delta.get('type') == 'text_delta' \
                    and isinstance(delta.get('text'), str):
                self._blocks[index].append(delta['text'])
                self.delta(f'{self._msg_id}:{index}', delta['text'])
        elif kind == 'content_block_stop' and index in self._blocks:
            text = ''.join(self._blocks.pop(index))
            self._streamed.add(self._msg_id)
            self.message(f'{self._msg_id}:{index}', text)

    def _on_assistant(self, message: Dict[str, Any]) -> None:
        body = message.get('message')
        if message.get('parent_tool_use_id') is not None or not isinstance(body, dict):
            return
        if not self._gate():
            return
        msg_id = str(body.get('id') or '')[:80]
        content = body.get('content')
        for i, block in enumerate(content if isinstance(content, list) else []):
            if not isinstance(block, dict):
                continue
            if block.get('type') == 'text' and isinstance(block.get('text'), str):
                if msg_id not in self._streamed and not self._blocks:
                    self.message(f'{msg_id}:{i}:{uuid.uuid4().hex[:6]}', block['text'])
            elif block.get('type') == 'tool_use':
                name = str(block.get('name') or '')
                if name in wiring.CLAUDE_HARMLESS_BUILTINS:
                    continue
                if not name.startswith(_TOOL_PREFIX):
                    self.fail_closed('unexpected_tools', name)
                    return
                call = str(block.get('id') or '')
                self._calls[call] = name[len(_TOOL_PREFIX):]
                self.tool_started(call, clean_text(self._calls[call], 80))

    def _on_user(self, message: Dict[str, Any]) -> None:
        body = message.get('message')
        content = body.get('content') if isinstance(body, dict) else None
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict) or block.get('type') != 'tool_result':
                continue
            call = str(block.get('tool_use_id') or '')
            tool = self._calls.pop(call, None)
            if tool is None:
                continue
            data = tool_summary.structured_from_text(block.get('content'))
            raw = block.get('content')
            self.tool_finished(call, clean_text(tool, 80), not block.get('is_error'),
                               data, raw if isinstance(raw, str) else '')

    def _on_result(self, message: Dict[str, Any]) -> None:
        # Bu satırdan sonra oturum diskte vardır; --resume kullanılabilir.
        self._persisted = True
        subtype = message.get('subtype')
        failed = bool(message.get('is_error')) or subtype != 'success'
        if not failed:
            self.finish_turn('completed', '')
            return
        # Giriş süresi dolmuş olabilir: sonraki iletide durum yeniden sorulur.
        self.recheck_auth = True
        if not self._init_ok:
            self._forget_conversation()     # sürdürülemeyen kayıt
        if not self.interrupted:
            self.log.add('error', code='provider_error',
                         detail=clean_text(message.get('result') or subtype or '',
                                           limits.MAX_DETAIL_CHARS))
        self.finish_turn('failed', 'provider_error')

    # -- izin soruları -----------------------------------------------------
    def _respond(self, request_id: Any, payload: Dict[str, Any]) -> None:
        self._write({'type': 'control_response', 'response': {
            'subtype': 'success', 'request_id': request_id, 'response': payload}})

    def _on_control_request(self, message: Dict[str, Any]) -> None:
        request_id = message.get('request_id')
        request = message.get('request')
        if not isinstance(request, dict) or request.get('subtype') != 'can_use_tool':
            self._write({'type': 'control_response', 'response': {
                'subtype': 'error', 'request_id': request_id,
                'error': 'Not supported by HRMA'}})
            return
        name = str(request.get('tool_name') or '')
        tool_input = request.get('input')

        def reply(approve: bool) -> None:
            if approve:
                self._respond(request_id, {'behavior': 'allow', 'updatedInput': tool_input})
            else:
                self._respond(request_id, {
                    'behavior': 'deny',
                    'message': 'The user did not approve this action in HRMA.'})

        tool = name[len(_TOOL_PREFIX):] if name.startswith(_TOOL_PREFIX) else ''
        self.ask_approval(tool, tool_input, reply, ref=request_id)

    def _on_control_cancel(self, message: Dict[str, Any]) -> None:
        self.drop_approval_ref(message.get('request_id'))

    # -- hesap bağlama -----------------------------------------------------
    def _login_start(self, port: int) -> None:
        """``claude auth login``: tarayıcıyı CLI kendisi açar, giriş Anthropic'in
        sayfasında biter. HRMA yalnız CLI'ın KENDİ istemini gösterebilir."""
        self._login_cleaner = StreamCleaner()
        try:
            proc = ManagedProcess(
                self.command('auth', 'login'), self.host.workspace(), self.env(),
                on_output=self._on_login_output,
                on_exit=lambda p, code: self._on_login_exit(p, code, port),
                chunked=True)
        except OSError as exc:
            raise ProviderUnavailable('cli_start_failed', exc.__class__.__name__) from None
        with self.lock:
            self._login_proc = proc
            active = self.login_active
        proc.start()
        if not active:          # başlarken vazgeçildi
            self._login_cancel()

    def _on_login_output(self, proc: ManagedProcess, data: bytes) -> None:
        with self.lock:
            if not self.login_active or self._login_proc is not proc:
                return
            text = self._login_cleaner.feed(data.decode('utf-8', 'replace'))
            self.login_text = (self.login_text + text)[-limits.MAX_LOGIN_TEXT_CHARS:]
            self.login_url = find_login_url(self.provider, self.login_text)

    def _on_login_exit(self, proc: ManagedProcess, code: int, port: int) -> None:
        with self.lock:
            if self._login_proc is not proc:
                return
            self._login_proc = None
        if code == 0:
            try:
                self._read_auth(port)
            except ProviderUnavailable as exc:
                self._set_problem(exc)
        ok = code == 0 and self.auth == 'signed_in'
        self.login_finished('done' if ok else 'failed', '' if ok else 'login_failed')

    def login_input(self, text: str) -> bool:
        with self.lock:
            proc = self._login_proc if self.login_active else None
        return proc is not None and proc.write((text + os.linesep).encode('utf-8'))

    def _login_cancel(self) -> None:
        with self.lock:
            proc, self._login_proc = self._login_proc, None
        if proc is not None:
            proc.stop()
