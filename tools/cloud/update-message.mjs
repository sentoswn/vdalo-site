// tools/cloud/update-message.mjs — текст повідомлення власникам про оновлення вакансій на сайті (@vdalo_robota_bot).
// Нові та зняті вакансії — усі; зі змінених — лише якщо місць стало менше або змінився вік (рішення власника, грудень 2026).
// Повертає null, якщо повідомляти нема про що. Сум за кандидата в тексті немає.
export function updateMessage(oldItems, items, ewlCount, pfCount, now = new Date()) {
  const oldMap = new Map(oldItems.map(v => [String(v.id), v]));
  const newMap = new Map(items.map(v => [String(v.id), v]));
  const label = v => `№${v.id} ${(v.title || '').trim()}${v.city ? ' — ' + v.city : ''}`;
  const seats = x => { const m = String(x ?? '').match(/\d+/); return m ? +m[0] : null; };   // 3, '3', '30+' → число
  const ageTxt = a => Array.isArray(a) && a.length ? a.join('–') : 'без обмежень';
  const plus = items.filter(v => !oldMap.has(String(v.id)));
  const minus = oldItems.filter(v => !newMap.has(String(v.id)));
  const edited = items.filter(v => oldMap.has(String(v.id))).map(v => {
    const o = oldMap.get(String(v.id)), why = [];
    const was = seats(o.left), cur = seats(v.left);
    if (was !== null && cur !== null && cur < was) why.push(`місць ${was} → ${cur}`);
    if (JSON.stringify(o.age ?? null) !== JSON.stringify(v.age ?? null)) why.push(`вік ${ageTxt(o.age)} → ${ageTxt(v.age)}`);
    return why.length ? label(v) + ' (' + why.join('; ') + ')' : null;
  }).filter(Boolean);
  if (!plus.length && !minus.length && !edited.length) return null;
  const time = new Intl.DateTimeFormat('uk-UA', { timeZone: 'Europe/Kyiv', hour: '2-digit', minute: '2-digit' }).format(now);
  const list = (arr, n = 10) => arr.slice(0, n).map(s => ' • ' + s).join('\n') + (arr.length > n ? `\n … і ще ${arr.length - n}` : '');
  const parts = [`🔄 Вакансії Вдало оновлено на сайті (${time})`, `Усього: ${items.length} (EWL ${ewlCount}, Gremi ${pfCount})`];
  if (plus.length) parts.push(`➕ Нові: ${plus.length}\n` + list(plus.map(label)));
  if (minus.length) parts.push(`➖ Знято: ${minus.length}\n` + list(minus.map(label)));
  if (edited.length) parts.push(`⚠️ Менше місць / змінився вік: ${edited.length}\n` + list(edited));
  parts.push('https://vdalo-robota.com.ua/vakansii/');
  return { text: parts.join('\n\n').slice(0, 3900), plus: plus.length, minus: minus.length, edited: edited.length };
}
