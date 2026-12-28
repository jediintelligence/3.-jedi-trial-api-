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
const note = text => el('p', 'muted small', text);
const none = 'Not recorded';
const when = iso => iso ? new Date(iso).toLocaleString('en-AU', {timeZone: 'Australia/Perth'}) + ' AWST' : none;
const clock = iso => iso ? new Date(iso).toLocaleTimeString('en-AU', {timeZone: 'Australia/Perth', weekday: 'short', hour: 'numeric', minute: '2-digit'}) + ' AWST' : none;
const stored = key => { try { return localStorage.getItem(key) || ''; } catch (e) { return ''; } };
const keep = (key, v) => { try { localStorage.setItem(key, v); return true; } catch (e) { return false; } };
// A member token beats the pasted one. It is issued on first open and never renewed.
const token = () => stored('member') || stored('token');
let me = null;
// Opening the app signs in: nothing to type. The Android app adds its device id,
// so the same phone stays the same member.
const deviceId = () => (window.JediApp ? window.JediApp.deviceId() : '');
async function join() {
  if (!keep('member', stored('member'))) return;  // nowhere to keep it: do not take a place
  if (stored('member') && !deviceId()) return;
  const headers = {'Content-Type': 'application/json'};
  if (stored('member')) headers.Authorization = 'Bearer ' + stored('member');
  try {
    const res = await fetch('/join', {method: 'POST', headers, body: JSON.stringify({device: deviceId()})});
    const reply = await res.json().catch(() => ({}));
    if (res.ok && reply.token) {
      keep('member', reply.token);
      seen.clear();
      if (window.caches) await caches.delete(DATA_CACHE);
    }
  } catch (e) { /* the next open tries again */ }
}
async function send(path, body) {
  const res = await fetch(path, {method: 'POST', body: JSON.stringify(body),
    headers: {Authorization: 'Bearer ' + token(), 'Content-Type': 'application/json'}});
  const reply = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(reply.error || 'Request failed (' + res.status + ')');
  seen.clear();
  return reply;
}
// Trial: every member starts PREMIUM ACTIVE so selections show. Nothing is on sale or charged.
const premium = () => stored('premiumPreview') !== '0';

// Last answer to each request, so a tapped tab draws at once.
const seen = new Map();
let fromMemory = false;
async function api(path) {
  if (fromMemory && seen.has(path)) return seen.get(path);
  const reply = await load(path);
  seen.set(path, reply);
  return reply;
}
async function load(path) {
  let res = await fetch(path, {headers: {Authorization: 'Bearer ' + token()}});
  if (res.status === 401 && stored('member')) {  // a lapsed or replaced token: sign in again, once
    keep('member', '');
    await join();
    res = await fetch(path, {headers: {Authorization: 'Bearer ' + token()}});
  }
  document.getElementById('stub').hidden = res.headers.get('X-JEDI-Stub') !== '1';
  document.getElementById('uncal').hidden = res.headers.get('X-JEDI-Uncalibrated') !== '1';
  if (res.status === 401) throw new Error('Could not sign in. Close the app and open it again.');
  if (!res.ok) throw new Error('Request failed (' + res.status + ')');
  return res.json();
}

const tag = word => el('span', 'tag', word);
const num = v => el('span', 'num', v);
const dollars = n => '$' + n.toFixed(2);
const dash = '\u2014';
// Every figure is the database's, or a dash. Nothing is filled in.
const price = v => num(v ? dollars(v) : dash);
const lockedPrice = c => {
  if (!c.price_taken) return num('Not locked');
  const node = num(dollars(c.price_taken));
  node.dataset.count = c.price_taken;
  return node;
};
const floorPrice = c => c.floor_price ? el('span', 'num', dollars(c.floor_price), tag('Uncalibrated')) : num(dash);
const modelShare = c => c.confidence ? el('span', 'num', (c.confidence * 100).toFixed(1) + '%', tag('Uncalibrated')) : num(dash);
const paperStake = c => num(c.stake ? c.stake.toFixed(2) + '% of bank' : dash);
const belowFloor = c => (c.gates_flags || '').includes('BELOW_FLOOR') && c.selection_source === 'FUSION';

const SPORTS = {TB: 'Horse', HRN: 'Harness', GRY: 'Greyhound', BOX: 'Boxing'};
// Supplied artwork by sport.
const ART = {TB: ['/hero-horse.webp', 'A bay horse at a gallop'], GRY: ['/hero-greyhound.webp', 'A black greyhound at full stretch'],
  HRN: ['/hero-harness.webp', 'A pacer and driver at speed'], BOX: ['/hero-boxing.png', 'Two armoured boxers with gold gloves']};
const HEADS = {TB: '/head-horse.webp', HRN: '/head-horse.webp', GRY: '/head-greyhound.webp'};
// Where each header is cropped from, so the head stays in frame at 360 wide.
const FOCUS = {TB: '50% 30%', HRN: '35% 35%', GRY: '50% 38%', BOX: '50% 26%'};
const art = sport => {
  if (!ART[sport]) return el('span', 'art-slot');
  const node = image(...ART[sport]);
  node.style.objectPosition = FOCUS[sport];
  return node;
};
const SPORTS_LINE = 'HORSE \u2022 GREYHOUND \u2022 INTELLIGENCE';
// Only Betfair is held. These three are what a best price needs.
const BOOKS = [['tabtouch', 'TABtouch'], ['sportsbet', 'Sportsbet'], ['ladbrokes', 'Ladbrokes']];
const GATE_LABELS = {mode: 'Mode', quorum: 'Quorum', slope: 'Slope', psi: 'PSI', band: 'Band', fresh: 'Fresh',
  veto: 'Veto', skeptic: 'Skeptic', coverage: 'Coverage', separation: 'Separation', floor: 'Floor price'};
const getData = id => api('/cards/' + encodeURIComponent(id));
const getCard = async id => (await getData(id)).card;
const ahead = c => new Date(c.event_start_utc) > new Date();
const raceName = c => c.venue ? c.venue + (c.race_no ? ' \u2013 Race ' + c.race_no : '') : SPORTS[c.sport] || c.sport;
const distance = c => (c.market_name || '').replace(/^R\d+\s+/, '');
const about = c => [distance(c), clock(c.event_start_utc)].filter(Boolean).join(' \u2022 ');
const selection = c => premium() ? c.selection : 'PREMIUM only';
const cardHash = c => (premium() ? '#card/' : '#locked/') + encodeURIComponent(c.ticket_id);
const asAt = c => c.fetched_at_utc ? 'Price at ' + clock(c.fetched_at_utc) : 'No price recorded';

