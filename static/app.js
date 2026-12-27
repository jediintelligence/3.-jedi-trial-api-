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
const token = () => stored('token');
// Screen preview only. Nothing is on sale and nothing can be charged.
const premium = () => stored('premiumPreview') === '1';

async function api(path) {
  const res = await fetch(path, {headers: {Authorization: 'Bearer ' + token()}});
  document.getElementById('stub').hidden = res.headers.get('X-JEDI-Stub') !== '1';
  document.getElementById('uncal').hidden = res.headers.get('X-JEDI-Uncalibrated') !== '1';
  if (res.status === 401) throw new Error('Token missing, wrong or expired. Add one in Profile.');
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
const paperStake = c => num(c.stake ? c.stake.toFixed(2) + ' paper' : dash);
const belowFloor = c => (c.gates_flags || '').includes('BELOW_FLOOR') && c.selection_source === 'FUSION';

const SPORTS = {TB: 'Horse', HRN: 'Harness', GRY: 'Greyhound'};
const SPORTS_LINE = 'HORSE \u2022 GREYHOUND \u2022 BOXING \u2022 UFC \u2022 CRICKET';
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

// Per gate, from what the fetch stored for this race. Null results mean it never ran.
function gateStates(d, c) {
  const failed = c && c.gates_failed !== null && c.gates_failed !== 'no reads' ? c.gates_failed.split(',') : null;
  const flags = (c && c.gates_flags) || '';
  const state = n => !failed ? 'NOT RUN' : !d.stub_mode && n === 'veto' ? 'NO REAL DATA'
    : failed.includes(n) ? 'FAIL' : n === 'quorum' && flags.includes('DEGRADED') ? 'DEGRADED'
    : n === 'floor' && flags.includes('BELOW_FLOOR') ? 'BELOW FLOOR'
    : !d.stub_mode && ['mode', 'slope', 'psi', 'floor'].includes(n) ? 'UNCALIBRATED' : 'PASS';
  // Only a measured pass counts; uncalibrated and unmeasured rows never do.
  const passed = failed ? d.gates.filter(n => state(n) === 'PASS' || state(n) === 'DEGRADED').length : null;
  return {state, passed, total: d.gates.length};
}
const gateCount = g => g.passed === null ? 'Not run' : g.passed + '/' + g.total + ' passed';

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
  const busy = Boolean(status && (status.fetching || status.due));
  node.classList.toggle('on', busy);
  node.lastChild.textContent = !status ? 'No status' : status.fetching ? 'Fetching' : status.due ? 'Cycle due'
    : status.last_fetch_utc ? 'Updated ' + new Date(status.last_fetch_utc).toLocaleTimeString('en-AU',
      {timeZone: 'Australia/Perth', hour: 'numeric', minute: '2-digit'}) : 'No fetch yet';
}
function liveMark() {
  const node = el('span', 'live', el('span', 'dot'), el('span', ''));
  paintLive(node);
  return node;
}
// Header wordmark is held as in the pictures until the owner names it.
const brand = right => el('header', 'brand', image('/glove.webp'),
  el('div', '', el('div', 'wordmark', 'JEDI'), micro('Sports Intelligence')), liveMark(), right || null);
const hero = (src, alt, ...caption) => el('div', 'hero', image(src, alt), caption.length ? el('div', 'shade', ...caption) : null);
const edgeHero = c => hero('/hero-card.webp', 'Gold glove with a horse and a greyhound',
  el('div', '', micro('Today\u2019s'), el('h1', '', 'EDGE CARD'), el('div', 'small', raceName(c))),
  el('div', 'inner-panel', micro('Card no.'), el('span', 'small num', c.market_id)));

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
const noFalsifier = () => el('section', 'falsifier', el('h3', '', 'FALSIFIER'), el('p', '', 'None recorded for this race.'));

