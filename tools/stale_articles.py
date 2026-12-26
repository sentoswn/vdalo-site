"""Звіт для освіження статей: які статті давно не перевіряли і де в тексті є строки,
що вже минули або скоро минуть.

    python3 tools/stale_articles.py            # усі статті, найстаріші зверху
    python3 tools/stale_articles.py --days 45  # вікно «скоро минає» (типово 30 днів)

Колонки: дата перевірки (поле updated), днів відтоді, slug, кількість «ризикових» дат.
Під кожною статтею — речення з датами, які вже минули (МИНУЛО) або минають
протягом вікна (СКОРО). Такі речення — перше, що треба перевірити при освіженні.

Окремо позначає ЗМІНЕНО — речення з фактами, які вже змінилися після написання статей
(список CHANGED нижче: шаблон + що змінилося + джерело). Коли факт змінюється, додайте
рядок у CHANGED — звіт покаже всі статті, де лишилося старе формулювання.

    python3 tools/stale_articles.py --changed  # лише статті зі зміненими фактами
    python3 tools/stale_articles.py --changed --all  # разом зі звіреними (REVIEWED)
"""
import datetime as dt
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from articles import ARTICLES  # noqa: E402

MONTHS = {
    "січня": 1, "лютого": 2, "березня": 3, "квітня": 4, "травня": 5, "червня": 6,
    "липня": 7, "серпня": 8, "вересня": 9, "жовтня": 10, "листопада": 11, "грудня": 12,
}
RX_WORD = re.compile(r"\b(\d{1,2}) (" + "|".join(MONTHS) + r") (20\d\d)")
RX_NUM = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b")
# дата після цих слів — кінцевий строк, а не подія в минулому
DEADLINE = re.compile(r"(до|діє|чинн|продовж|строк|термін|подати|подавати|зареєстр|не пізніше)\s*$", re.I)


# (регулярний вираз, що змінилося, джерело) — факти, які застаріли після написання статей
CHANGED = [
    (r"4 березня 2027|4\.03\.2027",
     "ЄС продовжив тимчасовий захист до 4.03.2028 (рішення Ради (ЄС) 2026/1912, чинне з 5.08.2026); "
     "перевірити, що це означає для статусу UKR, PESEL і строку подання на CUKR у Польщі",
     "https://www.gov.pl/web/udsc/przedluzenie-ochrony-czasowej-do-4-marca-2028-r"),
    (r"Орієнтуйтеся на строк до 4 березня 2027|Новий кінцевий строк ми допишемо|не чекайте роз’яснень, а подавайте|останн\w+ (день|дат\w+)[^.]{0,40}CUKR[^.]{0,40}4 березня 2027",
     "UdSC 18.12.2026: заяви на CUKR приймають і після 4.03.2027 (поки діє тимчасовий захист); "
     "гарантія законного перебування на час розгляду — лише для заяв, поданих до 4.03.2027 включно",
     "https://www.gov.pl/web/udsc"),
    (r"(?:позов|суд\w*)[^.]{0,120}(?:до|понад|більше) 50 000 (?:zł|злотих)",
     "Польща, з 28.09.2023: позов працівника до суду праці без судового збору за будь-якої суми; "
     "поріг 50 000 zł стосується лише апеляції",
     "https://www.infor.pl/prawo/w-sadzie/oplaty-i-koszty/6328712,nizsze-oplaty-sadowe-dla-pracownikow.html"),
]
# статті, де стару дату звірено після зміни й залишено свідомо (пояснення, інший документ): slug → дата звірки
REVIEWED = {
    "dokumenty-dlia-roboty-v-polshchi": "22.12.2026",        # паперові посвідчення UdSC — справді до 4.03.2027
    "pesel-ta-status-ukr": "15.12.2026",                     # пояснює, чому на сайтах стара дата
    "dokumenty-dlia-roboty-v-lytvi": "15.12.2026",           # стара посвідка, яку треба замінити
    "karta-pobytu-cukr": "22.12.2026",                       # CUKR і після 4.03.2027 (UdSC 18.12), гарантія — до 4.03.2027
    "status-ukr-pislia-4-bereznia-2027": "22.12.2026",       # тема статті; CUKR оновлено 19.12
    "skarha-do-pip": "26.12.2026",                           # пояснює, що 50 000 zł — лише про апеляцію
    "dokumenty-dlia-roboty-v-slovachchyni": "15.12.2026",    # словацьку дату 2028 офіційно не оголошено — перевіряти щомісяця
}
CHANGED_RX = [(re.compile(rx), note, src) for rx, note, src in CHANGED]


def plain(html):
    t = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", t)


def dates_in(text):
    for m in RX_WORD.finditer(text):
        yield m, dt.date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)))
    for m in RX_NUM.finditer(text):
        try:
            yield m, dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue


def main():
    days = 30
    if "--days" in sys.argv:
        days = int(sys.argv[sys.argv.index("--days") + 1])
    today = dt.date.today()
    rows = []
    for a in ARTICLES:
        upd = dt.datetime.strptime(a["updated"], "%d.%m.%Y").date()
        text = plain(a["body"] + " " + a.get("lead", ""))
        flags = []
        for sent in re.split(r"(?<=[.!?])\s+", text):
            for rx, note, _src in ([] if a["slug"] in REVIEWED and "--all" not in sys.argv else CHANGED_RX):
                if rx.search(sent):
                    flags.append(("ЗМІНЕНО", note, sent.strip()))
            for m, d in dates_in(sent):
                before = sent[: m.start()][-25:]
                # діапазон «з … до …» / «від початку … до …», що вже закінчився, — період у минулому, не строк
                if d < today and re.search(r"\b(з|від)\s+(\d|початку)", sent[max(0, m.start() - 45): m.start()]):
                    continue
                if not DEADLINE.search(before.split(",")[-1] + " ") and not re.search(r"\bдо\s*$", before):
                    continue
                if d < today:
                    flags.append(("МИНУЛО", d, sent.strip()))
                elif d <= today + dt.timedelta(days=days):
                    flags.append(("СКОРО", d, sent.strip()))
        rows.append((upd, a["slug"], flags))
    if "--changed" in sys.argv:
        rows = [r for r in rows if any(f[0] == "ЗМІНЕНО" for f in r[2])]
    rows.sort(key=lambda r: (r[0], -len(r[2])))
    for upd, slug, flags in rows:
        print(f"{upd:%d.%m.%Y}  {(today - upd).days:>3} дн.  {slug}  ризикових дат: {len(flags)}")
        seen = set()
        for kind, d, sent in flags:
            if sent in seen:
                continue
            seen.add(sent)
            if isinstance(d, str):
                print(f"      {kind}: {sent[:180]}")
                if d not in seen:
                    seen.add(d)
                    print(f"        → {d}")
            else:
                print(f"      {kind} {d:%d.%m.%Y}: {sent[:180]}")


if __name__ == "__main__":
    main()