// Per gate, from what the fetch stored for this race. An unmeasured or
// uncalibrated gate passes, and says so on its row.
function gateStates(d, c) {
  const failed = c && c.gates_failed !== null && c.gates_failed !== 'no reads' ? c.gates_failed.split(',') : null;
  const flags = (c && c.gates_flags) || '';
  const open = !d.calibration_exists && !d.stub_mode;
  const flag = n => open && n === 'mode' ? 'UNCALIBRATED' : open && (n === 'slope' || n === 'psi') ? 'UNMEASURED'
    : !d.stub_mode && n === 'veto' ? 'NO DATA' : n === 'quorum' && flags.includes('DEGRADED') ? 'DEGRADED'
    : n === 'floor' && flags.includes('BELOW_FLOOR') ? 'BELOW FLOOR' : open && n === 'floor' ? 'UNCALIBRATED' : '';
  const state = n => !failed ? 'NOT RUN' : failed.includes(n) ? 'FAIL' : flag(n) ? 'PASS \u2022 ' + flag(n) : 'PASS';
  const passed = failed ? d.gates.filter(n => !failed.includes(n)).length : null;
  const flagged = failed ? d.gates.filter(n => !failed.includes(n) && flag(n)).length : 0;
  return {state, passed, flagged, total: d.gates.length};
}
const gateCount = g => g.passed === null ? 'Not run' : g.passed + '/' + g.total;
const flaggedWords = g => g.passed === null ? 'Not run for this race' : g.flagged ? g.flagged + ' passed flagged' : 'None flagged';

const image = (src, alt) => { const i = el('img'); i.src = src; i.alt = alt || ''; return i; };
const link = (cls, hash, ...children) => { const a = el('a', cls, ...children); a.href = hash; return a; };
const primary = (text, hash) => link('primary-button', hash, text);
const secondary = (text, hash) => link('secondary-button', hash, text);
const micro = text => el('span', 'micro', text);
const badge = (text, icon, cls) => el('span', 'badge ' + (cls || ''), icon ? glyph(icon) : null, text);
const box = (...children) => el('section', 'card', ...children);
const inner = (...children) => el('div', 'inner-panel', ...children);
const grid = (cls, ...items) => el('div', 'grid ' + cls, ...items);
const stat = (label, v, cls) => el('div', 'stat', micro(label), el('span', cls || 'price', v));
const row = (label, v) => el('div', 'row', el('span', 'muted', label), el('span', '', v));
const head = (text, extra) => el('div', 'head', el('h2', '', text), extra || null);
const divider = text => el('div', 'divider', micro(text));
const item = (icon, strong, small, end, hash) => {
  const parts = [glyph(icon), el('div', 'grow', el('strong', '', strong), small ? el('span', 'muted small', small) : null),
    end || (hash ? el('span', 'muted', '\u203a') : null)];
  return hash ? link('row', hash, ...parts) : el('div', 'row', ...parts);
};
let status = null;
function paintLive(node) {
  const busy = Boolean(status && status.fetching);
  node.classList.toggle('on', busy);
  node.lastChild.textContent = !status ? ''
    : status.last_fetch_utc ? 'Updated ' + new Date(status.last_fetch_utc).toLocaleTimeString('en-AU',
      {timeZone: 'Australia/Perth', hour: 'numeric', minute: '2-digit'}) : 'No fetch yet';
}
function liveMark() {
  const node = el('span', 'live', el('span', 'dot'), el('span', ''));
  paintLive(node);
  return node;
}
// Header wordmark is held as in the pictures until the owner names it.
const round = (icon, hash, label) => { const a = link('round', hash, glyph(icon)); a.setAttribute('aria-label', label); return a; };
// Side header: card and ledger pictures.
const brand = right => el('header', 'brand', image('/glove.webp'),
  el('div', 'grow', el('div', 'wordmark', 'JEDI'), micro('Sports Intelligence')), liveMark(), right || null);
// Centred header: today and operator pictures carry the full name and both buttons.
const masthead = () => el('header', 'mast full',
  el('div', 'tools', round('issues', '#feedback', 'Known issues'), liveMark(), round('profile', '#profile', 'Profile')),
  image('/glove.webp'), el('div', 'title', 'JEDI SPORTS INTELLIGENCE'), el('p', 'micro sports', SPORTS_LINE));
// Centred header: analytics, profile, support and feedback pictures.
const crest = () => el('header', 'mast', image('/glove.webp'), el('div', 'wordmark', 'JEDI'), micro('Sports Intelligence'), liveMark());
const hero = (src, alt, ...caption) => el('div', 'hero', image(src, alt), caption.length ? el('div', 'shade', ...caption) : null);
const edgeHero = c => el('div', 'hero edge', art(c.sport), el('div', 'shade',
  el('div', 'grow', micro('Today\u2019s'), el('h1', '', 'EDGE CARD'), el('div', 'small', raceName(c))),
  el('div', 'card-no', micro('Card no.'), el('span', 'small num', c.market_id))));
// Boxing takes the whole splash when it is the featured card. Otherwise horse and greyhound.
const splash = (c, ...caption) => el('div', 'hero' + (c && c.sport === 'BOX' ? '' : ' split'),
  ...(c && c.sport === 'BOX' ? [art('BOX')] : [art('TB'), art('GRY')]), el('div', 'shade', ...caption));
const headSlot = sport => HEADS[sport] ? el('span', 'head-slot', image(HEADS[sport])) : el('span', 'head-slot');
const title = (text, extra) => el('div', 'title-row', el('h1', '', text), extra || null);
const pillHead = (text, extra) => el('div', 'head', el('span', 'pill', text), extra || null);
const cell = (label, v, small, cls) => el('div', 'cell', micro(label), el('span', cls || 'price', v), small ? el('span', 'muted small', small) : null);
const strip = (...cells) => el('div', 'strip', ...cells);
const bar = (part, whole) => {
  const node = el('progress', 'meter');
  node.max = whole; node.value = part;
  return node;
};
const cta = (text, sub, hash) => link('primary-button cta', hash, glyph('lock'),
  el('span', 'grow', el('strong', '', text), sub ? el('small', '', sub) : null), el('span', 'go', '\u203a'));
const atIssue = c => c.price_taken ? 'Locked card \u2022 ' + dollars(c.price_taken) + ' AUD at issue' : 'Locks 35 min before the jump';

