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

// Sample figures the app does not hold yet come from GET /sample. Always shown tagged.
let SAMPLE = null;
const loadSample = async () => SAMPLE || (SAMPLE = await api('/sample'));
// Copied word for word from the supplied card detail picture.
const FALSIFIER = 'If early pace is 0.8s slower than projected, or track bias shifts against the favoured profile, edge no longer holds.';
const FALSIFIER_NOTE = 'Invalidation trigger monitored live.';

const tag = (word = 'Sample') => el('span', 'tag', word);
const num = v => el('span', 'num', v);
const sample = v => el('span', 'num', v, tag());
const dollars = n => '$' + n.toFixed(2);
// A real figure when the server holds one; otherwise the spec's sample, tagged.
const lockedPrice = c => c.price_taken ? num(dollars(c.price_taken)) : sample(dollars(SAMPLE.locked));
const floorPrice = c => c.floor_price ? el('span', 'num', dollars(c.floor_price), tag('Uncalibrated')) : sample(dollars(SAMPLE.floor));
const modelShare = c => c.confidence ? el('span', 'num', (c.confidence * 100).toFixed(1) + '%', tag('Uncalibrated')) : sample(SAMPLE.model);
const belowFloor = c => (c.gates_flags || '').includes('BELOW_FLOOR') && c.selection_source === 'FUSION';

const SPORTS = {TB: 'Horse', HRN: 'Harness', GRY: 'Greyhound'};
const SPORTS_LINE = 'HORSE \u2022 GREYHOUND \u2022 BOXING \u2022 UFC \u2022 CRICKET';
const getCard = async id => (await api('/cards/' + encodeURIComponent(id))).card;
const raceName = c => c.venue ? c.venue + (c.race_no ? ' \u2013 Race ' + c.race_no : '') : SPORTS[c.sport] || c.sport;
const distance = c => (c.market_name || '').replace(/^R\d+\s+/, '');
const about = c => [distance(c), clock(c.event_start_utc)].filter(Boolean).join(' \u2022 ');
const selection = c => premium() ? c.selection : 'PREMIUM only';
const cardHash = c => (premium() ? '#card/' : '#locked/') + encodeURIComponent(c.ticket_id);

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
// Header wordmark is held as in the pictures until the owner names it.
const brand = right => el('header', 'brand', image('/glove.webp'),
  el('div', '', el('div', 'wordmark', 'JEDI'), micro('Sports Intelligence')), right || null);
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
// Illustrative line only, tagged SAMPLE wherever it is used.
function chart(marker) {
  const line = 'M0 78L30 74L60 70L90 62L120 66L150 56L180 50L210 34L240 40L270 26L300 14';
  const parts = [svg('path', {class: 'grid-line', d: 'M0 20H300M0 45H300M0 70H300M0 95H300M75 0V95M150 0V95M225 0V95'}),
    svg('path', {class: 'area', d: line + 'L300 95L0 95Z'}), svg('path', {class: 'trend', d: line})];
  if (marker !== undefined) {
    const y = 95 - marker * 0.95;
    parts.push(svg('circle', {class: 'marker', cx: 288, cy: y, r: 4}),
      svg('text', {x: 236, y: y - 6}, 'Anomaly ' + marker), svg('text', {x: 2, y: 10}, '100'), svg('text', {x: 2, y: 93}, '0'));
  }
  return svg('svg', {class: 'chart', viewBox: '0 0 300 96', role: 'img', 'aria-label': 'Sample chart, not real data'}, ...parts);
}
const chartPanel = title => box(head(title, tag()), chart());
const falsifier = () => el('section', 'falsifier', el('h3', '', 'FALSIFIER', tag()), el('p', '', FALSIFIER),
  el('p', 'muted small', FALSIFIER_NOTE), el('p', 'muted small', 'Example wording. Nothing is monitored yet.'));

function tile(c) {
  return link('card', cardHash(c), glyph(c.sport === 'GRY' ? 'hound' : 'horse'),
    el('div', '', el('h3', '', raceName(c)), el('div', 'muted small', about(c))),
    el('strong', '', selection(c)),
    grid('', stat('Locked', lockedPrice(c), 'num'), stat('Floor', floorPrice(c), 'num')));
}

