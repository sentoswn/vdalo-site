// tools/cloud/update-vacancies.mjs — щоденне оновлення vacancies.json у хмарі (GitHub Actions), без комп'ютера.
// Відкриває EWL WeLink і Planfix Gremi у headless-браузері, входить логінами з секретів репозиторію
// (EWL_LOGIN / EWL_PASSWORD, PLANFIX_LOGIN / PLANFIX_PASSWORD), запускає ті самі скрипти, що й задача на комп'ютері
// (tools/ewl-welink.js, tools/planfix.js), зливає результат зі старим vacancies.json за правилами тієї задачі.
// Репозиторій публічний, тож у лог НЕ пишемо ні логінів, ні адрес сторінок з параметрами, ні сум за кандидата.
// Якщо джерело не вдалося (немає секретів, платформа просить код/капчу, мало вакансій) — його вакансії лишаються зі старого файлу,
// а текст проблеми пишеться в out/notify.txt (workflow надсилає його власникам у Telegram).
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright';

const ROOT = process.cwd();
const OUT = path.join(ROOT, 'out');
fs.mkdirSync(OUT, { recursive: true });
const problems = [];
// попередній запуск: щоб не слати однакові повідомлення щогодини і не ломитись у Planfix після невдалих входів
let prevRun = {}; try { prevRun = JSON.parse(fs.readFileSync(path.join(path.dirname(new URL(import.meta.url).pathname), 'last-run.json'), 'utf8')); } catch {}
const scheduled = process.env.GITHUB_EVENT_NAME === 'schedule';
let pfLoginFails = prevRun.pfLoginFails || 0;
const log = (...a) => console.log('[vacancies]', ...a);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const host = u => { try { return new URL(u).host; } catch { return '?'; } };

const EWL_URL = 'https://platform-prod.ewl.com.pl/recruitment/job-advertisements';
const PF_URL = 'https://gremi.planfix.com/?action=tasks&filter=5812558';

const old = JSON.parse(fs.readFileSync(path.join(ROOT, 'vacancies.json'), 'utf8'));
const cfix = JSON.parse(fs.readFileSync(path.join(ROOT, 'city-fix.json'), 'utf8'));
const oldEwl = old.items.filter(v => v.src !== 'planfix');
const oldPf = old.items.filter(v => v.src === 'planfix');

// ---------- вхід ----------
const USER_SEL = ['input#signInName', 'input#email', 'input[type=email]', 'input[name=loginfmt]', 'input[name=login]',
  'input[name=username]', 'input[autocomplete=username]', 'input[type=text]'].map(s => s + ':visible').join(', ');
const PASS_SEL = 'input[type=password]:visible';
const CODE_RE = /verification code|код підтвердження|код подтверждения|kod weryfikacyjny|captcha|recaptcha|двофактор|двухфактор|one-time|одноразов/i;

async function submit(page, field) {
  const btn = page.locator('button#next:visible, button[type=submit]:visible, input[type=submit]:visible').first();
  if (await btn.count()) await btn.click().catch(() => field.press('Enter'));
  else await field.press('Enter');
}

async function login(page, user, pass, isDone, label) {
  for (let step = 0; step < 4; step++) {
    if (await isDone()) return true;
    const pw = page.locator(PASS_SEL).first();
    const us = page.locator(USER_SEL).first();
    const hasPw = await pw.count(), hasUs = await us.count();
    if (!hasPw && !hasUs) { await sleep(3000); continue; }
    if (hasUs && !(await us.inputValue().catch(() => ''))) await us.fill(user.trim());
    if (hasPw) { await pw.fill(pass); await submit(page, pw); }
    else await submit(page, us);
    await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {});
    await sleep(4000);
    const body = await page.locator('body').innerText().catch(() => '');
    if (CODE_RE.test(body) && !(await isDone())) throw new Error(`${label} просить код підтвердження або капчу — вхід із хмари неможливий`);
    if (/невірн|неверн|incorrect|invalid|nieprawidłow|wrong password/i.test(body) && await page.locator(PASS_SEL).count())
      throw new Error(`${label}: платформа не прийняла логін або пароль`);
  }
  return isDone();
}