function tile(c) {
  return link('card enter', cardHash(c), el('div', 'head', el('h3', '', raceName(c)), glyph(c.sport === 'GRY' ? 'hound' : 'horse')),
    el('div', 'muted small', about(c)), el('strong', '', selection(c)),
    grid('', stat('Price', price(c.price), 'price'), stat('Locked', lockedPrice(c), 'num')),
    spark(c.points), el('div', 'muted small', asAt(c)));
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

const screens = {
  async today() {
    if (!navigator.onLine) return offlineScreen();
    const data = await api('/cards');
    const cards = data.cards.filter(ahead);
    const top = [brand(), el('p', 'micro sports', SPORTS_LINE),
      hero('/hero-today.webp', 'A gold horse and greyhound running',
        badge(cards.length + (cards.length === 1 ? ' race' : ' races') + ' to run', 'today'), micro('WA racing'))];
    if (!cards.length) {
      return [...top, box(head('No race to run'), el('p', 'muted',
        'Next meeting: ' + (data.next_meeting_utc ? when(data.next_meeting_utc) : 'none loaded')))];
    }
    return [...top, divider('Today\u2019s selections'), ...cards.map(tile),
      primary(premium() ? 'View Full Card' : 'View Full Card with PREMIUM, AUD $49/month', cardHash(cards[0]))];
  },
  async locked(id) {
    if (!id) return screens.today();
    if (premium()) return screens.card(id);
    const c = await getCard(id);
    return [brand(badge('Locked', 'lock')), edgeHero(c),
      box(micro('Full intelligence'), head('Locked Card Details'), note(raceName(c) + ' \u2022 ' + about(c)),
        grid('', stat('Price', price(c.price)), stat('Locked price', lockedPrice(c))), note(asAt(c)),
        el('div', 'badges', badge('Premium'), badge('Paper trial'), badge('No wager'))),
      box(row('Selection', 'PREMIUM only'), row('Floor price', 'PREMIUM only'), row('Runner price lines', 'PREMIUM only'),
        row('Model', 'PREMIUM only'), row('Falsifier', 'PREMIUM only')),
      primary('View Full Card with PREMIUM, AUD $49/month', '#premium'),
      secondary('Back to Today', '#today')];
  },
  async card(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    const data = await getData(id), c = data.card;
    const at = encodeURIComponent(c.ticket_id);
    const top = edgeHero(c);
    if (c.price_taken) top.dataset.locked = '1';
    return [brand(badge(c.price_taken ? 'Locked' : 'Not locked', 'lock')), top,
      el('div', 'head', link('', '#today', '\u2039 Back to Today'), micro(c.lock_time_utc ? 'Issued ' + clock(c.lock_time_utc) : 'Not issued')),
      box(head(c.selection, c.selection_source ? badge(c.selection_source) : null), note(raceName(c) + ' \u2022 ' + about(c)),
        belowFloor(c) ? badge('Below floor \u2022 Uncalibrated', null, 'loss') : badge('No verdict \u2022 Uncalibrated', null, 'off'),
        c.lock_hash ? row('Lock hash', c.lock_hash.slice(0, 12)) : null),
      box(grid('', stat('Price', price(c.price)), stat('Locked price', lockedPrice(c)),
        stat('Floor price', floorPrice(c)), stat('Model', modelShare(c))), row('Paper stake', paperStake(c)), note(asAt(c))),
      box(head('Runner prices'), ...(data.runners.length ? data.runners.map(r =>
        el('div', r.name === c.selection ? 'inner-panel' : '', el('div', 'head', el('strong', '', r.name),
          price(r.points[r.points.length - 1])), spark(r.points)))
        : [spark([]), note('Lines start with the next fetch.')])),
      noFalsifier(),
      box(item('card', 'Full Analysis', 'Price movement', null, '#analytics/' + at),
        item('evidence', 'Gate results', 'Evidence gates', null, '#gates/' + at),
        item('ledger', 'Paper Trial Log', 'Results on the ledger', null, '#ledger')),
      primary('View Operator Rows', '#operators/' + at)];
  },
  async operators(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    const [c, ops] = await Promise.all([getCard(id), api('/operators')]);
    const one = o => {
      const out = o.link ? el('a', 'secondary-button', 'Open operator') : el('span', 'secondary-button', 'No verified link');
      if (o.link) { out.href = o.link; out.target = '_blank'; out.rel = 'noopener noreferrer'; }
      return box(el('div', 'operator-row', el('span', 'mark', o.name[0]),
        el('div', 'grow', el('strong', '', o.name), el('span', 'muted small', o.note)),
        el('span', 'price', price(o.held))), out);
    };
    // The three named operators. No price is held for any of them; the price row is Betfair's.
    const named = [['tabtouch', 'TABtouch'], ['sportsbet', 'Sportsbet'], ['ladbrokes', 'Ladbrokes']].map(([key, name]) => {
      const found = ops.operators.find(o => o.operator_id.startsWith(key)) || {};
      return one({name, link: found.deep_link_template, held: null, note: 'No price held'});
    });
    return [brand(), el('h1', '', 'OPERATOR ROWS'), micro('Decimal odds (AUD)'),
      box(head(raceName(c)), note(about(c) + ' \u2022 ' + c.selection)),
      box(el('div', 'operator-row best', el('span', 'mark', 'B'),
        el('div', 'grow', el('strong', '', 'Betfair exchange'), el('span', 'muted small', asAt(c))),
        el('span', 'price', price(c.price)))),
      ...named,
      box(head('No wager placed in app'), note('Bets are not placed in this app. The link opens the operator only. Odds may change before you confirm.')),
      secondary('Back to Card Detail', '#card/' + encodeURIComponent(id))];
  },
  async analytics(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    const [c, d] = await Promise.all([getCard(id), api('/self-test')]);
    const points = c.points, gates = gateStates(d, c);
    const move = points.length > 1 ? dollars(points[0]) + ' to ' + dollars(points[points.length - 1]) : dash;
    return [brand(), el('h1', '', 'ANALYTICS DETAIL'), note(raceName(c) + ' \u2022 ' + c.selection),
      box(head('Price movement'), spark(points), grid('three', stat('Last price', price(c.price), 'num'),
        stat('Floor price', floorPrice(c), 'num'), stat('Movement', move, 'num'))),
      box(head('Model metrics'), grid('three', stat('Gates passed', gateCount(gates), 'num'),
        stat('Sample size', 'Not measured', 'num'), stat('Wilson interval', 'Not measured', 'num')),
        row('Model', modelShare(c)), row('Anomaly Detection', 'Not measured')),
      primary('Back to Card Detail', '#card/' + encodeURIComponent(id))];
  },
  async gates(id) {
    const [d, data] = await Promise.all([api('/self-test'), api('/cards')]);
    const upcoming = data.cards.filter(ahead);
    const c = id ? await getCard(id) : upcoming[0] || data.cards[data.cards.length - 1] || null;
    const g = gateStates(d, c);
    const gateRow = (name, i) => {
      const state = g.state(name);
      const kind = state === 'FAIL' || state === 'BELOW FLOOR' ? ' bad' : state === 'PASS' ? '' : ' none';
      return el('div', 'gate-row', el('span', 'gate-fill' + kind), el('span', 'mark', String(i + 1)),
        el('div', 'grow', el('strong', '', GATE_LABELS[name] || name)), el('span', 'small', state));
    };
    return [brand(), el('h1', '', 'EVIDENCE GATES'),
      note(c ? raceName(c) + ' \u2022 checked on ' + (premium() ? c.gates_pick || c.selection : 'PREMIUM only') : 'No race to show.'),
      upcoming.length > 1 ? el('div', 'chips', ...upcoming.map(x => link('badge' + (c && x.ticket_id === c.ticket_id ? '' : ' off'),
        '#gates/' + encodeURIComponent(x.ticket_id), raceName(x)))) : null,
      box(head('Nine hard gates', badge(gateCount(g))), ...d.gates.map(gateRow)),
      box(head('Separation and floor'), ...d.extra_checks.map((n, i) => gateRow(n, d.gates.length + i))),
      note('Uncalibrated: rules not yet tested against results. Coverage is from racecard fields only.'),
      note('Weather data by Open-Meteo.com (CC BY 4.0).'),
      box(head('Constitution'), d.constitution ? el('pre', '', d.constitution) : note('Not loaded on this server.'),
        row('Playbook hash', d.playbook_hash || 'Not loaded')),
      id && c ? primary('Back to Card Detail', '#card/' + encodeURIComponent(id)) : null];
  },
  async ledger() {
    const d = await api('/ledger');
    const line = (cells, kind) => el('tr', '', ...cells.map(x => el(kind, '', x)));
    const day = iso => iso ? new Date(iso).toLocaleDateString('en-AU', {timeZone: 'Australia/Perth', day: 'numeric', month: 'short'}) : none;
    const clvCell = v => el('div', '', el('span', '', v === null ? dash : (v > 0 ? '+' : '') + v.toFixed(1) + '%'), clvBar(v));
    const rows = d.rows.map(r => line([day(r.event_start_utc || r.entered_at_utc), raceName(r),
      r.price_taken ? dollars(r.price_taken) : dash, dash, clvCell(r.clv), r.outcome + ' ' + r.confirm_status], 'td'));
    const settled = d.rows.filter(r => r.confirm_status === 'CONFIRMED' && (r.outcome === 'WIN' || r.outcome === 'LOSS'));
    const rate = settled.length ? (100 * settled.filter(r => r.outcome === 'WIN').length / settled.length).toFixed(1) + '%' : dash;
    const chainWords = {VERIFIED: 'VERIFIED', BROKEN: 'BROKEN', EMPTY: 'NOTHING TO VERIFY'};
    return [brand(),
      hero('/hero-ledger.webp', 'Two gold boxers', el('div', '', micro('Ledger'), el('h1', '', 'RECORD & EVIDENCE GATES'),
        el('div', 'small', 'Paper trial. No wager is placed in app.'))),
      grid('three', box(stat('Strike rate', rate)), box(stat('Settled', String(settled.length))),
        box(stat('Pending', String(d.unconfirmed_count)))),
      box(head('Ledger record'), rows.length ? null : note('No results recorded yet.'),
        el('div', 'scroll', el('table', 'ledger-table', line(['Date', 'Card', 'Locked', 'Closing', 'CLV', 'Result'], 'th'), ...rows)),
        rows.length ? null : clvBar(null), note('CLV needs a closing price. None is stored yet. A full bar is 10%.')),
      box(head('Hash chain', badge(chainWords[d.chain.status], null, d.chain.status === 'BROKEN' ? 'loss' : '')),
        note(d.chain.tickets_checked + ' locks, ' + d.chain.results_checked + ' results checked.'),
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
    return [brand(), el('h1', 'center', 'SAFER GAMBLING'), el('p', 'muted small center', 'Health first. Support beside the record.'),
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
      'Nothing can be recorded from this app.', 'Closing price and CLV are not stored yet.',
      'Operator links are not an account or bet test.'];
    return [brand(), el('h1', '', 'Feedback'), note('Tell us what\u2019s working and what isn\u2019t.'), micro('What broke?'),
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
    const out = [brand(), el('h1', 'center', 'SETTINGS & HEALTH SUPPORT'),
      el('p', 'muted small center', 'Manage your experience. We\u2019re here to help.'),
      box(head('Access'), input, save, row('Trial state', trial)),
      box(head('Members', badge(premium() ? 'Premium active' : 'Premium inactive', null, premium() ? '' : 'off')),
        row('Subscription', 'AUD $49/month'), premium() ? note('Preview only. No subscription exists and nothing is charged.') : null,
        preview, secondary('View PREMIUM', '#premium')),
      box(head('Settings'), item('issues', 'Notifications', 'Selections and results', planned()),
        item('ledger', 'Odds Format', 'Decimal (AUD)'), item('feedback', 'Language', 'English (AU)'),
        item('settings', 'Appearance', 'Dark only'), item('lock', 'Data & Privacy', 'Your information, your control', planned())),
      box(head('Health & support'), item('feedback', 'Contact Support', 'Send feedback', null, '#feedback'),
        item('health', 'Your Wellbeing', 'Limits and help', null, '#support')),
      box(head('Safer gambling'), item('today', 'Reality Check', 'Reminders as you play', planned()),
        item('safer', 'Self-Exclusion', 'And other controls', null, '#support'))];
    try {
      const [version, ledger] = await Promise.all([api('/version'), api('/ledger')]);
      trial.textContent = ledger.trial_state;
      out.push(note('Version ' + version.commit + ' \u00b7 ' + version.mode));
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

function countUp(node) {
  const target = Number(node.dataset.count), start = performance.now();
  const step = now => {
    const t = Math.min(1, Math.max(0, (now - start) / 300));
    node.textContent = dollars(t < 1 ? target * (1 - (1 - t) ** 3) : target);
    if (t < 1) requestAnimationFrame(step);
  };
  node.textContent = dollars(0);
  requestAnimationFrame(step);
}

function enter() {
  if (still()) return;
  view.querySelectorAll('.enter').forEach((n, i) =>
    move(n, [{opacity: 0, transform: 'translateY(8px)'}, {opacity: 1, transform: 'none'}], 200, i * 40));
  view.querySelectorAll('.gate-fill').forEach((n, i) =>
    move(n, [{transform: 'scaleX(0)'}, {transform: 'scaleX(1)'}], 240, i * 40));
  if (view.querySelector('[data-locked]')) {
    const glove = view.querySelector('.brand img');
    if (glove) move(glove, [{transform: 'scale(0.9)'}, {transform: 'scale(1)'}], 180);
    view.querySelectorAll('[data-count]').forEach(countUp);
  }
}

let latest = 0;
async function render(quiet) {
  const [name, ...rest] = (location.hash.slice(1) || 'today').split('/');
  const wanted = Object.hasOwn(ALIASES, name) ? ALIASES[name] : name;
  const screen = Object.hasOwn(screens, wanted) ? wanted : 'today';
  const mine = ++latest;
  document.querySelectorAll('nav a').forEach(a =>
    a.hash === '#' + ({card: 'today', locked: 'today', operators: 'today', analytics: 'today', offline: 'today', feedback: 'support', premium: 'profile'}[screen] || screen)
      ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  let content;
  try { content = await screens[screen](decodeURIComponent(rest.join('/'))); }
  catch (e) {
    content = navigator.onLine ? [brand(), box(head('Unavailable'), el('p', 'muted', e.message)), primary('Profile', '#profile')]
      : await offlineScreen();
  }
  if (mine !== latest) return;
  const swap = () => {
    view.replaceChildren(...content.filter(Boolean));
    if (quiet !== true) { scrollTo(0, 0); enter(); }
  };
  if (quiet !== true && !still() && document.startViewTransition) {
    const fade = document.startViewTransition(swap);
    fade.ready.catch(() => {});  // a quicker second tap skips the fade; the screen still swaps
  }
  else swap();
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
    if (before && before !== status.last_fetch_utc && ['today', 'card', 'analytics', 'gates', 'ledger'].includes(screen)) render(true);
  } catch (e) { /* the light keeps its last reading */ }
}

addEventListener('hashchange', () => render());
addEventListener('online', () => render());
addEventListener('offline', () => render());
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');
setInterval(poll, 15000);
render();
poll();
