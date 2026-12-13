# Оновлення вакансій у хмарі

Робота `.github/workflows/vacancies.yml` двічі на день (7:30 і 13:30 за Києвом) збирає вакансії з EWL WeLink і Planfix Gremi, оновлює `vacancies.json` і сторінки сайту.

Логіни зберігаються лише в GitHub Secrets: `EWL_LOGIN`, `EWL_PASSWORD`, `PLANFIX_LOGIN`, `PLANFIX_PASSWORD`, `CRM_PAY_TOKEN`.

Оплата за кандидата по датах приїзду береться лише з платформи EWL (поля `_e`, `_pd`) і надсилається в CRM через rpc `sync_vacancy_pay` (токен — секрет `CRM_PAY_TOKEN`). Якщо EWL у запуск не зібрався — оплата не надсилається. Trello для оплати не використовується.
Підсумок останнього запуску: `tools/cloud/last-run.json`.
