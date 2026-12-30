"""Редакторська перевірка статей /statti/ перед публікацією.

    python3 tools/check_articles.py              # усі статті
    python3 tools/check_articles.py slug1 slug2  # лише вказані

Перевіряє в кожній статті:
  • внутрішні посилання (href="/...") — сторінка має існувати: стаття з ARTICLES,
    посадкова з PAGES (build.py) або згенерована тека з index.html;
  • довжину title без « | Вдало» (≤ 60) і desc (≤ 155), заповненість h1/lead/updated;
  • блок «Часті запитання» (h2 + щонайменше 4 пари h3/p — з нього будується FAQPage);
  • 3–5+ внутрішніх посилань і непорожній список sources (лише http/https);
  • заборонені згадки (назви партнерів, телефони) і <script> у тексті;
  • неперевірені номери й факти зі списку UNVERIFIED;
  • дублі slug і однакові h1/title (канібалізація);
  • вхідні посилання: на кожну статтю мають вести ≥ MIN_INBOUND посилань із тексту
    інших статей (сайдбар «Інші статті» не рахується) — інакше стаття «сирота».
  • приклади «години × ставка = сума»: чи сходиться множення і чи сума за повний місяць
    не менша за мінімальну зарплату (MIN_MONTH, оновлювати щороку) — попередження,
    бо це може бути zlecenie; невідоме значення поля vac — помилка.
Помилки — рядки «ПОМИЛКА», попередження — «увага». Код виходу 1, якщо є помилки.
build.py викликає перевірку наприкінці й лише друкує звіт (збірку не зупиняє).
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from articles import ARTICLES  # noqa: E402

SUFFIX = " | Вдало"
FORBIDDEN = re.compile(r"\bEWL\b|\bGremi\b|KRAZ\s*(?:nr|№|номер)\s*\d|\+48\s?\d{3}|\+420\s?\d{3}|\+370\s?\d{3}", re.I)
# номери й факти, які не вдалося підтвердити офіційно: не повертати в статті без перевірки
UNVERIFIED = {"459 599 000": "мобільний номер PIP не підтверджено (у презентації PIP — інший)",
              "459 590 000": "мобільний номер PIP не підтверджено на pip.gov.pl"}
MIN_MONTH = {"zł": 4950, "Kč": 24900}  # мінімальна зарплата 2027 року, брутто
CALC = re.compile(r"(?<![\d,.])(1[4-8]\d)(?: годин\w*)? × (\d{2,3}(?:,\d+)?)(?: (?:zł|Kč))? = ([\d ]+(?:,\d+)?) (zł|Kč)")
VAC_KINDS = {"labor", "zlec", "temp", "night"}  # ключі ARTICLE_VAC_KINDS у build.py
MIN_INBOUND = 2  # скільки статей мають посилатися на статтю в тексті
SERVICE = {"", "statti", "vakansii", "zayavka", "kontakty", "pro-nas", "pytannia", "yak-tse-pratsiuie",
           "robotodavtsiam", "pryvedy-druha", "konfidentsiinist", "kabinet", "v", "statystyka", "kalkulator-zarplaty"}


def landing_slugs():
    try:
        from build import PAGES  # noqa: WPS433
        return {p["slug"] for p in PAGES}
    except Exception:  # build.py може бути недоступний поза репозиторієм
        return set()


def page_exists(path, arts, lands):
    path = path.split("#")[0].split("?")[0]
    parts = [p for p in path.strip("/").split("/") if p]
    if parts and parts[0] in ("ru", "en", "pl"):
        parts = parts[1:]
    if not parts:
        return True
    if parts[0] == "statti":
        return len(parts) == 1 or parts[1] in arts
    if parts[0] in SERVICE or parts[0] in lands:
        return True
    return os.path.exists(os.path.join(ROOT, *parts, "index.html"))


def check(a, arts, lands):
    errs, warns = [], []
    t = a.get("title", "")
    base = t[:-len(SUFFIX)] if t.endswith(SUFFIX) else t
    if not t.endswith(SUFFIX):
        warns.append("title без « | Вдало»")
    if len(base) > 60:
        errs.append(f"title {len(base)} > 60 символів")
    if len(a.get("desc", "")) > 155:
        errs.append(f"desc {len(a['desc'])} > 155 символів")
    for k in ("h1", "desc", "lead", "updated", "body"):
        if not a.get(k):
            errs.append(f"порожнє поле {k}")
    if a.get("updated") and not re.fullmatch(r"\d\d\.\d\d\.20\d\d", a["updated"]):
        errs.append(f"updated не у форматі ДД.ММ.РРРР: {a['updated']}")
    body = a.get("body", "")
    if re.search(r"<script", body, re.I):
        errs.append("<script> у тексті статті")
    m = FORBIDDEN.search(" ".join((body, a.get("lead", ""), a.get("desc", ""))))
    if m:
        errs.append(f"заборонена згадка: «{m.group(0)}»")
    if a.get("vac") and a["vac"] not in VAC_KINDS:
        errs.append(f"невідоме значення vac: {a['vac']}")
    val = lambda x: float(x.replace(" ", "").replace(",", "."))
    for m in CALC.finditer(re.sub(r"<[^>]+>", "", body)):
        if abs(val(m[1]) * val(m[2]) - val(m[3])) > 1:
            errs.append(f"не сходиться розрахунок: {m[0]}")
        elif val(m[3]) < MIN_MONTH[m[4]]:
            warns.append(f"приклад менший за мінімальну зарплату ({MIN_MONTH[m[4]]} {m[4]}): {m[0]}")
    for num, why in UNVERIFIED.items():
        if num in body:
            errs.append(f"неперевірений факт «{num}»: {why}")
    links = re.findall(r'href="(/[^"]*)"', body)
    bad = sorted({h for h in links if not page_exists(h, arts, lands)})
    for h in bad:
        errs.append(f"посилання на неіснуючу сторінку: {h}")
    if any(h.rstrip("/") == f"/statti/{a['slug']}" for h in links):
        warns.append("стаття посилається сама на себе")
    if len(set(links)) < 3:
        warns.append(f"лише {len(set(links))} внутрішніх посилань (треба 3–5)")
    faq = re.search(r"<h2>Часті запитання</h2>(.*?)(?=<h2|$)", body, re.S)
    n = len(re.findall(r"<h3>.*?</h3>\s*<p>", faq.group(1), re.S)) if faq else 0
    if n < 4:
        warns.append(f"блок «Часті запитання»: {n} питань (треба 4–6)")
    src = a.get("sources") or []
    if not src:
        warns.append("немає джерел (sources)")
    for name, url in src:
        if not re.match(r"https?://", url):
            errs.append(f"джерело без http(s): {name}")
    return errs, warns


def inbound_links():
    """Скільки інших статей посилаються на кожну статтю в тексті (body)."""
    cnt = {a["slug"]: set() for a in ARTICLES}
    for a in ARTICLES:
        for s in set(re.findall(r'href="(?:/(?:ru|en|pl))?/statti/([a-z0-9-]+)/?', a.get("body", ""))):
            if s in cnt and s != a["slug"]:
                cnt[s].add(a["slug"])
    return cnt


def main(argv):
    arts = {a["slug"] for a in ARTICLES}
    inbound = inbound_links()
    lands = landing_slugs()
    total = 0
    seen = {}
    for a in ARTICLES:
        for k in ("slug", "h1", "title"):
            v = a.get(k, "").strip().lower()
            if v in seen.setdefault(k, {}):
                print(f"ПОМИЛКА  {a['slug']}: такий самий {k}, як у {seen[k][v]}")
                total += 1
            seen[k][v] = a["slug"]
    for a in ARTICLES:
        if argv and a["slug"] not in argv:
            continue
        errs, warns = check(a, arts, lands)
        total += len(errs)
        for e in errs:
            print(f"ПОМИЛКА  {a['slug']}: {e}")
        n = len(inbound.get(a["slug"], ()))
        if n < MIN_INBOUND:
            warns.append(f"лише {n} вхідних посилань з інших статей (треба ≥ {MIN_INBOUND}) — додайте посилання в тексті схожих статей")
        for w in warns:
            print(f"увага    {a['slug']}: {w}")
    print(f"Перевірено статей: {len(argv) if argv else len(ARTICLES)}; помилок: {total}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