function svg(tagName, attrs, ...children) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tagName);
  Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
  node.append(...children);
  return node;
}
// One point per fetch cycle. No points, no line: the axis alone.
function spark(points) {
  const values = points || [];
  const low = Math.min(...values), high = Math.max(...values);
  const y = v => high === low ? 30 : 4 + (high - v) / (high - low) * 52;
  const x = i => values.length === 1 ? 150 : 2 + i * 296 / (values.length - 1);
  const parts = [svg('path', {class: 'axis', d: 'M0 59H300M1 0V59'})];
  if (values.length) {
    const d = values.map((v, i) => (i ? 'L' : 'M') + x(i) + ' ' + y(v)).join('');
    if (values.length > 1) parts.push(svg('path', {class: 'area', d: d + 'V59H' + x(0) + 'Z'}));
    parts.push(svg('path', {class: 'trend', d: values.length === 1 ? d + 'h1' : d}));
  }
  const words = !values.length ? 'No price recorded yet'
    : values.length === 1 ? dollars(values[0]) + ' \u2022 1 cycle'
    : dollars(values[0]) + ' to ' + dollars(values[values.length - 1]) + ' \u2022 ' + values.length + ' cycles';
  return el('div', '', svg('svg', {class: 'spark', viewBox: '0 0 300 60', preserveAspectRatio: 'none', role: 'img',
    'aria-label': words}, ...parts), el('div', 'muted small num', words));
}
// Centred on zero; the full half-width is 10%. No closing price, no bar.
function clvBar(clv) {
  const parts = [svg('line', {x1: 0, y1: 4, x2: 100, y2: 4}), svg('line', {x1: 50, y1: 0, x2: 50, y2: 8})];
  if (clv !== null && clv !== undefined) {
    const width = Math.min(50, Math.abs(clv) * 5);
    parts.push(svg('rect', {class: clv < 0 ? 'down' : 'up', x: clv < 0 ? 50 - width : 50, y: 1, width, height: 6}));
  }
  return svg('svg', {class: 'clv', viewBox: '0 0 100 8', 'aria-hidden': 'true'}, ...parts);
}
function ring(share) {
  const parts = [svg('circle', {class: 'track', cx: 40, cy: 40, r: 34})];
  if (share) parts.push(svg('circle', {class: 'fill', cx: 40, cy: 40, r: 34, pathLength: 100,
    'stroke-dasharray': share * 100 + ' 100', transform: 'rotate(-90 40 40)'}));
  return el('div', 'ring', svg('svg', {viewBox: '0 0 80 80', 'aria-hidden': 'true'}, ...parts),
    el('span', 'price', share ? (share * 100).toFixed(1) + '%' : dash));
}
const noFalsifier = () => el('section', 'falsifier', el('h3', '', 'FALSIFIER'), el('p', '', 'None recorded for this race.'));

function tile(c) {
  return link('card tile enter', cardHash(c), headSlot(c.sport),
    el('h3', 'center', (SPORTS[c.sport] || c.sport) + (c.race_no ? ' \u2013 Race #' + c.race_no : '')),
    el('div', 'muted small center', [c.venue, clock(c.event_start_utc)].filter(Boolean).join(' \u2022 ')),
    el('strong', 'center', selection(c)),
    strip(cell(c.price_taken ? 'Locked price' : 'Price now', c.price_taken ? lockedPrice(c) : price(c.price)),
      cell('Floor', price(c.floor_price))),
    spark(c.points), el('div', 'micro center', 'Decimal odds \u2022 AUD'));
}

async function offlineScreen() {
  let cards = [];
  try { cards = (await api('/cards')).cards; } catch (e) { /* nothing saved */ }
  const again = el('button', 'primary-button', 'TRY AGAIN');
  again.onclick = () => render();
  return [brand(badge('Offline', 'offline')),
    box(head('YOU\u2019RE OFFLINE'), el('p', 'muted', 'No internet connection detected.'), badge('Offline mode active')),
    divider('Last recorded data'),
    box(head('Last saved', badge('Cached')),
      cards.length ? grid('', ...cards.slice(-2).map(c => el('div', 'stat', el('h3', '', raceName(c)),
        stat('Price', price(c.price), 'num'), stat('Locked price', lockedPrice(c), 'num'))))
        : note('Nothing is saved on this device yet.')),
    box(micro('Premium'), head('Locked while offline'), note('The Full Card opens again with a connection.')),
    box(el('h3', '', 'Record updates when connection returns'), note('Data refreshes by itself. No action needed.')),
    again, secondary('VIEW CACHED DATA', '#ledger')];
}

const choose = (label, values) => {
  const node = el('select', 'field', ...values.map(v => el('option', '', v)));
  node.setAttribute('aria-label', label);
  return node;
};
// The server decides who may record, and checks the link against the authority register.
function settleForm(r, who) {
  if (r.market_type !== 'MATCH' && r.market_type !== 'FUTURES') return note('This market type is not settled on this screen.');
  if (r.event_start_utc && new Date(r.event_start_utc) > new Date()) return note('Not run yet.');
  if (!who.can_settle) return note('Your membership is not approved to record results.');
  const said = el('p', 'muted small', '');
  const act = async (button, work) => {
    button.disabled = true;
    button.classList.add('closing');
    try { await work(); if (window.caches) await caches.delete(DATA_CACHE); render(true); }
    catch (e) { said.textContent = e.message; button.disabled = false; button.classList.remove('closing'); }
  };
  const parts = [];
  if (r.confirm_status === 'CONFIRMED') return note('Confirmed. No further action.');
  if (r.confirm_status === 'UNCONFIRMED' && r.outcome !== 'UNSETTLED') {
    const own = r.entered_by === (who.member_id || '');
    const ok = el('button', 'primary-button', 'Confirm ' + r.outcome);
    ok.disabled = own;
    ok.onclick = () => act(ok, () => send('/confirm', {result_id: r.result_id}));
    parts.push(ok, note(own ? 'You entered this. A different member must confirm it.' : 'Entered by ' + r.entered_by + '.'));
    if (own && !who.second_member) {
      const alone = el('button', 'secondary-button', 'Self-confirm (no second member)');
      alone.onclick = () => act(alone, () => send('/confirm', {result_id: r.result_id, self_confirm: true}));
      parts.push(alone, note('The row will be marked SELF-CONFIRMED.'));
    }
  }
  if (r.confirm_status === 'SELF-CONFIRMED') {
    if (r.entered_by === (who.member_id || '')) return note('SELF-CONFIRMED. A second member can still confirm it.');
    const ok = el('button', 'primary-button', 'Confirm ' + r.outcome);
    ok.onclick = () => act(ok, () => send('/confirm', {result_id: r.result_id}));
    return el('div', 'settle', ok, note('Self-confirmed by ' + r.entered_by + '. Your confirm replaces that mark.'), said);
  }
  const outcome = choose('Outcome', ['WIN', 'LOSS', 'VOID', 'UNSETTLED']);
  const reason = choose('Void reason', r.market_type === 'FUTURES' ? ['ABANDONED', 'POSTPONED', 'NOT_HELD'] : ['ABANDONED', 'POSTPONED']);
  reason.hidden = true;
  outcome.onchange = () => { reason.hidden = outcome.value !== 'VOID'; };
  const url = el('input', 'field');
  url.type = 'url';
  url.placeholder = r.authority ? 'https://www.' + r.authority + '/\u2026' : 'No authority registered';
  url.inputMode = 'url';
  url.setAttribute('aria-label', 'Official result link (official_source_url)');
  const go = el('button', 'secondary-button', r.outcome ? 'Replace result' : 'Record result');
  go.onclick = () => act(go, () => {
    const body = {result_id: 'R-' + r.ticket_id + '-' + Date.now(), ticket_id: r.ticket_id,
      outcome: outcome.value, official_source_url: url.value.trim()};
    if (outcome.value === 'VOID') body.void_reason = reason.value;
    if (r.result_id) body.supersedes = r.result_id;
    return send('/settle', body);
  });
  parts.push(outcome, reason, url, go, said);
  return el('div', 'settle', ...parts);
}

