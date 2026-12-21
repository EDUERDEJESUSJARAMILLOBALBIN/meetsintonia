// Translations of the panel. English is the source language: the page and the scripts hold the English text and
// `locales/<language>.json` maps it to its translation. A text without a translation stays in English.
const i18n = (() => {
  const LANGUAGES = ['en', 'es'];
  const STORED = 'meetintune-language';
  const ATTRIBUTES = ['aria-label', 'title', 'placeholder', 'alt'];
  const sources = new WeakMap();
  let language = 'en';
  let catalog = {};

  function preferred() {
    let saved = null;
    try { saved = localStorage.getItem(STORED); } catch { /* Storage can be blocked; the browser language decides. */ }
    if (LANGUAGES.includes(saved)) return saved;
    return (navigator.language || '').toLowerCase().startsWith('es') ? 'es' : 'en';
  }

  function t(message, values) {
    const text = catalog[message] || message;
    return values ? text.replace(/\{(\w+)\}/g, (whole, name) => (name in values ? values[name] : whole)) : text;
  }

  // `data-i18n` translates the text of an element that holds only text; `data-i18n-attr` lists its attributes to translate.
  function translate(root) {
    for (const element of root.querySelectorAll('[data-i18n], [data-i18n-attr]')) {
      let source = sources.get(element);
      if (!source) {
        source = { text: element.textContent.trim(), attributes: {} };
        for (const name of (element.dataset.i18nAttr || '').split(' ').filter(Boolean)) {
          source.attributes[name] = element.getAttribute(name);
        }
        sources.set(element, source);
      }
      if ('i18n' in element.dataset) element.textContent = t(source.text);
      for (const [name, value] of Object.entries(source.attributes)) element.setAttribute(name, t(value));
    }
    for (const template of root.querySelectorAll('template')) translate(template.content);
  }

  async function start() {
    language = preferred();
    try {
      if (language !== 'en') {
        const response = await fetch(`locales/${language}.json`, { cache: 'no-store' });
        if (!response.ok) throw new Error(response.statusText);
        catalog = await response.json();
      }
    } catch {
      language = 'en';
      catalog = {};
    }
    document.documentElement.lang = language;
    if (document.title) document.title = t(document.title);
    translate(document);
    document.documentElement.classList.remove('translating');
  }

  // The whole panel is drawn with the language in use, so changing it reloads the page.
  function change(next) {
    if (!LANGUAGES.includes(next) || next === language) return;
    try { localStorage.setItem(STORED, next); } catch { return; }
    location.reload();
  }

  return { ATTRIBUTES, LANGUAGES, t, start, change, get language() { return language; } };
})();
const t = i18n.t;
