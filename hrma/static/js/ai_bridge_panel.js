/* ====================================================================
   HRMA — "Yapay zekâ ile tasarla" sohbet paneli (ai_bridge_panel.js) · 3.0.8
   --------------------------------------------------------------------
   Tek panel, iki sağlayıcı (Codex | Claude). İkisi de sunucudaki AYNI olay
   modeline çevrilir (hrma/ai_bridge/events.py); bu dosya yalnız olayları
   çizer ve kullanıcının kararlarını iletir. Çerçeve ve üçüncü taraf
   kitaplık YOK.

   GÜVENLİK
     * Sağlayıcı metni GÜVENİLMEZDİR: DOM düğümü + textContent ile basılır.
       Bu dosyada HTML dizgesi yorumlayan hiçbir çağrı yoktur; metindeki
       bağlantılar tıklanabilir yapılmaz.
     * Belirteç <meta name="hrma-ai-bridge-token"> etiketinden okunur, etiket
       hemen silinir; adrese ve tarayıcı deposuna yazılmaz.
     * Tasarım değişikliği yalnız kullanıcının onayıyla olur: proje kaydı ve
       dışa aktarım onay kartıyla (sunucu ayrıca bilet ister), form önerisi
       ai_assistant.js'in önce/sonra tablosuyla.

   KULLANIM
     HRMAAiBridge.mount(kap, {
         token,        // yoksa <meta>'dan okunur
         getContext,   // () => metin | null   (yoksa HRMAAI panelinden)
         onProposal    // (metin) => void      (yoksa HRMAAI paneline verilir)
     }) -> { open, close, destroy }
   open(): panel görünür, yoklama başlar. close(): yoklama durur; sunucu bir
   süre sonra sağlayıcı sürecini kapatır (limits.LEASE_IDLE_S).
   ==================================================================== */
