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
  LOSS: 'fail', UNVERIFIED: 'warn', UNCONFIRMED: 'warn', UNSETTLED: 'warn', 'NOT RUN': 'warn', PASS: 'pass', FAIL: 'fail', 'NO REAL DATA': 'warn', UNCALIBRATED: 'warn', DEGRADED: 'warn', 'BELOW FLOOR': 'warn', 'NOT RECORDED': 'warn'};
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
  document.getElementById('stub').hidden = res.headers.get('X-JEDI-Stub') !== '1';
  document.getElementById('uncal').hidden = res.headers.get('X-JEDI-Uncalibrated') !== '1';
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

function openOperator(o) {
  if (!o.deep_link_template) return el('span', 'btn', 'No link');
  const a = external(o.deep_link_template, 'Open ' + o.operator_id);
  a.className = 'btn';
  a.append(' Open operator');
  return a;
}
const SPORTS = {TB: 'Horse', HRN: 'Harness', GRY: 'Greyhound'};
const GATE_LABELS = {mode: 'Mode', quorum: 'Quorum', slope: 'Slope', psi: 'PSI', band: 'Band', fresh: 'Fresh',
  veto: 'Veto', skeptic: 'Skeptic', coverage: 'Coverage',
  separation: 'Separation', floor: 'Floor price'};
const getCard = async id => (await api('/cards/' + encodeURIComponent(id))).card;
const raceName = c => c.venue ? c.venue + (c.race_no ? ' \u2013 Race ' + c.race_no : '') : SPORTS[c.sport] || c.sport;
const distance = c => (c.market_name || '').replace(/^R\d+\s+/, '');
const sportGlyph = c => c.sport === 'GRY' ? 'hound' : 'horse';
const perth = iso => iso ? clock(iso) : none;

function svg(tag, attrs, ...children) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
  node.append(...children);
  return node;
}
const ring = () => svg('svg', {class: 'ring', viewBox: '0 0 96 96', role: 'img', 'aria-label': 'Confidence not recorded'},
  svg('circle', {cx: 48, cy: 48, r: 40}), svg('text', {x: 48, y: 52}, 'Not recorded'));
const chart = label => svg('svg', {class: 'chart', viewBox: '0 0 300 96', role: 'img', 'aria-label': label},
  svg('path', {d: 'M0 16H300M0 48H300M0 80H300M60 0V96M120 0V96M180 0V96M240 0V96'}),
  svg('text', {x: 150, y: 52}, 'Not recorded yet'));
const image = (src, alt) => { const i = el('img'); i.src = src; i.alt = alt || ''; return i; };
const link = (cls, hash, ...children) => { const a = el('a', cls, ...children); a.href = hash; return a; };
const button = (text, hash, cls) => link('btn ' + (cls || ''), hash, text);
const backTo = (text, hash) => link('back', hash, '\u2039 ' + text);
const caps = text => el('span', 'caps', text);
const chip = (text, icon) => el('span', 'chip', icon ? glyph(icon) : null, text);
const value = (v, cls) => el('span', 'value ' + (v === none || v === 'Not locked' || v === 'Not set' || v === 'Not run' ? 'none' : cls || ''), v);
const stat = (label, v, cls) => el('div', 'stat', caps(label), value(v, cls));
const grid = (cls, ...items) => el('div', 'grid ' + cls, ...items);
const box = (...children) => el('section', 'card', ...children);
const head = (icon, text, extra) => el('div', 'head', el('span', 'icon', glyph(icon)), el('h2', '', text), extra || null);
const divider = text => el('div', 'rule', chip(text));
const panel = (icon, heading, ...body) => box(head(icon, heading), ...body);
function item(icon, strong, small, hash, end) {
  const inner = [el('span', 'icon', glyph(icon)), el('div', '', el('strong', '', strong), small ? el('span', 'muted', small) : null),
    end || (hash ? el('span', 'muted', '\u203a') : null)];
  return hash ? link('item', hash, ...inner) : el('div', 'item', ...inner);
}

