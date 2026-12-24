/* Yapay zekâ panelinin (static/ui/js/ai/ai.js) kendi metinleri. Sohbetin
   metinleri static/js/ai_bridge_panel.js, kopyala-yapıştır yolunun metinleri
   static/js/ai_assistant.js sözlüğündedir; burada tekrar yazılmaz. Kalıp:
   static/js/i18n.js başlığındaki ÇOK-PARÇALI SÖZLÜK SÖZLEŞMESİ. */
(function (global) {
    'use strict';
    var DICT = {
        en: {
            'ui.ai.dugme': 'AI', 'ui.ai.baslik': 'AI assistant', 'ui.ai.kapat': 'Close the AI panel',
            'ui.ai.hazir': 'Quick questions', 'ui.ai.ozet': 'Summarize this engine', 'ui.ai.uyari': 'Explain the warnings', 'ui.ai.oneri': 'What should I change?',
            'ui.ai.ozetIstem': 'Summarize this engine in a few sentences: what it delivers, what limits it, and which result I should not trust yet. Use the numbers in the attached context.',
            'ui.ai.uyariIstem': 'Explain the warnings and withheld verdicts in the attached context in plain words: what each one means for this engine and which one to handle first.',
            'ui.ai.oneriIstem': 'Which inputs would you change first to improve this engine, and what would each change do? Propose the changes in the format the context defines.',
            'ui.ai.onceHesapla': 'Calculate the engine first.', 'ui.ai.bayat': 'Inputs changed after the last calculation; the assistant is told so.',
            'ui.ai.oneriBas': 'Proposed changes', 'ui.ai.oneriKapat': 'Close the proposal',
            'ui.ai.kopya': 'Use another assistant by copy and paste', 'ui.ai.kopyaNot': 'No account or installed tool is needed: HRMA prepares the text, you paste it into the assistant you use and bring its proposal back.',
            'ui.ai.giris.codex': 'Codex is installed but not signed in. Sign-in opens OpenAI\'s own page in your browser; nothing is typed here.',
            'ui.ai.giris.claude': 'Claude Code is installed but not signed in. Open a terminal, run the command below and sign in there. Then come back and check again.',
            'ui.ai.kur.codex': 'Codex is not installed on this computer. Install it from OpenAI\'s page, sign in once, then check again.',
            'ui.ai.kur.claude': 'Claude Code is not installed on this computer. Install it from Anthropic\'s page, sign in once in a terminal, then check again.',
            'ui.ai.girisSuruyor': 'Sign-in was started outside this panel. Finish it there, then check again.',
            'ui.ai.acilamadi': 'The AI panel could not start: {neden}', 'ui.ai.uygulandi': 'Form changed. Calculate to see the effect.'
        },
        tr: {
            'ui.ai.dugme': 'Yapay zekâ', 'ui.ai.baslik': 'Yapay zekâ asistanı', 'ui.ai.kapat': 'Yapay zekâ panelini kapat',
            'ui.ai.hazir': 'Hazır sorular', 'ui.ai.ozet': 'Bu motoru özetle', 'ui.ai.uyari': 'Uyarıları açıkla', 'ui.ai.oneri': 'Neyi değiştireyim?',
            'ui.ai.ozetIstem': 'Bu motoru birkaç cümleyle özetle: ne veriyor, onu ne sınırlıyor, hangi sonuca henüz güvenmemeliyim? Ekteki bağlamın sayılarını kullanın.',
            'ui.ai.uyariIstem': 'Ekteki bağlamda yer alan uyarıları ve geri çekilen hükümleri sade bir dille açıkla: her biri bu motor için ne demek, önce hangisi ele alınmalı?',
            'ui.ai.oneriIstem': 'Bu motoru iyileştirmek için önce hangi girdileri değiştirirdin, her değişiklik neyi etkiler? Değişiklikleri bağlamın tanımladığı biçimde öner.',
            'ui.ai.onceHesapla': 'Önce motoru hesaplayın.', 'ui.ai.bayat': 'Girdiler son hesaptan sonra değişti; asistana bu söylenir.',
            'ui.ai.oneriBas': 'Önerilen değişiklikler', 'ui.ai.oneriKapat': 'Öneriyi kapat',
            'ui.ai.kopya': 'Başka bir asistanla, kopyala yapıştır', 'ui.ai.kopyaNot': 'Hesap ya da kurulu araç gerekmez: HRMA metni hazırlar, siz kullandığınız asistana yapıştırır, önerisini geri getirirsiniz.',
            'ui.ai.giris.codex': 'Codex kurulu ama giriş yapılmamış. Giriş, tarayıcınızda OpenAI\'nin kendi sayfasında açılır; buraya bir şey yazılmaz.',
            'ui.ai.giris.claude': 'Claude Code kurulu ama giriş yapılmamış. Terminali açın, aşağıdaki komutu çalıştırın ve orada giriş yapın. Sonra dönüp yeniden denetleyin.',
            'ui.ai.kur.codex': 'Codex bu bilgisayarda kurulu değil. OpenAI\'nin sayfasından kurun, bir kez giriş yapın, sonra yeniden denetleyin.',
            'ui.ai.kur.claude': 'Claude Code bu bilgisayarda kurulu değil. Anthropic\'in sayfasından kurun, terminalde bir kez giriş yapın, sonra yeniden denetleyin.',
            'ui.ai.girisSuruyor': 'Giriş bu panelin dışında başlatıldı. Orada tamamlayın, sonra yeniden denetleyin.',
            'ui.ai.acilamadi': 'Yapay zekâ paneli açılamadı: {neden}', 'ui.ai.uygulandi': 'Form değişti. Etkisini görmek için hesaplayın.'
        }
    };
    if (global.I18N && typeof global.I18N.register === 'function') global.I18N.register(DICT, 'i18n_ui_ai.js');
    else (global.__I18N_PENDING = global.__I18N_PENDING || []).push(DICT);
    if (typeof module !== 'undefined' && module.exports) module.exports = DICT;
})(typeof window !== 'undefined' ? window : globalThis);
