"""The app's text in more than English (#234): gui/web/locales/<lang>/<part>.json (i18next's JSON v4, flat keys), the page's
marked text (data-i18n, data-i18n-html, data-i18n-title, data-i18n-placeholder) and the language setting."""

import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "acr_map_generator" / "gui" / "web"
LOCALES = WEB / "locales"

# each language's plural forms (CLDR), as i18next names its keys (key_one, key_other, ...): a language added needs its
# row here, so its plurals are checked
PLURALS = {"en": {"one", "other"}, "es": {"one", "other"}, "fr": {"one", "other"}, "ko": {"other"}}
SUFFIX = re.compile(r"_(zero|one|two|few|many|other)$")
PLACEHOLDER = re.compile(r"{{\s*(\w+)\s*}}")
TERMS = (
    "terms"  # locales/<lang>/terms.json: the words for the app's things (stage, line, call, ...), not read by the app
)


def _parts() -> list[str]:
    """i18n.js's LOCALE_PARTS: the files of each language's folder."""
    js = (WEB / "i18n.js").read_text(encoding="utf-8")
    return re.findall(r'"(\w+)"', re.search(r"const LOCALE_PARTS = \[([^\]]*)\]", js)[1])


def _part(code: str, part: str) -> dict[str, str]:
    f = LOCALES / code / f"{part}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def _load(code: str) -> dict[str, str]:
    """A language's keys, its parts read into one (as i18n.js loadLanguage)."""
    out: dict[str, str] = {}
    for part in _parts():
        out.update(_part(code, part))
    return out


def _codes() -> list[str]:
    return sorted(p.parent.name for p in LOCALES.glob("*/app.json"))


def test_each_language_folder_holds_the_parts_and_a_key_is_in_one_part_only():
    parts = _parts()
    assert parts[0] == "app" and len(set(parts)) == len(parts)
    files = set(parts) | {TERMS}  # terms.json: for translators, not read by the app
    assert {p.stem for p in (LOCALES / "en").glob("*.json")} == files  # English has every part
    for code in _codes():
        assert {p.stem for p in (LOCALES / code).glob("*.json")} <= files, f"{code}: a file not in LOCALE_PARTS"
    assert not list(LOCALES.glob("*.json")), "a language is a folder now: locales/<lang>/<part>.json"
    seen: dict[str, str] = {}
    for part in parts:
        for key in _part("en", part):
            assert key not in seen, f"{key} is in both {seen.get(key)}.json and {part}.json"
            seen[key] = part
            # a part's keys begin with its name (app.json: the top bar, Settings, About, the update, common words)
            assert part == "app" or key.startswith(f"{part}."), f"{part}.json: {key} should begin with {part}."


def _base(key: str) -> str:
    return SUFFIX.sub("", key)


def test_every_language_file_is_flat_text_and_has_its_plural_forms():
    assert "en" in _codes()
    for code in _codes():
        strings = _load(code)
        assert all(isinstance(v, str) for v in strings.values()), code  # flat: no nested objects
        assert code in PLURALS, f"{code}: add its plural forms to PLURALS"


def test_the_english_has_every_plural_form():
    en = _load("en")
    for base in {_base(k) for k in en if SUFFIX.search(k)}:
        for form in PLURALS["en"]:
            assert f"{base}_{form}" in en, f"en: {base}_{form} is missing"


def test_a_translation_has_only_the_english_keys_and_their_placeholders():
    en = _load("en")
    en_bases = {_base(k) for k in en}
    plural_bases = {_base(k) for k in en if SUFFIX.search(k)}
    for code in _codes():
        if code == "en":
            continue
        for key, text in _load(code).items():
            base = _base(key)
            assert base in en_bases, f"{code}: {key} is not in the English"
            if base in plural_bases:
                assert SUFFIX.search(key)[1] in PLURALS[code], f"{code}: {key} is not one of its plural forms"
                english = en.get(f"{base}_other", "")
            else:
                english = en[key]
            assert set(PLACEHOLDER.findall(text)) <= set(PLACEHOLDER.findall(english)) | {"count"}, (code, key)
            assert set(PLACEHOLDER.findall(english)) - {"count"} <= set(PLACEHOLDER.findall(text)), (code, key)
        # a plural key translated has every form of the language
        have = set(_load(code))
        for base in plural_bases:
            forms = {f"{base}_{f}" for f in PLURALS[code]}
            assert not (forms & have) or forms <= have, f"{code}: {base} lacks some of {sorted(forms)}"


