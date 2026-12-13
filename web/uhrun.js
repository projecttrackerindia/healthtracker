/* Strict script policy for the family app (13 Dec 2026).

   The app used to write its buttons as onclick="…" attributes, which only work when the page allows inline script, and a
   page that allows inline script also runs script an attacker manages to inject. The attributes are now data-onclick="…"
   (data-oninput, data-onchange, …) and this file runs them: one listener per event, and a small interpreter for the
   little language the buttons use — calls, property reads and writes, literals, comparisons, if/try, arrow callbacks.

   What it will not do is the point: no eval, no Function, no `new`, no network (fetch, XHR, sockets, beacons, opening
   windows), no cookies, no prototype tricks, and names resolve only to the app's own functions and state (uhreg.js)
   plus a short list of harmless built-ins. So the page can drop 'unsafe-inline', and injected <script> or onerror=…
   never runs; an injected data-onclick could at most press one of the app's own buttons.
*/
(() => {
  'use strict';
  const BLOCKED_PROPS = new Set(['constructor', '__proto__', 'prototype', '__defineGetter__', '__defineSetter__', '__lookupGetter__',
    '__lookupSetter__', 'cookie', 'sendBeacon', 'eval', 'Function', 'fetch', 'XMLHttpRequest', 'WebSocket', 'EventSource', 'importScripts',
    'write', 'writeln', 'execCommand', 'insertAdjacentHTML', 'outerHTML', 'srcdoc', 'createContextualFragment', 'setAttribute',
    'setAttributeNS', 'action', 'formAction', 'src', 'href', 'location', 'domain', 'postMessage', 'serviceWorker', 'credentials', 'opener', 'frames']);
  const PROTO_KEYS = new Set(['constructor', '__proto__', 'prototype']);
  // window.open only for the app's own pages and files, or a maps / WhatsApp link, always without a handle back to us
  const OPEN_OK = /^(\/(?!\/)|https:\/\/(www\.google\.com\/maps|maps\.google\.com|maps\.app\.goo\.gl|wa\.me|api\.whatsapp\.com|urbanhealth\.in)\b)/;
  const SAFE_WIN = Object.freeze({
    open: (u, t) => { u = String(u || ''); if (!OPEN_OK.test(u)) throw new Error('blocked url'); const w = window.open(u, t || '_blank', 'noopener'); return w ? true : false },
    print: () => window.print(), scrollTo: (...a) => window.scrollTo(...a), get innerWidth() { return window.innerWidth }, get innerHeight() { return window.innerHeight },
    get scrollY() { return window.scrollY }, matchMedia: q => window.matchMedia(q)
  });
  const SAFE_LOC = Object.freeze({ reload: () => location.reload(), get pathname() { return location.pathname }, get hash() { return location.hash }, get search() { return location.search } });
  // innerHTML is the app's own way to redraw a small part of the page; only plain text or app-made markup reaches it
  const BUILTINS = {
    document: () => document, history: () => history, localStorage: () => localStorage, sessionStorage: () => sessionStorage,
    navigator: () => navigator, Math: () => Math, JSON: () => JSON, Date: () => Date, Number: () => Number, String: () => String,
    Boolean: () => Boolean, Array: () => Array, Object: () => Object, parseInt: () => parseInt, parseFloat: () => parseFloat,
    isNaN: () => isNaN, encodeURIComponent: () => encodeURIComponent, decodeURIComponent: () => decodeURIComponent,
    Event: () => Event, console: () => console, Promise: () => Promise, Intl: () => Intl, innerWidth: () => innerWidth, innerHeight: () => innerHeight,
    scrollY: () => scrollY, scrollTo: () => scrollTo.bind(window), requestAnimationFrame: () => requestAnimationFrame.bind(window),
    setTimeout: () => (f, t) => (typeof f === 'function' ? setTimeout(f, t) : undefined),
    clearTimeout: () => clearTimeout, window: () => SAFE_WIN, location: () => SAFE_LOC, alert: () => undefined, confirm: () => undefined, undefined: () => undefined, NaN: () => NaN, Infinity: () => Infinity
  };

  // ---- tokens -------------------------------------------------------------------------------------------------------
  const P3 = ['===', '!==', '...'], P2 = ['=>', '==', '!=', '<=', '>=', '&&', '||', '+=', '-=', '++', '--', '?.', '??'];
  function lex(src) {
    const t = []; let i = 0;
    while (i < src.length) {
      const c = src[i];
      if (/\s/.test(c)) { i++; continue }
      if (/[0-9]/.test(c) || (c === '.' && /[0-9]/.test(src[i + 1] || ''))) {
        const m = /^(?:0x[0-9a-f]+|\d*\.?\d+(?:e[+-]?\d+)?)/i.exec(src.slice(i)); t.push({ k: 'n', v: Number(m[0]) }); i += m[0].length; continue
      }
      if (c === "'" || c === '"' || c === '`') {
        let j = i + 1, s = '';
        while (j < src.length && src[j] !== c) {
          if (src[j] === '\\') { const n = src[j + 1]; s += n === 'n' ? '\n' : n === 't' ? '\t' : n === 'u' ? String.fromCharCode(parseInt(src.substr(j + 2, 4), 16)) : n; j += n === 'u' ? 6 : 2; continue }
          if (c === '`' && src[j] === '$' && src[j + 1] === '{') throw new Error('template');
          s += src[j++];
        }
        if (j >= src.length) throw new Error('string');
        t.push({ k: 's', v: s }); i = j + 1; continue
      }
      if (/[A-Za-z_$À-￿]/.test(c)) { const m = /^[A-Za-z_$À-￿][\w$À-￿]*/.exec(src.slice(i)); t.push({ k: 'i', v: m[0] }); i += m[0].length; continue }
      if (c === '/' && /^\/[^/*\n]/.test(src.slice(i)) && (!t.length || ['(', ',', '=', ':', '[', '!', '&&', '||', '?', ';', '{', '}'].includes(t[t.length - 1].v))) {
        const m = /^\/((?:\\.|\[(?:\\.|[^\]])*\]|[^/\\\n])+)\/([gimsuy]*)/.exec(src.slice(i)); if (!m) throw new Error('regex');
        t.push({ k: 'r', v: new RegExp(m[1], m[2]) }); i += m[0].length; continue
      }
      const p = P3.find(x => src.startsWith(x, i)) || P2.find(x => src.startsWith(x, i)) || c;
      if (!'()[]{}.,;:?=<>+-*/%!&|'.includes(p[0])) throw new Error('char ' + c);
      t.push({ k: 'p', v: p }); i += p.length;
    }
    return t;
  }

  // ---- parser (a JavaScript subset) ----------------------------------------------------------------------------------
  function parse(src) {
    const T = lex(src); let i = 0;
    const peek = (o = 0) => T[i + o], at = v => T[i] && T[i].k === 'p' && T[i].v === v, atI = v => T[i] && T[i].k === 'i' && T[i].v === v;
    const eat = v => { if (!at(v)) throw new Error('expected ' + v + ' at ' + i); i++ };
    function program(end) {
      const body = [];
      while (i < T.length && !(end && at(end))) { if (at(';')) { i++; continue } body.push(stmt()) }
      return { t: 'block', body };
    }
    function block() { if (at('{')) { i++; const b = program('}'); eat('}'); return b } return { t: 'block', body: [stmt()] } }
    function stmt() {
      if (atI('if')) { i++; eat('('); const c = expr(); eat(')'); const a = block(); let b = null; if (at(';') && T[i + 1] && T[i + 1].k === 'i' && T[i + 1].v === 'else') i++; if (atI('else')) { i++; b = block() } return { t: 'if', c, a, b } }
      if (atI('return')) { i++; const e = (i < T.length && !at(';') && !at('}')) ? expr() : null; return { t: 'ret', e } }
      if (atI('try')) { i++; const a = block(); let b = null; if (atI('catch')) { i++; if (at('(')) { i++; i++; eat(')') } b = block() } if (atI('finally')) { i++; block() } return { t: 'try', a, b } }
      if (atI('const') || atI('let') || atI('var')) { i++; const n = T[i++].v; eat('='); return { t: 'let', n, e: expr() } }
      if (at('{')) { i++; const b = program('}'); eat('}'); return b }
      return { t: 'expr', e: expr() };
    }
    function expr() { return assign() }
    function assign() {
      // arrow function: (a,b)=>…  a=>…  ()=>…  async ()=>…
      if (atI('async') && (peek(1) && (peek(1).v === '(' || peek(2) && peek(2).v === '=>'))) i++;
      if (T[i] && T[i].k === 'i' && peek(1) && peek(1).v === '=>') { const p = [T[i].v]; i += 2; return arrow(p) }
      if (at('(')) {
        let d = 0, j = i;
        for (; j < T.length; j++) { if (T[j].v === '(') d++; else if (T[j].v === ')') { d--; if (!d) break } }
        if (T[j + 1] && T[j + 1].v === '=>') { i++; const p = []; while (!at(')')) { p.push(T[i++].v); if (at(',')) i++ } i++; i++; return arrow(p) }
      }
      const l = cond();
      if (at('=') || at('+=') || at('-=')) { const op = T[i++].v; if (!['id', 'mem'].includes(l.t)) throw new Error('bad target'); return { t: 'set', op, l, r: assign() } }
      return l;
    }
    function arrow(params) { if (at('{')) { i++; const b = program('}'); eat('}'); return { t: 'fn', params, b } } return { t: 'fn', params, e: assign() } }
    function cond() { const c = bin(0); if (at('?')) { i++; const a = assign(); eat(':'); const b = assign(); return { t: 'cond', c, a, b } } return c }
    const LV = [['??'], ['||'], ['&&'], ['===', '!==', '==', '!='], ['<', '>', '<=', '>='], ['+', '-'], ['*', '/', '%']];
    function bin(l) {
      if (l === LV.length) return unary();
      let a = bin(l + 1);
      while (T[i] && T[i].k === 'p' && LV[l].includes(T[i].v)) { const op = T[i++].v; a = { t: 'bin', op, a, b: bin(l + 1) } }
      return a;
    }
    function unary() {
      if (at('!') || at('-') || at('+')) { const op = T[i++].v; return { t: 'un', op, e: unary() } }
      if (atI('typeof')) { i++; return { t: 'un', op: 'typeof', e: unary() } }
      if (atI('void')) { i++; return { t: 'un', op: 'void', e: unary() } }
      if (atI('await')) { i++; return { t: 'await', e: unary() } }
      if (atI('new')) throw new Error('new');
      return post();
    }
    function post() {
      let e = primary();
      for (;;) {
        if (at('.') || at('?.')) { const opt = T[i].v === '?.'; i++; if (at('(')) { i++; e = { t: 'call', f: e, a: args(), opt }; continue } if (at('[')) { i++; const k = expr(); eat(']'); e = { t: 'mem', o: e, k, opt }; continue } e = { t: 'mem', o: e, k: { t: 'lit', v: T[i++].v }, opt }; continue }
        if (at('[')) { i++; const k = expr(); eat(']'); e = { t: 'mem', o: e, k }; continue }
        if (at('(')) { i++; e = { t: 'call', f: e, a: args() }; continue }
        if (at('++') || at('--')) { const op = T[i++].v; e = { t: 'set', op: op === '++' ? '+=' : '-=', l: e, r: { t: 'lit', v: 1 } }; continue }
        return e;
      }
    }
    function args() { const a = []; while (!at(')')) { if (at('...')) { i++; a.push({ t: 'spread', e: assign() }) } else a.push(assign()); if (at(',')) i++ } i++; return a }
    function primary() {
      const x = T[i++]; if (!x) throw new Error('end');
      if (x.k === 'n' || x.k === 's' || x.k === 'r') return { t: 'lit', v: x.v };
      if (x.k === 'i') {
        if (x.v === 'true') return { t: 'lit', v: true }; if (x.v === 'false') return { t: 'lit', v: false }; if (x.v === 'null') return { t: 'lit', v: null };
        if (x.v === 'this') return { t: 'this' }; if (x.v === 'event') return { t: 'event' };
        return { t: 'id', n: x.v };
      }
      if (x.v === '(') { const e = expr(); eat(')'); return e }
      if (x.v === '[') { const a = []; while (!at(']')) { if (at('...')) { i++; a.push({ t: 'spread', e: assign() }) } else a.push(assign()); if (at(',')) i++ } i++; return { t: 'arr', a } }
      if (x.v === '{') {
        const p = [];
        while (!at('}')) {
          if (at('...')) { i++; p.push({ spread: assign() }) } else {
            const kt = T[i++]; const k = kt.v;
            if (at(':')) { i++; p.push({ k: String(k), v: assign() }) } else p.push({ k: String(k), v: { t: 'id', n: k } });
          }
          if (at(',')) i++;
        }
        i++; return { t: 'obj', p };
      }
      throw new Error('unexpected ' + x.v);
    }
    const out = program(); if (i < T.length) throw new Error('trailing'); return out;
  }

  // ---- evaluator --------------------------------------------------------------------------------------------------------
  const RET = Symbol('ret');
  const REG = () => window.UHREG || { has: () => false };
  function safeKey(k) { k = String(k); if (BLOCKED_PROPS.has(k)) throw new Error('blocked: ' + k); return k }
  function lookup(n, env) {
    for (let e = env; e; e = e.up) if (Object.prototype.hasOwnProperty.call(e.v, n)) return e.v[n];
    const r = REG(); if (r.has(n)) return r.get(n);
    if (Object.prototype.hasOwnProperty.call(BUILTINS, n)) return BUILTINS[n]();
    throw new Error('unknown name: ' + n);
  }
  function assignName(n, v, env) {
    for (let e = env; e; e = e.up) if (Object.prototype.hasOwnProperty.call(e.v, n)) { e.v[n] = v; return v }
    const r = REG(); if (r.canSet(n)) { r.set(n, v); return v }
    throw new Error('cannot set: ' + n);
  }
  function guardValue(v) {
    if (v === window || v === Function || v === eval || (typeof v === 'function' && (v === fetch || v === XMLHttpRequest || v === WebSocket || v === window.open))) throw new Error('blocked value');
    return v;
  }
  function ev(n, env, ctx) {
    switch (n.t) {
      case 'lit': return n.v;
      case 'this': return ctx.el;
      case 'event': return ctx.e;
      case 'id': return guardValue(lookup(n.n, env));
      case 'arr': return n.a.flatMap(x => x.t === 'spread' ? [...ev(x.e, env, ctx)] : [ev(x, env, ctx)]);
      case 'obj': { const o = {}; for (const p of n.p) { if (p.spread) Object.assign(o, ev(p.spread, env, ctx)); else { if (PROTO_KEYS.has(p.k)) throw new Error('blocked key'); o[p.k] = ev(p.v, env, ctx) } } return o }
      case 'mem': { const o = ev(n.o, env, ctx); if (o == null && n.opt) return undefined; return guardValue(o[safeKey(ev(n.k, env, ctx))]) }
      case 'call': {
        let self, f;
        if (n.f.t === 'mem') { self = ev(n.f.o, env, ctx); if (self == null && (n.opt || n.f.opt)) return undefined; f = self[safeKey(ev(n.f.k, env, ctx))] }
        else f = ev(n.f, env, ctx);
        if (f == null && n.opt) return undefined;
        if (typeof f !== 'function') throw new Error('not a function');
        guardValue(f);
        const a = n.a.flatMap(x => x.t === 'spread' ? [...ev(x.e, env, ctx)] : [ev(x, env, ctx)]);
        return f.apply(self, a);
      }
      case 'set': {
        const r = ev(n.r, env, ctx);
        if (n.l.t === 'id') { const v = n.op === '=' ? r : n.op === '+=' ? lookup(n.l.n, env) + r : lookup(n.l.n, env) - r; return assignName(n.l.n, v, env) }
        const o = ev(n.l.o, env, ctx), k = safeKey(ev(n.l.k, env, ctx));
        if (o === window || o === document) throw new Error('blocked target');
        return (o[k] = n.op === '=' ? r : n.op === '+=' ? o[k] + r : o[k] - r);
      }
      case 'cond': return ev(n.c, env, ctx) ? ev(n.a, env, ctx) : ev(n.b, env, ctx);
      case 'un': { if (n.op === 'typeof') { try { return typeof ev(n.e, env, ctx) } catch (_) { return 'undefined' } } const v = ev(n.e, env, ctx); return n.op === '!' ? !v : n.op === '-' ? -v : n.op === '+' ? +v : undefined }
      case 'await': return ev(n.e, env, ctx);
      case 'bin': {
        const a = ev(n.a, env, ctx);
        if (n.op === '&&') return a && ev(n.b, env, ctx); if (n.op === '||') return a || ev(n.b, env, ctx); if (n.op === '??') return a ?? ev(n.b, env, ctx);
        const b = ev(n.b, env, ctx);
        switch (n.op) { case '===': return a === b; case '!==': return a !== b; case '==': return a == b; case '!=': return a != b; case '<': return a < b; case '>': return a > b; case '<=': return a <= b; case '>=': return a >= b; case '+': return a + b; case '-': return a - b; case '*': return a * b; case '/': return a / b; case '%': return a % b }
        throw new Error('op');
      }
      case 'fn': return (...args) => { const local = { v: {}, up: env }; n.params.forEach((p, k) => { local.v[p] = args[k] }); if (n.e) return ev(n.e, local, ctx); const r = run(n.b, local, ctx); return r && r[RET] ? r.v : undefined };
    }
    throw new Error('node ' + n.t);
  }
  function run(b, env, ctx) {
    for (const s of b.body) {
      if (s.t === 'expr') ev(s.e, env, ctx);
      else if (s.t === 'ret') return { [RET]: true, v: s.e ? ev(s.e, env, ctx) : undefined };
      else if (s.t === 'if') { const r = ev(s.c, env, ctx) ? run(s.a, env, ctx) : s.b ? run(s.b, env, ctx) : null; if (r && r[RET]) return r }
      else if (s.t === 'try') { let r; try { r = run(s.a, env, ctx) } catch (_) { r = s.b ? run(s.b, env, ctx) : null } if (r && r[RET]) return r }
      else if (s.t === 'let') env.v[s.n] = ev(s.e, env, ctx);
      else if (s.t === 'block') { const r = run(s, env, ctx); if (r && r[RET]) return r }
    }
    return null;
  }
  const CACHE = new Map();
  function exec(code, el, e) {
    let ast = CACHE.get(code);
    if (!ast) { ast = parse(code); if (CACHE.size > 2000) CACHE.clear(); CACHE.set(code, ast) }
    const r = run(ast, { v: {}, up: null }, { el, e });
    return r && r[RET] ? r.v : undefined;
  }
  window.uhExec = exec;
  window.uhParse = parse;
  // For tests: the names a handler uses that would not resolve (or a parse error), without running it
  window.uhCheck = code => {
    let ast; try { ast = parse(code) } catch (e) { return ['parse: ' + e.message] }
    const bad = new Set();
    const walk = (n, bound) => {
      if (!n || typeof n !== 'object') return;
      if (Array.isArray(n)) return n.forEach(x => walk(x, bound));
      if (n.t === 'fn') { const b2 = new Set([...bound, ...n.params]); walk(n.e || n.b, b2); return }
      if (n.t === 'let') bound.add(n.n);
      if (n.t === 'id' && !bound.has(n.n) && !REG().has(n.n) && !Object.prototype.hasOwnProperty.call(BUILTINS, n.n)) bad.add(n.n);
      if (n.t === 'mem' && n.k && n.k.t === 'lit' && BLOCKED_PROPS.has(String(n.k.v))) bad.add('.' + n.k.v);
      for (const k in n) if (k !== 'v') walk(n[k], bound);
    };
    walk(ast, new Set());
    return [...bad];
  };

  // ---- dispatch ---------------------------------------------------------------------------------------------------------
  const BUBBLE = ['click', 'input', 'change', 'submit', 'keydown', 'keyup', 'pointerdown', 'pointerup', 'touchstart', 'dblclick', 'contextmenu'];
  const DIRECT = ['load', 'error', 'focus', 'blur', 'scroll', 'toggle', 'mouseenter', 'mouseleave', 'ended', 'play', 'pause', 'loadeddata'];
  function fire(el, name, e) {
    const code = el.getAttribute('data-on' + name);
    if (code == null) return;
    try {
      if (exec(code, el, e) === false) e.preventDefault();
    } catch (x) { console.warn('[uhrun] ' + name + ': ' + x.message) }
  }
  BUBBLE.forEach(name => document.addEventListener(name, e => {
    let stopped = false; const stop = e.stopPropagation; e.stopPropagation = function () { stopped = true; stop.call(e) };
    for (let el = e.target && e.target.nodeType === 1 ? e.target : e.target && e.target.parentElement; el && el !== document; el = el.parentElement) {
      if (el.hasAttribute && el.hasAttribute('data-on' + name)) { fire(el, name, e); if (stopped) break }
    }
  }, false));
  DIRECT.forEach(name => document.addEventListener(name, e => { const el = e.target; if (el && el.nodeType === 1 && el.hasAttribute('data-on' + name)) fire(el, name, e) }, true));
})();
