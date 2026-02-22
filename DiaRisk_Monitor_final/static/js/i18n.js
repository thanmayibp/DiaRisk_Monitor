/**
 * DiaRisk Monitor — Unified Language Handler v4
 *
 * Handles TWO translation attributes for full coverage:
 *   [data-i18n]   — used in base.html, risk_results, challenges, etc.
 *   [data-t-key]  — used in risk_step2, control_step1, control_step2
 *
 * Both attributes use the same lang.json dictionary.
 * Language persists via localStorage across ALL pages and refreshes.
 *
 * Priority order (highest → lowest):
 *   1. Server session lang — injected by base.html before this file loads
 *      and written to localStorage, so initLang() always finds it
 *   2. localStorage['diarisk_lang']
 *   3. Default: 'en'
 */

const VALID_LANGS = ['en', 'hi', 'kn'];
let _dict = null;
let _activeLang = 'en';

// ── Load dictionary ───────────────────────────────────────────────────────────
async function _loadDict() {
  if (_dict) return _dict;
  try {
    const r = await fetch('/static/js/lang.json');
    _dict = await r.json();
  } catch (e) {
    _dict = {};
    console.warn('DiaRisk i18n: failed to load lang.json');
  }
  return _dict;
}

// ── Translate a single key ────────────────────────────────────────────────────
function t(key) {
  if (!_dict || !key) return key;
  const entry = _dict[key];
  if (!entry) return null; // null = no translation, keep original text
  return entry[_activeLang] || entry['en'] || key;
}

// ── Apply translations to the whole DOM ──────────────────────────────────────
function applyTranslations() {
  // Handle [data-i18n] — replaces textContent
  document.querySelectorAll('[data-i18n]').forEach(el => {
    const key = el.getAttribute('data-i18n');
    const val = t(key);
    if (val === null) return; // no translation entry, leave original
    if (el.tagName === 'INPUT' && el.hasAttribute('placeholder')) {
      el.placeholder = val;
    } else {
      el.textContent = val;
    }
  });

  // Handle [data-i18n-html] — replaces innerHTML
  document.querySelectorAll('[data-i18n-html]').forEach(el => {
    const val = t(el.getAttribute('data-i18n-html'));
    if (val !== null) el.innerHTML = val;
  });

  // Handle [data-i18n-placeholder] — updates placeholder on inputs
  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
    const val = t(el.getAttribute('data-i18n-placeholder'));
    if (val !== null) el.placeholder = val;
  });

  // Handle [data-t-key] — same logic, separate attribute
  // This covers risk_step2.html, control_step1.html, control_step2.html
  document.querySelectorAll('[data-t-key]').forEach(el => {
    const key = el.getAttribute('data-t-key');
    const val = t(key);
    if (val === null) return; // no translation, keep current text
    if (el.tagName === 'INPUT' && el.hasAttribute('placeholder')) {
      el.placeholder = val;
    } else {
      el.textContent = val;
    }
  });

  // Handle [data-i18n-opt] — translates <option> text inside <select>
  document.querySelectorAll('option[data-i18n-opt]').forEach(el => {
    const val = t(el.getAttribute('data-i18n-opt'));
    if (val !== null) el.textContent = val;
  });

  // Sync active state on language switcher buttons
  document.querySelectorAll('.lang-btn').forEach(btn => {
    btn.classList.toggle('active', btn.getAttribute('data-lang') === _activeLang);
  });

  // Set html[lang] and html[data-lang] attributes
  document.documentElement.setAttribute('lang', _activeLang);
  document.documentElement.setAttribute('data-lang', _activeLang);
}

// ── Public: switch language ───────────────────────────────────────────────────
async function setLang(lang) {
  if (!VALID_LANGS.includes(lang)) lang = 'en';
  _activeLang = lang;
  localStorage.setItem('diarisk_lang', lang);
  await _loadDict();
  applyTranslations();

  // For logged-in users: await the server sync before any navigation can happen.
  // This closes the race condition window (fast navigation before POST resolved).
  // For guests: server sync is handled by the base.html bootstrap on next page
  // load, so no await needed — localStorage is already updated above.
  const isLoggedIn = document.body.dataset.loggedIn === 'true';
  if (isLoggedIn) {
    await fetch('/set-lang', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lang })
    }).catch(() => {});
  }
}

// ── Init on DOM ready ─────────────────────────────────────────────────────────
async function initLang() {
  // base.html inline script already wrote server-session lang to localStorage
  // so we always read the right value here
  const stored = localStorage.getItem('diarisk_lang');
  _activeLang = VALID_LANGS.includes(stored) ? stored : 'en';
  await _loadDict();
  applyTranslations();
}

document.addEventListener('DOMContentLoaded', initLang);

// Expose globally so inline onclick="setLang('hi')" works
window.setLang = setLang;
window.t = t;
window.applyTranslations = applyTranslations;
