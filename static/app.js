'use strict';
const view = document.getElementById('view');
const DATA_CACHE = 'bt-data';

// textContent only: server values are never parsed as HTML.
function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...children.filter(c => c !== null && c !== undefined));
  return node;
}
function glyph(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  const use = document.createElementNS(ns, 'use');
  svg.setAttribute('class', 'glyph');
  svg.setAttribute('aria-hidden', 'true');
  use.setAttribute('href', '#g-' + name);
  svg.append(use);
  return svg;
}
const title = (text, accent) => el('h1', accent ? 'accent' : '', text);
const row = (label, value) => el('div', 'row', el('span', 'muted', label), el('span', '', value));
const TONES = {VERIFIED: 'pass', OK: 'pass', WIN: 'pass', CONFIRMED: 'pass', BROKEN: 'fail', DEAD: 'fail',
  LOSS: 'fail', UNVERIFIED: 'warn', UNCONFIRMED: 'warn', UNSETTLED: 'warn', 'NOT RUN': 'warn', 'NOT RECORDED': 'warn'};
const pill = word => el('span', 'pill ' + (TONES[word] || ''), word);
const note = text => el('p', 'muted', text);
function external(href, label) {
  const a = el('a', 'out', glyph('external'));
  a.href = href;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  a.setAttribute('aria-label', label);
  return a;
}
// Every operator row carries the glyph; only a verified row links out.
function operatorRow(o) {
  const out = o.deep_link_template ? external(o.deep_link_template, 'Open ' + o.operator_id)
    : el('span', 'out off', glyph('external'));
  return el('div', 'card', el('div', 'row', el('span', '', o.operator_id), pill(o.health), out),
    o.note ? el('div', 'muted', o.note) : null,
    o.sports.length ? el('div', 'muted', o.sports.join(', ')) : null);
}
const none = 'Not recorded';
const when = iso => iso ? new Date(iso).toLocaleString('en-AU', {timeZone: 'Australia/Perth'}) + ' AWST' : none;
const price = n => n ? n.toFixed(2) : 'Not locked';
const token = () => { try { return localStorage.getItem('token') || ''; } catch (e) { return ''; } };

async function api(path) {
  const res = await fetch(path, {headers: {Authorization: 'Bearer ' + token()}});
  if (res.status === 401) throw new Error('Token missing, wrong or expired. Add one in Settings.');
  if (!res.ok) throw new Error('Request failed (' + res.status + ')');
  return res.json();
}

function chainBlock(chain) {
  const words = {VERIFIED: 'VERIFIED', BROKEN: 'BROKEN', EMPTY: 'NOTHING TO VERIFY'};
  return el('div', 'card', el('div', '', 'Hash chain ', pill(words[chain.status])),
    el('div', 'muted', chain.tickets_checked + ' locks, ' + chain.results_checked +
      ' results checked. Multi settlement hashes are not rechecked.'),
    chain.failures.length ? el('div', '', chain.failures.join(', ')) : null);
}