def test_html_in_the_text_is_only_bold_and_code():
    """The text the page puts in as html (data-i18n-html), in every language: <b> and <code> only."""
    p = _Marked()
    p.feed((WEB / "index.html").read_text(encoding="utf-8"))
    as_html = {key for attr, key, _ in p.found if attr == "data-i18n-html"}
    assert as_html
    for code in _codes():
        for key, text in _load(code).items():
            if key in as_html:
                assert not re.search(r"<(?!/?(b|code)>)", text), f"{code}: {key} has other markup"


class _Marked(HTMLParser):
    """The page's marked text: [(attribute, key, English)], the English as the page holds it."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.found: list[tuple[str, str, str]] = []
        self._open: list[list] = []  # [tag, kind, key, depth, raw]
        self._depth = 0

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for attr, field in (("data-i18n-title", "title"), ("data-i18n-placeholder", "placeholder")):
            if attr in a:
                self.found.append((attr, a[attr], a.get(field) or ""))
        for job in self._open:
            job[4] += self.get_starttag_text()
        if tag in self.VOID:  # no end tag comes: not a level deeper
            for attr in ("data-i18n", "data-i18n-html"):
                assert attr not in a, f"<{tag}> with {attr}: it has no text"
            return
        self._depth += 1
        for attr in ("data-i18n", "data-i18n-html"):
            if attr in a:
                self._open.append([tag, attr, a[attr], self._depth, ""])

    def handle_endtag(self, tag):
        for job in list(self._open):
            if job[3] == self._depth and job[0] == tag:
                self._open.remove(job)
                text = job[4] if job[1] == "data-i18n-html" else html.unescape(job[4])
                self.found.append((job[1], job[2], text))
            else:
                job[4] += f"</{tag}>"
        self._depth -= 1

    def handle_data(self, data):
        for job in self._open:
            job[4] += data

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")


def test_the_english_in_the_page_is_the_one_in_en_json():
    """The page keeps its English, so it reads before the language is in: it must be en.json's, and a key it marks
    must be there."""
    p = _Marked()
    p.feed((WEB / "index.html").read_text(encoding="utf-8"))
    en = _load("en")
    assert len(p.found) > 50
    assert not p._open, f"marked elements never closed (an end tag left out?): {[j[2] for j in p._open]}"
    for attr, key, english in p.found:
        assert key in en, f"{attr}={key} is not in en.json"
        if attr == "data-i18n":
            assert "<" not in english, f"{key}: data-i18n on an element with markup in it: data-i18n-html"
        assert english == en[key], f"{key}: the page says {english!r}, en.json {en[key]!r}"


def test_no_script_writes_over_marked_text():
    """The language changes at once (translatePage): an element whose text a script sets must not be marked, or the
    marked English would come back over it."""
    page = (WEB / "index.html").read_text(encoding="utf-8")
    marked = set(re.findall(r'<\w+ [^>]*?id="([^"]+)"[^>]*? data-i18n(?:-html)?="', page))
    titled = set(re.findall(r'<\w+ [^>]*?id="([^"]+)"[^>]*? data-i18n-title="', page))
    assert marked
    for js in WEB.glob("*.js"):
        text = js.read_text(encoding="utf-8")
        for i in marked:
            assert not re.search(rf'\$\("{re.escape(i)}"\)\.(textContent|innerHTML|innerText)\s*=', text), (
                f"{js.name} sets #{i}"
            )
            assert not re.search(rf'\$\("{re.escape(i)}"\)\.(replaceChildren|append)\(', text), f"{js.name} fills #{i}"
        for i in titled:
            assert not re.search(rf'\$\("{re.escape(i)}"\)\.title\s*=', text), f"{js.name} sets #{i}'s title"


def test_the_language_setting(monkeypatch):
    from acr_map_generator.gui import api as api_mod

    a = api_mod.Api()
    assert a.info()["language"] == "en"  # none chosen
    assert set(api_mod.languages()) >= {"en", "ko"}
    assert a.set_language("ko")["language"] == "ko"
    assert a.info()["language"] == "ko"
    assert "error" in a.set_language("xx")  # not one the app has
    assert a.settings()["language"] == "ko"


@pytest.mark.parametrize("code", ["en", "es", "fr", "ko"])
def test_i18n_js_knows_each_language_file(code):
    """Settings lists the languages from i18n.js's LANGUAGES: each file there, each there a file."""
    js = (WEB / "i18n.js").read_text(encoding="utf-8")
    listed = set(re.findall(r"(\w+): \"[^\"]+\"", re.search(r"const LANGUAGES = {([^}]*)}", js)[1]))
    assert listed == set(_codes())
    assert code in listed