async function offlineScreen() {
  let cards = [];
  try { await loadSample(); } catch (e) { /* nothing saved */ }
  try { cards = (await api('/cards')).cards; } catch (e) { /* nothing saved */ }
  const again = el('button', 'primary-button', 'TRY AGAIN');
  again.onclick = () => render();
  return [brand(badge('Offline', 'offline')),
    box(head('YOU\u2019RE OFFLINE'), el('p', 'muted', 'No internet connection detected.'), badge('Offline mode active')),
    divider('Last recorded data'),
    box(head('Last saved', badge('Cached')),
      cards.length && SAMPLE ? grid('', ...cards.slice(0, 2).map(c => el('div', 'stat', el('h3', '', raceName(c)),
        stat('Locked price', lockedPrice(c), 'num'), stat('Floor price', floorPrice(c), 'num'))))
        : note('Nothing is saved on this device yet.')),
    SAMPLE && box(grid('three', stat('Paper bank', sample(SAMPLE.bank), 'num'), stat('Confidence', sample(SAMPLE.model), 'num'),
      stat('Paper stake', sample(SAMPLE.stakeShort), 'num'))),
    box(micro('Premium'), head('Locked while offline'), note('The Full Card opens again with a connection.')),
    box(el('h3', '', 'Record updates when connection returns'), note('Data refreshes by itself. No action needed.')),
    again, secondary('VIEW CACHED DATA', '#ledger')];
}