const screens = {
  async today() {
    const data = await api('/cards');
    const out = [title('Today')];
    if (!data.cards.length) {
      out.push(el('div', 'card', el('strong', '', 'No card yet'),
        el('div', 'muted', 'Next meeting: ' + (data.next_meeting_utc ? when(data.next_meeting_utc) : 'none loaded'))));
    }
    data.cards.forEach((c, i) => {
      const link = el('a', 'card', el('strong', '', c.selection), c.selection_source ? ' ' : null, c.selection_source ? pill(c.selection_source) : null,
        el('div', i ? 'price' : 'price gold', price(c.price_taken)),
        el('div', '', c.sport + ' ' + c.market_id),
        el('div', 'muted', c.lock_time_utc ? glyph('lock') : null, ' ', c.operator_id + ' · ' + (c.lock_time_utc ? 'Locked ' + when(c.lock_time_utc) : 'Not locked')));
      link.href = '#card/' + encodeURIComponent(c.ticket_id);
      out.push(link);
    });
    return out;
  },
  async card(id) {
    // The Card tab has no id: open the first card, if there is one.
    if (!id) id = (await api('/cards')).cards[0]?.ticket_id;
    if (!id) return [title('Card'), el('div', 'card', el('strong', '', 'No card yet'))];
    const d = await api('/cards/' + encodeURIComponent(id));
    const c = d.card;
    return [title(c.selection),
      el('div', 'card', el('div', 'muted', 'Price taken'), el('div', 'price gold', price(c.price_taken)),
        row('Closing price', none), row('Selection by', c.selection_source || 'Hand'), row('Operator', c.operator_id), row('Market', c.market_id),
        row('Locked', el('span', '', glyph('lock'), ' ', when(c.lock_time_utc)))),
      el('h2', '', glyph('evidence'), ' Independent agent reads'), note('Not recorded. There is no engine yet.'),
      el('h2', '', 'Fused probability'), note('Not recorded.'),
      el('h2', '', 'Gate results'), el('p', '', pill('NOT RUN'))];
  },
  async ledger() {
    const d = await api('/ledger');
    return [title('Ledger', true), chainBlock(d.chain),
      row('Unconfirmed', String(d.unconfirmed_count)),
      ...(d.rows.length ? d.rows.map(r => el('div', 'card', el('strong', '', r.selection), ' ',
        pill(r.outcome), ' ', pill(r.confirm_status), row('Price taken', price(r.price_taken)),
        row('CLV', none), row('Operator', r.operator_id))) : [note('No settled rows.')])];
  },
  async 'self-test'() {
    const d = await api('/self-test');
    return [title('Self-test', true),
      el('h2', '', 'Constitution'),
      d.constitution ? el('pre', 'card', d.constitution) : note('Not loaded on this server.'),
      row('Playbook hash', d.playbook_hash || 'Not loaded'),
      chainBlock(d.chain),
      el('div', 'card', el('div', '', 'Gate status ', pill(d.gate.status)), el('div', 'muted', d.gate.note))];
  },
  async issues() {
    return [title('Known issues', true), ...[
      'Uncalibrated: no probability here has been tested against results.',
      'No model is wired yet: fetched tickets pick the favourite and are marked FAVOURITE.',
      'Racing only. No racing odds feed is connected, and The Odds API list shows no horse or greyhound racing.',
      'No engine quotes, so nothing can be recorded from this app.',
      'Closing price and CLV are not stored yet.',
      'Data resets on every deploy or sleep (free plan).',
      'Operator "OK" means its pages loaded once (26 Dec 2026). It is not an account or bet test, and the app does not recheck it.',
      'Routing screen owed: one operator row with the external-link glyph, shown only for routable OK rows, falling back to the operator home page when there is no deep link.',
      'App icons are placeholders: the icon zip is owed from Meta.',
      'Staging gate last passed 26 Dec 2026. The app does not recheck it.',
      'Glyphs are Claude\'s drawings from written descriptions, not the design sheet.'
    ].map(t => el('div', 'card', t))];
  },
  async settings() {
    const input = el('input');
    input.type = 'password';
    input.autocomplete = 'off';
    input.placeholder = token() ? 'Token saved on this device' : 'Paste token';
    input.setAttribute('aria-label', 'Access token');
    const button = el('button', '', 'Save token');
    button.onclick = async () => {
      // Only the part before the colon is the bearer token.
      try { localStorage.setItem('token', input.value.trim().split(':')[0]); } catch (e) { return; }
      if (window.caches) await caches.delete(DATA_CACHE);
      render();
    };
    const out = [title('Settings', true), el('div', 'field', glyph('you'), input), button];
    const trial = el('span', '', 'Needs a token');
    out.push(el('h2', '', glyph('members'), ' Members'),
      note('Private build. Racing-only scope. Nine-sport and commercial licensing in progress.'),
      row('Trial state', trial));
    try {
      const [ops, version, ledger] = await Promise.all([api('/operators'), api('/version'), api('/ledger')]);
      trial.textContent = ledger.trial_state;
      out.push(el('h2', '', glyph('health'), ' Operators'), ...ops.operators.map(operatorRow),
        row('Version', version.commit + ' · ' + version.mode));
    } catch (e) { out.push(note(e.message)); }
    out.push(el('h2', '', glyph('safer'), ' Safer gambling'),
      el('div', 'row', el('span', '', 'Gambling Help Online · 1800 858 858'),
        external('https://www.gamblinghelponline.org.au/', 'Open Gambling Help Online')),
      el('div', 'row', el('span', '', 'BetStop self-exclusion'),
        external('https://www.betstop.gov.au/', 'Open BetStop')),
      el('h2', '', glyph('feedback'), ' Feedback'), (() => {
        const a = el('a', 'card', 'Ironroseentertainment@outlook.com');
        a.href = 'mailto:Ironroseentertainment@outlook.com';
        return a;
      })());
    return out;
  }
};

let latest = 0;
async function render() {
  const [name, ...rest] = (location.hash.slice(1) || 'today').split('/');
  const screen = Object.hasOwn(screens, name) ? name : 'today';
  const mine = ++latest;
  document.querySelectorAll('nav a').forEach(a =>
    a.hash === '#' + screen
      ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  let content;
  try { content = await screens[screen](decodeURIComponent(rest.join('/'))); }
  catch (e) { content = [title('Unavailable'), note(e.message)]; }
  if (mine === latest) view.replaceChildren(...content);
}

const online = () => { document.getElementById('banner').hidden = navigator.onLine; };
addEventListener('hashchange', render);
addEventListener('online', () => { online(); render(); });
addEventListener('offline', online);
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');
online();
render();
