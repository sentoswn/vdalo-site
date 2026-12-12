# Оновлення вакансій у хмарі

Робота `.github/workflows/vacancies.yml` двічі на день (7:30 і 13:30 за Києвом) збирає вакансії з EWL WeLink і Planfix Gremi, оновлює `vacancies.json` і сторінки сайту.

Логіни зберігаються лише в GitHub Secrets: `EWL_LOGIN`, `EWL_PASSWORD`, `PLANFIX_LOGIN`, `PLANFIX_PASSWORD`.
Підсумок останнього запуску: `tools/cloud/last-run.json`.
