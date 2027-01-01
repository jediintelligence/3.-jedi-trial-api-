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
// Nothing here yet: one gold hairline draws itself, then one line of type.
const empty = text => el('div', 'hairline', el('p', 'muted small', text));
const none = 'Not recorded';
const startAt = iso => iso ? new Date(iso).toLocaleString('en-AU', {timeZone: 'Australia/Perth', weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'}) + ' AWST' : none;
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
// What a screen is drawn from when nobody is signed in: its shape, no data.
const EMPTY = {
  '/cards': {cards: []},
  '/ledger': {rows: [], blockers: ['Sign in to see what is outstanding.'], trial_state: 'PENDING', unconfirmed_count: 0,
    chain: {status: 'EMPTY', tickets_checked: 0, results_checked: 0, failures: []}},
  '/self-test': {gates: ['mode', 'quorum', 'slope', 'psi', 'band', 'fresh', 'veto', 'skeptic', 'coverage'], extra_checks: ['separation', 'floor'],
    calibration_exists: false, stub_mode: false, constitution: null, playbook_hash: null},
  '/boards?horizon=today': {singles: [], multis: [], best: [], rail: [], operators: [], commission: 0},
  '/top20': {singles: [], multis: {2: [], 5: [], 10: []}, proof: [], commission: 0, priced_utc: null},
  '/futures': {markets: [], book: [], owner: false, stake_range: [2, 3], exposure: 0, cap: 10},
  '/competitions': {competitions: [], owner: false},
  '/tracks': {unmatched: [], owner: false},
  '/operators': {operators: []},
  '/reports': {stopped: {checked: 0, passed: 0, counts: [], latest: []}, spread: [], calibration: {bands: [], fields: []}, disagreements: [], replay: [], coverage: []},
  '/scores': {recorded: 0, all_races: {races: 0}, same_races: [], locks: {}},
  '/agents/data': {agents: [], providers: [], switched_off: [], notes: [], proposals: [], used_today: 0, cap: 0, owner: false, throttled: false},
  '/record': {at_utc: null, total: {locks: 0, won: 0, lost: 0, net_dollars: 0, staked_dollars: 0, worst_run: 0}, line: [], picks: [], days: [], grid: [], big: null, tests: null},
  '/big5': {lists: {10: [], 15: [], 25: [], 'racing:10': [], 'racing:15': [], 'racing:25': []}, checks: [], score: [], at_utc: null, runs: 0, looked: 0, count: 0, commission: 0},
  '/me': {}, '/version': {commit: '', mode: ''}
};
let signedOut = false;
async function api(path) {
  if (signedOut && EMPTY[path]) return EMPTY[path];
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
// Daily picks are staked in dollars, long-range ones as a share of the bank.
const stakeText = c => !c.stake ? dash : c.market_type === 'FUTURES' ? c.stake.toFixed(2) + '% of bank' : dollars(c.stake);
const paperStake = c => num(stakeText(c));
const belowFloor = c => (c.gates_flags || '').includes('BELOW_FLOOR') && c.selection_source === 'FUSION';

const SPORTS = {TB: 'Horse', HRN: 'Harness', GRY: 'Greyhound', BOX: 'Boxing', AFL: 'AFL', NRL: 'NRL',
  WNBL: 'WNBL', NBA: 'NBA', TENNIS: 'Tennis', CRICKET: 'Cricket', COMBAT: 'UFC and boxing'};
// Supplied artwork by sport.
const ART = {TB: ['/hero-horse.webp', 'A bay horse at a gallop'], GRY: ['/hero-greyhound.webp', 'A black greyhound at full stretch'],
  HRN: ['/hero-harness.webp', 'A pacer and driver at speed'], BOX: ['/hero-ledger.webp', 'Two armoured boxers with gold gloves']};
const HEADS = {TB: '/head-horse.webp', HRN: '/head-horse.webp', GRY: '/head-greyhound.webp'};
// Where each header is cropped from, so the head stays in frame at 360 wide.
const FOCUS = {TB: '50% 35%', HRN: '50% 55%', GRY: '50% 52%', BOX: '50% 32%'};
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
  veto: 'Veto', skeptic: 'Skeptic', coverage: 'Coverage', separation: 'Separation', floor: 'Floor price', value: 'Fair price'};
const getData = id => api('/cards/' + encodeURIComponent(id));
const getCard = async id => (await getData(id)).card;
const ahead = c => new Date(c.event_start_utc) > new Date();
const raceName = c => c.venue ? c.venue + (c.race_no ? ' \u2013 Race ' + c.race_no : '') : SPORTS[c.sport] || c.sport;
const distance = c => (c.market_name || '').replace(/^R\d+\s+/, '');
const about = c => [c.sport === 'WNBL' ? 'WNBL' : null, distance(c), startAt(c.event_start_utc)].filter(Boolean).join(' \u2022 ');
const selection = c => premium() ? c.selection : 'PREMIUM only';
const cardHash = c => (premium() ? '#card/' : '#locked/') + encodeURIComponent(c.ticket_id);
function ageWarning(iso, limit = 30) {
  const age = (Date.now() - Date.parse(iso)) / 60000;
  if (!Number.isFinite(age)) return 'Time missing';
  if (age < -1) return 'Check clock';
  return age > limit ? 'Old • ' + Math.floor(age) + ' min' : '';
}
const asAt = c => c.fetched_at_utc ? [ageWarning(c.fetched_at_utc), 'Price at ' + clock(c.fetched_at_utc)].filter(Boolean).join(' • ') : 'Price time missing';

// Per gate, from what the fetch stored for this race. An unmeasured or
// uncalibrated gate passes, and says so on its row.
const marketOnly = c => Boolean(c && (c.gates_flags || '').includes('MARKET_ONLY'));
function gateStates(d, c) {
  if (marketOnly(c)) {  // price arithmetic only: the AI gates do not apply
    const out = (c.gates_failed || '').split(',');
    const used = ['mode', 'band', 'fresh'];
    const soft = n => !d.calibration_exists && !d.stub_mode && n === 'mode';
    return {state: n => !used.concat('separation').includes(n) ? 'NOT APPLIED' : out.includes(n) ? 'FAIL' : soft(n) ? 'PASS \u2022 FLAGGED, UNCALIBRATED' : 'PASS',
      passed: used.filter(n => !out.includes(n)).length, flagged: used.filter(n => soft(n) && !out.includes(n)).length, total: used.length, short: '3 of 9, AI layer absent'};
  }
  const failed = c && c.gates_failed !== null && c.gates_failed !== 'no reads' ? c.gates_failed.split(',') : null;
  const flags = (c && c.gates_flags) || '';
  const open = !d.calibration_exists && !d.stub_mode;
  const flag = n => open && n === 'mode' ? 'UNCALIBRATED' : open && (n === 'slope' || n === 'psi') ? 'UNMEASURED'
    : !d.stub_mode && n === 'veto' ? 'UNMEASURED' : n === 'quorum' && flags.includes('DEGRADED') ? 'DEGRADED'
    : n === 'floor' && flags.includes('BELOW_FLOOR') ? 'BELOW FLOOR' : open && n === 'floor' ? 'UNCALIBRATED' : '';
  const state = n => !failed ? 'NOT RUN' : failed.includes(n) ? 'FAIL' : flag(n) ? 'PASS \u2022 FLAGGED, ' + flag(n) : 'PASS';
  const passed = failed ? d.gates.filter(n => !failed.includes(n)).length : null;
  const flagged = failed ? d.gates.filter(n => !failed.includes(n) && flag(n)).length : 0;
  return {state, passed, flagged, total: d.gates.length};
}
const gateCount = g => g.passed === null ? 'Not run' : g.short || g.passed + '/' + g.total;
const flaggedWords = g => g.passed === null ? 'Not run for this race' : g.flagged ? g.flagged + ' passed flagged, not measured' : 'None flagged';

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
  node.lastChild.textContent = !status ? 'No status'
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
  el('div', 'grow', el('div', 'wordmark', 'J.E.D.I.'), micro('Sports Intelligence')), liveMark(), right || null);
// Centred header: today and operator pictures carry the full name and both buttons.
const masthead = () => el('header', 'mast full',
  el('div', 'tools', round('issues', '#feedback', 'Known issues'), liveMark(), round('profile', '#profile', 'Profile')),
  image('/glove.webp'), el('div', 'title', 'J.E.D.I. SPORTS INTELLIGENCE'), el('p', 'micro sports', SPORTS_LINE));
// Centred header: analytics, profile, support and feedback pictures.
const crest = () => el('header', 'mast', image('/glove.webp'), el('div', 'wordmark', 'J.E.D.I.'), micro('Sports Intelligence'), liveMark());
const hero = (src, alt, ...caption) => el('div', 'hero', image(src, alt), caption.length ? el('div', 'shade', ...caption) : null);
// Sports with no artwork get a plain heading, not an empty picture frame.
const edgeHero = c => !ART[c.sport] ? box(micro(SPORTS[c.sport] || c.sport), el('h1', '', 'EDGE CARD'), note(raceName(c))) : el('div', 'hero edge', art(c.sport), el('div', 'shade',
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
  const parts = [svg('path', {class: 'grid-line', d: 'M0 15H300M0 30H300M0 45H300M75 0V59M150 0V59M225 0V59'}), svg('path', {class: 'axis', d: 'M0 59H300M1 0V59'})];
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
  const ticks = Array.from({length: 60}, (_, i) => {
    const a = i * Math.PI / 30, long = i % 5 === 0, r1 = long ? 36.6 : 37.6, r2 = 39.4;
    return svg('line', {class: long ? 'tick-5' : 'tick-1', x1: 40 + r1 * Math.sin(a), y1: 40 - r1 * Math.cos(a), x2: 40 + r2 * Math.sin(a), y2: 40 - r2 * Math.cos(a)});
  });
  const parts = [svg('g', {class: 'bezel'}, ...ticks), svg('circle', {class: 'track', cx: 40, cy: 40, r: 32})];
  if (share) parts.push(svg('circle', {class: 'fill', cx: 40, cy: 40, r: 32, pathLength: 100,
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
  if (!['MATCH', 'LINE', 'FUTURES'].includes(r.market_type)) return note('This market type is not settled on this screen.');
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
  const outcome = choose('Outcome', ['Choose outcome', 'WIN', 'LOSS', 'VOID', 'UNSETTLED']);
  const reason = choose('Void reason', r.market_type === 'FUTURES' ? ['ABANDONED', 'POSTPONED', 'NOT_HELD'] : ['ABANDONED', 'POSTPONED']);
  reason.hidden = true;
  outcome.onchange = () => { reason.hidden = outcome.value !== 'VOID'; };
  const url = el('input', 'field');
  url.type = 'url';
  url.placeholder = r.authority ? 'https://www.' + r.authority + '/\u2026' : 'No authority registered';
  url.inputMode = 'url';
  url.setAttribute('aria-label', 'Official result link (official_source_url)');
  const go = el('button', r.outcome ? 'secondary-button' : 'primary-button', r.outcome ? 'Replace result' : 'Record result');
  go.onclick = () => act(go, () => {
    if (outcome.selectedIndex === 0) return Promise.reject(new Error('Choose the outcome first.'));
    const body = {result_id: 'R-' + r.ticket_id + '-' + Date.now(), ticket_id: r.ticket_id,
      outcome: outcome.value, official_source_url: url.value.trim()};
    if (outcome.value === 'VOID') body.void_reason = reason.value;
    if (r.result_id) body.supersedes = r.result_id;
    return send('/settle', body);
  });
  parts.push(outcome, reason, url, go, said);
  return el('div', 'settle', ...parts);
}

// A footer that stays above the nav.
const dock = (...children) => el('div', 'dock', ...children);
const chip = (text, cls) => el('span', 'chip ' + (cls || ''), text);
function todayScreen(data, waitingTracks) {
  const cards = data.cards.filter(x => ['TB', 'HRN', 'GRY'].includes(x.sport) && ahead(x));
  const c = cards.find(x => x.selection_source === 'FUSION') || cards[0];
  const header = el('header', 'today-head',
    el('div', 'tools', round('bell', '#feedback', 'Known issues'), round('profile', '#profile', 'Profile')),
    image('/t-mark.webp'), el('div', 'ruled', el('span', 'full-title', 'J.E.D.I. SPORTS INTELLIGENCE')),
    el('p', 'micro sports', SPORTS_LINE), liveMark());
  const panel = el('div', 'panel', image('/t-hero.webp', 'A gold horse and greyhound running'),
    el('div', 'chips3', el('span', 'c-live', el('span', 'dot'), 'Live racing'),
      el('span', 'c-dark', 'Today \u2022 ' + cards.length + (cards.length === 1 ? ' race' : ' races')), el('span', 'c-line', 'Race day \u2022 Track intel')));
  if (!c) {
    return [header, panel, box(head('No race to run'), el('p', 'muted',
      'Next meeting: ' + (data.next_meeting_utc ? startAt(data.next_meeting_utc) : 'none loaded')))];
  }
  const big = (x, cls) => {
    const value = x.price_taken || x.price;
    const node = el('span', 'price ' + cls, value ? dollars(value) : dash);
    node.dataset.tick = cls + ' ' + x.ticket_id;
    node.dataset.price = value || '';
    if (x.price_taken) node.dataset.count = value;
    return node;
  };
  const model = link('glass', cardHash(c), el('span', 'pill', 'PRICE MODEL'),
    micro(c.price_taken ? 'Locked price (AUD)' : 'Price now (AUD)'), big(c, 'big'),
    el('div', 'strip', el('div', 'cell', micro('Floor price'), el('span', 'price side', c.floor_price ? dollars(c.floor_price) : dash)),
      el('div', 'cell', micro('Odds basis'), el('span', 'basis', 'Decimal \u2022 AUD'))));
  const confidence = link('glass', cardHash(c), el('span', 'pill', 'CONFIDENCE'), ring(c.confidence), micro('Model \u2022 Uncalibrated'),
    el('div', 'strip', el('div', 'cell', micro('Paper stake'), el('span', 'basis', stakeText(c)))));
  const rank = x => (x.price_taken ? 0 : x.selection_source === 'FUSION' ? 1 : 2);
  const best = hounds => cards.filter(x => (x.sport === 'GRY') === hounds).sort((a, b) => rank(a) - rank(b))[0];
  let shown = [best(false), best(true)].filter(Boolean);
  if (shown.length < 2) shown = cards.slice(0, 2);
  const tiles = shown.map(x => {
    const hound = x.sport === 'GRY';
    const column = (label, node) => el('div', 'cell', micro(label), node);
    return link('glass tile2' + (x.price_taken ? ' locked' : ''), cardHash(x),
      image(hound ? '/t-hound.webp' : '/t-horse.webp'),
      el('h3', 'center', (SPORTS[x.sport] || x.sport) + (x.race_no ? ' \u2013 Race #' + x.race_no : '')),
      el('div', 'strip', column(x.price_taken ? 'Locked price' : 'Price now', big(x, 'side')),
        column('Floor', el('span', 'price side', x.floor_price ? dollars(x.floor_price) : dash))),
      el('div', 'micro center', 'Decimal odds \u2022 AUD'));
  });
  const ornament = side => { const i = image('/t-side-' + side + '.webp'); i.className = 'side ' + side; return i; };
  return [header, panel, el('div', 'flank', ornament('l'), ornament('r'), el('div', 'grid two', model, confidence)),
    el('div', 'divider', el('span', 'pill', 'TODAY\u2019S SELECTIONS')), el('div', 'grid two', ...tiles),
    waitingTracks ? secondary(waitingTracks + (waitingTracks === 1 ? ' track needs' : ' tracks need') + ' a state', '#boards') : null,
    secondary('Top 20 boards', '#boards'),
    dock(primary(premium() ? 'View Operator Rows' : 'View Full Card with PREMIUM, AUD $49/month',
      premium() ? '#operators/' + encodeURIComponent(c.ticket_id) : cardHash(c)))];
}

// Today at a glance: what is open, the first multis, and what is switched on.
const roundRows = r => !r ? [] : r.tests.map(t => row('Test ' + t.test + ' \u2022 ' + t.name, t.bets + ' of ' + t.of + ' bets \u2022 won ' + t.won + ', lost ' + t.lost
  + ', waiting ' + t.waiting + ' \u2022 ' + (t.net_dollars < 0 ? '-' : '+') + dollars(Math.abs(t.net_dollars))));
// The Coach's list: counted from finished picks, worst first, then what its AI would test next.
function planBox(p) {
  if (!p || !p.lines.length) return null;
  return box(head('What to work on'),
    ...p.lines.slice(0, 5).concat(p.lines.slice(5).filter(x => x.net_dollars > 0)).map(x => el('div', 'note-row',
      row(x.name, (x.net_dollars < 0 ? '-' : '+') + dollars(Math.abs(x.net_dollars))),
      note('Won ' + x.won + ' of ' + x.bets + '; the prices expected ' + x.expected + '. ' + x.do))),
    p.ideas.length ? micro('Coach AI: worth testing') : null, ...p.ideas.map(i => el('p', 'small', i)));
}
// The Big 5: the best big multis over 48 hours, searched again every few minutes.
const big_ = {pays: '10', pool: ''};
const inWords = p => 'about 1 in ' + Math.max(2, Math.round(1 / p));
const signed = n => (n < 0 ? '\u2212' : '+') + dollars(Math.abs(n));
function bigCard(m, n, commission) {
  const said = el('p', 'muted small', '');
  const bank = el('button', 'secondary-button small-button', 'Paper bet ' + dollars(MULTI_STAKE));
  bank.onclick = () => {
    const why = bankMulti(m, commission);
    said.textContent = why || 'Saved to the paper bank. No real bet was placed.';
    bank.disabled = !why;
  };
  const fresh = m.found_utc && Date.now() - new Date(m.found_utc) < 30 * 60000;
  return el('section', 'card big-card' + (n === 1 ? ' first' : ''),
    el('div', 'big-top', el('span', 'big-rank', String(n)),
      el('div', 'grow', micro(n === 1 ? 'Best of the five' : 'Pays'), el('span', 'big-pays', dollars(m.price)),
        el('span', 'muted small', '$10 would return ' + dollars(10 * netPrice(m.price, commission)))),
      el('div', 'big-side', fresh ? badge('New') : null, starLine(m.stars), el('span', 'num', inWords(m.p)))),
    el('div', 'big-legs', ...m.legs.map(l => el('div', 'big-leg', sportMark(l.sport),
      el('div', 'grow', el('strong', '', l.runner), el('span', 'muted small', [l.event, sayTime(l.start_utc)].filter(Boolean).join(' \u2022 '))),
      el('div', 'big-odds', el('span', 'num', dollars(l.price)), countdown(l.start_utc))))),
    el('div', 'trio', cell('Chance', (m.p * 100).toFixed(1) + '%'), cell('$100 brings back', dollars(m.back), 'on average'),
      cell('Backed legs', m.backed + ' of ' + m.legs.length, 'by form or AI')),
    el('div', 'tabs', bank, shareButton(() => ['The Big 5: number ' + n, dollars(m.price), inWords(m.p) + ' chance', m.legs.map(l => [l.runner, dollars(l.price)])])), said);
}
const watchRows = checks => checks.map(c => el('div', 'watch-row' + (c.ok ? '' : ' bad'), el('span', 'watch-mark', c.ok ? '\u2713' : '!'),
  el('strong', '', c.name), el('span', 'muted small', c.said)));
async function bigScreen() {
  const [d, kept] = await Promise.all([api('/big5'), api('/record').catch(() => ({}))]);
  const rows = d.lists[big_.pool + big_.pays] || [];
  return [brand(), el('div', 'hero big-hero', image('/hero-arena.webp', ''), el('div', 'shade', micro('Next 48 hours'), el('h1', '', 'The Big 5'))),
    jediMenu('big5'),
    el('section', 'card search-strip', el('div', 'head', el('strong', '', 'Always searching'), el('span', 'muted small', d.at_utc ? 'Last search ' + clock(d.at_utc) : 'Starting up')),
      d.at_utc ? el('div', 'trio', cell('Searches today', String(d.runs)), cell('This search', d.count.toLocaleString('en-AU'), 'combinations'),
        cell('Looked at today', d.looked.toLocaleString('en-AU'), 'combinations')) : null),
    toggles(big_.pool, [['', 'Everything'], ['racing:', 'Racing only']], v => { big_.pool = v; }),
    toggles(big_.pays, [['10', 'Pays $10+'], ['15', 'Pays $15+'], ['25', 'Pays $25+']], v => { big_.pays = v; }),
    note('Number 1 gives the most back for the risk. When two are close, the one our form and AI back goes first. These are hard to land: most will lose. Paper only.'),
    big_.pool ? note('Race prices only settle in the last minutes, so these chances are rougher and the price costs you more.') : null,
    ...(rows.length ? rows.map((m, i) => bigCard(m, i + 1, d.commission)) : [box(empty('Nothing with a settled price yet. It is searched again every five minutes.'))]),
    trackerBox(kept.big, big_.pool + big_.pays),
    box(head('Is the Big 5 winning?'), ...d.score.map(s => row((s.name.startsWith('racing') ? 'Racing $' : 'All $') + s.name.split(':').pop() + '+ \u2022 ' + s.won + ' of ' + s.bets + ' won', signed(s.net_dollars))),
      d.score.length ? note('Each day\u2019s five at $2 on paper, after commission.') : empty('Each day\u2019s five are kept from noon and marked when the last leg finishes.')),
    fold('Is everything working?', d.checks.filter(c => c.ok).length + ' of ' + d.checks.length + ' good', ...watchRows(d.checks))];
}
async function bigTeaser() {
  const d = await api('/big5').catch(() => null);
  if (!d) return null;
  const m = d.lists['10'][0], bad = d.checks.filter(c => !c.ok);
  return el('div', '', m ? link('card big-card first teaser', '#big5',
    el('div', 'big-top', el('span', 'big-rank', '1'), el('div', 'grow', micro('The Big 5 \u2022 next 48 hours'), el('span', 'big-pays', dollars(m.price)),
      el('span', 'muted small', m.legs.map(l => l.runner).join(' + '))), el('div', 'big-side', starLine(m.stars), el('span', 'num', inWords(m.p)))),
    el('span', 'see', 'See all five')) : null,
    el('div', 'watch-line' + (bad.length ? ' bad' : ''), bad.length ? 'Needs a look: ' + bad.map(c => c.name.toLowerCase()).join(', ') : 'All ' + d.checks.length + ' system checks are good'));
}
// How the paper bets stand, drawn from zero: right is up, left is down.
function scoreBoard(p) {
  if (!p || !p.lines.length) return null;
  const most = Math.max(...p.lines.map(x => Math.abs(x.net_dollars)), 1);
  return box(head('Winning and losing groups'),
    ...[...p.lines].sort((a, b) => b.net_dollars - a.net_dollars).map(x => {
      const fill = el('i', x.net_dollars < 0 ? 'down' : '');
      fill.style.width = Math.abs(x.net_dollars) / most * 50 + '%';
      return el('div', 'score-row', el('span', 'small', x.name), el('span', 'score-track', fill), el('span', 'num', signed(x.net_dollars)));
    }));
}
async function dashboardBox() {
  try {
    const [d, agents, scores] = await Promise.all([api('/boards?horizon=today'), api('/agents/data').catch(() => ({})), api('/scores').catch(() => ({}))]);
    const next = d.singles.filter(r => r.start_utc > new Date().toISOString()).sort((a, b) => a.start_utc < b.start_utc ? -1 : 1)[0];
    return el('div', 'stacked', scoreBoard(scores.plan), box(head('Race day'),
      row('Next to start', next ? [SPORTS[next.sport] || next.sport, next.event, startAt(next.start_utc)].filter(Boolean).join(' \u2022 ') : dash),
      row('Open this week', d.rail.filter(x => x.markets).map(x => x.name + ' ' + x.markets).join(', ') || dash),
      row('Multis in the next 24 hours', String(d.multis.length)),
      row('New paper picks', agents.engine ? (agents.engine.paused ? 'Paused' : 'On') : dash),
      ...d.multis.slice(0, 3).map(m => row(multiText(m), dollars(m.price) + ' \u2022 ' + (m.p * 100).toFixed(0) + '%')),
      note('Mostly market favourites, not predictions. Uncalibrated.'), primary('Top 20 most likely', '#top20'), secondary('Open multis', '#multis')), planBox(scores.plan));
  } catch (e) { return null; }
}

// A tapped lock: the server fetches this one market again, then locks at that price.
async function lockBox(c) {
  if (c.price_taken || !ahead(c) || c.gates_failed !== '' || c.veto_reason || !(marketOnly(c) || c.selection_source === 'FUSION')) return null;
  const owner = token() ? await api('/me').then(w => w.owner).catch(() => false) : false;
  if (!owner) return null;
  const said = el('p', 'muted small', '');
  const lock = el('button', 'primary-button', 'Lock at the live price');
  lock.onclick = async () => {
    lock.disabled = true;
    lock.textContent = 'Getting the price\u2026';
    try { await send('/cards/' + encodeURIComponent(c.ticket_id) + '/lock', {}); if (window.caches) await caches.delete(DATA_CACHE); render(true); }
    catch (e) {
      said.textContent = e.message;
      lock.textContent = e.message.startsWith('No price') ? 'No price' : 'Lock at the live price';
      lock.disabled = false;
    }
  };
  return box(head('Paper lock'), note('Records this pick at a fresh price. No bet is placed.'), lock, said);
}
const contributors = c => { try { return JSON.parse(c.agents || '[]'); } catch (e) { return []; } };
// Late news is typed by hand: there is no feed.
async function newsBox(c) {
  const owner = token() ? await api('/me').then(w => w.owner).catch(() => false) : false;
  const notes = c.notes || [];
  const parts = [head('Late news'), note('No news feed yet. Only notes typed here.'), ...notes.map(n => el('p', 'small', n))];
  if (owner) {
    const said = el('p', 'muted small', '');
    const text = el('textarea', 'field');
    text.maxLength = 300;
    text.placeholder = 'Type what you have heard';
    text.setAttribute('aria-label', 'Late news note');
    const save = el('button', 'secondary-button', 'Save note');
    save.onclick = () => act(said, save, () => send('/cards/' + encodeURIComponent(c.ticket_id) + '/note', {note: text.value}));
    parts.push(note('Saved notes are sent to the AI services. Nothing private.'), text, save, said);
  }
  return box(...parts);
}
// The boards, the slip and the futures book. The slip stays on this screen only.
const view_ = {horizon: 'today', board: 'singles', sport: ''};
const slip = new Map();
const shops = new Map();
let slipStake = '';
const pct = v => (v > 0 ? '+' : '') + (v * 100).toFixed(1) + '%';
const netPrice = (p, commission) => 1 + (p - 1) * (1 - commission);
const toggles = (current, choices, pick) => el('div', 'tabs' + (choices.length === 4 ? ' four' : choices.length === 5 ? ' five' : ''), ...choices.map(([value, text]) => {
  const b = el('button', value === current ? 'primary-button small-button' : 'secondary-button small-button', text);
  b.setAttribute('aria-pressed', String(value === current));
  b.onclick = () => { pick(value); render(true); };
  return b;
}));
const field = (text, type, value) => {
  const i = el('input', 'field');
  i.type = type;
  i.placeholder = text;
  i.setAttribute('aria-label', text);
  if (type === 'number') { i.inputMode = 'decimal'; i.step = '0.01'; }
  i.value = value || '';
  return i;
};
const kindWords = r => [r.two_way ? 'TWO-WAY' : null, r.market_type === 'LINE' ? 'LINE' : null].filter(Boolean).join(' \u2022 ');
// Bookmaker prices beside a pick, the highest marked. Sent only when a price service is connected.
// The bookmakers' own front pages. The app earns nothing from these and passes nothing to them.
const BOOK_SITES = {Sportsbet: 'https://www.sportsbet.com.au/', bet365: 'https://www.bet365.com.au/', TAB: 'https://www.tab.com.au/',
  TABtouch: 'https://www.tabtouch.com.au/', Ladbrokes: 'https://www.ladbrokes.com.au/', Neds: 'https://www.neds.com.au/'};
// What a chance rests on, opened by tapping the figure.
function evidenceBars(p, price, label) {
  const bar = (name, v) => { const fill = el('i'); fill.style.transform = 'scaleX(' + Math.max(0, Math.min(1, v)) + ')';
    return el('div', 'ev-row', el('span', '', name), el('span', 'ev-track', fill), el('span', 'num', (v * 100).toFixed(1) + '%')); };
  return el('details', 'evidence', el('summary', 'muted small num', label),
    price > 1 ? bar('Price says', 1 / price) : null, bar('App says', p),
    note('The price figure still includes the market\u2019s margin. Neither has been tested against results.'));
}
function bookLink(name, cls, text) {
  if (!BOOK_SITES[name]) return el('span', cls, text || name);
  const a = el('a', cls, text || name);
  a.href = BOOK_SITES[name]; a.target = '_blank'; a.rel = 'noopener noreferrer';
  return a;
}
const bookBox = () => box(head('Betting apps'), el('div', 'tabs', ...Object.keys(BOOK_SITES).map(n => bookLink(n, 'secondary-button small-button'))),
  note('Opens their own site. 18+. No bet is placed in this app. Gambling Help 1800 858 858.'));
function shopBlock(s, multi, place = false) {
  if (!s) return null;
  const best = s.top?.[0];
  const shown = s.books.find(b => b[0] === best) || s.books[0];
  if (!shown) return null;
  return el('details', 'shop keep', el('summary', '', el('div', 'grow',
    micro(place ? 'Place • separate market' : multi ? 'Multi • same bookmaker' : 'Win • bookmaker prices'), el('strong', '', (best ? 'Highest: ' : '') + shown[0] + ' ' + dollars(shown[1]))),
    el('span', 'muted small', s.books.length > 1 ? 'All ' + s.books.length : ''), el('span', 'chev')),
    ...s.books.map(([name, price, age, stale]) => {
      const when = age == null ? 'Age unknown' : age < 60 ? age + 's' : Math.floor(age / 60) + ' min';
      return el('div', 'row', el('span', '', name === best ? 'Highest fresh · ' : '', name),
        el('span', 'num', dollars(price), ' · ', stale ? 'Old · ' : '', when));
    }),
    note((multi ? 'Multiplied prices, oldest leg shown. ' : '') + 'Feed age at refresh. Old or undated prices excluded from comparison.'),
    creditLine({text: 'Prices by PuntersEdge', url: 'https://puntersedge.online'}));
}
function creditLine(c) {
  if (!c) return null;
  const a = el('a', 'muted small', c.text);
  a.href = c.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
  return a;
}
function boardRow(r, n, commission) {
  if (!r.legs && r.price === null) {
    return el('section', 'card board-row',
      el('div', 'head', el('span', 'mark', String(n)), el('span', 'price side', '\u2014')),
      el('div', 'leg', el('strong', '', r.event || r.market || ''),
        el('span', 'muted small', [SPORTS[r.sport] || r.sport, r.market, startAt(r.start_utc)].filter(Boolean).join(' \u2022 '))),
      el('div', 'tabs marks', badge('NOT PRICED YET', null, 'off')));
  }
  const multi = r.legs && r.legs.length > 1;
  const one = multi ? null : (r.legs ? r.legs[0] : r);
  const legs = multi ? r.legs : [one];
  const key = legs.map(l => l.market_id + ':' + l.runner).join('|');
  const value = el('strong', 'num', '');
  const shop = field('Your shop price', 'number', shops.get(key));
  const price = multi ? r.price : one.price;
  const p = multi ? r.p : one.p;
  const losing = badge('NEGATIVE EV', null, 'loss');
  const show = () => {
    const typed = Number(shop.value);
    const ev = typed > 1 ? p * typed - 1 : p * netPrice(price, legs.every(l => l.source === 'book') ? 0 : commission) - 1;
    value.textContent = 'EV ' + pct(ev) + (typed > 1 ? ' at your price' : '');
    losing.hidden = ev >= 0;
  };
  shop.oninput = () => { if (shop.value) shops.set(key, shop.value); else shops.delete(key); show(); };
  show();
  const held = legs.every(l => slip.has(l.market_id) && slip.get(l.market_id).runner === l.runner);
  const add = el('button', 'secondary-button small-button', held ? 'Remove from slip' : 'Add to slip');
  add.onclick = () => {
    legs.forEach(l => held ? slip.delete(l.market_id) : slip.set(l.market_id, {...l, shop: !multi && Number(shop.value) > 1 ? Number(shop.value) : null}));
    render(true);
  };
  const kept = el('p', 'muted small', '');
  const bank = multi && !r.stale ? el('button', 'primary-button small-button', 'Paper bank ' + dollars(MULTI_STAKE)) : null;
  if (bank) bank.onclick = () => {
    const why = bankMulti(r, commission);
    kept.textContent = why || 'Saved to the paper bank. No real bet was placed.';
    bank.disabled = !why;
  };
  return el('section', 'card board-row',
    el('div', 'head', el('span', 'mark', String(n)), el('span', 'price side', dollars(price))),
    ...legs.map(l => el('div', 'bet-row flat', sportMark(l.sport), el('div', 'grow', el('strong', '', l.runner),
      el('span', 'muted small', [l.event, l.market, l.afl_model ? 'AFL Elo • paper' : kindWords(l), sayTime(l.start_utc)].filter(Boolean).join(' \u2022 '))), countdown(l.start_utc))),
    el('div', 'head', value), evidenceBars(p, price, (p * 100).toFixed(1) + '% chance \u2022 see why'),
    ...legs.filter(l => l.source !== 'book' && ageWarning(l.priced_utc)).map(l => note(l.runner + ' • ' + ageWarning(l.priced_utc))),
    r.shop ? shopBlock(r.shop, multi) : note('Win comparison unavailable.'),
    shopBlock(r.shop_place, false, true),
    el('div', 'tabs marks', r.stale ? badge('STALE', null, 'loss') : null, r.market_only ? badge('MARKET-ONLY', null, 'off') : null, legs.some(l => l.source === 'book') ? badge('BOOKMAKER PRICE', null, 'off') : null, badge('UNCALIBRATED', null, 'off'), losing),
    bank, bank ? kept : null, shop, one ? watchButton(one) : null, one && one.ticket_id ? secondary('Pick detail', '#pick/' + encodeURIComponent(one.ticket_id)) : null, r.actionable || held ? add : el('span', 'muted small', legs.some(l => l.source === 'book') ? 'No exchange price yet, so it cannot go on the slip.' : 'The slip opens in the last 30 minutes.'), ...legs.filter(l => l.ticket_id).map(l => secondary(multi ? 'Open ' + l.runner : 'Open card', '#card/' + encodeURIComponent(l.ticket_id))));
}
function slipBox(d) {
  const legs = [...slip.values()];
  if (!legs.length) return box(head('Slip'), note('Add a row to build a slip.'));
  const price = legs.reduce((t, l) => t * (l.shop || l.price), 1);
  const p = legs.reduce((t, l) => t * l.p, 1);
  const commission = legs.every(l => l.shop) ? 0 : d.commission;
  const combined = netPrice(price, commission);
  const stake = field('Stake (AUD)', 'number', slipStake);
  const back = el('div', 'muted small num', '');
  const show = () => { back.textContent = Number(stake.value) > 0 ? 'Returns ' + dollars(Number(stake.value) * combined) + ' if every leg wins' : 'Enter a stake to see the return.'; };
  stake.oninput = () => { slipStake = stake.value; show(); };
  show();
  const lines = () => [...legs.map((l, i) => (i + 1) + '. ' + l.runner + ' @ ' + dollars(l.shop || l.price) + ' (' + [SPORTS[l.sport] || l.sport, l.event, l.market].filter(Boolean).join(', ') + ')'),
    'Combined ' + dollars(combined) + ' after commission, EV ' + pct(p * combined - 1) + (stake.value ? ', stake ' + dollars(Number(stake.value)) : ''),
    'Paper only. Not a placed bet.'].join('\n');
  const out = el('textarea', 'field');
  out.readOnly = true;
  out.hidden = true;
  out.setAttribute('aria-label', 'Slip as text');
  const copy = el('button', 'primary-button', 'Copy slip');
  copy.onclick = async () => {
    out.value = lines();
    out.hidden = false;
    try { await navigator.clipboard.writeText(out.value); copy.textContent = 'Copied'; } catch (e) { out.select(); }
  };
  const clear = el('button', 'secondary-button', 'Clear slip');
  clear.onclick = () => { slip.clear(); render(true); };
  const saved = el('p', 'muted small', '');
  const bank = el('button', 'secondary-button', 'Save to paper bank');
  bank.onclick = () => {
    const why = bankAdd(legs.map(l => l.runner).join(' + '), Number(stake.value), combined);
    saved.textContent = why || 'Saved. See Paper Bank.';
    bank.disabled = !why;
  };
  return box(head('Slip', badge(legs.length + (legs.length === 1 ? ' leg' : ' legs'))),
    ...legs.map(l => row(l.runner, dollars(l.shop || l.price))),
    row('Combined price after commission', dollars(combined)), row('Combined EV', pct(p * combined - 1)),
    note('The chance assumes the legs do not affect each other.'), stake, back, out, copy, bank, saved, clear,
    el('div', 'tabs', ...d.operators.map(o => {
      const b = o.url ? el('a', 'secondary-button small-button', o.name) : el('button', 'secondary-button small-button', o.name);
      if (o.url) { b.href = o.url; b.target = '_blank'; b.rel = 'noopener noreferrer'; } else b.disabled = true;
      return b;
    })), note('Operator buttons go nowhere until their web addresses are added.'));
}
function searchBox() {
  const text = field('Search meeting, runner, market or sport', 'search');
  const found = el('div', '');
  const go = el('button', 'secondary-button', 'Search');
  go.onclick = async () => {
    try {
      const d = await load('/search?q=' + encodeURIComponent(text.value));
      found.replaceChildren(...(d.results.length ? d.results.map(r => el('div', 'note-row',
        el('strong', 'small', [SPORTS[r.sport] || r.sport, r.event, r.race_no ? 'R' + r.race_no : null, r.market].filter(Boolean).join(' \u2022 ')),
        el('span', 'muted small', startAt(r.start_utc)),
        el('span', 'small', r.runners.map(x => x.name + ' ' + dollars(x.price)).join(', ')))) : [note('Nothing found.')]));
    } catch (e) { found.replaceChildren(note(e.message)); }
  };
  text.onkeydown = e => { if (e.key === 'Enter') go.click(); };
  return box(text, go, found);
}
// Only names the feed has returned can be ticked. Nothing is typed in.
async function competitionBox(d) {
  const found = await api('/competitions');
  const said = el('p', 'muted small', '');
  const line = c => {
    const b = el('button', c.allowed ? 'primary-button small-button' : 'secondary-button small-button', c.allowed ? 'On' : 'Off');
    b.disabled = !found.owner;
    b.setAttribute('aria-label', c.name + (c.allowed ? ': on' : ': off'));
    b.onclick = () => act(said, b, () => send('/competitions', {sport: c.sport, name: c.name, allowed: !c.allowed}));
    return row((c.league || SPORTS[c.sport] || c.sport) + ' \u2022 ' + c.name, b);
  };
  return el('details', 'card disclosure', el('summary', '', 'Competitions (' + (d.unmatched || 0) + ' unmatched)'),
    note('Every name the feed has returned. Only those switched on are loaded, from the next fetch.'),
    ...(found.competitions.length ? found.competitions.map(line) : [note('None returned yet.')]), said);
}
// Tracks the feed returned whose time zone cannot say the state. Nothing is locked there until one is picked.
async function trackBox() {
  const found = await api('/tracks');
  const said = el('p', 'muted small', '');
  const line = name => el('div', 'track-choice', name.replace(/\b\w/g, m => m.toUpperCase()), el('div', 'track-states', ...['NSW', 'VIC', 'QLD', 'WA', 'SA', 'TAS', 'NT'].map(state => {
    const b = el('button', 'secondary-button small-button', state);
    b.disabled = !found.owner;
    b.onclick = () => act(said, b, () => send('/tracks', {name, state}));
    return b;
  })));
  const block = el('details', 'card disclosure', el('summary', '', 'Tracks to match (' + found.unmatched.length + ')'),
    note('Racing on these cannot lock until you say which state they are in.'),
    ...(found.unmatched.length ? found.unmatched.map(line) : [note('All matched.')]), said);
  return block;
}
async function boardsScreen() {
  const tabs = toggles(view_.horizon, [...HORIZONS_SHOWN, ['futures', 'FUTURES']], v => { view_.horizon = v; });
  if (view_.horizon === 'futures') {
    const [first, heading, ...rest] = await futuresScreen();
    return [first, title('Boards'), jediMenu('boards'), tabs, ...rest];
  }
  const d = await api('/boards?horizon=' + view_.horizon);
  const early = view_.board === 'multis' ? await soonerMultis(d) : null;
  const rows = d[view_.board].filter(r => !view_.sport || (r.sports || [r.sport]).includes(view_.sport));
  const why = {singles: 'No open market in this window yet.', multis: 'No multi yet. It needs two priced races or matches in this window.',
    best: 'No open market in this window yet.'}[view_.board];
  return [brand(), title('Boards'), jediMenu('boards'), el('h2', '', boardTime(d[view_.board].flatMap(r => r.legs || [r]))), note('Paper trial. Uncalibrated: nothing here has been proven against results.'),
    note('Prices may be delayed. Exchange quotes older than 30 minutes are stale. MARKET-ONLY rows are the market\u2019s favourites, not a prediction.'),
    d.taps ? box(row('Tapped locks today', d.taps.used + ' of ' + d.taps.limit), note('Each tap spends one fetch. The count resets at midnight Perth time.')) : null,
    tabs, windowNote(view_.horizon),
    el('div', 'rail', ...[{id: '', name: 'All', markets: null}, ...d.rail].map(x => {
      const b = el('button', x.id === view_.sport ? 'primary-button small-button' : 'secondary-button small-button',
        x.name + (x.markets === null ? '' : ' ' + x.markets));
      b.onclick = () => { view_.sport = x.id; render(true); };
      return b;
    })),
    toggles(view_.board, [['singles', 'Singles'], ['multis', 'Multis'], ['best', 'Best 20']], v => { view_.board = v; }),
    view_.sport ? note(SPORT_BASIS[view_.sport] || '') : null,
    early,
    rows.length ? longer('boards' + view_.horizon + view_.board + view_.sport, rows.map((r, i) => boardRow(r, i + 1, d.commission)), 8) : box(empty(why)),
    creditLine(d.shop_credit), bookBox(), slipBox(d), await trackBox(), searchBox(), await competitionBox(d), secondary('Futures book', '#futures'), secondary('Back to Today', '#today')];
}
async function futuresScreen() {
  const d = await api('/futures');
  const [low, high] = d.stake_range;
  const held = d.book.map(t => box(head(t.selection, badge(t.outcome || 'Open')), note((SPORTS[t.sport] || t.sport) + ' \u2022 ' + t.market_name),
    row('Locked price', dollars(t.price_taken)), row('Price now', t.price_now ? dollars(t.price_now) : dash),
    row('Stake', t.stake + '% of bank'), row('CLV', t.clv === null ? dash : (t.clv > 0 ? '+' : '') + t.clv + '%')));
  const offered = d.markets.map(m => {
    const parts = [head(m.market_name), note((SPORTS[m.sport] || m.sport) + ' \u2022 ' + m.venue)];
    parts.push(...m.runners.slice(0, 18).map(r => row(r.name, dollars(r.price))));
    if (d.owner && m.runners.length) {
      const said = el('p', 'muted small', '');
      const which = el('select', 'field', ...m.runners.map(r => { const o = el('option', '', r.name + ' ' + dollars(r.price)); o.value = r.name; return o; }));
      which.setAttribute('aria-label', 'Selection');
      const stake = field('Stake ' + low + ' to ' + high + '%', 'number');
      const add = el('button', 'secondary-button', 'Lock into the futures book');
      add.onclick = () => act(said, add, () => send('/futures/add', {market_id: m.market_id, runner: which.value, stake: Number(stake.value)}));
      parts.push(which, stake, add, said);
    }
    return box(...parts);
  });
  return [brand(), title('Futures book'), note('Long-range paper positions. Never shown on a daily board, and outside the 56-day window.'),
    box(row('Open futures', (d.exposure || 0) + '% of ' + (d.cap || 10) + '% cap'), note('Each ticket is ' + low + ' to ' + high + '%.')),
    ...(held.length ? held : [box(note('Nothing held yet.'))]), head('Open futures markets'),
    ...(offered.length ? offered : [box(note('None loaded yet.'))]), secondary('Back to Ledger', '#ledger')];
}
// The engine screens, in the order of the design preview. Names and wording come from it.
const jediMenu = here => el('div', 'rail', ...[['big5', 'The Big 5'], ['top20', 'Top 20'], ['boards', 'Boards'], ['multis', 'Multis'], ['ledger', 'Results'], ['bank', 'Paper Bank'], ['watch', 'Watch List'], ['calc', 'Calculators'], ['raceday', 'Race Day'], ['playroom', 'AI All Stars'], ['jedi', 'Master J.E.D.I.'], ['engine', 'Engine Build'], ['staff', 'Coaching Staff'],
  ['teams', 'Sport AI Teams'], ['evolution', 'Evolution Lab'], ['plugins', 'Plugins'], ['official', 'Official Record'], ['foundations', 'Foundations'], ['reports', 'Reports'], ['help', 'Help']]
  .map(([id, text]) => link((id === here ? 'primary-button' : 'secondary-button') + ' small-button', '#' + id, text)));
const standby = () => badge('STANDBY \u2022 awaiting activation', null, 'off');
// STANDBY until the server has recorded a call for that agent.
const agentState = (list, sheet) => {
  const found = list.find(a => a.name === sheet);
  return found && found.calls ? badge(found.calls + (found.calls === 1 ? ' call' : ' calls') + ' recorded') : standby();
};
const boardTime = rows => {
  const latest = rows.map(r => r.priced_utc).filter(Boolean).sort().pop();
  return 'BOARD AS AT ' + (latest ? new Date(latest).toLocaleTimeString('en-AU', {timeZone: 'Australia/Perth', hourCycle: 'h23', hour: '2-digit', minute: '2-digit'}) : dash);
};
const HORIZONS_SHOWN = [['today', 'NEXT 24H'], ['48h', '24\u201348H'], ['week', '2\u20137 DAYS']];
// What each sport's picks rest on today.
const SPORT_BASIS = {TB: 'Price plus a simple form rule when a racecard arrives. Not yet proven.', HRN: 'Price plus a simple form rule when a racecard arrives. Not yet proven.',
  GRY: 'Price, each dog\u2019s starts and how its box has run at the track since 2024.', AFL: 'Exact team and time matches use frozen AFL ratings. Other fixtures follow prices.', NRL: 'Price only. No team data is loaded.',
  WNBL: 'Price only. No team data is loaded.', NBA: 'Price only. No team data is loaded.', TENNIS: 'Price only. No player data is loaded.', CRICKET: 'Price only. No team data is loaded.',
  COMBAT: 'Price only. No fighter data is loaded.'};
const HELP = [['What this app is', 'A paper journal for sports picks. It never places a bet or holds money.'],
  ['Boards', 'The picks for the next 24 hours, 48 hours or week. Singles is one runner. Best 20 mixes singles and multis.'],
  ['Top 20', 'The most likely winners and multis, ranked 1 to 20 by chance. Likely is not the same as good value: check the price it needs.'],
  ['Multis', 'Two picks together. The chance assumes they do not affect each other, which has not been proven.'],
  ['Chance', 'The app\u2019s estimate, mostly taken from the betting market. It has not been tested against results.'],
  ['EV', 'Above zero means the price looks better than the estimate says it should be. It is only as good as the estimate.'],
  ['Highest price', 'The best price seen at the bookmakers listed. It can change before you bet.'],
  ['Lock', 'Saves a paper pick and its price before the start, so it cannot be changed afterwards.'],
  ['Stale', 'The price is too old to act on.'],
  ['18+', 'For adults. Gambling Help: 1800 858 858.']];
const CREDITS = [['Prices and results', 'Betfair Exchange, delayed prices.'], ['Bookmaker prices', 'PuntersEdge, when connected.'],
  ['Weather', 'MET Norway, CC BY 4.0.'], ['AFL fixtures and scores', 'Squiggle.']];
async function helpScreen() {
  return [brand(), title('Help'), jediMenu('help'), ...HELP.map(([name, text]) => box(head(name), note(text))),
    box(head('What each sport rests on'), ...Object.entries(SPORT_BASIS).map(([id, text]) => el('div', 'note-row', el('strong', 'small', SPORTS[id] || id), el('span', 'muted small', text)))),
    box(head('Data credits'), ...CREDITS.map(([name, text]) => el('div', 'note-row', el('strong', 'small', name), el('span', 'muted small', text))))];
}
const limitNote = d => d.price_limit ? note('At most ' + d.price_limit.markets + ' markets are priced a day (' + d.price_limit.pulls + ' pulls of up to ' + d.price_limit.cap + '). ' + d.price_limit.used + ' of ' + d.price_limit.pulls + ' used today.') : null;
const windowNote = h => note({today: 'Races and matches in the next 24 hours.', '48h': '24 to 48 hours from now.', week: '2 to 7 days from now.'}[h]);

// Shown only while there is no real multi. Names and prices are made up.
const repeatedLegs = multis => {
  const seen_ = new Map();
  multis.forEach(m => m.legs.forEach(l => seen_.set(l.runner, (seen_.get(l.runner) || 0) + 1)));
  const again = [...seen_].filter(([, n]) => n > 1).sort((a, b) => b[1] - a[1]);
  return again.length ? fold('Repeated legs', again.length + ' runners are in more than one multi', ...again.map(([name, n]) => row(name, 'in ' + n + ' of ' + multis.length))) : null;
};
// A later window can be empty while today's is full: show today's and say so.
async function soonerMultis(d) {
  if (d.multis.length || view_.horizon === 'today') return null;
  const now = await api('/boards?horizon=today');
  if (!now.multis.length) return null;
  d.multis = now.multis;
  d.shop_credit = now.shop_credit;
  return box(note('No multi in this window yet. These are from the next 24 hours.'));
}
async function multisScreen() {
  if (view_.horizon === 'futures') view_.horizon = 'today';
  const d = await api('/boards?horizon=' + view_.horizon);
  const early = await soonerMultis(d);
  return [brand(), title('Multis'), jediMenu('multis'), el('h2', '', boardTime(d.multis.flatMap(m => m.legs))),
    note('Paper trial. Uncalibrated: nothing here has been proven against results.'),
    toggles(view_.horizon, HORIZONS_SHOWN, v => { view_.horizon = v; }), windowNote(view_.horizon),
    note('A multi\u2019s chance assumes its legs are independent. That has not been proven.'),
    early, repeatedLegs(d.multis),
    ...(d.multis.length ? [longer('multis' + view_.horizon, d.multis.map((r, i) => boardRow(r, i + 1, d.commission)), 6)]
      : [box(empty('No multi yet. It needs two priced races or matches in this window.'))]), creditLine(d.shop_credit), bookBox(), slipBox(d)];
}

// Number 1 to 20, by chance alone. Stars say how much stands behind a pick.
const top_ = {kind: 'singles', sport: 'all', pays: '2', long: 'runner', band: '5'};
const TOP_SPORTS = [['all', 'Everything'], ['racing', 'All racing'], ['TB', 'Horses'], ['HRN', 'Harness'], ['GRY', 'Dogs']];
function starLine(n) {
  const line = el('span', 'stars', el('span', 'on', '\u2605'.repeat(n)), el('span', 'dim', '\u2606'.repeat(5 - n)));
  line.setAttribute('role', 'img');
  line.setAttribute('aria-label', n + ' out of 5 stars');
  return line;
}
function chanceBar(p) {
  const fill = el('i');
  fill.style.transform = 'scaleX(' + Math.max(0, Math.min(1, p)) + ')';
  return el('div', 'ev-track chance', fill);
}
function topRow(r, n, commission) {
  const legs = r.legs || [r], said = el('p', 'muted small', ''), crown = n === null;
  const bank = el('button', 'secondary-button small-button', 'Paper bet ' + dollars(MULTI_STAKE));
  bank.onclick = () => {
    const why = bankMulti({...r, legs}, commission);
    said.textContent = why || 'Saved to the paper bank. No real bet was placed.';
    bank.disabled = !why;
  };
  const facts = [chanceBar(r.p), ...(r.legs ? legs.map(l => el('div', 'bet-row flat', sportMark(l.sport), el('div', 'grow', el('strong', '', l.runner), el('span', 'muted small', [l.event, sayTime(l.start_utc)].filter(Boolean).join(' \u2022 '))),
      el('div', 'bet-end', el('span', 'num', dollars(l.price)), countdown(l.start_utc)))) : []),
    el('div', 'trio', cell(r.legs ? 'Pays' : 'Price', dollars(r.price)), cell('Needs', dollars(r.needs)), cell('$100 brings back', dollars(r.back), 'on average')),
    el('div', 'why', ...r.why.map(([text, ok]) => el('p', 'small' + (ok ? '' : ' muted'), (ok ? '\u2605 ' : '\u2606 ') + text + (ok ? '' : ': not yet')))),
    el('div', 'tabs', bank, shareButton(() => [crown ? 'Our favourite' : 'Top 20: number ' + n, (r.p * 100).toFixed(0) + '%', 'chance, paying ' + dollars(r.price), legs.map(l => [l.runner, dollars(l.price)])])), said];
  const soonest = legs.map(l => l.start_utc).sort()[0];
  const face = [crown ? sportMark(legs[0].sport) : el('span', 'top-n num', String(n)),
    el('div', 'grow', crown ? micro('Our favourite') : null, el('strong', '', legs.map(l => l.runner).join(' + ')), el('span', 'muted small', r.legs ? legs.length + ' legs \u2022 first ' + sayTime(soonest) : [legs[0].event, sayTime(soonest)].filter(Boolean).join(' \u2022 ')),
      el('div', 'top-tags', starLine(r.stars), r.fair ? el('span', 'state-chip won', 'Fair price') : el('span', 'state-chip void', 'Price too short'))),
    el('div', 'bet-end', el('span', 'price side', (r.p * 100).toFixed(0) + '%'), el('span', 'num', dollars(r.price)), countdown(soonest))];
  return el('details', 'card top-row' + (crown ? ' crown' : ''), el('summary', 'top-face', ...face), ...facts);
}
function topScore(d) {
  const stars = d.score.filter(s => s.kind === 'stars'), multis = d.score.filter(s => s.kind === 'multis');
  const line = (name, s) => row(name + ' \u2022 ' + s.won + ' of ' + s.bets + ' won', (s.net_dollars < 0 ? '\u2212' : '+') + dollars(Math.abs(s.net_dollars)));
  const named = s => (s.name.startsWith('racing') ? 'Racing multis $' : 'All multis $') + s.name.split(':')[1] + '+';
  return box(head('Are these lists winning?'), ...stars.map(s => line(s.name + (s.name === '1' ? ' star' : ' stars'), s)), ...multis.map(s => line(named(s), s)),
    d.score.length ? note('Every listed pick at $2 on paper, after commission. It fills in by itself as results arrive.')
      : empty('Scoring has just started. Each pick is kept before its start and marked when the result arrives.'));
}
async function topScreen() {
  const d = await api('/top20?sport=' + top_.sport);
  const long = top_.kind === 'long';
  const rows = top_.kind === 'singles' ? d.singles : long && top_.long === 'runner' ? d.long[top_.band] : d.multis[long ? top_.band : top_.pays];
  const share = v => (v * 100).toFixed(0) + '%';
  const multi = top_.kind === 'multis' || long && top_.long === 'multi';
  return [brand(), title('Top 20 most likely'), jediMenu('top20'), el('h2', '', boardTime([{priced_utc: d.priced_utc}])),
    toggles(top_.kind, [['singles', 'Singles'], ['multis', 'Multis'], ['long', 'Long shots']], v => { top_.kind = v; }),
    toggles(top_.sport, TOP_SPORTS, v => { top_.sport = v; }),
    top_.kind === 'multis' ? toggles(top_.pays, [['2', 'Pays $2+'], ['3', 'Pays $3+'], ['4', 'Pays $4+']], v => { top_.pays = v; }) : null,
    long ? toggles(top_.long, [['runner', 'One runner'], ['multi', 'Multi']], v => { top_.long = v; }) : null,
    long ? toggles(top_.band, [['5', multi ? '$5+' : '$5 to $10'], ['10', multi ? '$10+' : '$10 to $20'], ['20', '$20+']], v => { top_.band = v; }) : null,
    top_.kind === 'singles' && d.favourite ? topRow(d.favourite, null, d.commission) : null,
    note('Number 1 is the most likely to win. Stars count what stands behind it. A $2.00 bet at a 50% chance breaks even at best.'),
    multi ? note('Two to four legs. The chance multiplies the legs, as if none affects another. Many of these share a leg, so they win or lose together.') : null,
    long ? note('Long shots lose most of the time. In our finished races, every price group from $5 up lost money. Paper only.') : null,
    ...(rows.length ? rows.map((r, i) => topRow(r, i + 1, d.commission)) : [box(empty('Nothing with a fresh price yet. Races fill in during the last hours before they start.'))]),
    topScore(d),
    d.proof.length ? box(head('How our chances are going'), ...d.proof.map(b => row('Given ' + share(b.low) + ' to ' + share(b.high) + ' \u2022 ' + b.picks + ' picks',
      'said ' + share(b.said) + ', won ' + share(b.won))), note('Every finished pick so far. The closer the two figures, the better. Small groups jump around.')) : null,
    bookBox()];
}

async function pickScreen(id) {
  if (!id) return boardsScreen();
  if (!premium()) return screens.locked(id);
  const [c, d, agents, ops] = await Promise.all([getCard(id), api('/self-test'), api('/agents/data'), api('/operators')]);
  const why = await api('/verdict/' + encodeURIComponent(id)).catch(() => null);
  const side = (label, lines) => lines.length ? [micro(label), ...lines.map(t => el('p', 'small', t))] : [];
  const g = gateStates(d, c);
  const share = v => v ? (v * 100).toFixed(1) + '%' : dash;
  const now = c.price_taken || c.price;
  const vote = (who, sheet) => el('div', 'note-row', el('strong', '', who), agentState(agents.agents, sheet));
  const sport = c.sport === 'BOX' ? 'COMBAT' : c.sport;
  const team = TEAMS.find(t => t[0] === sport);
  const verdict = g.passed === null ? 'The rules have not been run for this one.'
    : c.gates_failed === '' && !c.veto_reason ? 'Passes the rules (' + gateCount(g) + ').' : 'Does not pass: ' + (c.veto_reason || c.gates_failed) + '.';
  return [brand(), title(c.selection), jediMenu('pick'), art(c.sport), note(raceName(c) + ' \u2022 ' + about(c)),
    c.price_taken ? el('div', 'seal-row', el('div', 'seal', el('span', '', 'LOCKED'), el('strong', 'num', dollars(c.price_taken)), el('span', '', 'ON PAPER')), note('Sealed ' + startAt(c.lock_time_utc) + '. It cannot be edited.')) : null,
    grid('', box(cell('Price', now ? dollars(now) : dash, c.price_taken ? 'Locked' : 'Latest')),
      box(cell('Market', share(now ? 1 / now : 0), 'Implied by price')),
      box(cell('Engine', marketOnly(c) ? dash : share(c.confidence), marketOnly(c) ? 'Market only' : 'Uncalibrated'))),
    c.pulled ? box(head('Pulled', badge('Do not take', null, 'loss')), note(c.pulled)) : null,
    ageWarning(c.fetched_at_utc) ? note(asAt(c)) : null,
    historyPickBox(c),
    historyBox(c.history),
    box(head('Voices'), vote('The Book', 'PRICE'),
      ...(team ? [vote(team[2][0] + ' \u2022 Form AI', sport + '_FORM'), vote(team[3][0] + ' \u2022 Structure AI', sport + '_STRUCTURE')] : []),
      vote('The Auditor', 'SKEPTIC'), vote('Track Whisper', 'WEATHER'),
      note('No voice is shown as For or Against until it has really spoken on this pick. The rules answer in their place.')),
    box(head('Master J.E.D.I. verdict'), g.passed === null ? null : el('div', 'ink ' + (c.veto_reason ? 'veto' : c.gates_failed === '' ? 'pass' : 'fail'), c.veto_reason ? 'VETOED' : c.gates_failed === '' ? 'PASSES ' + gateCount(g).split(', ')[0].toUpperCase() : 'DOES NOT PASS'), el('p', 'small', verdict),
      ...(why ? [...side('FOR', why.supporting), ...side('AGAINST', why.against), ...side('NOT KNOWN', why.missing), note('Put together by rules from stored figures. No AI wrote this.')] : []),
      note(c.price_taken ? 'Locked on paper at ' + dollars(c.price_taken) + ', ' + clock(c.lock_time_utc) + '. It cannot be edited.' : 'Not locked.')),
    shopBox(c, now), operatorBox(ops, now),
    secondary('Full card', '#card/' + encodeURIComponent(id))];
}

// The History pick: past results only, no price.
function historyPickBox(c) {
  const h = c.history_pick;
  if (!h && c.sport === 'HRN') return box(head('History says'), note('No clear pick from recorded starts yet.'));
  if (c.sport === 'HRN') return box(head('History says'), row(h.runner, h.scratched ? 'Scratched' : Math.round(h.chance * 100) + '%'), note('Local harness results only. Experimental, uncalibrated.'));
  if (!h) return null;
  return box(head('History says'), row(h.runner, h.scratched ? 'Scratched' : Math.round(h.chance * 100) + '%'),
    note(c.sport === 'GRY' ? 'Past results only. Tested on 2026 dog races it won 27%; the price favourite won 44%.'
      : 'Past results only. Tested on 2026 thoroughbred races it won 17%; the price favourite won 35%.'),
    note('Past results to 30 November 2026.'));
}

// Only what our own records held before the start. No price is used.
function historyBox(h) {
  if (!h) return null;
  if (!h.starts) return box(head('Seen before'), empty('No earlier run of this one is in our records yet.'));
  return box(head('Seen before'), row('Days since last run', String(h.days_since)), row('Won', h.wins + ' of ' + h.starts),
    h.here_starts ? row('This track and distance', h.here_wins + ' of ' + h.here_starts) : null,
    h.jockey_rides ? row('Jockey or driver', h.jockey_wins + ' of ' + h.jockey_rides) : null,
    note('From races this app has recorded, which is not the full career.'));
}

// What a price typed in from a shop is worth against the chance held for this pick.
function shopBox(c, held) {
  const p = !marketOnly(c) && c.confidence ? c.confidence : held ? 1 / held : null;
  const input = field('Your shop price', 'number', shops.get(c.ticket_id));
  const said = el('p', 'small num', '');
  const show = () => {
    const typed = Number(input.value);
    said.textContent = typed > 1 && p ? 'EV ' + pct(p * typed - 1) + ' at your price' : 'Type a price to compare it.';
  };
  input.oninput = () => { if (input.value) shops.set(c.ticket_id, input.value); else shops.delete(c.ticket_id); show(); };
  show();
  return box(head('Shop price'), input, said,
    note(marketOnly(c) ? 'Compared with the exchange price only: there is no engine view of this one.' : 'Compared with the engine\u2019s uncalibrated chance.'));
}
const operatorBox = (ops, held) => box(head('Operator rows'),
  row('Betfair exchange', held ? dollars(held) : dash),
  ...BOOKS.map(([key, name]) => {
    const url = (ops.operators.find(o => o.operator_id.startsWith(key)) || {}).deep_link_template;
    const out = url ? link('secondary-button small-button', url, 'Open') : null;
    if (out) { out.target = '_blank'; out.rel = 'noopener noreferrer'; }
    return row(name, out || el('span', 'muted small', 'Price not held'));
  }), note('Only the Betfair price is held. No wager is placed in this app.'));

const STEPS = [['Price check', 'Only fair, complete markets get through.'], ['The Book', 'Watches which way the money is moving.'],
  ['Form AI + Structure AI', 'The two sport specialists each give their read.'], ['The Auditor', 'Argues against the pick.'],
  ['Master J.E.D.I.', 'Combines the voices into one call.'], ['Rule gate', 'Hard rules. No AI can override them.'],
  ['Paper lock', 'Stamped with time and price.'], ['Settle and review', 'One lesson written for every miss.'],
  ['Evolution', 'Better methods are tested on the side first.']];
const stepRow = ([name, text], i) => el('div', 'gate-row', el('span', 'mark', String(i + 1)), el('div', 'grow', el('strong', '', name), el('span', 'muted small', text)));
async function jediScreen() {
  const d = await api('/agents/data');
  return [brand(), title('Master J.E.D.I.'), jediMenu('jedi'), pausedBanner(d), secondary('Engine Build: coaches and plugins', '#engine'), pipelineBox(d),
    el('div', 'hero', image('/hero-ledger.webp', 'Two gold boxers'), el('div', 'shade', micro('Head coach of the engine'))),
    agentState(d.agents, 'COACH'), secondary('Open Master J.E.D.I.\u2019s sheet', '#sheet/COACH'), box(head('From price to lesson'), ...STEPS.map(stepRow)),
    note('Working today: price check, rule gate, paper lock, ledger. An AI voice counts as STANDBY until it has made a recorded call.'),
    coachNotes(d.notes), secondary('Evidence Gates', '#gates')];
}

// The unit: who does what, who leans on whom. A support line names a real input or reader.
const STAFF = [['Master J.E.D.I.', 'MJ', 'Head coach', 'Reviews settled results, writes one lesson per wrong pick. Proposes changes; never applies them itself.', 'COACH',
    'Depends on settled results in the ledger. Hands each lesson to Forge to trial.'],
  ['The Book', 'TB', 'Price coach', 'Reports price drift between fetches.', 'PRICE',
    'Depends on two price fetches. Its drift goes into the blend, so a sport AI\u2019s view is checked against where the money moved.'],
  ['The Auditor', 'TA', 'Skeptic', 'Argues the pick loses, without seeing any price. Can only veto.', 'SKEPTIC',
    'Depends on The Fence: it only reads a pick that passed every gate, and can veto it.'],
  ['Scratch', 'SC', 'Scratchings', 'Vetoes only runners the data shows as withdrawn.', 'SCRATCHINGS',
    'Depends on the field read at each fetch. Its veto takes a withdrawn runner away from both sport AIs.'],
  ['Track Whisper', 'TW', 'Conditions', 'Acts only on a measured wet track or strong wind.', 'WEATHER',
    'Depends on the weather reading and the racecard. Gives racing picks a track and wind view the form read does not have.'],
  ['The Fence', 'TF', 'Risk warden, rules not an AI', 'Caps, gates and paper stakes. Cannot be talked round.', 'FENCE',
    'Holds the floor. Depends on the price and the blended view; nothing locks unless it passes.'],
  ['Forge', 'FG', 'Evolution', 'Runs new ideas in the shadows and keeps score.', 'FORGE',
    'Closes the loop. Depends on settled results and shadow reads; a clearly better change to a method or plug-in goes live by itself.']];
const who = (name, initials) => el('div', 'who', el('span', 'initials', initials), el('strong', '', name));
const PLUGINS = {get_live_odds: ['Odds', 'The latest stored price for each runner.'],
  get_web_research: ['Web research', 'Squiggle AFL finals or MET Norway track forecasts. Local, read-only.'],
  get_runner_profile: ['Runner', 'Racecard rows: draw, weight, rider and form figures.'],
  get_similar_past_runs: ['Past runs', 'The recent form record for each runner.'],
  get_scratchings: ['Scratchings', 'Runners gone since the last fetch.'],
  get_news_window: ['Late mail', 'Notes typed on the card. There is no news feed.'],
  get_weather_track: ['Weather and track', 'Estimated track and wind at the start.'],
  run_price_blockers: ['Blockers', 'The price floor and any flags on it.'],
  get_gate_results: ['Gate results', 'Which gates each pick passed or failed.'],
  get_ledger_row: ['Ledger', 'Settled rows: price taken, closing price and result.'],
  shadow: ['Shadow results', 'What a trial change read beside the one in use.']};
// The two members of staff that are code, not AI.
const IN_CODE = {FENCE: ['get_ledger_row', 'get_gate_results'], FORGE: ['get_ledger_row', 'shadow']};

const TEAMS = [['TB', 'Thoroughbred', ['Late Surge', 'LS'], ['Barrier Map', 'BM'], 'draw, weight and track'],
  ['HRN', 'Harness', ['Mile Rate', 'MR'], ['Front Row', 'FR'], 'draw, gait and conditions'],
  ['GRY', 'Greyhound', ['First Split', 'FS'], ['Box Draw', 'BD'], 'box draw, weight and track'],
  ['AFL', 'AFL', ['Goal Sneak', 'GS'], ['Half Back', 'HB'], 'venue, rest and line-up'],
  ['NRL', 'NRL', ['Playmaker', 'PM'], ['Lock Forward', 'LF'], 'venue, rest and line-up'],
  ['NBA', 'NBA', ['Fast Break', 'FB'], ['Rim Protector', 'RP'], 'venue, rest and line-up'],
  ['TENNIS', 'Tennis', ['Ace Hunter', 'AH'], ['Rally Wall', 'RW'], 'surface, schedule and rest'],
  ['CRICKET', 'Cricket', ['Opening Bat', 'OB'], ['Spin Doctor', 'SD'], 'venue, pitch and line-up'],
  ['COMBAT', 'Combat', ['Pressure Fighter', 'PF'], ['Philly Shell', 'PS', 'Guard, distance, counter. Argues against the fight being winnable early.'], 'schedule, rest and match-up']];
const RACING_CODES = ['TB', 'HRN', 'GRY'];

function roleOf(key) {
  const staff = STAFF.find(s => s[4] === key);
  if (staff) {
    const [name, initials, role, does, , support] = staff;
    return {key, name, initials, role, does, support, code: !!IN_CODE[key]};
  }
  const [sportCode, kind] = key.split('_');
  const team = TEAMS.find(t => t[0] === sportCode);
  if (!team || !['FORM', 'STRUCTURE'].includes(kind)) return null;
  const form = kind === 'FORM';
  const [name, initials, own] = team[form ? 2 : 3];
  const mate = team[form ? 3 : 2][0];
  const isolated = !['TB', 'HRN'].includes(sportCode);  // only these two sports' AIs are ever called
  return {key, name, initials, role: team[1] + ' \u2022 ' + (form ? 'Form AI' : 'Structure AI'), isolated, sport: team[1],
    does: form ? 'Recent results and figures.' : own || 'Weighs ' + team[4] + '.',
    support: isolated ? 'ISOLATED. ' + (sportCode === 'GRY' ? 'There is no greyhound form source' : 'This sport is picked on price alone') + ', so this AI is never called and nothing reads it.'
      : 'Depends on the racecard. Its read is blended with ' + mate + '\u2019s ' + (form ? 'set-up' : 'form') + ' read and then checked by The Fence.'};
}
const running = (list, key) => {
  const found = list.find(a => a.name === key);
  return found && found.calls;
};
const standLine = (role, list) => role.code ? badge('RUNNING \u2022 rules, not an AI')
  : agentState(list, role.key);
const opensSheet = (role, list, ...more) => link('inner-panel agent-card', '#sheet/' + role.key,
  who(role.name, role.initials), micro(role.role), ...more, role.isolated ? badge('ISOLATED', null, 'loss') : null, standLine(role, list));

async function staffScreen() {
  const d = await api('/agents/data');
  return [brand(), title('Coaching Staff'), jediMenu('staff'), note('The bench behind every sport. Tap a card to open its sheet.'),
    ...STAFF.map(s => roleOf(s[4])).map(r => opensSheet(r, d.agents, el('p', 'small', r.does)))];
}

const PLUG_STATE = {ready: 'CONNECTED', key: 'TO CONNECT', permission: 'NEEDS PERMISSION', none: 'NO SOURCE'};
const plugRow = p => el('div', 'note-row', el('span', 'small', p.name + ' \u2022 ' + p.cost), badge(PLUG_STATE[p.status], null, p.status === 'ready' ? '' : 'off'));
const pausedBanner = d => d.engine?.paused ? el('div', 'play-bar', el('strong', '', 'BETTING PAUSED'), el('span', '', 'engine being built')) : null;
// The whole engine on one screen: coaches first, then each sport with what it still needs.
async function engineScreen() {
  const d = await api('/agents/data');
  const e = d.engine;
  if (!e) return [brand(), title('Engine Build'), jediMenu('engine'), empty('Sign in to see the engine.')];
  return [brand(), title('Engine Build'), jediMenu('engine'), pausedBanner(d), pipelineBox(d),
    el('div', 'play-sport', el('h3', '', 'COACHES')), note('They set the orders. The sport AIs carry them out.'),
    ...e.coaches.map(c => fold(c.title, c.plugins.filter(p => p.status === 'ready').length + ' of ' + c.plugins.length + ' sources connected', el('p', 'small', c.job), c.order ? note('Order to the sport AIs: ' + c.order) : null, ...c.plugins.map(plugRow))),
    el('div', 'play-sport', el('h3', '', 'SPORT AIs')),
    ...e.sports.map(s => fold(s.sport, s.plugins.filter(p => p.status === 'ready').length + ' of ' + s.plugins.length + ' sources connected', note('Coaches: ' + s.coaches.join(', ') + '.'),
      el('p', 'small', 'Form AI looks for: ' + s.form.join('; ') + '.'),
      el('p', 'small', 'Set-up AI looks for: ' + s.setup.join('; ') + '.'),
      ...s.plugins.map(plugRow),
      secondary('Form AI', '#sheet/' + s.code + '_FORM'), secondary('Set-up AI', '#sheet/' + s.code + '_STRUCTURE')))];
}

async function teamsScreen() {
  const d = await api('/agents/data');
  const staffLine = key => { const r = roleOf(key); return el('a', 'unit-row', el('strong', 'small', r.name), el('span', 'muted small', r.support)); };
  const chain = ['COACH', 'PRICE', 'SKEPTIC', 'SCRATCHINGS', 'WEATHER', 'FENCE', 'FORGE'].map(key => {
    const n = staffLine(key); n.href = '#sheet/' + key; return n;
  });
  return [brand(), title('Sport AI Teams'), jediMenu('teams'), note('Nine sports, eighteen AIs. Form AI reads how they have been going. Structure AI reads how the set-up favours them.'),
    box(head('The unit'), note('Chain of command: Master J.E.D.I. at the head, then The Book, The Auditor, Scratch and Track Whisper beside the eighteen sport AIs. The Fence holds the floor. Forge closes the loop.'), ...chain),
    ...TEAMS.map(([code, sport, form, set]) => fold(sport + ' pair', form[0] + ' and ' + set[0], ART[code] ? art(code) : null,
      grid('two', ...['FORM', 'STRUCTURE'].map(kind => { const r = roleOf(code + '_' + kind);
        return opensSheet(r, d.agents, el('p', 'muted small', r.does), el('p', 'small', r.support)); }))))];
}

// The engine as steps, with what is really in each one now.
const pipelineBox = d => d.pipeline ? box(head('How the engine works'),
  ...d.pipeline.map((s, i) => stepRow([s.step, s.figure + ' ' + s.unit], i)),
  note(d.sharing ? 'AI reads are on.' : 'AI is not reading races yet: race data is blocked from outside AI until the data owners\u2019 terms allow it. Plain rules do the reading.')) : null;
const scoreLine = s => s ? s.races + (s.races === 1 ? ' race' : ' races') + ' scored \u2022 top pick won ' + s.won + '% (favourite ' + s.favourite_won + '%)' : 'No races scored yet';
// One agent's job: goal, what it looks for, research, achievements and score.
function jobBoxes(c, score, achievements) {
  if (!c) return [];
  return [box(head('Goal'), el('p', 'small', c.goal)),
    box(head('Looks for'), ...c.finds.map(f => note('\u2022 ' + f))),
    box(head('Research'), ...c.research.map(([what, on]) => el('div', 'note-row', el('span', 'small', what), badge(on ? 'CONNECTED' : 'NOT CONNECTED', null, on ? '' : 'off'))),
      c.wanted.length ? note('Plugins still needed: ' + c.wanted.join(', ') + '.') : null),
    box(head('Score'), note(scoreLine(score)),
      ...achievements.map(a => row(a.name, a.done ? '\u2713 Done' : 'Not yet')))];
}

// One sheet per agent: what it does, how it helps, what it may look at, what the owner controls.
async function sheetScreen(key) {
  const role = roleOf(key || '');
  if (!role) return teamsScreen();
  const d = await api('/agents/data');
  const mine = d.agents.find(a => a.name === key);
  const tools = role.code ? IN_CODE[key] : mine ? mine.plugins : [];
  const block = (label, ...more) => box(micro(label), ...more);
  const said = el('p', 'muted small', '');
  const path = '/agents/data/' + encodeURIComponent(key);
  const control = [];
  if (role.code) control.push(note('Written in code. There is nothing to switch and no AI behind it.'));
  else {
    if (d.owner) {
      const off = mine && mine.benched;
      const move = el('button', 'secondary-button', off ? 'Return to the board' : 'Move to the bench');
      move.onclick = () => act(said, move, () => send(path, {action: off ? 'unbench' : 'bench'}));
      control.push(move, note('A benched agent is not read on any market.'),
        secondary('Method, record and thread', '#agents/' + key));
    } else control.push(note('Read only. Only the owner can change an agent.'));
    control.push(said);
  }
  const reads = key === 'COACH' ? block('READS FROM',
    note('Designed to read every sport AI and staff read on a ticket, and their tool results, and compose the verdict. It cannot use a tool an agent cannot, and never writes to an agent\u2019s sheet. Until it is switched on, the rules compose the verdict.'),
    el('p', 'small', 'Sport AIs (18): ' + TEAMS.map(t => t[2][0] + ', ' + t[3][0]).join(', ') + '.'),
    el('p', 'small', 'Staff (6): ' + STAFF.slice(1).map(s => s[0]).join(', ') + '.')) : null;
  return [brand(), title(role.name), jediMenu('sheet'), who(role.name, role.initials), micro(role.role), standLine(role, d.agents),
    ...jobBoxes(d.charters?.[key], d.scores?.[key], d.charters?.[key]?.achievements),
    block('WHAT IT DOES', el('p', 'small', role.does)),
    block('HOW IT SUPPORTS THE TEAM', el('p', 'small', role.support), role.isolated ? badge('ISOLATED', null, 'loss') : null),
    block('PLUGINS', ...(tools.length ? tools.map(t => el('div', 'note-row', el('strong', 'small', (PLUGINS[t] || [t])[0]), el('span', 'muted small', (PLUGINS[t] || ['', ''])[1])))
      : [note('None attached.')])),
    block('CONTROL', ...control), reads, secondary('Coaching Staff', '#staff'), secondary('Sport AI Teams', '#teams')];
}

function pluginChooser(d) {
  const agent = el('select', ''), tool = el('select', ''), tip = note('');
  const add = el('button', 'primary-button', 'Propose free plugin');
  agent.setAttribute('aria-label', 'Agent');
  tool.setAttribute('aria-label', 'Free plugin');
  d.agents.forEach(a => agent.add(new Option(roleOf(a.name)?.name || a.name, a.name)));
  const selected = () => d.agents.find(a => a.name === agent.value);
  const refresh = () => {
    const a = selected();
    if (!a) return;
    const racing = ['TB', 'HRN', 'GRY'].includes(a.sport);
    const choices = racing ? ['get_web_research', 'get_scratchings', 'get_weather_track', 'get_runner_profile', 'get_similar_past_runs']
      : a.sport === 'AFL' ? ['get_web_research'] : a.sport === 'SHARED' ? ['get_web_research', 'get_scratchings', 'get_weather_track'] : [];
    tool.replaceChildren();
    choices.filter(k => !a.plugins.includes(k)).forEach(k => tool.add(new Option(PLUGINS[k][0], k)));
    tip.textContent = tool.value ? 'Recommended • ' + PLUGINS[tool.value][0] : 'No further supported plugins for this agent.';
    add.disabled = !tool.value;
  };
  agent.onchange = refresh;
  refresh();
  add.onclick = async () => {
    const a = selected();
    add.disabled = agent.disabled = tool.disabled = true;
    try {
      const r = await send('/agents/data/' + a.name, {action: 'propose', field: 'plugins', value: [...a.plugins, tool.value]});
      tip.textContent = 'Submitted • ' + r.status;
    } catch (e) { tip.textContent = e.message; add.disabled = false; }
    finally { agent.disabled = tool.disabled = false; }
  };
  return box(head('Add a free plugin'), note('Built-in tools only. Changes enter review.'), agent, tip, tool, add);
}

async function pluginsScreen() {
  const d = await api('/agents/data');
  const holders = tool => [...d.agents.filter(a => a.plugins.includes(tool)).map(a => roleOf(a.name)).filter(Boolean).map(r => r.name),
    ...Object.keys(IN_CODE).filter(k => IN_CODE[k].includes(tool)).map(k => roleOf(k).name)];
  return [brand(), title('Plugins'), jediMenu('plugins'), note('Every tool an agent can carry, and who holds it now.'),
    d.owner ? pluginChooser(d) : note('Only the owner can propose plugins.'),
    box(head('Web research'), note('Last successful fetch • local time • private trial'), ...(d.research?.length ? d.research.map(s => {
      const link = el('a', 'small', s.title); link.href = s.url; link.target = '_blank'; link.rel = 'noopener noreferrer';
      return el('div', 'note-row', link, s.summary ? note(s.summary) : null, note([new Date(s.received * 1000).toLocaleString(), ageWarning(new Date(s.received * 1000).toISOString(), s.venue ? 180 : 1500)].filter(Boolean).join(' • ')));
    }) : [note('No sources fetched yet.')] )),
    ...Object.entries(PLUGINS).map(([tool, [name, text]]) => box(el('strong', '', name), el('p', 'small', text),
      note(holders(tool).join(', ') || 'Nobody holds it.'))),
    secondary('All agents', '#agents')];
}

function toast(text) {
  const t = el('div', 'toast', text);
  t.setAttribute('role', 'status');
  document.body.append(t);
  setTimeout(() => t.remove(), 3500);
}
const sportWord = code => SPORTS[code] || code;
async function reportsScreen() {
  const [d, scores] = await Promise.all([api('/reports'), api('/scores')]);
  const s = d.stopped, said = el('p', 'muted small', '');
  const part = (title_, empty, rows, after) => box(head(title_), ...(rows.length ? rows : [note(empty)]), after ? note(after) : null);
  const line = (a, b) => el('div', 'note-row', el('strong', 'small', a), el('span', 'muted small num', b));
  const save = el('button', 'secondary-button', 'Download the record (CSV)');
  save.onclick = async () => {
    const res = await fetch('/export.csv', {headers: {Authorization: 'Bearer ' + token()}});
    if (!res.ok) { said.textContent = 'Download failed.'; return; }
    const a = el('a', '');
    a.href = URL.createObjectURL(await res.blob());
    a.download = 'jedi-record.csv';
    a.click();
  };
  return [brand(), title('Reports'), jediMenu('reports'), note('What the stored records show. None of this changes a pick.'),
    recordBox(scores.record),
    d.archive ? box(head("Paper archive"), row("Exchange quotes", String(d.archive.prices)), row("Locked picks", String(d.archive.picks)), row("With results", String(d.archive.resulted)), row("History picks", String(d.archive.history)), row("Frozen AFL forecasts", String(d.archive.afl))) : null,
    aflBox(d.afl),
    part('Pulled picks • what happened', 'No pulls recorded.', (d.pulled || []).map(p => line(p.selection + ' • ' + startAt(p.at), p.reason + ' • ' + p.result)), 'Confirmed result or exchange fallback. Original paper locks stay in the record.'),
    part('Why picks were stopped', 'Nothing checked in the last two days.',
      [...(s.checked ? [line(s.passed + ' of ' + s.checked + ' passed', 'last two days')] : []), ...s.counts.map(([k, n]) => row(k, String(n))),
        ...s.latest.map(x => line(x.race + ' \u2022 ' + x.runner, x.why))]),
    part('Price spread check', 'No prices stored yet.', d.spread.map(x => row(sportWord(x.sport) + ' \u2022 ' + x.lead, x.passed + ' of ' + x.of)),
      'Multis need a model pick whose market passes this.'),
    part('By price band', 'No winners recorded yet.', d.calibration.bands.map(x => line(x.band, x.runners + ' runners \u2022 won ' + x.won + '% \u2022 market said ' + x.market_said + '%'))),
    part('Favourite by field size', 'No winners recorded yet.', d.calibration.fields.map(x => line(x.size, x.races + ' races \u2022 favourite won ' + x.favourite_won + '%'))),
    part('Sporting view against the market', 'No runner stands well above the market now.',
      d.disagreements.map(x => line(x.race + ' \u2022 ' + x.runner, 'sporting ' + x.sport + '% \u2022 market ' + x.market + '% \u2022 ' + startAt(x.start_utc))), 'A research list. Nothing here locks.'),
    part('Locks rebuilt from saved evidence', 'Saved evidence starts with the next lock.',
      d.replay.map(x => line(x.runner, 'locked ' + (x.locked === null ? dash : (100 * x.locked).toFixed(1) + '%') + ' \u2022 rebuilt ' + (x.rebuilt ? (100 * x.rebuilt).toFixed(1) + '%' : dash)))),
    part('Form data that arrives', 'No racecards stored yet.', d.coverage.map(x => line(sportWord(x.sport) + ' \u2022 ' + x.runners + ' runners',
      'form ' + x.form + '% \u2022 barrier ' + x.barrier + '% \u2022 weight ' + x.weight + '% \u2022 rider ' + x.rider + '%'))),
    box(head('Download the record'), copyBox('Copy the record (spreadsheet text)', recordCsv), window.JediApp ? null : save, said)];
}

// Drag a card by its handle: onto the bench to disable it, back onto the board to return it.
function dragHandle(card, a) {
  const handle = el('span', 'drag', '\u2261');
  handle.setAttribute('aria-label', 'Drag ' + roleOf(a.name).name);
  handle.onclick = e => e.preventDefault();
  handle.onpointerdown = down => {
    down.preventDefault();
    handle.setPointerCapture(down.pointerId);
    card.classList.add('lifted');
    handle.onpointerup = async up => {
      card.classList.remove('lifted');
      const over = document.elementFromPoint(up.clientX, up.clientY);
      const toBench = over && over.closest('.play-bench, .play-empty');
      const toBoard = over && over.closest('.play-grid.board');
      if (a.benched ? !toBoard : !toBench) return;
      try { await send('/agents/data/' + a.name, {action: a.benched ? 'unbench' : 'bench'}); render(true); }
      catch (err) { toast(err.message); }
    };
    handle.onpointercancel = () => card.classList.remove('lifted');
  };
  card.prepend(handle);
  return card;
}
// The Playroom: board and bench. Everyone can look; only the owner can change.
const STATES = [['healthy', 'Active, healthy'], ['throttled', 'Throttled at 80%'], ['breaker', 'Breaker open'], ['shadow', 'Shadow running'],
  ['manual', 'Pending manual'], ['benched', 'Disabled, on the bench'], ['promoted', 'Promoted today'], ['empty', 'No plugins']];
function playCard(a, d, state) {
  const role = roleOf(a.name);
  const tools = state === 'empty' ? [] : a.plugins;
  const remove = tool => {
    const x = el('button', 'chip-x', '\u00d7');
    x.setAttribute('aria-label', 'Remove ' + PLUGINS[tool][0] + ' from ' + role.name);
    x.onclick = async e => {
      e.preventDefault();
      try { await send('/agents/data/' + a.name, {action: 'propose', field: 'plugins', value: a.plugins.filter(p => p !== tool)}); toast('Sent to shadow. It changes only with your yes.'); }
      catch (err) { toast(err.message); }
    };
    return x;
  };
  const card = el('a', 'play-card ' + state,
    state === 'manual' ? el('span', 'flag', 'MANUAL') : null,
    el('div', 'play-top', el('strong', '', role.name), el('span', 'dot')),
    d.charters?.[a.name] ? el('span', 'play-version', d.charters[a.name].finds.slice(0, 2).join(' \u2022 ')) : null,
    d.scores?.[a.name] ? el('span', 'play-version', 'Top pick won ' + d.scores[a.name].won + '% of ' + d.scores[a.name].races) : null,
    el('span', 'play-version', 'v' + a.version + (state === 'promoted' ? ' \u2713' : '')),
    el('div', 'play-left', el('span', 'num big', String(a.left)), micro('calls left today')),
    el('div', 'chips', ...(tools.length ? tools.filter(t => PLUGINS[t]).map(t => el('span', 'chip-p', PLUGINS[t][0], d.owner ? remove(t) : null))
      : [el('span', 'chip-p add', d.owner ? '+ Add plugin' : 'No plugins')])),
    el('div', 'play-foot', el('span', '', 'SHADOW \u2014'), el('span', '', 'n=' + (a.sample || 0))),
    role.isolated ? badge('ISOLATED', null, 'loss') : running(d.agents, a.name) ? null : el('span', 'play-standby', 'STANDBY'));
  card.href = '#sheet/' + a.name;
  return card;
}
const SPORT_HEADS = {TB: '/head-horse.webp', HRN: '/head-horse.webp', GRY: '/head-greyhound.webp'};
// The AI All Stars: the Colosseum is their home page.
async function playroomScreen() {
  const d = await api('/agents/data');
  const usable = d.providers.some(p => p.on);
  const left = usable ? Math.max(0, d.cap - d.used_today) : 0;
  const state = a => {
    const p = d.proposals.filter(x => x.agent === a.name);
    if (a.benched) return 'benched';
    if (p.some(x => x.status === 'PENDING MANUAL')) return 'manual';
    if (p.some(x => x.status === 'SHADOW')) return 'shadow';
    if (p.some(x => x.status === 'PROMOTED' && x.made_at_utc.slice(0, 10) === new Date().toISOString().slice(0, 10))) return 'promoted';
    if (!a.plugins.length) return 'empty';
    if (usable && !left) return 'breaker';
    if (usable && d.near_cap) return 'throttled';
    return usable ? 'healthy' : 'idle';
  };
  const agents = d.agents.filter(a => roleOf(a.name)).map(a => ({...a, left}));
  const groups = [...TEAMS.map(t => [t[0], t[1], agents.filter(a => a.sport === t[0])])];
  const benched = agents.filter(a => a.benched);
  const drag = (card, a) => d.owner ? dragHandle(card, a) : card;
  const headRow = (id, sport) => el('div', 'play-sport', el('h3', '', sport.toUpperCase()), SPORT_HEADS[id] ? image(SPORT_HEADS[id]) : null);
  const top = el('header', 'arena-head', image('/icon-192.png'),
    el('div', 'arena-name', el('h1', '', 'THE PLAYROOM'), el('span', '', 'AI ALL STARS')),
    el('div', 'arena-who', el('span', '', d.owner ? 'OWNER ONLY' : 'READ ONLY'), el('span', '', 'AI ENGINE')));
  const arena = el('div', 'arena', image('/hero-arena.webp', 'A gold Spartan helmet before the Colosseum'),
    el('div', 'arena-title', el('span', '', 'GOLD COLOSSEUM \u00b7 SPARTAN HELMET'), el('strong', '', 'AI All Stars')));
  return [top, arena,
    jediMenu('playroom'), d.throttled || !usable ? el('div', 'play-bar', el('strong', '', 'AIs RESTING'), el('span', '', 'Plain rules are doing the reading')) : null,
    pausedBanner(d), aiBoard(d), aiLights(d), pipelineBox(d), secondary('Engine Build: coaches and plugins', '#engine'),
    fold('Coaching staff', 'They direct and check the whole team', ...STAFF.map(s => roleOf(s[4])).map(r => opensSheet(r, d.agents, el('p', 'small', d.charters?.[r.key]?.goal || r.does)))),
    micro('Coach feed'), d.notes.length ? el('div', 'play-feed', ...d.notes.map(noteRow)) : empty('No notes yet. The coach reports after settlement.'),
    ...groups.flatMap(([id, sport, list]) => { const on = list.filter(a => !a.benched);
      return [fold(sport + ' team', on.length + ' AIs' + (on.some(a => running(d.agents, a.name)) ? ', reading races' : ', waiting for data'), headRow(id, sport), on.length ? el('div', 'play-grid board', ...on.map(a => drag(playCard(a, d, state(a)), a))) : el('div', 'play-empty', 'No agents on this sport.'))]; }),
    headRow('', 'Bench'), benched.length ? el('div', 'play-bench', ...benched.map(a => drag(playCard(a, d, 'benched'), a)))
      : el('div', 'play-empty', el('span', '', 'BENCH EMPTY'), note(d.owner ? 'Drag a card here to disable it.' : 'Only the owner can move agents.')),
    note('Calls are shared by the whole team.' + (d.sharing ? '' : ' Race data is not sent to outside AI yet.'))];
}

// The range a strike rate could honestly be, given how few picks have settled.
function wilson(settled) {
  const n = settled.length;
  if (!n) return dash;
  const p = settled.filter(r => r.outcome === 'WIN').length / n, z = 1.96, d = 1 + z * z / n;
  const mid = p + z * z / (2 * n), half = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n));
  return Math.round(100 * (mid - half) / d) + '\u2013' + Math.round(100 * (mid + half) / d) + '%';
}
// What the paper locks have done so far, said plainly, including when that is nothing.
function recordBox(r) {
  if (!r) return null;
  const units = v => (v > 0 ? '+' : '') + v.toFixed(2) + ' units';
  return box(head('Your paper record', badge('NOT PROVEN', null, 'off')),
    row('Paper locks', String(r.locks)), row('With an exchange result', String(r.resulted)), row('Still waiting', String(r.waiting)),
    ...(r.resulted ? [row('Won', String(r.won)), r.dead_heats ? row('Dead heats', String(r.dead_heats)) : null, row('Lost', String(r.lost)),
      r.void ? row('Void (scratched)', String(r.void)) : null, row('Paper money bet', dollars(r.staked_dollars)), row('Up or down, after commission', (r.net_dollars < 0 ? '-' : '+') + dollars(Math.abs(r.net_dollars))),
      row('One unit each, before commission', units(r.net_units)),
      row('Longest losing run', String(r.worst_run))] : []),
    note('No predictive advantage has been shown. These are exchange results, not official ones, and no money was bet.'),
    r.without_evidence ? note('Locked before the full inputs were saved, so they cannot be rebuilt: ' + r.without_evidence + '.') : null);
}

// Pre-game forecasts are frozen separately from historical scores.
function aflBox(a) {
  if (!a) return null;
  const top = head('AFL model', badge('PAPER', null, 'off'));
  if (!a.teams.length) return box(top, note(a.on ? 'Loading past seasons.' : 'Off until a contact email is added for the free score service.'));
  return box(top, row('Frozen forecasts scored', String(a.live.n)), a.live.n ? note('Brier ' + a.live.brier + ' • Log loss ' + a.live.loss + ' • Draws count half') : null, row('Past games tested', String(a.games)), row('Winner picked', a.picked == null ? dash : a.picked + '%'), row('Home team won', a.home_won == null ? dash : a.home_won + '%'),
    row('Log loss (lower is better, a coin is 0.693)', a.log_loss == null ? dash : String(a.log_loss)),
    ...a.coming.map(g => row(g.home + ' v ' + g.away, (g.made ? (g.pick || 'Even') + ' • ' : 'Preview • ') + g.home_chance + '% home')),
    ...a.teams.map(([team, rating], i) => row((i + 1) + '. ' + team, String(rating))),
    note('From scores only. No injuries, teams or prices. Only frozen picks count toward prospective scores. No edge proven.'),
    note('AFL fixture and score data sourced from Squiggle.'));
}

// How each way of reading a race has done, against the winners the exchange reported.
function scoreBox(s) {
  const lines = s.same_races.length ? s.same_races : s.all_races.races ? [s.all_races] : [];
  return box(head('Scoreboard', badge(s.recorded + (s.recorded === 1 ? ' result' : ' results'))),
    ...(lines.length ? lines.map(t => el('div', 'note-row', el('strong', 'small', t.name),
      el('span', 'muted small num', t.races + ' races \u2022 top pick won ' + t.top_pick_won + '% \u2022 log loss ' + t.log_loss + ' \u2022 Brier ' + t.brier)))
      : [note('No winners recorded yet, so nothing can be scored.')]),
    ...(s.by_sport || []).map(t => row(SPORTS[t.name] || t.name, t.races + ' races \u2022 favourite won ' + t.top_pick_won + '%')),
    s.counter ? note('Fetches today, ' + s.counter) : null,
    note('Lower log loss and Brier are better. A few races prove nothing. Winners are the exchange\u2019s report, not official results.'));
}

async function evolutionScreen() {
  const d = await api('/agents/data');
  const stages = [['Propose', 'A coach suggests a new method after reviewing misses.'], ['Shadow run', 'It predicts beside the champion but counts for nothing.'],
    ['Score', 'Both are measured on the same settled markets.'],
    ['Upgrade', 'After 14 days and 100 races with a known winner, a clearly better method or plug-in goes live by itself and is put back if it turns out worse. Weight changes wait for your yes.']];
  return [brand(), title('Evolution Lab'), jediMenu('evolution'), note('Nothing is promoted on a hunch. A challenger must prove it on settled results.'),
    box(...stages.map(stepRow)), scoreBox(await api('/scores')),
    box(head('Changes on trial'), ...(d.proposals.length ? d.proposals.map(changeRow) : [note('None yet.')]))];
}

const CASES = [
  ['Bill Benter', 'Horses, Hong Kong', 'Computer model blended with the public odds. Reported close to US$1 billion.', 'Your own form view plus the market beats either alone.', 'Blend is built. Form AIs not switched on.', 'https://www.bloomberg.com/news/features/2018-05-03/the-gambler-who-cracked-the-horse-racing-code', 'Bloomberg'],
  ['Alan Woods', 'Horses, Hong Kong', 'Australian who teamed with Benter, then ran his own computer syndicate. Fortune estimated at $670 million.', 'Keep records and keep feeding the model.', 'Ledger is built.', 'https://qldbridge.com.au/players/alan-woods', 'qldbridge.com.au'],
  ['Zeljko Ranogajec', 'Racing and more', 'Australian syndicate turning over a reported $3 billion plus a year, helped by rebates.', 'Rebates matter at huge volume.', 'Not available to us for free.', 'https://www.canberratimes.com.au/story/5408800/meet-the-joker-the-australian-who-is-the-biggest-gambler-in-the-world/', 'Canberra Times'],
  ['Tony Bloom', 'Football', 'Statistical models through Starlizard. A High Court claim alleged about \u00a3600m a year; that is an allegation.', 'Price the game yourself, then compare.', 'Not built.', 'https://www.racingpost.com/news/britain/high-court-case-alleges-tony-blooms-betting-empire-makes-600m-a-year-so-what-do-we-know-about-his-starlizard-syndicate-aNlkE7t8daxQ/', 'Racing Post'],
  ['Matthew Benham', 'Football', 'Used a published score model, then founded Smartodds.', 'Good published science is a strong start.', 'Not built.', 'https://en.wikipedia.org/wiki/Matthew_Benham', 'Wikipedia']];
const WARNINGS = [
  ['Kaunitz research team', 'Soccer, 2017 paper', 'Made money by spotting odds out of line with other bookmakers. Then their accounts were limited.', 'Winning can get you restricted.', 'Not built. Needs several bookmakers.', 'https://arxiv.org/abs/1710.02824', 'arXiv'],
  ['Centaur Galileo fund', 'Sports fund, London', 'Launched 2010, liquidated with investor money lost.', 'Good software claims are not proof.', 'Paper only until results are scored.', 'https://complianceweek.com/first-ever-sports-betting-hedge-fund-craps-out/16908.article', 'Compliance Week'],
  ['Courtside data race', 'Tennis, 2014', 'A data scout was arrested at the Australian Open. The charge was later dropped.', 'Speed games are not ours to play.', 'No in-play betting.', 'https://www.sbs.com.au/news/article/charge-dropped-in-vic-courtsiding-case/1dilma2cg', 'SBS']];
const caseBox = ([name, sport, what, lesson, us, url, source]) => {
  const out = el('a', 'small', 'Source: ' + source);
  out.href = url; out.target = '_blank'; out.rel = 'noopener noreferrer';
  return box(head(name), micro(sport), el('p', 'small', what), el('p', 'small', 'Lesson: ' + lesson), el('p', 'muted small', 'Our app: ' + us), out);
};
async function foundationsScreen() {
  return [brand(), title('Foundations'), jediMenu('foundations'), note('Who has beaten the market. Checked 28 Dec 2026. Winnings are reported figures, not audited.'),
    longer('cases', CASES.map(caseBox), 4), head('Where it went wrong'), note('Three real cases, then two common traps.'), ...WARNINGS.map(caseBox),
    box(head('Too little data'), el('p', 'small', 'A model learns luck instead of form. New ideas run in the shadows first.')),
    box(head('Staking too big'), el('p', 'small', 'One bad run empties the bank. Paper stakes are capped, and small while unproven.')),
    link('secondary-button', '#support', 'Safer gambling \u2022 1800 858 858')];
}

// The AI engine pages. The server holds the sheets; only the owner can change one.
const sportName = code => ({...SPORTS, AFL: 'AFL', NRL: 'NRL', NBA: 'NBA', TENNIS: 'Tennis', CRICKET: 'One-day cricket', COMBAT: 'UFC and boxing', SHARED: 'Every sport'}[code] || code);
const agentName = name => {
  const [code, kind] = name.split('_');
  const word = w => w.charAt(0) + w.slice(1).toLowerCase();
  return kind ? sportName(code) + ' \u2013 ' + word(kind) : word(code);
};
const noteRow = n => el('div', 'note-row', micro(sportName(n.sport) + (n.structural ? ' \u2022 STRUCTURAL' : '') + (n.provisional ? ' \u2022 PROVISIONAL' : '')), el('p', 'small', n.note), note('Card ' + n.ticket_id));
const coachNotes = notes => box(head('Coach notes'), ...(notes.length ? notes.map(noteRow) : [note('No notes yet. The coach writes one for each wrong pick once results are in.')]));
const changeRow = p => row(agentName(p.agent || '') + ' \u2022 ' + p.field.replace('_', ' '), {SHADOW: 'In shadow', WATCH: 'Being watched', PROMOTED: 'Promoted', REVERTED: 'Put back', REJECTED: 'Not better', CLOSED: 'Closed', DEMOTE_PENDING: 'Needs your call', 'PENDING MANUAL': 'Waiting for you', BINNED: 'Binned'}[p.status] || p.status);
function engineBox(d) {
  const h = d.health, on = d.providers.filter(p => p.on).length;
  return box(head('AI engine', badge(on ? 'On' : 'Waiting for keys', null, on ? '' : 'off')),
    row('Free providers ready', on + ' of ' + d.providers.length), row('Calls today', d.used_today + ' of ' + d.cap),
    row('Race data to outside AI', d.sharing ? 'Allowed' : 'Blocked'),
    row('Auditor asked', String(h.skeptic_asked)), row('Auditor vetoed', String(h.skeptic_vetoed)),
    ...h.jobs.map(j => row(j.job + ' answers', j.answered + ' of ' + j.calls)),
    ...h.changed.map(c => note(c.provider + ' changed model: ' + c.answered_as.join(', ') + '. Treat its record as a new one.')),
    d.sharing ? null : note('Blocked until the data owner\u2019s terms are confirmed. Each provider\u2019s test uses a made-up race, so it works now.'));
}
function providerCard(p, owner, said) {
  const trains = {YES: 'Trains on free data', NO: 'Does not train', DEPENDS: 'Some models may train'}[p.privacy.trains];
  const source = link('secondary-button small-button', p.privacy.source, 'Their terms');
  source.target = '_blank';
  source.rel = 'noopener noreferrer';
  const parts = [head(p.name, badge(p.on ? 'On' : 'Off', null, p.on ? '' : 'off')),
    p.stale ? badge('STALE LIMITS', null, 'loss') : null,
    p.stale ? note('Measured over a week ago, so only a fifth of it is used. Enter the limits again.') : null,
    p.on ? null : note('Off: ' + p.why + '.'),
    p.missing.length ? note('Missing in Render: ' + p.missing.join(', ')) : null,
    row('Calls so far', String(p.calls || 0)), row('Times refused as too fast', String(p.rate_limited || 0)),
    row('Seconds resting', String(p.breaker_s || 0)),
    row('Daily limit in use', p.limit ? String(p.limit.rpd) : 'Not measured'), badge(trains, null, p.privacy.trains === 'NO' ? '' : 'off'),
    note(p.privacy.says), source];
  if (owner && p.on) {
    const result = el('p', 'small', '');
    const test = el('button', 'secondary-button', 'Test with a made-up race');
    test.onclick = async () => {
      test.disabled = true;
      result.textContent = 'Asking\u2026';
      try { const r = await send('/agents/selftest', {provider: p.id}); result.textContent = (r.ok ? 'Working. ' : 'Not working. ') + r.said; }
      catch (e) { result.textContent = e.message; }
      test.disabled = false;
    };
    parts.push(test, result);
  }
  if (owner) {
    const field = (text, type) => {
      const i = el('input', 'field');
      i.type = type;
      i.placeholder = text;
      i.setAttribute('aria-label', p.name + ': ' + text);
      return i;
    };
    const model = field('Model name from the account', 'text');
    const rpm = field('Requests per minute', 'number');
    const rpd = field('Requests per day', 'number');
    const save = el('button', 'secondary-button', 'Save limits');
    save.onclick = () => act(said, save, () => send('/agents/providers', {provider: p.id, model: model.value.trim(), rpm: Number(rpm.value), rpd: Number(rpd.value)}));
    parts.push(el('details', '', el('summary', '', 'Enter limits'), model, rpm, rpd, save));
  }
  return box(...parts);
}
async function act(said, button, work) {
  button.disabled = true;
  try {
    await work();
    render();
  } catch (e) {
    said.textContent = e.message;
  } finally { button.disabled = false; }
}
async function agentList() {
  const d = await api('/agents/data');
  const said = el('p', 'muted small', '');
  const groups = new Map();
  d.agents.forEach(a => groups.set(a.sport, [...(groups.get(a.sport) || []), a]));
  const exportIt = el('button', 'secondary-button', 'Export the record (CSV)');
  exportIt.onclick = async () => {
    const res = await fetch('/agents/telemetry.csv', {headers: {Authorization: 'Bearer ' + token()}});
    if (!res.ok) { said.textContent = 'Export failed.'; return; }
    const a = el('a', '');
    a.href = URL.createObjectURL(await res.blob());
    a.download = 'agents.csv';
    a.click();
  };
  return [brand(), title('Agents'), note('Advice only. Agents never change a locked pick, and the app runs without them.'),
    d.throttled ? badge('AIs resting', null, 'off') : null,
    pipelineBox(d),
    box(row('AI calls today', d.used_today + ' of ' + d.cap)),
    ...[...groups].sort((a, b) => (a[0] === 'SHARED') - (b[0] === 'SHARED')).map(([sport, list]) => (list.some(a => d.scores?.[a.name]) || sport === 'SHARED' ? (...x) => box(head(sportName(sport)), ...x) : (...x) => fold(sportName(sport), 'No races scored yet', ...x))(
      ...list.map(a => item('self-test', agentName(a.name), scoreLine(d.scores?.[a.name]), el('span', 'muted', '\u203a'), '#agents/' + a.name)))),
    coachNotes(d.notes),
    box(head('Changes waiting'), ...(d.proposals.length ? d.proposals.map(changeRow) : [note('None.')])),
    engineBox(d),
    head('Providers'), note('What each does with what it is sent, read from its own pages on ' + (d.read_on || 'no date') + '.'),
    ...d.providers.map(p => providerCard(p, d.owner, said)),
    box(head('Switched off'), note('Paid, so never called: ' + d.switched_off.join(', ') + '.')),
    said, d.owner ? exportIt : null];
}
async function agentSheet(name) {
  const d = await api('/agents/data/' + encodeURIComponent(name));
  const s = d.sheet;
  const path = '/agents/data/' + encodeURIComponent(name);
  const said = el('p', 'muted small', '');
  const button = (text, work) => {
    const b = el('button', 'secondary-button', text);
    b.onclick = () => act(said, b, work);
    return b;
  };
  const out = [brand(), title(agentName(name)), note('Version ' + s.version + ' \u2022 ' + sportName(s.scope)),
    ...jobBoxes(d.charter, d.score, d.achievements),
    box(head('Job'), el('p', 'small', s.exact_role), micro('Method'), el('p', 'small', s.guiding_method),
      micro('Weight in the pick'), note(String(s.weight)),
      micro('May look at'), note(s.plugins.map(p => p.replace('get_', '').replace('run_', '').replace(/_/g, ' ')).join(', ')),
      micro('Provider order'), note(s.chain.join(', then ') + ', then plain rules'),
      micro('If it fails'), note(s.failure_mode)),
    box(head('Record'), row('AI calls', String(d.stats.calls)), row('Failures', String(d.stats.failures)), row('Tokens', String(d.stats.tokens)),
      row('Average time', d.stats.latency_ms === null ? none : d.stats.latency_ms + ' ms'),
      row('Shadow wins', String(d.proposals.filter(p => p.status === 'PROMOTED').length)),
      ...s.promotion_record.map(r => note('Version ' + r.version + ': ' + r.reason))),
    box(head('Changes'), ...(d.proposals.length ? d.proposals.map(p => el('div', '', changeRow(p), note(p.reason + ' \u2022 ' + p.sample + ' of ' + d.needed + ' settled picks'),
      ...(d.owner && p.status === 'PENDING MANUAL' ? [
        button('Promote by hand', () => send(path, {action: 'promote', proposal_id: p.proposal_id})),
        button('Bin it', () => send(path, {action: 'bin', proposal_id: p.proposal_id}))] : []))) : [note('None.')]), said),
    s.scope !== 'SHARED' || name === 'COACH' ? coachNotes(d.notes) : null];
  if (d.owner) {
    const method = el('textarea', 'field');
    method.value = s.guiding_method;
    method.setAttribute('aria-label', 'Guiding method');
    const listed = (value, label) => {
      const i = el('input', 'field');
      i.value = value.join(', ');
      i.setAttribute('aria-label', label);
      return i;
    };
    const plugins = listed(s.plugins, 'Plugins');
    const chain = listed(s.chain, 'Provider order');
    const items = i => i.value.split(',').map(v => v.trim()).filter(Boolean);
    const propose = (field, value) => () => send(path, {action: 'propose', field, value: value()});
    out.push(box(head('Edit'), note('A change runs in shadow first. A clearly better method or plug-in then goes live by itself.'),
      method, button('Trial this method', propose('guiding_method', () => method.value)),
      plugins, button('Trial these plugins', propose('plugins', () => items(plugins))),
      chain, button('Trial this order', propose('chain', () => items(chain))),
      s.version > 1 ? button('Revert to the previous version', () => send(path, {action: 'revert'})) : null,
      d.proposals.some(p => p.status === 'DEMOTE_PENDING') ? button('Keep this version', () => send(path, {action: 'keep'})) : null));
    if (d.cards.length) {
      const which = el('select', 'field', ...d.cards.map(c => {
        const o = el('option', '', c.selection + (c.venue ? ' \u2013 ' + c.venue : ''));
        o.value = c.ticket_id;
        return o;
      }));
      which.setAttribute('aria-label', 'Card');
      const question = el('textarea', 'field');
      question.maxLength = 500;
      question.placeholder = 'Ask this agent about the card';
      question.setAttribute('aria-label', 'Question');
      out.push(box(head('Ask'), which, question, button('Ask', () => send(path + '/ask', {ticket_id: which.value, question: question.value})),
        ...d.thread.map(m => el('div', 'note-row', el('p', 'small', m.question), el('p', 'muted small', m.answer)))));
    } else out.push(box(head('Ask'), note('No upcoming card to ask about.')));
  }
  return [...out, secondary('All agents', '#agents')];
}
// Phone tools: watch list, paper bank and calculators. All kept on this phone; nothing is placed or sent.
const readStore = (key, fallback) => { try { return JSON.parse(stored(key)) || fallback; } catch (e) { return fallback; } };
const writeStore = (key, v) => keep(key, JSON.stringify(v));
const BANK_LOCK = 0.35, BANK_VAULT = 0.5;
const cents = n => Math.round(n * 100) / 100;
// Half of each paper win is set aside. A fall of 35% from the best the bank has been locks it.
function bankState() {
  const b = readStore('bank', null);
  if (!b) return null;
  let active = b.start, vault = 0, peak = b.start, locked = false, open = 0;
  b.bets.filter(x => x.done).sort((x, y) => x.done - y.done).forEach(x => {
    if (x.status === 'won') { const profit = x.stake * (x.odds - 1); vault += profit * BANK_VAULT; active += profit * (1 - BANK_VAULT); }
    if (x.status === 'lost') active -= x.stake;
    peak = Math.max(peak, active);
    if ((peak - active) / peak >= BANK_LOCK) locked = true;
  });
  b.bets.forEach(x => { if (x.status === 'open') open += x.stake; });
  return {b, active: cents(active), vault: cents(vault), open: cents(open), free: cents(active - open),
    fall: peak ? (peak - active) / peak : 0, locked};
}
function bankAdd(text, stake, odds, legs) {
  const state = bankState();
  if (!state) return 'Set a starting paper bank first: open Paper Bank.';
  if (state.locked) return 'The paper bank is locked after a 35% fall. Start a new bank to carry on.';
  if (!(stake > 0)) return 'Enter a stake first.';
  if (!(odds > 1)) return 'The price must be above $1.';
  if (stake > state.free) return 'Only ' + dollars(state.free) + ' is free in the paper bank.';
  state.b.bets.push({id: Date.now() + '-' + state.b.bets.length, text, stake: cents(stake), odds: cents(odds), status: 'open', ...(legs ? {legs} : {})});
  return writeStore('bank', state.b) ? '' : 'This phone would not save it.';
}
// The next multis go into the paper bank at $5 each: once by itself, and again when tapped.
const MULTI_STAKE = 5, MULTI_HOURS = 20, MULTI_BANK = 1000;
const multiText = m => m.legs.map(l => l.runner).join(' + ');
// One multi into the paper bank. '' when saved, else why not.
function bankMulti(m, commission) {
  if (!readStore('bank', null) && !writeStore('bank', {start: MULTI_BANK, bets: []})) return 'This phone would not save it.';
  if (readStore('bank', null).bets.some(x => x.status === 'open' && x.text === multiText(m))) return 'Already in the paper bank.';
  return bankAdd(multiText(m), MULTI_STAKE, netPrice(m.price, m.legs.every(l => l.source === 'book') ? 0 : commission),
    m.legs.map(l => ({runner: l.runner, market_id: l.market_id})));
}
// A tap always works: it is paper and yours. Only the automatic first fill waits for the engine.
async function bankNextMultis(tapped) {
  const engine = tapped ? null : (await api('/agents/data')).engine;
  if (engine?.paused) return {added: 0, said: engine.why};
  const d = await api('/boards?horizon=today&hours=' + MULTI_HOURS);
  if (!d.multis.length) return {added: 0, said: 'No priced multi in the next ' + MULTI_HOURS + ' hours yet.'};
  if (!readStore('bank', null) && !writeStore('bank', {start: MULTI_BANK, bets: []})) return {added: 0, said: 'This phone would not save it.'};
  let added = 0, why = '';
  for (const m of d.multis) {
    const text = m.legs.map(l => l.runner).join(' + ');
    if (readStore('bank', null).bets.some(x => x.text === text)) continue;
    why = bankAdd(text, MULTI_STAKE, netPrice(m.price, m.legs.every(l => l.source === 'book') ? 0 : d.commission),
      m.legs.map(l => ({runner: l.runner, market_id: l.market_id})));
    if (why) break;
    added++;
  }
  return {added, said: why || (added ? 'Added ' + added + ' multis at ' + dollars(MULTI_STAKE) + ' each.' : 'Those multis are already in the bank.')};
}
async function firstMultis() {
  if (stored('autoMultis') || !token()) return;
  try {
    const made = await bankNextMultis();
    if (made.added) { keep('autoMultis', '1'); if (location.hash === '#bank') render(true); }
  } catch (e) { /* tried again the next time the app opens */ }
}
// Marks open paper bets from the exchange's results. A bet with a scratched leg is left for you.
async function settleBank() {
  const b = readStore('bank', null);
  if (!b || !token()) return 0;
  const open = b.bets.filter(x => x.status === 'open').slice(0, 60);
  const legsOf = x => x.legs || x.text.split(' + ').map(runner => ({runner}));
  const sent = open.flatMap(x => legsOf(x).map(l => ({runner: l.runner, market_id: l.market_id || '',
    after: new Date(Number(x.id.split('-')[0])).toISOString().slice(0, 19) + 'Z'}))).slice(0, 200);
  if (!sent.length) return 0;
  const got = (await send('/paper/results', {legs: sent})).results;
  const now = readStore('bank', null);
  let at = 0, done = 0;
  for (const x of open) {
    const legs = got.slice(at, at += legsOf(x).length);
    if (legs.length < legsOf(x).length) break;
    const status = legs.includes('lost') ? 'lost' : legs.every(r => r === 'won') ? 'won' : null;
    const bet = now.bets.find(y => y.id === x.id);
    if (status && bet && bet.status === 'open') { bet.status = status; bet.done = Date.now(); bet.auto = true; done++; }
  }
  if (done) writeStore('bank', now);
  return done;
}
function bankCsv() {
  const state = bankState();
  const quote = t => '"' + String(t).replace(/^[=+\-@]/, "'$&").replace(/"/g, '""') + '"';
  return ['selection,stake,price,result', ...(state ? state.b.bets.map(x => [quote(x.text), x.stake, x.odds, x.status].join(',')) : [])].join('\n');
}
// A copy box works inside the phone app, where a file download does not.
function copyBox(label, make) {
  const out = el('textarea', 'field'), b = el('button', 'secondary-button', label), said = el('p', 'muted small', '');
  out.readOnly = true; out.hidden = true;
  out.setAttribute('aria-label', label);
  b.onclick = async () => {
    try {
      out.value = await make();
      out.hidden = false;
      try { await navigator.clipboard.writeText(out.value); said.textContent = 'Copied. Paste it into a note, email or spreadsheet.'; }
      catch (e) { out.select(); said.textContent = 'Press and hold the text to copy it.'; }
    } catch (e) { said.textContent = e.message; }
  };
  return el('div', '', b, out, said);
}
async function recordCsv() {
  const res = await fetch('/export.csv', {headers: {Authorization: 'Bearer ' + token()}});
  if (!res.ok) throw new Error('The record could not be read (' + res.status + ').');
  return res.text();
}
async function bankScreen() {
  try { await settleBank(); } catch (e) { /* marked next time */ }
  const state = bankState();
  const top = [brand(), title('Paper Bank'), jediMenu('bank'), note('Pretend money only. It shows how your picks would have gone. Kept on this phone.')];
  const start = field('Starting paper bank (AUD)', 'number');
  const begin = el('button', 'primary-button', state ? 'Start a new bank' : 'Start the bank');
  const said = el('p', 'muted small', '');
  begin.onclick = () => {
    if (!(Number(start.value) > 0)) { said.textContent = 'Enter an amount above zero.'; return; }
    if (state && begin.dataset.sure !== '1') { begin.dataset.sure = '1'; begin.textContent = 'Tap again to clear the old bank'; return; }
    writeStore('bank', {start: cents(Number(start.value)), bets: []});
    render(true);
  };
  const more = el('button', 'primary-button', 'Add next ' + MULTI_HOURS + ' hours of multis, ' + dollars(MULTI_STAKE) + ' each');
  const told = el('p', 'muted small', '');
  more.onclick = async () => {
    more.disabled = true; told.textContent = 'Adding\u2026';
    try { const made = await bankNextMultis(true); if (made.added) render(true); else told.textContent = made.said; }
    catch (e) { told.textContent = e.message; }
    more.disabled = false;
  };
  const multiBox = box(head('Multis'), more, told, note('Up to 20 multis. Mostly market favourites, not predictions. They mark themselves Won or Lost when the exchange reports the result, which can take hours.'));
  if (!state) return [...top, multiBox, box(head('Set up'), start, begin, said), note('Then add picks with \u201cSave to paper bank\u201d on the slip.')];
  const mark = (x, status) => { const b = readStore('bank', null); const bet = b.bets.find(y => y.id === x.id);
    bet.status = status; bet.done = status === 'open' ? 0 : Date.now(); writeStore('bank', b); render(true); };
  const ended = state.b.bets.filter(x => x.done && ['won', 'lost'].includes(x.status)).sort((a, b) => a.done - b.done);
  let run = 0;
  const bankLine = ended.length ? [[new Date(ended[0].done).toISOString(), 0], ...ended.map(x => [new Date(x.done).toISOString(), run = cents(run + (x.status === 'won' ? x.stake * (x.odds - 1) : -x.stake))])] : [];
  const button = (text, x, status) => { const b = el('button', 'secondary-button small-button', text); b.onclick = () => mark(x, status); return b; };
  return [...top, multiBox,
    state.locked ? box(head('Locked', badge('35% FALL', null, 'loss')), note('No new paper picks until you start a new bank.')) : null,
    box(head('Bank'), row('Playing bank', dollars(state.active)), row('Set aside (half of wins)', dollars(state.vault)),
      row('In open picks', dollars(state.open)), row('Free to use', dollars(state.free)),
      row('Down from its best', (state.fall * 100).toFixed(1) + '% (locks at 35%)')),
    bankLine.length > 1 ? box(head('Your line'), moneyLine(bankLine)) : null,
    state.b.bets.length ? box(head('Your bets', badge(state.b.bets.length + ' saved')), longer('bank', state.b.bets.slice().reverse().map(x => el('details', 'bank-row keep',
      el('summary', '', el('div', 'grow', el('strong', '', x.text), el('span', 'muted small num', dollars(x.stake) + ' at ' + dollars(x.odds))), stateChip({won: 'WINNER', lost: 'LOSER', void: 'REMOVED'}[x.status])),
      el('div', 'tabs', ...(x.status === 'open' ? [button('Won', x, 'won'), button('Lost', x, 'lost'), button('Void', x, 'void')] : [button('Undo result', x, 'open')])))), 12),
      note('They mark themselves. Tap one to mark it by hand.')) : null,
    state.b.bets.length ? box(head('Download my picks'), copyBox('Copy my paper picks', async () => bankCsv())) : box(empty('No paper picks yet. Add one from the slip on Boards.')),
    box(head('New bank'), start, begin, said)];
}
const watchList = () => readStore('watch', {});
const watchKey = l => l.market_id + '|' + l.runner;
function watchButton(l) {
  const on = () => Boolean(watchList()[watchKey(l)]);
  const b = el('button', 'secondary-button small-button', on() ? 'Watching \u2713' : 'Watch');
  b.onclick = () => {
    const list = watchList();
    if (list[watchKey(l)]) delete list[watchKey(l)];
    else list[watchKey(l)] = {runner: l.runner, event: [l.event, l.market].filter(Boolean).join(' \u2022 '), price: l.price, start: l.start_utc};
    writeStore('watch', list);
    b.textContent = on() ? 'Watching \u2713' : 'Watch';
  };
  return b;
}
const minutesTo = iso => Math.round((new Date(iso) - Date.now()) / 60000);
function watchAlerts() {
  const list = watchList();
  Object.entries(list).forEach(([key, w]) => {
    const left = minutesTo(w.start);
    if (!w.told && left > 0 && left <= 30) { w.told = true; writeStore('watch', list); toast(w.runner + ' starts in ' + left + ' min'); }
  });
}
async function watchScreen() {
  const boards = await Promise.all(['today', '48h', 'week'].map(h => api('/boards?horizon=' + h).catch(() => null)));
  const now = new Map();
  boards.filter(Boolean).forEach(d => d.singles.forEach(r => (r.legs || [r]).forEach(l => now.set(watchKey(l), l.price))));
  const credit = (boards.find(d => d && d.shop_credit) || {}).shop_credit; // any price here may be a bookmaker's
  const list = Object.entries(watchList()).sort((a, b) => String(a[1].start).localeCompare(String(b[1].start)));
  const card = ([key, w]) => {
    const price = now.get(key), moved = price && w.price ? (price / w.price - 1) * 100 : null, left = minutesTo(w.start);
    const remove = el('button', 'secondary-button small-button', 'Stop watching');
    remove.onclick = () => { const all = watchList(); delete all[key]; writeStore('watch', all); render(true); };
    return box(head(w.runner, left <= 0 ? badge('STARTED', null, 'off') : left <= 30 ? badge('STARTS IN ' + left + ' MIN', null, 'loss') : null),
      note(w.event + ' \u2022 ' + startAt(w.start)), row('Price when you watched it', dollars(w.price)),
      row('Price now', price ? dollars(price) : dash),
      moved !== null && Math.abs(moved) >= 5 ? row('Price alert', (moved > 0 ? 'Out ' : 'In ') + Math.abs(moved).toFixed(0) + '%') : null, remove);
  };
  return [brand(), title('Watch List'), jediMenu('watch'), note('Alerts show while the app is open. Nothing is sent to your phone when it is closed.'),
    ...(list.length ? list.map(card) : [box(empty('Nothing watched yet. Tap Watch on any row on Boards.'))]), creditLine(credit)];
}
// How many ways a boxed bet can come in, from how many runners are picked.
const BOXED = [['Quinella', 2, false], ['Exacta', 2, true], ['Trifecta', 3, true], ['First four', 4, true]];
function combos(n, size, ordered) {
  let ways = 1;
  for (let i = 0; i < size; i++) ways *= n - i;
  if (!ordered) for (let i = 2; i <= size; i++) ways /= i;
  return n >= size ? ways : 0;
}
async function calcScreen() {
  const prices = field('Prices, with a space between: 2.50 3.00 1.80', 'text'), stake = field('Stake (AUD)', 'number'), out = el('p', 'num', '');
  const multi = () => {
    const list = prices.value.split(/[^0-9.]+/).filter(Boolean).map(Number);
    if (list.length < 2 || list.some(p => !(p > 1))) { out.textContent = 'Enter two or more prices above 1.'; return; }
    const all = list.reduce((a, b) => a * b, 1);
    out.textContent = list.length + ' legs pay ' + dollars(all) + (Number(stake.value) > 0 ? ', returns ' + dollars(all * Number(stake.value)) : '');
  };
  prices.oninput = stake.oninput = multi;
  const runners = field('How many runners in the box', 'number'), spend = field('Total spend (AUD)', 'number'), found = el('div', '');
  const exotic = () => {
    const n = Math.floor(Number(runners.value));
    if (!(n >= 2 && n <= 30)) { found.replaceChildren(note('Enter 2 to 30 runners.')); return; }
    found.replaceChildren(...BOXED.filter(([, size]) => n >= size).map(([name, size, ordered]) => {
      const ways = combos(n, size, ordered), money = Number(spend.value);
      return row(name + ' (boxed)', ways + (ways === 1 ? ' combination' : ' combinations') + (money > 0 ? ' \u2022 ' + (money / ways * 100).toFixed(1) + '% of a $1 unit' : ''));
    }));
  };
  runners.oninput = spend.oninput = exotic;
  return [brand(), title('Calculators'), jediMenu('calc'), note('Sums only. No bet is placed.'),
    box(head('Multi'), prices, stake, out), box(head('Exotics'), runners, spend, found)];
}
const toolsBox = () => box(head('Your tools'), el('div', 'tabs', secondary('The Big 5', '#big5'), secondary('Top 20 most likely', '#top20'), secondary('Watch list', '#watch'),
  secondary('Paper bank', '#bank'), secondary('Calculators', '#calc'), secondary('Coaching staff', '#playroom'), secondary('Futures', '#futures')));

// ---------- The record, drawn: money line, calendar, heat grid, countdowns, leg ticks ----------
const SPORT_MARK = {HRN: 'sulky', TENNIS: 'tennis', CRICKET: 'cricket', NBA: 'hoop', WNBL: 'hoop', AFL: 'footy', NRL: 'footy', BOX: 'glove', COMBAT: 'glove'};
const SPORT_WORD = {TB: 'Horse', HRN: 'Harness', GRY: 'Greyhound', COMBAT: 'Fights'};
const sportName_ = code => SPORT_WORD[code] || SPORTS[code] || code || 'Sport';
function sportMark(code) {
  const node = el('span', 'sport-mark', HEADS[code] && !SPORT_MARK[code] ? image(HEADS[code]) : glyph(SPORT_MARK[code] || 'today'));
  node.title = sportName_(code);
  return node;
}
const perthDay = d => d.toLocaleDateString('en-CA', {timeZone: 'Australia/Perth'});
// A time as people say it: Today 6:38 pm, Tomorrow 4:30 pm, Sun 3 Jan 9:00 am. Perth time.
function sayTime(iso) {
  if (!iso) return none;
  const at = new Date(iso), day = perthDay(at), now = new Date();
  const hour = at.toLocaleTimeString('en-AU', {timeZone: 'Australia/Perth', hour: 'numeric', minute: '2-digit'});
  const named = day === perthDay(now) ? 'Today' : day === perthDay(new Date(now.getTime() + 86400000)) ? 'Tomorrow'
    : day === perthDay(new Date(now.getTime() - 86400000)) ? 'Yesterday'
    : at.toLocaleDateString('en-AU', {timeZone: 'Australia/Perth', weekday: 'short', day: 'numeric', month: 'short'});
  return named + ' ' + hour;
}
function untilText(iso) {
  const s = Math.floor((new Date(iso) - Date.now()) / 1000);
  if (s <= 0) return 'Waiting on result';
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60), two = n => String(n).padStart(2, '0');
  return d ? d + 'd ' + h + 'h' : h ? h + 'h ' + two(m) + 'm' : m + ':' + two(s % 60);
}
function countdown(iso) {
  if (!iso) return null;
  const node = el('span', 'count num', untilText(iso));
  node.dataset.until = iso;
  const left = new Date(iso) - Date.now();
  node.classList.toggle('soon', left > 0 && left < 600000);
  return node;
}
setInterval(() => document.querySelectorAll('[data-until]').forEach(n => {
  const text = untilText(n.dataset.until), left = new Date(n.dataset.until) - Date.now();
  if (n.textContent !== text) n.textContent = text;
  n.classList.toggle('soon', left > 0 && left < 600000);
}), 1000);
const STATE_WORD = {WINNER: 'Won', LOSER: 'Lost', 'DEAD HEAT': 'Dead heat', REMOVED: 'Scratched'};
const stateChip = state => el('span', 'state-chip ' + ({WINNER: 'won', 'DEAD HEAT': 'won', LOSER: 'lost', REMOVED: 'void'}[state] || 'wait'), STATE_WORD[state] || 'Waiting');
const eventName = p => [p.event, p.race_no ? 'Race ' + p.race_no : null].filter(Boolean).join(' \u2022 ');

const rec_ = {span: 'all', show: 'all', sport: '', day: ''};
// Every settled pick is one step along the line. Above the dotted line is ahead.
function moneyLine(points) {
  if (points.length < 2) return empty('The line starts with the second finished bet.');
  const W = 340, H = 132, values = points.map(p => p[1]), low = Math.min(0, ...values), high = Math.max(0, ...values), room = (high - low) || 1;
  const x = i => 2 + i / (points.length - 1) * (W - 8), y = v => 10 + (high - v) / room * (H - 20);
  const d = points.map((p, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(p[1]).toFixed(1)).join('');
  const last = points.length - 1, dot = svg('circle', {class: 'mark-dot', r: 4, cx: x(last), cy: y(values[last])});
  const hair = svg('path', {class: 'mark-line', d: ''});
  const art = svg('svg', {class: 'money', viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': 'Paper money after each finished bet, now ' + signed(values[last])},
    svg('path', {class: 'area', d: d + 'V' + y(0) + 'H2Z'}), svg('path', {class: 'zero', d: 'M0 ' + y(0) + 'H' + W}),
    svg('path', {class: 'trend', d}), hair, dot);
  const resting = () => [el('span', '', 'Best ' + signed(Math.max(...values))), el('span', '', 'Lowest ' + signed(Math.min(...values)))];
  const say = el('div', 'money-say muted small num', ...resting());
  const read = e => {
    const at = art.getBoundingClientRect(), i = Math.max(0, Math.min(last, Math.round(((e.clientX - at.left) / at.width * W - 2) / (W - 8) * last)));
    dot.setAttribute('cx', x(i)); dot.setAttribute('cy', y(values[i])); hair.setAttribute('d', 'M' + x(i) + ' 0V' + H);
    say.replaceChildren(el('span', '', sayTime(points[i][0])), el('strong', '', signed(values[i])));
  };
  const rest = () => { dot.setAttribute('cx', x(last)); dot.setAttribute('cy', y(values[last])); hair.setAttribute('d', ''); say.replaceChildren(...resting()); };
  art.addEventListener('pointerdown', read);
  art.addEventListener('pointermove', read);
  ['pointerleave', 'pointercancel', 'pointerup'].forEach(n => art.addEventListener(n, rest));
  return el('div', 'money-box', art, say);
}
// The last finished bets, newest on the right.
const formDots = picks => {
  const done = picks.filter(p => p.state && p.state !== 'REMOVED').slice(0, 12).reverse();
  const node = el('div', 'form-dots', ...done.map(p => el('i', p.state === 'LOSER' ? 'lost' : 'won', p.state === 'LOSER' ? 'L' : 'W')));
  node.setAttribute('role', 'img');
  node.setAttribute('aria-label', 'Last ' + done.length + ' bets: ' + done.map(p => p.state === 'LOSER' ? 'lost' : 'won').join(', '));
  return done.length ? node : null;
};
function moneyCard(d, open) {
  const spans = [['day', 'Today'], ['week', '7 days'], ['all', 'All']];
  const since = {day: perthDay(new Date()), week: perthDay(new Date(Date.now() - 6 * 86400000)), all: ''}[rec_.span];
  const inside = d.line.filter(p => perthDay(new Date(p[0])) >= since), days = d.days.filter(x => x.day >= since);
  const before = d.line.length - inside.length ? d.line[d.line.length - inside.length - 1][1] : 0;
  const points = inside.map(p => [p[0], cents(p[1] - before)]);
  const net = points.length ? points[points.length - 1][1] : 0, sum = k => days.reduce((t, x) => t + x[k], 0), bets = sum('bets'), won = sum('won');
  const waiting = d.picks.filter(p => p.locked && !p.state).length;
  const figure = el('span', 'money-net' + (net < 0 ? ' down' : ''), bets ? signed(net) : '$0.00');
  return el('section', 'card money-card', el('div', 'head', micro('Paper money'), badge('Practice only', null, 'off')),
    el('div', 'money-top', figure, el('span', 'money-way', !bets ? 'No finished bets yet' : net < 0 ? 'Behind' : net > 0 ? 'In front' : 'Level')),
    points.length ? moneyLine([[points[0][0], 0], ...points]) : empty('No finished bets in this window yet.'),
    toggles(rec_.span, spans, v => { rec_.span = v; }),
    el('div', 'trio', cell('Won', won + ' of ' + bets), cell('Strike rate', bets ? (100 * won / bets).toFixed(0) + '%' : dash), cell('Waiting', String(waiting))),
    formDots(d.picks), open ? link('see-link', '#ledger', 'See every bet') : null);
}
// What is about to start and what has just finished, side by side.
function nextCards(d) {
  const ahead_ = d.picks.filter(p => !p.state && new Date(p.start) > Date.now()).sort((a, b) => a.start < b.start ? -1 : 1).slice(0, 6);
  const running = d.picks.filter(p => p.locked && !p.state && new Date(p.start) <= Date.now() && Date.now() - new Date(p.start) < 6 * 3600000).slice(0, 4);
  const done = d.picks.filter(p => p.state).slice(0, 6);
  const card = p => link('run-card ' + (p.state ? {LOSER: 'lost', REMOVED: 'void'}[p.state] || 'won' : 'open'), '#card/' + encodeURIComponent(p.id),
    el('div', 'run-top', sportMark(p.sport), p.state ? stateChip(p.state) : countdown(p.start)),
    el('strong', '', p.runner), el('span', 'muted small', eventName(p)),
    el('div', 'run-foot', p.price ? el('span', 'num', dollars(p.price)) : null, el('span', 'num', p.state ? p.net === null ? dash : signed(p.net) : p.locked ? dollars(p.stake) + ' bet' : sayTime(p.start))));
  const all = [...ahead_, ...running, ...done];
  return all.length ? el('div', 'run-box', el('div', 'sub-head', el('h2', '', ahead_.length ? 'Up next' : 'Latest bets'), link('see-link', '#ledger', 'All bets')),
    el('div', 'hscroll', ...all.map(card))) : null;
}
const testCard = t => el('div', 'test-row', el('div', 'head', el('strong', '', 'Test ' + t.test + ' \u2022 ' + t.name), el('span', 'num' + (t.net_dollars < 0 ? ' down' : ''), signed(t.net_dollars))),
  bar(t.bets, t.of), el('div', 'head muted small num', el('span', '', t.bets + ' of ' + t.of + ' bets'), el('span', '', t.won + ' won, ' + t.lost + ' lost' + (t.waiting ? ', ' + t.waiting + ' waiting' : ''))));
const testsBox = r => r && r.tests.length ? box(head('Tests running'), ...r.tests.map(testCard), note('Each needs ' + r.tests[0].of + ' bets before it means anything.')) : null;
// Shortcuts, as tiles.
const TILES = [['big5', 'star', 'The Big 5', 'Biggest multis'], ['top20', 'ladder', 'Top 20', 'Most likely'], ['multis', 'card', 'Multis', 'Next 24 hours'], ['ledger', 'chart', 'Results', 'Won and lost'],
  ['bank', 'ledger', 'Paper bank', 'Your own bets'], ['watch', 'bell', 'Watch list', 'Price moves'], ['calc', 'settings', 'Calculators', 'Multis, exotics'], ['playroom', 'members', 'AI team', 'Who is right'], ['raceday', 'today', 'Race day', 'All the picks'], ['help', 'issues', 'Help', 'What it all means']];
const tiles = () => el('div', 'tile-grid', ...TILES.map(([to, icon, name, small]) => link('quick', '#' + to, glyph(icon), el('strong', '', name), el('span', 'muted small', small))));

// Seven columns, Monday first. Gold is a day in front, steel a day behind.
function calendarBox(d) {
  if (!d.days.length) return null;
  const held = new Map(d.days.map(x => [x.day, x])), last = new Date(perthDay(new Date()) + 'T00:00:00Z');
  const begun = new Date(d.days[0].day + 'T00:00:00Z'), first = new Date(Math.max(last.getTime() - 27 * 86400000, begun.getTime() - (begun.getUTCDay() + 6) % 7 * 86400000)), span = Math.round((last - first) / 86400000) + 1, skip = (first.getUTCDay() + 6) % 7;
  const top = Math.max(...d.days.map(x => Math.abs(x.net_dollars)), 1), cells = Array.from({length: skip}, () => el('span', 'day gap'));
  for (let i = 0; i < span; i++) {
    const at = new Date(first.getTime() + i * 86400000), key = at.toISOString().slice(0, 10), x = held.get(key);
    const b = el('button', 'day' + (!x ? ' none' : x.net_dollars < 0 ? ' down' : ' up') + (rec_.day === key ? ' on' : ''), el('b', '', String(at.getUTCDate())), x ? el('span', 'num', (x.net_dollars < 0 ? '\u2212' : '+') + Math.abs(x.net_dollars).toFixed(0)) : null);
    if (x) b.style.setProperty('--deep', String(Math.round(25 + 65 * Math.abs(x.net_dollars) / top)) + '%');
    b.disabled = !x;
    b.setAttribute('aria-label', at.toLocaleDateString('en-AU', {timeZone: 'UTC', day: 'numeric', month: 'long'}) + (x ? ': ' + signed(x.net_dollars) + ', ' + x.won + ' of ' + x.bets + ' won' : ': no bets'));
    b.onclick = () => { rec_.day = rec_.day === key ? '' : key; render(true); };
    cells.push(b);
  }
  const picked = held.get(rec_.day);
  return box(head('Day by day'), el('div', 'calendar', ...['M', 'T', 'W', 'T', 'F', 'S', 'S'].map(t => el('span', 'day-name', t)), ...cells),
    note(picked ? sayDay(rec_.day) + ': ' + signed(picked.net_dollars) + ', won ' + picked.won + ' of ' + picked.bets + '. Its bets are listed below.' : 'In whole dollars. Tap a day to see its bets.'));
}
const sayDay = key => new Date(key + 'T00:00:00Z').toLocaleDateString('en-AU', {timeZone: 'UTC', weekday: 'long', day: 'numeric', month: 'long'});
// Sport down, price across: where the money is made and lost.
function heatBox(d) {
  if (!d.grid.length) return null;
  const bands = ['under $2', '$2 to $3', '$3 and up'], sports = [...new Set(d.grid.map(g => g.sport))];
  const total = s => d.grid.filter(g => g.sport === s).reduce((t, g) => t + g.bets, 0), top = Math.max(...d.grid.map(g => Math.abs(g.net_dollars)), 1);
  sports.sort((a, b) => total(b) - total(a));
  return box(head('Where we win and lose'), el('div', 'heat', el('span', ''), ...bands.map(b => el('span', 'micro', b)),
    ...sports.flatMap(s => [el('div', 'heat-name', sportMark(s), el('span', 'small', sportName_(s))), ...bands.map(b => {
      const g = d.grid.find(x => x.sport === s && x.band === b);
      if (!g) return el('span', 'heat-cell none', dash);
      const node = el('span', 'heat-cell ' + (g.net_dollars < 0 ? 'down' : 'up'), el('strong', 'num', (g.net_dollars < 0 ? '\u2212' : '+') + Math.abs(g.net_dollars).toFixed(2)), el('span', 'num', g.won + '/' + g.bets));
      node.style.setProperty('--deep', String(Math.round(15 + 65 * Math.abs(g.net_dollars) / top)) + '%');
      return node;
    })])), note('Dollars after commission, with bets won out of bets made. Gold is in front, grey is behind. Small counts are mostly luck.'));
}
function pickList(d) {
  const is = {all: () => true, won: p => ['WINNER', 'DEAD HEAT'].includes(p.state), lost: p => p.state === 'LOSER', open: p => !p.state}[rec_.show];
  const rows = d.picks.filter(p => p.locked && is(p) && (!rec_.sport || p.sport === rec_.sport) && (!rec_.day || perthDay(new Date(p.start)) === rec_.day));
  const sports = [...new Set(d.picks.filter(p => p.locked).map(p => p.sport))];
  const line = p => link('bet-row', '#card/' + encodeURIComponent(p.id), sportMark(p.sport), el('div', 'grow', el('strong', '', p.runner), el('span', 'muted small', eventName(p) + ' \u2022 ' + sayTime(p.start))),
    el('div', 'bet-end', stateChip(p.state), el('span', 'num', (p.price ? dollars(p.price) : dash) + (p.net ? ' \u2022 ' + signed(p.net) : ''))));
  return box(head('Every bet', badge(rows.length + (rows.length === 1 ? ' bet' : ' bets'))),
    toggles(rec_.show, [['all', 'All'], ['won', 'Won'], ['lost', 'Lost'], ['open', 'Waiting']], v => { rec_.show = v; }),
    el('div', 'hscroll pills', ...[['', 'Every sport'], ...sports.map(s => [s, sportName_(s)])].map(([v, text]) => {
      const b = el('button', 'pill-button' + (rec_.sport === v ? ' on' : ''), text);
      b.setAttribute('aria-pressed', String(rec_.sport === v));
      b.onclick = () => { rec_.sport = v; render(true); };
      return b;
    })),
    rec_.day ? (() => { const b = el('button', 'pill-button on', sayDay(rec_.day) + ' \u00d7'); b.onclick = () => { rec_.day = ''; render(true); }; return b; })() : null,
    rows.length ? longer('bets' + JSON.stringify(rec_), rows.map(line), 20) : empty('Nothing here with those choices.'));
}
// A long list shows its first rows and a button for more. The choice lasts while the app is open.
const shown_ = new Map();
function longer(key, rows, first) {
  const node = el('div', 'longer');
  const draw = () => {
    const n = shown_.get(key) || first, more = el('button', 'secondary-button small-button', 'Show more (' + (rows.length - n) + ' left)');
    more.onclick = () => { shown_.set(key, n + 40); draw(); };
    node.replaceChildren(...rows.slice(0, n), ...(rows.length > n ? [more] : []));
  };
  draw();
  return node;
}
// Any card with a long run of plain rows is folded the same way, on every screen.
function foldLong(screen) {
  view.querySelectorAll('.card').forEach((card, i) => {
    const rows = [...card.children].filter(n => n.matches('.row, .note-row, .unit-row'));
    const key = screen + i;
    if (rows.length <= 10 || shown_.has(key)) return;
    rows.slice(6).forEach(n => { n.hidden = true; });
    const more = el('button', 'secondary-button small-button', 'Show all ' + rows.length);
    more.onclick = () => { shown_.set(key, 1); rows.forEach(n => { n.hidden = false; }); more.remove(); };
    rows[5].after(more);
  });
}
// Today's kept Big 5 with each leg ticked off as its result arrives.
const LEG = {WINNER: ['won', '\u2713'], LOSER: ['lost', '\u00d7'], REMOVED: ['void', '\u2013']};
function trackerBox(big, key) {
  if (!big) return null;
  const rows = big.lists[key] || [];
  const one = (m, i) => el('div', 'chase ' + m.state, el('div', 'head', el('strong', '', (i + 1) + '. ' + dollars(m.price)), badge({alive: 'Still alive', won: 'Won', lost: 'Lost', void: 'Scratched leg'}[m.state], null, m.state === 'lost' || m.state === 'void' ? 'off' : '')),
    el('div', 'chase-legs', ...m.legs.map(l => el('div', 'chase-leg', el('span', 'leg-mark ' + (LEG[l.state] || ['wait'])[0], (LEG[l.state] || ['', ''])[1]),
      el('span', 'grow small', l.runner), l.state ? el('span', 'muted small', STATE_WORD[l.state]) : l.start ? countdown(l.start) : null))));
  return box(head(big.day === perthDay(new Date()) ? 'Today\u2019s five, live' : 'Yesterday\u2019s five'), ...(rows.length ? rows.map(one) : [empty('None was kept for this list.')]),
    note('Kept at noon, so they cannot change. Each leg ticks over when its result arrives.'));
}
// A picture of a multi or of the record, to send to a mate. Drawn on the phone; nothing is uploaded.
async function sharePicture(name, big, small, lines) {
  const c = document.createElement('canvas'), g = c.getContext('2d');
  c.width = 1080; c.height = 1350;
  await document.fonts.ready;
  const back = new Image();
  back.src = '/hero-arena.webp';
  await back.decode().catch(() => {});
  g.fillStyle = '#0E1013'; g.fillRect(0, 0, 1080, 1350);
  if (back.width) { const h = 1080 * back.height / back.width; g.drawImage(back, 0, 0, 1080, h); }
  const fade = g.createLinearGradient(0, 120, 0, 640);
  fade.addColorStop(0, 'rgba(14,16,19,0)'); fade.addColorStop(1, 'rgba(14,16,19,1)');
  g.fillStyle = fade; g.fillRect(0, 120, 1080, 1230);
  g.strokeStyle = '#C9A24A'; g.lineWidth = 4; g.strokeRect(36, 36, 1008, 1278);
  const write = (text, x, y, font, colour, align) => { g.font = font; g.fillStyle = colour; g.textAlign = align || 'left'; g.fillText(text, x, y, 920); };
  write('J.E.D.I. SPORTS INTELLIGENCE', 540, 110, '500 34px Cinzel', '#E6C77F', 'center');
  write(name, 84, 560, '600 72px Cormorant', '#EEF0F2');
  write(big, 84, 720, '600 150px Data', '#FBF0CF');
  write(small, 84, 785, '500 38px Data', '#9AA2AB');
  lines.slice(0, 5).forEach(([a, b], i) => {
    write(a, 84, 875 + i * 78, '600 40px Inter', '#EEF0F2');
    write(b, 996, 875 + i * 78, '600 42px Data', '#E6C77F', 'right');
  });
  write('Paper only. Not a tip. 18+ Gambling Help 1800 858 858', 540, 1278, '500 28px Inter', '#9AA2AB', 'center');
  const shut = el('button', 'secondary-button', 'Close'), pic = image(c.toDataURL('image/png'), name + ' ' + big);
  const send_ = el('button', 'primary-button', 'Share');
  const veil = el('div', 'overlay', el('div', 'overlay-in', pic, note('Hold the picture to save it, or take a screenshot.'), send_, shut));
  c.toBlob(blob => {
    const file = new File([blob], 'jedi.png', {type: 'image/png'});
    if (!navigator.canShare || !navigator.canShare({files: [file]})) { send_.remove(); return; }
    send_.onclick = () => navigator.share({files: [file]}).catch(() => {});
  });
  shut.onclick = () => veil.remove();
  veil.onclick = e => { if (e.target === veil) veil.remove(); };
  document.body.append(veil);
}
function shareButton(make) {
  const b = el('button', 'secondary-button small-button', 'Share picture');
  b.onclick = async () => { b.disabled = true; try { await sharePicture(...make()); } catch (e) { toast('The picture could not be drawn.'); } b.disabled = false; };
  return b;
}
// The first time the app opens: three short pages. It can be read again from Profile.
const TOUR = [['/hero-arena.webp', 'Welcome to J.E.D.I.', 'Every few minutes it reads the prices, searches the multis and checks its own work.'],
  ['/hero-ledger.webp', 'Nothing is hidden', 'Every practice bet is saved before the start and marked after it, win or lose. You can see all of them in Ledger.'],
  ['/hero-card.webp', 'Practice money only', 'This app never places a bet and never holds your money. It is for adults, and no profit has been proven.']];
function tour() {
  let at = 0;
  const inside = el('div', 'overlay-in tour'), veil = el('div', 'overlay', inside);
  const draw = () => {
    const [pic, name, text] = TOUR[at], on = el('button', 'primary-button', at === TOUR.length - 1 ? 'Open the app' : 'Next'), skip = el('button', 'text-button', 'Skip');
    const done = () => { keep('welcomed', '1'); veil.remove(); };
    on.onclick = () => { if (at === TOUR.length - 1) return done(); at++; draw(); };
    skip.onclick = done;
    inside.replaceChildren(image(pic, ''), el('h1', '', name), el('p', '', text), el('div', 'tour-dots', ...TOUR.map((_, i) => el('i', i === at ? 'on' : ''))), on, ...(at < TOUR.length - 1 ? [skip] : []));
  };
  draw();
  veil.setAttribute('role', 'dialog');
  veil.setAttribute('aria-label', 'Welcome');
  document.body.append(veil);
}
const buzz = () => { if (stored('buzz') !== '0' && navigator.vibrate) navigator.vibrate(12); };
// Says so once when a bet you have seen waiting is marked.
function tellResults(d) {
  const held = readStore('seenStates', null), now = {}, fresh = [];
  d.picks.slice(0, 80).forEach(p => { if (p.locked) { now[p.id] = p.state || ''; if (held && held[p.id] === '' && p.state) fresh.push(p); } });
  if (JSON.stringify(held) !== JSON.stringify(now)) writeStore('seenStates', now);
  if (!fresh.length) return;
  const won = fresh.filter(p => p.net > 0);
  toast(fresh.length === 1 ? fresh[0].runner + ' ' + (STATE_WORD[fresh[0].state] || '').toLowerCase() + (fresh[0].net ? ', ' + signed(fresh[0].net) : '')
    : fresh.length + ' results in: ' + won.length + ' won, ' + signed(cents(fresh.reduce((t, p) => t + (p.net || 0), 0))));
  if (won.length) buzz();
}
const skeleton = () => [el('div', 'bone tall'), el('div', 'bone'), el('div', 'bone'), el('div', 'bone short')];
const textSize = () => { view.style.zoom = {big: '112%', huge: '125%'}[stored('textSize')] || ''; };
textSize();

// A part of a screen that stays shut until it is wanted. It remembers being opened.
const folds_ = new Set();
function fold(name, small, ...inside) {
  const node = el('details', 'card fold keep', el('summary', '', el('div', 'grow', el('strong', '', name), small ? el('span', 'muted small', small) : null), el('span', 'chev')), el('div', 'fold-in', ...inside.filter(Boolean)));
  node.open = folds_.has(name);
  node.ontoggle = () => { folds_[node.open ? 'add' : 'delete'](name); };
  return node;
}
// Each AI against simply backing the favourite, on the same races.
function aiBoard(d) {
  const rows = Object.entries(d.scores || {}).filter(([k, s]) => roleOf(k) && s.races >= 20).sort((a, b) => b[1].won - a[1].won);
  if (!rows.length) return null;
  return box(head('Which AI is right?'), ...rows.map(([key, s], i) => {
    const r = roleOf(key), fill = el('i'), mark = el('b');
    fill.style.width = Math.min(100, s.won * 2) + '%';
    mark.style.left = Math.min(100, s.favourite_won * 2) + '%';
    return link('ai-row', '#sheet/' + key, el('span', 'mark', String(i + 1)), el('div', 'grow', el('div', 'head', el('strong', '', r.name), el('span', 'num', s.won + '% right')),
      el('div', 'ai-track', fill, mark), el('span', 'muted small', r.role + ' \u2022 ' + s.races + ' races \u2022 favourite won ' + s.favourite_won + '%')));
  }), note(rows.every(([, s]) => s.won < s.favourite_won) ? 'The gold bar is how often the AI\u2019s top pick won. The white line is the favourite. So far the favourite beats every one of them.'
    : 'The gold bar is how often the AI\u2019s top pick won. The white line is the favourite on the same races.'));
}
const aiLights = d => d.providers.length ? box(head('Who is answering', badge(d.used_today + ' of ' + d.cap + ' calls today')), ...d.providers.map(p => el('div', 'light-row',
  el('span', 'dot' + (p.on ? ' lit' : '')), el('strong', 'grow', p.name.replace(/ \(.*/, '')), el('span', 'muted small', p.on ? 'Working' : (p.why || 'Off').replace(/^./, c => c.toUpperCase()))))) : null;

async function todayScreen_() {
  const [d, big] = await Promise.all([api('/record'), api('/big5').catch(() => null)]);
  tellResults(d);
  const bad = big ? big.checks.filter(c => !c.ok) : [], m = big && big.lists['10'][0];
  const header = el('header', 'today-head slim', image('/t-mark.webp'), el('div', 'grow', el('span', 'full-title', 'J.E.D.I. SPORTS'), liveMark()), round('profile', '#profile', 'Profile'));
  const art_ = el('div', 'panel', image('/t-hero.webp', 'A gold horse and greyhound running'),
    el('div', 'panel-words', micro('The Big 5 \u2022 next 48 hours'), el('strong', '', m ? dollars(m.price) + ' multi' : 'Searching now')));
  art_.append(link('cover', '#big5'));
  return [header, moneyCard(d, true), art_,
    m ? link('card big-card first teaser', '#big5', el('div', 'big-top', el('span', 'big-rank', '1'), el('div', 'grow', micro('Best of the five'), el('span', 'big-pays', dollars(m.price))),
      el('div', 'big-side', starLine(m.stars), el('span', 'num', inWords(m.p)))), ...m.legs.map(l => el('div', 'bet-row flat', sportMark(l.sport), el('strong', 'grow small', l.runner), countdown(l.start_utc), el('span', 'num', dollars(l.price)))),
      el('span', 'see', 'See all five')) : null,
    nextCards(d), testsBox(d.tests), el('div', 'sub-head', el('h2', '', 'Go to')), tiles(),
    big && big.checks.length ? el('details', 'card health' + (bad.length ? ' bad' : ''), el('summary', '', bad.length ? 'System check: ' + bad.length + ' of ' + big.checks.length + ' need a look' : 'System check: all ' + big.checks.length + ' good'), ...watchRows(big.checks)) : null];
}

const ledgerTop = d => [brand(), jediMenu('ledger'), title('Results'), moneyCard(d), calendarBox(d), heatBox(d), pickList(d)];
const screens = {
  big5: bigScreen,
  async today() {
    if (!navigator.onLine) return offlineScreen();
    return todayScreen_();
  },
  async ledger() {
    const d = await api('/record');
    tellResults(d);
    return [...ledgerTop(d), testsBox(d.tests), shareButton(() => ['Paper record', signed(d.total.net_dollars), d.total.won + ' won, ' + d.total.lost + ' lost',
      [['Bets finished', String(d.total.won + d.total.lost)], ['Paper money bet', dollars(d.total.staked_dollars)], ['Worst losing run', String(d.total.worst_run) + ' in a row']]]),
      item('evidence', 'Official record', 'Sign-off, closing prices and the tamper check', null, '#official'), item('issues', 'Reports', 'What the stored records show', null, '#reports')];
  },
  async raceday() {
    const found = await api('/tracks').catch(() => ({unmatched: [], owner: false}));
    const [first, ...rest] = await todayScreen(await api('/cards'), found.owner ? found.unmatched.length : 0);
    const [big, board] = await Promise.all([bigTeaser(), dashboardBox()]);
    return [first, jediMenu('raceday'), big, board, ...rest, toolsBox()];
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
    if (ART[c.sport]) top.classList.add('bleed');
    const locked = Boolean(c.price_taken);
    const figure = el('span', 'price locked-price', locked ? dollars(c.price_taken) : c.price ? dollars(c.price) : dash);
    if (locked) { top.dataset.locked = '1'; figure.dataset.count = c.price_taken; }
    const gateRow = (name, i) => {
      const state = g.state(name);
      const tone = state === 'FAIL' ? 'fail' : state === 'PASS' ? 'pass' : state === 'NOT RUN' ? 'idle' : 'flag';
      return el('div', 'gate-row', el('span', 'mark', String(i + 1)), el('div', 'grow', el('strong', '', GATE_LABELS[name] || name)),
        el('span', 'small state ' + tone, state));
    };
    const more = el('details', 'card disclosure', el('summary', '', 'Falsifier and gate results (' + gateCount(g) + ')'),
      noFalsifier(), note(marketOnly(c) && c.gate_line || flaggedWords(g)), ...d.gates.map(gateRow), marketOnly(c) ? gateRow('separation', d.gates.length) : null, c.lock_hash ? row('Lock hash', c.lock_hash.slice(0, 12)) : null);
    return [brand(badge(locked ? 'Locked card' : 'Not locked', 'lock')), top,
      el('div', 'head', link('', '#today', '\u2039 Back to Today'), micro(c.lock_time_utc ? 'Issued ' + clock(c.lock_time_utc) : 'Not issued')),
      el('div', 'center', micro(locked ? 'Locked price (AUD)' : 'Price now (AUD)'), figure,
        el('div', 'values num', ['Floor ' + (c.floor_price ? dollars(c.floor_price) : dash),
          (marketOnly(c) ? 'Market share ' : 'Confidence ') + (c.confidence ? (c.confidence * 100).toFixed(1) + '%' : dash),
          'Stake ' + stakeText(c)].join(' \u2022 ')), chip('Uncalibrated', 'flag'), marketOnly(c) ? chip('Market-only', 'flag') : null),
      await lockBox(c),
      c.gate_line ? box(head('Gates', badge(marketOnly(c) ? 'Market-only' : 'Model-backed', null, 'off')), note(c.gate_line)) : null,
      box(head(c.selection), note(raceName(c) + ' \u2022 ' + about(c)),
        note(c.closing_price ? 'Closing price ' + dollars(c.closing_price) : asAt(c)), spark(c.points)),
      c.pulled ? box(head('Pulled', badge('Do not take', null, 'loss')), note(c.pulled)) : null,
      ageWarning(c.fetched_at_utc) ? note(asAt(c)) : null,
    historyPickBox(c),
      c.veto_reason ? box(head('Blocked', badge('Vetoed', null, 'loss')), note(c.veto_reason)) : null,
      more,
      box(head('AI agents on this pick'), ...(contributors(c).length
        ? contributors(c).map(a => row(agentName(a.agent), 'v' + a.version + ' \u2022 ' + (a.provider === 'rules' ? 'plain rules' : a.provider)))
        : [note(marketOnly(c) ? 'None. Prices only: there is no form data for it.' : 'None. Made from the racecard rules and the market only.')])),
      await newsBox(c),
      box(item('card', 'Full Analysis', 'Price movement and model', null, '#analytics/' + at),
        item('evidence', 'Gate results', 'Evidence gates', null, '#gates/' + at),
        item('ledger', 'Paper Trial Log', 'Track this card on the ledger', null, '#ledger')),
      box(head('All runners'), ...(data.runners.length ? data.runners.map(r => row(r.name, price(r.points[r.points.length - 1])))
        : [note('Prices start with the next fetch.')])),
      dock(primary('View Operator Rows', '#operators/' + at))];
  },
  async operators(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    const [c, ops] = await Promise.all([getCard(id), api('/operators')]);
    const foot = () => strip(cell('Floor price', price(c.floor_price), null, 'num'),
      cell('Paper stake', stakeText(c), null, 'num'));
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
      note('Weather data from MET Norway (CC BY 4.0).'),
      box(head('Constitution'), d.constitution ? el('pre', '', d.constitution) : note('Not loaded on this server.'),
        row('Playbook hash', d.playbook_hash || 'Not loaded')),
      id && c ? primary('Back to Card Detail', '#card/' + encodeURIComponent(id)) : null];
  },
  async official() {
    const [d, self, cards, who] = await Promise.all([api('/ledger'), api('/self-test'), api('/cards'), api('/me')]);
    const seen_ = (await api('/scores').catch(() => ({locks: {}}))).locks;
    const exchange = r => ({WINNER: 'EXCHANGE: WON', LOSER: 'EXCHANGE: LOST', 'DEAD HEAT': 'EXCHANGE: DEAD HEAT', REMOVED: 'EXCHANGE: VOID'})[seen_[r.ticket_id]] || 'PENDING';
    const COLUMNS = ['Starts', 'Card', 'Locked', 'Closing', 'CLV SAMPLED', 'Result', 'Paper P/L'];
    const line = (cells, kind) => el('tr', '', ...cells.map((x, i) => { const c = el(kind, '', x); c.dataset.label = COLUMNS[i]; return c; }));
    const signed = v => (v > 0 ? '+' : '') + v.toFixed(1) + '%';
    const clvCell = (v, sampled) => el('div', '', el('span', '', v === null ? dash : signed(v)), clvBar(v), sampled ? el('span', 'muted small', 'CLV SAMPLED') : null);
    const paper = r => !r.price_taken || !r.stake || !['CONFIRMED', 'SELF-CONFIRMED'].includes(r.confirm_status) ? dash : r.outcome === 'WIN' ? '+' + stakeText({...r, stake: r.stake * (r.price_taken - 1)})
      : r.outcome === 'LOSS' ? '-' + stakeText(r) : dash;
    const stateWord = r => !r.outcome ? 'PENDING' : r.outcome + ' ' + r.confirm_status;
    const book = d.rows.filter(r => r.market_type === 'FUTURES');
    const daily = d.rows.filter(r => r.market_type !== 'FUTURES');
    const rows = daily.map(r => line([r.event_start_utc ? startAt(r.event_start_utc) : dash, raceName(r),
      r.price_taken ? dollars(r.price_taken) : dash, r.closing_price ? dollars(r.closing_price) : r.price_taken ? 'Pending' : dash,
      clvCell(r.clv, r.clv_sampled), stateWord(r), paper(r)], 'td'));
    const waiting = d.rows.filter(r => r.confirm_status !== 'CONFIRMED' &&
      !(r.event_start_utc && new Date(r.event_start_utc) > new Date()));
    const close = el('button', 'secondary-button', 'Close');
    const sheet = el('div', 'sheet', el('div', 'head', el('h2', '', 'Results'), close),
      ...waiting.map(r => el('section', 'inner-panel', el('strong', '', raceName(r) + ' \u2022 ' + r.selection),
        note(r.outcome ? stateWord(r) : 'No result entered yet'), settleForm(r, who))));
    const behind = el('div', 'backdrop');
    const open = el('button', 'secondary-button', waiting.some(r => r.outcome) ? 'Confirm or record results' : 'Record result');
    const show = on => { sheet.classList.toggle('open', on); behind.classList.toggle('open', on); };
    open.onclick = () => show(true);
    close.onclick = behind.onclick = () => show(false);
    const settled = daily.filter(r => (r.confirm_status === 'CONFIRMED' || r.confirm_status === 'SELF-CONFIRMED') && (r.outcome === 'WIN' || r.outcome === 'LOSS'));
    const rate = settled.length ? (100 * settled.filter(r => r.outcome === 'WIN').length / settled.length).toFixed(1) + '%' : dash;
    const measured = settled.filter(r => r.clv !== null);
    const average = measured.length ? signed(measured.reduce((t, r) => t + r.clv, 0) / measured.length) : dash;
    const upcoming = cards.cards.filter(ahead);
    const g = gateStates(self, upcoming.find(x => x.selection_source === 'FUSION') || upcoming[0] || null);
    const chainWords = {VERIFIED: 'VERIFIED', BROKEN: 'BROKEN', EMPTY: 'NOTHING TO VERIFY'};
    const key = (icon, name, small) => el('div', 'cell', glyph(icon), el('strong', '', name), el('span', 'muted small', small));
    return [brand(), jediMenu('official'),
      el('div', 'hero tall', image('/hero-ledger.webp', 'Two gold boxers'), el('div', 'shade', el('div', 'hero-text', micro('Ledger'),
        el('h1', '', 'RECORD & EVIDENCE GATES'), el('div', 'small', 'Paper only. No real money moves.'), badge('Paper trial \u2022 No wager placed in app')))),
      grid('four', box(cell('Strike rate', rate, settled.length + ' settled')), box(cell('Wilson', wilson(settled), settled.length ? 'Likely range' : 'Not measured')),
        box(cell('Gates', gateCount(g).split(', ')[0], gateCount(g).includes(', ') ? 'AI layer absent' : 'Next card')), box(cell('Avg CLV', average, measured.length + ' measured, ' + measured.filter(r => r.clv_sampled).length + ' CLV SAMPLED'))),
      box(head('Sign-off', badge(d.blockers.length ? 'Blocked' : 'Nothing outstanding', null, d.blockers.length ? 'loss' : '')),
        ...d.blockers.map(note), note('Races and futures. A self-confirm does not move the trial out of PENDING.')),
      box(head('Price model (AUD)'), strip(key('lock', 'Locked price', 'At issue'), key('card', 'Floor price', 'Minimum odds'),
        key('ledger', 'Paper stake', 'Flat, per pick'))),
      box(head('Waiting for a result', badge(daily.filter(r => !r.outcome && r.price_taken).length + ' PENDING')),
        longer('officialWait', daily.filter(r => !r.outcome && r.price_taken).map(r => row(r.selection + ' \u2022 ' + raceName(r) + ' \u2022 ' + dollars(r.price_taken), el('span', 'ink small-ink ' + ({WINNER: 'pass', LOSER: 'fail'}[seen_[r.ticket_id]] || 'wait'), exchange(r)))), 15)),
        note('An exchange result is not official. A lock stays unsettled until the official result is recorded.'),
      box(head('Ledger record', badge(daily.length + (daily.length === 1 ? ' lock' : ' locks'))), rows.length ? null : empty('No locked card yet.'),
        el('div', 'scroll', el('table', 'ledger-table', line(COLUMNS, 'th'), ...rows.slice(0, 25))), rows.length > 25 ? note('The newest 25 are shown. Results lists every bet, and Reports can copy the whole record.') : null,
        rows.length ? null : clvBar(null), note('CLV is locked over closing price, less one. A full bar is 10%.')),
      box(head('Futures book', badge(book.length + ' held')), note('Kept apart from the daily record, with its own CLV.'), secondary('Open futures book', '#futures')),
      box(head('Hash chain', badge(chainWords[d.chain.status], null, d.chain.status === 'BROKEN' ? 'loss' : '')),
        note(d.chain.tickets_checked + (d.chain.tickets_checked === 1 ? ' lock, ' : ' locks, ') + d.chain.results_checked + ' results checked.'),
        d.chain.failures.length ? note(d.chain.failures.join(', ')) : null),
      secondary('Evidence Gates', '#gates'), waiting.length ? dock(open) : null, waiting.length ? behind : null, waiting.length ? sheet : null];
  },
  async premium() {
    const d = await api('/record').catch(() => EMPTY['/record']);
    const start = el('button', 'secondary-button', 'Not on sale yet');
    start.disabled = true;
    const has = (icon, name, small) => el('div', 'bet-row flat', el('span', 'sport-mark', glyph(icon)), el('div', 'grow', el('strong', '', name), el('span', 'muted small', small)), el('span', 'watch-mark', '\u2713'));
    const done = d.total.won + d.total.lost;
    return [brand(badge('Premium', 'lock')), el('div', 'hero tall', image('/hero-card.webp', 'Gold glove with a horse and a greyhound'), el('div', 'shade', el('div', 'hero-text', micro('J.E.D.I. Sports Intelligence'), el('h1', '', 'Every pick. Every result. Nothing hidden.')))),
      box(micro('Full intelligence'), el('div', 'verdict', 'PREMIUM'), el('span', 'price big', 'AUD $49/month'), note('The planned price. Nothing is on sale and nobody is charged.')),
      box(head('What is in it today'), has('star', 'The Big 5', 'Five multis paying $10, $15 or $25 and up, searched again every few minutes'),
        has('ladder', 'Top 20', 'The most likely winners and multis, each with its reasons'), has('chart', 'Full results', 'Every paper bet, the money line, and where it wins and loses'),
        has('today', 'Live countdowns', 'To the jump, then won or lost'), has('members', 'The AI team', 'What each AI got right, against the favourite'),
        has('ledger', 'Paper bank and calculators', 'Practise without spending a cent')),
      done ? box(head('The honest record'), el('div', 'trio', cell('Bets', String(done)), cell('Won', String(d.total.won)), cell('Paper money', signed(d.total.net_dollars))),
        note('Every finished paper bet, losses included. No profit has been proven.')) : null,
      start, secondary('Back to Today', '#today'), note('Bets are not placed in this app. 18+ only.')];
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
    const welcome = el('button', 'secondary-button small-button', 'Show the welcome again');
    welcome.onclick = tour;
    const trial = el('span', '', 'Needs a token');
    const memberRows = el('div', '', note('Not signed in.'));
    const access = box(head('Access'), memberRows,
      stored('member') ? null : el('details', '', el('summary', '', 'Use a test token'), input, save),
      el('div', 'extra', row('Trial state', trial)));
    if (token()) api('/me').then(who => memberRows.replaceChildren(...(who.member_id
      ? [row('Member', who.member_id + (who.owner ? ' \u2022 Owner\u2019s phone' : '')), row('Renews on use, until', when(who.expires_at_utc)), row('Can record results', who.can_settle ? 'Yes' : 'No')]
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
      box(head('Settings'), el('strong', 'small', 'Text size'), toggles(stored('textSize') || 'normal', [['normal', 'Normal'], ['big', 'Bigger'], ['huge', 'Biggest']], v => { keep('textSize', v); textSize(); }),
        navigator.vibrate ? el('strong', 'small', 'Buzz on a win') : null, navigator.vibrate ? toggles(stored('buzz') === '0' ? '0' : '1', [['1', 'On'], ['0', 'Off']], v => { keep('buzz', v); if (v === '1') buzz(); }) : null,
        item('ledger', 'Odds', 'Decimal, in Australian dollars'), item('today', 'Times', 'Perth time'), welcome),
      box(head('AI engine'), item('self-test', 'Agents', 'Who checks each sport, and the coach\u2019s notes', null, '#agents')),
      box(head('Health & support'), item('feedback', 'Contact Support', 'Send feedback', null, '#feedback'),
        item('health', 'Your Wellbeing', 'Limits and help', null, '#support')),
      box(head('Safer gambling'),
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
  async agents(name) {
    return name ? agentSheet(name) : agentList();
  },
  async boards() { return boardsScreen(); },
  async multis() { return multisScreen(); },
  async top20() { return topScreen(); },
  async watch() { return watchScreen(); },
  async bank() { return bankScreen(); },
  async calc() { return calcScreen(); },
  async pick(id) { return pickScreen(id); },
  async jedi() { return jediScreen(); },
  async staff() { return staffScreen(); },
  async teams() { return teamsScreen(); },
  async engine() { return engineScreen(); },
  async sheet(id) { return sheetScreen(id); },
  async playroom() { return playroomScreen(); },
  async reports() { return reportsScreen(); },
  async help() { return helpScreen(); },
  async evolution() { return evolutionScreen(); },
  async plugins() { return pluginsScreen(); },
  async foundations() { return foundationsScreen(); },
  async futures() { return futuresScreen(); },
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
    a.hash === '#' + ({card: 'today', locked: 'today', operators: 'today', analytics: 'today', offline: 'today', feedback: 'support', premium: 'profile', agents: 'profile', raceday: 'today', official: 'ledger', multis: 'boards', big5: 'boards', top20: 'boards', pick: 'boards', futures: 'boards', watch: 'boards', bank: 'boards', calc: 'boards', jedi: 'playroom', staff: 'playroom', teams: 'playroom', evolution: 'playroom', plugins: 'playroom', foundations: 'playroom', sheet: 'playroom', reports: 'playroom', help: 'playroom'}[screen] || screen)
      ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  const arg = decodeURIComponent(rest.join('/'));
  const draw = async memory => {
    fromMemory = memory;
    const made = screens[screen](arg);
    try { return await made; }
    catch (e) {
      if (!navigator.onLine) return offlineScreen();
      signedOut = true;
      let shape = [];
      try { shape = await screens[screen](''); } catch (err) { shape = [crest()]; }
      finally { signedOut = false; }
      const again = el('button', 'primary-button', 'Try again');
      again.onclick = async () => { await join(); render(); };
      const block = el('div', 'auth', box(head(/sign in/i.test(e.message) ? 'Signing you in' : 'Unavailable'),
        el('p', 'muted', e.message), again));
      return [...shape.filter(n => n && !n.classList.contains('dock') && !n.classList.contains('sheet')), block];
    } finally { fromMemory = false; }
  };
  const show = (content, fresh) => {
    if (mine !== latest) return;
    document.body.dataset.screen = screen;
    const parts = content.filter(Boolean);
    const foot = n => n.classList && n.classList.contains('dock');
    const slid = fresh ? [] : [...view.querySelectorAll('.hscroll')].map(n => n.scrollLeft);
    document.getElementById('dock').replaceChildren(...parts.filter(foot));
    view.replaceChildren(...parts.filter(n => !foot(n)), note('18+ only. Paper trial: no bets are placed. Gambling help 1800 858 858.'));
    view.classList.toggle('dimmed', parts.some(n => n.classList && n.classList.contains('auth')));
    foldLong(screen);
    slid.forEach((x, i) => { const n = view.querySelectorAll('.hscroll')[i]; if (n) n.scrollLeft = x; });
    view.querySelectorAll('.rail').forEach(r => { const on = r.querySelector('.primary-button'); if (on) r.scrollLeft = on.offsetLeft - (r.clientWidth - on.offsetWidth) / 2; });
    ticked();
    if (fresh) { view.scrollTop = 0; enter(); }
  };
  if (quiet === true) return show(await draw(false), false);
  // Never leave the previous tab's page under the new tab: blank it unless the answer is instant.
  const waiting = setTimeout(() => show([brand(), ...skeleton()], false), 120);
  const first = await draw(true);
  clearTimeout(waiting);
  // Countdowns change by the second, so they are left out of the comparison.
  const said = parts => parts.filter(Boolean).map(n => { const c = n.cloneNode(true); if (c.querySelectorAll) c.querySelectorAll('[data-until]').forEach(x => x.remove()); return c.textContent; }).join('');
  const words = said(first);
  show(first, true);
  // Then fetch again, and redraw only if something changed and nothing is being typed.
  // Read the words without moving the nodes: they are on the screen now.
  const next = await draw(false);
  const typing = view.querySelector('details[open]:not(.keep), .sheet.open') || (document.activeElement && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName));
  if (mine === latest && !typing && said(next) !== words) show(next, false);
}

// The terminal strip: Perth time, the last fetch, and what the app is. Rewritten each minute, never animated.
function paintTicker() {
  const bar = document.getElementById('ticker');
  if (!bar) return;
  const hm = d => d.toLocaleTimeString('en-AU', {timeZone: 'Australia/Perth', hour: '2-digit', minute: '2-digit', hour12: false});
  const fetched = status && status.last_fetch_utc ? hm(new Date(status.last_fetch_utc)) : '\u2014';
  bar.replaceChildren(el('span', 'tk', el('b', '', 'AWST'), ' ' + hm(new Date())), el('span', 'tk', el('b', '', 'FEED'), ' ' + fetched),
    el('span', 'tk', el('b', '', 'MODE'), ' PAPER'), el('span', 'tk end', '18+'));
}
// The header light, and a quiet redraw when a fetch has written new prices.
const LIVE_SCREENS = ['today', 'raceday', 'official', 'card', 'analytics', 'gates', 'ledger', 'boards', 'multis', 'big5', 'top20', 'watch', 'playroom', 'jedi'];
async function poll() {
  if (document.hidden || !token() || !navigator.onLine) return;
  try {
    const res = await fetch('/status', {headers: {Authorization: 'Bearer ' + token()}});
    if (!res.ok) return;
    const newest = x => [x.last_fetch_utc, x.last_price_utc].join();
    const before = status && newest(status);
    status = await res.json();
    document.querySelectorAll('.live').forEach(paintLive);
    paintTicker();
    const screen = (location.hash.slice(1) || 'today').split('/')[0];
    if (before && before !== newest(status) && LIVE_SCREENS.includes(screen) && !view.querySelector('details[open]:not(.keep), .sheet.open')
      && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || '')) render(true);  // never under an open form
  } catch (e) { /* the light keeps its last reading */ }
}

// Pull down at the top to fetch again: a gold line sweeps across.
let pullFrom = null;
addEventListener('touchstart', e => { pullFrom = view.scrollTop === 0 ? e.touches[0].clientY : null; }, {passive: true});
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
setInterval(paintTicker, 60000);
paintTicker();
setInterval(watchAlerts, 30000);
// Back to the top of a long page.
const upButton = el('button', 'to-top', '\u2191');
upButton.setAttribute('aria-label', 'Back to the top');
upButton.hidden = true;
upButton.onclick = () => view.scrollTo({top: 0, behavior: still() ? 'auto' : 'smooth'});
document.body.append(upButton);
view.addEventListener('scroll', () => { upButton.hidden = view.scrollTop < 1400; }, {passive: true});
join().finally(() => {
  render();
  poll();
  setTimeout(firstMultis, 1500);
  if (!stored('welcomed')) tour();
});
if (token()) setTimeout(() => ['/record', '/big5', '/me', '/version'].forEach(p => api(p).catch(() => {})), 800);
