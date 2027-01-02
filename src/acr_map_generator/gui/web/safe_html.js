"use strict";
// What Leaflet shows as HTML, kept to the marks the app uses itself. A name (a stage's, a side road's, one of OSM or of a
// project from someone else) goes into the map's tooltips, popups and signs as text, whatever is written in it: the page
// can ask the app to read and write files, so nothing but the app's own scripts may run in it.

const SAFE_TEXT = new Set(["b", "br", "i", "span", "sup", "sub"]);
// s, u: a rally item's nose and its arrow; text: a board's number (rally.js rally.icon)
const SAFE_ICON = new Set([...SAFE_TEXT, "s", "u", "div", "svg", "g", "path", "line", "polyline", "polygon", "rect", "circle", "ellipse", "text"]);
const UNSAFE_ATTRIBUTE = /^on|href$|^src|^action$|^formaction$/i;

// html (a string) as nodes in `into`, emptied first: the allowed tags, every other one as the text it is. icon: a sign's
// (divIcon), with shapes and styles; else a tooltip's or a popup's, whose tags keep their class only
function putSafeHtml(into, html, icon = false) {
  const held = document.createElement("template"); // nothing in it loads or runs
  held.innerHTML = html;
  const allowed = icon ? SAFE_ICON : SAFE_TEXT;
  const clean = (parent) => {
    for (const node of [...parent.childNodes]) {
      if (node.nodeType === Node.TEXT_NODE) continue;
      if (node.nodeType !== Node.ELEMENT_NODE) {
        node.remove();
        continue;
      }
      if (!allowed.has(node.localName)) {
        node.replaceWith(document.createTextNode(node.outerHTML));
        continue;
      }
      for (const { name, value } of [...node.attributes]) {
        const keep = icon ? !UNSAFE_ATTRIBUTE.test(name) && !/url\s*\(|\\/i.test(value) : name === "class";
        if (!keep) node.removeAttribute(name);
      }
      clean(node);
    }
  };
  clean(held.content);
  into.replaceChildren(held.content);
}

L.DivOverlay.include({
  _updateContent() {
    if (!this._content) return;
    const content = typeof this._content === "function" ? this._content(this._source || this) : this._content;
    if (typeof content === "string") putSafeHtml(this._contentNode, content);
    else this._contentNode.replaceChildren(content);
    this.fire("contentupdate");
  },
});

const plainDivIcon = L.DivIcon.prototype.createIcon;
L.DivIcon.include({
  createIcon(old) {
    const html = this.options.html;
    if (typeof html !== "string") return plainDivIcon.call(this, old);
    this.options.html = false;
    try {
      const div = plainDivIcon.call(this, old);
      putSafeHtml(div, html, true);
      return div;
    } finally {
      this.options.html = html;
    }
  },
});
