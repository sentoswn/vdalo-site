// tools/trello-pay.js — скільки нам платять за кандидата по кожній даті приїзду (дошка EWL Partners у Trello).
// Запуск у вкладці https://trello.com/b/ZFO3CX12 (користувач залогінений): await eval(<цей файл>)
// Назва картки: «Посада Компанія. Приїзд 3.12 (множ. 2), 7.12 (множ. 2.2)» → оплата = множник × 900 zł
// (× 600 zł для жіночих вакансій) + бонус «ПРОЄКТ ТИЖНЯ» (300 / 200 zł).
// Результат: window.__tpay = [[№, максимум, 'trello', null, null, null, null, [[YYYY-MM-DD, чол., жін., 0, 0], …]], …]
// для всіх карток (Trello не дає завантажити vacancies.json — фільтр за номерами сайту робиться вже на vdalo-robota.com.ua).
// Далі: location.href='https://vdalo-robota.com.ua/#vdpay='+encodeURIComponent(JSON.stringify(window.__tpay)) і rpc sync_vacancy_pay.
(async () => {
  const num = s => parseFloat(String(s).replace(',', '.'));
  const lists = await (await fetch('/1/boards/ZFO3CX12/lists?fields=name')).json();
  const L = {}; lists.forEach(l => { L[l.id] = l.name; });
  const cards = await (await fetch('/1/boards/ZFO3CX12/cards?fields=name,idShort,idList,labels&filter=open')).json();
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const rows = [];
  cards.forEach(c => {
    const id = String(c.idShort);
    const list = L[c.idList] || '', labels = (c.labels || []).map(l => l.name);
    const g = list.includes('жінки') || labels.includes('Стать: жінки') ? 'w' : list.includes('чоловіки') || labels.includes('Стать: чоловіки') ? 'm' : 'a';
    const base = g === 'w' ? 600 : 900, bonus = list.startsWith('ПРОЄКТ') ? (g === 'w' ? 200 : 300) : 0;
    const per = new Map(), all = [];
    for (const x of c.name.matchAll(/(\d{1,2})\.(\d{1,2})(?:\.\d{2,4})?\s*\(\s*множ\.?\s*(\d+(?:[.,]\d+)?)\s*\)/gi)) {
      const d = new Date(today.getFullYear(), +x[2] - 1, +x[1]); if (d.getMonth() < 3 && today.getMonth() > 8) d.setFullYear(d.getFullYear() + 1); // грудень → січень–березень наступного року
      const pay = Math.round(num(x[3]) * base + bonus); all.push(pay);
      const k = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
      if (d >= today) per.set(k, Math.max(per.get(k) || 0, pay));
    }
    if (!all.length) { const m = [...c.name.matchAll(/множ\.?\s*(\d+(?:[.,]\d+)?)/gi)].map(x => num(x[1])); if (m.length) all.push(Math.round(Math.max(...m) * base + bonus)); }
    if (!all.length) return;
    const pd = [...per.entries()].sort((a, b) => a[0] < b[0] ? -1 : 1).map(([k, p]) => [k, g === 'w' ? 0 : p, g === 'm' ? 0 : p, 0, 0]);
    const max = pd.length ? Math.max(...pd.map(r => Math.max(r[1], r[2]))) : Math.max(...all);
    rows.push([id, max, 'trello', null, null, null, null, pd]);
  });
  window.__tpay = rows;
  return { cards: cards.length, rows: rows.length, withDates: rows.filter(r => r[7].length).length };
})()