// Header text is held unchanged until the owner names it.
const masthead = (heading, sub, accent) => el('header', 'masthead', image('/glove.webp'),
  el('div', 'wordmark', 'JEDI SPORTS INTELLIGENCE'),
  el('div', 'rule', caps('Horse \u2022 Greyhound \u2022 Intelligence')),
  heading ? el('h1', accent === false ? '' : 'accent', heading) : null, sub ? el('div', 'muted small', sub) : null);
const brand = right => el('header', 'brand', image('/glove.webp'),
  el('div', '', el('div', 'wordmark', 'JEDI'), caps('Sports Intelligence')), right || null);

function leadCard(c) {
  return link('card', '#card/' + encodeURIComponent(c.ticket_id),
    el('div', 'head', el('span', 'icon', glyph(sportGlyph(c))),
      el('div', '', el('h2', '', raceName(c)), el('div', 'muted small', [distance(c), perth(c.event_start_utc)].filter(Boolean).join(' \u2022 ')))),
    el('div', 'center', el('strong', '', c.selection), ' ', c.selection_source ? el('span', 'pill', c.selection_source) : null),
    grid('', el('div', 'stat', caps('Locked price (AUD)'), value(price(c.price_taken), 'big gold')),
      el('div', 'stat', caps('Confidence'), ring())),
    grid('three', stat('Floor price', none), stat('Odds basis', 'Decimal'), stat('Paper stake', 'Not set')));
}
function raceTile(c) {
  return link('card tile', '#card/' + encodeURIComponent(c.ticket_id), glyph(sportGlyph(c)),
    el('h3', '', raceName(c)), el('div', 'muted small', distance(c)), el('div', 'muted small', perth(c.event_start_utc)),
    el('strong', '', c.selection), grid('', stat('Locked', price(c.price_taken)), stat('Floor', none)));
}

// The owner's picture is the screen; only the changing figures are written on top.
function place(node, [x0, y0, x1, y1], w, h) {
  Object.assign(node.style, {left: 100 * x0 / w + '%', top: 100 * y0 / h + '%',
    width: 100 * (x1 - x0) / w + '%', height: 100 * (y1 - y0) / h + '%'});
}
function piece(name, w, h, alt, ...parts) {
  const node = el('div', 'piece ' + name, image('/' + name + '.webp', alt), ...parts.map(p => p.node ? p.node : p));
  parts.forEach(p => {
    if (!p.node) return;
    place(p.node, p.box, w, h);
    if (p.size) p.node.style.fontSize = 100 * p.size / w + 'cqw';
  });
  return node;
}
const text = (box, value, size, align) => ({box, size, node: el('span', 'ink-gold ' + (align || ''), value)});
function spot(box, hash, label) {
  const node = link('spot', hash);
  node.setAttribute('aria-label', label);
  return {box, node};
}