def test_the_work_folder_problems_are_the_english_install_js_translates(monkeypatch, tmp_path):
    """install.js reqDetail() knows folders.work_problem's text by its words: the English kept the same as the app's."""
    from acr_map_generator.install import folders

    en = _part("en", "install")
    assert folders.work_problem(None, None) == en["install.req.work.notChosen"]
    monkeypatch.setattr(folders, "same_drive", lambda a, b: False)  # CI's Linux has no drives
    work, game = tmp_path / "work", tmp_path / "game"  # absolute on every OS, outside the app's folder
    other = en["install.req.work.otherDrive"].replace("{{path}}", str(work)).replace("{{game}}", str(game))
    assert folders.work_problem(work, game) == other
    inside = folders.paths.INSTALL_DIR / "work"
    assert folders.work_problem(inside, None) == en["install.req.work.inApp"].replace("{{path}}", str(inside))


def test_the_terms_are_the_englishs():
    """locales/<lang>/terms.json: each language's word for each of the app's things, the English saying what it is
    ("terms.<thing>", and "terms.<thing>.note")."""
    en = _part("en", TERMS)
    assert en and all(k.startswith("terms.") for k in en)
    assert all(f"{k}.note" in en for k in en if not k.endswith(".note")), "the English says what each term means"
    for code in _codes():
        got = _part(code, TERMS)
        assert set(got) <= set(en), f"{code}: terms not in the English: {sorted(set(got) - set(en))}"
        assert all(isinstance(v, str) for v in got.values()), code


def test_the_theme_setting():
    from acr_map_generator.gui import api as api_mod

    a = api_mod.Api()
    assert a.info()["theme"] == "system"  # none chosen
    assert a.set_theme("light")["theme"] == "light"
    assert a.info()["theme"] == "light"
    assert "error" in a.set_theme("pink")
    assert a.settings()["theme"] == "light"


def test_the_welcome_card_once_a_version(monkeypatch):
    """The welcome card: on the first start of a version, again until it is closed, not again for that version, again
    after an update; never in a source tree that is not installed (no version)."""
    from acr_map_generator.core import paths
    from acr_map_generator.gui import api as api_mod

    a = api_mod.Api()
    monkeypatch.setattr(paths, "app_version", lambda: "0.11.0")
    assert a.welcome() == {"version": "0.11.0"}
    assert a.welcome() is not None  # shown until it is closed
    a.welcome_seen()
    assert a.welcome() is None
    monkeypatch.setattr(paths, "app_version", lambda: "0.12.0")
    assert a.welcome() == {"version": "0.12.0"}
    monkeypatch.setattr(paths, "app_version", lambda: "")
    assert a.welcome() is None
