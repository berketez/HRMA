"""Codex: ``codex app-server`` istemcisi (stdio, satır başına JSON).

"jsonrpc" başlığı yoktur; yöntem adları ve alanlar kurulu sürümden üretilen
şemadan okundu (``codex app-server generate-json-schema``, 0.179.0).

İstemci yalnız :data:`ALLOWED_METHODS` içindeki yöntemleri gönderir; aynı
protokolde duran ``command/exec``, ``thread/shellCommand``, ``fs/*`` ve
``config/*Write`` bu listede YOKTUR.
"""
from __future__ import annotations

import json
import threading
from typing import Any, Dict, Optional

from hrma import __version__ as APP_VERSION
from hrma.ai_bridge import limits, wiring
from hrma.ai_bridge.executables import ProviderUnavailable
from hrma.ai_bridge.session import ProviderSession
from hrma.ai_bridge.textsafe import clean_text

ALLOWED_METHODS = frozenset({
    'initialize', 'account/read', 'account/login/start', 'account/login/cancel',
    'experimentalFeature/list', 'config/read', 'mcpServerStatus/list',
    'thread/start', 'thread/resume', 'turn/start', 'turn/interrupt'})

#: Sorulmadan reddedilen sunucu istekleri ve şemadaki ret yanıtları.
_DECLINE = {
    'item/commandExecution/requestApproval': ('command', {'decision': 'decline'}),
    'item/fileChange/requestApproval': ('file', {'decision': 'decline'}),
    'item/permissions/requestApproval': ('permission', {'permissions': {}, 'scope': 'turn'}),
    'item/tool/requestUserInput': ('question', {'answers': {}}),
    'execCommandApproval': ('command', {'decision': 'abort'}),
    'applyPatchApproval': ('file', {'decision': 'abort'}),
}
#: Kapalı olması gereken yerleşik araçların öğe türleri. ``commandExecution``
#: görülürse kabuk kapanmamış demektir: süreç kapatılır.
_FORBIDDEN_ITEMS = frozenset({'commandExecution'})
_UNEXPECTED_ITEMS = frozenset({
    'fileChange', 'webSearch', 'imageView', 'imageGeneration', 'dynamicToolCall',
    'collabAgentToolCall', 'subAgentActivity'})
_AUTH_KIND = {'chatgpt': 'subscription', 'apiKey': 'api_key'}


class _Call:
    __slots__ = ('event', 'result', 'error')

    def __init__(self):
        self.event = threading.Event()
        self.result: Any = None
        self.error: Any = None


class RpcFailure(ProviderUnavailable):
    """app-server hata döndürdü ya da yanıt vermedi."""