// Today is the owner's own picture, cut into pieces, with live figures laid on it.
// Numbers below are pixel positions in that 1152 x 2048 picture.
function piece(src, x0, y0, width, height) {
  const node = el('div', 'piece', image(src));
  node.put = (content, x, y, size, cls) => {
    const item = el('span', 'on ' + (cls || ''), content);
    item.style.left = (x - x0) / width * 100 + '%';
    item.style.top = (y - y0) / height * 100 + '%';
    item.style.fontSize = size / width * 100 + 'cqw';
    node.append(item);
    return item;
  };
  node.tap = (label, hash, x, y, w, h) => {
    const a = link('tap', hash);
    a.setAttribute('aria-label', label);
    a.style.left = (x - x0) / width * 100 + '%';
    a.style.top = (y - y0) / height * 100 + '%';
    a.style.width = w / width * 100 + '%';
    a.style.height = h / height * 100 + '%';
    node.append(a);
  };
  return node;
}
const money = v => v ? dollars(v) : dash;
const tick = (node, key, value) => { node.dataset.tick = key; node.dataset.price = value || ''; };
function todayArt(data) {
  const cards = data.cards.filter(ahead);
  const c = cards.find(x => x.selection_source === 'FUSION') || cards[0];
  const top = piece('/d-top.webp', 22, 72, 1108, 946);
  top.put(cards.length + (cards.length === 1 ? ' RACE' : ' RACES'), 490, 954, 25, 'chip');
  top.tap('Known issues', '#feedback', 58, 105, 94, 84);
  top.tap('Profile', '#profile', 1004, 103, 96, 86);
  if (!c) {
    return [top, box(head('No race to run'), el('p', 'muted',
      'Next meeting: ' + (data.next_meeting_utc ? when(data.next_meeting_utc) : 'none loaded')))];
  }
  const locked = Boolean(c.price_taken);
  const panels = piece('/d-panels.webp', 22, 1018, 1108, 402);
  panels.put(locked ? 'LOCKED PRICE (AUD)' : 'PRICE NOW (AUD)', 308, 1157, 22);
  const figure = panels.put(money(locked ? c.price_taken : c.price), 298, 1211, 66, 'gold');
  tick(figure, 'top ' + c.ticket_id, locked ? c.price_taken : c.price);
  if (locked) figure.dataset.count = c.price_taken;
  panels.put(money(c.floor_price), 190, 1334, 40, 'gold');
  panels.put(c.confidence ? (c.confidence * 100).toFixed(1) + '%' : dash, 857, 1177, 56, 'gold');
  panels.put('UNCALIBRATED', 857, 1250, 20);
  panels.put(c.stake ? c.stake.toFixed(1) + '% OF BANK' : dash, 672, 1345, 28, 'gold left');
  if (c.confidence) {
    const arc = svg('svg', {viewBox: '0 0 100 100', class: 'arc'}, svg('circle', {cx: 50, cy: 50, r: 45,
      pathLength: 100, 'stroke-dasharray': c.confidence * 100 + ' 100', transform: 'rotate(-90 50 50)'}));
    panels.put(arc, 697, 1187, 102);
    const fill = panels.put('', 766, 1224, 10, 'fill left');
    fill.style.width = c.confidence * 259 / 1108 * 100 + '%';
  }
  panels.tap('Open the card for ' + raceName(c), cardHash(c), 68, 1036, 1018, 344);
  const tiles = cards.map(x => {
    const hound = x.sport === 'GRY';
    const t = piece(hound ? '/d-tile-hound.webp' : '/d-tile-horse.webp', 64, 1496, 500, 314);
    t.put((SPORTS[x.sport] || x.sport).toUpperCase() + (x.race_no ? ' \u2013 RACE #' + x.race_no : ''), 313, 1616, 30);
    t.put(x.price_taken ? 'LOCKED PRICE' : 'PRICE NOW', 196, 1676, 21);
    tick(t.put(money(x.price_taken || x.price), 200, 1714, 38, 'gold'), x.ticket_id, x.price_taken || x.price);
    t.put(money(x.floor_price), 427, 1714, 38, 'gold');
    t.tap(raceName(x), cardHash(x), 64, 1496, 500, 314);
    return t;
  });
  const divider = piece('/d-divider.webp', 22, 1420, 1108, 74);
  return [top, panels, divider, el('div', 'tiles', ...tiles),
    el('div', 'under', cta(premium() ? 'View Full Card' : 'View Full Card with PREMIUM, AUD $49/month', raceName(c), cardHash(c)))];
}

