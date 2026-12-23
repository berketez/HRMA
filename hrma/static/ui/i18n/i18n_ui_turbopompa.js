/* Turbopompa ve besleme hattı tasarımı ekranının sözlüğü. Kalıp: i18n_ui.js. */
(function (global) {
    'use strict';
    var DICT = {
        en: {
        },
        tr: {
        }
    };
    if (global.I18N && global.I18N.register) {
        global.I18N.register(DICT, 'i18n_ui_turbopompa.js');
    } else {
        (global.__I18N_PENDING = global.__I18N_PENDING || []).push(DICT);
    }
})(typeof window !== 'undefined' ? window : this);