class CodexSession(ProviderSession):
    provider = 'codex'

    def __init__(self, host):
        super().__init__(host)
        self._start_lock = threading.Lock()
        self._port = 0
        self._next_id = 0
        self._pending: Dict[int, _Call] = {}
        self._thread: Optional[str] = None
        self._thread_loaded = False
        self._provider_turn: Optional[str] = None
        self._foreign_servers: list = []
        self._calls: Dict[str, Dict[str, Any]] = {}
        self._login_id: Optional[str] = None

    # -- RPC ---------------------------------------------------------------
    def _write(self, message: Dict[str, Any]) -> bool:
        with self.lock:
            proc = self.proc
        return proc is not None and proc.write(
            (json.dumps(message, ensure_ascii=False) + '\n').encode('utf-8', 'replace'))

    def _rpc(self, method: str, params: Dict[str, Any],
             timeout_s: float = limits.RPC_TIMEOUT_S) -> Dict[str, Any]:
        if method not in ALLOWED_METHODS:
            raise ValueError(f'method not allowed: {method}')
        call = _Call()
        with self.lock:
            self._next_id += 1
            rpc_id = self._next_id
            self._pending[rpc_id] = call
        try:
            if not self._write({'method': method, 'id': rpc_id, 'params': params}):
                raise RpcFailure('process_exited')
            if not call.event.wait(timeout_s):
                raise RpcFailure('rpc_timeout', method)
        finally:
            with self.lock:
                self._pending.pop(rpc_id, None)
        if call.error is not None:
            detail = call.error.get('message') if isinstance(call.error, dict) else ''
            raise RpcFailure('rpc_error', f'{method}: {clean_text(detail or "", 300)}')
        return call.result if isinstance(call.result, dict) else {}

    def process_exited(self, proc, code: int) -> None:
        with self.lock:
            mine = self.proc is proc
            waiting = list(self._pending.values()) if mine else []
        super().process_exited(proc, code)
        if mine:
            self._reset_connection()
            self.login_finished('failed', 'process_exited')
        for call in waiting:
            call.error = {'message': 'app-server exited'}
            call.event.set()

    def _reset_connection(self) -> None:
        with self.lock:
            self._thread_loaded = False
            self._provider_turn = None
            self._login_id = None
            self._calls.clear()

    def _detach(self):
        with self.lock:
            waiting = list(self._pending.values())
        proc = super()._detach()
        self._reset_connection()
        for call in waiting:
            call.error = {'message': 'stopped'}
            call.event.set()
        return proc

    # -- bağlantı ----------------------------------------------------------
    def _connect(self, port: int) -> None:
        with self._start_lock:
            with self.lock:
                if self.proc is not None and self.proc.alive:
                    return
                self.starting = True
            try:
                command = wiring.mcp_command(port, self.host.projects_dir(),
                                             self.host.ticket_dir())
                self._port = port
                self.launch(self.command(*wiring.codex_args(command)), self._on_message)
                self._rpc('initialize', {
                    'clientInfo': {'name': 'hrma', 'title': 'HRMA', 'version': APP_VERSION},
                    # Ayrıntılı onay politikası (AskForApproval.granular) bu
                    # yetenek bildirilmeden REDDEDİLİR (ölçüldü, codex-cli
                    # 0.179.0: "askForApproval.granular requires experimentalApi
                    # capability"). Yalnız alan adlarını açar; kabuk, dosya ve
                    # ağ kapalılığı aşağıda ÇALIŞAN sunucudan okunur.
                    'capabilities': {'experimentalApi': True}})
                self._write({'method': 'initialized'})
                self._verify_features()
                self._read_config()
            except ProviderUnavailable:
                self.stop_process()
                raise
            finally:
                with self.lock:
                    self.starting = False

    def _verify_features(self) -> None:
        """FAIL-CLOSED: kabuk ve dosya araçları ÇALIŞAN sunucuda kapalı mı?"""
        enabled: Dict[str, bool] = {}
        cursor = None
        for _ in range(20):
            page = self._rpc('experimentalFeature/list', {'cursor': cursor, 'limit': 200})
            for item in page.get('data') or []:
                if isinstance(item, dict) and isinstance(item.get('name'), str):
                    enabled[item['name']] = item.get('enabled') is not False
            cursor = page.get('nextCursor')
            if not cursor:
                break
        open_ = [n for n in wiring.CODEX_FEATURES_MUST_BE_OFF if enabled.get(n, True)]
        if open_:
            raise ProviderUnavailable('tools_not_closed', ', '.join(open_))

    def _read_config(self) -> None:
        """Etkin ayar: sandbox salt okunur mu; kullanıcının MCP sunucu ADLARI.

        Yanıtın geri kalanı (ortam değerleri olabilir) okunmaz, tutulmaz.
        """
        config = self._rpc('config/read', {'includeLayers': False}).get('config')
        config = config if isinstance(config, dict) else {}
        if config.get('sandbox_mode') != 'read-only':
            raise ProviderUnavailable('sandbox_not_readonly')
        servers = config.get('mcp_servers')
        self._foreign_servers = [str(name) for name in servers if name != wiring.SID] \
            if isinstance(servers, dict) else []

    # -- giriş -------------------------------------------------------------
    def _read_auth(self, port: int) -> None:
        self._connect(port)
        account = self._rpc('account/read', {'refreshToken': False}).get('account')
        # Yalnız tür okunur; e-posta ve çalışma alanı adı alınmaz.
        kind = account.get('type') if isinstance(account, dict) else None
        with self.lock:
            self.auth = 'signed_in' if kind else 'signed_out'
            self.auth_kind = _AUTH_KIND.get(kind, 'other') if kind else None

    def _login_start(self, port: int) -> None:
        self._connect(port)
        answer = self._rpc('account/login/start', {'type': 'chatgpt'})
        with self.lock:
            self._login_id = answer.get('loginId')
            self.login_url = answer.get('authUrl') \
                if isinstance(answer.get('authUrl'), str) else None
            active = self.login_active
        if not active:
            self._login_cancel()
            return
        if not self.login_open():
            self._login_cancel()
            raise ProviderUnavailable('login_url_refused')

    def _login_cancel(self) -> None:
        with self.lock:
            login_id, self._login_id = self._login_id, None
        if login_id:
            self._spawn(self._cancel_rpc, login_id)

    def _cancel_rpc(self, login_id: str) -> None:
        try:
            self._rpc('account/login/cancel', {'loginId': login_id})
        except RpcFailure:
            pass

    def _login_completed(self, params: Dict[str, Any]) -> None:
        with self.lock:
            expected, self._login_id = self._login_id, None
        if params.get('loginId') not in (None, expected):
            return
        if params.get('success') is True:
            self._read_auth(self._port)
        ok = params.get('success') is True and self.auth == 'signed_in'
        self.login_finished('done' if ok else 'failed', '' if ok else 'login_failed')

    # -- sohbet ------------------------------------------------------------
    def _thread_params(self) -> Dict[str, Any]:
        return {
            'cwd': self.host.workspace(),
            'sandbox': 'read-only',
            'approvalPolicy': wiring.CODEX_APPROVAL_POLICY,
            'approvalsReviewer': 'user',
            'developerInstructions': wiring.INSTRUCTIONS,
            # Kullanıcının kendi MCP sunucuları bu sohbette kapatılır
            # (ayar dosyasına dokunulmaz; üst yazma yalnız bu iş parçacığında).
            # NOKTALI anahtar şart: iç içe ``mcp_servers`` sözlüğü tablonun
            # TAMAMINI değiştirir ve HRMA'nın kendi sunucusunu da siler
            # (ölçüldü, codex-cli 0.179.0: araç listesi boş geliyordu).
            'config': {f'mcp_servers.{wiring.toml_key(name)}.enabled': False
                       for name in self._foreign_servers},
        }

    def _open_thread(self) -> None:
        if self._thread_loaded:
            return
        params = self._thread_params()
        if self._thread is None:
            answer = self._rpc('thread/start', params, limits.THREAD_START_TIMEOUT_S)
        else:
            params.update({'threadId': self._thread, 'excludeTurns': True})
            answer = self._rpc('thread/resume', params, limits.THREAD_START_TIMEOUT_S)
        self._verify_thread(answer)
        thread = answer.get('thread')
        self._thread = thread.get('id') if isinstance(thread, dict) else None
        if not isinstance(self._thread, str):
            raise ProviderUnavailable('rpc_error', 'thread/start')
        self._verify_servers()
        self._thread_loaded = True

    @staticmethod
    def _verify_thread(answer: Dict[str, Any]) -> None:
        sandbox = answer.get('sandbox')
        if not isinstance(sandbox, dict) or sandbox.get('type') != 'readOnly' \
                or sandbox.get('networkAccess') is True:
            raise ProviderUnavailable('sandbox_not_readonly')
        policy = answer.get('approvalPolicy')
        granular = policy.get('granular') if isinstance(policy, dict) else None
        expected = wiring.CODEX_APPROVAL_POLICY['granular']
        # Şemada iki alan isteğe bağlıdır; yoksa "kapalı" sayılır.
        if not isinstance(granular, dict) \
                or any(granular.get(k, False) is not v for k, v in expected.items()) \
                or answer.get('approvalsReviewer') != 'user':
            raise ProviderUnavailable('approval_policy_changed')

    def _verify_servers(self) -> None:
        """Sohbette HRMA'nınkinden başka araç sunan MCP sunucusu olmamalı."""
        cursor, ours = None, False
        for _ in range(20):
            page = self._rpc('mcpServerStatus/list', {
                'threadId': self._thread, 'detail': 'toolsAndAuthOnly', 'cursor': cursor,
                'limit': 100}, limits.THREAD_START_TIMEOUT_S)
            for item in page.get('data') or []:
                if not isinstance(item, dict) or not item.get('tools'):
                    continue
                if item.get('name') == wiring.SID:
                    ours = True
                else:
                    raise ProviderUnavailable('foreign_mcp_server', str(item.get('name')))
            cursor = page.get('nextCursor')
            if not cursor:
                break
        if not ours:
            self.notice('mcp_unavailable')

    def _submit(self, text: str, port: int, turn: str) -> None:
        self._connect(port)
        try:
            self._open_thread()
        except ProviderUnavailable:
            self.stop_process()
            raise
        if self.turn != turn:
            return              # açılırken "yeni sohbet" dendi: ileti GİTMEZ
        answer = self._rpc('turn/start', {
            'threadId': self._thread,
            'input': [{'type': 'text', 'text': text, 'text_elements': []}],
            'approvalPolicy': wiring.CODEX_APPROVAL_POLICY,
            'approvalsReviewer': 'user',
            'sandboxPolicy': wiring.CODEX_SANDBOX_POLICY})
        started = answer.get('turn')
        with self.lock:
            if isinstance(started, dict) and self.turn == turn:
                self._provider_turn = started.get('id')
            stop = self.interrupted
        if stop:
            self._send_interrupt()

    def _send_interrupt(self) -> None:
        with self.lock:
            thread, turn = self._thread, self._provider_turn
        if thread and turn:
            self._spawn(self._interrupt_rpc, thread, turn)

    def _interrupt_rpc(self, thread: str, turn: str) -> None:
        try:
            self._rpc('turn/interrupt', {'threadId': thread, 'turnId': turn})
        except RpcFailure:
            pass        # bekçi INTERRUPT_GRACE_S sonunda süreci kapatır

    def _forget_conversation(self) -> None:
        self._thread = None
        self._thread_loaded = False

    # -- gelen iletiler ----------------------------------------------------
    def _on_message(self, message: Dict[str, Any]) -> None:
        method = message.get('method')
        if method is None:
            with self.lock:
                call = self._pending.get(message.get('id')) \
                    if isinstance(message.get('id'), int) else None
            if call is not None:
                call.error = message.get('error')
                call.result = message.get('result')
                call.event.set()
            return
        params = message.get('params')
        params = params if isinstance(params, dict) else {}
        if 'id' in message:
            self._on_request(str(method), message['id'], params)
        else:
            self._on_notification(str(method), params)

    def _on_notification(self, method: str, params: Dict[str, Any]) -> None:
        if method == 'account/login/completed':
            # RPC gerektirir: okuyucu iş parçacığını bekletmemek için ayrı.
            self._spawn(self._login_completed, params)
            return
        thread = params.get('threadId')
        if thread is not None and thread != self._thread:
            return
        if method == 'item/agentMessage/delta':
            self.delta(str(params.get('itemId'))[:100], params.get('delta'))
        elif method == 'item/started':
            self._on_item(params.get('item'), started=True)
        elif method == 'item/completed':
            self._on_item(params.get('item'), started=False)
        elif method == 'turn/started':
            turn = params.get('turn')
            with self.lock:
                if isinstance(turn, dict) and self.turn is not None:
                    self._provider_turn = turn.get('id')
        elif method == 'turn/completed':
            self._on_turn_completed(params.get('turn'))
        elif method == 'error' and params.get('willRetry') is True:
            self.notice('api_retry', attempt=None, max=None, error=None)
        elif method == 'serverRequest/resolved':
            self.drop_approval_ref(params.get('requestId'))
        elif method == 'mcpServer/startupStatus/updated' \
                and params.get('name') == wiring.SID and params.get('status') == 'failed':
            self.notice('mcp_unavailable')

    def _on_item(self, item: Any, started: bool) -> None:
        if not isinstance(item, dict):
            return
        kind, item_id = item.get('type'), str(item.get('id') or '')[:100]
        if kind == 'agentMessage':
            if not started and isinstance(item.get('text'), str):
                self.message(item_id, item['text'])
        elif kind == 'mcpToolCall':
            self._on_tool(item, item_id, started)
        elif kind in _FORBIDDEN_ITEMS:
            self.fail_closed('unexpected_tools', kind)
        elif kind in _UNEXPECTED_ITEMS and started:
            self.notice('unexpected_item', kind=kind)

    @staticmethod
    def _is_builtin_lookup(item: Dict[str, Any]) -> bool:
        """Codex'in kendi kaynak listeleme çağrısı mı (``server: codex``)?

        Yalnız açık MCP sunucularının kaynak ADLARINI verir; okuma ancak
        HRMA'nın kendi sunucusundansa sayılır. Ekranda satır açmaz.
        """
        if item.get('server') != 'codex':
            return False
        if item.get('tool') in ('list_mcp_resources', 'list_mcp_resource_templates'):
            return True
        args = item.get('arguments')
        return item.get('tool') == 'read_mcp_resource' \
            and isinstance(args, dict) and args.get('server') == wiring.SID

    def _on_tool(self, item: Dict[str, Any], item_id: str, started: bool) -> None:
        if self._is_builtin_lookup(item):
            return
        if item.get('server') != wiring.SID:
            self.fail_closed('foreign_mcp_server', str(item.get('server')))
            return
        tool = clean_text(item.get('tool') or '', 80)
        if started:
            with self.lock:
                self._calls[item_id] = {'tool': tool, 'arguments': item.get('arguments')}
            self.tool_started(item_id, tool)
            return
        with self.lock:
            self._calls.pop(item_id, None)
        result = item.get('result') if isinstance(item.get('result'), dict) else {}
        data = result.get('structuredContent')
        error = item.get('error') if isinstance(item.get('error'), dict) else {}
        # HRMA'nın reddi "completed" gelebilir; hükmü HRMA'nın kendi alanı verir.
        ok = item.get('status') == 'completed' and not error \
            and not (isinstance(data, dict) and data.get('ok') is False)
        self.tool_finished(item_id, tool, ok, data, error.get('message') or '')

    def _on_turn_completed(self, turn: Any) -> None:
        turn = turn if isinstance(turn, dict) else {}
        with self.lock:
            if self._provider_turn is not None and turn.get('id') != self._provider_turn:
                return
            self._provider_turn = None
            self._calls.clear()
        status = turn.get('status')
        if status == 'completed':
            self.finish_turn('completed', '')
        elif status == 'interrupted':
            self.finish_turn('interrupted', '')
        else:
            error = turn.get('error') if isinstance(turn.get('error'), dict) else {}
            info = error.get('codexErrorInfo')
            if info == 'unauthorized':
                self.recheck_auth = True
            if not self.interrupted:
                self.log.add('error', code='provider_error',
                             detail=clean_text(error.get('message') or '',
                                               limits.MAX_DETAIL_CHARS))
            self.finish_turn('failed', 'provider_error')

    # -- onay istekleri ----------------------------------------------------
    def _on_request(self, method: str, request_id: Any, params: Dict[str, Any]) -> None:
        if method == 'mcpServer/elicitation/request':
            self._on_elicitation(request_id, params)
        elif method in _DECLINE:
            kind, answer = _DECLINE[method]
            self._write({'id': request_id, 'result': answer})
            self.notice('request_declined', kind=kind)
        else:
            self._write({'id': request_id, 'error': {
                'code': -32601, 'message': 'Not supported by HRMA'}})

    def _on_elicitation(self, request_id: Any, params: Dict[str, Any]) -> None:
        def reply(approve: bool) -> None:
            # ``_meta.persist`` BİLEREK gönderilmez: her çağrı ayrı onaylanır.
            self._write({'id': request_id, 'result': {
                'action': 'accept' if approve else 'decline',
                'content': {} if approve else None}})

        meta = params.get('_meta')
        meta = meta if isinstance(meta, dict) else {}
        ours = params.get('serverName') == wiring.SID \
            and params.get('threadId') in (None, self._thread) \
            and meta.get('codex_approval_kind') == 'mcp_tool_call'
        tool, args = self._approval_call(meta) if ours else ('', None)
        self.ask_approval(tool, args, reply, ref=request_id)

    def _approval_call(self, meta: Dict[str, Any]):
        """Onaylanan çağrının adı ve argümanları.

        Argümanlar ``_meta.tool_params``'tan; yoksa süren TEK HRMA araç
        çağrısından alınır. İkisi de yoksa soru reddedilir (kullanıcı neyi
        onayladığını göremez, bilet de yazılamaz).
        """
        with self.lock:
            active = [c for c in self._calls.values()
                      if c['tool'] in wiring.WRITE_TOOLS]
        name = meta.get('tool_name')
        if isinstance(name, str):
            active = [c for c in active if c['tool'] == name]
        only = active[0] if len(active) == 1 else {}
        tool = name if isinstance(name, str) else only.get('tool', '')
        args = meta.get('tool_params')
        if not isinstance(args, dict):
            args = only.get('arguments')
        return tool, args