const screens = {
  async today() {
    if (!navigator.onLine) return offlineScreen();
    const data = await api('/cards');
    return todayArt(data);
  },
  async locked(id) {
    if (!id) return screens.today();
    if (premium()) return screens.card(id);
    const c = await getCard(id);
    const hidden = label => cell(label, 'PREMIUM', 'only', 'num');
    return [brand(badge('Locked card', 'lock')), edgeHero(c),
      box(el('div', 'operator', el('span', 'mark', glyph('lock')),
          el('div', 'grow', micro('Full intelligence'), el('h2', '', 'Locked Card Details'), el('span', 'muted small', raceName(c) + ' \u2022 ' + about(c))),
          cell(c.price_taken ? 'Locked price' : 'Price now', c.price_taken ? lockedPrice(c) : price(c.price), 'AUD decimal', 'price big')),
        el('div', 'badges', badge('Premium'), badge('Paper trial'), badge('No wager'))),
      box(strip(hidden('Selection'), hidden('Floor price'), hidden('Confidence')),
        row('Paper stake', 'PREMIUM only'), row('Gate results', 'PREMIUM only'), row('Price lines', 'PREMIUM only'), row('Falsifier', 'PREMIUM only')),
      cta('View Full Card with PREMIUM, AUD $49/month', asAt(c), '#premium'),
      secondary('Back to Today', '#today')];
  },
  async card(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    const [data, d] = await Promise.all([getData(id), api('/self-test')]);
    const c = data.card, at = encodeURIComponent(c.ticket_id), g = gateStates(d, c);
    const top = edgeHero(c);
    if (c.price_taken) top.dataset.locked = '1';
    const why = (icon, strong, small, mark) => item(icon, strong, small, el('span', 'tick', mark));
    const separated = c.gates_failed === null || c.gates_failed === 'no reads' ? null : !c.gates_failed.split(',').includes('separation');
    return [brand(badge(c.price_taken ? 'Locked card' : 'Not locked', 'lock')), top,
      el('div', 'head', link('', '#today', '\u2039 Back to Today\u2019s Card'), micro(c.lock_time_utc ? 'Issued ' + clock(c.lock_time_utc) : 'Not issued')),
      box(head(c.selection, badge(c.price_taken ? 'Locked at issue' : 'Not locked')), note(raceName(c) + ' \u2022 ' + about(c)),
        why('card', 'Model separation', separated === null ? 'Not run for this race' : separated ? 'Clear of an even share of the field' : 'Too close to an even share of the field',
          separated === null ? dash : separated ? '\u2713' : '\u2717'),
        why('evidence', 'Price against floor', c.floor_price ? (belowFloor(c) ? 'Below floor, passed flagged' : 'At or above floor') + ' \u2022 uncalibrated' : 'No floor for this race',
          c.floor_price && !belowFloor(c) ? '\u2713' : dash),
        why('safer', 'All gates reviewed', flaggedWords(g), gateCount(g)),
        c.lock_hash ? row('Lock hash', c.lock_hash.slice(0, 12)) : null),
      box(strip(cell('Locked price', lockedPrice(c), 'Decimal \u2022 AUD'), cell('Floor price', price(c.floor_price), 'Uncalibrated'),
          cell('Confidence', c.confidence ? (c.confidence * 100).toFixed(1) + '%' : dash, 'Uncalibrated'),
          cell('Paper stake', c.stake ? c.stake.toFixed(2) + '%' : dash, 'Of bank \u2022 paper')),
        note(c.closing_price ? 'Closing price ' + dollars(c.closing_price) : asAt(c))),
      grid('', box(head('Evidence'), spark(c.points)), noFalsifier()),
      el('div', '', bar(g.passed || 0, g.total), note(g.passed === null ? 'Gates not run' : g.passed + ' of ' + g.total + ' gates passed')),
      box(item('card', 'Full Analysis', 'Price movement and model', null, '#analytics/' + at),
        item('evidence', 'Gate results', 'Evidence gates', null, '#gates/' + at),
        item('ledger', 'Paper Trial Log', 'Track this card on the ledger', null, '#ledger')),
      box(head('All runners'), ...(data.runners.length ? data.runners.map(r => row(r.name, price(r.points[r.points.length - 1])))
        : [note('Prices start with the next fetch.')])),
      cta('View Operator Rows', atIssue(c), '#operators/' + at)];
  },
  async operators(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    const [c, ops] = await Promise.all([getCard(id), api('/operators')]);
    const foot = () => strip(cell('Floor price', price(c.floor_price), null, 'num'),
      cell('Paper stake', c.stake ? c.stake.toFixed(2) + '% of bank' : dash, null, 'num'));
    const one = ([key, name]) => {
      const found = ops.operators.find(o => o.operator_id.startsWith(key)) || {};
      const url = found.deep_link_template;
      const out = url ? el('a', 'primary-button small-button', 'Open operator') : el('span', 'secondary-button small-button', 'No verified link');
      if (url) { out.href = url; out.target = '_blank'; out.rel = 'noopener noreferrer'; }
      return box(el('div', 'operator', el('span', 'mark', name[0]),
        el('div', 'grow', el('strong', '', name), el('span', 'muted small', 'Price not held'),
          key === 'tabtouch' ? badge('Unverified', null, 'off') : null),
        el('span', 'price', dash), out), foot());
    };
    return [masthead(), title('OPERATOR ROWS', el('div', 'inner-panel', micro('Price checked'),
        el('span', 'small', c.fetched_at_utc ? clock(c.fetched_at_utc) : none))), micro('Decimal odds (AUD)'),
      box(el('div', 'operator', headSlot(c.sport), el('div', 'grow', el('strong', '', raceName(c)), el('span', 'muted small', about(c) + ' \u2022 ' + c.selection)),
        cell('Held price', price(c.price)))),
      el('section', 'card best', el('span', 'ribbon', 'ONLY PRICE HELD'), el('div', 'operator', el('span', 'mark', 'B'),
        el('div', 'grow', el('strong', '', 'Betfair exchange'), el('span', 'muted small', asAt(c))),
        el('span', 'price big', price(c.price))), foot()),
      ...BOOKS.map(one),
      box(head('Operator prices absent'), note('Only Betfair is held. A best price needs TABtouch, Sportsbet and Ladbrokes.')),
      box(head('No wager placed in app'), note('Bets are not placed in this app. A link opens the operator only. Odds may change before you confirm.')),
      secondary('Back to Card Detail', '#card/' + encodeURIComponent(id))];
  },
  async analytics(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    const [c, d] = await Promise.all([getCard(id), api('/self-test')]);
    const points = c.points, g = gateStates(d, c);
    const change = points.length > 1 ? (points[points.length - 1] / points[0] - 1) * 100 : null;
    return [crest(), title('ANALYTICS DETAIL'), note(raceName(c) + ' \u2022 ' + c.selection),
      box(pillHead('PRICE MOVEMENT', change === null ? null : badge((change > 0 ? '+' : '') + change.toFixed(1) + '%')),
        spark(points), strip(cell('Last price', price(c.price), 'AUD decimal'), cell('Floor price', price(c.floor_price), 'Uncalibrated'),
          cell('Movement', change === null ? dash : (change > 0 ? '+' : '') + change.toFixed(1) + '%', 'Since first fetch'))),
      grid('', box(pillHead('CONFIDENCE'), ring(c.confidence), el('div', 'micro center', 'Model \u2022 Uncalibrated')),
        box(pillHead('PRICE MODEL'), row('Locked', price(c.price_taken)), row('Floor', price(c.floor_price)),
          row('Paper stake', paperStake(c)), row('Closing', price(c.closing_price)))),
      box(pillHead('MODEL METRICS'), strip(cell('Gates passed', gateCount(g), flaggedWords(g)),
          cell('Sample size', dash, 'Not measured'), cell('Wilson interval', dash, 'Not measured')),
        row('Liquidity', 'Not available'), row('Anomaly Detection', 'Not measured')),
      primary('Back to Card Detail', '#card/' + encodeURIComponent(id))];
  },
  async gates(id) {
    const [d, data] = await Promise.all([api('/self-test'), api('/cards')]);
    const upcoming = data.cards.filter(ahead);
    const c = id ? await getCard(id) : upcoming[0] || data.cards[data.cards.length - 1] || null;
    const g = gateStates(d, c);
    const gateRow = (name, i) => {
      const state = g.state(name);
      const kind = state === 'FAIL' ? ' bad' : state === 'PASS' ? '' : ' none';
      const tone = state === 'FAIL' ? 'fail' : state === 'PASS' ? 'pass' : state === 'NOT RUN' ? 'idle' : 'flag';
      return el('div', 'gate-row', el('span', 'gate-fill' + kind), el('span', 'mark', String(i + 1)),
        el('div', 'grow', el('strong', '', GATE_LABELS[name] || name)),
        el('span', 'small state ' + tone, state.startsWith('PASS') ? el('span', 'tickmark', '\u2713 ') : null, state));
    };
    return [brand(), title('EVIDENCE GATES'),
      note(c ? raceName(c) + ' \u2022 checked on ' + (premium() ? c.gates_pick || c.selection : 'PREMIUM only') : 'No race to show.'),
      upcoming.length > 1 ? el('div', 'chips', ...upcoming.map(x => link('badge' + (c && x.ticket_id === c.ticket_id ? '' : ' off'),
        '#gates/' + encodeURIComponent(x.ticket_id), raceName(x)))) : null,
      box(head('Nine hard gates', badge(gateCount(g))), note(flaggedWords(g)), ...d.gates.map(gateRow)),
      box(head('Separation and floor'), ...d.extra_checks.map((n, i) => gateRow(n, d.gates.length + i))),
      box(head('Liquidity'), row('Market liquidity', 'Not available'), note('No volume in the feed. Not one of the nine.')),
      note((d.calibration_exists ? 'Calibration is enforced.' : 'Uncalibrated: rules not yet tested against results. Calibration is enforced once it exists.') +
        ' Coverage is from racecard fields only.'),
      note('Weather data by Open-Meteo.com (CC BY 4.0).'),
      box(head('Constitution'), d.constitution ? el('pre', '', d.constitution) : note('Not loaded on this server.'),
        row('Playbook hash', d.playbook_hash || 'Not loaded')),
      id && c ? primary('Back to Card Detail', '#card/' + encodeURIComponent(id)) : null];
  },
  async ledger() {
    const [d, self, cards, who] = await Promise.all([api('/ledger'), api('/self-test'), api('/cards'), api('/me')]);
    const line = (cells, kind) => el('tr', '', ...cells.map(x => el(kind, '', x)));
    const day = iso => iso ? new Date(iso).toLocaleDateString('en-AU', {timeZone: 'Australia/Perth', day: 'numeric', month: 'short'}) : none;
    const signed = v => (v > 0 ? '+' : '') + v.toFixed(1) + '%';
    const clvCell = v => el('div', '', el('span', '', v === null ? dash : signed(v)), clvBar(v));
    const paper = r => !r.price_taken || !r.stake ? dash : r.outcome === 'WIN' ? '+' + (r.stake * (r.price_taken - 1)).toFixed(2) + '%'
      : r.outcome === 'LOSS' ? '-' + r.stake.toFixed(2) + '%' : dash;
    const stateWord = r => !r.outcome ? 'No result' : r.outcome + ' ' + r.confirm_status;
    const rows = d.rows.flatMap(r => {
      const form = el('details', '', el('summary', '', !r.outcome ? 'Record result' : r.confirm_status === 'CONFIRMED' ? 'Confirmed' : r.confirm_status === 'SELF-CONFIRMED' ? 'SELF-CONFIRMED' : r.outcome === 'UNSETTLED' ? 'UNSETTLED \u2022 resolve' : 'UNCONFIRMED \u2022 confirm'),
        settleForm(r, who));
      const holder = el('td', '', form);
      holder.colSpan = 7;
      return [line([day(r.event_start_utc || r.entered_at_utc), raceName(r),
        r.price_taken ? dollars(r.price_taken) : dash, r.closing_price ? dollars(r.closing_price) : r.price_taken ? 'Pending' : dash,
        clvCell(r.clv), stateWord(r), paper(r)], 'td'), el('tr', 'action', holder)];
    });
    const settled = d.rows.filter(r => (r.confirm_status === 'CONFIRMED' || r.confirm_status === 'SELF-CONFIRMED') && (r.outcome === 'WIN' || r.outcome === 'LOSS'));
    const rate = settled.length ? (100 * settled.filter(r => r.outcome === 'WIN').length / settled.length).toFixed(1) + '%' : dash;
    const measured = settled.filter(r => r.clv !== null);
    const average = measured.length ? signed(measured.reduce((t, r) => t + r.clv, 0) / measured.length) : dash;
    const upcoming = cards.cards.filter(ahead);
    const g = gateStates(self, upcoming.find(x => x.selection_source === 'FUSION') || upcoming[0] || null);
    const chainWords = {VERIFIED: 'VERIFIED', BROKEN: 'BROKEN', EMPTY: 'NOTHING TO VERIFY'};
    const key = (icon, name, small) => el('div', 'cell', glyph(icon), el('strong', '', name), el('span', 'muted small', small));
    return [brand(),
      el('div', 'hero tall', image('/hero-ledger.webp', 'Two gold boxers'), el('div', 'shade', el('div', 'hero-text', micro('Ledger'),
        el('h1', '', 'RECORD & EVIDENCE GATES'), el('div', 'small', 'Paper trial. Every selection logged.'), badge('Paper trial \u2022 No wager placed in app')))),
      grid('four', box(cell('Strike rate', rate, settled.length + ' settled')), box(cell('Wilson', dash, 'Not measured')),
        box(cell('Gates', gateCount(g), 'Next card')), box(cell('Avg CLV', average, measured.length + ' measured'))),
      box(head('Sign-off', badge(d.blockers.length ? 'Blocked' : 'Nothing outstanding', null, d.blockers.length ? 'loss' : '')),
        ...d.blockers.map(note), note('Races and futures. A self-confirm does not move the trial out of PENDING.')),
      box(head('Price model (AUD)'), strip(key('lock', 'Locked price', 'At issue'), key('card', 'Floor price', 'Minimum odds'),
        key('ledger', 'Paper stake', '% of bank'))),
      box(head('Ledger record', badge(d.rows.length + (d.rows.length === 1 ? ' lock' : ' locks'))), rows.length ? null : note('No locked card yet.'),
        el('div', 'scroll', el('table', 'ledger-table', line(['Date', 'Card', 'Locked', 'Closing', 'CLV', 'Result', 'Paper P/L'], 'th'), ...rows)),
        rows.length ? null : clvBar(null), note('CLV is locked over closing price, less one. A full bar is 10%.')),
      box(head('Hash chain', badge(chainWords[d.chain.status], null, d.chain.status === 'BROKEN' ? 'loss' : '')),
        note(d.chain.tickets_checked + (d.chain.tickets_checked === 1 ? ' lock, ' : ' locks, ') + d.chain.results_checked + ' results checked.'),
        d.chain.failures.length ? note(d.chain.failures.join(', ')) : null),
      secondary('Evidence Gates', '#gates')];
  },
  async premium() {
    const start = el('button', 'secondary-button', 'Start PREMIUM \u2014 not on sale yet');
    start.disabled = true;
    return [brand(badge('Premium', 'lock')), hero('/hero-card.webp', 'Gold glove with a horse and a greyhound'),
      box(micro('Full intelligence'), el('div', 'verdict', 'PREMIUM'), el('span', 'price big', 'AUD $49/month'),
        note('Subscription. Cancel any time. No charge per card. Not on sale yet, so nothing can be charged.')),
      box(head('The Full Card'), ...['Selection', 'Locked and floor price', 'Operator prices', 'Model and Wilson interval',
        'Sample size and paper stake', 'Price movement', 'Anomaly Detection score', 'Nine gates breakdown', 'Falsifier block']
        .map(t => row(t, badge('Planned', null, 'off')))),
      start, secondary('Not now', '#today'), note('Bets are not placed in this app. Paper stake only.')];
  },
  async support() {
    const out = (icon, strong, small, href) => {
      const a = item(icon, strong, small, el('span', 'muted', '\u203a'));
      const l = el('a', 'row', ...a.childNodes);
      l.href = href; l.target = '_blank'; l.rel = 'noopener noreferrer';
      return l;
    };
    const stop = 'https://www.betstop.gov.au/', help = 'https://www.gamblinghelponline.org.au/';
    return [crest(), el('h1', 'center', 'SAFER GAMBLING'), el('p', 'muted small center', 'Health first. Support beside the record.'),
      box(item('card', 'Paper trial only', 'No wager placed in app.')),
      box(head('Take control'), item('safer', 'Deposit Limits', 'Set these with your operator, daily, weekly or monthly in AUD'),
        item('today', 'Take a Break', 'Set this with your operator'),
        out('safer', 'Self-Exclusion', 'BetStop, the national register', stop)),
      box(head('Health & support'), out('health', 'Affordability Check', 'Advice from Gambling Help Online', help),
        out('health', 'Counselling Support', 'Free, confidential chat and advice', help)),
      box(micro('Need to talk?'), head('Gambling Help'), el('span', 'price big', '1800 858 858'), note('Free, confidential. 24/7.'),
        link('primary-button', 'tel:1800858858', 'Call Now')),
      secondary('Feedback', '#feedback')];
  },
  async feedback() {
    let chosen = 'App Issue';
    const choices = [['issues', 'App Issue', 'Crashes, loading, layout or navigation'],
      ['card', 'Odds & Prices', 'Delayed or wrong prices'], ['ledger', 'Records & Sync', 'Selections or last sync'],
      ['profile', 'Account', 'Token, profile or membership'], ['feedback', 'Something Else', 'General feedback']]
      .map(([icon, name, small]) => {
        const b = el('button', 'choice', glyph(icon), el('div', 'grow', el('strong', '', name), el('span', 'muted small', small)));
        b.type = 'button';
        b.setAttribute('aria-pressed', String(name === chosen));
        b.onclick = () => { chosen = name; choices.forEach(x => x.setAttribute('aria-pressed', String(x === b))); };
        return b;
      });
    const message = el('textarea', 'field');
    message.maxLength = 1000;
    message.placeholder = 'Describe what happened, when it occurred, and what you expected to see\u2026';
    message.setAttribute('aria-label', 'Your message');
    const send = el('button', 'primary-button', 'SEND FEEDBACK');
    send.onclick = () => {
      location.href = 'mailto:Ironroseentertainment@outlook.com?subject=' + encodeURIComponent('Feedback: ' + chosen) +
        '&body=' + encodeURIComponent(message.value);
    };
    const issues = ['Prices come from a delayed Betfair feed. They are not live.',
      'Uncalibrated: no probability here has been tested against results.',
      'Racing only.', 'Price lines start from the first fetch after 28 December.',
      'Operator prices are absent. Only Betfair is held.',
      'Only approved members can record results.',
      'Operator links are not an account or bet test.'];
    return [crest(), el('h1', '', 'Feedback'), note('Tell us what\u2019s working and what isn\u2019t.'), micro('What broke?'),
      ...choices, micro('Your message'), message, send, note('Opens your email app. Attach a screenshot there.'),
      box(head('Known issues', badge(issues.length + ' open')), ...issues.map(note)),
      secondary('Back to Support', '#support')];
  },
  async profile() {
    const input = el('input', 'field');
    input.type = 'password';
    input.autocomplete = 'off';
    input.placeholder = token() ? 'Token saved on this device' : 'Paste token';
    input.setAttribute('aria-label', 'Access token');
    const save = el('button', 'primary-button', 'Save token');
    save.onclick = async () => {
      // Only the part before the colon is the bearer token.
      if (!keep('token', input.value.trim().split(':')[0])) return;
      if (window.caches) await caches.delete(DATA_CACHE);
      render();
    };
    const preview = el('button', 'secondary-button', premium() ? 'Show the FREE view' : 'Preview the PREMIUM view');
    preview.onclick = () => { if (keep('premiumPreview', premium() ? '0' : '1')) render(); };
    const planned = () => badge('Planned', null, 'off');
    const trial = el('span', '', 'Needs a token');
    const memberRows = el('div', '', note('Not signed in.'));
    const access = box(head('Access'), memberRows,
      stored('member') ? null : el('details', '', el('summary', '', 'Use a test token'), input, save),
      el('div', 'extra', row('Trial state', trial)));
    if (token()) api('/me').then(who => memberRows.replaceChildren(...(who.member_id
      ? [row('Member', who.member_id), row('Renews on use, until', when(who.expires_at_utc)), row('Can record results', who.can_settle ? 'Yes' : 'No')]
      : [note('Using a pasted test token.')]))).catch(e => memberRows.replaceChildren(note(e.message)));
    const view = el('div', 'toggle');
    const full = stored('detail') === '1';
    [['0', 'Simple'], ['1', 'Full Detail']].forEach(([value, text]) => {
      const b = el('button', (value === '1') === full ? 'primary-button small-button' : 'secondary-button small-button', text);
      b.onclick = () => { if (keep('detail', value)) render(true); };
      view.append(b);
    });
    const out = [crest(), el('h1', 'center', 'SETTINGS & HEALTH SUPPORT'),
      el('p', 'muted small center', 'Manage your experience. We\u2019re here to help.'), view,
      stored('member') ? null : access,
      box(head('Settings'), item('issues', 'Notifications', 'Selections and results', planned()),
        item('ledger', 'Odds Format', 'Decimal (AUD)'), item('feedback', 'Language', 'English (AU)'),
        item('settings', 'Appearance', 'Dark only'), item('lock', 'Data & Privacy', 'Your information, your control', planned())),
      box(head('Health & support'), item('feedback', 'Contact Support', 'Send feedback', null, '#feedback'),
        item('health', 'Your Wellbeing', 'Limits and help', null, '#support')),
      box(head('Safer gambling'), item('today', 'Reality Check', 'Reminders as you play', planned()),
        item('safer', 'Self-Exclusion', 'And other controls', null, '#support')),
      box(head('Members', badge(premium() ? 'Premium active' : 'Premium inactive', null, premium() ? '' : 'off')),
        row('Subscription', 'AUD $49/month'), premium() ? note('Trial: every member is PREMIUM ACTIVE. No subscription exists and nothing is charged.') : null,
        preview, secondary('View PREMIUM', '#premium'))];
    try {
      if (stored('member')) out.push(access);
      const [version, ledger] = await Promise.all([api('/version'), api('/ledger')]);
      trial.textContent = ledger.trial_state;
      out.push(el('div', 'extra', note('Version ' + version.commit + ' \u00b7 ' + version.mode)));
    } catch (e) { out.push(note(e.message)); }
    return out;
  },
  async offline() { return offlineScreen(); }
};
// Older links keep working.
const ALIASES = {settings: 'profile', issues: 'feedback', 'self-test': 'gates'};

