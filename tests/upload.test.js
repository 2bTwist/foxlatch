// The upload action in page.js, through pageScript as background.js injects
// it, against the same minimal DOM page.test.js uses (copied: that file is
// frozen), with a fake DataTransfer and File. Whether a real page (React's
// change handler on a hidden input) takes the files is checked live.
// Run: node --test tests/upload.test.js

const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const { pageScript } = require('../extension/page.js');

const scriptPageScript = pageScript; // page() below takes a scripts option it never uses here

/* ---------- a minimal DOM (from page.test.js) ---------- */

// Compound selectors: tag or *, [attr], [attr=value], .class, :not(...), :disabled.
// innerText joins an element's own text and its children's with spaces: no
// layout, so no tabs between table cells or newlines between blocks, which
// read clean()s away; real tables and blocks are checked live.
function compound(el, sel) {
  let rest = sel.trim();
  const tag = /^([a-z][a-z0-9]*|\*)/i.exec(rest);
  if (tag) {
    if (tag[1] !== '*' && el.tagName.toLowerCase() !== tag[1].toLowerCase()) return false;
    rest = rest.slice(tag[0].length);
  }
  while (rest) {
    let m;
    if ((m = /^\[([\w-]+)(?:=("[^"]*"|[^\]]*))?\]/.exec(rest))) {
      const v = el.getAttribute(m[1]);
      if (v === null || (m[2] !== undefined && v !== m[2].replace(/^"(.*)"$/, '$1'))) return false;
    } else if ((m = /^:not\(([^()]*)\)/.exec(rest))) {
      if (compound(el, m[1])) return false;
    } else if ((m = /^:disabled/.exec(rest))) {
      if (!el.disabled) return false;
    } else if ((m = /^\.([\w-]+)/.exec(rest))) {
      if (!el.className.split(/\s+/).includes(m[1])) return false;
    } else {
      throw new SyntaxError(`'${sel}' is not a valid selector`);
    }
    rest = rest.slice(m[0].length);
  }
  return true;
}

// Tags laid out inline by default; every other element is a block.
const INLINE = new Set(['span', 'a', 'b', 'strong', 'em', 'i', 'code', 'label', 'button', 'input', 'select', 'textarea', 'img']);
let nextTop = 0;
class El {
  constructor(tag, { attrs = {}, text = '', rect, style, ...props } = {}) {
    this.tagName = tag.toUpperCase();
    this.attrs = { ...attrs };
    this.text = text;
    this.children = [];
    this.parent = null;
    this.rect = rect ?? { left: 10, top: (nextTop = (nextTop + 40) % 900), width: 100, height: 30 };
    this.style = { visibility: 'visible', display: INLINE.has(tag) ? 'inline' : 'block', opacity: '1', ...style };
    this.events = [];
    this.disabled = false;
    this.className = attrs.class ?? '';
    this.id = attrs.id ?? '';
    if (tag === 'input') this.type = attrs.type ?? 'text';
    Object.assign(this, props);
  }

  append(child) { child.parent = this; this.children.push(child); return child; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this); this.parent = null; }
  getAttribute(name) { return Object.hasOwn(this.attrs, name) ? String(this.attrs[name]) : null; }
  getRootNode() { let n = this; while (n.parent) n = n.parent; return n; }
  get isConnected() { return Boolean(this.getRootNode().isDocument); }
  contains(other) { for (let n = other; n; n = n.parent) if (n === this) return true; return false; }
  matches(sel) { return sel.split(',').some((c) => compound(this, c)); }
  closest(sel) { for (let n = this; n?.matches; n = n.parent) if (n.matches(sel)) return n; return null; }
  // A NodeList, as a real page returns: iterable and indexed, no array methods.
  querySelectorAll(sel) {
    const out = [];
    const walk = (n) => { for (const c of n.children) { if (sel === '*' || c.matches(sel)) out.push(c); walk(c); } };
    walk(this);
    return new NodeList(out);
  }
  getBoundingClientRect() { const r = this.rect; return { ...r, right: r.left + r.width, bottom: r.top + r.height }; }
  scrollIntoView() {}
  get parentElement() { return this.parent?.isDocument ? null : this.parent; }
  // Hidden children show no text, as in a real page.
  get innerText() {
    const seen = this.children.filter((c) => c.style.display !== 'none' && c.style.visibility !== 'hidden');
    return [this.text, ...seen.map((c) => c.innerText)].filter(Boolean).join(' ');
  }
  get textContent() { return [this.text, ...this.children.map((c) => c.textContent)].join(''); }
  // A page handler may cancel an event type: cancels names them.
  dispatchEvent(ev) { this.events.push(ev.type); return !this.cancels?.has(ev.type); }
  click() { this.events.push('click'); }
  focus() { this.getRootNode().activeElement = this; }
}
// As Firefox: a select and a textarea carry a type of their own.
class Select extends El { constructor(tag, o = {}) { super(tag, o); this.type = this.attrs.multiple === undefined ? 'select-one' : 'select-multiple'; } }
// An input inside a form, for the defaults key supplies (form.submits counts requestSubmit).
class Input extends El {}
class Form extends El { constructor(o) { super('form', o); this.submits = 0; } requestSubmit() { this.submits += 1; } }
class NodeList {
  constructor(items) { items.forEach((x, i) => { this[i] = x; }); this.length = items.length; }
  [Symbol.iterator]() { return Array.prototype.values.call(this); }
  item(i) { return this[i] ?? null; }
}

class Doc extends El {
  constructor() {
    super('#document');
    this.isDocument = true;
    this.title = 'Claims';
    this.documentElement = { scrollHeight: 2000 };
    this.activeElement = null;
  }

  get body() { return this.children[0]; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] ?? null; }
  getElementById(id) { return [...this.querySelectorAll('*')].find((e) => e.id === id) ?? null; }
  // The topmost box at a point: the last element in document order that has one there.
  elementFromPoint(x, y) {
    return [...this.querySelectorAll('*')].filter((e) => {
      const r = e.rect;
      return e.style.display !== 'none' && x >= r.left && x < r.left + r.width && y >= r.top && y < r.top + r.height;
    }).at(-1) ?? null;
  }
}

class Ev { constructor(type, init = {}) { Object.assign(this, init); this.type = type; } }

/* A page at example.com whose timers advance a fake clock at once; with
 * scripts, injected as the personal build injects. */
function page(build, { scripts = false } = {}) {
  const doc = new Doc();
  const body = doc.append(new El('body', { rect: { left: 0, top: 0, width: 1000, height: 1000 } }));
  build(body);
  let clock = 0;
  const g = {
    document: doc,
    location: { hostname: 'example.com', origin: 'https://example.com', href: 'https://example.com/claims' },
    URL,
    innerWidth: 1000, innerHeight: 1000, scrollX: 0, scrollY: 0,
    getComputedStyle: (el) => el.style,
    Date: { now: () => clock },
    setTimeout: (fn, ms) => { clock += ms; setImmediate(fn); },
    Event: Ev, MouseEvent: Ev, PointerEvent: Ev, KeyboardEvent: Ev,
    HTMLInputElement: Input, HTMLTextAreaElement: class {}, HTMLSelectElement: Select,
  };
  g.window = g;
  vm.createContext(g);
  // Results come back as plain data, as executeScript clones them out of the page.
  const plain = (v) => (v === undefined ? v : JSON.parse(JSON.stringify(v)));
  const script = (name, args, host = 'example.com') => {
    const out = vm.runInContext((scripts ? scriptPageScript : pageScript)(name, args, host), g);
    return typeof out?.then === 'function' ? out.then(plain) : plain(out);
  };
  return { doc, body, g, run: script, script, elapsed: () => clock };
}

const button = (text, opts = {}) => new El('button', { text, ...opts });
const FULL = { left: 0, top: 0, width: 1000, height: 1000 };

/* ---------- snapshot ---------- */

// headings were listed before the max check, so

/* ---------- upload ---------- */

// As Firefox gives a page: files gathered by items.add, read back through input.files.
function withFiles(p) {
  p.g.atob = (s) => Buffer.from(s, 'base64').toString('latin1');
  p.g.Uint8Array = Uint8Array;
  p.g.File = class { constructor(bits, name, { type }) { this.name = name; this.type = type; this.bytes = Buffer.from(bits[0]); } };
  p.g.DataTransfer = class { constructor() { const list = []; this.files = list; this.items = { add: (f) => list.push(f) }; } };
  return p;
}
const b64 = (s) => Buffer.from(s, 'latin1').toString('base64');

test('upload sets a hidden file input\'s files from the data it is given, and tells the page', async () => {
  let input;
  const p = withFiles(page((body) => {
    input = body.append(new Input('input', { attrs: { type: 'file', multiple: '' }, multiple: true, style: { opacity: '0' }, rect: { left: 0, top: 0, width: 0, height: 0 } }));
  }));
  assert.deepEqual(p.run('snapshot', { max: 100 }).lines, ['e1 input[file] "" hidden']);
  const files = [{ name: 'a.jpg', type: 'image/jpeg', data: b64('one') }, { name: 'b.png', type: 'image/png', data: b64('ÿ\u0000two') }];
  assert.equal(await p.run('act', { ref: 'e1', action: 'upload', files }), 'attached 2 files: a.jpg, b.png');
  assert.deepEqual(input.files.map((f) => [f.name, f.type, f.bytes.toString('latin1')]), [['a.jpg', 'image/jpeg', 'one'], ['b.png', 'image/png', 'ÿ\u0000two']]);
  assert.deepEqual(input.events, ['input', 'change']);
});

test('upload refuses anything but an enabled file input, and several files for a single one', async () => {
  let single, text;
  const p = withFiles(page((body) => {
    single = body.append(new Input('input', { attrs: { type: 'file' } }));
    text = body.append(new Input('input', { attrs: { type: 'text', 'aria-label': 'Title' } }));
    body.append(button('Add photos'));
  }));
  p.run('snapshot', { max: 100 });
  const one = [{ name: 'a.jpg', type: 'image/jpeg', data: b64('x') }];
  await assert.rejects(p.run('act', { ref: 'e2', action: 'upload', files: one }), /e2 is not a file input/);
  await assert.rejects(p.run('act', { ref: 'e3', action: 'upload', files: one }), /e3 is not a file input/);
  await assert.rejects(p.run('act', { ref: 'e1', action: 'upload', files: [...one, { ...one[0], name: 'b.jpg' }] }), /takes one file/);
  single.disabled = true;
  await assert.rejects(p.run('act', { ref: 'e1', action: 'upload', files: one }), /e1 is disabled/);
  assert.equal(single.files, undefined, 'nothing attached');
  assert.equal(text.files, undefined);
});
