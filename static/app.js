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
const clock = iso => iso ? new Date(iso).toLocaleTimeString('en-AU', {timeZone: 'Australia/Perth', weekday: 'short', hour: 'numeric', minute: '2-digit'}) + ' AWST' : none;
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

const brand = () => {
  const img = el('img');
  img.src = '/glove.jpg';
  img.alt = '';
  return el('header', 'brand', img, el('div', '', el('strong', '', 'JEDI'), el('div', 'muted', 'Sports Intelligence')));
};
const SPORTS = {TB: 'Horse', HRN: 'Harness', GRY: 'Greyhound'};
const tile = (label, value, cls) => el('div', 'tile', el('div', 'muted', label), el('div', cls || 'value', value));
const tiles = (...items) => el('div', 'grid', ...items);
const panel = (heading, ...body) => el('section', 'card', el('h2', '', heading), ...body);
// One gold element per view: the locked price takes it; otherwise the headline does.
const priceTile = (c, gold) => tile('Locked price', price(c.price_taken), gold && c.price_taken ? 'value gold' : 'value');
function cardLink(c) {
  const a = el('a', 'card pick', el('div', 'muted', (SPORTS[c.sport] || c.sport) + ' · ' + clock(c.event_start_utc)),
    el('strong', '', c.selection), c.selection_source ? el('div', '', pill(c.selection_source)) : null,
    el('div', 'muted', c.price_taken ? glyph('lock') : null, c.price_taken ? ' Locked ' + price(c.price_taken) : 'Not locked'));
  a.href = '#card/' + encodeURIComponent(c.ticket_id);
  return a;
}