// Motion carries a change in a value or a screen; nothing else moves. Off when reduced motion is asked for.
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const move = (node, frames, duration, delay) =>
  node.animate(frames, {duration, delay: delay || 0, easing: 'ease-out', fill: 'backwards'});

// Numbers count up with the ring or the lock.
function countTo(node, target, ms, format) {
  const start = performance.now();
  const step = now => {
    const t = Math.min(1, Math.max(0, (now - start) / ms));
    node.textContent = format(t < 1 ? target * (1 - (1 - t) ** 3) : target);
    if (t < 1) requestAnimationFrame(step);
  };
  node.textContent = format(0);
  requestAnimationFrame(step);
}

// Once per mount: never on a refresh.
function enter() {
  if (still()) return;
  [...view.querySelectorAll('.card, .piece, .gate-row')].slice(0, 8).forEach((n, i) => {
    n.style.animationDelay = i * 40 + 'ms';
    n.classList.add('rise');
  });
  view.querySelectorAll('.spark .trend').forEach(path => {
    const wide = path.ownerSVGElement.clientWidth, length = path.getTotalLength() * wide / 300 + wide;
    path.animate([{strokeDasharray: '0 ' + length}, {strokeDasharray: length + ' ' + length}], {duration: 600, easing: 'ease-out'});
  });
  view.querySelectorAll('.ring .fill, .arc circle').forEach(c =>
    c.animate([{strokeDasharray: '0 100'}, {strokeDasharray: c.getAttribute('stroke-dasharray')}], {duration: 700, easing: 'ease-out'}));
  view.querySelectorAll('.ring .price').forEach(n => {
    const share = parseFloat(n.textContent);
    if (share) countTo(n, share, 700, v => v.toFixed(1) + '%');
  });
  view.querySelectorAll('.tickmark').forEach((n, i) =>
    n.animate([{opacity: 0, transform: 'scale(0)'}, {opacity: 1, transform: 'scale(1)'}],
      {duration: 120, delay: i * 120, easing: 'ease-out', fill: 'backwards'}));
  if (view.querySelector('[data-locked]')) {
    view.querySelectorAll('[data-count]').forEach(n => countTo(n, Number(n.dataset.count), 300, dollars));
  }
}

