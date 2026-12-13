// tools/cloud/bot-test.mjs — тест повідомлення про оновлення: порівнює vacancies.json за вказаним комітом із поточним
// і пише out/update.txt з позначкою «ТЕСТ». Запускає workflow «Тест бота (вакансії)».
import fs from 'node:fs';
import { execSync } from 'node:child_process';
import { updateMessage } from './update-message.mjs';
const ref = process.argv[2];
const old = JSON.parse(execSync(`git show ${ref}:vacancies.json`, { maxBuffer: 1 << 28 }).toString());
const cur = JSON.parse(fs.readFileSync('vacancies.json', 'utf8'));
const pf = cur.items.filter(v => v.src === 'planfix').length;
const m = updateMessage(old.items, cur.items, cur.items.length - pf, pf);
fs.mkdirSync('out', { recursive: true });
fs.writeFileSync('out/update.txt', '🧪 ТЕСТ (порівняння з вакансіями, що були на сайті раніше)\n\n' +
  (m ? m.text : 'За цей період нових, знятих, змін місць чи віку немає — у робочому режимі бот би мовчав.'));
console.log(fs.readFileSync('out/update.txt', 'utf8'));