const screens = {
  async today() {
    const data = await api('/cards');
    if (!data.cards.length) {
      return [title('Today', true), el('div', 'card', el('strong', '', 'No card yet'),
        el('div', 'muted', 'Next meeting: ' + (data.next_meeting_utc ? when(data.next_meeting_utc) : 'none loaded')))];
    }
    const lead = data.cards.find(c => c.price_taken) ||
      data.cards.find(c => new Date(c.event_start_utc) > new Date()) || data.cards[0];
    return [title('Today', !lead.price_taken),
      panel(lead.selection,
        tiles(priceTile(lead, true), tile('Floor price', none), tile('Confidence', none), tile('Paper stake', 'Not set'))),
      el('h2', '', 'Selections'),
      el('div', 'grid', ...data.cards.map(cardLink))];
  },
  async card(id) {
    if (!id) return screens.today();
    const [d, ops] = await Promise.all([api('/cards/' + encodeURIComponent(id)),
      api('/operators').catch(() => null)]);
    const c = d.card;
    const back = el('a', 'back', '‹ Back to Today');
    back.href = '#today';
    const routable = ops ? ops.operators.filter(o => o.routable) : [];
    return [back, title(c.selection, !c.price_taken),
      el('div', 'muted', (SPORTS[c.sport] || c.sport) + ' · starts ' + when(c.event_start_utc) + ' · ' + c.market_id),
      panel(c.price_taken ? 'Why it locked' : 'Not locked',
        c.lock_time_utc ? row('Locked', el('span', '', glyph('lock'), ' ', when(c.lock_time_utc))) : note('No price has been taken on this card.'),
        row('Selection by', c.selection_source || 'Hand'), row('Operator', c.operator_id),
        c.lock_hash ? row('Lock hash', c.lock_hash.slice(0, 12)) : null),
      tiles(priceTile(c, true), tile('Floor price', none), tile('Confidence', none), tile('Paper stake', 'Not set'),
        tile('Closing price', none), tile('Gates', pill('NOT RUN'))),
      panel('Evidence chart', note('Not recorded.')),
      panel('Falsifier', note('Not recorded. There is no model yet, so nothing states what would break this pick.')),
      panel('Independent agent reads', note('Not recorded. There is no engine yet.')),
      el('h2', '', 'Operator rows'),
      note('No bet is placed in this app. Links open the operator only.'),
      ...(routable.length ? routable.map(operatorRow) : [note(ops ? 'No verified operator.' : 'Operators need a connection.')])];
  },
  async ledger() {
    const d = await api('/ledger');
    return [title('Ledger', true), note('Paper trial. No wager is placed in this app.'),
      tiles(tile('Strike rate', none), tile('Wilson interval', none),
        tile('Results checked', String(d.chain.results_checked)), tile('Unconfirmed', String(d.unconfirmed_count))),
      chainBlock(d.chain),
      el('h2', '', 'Ledger record'),
      ...(d.rows.length ? d.rows.map(r => el('div', 'card', el('strong', '', r.selection), ' ',
        pill(r.outcome), ' ', pill(r.confirm_status), row('Price taken', price(r.price_taken)),
        row('CLV', none), row('Operator', r.operator_id))) : [note('No settled rows.')])];
  },
  async gates() {
    const d = await api('/self-test');
    return [title('Gates', true),
      el('div', 'card', el('div', '', 'Gate status ', pill(d.gate.status)), el('div', 'muted', d.gate.note)),
      chainBlock(d.chain),
      el('h2', '', 'Constitution'),
      d.constitution ? el('pre', 'card', d.constitution) : note('Not loaded on this server.'),
      row('Playbook hash', d.playbook_hash || 'Not loaded')];
  },
  async support() {
    const call = el('a', 'card', el('div', 'muted', 'Need to talk? Free, 24/7'), el('strong', 'value', 'Gambling Help 1800 858 858'));
    call.href = 'tel:1800858858';
    const mail = el('a', 'card', glyph('feedback'), ' Email Ironroseentertainment@outlook.com');
    mail.href = 'mailto:Ironroseentertainment@outlook.com';
    return [title('Safer gambling', true), note('Paper trial only. No wager is placed in this app.'), call,
      el('div', 'row', el('span', '', 'Gambling Help Online'),
        external('https://www.gamblinghelponline.org.au/', 'Open Gambling Help Online')),
      el('div', 'row', el('span', '', 'BetStop self-exclusion'),
        external('https://www.betstop.gov.au/', 'Open BetStop')),
      el('h2', '', 'Feedback'), mail,
      el('h2', '', 'Known issues'), ...[
        'Prices come from a delayed Betfair feed. They are not live.',
        'Uncalibrated: no probability here has been tested against results.',
        'No model is wired yet: fetched tickets pick the favourite and are marked FAVOURITE.',
        'Racing only. Venue and race names are not saved yet.',
        'Nothing can be recorded from this app.',
        'Closing price and CLV are not stored yet.',
        'Data resets on every deploy or sleep (free plan).',
        'Operator "OK" means its pages loaded once (26 Dec 2026). It is not an account or bet test, and the app does not recheck it.',
        'App icons are placeholders: the icon zip is owed from Meta.'
      ].map(t => el('div', 'card', t))];
  },
  async profile() {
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
    const trial = el('span', '', 'Needs a token');
    const out = [title('Profile', true), el('div', 'field', glyph('you'), input), button,
      el('h2', '', 'Members'),
      note('Private build. Racing-only scope. Nine-sport and commercial licensing in progress.'),
      row('Trial state', trial)];
    try {
      const [ops, version, ledger] = await Promise.all([api('/operators'), api('/version'), api('/ledger')]);
      trial.textContent = ledger.trial_state;
      out.push(el('h2', '', 'Operators'), ...ops.operators.map(operatorRow),
        row('Version', version.commit + ' · ' + version.mode));
    } catch (e) { out.push(note(e.message)); }
    return out;
  }
};
// Older links keep working.
const ALIASES = {settings: 'profile', issues: 'support', 'self-test': 'gates'};

let latest = 0;
async function render() {
  const [name, ...rest] = (location.hash.slice(1) || 'today').split('/');
  const wanted = Object.hasOwn(ALIASES, name) ? ALIASES[name] : name;
  const screen = Object.hasOwn(screens, wanted) ? wanted : 'today';
  const mine = ++latest;
  document.querySelectorAll('nav a').forEach(a =>
    a.hash === '#' + (screen === 'card' ? 'today' : screen)
      ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  let content;
  try { content = await screens[screen](decodeURIComponent(rest.join('/'))); }
  catch (e) { content = [title('Unavailable'), note(e.message)]; }
  if (mine === latest) view.replaceChildren(brand(), ...content);
}

const online = () => { document.getElementById('banner').hidden = navigator.onLine; };
addEventListener('hashchange', render);
addEventListener('online', () => { online(); render(); });
addEventListener('offline', online);
document.getElementById('retry').onclick = () => { online(); render(); };
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');
online();
render();