const screens = {
  async today() {
    const data = await api('/cards');
    const n = data.cards.length;
    const top = piece('t-top', 1106, 935, 'JEDI Sports Intelligence. Horse, greyhound, intelligence.',
      spot([48, 30, 148, 112], '#ledger', 'Ledger'), spot([980, 30, 1085, 112], '#profile', 'Profile'),
      text([86, 861, 224, 895], 'WA RACING', 23, 'left'),
      text([410, 861, 525, 895], n + (n === 1 ? ' RACE' : ' RACES'), 23));
    if (!n) {
      return [top, el('section', 'card', el('h2', '', 'No card yet'),
        el('p', 'muted', 'Next meeting: ' + (data.next_meeting_utc ? when(data.next_meeting_utc) : 'none loaded')))];
    }
    const lead = data.cards.find(c => c.price_taken) ||
      data.cards.find(c => new Date(c.event_start_utc) > new Date()) || data.cards[0];
    const money = v => v ? '$' + v.toFixed(2) : 'NOT LOCKED';
    const model = piece('t-model', 1106, 395, 'Price model and confidence',
      text([60, 165, 488, 235], money(lead.price_taken), lead.price_taken ? 66 : 40),
      text([75, 303, 260, 343], '\u2014', 32),
      el('div', 'ring-art'),
      text([730, 140, 1040, 195], 'NOT RECORDED', 30),
      el('div', 'bar-art'),
      text([646, 308, 860, 352], 'NOT SET', 32, 'left'));
    const tile = c => {
      const t = piece('t-tile', 496, 308, raceName(c) + ', ' + c.selection,
        text([20, 98, 476, 136], raceName(c).toUpperCase(), 27),
        text([20, 188, 244, 238], money(c.price_taken), c.price_taken ? 34 : 26),
        text([244, 188, 476, 238], '\u2014', 32),
        text([28, 254, 468, 292], c.selection + ' \u2022 ' + new Date(c.event_start_utc)
          .toLocaleTimeString('en-AU', {timeZone: 'Australia/Perth', hour: 'numeric', minute: '2-digit'}), 22));
      return link('tile-link', '#card/' + encodeURIComponent(c.ticket_id), t);
    };
    return [top, model, piece('t-head', 1106, 95, 'Today\u2019s selections'),
      el('div', 'tiles-art', ...data.cards.map(tile))];
  },
  async card(id) {
    if (!id) return screens.today();
    const c = await getCard(id);
    const at = encodeURIComponent(c.ticket_id);
    const check = (icon, strong, small) => item(icon, strong, small, null, el('span', 'pill warn', 'NOT RUN'));
    return [brand(chip(c.price_taken ? 'Locked card' : 'Not locked', 'lock')),
      el('div', 'frame', image('/hero-card.webp', 'Gold glove with a horse and a greyhound'),
        el('div', 'caption', el('div', '', caps('Edge card'), el('h2', '', raceName(c)),
          el('div', 'muted small', [distance(c), when(c.event_start_utc)].filter(Boolean).join(' \u2022 '))),
          el('div', 'center', caps('Card no.'), el('div', 'small', c.market_id)))),
      backTo('Back to Today', '#today'),
      el('h2', 'center', c.selection),
      c.selection_source ? el('p', 'center', el('span', 'pill', c.selection_source)) : null,
      (c.gates_flags || '').includes('BELOW_FLOOR') && c.selection_source === 'FUSION'
        ? el('p', 'center', el('span', 'pill warn', 'BELOW FLOOR \u2022 UNCALIBRATED')) : null,
      panel('evidence', c.price_taken ? 'Why it locked' : 'Lock checks',
        check('today', 'Model edge confirmed', 'There is no model yet.'),
        check('lock', 'Price inside floor', 'No floor price is recorded.'),
        check('self-test', 'All gates reviewed', 'Nine gates.'),
        c.lock_time_utc ? row('Locked', when(c.lock_time_utc)) : null,
        c.lock_hash ? row('Lock hash', c.lock_hash.slice(0, 12)) : null),
      el('div', 'grid four strip', stat('Locked price', price(c.price_taken)), stat('Floor price', none),
        stat('Confidence', none), stat('Paper stake', 'Not set')),
      grid('', box(el('h3', '', 'Evidence chart'), chart('Evidence chart not recorded')),
        el('section', 'card falsifier', el('h3', '', 'Falsifier'),
          el('p', 'muted small', 'Not recorded. There is no model yet, so nothing states what would break this pick.'))),
      box(item('card', 'Full analysis', 'Price movement and anomaly score', '#analytics/' + at),
        item('evidence', 'Evidence gates', 'Nine checks', '#gates/' + at),
        item('ledger', 'Paper trial log', 'Results on the ledger', '#ledger')),
      button('View operator rows', '#operators/' + at, 'cta')];
  },
  async operators(id) {
    if (!id) return screens.today();
    const [c, ops] = await Promise.all([getCard(id), api('/operators').catch(() => null)]);
    const routable = ops ? ops.operators.filter(o => o.routable) : [];
    const back = '#card/' + encodeURIComponent(id);
    return [masthead('Operator rows', 'Best price \u2022 Decimal odds (AUD)'), backTo('Card detail', back),
      box(item(sportGlyph(c), raceName(c), [distance(c), perth(c.event_start_utc)].filter(Boolean).join(' \u2022 '), null,
        el('div', 'stat', caps('Best price'), value(none)))),
      ...(routable.length ? routable.map((o, i) => box(
        el('div', 'head', el('span', 'icon', el('span', 'value', String.fromCharCode(65 + i))),
          el('h3', '', o.operator_id), pill(o.health)),
        grid('three', stat('Price', none), stat('Floor price', none), stat('Paper stake', 'Not set')),
        openOperator(o))) : [box(el('p', 'muted', ops ? 'No verified operator.' : 'Operators need a connection.'))]),
      panel('safer', 'No wager placed in app', el('p', 'muted small', 'Links open the operator only. Odds may change before you confirm.')),
      button('Back to Card Detail', back)];
  },
  async analytics(id) {
    if (!id) return screens.today();
    const c = await getCard(id);
    const back = '#card/' + encodeURIComponent(id);
    return [masthead(), backTo('Card detail', back), el('h1', '', 'Analytics detail'),
      el('p', 'muted small', raceName(c) + ' \u2022 ' + c.selection),
      panel('evidence', 'Price movement', chart('Price movement not recorded'),
        grid('three', stat('Last price', none), stat('Floor price', none), stat('Movement', none))),
      grid('', box(el('h3', 'center', 'Confidence'), ring()),
        box(el('h3', '', 'Price model'), row('Locked', price(c.price_taken)), row('Floor', none), row('Stake', 'Not set'))),
      panel('card', 'Model metrics', grid('three', stat('Gates passed', 'Not run'), stat('Sample size', none), stat('Wilson interval', none))),
      panel('self-test', 'Signal table', row('Momentum shift', none), row('Price value', none), row('Anomaly Detection', none),
        el('p', 'muted small', '0 to 24 Normal, 25 to 49 Watch, 50 to 74 Elevated, 75 to 100 Extreme.'),
        el('p', 'muted small', 'Anomaly Detection measures unusual price, volume, and conditions movement against model expectation. 0 is normal, 100 is extreme. It is not a probability.')),
      button('Back to Card Detail', back)];
  },
  async ledger() {
    const d = await api('/ledger');
    const line = (cells, tag) => el('tr', '', ...cells.map(x => el(tag, '', x)));
    const day = iso => iso ? new Date(iso).toLocaleDateString('en-AU', {timeZone: 'Australia/Perth', day: 'numeric', month: 'short'}) : none;
    const table = el('table', '', line(['Date', 'Race', 'Locked', 'Closing', 'CLV', 'Result', 'P/L'], 'th'),
      ...d.rows.map(r => line([day(r.event_start_utc || r.entered_at_utc),
        el('div', '', el('strong', '', raceName(r)), el('div', 'muted', [distance(r), perth(r.event_start_utc), r.selection].filter(Boolean).join(' \u2022 '))),
        price(r.price_taken), '\u2013', '\u2013', r.outcome + ' ' + r.confirm_status, '\u2013'], 'td')));
    const explain = (icon, t, s) => el('div', 'stat', el('span', 'icon', glyph(icon)), el('h3', '', t), el('div', 'muted small', s));
    return [brand(), el('div', 'frame', image('/hero-ledger.webp', 'Two gold boxers'),
      el('div', 'caption', el('div', '', caps('Ledger'), el('h1', 'accent', 'Record & Evidence Gates'),
        el('div', 'muted small', 'Paper trial. No wager is placed in app.')))),
      grid('', box(stat('Strike rate', none)), box(stat('Wilson interval', none)),
        box(stat('Gates passed', 'Not run')), box(stat('Unconfirmed', String(d.unconfirmed_count)))),
      panel('card', 'Price model (AUD)', grid('three', explain('lock', 'Locked price', 'Odds at issue'),
        explain('card', 'Floor price', 'Lowest odds accepted'), explain('today', 'Paper stake', '% of bank, paper only'))),
      panel('ledger', 'Ledger record', table, d.rows.length ? null : el('p', 'muted center', 'No settled rows.'),
        row('Average CLV', none), row('Paper P/L', none), row('Results checked', String(d.chain.results_checked))),
      chainBlock(d.chain)];
  },
  async gates(id) {
    const [d, c] = await Promise.all([api('/self-test'), id ? getCard(id) : null]);
    // Results exist only for a card. Outside stub mode, slope, PSI and veto have nothing behind them yet.
    const failed = c && c.gates_failed !== null && c.gates_failed !== 'no reads' ? c.gates_failed.split(',') : null;
    const state = n => !failed ? 'NOT RUN' : !d.stub_mode && n === 'veto' ? 'NO REAL DATA'
      : failed.includes(n) ? 'FAIL' : n === 'quorum' && (c.gates_flags || '').includes('DEGRADED') ? 'DEGRADED'
      : n === 'floor' && (c.gates_flags || '').includes('BELOW_FLOOR') ? 'BELOW FLOOR'
      : !d.stub_mode && ['mode', 'slope', 'psi', 'floor'].includes(n) ? 'UNCALIBRATED' : 'PASS';
    const all = [...d.gates, ...d.extra_checks];
    const passed = failed ? all.filter(n => ['PASS', 'UNCALIBRATED', 'DEGRADED', 'BELOW FLOOR'].includes(state(n))).length : null;
    const rows = (names, from) => box(...names.map((n, i) => el('div', 'item', el('span', 'icon', el('span', 'value', String(from + i))),
      el('div', '', el('strong', '', GATE_LABELS[n] || n)), pill(state(n)))));
    return [masthead('Evidence Gates', c ? raceName(c) + ' \u2022 ' + (passed === null ? c.selection : 'checked on ' + (c.gates_pick || c.selection) + ' \u2022 ' + passed + ' of ' + all.length + ' passed (' + (d.stub_mode ? 'STUB' : 'UNCALIBRATED') + ')') : 'Nine hard gates, plus separation and floor price'),
      divider('Nine hard gates'), rows(d.gates, 1),
      divider('Separation and floor'), rows(d.extra_checks, d.gates.length + 1),
      el('p', 'muted small', 'Coverage is measured from racecard fields only. Track condition and late mail are absent.'),
      el('p', 'muted small', 'Weather data by Open-Meteo.com (CC BY 4.0).'),
      c ? button('Back to Card Detail', '#card/' + encodeURIComponent(id)) : null,
      chainBlock(d.chain),
      panel('evidence', 'Constitution', d.constitution ? el('pre', '', d.constitution) : el('p', 'muted', 'Not loaded on this server.'),
        row('Playbook hash', d.playbook_hash || 'Not loaded'))].filter(Boolean);
  },
  async premium() {
    const start = el('button', '', 'Start PREMIUM');
    start.disabled = true;
    return [brand(chip('Premium', 'lock')),
      el('div', 'frame', image('/hero-card.webp', 'Gold glove with a horse and a greyhound')),
      el('section', 'card center', caps('Full intelligence'), el('h1', '', 'PREMIUM'),
        el('span', 'value big gold', 'AUD $49/month'), el('p', '', 'Not on sale yet. Nothing can be charged.')),
      panel('card', 'The Full Card', el('p', 'muted', 'While PREMIUM is active, the Full Card is to be open on every card, with no extra charge per card.'),
        ...['Operator prices', 'Model and Wilson interval', 'Sample size and paper stake', 'Price movement', 'Anomaly Detection score',
          'Nine gates breakdown', 'Falsifier block'].map(t => row(t, el('span', 'pill', 'PLANNED')))),
      start, button('Not now', '#today'),
      el('p', 'muted small', 'No charge per card. Bets are not placed in this app. Paper stake only. Limits and help are in SUPPORT.')];
  },
  async support() {
    const call = el('section', 'card', item('health', 'Gambling Help 1800 858 858', 'Free, confidential. 24/7.'),
      link('btn', 'tel:1800858858', 'Call now'));
    const out = (icon, strong, small, href, label) => item(icon, strong, small, null, external(href, label));
    const mail = (icon, strong, small) => item(icon, strong, small,
      'mailto:Ironroseentertainment@outlook.com?subject=' + encodeURIComponent('Feedback: ' + strong));
    return [masthead('Safer gambling', 'Health first. Support beside the record.'),
      box(item('card', 'Paper trial only', 'No wager placed in app.')),
      panel('safer', 'Take control', out('safer', 'BetStop self-exclusion', 'National self-exclusion register', 'https://www.betstop.gov.au/', 'Open BetStop')),
      panel('health', 'Health & support', out('health', 'Gambling Help Online', 'Chat and advice', 'https://www.gamblinghelponline.org.au/', 'Open Gambling Help Online')),
      call,
      panel('feedback', 'Feedback: what broke?', mail('issues', 'App issue', 'Crashes, loading, layout'),
        mail('card', 'Odds and prices', 'Delayed or wrong prices'), mail('ledger', 'Records and sync', 'Selections or last sync'),
        mail('profile', 'Account', 'Token or profile'), mail('feedback', 'Something else', 'Opens your email')),
      panel('issues', 'Known issues', ...[
        'Prices come from a delayed Betfair feed. They are not live.',
        'Uncalibrated: no probability here has been tested against results.',
        'No model is wired yet: fetched tickets pick the favourite and are marked FAVOURITE.',
        'Racing only.',
        'Nothing can be recorded from this app.',
        'Closing price and CLV are not stored yet.',
        'Data resets on every deploy or sleep (free plan).',
        'Operator "OK" means its pages loaded once (26 Dec 2026). It is not an account or bet test, and the app does not recheck it.',
        'App icons are placeholders: the icon zip is owed from Meta.'
      ].map(t => el('p', 'muted small', t)))];
  },
  async profile() {
    const input = el('input');
    input.type = 'password';
    input.autocomplete = 'off';
    input.placeholder = token() ? 'Token saved on this device' : 'Paste token';
    input.setAttribute('aria-label', 'Access token');
    const save = el('button', '', 'Save token');
    save.onclick = async () => {
      // Only the part before the colon is the bearer token.
      try { localStorage.setItem('token', input.value.trim().split(':')[0]); } catch (e) { return; }
      if (window.caches) await caches.delete(DATA_CACHE);
      render();
    };
    const trial = el('span', '', 'Needs a token');
    const out = [masthead('Settings & health support', 'Manage your experience.'),
      panel('settings', 'Access', input, save, row('Trial state', trial)),
      panel('members', 'Members', el('p', '', el('span', 'pill', 'PREMIUM INACTIVE')), row('Subscription', 'AUD $49/month'),
        el('p', 'muted small', 'Not on sale yet. Private build, racing only.'), button('View PREMIUM', '#premium')),
      box(item('health', 'Safer gambling', 'Limits and help', '#support'))];
    try {
      const [ops, version, ledger] = await Promise.all([api('/operators'), api('/version'), api('/ledger')]);
      trial.textContent = ledger.trial_state;
      out.push(el('h2', '', 'Operators'), ...ops.operators.map(operatorRow),
        el('p', 'muted small', 'Version ' + version.commit + ' \u00b7 ' + version.mode));
    } catch (e) { out.push(el('p', 'muted', e.message)); }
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
  catch (e) { content = [masthead('Unavailable'), el('p', 'muted center', e.message), button('Profile', '#profile')]; }
  if (mine !== latest) return;
  document.body.classList.toggle('art', screen === 'today');
  view.replaceChildren(...content.filter(Boolean));
}

const online = () => { document.getElementById('banner').hidden = navigator.onLine; };
addEventListener('hashchange', render);
addEventListener('online', () => { online(); render(); });
addEventListener('offline', online);
document.getElementById('retry').onclick = () => { online(); render(); };
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');
online();
render();