// що видно на сторінці входу (без значень полів і без пошти) — щоб розібратися, чому вхід не пройшов
const diag = {};
async function pageDiag(page, ctx) {
  const u = new URL(page.url());
  const info = await page.evaluate(() => ({
    title: document.title,
    inputs: [...document.querySelectorAll('input')].filter(e => e.offsetParent).map(e => [e.type, e.name, e.id, e.placeholder].join('|')).slice(0, 12),
    buttons: [...document.querySelectorAll('button, input[type=submit], a[role=button]')].filter(e => e.offsetParent).map(e => (e.innerText || e.value || '').trim().slice(0, 40)).filter(Boolean).slice(0, 12),
    frames: [...document.querySelectorAll('iframe')].map(f => { try { return new URL(f.src).host; } catch { return ''; } }),
    text: document.body.innerText.replace(/\s+/g, ' ').slice(0, 400),
  })).catch(() => ({}));
  if (info.text) info.text = info.text.replace(/[\w.+-]+@[\w-]+\.[\w.]+/g, '[email]');
  const cookies = (await ctx.cookies()).map(c => c.domain + ':' + c.name);
  return { host: u.host, path: u.pathname, query: [...u.searchParams.keys()], cookies, ...info };
}

// ---------- EWL WeLink ----------
async function fetchEwl(browser) {
  if (!process.env.EWL_LOGIN || !process.env.EWL_PASSWORD) throw new Error('EWL: секрети EWL_LOGIN / EWL_PASSWORD не задано');
  const ctx = await browser.newContext({ locale: 'uk-UA', viewport: { width: 1400, height: 900 } });
  const page = await ctx.newPage();
  try {
    await page.goto(EWL_URL, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {});
    const onPlatform = async () => host(page.url()) === 'platform-prod.ewl.com.pl' && !/signin|login/i.test(new URL(page.url()).pathname);
    if (!(await onPlatform()) || await page.locator(PASS_SEL).count()) {
      log('EWL: вхід на', host(page.url()));
      const ok = await login(page, process.env.EWL_LOGIN, process.env.EWL_PASSWORD, onPlatform, 'EWL');
      if (!ok) throw new Error('EWL: не вдалося увійти (сторінка входу не пропустила далі)');
      if (!/job-advertisements/.test(page.url())) await page.goto(EWL_URL, { waitUntil: 'domcontentloaded', timeout: 60000 });
    }
    await page.waitForSelector('tbody tr', { timeout: 60000 });
    const src = fs.readFileSync(path.join(ROOT, 'tools/ewl-welink.js'), 'utf8');
    const ready = await page.evaluate(s => (0, eval)(s), src);
    if (ready !== 'ewl ready') throw new Error('EWL: скрипт не запустився');
    let r = {}, lastGot = -1, still = 0;
    for (let i = 0; i < 120; i++) {
      r = await page.evaluate(() => window.__ewlStep(20000));
      if (r.state === 'login') throw new Error('EWL: сесія закінчилась під час збору');
      if (r.state === 'done') break;
      if ((r.got ?? -1) === lastGot) { if (++still >= 4) { // застрягло — як у задачі: перезавантажити й продовжити
        log('EWL: перезавантаження сторінки'); await page.goto(EWL_URL, { waitUntil: 'domcontentloaded' }); await page.waitForSelector('tbody tr', { timeout: 60000 });
        await page.evaluate(s => (0, eval)(s), src); still = 0; } } else still = 0;
      lastGot = r.got ?? lastGot;
      if (i % 5 === 0) log('EWL:', r.state, r.got ?? '', '/', r.total ?? '');
    }
    if (r.state !== 'done') throw new Error('EWL: збір не завершився');
    const b = await page.evaluate(() => window.__ewlBuild());
    const items = await page.evaluate(() => window.__ew);
    log(`EWL: зібрано ${b.n} з ${b.total}`);
    if (b.total && b.n < b.total * 0.9) throw new Error(`EWL: зібрано лише ${b.n} оголошень з ${b.total}`);
    return items;
  } finally { await ctx.close(); }
}

