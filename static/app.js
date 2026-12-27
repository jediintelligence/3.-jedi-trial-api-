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
const title = text => el('h1', '', text);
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
  if (res.status === 401) throw new Error('Token missing, wrong or expired. Add one in Profile.');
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
const GATE_NAMES = ['Sample Size', 'Wilson Interval', 'Price vs Floor', 'Price Movement', 'Market Liquidity',
  'Conditions', 'Operator Price Available', 'Anomaly Detection', 'Falsifier Clear'];
const button = (text, hash, cls) => { const a = el('a', 'btn ' + (cls || ''), text); a.href = hash; return a; };
const backTo = (text, hash) => { const a = el('a', 'back', '\u2039 ' + text); a.href = hash; return a; };
const raceName = c => (SPORTS[c.sport] || c.sport) + ' \u00b7 ' + clock(c.event_start_utc);
const locked = c => price(c.price_taken);
const getCard = async id => (await api('/cards/' + encodeURIComponent(id))).card;
const cardLine = c => el('div', 'muted', c.selection + ', ' + raceName(c));
function cardBox(c) {
  const id = encodeURIComponent(c.ticket_id);
  return el('section', 'card', el('h2', '', raceName(c)), el('strong', '', c.selection),
    el('div', '', pill('NOT RUN'), c.selection_source ? ' ' : null, c.selection_source ? pill(c.selection_source) : null),
    row('Locked price', locked(c)), row('Floor price', none), row('Best operator', none),
    row('Model', none), row('Paper stake', 'Not set'), button('View Full Card', '#card/' + id));
}

