"""Перевірка статей перед публікацією (без інтернету, кілька секунд).

    python3 tools/check_articles.py          # усі статті
    python3 tools/check_articles.py slug …   # лише вказані

Помилки: зламані внутрішні посилання, title понад 60 або desc понад 155 символів, повтори title/h1/desc,
немає джерел, «Коротко» чи запитань, невідоме значення "vac", однакові адреси в джерелах.
Попередження: місячна оплата у прикладі «години × ставка» менша за мінімальну зарплату 2027 року
(на трудовому договорі так платити не можна) — переглянути вручну, це може бути неповний місяць чи zlecenie.
"""
import os
import re
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from articles import ARTICLES  # noqa: E402

VAC = {"labor", "zlec", "temp", "night"}  # ключі ARTICLE_VAC_KINDS у build.py
MIN_MONTH = {"zł": 4950, "Kč": 24900}
CALC = re.compile(r"(?<![\d,.])(1[4-8]\d)(?: годин\w*)? × (\d{2,3}(?:,\d+)?)(?: (?:zł|Kč))? = ([\d ]+(?:,\d+)?) (zł|Kč)")


def num(x):
    return float(x.replace(" ", "").replace("\u00a0", "").replace(",", "."))


def main(only):
    slugs = {a["slug"] for a in ARTICLES}
    seen = {k: Counter(a[k] for a in ARTICLES) for k in ("slug", "title", "h1", "desc")}
    errs = warns = 0
    for a in ARTICLES:
        if only and a["slug"] not in only:
            continue
        E, W, b = [], [], a["body"]
        t = re.sub(r" \| Вдало$", "", a["title"])
        if len(t) > 60:
            E.append(f"title {len(t)} символів")
        if len(a["desc"]) > 155:
            E.append(f"desc {len(a['desc'])} символів")
        E += [f"повтор {k}" for k in seen if seen[k][a[k]] > 1]
        for h in set(re.findall(r'href="(/[^"#?]*)', b)):
            m = re.match(r"/statti/([^/]+)/$", h)
            if (m and m.group(1) not in slugs) or (not m and not os.path.isdir(ROOT + h)):
                E.append(f"немає сторінки {h}")
        if not a.get("sources"):
            E.append("немає джерел")
        E += [f"джерело двічі: {u}" for u, n in Counter(u for _, u in a.get("sources", ())).items() if n > 1]
        if "Коротко" not in b:
            E.append("немає блоку «Коротко»")
        if "Часті запитання</h2>" not in b:
            E.append("немає блоку «Часті запитання»")
        if a.get("vac") and a["vac"] not in VAC:
            E.append(f"невідоме vac: {a['vac']}")
        for m in CALC.finditer(re.sub(r"<[^>]+>", "", b)):
            hours, r_, total, c = num(m[1]), num(m[2]), num(m[3]), m[4]
            if abs(hours * r_ - total) > 1:
                E.append(f"не сходиться: {m[0]}")
            elif total < MIN_MONTH[c]:
                W.append(f"менше за мінімум 2027 року ({MIN_MONTH[c]} {c}): {m[0]}")
        if E or W:
            print(a["slug"])
            print("".join(f"  ПОМИЛКА  {x}\n" for x in E) + "".join(f"  увага    {x}\n" for x in W), end="")
        errs, warns = errs + len(E), warns + len(W)
    print(f"Помилок: {errs}, попереджень: {warns}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(set(sys.argv[1:])))
