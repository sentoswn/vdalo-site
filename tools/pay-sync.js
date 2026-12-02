// tools/pay-sync.js — запуск на https://vdalo-robota.com.ua/#vdpay=<рядки з tools/trello-pay.js> (await eval(<файл>)).
// Залишає лише вакансії сайту (EWL, src 'trello'), підставляє картки з trello-map.json і повертає рядки в window.__payRows.
// Потім rpc sync_vacancy_pay з токеном (токен — лише в задачі, не в репозиторії).
(async () => {
  const all = JSON.parse(decodeURIComponent((location.hash.match(/vdpay=([^&]+)/) || [])[1] || '[]'));
  history.replaceState(null, '', '/');
  const site = await (await fetch('/vacancies.json', { cache: 'no-store' })).json();
  const map = await (await fetch('/trello-map.json', { cache: 'no-store' })).json().catch(() => ({}));
  const T = {}; all.forEach(r => { T[r[0]] = r; });
  const rows = [];
  site.items.filter(v => (v.src || 'trello') === 'trello').forEach(v => {
    const id = String(v.id), r = T[id] || T[map[id]];
    if (r) rows.push([id, r[1], 'trello', null, null, null, null, r[7] || []]);
  });
  window.__payRows = rows;
  return { trello: all.length, site: site.items.filter(v => (v.src || 'trello') === 'trello').length, rows: rows.length, withDates: rows.filter(r => r[7].length).length };
})()