// ---------- Planfix Gremi ----------
// форма Planfix перевіряє логін за натисканнями клавіш, тому вводимо посимвольно; лише одна спроба за запуск
async function planfixLogin(page, isDone) {
  const us = page.locator('#tbUserName:visible, input[name=tbUserName]:visible').first();
  const pw = page.locator('#tbUserPassword:visible, input[type=password]:visible').first();
  await us.waitFor({ timeout: 30000 });
  await us.click(); await us.fill('');
  await us.pressSequentially(process.env.PLANFIX_LOGIN.trim(), { delay: 40 });
  await us.press('Tab'); await sleep(1500);
  await pw.click(); await pw.fill('');
  await pw.pressSequentially(process.env.PLANFIX_PASSWORD, { delay: 40 });
  await sleep(500);
  const btn = page.getByText(/^(Увійти|Войти|Sign in|Log in)$/).first();
  if (await btn.count()) await btn.click(); else await pw.press('Enter');
  await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {});
  for (let i = 0; i < 10 && !(await isDone()); i++) await sleep(2000);
  return isDone();
}
// лише ознаки логіна, без самого значення (лог публічний)
const secretShape = v => { const t = (v || '').trim(); return { at: t.includes('@'), cyr: /[а-яіїєґё]/i.test(t), space: /\s/.test(t), quote: /["'«»]/.test(t), edgeSpace: (v || '') !== t }; };

async function fetchPlanfix(browser) {
  if (!process.env.PLANFIX_LOGIN || !process.env.PLANFIX_PASSWORD) throw new Error('Planfix: секрети PLANFIX_LOGIN / PLANFIX_PASSWORD не задано');
  const ctx = await browser.newContext({ locale: 'uk-UA', viewport: { width: 1400, height: 900 } });
  const page = await ctx.newPage();
  try {
    await page.goto(PF_URL, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {});
    const hasRt = async () => (await ctx.cookies('https://gremi.planfix.com')).some(c => c.name === 'rtoken' && c.value) && !(await page.locator(PASS_SEL).count());
    if (!(await hasRt())) {
      log('Planfix: вхід');
      const ok = await planfixLogin(page, hasRt).catch(async e => { diag.planfix = await pageDiag(page, ctx); throw e; });
      if (!ok) { diag.planfix = await pageDiag(page, ctx); diag.planfix.secret = secretShape(process.env.PLANFIX_LOGIN); throw new Error('Planfix: не вдалося увійти (сторінка входу не пропустила далі)'); }
    }
    if (!/filter=5812558/.test(page.url())) await page.goto(PF_URL, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {});
    const src = fs.readFileSync(path.join(ROOT, 'tools/planfix.js'), 'utf8');
    let items = null;
    for (let attempt = 0; attempt < 2 && !items; attempt++) {
      if (attempt) { log('Planfix: повторний запуск'); await page.reload({ waitUntil: 'domcontentloaded' }); await sleep(5000); }
      await page.evaluate(s => (0, eval)(s), src);
      let st = 'running';
      for (let i = 0; i < 120 && st === 'running'; i++) {
        await sleep(10000);
        st = await page.evaluate(() => window.__pf.status);
        if (i % 3 === 0) log('Planfix:', st, await page.evaluate(() => window.__pf.n));
      }
      if (st !== 'done') { if (attempt) throw new Error('Planfix: ' + st); continue; }
      const got = await page.evaluate(() => window.__pf.items);
      if (oldPf.length && got.length < oldPf.length * 0.6) { log(`Planfix: лише ${got.length} (було ${oldPf.length})`); if (attempt) throw new Error(`Planfix: список завантажився не весь (${got.length} замість ~${oldPf.length})`); continue; }
      items = got;
    }
    log(`Planfix: зібрано ${items.length}`);
    return items;
  } finally { await ctx.close(); }
}

// ---------- злиття (правила задачі «Вдало: оновлення вакансій», кроки 4a–4d) ----------
const firstWord = s => (s || '').split(/[ (]/)[0].toLowerCase();
const rename = c => (cfix.rename || {})[c] || c;
const clean = s => (s || '').replace(/[^.;]*(множ\.|множник|бонус[^.;]*рекрут)[^.;]*[.;]?/gi, '').replace(/\bEWL\b\s*/g, '')
  .replace(/\b(ul\.|вул\.)\s*[^,.;]+[,.;]?/gi, '').replace(/\s{2,}/g, ' ').trim();
function cityFrom(v) {
  const s = (v._loc || v._addr || '').split(/[|,;\n]/)[0].replace(/\(.*?\)/g, '').replace(/\d{2}-\d{3}/g, '').replace(/\s+/g, ' ').trim();
  return s && s.length < 40 && !/\d/.test(s) && !/[а-яіїєґ]/i.test(s) ? s : '';
}
function newTitle(t) {
  t = (t || '').replace(/\d+[.,]\d{2}\s*(злотих|зл|PLN)/gi, '').replace(/\s*\([^)]*\)\s*/g, ' ').replace(/\s{2,}/g, ' ').trim();
  if (t && t === t.toUpperCase()) t = t.charAt(0) + t.slice(1).toLowerCase();
  return t;
}
const fold = s => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
function newCompany(v) {
  let c = (v._co || '').replace(/\s*(Sp\.?\s*z\s*o\.?\s*o\.?|S\.A\.|sp\.\s*k\.|GmbH|s\.r\.o\.)\s*$/i, '').trim();
  if (!c || c.length > 40 || /ewl/i.test(c) || /[а-яіїєґ]/i.test(c) || /^[a-ząćęłńóśźż]/.test(c) || fold(c) === fold(v.title)) return '';
  const w = c.split(/\s+/); if (w.length > 1 && fold(w[w.length - 1]) === fold(firstWord(v.city))) w.pop();
  c = w.join(' ');
  if (c === c.toUpperCase()) c = c.split(' ').map(x => x.length > 3 ? x.charAt(0) + x.slice(1).toLowerCase() : x).join(' ');
  return c;
}

function mergeEwl(fresh) {
  const ewlIds = { ...(old.ewlIds || {}) };
  const byId = {}; oldEwl.forEach(v => { byId[String(v.id)] = v; });
  const added = [], manualCity = [];
  const out = fresh.map(n => {
    const id = ewlIds[n.corr] || String(10000 + n.jp);
    ewlIds[n.corr] = id;
    const o = byId[id];
    const r = { ...n, id, src: 'trello' };
    delete r.hot; delete r.hr;
    if (o) {
      if (o.title) r.title = o.title;
      ['company', 'about'].forEach(k => { if (o[k]) r[k] = o[k]; else delete r[k]; });
      if (o.city && (!(r.city || '').trim() || firstWord(o.city) === firstWord(r.city))) r.city = o.city;
      ['own', 'lang'].forEach(k => { if (!r[k] && o[k]) r[k] = o[k]; });
    } else {
      r.title = newTitle(r.title);
      const c = newCompany(r); if (c) r.company = c;
      added.push(id);
    }
    ['housing', 'food', 'desc', 'schedule', 'night', 'transport', 'req', 'perks'].forEach(k => { if (r[k]) { r[k] = clean(r[k]); if (!r[k]) delete r[k]; } });
    if (!(r.city || '').trim()) {
      const c = (o && o.city) || (cfix.fill || {})[id] || cityFrom(r);
      if (c) { r.city = c; manualCity.push(`${id} ${c}`); }
    }
    if (r.city) r.city = rename(r.city.replace(/(?:-\S+)?\s+\d+$/, '').trim());
    return r;
  });
  // гарячі: топ-20 за оплатою (_e), потім за місцями; без лікарів
  out.filter(v => (v._seats || 0) > 0 && !/Лікар/i.test(v.title || ''))
    .sort((a, b) => (b._e || 0) - (a._e || 0) || (b._seats || 0) - (a._seats || 0))
    .slice(0, 20).forEach((v, i) => { v.hot = true; v.hr = i + 1; });
  // оплата за кандидата для CRM — лише з платформи EWL (_e, _pd), до видалення службових полів; Trello не використовуємо
  const payRows = [];
  out.forEach(v => {
    const pd = (Array.isArray(v._pd) ? v._pd : []).filter(x => Array.isArray(x) && /^\d{4}-\d{2}-\d{2}$/.test(x[0]))
      .map(x => [x[0], Math.round(+x[1] || 0), Math.round(+x[2] || 0), Math.round(+x[3] || 0), Math.round(+x[4] || 0)]);
    const max = pd.length ? Math.max(...pd.map(x => Math.max(x[1], x[2]))) : Math.round(+v._e || 0);
    if (max > 0) payRows.push([String(v.id), max, 'trello', null, null, null, null, pd]);
  });
  out.forEach(v => { delete v.corr; delete v.jp; Object.keys(v).forEach(k => { if (k[0] === '_') delete v[k]; }); });
  return { out, ewlIds, added, manualCity, payRows };
}

function mergePf(ewl, pitems) {
  const byId = {}; old.items.forEach(v => { byId[String(v.id)] = v; });
  const seen = new Set(ewl.map(v => String(v.id)));
  return pitems.filter(v => !seen.has(String(v.id))).map(v => {
    const o = byId[String(v.id)], r = { ...v, src: 'planfix' };
    if (o && o.src === 'planfix') ['title', 'company', 'about'].forEach(k => { if (o[k]) r[k] = o[k]; });
    if (!(r.city || '').trim() && o && o.city) r.city = o.city;
    if (!(r.city || '').trim() && (cfix.fill || {})[r.id]) r.city = cfix.fill[r.id];
    if (r.city) r.city = rename(r.city);
    return r;
  });
}

// ---------- запуск ----------
const crash = e => { try { fs.writeFileSync(path.join(ROOT, 'tools/cloud/last-run.json'), JSON.stringify({ at: new Date().toISOString(), crash: String(e && e.message || e).slice(0, 300), pfLoginFails, diag }, null, 1) + '\n'); } catch {} console.error(e); process.exit(1); };
process.on('uncaughtException', crash); process.on('unhandledRejection', crash);
const browser = await chromium.launch();
let ewlFresh = null, pfFresh = null;
try { ewlFresh = await fetchEwl(browser); } catch (e) { problems.push(String(e.message || e)); log('ПОМИЛКА', e.message); }
if (scheduled && pfLoginFails >= 2) problems.push('Planfix: пропущено — два входи поспіль не пройшли, щоб акаунт не заблокувало. Після зміни логіна чи пароля запустіть оновлення вручну');
else try { pfFresh = await fetchPlanfix(browser); pfLoginFails = 0; } catch (e) {
  const m = String(e.message || e); problems.push(m); log('ПОМИЛКА', m);
  if (/не вдалося увійти|не прийняла/.test(m)) pfLoginFails++;
}
await browser.close();

let ewlOut = oldEwl, ewlIds = old.ewlIds || {}, added = [], manualCity = [], payRows = null;
if (ewlFresh) {
  if (oldEwl.length && ewlFresh.length < oldEwl.length * 0.5) problems.push(`EWL: прийшло лише ${ewlFresh.length} вакансій (було ${oldEwl.length}) — залишив старі`);
  else ({ out: ewlOut, ewlIds, added, manualCity, payRows } = mergeEwl(ewlFresh));
}

// ---------- оплата за кандидата → CRM (rpc sync_vacancy_pay) ----------
// Лише якщо EWL зібрано в цей запуск і прийнято (payRows !== null). Токен — у секреті CRM_PAY_TOKEN, не в коді.
// У лог пишемо лише кількість рядків, без сум.
let pay = 'skip';
if (payRows === null) log('Оплата: EWL у цей запуск не зібрано — у CRM не надсилаю');
else if (!process.env.CRM_PAY_TOKEN) { pay = 'no-token'; log('Оплата: секрет CRM_PAY_TOKEN не задано — у CRM не надсилаю'); }
else if (!payRows.length) { pay = 'empty'; log('Оплата: з EWL не прийшло жодної суми — у CRM не надсилаю'); }
else {
  try {
    const cfg = JSON.parse(fs.readFileSync(path.join(ROOT, 'config.json'), 'utf8'));
    const res = await fetch(cfg.supabaseUrl.replace(/\/$/, '') + '/rest/v1/rpc/sync_vacancy_pay', {
      method: 'POST',
      headers: { apikey: cfg.supabaseKey, 'Content-Type': 'application/json' },
      body: JSON.stringify({ p_token: process.env.CRM_PAY_TOKEN, p_rows: payRows }),
      signal: AbortSignal.timeout(60000),
    });
    if (!res.ok) throw new Error(res.status === 400 && /forbidden/.test(await res.text().catch(() => '')) ? 'токен не прийнято' : 'HTTP ' + res.status);
    pay = 'ok';
    log(`Оплата: надіслано в CRM ${payRows.length} вакансій (з датами приїзду — ${payRows.filter(r => r[7].length).length})`);
  } catch (e) {
    pay = 'error';
    const m = String(e && e.message || e).slice(0, 120);
    problems.push('CRM: оплату за кандидата не надіслано (' + m + ')'); log('ПОМИЛКА оплати', m);
  }
}
const pfOut = mergePf(ewlOut, pfFresh || oldPf);
const items = ewlOut.concat(pfOut);
const leak = items.filter(v => Object.keys(v).some(k => k[0] === '_' || k === 'corr' || k === 'jp')).length;
if (leak) throw new Error('службові поля потрапили б на сайт — зупиняюсь');
const noCity = items.filter(v => !(v.city || '').trim()).map(v => v.id);

const sameItems = JSON.stringify(items) === JSON.stringify(old.items) && JSON.stringify(ewlIds) === JSON.stringify(old.ewlIds || {});
const oldIds = new Set(old.items.map(v => String(v.id))), newIds = new Set(items.map(v => String(v.id)));
const summary = {
  ewl: ewlOut.length, planfix: pfOut.length, ewlFresh: !!ewlFresh, planfixFresh: !!pfFresh,
  added: items.filter(v => !oldIds.has(String(v.id))).map(v => `${v.id} ${v.title} (${v.city || '?'})`),
  removed: old.items.filter(v => !newIds.has(String(v.id))).length,
  newEwlNeedCheck: added, manualCity, noCity, changed: !sameItems,
};
if (!sameItems) {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Kyiv' }).format(new Date());
  const extra = { ...old }; delete extra.items;
  const txt = JSON.stringify({ ...extra, ewlIds, updated: today, source: 'ewl-platform+planfix', items });
  JSON.parse(txt);
  fs.writeFileSync(path.join(ROOT, 'vacancies.json'), txt);
}
fs.writeFileSync(path.join(OUT, 'summary.json'), JSON.stringify(summary, null, 1));

// ---------- повідомлення власникам про оновлення вакансій на сайті ----------
// Порівнюємо кожну вакансію по суті (ключі сортуємо — порядок полів після build.py інший), службові hot/hr не рахуємо.
// Текст пишемо в out/update.txt; workflow надсилає його через @vdalo_robota_bot, лише якщо коміт пройшов. Сум за кандидата тут немає.
{
  const SKIP = new Set(['hot', 'hr']);
  const FIELD = { title: 'назва', company: 'компанія', country: 'країна', city: 'місто', salary: 'зарплата', net: 'на руки', hours: 'години',
    schedule: 'графік', night: 'нічні', contract: 'договір', housing: 'житло', food: 'харчування', transport: 'доїзд', trips: 'приїзди',
    who: 'для кого', age: 'вік', req: 'вимоги', desc: 'опис', about: 'про роботу', left: 'місця', own: 'своє житло', stud: 'студенти' };
  const canon = v => JSON.stringify(Object.keys(v).filter(k => !SKIP.has(k)).sort().map(k => [k, v[k]]));
  const oldMap = new Map(old.items.map(v => [String(v.id), v]));
  const newMap = new Map(items.map(v => [String(v.id), v]));
  const label = v => `№${v.id} ${(v.title || '').trim()}${v.city ? ' — ' + v.city : ''}`;
  const plus = items.filter(v => !oldMap.has(String(v.id)));
  const minus = old.items.filter(v => !newMap.has(String(v.id)));
  const edited = items.filter(v => oldMap.has(String(v.id)) && canon(v) !== canon(oldMap.get(String(v.id)))).map(v => {
    const o = oldMap.get(String(v.id));
    const keys = [...new Set([...Object.keys(v), ...Object.keys(o)])].filter(k => !SKIP.has(k) && JSON.stringify(v[k]) !== JSON.stringify(o[k]));
    return label(v) + ' (' + keys.map(k => FIELD[k] || k).join(', ') + ')';
  });
  if (plus.length || minus.length || edited.length) {
    const time = new Intl.DateTimeFormat('uk-UA', { timeZone: 'Europe/Kyiv', hour: '2-digit', minute: '2-digit' }).format(new Date());
    const list = (arr, n = 10) => arr.slice(0, n).map(s => ' • ' + s).join('\n') + (arr.length > n ? `\n … і ще ${arr.length - n}` : '');
    const parts = [`🔄 Вакансії Вдало оновлено на сайті (${time})`,
      `Усього: ${items.length} (EWL ${ewlOut.length}, Gremi ${pfOut.length})`];
    if (plus.length) parts.push(`➕ Нові: ${plus.length}\n` + list(plus.map(label)));
    if (minus.length) parts.push(`➖ Знято: ${minus.length}\n` + list(minus.map(label)));
    if (edited.length) parts.push(`✏️ Змінено: ${edited.length}\n` + list(edited));
    parts.push('https://vdalo-robota.com.ua/vakansii/');
    fs.writeFileSync(path.join(OUT, 'update.txt'), parts.join('\n\n').slice(0, 3900));
    log(`Оновлення для власників: +${plus.length} −${minus.length} змінено ${edited.length}`);
  } else log('По суті вакансії не змінились — повідомлення про оновлення не надсилаю');
}
log(JSON.stringify({ ewl: summary.ewl, planfix: summary.planfix, ewlFresh: summary.ewlFresh, planfixFresh: summary.planfixFresh,
  added: summary.added.length, removed: summary.removed, noCity: noCity.length, changed: summary.changed }));
// короткий підсумок запуску в репозиторії (без логінів і сум) — щоб бачити результат без доступу до логів Actions
fs.writeFileSync(path.join(ROOT, 'tools/cloud/last-run.json'), JSON.stringify({
  at: new Date().toISOString(), ewlFresh: !!ewlFresh, planfixFresh: !!pfFresh, ewl: ewlOut.length, planfix: pfOut.length,
  added: summary.added.length, removed: summary.removed, noCity: noCity.length, changed: summary.changed, pay, payRows: payRows ? payRows.length : null, problems, pfLoginFails, diag }, null, 1) + '\n');
// поки власник не вписав жодного логіна — нікого не турбуємо
const noSecrets = problems.length && problems.every(p => /не задано/.test(p));
const sameProblems = JSON.stringify(problems) === JSON.stringify(prevRun.problems || []);
if (problems.length && !noSecrets && !sameProblems) fs.writeFileSync(path.join(OUT, 'notify.txt'),
  'Вакансії Вдало (хмарне оновлення): ' + problems.join('; ') + '. Решту оновлено, вакансії цього джерела лишились учорашні.');
