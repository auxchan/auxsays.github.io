#!/usr/bin/env python3
"""My Patch Stack: the pre-rendered payload, the record it picks, and the page skeleton.

WHAT THIS COVERS. The dashboard is a static page plus a client renderer. This suite renders the
SHIPPED page with Liquid and checks the half that Jekyll owns:

  [P] the payload is valid JSON, bounded, and carries exactly the fields the cards show -- not a
      dump of 1,200 records.
  [R] the record chosen for each product is the newest dated non-archived one, computed
      independently here from the corpus, and its verdict matches the shared derivation in
      `_includes/patch-table-row.html` (including the official-only-at-zero-reports override).
  [S] the skeleton: empty state with a route out of it, both sections, the cautious default
      wording, heading hierarchy, and the `[hidden]` display guards that a previous sprint learned
      to need.
  [E] the entry points from the Patch Feed and the homepage.
  [UP] the upgrade path: every release in the window carries the verdict the SHARED derivation
      gives it (judged against an oracle written independently here from the corpus), the
      parallel-servicing-line rule separates Windows from PowerPoint without looking at
      build-awareness, and the payload still carries no release-note prose.
  [AD] the product chooser outlives the first pick: the shipped script runs over the rendered page
      under node, and a reader with products watched can still add and drop any tracked product,
      with keyboard focus kept on the tag they used, that tag kept where it was on screen, the list
      brought into view when it moves panels, and the change announced. Both lists come from one
      helper and are drawn once.

The client rendering (cards appear, unwatch removes one immediately) is proven on the deployed
site during delivery; the watchlist storage contract it reuses is proven by
`auxsays/assets/js/patch-watchlist.test.mjs`.

Deterministic and offline. Reads the repo; writes only inside a temp dir.

Run: PYTHONDONTWRITEBYTECODE=1 python auxsays/scripts/tests/test_patch_stack_dashboard.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
AUX = _REPO / "auxsays"
PAGE = AUX / "updates" / "my-stack.md"
FEED = AUX / "_layouts" / "aux-updates.html"
HOME = AUX / "_layouts" / "aux-home.html"
JS = AUX / "assets" / "js" / "auxsays.js"
CSS = AUX / "assets" / "css" / "auxsays-custom.css"
GENERATED = AUX / "updates" / "generated"
PRODUCTS = AUX / "_data" / "patch_products.yml"

_PASS = 0
_FAIL = 0
_ERRORS: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if condition:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}" + (f"  --  {detail}" if detail else ""))
        _ERRORS.append(label)


# ---------------------------------------------------------------- rendering the shipped page

_RENDER_RB = """
require 'liquid'
require 'json'

module Shims
  def relative_url(i) = "/" + i.to_s.sub(%r{\\A/}, "")
  def jsonify(i) = JSON.generate(i)
end
Liquid::Template.register_filter(Shims)

payload = JSON.parse(File.read(ARGV[0]))
tpl = Liquid::Template.parse(payload['template'])
print tpl.render!('site' => payload['site'])
"""


# ---------------------------------------------------------------- the shipped page, driven under node
#
# [AD] needs the real page and the real script together: the bug it pins ("pick one product and the
# chooser is gone") lives in how renderStack shows and hides panels, which no slice of pure helpers
# can see. So the probe parses the RENDERED page into a small DOM (elements, attributes, `hidden`,
# selectors made of tags, classes and attributes with descendant combinators) and runs the shipped
# watchlist + installed-versions + My Patch Stack code over it, unchanged. A click is what a browser
# does for a button: focus it (Chrome; Safari does not, which `*-nofocus` models), then dispatch
# `click` to the document listeners. Layout is a deliberately crude model that keeps two properties a
# real page has: every visible card is 200px tall, so a card added ABOVE an element moves it down by
# 200px; and a repaint can move things too (a pressed control counts 5px rather than 1px, as in Edge
# a card's "Watching" -> "Watch product" relabel moved the tag below it by 25px before any listener
# ran). window.scrollTo/scrollBy move the viewport, and scrollIntoView is recorded.
_STACK_DOM_PROBE = r"""
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const VOID = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr']);
const decode = (s) => String(s).replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<')
  .replace(/&gt;/g, '>').replace(/&amp;/g, '&');