const screens = {
  async today() {
    const data = await api('/cards');
    const date = new Date().toLocaleDateString('en-AU', {timeZone: 'Australia/Perth', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
    const head = [title('Today'), note(date + ', AWST')];
    if (!data.cards.length) {
      return [...head, el('div', 'card', el('strong', '', 'No card yet'),
        el('div', 'muted', 'Next meeting: ' + (data.next_meeting_utc ? when(data.next_meeting_utc) : 'none loaded')))];
    }
    return [...head, ...data.cards.map(cardBox)];
  },
  async card(id) {
    if (!id) return screens.today();
    const c = await getCard(id);
    const at = encodeURIComponent(c.ticket_id);
    return [backTo('Today', '#today'), title(c.selection),
      el('div', 'muted', raceName(c) + ' \u00b7 ' + c.market_id), el('p', '', pill('NOT RUN')),
      el('section', 'card', row('Locked price', locked(c)), row('Floor price', none), row('Best operator', none),
        row('Model', none), row('Wilson interval', none), row('Sample size', none), row('Paper stake', 'Not set'),
        row('Price movement', none), row('Anomaly Detection', none),
        row('Selection by', c.selection_source || 'Hand'),
        c.lock_time_utc ? row('Locked', when(c.lock_time_utc)) : null,
        c.lock_hash ? row('Lock hash', c.lock_hash.slice(0, 12)) : null),
      button('View operator prices', '#operators/' + at),
      panel('Falsifier', note('Not recorded. There is no model yet, so nothing states what would break this pick.')),
      button('View Gates', '#gates/' + at), button('View Analytics', '#analytics/' + at)];
  },
  async operators(id) {
    if (!id) return screens.today();
    const [c, ops] = await Promise.all([getCard(id), api('/operators').catch(() => null)]);
    const routable = ops ? ops.operators.filter(o => o.routable) : [];
    const back = '#card/' + encodeURIComponent(id);
    return [backTo('Card Detail', back), title('Operator Prices'), cardLine(c),
      row('Locked price', locked(c)), row('Floor price', none),
      note('Operator prices are not recorded yet. No bet is placed in this app. Links open the operator only.'),
      ...(routable.length ? routable.map(operatorRow) : [note(ops ? 'No verified operator.' : 'Operators need a connection.')]),
      button('Back to Card Detail', back)];
  },
  async analytics(id) {
    if (!id) return screens.today();
    const c = await getCard(id);
    const back = '#card/' + encodeURIComponent(id);
    return [backTo('Card Detail', back), title('Analytics'), cardLine(c),
      panel('Anomaly Detection', el('div', 'value', none),
        note('0 to 24 Normal, 25 to 49 Watch, 50 to 74 Elevated, 75 to 100 Extreme.'),
        note('Gate 8 fails at 75 or above.'),
        note('Anomaly Detection measures unusual price, volume, and conditions movement against model expectation. 0 is normal, 100 is extreme. It is not a probability. It is not built yet.')),
      el('section', 'card', row('Model', none),
        row('Implied probability at locked price', c.price_taken ? (100 / c.price_taken).toFixed(1) + '%' : none),
        row('Wilson interval', none), row('Sample size', none), row('Price movement', none)),
      button('Back to Card Detail', back)];
  },
  async ledger() {
    const d = await api('/ledger');
    const line = (cells, tag) => el('tr', '', ...cells.map(x => el(tag, '', x)));
    const day = iso => new Date(iso).toLocaleDateString('en-AU', {timeZone: 'Australia/Perth', day: 'numeric', month: 'short'});
    const table = el('table', '', line(['Date', 'Card', 'Locked', 'Closing', 'CLV', 'Result', 'Paper P/L'], 'th'),
      ...d.rows.map(r => line([day(r.entered_at_utc), r.selection, price(r.price_taken), '\u2013', '\u2013',
        r.outcome + ' ' + r.confirm_status, '\u2013'], 'td')));
    return [title('Ledger'), note('Paper trial. No wager is placed in this app.'),
      el('div', 'card', table, d.rows.length ? null : note('No settled rows.')),
      row('Average CLV', none), row('Paper P/L', none),
      row('Results checked', String(d.chain.results_checked)), row('Unconfirmed', String(d.unconfirmed_count)),
      note('CLV equals Locked divided by Closing, minus 1, shown as a percent. Positive CLV means the locked price beat the closing price. Closing prices are not stored yet.'),
      chainBlock(d.chain)];
  },
  async gates(id) {
    const [d, c] = await Promise.all([api('/self-test'), id ? getCard(id) : null]);
    return [title('Evidence Gates'), c ? cardLine(c) : null,
      el('p', 'value', 'Total: not run (9 gates)'),
      el('section', 'card', ...GATE_NAMES.map((n, i) => row('Gate ' + (i + 1) + ', ' + n, 'Not run'))),
      c ? button('Back to Card Detail', '#card/' + encodeURIComponent(id)) : null,
      chainBlock(d.chain),
      el('h2', '', 'Constitution'),
      d.constitution ? el('pre', 'card', d.constitution) : note('Not loaded on this server.'),
      row('Playbook hash', d.playbook_hash || 'Not loaded')].filter(Boolean);
  },
  async premium() {
    const start = el('button', 'primary', 'Start PREMIUM');
    start.disabled = true;
    return [title('PREMIUM'), el('p', 'value gold', 'AUD $49/month'),
      el('p', '', 'Not on sale yet. Nothing can be charged.'),
      note('PREMIUM will be the paid subscription. While it is active, the Full Card is open on every card, with no extra charge per card.'),
      note('Planned for the Full Card: operator prices, model, Wilson interval, sample size, paper stake, price movement, Anomaly Detection score, nine gates breakdown and Falsifier block. Most of these are not built yet.'),
      start, button('Not now', '#today', 'quiet'),
      note('No charge per card. Bets are not placed in this app. Paper stake only. Limits and help are in SUPPORT.')];
  },
  async support() {
    const call = el('a', 'card', el('div', 'muted', 'Need to talk? Free, 24/7'), el('strong', 'value', 'Gambling Help 1800 858 858'));
    call.href = 'tel:1800858858';
    const mail = el('a', 'card', glyph('feedback'), ' Email Ironroseentertainment@outlook.com');
    mail.href = 'mailto:Ironroseentertainment@outlook.com';
    return [title('Safer gambling'), note('Paper trial only. No wager is placed in this app.'), call,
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
    const save = el('button', 'primary', 'Save token');
    save.onclick = async () => {
      // Only the part before the colon is the bearer token.
      try { localStorage.setItem('token', input.value.trim().split(':')[0]); } catch (e) { return; }
      if (window.caches) await caches.delete(DATA_CACHE);
      render();
    };
    const trial = el('span', '', 'Needs a token');
    const out = [title('Profile'), el('div', 'field', glyph('you'), input), save,
      el('h2', '', 'Members'),
      el('section', 'card', el('p', '', pill('PREMIUM INACTIVE')), row('Subscription', 'AUD $49/month'),
        note('Not on sale yet.'), button('View PREMIUM, AUD $49/month', '#premium')),
      note('Limits and help in SUPPORT. Private build, racing only.'),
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
    a.hash === '#' + ({card: 'today', operators: 'today', analytics: 'gates', premium: 'profile'}[screen] || screen)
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