// A price that moved slides in and flashes: gold for up, red for down.
const lastPrice = new Map();
function ticked() {
  view.querySelectorAll('[data-tick]').forEach(n => {
    const now = Number(n.dataset.price), before = lastPrice.get(n.dataset.tick);
    lastPrice.set(n.dataset.tick, now);
    if (!before || !now || before === now || still()) return;
    n.animate([{transform: 'translateY(' + (now > before ? '40%' : '-40%') + ')'}, {transform: 'none'}],
      {duration: 180, easing: 'ease-out', composite: 'add'});
    n.classList.remove('up', 'down');
    void n.offsetWidth;
    n.classList.add(now > before ? 'up' : 'down');
  });
}

let latest = 0;
async function render(quiet) {
  const [name, ...rest] = (location.hash.slice(1) || 'today').split('/');
  const wanted = Object.hasOwn(ALIASES, name) ? ALIASES[name] : name;
  const screen = Object.hasOwn(screens, wanted) ? wanted : 'today';
  const mine = ++latest;
  document.body.classList.toggle('simple', screen === 'profile' && stored('detail') !== '1');
  document.querySelectorAll('nav a').forEach(a =>
    a.hash === '#' + ({card: 'today', locked: 'today', operators: 'today', analytics: 'today', offline: 'today', feedback: 'support', premium: 'profile'}[screen] || screen)
      ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  const arg = decodeURIComponent(rest.join('/'));
  const draw = async memory => {
    fromMemory = memory;
    const made = screens[screen](arg);
    try { return await made; }
    catch (e) {
      return navigator.onLine ? [brand(), box(head('Unavailable'), el('p', 'muted', e.message)), primary('Profile', '#profile')]
        : await offlineScreen();
    } finally { fromMemory = false; }
  };
  const show = (content, fresh) => {
    if (mine !== latest) return;
    document.body.dataset.screen = screen;
    view.replaceChildren(...content.filter(Boolean));
    ticked();
    if (fresh) { scrollTo(0, 0); enter(); }
  };
  if (quiet === true) return show(await draw(false), false);
  // Never leave the previous tab's page under the new tab: blank it unless the answer is instant.
  const waiting = setTimeout(() => show([brand(), note('Loading\u2026')], false), 120);
  const first = await draw(true);
  clearTimeout(waiting);
  show(first, true);
  // Then fetch again, and redraw only if something changed and nothing is being typed.
  const words = view.textContent;
  const next = await draw(false);
  const typing = view.querySelector('details[open]') || (document.activeElement && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName));
  if (mine === latest && !typing && el('div', '', ...next.filter(Boolean)).textContent !== words) show(next, false);
}