class Text { constructor(t) { this.nodeType = 3; this.text = t; this.parentNode = null; } }
const camel = (n) => n.replace(/-([a-z])/g, (m, c) => c.toUpperCase());
const kebab = (n) => n.replace(/[A-Z]/g, (c) => '-' + c.toLowerCase());
class El {
  constructor(tag, attrs, doc) {
    this.nodeType = 1; this.tag = tag.toLowerCase(); this.tagName = tag.toUpperCase();
    this.attrs = attrs || {}; this.childNodes = []; this.parentNode = null; this.doc = doc;
    const self = this;
    this.dataset = new Proxy({}, {
      get: (t, k) => (typeof k === 'string' && ('data-' + kebab(k)) in self.attrs ? self.attrs['data-' + kebab(k)] : undefined),
      set: (t, k, v) => { self.attrs['data-' + kebab(k)] = String(v); return true; },
    });
  }
  get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
  get childElementCount() { return this.children.length; }
  get hidden() { return 'hidden' in this.attrs; }
  set hidden(v) { if (v) this.attrs.hidden = ''; else delete this.attrs.hidden; }
  get open() { return 'open' in this.attrs; }
  set open(v) { if (v) this.attrs.open = ''; else delete this.attrs.open; }
  get id() { return this.attrs.id || ''; }
  get className() { return this.attrs.class || ''; }
  set className(v) { this.attrs.class = String(v); }
  get classList() {
    const el = this;
    const list = () => (el.attrs.class || '').split(/\s+/).filter(Boolean);
    const put = (arr) => { el.attrs.class = arr.join(' '); };
    return {
      contains: (c) => list().includes(c),
      add: (c) => { const l = list(); if (!l.includes(c)) l.push(c); put(l); },
      remove: (c) => put(list().filter((x) => x !== c)),
      toggle: (c, force) => {
        const on = force === undefined ? !list().includes(c) : !!force;
        if (on) { const l = list(); if (!l.includes(c)) l.push(c); put(l); } else put(list().filter((x) => x !== c));
        return on;
      },
    };
  }
  getAttribute(n) { return n in this.attrs ? this.attrs[n] : null; }
  setAttribute(n, v) { this.attrs[n] = String(v); }
  removeAttribute(n) { delete this.attrs[n]; }
  hasAttribute(n) { return n in this.attrs; }
  get textContent() { return this.childNodes.map((n) => (n.nodeType === 3 ? n.text : n.textContent)).join(''); }
  set textContent(v) { this.childNodes.forEach((n) => { n.parentNode = null; }); this.childNodes = [new Text(String(v))]; this.childNodes[0].parentNode = this; }
  set innerHTML(html) {
    this.childNodes.forEach((n) => { n.parentNode = null; });
    this.childNodes = [];
    parseInto(this, String(html), this.doc);
  }
  get innerHTML() { return this.childNodes.map(serialize).join(''); }
  appendChild(c) { if (c.parentNode) c.remove(); c.parentNode = this; this.childNodes.push(c); return c; }
  remove() { if (this.parentNode) { this.parentNode.childNodes = this.parentNode.childNodes.filter((n) => n !== this); this.parentNode = null; } }
  contains(el) { for (let n = el; n; n = n.parentNode) if (n === this) return true; return false; }
  get offsetParent() {
    for (let n = this; n && n.nodeType === 1; n = n.parentNode) {
      if (n.hidden || n.tag === 'noscript' || n.tag === 'template') return null;
      if (n === this.doc.body) return n;
    }
    return null;
  }
  focus() { if (this.offsetParent !== null) this.doc.activeElement = this; }
  getBoundingClientRect() {
    // Pre-order walk: everything visited before this element (and not its ancestor) is above it.
    let y = 0;
    let done = false;
    const self = this;
    if (this.offsetParent !== null) {
      walk(this.doc, (n) => {
        if (done) return;
        if (n === self) { done = true; return; }
        if (!n.contains(self) && n.offsetParent !== null) {
          y += 'data-stack-card' in n.attrs ? 200 : (n.classList.contains('is-watching') ? 5 : 1);
        }
      });
    }
    const top = y - this.doc.scrollY;
    return { top, bottom: top + 1, left: 0, right: 0, width: 0, height: 1 };
  }
  scrollIntoView(opts) {
    const host = this.closest('[data-stack-chooser-tags], [data-stack-add-tags]');
    this.doc.scrolledIntoView.push((this.dataset.watchProduct || '?') + '@'
      + (host ? (host.hasAttribute('data-stack-add-tags') ? 'add' : 'empty') : 'other')
      + ':' + ((opts && opts.block) || 'start'));
  }
  matches(sel) { return matchList(this, sel); }
  closest(sel) { for (let n = this; n && n.nodeType === 1; n = n.parentNode) if (matchList(n, sel)) return n; return null; }
  querySelectorAll(sel) { const out = []; walk(this, (n) => { if (matchList(n, sel)) out.push(n); }); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
const walk = (root, fn) => { root.childNodes.forEach((n) => { if (n.nodeType === 1) { fn(n); walk(n, fn); } }); };
const serialize = (n) => {
  if (n.nodeType === 3) return n.text;
  const a = Object.entries(n.attrs).map(([k, v]) => (v === '' ? ` ${k}` : ` ${k}="${String(v).replace(/"/g, '&quot;')}"`)).join('');
  return VOID.has(n.tag) ? `<${n.tag}${a}>` : `<${n.tag}${a}>${n.childNodes.map(serialize).join('')}</${n.tag}>`;
};
const ATTR_RE = /([^\s=\/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?/g;
const parseInto = (root, html, doc) => {
  const stack = [root];
  let i = 0;
  const top = () => stack[stack.length - 1];
  while (i < html.length) {
    if (html.startsWith('<!--', i)) { const e = html.indexOf('-->', i + 4); i = e < 0 ? html.length : e + 3; continue; }
    if (html[i] === '<' && html[i + 1] === '/') {
      const e = html.indexOf('>', i); const tag = html.slice(i + 2, e).trim().toLowerCase();
      for (let k = stack.length - 1; k > 0; k -= 1) if (stack[k].tag === tag) { stack.length = k; break; }
      i = e + 1; continue;
    }
    if (html[i] === '<' && /[a-zA-Z!]/.test(html[i + 1] || '')) {
      const e = html.indexOf('>', i);
      let raw = html.slice(i + 1, e);
      if (raw.startsWith('!')) { i = e + 1; continue; }
      const selfClose = raw.endsWith('/');
      if (selfClose) raw = raw.slice(0, -1);
      const m = raw.match(/^([a-zA-Z0-9-]+)/);
      const tag = m[1].toLowerCase();
      const attrs = {};
      let am;
      const rest = raw.slice(m[1].length);
      ATTR_RE.lastIndex = 0;
      while ((am = ATTR_RE.exec(rest))) attrs[am[1].toLowerCase()] = decode(am[2] ?? am[3] ?? am[4] ?? '');
      const el = new El(tag, attrs, doc);
      top().appendChild(el);
      i = e + 1;
      if (tag === 'script' || tag === 'style') {
        const close = html.toLowerCase().indexOf(`</${tag}`, i);
        const end = close < 0 ? html.length : close;
        el.childNodes = [new Text(html.slice(i, end))]; el.childNodes[0].parentNode = el;
        i = html.indexOf('>', end) + 1 || html.length;
        continue;
      }
      if (!VOID.has(tag) && !selfClose) stack.push(el);
      continue;
    }
    const next = html.indexOf('<', i + 1);
    const end = next < 0 ? html.length : next;
    const t = new Text(decode(html.slice(i, end))); t.parentNode = top(); top().childNodes.push(t);
    i = end;
  }
};
const COMPOUND_RE = /^([a-zA-Z][a-zA-Z0-9-]*)?((?:\.[\w-]+|#[\w-]+|\[[\w-]+(?:="[^"]*")?\])*)$/;
const PART_RE = /\.([\w-]+)|#([\w-]+)|\[([\w-]+)(?:="([^"]*)")?\]/g;
const matchCompound = (el, comp) => {
  const m = comp.match(COMPOUND_RE);
  if (!m) throw new Error('unsupported selector: ' + comp);
  if (m[1] && el.tag !== m[1].toLowerCase()) return false;
  let p;
  PART_RE.lastIndex = 0;
  const parts = [];
  while ((p = PART_RE.exec(m[2] || ''))) parts.push(p.slice());
  return parts.every(([, cls, id, attr, val]) => {
    if (cls) return el.classList.contains(cls);
    if (id) return el.id === id;
    if (!(attr in el.attrs)) return false;
    return val === undefined || el.attrs[attr] === val;
  });
};
const matchComplex = (el, sel) => {
  const comps = sel.trim().split(/\s+/);
  if (!matchCompound(el, comps[comps.length - 1])) return false;
  let n = el.parentNode;
  for (let k = comps.length - 2; k >= 0; k -= 1) {
    while (n && n.nodeType === 1 && !matchCompound(n, comps[k])) n = n.parentNode;
    if (!n || n.nodeType !== 1) return false;
    n = n.parentNode;
  }
  return true;
};
const matchList = (el, sel) => sel.split(',').some((s) => matchComplex(el, s));

const makeDoc = (html) => {
  const doc = new El('#document', {}, null);
  doc.doc = doc;
  const body = new El('body', {}, doc);
  doc.body = body; body.parentNode = doc; doc.childNodes = [body];
  body.innerHTML = html;
  doc.activeElement = body;
  const listeners = {};
  doc.addEventListener = (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); };
  doc.dispatchEvent = (evt) => { (listeners[evt.type] || []).slice().forEach((fn) => fn(evt)); return true; };
  doc.getElementById = (id) => doc.querySelector('#' + id);
  doc.scrollY = 0;
  doc.scrolledIntoView = [];
  return doc;
};
class CustomEvent { constructor(t, o) { this.type = t; this.detail = o && o.detail; } }

let lastMark = 0;
const snapshot = (doc, store, track) => {
  const tags = (sel) => doc.querySelectorAll(sel + ' [data-watch-product]')
    .map((b) => [b.dataset.watchProduct, b.getAttribute('aria-pressed'), b.textContent, b.classList.contains('is-watching')]);
  const visible = (sel) => { const n = doc.querySelector(sel); return !!n && n.offsetParent !== null; };
  const active = doc.activeElement;
  const host = active && active.closest ? active.closest('[data-stack-chooser-tags], [data-stack-add-tags]') : null;
  const count = doc.querySelector('[data-stack-count-watched]');
  let stored = null;
  try { stored = JSON.parse(store['auxsays.patchWatchlist.v1'] || 'null'); } catch (e) { stored = 'unparseable'; }
  const live = doc.querySelector('[data-stack-live]');
  // Where the tracked product's VISIBLE tag sits in the viewport (null when no visible tag).
  const tracked = track ? doc.querySelectorAll('[data-watch-product]')
    .find((b) => b.dataset.watchProduct === track && b.offsetParent !== null
      && b.closest('[data-stack-chooser-tags], [data-stack-add-tags]')) : null;
  // The list's order judged with the SAME collation the page uses (String#localeCompare under
  // node's ICU), not Python's: products with a patch page first, then by name.
  let catalogue = [];
  try { catalogue = JSON.parse(doc.getElementById('patch-stack-data').textContent || '[]'); } catch (e) { catalogue = []; }
  const byId = new Map(catalogue.map((p) => [String(p.id), p]));
  const ordered = (sel) => {
    const list = doc.querySelectorAll(sel + ' [data-watch-product]').map((b) => byId.get(b.dataset.watchProduct) || {});
    return list.length > 1 && list.every((p, i) => i === 0 || (() => {
      const a = list[i - 1];
      const ra = a.href ? 0 : 1; const rb = p.href ? 0 : 1;
      return ra < rb || (ra === rb && String(a.name || '').localeCompare(String(p.name || '')) <= 0);
    })());
  };
  return {
    stored,
    live: live ? live.textContent : null,
    scrollY: doc.scrollY,
    scrolledIntoView: doc.scrolledIntoView.slice(),
    trackedTop: tracked ? tracked.getBoundingClientRect().top : null,
    orderOk: { empty: ordered('[data-stack-chooser-tags]'), add: ordered('[data-stack-add-tags]') },
    count: count ? count.textContent : null,
    emptyVisible: visible('[data-stack-empty]'),
    bodyVisible: visible('[data-stack-body]'),
    addVisible: visible('[data-stack-add]'),
    addTagsVisible: visible('[data-stack-add-tags]'),
    emptyTags: tags('[data-stack-chooser-tags]'),
    addTags: tags('[data-stack-add-tags]'),
    cards: doc.querySelectorAll('[data-stack-all-grid] [data-stack-card]').map((c) => c.dataset.stackCard),
    focus: {
      product: active && active.dataset ? (active.dataset.watchProduct || '') : '',
      same: !!(active && active.probeMark && active.probeMark === lastMark),
      tag: active ? active.tag : '',
      where: host ? (host.hasAttribute('data-stack-add-tags') ? 'add' : 'empty') : (active === doc.body ? 'body' : 'other'),
      attached: doc.body.contains(active),
      visible: !!active && active.offsetParent !== null,
    },
  };
};

const results = input.scenarios.map((sc) => {
  const store = {};
  if (sc.watch) store['auxsays.patchWatchlist.v1'] = JSON.stringify(sc.watch);
  const doc = makeDoc(input.html);
  const win = {
    localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } },
    addEventListener() {},
    scrollBy: (x, y) => { doc.scrollY += Number(y) || 0; },
    scrollTo: (x, y) => { doc.scrollY = Number(y) || 0; },
    scrollX: 0,
    get scrollY() { return doc.scrollY; },
  };
  const out = { states: [], error: '' };
  const tagFor = (where, id) => {
    const sel = where === 'add' ? '[data-stack-add-tags]' : '[data-stack-chooser-tags]';
    const btn = doc.querySelectorAll(sel + ' [data-watch-product]').find((b) => b.dataset.watchProduct === id);
    if (!btn) throw new Error(`no ${where} tag for ${id}`);
    return btn;
  };
  try {
    (new Function('window', 'document', 'CustomEvent', input.code))(win, doc, CustomEvent);
    out.states.push(snapshot(doc, store, sc.track));
    (sc.steps || []).forEach(([action, where, id]) => {
      if (action === 'click' || action === 'click-nofocus') {
        const btn = tagFor(where, id);
        // Marks the element itself, so a check can tell "focus is on THIS tag" from "on a copy".
        lastMark += 1; btn.probeMark = lastMark;
        if (action === 'click') btn.focus();
        doc.dispatchEvent({ type: 'click', target: btn, preventDefault() {}, stopPropagation() {} });
      } else if (action === 'focus') {
        const btn = tagFor(where, id);
        lastMark += 1; btn.probeMark = lastMark;
        btn.focus();
      } else if (action === 'focus-card') {
        // Keyboard focus left on a card's own control (its unwatch button) from earlier.
        const btn = doc.querySelector(`[data-stack-all-grid] [data-stack-card="${where}"] [data-watch-product]`);
        if (!btn) throw new Error(`no card control for ${where}`);
        lastMark += 1; btn.probeMark = lastMark;
        btn.focus();
      } else if (action === 'installed') {
        // What a saved-version change, or another tab's storage event, does to this page.
        doc.dispatchEvent(new CustomEvent('auxsays:installed-change', { detail: { id: '' } }));
      } else throw new Error('unknown step ' + action);
      out.states.push(snapshot(doc, store, sc.track));
    });
  } catch (e) {
    out.error = String((e && e.stack) || e);
  }
  return out;
});
console.log(JSON.stringify(results));
"""


def run_stack_dom(html: str, scenarios: list[dict]) -> list[dict] | None:
    """Run the shipped watchlist + My Patch Stack code over the rendered page; None without node."""
    node = shutil.which("node")
    if not node:
        return None
    src = JS.read_text(encoding="utf-8")
    code = src[src.index("  const WATCHLIST_KEY"):src.index("  // THE PAGED FEED'S CATALOGUE")]
    with tempfile.TemporaryDirectory() as td:
        probe = Path(td) / "stack_dom_probe.js"
        probe.write_text(_STACK_DOM_PROBE, encoding="utf-8")
        data = Path(td) / "stack_dom_input.json"
        data.write_text(json.dumps({"html": html, "code": code, "scenarios": scenarios}), encoding="utf-8")
        res = subprocess.run([node, str(probe), str(data)], capture_output=True, text=True,
                             encoding="utf-8", cwd=str(_REPO), timeout=180)
    if res.returncode != 0:
        raise AssertionError("stack DOM probe failed: " + (res.stderr or "")[-600:])
    return json.loads(res.stdout.strip().splitlines()[-1])


def front_matter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    body = text.split("---", 2)[1]
    data: dict = {}
    for line in body.splitlines():
        m = re.match(r"^([a-z_]+):\s*(.*)$", line)
        if m:
            data[m.group(1)] = m.group(2).strip().strip("'\"")
    return data


def load_records() -> list[dict]:
    """Every generated record, as the page's `site.pages | where: update_entry` would see them."""
    import yaml
    out = []
    for path in sorted(GENERATED.glob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if not text.startswith("---"):
            continue
        try:
            data = yaml.safe_load(text.split("---", 2)[1])
        except Exception:                                    # noqa: BLE001 - a bad record is not this suite's subject
            continue
        if not isinstance(data, dict) or not data.get("update_entry"):
            continue
        data["url"] = str(data.get("permalink") or "")
        out.append(data)
    return out


def load_products() -> list[dict]:
    import yaml
    return yaml.safe_load(PRODUCTS.read_text(encoding="utf-8")) or []


def render_page(records: list[dict], products: list[dict]) -> tuple[bool, str]:
    src = PAGE.read_text(encoding="utf-8").split("---", 2)[-1]
    # The shared maturity contract is INLINED, bound to its `record=` argument -- it reads nothing
    # but `include.record` and `site.data`, so this is what Jekyll's include does. It cannot be
    # stripped like the monitoring include: `ev` is its output (AUX-055).
    maturity = (AUX / "_includes" / "maturity-state.html").read_text(encoding="utf-8")
    src = re.sub(r"\{%-?\s*include\s+maturity-state\.html\s+record=([\w.]+)\s*-?%\}",
                 lambda m: maturity.replace("include.record", m.group(1)), src)
    # GROWTH-3: the verdict gate is inlined the same way, bound to its record= and count=
    # arguments. It cannot be stripped either: `decision_label` is its output.
    gate = (AUX / "_includes" / "patch-verdict-gate.html").read_text(encoding="utf-8")
    src = re.sub(r"\{%-?\s*include\s+patch-verdict-gate\.html\s+record=([\w.]+)\s+count=([\w.]+)\s*-?%\}",
                 lambda m: gate.replace("include.record", m.group(1)).replace("include.count", m.group(2)),
                 src)
    # The monitoring status arrives from a Jekyll include, whose parameterised syntax core Liquid
    # cannot parse. Stripping it leaves `mon` empty here; that field is the include's to own.
    src = re.sub(r"\{%-?\s*include\s.*?-?%\}", "", src, flags=re.S)
    ruby = shutil.which("ruby")
    if not ruby:
        return False, "<<RENDER FAILED: ruby is not on PATH>>"
    site = {"data": {"patch_products": products, **VERDICT_FACTS}, "pages": records}
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "render.rb"
        script.write_text(_RENDER_RB, encoding="utf-8")
        payload = Path(td) / "p.json"
        payload.write_text(json.dumps({"template": src, "site": site}), encoding="utf-8")
        proc = subprocess.run([ruby, str(script), str(payload)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
    if proc.returncode != 0:
        return True, f"<<RENDER FAILED: {(proc.stderr or '')[-400:]}>>"
    return True, proc.stdout


# ---------------------------------------------------------------- the independent expectation

def ordered_records(records: list[dict]) -> list[dict]:
    """The page's own input order: sorted by publish date, then reversed -- newest first.

    Mirrored exactly rather than re-derived with `max`, because two Windows records share a publish
    date and `max` breaks that tie by iteration order while the page breaks it by sort order. A tie
    has no right answer; what matters is that the test measures the rule the page states.
    """
    return list(reversed(sorted(records, key=lambda r: str(r.get("update_published_at") or ""))))


def expected_choices(ordered: list[dict], product_id: str) -> list[dict]:
    """EVERY record that satisfies "newest dated, non-archived" for this product.

    Usually one. Two Windows records share a publish date, and the rule does not break that tie --
    Ruby's sort is unstable where Python's is stable, so demanding one specific winner would be
    testing an accident rather than the rule. Either is a correct answer; a third record is not.
    """
    candidates = [r for r in ordered
                  if r.get("product_id") == product_id
                  and r.get("update_published_at")
                  and str(r.get("update_status") or "") != "archived"]
    if not candidates:
        return []
    newest = max(str(r.get("update_published_at") or "") for r in candidates)
    return [r for r in candidates if str(r.get("update_published_at") or "") == newest]


# GROWTH-3: the verdict is the policy's (lib/patch_decision.decide), which every surface renders
# through _includes/patch-verdict-gate.html. The gate prints WAIT / TEST FIRST only from the deploy's
# verdict projection (lib/verdict_projection), so the page is rendered WITH the projection this tree
# builds, and the expectation -- verdict AND scope -- is the authority's own, from the counted evidence.
import yaml  # noqa: E402

sys.path.insert(0, str(AUX / "scripts"))
from lib import verdict_projection  # noqa: E402

_PROJECTION, _UNSUPPORTED, _PROBLEMS = verdict_projection.build(AUX)
VERDICT_FACTS = {
    "patch_lifecycle": yaml.safe_load((AUX / "_data" / "patch_lifecycle.yml").read_text(encoding="utf-8")),
    "verdict_projection": _PROJECTION,
}


def expected_phrase(rec: dict) -> tuple[str, str]:
    """(verdict, qualifier) the authority gives this record, as every surface must print it: the qualifier is the
    scope, or -- for the volume-based precaution (G87), which has none -- its label, exactly what the gate hands
    every surface as gate_scope."""
    verdict, _scope = verdict_projection.rendered_verdict(rec, _PROJECTION["pages"],
                                                          VERDICT_FACTS["patch_lifecycle"]["entries"])
    return verdict, verdict_projection.printed_qualifier(verdict_projection.printed_row(rec, _PROJECTION["pages"]))


def expected_verdict(rec: dict) -> str:
    """The policy's verdict for this record, from the authority itself."""
    return expected_phrase(rec)[0]


class TagCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[tuple[str, dict]] = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, {k: (v or "") for k, v in attrs}))


def parse_html(text: str) -> list[tuple[str, dict]]:
    c = TagCollector()
    c.feed(text)
    return c.elements


# ---------------------------------------------------------------- the suite

def run() -> int:
    print("=" * 78)
    print("MY PATCH STACK -- payload, record selection, skeleton")
    print("=" * 78)

    fm = front_matter(PAGE)
    print("\n[P] the pre-rendered payload")
    check("P0 the route is /updates/my-stack/", fm.get("permalink") == "/updates/my-stack/",
          repr(fm.get("permalink")))

    records = load_records()
    products = load_products()
    liquid_ok, html = render_page(records, products)
    check("P1 the liquid gem is available, so the page is really rendered", liquid_ok,
          "install liquid 4.0.4; CI does this explicitly and must not skip it silently")

    payload_match = re.search(r'<script type="application/json" id="patch-stack-data">(.*?)</script>',
                              html, re.S)
    check("P2 the page embeds a payload script", bool(payload_match), html[:200])
    entries: list[dict] = []
    if payload_match:
        try:
            entries = json.loads(payload_match.group(1))
        except json.JSONDecodeError as exc:
            check("P3 the payload is valid JSON", False, str(exc))
        else:
            check("P3 the payload is valid JSON", True)
    check("P4 the payload has one entry per tracked product",
          len(entries) == len(products), f"{len(entries)} entries vs {len(products)} products")

    allowed = {"id", "name", "hist", "href", "ver", "date", "verdict", "scope", "rank", "ev", "n",
               "checked", "mon", "oa", "os", "recs", "more", "split", "plat", "feed"}
    extra = sorted({k for e in entries for k in e} - allowed)
    check("P5 the payload carries only dashboard fields, not whole records", not extra, str(extra))

    id_re = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
    bad_ids = [e.get("id") for e in entries if not id_re.match(str(e.get("id") or ""))]
    check("P6 every payload id satisfies the watchlist id contract", not bad_ids, str(bad_ids[:4]))

    with_records = [e for e in entries if e.get("href")]
    check("P7 products with records carry a patch to show", len(with_records) >= 5,
          f"{len(with_records)} entries with a record")

    print("\n[R] the record it picked, and the verdict it shows")
    by_id = {e["id"]: e for e in entries if e.get("id")}
    ordered = ordered_records(records)
    wrong_record, wrong_verdict = [], []
    for product in products:
        pid = str(product.get("id") or product.get("product_id") or "")
        wants = expected_choices(ordered, pid)
        got = by_id.get(pid)
        if got is None:
            continue
        if not wants:
            if got.get("href"):
                wrong_record.append(f"{pid}: showed a record where none qualifies")
            continue
        match = next((w for w in wants if str(w.get("url") or "") == str(got.get("href") or "")), None)
        if match is None:
            wrong_record.append(f"{pid}: {got.get('href')} not among {[w.get('url') for w in wants]}")
            continue
        if (str(got.get("verdict") or ""), str(got.get("scope") or "")) != expected_phrase(match):
            wrong_verdict.append(f"{pid}: {(got.get('verdict'), got.get('scope'))!r} != {expected_phrase(match)!r}")
    check(f"R1 each product shows its newest dated non-archived record ({len(products)} products)",
          not wrong_record, "; ".join(wrong_record[:3]))
    check("R2 the verdict AND its scope match the authority (the gate's projection)",
          not wrong_verdict, "; ".join(wrong_verdict[:3]))

    archived_shown = [e["id"] for e in with_records
                      if any(r.get("permalink") == e["href"] and r.get("update_status") == "archived"
                             for r in records)]
    check("R3 no card points at an archived record", not archived_shown, str(archived_shown[:3]))

    print("\n[S] the page skeleton")
    elements = parse_html(html)
    attrs_present = {a for _t, at in elements for a in at}
    for needed in ("data-stack-empty", "data-stack-body", "data-stack-attention-grid",
                   "data-stack-all-grid", "data-stack-strip", "data-stack-chooser-tags"):
        check(f"S1 the page provides {needed}", needed in attrs_present)

    check("S2 the empty state routes the reader to the Patch Feed",
          any(t == "a" and a.get("href", "").endswith("/updates/") for t, a in elements))
    flat = re.sub(r"\s+", " ", html)
    check("S3 the cautious default wording is present",
          "Nothing in your watched stack currently requires elevated attention." in flat)

    headings = [t for t, _a in elements if t in ("h1", "h2", "h3")]
    check("S4 heading hierarchy starts at h1 and does not skip to h3",
          headings and headings[0] == "h1" and "h2" in headings,
          str(headings[:6]))

    # The lesson from the watchlist sprint: a component that ships `hidden` AND declares its own
    # display beats the UA sheet and renders for everyone.
    css = CSS.read_text(encoding="utf-8")
    hidden_classes = set()
    for _t, a in elements:
        if "hidden" in a:
            hidden_classes.update(c for c in a.get("class", "").split() if c.startswith("patch-stack"))
    unguarded = [c for c in sorted(hidden_classes)
                 if re.search(rf"\.{re.escape(c)}\b[^{{}}]*\{{[^}}]*\bdisplay\s*:", css)
                 and not re.search(rf"\.{re.escape(c)}\[hidden\]", css)]
    check(f"S5 hidden-by-default sections stay hidden ({len(hidden_classes)} checked)",
          not unguarded, f"declare display with no [hidden] override: {unguarded}")

    print("\n[E] the entry points and the shared watchlist API")
    feed = FEED.read_text(encoding="utf-8")
    home = HOME.read_text(encoding="utf-8")
    check("E1 the Patch Feed offers a route into My Patch Stack", "/updates/my-stack/" in feed)
    check("E2 the feed route is a link, not another filter chip",
          'class="patch-stack-link"' in feed and 'data-priority="my-stack"' not in feed)
    check("E3 the homepage offers one compact entry point", "/updates/my-stack/" in home)

    js = JS.read_text(encoding="utf-8")
    stack_block = js.split("patch-stack-data", 1)[1].split("Patch Feed controls", 1)[0]

    print()
    print("[IV] installed versions: the picker payload and the three integrations")
    RECORDS_CAP = 24
    # Fixed width, asserted EXACTLY. When the tuple grew from 5 to 11 for the upgrade path, three
    # checks below were gated on `len(rec) == 5` and quietly began measuring an empty list -- IV2
    # passed over nothing at all. An exact width is what turned that into a visible failure.
    # 11 -> 12: rec[11] says whose release notes a record holds, for platform-split products (AUX-050).
    # 12 -> 13: rec[12] is the verdict's scope, printed beside rec[5] (GROWTH-3 review 1, D1).
    # 13 -> 14: rec[13] is the record's release track (Acrobat Continuous / Classic), so the update
    # comparison stays on the reader's own track (G93).
    REC_WIDTH = 14
    bad_shape, unsorted, over_cap, bad_more = [], [], [], []
    build_aware, beta_flagged = [], []
    for entry in entries:
        recs = entry.get("recs")
        if not isinstance(recs, list):
            bad_shape.append(f"{entry.get('id')}: recs is not a list")
            continue
        for rec in recs:
            if not (isinstance(rec, list) and len(rec) == REC_WIDTH
                    and isinstance(rec[0], str) and isinstance(rec[1], str)
                    and isinstance(rec[2], str) and isinstance(rec[3], str)
                    and rec[4] in (0, 1)
                    and isinstance(rec[5], str) and rec[5]
                    and isinstance(rec[6], int) and isinstance(rec[7], int)
                    and isinstance(rec[8], str) and isinstance(rec[9], int)
                    and rec[10] in (0, 1) and isinstance(rec[12], str)
                    and isinstance(rec[13], str)):
                bad_shape.append(f"{entry.get('id')}: {rec!r}")
                break
        well_formed = [r for r in recs if isinstance(r, list) and len(r) == REC_WIDTH]
        dates = [r[2] for r in well_formed]
        if dates != sorted(dates, reverse=True):
            unsorted.append(str(entry.get("id")))
        if len(recs) > RECORDS_CAP:
            over_cap.append(f"{entry.get('id')}: {len(recs)}")
        if not isinstance(entry.get("more"), int) or entry.get("more") < 0:
            bad_more.append(f"{entry.get('id')}: {entry.get('more')!r}")
        if any(str(r[1] or "") for r in well_formed):
            build_aware.append(str(entry.get("id")))
        if any(r[4] == 1 for r in well_formed):
            beta_flagged.append(str(entry.get("id")))

    check("IV1 every picker record is [version, build, date, url, beta, verdict, rank, n, ev, oa, notes]",
          not bad_shape, "; ".join(bad_shape[:3]))
    check("IV2 picker records are newest-first", not unsorted, str(unsorted[:4]))
    check(f"IV3 the picker list is bounded at {RECORDS_CAP} per product",
          not over_cap, "; ".join(over_cap[:3]))
    check("IV4 `more` counts the records beyond the window", not bad_more, "; ".join(bad_more[:3]))

    # Windows identity is (version, build). Losing the build would collapse several cumulative
    # updates of one servicing train into a single indistinguishable entry.
    check("IV5 build-aware products keep their build in the picker identity",
          "microsoft-windows-11" in build_aware, str(build_aware))
    win = next((e for e in entries if e.get("id") == "microsoft-windows-11"), {})
    win_recs = [r for r in (win.get("recs") or []) if isinstance(r, list)]
    win_versions = {r[0] for r in win_recs}
    win_identities = {(r[0], r[1]) for r in win_recs}
    check("IV6 Windows records sharing a version stay distinct by build",
          len(win_identities) == len(win_recs) and len(win_versions) < len(win_recs),
          f"{len(win_recs)} records, {len(win_versions)} versions, {len(win_identities)} identities")

    # The beta flag is the only channel signal this repo has; it exists so a stable reader is never
    # told a newer beta is an update.
    check("IV7 the tracked beta release is flagged as beta",
          "blackmagic-davinci" in beta_flagged, str(beta_flagged))

    payload_bytes = len(payload_match.group(1)) if payload_match else 0
    check(f"IV8 the payload stays bounded ({payload_bytes} bytes)", payload_bytes < 120000,
          "a picker list must not become a dump of every record")

    # The three integrations.
    patch_layout = (AUX / "_layouts" / "aux-update.html").read_text(encoding="utf-8")
    # The version attribute is ESCAPED: `update_version` is free text for several products
    # (Figma and GitHub carry changelog headlines there), so it reaches an HTML attribute
    # unsanitised otherwise. Pinning the escaped form keeps the escape from being dropped.
    check("IV9 the patch page can claim its own exact release, version escaped",
          'data-iv-here="{{ page.product_id }}"' in patch_layout
          and "data-iv-v=\"{{ page.update_version | escape }}\"" in patch_layout
          and "page.target_build" in patch_layout)
    row = (AUX / "_includes" / "patch-table-row.html").read_text(encoding="utf-8")
    check("IV10 history rows expose their record identity for the marker",
          'data-record-url="{{ item.url }}"' in row and 'data-record-product="{{ item.product_id }}"' in row)
    check("IV11 the strip counts versions set and newer releases",
          "data-stack-count-versions" in html and "data-stack-count-newer" in html)
    # The verdict on several of those releases is WAIT; counting them as required work would
    # contradict the card underneath.
    flat_all = re.sub(r"\s+", " ", html + js)
    check("IV12 nothing claims updates are required",
          "updates required" not in flat_all.lower())
    # The comparison is a RELATIONSHIP between two records. The verdict stays whatever the patch
    # record already says, so the installed-version logic must not contain a decision word at all:
    # being several releases behind is not itself advice to update.
    # RELEASE ORDER NOT RECORDED is the fifth, and it is conservative in the same sense as the other
    # four: it is a statement about the RECORDS, not advice. It exists because the corpus produced a
    # same-line same-day pair that none of the original four could describe without asserting an
    # order nobody published -- CURRENT claims the reader is newest, UPDATE AVAILABLE that the
    # sibling is newer, NEWER TRACKED VERSION EXISTS that newer releases are tracked.
    # PLATFORM APPLICABILITY UNKNOWN (AUX-050) is the same kind of statement: for a product that
    # publishes notes per platform, a release documented for another platform -- or one whose
    # platform is unknown -- establishes no order against the reader's, so it names no target.
    CONSERVATIVE = {"CURRENT", "UPDATE AVAILABLE", "NEWER TRACKED VERSION EXISTS",
                    "INSTALLED VERSION NO LONGER TRACKED", "RELEASE ORDER NOT RECORDED",
                    "PLATFORM APPLICABILITY UNKNOWN"}
    iv_logic = js.split("const installedState", 1)[1].split("// My Patch Stack", 1)[0]
    declared = set(re.findall(r"'(" + "|".join(sorted(CONSERVATIVE, key=len, reverse=True)) + r")'", js))
    leaked = [w for w in ("WAIT", "TEST FIRST", "AVOID", "SAFE ENOUGH", "SECURITY UPDATE",
                          "MANUAL WATCH", "OFFICIAL ONLY")
              if w in iv_logic]
    check("IV13 the comparison uses only the conservative states",
          declared == CONSERVATIVE, str(sorted(CONSERVATIVE - declared)))
    check("IV14 the installed-version logic contains no verdict word",
          not leaked, f"decision words found in installedState: {leaked}")
    # Live, UPDATE AVAILABLE read "A newer tracked release of this version exists." and the vague
    # state read "Newer tracked releases exist." -- the same sentence twice, so the reader could
    # see two different labels and no difference between them. The definite state is the only one
    # allowed to sound definite; the vague one has to say why it is vague.
    copy_block = js.split("const STATE_COPY", 1)[1].split("};", 1)[0]
    copy_map = dict(re.findall(r"'([A-Z ]+)': '([^']+)'", copy_block))
    check("IV15 every state explains itself in its own words",
          len(set(copy_map.values())) == len(CONSERVATIVE) == len(copy_map),
          f"{len(copy_map)} states, {len(set(copy_map.values()))} distinct sentences")
    vague = copy_map.get("NEWER TRACKED VERSION EXISTS", "")
    definite = copy_map.get("UPDATE AVAILABLE", "")
    check("IV16 the vague state says why it is vague rather than paraphrasing the definite one",
          "clear update" in vague and vague != definite and "stable" in definite,
          f"vague={vague!r} definite={definite!r}")

    # Every option button in a card carries the SAME data-iv-set (the product id), so restoring
    # focus by that attribute alone returned the first option in the list, not the one the reader
    # had just activated. The record identity is what tells the buttons apart.
    # Pin the LOOKUP, not the surrounding block: `dataset.ivV` and `querySelectorAll` both occur
    # elsewhere in the same listener, so a check over the whole block passes with the defect
    # restored. This slice is the target assignment itself.
    after = js.split("auxsays:installed-change", 1)[1]
    target_stmt = after.split("const target", 1)[1].split(";", 1)[0]
    identity = after.split("const target", 1)[0]
    check("IV17 focus returns to the option the reader activated, by record identity",
          "options.find" in target_stmt
          and "querySelector('[data-iv-set=" not in target_stmt
          and "dataset.ivV" in identity and "dataset.ivB" in identity,
          f"target chosen by: {target_stmt.strip()[:90]!r}")

    print()
    print("[UP] the upgrade path: per-release data, servicing lines, and what is NOT claimed")

    # The per-release verdict is the SAME derivation the card uses, now applied to every record in
    # the window. `expected_verdict` is written independently in Python straight from the corpus, so
    # this is the payload being judged from outside rather than agreeing with itself.
    by_url = {str(rec.get("url") or ""): rec for rec in records}
    RANKS = (("AVOID", 0), ("WAIT", 1), ("TEST FIRST", 2), ("SECURITY UPDATE", 3),
             ("SAFE ENOUGH", 4), ("OFFICIAL ONLY", 5), ("INSUFFICIENT DATA", 6), ("MANUAL WATCH", 7))
    # `aux-update.html` refuses to render a notes body that looks like scraped page furniture. The
    # flag has to refuse the same ones, or a panel claims notes exist where the page shows none.
    POLLUTION = ("showvotefeedback", "function(", "document.", "window.", "queryselector",
                 "content-rating-buttons")
    verdict_drift, count_drift, rank_drift, notes_drift = [], [], [], []
    reached = 0
    for entry in entries:
        for rec in (entry.get("recs") or []):
            source = by_url.get(rec[3])
            if source is None:
                continue
            reached += 1
            want, want_scope = expected_phrase(source)
            if (rec[5], rec[12]) != (want, want_scope):
                verdict_drift.append(f"{entry.get('id')} {rec[0]}: {(rec[5], rec[12])!r} != {(want, want_scope)!r}")
            if rec[7] != int(source.get("update_report_count") or 0):
                count_drift.append(f"{entry.get('id')} {rec[0]}: {rec[7]}")
            want_rank, key = 99, str(rec[5]).upper()
            for token, value in RANKS:
                if token in key:
                    want_rank = value
                    break
            if rec[6] != want_rank:
                rank_drift.append(f"{entry.get('id')} {rec[0]}: {rec[6]} != {want_rank}")
            body = str(source.get("official_patch_notes_body") or "").strip()
            want_notes = 1 if (body and not any(t in body.lower() for t in POLLUTION)) else 0
            if rec[10] != want_notes:
                notes_drift.append(f"{entry.get('id')} {rec[0]}: {rec[10]} != {want_notes}")

    check("UP1 the per-release checks actually reached the records they judge",
          reached > 150, f"matched {reached} records to the corpus")
    check("UP2 every release carries the verdict AND scope the authority gives it",
          not verdict_drift, "; ".join(verdict_drift[:3]))
    # The scoped OBS pages never reach THIS suite's payload: their release notes contain '---', which
    # the corpus loader above splits on, so it skips them (the Windows and Acrobat scoped pages are
    # older than the newest 24). So the carriage is proven on the real page with OBS 32.2.2, read with
    # an anchored front-matter match, made the newest OBS record: the card's verdict and its release
    # step must both carry the scope.
    obs_text = (GENERATED / "2026-08-14-obs-studio-32-2-2.md").read_text(encoding="utf-8")
    obs_rec = yaml.safe_load(re.match(r"---\r?\n(.*?)\r?\n---\r?\n", obs_text, re.S).group(1))
    obs_rec = dict(obs_rec, url=str(obs_rec.get("permalink") or ""), update_status="")
    obs_322 = str(obs_rec.get("update_published_at") or "")
    obs_scoped = [r for r in records if not (r.get("product_id") == "obs-studio"
                                             and str(r.get("update_published_at") or "") >= obs_322)] + [obs_rec]
    _ok2, html2 = render_page(obs_scoped, products)
    m2 = re.search(r'<script type="application/json" id="patch-stack-data">(.*?)</script>', html2, re.S)
    obs2 = next((e for e in (json.loads(m2.group(1)) if m2 else []) if e.get("id") == "obs-studio"), {})
    rec2 = next((r for r in obs2.get("recs") or [] if r[0] == "32.2.2"), [])
    # G87: 32.2.2's primary verdict is now the volume-based WAIT, whose label stands where a scope would; its
    # reviewed macOS 27.2 WAIT is printed beneath it on the page. The card and the release step must carry the
    # verdict WITH that qualifier, exactly as the authority gives it.
    want_322 = expected_phrase(obs_rec)
    check("UP2b a qualified verdict is carried WITH its qualifier: the card's verdict and the release's rec[12] "
          "(OBS 32.2.2 made current; its volume-based WAIT carries the label 'Volume-based precaution')",
          want_322[0] in ("WAIT", "TEST FIRST") and want_322[1] != ""
          and (obs2.get("verdict"), obs2.get("scope")) == want_322
          and len(rec2) == REC_WIDTH and (rec2[5], rec2[12]) == want_322,
          f"{(obs2.get('verdict'), obs2.get('scope'))} {rec2[5:6] + rec2[12:13] if rec2 else rec2}")
    check("UP3 every release carries its own report count", not count_drift, "; ".join(count_drift[:3]))
    check("UP4 every release carries the rank its verdict maps to", not rank_drift, "; ".join(rank_drift[:3]))
    check("UP5 the official-notes flag uses the same pollution gate as the patch page",
          not notes_drift, "; ".join(notes_drift[:3]))

    def parallel_lines(recs: list) -> bool:
        """The rule `auxsays.js` uses, restated here over the rendered payload."""
        blocks: dict = {}
        prev = None
        for rec in recs:
            if rec[0] != prev:
                blocks[rec[0]] = blocks.get(rec[0], 0) + 1
            prev = rec[0]
        if any(n > 1 for n in blocks.values()):
            return True
        if not any(str(rec[1] or "") for rec in recs):
            return False
        seen: dict = {}
        for rec in recs:
            date = str(rec[2] or "")
            if not date:
                continue
            if date not in seen:
                seen[date] = rec[0]
            elif seen[date] != rec[0]:
                return True
        return False

    classified = {str(e.get("id")): parallel_lines(e.get("recs") or [])
                  for e in entries if e.get("recs")}
    check("UP6 Windows is recognised as running parallel servicing lines",
          classified.get("microsoft-windows-11") is True, str(sorted(classified)))
    # The discriminator cannot be build-awareness. PowerPoint is build-aware too, and its versions
    # run one after another -- grouping it by version would shatter a real chronology.
    check("UP7 PowerPoint is build-aware yet sequential, so its chronology survives the rule",
          "microsoft-powerpoint" in classified
          and classified.get("microsoft-powerpoint") is False,
          f"powerpoint={classified.get('microsoft-powerpoint')!r}")
    swept = sorted(k for k, v in classified.items() if v and k != "microsoft-windows-11")
    check("UP8 no other tracked product is swept into the parallel-line rule", not swept, str(swept))

    # Ordering inside one line USED to be safe because the corpus had no two releases of one version
    # on one date. It now does -- Windows 26H2 shipped 26300.9457 and 26300.9550 on 2026-09-29 --
    # and both are legitimate official records. So the assertion is no longer "this cannot happen"
    # but "when it happens the order is explicitly unresolved". The behaviour is proved in [SD]
    # against the real function; this pins the STATEMENT that makes it possible, because the defect
    # was a slice at the reader's index silently reading payload order as time.
    intra = []
    for entry in entries:
        per_line: dict = {}
        for rec in (entry.get("recs") or []):
            per_line.setdefault(rec[0], []).append(rec[2])
        for version, dates in per_line.items():
            if len(dates) != len(set(dates)):
                intra.append(f"{entry.get('id')} {version}")
    iv_src = js.split("const installedState", 1)[1].split("const paintInstalledControls", 1)[0]
    print(f"    same-line same-day groups in the live payload: {intra or 'none'}")
    check("UP9 a same-date sibling on the reader's line is excluded from the newer set",
          "const newer = recs.slice(0, index).filter((r) => !isTied(r));" in iv_src,
          iv_src[iv_src.find("const newer"):][:140])
    check("UP9b the tie is found by DATE and line, never by array position",
          "dateOf(r) === myDate && onMyLine(r)" in iv_src,
          "tie detection is not derived from the records' dates")
    check("UP9c and an unresolved order gets its own state rather than borrowing one",
          "'RELEASE ORDER NOT RECORDED'" in iv_src
          and "'RELEASE ORDER NOT RECORDED'" in js.split("const STATE_COPY", 1)[1][:900],
          "the state is missing from installedState or from STATE_COPY")

    payload_text = payload_match.group(1) if payload_match else ""
    longest = max((len(str(rec[5])) + len(str(rec[8]))
                   for e in entries for rec in (e.get("recs") or [])), default=0)
    check("UP10 no release carries long-form text into the payload", longest <= 96, f"longest={longest}")
    # `</SCRIPT>` closes this element as surely as `</script>`; the tokenizer does not care about
    # case, and vendor prose reaches these strings.
    check("UP11 nothing in the payload can close the script element that holds it",
          payload_text and "</" not in payload_text, "a raw end-tag opener survived into the payload")
    check("UP12 the neutraliser is not limited to one spelling of the tag",
          "replace: '</', '<\\/'" in PAGE.read_text(encoding="utf-8"),
          "the page still replaces only the exact string </script>")

    path_fn = js.split("const pathHtml", 1)[1].split("const installedHtml", 1)[0]
    step_fn = js.split("const stepHtml", 1)[1].split("const pathHtml", 1)[0]
    check("UP13 the path renderer re-runs no part of the decision it renders",
          "installedState(" not in path_fn and "update_decision" not in path_fn,
          "the renderer is deciding something instead of rendering what it was given")
    check("UP14 each release in a path shows the verdict its own record carries",
          "rec[5]" in step_fn and "rec[6]" in step_fn)
    check("UP15 no aggregate is computed across the releases in a path",
          "reduce(" not in path_fn and "score" not in path_fn.lower()
          and "average" not in path_fn.lower())
    # GitHub publishes nine changelog entries on one day. Explaining the tie on every one of them
    # printed the same disclaimer eight times and buried the releases it was explaining.
    check("UP17 a run of same-date releases is explained once, not once per release",
          "runOpeners" in path_fn and "steps[index - 1].tied" in path_fn
          and "if (showTie)" in step_fn
          and "patch-iv-tied" not in step_fn.split("if (showTie)", 1)[0],
          "the tie notice is still emitted per step")
    # The step renderer may READ step.tied -- but only to break the connector, never to print the
    # notice a second time. "step.tied is absent from stepHtml" stopped being a useful proxy the
    # moment a tied boundary needed its own class, so the statement itself is pinned instead.
    check("UP17b step.tied reaches the markup only as the connector-breaking class",
          step_fn.count("step.tied") == 1
          and "step.tied ? ' patch-iv-step--tied' : ''" in step_fn,
          f"{step_fn.count('step.tied')} uses of step.tied in stepHtml")
    # WCAG 2.5.3. Every one of these controls repeats per card, so each needs the product in its
    # accessible name -- and that name has to START from the words printed on the control, or voice
    # control cannot act on what the reader can see.
    names = re.findall(r"aria-label=\"([^\"$]*)\$\{", js)
    check("UP18 each repeated control names its product without dropping its visible label",
          'aria-label="Clear version for ' in js
          and 'aria-label="Clear your saved version' not in js,
          str(names[:4]))
    limit = re.search(r"const PATH_LIMIT = (\d+)", js)
    check("UP16 the visible path is bounded and says how many it did not show",
          bool(limit) and 8 <= int(limit.group(1)) <= 12 and "hidden" in path_fn,
          f"PATH_LIMIT={limit.group(1) if limit else None}")

    check("E4 unwatch reuses the shared watch control contract",
          'data-watch-product="${esc(entry.id)}"' in js)
    check("E5 the dashboard reuses the watchlist reader rather than re-validating ids",
          "readWatchlist()" in stack_block)
    check("E6 unknown stored ids simply have no card",
          ".filter(Boolean)" in stack_block)

    # The change event is dispatched SYNCHRONOUSLY. A listener that repaints by calling the
    # broadcasting helper re-enters itself until the stack overflows -- which is exactly what the
    # first version of this dashboard did on every unwatch.
    listener = stack_block.split("addEventListener('auxsays:watchlist-change'", 1)
    check("E7 the dashboard repaints without re-broadcasting the change event",
          len(listener) == 2 and "syncWatchControls()" not in listener[1],
          "the listener calls the broadcasting helper and will recurse")

    # ---------- SD: same-day releases inside one servicing line ----------
    # Windows 26H2 published 26300.9457 and 26300.9550 on the SAME DAY. `recs` is sorted by date
    # descending, so their relative order is whatever Liquid's stable sort left behind -- and
    # `installedState` used to slice at the reader's index, which turned that accident into advice.
    # These cases run the REAL function, because the defect was in what it returned, not in how it
    # was written: a source-text assertion passes with the bug restored.
    print("\n[SD] a shared publish date is not a release order")
    node = shutil.which("node")

    def states(cases):
        """Run the real installedState over each {recs, entry} case. Returns a list of results."""
        if not node:
            return None
        src = JS.read_text(encoding="utf-8")
        start = src.index("const PATH_LIMIT")
        end = src.index("const paintInstalledControls")
        probe = (src[start:end]
                 + "\nconst CASES = " + json.dumps(cases) + ";\n"
                 + "console.log(JSON.stringify(CASES.map((c) => {\n"
                 + "  const info = installedState(c.entry, c.product || { recs: c.recs });\n"
                 + "  return { state: info.state, pathKind: info.pathKind || '',\n"
                 + "           latest: info.latest ? [info.latest[0], info.latest[1]] : null,\n"
                 + "           latestScope: info.latestScope || '',\n"
                 + "           path: (info.path || []).map((s) => [s.rec[0], s.rec[1], !!s.tied]),\n"
                 + "           lines: (info.lines || []).map((l) => l.version) };\n"
                 + "})));\n")
        res = subprocess.run([node, "-e", probe], capture_output=True, text=True,
                             cwd=str(_REPO), timeout=120)
        if res.returncode != 0:
            raise AssertionError("node probe failed: " + (res.stderr or "")[-400:])
        return json.loads(res.stdout.strip().splitlines()[-1])

    def rec(version, build, date, beta=0, url=""):
        return [version, build, date, url or f"/u/{version}-{build}", beta, "", 1, 0, "", 0, ""]

    def ent(version, build, date):
        return {"v": version, "b": build, "d": date, "u": f"/u/{version}-{build}"}

    A1 = rec("26H2", "26300.9457", "2026-09-29")
    A2 = rec("26H2", "26300.9550", "2026-09-29")
    OLD = rec("25H2", "26200.9000", "2026-09-20")
    LATER_SAME_LINE = rec("26H2", "26300.9800", "2026-10-05")
    LATER_OTHER_LINE = rec("25H2", "26200.9999", "2026-10-05")
    # Same day, DIFFERENT line. Windows publishes across lines on one date all the time, and such a
    # record was never a step either -- but it is not an unordered sibling of the reader's release,
    # it is a parallel one. Scoping the tie to the reader's own line is what keeps the two apart.
    SAME_DAY_OTHER_LINE = rec("25H2", "26200.9001", "2026-09-29")

    # node runs the real function. Without it these semantics would be asserted by reading source,
    # which is exactly the kind of check that passes with the defect restored -- so its absence is a
    # FAILURE, not a skip.
    check("SD-0 a JavaScript runtime is available to exercise the real installedState", bool(node),
          "node not on PATH")
    if node:
        forward = [A1, A2, OLD]          # 9457 listed first
        reverse = [A2, A1, OLD]          # 9550 listed first -- the same corpus, sorted differently
        results = states([
            {"recs": forward, "entry": ent("26H2", "26300.9457", "2026-09-29")},   # 0
            {"recs": forward, "entry": ent("26H2", "26300.9550", "2026-09-29")},   # 1
            {"recs": reverse, "entry": ent("26H2", "26300.9457", "2026-09-29")},   # 2
            {"recs": reverse, "entry": ent("26H2", "26300.9550", "2026-09-29")},   # 3
            {"recs": [LATER_SAME_LINE, A1, A2, OLD],
             "entry": ent("26H2", "26300.9457", "2026-09-29")},                    # 4
            {"recs": [LATER_OTHER_LINE, A1, A2, OLD],
             "entry": ent("26H2", "26300.9457", "2026-09-29")},                    # 5
            {"recs": [A1, OLD], "entry": ent("26H2", "26300.9457", "2026-09-29")}, # 6 no sibling
            {"recs": [LATER_SAME_LINE, A1, OLD],
             "entry": ent("26H2", "26300.9457", "2026-09-29")},                    # 7 no sibling
            {"recs": [SAME_DAY_OTHER_LINE, A1, OLD],
             "entry": ent("26H2", "26300.9457", "2026-09-29")},                    # 8 cross-line tie
            {"recs": [rec("21.0.5", "", "2026-10-05"), rec("21.0.4", "", "2026-09-20", beta=1),
                      rec("21.0.3", "", "2026-09-10")],
             "entry": ent("21.0.4", "", "2026-09-20")},                            # 9 beta reader
        ])
        UNRESOLVED = "RELEASE ORDER NOT RECORDED"

        check("SD-B 26300.9457 installed: a same-day sibling is not a definite update target",
              results[0]["state"] == UNRESOLVED and results[0]["latest"] is None,
              f"{results[0]['state']!r} latest={results[0]['latest']!r}")
        check("SD-C 26300.9550 installed behaves identically",
              results[1]["state"] == UNRESOLVED and results[1]["latest"] is None,
              f"{results[1]['state']!r} latest={results[1]['latest']!r}")
        check("SD-D1 reversing the payload does not change either relationship",
              results[2]["state"] == results[0]["state"]
              and results[3]["state"] == results[1]["state"],
              f"forward={[results[0]['state'], results[1]['state']]} "
              f"reverse={[results[2]['state'], results[3]['state']]}")
        check("SD-D2 and neither order produces a target to move to",
              all(r["latest"] is None for r in results[:4]),
              str([r["latest"] for r in results[:4]]))
        # The set shown is the same set either way; only its print order follows the payload, and
        # nothing in the output claims that order means anything.
        check("SD-D3 the same sibling set is presented either way",
              sorted(s[1] for s in results[0]["path"]) == sorted(s[1] for s in results[2]["path"])
              == ["26300.9550"],
              f"{results[0]['path']} vs {results[2]['path']}")
        check("SD-D4 every sibling in that set is flagged as tied, in both orders",
              all(s[2] for s in results[0]["path"]) and all(s[2] for s in results[2]["path"]),
              f"{results[0]['path']} {results[2]['path']}")
        check("SD-G the tied set opens exactly one same-day notice",
              sum(1 for i, s in enumerate(results[0]["path"])
                  if s[2] and not (i > 0 and results[0]["path"][i - 1][2])) == 1,
              str(results[0]["path"]))
        check("SD-E a STRICTLY later build on the reader's line is still a definite update",
              results[4]["state"] == "UPDATE AVAILABLE"
              and results[4]["latest"] == ["26H2", "26300.9800"]
              and results[4]["latestScope"] == "line",
              f"{results[4]['state']!r} -> {results[4]['latest']!r}")
        check("SD-E2 and the same-day sibling is not a step on that path",
              [s[1] for s in results[4]["path"]] == ["26300.9800"], str(results[4]["path"]))
        check("SD-F a later build on ANOTHER servicing line is not a definite target",
              results[5]["state"] == "NEWER TRACKED VERSION EXISTS", results[5]["state"])
        check("SD-J1 with no sibling and nothing newer the reader is still CURRENT",
              results[6]["state"] == "CURRENT", results[6]["state"])
        check("SD-J2 with no sibling and a newer build the reader still gets the update",
              results[7]["state"] == "UPDATE AVAILABLE", results[7]["state"])
        check("SD-F2 a same-day release on ANOTHER line is a parallel sibling, not an unordered one",
              results[8]["state"] == "NEWER TRACKED VERSION EXISTS"
              and results[8]["pathKind"] != "tied", 
              f"{results[8]['state']!r} pathKind={results[8]['pathKind']!r}")
        check("SD-J3 a beta reader is still never pointed at a step",
              results[9]["state"] == "NEWER TRACKED VERSION EXISTS", results[9]["state"])

        # The REAL corpus, not a fixture: every same-line same-date group the payload actually
        # carries must resolve to the unresolved state for EVERY member, in BOTH payload orders.
        live_cases, live_labels = [], []
        for entry in entries:
            per_line: dict = {}
            for r in (entry.get("recs") or []):
                per_line.setdefault(r[0], []).append(r)
            for version, group in per_line.items():
                by_date: dict = {}
                for r in group:
                    by_date.setdefault(str(r[2] or ""), []).append(r)
                # Only a tie at the FRONTIER of its line is unorderable. Once a strictly newer
                # release exists in the same line, the tie stops mattering: whichever of the two
                # tied builds the reader is on, there is a later stable to move to, and naming it
                # is the right answer. Pinning every historical tie made this assertion a hostage
                # to ingestion -- origin/main 302a8c75 added
                # 2026-10-13-windows-11-26h2-26300-9711.md, a wholly legitimate record, and that
                # alone turned SD-A and SD-A2 red on main with no code change anywhere.
                newest_date = max(by_date.keys()) if by_date else ""
                for date, tied in by_date.items():
                    if len(tied) < 2 or date != newest_date:
                        continue
                    recs_all = list(entry.get("recs") or [])
                    # Permute ONLY the tied members, leaving every other record where the real
                    # payload puts it. Reversing the whole array would invert the date sort the
                    # payload guarantees, and then records genuinely older than the reader would sit
                    # above them -- a different bug, not this one.
                    slots = [i for i, r in enumerate(recs_all) if r in tied]
                    swapped = list(recs_all)
                    for slot, member in zip(slots, list(reversed([recs_all[i] for i in slots]))):
                        swapped[slot] = member
                    for member in tied:
                        who = {"v": member[0], "b": member[1], "d": member[2], "u": member[3]}
                        live_cases.append({"recs": recs_all, "entry": who})
                        live_labels.append(f"{entry.get('id')} {version} {member[1]} {date}")
                        live_cases.append({"recs": swapped, "entry": who})
                        live_labels.append(f"{entry.get('id')} {version} {member[1]} {date} (swapped)")
        # The count is PRINTED, so a corpus that stops carrying a tied group makes these two
        # assertions visibly vacuous instead of quietly so -- the fixtures above carry the semantics
        # either way, and the check count stays fixed so the governed manifest does not drift.
        print(f"    live same-line same-day member-evaluations: {len(live_cases)}"
              f" ({', '.join(sorted(set(l.split(' (')[0] for l in live_labels))[:4])})")
        live = states(live_cases)
        bad = [f"{live_labels[i]} -> {live[i]['state']}"
               for i in range(len(live)) if live[i]["state"] != UNRESOLVED]
        check("SD-A every live same-day sibling reports an unrecorded order, in both payload orders",
              not bad, "; ".join(bad[:4]))
        check("SD-A2 and none of them names a release to move to",
              all(r["latest"] is None for r in live),
              str([r["latest"] for r in live if r["latest"]][:3]))

        # K. The repair reads DATES. It must not have quietly grown a build comparator: "26300.9550
        # is bigger than 26300.9457" is version arithmetic, and AUXSAYS does not infer chronology
        # from build magnitude. (AUX-050 adds ONE bounded exception outside this body: in a
        # platform-split product a dotted version may VETO a confident claim, never create one; PS-K pins
        # where it may live.) Pinned on the function body, so a comparator anywhere else in the
        # file does not satisfy it and one added HERE cannot hide.
        iv_body = js.split("const installedState", 1)[1].split("const paintInstalledControls", 1)[0]
        arithmetic = [t for t in ("parseInt", "parseFloat", "localeCompare", "Number(r[1]",
                                  "r[1] >", "r[1] <", "split('.')", 'split(".")')
                      if t in iv_body]
        check("SD-K no build-number comparison or semver parsing decides the relationship",
              not arithmetic, str(arithmetic))

        # The steps list draws a continuous rule down its left edge. That rule IS a claim -- "this
        # follows that" -- so at a tied boundary it is cut. Scoped to the tied step only: every
        # other adjacency in the list is a real date order and keeps its connector.
        css_text = CSS.read_text(encoding="utf-8")
        # The RULE BLOCK, not a character window: a comment inside the rule must not be able to push
        # the declaration out of view and quietly turn this into a check that the selector exists.
        tied_rule = (css_text.split(".patch-iv-step--tied::after", 1)[1].split("}", 1)[0]
                     if ".patch-iv-step--tied::after" in css_text else "")
        check("SD-L the connector is broken at a tied boundary, and only there",
              "background: var(--bg-0" in tied_rule and "position: absolute" in tied_rule,
              "no tied-boundary rule, or it does not mask the connector")
        check("SD-L2 the mask follows the marker when the list reflows on a narrow screen",
              css_text.count(".patch-iv-step--tied::after") == 2
              and ".patch-iv-step--tied::after { left:" in css_text.split("@media (max-width: 640px)", 1)[1],
              "the narrow-screen offset is missing, so the mask would sit off the line")

    # ---------- PS: products that publish release notes per platform (AUX-050) ----------
    # Elgato documents some versions in separate Windows and macOS articles. Date order across them
    # is not an upgrade order: a Wave Link 3.2.10 reader (Windows notes) was told UPDATE AVAILABLE
    # to 2.0.9 (macOS notes, an older version published a week later). Run through the REAL
    # installedState with the product flag the payload carries.
    print("\n[PS] a release documented for another platform is never offered as an update")

    def prec(version, date, platform="", beta=0):
        return [version, "", date, f"/u/{version}", beta, "", 1, 0, "", 0, 1, platform, ""]

    def pent(version, date):
        return {"v": version, "b": "", "d": date, "u": f"/u/{version}"}

    def split(recs, flag=True):
        return {"recs": recs, "split": flag}

    WIN_3210 = prec("3.2.10", "2026-08-05", "windows")
    MAC_209 = prec("2.0.9", "2026-08-12", "macos")
    WIN_3211 = prec("3.2.11", "2026-08-20", "windows")
    WIN_LOWER_LATER = prec("3.2.1", "2026-08-25", "windows")
    WIN_ODD = prec("3.3 Preview", "2026-08-21", "windows")
    WIN_BETA = prec("3.3.0", "2026-08-22", "windows", beta=1)
    WIN_SAME_DAY = prec("3.2.10.1", "2026-08-05", "windows")
    WIN_EARLIER_HIGHER = prec("3.4", "2026-07-01", "windows")
    NEUTRAL_LATER = prec("3.3", "2026-08-21", "")
    PLAIN_A = prec("3.2.10", "2026-08-05", "")
    PLAIN_B = prec("2.0.9", "2026-08-12", "")
    MAC_OLD = prec("2.0.8", "2026-07-01", "macos")
    PLAIN_LATER_GREATER = prec("3.2.11", "2026-08-20", "")

    if node:
        r = states([
            {"product": split([MAC_209, WIN_3210]), "entry": pent("3.2.10", "2026-08-05")},           # 0
            {"product": split([MAC_209, WIN_3210]), "entry": pent("2.0.9", "2026-08-12")},            # 1
            {"product": split([WIN_3211, MAC_209, WIN_3210]), "entry": pent("3.2.10", "2026-08-05")}, # 2
            {"product": split([WIN_LOWER_LATER, WIN_3210]), "entry": pent("3.2.10", "2026-08-05")},   # 3
            {"product": split([NEUTRAL_LATER, WIN_3210]), "entry": pent("3.2.10", "2026-08-05")},     # 4
            {"product": split([WIN_3211, PLAIN_A]), "entry": pent("3.2.10", "2026-08-05")},           # 5
            {"product": split([WIN_ODD, WIN_3210]), "entry": pent("3.2.10", "2026-08-05")},           # 6
            {"product": split([WIN_SAME_DAY, WIN_3210]), "entry": pent("3.2.10", "2026-08-05")},      # 7
            {"product": split([PLAIN_B, PLAIN_A]), "entry": pent("3.2.10", "2026-08-05")},            # 8
            {"product": split([PLAIN_B, PLAIN_A], flag=False),
             "entry": pent("3.2.10", "2026-08-05")},                                                    # 9
            {"product": split([MAC_209, WIN_3210, MAC_OLD]), "entry": pent("2.0.9", "2026-08-12")},   # 10
            {"product": split([MAC_209, MAC_OLD]), "entry": pent("2.0.9", "2026-08-12")},             # 11
            {"product": split([WIN_BETA, WIN_3210]), "entry": pent("3.2.10", "2026-08-05")},          # 12
            {"product": split([WIN_3210, WIN_EARLIER_HIGHER]),
             "entry": pent("3.2.10", "2026-08-05")},                                                    # 13
            {"product": split([MAC_209, WIN_3210]), "entry": pent("1.0", "2020-01-01")},              # 14
            {"product": split([PLAIN_LATER_GREATER, PLAIN_A]), "entry": pent("3.2.10", "2026-08-05")}, # 15
        ])
        unknown = "PLATFORM APPLICABILITY UNKNOWN"

        def is_unknown(res):
            return res["state"] == unknown and res["latest"] is None and res["pathKind"] == ""

        check("PS-1 Windows 3.2.10 vs a LATER-dated macOS 2.0.9: no update, no target", is_unknown(r[0]), str(r[0]))
        check("PS-2 macOS 2.0.9 vs a HIGHER Windows 3.2.10: not CURRENT either", is_unknown(r[1]), str(r[1]))
        check("PS-3 a later, greater, stable same-platform release is UPDATE AVAILABLE, for that platform",
              r[2]["state"] == "UPDATE AVAILABLE" and r[2]["latest"] == ["3.2.11", ""]
              and r[2]["latestScope"] == "platform", str(r[2]))
        check("PS-4 a later same-platform release with a LOWER version is no update", is_unknown(r[3]), str(r[3]))
        check("PS-5 a later release of UNKNOWN platform is not assumed to apply", is_unknown(r[4]), str(r[4]))
        # Both halves: a labelled later release, and an UNLABELLED later, greater one -- the case only
        # the "unlabelled reader" rule stops, since two unknown scopes are not one known platform.
        check("PS-6 an UNLABELLED installed release compares with nothing",
              is_unknown(r[5]) and is_unknown(r[15]), f"{r[5]} | {r[15]}")
        check("PS-7 an unorderable version never becomes confident advice", is_unknown(r[6]), str(r[6]))
        check("PS-8 a same-day same-platform release keeps the unrecorded-order state",
              r[7]["state"] == "RELEASE ORDER NOT RECORDED" and r[7]["latest"] is None, str(r[7]))
        check("PS-9 the product flag engages BEFORE any record is labelled",
              is_unknown(r[8]) and r[9]["state"] == "UPDATE AVAILABLE",
              f"flagged={r[8]['state']} unflagged={r[9]['state']}")
        check("PS-10 the newest and highest on the reader's platform is CURRENT, scoped to that platform",
              r[11]["state"] == "CURRENT" and r[11]["latest"] == ["2.0.9", ""]
              and r[11]["latestScope"] == "platform", str(r[11]))
        check("PS-11 ...but not while a higher version on another platform is tracked", is_unknown(r[10]), str(r[10]))
        check("PS-12 a stable reader whose only later same-platform release is a beta: newer, no update",
              r[12]["state"] == "NEWER TRACKED VERSION EXISTS" and r[12]["pathKind"] == "", str(r[12]))
        check("PS-13 an EARLIER same-platform release with a HIGHER version contradicts the order",
              is_unknown(r[13]), str(r[13]))
        check("PS-14 a release older than the tracked window offers no other platform's record",
              is_unknown(r[14]), str(r[14]))

        # Unaffected products: the same shapes WITHOUT any platform data keep today's answers --
        # OBS (date order), and DaVinci (a newer stable above a beta is still the update).
        obs = states([
            {"recs": [prec("32.2.2", "2026-08-14"), prec("32.1.2", "2026-04-21")],
             "entry": pent("32.1.2", "2026-04-21")},
            {"recs": [prec("32.2.2", "2026-08-14"), prec("32.1.2", "2026-04-21")],
             "entry": pent("32.2.2", "2026-08-14")},
            {"recs": [prec("21.1", "2026-05-01"), prec("21 Public Beta 1", "2026-04-15", beta=1),
                      prec("20.2", "2026-01-10")], "entry": pent("20.2", "2026-01-10")},
        ])
        check("PS-15 unpartitioned products keep UPDATE AVAILABLE and CURRENT exactly as before",
              obs[0]["state"] == "UPDATE AVAILABLE" and obs[0]["latest"] == ["32.2.2", ""]
              and obs[1]["state"] == "CURRENT"
              and obs[2]["state"] == "UPDATE AVAILABLE" and obs[2]["latest"] == ["21.1", ""], str(obs))

    # The payload carries the flag and each record's platform. Rendered from the REAL page with
    # labelled copies of the real Wave Link records, so it holds before and after the live relabel.
    import copy
    labelled = copy.deepcopy(records)
    for rec_fm in labelled:
        if rec_fm.get("product_id") == "elgato-wave-link":
            v = str(rec_fm.get("update_version") or "")
            rec_fm["official_notes_platform"] = "macos" if v == "2.0.9" else "windows"
    _ok, html2 = render_page(labelled, products)
    m2 = re.search(r'<script type="application/json" id="patch-stack-data">(.*?)</script>', html2, re.S)
    entries2 = json.loads(m2.group(1)) if m2 else []
    wave = next((e for e in entries2 if e.get("id") == "elgato-wave-link"), {})
    obs_entry = next((e for e in entries2 if e.get("id") == "obs-studio"), {})
    fourk = next((e for e in entries2 if e.get("id") == "elgato-4k-capture-utility"), {})
    plats = {rec[0]: rec[11] for rec in wave.get("recs", []) if isinstance(rec, list) and len(rec) == REC_WIDTH}
    # Scoped to products with DOCUMENTED per-platform notes: Elgato 4K Capture Utility has none, so
    # it is not swept in by its vendor.
    check("PS-16 the payload flags documented per-platform products, and only them",
          wave.get("split") is True and obs_entry.get("split") is False and fourk.get("split") is False,
          f"wave={wave.get('split')!r} obs={obs_entry.get('split')!r} 4k={fourk.get('split')!r}")
    check("PS-17 every Wave Link record carries whose notes it holds in rec[11]",
          plats.get("3.2.10") == "windows" and plats.get("2.0.9") == "macos", str(plats))
    def render_card(entry, installed):
        """The real cardHtml (with its installed-version panel) through node, or None without node."""
        if not node:
            return None
        src = JS.read_text(encoding="utf-8")
        installed_block = src[src.index("const INSTALLED_KEY"):src.index("const paintInstalledControls")]
        stack_block = src[src.index("    const esc = (value)"):src.index("    const renderStack = () => {")]
        probe = ("const store = " + json.dumps({"auxsays.installedVersions.v1": json.dumps(installed)}) + ";\n"
                 "const window = { localStorage: { getItem: (k) => (k in store ? store[k] : null),"
                 " setItem: (k, v) => { store[k] = v; } } };\n"
                 "const document = { dispatchEvent() {} };\n"
                 "class CustomEvent { constructor(t, o) { this.type = t; this.detail = o && o.detail; } }\n"
                 "const PRODUCT_ID_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;\n"
                 + installed_block + "\n" + stack_block + "\n"
                 + "console.log(JSON.stringify(cardHtml(" + json.dumps(entry) + ", '')));\n")
        # A file, not `node -e`: the probe carries two slices of the shipped script, which is longer
        # than a Windows command line allows.
        with tempfile.TemporaryDirectory() as td:
            probe_path = Path(td) / "card_probe.js"
            probe_path.write_text(probe, encoding="utf-8")
            res = subprocess.run([node, str(probe_path)], capture_output=True, text=True,
                                 encoding="utf-8", cwd=str(_REPO), timeout=120)
        if res.returncode != 0:
            raise AssertionError("card probe failed: " + (res.stderr or "")[-400:])
        return json.loads(res.stdout.strip().splitlines()[-1])

    card_entry = dict(wave, recs=[prec("3.2.11", "2026-08-20", "windows"), prec("2.0.9", "2026-08-12", "macos"),
                                  prec("3.2.10", "2026-08-05", "windows")],
                      href="/updates/elgato/elgato-wave-link/3-2-11/", ver="3.2.11", plat="windows")
    html_card = render_card(card_entry, {"elgato-wave-link": pent("3.2.10", "2026-08-05")})
    check("PS-18 the rendered card names its latest record's notes platform",
          html_card is not None and 'patch-stack-card__notes-scope">Windows release notes</span>' in html_card,
          (html_card or "node unavailable")[:240])
    check("PS-19 a platform-scoped target is labelled by its platform, not as the newest tracked",
          html_card is not None and "<dt>Latest Windows release notes</dt>" in html_card
          and "UPDATE AVAILABLE" in html_card, (html_card or "")[:400])
    scoped_card = render_card(dict(card_entry, verdict="WAIT", scope="if you use macOS 27.2", rank=1), {})
    check("PS-21 a card prints its verdict WITH its scope (review 1, D1)",
          scoped_card is not None and '>WAIT</span> <span class="patch-verdict-scope">if you use macOS 27.2</span>'
          in scoped_card, (scoped_card or "node unavailable")[:300])
    step_fn = js.split("const stepHtml", 1)[1].split("const pathHtml", 1)[0]
    attention_fn = js.split("const attentionOf", 1)[1].split("const esc", 1)[0]
    check("PS-22 every upgrade-path step and every attention reason prints the scope with the verdict",
          "verdictHtml(rec[5], rec[12], rec[6])" in step_fn
          and "scopedVerdict(entry.verdict, entry.scope)" in attention_fn
          and "${esc(rec[5])}" not in step_fn, step_fn[:200])
    unknown_card = render_card(dict(card_entry, recs=[prec("2.0.9", "2026-08-12", "macos"),
                                                      prec("3.2.10", "2026-08-05", "windows")]),
                               {"elgato-wave-link": pent("3.2.10", "2026-08-05")})
    check("PS-20 PLATFORM APPLICABILITY UNKNOWN renders its sentence and no target row",
          unknown_card is not None and "PLATFORM APPLICABILITY UNKNOWN" in unknown_card
          and "cannot confirm a newer applicable update" in unknown_card and "<dt>Latest" not in unknown_card,
          (unknown_card or "")[:400])

    if node:
        both = states([
            # 0 a later, greater release for BOTH platforms is an update for a Windows reader
            {"product": split([prec("3.3", "2026-09-01", "windows_macos"), WIN_3210]),
             "entry": pent("3.2.10", "2026-08-05")},
            # 1 a both-platforms reader is not told a Windows-only release supersedes their notes
            {"product": split([prec("7.7", "2026-10-01", "windows"), prec("7.6", "2026-09-22", "windows_macos")]),
             "entry": pent("7.6", "2026-09-22")},
            # 2 ...but a later, greater both-platforms release is their update
            {"product": split([prec("7.7", "2026-10-01", "windows_macos"), prec("7.6", "2026-09-22", "windows_macos")]),
             "entry": pent("7.6", "2026-09-22")},
            # 3 an UNFLAGGED product whose records carry labels keeps the date-only answer
            {"product": split([MAC_209, WIN_3210], flag=False), "entry": pent("3.2.10", "2026-08-05")},
            # 4 a same-day sibling does not block a strictly later, greater update on the platform
            {"product": split([WIN_3211, WIN_SAME_DAY, WIN_3210]), "entry": pent("3.2.10", "2026-08-05")},
        ])
        check("PS-21 notes for both platforms apply to a single-platform reader, not the reverse",
              both[0]["state"] == "UPDATE AVAILABLE" and both[0]["latest"] == ["3.3", ""]
              and both[1]["state"] == "PLATFORM APPLICABILITY UNKNOWN"
              and both[2]["state"] == "UPDATE AVAILABLE" and both[2]["latest"] == ["7.7", ""], str(both[:3]))
        check("PS-22 only the catalogue flag engages the platform rules: labels alone change nothing",
              both[3]["state"] == "UPDATE AVAILABLE" and both[3]["latest"] == ["2.0.9", ""], str(both[3]))
        check("PS-23 a same-day sibling does not block a strictly later same-platform update",
              both[4]["state"] == "UPDATE AVAILABLE" and both[4]["latest"] == ["3.2.11", ""], str(both[4]))

    # SD-K, amended rather than worked around: version magnitude is consulted ONLY inside
    # platformScopedState, and only to withhold a claim (PS-4, PS-7, PS-11, PS-13 prove the direction).
    # installedState itself still never parses a version.
    scoped_body = js.split("const platformScopedState", 1)[1].split("const installedState", 1)[0]
    installed_body = js.split("const installedState", 1)[1].split("const paintInstalledControls", 1)[0]
    check("PS-K version order lives only in the platform-split branch, never in installedState",
          "versionOrder" in scoped_body and "versionOrder" not in installed_body, "")

    # ---------- CL: the date on a card is a capture date, not an evidence check (AUX-084) ----------
    # The payload's `checked` is the record's evidence_last_checked: when its newest ACCEPTED report
    # was captured. The card printed it as "Evidence checked <date>", so a live Windows build whose
    # collection ran on Nov 5 read "Evidence checked Sep 06, 2026". The patch page already calls this
    # date "Newest accepted report captured" (AUX-057); the card now uses the same words, and prints
    # them only where it counts a report, since the words claim one was captured. Run through the
    # REAL cardHtml, because a label is only proven by what the renderer emits.
    print("\n[CL] My Patch Stack names the date for what it is")
    cl_base = dict(obs_entry or card_entry, href="/updates/obs-project/obs-studio/32-1-2/", ver="32.1.2",
                   recs=[], ev="Live consensus", mon="MONITORING ACTIVE", checked="Sep 06, 2026")
    cl_counted = render_card(dict(cl_base, n=36), {})
    check("CL1 a card that counts reports names the date as the newest accepted report's capture",
          cl_counted is not None
          and "<li>Newest accepted report captured: Sep 06, 2026</li>" in cl_counted,
          (cl_counted or "node unavailable")[:400])
    check("CL2 the retired 'Evidence checked' label is gone from the card and from the script",
          cl_counted is not None and "Evidence checked" not in cl_counted and "Evidence checked" not in js,
          "still present")
    cl_zero = render_card(dict(cl_base, n=0), {})
    check("CL3 a card that counts no report prints no capture date",
          cl_zero is not None and "Newest accepted report captured" not in cl_zero
          and "<li>0 confirmed reports</li>" in cl_zero, (cl_zero or "node unavailable")[:400])

    # ---------- AD: the reader can always add (and drop) products on this page ----------
    # The owner's report: "you select once and the interface changes and you can't add anymore". The
    # only chooser sat inside the empty state, which hides as soon as one product is watched. These
    # run the SHIPPED script over the RENDERED page (run_stack_dom), so what is proven is what a
    # reader's browser would do, not what a slice of helpers returns.
    print("\n[AD] the chooser outlives the first pick")
    cat_ids = [e["id"] for e in entries if e.get("id")]
    first, second, third = (cat_ids + ["", "", ""])[:3]
    names = {e["id"]: str(e.get("name") or e["id"]) for e in entries if e.get("id")}
    ad = None
    ad_error = ""
    try:
        ad = run_stack_dom(html, [
            # 0: one watched; add a second from the panel, then drop it again (keyboard: focus moves)
            {"watch": [first], "track": second,
             "steps": [["click", "add", second], ["click", "add", second]]},
            # 1: nothing watched; first pick from the empty state, then drop it from the add panel
            {"watch": [], "track": second,
             "steps": [["click", "empty", second], ["click", "add", second]]},
            # 2: Safari pointer: a click does not focus the button. First pick, then a second add.
            {"watch": [], "track": third,
             "steps": [["click-nofocus", "empty", second], ["click-nofocus", "add", third]]},
            # 3: focus on an add tag, then a render that is not about the tags (a saved version)
            {"watch": [first], "track": second,
             "steps": [["focus", "add", second], ["installed", "", ""]]},
            # 4: Safari: focus sits on a card's control, then a pointer pick on an add tag re-renders the card
            {"watch": [first], "track": second,
             "steps": [["focus-card", first, ""], ["click-nofocus", "add", second]]},
        ])
    except AssertionError as exc:
        ad_error = str(exc)
    errors = [r.get("error") for r in (ad or []) if r.get("error")]
    check("AD0 the shipped script runs over the rendered page under node",
          ad is not None and not errors and len(cat_ids) >= 3,
          (ad_error or "; ".join(errors) or "node not on PATH")[:500])

    # Per scenario and step: a scenario that stops early (its tag was missing) still reports the
    # states it reached, so one broken path does not hide whether the others work.
    def st(scenario: int, step: int) -> dict:
        states = ad[scenario]["states"] if ad is not None and scenario < len(ad) else []
        return states[step] if step < len(states) else {}

    def tag_ids(tags) -> list:
        return [t[0] for t in tags or []]

    def pressed(tags) -> list:
        return [t[0] for t in tags or [] if t[1] == "true" and t[3]]

    def brief(state: dict) -> str:
        return json.dumps({k: (len(v) if isinstance(v, list) and k.endswith("Tags") else v)
                           for k, v in state.items()})[:400]

    on_tag = lambda where: {"product": second, "same": True, "tag": "button", "where": where,  # noqa: E731
                            "attached": True, "visible": True}
    one = st(0, 0)
    check("AD1 with one product watched the add panel is visible and lists every tracked product",
          one.get("addVisible") is True and one.get("addTagsVisible") is True
          and sorted(tag_ids(one.get("addTags"))) == sorted(cat_ids)
          and len(tag_ids(one.get("addTags"))) == len(set(tag_ids(one.get("addTags"))))
          and one.get("emptyVisible") is False, brief(one))
    check("AD2 the watched product's tag reads as pressed (aria-pressed and the watched style), and only it",
          pressed(one.get("addTags")) == [first], str(pressed(one.get("addTags"))))
    added = st(0, 1)
    check("AD3 selecting an unwatched tag adds it: the stack goes 1 -> 2 and the panel stays",
          added.get("stored") == sorted([first, second]) and added.get("count") == "2"
          and sorted(added.get("cards") or []) == sorted([first, second])
          and added.get("addVisible") is True and sorted(tag_ids(added.get("addTags"))) == sorted(cat_ids)
          and sorted(pressed(added.get("addTags"))) == sorted([first, second]), brief(added))
    check("AD4 keyboard focus stays on the very tag the reader used (it is repainted, never replaced)",
          added.get("focus") == on_tag("add"), str(added.get("focus")))
    dropped = st(0, 2)
    check("AD5 selecting a pressed tag removes it: back to 1, the panel and the focus stay",
          dropped.get("stored") == [first] and dropped.get("count") == "1"
          and dropped.get("cards") == [first] and dropped.get("addVisible") is True
          and pressed(dropped.get("addTags")) == [first] and dropped.get("focus") == on_tag("add"),
          brief(dropped))
    zero = st(1, 0)
    check("AD6 with nothing watched the empty-state chooser lists every product and the add panel is not shown",
          zero.get("emptyVisible") is True and sorted(tag_ids(zero.get("emptyTags"))) == sorted(cat_ids)
          and zero.get("addVisible") is False and not pressed(zero.get("emptyTags")), brief(zero))
    picked = st(1, 1)
    moved_focus = {"product": second, "same": False, "tag": "button", "where": "add", "attached": True, "visible": True}
    check("AD7 the first pick from the empty state watches it, opens the stack and moves focus to that product's add tag",
          picked.get("stored") == [second] and picked.get("count") == "1" and picked.get("emptyVisible") is False
          and picked.get("addVisible") is True and sorted(tag_ids(picked.get("addTags"))) == sorted(cat_ids)
          and picked.get("focus") == moved_focus, brief(picked))
    emptied = st(1, 2)
    check("AD8 dropping the last product returns to the empty state with focus on that product's tag there",
          emptied.get("stored") == [] and emptied.get("emptyVisible") is True and emptied.get("addVisible") is False
          and sorted(tag_ids(emptied.get("emptyTags"))) == sorted(cat_ids)
          and emptied.get("focus") == dict(moved_focus, where="empty"), str(emptied.get("focus")))
    # The order is judged in node with String#localeCompare -- the page's own collation -- so a
    # catalogue name with accents or punctuation cannot turn this red while the code is right.
    check("AD9 both lists are the same list (products, labels, order), ordered patches first, then by name",
          bool(zero.get("emptyTags")) and [t[:1] + t[2:3] for t in zero.get("emptyTags") or []]
          == [t[:1] + t[2:3] for t in one.get("addTags") or []]
          and (zero.get("orderOk") or {}).get("empty") is True and (one.get("orderOk") or {}).get("add") is True,
          str(tag_ids(one.get("addTags"))[:6]) + " " + str(one.get("orderOk")))
    render_body = js.split("    const renderStack = () => {", 1)[1].split("    // Since your last visit", 1)[0]
    stack_js = js.split("const stackNode = document.getElementById('patch-stack-data')", 1)[1] \
        .split("// THE PAGED FEED'S CATALOGUE", 1)[0]
    tpl = PAGE.read_text(encoding="utf-8")
    # The stack body section itself, by balanced <section> tags: a panel after its </section> is out.
    stack_body = ""
    body_open = re.search(r"<section[^>]*\bdata-stack-body\b[^>]*>", tpl)
    if body_open:
        depth, pos = 1, body_open.end()
        for tag_m in re.finditer(r"<section\b|</section>", tpl[pos:]):
            depth += 1 if tag_m.group(0) == "<section" else -1
            if depth == 0:
                stack_body = tpl[pos:pos + tag_m.start()]
                break
    check("AD10 one helper draws both lists, and the add panel sits inside the stack body after Everything you watch",
          "chooserTags.innerHTML = chooserHtml(catalogue)" in render_body
          and "addTags.innerHTML = chooserHtml(catalogue)" in render_body
          and 'class="patch-watch-tag' not in render_body
          and len(re.findall(r'<button[^`]*class="patch-watch-tag[$"]', stack_js)) == 1
          and "data-stack-all-grid" in stack_body and "data-stack-add-tags" in stack_body
          and stack_body.index("data-stack-all-grid") < stack_body.index("data-stack-add-tags"),
          stack_body[-300:] or "no data-stack-body section")

    # Pressed must read as pressed in every theme. The watched look is the existing tag style; the
    # filled mark is its non-colour-alone cue, so it needs 3:1 against the panel it sits on: the
    # theme's card colour, a translucent one composited over every colour of the page ground.
    def _rgb(text: str) -> tuple:
        text = text.strip()
        if text.startswith("#"):
            return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5)) + (1.0,)
        parts = [x.strip() for x in text[text.index("(") + 1:text.rindex(")")].split(",")]
        return (int(parts[0]), int(parts[1]), int(parts[2]), float(parts[3]) if len(parts) > 3 else 1.0)

    def _over(top: tuple, under: tuple) -> tuple:
        a = top[3]
        return tuple(top[i] * a + under[i] * (1 - a) for i in range(3)) + (1.0,)

    def _lum(c: tuple) -> float:
        lin = [(v / 255) / 12.92 if v / 255 <= 0.03928 else (((v / 255) + 0.055) / 1.055) ** 2.4 for v in c[:3]]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    def _contrast(a: tuple, b: tuple) -> float:
        hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    colour_re = r"#[0-9a-fA-F]{6}\b|rgba?\([^)]*\)"
    themes_css = (AUX / "assets" / "css" / "aux-themes.css").read_text(encoding="utf-8")
    root_block = css.split(":root {", 1)[1].split("}", 1)[0] if ":root {" in css else ""
    panel_rule = re.search(r"\n\.panel \{([^}]*)\}", css)
    weak, measured = [], {}
    for theme in ("default", "dune", "aurora", "tide", "manga-dark", "manga"):
        if theme == "default":
            block = root_block
        else:
            parts = themes_css.split(f'html[data-theme="{theme}"] {{', 1)
            block = parts[1].split("}", 1)[0] if len(parts) == 2 else ""
        acc = re.search(r"--accent-1:\s*(#[0-9a-fA-F]{6})", block)
        bg0 = re.search(r"--bg-0:\s*(#[0-9a-fA-F]{6})", block)
        if theme == "default":
            deep2 = re.search(r"--deep2-rgb:\s*([0-9, ]+);", block)
            card_src = (panel_rule.group(1) if panel_rule else "").replace(
                "var(--deep2-rgb)", deep2.group(1) if deep2 else "x")
            card_src = card_src.split("background:", 1)[1].split(";", 1)[0] if "background:" in card_src else ""
            ground_src = ""
        else:
            card_m = re.search(r"--t-card:\s*([^;]+);", block)
            ground_m = re.search(r"--t-ground:\s*([^;]+);", block)
            card_src = card_m.group(1) if card_m else ""
            ground_src = ground_m.group(1) if ground_m else ""
        if not (acc and bg0 and card_src and "--gold-rgb:" in (block if theme != "default" else root_block)):
            weak.append(f"{theme}: tokens missing")
            continue
        base = _rgb(bg0.group(1))
        grounds = [base] + [_over(_rgb(c), base) for c in re.findall(colour_re, ground_src)]
        cards = [_rgb(c) for c in re.findall(colour_re, card_src)]
        if not cards:
            weak.append(f"{theme}: no card colour")
            continue
        worst = min(_contrast(_rgb(acc.group(1)), _over(card, g)) for card in cards for g in grounds)
        measured[theme] = round(worst, 2)
        if worst < 3:
            weak.append(f"{theme}: {worst:.2f}")
    check("AD11 a pressed tag is styled, and its filled mark clears 3:1 on the panel in the default and all five themes",
          re.search(r"\.patch-watch-tag\.is-watching\s*\{[^}]*background", css) is not None
          and re.search(r"\.patch-watch-tag\.is-watching \.patch-watch-tag__mark\s*\{[^}]*background:\s*var\(--accent-1\)", css)
          is not None and not weak and len(measured) == 6, str(weak or measured))

    # The owner's real flow is several picks in a row. Each add puts a card ABOVE the add panel.
    check("AD12 adding or dropping from the add panel leaves that tag where it was on screen",
          one.get("trackedTop") is not None
          and added.get("trackedTop") == one.get("trackedTop") == dropped.get("trackedTop")
          and (added.get("scrollY") or 0) >= 200 and dropped.get("scrollY") == 0,
          f"tops {one.get('trackedTop')}/{added.get('trackedTop')}/{dropped.get('trackedTop')}"
          f" scroll {added.get('scrollY')}/{dropped.get('scrollY')}")
    # Centred: measured in Edge, 'nearest' left the tag flush on the bottom edge, the list below the fold.
    check("AD13 the first pick and the last drop bring that product's visible tag into view, centred",
          picked.get("scrolledIntoView") == [f"{second}@add:center"]
          and emptied.get("scrolledIntoView") == [f"{second}@add:center", f"{second}@empty:center"],
          f"{picked.get('scrolledIntoView')} / {emptied.get('scrolledIntoView')}")
    sp0, sp1, sp2 = st(2, 0), st(2, 1), st(2, 2)
    check("AD14 a pointer pick that does not focus the tag (Safari) still keeps the list in view and steals no focus",
          sp1.get("stored") == [second] and sp1.get("scrolledIntoView") == [f"{second}@add:center"]
          and sp2.get("stored") == sorted([second, third]) and sp2.get("count") == "2"
          and sp2.get("trackedTop") == sp1.get("trackedTop") is not None and (sp2.get("scrollY") or 0) >= 200
          and all((x.get("focus") or {}).get("where") == "body" for x in (sp0, sp1, sp2)),
          f"{brief(sp1)} || {brief(sp2)}")
    iv0, iv_focused, iv_rendered = st(3, 0), st(3, 1), st(3, 2)
    check("AD15 a render that is not about the tags (a saved-version change) leaves focus on the same tag",
          iv_focused.get("focus") == on_tag("add") and iv_rendered.get("focus") == on_tag("add"),
          str(iv_rendered.get("focus")))
    check("AD16 the live region names the product added or removed",
          added.get("live") == f"{names.get(second)} added to your stack."
          and dropped.get("live") == f"{names.get(second)} removed from your stack."
          and picked.get("live") == f"{names.get(second)} added to your stack."
          and emptied.get("live") == f"{names.get(second)} removed from your stack."
          and iv0.get("live") == "" and iv_rendered.get("live") == "",
          f"{added.get('live')!r} / {dropped.get('live')!r} / {iv_rendered.get('live')!r}")
    # Every pick now writes to the live region, so it must really be screen-reader-only: its class
    # (`visually-hidden`) had no rule anywhere, and in Edge each status printed in the hero.
    live_rule = re.search(r"\.patch-stack-live\s*\{([^}]*)\}", css)
    live_decl = live_rule.group(1) if live_rule else ""
    check("AD18 the live region is hidden from sight but not from screen readers",
          'class="patch-stack-live' in tpl and "position: absolute" in live_decl and "overflow: hidden" in live_decl
          and "clip" in live_decl and "width: 1px" in live_decl and "height: 1px" in live_decl
          and "display: none" not in live_decl and "visibility: hidden" not in live_decl,
          live_decl[:200] or "no .patch-stack-live rule")
    card_focus, card_after = st(4, 1), st(4, 2)
    check("AD17 a pick on a tag that re-renders the card focus was on still rescues that focus to a heading",
          (card_focus.get("focus") or {}).get("where") == "other" and (card_focus.get("focus") or {}).get("same") is True
          and card_after.get("stored") == sorted([first, second])
          and (card_after.get("focus") or {}).get("tag") == "h2"
          and (card_after.get("focus") or {}).get("attached") is True
          and (card_after.get("focus") or {}).get("visible") is True,
          f"{card_focus.get('focus')} -> {card_after.get('focus')}")

    print()
    print("=" * 78)
    print(f"Results: {_PASS}/{_PASS + _FAIL} passed, {_FAIL} failed")
    for e in _ERRORS:
        print(f"  - {e}")
    print("=" * 78)
    return 1 if _FAIL else 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        raise SystemExit(2)