(function (root) {
    'use strict';

    var API = '/api/ai-bridge';
    var TOKEN_META = 'hrma-ai-bridge-token';
    var TOKEN_HEADER = 'X-HRMA-AI-Token';
    var PROVIDERS = [['codex', 'Codex'], ['claude', 'Claude']];
    var POLL_BUSY_MS = 250;
    var POLL_IDLE_MS = 1500;
    var POLL_ERROR_MS = 4000;
    var MAX_TEXT = 20000;            // kutuya yazılan ileti (bağlam ayrı)
    var PROPOSAL_FENCE = 'hrma-oneri';

    // ------------------------------------------------------------------
    // Metinler
    // ------------------------------------------------------------------
    var DICT = {
        en: {
            'aib.title': 'Design with AI',
            'aib.provider': 'Provider',
            'aib.new': 'New chat',
            'aib.send': 'Send',
            'aib.stop': 'Stop',
            'aib.placeholder': 'Describe the engine you need, or ask about a result.',
            'aib.input': 'Message',
            'aib.context': 'Attach the open form',
            'aib.contextAdded': 'Open form attached ({kb} KB)',
            'aib.log': 'Conversation',
            'aib.empty': 'The assistant calculates with HRMA and reads your saved projects. It cannot open files or run commands. Saving and exporting ask you first.',
            'aib.privacy': 'Your messages and the HRMA results the assistant reads go to the provider you chose, under your own account with them. HRMA keeps the conversation only while it is open; the installed tool also saves it in its own folder on this computer, and "New chat" does not delete that copy.',
            'aib.state.unchecked': 'Not checked',
            'aib.state.checking': 'Checking',
            'aib.state.starting': 'Starting',
            'aib.state.busy': 'Answering',
            'aib.state.login': 'Waiting for sign-in',
            'aib.state.approval': 'Waiting for your approval',
            'aib.state.ready': 'Ready',
            'aib.state.signedOut': 'Not signed in',
            'aib.state.problem': 'Unavailable',
            'aib.state.offline': 'No connection to HRMA',
            'aib.recheck': 'Check again',
            'aib.install': 'Open the install page',
            'aib.connect.codex': 'Connect your OpenAI account',
            'aib.connect.claude': 'Connect your Claude account',
            'aib.signin.codex': 'Codex is installed but not signed in. Sign-in finishes on OpenAI\'s page in your browser. HRMA does not see or store your password.',
            'aib.signin.claude': 'Claude Code is installed but not signed in. Sign-in finishes on Anthropic\'s page in your browser. HRMA does not see or store your password.',
            'aib.login.waiting': 'Finish signing in on the page that opened in your browser.',
            'aib.login.cancel': 'Cancel sign-in',
            'aib.login.help': 'The browser did not open, or it gave me a code',
            'aib.login.cli': 'Message from Claude Code',
            'aib.login.open': 'Open the sign-in page',
            'aib.login.code': 'Code from the browser',
            'aib.login.submit': 'Submit code',
            'aib.login.note': 'The code goes straight to Claude Code. HRMA does not keep it.',
            'aib.login.done': 'Signed in.',
            'aib.login.failed': 'Sign-in did not finish. Try again.',
            'aib.login.cancelled': 'Sign-in cancelled.',
            'aib.apiKey': 'This tool is signed in with an API key, so usage is billed to that API account, not to a subscription.',
            'aib.you': 'You',
            'aib.stopped': 'Stopped.',
            'aib.lost': 'Earlier messages are no longer available.',
            'aib.motor.hybrid': 'Hybrid', 'aib.motor.solid': 'Solid', 'aib.motor.liquid': 'Liquid',
            'aib.metric.specific_impulse_s': 'Isp (design point)',
            'aib.metric.isp_sl_s': 'sea-level Isp',
            'aib.metric.thrust_N': 'thrust',
            'aib.metric.average_thrust_N': 'average thrust',
            'aib.metric.thrust_sl_N': 'sea-level thrust',
            'aib.metric.burn_time_s': 'burn time',
            'aib.action.hrma_list_projects': 'Project list',
            'aib.action.hrma_load_project': 'Project read',
            'aib.action.hrma_calculate_motor': 'Engine calculation',
            'aib.action.hrma_get_result_section': 'Result read',
            'aib.action.hrma_export_step': 'STEP export',
            'aib.action.hrma_save_project': 'Project save',
            'aib.done.hrma_list_projects': 'Projects listed: {count}',
            'aib.done.hrma_load_project': 'Project read: {name}',
            'aib.done.hrma_calculate_motor': '{motor} engine calculated',
            'aib.done.hrma_get_result_section': 'Result section read: {section}',
            'aib.done.hrma_export_step': 'STEP package written: {relative_to_projects_dir}',
            'aib.done.hrma_save_project': 'Project saved',
            'aib.running': '{action} in progress',
            'aib.fail': '{action}: not done',
            'aib.approve': 'Approve',
            'aib.decline': 'Decline',
            'aib.ask.hrma_save_project': 'The assistant wants to save the project "{name}".',
            'aib.ask.hrma_export_step': 'The assistant wants to write "{file_stem}_STEP_package.zip" to your HRMA projects folder.',
            'aib.ask.overwrite': 'This REPLACES the existing project with that name.',
            'aib.ask.design': 'Design to be written: {design}',
            'aib.ask.designUnknown': 'HRMA has no summary of this design in this chat. Ask the assistant which engine it is before you approve.',
            'aib.asked.approve': 'Approved',
            'aib.asked.decline': 'Declined',
            'aib.asked.expired': 'No answer; declined',
            'aib.asked.cancelled': 'Cancelled',
            'aib.proposal': 'Proposed changes to the open form',
            'aib.proposal.check': 'Review in the form',
            'aib.proposal.none': 'Open an engine design page to review this proposal.',
            'aib.notice.api_retry': 'The provider did not answer; trying again.',
            'aib.notice.request_declined': 'HRMA declined a request outside its own tools.',
            'aib.notice.unexpected_item': 'The provider used a tool outside HRMA ({kind}).',
            'aib.notice.output_limit': 'The answer got too long and was stopped.',
            'aib.notice.line_dropped': 'One oversized message from the provider was skipped.',
            'aib.notice.turn_timeout': 'The answer took too long and was stopped.',
            'aib.notice.mcp_unavailable': 'HRMA tools did not start, so the assistant cannot calculate.',
            'aib.err.not_installed.codex': 'Codex is not installed on this computer. HRMA does not install it for you.',
            'aib.err.not_installed.claude': 'Claude Code is not installed on this computer. HRMA does not install it for you.',
            'aib.err.version_too_old': 'The installed version ({version}) is too old. Update it, then check again.',
            'aib.err.version_unreadable': 'The installed tool did not report a version.',
            'aib.err.batch_launcher_only': 'Only a .cmd launcher was found. HRMA does not run those; use the provider\'s own Windows installer.',
            'aib.err.insecure_executable': 'Any user on this computer can change the installed program, so HRMA did not run it. Fix its file permissions or reinstall it.',
            'aib.err.cli_timeout': 'The installed tool did not answer in time.',
            'aib.err.cli_start_failed': 'The installed tool could not be started.',
            'aib.err.mcp_python_missing': 'HRMA could not find its own Python to start its tools.',
            'aib.err.signed_out': 'You are not signed in.',
            'aib.err.login_url_refused': 'The provider returned an unexpected sign-in address. HRMA did not open it.',
            'aib.err.workspace_not_empty': 'The ai_workspace folder inside your HRMA projects folder is not empty. Move its files elsewhere, then try again.',
            'aib.err.workspace_unsafe': 'The ai_workspace folder points to another location. Remove it, then try again.',
            'aib.err.workspace_unavailable': 'HRMA could not create the ai_workspace folder in your projects folder.',
            'aib.err.tools_not_closed': 'This version did not turn off its own command and file tools, so HRMA did not start the chat.',
            'aib.err.unexpected_tools': 'The provider opened a tool outside HRMA, so HRMA closed the chat.',
            'aib.err.foreign_mcp_server': 'Another tool server was active in this chat, so HRMA closed it.',
            'aib.err.sandbox_not_readonly': 'The provider did not accept read-only mode, so HRMA did not start the chat.',
            'aib.err.approval_policy_changed': 'The provider did not accept HRMA\'s approval rules, so HRMA did not start the chat.',
            'aib.err.init_missing': 'The provider started without reporting its tools, so HRMA closed the chat.',
            'aib.err.init_unreadable': 'The provider\'s tool list could not be read, so HRMA closed the chat.',
            'aib.err.process_exited': 'The provider\'s program closed unexpectedly. Send your message again.',
            'aib.err.provider_error': 'The provider returned an error.',
            'aib.err.rpc_timeout': 'The provider did not answer in time.',
            'aib.err.rpc_error': 'The provider rejected a request from HRMA.',
            'aib.err.approval_not_recorded': 'The approval could not be recorded, so nothing was written.',
            'aib.err.shutdown': 'HRMA is closing.',
            'aib.err.panel_gone': 'The chat was closed because the panel stopped responding.',
            'aib.err.internal_error': 'HRMA had an internal error in this chat.',
            'aib.err.busy': 'Wait for the current answer to finish.',
            'aib.err.text_too_long': 'The message is too long.',
            'aib.err.token_invalid': 'HRMA was restarted. Reload this page.',
            'aib.err.other': 'The request was not completed ({code}).'
        },
        tr: {
            'aib.title': 'Yapay zekâ ile tasarla',
            'aib.provider': 'Sağlayıcı',
            'aib.new': 'Yeni sohbet',
            'aib.send': 'Gönder',
            'aib.stop': 'Durdur',
            'aib.placeholder': 'İstediğiniz motoru anlatın ya da bir sonucu sorun.',
            'aib.input': 'İleti',
            'aib.context': 'Açık formu ekle',
            'aib.contextAdded': 'Açık form eklendi ({kb} KB)',
            'aib.log': 'Sohbet',
            'aib.empty': 'Asistan HRMA ile hesap yapar ve kayıtlı projelerinizi okur. Dosya açamaz, komut çalıştıramaz. Kaydetmeden ve dışa aktarmadan önce size sorar.',
            'aib.privacy': 'İletileriniz ve asistanın okuduğu HRMA sonuçları, seçtiğiniz sağlayıcıya kendi hesabınızla gider. HRMA sohbeti yalnız açıkken tutar; kurulu araç onu bu bilgisayarda kendi klasörüne de kaydeder ve "Yeni sohbet" o kopyayı silmez.',
            'aib.state.unchecked': 'Denetlenmedi',
            'aib.state.checking': 'Denetleniyor',
            'aib.state.starting': 'Başlatılıyor',
            'aib.state.busy': 'Yanıtlıyor',
            'aib.state.login': 'Giriş bekleniyor',
            'aib.state.approval': 'Onayınızı bekliyor',
            'aib.state.ready': 'Hazır',
            'aib.state.signedOut': 'Giriş yapılmamış',
            'aib.state.problem': 'Kullanılamıyor',
            'aib.state.offline': 'HRMA ile bağlantı yok',
            'aib.recheck': 'Yeniden denetle',
            'aib.install': 'Kurulum sayfasını aç',
            'aib.connect.codex': 'OpenAI hesabınızı bağlayın',
            'aib.connect.claude': 'Claude hesabınızı bağlayın',
            'aib.signin.codex': 'Codex kurulu ama giriş yapılmamış. Giriş, tarayıcınızda OpenAI\'nin sayfasında tamamlanır. HRMA parolanızı görmez ve saklamaz.',
            'aib.signin.claude': 'Claude Code kurulu ama giriş yapılmamış. Giriş, tarayıcınızda Anthropic\'in sayfasında tamamlanır. HRMA parolanızı görmez ve saklamaz.',
            'aib.login.waiting': 'Tarayıcınızda açılan sayfada girişi tamamlayın.',
            'aib.login.cancel': 'Girişten vazgeç',
            'aib.login.help': 'Tarayıcı açılmadı ya da bana bir kod verdi',
            'aib.login.cli': 'Claude Code\'un iletisi',
            'aib.login.open': 'Giriş sayfasını aç',
            'aib.login.code': 'Tarayıcının verdiği kod',
            'aib.login.submit': 'Kodu gönder',
            'aib.login.note': 'Kod doğrudan Claude Code\'a gider. HRMA saklamaz.',
            'aib.login.done': 'Giriş yapıldı.',
            'aib.login.failed': 'Giriş tamamlanmadı. Yeniden deneyin.',
            'aib.login.cancelled': 'Girişten vazgeçildi.',
            'aib.apiKey': 'Bu araçta API anahtarıyla giriş yapılmış; kullanım aboneliğe değil o API hesabına yazılır.',
            'aib.you': 'Siz',
            'aib.stopped': 'Durduruldu.',
            'aib.lost': 'Daha eski iletiler artık görüntülenemiyor.',
            'aib.motor.hybrid': 'Hibrit', 'aib.motor.solid': 'Katı', 'aib.motor.liquid': 'Sıvı',
            'aib.metric.specific_impulse_s': 'Isp (tasarım noktası)',
            'aib.metric.isp_sl_s': 'deniz seviyesi Isp',
            'aib.metric.thrust_N': 'itki',
            'aib.metric.average_thrust_N': 'ortalama itki',
            'aib.metric.thrust_sl_N': 'deniz seviyesi itkisi',
            'aib.metric.burn_time_s': 'yanma süresi',
            'aib.action.hrma_list_projects': 'Proje listesi',
            'aib.action.hrma_load_project': 'Proje okuma',
            'aib.action.hrma_calculate_motor': 'Motor hesabı',
            'aib.action.hrma_get_result_section': 'Sonuç okuma',
            'aib.action.hrma_export_step': 'STEP dışa aktarımı',
            'aib.action.hrma_save_project': 'Proje kaydı',
            'aib.done.hrma_list_projects': 'Projeler listelendi: {count}',
            'aib.done.hrma_load_project': 'Proje okundu: {name}',
            'aib.done.hrma_calculate_motor': '{motor} motor hesaplandı',
            'aib.done.hrma_get_result_section': 'Sonuç bölümü okundu: {section}',
            'aib.done.hrma_export_step': 'STEP paketi yazıldı: {relative_to_projects_dir}',
            'aib.done.hrma_save_project': 'Proje kaydedildi',
            'aib.running': '{action} sürüyor',
            'aib.fail': '{action}: yapılmadı',
            'aib.approve': 'Onayla',
            'aib.decline': 'Reddet',
            'aib.ask.hrma_save_project': 'Asistan "{name}" projesini kaydetmek istiyor.',
            'aib.ask.hrma_export_step': 'Asistan HRMA proje klasörüne "{file_stem}_STEP_package.zip" dosyasını yazmak istiyor.',
            'aib.ask.overwrite': 'Bu işlem aynı adlı var olan projenin YERİNE geçer.',
            'aib.ask.design': 'Yazılacak tasarım: {design}',
            'aib.ask.designUnknown': 'Bu tasarımın özeti bu sohbette yok. Onaylamadan önce asistana hangi motor olduğunu sorun.',
            'aib.asked.approve': 'Onaylandı',
            'aib.asked.decline': 'Reddedildi',
            'aib.asked.expired': 'Yanıt verilmedi; reddedildi',
            'aib.asked.cancelled': 'İptal edildi',
            'aib.proposal': 'Açık form için değişiklik önerisi',
            'aib.proposal.check': 'Formda incele',
            'aib.proposal.none': 'Bu öneriyi incelemek için bir motor tasarım sayfası açın.',
            'aib.notice.api_retry': 'Sağlayıcı yanıt vermedi; yeniden deneniyor.',
            'aib.notice.request_declined': 'HRMA, kendi araçları dışındaki bir isteği reddetti.',
            'aib.notice.unexpected_item': 'Sağlayıcı HRMA dışında bir araç kullandı ({kind}).',
            'aib.notice.output_limit': 'Yanıt çok uzadığı için durduruldu.',
            'aib.notice.line_dropped': 'Sağlayıcının aşırı büyük bir iletisi atlandı.',
            'aib.notice.turn_timeout': 'Yanıt çok uzun sürdüğü için durduruldu.',
            'aib.notice.mcp_unavailable': 'HRMA araçları başlamadı; asistan hesap yapamaz.',
            'aib.err.not_installed.codex': 'Codex bu bilgisayarda kurulu değil. HRMA onu sizin yerinize kurmaz.',
            'aib.err.not_installed.claude': 'Claude Code bu bilgisayarda kurulu değil. HRMA onu sizin yerinize kurmaz.',
            'aib.err.version_too_old': 'Kurulu sürüm ({version}) çok eski. Güncelleyin, sonra yeniden denetleyin.',
            'aib.err.version_unreadable': 'Kurulu araç sürümünü bildirmedi.',
            'aib.err.batch_launcher_only': 'Yalnız .cmd başlatıcısı bulundu. HRMA bunları çalıştırmaz; sağlayıcının kendi Windows kurucusunu kullanın.',
            'aib.err.insecure_executable': 'Kurulu programı bu bilgisayardaki her kullanıcı değiştirebiliyor; HRMA bu yüzden çalıştırmadı. Dosya izinlerini düzeltin ya da yeniden kurun.',
            'aib.err.cli_timeout': 'Kurulu araç zamanında yanıt vermedi.',
            'aib.err.cli_start_failed': 'Kurulu araç başlatılamadı.',
            'aib.err.mcp_python_missing': 'HRMA, araçlarını başlatacak kendi Python\'unu bulamadı.',
            'aib.err.signed_out': 'Giriş yapılmamış.',
            'aib.err.login_url_refused': 'Sağlayıcı beklenmeyen bir giriş adresi döndürdü. HRMA açmadı.',
            'aib.err.workspace_not_empty': 'HRMA proje klasöründeki ai_workspace klasörü boş değil. İçindekileri başka yere taşıyın, sonra yeniden deneyin.',
            'aib.err.workspace_unsafe': 'ai_workspace klasörü başka bir yeri gösteriyor. Kaldırın, sonra yeniden deneyin.',
            'aib.err.workspace_unavailable': 'HRMA, proje klasöründe ai_workspace klasörünü oluşturamadı.',
            'aib.err.tools_not_closed': 'Bu sürüm kendi komut ve dosya araçlarını kapatmadı; HRMA sohbeti başlatmadı.',
            'aib.err.unexpected_tools': 'Sağlayıcı HRMA dışında bir araç açtı; HRMA sohbeti kapattı.',
            'aib.err.foreign_mcp_server': 'Bu sohbette başka bir araç sunucusu etkindi; HRMA sohbeti kapattı.',
            'aib.err.sandbox_not_readonly': 'Sağlayıcı salt okunur kipi kabul etmedi; HRMA sohbeti başlatmadı.',
            'aib.err.approval_policy_changed': 'Sağlayıcı HRMA\'nın onay kurallarını kabul etmedi; HRMA sohbeti başlatmadı.',
            'aib.err.init_missing': 'Sağlayıcı araçlarını bildirmeden başladı; HRMA sohbeti kapattı.',
            'aib.err.init_unreadable': 'Sağlayıcının araç listesi okunamadı; HRMA sohbeti kapattı.',
            'aib.err.process_exited': 'Sağlayıcının programı beklenmedik biçimde kapandı. İletinizi yeniden gönderin.',
            'aib.err.provider_error': 'Sağlayıcı hata döndürdü.',
            'aib.err.rpc_timeout': 'Sağlayıcı zamanında yanıt vermedi.',
            'aib.err.rpc_error': 'Sağlayıcı HRMA\'nın bir isteğini reddetti.',
            'aib.err.approval_not_recorded': 'Onay kaydedilemedi; hiçbir şey yazılmadı.',
            'aib.err.shutdown': 'HRMA kapanıyor.',
            'aib.err.panel_gone': 'Panel yanıt vermediği için sohbet kapatıldı.',
            'aib.err.internal_error': 'Bu sohbette HRMA\'nın içinde bir hata oluştu.',
            'aib.err.busy': 'Süren yanıtın bitmesini bekleyin.',
            'aib.err.text_too_long': 'İleti çok uzun.',
            'aib.err.token_invalid': 'HRMA yeniden başlatıldı. Bu sayfayı yenileyin.',
            'aib.err.other': 'İstek tamamlanmadı ({code}).'
        }
    };

    // Ürün sözlüğüne de kaydedilir (i18n.js sözleşmesi); panel kendi
    // sözlüğünden okur, i18n.js yüklenmese de çalışır.
    if (root.I18N && typeof root.I18N.register === 'function') {
        root.I18N.register(DICT, 'ai_bridge_panel.js');
    } else {
        (root.__I18N_PENDING = root.__I18N_PENDING || []).push(DICT);
    }

    function lang() {
        return root.I18N && root.I18N.lang === 'tr' ? 'tr' : 'en';
    }
    function has(key) { return Object.prototype.hasOwnProperty.call(DICT.en, key); }
    function T(key, params) {
        var text = has(key) ? DICT[lang()][key] : key;
        return text.replace(/\{(\w+)\}/g, function (whole, name) {
            return params && Object.prototype.hasOwnProperty.call(params, name)
                && params[name] !== null && params[name] !== undefined
                ? String(params[name]) : '—';
        });
    }
    function errorText(code, provider, params) {
        var own = 'aib.err.' + code + '.' + provider;
        if (has(own)) return T(own, params);
        return has('aib.err.' + code) ? T('aib.err.' + code, params)
            : T('aib.err.other', { code: code });
    }
    function number(value, digits) {
        var text = Number(value).toFixed(digits);
        return lang() === 'tr' ? text.replace('.', ',') : text;
    }

    // ------------------------------------------------------------------
    // DOM yardımcıları — yalnız düğüm + textContent
    // ------------------------------------------------------------------
    function el(doc, tag, cls, text) {
        var node = doc.createElement(tag);
        if (cls) node.className = cls;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }
    function button(doc, cls, text, onClick) {
        var b = el(doc, 'button', 'hrma-aib-btn' + (cls ? ' ' + cls : ''), text);
        b.type = 'button';
        if (onClick) b.addEventListener('click', onClick);
        return b;
    }
    function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

    // ------------------------------------------------------------------
    // Süzülmüş markdown: başlık, liste, tablo, kod, kalın. Bağlantı, resim ve
    // HTML YOK (metin olarak kalır).
    // ------------------------------------------------------------------
    function inline(doc, parent, text) {
        text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/).forEach(function (part) {
            if (!part) return;
            if (part.length > 2 && part.charAt(0) === '`' && part.slice(-1) === '`') {
                parent.appendChild(el(doc, 'code', null, part.slice(1, -1)));
            } else if (part.length > 4 && part.slice(0, 2) === '**' && part.slice(-2) === '**') {
                parent.appendChild(el(doc, 'strong', null, part.slice(2, -2)));
            } else {
                parent.appendChild(doc.createTextNode(part));
            }
        });
    }
    function cells(line) {
        return line.trim().replace(/^\||\|$/g, '').split('|').map(function (c) { return c.trim(); });
    }
    function markdown(doc, parent, text, onFence) {
        var lines = String(text).split('\n');
        var i = 0, m;
        while (i < lines.length) {
            var line = lines[i];
            if (!line.trim()) { i += 1; continue; }
            if ((m = /^\s*```\s*([\w-]*)/.exec(line))) {
                var body = [];
                for (i += 1; i < lines.length && !/^\s*```\s*$/.test(lines[i]); i += 1) body.push(lines[i]);
                var closed = i < lines.length;
                i += 1;
                if (onFence && closed && onFence(parent, m[1], body.join('\n'))) continue;
                var pre = el(doc, 'pre', 'hrma-aib-code');
                pre.appendChild(el(doc, 'code', null, body.join('\n')));
                parent.appendChild(pre);
                continue;
            }
            if ((m = /^(#{1,6})\s+(.*)$/.exec(line))) {
                var h = el(doc, 'p', 'hrma-aib-h');
                inline(doc, h, m[2]);
                parent.appendChild(h);
                i += 1;
                continue;
            }
            if (line.indexOf('|') >= 0 && i + 1 < lines.length
                    && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1])) {
                var wrap = el(doc, 'div', 'hrma-aib-tablewrap');
                var table = el(doc, 'table');
                var row = el(doc, 'tr');
                cells(line).forEach(function (c) {
                    var th = el(doc, 'th'); inline(doc, th, c); row.appendChild(th);
                });
                table.appendChild(row);
                for (i += 2; i < lines.length && lines[i].indexOf('|') >= 0; i += 1) {
                    row = el(doc, 'tr');
                    cells(lines[i]).forEach(function (c) {
                        var td = el(doc, 'td'); inline(doc, td, c); row.appendChild(td);
                    });
                    table.appendChild(row);
                }
                wrap.appendChild(table);
                parent.appendChild(wrap);
                continue;
            }
            if ((m = /^\s*([-*•]|\d{1,3}[.)])\s+/.exec(line))) {
                var ordered = /\d/.test(m[1]);
                var list = el(doc, ordered ? 'ol' : 'ul');
                if (ordered) list.setAttribute('start', String(parseInt(m[1], 10)));
                while (i < lines.length && (m = /^\s*([-*•]|\d{1,3}[.)])\s+(.*)$/.exec(lines[i]))
                        && /\d/.test(m[1]) === ordered) {
                    var li = el(doc, 'li');
                    inline(doc, li, m[2]);
                    list.appendChild(li);
                    i += 1;
                }
                parent.appendChild(list);
                continue;
            }
            var p = el(doc, 'p');
            var first = true;
            while (i < lines.length && lines[i].trim() && !/^\s*(```|#{1,6}\s|[-*•]\s|\d{1,3}[.)]\s)/.test(lines[i])) {
                if (!first) p.appendChild(el(doc, 'br'));
                inline(doc, p, lines[i]);
                first = false;
                i += 1;
            }
            if (first) { inline(doc, p, line); i += 1; }
            parent.appendChild(p);
        }
    }

    // ------------------------------------------------------------------
    // Araç satırı metni
    // ------------------------------------------------------------------
    var DIGITS = { isp: 1, thrust: 0, burn_time: 2 };
    function toolDoneText(event) {
        var s = event.summary || {};
        var key = 'aib.done.' + event.tool;
        if (!has(key)) return event.tool;
        var params = { count: s.count, name: s.name, section: s.section,
                       relative_to_projects_dir: s.relative_to_projects_dir,
                       motor: s.motor_type ? T('aib.motor.' + s.motor_type) : null };
        var text = T(key, params);
        var metrics = metricTexts(s);
        return metrics.length ? text + ': ' + metrics.join(' · ') : text;
    }
    function metricTexts(summary) {
        return (summary.metrics || []).map(function (m) {
            var label = has('aib.metric.' + m.field) ? T('aib.metric.' + m.field) : m.field;
            return label + ' ' + number(m.value, DIGITS[m.key] === undefined ? 2 : DIGITS[m.key])
                + ' ' + m.unit;
        });
    }
    /** Onay kartının tasarım satırı: HRMA'nın o sonuç için hesapladığı özet. */
    function designText(design) {
        var parts = metricTexts(design || {});
        if (design && design.motor_type) parts.unshift(T('aib.motor.' + design.motor_type));
        return parts.length ? T('aib.ask.design', { design: parts.join(' · ') }) : '';
    }
    function toolAction(tool) {
        return has('aib.action.' + tool) ? T('aib.action.' + tool) : tool;
    }
    // Onay isteyen araç, onay gelene kadar "sürüyor" DEĞİLDİR.
    function toolRunText(tool) {
        return has('aib.ask.' + tool) ? toolAction(tool)
            : T('aib.running', { action: toolAction(tool) });
    }

    // ------------------------------------------------------------------
    // Varsayılan bağlantılar: ai_assistant.js (öneri şeması ve onaylı uygulama
    // ORADA; burada ikinci kopya yok)
    // ------------------------------------------------------------------
    function assistantPanel() {
        return root.HRMAAI && root.HRMAAI.panel ? root.HRMAAI.panel() : null;
    }
    function defaultContext() {
        var p = assistantPanel();
        return p ? p.metniKur(p.baglam()) : null;
    }
    function defaultProposal(text) {
        var p = assistantPanel();
        if (!p) return false;
        p.yap.value = text;
        p.acKapa(true);
        p.denetle();
        return true;
    }

    // ------------------------------------------------------------------
    // Panel
    // ------------------------------------------------------------------
    function readToken(doc) {
        var meta = doc.querySelector('meta[name="' + TOKEN_META + '"]');
        if (!meta) return '';
        var token = meta.getAttribute('content') || '';
        if (meta.parentNode) meta.parentNode.removeChild(meta);
        return token;
    }

    function Panel(container, options) {
        options = options || {};
        this.doc = container.ownerDocument;
        this.container = container;
        this.token = options.token || readToken(this.doc);
        this.getContext = options.getContext || defaultContext;
        this.onProposal = options.onProposal || defaultProposal;
        this.provider = PROVIDERS[0][0];
        this.running = false;
        this.timer = null;
        this.epoch = 0;             // sağlayıcı değişince eski yanıtlar atılır
        this.build();
        this.resetView();
        var self = this;
        this.offLang = root.I18N && root.I18N.onChange
            ? root.I18N.onChange(function () { self.relabel(); }) : null;
    }

    Panel.prototype.build = function () {
        var doc = this.doc, self = this;
        var box = el(doc, 'section', 'hrma-aib');
        var head = el(doc, 'header', 'hrma-aib-head');
        this.titleEl = el(doc, 'h2', 'hrma-aib-title');
        this.providersEl = el(doc, 'div', 'hrma-aib-providers');
        this.providersEl.setAttribute('role', 'group');
        PROVIDERS.forEach(function (p) {
            var b = button(doc, 'hrma-aib-provider', p[1], function () { self.select(p[0]); });
            b.setAttribute('data-provider', p[0]);
            self.providersEl.appendChild(b);
        });
        this.stateEl = el(doc, 'span', 'hrma-aib-state');
        this.stateEl.setAttribute('role', 'status');
        this.newBtn = button(doc, 'hrma-aib-quiet', '', function () { self.newChat(); });
        [this.titleEl, this.providersEl, this.stateEl, this.newBtn]
            .forEach(function (n) { head.appendChild(n); });

        this.setupEl = el(doc, 'div', 'hrma-aib-setup');
        this.logEl = el(doc, 'div', 'hrma-aib-log');
        this.logEl.setAttribute('role', 'log');
        this.logEl.tabIndex = 0;

        var form = el(doc, 'form', 'hrma-aib-composer');
        this.inputEl = el(doc, 'textarea', 'hrma-aib-input');
        this.inputEl.rows = 3;
        this.inputEl.maxLength = MAX_TEXT;
        this.inputEl.addEventListener('keydown', function (e) {
            if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
                e.preventDefault();
                self.send();
            }
        });
        var row = el(doc, 'div', 'hrma-aib-row');
        this.ctxLabel = el(doc, 'label', 'hrma-aib-check');
        this.ctxBox = el(doc, 'input');
        this.ctxBox.type = 'checkbox';
        this.ctxText = el(doc, 'span');
        this.ctxLabel.appendChild(this.ctxBox);
        this.ctxLabel.appendChild(this.ctxText);
        this.stopBtn = button(doc, '', '', function () { self.post('/interrupt'); });
        this.sendBtn = button(doc, 'hrma-aib-primary', '');
        this.sendBtn.type = 'submit';
        [this.ctxLabel, this.stopBtn, this.sendBtn].forEach(function (n) { row.appendChild(n); });
        this.alertEl = el(doc, 'p', 'hrma-aib-alert');
        this.alertEl.setAttribute('role', 'alert');
        form.appendChild(this.alertEl);
        form.appendChild(this.inputEl);
        form.appendChild(row);
        form.addEventListener('submit', function (e) { e.preventDefault(); self.send(); });
        this.privacyEl = el(doc, 'p', 'hrma-aib-privacy');

        [head, this.setupEl, this.logEl, form, this.privacyEl]
            .forEach(function (n) { box.appendChild(n); });
        this.box = box;
        this.container.appendChild(box);
    };

    /** Dil değişince: sabit metinler + bütün olaylar yeniden çizilir. */
    Panel.prototype.relabel = function () {
        this.box.setAttribute('aria-label', T('aib.title'));
        this.titleEl.textContent = T('aib.title');
        this.providersEl.setAttribute('aria-label', T('aib.provider'));
        this.newBtn.textContent = T('aib.new');
        this.logEl.setAttribute('aria-label', T('aib.log'));
        this.inputEl.placeholder = T('aib.placeholder');
        this.inputEl.setAttribute('aria-label', T('aib.input'));
        this.ctxText.textContent = T('aib.context');
        this.stopBtn.textContent = T('aib.stop');
        this.sendBtn.textContent = T('aib.send');
        this.privacyEl.textContent = T('aib.privacy');
        var events = this.events;
        this.clearLog();
        this.applyEvents(events);
        this.setupKey = null;
        this.renderState();
    };

    Panel.prototype.clearLog = function () {
        clear(this.logEl);
        this.events = [];
        this.messages = Object.create(null);
        this.calls = Object.create(null);
        this.cards = Object.create(null);
        this.logEl.appendChild(el(this.doc, 'p', 'hrma-aib-empty', T('aib.empty')));
    };

    Panel.prototype.resetView = function () {
        this.logId = '';
        this.cursor = 0;
        this.state = null;
        this.offline = false;
        this.events = [];
        this.setupKey = null;
        this.alertEl.textContent = '';
        this.relabel();
    };

    // ---- ağ -----------------------------------------------------------
    Panel.prototype.request = function (method, path, body) {
        var headers = {};
        headers[TOKEN_HEADER] = this.token;
        if (body) headers['Content-Type'] = 'application/json';
        return root.fetch(API + path, {
            method: method, headers: headers, cache: 'no-store',
            credentials: 'same-origin', body: body ? JSON.stringify(body) : undefined
        }).then(function (r) {
            return r.json().then(function (doc) {
                if (!r.ok) throw { code: (doc && doc.error) || 'http_' + r.status };
                return doc;
            });
        });
    };

    Panel.prototype.post = function (path, extra) {
        var self = this;
        var body = { provider: this.provider };
        Object.keys(extra || {}).forEach(function (k) { body[k] = extra[k]; });
        this.alertEl.textContent = '';
        return this.request('POST', path, body).then(function (doc) {
            self.pollSoon();
            return doc;
        }, function (err) {
            var code = (err && err.code) || 'internal_error';
            self.alertEl.textContent = errorText(code, self.provider);
            return null;
        });
    };

    Panel.prototype.pollSoon = function () {
        if (!this.running) return;
        root.clearTimeout(this.timer);
        var self = this;
        this.timer = root.setTimeout(function () { self.poll(); }, 30);
    };

    Panel.prototype.poll = function () {
        var self = this, epoch = this.epoch;
        this.request('GET', '/events?provider=' + this.provider + '&after=' + this.cursor
            + '&log=' + this.logId).then(function (doc) {
            if (epoch !== self.epoch || !self.running) return;
            if (doc.log !== self.logId) {
                self.logId = doc.log;
                self.clearLog();
            }
            self.cursor = doc.next;
            self.offline = false;
            self.state = doc.state;
            if (doc.lost && doc.events.length) self.line('hrma-aib-note', T('aib.lost'));
            self.applyEvents(doc.events);
            self.renderState();
            self.schedule(doc.state.busy || doc.state.checking || doc.state.login.active
                || doc.state.process === 'starting' ? POLL_BUSY_MS : POLL_IDLE_MS);
        }, function (err) {
            if (epoch !== self.epoch || !self.running) return;
            self.offline = true;
            if (err && err.code === 'token_invalid') {
                self.alertEl.textContent = errorText('token_invalid', self.provider);
            }
            self.renderState();
            self.schedule(POLL_ERROR_MS);
        });
    };

    Panel.prototype.schedule = function (ms) {
        var self = this;
        root.clearTimeout(this.timer);
        this.timer = root.setTimeout(function () { self.poll(); }, ms);
    };

    // ---- kullanıcı eylemleri ------------------------------------------
    Panel.prototype.open = function () {
        if (this.running) return;
        this.running = true;
        this.box.hidden = false;
        this.poll();
        this.post('/check');
    };
    Panel.prototype.close = function () {
        this.running = false;
        root.clearTimeout(this.timer);
        this.box.hidden = true;
    };
    Panel.prototype.destroy = function () {
        this.close();
        if (this.offLang) this.offLang();
        if (this.box.parentNode) this.box.parentNode.removeChild(this.box);
    };

    Panel.prototype.select = function (provider) {
        if (provider === this.provider) return;
        this.provider = provider;
        this.epoch += 1;
        this.resetView();
        if (!this.running) return;
        this.poll();
        this.post('/check');
    };

    Panel.prototype.newChat = function () {
        var self = this;
        this.post('/new').then(function (doc) {
            if (doc) self.inputEl.focus();
        });
    };

    Panel.prototype.send = function () {
        var self = this, text = this.inputEl.value;
        if (!text.trim() || this.sendBtn.disabled) return;
        var body = { text: text };
        if (this.ctxBox.checked && !this.ctxLabel.hidden) {
            var context = this.getContext();
            if (context) body.context = context;
        }
        this.sendBtn.disabled = true;       // çift gönderim yok
        this.post('/message', body).then(function (doc) {
            if (doc) {
                self.inputEl.value = '';
                self.ctxBox.checked = false;
            } else {
                self.renderState();         // ileti kutuda kalır
            }
        });
    };

    // ---- durum ve kurulum bölgesi -------------------------------------
    Panel.prototype.stateKey = function () {
        var s = this.state;
        if (this.offline) return 'offline';
        if (!s) return 'unchecked';
        if (s.checking) return 'checking';
        if (s.login.active) return 'login';
        if (s.process === 'starting') return 'starting';
        if (s.approvals.length) return 'approval';
        if (s.busy) return 'busy';
        if (s.problem) return 'problem';
        if (s.auth === 'signed_out') return 'signedOut';
        return s.auth === 'signed_in' ? 'ready' : 'unchecked';
    };

    Panel.prototype.renderState = function () {
        var s = this.state, key = this.stateKey(), self = this;
        this.stateEl.textContent = T('aib.state.' + key);
        this.stateEl.setAttribute('data-state', key);
        Array.prototype.forEach.call(this.providersEl.children, function (b) {
            b.setAttribute('aria-pressed',
                String(b.getAttribute('data-provider') === self.provider));
        });
        var busy = !!(s && s.busy);
        this.stopBtn.hidden = !busy;
        this.sendBtn.hidden = busy;
        this.sendBtn.disabled = !(s && s.auth === 'signed_in' && !s.login.active
            && !this.offline);
        this.newBtn.disabled = !(this.events.length && !this.offline);
        this.ctxLabel.hidden = !this.contextAvailable();
        this.renderSetup(key);
    };

    Panel.prototype.contextAvailable = function () {
        return this.getContext !== defaultContext || !!assistantPanel();
    };

    Panel.prototype.renderSetup = function (key) {
        var s = this.state;
        // Yazılmakta olan kod silinmesin: bölge yalnız içerik değişince çizilir.
        var identity = s ? [this.provider, key, s.problem, s.auth, s.auth_kind, s.version,
                            s.login.active].join('|') : '';
        if (identity === this.setupKey) {
            if (this.cli && s) this.updateLogin(s.login);
            return;
        }
        this.setupKey = identity;
        clear(this.setupEl);
        this.cli = null;
        if (!s || this.offline) { this.setupEl.hidden = true; return; }
        var doc = this.doc, self = this, box = this.setupEl;
        var say = function (text) { box.appendChild(el(doc, 'p', null, text)); };
        var row = el(doc, 'div', 'hrma-aib-row');
        var recheck = function () { self.post('/check'); };
        if (s.login.active) {
            say(T('aib.login.waiting'));
            row.appendChild(button(doc, '', T('aib.login.cancel'),
                function () { self.post('/login/cancel'); }));
            box.appendChild(row);
            if (this.provider === 'claude') box.appendChild(this.loginHelp(s));
        } else if (s.problem && !s.checking) {
            say(errorText(s.problem, this.provider, { version: s.version }));
            if (['not_installed', 'version_too_old', 'batch_launcher_only', 'insecure_executable']
                    .indexOf(s.problem) >= 0) {
                row.appendChild(button(doc, 'hrma-aib-primary', T('aib.install'),
                    function () { self.post('/install-page'); }));
            }
            row.appendChild(button(doc, '', T('aib.recheck'), recheck));
            box.appendChild(row);
        } else if (s.auth === 'signed_out' && !s.checking) {
            say(T('aib.signin.' + this.provider));
            row.appendChild(button(doc, 'hrma-aib-primary', T('aib.connect.' + this.provider),
                function () { self.post('/login/start'); }));
            row.appendChild(button(doc, '', T('aib.recheck'), recheck));
            box.appendChild(row);
        } else if (s.auth_kind === 'api_key') {
            say(T('aib.apiKey'));
        }
        this.setupEl.hidden = !box.firstChild;
    };

    /** Claude CLI'ının KENDİ istemi: yalnız kullanıcı isterse açılır. */
    Panel.prototype.loginHelp = function (s) {
        var doc = this.doc, self = this;
        var details = el(doc, 'details', 'hrma-aib-login');
        details.appendChild(el(doc, 'summary', null, T('aib.login.help')));
        details.appendChild(el(doc, 'p', 'hrma-aib-note', T('aib.login.cli')));
        this.cli = { text: el(doc, 'pre', 'hrma-aib-code'),
                     open: button(doc, '', T('aib.login.open'),
                         function () { self.post('/login/open'); }) };
        details.appendChild(this.cli.text);
        details.appendChild(this.cli.open);
        this.updateLogin(s.login);
        var form = el(doc, 'form', 'hrma-aib-row');
        var input = el(doc, 'input', 'hrma-aib-input');
        input.type = 'text';
        input.autocomplete = 'off';
        input.spellcheck = false;
        input.setAttribute('aria-label', T('aib.login.code'));
        input.placeholder = T('aib.login.code');
        var submit = button(doc, '', T('aib.login.submit'));
        submit.type = 'submit';
        form.appendChild(input);
        form.appendChild(submit);
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            var code = input.value.trim();
            input.value = '';
            if (code) self.post('/login/input', { text: code });
        });
        details.appendChild(form);
        details.appendChild(el(doc, 'p', 'hrma-aib-note', T('aib.login.note')));
        return details;
    };

    /** Yerinde güncelleme: açılmış pencere kapanmaz, yazılan kod silinmez. */
    Panel.prototype.updateLogin = function (login) {
        this.cli.text.textContent = login.text;
        this.cli.text.hidden = !login.text;
        this.cli.open.hidden = !login.can_open;
    };

    // ---- olaylar ------------------------------------------------------
    Panel.prototype.applyEvents = function (events) {
        if (!events.length) return;
        var log = this.logEl, self = this;
        var stick = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
        var touched = Object.create(null);
        events.forEach(function (event) {
            self.events.push(event);
            var id = self.applyEvent(event);
            if (id) touched[id] = true;
        });
        Object.keys(touched).forEach(function (id) { self.drawMessage(self.messages[id]); });
        if (stick) log.scrollTop = log.scrollHeight;
    };

    Panel.prototype.line = function (cls, text) {
        var node = el(this.doc, 'p', 'hrma-aib-line ' + cls, text);
        this.logEl.appendChild(node);
        return node;
    };

    /** Döndürdüğü ileti kimliği yoklama sonunda BİR kez çizilir. */
    Panel.prototype.applyEvent = function (e) {
        var node;
        switch (e.type) {
        case 'user_message':
            node = el(this.doc, 'div', 'hrma-aib-msg hrma-aib-user');
            node.setAttribute('aria-label', T('aib.you'));
            node.appendChild(el(this.doc, 'p', 'hrma-aib-pretext', e.text));
            if (e.context_chars) {
                node.appendChild(el(this.doc, 'p', 'hrma-aib-note', T('aib.contextAdded',
                    { kb: Math.max(1, Math.round(e.context_chars / 1024)) })));
            }
            this.logEl.appendChild(node);
            return null;
        case 'text_delta':
        case 'message':
            var m = this.messages[e.msg];
            if (!m) {
                m = this.messages[e.msg] = { text: '', done: false,
                    node: el(this.doc, 'div', 'hrma-aib-msg hrma-aib-assistant') };
                this.logEl.appendChild(m.node);
            }
            if (e.type === 'message') { m.text = e.text; m.done = true; }
            else if (!m.done) m.text += e.text;
            return e.msg;
        case 'tool_started':
            this.calls[e.call] = this.line('hrma-aib-tool', toolRunText(e.tool));
            this.calls[e.call].setAttribute('data-tool', 'running');
            return null;
        case 'tool_finished':
            node = this.calls[e.call] || this.line('hrma-aib-tool', '');
            node.setAttribute('data-tool', e.ok ? 'done' : 'failed');
            node.textContent = e.ok ? toolDoneText(e)
                : T('aib.fail', { action: toolAction(e.tool) });
            if (!e.ok && e.detail) {
                node.appendChild(el(this.doc, 'span', 'hrma-aib-detail', e.detail));
            }
            return null;
        case 'approval_requested':
            this.approvalCard(e);
            return null;
        case 'approval_resolved':
            this.approvalDone(e);
            return null;
        case 'notice':
            this.line('hrma-aib-note', has('aib.notice.' + e.code)
                ? T('aib.notice.' + e.code, e.params) : e.code);
            return null;
        case 'error':
            node = this.line('hrma-aib-error', errorText(e.code, this.provider,
                { version: this.state && this.state.version }));
            if (e.detail) node.appendChild(el(this.doc, 'span', 'hrma-aib-detail', e.detail));
            return null;
        case 'turn_finished':
            if (e.outcome === 'interrupted') this.line('hrma-aib-note', T('aib.stopped'));
            return null;
        case 'login':
            if (e.state !== 'started') this.line('hrma-aib-note', T('aib.login.' + e.state));
            return null;
        default:
            return null;
        }
    };

    Panel.prototype.drawMessage = function (m) {
        var doc = this.doc, self = this;
        clear(m.node);
        markdown(doc, m.node, m.text, function (parent, language, body) {
            if (language !== PROPOSAL_FENCE || !m.done) return false;
            parent.appendChild(self.proposalBox(body));
            return true;
        });
    };

    Panel.prototype.proposalBox = function (body) {
        var doc = this.doc, self = this;
        var box = el(doc, 'div', 'hrma-aib-card');
        box.appendChild(el(doc, 'p', 'hrma-aib-h', T('aib.proposal')));
        box.appendChild(el(doc, 'pre', 'hrma-aib-code', body));
        var note = el(doc, 'p', 'hrma-aib-note');
        box.appendChild(button(doc, '', T('aib.proposal.check'), function () {
            // Şema denetimi, önce/sonra tablosu ve uygulama ai_assistant.js'te.
            var ok = self.onProposal('```' + PROPOSAL_FENCE + '\n' + body + '\n```');
            note.textContent = ok === false ? T('aib.proposal.none') : '';
        }));
        box.appendChild(note);
        return box;
    };

    Panel.prototype.approvalCard = function (e) {
        var doc = this.doc, self = this;
        var card = el(doc, 'div', 'hrma-aib-card hrma-aib-ask');
        card.setAttribute('role', 'group');
        var key = 'aib.ask.' + e.tool;
        var question = has(key) ? T(key, e.args) : e.tool;
        card.setAttribute('aria-label', question);
        card.appendChild(el(doc, 'p', null, question));
        if (e.overwrites) {
            card.appendChild(el(doc, 'p', 'hrma-aib-warn', T('aib.ask.overwrite')));
        }
        if (e.args && e.args.result_id) {
            var design = designText(e.design);
            card.appendChild(el(doc, 'p', design ? 'hrma-aib-note' : 'hrma-aib-warn',
                design || T('aib.ask.designUnknown')));
        }
        if (e.args && e.args.description) {
            card.appendChild(el(doc, 'p', 'hrma-aib-note', e.args.description));
        }
        var row = el(doc, 'div', 'hrma-aib-row');
        var decide = function (approve) {
            Array.prototype.forEach.call(row.children, function (b) { b.disabled = true; });
            self.post('/approval', { approval: e.approval, approve: approve }).then(function (d) {
                if (!d) Array.prototype.forEach.call(row.children, function (b) { b.disabled = false; });
            });
        };
        row.appendChild(button(doc, 'hrma-aib-primary', T('aib.approve'),
            function () { decide(true); }));
        row.appendChild(button(doc, '', T('aib.decline'), function () { decide(false); }));
        card.appendChild(row);
        this.cards[e.approval] = { card: card, row: row };
        this.logEl.appendChild(card);
    };

    Panel.prototype.approvalDone = function (e) {
        var c = this.cards[e.approval];
        if (!c) return;
        delete this.cards[e.approval];
        c.card.removeChild(c.row);
        c.card.setAttribute('data-decision', e.decision);
        c.card.appendChild(el(this.doc, 'p', 'hrma-aib-note', T('aib.asked.' + e.decision)));
    };

    // ------------------------------------------------------------------
    var HRMAAiBridge = {
        mount: function (container, options) { return new Panel(container, options); },
        // Bekçilerin okuduğu saf parçalar
        STR: DICT, markdown: markdown, toolDoneText: toolDoneText, errorText: errorText
    };
    root.HRMAAiBridge = HRMAAiBridge;
    if (typeof module !== 'undefined' && module.exports) module.exports = HRMAAiBridge;
})(typeof window !== 'undefined' ? window : globalThis);