// The header light, and a quiet redraw when a fetch has written new prices.
async function poll() {
  if (document.hidden || !token() || !navigator.onLine) return;
  try {
    const res = await fetch('/status', {headers: {Authorization: 'Bearer ' + token()}});
    if (!res.ok) return;
    const before = status && status.last_fetch_utc;
    status = await res.json();
    document.querySelectorAll('.live').forEach(paintLive);
    const screen = (location.hash.slice(1) || 'today').split('/')[0];
    if (before && before !== status.last_fetch_utc && ['today', 'card', 'analytics', 'gates', 'ledger'].includes(screen) && !view.querySelector('details[open]')) render(true);  // never under an open form
  } catch (e) { /* the light keeps its last reading */ }
}

// Pull down at the top to fetch again: a gold line sweeps across.
let pullFrom = null;
addEventListener('touchstart', e => { pullFrom = scrollY === 0 ? e.touches[0].clientY : null; }, {passive: true});
addEventListener('touchend', e => {
  if (pullFrom !== null && e.changedTouches[0].clientY - pullFrom > 90) {
    const line = el('div', 'sweep');
    document.body.append(line);
    setTimeout(() => line.remove(), 900);
    render(true);
  }
  pullFrom = null;
}, {passive: true});

addEventListener('hashchange', () => render());
addEventListener('online', () => render());
addEventListener('offline', () => render());
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');
setInterval(poll, 15000);
join().finally(() => {
  render();
  poll();
});
if (token()) setTimeout(() => ['/cards', '/ledger', '/self-test', '/me', '/version'].forEach(p => api(p).catch(() => {})), 800);
