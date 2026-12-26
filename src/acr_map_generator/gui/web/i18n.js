// The app's text in the user's language (#234): i18next (vendor/i18next), a folder per language, locales/<lang>/, with
// a file for each part of the app (LOCALE_PARTS), read into one set of keys (i18next's JSON v4: flat keys, {{name}} for what is put in, _one / _few / _many / _other for plurals), English the
// reference and the fallback. The page marks its text: data-i18n (the text), data-i18n-html (text with <b> or <code>),
// data-i18n-title, data-i18n-placeholder; the English stays in the page too, so it reads before the language is in.
// Scripts use t("key", {count, ...}), and what they made redraw with onLanguage(fn) when the language changes (Settings:
// at once). Not translated: the co-driver's calls, the stage file's keys, the logs.

// the languages the app has, by code: each its own name (shown in Settings as it is written in that language)
const LANGUAGES = { en: "English", es: "Español", fr: "Français", ko: "한국어" };
// the parts of the app, a file each in every language's folder: a key is in one of them only (its part's prefix), so
// the parts are translated, and changed, one at a time
const LOCALE_PARTS = ["app", "map", "route", "terrain", "props", "pacenotes", "cameras", "menu", "build", "install", "play"];

// the text of a key in the language chosen ({{name}} filled from opts); before i18next is ready, the key itself
function t(key, opts) {
  return window.i18next && i18next.isInitialized ? i18next.t(key, opts) : key;
}

// the page's marked text in the language chosen, under root (the whole page, or a part made later)
function translatePage(root = document) {
  for (const e of root.querySelectorAll("[data-i18n]")) e.textContent = t(e.dataset.i18n);
  for (const e of root.querySelectorAll("[data-i18n-html]")) e.innerHTML = t(e.dataset.i18nHtml);
  for (const e of root.querySelectorAll("[data-i18n-title]")) e.title = t(e.dataset.i18nTitle);
  for (const e of root.querySelectorAll("[data-i18n-placeholder]")) e.placeholder = t(e.dataset.i18nPlaceholder);
}

// what the scripts made with t(), drawn again when the language changes: fn() each, after the page's marked text
const languageHooks = [];
function onLanguage(fn) {
  languageHooks.push(fn);
}

// a file of the app, asked for again when the connection fails: an app just closed can still hold the port as it goes
// (gui/app.py wait_for_port), and without its text the page would show the keys
async function fetchText(url) {
  for (let left = 5; ; left--) {
    try {
      return await fetch(url);
    } catch (e) {
      if (!left) throw e;
      await new Promise((done) => setTimeout(done, 300));
    }
  }
}

// a language's keys: its parts' files read into one; a part not there yet (a language translated in part) is left out,
// its keys then read in English. English must have them all.
async function loadLanguage(code) {
  const parts = await Promise.all(
    LOCALE_PARTS.map(async (part) => {
      const r = await fetchText(`locales/${code}/${part}.json`);
      if (r.ok) return r.json();
      if (code === "en") throw new Error(`locales/en/${part}.json: ${r.status}`);
      return {};
    }),
  );
  return Object.assign({}, ...parts);
}

// a language's strings into i18next, once; false when its file fails to load (it then reads in English)
async function haveLanguage(code) {
  if (i18next.hasResourceBundle(code, "translation")) return true;
  try {
    i18next.addResourceBundle(code, "translation", await loadLanguage(code));
    return true;
  } catch {
    return false;
  }
}

// i18next with the language chosen (Settings; English when it is not one the app has), then the page in it.
// Resolves when the text is in; a language file that fails to load leaves the page in English.
async function initI18n(lang) {
  await i18next.init({
    lng: "en",
    fallbackLng: "en",
    keySeparator: false, // flat keys: "settings.workFolder" and "settings.workFolder.help" side by side
    nsSeparator: false, // a ":" in a key is not a namespace
    resources: { en: { translation: await loadLanguage("en") } },
    interpolation: { escapeValue: false }, // put in with textContent, or html the app's own files hold
    returnEmptyString: false, // a key not translated yet ("") reads in English
  });
  await setLanguage(lang);
}

// the page in another language, at once: its marked text, then what the scripts made (onLanguage); the code used
async function setLanguage(lang) {
  const code = LANGUAGES[lang] && (await haveLanguage(lang)) ? lang : "en";
  await i18next.changeLanguage(code);
  document.documentElement.lang = code;
  translatePage();
  for (const fn of languageHooks) {
    try {
      fn(code);
    } catch (e) {
      reportError(`redrawing in ${code}: ${e.message}`);
    }
  }
  return code;
}