const screens = {
  async today() {
    if (!navigator.onLine) return offlineScreen();
    await loadSample();
    const data = await api('/cards');
    const top = [brand(link('badge', '#profile', 'Profile')), el('p', 'micro sports', SPORTS_LINE),
      hero('/hero-today.webp', 'A gold horse and greyhound running',
        badge(data.cards.length + (data.cards.length === 1 ? ' race' : ' races'), 'today'), micro('WA racing'))];
    if (!data.cards.length) {
      return [...top, box(head('No card yet'), el('p', 'muted',
        'Next meeting: ' + (data.next_meeting_utc ? when(data.next_meeting_utc) : 'none loaded')))];
    }
    const lead = data.cards.find(c => c.price_taken) ||
      data.cards.find(c => new Date(c.event_start_utc) > new Date()) || data.cards[0];
    return [...top,
      grid('', box(micro('Price model'), stat('Locked price (AUD)', lockedPrice(lead), 'price big'),
          stat('Floor price', floorPrice(lead), 'num'), stat('Odds basis', 'Decimal AUD', 'num')),
        box(micro('Confidence'), stat('Model', modelShare(lead), 'price'),
          stat('Paper stake', sample(SAMPLE.stake), 'num'), badge('No verdict \u2022 Uncalibrated', null, 'off'))),
      divider('Today\u2019s selections'),
      grid('', ...data.cards.map(tile)),
      primary(premium() ? 'View Full Card' : 'View Full Card with PREMIUM, AUD $49/month', cardHash(lead))];
  },
  async locked(id) {
    if (!id) return screens.today();
    if (premium()) return screens.card(id);
    await loadSample();
    const c = await getCard(id);
    return [brand(badge('Locked card', 'lock')), edgeHero(c),
      box(micro('Full intelligence'), head('Locked Card Details'), el('span', 'price big', lockedPrice(c)),
        micro('Locked price \u2014 AUD decimal odds'),
        el('div', 'badges', badge('Premium'), badge('Paper trial'), badge('No wager'))),
      box(grid('three', stat('Locked price', lockedPrice(c), 'num'), stat('Floor price', floorPrice(c), 'num'),
        stat('Confidence', modelShare(c), 'num')), row('Paper stake', sample(SAMPLE.stake))),
      box(row('Selection', 'PREMIUM only'), ...['Form & Fitness', 'Speed & Pace Model', 'Track & Conditions',
        'Market Value Check', 'Opposition & Bias', 'Evidence Strength'].map(n => row(n, 'PREMIUM only'))),
      grid('', box(el('h3', '', 'Evidence chart'), note('PREMIUM only')), box(el('h3', '', 'Falsifier'), note('PREMIUM only'))),
      primary('View Full Card with PREMIUM, AUD $49/month', '#premium'),
      secondary('Back to Today', '#today')];
  },
  async card(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    await loadSample();
    const c = await getCard(id);
    const at = encodeURIComponent(c.ticket_id);
    const check = (strong, small) => item('self-test', strong, small, tag());
    return [brand(badge(c.price_taken ? 'Locked card' : 'Not locked', 'lock')), edgeHero(c),
      el('div', 'head', link('', '#today', '\u2039 Back to Today'), micro(c.lock_time_utc ? 'Issued ' + clock(c.lock_time_utc) : 'Not issued')),
      box(head(c.selection, c.selection_source ? badge(c.selection_source) : null), note(raceName(c) + ' \u2022 ' + about(c)),
        belowFloor(c) ? badge('Below floor \u2022 Uncalibrated', null, 'loss') : badge('No verdict \u2022 Uncalibrated', null, 'off')),
      box(head('Why it locked', tag()), check('Model edge confirmed', 'Example wording. There is no tested model.'),
        check('Price inside floor', SAMPLE.gates[2][1]), check('All gates reviewed', '9/9'),
        c.lock_hash ? row('Lock hash', c.lock_hash.slice(0, 12)) : null),
      box(grid('', stat('Locked price', lockedPrice(c)), stat('Floor price', floorPrice(c)),
        stat('Confidence', modelShare(c)), stat('Paper stake', sample(SAMPLE.stake)))),
      chartPanel('Evidence chart'), falsifier(),
      box(head('Operator prices', tag()), ...SAMPLE.operators.map(([n, p], i) =>
        el('div', 'operator-row' + (i ? '' : ' best'), el('span', '', n), sample(dollars(p))))),
      box(head('Model'), row('Model', modelShare(c)), row('Wilson interval', sample(SAMPLE.wilson)),
        row('Sample size', sample(SAMPLE.n)), row('Paper stake', sample(SAMPLE.stake)),
        row('Price movement', sample(SAMPLE.movement)), row('Anomaly Detection', sample('38/100 Watch')),
        row('Gates', sample('9/9'))),
      box(item('card', 'Full Analysis', 'Price movement and anomaly score', null, '#analytics/' + at),
        item('evidence', 'Nine gates breakdown', 'Evidence gates', null, '#gates/' + at),
        item('ledger', 'Paper Trial Log', 'Results on the ledger', null, '#ledger')),
      primary('View Operator Rows', '#operators/' + at)];
  },
  async operators(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    await loadSample();
    const [c, ops] = await Promise.all([getCard(id), api('/operators').catch(() => null)]);
    const back = '#card/' + encodeURIComponent(id);
    const card = ([name, p], i) => {
      const known = ops && ops.operators.find(o => o.operator_id === name.toLowerCase());
      const out = known && known.deep_link_template ? el('a', i ? 'secondary-button' : 'primary-button', 'Open operator')
        : el('span', 'secondary-button', 'No verified link');
      if (out.tagName === 'A') { out.href = known.deep_link_template; out.target = '_blank'; out.rel = 'noopener noreferrer'; }
      return box(i ? null : badge('Best price'),
        el('div', 'operator-row' + (i ? '' : ' best'), el('span', 'mark', name[0]),
          el('div', 'grow', el('strong', '', name), el('span', 'muted small', 'Licensed AU bookmaker')),
          el('span', 'price', sample(dollars(p)))),
        grid('three', stat('Floor price', sample(dollars(SAMPLE.floor)), 'num'), stat('Paper stake', sample(SAMPLE.stakeShort), 'num'),
          stat('Link out', 'Only', 'num')), out);
    };
    return [brand(), el('h1', '', 'OPERATOR ROWS'), micro('Best price \u2022 Decimal odds (AUD)'),
      box(head(raceName(c)), note(about(c)), row('Best price', sample(dollars(SAMPLE.operators[0][1])))),
      ...SAMPLE.operators.map(card),
      box(head('No wager placed in app'), note('Bets are not placed in this app. The link opens the operator only. Odds may change before you confirm.')),
      secondary('Back to Card Detail', back)];
  },
  async analytics(id) {
    if (!id) return screens.today();
    if (!premium()) return screens.locked(id);
    await loadSample();
    const c = await getCard(id);
    return [brand(), el('h1', '', 'ANALYTICS DETAIL'), note(raceName(c) + ' \u2022 ' + c.selection),
      box(head('Price movement', tag()), chart(SAMPLE.anomaly),
        grid('three', stat('Last price', sample(dollars(SAMPLE.moveTo)), 'num'), stat('Floor price', floorPrice(c), 'num'),
          stat('Movement', sample(SAMPLE.movement), 'num'))),
      grid('', box(micro('Confidence'), stat('Model', modelShare(c))),
        box(micro('Price model'), stat('Locked', lockedPrice(c), 'num'), stat('Floor', floorPrice(c), 'num'), stat('Stake', sample(SAMPLE.stakeShort), 'num'))),
      box(head('Model metrics'), grid('three', stat('Gates passed', sample('9/9'), 'num'), stat('Sample size', sample(SAMPLE.n), 'num'),
        stat('Wilson interval', sample(SAMPLE.wilson), 'num'))),
      box(head('Signal table', tag()), row('Momentum shift', sample('Watch')), row('Price value', sample('Pass')),
        row('Anomaly Detection', sample('38/100 Watch')),
        note('0 to 24 Normal, 25 to 49 Watch, 50 to 74 Elevated, 75 to 100 Extreme.'),
        note('Anomaly Detection measures unusual price, volume, and conditions movement against model expectation. 0 is normal, 100 is extreme. It is not a probability.')),
      primary('Back to Card Detail', '#card/' + encodeURIComponent(id))];
  },
  async gates(id) {
    await loadSample();
    const [d, c] = await Promise.all([api('/self-test'), id ? getCard(id) : null]);
    const engine = c && c.gates_failed ? 'This card\u2019s engine checks are different and uncalibrated. Stopped by: ' + c.gates_failed + '.' : null;
    return [brand(), el('h1', '', 'EVIDENCE GATES'),
      note(c ? raceName(c) + ' \u2022 ' + selection(c) : 'Nine gates. Paper trial.'),
      box(head('9/9', tag()), ...SAMPLE.gates.map(([name, v], i) => el('div', 'gate-row', el('span', 'mark', String(i + 1)),
        el('div', 'grow', el('strong', '', name), v ? el('span', 'muted small', v) : null), sample('Pass')))),
      engine ? note(engine) : null,
      box(head('Anomaly Detection', badge('Watch')), row('Score', sample('38/100')), note('Gate 8 fails at 75 or above.')),
      box(head('Constitution'), d.constitution ? el('pre', '', d.constitution) : note('Not loaded on this server.'),
        row('Playbook hash', d.playbook_hash || 'Not loaded')),
      c ? primary('Back to Card Detail', '#card/' + encodeURIComponent(id)) : null];
  },
  async ledger() {
    await loadSample();
    const d = await api('/ledger');
    const line = (cells, kind) => el('tr', '', ...cells.map(x => el(kind, '', x)));
    const day = iso => iso ? new Date(iso).toLocaleDateString('en-AU', {timeZone: 'Australia/Perth', day: 'numeric', month: 'short'}) : none;
    const real = d.rows.map(r => line([day(r.event_start_utc || r.entered_at_utc), raceName(r),
      r.price_taken ? dollars(r.price_taken) : none, 'Pending', 'Pending', r.outcome + ' ' + r.confirm_status, 'Paper only'], 'td'));
    const examples = SAMPLE.ledger.map(([date, race, locked, closing, clv, result, paper]) => line([date,
      el('span', '', race, tag()), dollars(locked), closing ? dollars(closing) : 'Pending',
      clv === null ? 'Pending' : (clv > 0 ? '+' : '') + clv.toFixed(1) + '%', result, paper], 'td'));
    const chainWords = {VERIFIED: 'VERIFIED', BROKEN: 'BROKEN', EMPTY: 'NOTHING TO VERIFY'};
    return [brand(),
      hero('/hero-ledger.webp', 'Two gold boxers', el('div', '', micro('Ledger'), el('h1', '', 'RECORD & EVIDENCE GATES'),
        el('div', 'small', 'Paper trial. No wager is placed in app.'))),
      grid('', box(stat('Strike rate', sample('44.4%'))), box(stat('Wilson interval', sample(SAMPLE.wilson), 'num')),
        box(stat('Gates passed', sample('9/9'))), box(stat('Unconfirmed', String(d.unconfirmed_count)))),
      box(head('Price model (AUD)'), row('Locked price', 'Decimal odds at issue'), row('Floor price', 'Lowest odds accepted'),
        row('Paper stake', '% of bank, paper only')),
      box(head('Ledger record', real.length ? null : tag()), real.length ? null : note('No real results yet. These rows are examples.'),
        el('div', 'scroll', el('table', 'ledger-table', line(['Date', 'Card', 'Locked', 'Closing', 'CLV', 'Result', 'Paper P/L'], 'th'),
          ...(real.length ? real : examples))),
        row('Average CLV', real.length ? 'Pending' : sample('+4.7%')),
        row('Paper P/L', real.length ? 'Pending' : sample('+AUD 70.00')),
        row('Paper bank', sample(SAMPLE.bank))),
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
      'Figures tagged SAMPLE are examples, not real data.', 'Racing only.',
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

let latest = 0;
async function render() {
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
  view.replaceChildren(...content.filter(Boolean));
}

addEventListener('hashchange', render);
addEventListener('online', render);
addEventListener('offline', render);
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js');
render();
