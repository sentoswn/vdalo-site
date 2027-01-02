#!/usr/bin/env python3
"""Генератор SEO-сторінок сайту «Вдало».

Запускати після кожного оновлення vacancies.json:
    python3 build.py

Що робить:
  * index.html — головна (оновлює заголовки, статичний список вакансій, SEO-текст);
  * /robota-v-polshchi/ та інші посадкові сторінки під пошукові запити (семантичне ядро);
  * /vakansii/<id>/ — окрема сторінка кожної вакансії з розміткою JobPosting (Google Jobs);
  * sitemap.xml, 404.html, seo-state.json (дати першої появи вакансій).
Шаблон — сам index.html: змінюються лише ділянки між мітками <!--seo:...--> і <!--/seo:...-->.
"""
import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import sys
from zoneinfo import ZoneInfo

from articles import ARTICLES
import sections as SEC
from keywords import vac_keywords, LANGS as KW_LANGS, search_extras
import i18n

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = "https://vdalo-robota.com.ua"
PHONE_WA = "380660050060"
TG = "https://t.me/+380660050060"
VIBER = "viber://chat?number=%2B380660050060"
NOW = dt.datetime.now(ZoneInfo("Europe/Kyiv"))
TODAY = NOW.date()
MIN_PAGE = 3  # посадкова міста, професії чи групи створюється, лише якщо на ній є стільки вакансій; сторінки країн живуть завжди (page_live)
NBSP = " "

CC = {"Польща": "PL", "Литва": "LT", "Чехія": "CZ", "Словаччина": "SK", "Німеччина": "DE", "Нідерланди": "NL", "Україна": "UA"}
COUNTRY_IN = {"Польща": "Польщі", "Литва": "Литві", "Чехія": "Чехії", "Словаччина": "Словаччині", "Німеччина": "Німеччині", "Нідерланди": "Нідерландах"}


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def plural(n, a, b, c):
    x, y = n % 10, n % 100
    return a if x == 1 and y != 11 else (b if 2 <= x <= 4 and (y < 10 or y >= 20) else c)


def nvac(n):
    return f"{n} {plural(n, 'вакансія', 'вакансії', 'вакансій')}"


def fmt(n):
    return f"{int(round(n)):,}".replace(",", NBSP)


def fmt_r(n):
    return f"{n:.2f}".replace(".", ",") if n % 1 else fmt(n)


def cur(c):
    c = c.lower()
    if c in ("€", "євро"):
        return "EUR"
    if c == "kč":
        return "CZK"
    if c.startswith("зл") or c == "zł":
        return "PLN"
    return c.upper()


def num(x):
    return float(x.replace(" ", "").replace(NBSP, "").replace(",", "."))


# ---------- Розбір полів (те саме, що робить JS на сторінці) ----------
def g_of(v):
    w = v.get("who") or ""
    if w.startswith("Жінки та чоловіки"):
        return "both"
    if w.startswith("Жінки"):
        return "w"
    if w.startswith("Чоловіки"):
        return "m"
    return "both"


OWN_ONLY = r"(?:лише|тільки)\s+(?:зі?|на)\s+(?:сво[їє]\S*|власн\S*)\s+житл|^\s*(?:своє|власне|на власному житлі|працівники з власним житлом)(?=[\s,.]|$)"


def house(v):
    h, t = v.get("housing") or "", v.get("title") or ""
    if re.search(r"без прожив", t, re.I) or re.search(r"не надається|не передбач|без прожив", h, re.I):
        return ("no", "Без житла")
    # «Лише зі своїм житлом», «Своє», «Тільки на власному житлі» — житла від роботодавця немає (те саме правило — в index.html)
    if re.search(OWN_ONLY, h, re.I):
        return ("no", "Без житла")
    if not h:
        return None
    free_h = re.search(r"^\s*безкоштовн|житл\S*\s*(?:—|-|:)?\s*безкоштовн|безкоштовн\S*\s*(?:житл|прожив)|проживання\s*(?:—|-|:)?\s*безкоштовн", h, re.I)
    priced = re.search(r"(?:вартість|коштує|оплата|плата)[^.]{0,40}\d|\d[\d\s]*(?:[.,]\d+)?\s*(?:PLN|EUR|CZK|€|Kč|zł|злотих|зл|євро)", h, re.I)
    if free_h and not priced:
        return ("ok", "Житло безкоштовне")
    if not re.search(r"до працевлаштування", h, re.I):
        m = re.search(r"(\d[\d\s]*(?:[.,]\d+)?)\s*(PLN|EUR|CZK|€|Kč|zł|злотих|зл|євро)", h, re.I)
        if m:
            u = "/міс" if re.search(r"міс|month", h, re.I) else "/доба" if re.search(r"доб|день", h, re.I) else "/тиж." if re.search(r"тиж", h, re.I) else ""
            return ("paid", f"Житло {m.group(1).strip()} {cur(m.group(2))}{u}")
    if re.search(r"оплачу|платн", h, re.I):
        return ("paid", "Житло платне")
    return ("ok", "Житло надається")


def dates(s):
    out = []
    for m in re.finditer(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?", s or ""):
        d, mo = int(m.group(1)), int(m.group(2))
        if not (1 <= d <= 31 and 1 <= mo <= 12):
            continue
        y = (2000 + int(m.group(3)) if len(m.group(3)) == 2 else int(m.group(3))) if m.group(3) else TODAY.year
        try:
            x = dt.date(y, mo, d)
        except ValueError:
            continue
        if not m.group(3) and (x - TODAY).days < -60:
            try:
                x = dt.date(y + 1, mo, d)
            except ValueError:
                continue
        out.append(x)
    return out


def rate(v):
    s = v.get("salary") or ""
    cm = re.search(r"PLN|EUR|CZK|€|Kč", s, re.I)
    if not cm:
        return None
    nums = [num(x) for x in re.findall(r"\d[\d\s]*(?:[.,]\d+)?", s[:cm.start()])]
    nums = [x for x in nums if x > 0][:2]
    if not nums:
        return None
    return {"unit": "год" if re.search(r"год", s, re.I) else "міс", "min": min(nums), "max": max(nums), "cur": cur(cm.group(0))}


def hours(v):
    hm = re.findall(r"\d+", v.get("hours") or "")
    if not hm:
        return None
    h1, h2 = int(hm[0]), int(hm[1] if len(hm) > 1 else hm[0])
    return None if h1 < 120 or h2 > 320 else (h1, h2)


def est(v):
    r, h = v["_rate"], hours(v)
    if not r or r["unit"] != "год" or not h or r["max"] >= 1000:
        return None
    return {"min": round(r["min"] * h[0] / 10) * 10, "max": round(r["max"] * h[1] / 10) * 10, "cur": r["cur"]}


def contract_info(c):
    c = c or ""
    s = c.lower()
    if not c:
        return None
    if re.search(r"zlecen|доручен", s):
        zus, health = bool(re.search(r"pełn|повн|zus", s)), bool(re.search(r"zdrowot|медичн", s))
        full = "Договір доручення (umowa zlecenie)" + (" з повним соцстрахуванням (ZUS)" if zus else ", лише медичне страхування" if health else "")
        if zus:
            note = "Цивільно-правовий договір з оплатою за відпрацьовані години. Сплачуються медичні й пенсійні внески. Оплачуваної відпустки за законом немає."
        elif health:
            note = "Цивільно-правовий договір з оплатою за відпрацьовані години. Є медичне страхування — можна звертатися до лікаря. Оплачуваної відпустки й лікарняних немає."
        else:
            note = "Цивільно-правовий договір з оплатою за відпрацьовані години. Оплачуваної відпустки за законом немає; які внески сплачуються — уточнить менеджер."
        return {"short": "Договір доручення", "ok": False, "full": full, "note": note}
    if re.search(r"o prac|трудов", s):
        temp, pl = bool(re.search(r"tymczas|тимчас", s)), "prac" in s
        full = ("Тимчасовий трудовий договір" if temp else "Трудовий договір") + ((" (umowa o pracę tymczasową)" if temp else " (umowa o pracę)") if pl else "")
        return {"short": "Трудовий договір", "ok": True, "full": full, "note": "Повноцінний трудовий договір: оплачувана відпустка, лікарняні та повне соціальне страхування."}
    return {"short": c, "full": c, "note": "", "ok": False}


RATES = {}
FLAG_CC = {"PL", "LT", "CZ", "SK", "DE", "NL", "UA"}


def uah_info(v):
    n, h = v.get("net"), hours(v)
    if n and RATES.get(n[3]):
        R = RATES[n[3]]
        if n[2] == "міс":
            return {"min": n[0] * R, "max": n[1] * R, "unit": "міс", "net": True, "pre": n[4] or "", "cur": n[3]}
        if h:
            return {"min": n[0] * h[0] * R, "max": n[1] * h[1] * R, "unit": "міс", "net": True, "pre": "", "cur": n[3]}
        return {"min": n[0] * R, "max": n[1] * R, "unit": "год", "net": True, "pre": n[4] or "", "cur": n[3]}
    g = v["_rate"]
    if not g or not RATES.get(g["cur"]):
        return None
    R = RATES[g["cur"]]
    if g["unit"] == "міс":
        return {"min": g["min"] * R, "max": g["max"] * R, "unit": "міс", "net": False, "pre": "", "cur": g["cur"]}
    if v["_est"]:
        return {"min": v["_est"]["min"] * R, "max": v["_est"]["max"] * R, "unit": "міс", "net": False, "pre": "", "cur": g["cur"]}
    return {"min": g["min"] * R, "max": g["max"] * R, "unit": "год", "net": False, "pre": "", "cur": g["cur"]}


def r_uah(x, unit):
    return int(x / 500 + 0.5) * 500 if unit == "міс" else int(x + 0.5)


def uah_range(u):
    a, b = r_uah(u["min"], u["unit"]), r_uah(u["max"], u["unit"])
    return (u["pre"] + " " if u["pre"] else "≈ ") + fmt(a) + ("–" + fmt(b) if b != a else "")


def orig_short(v):
    g = v["_rate"]
    if not g:
        return v.get("salary") or ""
    return fmt_r(g["min"]) + ("–" + fmt_r(g["max"]) if g["max"] != g["min"] else "") + f' {g["cur"]}{"/год" if g["unit"] == "год" else "/міс"} брутто'


def money_html(v):
    u = v.get("_uah")
    if not u:
        return f'<div class="money">{pay_html(v)}</div>'
    return (f'<div class="money"><p class="uah num">{uah_range(u)} <span class="u">грн/{u["unit"]}</span></p>'
            f'<p class="uah-sub">{"<b>на руки</b>" if u["net"] else "до сплати податків"} · {esc(orig_short(v))}</p></div>')


def rate_note(v):
    u = v.get("_uah")
    if not u or not RATES.get(u["cur"]):
        return ""
    d = f' на {esc(RATES["date"])}' if RATES.get("date") else ""
    return f'<p class="rate-note">Перераховано за {rate_label()}{d}: 1 {u["cur"]} = {RATES[u["cur"]]:.2f} грн. Зарплату виплачують у {u["cur"]}.</p>'.replace(f'{RATES[u["cur"]]:.2f}', f'{RATES[u["cur"]]:.2f}'.replace(".", ","))


def flag(cc):
    return f'<svg class="flag" aria-hidden="true"><use href="#f-{cc}"/></svg>' if cc in FLAG_CC else f'<span class="cc">{esc(cc)}</span>'


def seats_html(v, tag=False):
    """Скільки місць залишилось: число з Planfix («Wolne miejsca») або «10+» з мітки Trello."""
    n = v.get("left")
    if n is None or n == "":
        return ""
    if str(n) in ("0", "0+"):
        k, txt = "none", "Місць немає, запис у резерв"
    else:
        low = isinstance(n, int) and n <= 5
        k, txt = ("low" if low else ""), f'Залишилось місць: <b>{esc(str(n))}</b>'
    cls = ("tag seats " if tag else "seats ") + k
    return f'<li class="{cls.strip()}"><svg class="i"><use href="#i-user"/></svg>{txt}</li>'


def card_facts(v):
    t = [seats_html(v)] if seats_html(v) else []
    if v["_h"]:
        k, txt = v["_h"]
        t.append(f'<li class="{"ok" if k == "ok" else ""}"><svg class="i"><use href="#i-home"/></svg>{esc(txt)}</li>')
    if v.get("own"):
        t.append('<li class="ok"><svg class="i"><use href="#i-piggy"/></svg>Доплата, якщо живете окремо</li>')
    if v["_c"]:
        t.append(f'<li class="{"ok" if v["_c"]["ok"] else ""}"><svg class="i"><use href="#i-doc"/></svg>{esc(v["_c"]["short"])}</li>')
    if v["_next"]:
        r = rel(v["_next"])
        t.append(f'<li class="date"><svg class="i"><use href="#i-cal"/></svg>Заїзд {trips_lbl(v)}</li>')
    hm = re.search(r"(\d{2,3})\s*[-–]\s*(\d{2,3})|(\d{2,3})", str(v.get("hours") or ""))
    if hm:
        t.append(f'<li><svg class="i"><use href="#i-clock"/></svg>{hm.group(1) + "–" + hm.group(2) if hm.group(1) else hm.group(3)} год/міс</li>')
    if re.match(r"так", str(v.get("night") or ""), re.I):
        t.append('<li><svg class="i"><use href="#i-clock"/></svg>Є нічні зміни</li>')
    if v["_g"] in ("w", "m"):
        t.append(f'<li><svg class="i"><use href="#i-users"/></svg>{"Жінкам" if v["_g"] == "w" else "Чоловікам"}</li>')
    if age_lbl(v):
        t.append(f'<li><svg class="i"><use href="#i-user"/></svg>{esc(age_lbl(v))}</li>')
    if v.get("lang") == "pl":
        t.append('<li class="date"><svg class="i"><use href="#i-globe"/></svg>Потрібна польська мова</li>')
    return '<ul class="facts">' + "".join(t) + "</ul>"


def enrich(v):
    v["id"] = str(v["id"])
    if re.match(r"\s*(?:немає|нема|ні\b|без доплат)", v.get("own") or "", re.I):  # «Немає доплат» — не показуємо як доплату (те саме правило — в index.html)
        v["own"] = None
    # польська мова: ручна позначка або явна вимога у тексті (рівень B1/B2, «знання польської мови»)
    if not v.get("lang") and re.search(r"знання польськ\w* мов|польськ\w* мов\w*[^.;]{0,20}(?:на рівні|рівень)\s*[AB][12]", v.get("req") or "", re.I) and not re.search(r"без[^.;]{0,30}польськ|польськ\w* мов\w*[^.;,]{0,25}(?:буде перевагою|перевага|бажан|не обов|не є обов|не потрібн|не вимага)|(?:бажан|перевагою|перевага)[^.;]{0,25}польськ", v.get("req") or "", re.I):
        v["lang"] = "pl"
    # пільга ZUS для студентів до 26 — для будь-якої umowa zlecenie в Польщі
    if not v.get("stud") and v.get("country") == "Польща" and re.search(r"zlecen|^\s*UZ\b", v.get("contract") or "", re.I) and not (v.get("age") and v["age"][0] > 25):
        v["stud"] = 1
    v["_g"] = g_of(v)
    v["_h"] = house(v)
    v["_rate"] = rate(v)
    v["_est"] = est(v)
    v["_c"] = contract_info(v.get("contract"))
    v["_cc"] = CC.get(v.get("country"), (v.get("country") or "")[:2].upper())
    ds = sorted(d for d in dates(v.get("trips")) if d >= TODAY)
    v["_dates"] = sorted(set(ds))
    v["_next"] = ds[0] if ds else None
    v["_uah"] = uah_info(v)
    v["_txt"] = " ".join(str(v.get(k) or "") for k in ("title", "desc", "about", "company")).lower()
    return v


# ---------- HTML-фрагменти (повторюють розмітку JS) ----------
def dd(d):
    return d.strftime("%d.%m")


def trips_lbl(v):
    """Усі майбутні заїзди для картки: «25.11 (завтра), 30.11, 2.12»."""
    out = []
    for d in v.get("_dates") or [v["_next"]]:
        r = rel(d)
        out.append(dd(d) + (f" ({r})" if r else ""))
    return ", ".join(out)


def rel(d):
    k = (d - TODAY).days
    return {0: "сьогодні", 1: "завтра", 2: "післязавтра"}.get(k, "")


def pay_html(v):
    g = v["_rate"]
    if not g:
        return f'<p class="pay">{esc(v["salary"])}</p>'
    extra = " + бонус" if re.search(r"бонус|премі", v["salary"], re.I) else ""
    rng = fmt_r(g["min"]) + ("–" + fmt_r(g["max"]) if g["max"] != g["min"] else "")
    m = re.search(r"\((до\s*\d[^)]*)\)", v["salary"])
    return (f'<p class="pay num">{rng} {g["cur"]}<span class="u">{"/год" if g["unit"] == "год" else "/міс"}{extra}</span></p>'
            f'<p class="gross">до сплати податків (брутто){" · " + esc(m.group(1)) if m else ""}</p>')


def net_monthly(v):
    n, h = v.get("net"), hours(v)
    if not n or n[2] != "год" or not h:
        return ""
    return f"≈ {fmt(round(n[0] * h[0] / 10) * 10)}–{fmt(round(n[1] * h[1] / 10) * 10)} {n[3]} за місяць"


def net_html(v):
    n = v.get("net")
    if not n:
        return ""
    t = (n[4] + " " if n[4] else "") + "≈ " + fmt_r(n[0]) + ("–" + fmt_r(n[1]) if n[1] != n[0] else "") + " " + n[3] + ("/год" if n[2] == "год" else "/міс")
    m = net_monthly(v)
    return f'<p class="net num">На руки {t}{"<span>" + m + "</span>" if m else ""}</p>'


CALC_CC = {"Польща": ("PL", "PLN"), "Чехія": ("CZ", "CZK"), "Литва": ("LT", "EUR"), "Словаччина": ("SK", "EUR")}


def calc_link(v):
    """Посилання на калькулятор із ставкою, годинами й договором вакансії (після # — щоб не плодити адрес для пошуку)."""
    r, cc = v["_rate"], CALC_CC.get(v["country"])
    if not r or not cc or r["cur"] != cc[1] or (cc[0] == "PL" and contract_kind(v) == "none"):
        return ""
    unit = "міс" if r["min"] >= 1000 else r["unit"]  # місячний оклад, помилково підписаний «за годину»
    q = f"c={cc[0]}" + (f'&t={"zlec" if contract_kind(v) == "zlec" else "prac"}' if cc[0] == "PL" else "")
    if unit == "год":
        h = hours(v)
        q += f'&r={r["min"]:g}&h={min(max(168, h[0]), h[1]) if h else 168}'
    else:
        q += f'&g={r["min"]:g}'
    return f'<p class="m-note"><a href="/kalkulator-zarplaty/#{esc(q)}">Порахувати на руки за цією ставкою</a></p>'


def est_html(v):
    e = v["_est"]
    if not e:
        return ""
    return f'<p class="est num">≈ {fmt(e["min"])}{"–" + fmt(e["max"]) if e["max"] != e["min"] else ""} {e["cur"]} за місяць до податків</p>'


def age_lbl(v):
    a = v.get("age")
    if a and len(a) == 2:
        r = [int(a[0]), int(a[1])]
    else:
        w = v.get("who") or ""
        m = re.search(r"(\d{2})\s*[–-]\s*(\d{2})", w)
        if m:
            r = [int(m.group(1)), int(m.group(2))]
        elif re.search(r"до\s*(\d{2})", w):
            r = [18, int(re.search(r"до\s*(\d{2})", w).group(1))]
        elif re.search(r"(?:від|з)\s*(\d{2})", w):
            r = [int(re.search(r"(?:від|з)\s*(\d{2})", w).group(1)), 99]
        else:
            r = [18, 99]
    if r[0] <= 18 and r[1] >= 99:
        return ""
    return "Вік: " + (f"{r[0]}–{r[1]}" if r[0] > 18 and r[1] < 99 else f"до {r[1]}" if r[1] < 99 else f"від {r[0]}")


def tags_html(v):
    t = []
    if v["_h"]:
        k, txt = v["_h"]
        t.append(f'<li class="tag {"ok" if k == "ok" else "no" if k == "no" else ""}"><svg class="i"><use href="#i-home"/></svg>{esc(txt)}</li>')
    t.append(f'<li class="tag"><svg class="i"><use href="#i-users"/></svg>{esc(v.get("who") or "Жінки та чоловіки")}</li>')
    if age_lbl(v):
        t.append(f'<li class="tag"><svg class="i"><use href="#i-user"/></svg>{esc(age_lbl(v))}</li>')
    if seats_html(v, True):
        t.append(seats_html(v, True))
    if v["_c"]:
        t.append(f'<li class="tag{" ok" if v["_c"]["ok"] else ""}"><svg class="i"><use href="#i-doc"/></svg>{esc(v["_c"]["short"])}</li>')
    if v["_next"]:
        r = rel(v["_next"])
        t.append(f'<li class="tag date"><svg class="i"><use href="#i-cal"/></svg>Заїзд {trips_lbl(v)}</li>')
    return '<ul class="tags">' + "".join(t) + "</ul>"


def vurl(v):
    return f"/vakansii/{v['id']}/"


def loc(v):
    return esc(v.get("country")) + (" · " + esc(v["city"]) if v.get("city") else "")


def stud_html(v, long=False):
    if not v.get("stud") or v.get("country") != "Польща":
        return ""
    txt = ("Студентам до 26 років: можливе звільнення від внесків ZUS за umowa zlecenie після підтвердження статусу студента. "
           "Для осіб до 26 років може застосовуватися пільга PIT. Умови та орієнтовну суму «на руки» уточнюйте в менеджера.") if long else \
          "Студентам до 26: можливе звільнення від внесків ZUS — умови уточнюйте в менеджера"
    return f'<p class="stud"><svg class="i"><use href="#i-grad"/></svg><span>{txt}</span></p>'


def vdesc_short(s, n=140):
    """Короткий опис вакансії для картки (той самий спосіб і для перекладів — щоб збігався цілим текстом)."""
    return re.sub(r"[,;.\s]+$", "", re.sub(r"\s+", " ", str(s))[:n]).strip()


def card(v):
    u = vurl(v)
    return ('<article class="vac">'
            f'<div class="vac-top">{flag(v["_cc"])}<span class="loc">{loc(v)}</span>{"<span class=\"badge\">Гаряча</span>" if v.get("hot") else ""}</div>'
            f'<h3><a href="{u}" data-vid="{esc(v["id"])}">{esc(v["title"])}</a></h3>'
            + (f'<p class="co-line"><svg class="i"><use href="#i-bld"/></svg>{esc(v["company"])}</p>' if v.get("company") else "")
            + (f'<p class="vdesc">{esc(vdesc_short(v["desc"]))}</p>' if v.get("desc") else "")
            + money_html(v)
            + stud_html(v)
            + card_facts(v)
            + f'<div class="vac-actions"><a class="btn sm ghost" href="{u}" data-vid="{esc(v["id"])}">Детальніше</a><button class="btn sm" type="button" data-apply="{esc(v["id"])}">Відгукнутися</button></div>'
            "</article>")


def sort_list(lst):
    far = dt.date(2100, 1, 1)
    return sorted(lst, key=lambda v: (0 if v.get("hot") else 1, (v.get("hr") or 9999) if v.get("hot") else 0, v["_next"] or far))


def grid_html(lst, n=12):
    lst = sort_list(lst)
    if not lst:
        return '<div class="empty">Зараз вакансій у цьому розділі немає. Залиште заявку — підберемо інший варіант.</div>'
    return "".join(card(v) for v in lst[:n])


# ---------- Статистика для текстів ----------
def pct(vals, q):
    vals = sorted(vals)
    return vals[min(len(vals) - 1, max(0, round(q * (len(vals) - 1))))]


def stats(lst):
    s = {"n": len(lst)}
    rs = [v["_rate"] for v in lst if v["_rate"] and v["_rate"]["unit"] == "год"]
    if rs:
        by_cur = {}
        for r in rs:
            by_cur.setdefault(r["cur"], []).append(r)
        c, rr = max(by_cur.items(), key=lambda x: len(x[1]))
        allv = [x for r in rr for x in (r["min"], r["max"])]
        s["rate"] = (pct(allv, .1), pct(allv, .9), c)
    nets = [v["net"] for v in lst if v.get("net") and v["net"][2] == "год"]
    if nets:
        c = max(set(n[3] for n in nets), key=lambda c: sum(1 for n in nets if n[3] == c))
        allv = [x for n in nets if n[3] == c for x in (n[0], n[1])]
        s["net"] = (pct(allv, .1), pct(allv, .9), c)
    us = [v["_uah"] for v in lst if v.get("_uah") and v["_uah"]["unit"] == "міс"]
    nus = [u for u in us if u["net"]]
    pick = nus if len(nus) >= max(3, len(us) // 3) else us
    if pick:
        lo = r_uah(pct([u["min"] for u in pick], .1), "міс")
        hi = r_uah(pct([u["max"] for u in pick], .9), "міс")
        s["uah"] = (lo, hi, pick is nus)
    s["housing"] = sum(1 for v in lst if v["_h"] and v["_h"][0] != "no")
    s["free_housing"] = sum(1 for v in lst if v["_h"] and v["_h"][1] == "Житло безкоштовне")
    s["labor"] = sum(1 for v in lst if v["_c"] and v["_c"]["ok"])
    s["zlec"] = sum(1 for v in lst if v["_c"] and v["_c"]["short"] == "Договір доручення")
    s["stud"] = sum(1 for v in lst if v.get("stud") and v.get("country") == "Польща")
    cities = {}
    for v in lst:
        c = (v.get("city") or "").strip()
        if c and len(c) < 30 and not re.search(r"\d", c):
            cities[c] = cities.get(c, 0) + 1
    s["cities"] = [c for c, _ in sorted(cities.items(), key=lambda x: (-x[1], x[0]))[:6]]
    cos = {}
    for v in lst:
        if v.get("company"):
            cos[v["company"]] = cos.get(v["company"], 0) + 1
    s["companies"] = [c for c, _ in sorted(cos.items(), key=lambda x: (-x[1], x[0]))[:8]]
    countries = {}
    for v in lst:
        countries[v["country"]] = countries.get(v["country"], 0) + 1
    s["countries"] = sorted(countries.items(), key=lambda x: -x[1])
    nx = sorted(v["_next"] for v in lst if v["_next"])
    s["next"] = nx[0] if nx else None
    titles = {}
    for v in lst:
        titles[v["title"]] = titles.get(v["title"], 0) + 1
    s["titles"] = [t for t, _ in sorted(titles.items(), key=lambda x: -x[1])[:6]]
    return s


def rng(t):
    a, b, c = t
    return f"{fmt_r(a)}–{fmt_r(b)} {c}" if a != b else f"{fmt_r(a)} {c}"


def facts_html(s):
    t = []
    if s.get("uah"):
        lo, hi, net = s["uah"]
        t.append(("main", "i-piggy", f"≈ {fmt(lo)}–{fmt(hi)} грн" if hi != lo else f"≈ {fmt(lo)} грн",
                  "на місяць " + ("на руки" if net else "до сплати податків") + " — так зазвичай виходить у наших вакансіях"))
    if s["n"]:
        t.append(("", "i-bld", nvac(s["n"]), f"у {len(s['countries'])} {plural(len(s['countries']), 'країні', 'країнах', 'країнах')} · оновлюємо щодня"))
        t.append(("", "i-home", f"{s['housing']} з {s['n']}", "вакансій із житлом" + (f", у {s['free_housing']} — безкоштовне" if s["free_housing"] else "")))
    if s["next"]:
        t.append(("", "i-cal", dd(s["next"]), "найближчий заїзд"))
    if s["labor"] or s["zlec"]:
        t.append(("", "i-doc", f"{s['labor']} / {s['zlec']}", "трудовий договір / договір доручення"))
    if not t:
        return ""
    return '<div class="facts">' + "".join(
        f'<div class="ft{" ft-main" if k else ""}"><span class="ft-ic"><svg class="i"><use href="#{ic}"/></svg></span><b class="num">{esc(a)}</b><span>{esc(b)}</span></div>'
        for k, ic, a, b in t) + "</div>"


def common_par(s, short=False):
    """Абзац із живими цифрами — робить кожну сторінку унікальною й актуальною."""
    p = []
    if s.get("uah"):
        lo, hi, net = s["uah"]
        d = f" на {RATES['date']}" if RATES.get("date") else ""
        p.append(f"Зазвичай {'на руки' if net else 'до сплати податків'} виходить ≈ {fmt(lo) if lo == hi else fmt(lo) + "–" + fmt(hi)} грн на місяць (за {rate_label()}{d}; зарплату виплачують у валюті країни)"
                 + (f" — це {rng(s['rate'])} за годину брутто" if s.get("rate") else "")
                 + (f", {rng(s['net'])} за годину на руки" if s.get("net") else "") + ".")
    elif s.get("rate"):
        p.append(f"Типова ставка — {rng(s['rate'])} за годину брутто" + (f", на руки зазвичай {rng(s['net'])} за годину" if s.get("net") else "") + ".")
    if s["n"] and not short:  # short — на посадковій житло й договори вже є в таблиці «Коротко в цифрах»
        p.append(f"Житло пропонують у {s['housing']} {plural(s['housing'], 'вакансії', 'вакансіях', 'вакансіях')} з {s['n']}"
                 + (f", з них безкоштовне — у {s['free_housing']}" if s["free_housing"] else "") + ".")
    if (s["labor"] or s["zlec"]) and not short:
        p.append(f"Тип договору вказаний у кожній вакансії: трудовий договір — {s['labor']}, договір доручення (umowa zlecenie) — {s['zlec']}.")
    if s["cities"]:
        p.append("\n\nМіста й селища, де зараз є робота: " + ", ".join(s["cities"]) + ".")
    if s["companies"]:
        p.append("Серед роботодавців — " + ", ".join(s["companies"]) + ".")
    return " ".join(p).replace(" \n\n", "\n\n").strip()


# ---------- Семантичне ядро: посадкові сторінки ----------
def rx(pattern):
    r = re.compile(pattern, re.I)
    return lambda v: bool(r.search(v["_txt"]))


PAGES = [
    {"slug": "robota-v-polshchi", "label": "Робота в Польщі", "country": "Польща",
     "match": lambda v: v["country"] == "Польща",
     "title": "Робота в Польщі для українців: {n} | Вдало",
     "h1": "Робота в Польщі для українців",
     "lead": "Вакансії на складах і заводах Польщі з житлом і офіційним договором. У кожній — підприємство, ставка, години, тип договору й дати заїзду.",
     "desc": "Робота в Польщі для українців: {n}, ставка {rate} брутто/год, житло, umowa zlecenie або трудовий договір. Безкоштовно для кандидатів.",
     "faq": [
         ("Чи потрібен українцю дозвіл на роботу в Польщі?", 'Зі статусом UKR — ні: роботодавець лише подає повідомлення через praca.gov.pl протягом 7 днів від початку роботи. З картою побиту CUKR не потрібне й повідомлення. Іншим іноземцям дозвіл оформлює роботодавець. Докладніше — у статті <a href="/statti/dokumenty-dlia-roboty-v-polshchi/">документи для роботи в Польщі</a>.'),
         ("Яка мінімальна зарплата в Польщі?", 'З 1 січня 2027 року — 4950 zł брутто на місяць і 32,30 zł брутто за годину на договорі доручення. У 2026 році було 4806 zł і 31,40 zł. Скільки це на руки, ми порахували в статті <a href="/statti/minimalna-zarplata-v-polshchi-2027/">мінімальна зарплата в Польщі у 2027 році</a>.'),
         ("Скільки можна отримати на руки на складі в Польщі?", 'Залежить від ставки, кількості годин, договору й віку. Наприклад, на договорі доручення зі ставкою 32,30 zł за 168 годин людина старша за 26 років із поданим PIT-2 отримає близько 4111 zł, а студент до 26 років — усі 5426 zł. Як рахувати — у статті <a href="/statti/skilky-na-ruky-v-polshchi/">скільки грошей на руки в Польщі</a>.'),
         ("Чи потрібно знати польську мову?", 'Для більшості вакансій на складах і виробництві — ні. Якщо мова потрібна, це вказано у вакансії. Що допоможе порозумітися на місці — у статті <a href="/statti/robota-v-polshchi-bez-znannia-movy/">робота в Польщі без знання мови</a>.'),
     ],
     "text": ["Польща — найпопулярніший напрямок для українців, які шукають роботу за кордоном: багато вакансій на складах, у логістиці та на виробництві, де не потрібне знання польської мови й досвід.",
              "Ставка в Польщі вказується брутто — до сплати податків і внесків. Для осіб до 26 років може діяти пільга з податку PIT, а студенти на договорі доручення можуть не сплачувати внески ZUS — умови залежать від договору й документів. Перед виїздом порівнюйте не тільки ставку, а й кількість годин на місяць, вартість житла й тип договору — усе це є в наших вакансіях."]},
    {"slug": "robota-v-lytvi", "label": "Робота в Литві", "country": "Литва",
     "match": lambda v: v["country"] == "Литва",
     "title": "Робота в Литві для українців: {n} | Вдало",
     "h1": "Робота в Литві для українців",
     "lead": "Вакансії в Литві з житлом: виробництво, переробка риби, склади. Ставка, графік і умови проживання — у кожній вакансії.",
     "desc": "Робота в Литві для українців: {n}, зарплата {rate}, житло й офіційне працевлаштування. Підбір безкоштовний.",
     "faq": [
         ("Чи потрібен дозвіл на роботу в Литві з тимчасовим захистом?", 'Ні. З тимчасовим захистом можна працювати без дозволу на роботу — уже після подання заяви на захист. Роботодавець укладає письмовий трудовий договір і повідомляє Sodra щонайменше за робочий день до початку роботи. Докладніше — у статті <a href="/statti/dokumenty-dlia-roboty-v-lytvi/">документи для роботи в Литві</a>.'),
         ("Чи можна працювати в Литві за безвізом?", 'Ні. З 1 вересня 2024 року людина без тимчасового захисту може працювати в Литві лише після отримання посвідки на проживання на підставі роботи — з дня її отримання.'),
         ("До якого числа діє тимчасовий захист у Литві?", 'До 4 березня 2028 року. Посвідки, дійсні до 4 березня 2027 року, треба замінити: подати заяву в MIGRIS і прийти особисто здати біометричні дані. Заміна безкоштовна.'),
         ("Яка мінімальна зарплата в Литві?", 'З 1 січня 2027 року — 1245 € брутто на місяць і 7,61 € за годину. На руки з мінімальної зарплати виходить близько 902 €. У 2026 році було 1153 € і 7,05 €.'),
     ],
     "text": ["У Литві українців найчастіше беруть на виробництво, рибопереробку й склади. Зарплату тут зазвичай вказують за місяць у євро, тож суму легко порівняти з іншими країнами.",
              "Литва входить до ЄС і зони євро, а до кордону з Польщею — кілька годин дороги, тому багато хто поєднує ці два напрямки й обирає вакансію з кращими умовами."]},
    {"slug": "robota-v-chekhii", "label": "Робота в Чехії", "country": "Чехія",
     "match": lambda v: v["country"] == "Чехія",
     "title": "Робота в Чехії для українців: {n} | Вдало",
     "h1": "Робота в Чехії для українців",
     "lead": "Вакансії в Чехії: заводи, склади, виробництво. У кожній — ставка, години, житло та найближчі дати заїзду.",
     "desc": "Робота в Чехії для українців: {n}, ставка {rate}, житло та офіційний договір. Безкоштовний підбір вакансії. +380 66 005 00 60.",
     "faq": [
         ("Чи потрібен дозвіл на роботу в Чехії з тимчасовим захистом?", 'Ні. З чинним тимчасовим захистом можна працювати на будь-якій роботі й змінювати роботодавця без дозволу на роботу. Роботодавець лише реєструє працівника в службі зайнятості до початку роботи. Докладніше — у статті <a href="/statti/dokumenty-dlia-roboty-v-chekhii/">документи для роботи в Чехії</a>.'),
         ("До якого числа діє тимчасовий захист у Чехії?", 'Зараз — до 31 березня 2027 року. Його вирішили продовжити до 31 березня 2028 року: для цього треба зареєструватися онлайн і прийти по нову візу. Дати реєстрації МВС Чехії оголошує на ipc.gov.cz. Як підготуватися — у статті <a href="/statti/prodovzhennia-tymchasovoho-zakhystu-chekhiia/">продовження тимчасового захисту в Чехії</a>.'),
         ("Яка мінімальна зарплата в Чехії у 2027 році?", 'З 1 січня 2027 року — 24 900 Kč на місяць, або 148,30 Kč за годину при 40-годинному робочому тижні. На руки — близько 20 846 Kč. Порівняння з Литвою і Словаччиною — у статті <a href="/statti/minimalna-zarplata-lytva-chekhiia-slovachchyna/">мінімальна зарплата в Литві, Чехії й Словаччині</a>.'),
         ("Чи можна поїхати на роботу в Чехію без тимчасового захисту?", 'Лише з іншим дозволом на проживання й роботу, який оформлюють за загальними правилами для іноземців, — це довше. З 5 серпня 2026 року новий тимчасовий захист не надають чоловікам військового віку, які не підтвердили виконання військових обов’язків в Україні.'),
     ],
     "text": ["Чехія — один із найстабільніших ринків праці в Європі: багато промислових підприємств і складів, які постійно шукають працівників з України.",
              "Ставки в Чехії вказують у кронах (CZK) або євро. Уточнюйте, скільки годин на місяць пропонує роботодавець і скільки коштує житло, — від цього залежить реальна сума на руки."]},
    {"slug": "robota-v-slovachchyni", "label": "Робота в Словаччині", "country": "Словаччина",
     "match": lambda v: v["country"] == "Словаччина",
     "title": "Робота в Словаччині для українців — {n} | Вдало",
     "h1": "Робота в Словаччині для українців",
     "lead": "Вакансії в Словаччині з житлом і офіційним договором. Ставка, графік і дати заїзду — у кожній вакансії.",
     "desc": "Робота в Словаччині для українців: {n}, зарплата {rate}, житло, офіційне працевлаштування. Підбір безкоштовний. +380 66 005 00 60.",
     "faq": [
         ("Чи потрібен дозвіл на роботу в Словаччині з тимчасовим захистом?", 'Ні. З тимчасовим захистом можна працювати без дозволу на роботу — за трудовим договором або угодою про роботу. Роботодавець протягом 7 робочих днів подає інформаційну карту до служби зайнятості. Докладно — у статті <a href="/statti/dokumenty-dlia-roboty-v-slovachchyni/">документи для роботи в Словаччині</a>.'),
         ("До якого числа діє тимчасовий захист у Словаччині?", 'Зараз — до 4 березня 2027 року, Словаччина продовжила його автоматично. ЄС уже продовжив захист до 4 березня 2028 року, і словацький закон передбачає автоматичне продовження слідом за рішенням ЄС — стежте за офіційними повідомленнями МВС Словаччини.'),
         ("Яка мінімальна зарплата в Словаччині?", 'З 1 січня 2027 року — 972 € брутто на місяць, або 5,586 € за годину. У 2026 році було 915 €. Порівняння з Литвою й Чехією — у статті <a href="/statti/minimalna-zarplata-lytva-chekhiia-slovachchyna/">мінімальна зарплата в Литві, Чехії й Словаччині</a>.'),
         ("Чи можна працювати в Словаччині без тимчасового захисту?", 'Так, але потрібен єдиний дозвіл на проживання й роботу. Роботодавець спершу отримує в службі зайнятості підтвердження, що вакансію можна заповнити іноземцем, а ви протягом 180 днів подаєте заяву на дозвіл.'),
     ],
     "text": ["Словаччина межує із Закарпаттям, тому дорога туди коротка й недорога. Найчастіше українців запрошують на автомобільні й промислові заводи.",
              "Зарплату в Словаччині вказують у євро. Ми показуємо ставку, години й умови проживання, щоб ви могли порівняти вакансію з пропозиціями в Польщі чи Чехії."]},
    # ---- міста (сторінка живе, лише поки в агломерації є щонайменше MIN_PAGE вакансій)
    {"slug": "robota-u-vrotslavi", "label": "Вроцлав", "city": "Вроцлав",
     "match": lambda v: v["country"] == "Польща" and bool(re.search(r"wrocław", v.get("city") or "", re.I)),
     "title": "Робота у Вроцлаві для українців: {n} | Вдало",
     "h1": "Робота у Вроцлаві для українців",
     "lead": "Вакансії у Вроцлаві та передмісті — Бєланах Вроцлавських і Kąty Wrocławskie: склади, логістика й виробництво. У кожній — ставка, години, житло й тип договору.",
     "desc": "Робота у Вроцлаві для українців: {n} на складах і виробництві, ставка {rate}. Житло або без нього, офіційний договір. Підбір безкоштовний.",
     "faq": [
         ('Як доїхати до Вроцлава з України?', 'Потягами Укрзалізниці — до Перемишля, а звідти прямими потягами PKP Intercity до станції Wrocław Główny: у розкладі на осінь 2026 року їх кілька щодня, зокрема «Siemiradzki», «Wyspiański» і «Grottger». Розклад і час у дорозі перевіряйте на portalpasazera.pl або intercity.pl. Про кордон і квитки — у статті <a href="/statti/yak-doikhaty-do-polshchi/">як доїхати до роботи в Польщі</a>.'),
         ('Скільки коштує проїзд у Вроцлаві?', 'Разовий квиток MPK Wrocław — 4,60 zł, 30-хвилинний — 4,00 zł. Іменний місячний (30 днів) на всі лінії — 110 zł, або 90 zł із карткою «Nasz Wrocław». У транспорті квитки продають автомати, які приймають лише банківські картки, а разовий квиток діє й на нічних лініях.'),
         ('Чи дають житло до роботи у Вроцлаві?', 'Не завжди. Частина вакансій у Вроцлаві — без проживання, і тоді оренду шукають самостійно. Якщо житло надають, у вакансії вказано його вартість і скільки людей у кімнаті. На що звернути увагу — у статті <a href="/statti/zhytlo-vid-robotodavtsia/">житло від роботодавця</a>.'),
     ],
     "text": ["Вроцлав — столиця Нижньої Сілезії й одне з найбільших міст Польщі. Більшість вакансій для українців тут — на логістичних складах і виробництвах у самому місті та в передмісті: Бєланах Вроцлавських і Kąty Wrocławskie.",
              "Зверніть увагу на житло: частина вакансій у Вроцлаві — без проживання, і тоді оренду доведеться шукати самостійно. Якщо житло надають, у вакансії вказано його вартість. Перед виїздом уточніть, як добиратися з житла до роботи: склади в передмісті часто стоять за межами міста, а зміни починаються рано вранці або ввечері."]},
    {"slug": "robota-v-gdansku", "label": "Гданськ", "city": "Гданськ",
     "match": lambda v: v["country"] == "Польща" and bool(re.search(r"gdań|gdyni|sopot", v.get("city") or "", re.I)),
     "title": "Робота в Гданську й Тримісті: {n} | Вдало",
     "h1": "Робота в Гданську й Тримісті для українців",
     "lead": "Вакансії в Гданську, Гдині та Прущі-Гданському: склади, виробництво, металообробка й переробка риби. Ставка, години й житло — у кожній вакансії.",
     "desc": "Робота в Гданську, Гдині й Тримісті для українців: {n} — склад, виробництво, зварювання. Ставка {rate}, житло. Підбір безкоштовний.",
     "faq": [
         ('Як доїхати до Гданська з України?', 'Прямого потяга з Перемишля чи Холма до Гданська або Гдині в осінньому розкладі PKP Intercity немає, тож їдуть із пересадкою. Маршрут і час у дорозі зручно підібрати на portalpasazera.pl або intercity.pl. Про кордон, квитки й автобуси — у статті <a href="/statti/yak-doikhaty-do-polshchi/">як доїхати до роботи в Польщі</a>.'),
         ('Скільки коштує проїзд у Гданську?', 'Квиток ZTM Gdańsk на 75 хвилин коштує 6 zł, місячний на всі лінії в Гданську — 117 zł. У гданському транспорті можна просто прикласти банківську картку до зчитувача біля дверей (система FALA) — це оплата одного проїзду за повним тарифом. Тарифи Гдині й електричок SKM відрізняються.'),
         ('Чи надають житло на роботі в Тримісті?', 'Часто так, але за окрему плату, яку утримують із зарплати. Суму, кількість людей у кімнаті й дорогу до роботи шукайте у вакансії. Як оцінити такі умови — у статті <a href="/statti/zhytlo-vid-robotodavtsia/">житло від роботодавця</a>.'),
     ],
     "text": ["Тримісто — Гданськ, Гдиня й Сопот — разом із передмістями утворює найбільшу агломерацію на польському узбережжі Балтики. Тут є робота на складах, на виробництві, в металообробці й на переробці риби.",
              "На кваліфікованих посадах — зварювальника, оператора ЧПУ, водія навантажувача з посвідченням UDT — ставки зазвичай вищі, але роботодавець попросить підтвердити досвід. Житло в Тримісті часто надають за окрему плату, яку утримують із зарплати: суму й умови проживання шукайте у вакансії."]},
    {"slug": "robota-v-bydgoshchi", "label": "Бидгощ", "city": "Бидгощ",
     "match": lambda v: v["country"] == "Польща" and bool(re.search(r"bydgoszcz", v.get("city") or "", re.I)),
     "title": "Робота в Бидгощі для українців: {n} | Вдало",
     "h1": "Робота в Бидгощі для українців",
     "lead": "Вакансії в Бидгощі: склади, виробництво пластикових виробів, металообробка й водії навантажувача. У кожній — ставка, години, житло й тип договору.",
     "desc": "Робота в Бидгощі для українців: {n} на складах і виробництві, ставка {rate}. Житло від роботодавця, офіційний договір.",
     "faq": [
         ('Як доїхати до Бидгоща з України?', 'Прямого потяга з Перемишля до Бидгоща в осінньому розкладі PKP Intercity немає. Зазвичай їдуть із пересадкою — маршрут і час у дорозі зручно підібрати на portalpasazera.pl або intercity.pl. Докладніше про дорогу — у статті <a href="/statti/yak-doikhaty-do-polshchi/">як доїхати до роботи в Польщі</a>.'),
         ('Скільки коштує проїзд у Бидгощі?', 'Разовий квиток — 3,80 zł, 60-хвилинний — 4,80 zł. Іменний квиток на 30 днів для денних і нічних ліній у першій зоні — 112 zł. У трамваях і автобусах квиток можна купити безконтактною карткою в пристрої в салоні або в застосунках, наприклад Jakdojade чи SkyCash.'),
         ('Чи дають житло на роботі в Бидгощі?', 'У більшості наших вакансій у Бидгощі житло надає роботодавець — кімнати на 2–4 особи, а плату утримують із зарплати. Постільну білизну часто треба мати свою. Що перевірити перед заїздом — у статті <a href="/statti/zhytlo-vid-robotodavtsia/">житло від роботодавця</a>.'),
     ],
     "text": ["Бидгощ — найбільше місто Куявсько-Поморського воєводства на півночі Польщі. Вакансії для українців тут переважно на складах і виробництвах: пластикові вироби, металообробка, логістика.",
              "У більшості вакансій у Бидгощі житло надає роботодавець — квартири на 2–4 особи в кімнаті, а плату за нього утримують із зарплати. Суму вказано у вакансії. Постільну білизну часто треба мати свою, тож уточніть це перед виїздом."]},
    {"slug": "robota-v-lodzi", "label": "Лодзь", "city": "Лодзь",
     "match": lambda v: v["country"] == "Польща" and bool(re.search(r"łódź|lodz", v.get("city") or "", re.I)),
     "title": "Робота в Лодзі для українців: {n} | Вдало",
     "h1": "Робота в Лодзі для українців",
     "lead": "Вакансії в Лодзі: виробництво деталей і побутової техніки, пакування, водії навантажувача. Ставка, години, житло й тип договору — у кожній вакансії.",
     "desc": "Робота в Лодзі для українців: {n} на виробництві й складах, ставка {rate}. Із житлом або без, офіційний договір. Підбір безкоштовний.",
     "faq": [
         ('Як доїхати до Лодзі з України?', 'З Перемишля до Лодзі (станція Łódź Kaliska) їде прямий потяг PKP Intercity «Przemyślanin». Розклад і час у дорозі перевіряйте на intercity.pl або portalpasazera.pl. Про кордон і квитки — у статті <a href="/statti/yak-doikhaty-do-polshchi/">як доїхати до роботи в Польщі</a>.'),
         ('Скільки коштує проїзд у Лодзі?', 'Квиток MPK Łódź на 20 хвилин — 4,40 zł, на 40 хвилин — 5,60 zł, на 80 хвилин — 6,80 zł; квитки діють і на нічних лініях. Місячна «Migawka» — 140 zł із карткою Karta Łodzianina. Автомати в транспорті приймають безконтактні картки й BLIK, а з 2026 року в застосунках MigAppka і Łódź.pl є оплата за кількість зупинок — не більше 10 zł за поїздку.'),
         ('Чи дають житло на роботі в Лодзі?', 'Частина вакансій у Лодзі — лише для тих, хто має своє житло, частина — з житлом від роботодавця. Умови проживання й вартість указано у вакансії. Що варто знати заздалегідь — у статті <a href="/statti/zhytlo-vid-robotodavtsia/">житло від роботодавця</a>.'),
     ],
     "text": ["Лодзь — одне з найбільших міст Польщі й центр Лодзинського воєводства, у самому центрі країни. Тут багато виробництв і складів: деталі для побутової техніки, пластик, електротехніка, пакування.",
              "Частина вакансій у Лодзі — лише для тих, хто має своє житло, а частина — із житлом від роботодавця. Уважно читайте умови проживання у вакансії й уточнюйте, як добиратися на зміну, особливо якщо вона нічна."]},
    {"slug": "robota-na-skladi", "label": "Робота на складі",
     "match": rx(r"склад|комплектув|пакувальн|логіст|ретрак|навантажувач"),
     "title": "Робота на складі в Польщі та Європі — {n} | Вдало",
     "h1": "Робота на складі за кордоном",
     "lead": "Вакансії працівника складу, комплектувальника й пакувальника в Польщі та інших країнах ЄС. Житло, ставка й дати заїзду — у кожній вакансії.",
     "desc": "Робота на складі в Польщі та Європі: {n} — працівник складу, комплектувальник, пакувальник. Ставка {rate}, житло. Безкоштовно.",
     "faq": [
         ("Чи беруть на склад без досвіду?", 'Так, комплектувальників, пакувальників і сортувальників зазвичай беруть без досвіду й навчають на місці за кілька днів. Досвід або посвідчення потрібні для водія навантажувача. Докладніше — у статті <a href="/statti/robota-na-skladi-v-polshchi/">робота на складі в Польщі</a>.'),
         ("Чи доплачують за нічні зміни на складі в Польщі?", 'На трудовому договорі — так, за законом: 20% мінімальної погодинної ставки за кожну годину між 21:00 і 7:00. На договорі доручення доплата буде, лише якщо її прописано в договорі. Різницю між договорами пояснюємо в статті <a href="/statti/dohovir-doruchennia-chy-trudovyi/">договір доручення чи трудовий</a>.'),
         ("Скільки кілограмів можна піднімати жінці на складі?", 'У Польщі — до 12 кг при постійній роботі й до 20 кг час від часу (не частіше 4 разів на годину). Для чоловіків — 30 і 50 кг відповідно.'),
         ("Коли найкраще шукати роботу на складі?", 'Найбільше вакансій — з жовтня до грудня, перед Black Friday і святами. Частина сезонних договорів закінчується в січні, тож уточнюйте, чи можна залишитися довше.'),
     ],
     "text": ["Робота на складі — найпростіший старт за кордоном: досвід і знання мови зазвичай не потрібні, навчання проводять на місці. Працівник складу комплектує й пакує замовлення, сканує товар, обробляє повернення інтернет-магазинів.",
              "На великих логістичних складах працюють позмінно, часто 160–200 годин на місяць. Якщо маєте посвідчення водія навантажувача (UDT), ставка зазвичай вища."]},
    {"slug": "robota-na-vyrobnytstvi", "label": "Робота на заводі",
     "match": rx(r"виробн|завод|оператор|монтаж|монтер|продукц|лінії|чпу|ливарн|робітник|шліфуваль|верстат"),
     "title": "Робота на заводі в Польщі та Європі — {n} | Вдало",
     "h1": "Робота на заводі та виробництві за кордоном",
     "lead": "Вакансії на заводах і виробництвах Польщі, Литви, Чехії та Словаччини: оператор виробництва, збирання, пакування, контроль якості.",
     "desc": "Робота на заводі за кордоном: {n} — оператор виробництва, працівник на лінії, збирання. Ставка {rate}, житло, офіційний договір.",
     "faq": [
         ("Чи потрібен досвід для роботи на заводі за кордоном?", 'Для більшості вакансій — ні: операторів ліній, пакувальників і працівників на збиранні навчають на місці. Досвід або посвідчення потрібні на окремих посадах, наприклад для водія навантажувача — про це у статті <a href="/statti/udt-vodii-navantazhuvacha/">посвідчення UDT на навантажувач</a>.'),
         ("Чи доплачують за нічні зміни на заводі в Польщі?", 'На трудовому договорі — так, за законом: 20% мінімальної погодинної ставки за кожну годину між 21:00 і 7:00. На договорі доручення доплата буде, лише якщо її прописано в договорі.'),
         ("Скільки на руки на виробництві в Польщі з мінімальною ставкою?", 'У 2027 році мінімальна ставка на договорі доручення — 32,30 zł брутто за годину. За 168 годин людина старша 26 років із PIT-2 отримає близько 4111 zł на руки. Як рахувати — у статті <a href="/statti/skilky-na-ruky-v-polshchi/">скільки на руки в Польщі</a>.'),
         ("Чи можна працювати на заводі без знання мови?", 'Так, на більшості посад на лінії мова не потрібна: завдання показують на місці. Корисні польські слова й поради — у статті <a href="/statti/robota-v-polshchi-bez-znannia-movy/">робота в Польщі без знання мови</a>.'),
     ],
     "text": ["На виробництві українці найчастіше працюють операторами ліній і верстатів, на збиранні деталей, пакуванні та контролі якості. Для більшості вакансій досвід не потрібен — навчають на місці.",
              "Заводи працюють у 2–3 зміни, тому годин на місяць зазвичай багато, а сума за місяць вища. Для автомобільних і електронних заводів іноді потрібна мінімальна технічна підготовка — це вказано у вимогах вакансії."]},
    {"slug": "robota-na-kharchovomu-vyrobnytstvi", "label": "М’ясне й рибне виробництво",
     "match": lambda v: bool(re.search(r"м[’'`]?яс|(?<![а-яіїєґ])риб|лосос|оселед|харчов|кондитер|пекар|хліб|сирн|ковбас|молоч", (v["title"] + " " + (v.get("desc") or "")).lower())),
     "title": "Робота на м’ясному й рибному виробництві за кордоном | Вдало",
     "h1": "Робота на м’ясному та рибному виробництві",
     "lead": "Вакансії на м’ясокомбінатах, рибопереробці, пекарнях і харчових фабриках Європи. Ставка, житло й дати заїзду — у кожній вакансії.",
     "desc": "Робота на м’ясокомбінаті й рибопереробці за кордоном: {n}, ставка {rate}, житло. Без досвіду. Безкоштовно для кандидатів.",
     "faq": [
         ("Чи потрібна санітарна довідка для роботи на харчовому виробництві в Польщі?", 'Так, для робіт, де є ризик передати інфекцію через продукти, потрібен висновок лікаря для санітарно-епідеміологічних цілей (orzeczenie do celów sanitarno-epidemiologicznych). Направляє на огляд і оплачує його роботодавець; якщо проходите огляд самостійно ще до працевлаштування, платите самі.'),
         ("Чи холодно в цехах переробки м’яса й риби?", 'Часто прохолодно. Польські правила BHP вимагають у робочих приміщеннях щонайменше 14°C, але дозволяють виняток, якщо цього не дозволяє технологія, — як у цехах охолодження. Тому теплий робочий одяг видає роботодавець, а за певних умов роботи в постійному холоді він ще й безплатно забезпечує гарячу їжу.'),
         ("Чи беруть на харчове виробництво без досвіду?", 'Так, на пакування, фасування, зважування й маркування зазвичай беруть без досвіду й навчають на місці. Сюди охоче беруть і жінок старшого віку — про варіанти у статті <a href="/statti/robota-dlia-zhinok-50/">робота за кордоном для жінок після 50</a>.'),
         ("Скільки на руки на харчовому виробництві в Польщі?", 'Залежить від ставки, годин і договору. Наприклад, у 2027 році з мінімальною ставкою 32,30 zł за 168 годин на договорі доручення людина старша 26 років із PIT-2 отримає близько 4111 zł на руки. Як рахувати — у статті <a href="/statti/skilky-na-ruky-v-polshchi/">скільки грошей на руки в Польщі</a>.'),
     ],
     "text": ["Харчове виробництво — пакування й фасування м’яса та риби, філетування, зважування й маркування продукції, робота в пекарнях. Тут постійно потрібні люди, а досвід здебільшого не вимагається.",
              "Зважайте на умови: у цехах переробки м’яса й риби прохолодно, робочий одяг видає роботодавець. Для роботи з харчовими продуктами може знадобитися санітарна книжка — менеджер підкаже до виїзду."]},
    {"slug": "vodii-navantazhuvacha", "label": "Водій навантажувача",
     "match": rx(r"навантажувач|ретрак|wózk|udt"),
     "title": "Робота водієм навантажувача: {n} | Вдало",
     "h1": "Робота водієм навантажувача за кордоном",
     "lead": "Вакансії оператора вилкового навантажувача й ретрака на складах і заводах Європи. Ставка вища, ніж у звичайного працівника складу.",
     "desc": "Робота водієм навантажувача в Польщі та Європі: {n}, ставка {rate}, житло. Потрібне посвідчення UDT або аналог.",
     "faq": [
         ("Чи потрібне посвідчення UDT, щоб працювати на навантажувачі в Польщі?", 'Так. Керувати навантажувачем із механічним підйомом у Польщі можна лише з посвідченням UDT (zaświadczenie kwalifikacyjne), виданим після державного іспиту. Сертифікат курсу чи внутрішній дозвіл роботодавця його не замінює.'),
         ("Чи визнають у Польщі українське посвідчення водія навантажувача?", 'Ні. UDT визнає лише кваліфікації з країн ЄС, Європейської економічної зони та Швейцарії. З українським посвідченням треба скласти польський іспит — але досвід роботи на техніці дуже допомагає.'),
         ("Скільки коштує іспит UDT на навантажувач?", 'У 2026 році — 333,88 zł. Посвідчення для звичайних навантажувачів діє 10 років. Покроково про курс, іспит і категорії — у статті <a href="/statti/udt-vodii-navantazhuvacha/">посвідчення UDT на навантажувач</a>.'),
         ("Чи можна почати на складі й отримати UDT уже на місці?", 'Так, курс і іспит UDT можна пройти в Польщі. Частина роботодавців навчає своїх працівників складу й переводить їх на навантажувач — менеджер підкаже, де це можливо. Про роботу на складі — у статті <a href="/statti/robota-na-skladi-v-polshchi/">робота на складі в Польщі</a>.'),
     ],
     "text": ["Водії навантажувачів потрібні на кожному великому складі. Зазвичай роботодавець просить посвідчення на навантажувач (у Польщі — UDT) і досвід роботи, але й платить за це більше.",
              "Якщо українського посвідчення недостатньо, менеджер підкаже, чи можна почати як працівник складу й отримати потрібні права вже на місці."]},
    {"slug": "robota-dlia-zhinok", "label": "Для жінок", "who": "w",
     "match": lambda v: v["_g"] != "m",
     "title": "Робота для жінок за кордоном: {n} | Вдало",
     "h1": "Робота для жінок за кордоном",
     "lead": "Вакансії, куди беруть жінок: пакування, комплектування, легке виробництво, харчові фабрики. Житло й офіційний договір.",
     "desc": "Робота для жінок за кордоном: {n} у Польщі та ЄС — пакувальниця, працівниця складу й виробництва. Ставка {rate}, житло. Безкоштовно.",
     "faq": [
         ("Яку роботу за кордоном найчастіше пропонують жінкам?", 'Найбільше вакансій — на пакуванні й комплектуванні замовлень на складах, на легкому виробництві й харчових фабриках. Досвід і знання мови здебільшого не потрібні.'),
         ("Скільки кілограмів можна піднімати жінці на роботі в Польщі?", 'До 12 кг при постійній роботі й до 20 кг час від часу (не частіше 4 разів на годину). Докладніше про роботу на складі — у статті <a href="/statti/robota-na-skladi-v-polshchi/">робота на складі в Польщі</a>.'),
         ("Чи можна поїхати на роботу з дитиною?", 'Можна, але житло від роботодавця часто розраховане лише на дорослих — уточніть це до виїзду. 800+ у Польщі для громадян України з 2026 року залежить від роботи батьків і навчання дитини в польській школі чи садочку.'),
         ("Що перевірити в житлі перед виїздом?", 'Скільки людей живе в кімнаті, чи кімнати окремі для жінок, скільки коштує житло і як його оплачують — вирахуванням із зарплати чи окремо. Чек-лист — у статті <a href="/statti/zhytlo-vid-robotodavtsia/">житло від роботодавця за кордоном</a>.'),
     ],
     "text": ["Для жінок за кордоном найбільше вакансій на пакуванні, комплектуванні замовлень, легкому виробництві й харчових фабриках. Досвід і знання мови здебільшого не потрібні.",
              "Жінки можуть виїжджати з України без обмежень. Перед поїздкою уточніть, хто живе в кімнаті й скільки людей, — ці деталі є в описі житла кожної вакансії, а решту підкаже менеджер."]},
    {"slug": "robota-dlia-cholovikiv", "label": "Для чоловіків", "who": "m",
     "match": lambda v: v["_g"] != "w",
     "title": "Робота для чоловіків за кордоном: {n} | Вдало",
     "h1": "Робота для чоловіків за кордоном",
     "lead": "Вакансії для чоловіків на складах, заводах і виробництві в Польщі та ЄС. Ставка, житло, тип договору й дати заїзду.",
     "desc": "Робота для чоловіків за кордоном: {n} — склад, завод, навантажувач, виробництво. Ставка {rate}, житло. Безкоштовний підбір.",
     "faq": [
         ("Чи можуть чоловіки виїхати з України на роботу за кордон?", 'Під час воєнного стану чоловіки 18–22 років включно можуть виїжджати з закордонним паспортом і військово-обліковим документом (з 28.08.2025). Чоловікам 23–60 років виїзд можливий лише за наявності законної підстави, визначеної Правилами перетинання кордону.'),
         ("Яку роботу за кордоном найчастіше пропонують чоловікам?", 'Склад і комплектування, заводи й виробничі лінії, металообробку, роботу водієм навантажувача. На важчих ділянках ставки й кількість годин зазвичай вищі.'),
         ("Чи потрібне посвідчення на навантажувач?", 'Для роботи водієм навантажувача в Польщі — так, потрібне посвідчення UDT. Українське автоматично не визнають, але польський іспит можна скласти на місці. Докладніше — у статті <a href="/statti/udt-vodii-navantazhuvacha/">посвідчення UDT на навантажувач</a>.'),
         ("Як доїхати до роботи в Польщі?", 'Потягом Укрзалізниці до Перемишля чи Холма з пересадкою або автобусом до міста роботи. На кордоні працює система EES, тож закладайте запас часу. Маршрути й митні ліміти — у статті <a href="/statti/yak-doikhaty-do-polshchi/">як доїхати до роботи в Польщі</a>.'),
     ],
     "text": ["Для чоловіків за кордоном є робота на складах, заводах, у металообробці, на навантажувачах і важчих ділянках виробництва — там ставки й кількість годин зазвичай вищі.",
              "Під час воєнного стану чоловіки 18–22 років можуть виїжджати з закордонним паспортом і військово-обліковим документом, а чоловіки 23–60 років — лише за наявності законних підстав для перетину кордону. Менеджер підкаже, які вакансії підходять саме вам."]},
    {"slug": "robota-dlia-par", "label": "Для пар", "who": "pair",
     "match": lambda v: v["_g"] == "both",
     "title": "Робота для пар за кордоном: {n} | Вдало",
     "h1": "Робота для пар за кордоном",
     "lead": "Вакансії, куди беруть і жінок, і чоловіків, — щоб поїхати разом. Про спільне проживання підкаже менеджер.",
     "desc": "Робота для сімейних пар за кордоном: {n} у Польщі та ЄС, де беруть і жінок, і чоловіків. Ставка {rate}, житло. Безкоштовно.",
     "faq": [
         ("Чи можна парі жити в одній кімнаті?", 'Часто так, але не в кожній вакансії. Окрему кімнату для пари треба попросити й підтвердити до виїзду, а також з’ясувати, скільки вона коштує. Докладніше — у статті <a href="/statti/robota-dlia-par-za-kordonom/">робота для пар за кордоном</a>.'),
         ("Чи потрібен кожному з пари окремий договір?", 'Так. Кожен працює за власним договором і має власну законну підставу для перебування в країні. У Польщі роботодавець подає повідомлення до служби зайнятості на кожного окремо.'),
         ("Чи поставлять пару на одну зміну?", 'Закон цього не гарантує: графік складає роботодавець. Якщо це важливо, скажіть менеджеру заздалегідь, і ми шукатимемо вакансію з підтвердженим графіком для обох.'),
         ("Скільки може заробити пара в Польщі?", 'Наприклад, у 2027 році двоє людей старших за 26 років на договорі доручення зі ставкою 32,30 zł і 168 годинами на місяць отримають разом близько 8222 zł на руки, до вирахування за житло. Як рахувати — у статті <a href="/statti/skilky-na-ruky-v-polshchi/">скільки грошей на руки в Польщі</a>.'),
     ],
     "text": ["Поїхати на роботу за кордон парою — зручно: спільні витрати на житло й дорогу, підтримка поруч. У цьому розділі — вакансії, куди беруть і жінок, і чоловіків.",
              "Не всі роботодавці можуть поселити пару в окрему кімнату. Напишіть менеджеру, що їдете парою, — ми підберемо вакансію з відповідним житлом."]},
    {"slug": "robota-v-polshchi-dlia-studentiv", "label": "Для студентів",
     "match": lambda v: v["country"] == "Польща" and bool(v.get("stud")),
     "title": "Робота в Польщі для студентів: вакансії та умови | Вдало",
     "h1": "Робота в Польщі для студентів",
     "lead": "Вакансії в Польщі, де можна працювати студентам. Студенти до 26 років на договорі доручення можуть не сплачувати внески ZUS — умови уточнить менеджер.",
     "desc": "Робота в Польщі для студентів: {n}, ставка {rate} брутто/год. Договір доручення, житло, пільги для осіб до 26 років. Безкоштовно.",
     "faq": [
         ("Чи платять студенти до 26 років ZUS у Польщі?", 'На договорі доручення — ні: студенти й учні до 26 років не сплачують внесків ZUS і медичного внеску. Разом із пільгою для молоді брутто дорівнює нетто. Але без внесків немає пенсійного стажу й медичного страхування за цим договором.'),
         ("Що таке пільга для молоді в Польщі?", 'Доходи з трудового договору й договору доручення до 26-річчя звільнені від PIT у межах 85 528 zł на рік. Бути студентом для цього не обов’язково. Пільга не діє, якщо вас оподатковують за 20% ставкою як нерезидента.'),
         ("Скільки на руки отримає студент у 2027 році?", 'Студент до 26 років на договорі доручення з мінімальною ставкою 32,30 zł за 168 годин отримає 5426,40 zł — без утримань. Як рахувати для інших випадків — у статті <a href="/statti/skilky-na-ruky-v-polshchi/">скільки на руки в Польщі</a>.'),
         ("Який документ потрібен, щоб підтвердити статус студента?", 'Документ із навчального закладу — студентський квиток або довідка про навчання. Менеджер підкаже, що саме прийме роботодавець.'),
     ],
     "text": ["Якщо вам менше 26 років і ваш статус студента підтверджено, за договором доручення (umowa zlecenie) можливе звільнення від внесків ZUS — навчання в Україні саме по собі цьому не заважає. Окремо для осіб до 26 років може застосовуватися пільга з податку PIT у межах річного ліміту 85 528 zł; студентом для неї бути не обов’язково. Результат залежить від договору, документів і податкового резидентства, тому точну суму «на руки» менеджер повідомить після перевірки.", "Зверніть увагу: без внесків за цим договором не нараховується пенсійне й медичне страхування.",
              "Потрібен документ про навчання (студентський квиток або довідка). Менеджер підкаже, які документи підійдуть і як оформити статус у роботодавця."]},
]

HOME = {
    "title": "Робота за кордоном для українців: {n} | Вдало",
    "desc": "Робота за кордоном для українців: {n} у Польщі, Литві, Чехії та Словаччині. Ставка, житло, договір і дати заїзду в кожній вакансії.",
    "text": ["«Вдало» допомагає українцям знайти роботу за кордоном: на складах, заводах і харчових виробництвах Польщі, Литви, Чехії та Словаччини. Для кандидатів підбір безкоштовний.",
             "Ми показуємо умови так, щоб їх можна було порівняти ще до виїзду: ставку брутто й приблизну суму на руки, кількість годин, житло, тип договору та найближчі дати заїзду. Список вакансій оновлюється щодня."],
}


def page_live(p, lst):
    """Чи показувати посадкову: країни — завжди, навіть без вакансій (є текст, питання й заявка); решта — від MIN_PAGE."""
    return bool(p.get("country")) or len(lst) >= MIN_PAGE


NO_VAC_DESC = "Документи, зарплати й відповіді на часті питання. Залиште заявку — підберемо варіант. Безкоштовно для кандидатів."


def page_meta(p, s):
    """title і description посадкової; коли вакансій немає — без «0 вакансій»."""
    if not s["n"]:
        return p["h1"] + " | Вдало", p["h1"] + ". " + NO_VAC_DESC
    return fill(p["title"], s), fill(p["desc"], s)


def fill(t, s):
    return t.replace("{n}", nvac(s["n"])).replace("{rate}", rng(s["rate"]) if s.get("rate") else "за домовленістю")


# ---------- Шаблон ----------
def region(src, name, new):
    pat = re.compile(r"(<!--seo:%s-->)(.*?)(<!--/seo:%s-->)" % (name, name), re.S)
    assert pat.search(src), name
    return pat.sub(lambda m: m.group(1) + new + m.group(3), src, count=1)


def get_region(src, name):
    return re.search(r"<!--seo:%s-->(.*?)<!--/seo:%s-->" % (name, name), src, re.S).group(1)


def jsonld(obj):
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def head(title, desc, path, extra_ld=(), page=None, robots=None):
    url = SITE + path
    h = [f"<title>{esc(title)}</title>",
         f'<meta name="description" content="{esc(desc)}">']
    if robots:
        h.append(f'<meta name="robots" content="{robots}">')
    else:
        h.append(f'<link rel="canonical" href="{url}">')
    h += [f'<meta property="og:title" content="{esc(title)}">',
          f'<meta property="og:description" content="{esc(desc)}">',
          f'<meta property="og:url" content="{url}">']
    h += [jsonld(x) for x in extra_ld]
    if page:
        h.append("<script>window.VDALO_PAGE=" + json.dumps(page, ensure_ascii=False) + ";</script>")
    return "\n" + "\n".join(h) + "\n"


def crumbs(items):
    parts = []
    for i, (name, path) in enumerate(items):
        if i:
            parts.append('<span aria-hidden="true">›</span>')
        parts.append(f'<a href="{path}">{esc(name)}</a>' if path and i < len(items) - 1 else f"<span>{esc(name)}</span>")
    return '<nav class="crumbs" aria-label="Навігація">' + "".join(parts) + "</nav>"


def crumbs_ld(items):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": SITE + p} for i, (n, p) in enumerate(items)]}


def links_html(live, current=None):
    a = [f'<a href="/"{" aria-current=\"page\"" if current == "" else ""}>Усі вакансії</a>']
    for p, lst in live:
        a.append(f'<a href="/{p["slug"]}/"{" aria-current=\"page\"" if current == p["slug"] else ""}>{esc(p["label"])} · {len(lst)}</a>')
    return '<div class="links">' + "".join(a) + "</div>"


# статті, які людині потрібні до заявки, — на посадкових країн, професій і груп вони йдуть першими
KEY_ARTICLES = {
    "robota-v-polshchi": ["dokumenty-dlia-roboty-v-polshchi", "skilky-na-ruky-v-polshchi", "dohovir-doruchennia-chy-trudovyi", "zhytlo-vid-robotodavtsia"],
    "robota-v-chekhii": ["dokumenty-dlia-roboty-v-chekhii", "skilky-na-ruky-v-chekhii", "dpp-dpc-v-chekhii", "medychne-strakhuvannia-v-chekhii"],
    "robota-v-lytvi": ["dokumenty-dlia-roboty-v-lytvi", "skilky-na-ruky-v-lytvi", "trudovyi-dohovir-u-lytvi", "medychne-strakhuvannia-v-lytvi", "likarnianyi-v-lytvi"],
    "robota-v-slovachchyni": ["dokumenty-dlia-roboty-v-slovachchyni", "skilky-na-ruky-v-slovachchyni", "trudovyi-dohovir-u-slovachchyni", "likarnianyi-v-slovachchyni", "medychne-strakhuvannia-v-slovachchyni", "nadhodyny-i-nichni-v-slovachchyni"],
    # професії й групи: спершу стаття саме про цю роботу, потім гроші, документи, умови
    "robota-na-skladi": ["robota-na-skladi-v-polshchi", "skilky-na-ruky-v-polshchi", "nichna-zmina-ta-nadhodyny", "medohliad-i-bhp-pered-robotoiu"],
    "robota-na-vyrobnytstvi": ["robota-v-polshchi-bez-znannia-movy", "robota-na-vyrobnytstvi-v-chekhii", "nichna-zmina-ta-nadhodyny", "medohliad-i-bhp-pered-robotoiu"],
    "robota-na-kharchovomu-vyrobnytstvi": ["sanitarna-knyzhka-v-polshchi", "robota-v-polshchi-bez-znannia-movy", "skilky-na-ruky-v-polshchi", "nichna-zmina-ta-nadhodyny"],
    "vodii-navantazhuvacha": ["udt-vodii-navantazhuvacha", "obmin-vodiiskykh-prav-u-polshchi", "robota-na-skladi-v-polshchi", "skilky-na-ruky-v-polshchi"],
    "robota-dlia-zhinok": ["robota-dlia-zhinok-50", "dokumenty-dlia-roboty-v-polshchi", "skilky-na-ruky-v-polshchi", "800-plus-dlia-ukraintsiv-2026"],
    "robota-dlia-cholovikiv": ["vyizd-cholovikiv-18-22-na-robotu", "dokumenty-dlia-roboty-v-polshchi", "robota-na-budivnytstvi-v-polshchi", "udt-vodii-navantazhuvacha"],
    "robota-dlia-par": ["robota-dlia-par-za-kordonom", "zhytlo-vid-robotodavtsia", "umova-naimu-zhytla-v-polshchi", "skilky-na-ruky-v-polshchi"],
    "robota-v-polshchi-dlia-studentiv": ["robota-dlia-studentiv-do-26", "skilky-na-ruky-v-polshchi", "dohovir-doruchennia-chy-trudovyi", "dokumenty-dlia-roboty-v-polshchi"],
}


def page_articles(slug, n=3):
    """Статті для посадкової (slug "" — головна): ключові (KEY_ARTICLES), потім ті, у полі pages яких є ця сторінка."""
    own = [a for a in ARTICLES if slug in a.get("pages", ())]
    # спершу статті, для яких ця сторінка стоїть раніше в pages (головна тема), потім новіші
    own.sort(key=lambda a: (list(a["pages"]).index(slug), -ARTICLES.index(a)))
    key = [a for s in KEY_ARTICLES.get(slug, ()) for a in ARTICLES if a["slug"] == s]
    return key + [a for a in own if a not in key][:n]


def related_articles(a, n=3):
    """Схожі статті: за спільними посадковими (pages), потім найновіші."""
    mine = set(a.get("pages", ()))
    rest = [x for x in ARTICLES if x["slug"] != a["slug"]]
    score = lambda x: (-len(mine & set(x.get("pages", ()))), -ARTICLES.index(x))
    return sorted(rest, key=score)[:n]


# статті про вузьку професію: вакансії добираємо за назвою (slug → шаблон)
ARTICLE_VAC_RX = {"robota-elektrykom-u-polshchi-sep": r"електрик|електромонт",
                  "robota-na-budivnytstvi-v-polshchi": r"будів|будма|зварюв|зварник|електрик|електромонт|маляр|монтер"}
ARTICLE_COUNTRY = {"polshcha": "Польща", "chekhiia": "Чехія", "lytva": "Литва", "slovachchyna": "Словаччина"}


# поле "vac" статті: умови вакансій, про які в ній ідеться (ключ → фільтр і заголовок блоку)
ARTICLE_VAC_KINDS = {
    "labor": (lambda v: contract_kind(v) == "labor", "Вакансії з трудовим договором"),
    "zlec": (lambda v: contract_kind(v) == "zlec", "Вакансії за договором доручення"),
    "temp": (lambda v: re.search(r"tymczas|тимчас", v.get("contract") or "", re.I), "Вакансії з тимчасовим трудовим договором"),
    "night": (lambda v: v.get("night") == "Так" and contract_kind(v) == "labor", "Вакансії з нічними змінами й трудовим договором"),
}


def article_vacs(a, items, live, n=4):
    """До n вакансій за темою статті + заголовок і посилання на решту: (список, h2, (адреса, підпис)).
    Країна статті — завжди; професія чи група — якщо посадкова стоїть у pages першою. Одна компанія — одна картка."""
    country = ARTICLE_COUNTRY.get(article_group(a))
    pages = {p["slug"]: (p, lst) for p, lst in live}
    first = (a.get("pages") or [""])[0]
    if first not in pages or (country and pages[first][0].get("country") not in (None, country)):
        first = next((p["slug"] for p, _ in live if country and p.get("country") == country), "")
    pool = pages[first][1] if first else items
    if country:
        pool = [v for v in pool if v["country"] == country]
    rx_ = ARTICLE_VAC_RX.get(a["slug"])
    if rx_:
        pool = [v for v in pool if re.search(rx_, v["title"].lower())] or pool
    title = "Вакансії за темою статті"
    if a.get("vac"):  # спершу на посадковій статті, потім по всій країні; менше двох — без фільтра
        ok, h2 = ARTICLE_VAC_KINDS[a["vac"]]
        fit = [v for v in pool if ok(v)]
        if len(fit) < 2:
            fit = [v for v in items if ok(v) and (not country or v["country"] == country)]
        if len(fit) >= 2:
            pool, title = fit, h2
    out, rest, seen = [], [], set()
    for v in sort_list(pool):
        co = (v.get("company") or v["id"]).lower()
        (rest if co in seen else out).append(v)
        seen.add(co)
    out = (out + rest)[:n]
    if not out:  # у країні статті зараз немає вакансій — показуємо гарячі без прив’язки до теми
        return sort_list(items)[:n], "Вакансії, відкриті зараз", ("/#vacancies", "Усі вакансії")
    if first:
        return out, title, (f"/{first}/", pages[first][0]["label"])
    return out, "Вакансії, відкриті зараз", ("/#vacancies", "Усі вакансії")


def article_foot(a, live):
    """Підвал сторінки статті: напрямки, статті того самого розділу й сторінки компанії (повний список статей — на /statti/)."""
    near = related_articles(a, len(ARTICLES))
    near = [x for x in near if article_group(x) == article_group(a)][3:9]
    arts = '<div class="links" style="margin-top:6px">' + "".join(f'<a href="/statti/{x["slug"]}/">{esc(x["h1"])}</a>' for x in near) + '<a href="/statti/">Усі статті</a><a href="/statystyka/">Статистика ставок у вакансіях</a><a href="/kalkulator-zarplaty/">Калькулятор: скільки на руки</a></div>'
    sec = '<b style="display:block;margin-top:16px">Про компанію</b><div class="links" style="margin-top:6px">' + "".join(f'<a href="{SEC.PAGES[k]["path"]}">{esc(SEC.PAGES[k]["label"])}</a>' for k in SEC.ORDER + ["privacy"]) + "</div>"
    return ('\n  <div class="flinks"><b>Робота за кордоном</b>' + links_html(live).replace('class="links"', 'class="links" style="margin-top:6px"')
            + '<b style="display:block;margin-top:16px">Ще за цією темою</b>' + arts + sec + "</div>\n  ")


def text_section(h2, paras, s, live, current, arts=()):
    body = "".join(f"<p>{esc(q.strip())}</p>" for p in paras if p for q in p.split("\n\n") if q.strip())
    fx = facts_html(s) if s else ""
    ah = ('<h3 style="margin-top:26px">Корисні статті</h3><div class="links">'
          + "".join(f'<a href="/statti/{a["slug"]}/">{esc(a["h1"])}</a>' for a in arts)
          + '<a href="/statystyka/">Статистика ставок у вакансіях</a><a href="/kalkulator-zarplaty/">Калькулятор: скільки на руки</a></div>') if arts else ""
    return ('\n  <section id="umovy" aria-labelledby="seo-h"><div class="seo">'
            f'<div class="seo-grid{" has-f" if fx else ""}"><div class="seo-txt"><h2 id="seo-h">{esc(h2)}</h2>{body}</div>{fx}</div>'
            + ah
            + f'<h3 style="margin-top:26px">Інші напрямки</h3>{links_html(live, current)}'
            "</div></section>\n  ")


def landing_faq(p):
    """Блок «Часті питання» на посадковій (поле faq) + FAQPage-розмітка."""
    qa = p.get("faq") or []
    if not qa:
        return "", None
    h = ('\n  <section id="faq" aria-labelledby="faq-h">\n    <div class="sec-head"><div><h2 id="faq-h">Часті питання: ' + esc(p["label"]) + '</h2></div>'
         '<a class="sec-more" href="/pytannia/">Усі питання<svg class="i"><use href="#i-chev"/></svg></a></div>\n    <div class="faq">\n'
         + "".join(f"      <details><summary>{esc(q)}</summary><p>{a}</p></details>\n" for q, a in qa)
         + "    </div>\n  </section>\n  ")
    ld = {"@context": "https://schema.org", "@type": "FAQPage",
          "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": re.sub(r"<[^>]+>", "", a)}} for q, a in qa]}
    return h, ld


def foot_links(live):
    arts = '<div class="links" style="margin-top:6px"><a href="/statti/">Усі статті</a><a href="/statystyka/">Статистика ставок у вакансіях</a><a href="/kalkulator-zarplaty/">Калькулятор: скільки на руки</a>' + "".join(f'<a href="/statti/{a["slug"]}/">{esc(a["h1"])}</a>' for a in ARTICLES) + "</div>"
    sec = '<b style="display:block;margin-top:16px">Про компанію</b><div class="links" style="margin-top:6px">' + "".join(f'<a href="{SEC.PAGES[k]["path"]}">{esc(SEC.PAGES[k]["label"])}</a>' for k in SEC.ORDER + ["privacy"]) + "</div>"
    return ('\n  <div class="flinks"><b>Робота за кордоном</b>' + links_html(live).replace('class="links"', 'class="links" style="margin-top:6px"')
            + '<b style="display:block;margin-top:16px">Корисні статті</b>' + arts + sec + "</div>\n  ")


def h1_block(h1, lead):
    return f"\n      <h1>{esc(h1)}</h1>\n      <p class=\"lead\">{esc(lead)}</p>\n      "


def page_nav(has_faq, has_nums=False):
    """Навігація «На сторінці» для посадкових: якорі на вакансії, умови (текст), як це працює, FAQ і заявку.
    Один рядок-чипи під lead (на телефоні — горизонтальна прокрутка), тож не дублює колонку вакансій."""
    items = [("vacancies", "Вакансії")] + ([("tsyfry", "Цифри")] if has_nums else []) + [("umovy", "Умови й поради"), ("how", "Як це працює")]
    if has_faq:
        items.append(("faq", "Часті питання"))
    items.append(("apply", "Залишити заявку"))
    return ('<nav class="page-toc" aria-label="На сторінці"><b>На сторінці:</b>'
            + "".join(f'<a href="#{i}">{esc(t)}</a>' for i, t in items) + "</nav>\n      ")


# «Вдало» у структурованих даних: один @id на всіх сторінках. Повний опис (ORG) — на головній, «Про нас» і «Контактах»,
# в інших місцях — ORG_REF з тим самим @id. sameAs додавати лише для підтверджених офіційних сторінок, які є й видимими посиланнями.
ORG_ID = SITE + "/#organization"
ORG_LOGO = {"@type": "ImageObject", "url": SITE + "/img/app/icon-512.png", "width": 512, "height": 512}
ORG_REF = {"@type": "Organization", "@id": ORG_ID, "name": "Вдало", "url": SITE + "/", "logo": ORG_LOGO}
ORG = {"@context": "https://schema.org", "@type": "EmploymentAgency", "@id": ORG_ID, "name": "Вдало", "alternateName": "Vdalo", "url": SITE + "/",
       "logo": ORG_LOGO, "image": SITE + "/og.png", "telephone": "+380660050060", "email": "info@vdalo-robota.com.ua", "areaServed": "UA",
       "address": {"@type": "PostalAddress", "streetAddress": "вул. Джона Маккейна, 7, офіс 169", "addressLocality": "Київ", "addressCountry": "UA"},
       "openingHoursSpecification": {"@type": "OpeningHoursSpecification", "opens": "10:00", "closes": "17:00",
                                     "dayOfWeek": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]},
       "description": "Підбір роботи для українців у Польщі, Литві, Чехії та Словаччині. Безкоштовно для кандидатів."}


# ---------- Сторінка вакансії ----------
def vac_rows(v):
    c = v["_c"]
    rows = [("Місто", ", ".join(x for x in (v.get("city"), v.get("country")) if x) if v.get("city") else None), ("Для кого", v.get("who")), ("Годин на місяць", v.get("hours")), ("Графік", v.get("schedule")), ("Нічні зміни", v.get("night")),
            ("Житло", v.get("housing")), ("Доплата за власне житло", v.get("own")), ("Харчування", v.get("food")), ("Доїзд до роботи", v.get("transport")),
            ("Договір", {"html": esc(c["full"]) + (f"<small>{esc(c['note'])}</small>" if c["note"] else "")} if c else None),
            ("Вимоги", v.get("req")), ("Бонуси", v.get("perks")), ("Дати заїзду", v.get("trips"))]
    return [(k, x) for k, x in rows if x]


def vac_msg(v):
    return (f"Вітаю! Мене цікавить вакансія №{v['id']} «{v['title']}»" + (f" у компанії {v['company']}" if v.get("company") else "")
            + f" ({v['country']}" + (f", {v['city']}" if v.get("city") else "") + "). Підкажіть, будь ласка, деталі.")


def kw_html(v):
    kw = vac_keywords(v)
    rows = "".join(f'<div class="kw-row"><span class="kw-l">{lab}</span><span class="kw-w">{esc(", ".join(kw[l]))}</span></div>' for l, lab in KW_LANGS if kw[l])
    return f'<div class="kw"><b>Ключові слова</b>{rows}</div>' if rows else ""


def vac_detail(v, back):
    from urllib.parse import quote
    msg = vac_msg(v)
    dl = "".join(f"<dt>{k}</dt><dd>{x['html'] if isinstance(x, dict) else esc(x)}</dd>" for k, x in vac_rows(v))
    note = ("Точна сума на руки залежить від вашого податкового статусу — менеджер пояснить." if v.get("net")
            else "Брутто — це сума до сплати податків. На руки зазвичай приблизно на 15–30% менше — точну суму підкаже менеджер.")
    stud = stud_html(v, True)
    return (crumbs([("Головна", "/"), (back[0], back[1]), (v["title"], "")])
            + '\n  <section class="vpage" id="hero">'
            '<article class="vbox">'
            f'<div class="vac-top">{flag(v["_cc"])}<span class="loc">{loc(v)}</span>{"<span class=\"badge\">Гаряча</span>" if v.get("hot") else ""}</div>'
            f'<h1>{esc(v["title"])}' + (f" — {esc(v['city'])}" if v.get("city") and len(v["city"]) < 30 else "") + "</h1>"
            + (f'<p class="co-line" style="margin-top:10px"><svg class="i"><use href="#i-bld"/></svg>{esc(v["company"])}</p>' if v.get("company") else "")
            + f'<div class="m-pay">{(money_html(v) + "<div class=\"m-break\">") if v.get("_uah") else "<div>"}{pay_html(v)}{est_html(v)}{net_html(v)}</div>{rate_note(v)}{stud}<p class="m-note">{note}</p>{calc_link(v)}</div>'
            + f'<div style="margin-top:14px">{tags_html(v)}</div>'
            + (f'<p class="m-desc">{esc(v["desc"])}</p>' if v.get("desc") else "")
            + (f'<div class="m-about"><b><svg class="i"><use href="#i-bld"/></svg>{"Про компанію " + esc(v["company"]) if v.get("company") else "Про компанію"}</b><p>{esc(v["about"])}</p></div>' if v.get("about") else "")
            + f'<dl class="m-dl">{dl}</dl>'
            + kw_html(v)
            + f'<div class="m-foot"><span>Вакансія №{esc(v["id"])} · актуальна на {TODAY.strftime("%d.%m.%Y")}</span><button class="linkbtn" type="button" data-share="{esc(v["id"])}">Скопіювати посилання</button></div>'
            "</article>"
            '<aside class="side">'
            "<h2>Відгукнутися на вакансію</h2>"
            '<p style="color:var(--muted)">Безкоштовно для кандидатів. Залиште заявку або напишіть нам — текст повідомлення вже готовий.</p>'
            f'<button class="btn wide" type="button" data-apply="{esc(v["id"])}">Залишити заявку</button>'
            '<div class="send-row">'
            f'<a class="msgr" href="https://wa.me/{PHONE_WA}?text={quote(msg)}" data-ch="whatsapp"><span class="dot wa"></span>WhatsApp</a>'
            f'<a class="msgr" href="{TG}" data-ch="telegram" data-copytext="{esc(msg)}"><span class="dot tg"></span>Telegram</a>'
            f'<a class="msgr" href="{VIBER}" data-ch="viber" data-copytext="{esc(msg)}"><span class="dot vb"></span>Viber</a>'
            "</div>"
            '<a class="btn ghost wide" href="tel:+380660050060" data-ch="phone">Подзвонити: +380 66 005 00 60</a>'
            "</aside>"
            "</section>"
            # на телефоні кнопка заявки завжди під рукою (форма в кінці довгої сторінки)
            '<style>.m-sticky{display:none}@media (max-width:899px){.m-sticky{display:block;position:fixed;left:12px;right:84px;bottom:calc(14px + env(safe-area-inset-bottom));z-index:50}'
            '.m-sticky .btn{width:100%;box-shadow:0 8px 24px rgba(16,24,40,.22)}body{padding-bottom:76px}}</style>'
            f'<div class="m-sticky"><button class="btn" type="button" data-apply="{esc(v["id"])}">Залишити заявку — 1 хвилина</button></div>\n  ')


# ---------- Сторінка вакансії → статті за її умовами ----------
# країна → (про гроші, {вид договору: стаття}); "" — якщо вид договору не вказано
VAC_ARTICLES = {
    "Польща": ("skilky-na-ruky-v-polshchi", {"zlec": "dohovir-doruchennia-chy-trudovyi", "temp": "robota-cherez-ahentsiiu-tymchasovoi-pratsi",
                                              "labor": "vyprobuvalnyi-termin-v-polshchi", "": "dokumenty-dlia-roboty-v-polshchi"}),
    "Литва": ("skilky-na-ruky-v-lytvi", {"": "trudovyi-dohovir-u-lytvi"}),
    "Чехія": ("skilky-na-ruky-v-chekhii", {"temp": "yak-perevirytu-ahentsiiu-v-chekhii", "": "dokumenty-dlia-roboty-v-chekhii"}),
    "Словаччина": ("skilky-na-ruky-v-slovachchyni", {"temp": "yak-perevirytu-ahentsiiu-v-slovachchyni", "": "trudovyi-dohovir-u-slovachchyni"}),
}
# особливість вакансії (перша, що підійшла) → стаття; країна None — для всіх країн
VAC_ARTICLE_RULES = [
    ("Польща", lambda v: re.search(r"навантажувач|погрузчик|wózk", v["title"], re.I), "udt-vodii-navantazhuvacha"),
    ("Польща", lambda v: re.search(r"електрик|електромонт", v["title"], re.I), "robota-elektrykom-u-polshchi-sep"),
    ("Польща", lambda v: re.search(r"будів|зварюв|зварник|електрик|маляр|монтер", v["title"], re.I), "robota-na-budivnytstvi-v-polshchi"),
    ("Польща", lambda v: v.get("night") == "Так", "nichna-zmina-ta-nadhodyny"),
    ("Чехія", lambda v: v.get("night") == "Так", "nadhodyny-i-nichni-v-chekhii"),
    ("Словаччина", lambda v: v.get("night") == "Так", "nadhodyny-i-nichni-v-slovachchyni"),
    ("Литва", lambda v: True, "likarnianyi-v-lytvi"),
    ("Словаччина", lambda v: True, "medychne-strakhuvannia-v-slovachchyni"),
    (None, lambda v: v.get("_h"), "zhytlo-vid-robotodavtsia"),
    ("Польща", lambda v: True, "pershyi-tyzhden-na-roboti"),
    ("Чехія", lambda v: True, "robota-na-vyrobnytstvi-v-chekhii"),
]
VAC_PAGE_VER = "3"  # збільшити, коли змінюється вміст усіх сторінок вакансій: оновить lastmod у sitemap.xml, отже й IndexNow


def vac_articles(v):
    """Три статті під умови вакансії: договір, особливість (навантажувач, нічні, житло…), гроші."""
    if v["country"] not in VAC_ARTICLES:
        return []
    money, kinds = VAC_ARTICLES[v["country"]]
    kind = contract_kind(v)
    if kind == "labor" and re.search(r"tymczas|тимчас", v.get("contract") or "", re.I):
        kind = "temp"
    feat = next((s for c, ok, s in VAC_ARTICLE_RULES if c in (None, v["country"]) and ok(v)), None)
    by = {a["slug"]: a for a in ARTICLES}
    return [by[s] for s in dict.fromkeys([kinds.get(kind, kinds[""]), feat, money]) if s in by]


def vac_articles_html(v):
    arts = vac_articles(v)
    if not arts:
        return ""
    return ('\n  <section id="porady" aria-labelledby="por-h"><div class="sec-head"><div><h2 id="por-h">Що прочитати перед виїздом</h2>'
            '<p>Статті за умовами цієї вакансії: договір, робота й гроші.</p></div></div>'
            '<div class="alist">' + "".join(article_card(a) for a in arts) + "</div></section>\n  ")


def city_ok(c):
    return bool(c) and len(c) < 40 and not re.search(r"\d|км|район|біля|околиц", c, re.I)


def job_ld(v, posted):
    desc_parts = [f"<p>{esc(v.get('desc') or v['title'])}</p>"]
    if v.get("about"):
        desc_parts.append(f"<p>{esc(v['about'])}</p>")
    desc_parts.append("<ul>" + "".join(f"<li>{k}: {esc(x if not isinstance(x, dict) else v['_c']['full'])}</li>" for k, x in [("Зарплата", v["salary"])] + vac_rows(v)) + "</ul>")
    addr = {"@type": "PostalAddress", "addressCountry": v["_cc"]}
    if city_ok(v.get("city")):
        addr["addressLocality"] = v["city"]
    o = {"@context": "https://schema.org", "@type": "JobPosting",
         "title": v["title"], "description": "".join(desc_parts),
         "datePosted": posted,
         "hiringOrganization": {"@type": "Organization", "name": v["company"]} if v.get("company") else {"@type": "Organization", "name": "confidential"},
         "jobLocation": {"@type": "Place", "address": addr},
         "employmentType": ["FULL_TIME", "TEMPORARY"] if v["_c"] and "Тимчасовий" in v["_c"]["full"] else "FULL_TIME",
         "identifier": {"@type": "PropertyValue", "name": "Вдало", "value": v["id"]},
         "directApply": True,
         "url": SITE + vurl(v)}
    r = v["_rate"]
    if r:
        val = {"@type": "QuantitativeValue", "unitText": "HOUR" if r["unit"] == "год" else "MONTH"}
        if r["min"] != r["max"]:
            val.update(minValue=r["min"], maxValue=r["max"])
        else:
            val["value"] = r["min"]
        o["baseSalary"] = {"@type": "MonetaryAmount", "currency": r["cur"], "value": val}
    if v.get("hours"):
        o["workHours"] = f"{v['hours']} год на місяць"
    return o


def vac_desc(v):
    bits = []
    r = v["_rate"]
    if r:
        bits.append(f"{fmt_r(r['min'])}{'–' + fmt_r(r['max']) if r['max'] != r['min'] else ''} {r['cur']}/{'год' if r['unit'] == 'год' else 'міс'} брутто")
    if v["_h"]:
        bits.append(v["_h"][1].lower())
    if v["_c"]:
        bits.append(v["_c"]["short"].lower())
    if v.get("hours"):
        bits.append(f"{v['hours']} год/міс")
    if v["_next"]:
        bits.append(f"заїзд {dd(v['_next'])}")
    head_ = f"{v['title']}" + (f" у {v['company']}" if v.get("company") else "") + f", {v['country']}" + (f", {v['city']}" if city_ok(v.get("city")) else "")
    d = head_ + ": " + ", ".join(bits) + ". Безкоштовно для кандидатів."
    return d if len(d) <= 300 else d[:297] + "…"


# ---------- Збирання ----------
WRITTEN = []


NAV_LIVE = []


def nav_html(path):
    """Верхнє меню: «Вакансії» з підменю (країни / вид роботи) + сторінки розділів."""
    ch = '<svg class="i"><use href="#i-chev"/></svg>'
    cur = lambda c: ' aria-current="page"' if c else ""
    land = {f"/{p['slug']}/" for p, _ in NAV_LIVE}
    vcur = path.startswith("/vakansii/") or path in land
    col = lambda lst, lab: f"<div><b>{lab}</b>" + "".join(
        f'<a href="/{p["slug"]}/"{cur(path == "/" + p["slug"] + "/")}>{esc(p["country"] if p.get("country") else p["label"])}<small>{len(l)}</small></a>' for p, l in lst) + "</div>"
    cs = [x for x in NAV_LIVE if x[0].get("country")]
    ts = [x for x in NAV_LIVE if x[0].get("city")]
    ks = [x for x in NAV_LIVE if not x[0].get("country") and not x[0].get("city")]
    dd = (f'<div class="dd"><button class="dd-btn" type="button" aria-expanded="false" aria-haspopup="true"{cur(vcur)}>Вакансії{ch}</button>'
          f'<div class="dd-menu"><div class="dd-box">{col(cs, "За країною")}{col(ks, "За видом роботи")}{col(ts, "Міста") if ts else ""}'
          f'<a class="dd-all" href="/#vacancies">Усі вакансії{ch}</a></div></div></div>')
    P = SEC.PAGES
    links = [(P[k]["path"], P[k]["label"]) for k in ("how", "friend", "faq")] + [("/statti/", "Статті")] + [(P[k]["path"], P[k]["label"]) for k in ("about", "contacts")]
    top = [x for x in links if x[0] != P["faq"]["path"]] + [(P["employers"]["path"], P["employers"]["label"])]
    nav = "\n      " + dd + "".join(f'\n      <a href="{h}"{cur(path == h or (h == "/statti/" and path.startswith("/statti/")))}>{esc(t)}</a>' for h, t in top) + "\n    "
    links = links + [(P["employers"]["path"], P["employers"]["label"]), (P["cabinet"]["path"], P["cabinet"]["label"])]
    chips = lambda lst: '<div class="mn-chips">' + "".join(f'<a href="/{p["slug"]}/">{esc(p["country"] if p.get("country") else p["label"])}<small>{len(l)}</small></a>' for p, l in lst) + "</div>"
    mn = ('<div class="mn-main"><a href="/#vacancies">Усі вакансії</a>' + "".join(f'<a href="{h}">{esc(t)}</a>' for h, t in links) + "</div>"
          + "<b>Вакансії за країною</b>" + chips(cs) + "<b>За видом роботи</b>" + chips(ks) + ("<b>Міста</b>" + chips(ts) if ts else "")
          + '<div class="mn-cta"><a class="btn wide" href="#apply">Залишити заявку</a><a class="btn ghost wide" href="tel:+380660050060" data-ch="phone">Подзвонити: +380 66 005 00 60</a></div>')
    return nav, mn


def write(path, text):
    WRITTEN.append(path)
    if NAV_LIVE and "<!--seo:nav-->" in text:
        nav, mn = nav_html(path if path != "index.html" else "/")
        text = region(region(text, "nav", nav), "mnav", mn)
    full = os.path.join(ROOT, path.strip("/"), "index.html") if path.endswith("/") and path != "/" else os.path.join(ROOT, path.strip("/") or "index.html")
    os.makedirs(os.path.dirname(full), exist_ok=True)
    # посадкова міста чи професії існує, лише поки в ній ≥ MIN_PAGE вакансій: посилання на відсутню ведемо на головну зі списком вакансій, а не на 404
    if NAV_LIVE:
        dead = {p["slug"] for p in PAGES} - {p["slug"] for p, _ in NAV_LIVE}
        text = re.sub(r'href="/([a-z0-9-]+)/"', lambda m: 'href="/"' if m.group(1) in dead else m.group(0), text)
    with open(full, "w", encoding="utf-8") as f:
        f.write(text)


def _get_json(url):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 vdalo-build"})
    return json.load(urllib.request.urlopen(req, timeout=20))


def bank_rates():
    """Середній банківський курс (грн за 1 PLN/EUR/CZK): середнє між купівлею й продажем у банках.
    Monobank — EUR, PLN, CZK; ПриватБанк (безготівковий) — EUR. Якщо банки недоступні — None."""
    iso = {978: "EUR", 985: "PLN", 203: "CZK"}
    got = {"EUR": [], "PLN": [], "CZK": []}
    try:
        for x in _get_json("https://api.monobank.ua/bank/currency"):
            c = iso.get(x.get("currencyCodeA"))
            if c and x.get("currencyCodeB") == 980:
                if x.get("rateBuy") and x.get("rateSell"):
                    got[c].append((float(x["rateBuy"]) + float(x["rateSell"])) / 2)
                elif x.get("rateCross"):
                    got[c].append(float(x["rateCross"]))
    except Exception as e:  # noqa: BLE001
        print("Monobank rates unavailable:", e)
    try:
        for x in _get_json("https://api.privatbank.ua/p24api/pubinfo?exchange&coursid=11"):
            c = x.get("ccy")
            if c in got and x.get("base_ccy") == "UAH" and x.get("buy") and x.get("sale"):
                got[c].append((float(x["buy"]) + float(x["sale"])) / 2)
    except Exception as e:  # noqa: BLE001
        print("PrivatBank rates unavailable:", e)
    if not all(got[c] for c in got):
        return None
    r = {c: round(sum(v) / len(v), 4) for c, v in got.items()}
    r["date"] = TODAY.strftime("%d.%m.%Y")
    r["src"] = "bank"
    return r


def fetch_rates():
    """Курс для перерахунку в гривні: середній банківський; якщо банки недоступні — НБУ."""
    r = bank_rates()
    if r:
        return r
    try:
        rows = _get_json("https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?json")
        r = {x["cc"]: round(float(x["rate"]), 4) for x in rows if x.get("cc") in ("PLN", "EUR", "CZK")}
        if len(r) == 3:
            r["date"] = next(x["exchangedate"] for x in rows if x.get("cc") == "PLN")
            r["src"] = "nbu"
            return r
    except Exception as e:  # noqa: BLE001
        print("NBU rates unavailable:", e)
    return None


def rate_label():
    return "середнім банківським курсом" if RATES.get("src") == "bank" else "курсом НБУ"


# групи на сторінці /statti/: (id-якір, заголовок); стаття може задати поле "group" явно
ARTICLE_GROUPS = [("polshcha", "Робота в Польщі"), ("chekhiia", "Робота в Чехії"), ("lytva", "Робота в Литві"),
                  ("slovachchyna", "Робота в Словаччині"), ("doroha", "Дорога, житло й безпека")]
GENERAL_ARTICLES = {"yak-ne-potrapyty-do-shakhraiv", "shcho-vziaty-v-dorohu", "zhytlo-vid-robotodavtsia",
                    "robota-dlia-par-za-kordonom", "vyizd-cholovikiv-18-22-na-robotu", "yak-perevirytu-ahentsiiu-kraz",
                    "minimalna-zarplata-lytva-chekhiia-slovachchyna"}


def article_group(a):
    if a.get("group"):
        return a["group"]
    s = a["slug"]
    if s in GENERAL_ARTICLES:
        return "doroha"
    for key, g in (("chekh", "chekhiia"), ("lytv", "lytva"), ("slovach", "slovachchyna")):
        if key in s:
            return g
    first = (a.get("pages") or [""])[0]
    return {"robota-v-chekhii": "chekhiia", "robota-v-lytvi": "lytva", "robota-v-slovachchyni": "slovachchyna"}.get(first, "polshcha")


def statti_hub_html():
    """Сторінка /statti/: навігація-якорі + розділи за країнами (h2), картки статей (h3)."""
    groups = [(gid, name, [a for a in ARTICLES if article_group(a) == gid]) for gid, name in ARTICLE_GROUPS]
    groups = [g for g in groups if g[2]]
    nav = '<nav class="atoc" aria-label="Розділи статей">' + "".join(
        f'<a href="#{gid}">{esc(name)} · {len(lst)}</a>' for gid, name, lst in groups) + "</nav>"
    secs = "".join(f'<section class="agroup" id="{gid}"><h2>{esc(name)}</h2><div class="alist">'
                   + "".join(article_card(a, "h3") for a in lst) + "</div></section>"
                   for gid, name, lst in groups)
    return nav + secs


def statti_list_ld(path):
    return {"@context": "https://schema.org", "@type": "CollectionPage", "name": "Статті про роботу за кордоном",
            "url": SITE + path, "inLanguage": "uk",
            "mainEntity": {"@type": "ItemList", "numberOfItems": len(ARTICLES), "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "url": f"{SITE}/statti/{a['slug']}/", "name": a["h1"]}
                for i, a in enumerate(ARTICLES)]}}


def article_card(a, tag="h3"):
    return (f'<a class="acard" href="/statti/{a["slug"]}/"><{tag}>{esc(a["h1"])}</{tag}>'
            f'<p>{esc(a["lead"])}</p><span>Читати · {esc(a["read"])}</span></a>')


TRANSLIT = dict(zip("абвгґдеєжзиіїйклмнопрстуфхцчшщьюяёыэъ",
                    ["a", "b", "v", "h", "g", "d", "e", "ie", "zh", "z", "y", "i", "i", "i", "k", "l", "m", "n", "o", "p", "r", "s",
                     "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "iu", "ia", "e", "y", "e", ""]))


def anchor_id(text, used):
    """Латинський якір для h2: «Часті запитання» → chasti-zapytannia (унікальний у межах сторінки)."""
    t = re.sub(r"<[^>]+>", "", html.unescape(text)).lower()
    t = "".join(TRANSLIT.get(c, c) for c in t)
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    t = "-".join(t.split("-")[:6]) or "rozdil"
    base, n = t, 2
    while t in used:
        t, n = f"{base}-{n}", n + 1
    used.add(t)
    return t


def article_toc(body):
    """Зміст статті з h2 (від 4 розділів): додає id до h2 і повертає (body, nav).
    Якорі дають Google посилання «Перейти до розділу» у видачі й зручну навігацію на телефоні."""
    heads = re.findall(r"<h2>(.*?)</h2>", body, re.S)
    if len(heads) < 4:
        return body, ""
    used, items = set(), []

    def add_id(m):
        aid = anchor_id(m.group(1), used)
        items.append((aid, m.group(1)))
        return f'<h2 id="{aid}">{m.group(1)}</h2>'
    body = re.sub(r"<h2>(.*?)</h2>", add_id, body, flags=re.S)
    nav = ('<nav class="art-toc" aria-label="Зміст статті"><b>Зміст</b><ol>'
           + "".join(f'<li><a href="#{aid}">{t}</a></li>' for aid, t in items) + "</ol></nav>")
    return body, nav


def article_page(a):
    from urllib.parse import quote
    src = ""
    if a.get("sources"):
        src = ('<div class="src"><b>Джерела</b> (станом на ' + esc(a["updated"]) + "):<br>"
               + "<br>".join(f'<a href="{esc(u)}" target="_blank" rel="noopener nofollow">{esc(t)}</a>' for t, u in a["sources"]) + "</div>")
    msg = "Вітаю! Прочитав(ла) статтю «" + a["h1"] + "» на сайті. Хочу підібрати роботу."
    others = related_articles(a)
    body, toc = article_toc(a["body"])
    return (crumbs([("Головна", "/"), ("Статті", "/statti/"), (a["h1"], "")])
            + '\n  <section class="vpage" id="hero">'
            '<article class="vbox art">'
            f'<h1>{esc(a["h1"])}</h1>'
            f'<div class="art-meta"><span>Оновлено {esc(a["updated"])}</span><span>Читати {esc(a["read"])}</span></div>'
            f'<p class="lead">{esc(a["lead"])}</p>'
            + toc + body + src +
            "</article>"
            '<aside class="side">'
            "<h2>Підберемо роботу безкоштовно</h2>"
            '<p style="color:var(--muted)">Залиште заявку або напишіть нам — менеджер відповість і пояснить усе щодо документів і дороги.</p>'
            '<button class="btn wide" type="button" data-apply="">Залишити заявку</button>'
            '<div class="send-row">'
            f'<a class="msgr" href="https://wa.me/{PHONE_WA}?text={quote(msg)}" data-ch="whatsapp"><span class="dot wa"></span>WhatsApp</a>'
            f'<a class="msgr" href="{TG}" data-ch="telegram" data-copytext="{esc(msg)}"><span class="dot tg"></span>Telegram</a>'
            f'<a class="msgr" href="{VIBER}" data-ch="viber" data-copytext="{esc(msg)}"><span class="dot vb"></span>Viber</a>'
            "</div>"
            '<a class="btn ghost wide" href="/#vacancies">Переглянути вакансії</a>'
            + ("<h3 style=\"margin-top:10px\">Інші статті</h3>" + "".join(f'<a href="/statti/{x["slug"]}/" style="font-weight:700">{esc(x["h1"])}</a>' for x in others) if others else "")
            + "</aside>"
            "</section>\n  ")


def published_dates():
    """Дати публікації статей з журналу tools/seo-plan.md («- [x] ДД.ММ.РРРР slug — …»).
    Поле "published" у статті (ДД.ММ.РРРР) має пріоритет; якщо дати немає — datePublished не пишемо."""
    try:
        txt = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "seo-plan.md"), encoding="utf-8").read()
    except OSError:
        return {}
    return {s: d for d, s in re.findall(r"^- \[x\] (\d\d\.\d\d\.\d{4}) ([a-z0-9-]+) —", txt, re.M)}


PUBLISHED = published_dates()


def article_ld(a, path):
    iso = lambda x: "-".join(reversed(x.split(".")))
    d = iso(a["updated"])
    ld = {"@context": "https://schema.org", "@type": "Article", "headline": a["h1"], "description": a["desc"],
          "inLanguage": "uk", "image": SITE + "/og.png", "dateModified": d, "mainEntityOfPage": SITE + path,
          "author": ORG_REF, "publisher": ORG_REF}
    pub = a.get("published") or PUBLISHED.get(a["slug"])
    if pub:
        ld["datePublished"] = min(iso(pub), d)
    return ld


def article_faq_ld(a):
    """FAQPage з блоку «Часті запитання» статті (h2 + пари h3/p)."""
    m = re.search(r"<h2>Часті запитання</h2>(.*?)(?=<h2|$)", a["body"], re.S)
    if not m:
        return None
    clean = lambda x: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", x))).strip()
    qa = [(clean(q), clean(ans)) for q, ans in re.findall(r"<h3>(.*?)</h3>\s*<p>(.*?)</p>", m.group(1), re.S)]
    if not qa:
        return None
    return {"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": t}} for q, t in qa]}


# ---------- /statystyka/: власні дані з відкритих вакансій ----------
STAT_PATH = "/statystyka/"
STAT_MIN = 5  # групи, менші за це число вакансій, не показуємо
STAT_KINDS = [("robota-na-skladi", "Склад і логістика"), ("robota-na-vyrobnytstvi", "Заводи й виробництво"),
              ("robota-na-kharchovomu-vyrobnytstvi", "М’ясне й рибне виробництво"), ("vodii-navantazhuvacha", "Водій навантажувача")]
# Офіційна мінімальна зарплата брутто за місяць; джерела — у статтях minimalna-zarplata-… (Dz.U., socmin.lrv.lt, mpsv.gov.cz, employment.gov.sk). Новий рік — додати
MIN_MONTH = {"Польща": ("PLN", {2026: 4806, 2027: 4950}), "Литва": ("EUR", {2026: 1153, 2027: 1245}),
             "Чехія": ("CZK", {2026: 22400, 2027: 24900}), "Словаччина": ("EUR", {2026: 915, 2027: 972})}
MIN_ARTICLE = {"Польща": "minimalna-zarplata-v-polshchi-2027"}
MIN_HOUR_PL = {2026: 31.40, 2027: 32.30}  # Польща, мінімальна погодинна ставка (Dz.U.); новий рік — додати


def median(vals):
    vals = sorted(vals)
    m = len(vals) // 2
    return vals[m] if len(vals) % 2 else (vals[m - 1] + vals[m]) / 2


def hourly(v):
    """Нижня межа погодинної ставки; місячні суми, помилково підписані «за годину», відкидаємо."""
    r = v["_rate"]
    return r["min"] if r and r["unit"] == "год" and r["min"] < 1000 else None


def stat_group(lst, cur_="PLN"):
    """Показники групи вакансій із погодинною оплатою; None, якщо вакансій замало."""
    hs = [v for v in lst if hourly(v) and v["_rate"]["cur"] == cur_]
    if len(hs) < STAT_MIN:
        return None
    g = [hourly(v) for v in hs]
    nets = [v["net"] for v in hs if v.get("net") and v["net"][2] == "год" and v["net"][3] == cur_]
    ok = len(nets) >= STAT_MIN
    return {"n": len(hs), "gross": median(g), "p10": pct(g, .1), "p90": pct(g, .9), "nets": len(nets),
            "net_lo": median([n[0] for n in nets]) if ok else None, "net_hi": median([n[1] for n in nets]) if ok else None}


def stat_country(l):
    """Країна поза Польщею з місячною оплатою: медіани, години, договір, житло; None, якщо даних замало."""
    ms = [v for v in l if v["_rate"] and v["_rate"]["unit"] == "міс"]
    if len(ms) < STAT_MIN or len({v["_rate"]["cur"] for v in ms}) > 1:
        return None
    cur_ = ms[0]["_rate"]["cur"]
    nets = [v["net"] for v in ms if v.get("net") and v["net"][2] == "міс" and v["net"][3] == cur_]
    hs = [hours(v) for v in l if hours(v)]
    med = lambda xs: (median([x[0] for x in xs]), median([x[1] for x in xs])) if len(xs) >= STAT_MIN else None
    return {"n": len(ms), "all": len(l), "cur": cur_, "gross": med([(v["_rate"]["min"], v["_rate"]["max"]) for v in ms]), "net": med(nets), "hours": med(hs),
            "labor": sum(1 for v in l if contract_kind(v) == "labor"), "housing": sum(1 for v in l if v["_h"] and v["_h"][0] != "no")}


# посадкова → питання, на яке відповідаємо числами з її вакансій на початку «Коротко в цифрах»
# (друге — початок відповіді: за якими саме вакансіями рахуємо)
LAND_ANSWER = {
    "robota-na-skladi": ("Скільки платять на складі в Польщі?", "Медіанна ставка в наших складських вакансіях —"),
    "robota-na-vyrobnytstvi": ("Скільки платять на заводі в Польщі?", "Медіанна ставка в наших вакансіях на заводах і виробництві —"),
    "vodii-navantazhuvacha": ("Скільки платять водію навантажувача в Польщі?", "Медіанна ставка в наших вакансіях, де потрібен або згадується навантажувач, —"),
}


def land_numbers(p, lst):
    """Блок «Коротко в цифрах» на посадковій: показники за всіма її вакансіями + таблиця всіх вакансій.
    Рахуємо так само, як на /statystyka/: нижня межа ставки, медіани — лише від STAT_MIN вакансій."""
    if not lst:
        return ""
    n, date = len(lst), TODAY.strftime("%d.%m.%Y")
    f2 = lambda x: f"{x:.2f}".replace(".", ",")
    r10 = lambda x: fmt(round(x / 10) * 10)
    span = lambda a, b, f=f2: f(a) if f(a) == f(b) else f"{f(a)}–{f(b)}"
    row = lambda *c: "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
    rows = [row("Відкритих вакансій", n)]
    g = stat_group([v for v in lst if v["country"] == "Польща"])
    abroad = stat_country(lst) if p.get("country") and p["country"] != "Польща" else None
    if g:
        mix = any(v["country"] != "Польща" for v in lst)  # на змішаних сторінках уточнюємо, що медіана — лише за польськими вакансіями
        rows.append(row("Медіанна ставка у вакансіях у Польщі, брутто за годину" if mix else "Медіанна ставка, брутто за годину", f'{f2(g["gross"])} PLN'))
        rows.append(row("Ставка у більшості вакансій у Польщі, брутто за годину" if mix else "Ставка у більшості вакансій, брутто за годину", f'{span(g["p10"], g["p90"])} PLN'))
        if g["net_lo"]:
            rows.append(row("Медіана «на руки» за годину, як вказали роботодавці", f'{span(g["net_lo"], g["net_hi"])} PLN'))
    if abroad:
        rows.append(row("Оклад брутто за місяць (медіана від і до)", f'{span(*abroad["gross"], r10)} {abroad["cur"]}'))
        if abroad["net"]:
            rows.append(row("«На руки» за місяць, як вказали роботодавці (медіана від і до)", f'{span(*abroad["net"], r10)} {abroad["cur"]}'))
    mm = MIN_MONTH.get(p.get("country"))
    if mm:
        for y in (TODAY.year, TODAY.year + 1):
            if y in mm[1]:
                rows.append(row(f"<span>Мінімальна зарплата за законом, брутто за місяць:</span> <b>{y}</b>", f"{fmt(mm[1][y])} {mm[0]}"))
        ms = [v["_rate"]["min"] for v in lst if v["_rate"] and v["_rate"]["cur"] == mm[0] and v["_rate"]["min"] >= 0.5 * min(mm[1].values())]
        last = max(mm[1])
        if p["country"] != "Польща" and ms:  # у Польщі ставки погодинні — порівняння з мінімумом є на /statystyka/
            rows.append(row(f"<span>Вакансій, де оклад брутто не нижчий за мінімум</span> <b>{last}</b>", f"{sum(1 for x in ms if x >= mm[1][last])} / {len(ms)}"))
    hs = [hours(v) for v in lst if hours(v)]
    if len(hs) >= STAT_MIN:
        rows.append(row("Годин на місяць (медіана від і до)", span(median([h[0] for h in hs]), median([h[1] for h in hs]), lambda x: str(round(x)))))
    given = sum(1 for v in lst if v["_h"] and v["_h"][0] != "no")
    free = sum(1 for v in lst if v["_h"] and v["_h"][1] == "Житло безкоштовне")
    rows.append(row("Вакансій із житлом", given))
    if free:
        rows.append(row("З них житло безкоштовне", free))
    ck = [contract_kind(v) for v in lst]
    rows += [row(t, ck.count(k)) for t, k in (("Договір доручення (umowa zlecenie)", "zlec"), ("Трудовий договір", "labor"), ("Тип договору не вказано", "none")) if ck.count(k)]
    low = "<p>Якщо нижня межа окладу менша за новий мінімум, запитайте менеджера, якою буде ставка з 1 січня.</p>" if mm and p["country"] != "Польща" and ms and last > TODAY.year and min(ms) < mm[1][last] else ""
    short = ""
    if g and g["net_lo"] and p.get("slug") in LAND_ANSWER:
        y = max(MIN_HOUR_PL)
        short = (f'<h3>{LAND_ANSWER[p["slug"]][0]}</h3>'
                 f'<p><span>{LAND_ANSWER[p["slug"]][1]}</span> <b>{f2(g["gross"])} PLN</b> <span>брутто за годину, а більшість ставок —</span> <b>{span(g["p10"], g["p90"])} PLN</b>. '
                 f'<span>На руки це зазвичай</span> <b>{span(g["net_lo"], g["net_hi"])} PLN</b> <span>за годину, або приблизно</span> <b>{span(g["net_lo"] * 168, g["net_hi"] * 168, r10)} PLN</b> <span>за місяць на 168 годин, до вирахувань за житло.</span></p>'
                 f'<p><span>Враховано вакансій у Польщі з погодинною ставкою:</span> <b>{g["n"]}</b>. <span>Нижче за законний мінімум платити не можна:</span> <b>{y}</b> <span>рік —</span> <b>{f2(MIN_HOUR_PL[y])} PLN</b> <span>брутто за годину.</span> '
                 + ("<span>Якщо у вакансії ще стоїть менша ставка, запитайте менеджера про нову.</span> " if g["p10"] < MIN_HOUR_PL[y] else "") +
                 '<a href="/kalkulator-zarplaty/">Порахувати свою суму на руки</a></p>')
    few = "" if g or abroad else "<p>Вакансій зі ставкою тут замало, щоб рахувати медіану, — дивіться умови кожної в таблиці нижче.</p>"
    lines = []
    for v in sort_list(lst):
        r_, net, h = v["_rate"], v.get("net"), v["_h"]
        u = lambda x: "/год" if x == "год" else "/міс"
        unit = "міс" if r_ and r_["min"] >= 1000 else r_["unit"] if r_ else ""  # місячний оклад, помилково підписаний «за годину»
        gross = f'{fmt_r(r_["min"])}{"–" + fmt_r(r_["max"]) if r_["max"] != r_["min"] else ""} {r_["cur"]}{u(unit)}' if r_ else "—"
        nett = f'{fmt_r(net[0])}{"–" + fmt_r(net[1]) if net[1] != net[0] else ""} {net[3]}{u(net[2])}' if net else "—"
        lines.append(row(f'<a href="{vurl(v)}">{esc(v["title"])}</a>', esc(v.get("city") or v["country"]), gross, nett, esc(h[1]) if h else "—", {"zlec": "Договір доручення", "labor": "Трудовий договір", "none": "—"}[contract_kind(v)]))
    table = ('<div class="tbl wide"><table><tr>' + "".join(f"<th>{x}</th>" for x in ("Вакансія", "Місто", "Брутто", "На руки", "Житло", "Договір")) + "</tr>" + "".join(lines) + "</table></div>")
    return ('\n  <section id="tsyfry" aria-labelledby="num-h"><div class="seo art">'
            f'<h2 id="num-h" style="margin-top:0"><span>Коротко в цифрах:</span> <span>{esc(p["label"])}</span></h2>'
            f'<p><span>Рахуємо за всіма вакансіями цієї сторінки. Дата розрахунку:</span> <b>{date}</b>.</p>{short}'
            f'<div class="tbl fit"><table><tr><th>Показник</th><th>Значення</th></tr>{"".join(rows)}</table></div>{low}{few}'
            f'<details{" open" if n <= 8 else ""}><summary><span><span>Усі вакансії цієї сторінки таблицею</span> ({n})</span></summary>{table}</details>'
            '<p>«На руки» — суми, які вказали роботодавці: вони залежать від віку, договору й податкових заяв. <a href="/statystyka/">Як ми рахуємо й більше даних</a></p>'
            + (f'<p>Звідки мінімальна зарплата й скільки це на руки — у статті <a href="/statti/{MIN_ARTICLE.get(p["country"], "minimalna-zarplata-lytva-chekhiia-slovachchyna")}/">{"мінімальна зарплата в Польщі у 2027 році" if p["country"] == "Польща" else "мінімальна зарплата в Литві, Чехії й Словаччині"}</a>.</p>' if mm else "") +
            "</div></section>\n  ")


def contract_kind(v):
    c = (v.get("contract") or "").strip()
    if re.search(r"zlecen|доручен|^UZ$", c, re.I):
        return "zlec"
    if re.search(r"o prac|трудов|^UP$", c, re.I):
        return "labor"
    return "none"


def stat_data(items):
    pl = [v for v in items if v["country"] == "Польща"]
    D = {"date": TODAY.isoformat(), "n": len(items), "pl_n": len(pl), "pl": stat_group(pl), "countries": [], "kinds": [], "cities": [], "monthly": [], "abroad": []}
    match = {p["slug"]: p["match"] for p in PAGES}
    for slug, name in STAT_KINDS:
        g = stat_group([v for v in pl if match[slug](v)])
        if g:
            D["kinds"].append((slug, name, g))
    for p in PAGES:  # міста, які мають свою посадкову (агломерація рахується так само, як на ній)
        g = stat_group([v for v in pl if p["match"](v)]) if p.get("city") else None
        if g:
            D["cities"].append((p["slug"], p["city"], g))
    D["cities"].sort(key=lambda x: -x[2]["n"])
    cs = {}
    for v in items:
        cs.setdefault(v["country"], []).append(v)
    for c, l in sorted(cs.items(), key=lambda x: -len(x[1])):
        g = stat_country(l) if c != "Польща" and len(l) >= STAT_MIN else None
        if g:
            D["abroad"].append((c, g))
    D["countries"] = [(c, len(l)) for c, l in sorted(cs.items(), key=lambda x: -len(x[1]))]
    for c, l in sorted(cs.items(), key=lambda x: -len(x[1])):
        ms = [v for v in l if v["_rate"] and (v["_rate"]["unit"] == "міс" or v["_rate"]["min"] >= 1000)]
        if len(ms) >= STAT_MIN:
            nets = [v["net"] for v in ms if v.get("net") and v["net"][2] == "міс"]
            ok = len(nets) >= STAT_MIN
            D["monthly"].append((c, {"n": len(ms), "cur": ms[0]["_rate"]["cur"], "gross": median([v["_rate"]["min"] for v in ms]),
                                     "net_lo": median([n[0] for n in nets]) if ok else None, "net_hi": median([n[1] for n in nets]) if ok else None}))
    hv = [(v, hours(v)) for v in pl if hourly(v) and hours(v)]
    if len(hv) >= STAT_MIN:
        D["hours"] = (median([h[0] for _, h in hv]), median([h[1] for _, h in hv]), len(hv))
        mn = [(v["net"][0] * h[0], v["net"][1] * h[1]) for v, h in hv if v.get("net") and v["net"][2] == "год"]
        if len(mn) >= STAT_MIN:
            D["month_net"] = (median([a for a, _ in mn]), median([b for _, b in mn]), len(mn))
    mw = MIN_HOUR_PL.get(TODAY.year)
    if mw and D["pl"]:
        D["at_min"] = (mw, sum(1 for v in pl if hourly(v) and v["_rate"]["cur"] == "PLN" and hourly(v) <= mw), D["pl"]["n"],
                       sum(1 for v in pl if hourly(v) and v["_rate"]["cur"] == "PLN" and hourly(v) < mw))
    D["house"] = {"free": sum(1 for v in items if v["_h"] and v["_h"][1] == "Житло безкоштовне"),
                  "paid": sum(1 for v in items if v["_h"] and v["_h"][0] == "paid"),
                  "given": sum(1 for v in items if v["_h"] and v["_h"][1] == "Житло надається"),
                  "own": sum(1 for v in items if v["_h"] and v["_h"][0] == "no"),
                  "unknown": sum(1 for v in items if not v["_h"])}
    prices = []
    for v in pl:
        m = re.match(r"Житло ([\d\s]+) PLN(?:/міс)?$", v["_h"][1]) if v["_h"] and v["_h"][0] == "paid" else None
        if m and num(m.group(1)) >= 300:
            prices.append(num(m.group(1)))
    if len(prices) >= STAT_MIN:
        D["rent"] = (median(prices), min(prices), max(prices), len(prices))
    ck = [contract_kind(v) for v in items]
    D["contracts"] = {k: ck.count(k) for k in ("zlec", "labor", "none")}
    return D


def stat_history(D):
    """data/history.json — один знімок на місяць (останній день, коли була збірка)."""
    p = os.path.join(ROOT, "data", "history.json")
    H = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    if D["pl"]:
        H[D["date"][:7]] = {"date": D["date"], "vacancies": D["n"], "pl_hourly_vacancies": D["pl"]["n"], "pl_gross_median": D["pl"]["gross"],
                            "pl_net_low_median": D["pl"]["net_lo"], "pl_net_high_median": D["pl"]["net_hi"]}
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(H, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    return H


def stat_csv(D):
    import csv
    with open(os.path.join(ROOT, "data", "statystyka.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "group", "vacancies", "unit", "currency", "gross_median", "gross_p10", "gross_p90", "net_low_median", "net_high_median"])
        r = lambda x: "" if x is None else round(x, 2)
        for name, g in ([("Польща — усі погодинні", D["pl"])] if D["pl"] else []) + [("Польща — " + n, g) for _, n, g in D["kinds"] + D["cities"]]:
            w.writerow([D["date"], name, g["n"], "hour", "PLN", r(g["gross"]), r(g["p10"]), r(g["p90"]), r(g["net_lo"]), r(g["net_hi"])])
        for c, g in D["monthly"]:
            w.writerow([D["date"], c + " — оклад за місяць", g["n"], "month", g["cur"], r(g["gross"]), "", "", r(g["net_lo"]), r(g["net_hi"])])


def stat_page(items):
    """Повертає (hero-HTML, JSON-LD) сторінки статистики або None, якщо даних замало."""
    D = stat_data(items)
    if not D["pl"]:
        return None
    H = stat_history(D)
    stat_csv(D)
    pl, date = D["pl"], TODAY.strftime("%d.%m.%Y")
    f2 = lambda x: f"{x:.2f}".replace(".", ",")
    pc = lambda a, b: f"{round(100 * a / b)}%"
    span = lambda a, b, f=f2: "—" if a is None else f(a) if f(a) == f(b) else f"{f(a)}–{f(b)}"
    r10 = lambda x: fmt(round(x / 10) * 10)
    row = lambda *c: "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
    tbl = lambda heads, rows: f'<div class="tbl{" fit" if len(heads) <= 3 else ""}"><table><tr>' + "".join(f"<th>{h}</th>" for h in heads) + "</tr>" + "".join(rows) + "</table></div>"
    hs, ho = D["house"], D["n"]
    with_h = hs["free"] + hs["paid"] + hs["given"]
    prev = max(((k, x) for k, x in H.items() if k < D["date"][:7]), key=lambda kx: kx[0], default=None)  # останній знімок до цього місяця
    b = [f'<div class="callout"><b>Коротко.</b> <span>Медіанна ставка у відкритих вакансіях у Польщі з погодинною оплатою —</span> <b>{f2(pl["gross"])} PLN</b> <span>брутто за годину.</span> '
         + (f'<span>Медіана сум «на руки», які обіцяють роботодавці, —</span> <b>{span(pl["net_lo"], pl["net_hi"])} PLN</b> <span>за годину: сума залежить від віку, договору й поданих заяв.</span> ' if pl["net_lo"] else "")
         + (f'<span>У попередньому знімку</span> (<b>{prev[0][5:]}.{prev[0][:4]}</b>) <span>медіана брутто була</span> <b>{f2(prev[1]["pl_gross_median"])} PLN</b>. ' if prev else "")
         + f'<span>Житло від роботодавця вказано в</span> <b>{pc(with_h, ho)}</b> <span>вакансій. Дата розрахунку:</span> <b>{date}</b>.</div>']
    b.append("<h2>Скільки платять українцям у Польщі: головні цифри</h2>")
    rows = [row("Вакансій із погодинною ставкою", pl["n"]), row("Медіанна ставка брутто, PLN за годину", f2(pl["gross"])),
            row("Ставка брутто у більшості вакансій (без 10% найнижчих і 10% найвищих), PLN за годину", span(pl["p10"], pl["p90"]))]
    if pl["net_lo"]:
        rows.append(row("Медіана «на руки», PLN за годину", span(pl["net_lo"], pl["net_hi"])))
    if D.get("at_min"):
        mw, k, n, below = D["at_min"]
        rows += [row("Мінімальна погодинна ставка в Польщі цього року, PLN", f2(mw)), row("Частка вакансій, де ставка не вища за мінімальну", pc(k, n))]
        if below:
            rows.append(row("З них вакансій, де ще вказано ставку, нижчу за мінімальну", f"{below} ({pc(below, n)})"))
    if D.get("hours"):
        rows.append(row("Годин на місяць (медіана від і до)", span(D["hours"][0], D["hours"][1], lambda x: str(round(x)))))
    if D.get("month_net"):
        rows.append(row("«На руки» за місяць (медіана від і до), PLN", span(D["month_net"][0], D["month_net"][1], r10)))
    b.append(tbl(["Показник", "Значення"], rows))
    b.append("<p>Медіана — це середина списку: половина вакансій пропонує більше, половина — менше або стільки ж. На відміну від середнього, її не спотворюють кілька дуже високих ставок, наприклад у лікарів.</p>")
    if D.get("at_min") and D["at_min"][3]:
        b.append(f'<h3>Чому в частині вакансій ставка нижча за мінімальну</h3><p><span>Мінімальна погодинна ставка зросла з 1 січня, а роботодавці оновлюють оголошення не одразу. Платити менше, ніж</span> <b>{f2(D["at_min"][0])} PLN</b> <span>брутто за годину, на договорі доручення не можна, навіть якщо в оголошенні чи договорі стоїть стара сума. Перед виїздом попросіть менеджера підтвердити нову ставку письмово.</span> '
                 '<a href="/statti/minimalna-zarplata-v-polshchi-2027/">Мінімальна зарплата в Польщі у 2027 році</a></p>')
    b.append("<p>«На руки» — це суми, які вказали самі роботодавці, від нижньої до верхньої. Як порахувати свою, — у статті <a href=\"/statti/skilky-na-ruky-v-polshchi/\">скільки грошей на руки в Польщі</a>.</p>")
    if D["kinds"]:
        b.append("<h2>Ставки за видом роботи</h2>")
        b.append(tbl(["Вид роботи", "Вакансій", "Медіана брутто, PLN за годину", "Більшість вакансій, PLN за годину", "Медіана «на руки», PLN за годину"],
                     [row(f'<a href="/{s_}/">{esc(n)}</a>', g["n"], f2(g["gross"]), span(g["p10"], g["p90"]), span(g["net_lo"], g["net_hi"])) for s_, n, g in D["kinds"]]))
        b.append("<p>Одна вакансія може належати до двох видів — наприклад, водій навантажувача на складі, — тому сума рядків більша за загальну кількість.</p>")
    if D["cities"]:
        b.append("<h2>Ставки за містом у Польщі</h2>")
        b.append(tbl(["Місто з передмістям", "Вакансій", "Медіана брутто, PLN за годину", "Більшість вакансій, PLN за годину", "Медіана «на руки», PLN за годину"],
                     [row(f'<a href="/{s_}/">{esc(n)}</a>', g["n"], f2(g["gross"]), span(g["p10"], g["p90"]), span(g["net_lo"], g["net_hi"])) for s_, n, g in D["cities"]]))
        b.append("<p>Показуємо лише міста, де зараз щонайменше 5 вакансій із погодинною ставкою. Коли вакансій мало, одна нова пропозиція помітно змінює медіану, тому порівнюйте ще й години та житло.</p>")
    if D["monthly"]:
        b.append("<h2>Вакансії з місячним окладом</h2>")
        b.append(tbl(["Країна", "Вакансій", "Медіана брутто за місяць", "Медіана «на руки» за місяць"],
                     [row(esc(c), g["n"], f'{r10(g["gross"])} {g["cur"]}', "—" if g["net_lo"] is None else f'{span(g["net_lo"], g["net_hi"], r10)} {g["cur"]}') for c, g in D["monthly"]]))
    for c, g in D["abroad"]:
        m2 = lambda t: f'{span(t[0], t[1], r10)} {g["cur"]}'
        b.append(f"<h2>{esc(c)}: цифри відкритих вакансій</h2>")
        b.append(tbl(["Показник", "Значення"], [row("Відкритих вакансій", g["all"]), row("Оклад брутто за місяць (медіана від і до)", m2(g["gross"]))]
                     + ([row("«На руки» за місяць, як вказали роботодавці (медіана від і до)", m2(g["net"]))] if g["net"] else [])
                     + ([row("Годин на місяць (медіана від і до)", span(g["hours"][0], g["hours"][1], lambda x: str(round(x))))] if g["hours"] else [])
                     + [row("Вакансій із трудовим договором", g["labor"]), row("Вакансій із житлом", g["housing"])]))
    few = [(c, n) for c, n in D["countries"] if n < STAT_MIN]
    if few:
        b.append("<p><span>Країни, де відкритих вакансій зараз замало для статистики:</span> " + ", ".join(f"<span>{esc(c)}</span> ({n})" for c, n in few) + ".</p>")
    b.append("<h2>Житло і договір у вакансіях</h2>")
    b.append(tbl(["Що вказано у вакансії", "Вакансій", "Частка"],
                 [row(t, k, pc(k, ho)) for t, k in (("Житло безкоштовне", hs["free"]), ("Житло платне, ціну вказано", hs["paid"]), ("Житло надається, ціну уточнює менеджер", hs["given"]),
                                                   ("Лише зі своїм житлом або без житла", hs["own"]), ("Про житло не вказано", hs["unknown"]))]))
    if D.get("rent"):
        m, lo, hi, n = D["rent"]
        b.append(f'<p><span>Медіанна ціна житла в Польщі у вакансіях, де її названо, —</span> <b>{fmt(m)} PLN</b> <span>на місяць, від найдешевшого до найдорожчого:</span> <b>{fmt(lo)}–{fmt(hi)} PLN</b>. <span>Кількість таких вакансій:</span> <b>{n}</b>. '
                 '<a href="/statti/zhytlo-vid-robotodavtsia/">Що перевірити в умовах житла</a></p>')
    c = D["contracts"]
    b.append(tbl(["Тип договору", "Вакансій", "Частка"], [row(t, c[k], pc(c[k], ho)) for t, k in (("Договір доручення (umowa zlecenie)", "zlec"), ("Трудовий договір", "labor"), ("Тип договору не вказано", "none"))]))
    b.append("<p>Чим відрізняються ці договори для відпустки, лікарняного й податків, — у статті <a href=\"/statti/dohovir-doruchennia-chy-trudovyi/\">договір доручення чи трудовий договір</a>.</p>")
    if len(H) >= 2:
        b.append("<h2>Як змінювалися ставки</h2>")
        b.append(tbl(["Місяць", "Вакансій із погодинною ставкою", "Медіана брутто, PLN за годину"],
                     [row(f"{k[5:]}.{k[:4]}", x["pl_hourly_vacancies"], f2(x["pl_gross_median"])) for k, x in sorted(H.items())[-12:]]))
        if prev:
            d = round(pl["gross"] - prev[1]["pl_gross_median"], 2)
            b.append("<p>" + ("<span>Порівняно з попереднім місяцем медіана не змінилася.</span>" if not d else
                              f'<span>Порівняно з попереднім місяцем медіана {"зросла" if d > 0 else "знизилася"} на</span> <b>{f2(abs(d))} PLN</b>.')
                     + " <span>Знімок робимо раз на місяць, в останній день, коли оновлювалася сторінка; за поточний місяць цифра ще може змінитися.</span></p>")
    b.append("<h2>Як ми рахуємо</h2><ul>"
             "<li>Беремо всі вакансії, відкриті на сайті «Вдало» в день розрахунку. Сторінка перераховується автоматично щодня.</li>"
             "<li>Якщо у вакансії вказано вилку, беремо нижню межу: це сума, на яку можна розраховувати без доплат і премій.</li>"
             "<li>Групи, у яких менше ніж 5 вакансій, не показуємо.</li>"
             "<li>Ставки різних валют не змішуємо й у гривню тут не переводимо.</li></ul>")
    b.append("<h2>Чого ці цифри не показують</h2>"
             "<p>Це дані нашого каталогу, а не всього ринку праці: у ньому переважають склади й виробництва в Польщі. Вакансія — це пропозиція роботодавця, а не виплачена зарплата. Фактична сума залежить від відпрацьованих годин, віку, договору й податкових заяв.</p>")
    b.append('<p>Цитуючи цифри, вкажіть дату розрахунку й посилання на цю сторінку. <a href="/data/statystyka.csv">Завантажити таблицю (CSV)</a></p>')
    a = {"slug": "", "h1": STAT_H1, "lead": STAT_LEAD, "updated": date, "read": "4 хв", "body": "\n".join(b), "pages": ["robota-v-polshchi", "robota-na-skladi", "robota-na-vyrobnytstvi"]}
    hero = article_page(a).replace('<a href="/statti/">Статті</a><span aria-hidden="true">›</span>', "", 1)
    ld = {"@context": "https://schema.org", "@type": "Dataset", "name": STAT_H1, "description": STAT_DESC, "url": SITE + STAT_PATH, "inLanguage": "uk",
          "dateModified": D["date"], "temporalCoverage": D["date"], "isAccessibleForFree": True, "spatialCoverage": "Poland",
          "variableMeasured": ["Ставка брутто за годину", "Сума на руки за годину", "Години на місяць", "Житло", "Тип договору"],
          "creator": ORG_REF, "publisher": ORG_REF,
          "distribution": [{"@type": "DataDownload", "encodingFormat": "text/csv", "contentUrl": SITE + "/data/statystyka.csv"}]}
    return hero, ld


STAT_H1 = "Скільки платять українцям у Польщі: дані відкритих вакансій"
STAT_TITLE = "Скільки платять українцям у Польщі: дані вакансій | Вдало"
STAT_DESC = "Медіанна ставка брутто й на руки, години, житло і договори — розрахунок за всіма вакансіями, відкритими на сайті «Вдало». Оновлюється щодня."
STAT_LEAD = "Рахуємо не з чужих оглядів, а з власного каталогу: ставки, години, житло й договори в усіх вакансіях, які відкриті сьогодні."


# ---------- /kalkulator-zarplaty/: брутто → на руки ----------
def netto_page():
    """(hero-HTML, JSON-LD): форма, готові приклади й пояснення формул — у sections.py (NETTO), скрипт — app/netto.js."""
    N, arts = SEC.NETTO, {x["slug"]: x for x in ARTICLES}
    src = list(dict.fromkeys((arts[s]["h1"], SITE + f"/statti/{s}/") for s in SEC.NETTO_SRC if s in arts))
    a = {"slug": "", "h1": N["h1"], "lead": N["lead"], "updated": N["updated"], "read": "4 хв", "body": SEC.netto_body(), "pages": ["robota-v-polshchi", "robota-v-chekhii", "robota-v-lytvi", "robota-v-slovachchyni"]}
    lead = f'<p class="lead">{esc(N["lead"])}</p>'
    js = open(os.path.join(ROOT, "app", "netto.js"), encoding="utf-8").read()
    hero = article_page(a).replace('<a href="/statti/">Статті</a><span aria-hidden="true">›</span>', "", 1).replace(lead, lead + SEC.netto_form(), 1)
    return hero + "<script>\n" + js + "</script>\n  ", article_faq_ld(a)


def main():
    tpl = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    vp = os.path.join(ROOT, "vacancies.json")
    data = json.load(open(vp, encoding="utf-8"))
    # запасне джерело «доплати за власне житло» (own-housing.json), якщо щоденне оновлення її не принесло
    op = os.path.join(ROOT, "own-housing.json")
    if os.path.exists(op):
        _own = json.load(open(op, encoding="utf-8"))
        for _v in data.get("items", []):
            if not _v.get("own") and _own.get(str(_v.get("id"))) and _v.get("src", "trello") == "trello":
                _v["own"] = _own[str(_v["id"])]
    # місто роботи: доповнюємо порожні й виправляємо назви з city-fix.json (щоденне оновлення може їх не принести)
    cfp = os.path.join(ROOT, "city-fix.json")
    if os.path.exists(cfp):
        _cf = json.load(open(cfp, encoding="utf-8")); _chg = False
        for _v in data.get("items", []):
            _c = (_v.get("city") or "").strip()
            _n = _cf.get("rename", {}).get(_c) or (_cf.get("fill", {}).get(str(_v.get("id"))) if not _c else None)
            if _n and _n != _c:
                _v["city"] = _n; _chg = True
        # пам'ять міст: якщо щоденне оновлення принесло вакансію без міста, а раніше місто було — повертаємо його
        ccp = os.path.join(ROOT, "city-cache.json")
        _cc = json.load(open(ccp, encoding="utf-8")) if os.path.exists(ccp) else {}
        for _v in data.get("items", []):
            _k = str(_v.get("src", "trello")) + ":" + str(_v.get("id"))
            if not (_v.get("city") or "").strip() and _cc.get(_k):
                _v["city"] = _cc[_k]; _chg = True
            elif (_v.get("city") or "").strip():
                _cc[_k] = _v["city"].strip()
        json.dump(_cc, open(ccp, "w", encoding="utf-8"), ensure_ascii=False, indent=0, sort_keys=True)
        if _chg:
            json.dump(data, open(vp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    # ручні правки вакансій (vacancy-fix.json): напр. «потрібна польська мова» — не стираються щоденним оновленням
    vfp = os.path.join(ROOT, "vacancy-fix.json")
    if os.path.exists(vfp):
        _vf = json.load(open(vfp, encoding="utf-8")); _chg = False
        for _v in data.get("items", []):
            _f = _vf.get(str(_v.get("id")))
            if not isinstance(_f, dict):
                continue
            if _f.get("lang") and _v.get("lang") != _f["lang"]:
                _v["lang"] = _f["lang"]; _chg = True
            _p = _f.get("req_prefix")
            if _p and not (_v.get("req") or "").startswith(_p):
                _v["req"] = _p + (" " + _v["req"] if _v.get("req") else ""); _chg = True
        if _chg:
            json.dump(data, open(vp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    # курс гривні: середній банківський (або НБУ), інакше — останній збережений (rates.json)
    rp = os.path.join(ROOT, "rates.json")
    rates = fetch_rates() or data.get("rates") or (json.load(open(rp, encoding="utf-8")) if os.path.exists(rp) else None)
    if rates:
        json.dump(rates, open(rp, "w", encoding="utf-8"), ensure_ascii=False)
        if data.get("rates") != rates:
            data["rates"] = rates
            json.dump(data, open(vp, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    RATES.clear()
    RATES.update(data.get("rates") or {})
    items = [enrich(v) for v in data.get("items", []) if v and v.get("title") and v.get("salary")]
    by_id = {v["id"]: v for v in items}
    # ключові слова 4 мовами для пошуку на сайті
    json.dump({str(v["id"]): " ".join(w for ws in vac_keywords(v).values() for w in ws) + " " + search_extras(v) for v in items},
              open(os.path.join(ROOT, "keywords.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    # стан: дата першої появи / зміни кожної вакансії
    sp = os.path.join(ROOT, "seo-state.json")
    state = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
    new_state = {}
    for v in items:
        hsh = hashlib.md5((VAC_PAGE_VER + json.dumps({k: x for k, x in v.items() if not k.startswith("_")}, ensure_ascii=False, sort_keys=True)).encode()).hexdigest()[:12]
        old = state.get(v["id"], {})
        new_state[v["id"]] = {"first": old.get("first", TODAY.isoformat()), "mod": old.get("mod", TODAY.isoformat()) if old.get("hash") == hsh else TODAY.isoformat(), "hash": hsh}

    live = []
    for p in PAGES:
        lst = [v for v in items if p["match"](v)]
        if page_live(p, lst):
            live.append((p, lst))
    sitemap = [("/", TODAY.isoformat(), "daily", "1.0")]

    # спільний підвал зі списком напрямків
    tpl = region(tpl, "foot", foot_links(live))
    tpl = region(tpl, "appjs", "<script>" + open(os.path.join(ROOT, "app", "common.js"), encoding="utf-8").read() + "</script>"
                 + "<script>" + open(os.path.join(ROOT, "app", "track.js"), encoding="utf-8").read() + "</script>"
                 + "<script>" + open(os.path.join(ROOT, "app", "callback.js"), encoding="utf-8").read() + "</script>")
    hero_tpl = get_region(tpl, "hero")
    NAV_LIVE[:] = live
    BLK, FAQ, APPLY = get_region(tpl, "blocks"), get_region(tpl, "faq"), get_region(tpl, "apply")

    def sec(i, here=None):
        h = re.search(r'  <section id="%s".*?</section>' % i, BLK, re.S).group(0) + "\n\n"
        return re.sub(r'<a class="sec-more" href="%s">.*?</a>' % re.escape(here), "", h) if here else h

    def inner(t, blocks="", faq=""):
        return region(region(t, "blocks", "\n" + blocks), "faq", faq)

    # головна
    s = stats(items)
    home = region(tpl, "head", head(fill(HOME["title"], s), fill(HOME["desc"], s), "/",
                                   [ORG, {"@context": "https://schema.org", "@type": "WebSite", "@id": SITE + "/#website", "name": "Вдало", "url": SITE + "/", "inLanguage": "uk", "publisher": {"@id": ORG_ID}}]))
    home = region(home, "hero", hero_tpl)
    home = region(home, "vach", "Актуальні вакансії")
    home = region(home, "grid", grid_html(items))
    home = region(home, "text", text_section("Робота за кордоном для українців", HOME["text"] + [common_par(s)], s, live, "", page_articles("")))
    write("index.html", home)

    # посадкові сторінки
    for p, lst in live:
        s = stats(lst)
        path = f"/{p['slug']}/"
        cr = [("Головна", "/"), (p["h1"], path)]
        page = {"ids": [v["id"] for v in lst]}
        if p.get("country"):
            page = {"country": p["country"]}
        if p.get("who"):
            page = {"who": p["who"]}
        lfaq, lfaq_ld = landing_faq(p)
        t = region(tpl, "head", head(*page_meta(p, s), path, [crumbs_ld(cr)] + ([lfaq_ld] if lfaq_ld else []), page))
        hero = region(hero_tpl, "h1", h1_block(p["h1"], p["lead"]) + page_nav(bool(lfaq), bool(lst)))
        t = region(t, "hero", "\n  " + crumbs(cr) + hero)
        t = region(t, "vach", f"Вакансії: {p['label'] if p.get('city') else p['label'].lower() if not p.get('country') else p['h1'][0].lower() + p['h1'][1:]}")
        t = region(t, "grid", grid_html(lst))
        t = region(t, "text", land_numbers(p, lst) + text_section(p["h1"], p["text"] + [common_par(s, True)], s, live, p["slug"], page_articles(p["slug"])))
        t = inner(t, sec("why") + sec("how"), lfaq)
        write(path, t)
        sitemap.append((path, TODAY.isoformat(), "daily", "0.9"))

    # сторінки вакансій
    vdir = os.path.join(ROOT, "vakansii")
    if os.path.isdir(vdir):
        shutil.rmtree(vdir)  # закриті вакансії зникають (404) — так вимагає Google Jobs
    country_page = {p["country"]: p for p, _ in live if p.get("country")}
    for v in items:
        cp = country_page.get(v["country"])
        back = (cp["h1"], f"/{cp['slug']}/") if cp else ("Усі вакансії", "/")
        path = vurl(v)
        cr = [("Головна", "/"), back, (v["title"], path)]
        similar = [x for x in items if x["country"] == v["country"] and x["id"] != v["id"]]
        st_ = new_state[v["id"]]
        title = f"{v['title']}" + (f" — {v['city']}" if city_ok(v.get("city")) else "") + f", {v['country']} | Вдало"
        t = region(tpl, "head", head(title, vac_desc(v), path, [job_ld(v, st_["first"]), crumbs_ld(cr)],
                                     {"ids": [x["id"] for x in similar], "vac": v["id"]}))
        t = region(t, "hero", "\n  " + vac_detail(v, back) + vac_articles_html(v))
        t = region(t, "vach", f"Схожі вакансії — {COUNTRY_IN.get(v['country'], v['country'])}" if v["country"] in COUNTRY_IN else "Схожі вакансії")
        t = region(t, "grid", grid_html(similar))
        t = region(t, "text", text_section("Шукаєте інші варіанти?", [], None, live, None))
        t = inner(t)
        write(path, t)
        sitemap.append((path, st_["mod"], "daily", "0.7"))

    # статті
    hot = sort_list(items)[:12]
    sdir = os.path.join(ROOT, "statti")
    if os.path.isdir(sdir):
        shutil.rmtree(sdir)
    for a in ARTICLES:
        path = f"/statti/{a['slug']}/"
        cr = [("Головна", "/"), ("Статті", "/statti/"), (a["h1"], path)]
        avs, ah2, amore = article_vacs(a, items, live)
        lds = [article_ld(a, path), crumbs_ld(cr)] + [x for x in [article_faq_ld(a)] if x]
        t = region(tpl, "head", head(a["title"], a["desc"], path, lds, {"ids": [v["id"] for v in avs]}))
        t = region(t, "hero", "\n  " + article_page(a) + "<style>#cos,#fbar,.fmeta{display:none!important}@media(min-width:1000px){#grid{grid-template-columns:repeat(2,minmax(0,1fr))}}</style>  ")
        t = region(t, "vach", ah2)
        t = region(t, "grid", grid_html(avs, 4))
        t = region(t, "vacmore", f'<div class="more"><a class="btn ghost" href="{amore[0]}">{esc(amore[1])}</a></div>')
        t = region(t, "text", "")
        t = region(t, "foot", article_foot(a, live))
        t = inner(t)
        write(path, t)
        sitemap.append((path, "-".join(reversed(a["updated"].split("."))), "monthly", "0.6"))
    path = "/statti/"
    cr = [("Головна", "/"), ("Статті", path)]
    t = region(tpl, "head", head("Статті про роботу за кордоном для українців | Вдало",
                                 "Корисні гайди: скільки на руки в Польщі, документи, договір доручення чи трудовий, робота без знання мови, як уникнути шахраїв.",
                                 path, [crumbs_ld(cr), statti_list_ld(path)], {"ids": [v["id"] for v in hot]}))
    t = region(t, "hero", "\n  " + crumbs([("Головна", "/"), ("Статті", "")])
               + '\n  <section id="hero"><div class="statti-head"><h1>Статті про роботу за кордоном</h1><p>Простими словами про документи, договори, дорогу й безпеку — щоб ви їхали підготовленими.</p></div>'
               + statti_hub_html() + "</section>\n  ")
    t = region(t, "vach", "Вакансії, відкриті зараз")
    t = region(t, "grid", grid_html(hot))
    t = region(t, "text", text_section("Напрямки", [], None, live, None))
    t = inner(t)
    write(path, t)
    sitemap.append((path, TODAY.isoformat(), "weekly", "0.6"))

    # власні дані: /statystyka/ (+ data/statystyka.csv, data/history.json)
    st_page = stat_page(items)
    if st_page:
        t = region(tpl, "head", head(STAT_TITLE, STAT_DESC, STAT_PATH, [st_page[1], crumbs_ld([("Головна", "/"), (STAT_H1, STAT_PATH)])], {"ids": [v["id"] for v in hot]}))
        t = region(t, "hero", "\n  " + st_page[0])
        t = region(t, "vach", "Вакансії, відкриті зараз")
        t = region(t, "grid", grid_html(hot))
        t = region(t, "text", text_section("Напрямки", [], None, live, None))
        t = inner(t)
        write(STAT_PATH, t)
        sitemap.append((STAT_PATH, TODAY.isoformat(), "daily", "0.8"))

    # калькулятор «брутто → на руки»: /kalkulator-zarplaty/
    N = SEC.NETTO
    n_hero, n_faq = netto_page()
    t = region(tpl, "head", head(N["title"], N["desc"], N["path"], [n_faq, crumbs_ld([("Головна", "/"), (N["h1"], N["path"])])], {"ids": [v["id"] for v in hot]}))
    t = region(t, "hero", "\n  " + n_hero)
    t = region(t, "vach", "Вакансії, відкриті зараз")
    t = region(t, "grid", grid_html(hot))
    t = region(t, "text", text_section("Напрямки", [], None, live, None))
    t = inner(t)
    write(N["path"], t)
    sitemap.append((N["path"], "-".join(reversed(N["updated"].split("."))), "monthly", "0.8"))

    # сторінки розділів: Як це працює, Приведи друга, Питання, Контакти, Про нас
    ch = '<svg class="i"><use href="#i-chev"/></svg>'
    cta = '<div class="ph-cta"><a class="btn" href="#apply">Залишити заявку</a><a class="btn ghost" href="/#vacancies">Переглянути вакансії</a></div>'

    def phead(P, with_cta=True):
        return (crumbs([("Головна", "/"), (P["h1"], "")])
                + f'\n  <section id="hero"><div class="page-head"><h1>{esc(P["h1"])}</h1><p class="lead">{esc(P["lead"])}</p>{cta if with_cta else ""}</div></section>\n')

    def cards(lst, cls="kgrid"):
        return f'<div class="{cls}">' + "".join(f'<div class="card"><h3>{esc(a)}</h3><p>{esc(b)}</p></div>' for a, b in lst) + "</div>"

    faq_qa = [(re.sub(r"<[^>]+>", "", q), re.sub(r"<[^>]+>", "", a)) for q, a in re.findall(r"<details><summary>(.*?)</summary><p>(.*?)</p></details>", FAQ, re.S)]
    for key in SEC.ORDER:
        P = SEC.PAGES[key]
        path = P["path"]
        cr = [("Головна", "/"), (P["h1"], path)]
        ld = [crumbs_ld(cr)]
        blocks, faq, apply_ = "", "", APPLY
        if key == "how":
            hero = phead(P) + ('\n  <section id="steps" aria-labelledby="steps-h"><div class="sec-head"><div><h2 id="steps-h">Шість кроків до роботи</h2></div></div>'
                               + cards(SEC.STEPS, "steps6") + "</section>\n")
            blocks = sec("doroha", path) + sec("safe") + sec("village")
            faq = FAQ
        elif key == "friend":
            fr = sec("friend").replace('<h2 id="friend-h">Приведи друга — отримай бонус</h2>', '<h2 id="friend-h">Отримайте особисте посилання</h2>')
            hero = (phead(P, False) + "\n" + fr
                    + '  <section aria-labelledby="rc-h"><div class="sec-head"><div><h2 id="rc-h">Як це працює</h2></div></div>' + cards(SEC.REF_CARDS) + "</section>\n"
                    + '  <section aria-labelledby="rq-h"><div class="sec-head"><div><h2 id="rq-h">Питання про бонус</h2></div></div><div class="faq">'
                    + "".join(f"<details><summary>{esc(q)}</summary><p>{esc(a)}</p></details>" for q, a in SEC.REF_QA) + "</div></section>\n")
            blocks = sec("how")
        elif key == "faq":
            f = re.sub(r'<a class="sec-more" href="/pytannia/">.*?</a>', "", FAQ).replace('>Часті питання</h2>', '>Відповіді на питання</h2>')
            hero = phead(P, False) + "\n" + f + "\n"
            blocks = sec("safe")
            ld.append({"@context": "https://schema.org", "@type": "FAQPage",
                       "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq_qa]})
        elif key == "contacts":
            office = ('\n  <section id="office" aria-labelledby="off-h"><h2 id="off-h" class="sr-only" style="position:absolute;left:-9999px">Офіс і телефон</h2><div class="kgrid">'
                      '<div class="card"><h3>Офіс у Києві</h3><p>вул. Джона Маккейна, 7, офіс 169</p><p><b>Пн–пт, 10:00–17:00</b></p><p style="color:var(--muted)">Перед візитом радимо зателефонувати й домовитися про час.</p>'
                      f'<p style="margin-top:14px"><a class="btn ghost" href="https://www.google.com/maps/search/?api=1&amp;query=Київ,+вулиця+Джона+Маккейна,+7" target="_blank" rel="noopener">Відкрити на мапі</a></p></div>'
                      '<div class="card"><h3>Телефон і месенджери</h3><p><a href="tel:+380660050060" data-ch="phone" style="font-weight:800;font-size:22px">+380 66 005 00 60</a></p>'
                      '<p style="color:var(--muted)">Telegram, Viber і WhatsApp — за цим самим номером. Пишіть, як вам зручніше.</p>'
                      '<p style="margin-top:12px">E-mail: <a href="mailto:info@vdalo-robota.com.ua" data-ch="email" style="font-weight:700">info@vdalo-robota.com.ua</a></p></div>'
                      "</div></section>\n")
            hero = phead(P, False) + office + "\n" + APPLY
            apply_ = ""
            ld.append(ORG)
        else:  # about
            prose = "".join(f"<h2>{esc(h)}</h2>" + "".join(f"<p>{esc(x)}</p>" for x in ps) for h, ps in SEC.ABOUT)
            hero = (phead(P) + f'\n  <section id="about" aria-label="Про компанію"><div class="prose">{prose}</div></section>\n'
                    + '  <section id="about-qa" aria-labelledby="aq-h"><div class="sec-head"><div><h2 id="aq-h">Коротко про «Вдало»: питання й відповіді</h2></div></div><div class="faq">'
                    + "".join(f"<details open><summary>{esc(q)}</summary><p>{esc(a)}</p></details>" for q, a in SEC.ABOUT_QA) + "</div></section>\n")
            ld.append({"@context": "https://schema.org", "@type": "FAQPage",
                       "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in SEC.ABOUT_QA]})
            blocks = sec("why", path) + sec("village") + sec("doroha")
            ld.append(ORG)
        t = region(tpl, "head", head(P["title"], P["desc"], path, ld, {"ids": [v["id"] for v in hot]}))
        t = region(t, "hero", "\n  " + hero + "  ")
        t = region(t, "vach", "Вакансії, відкриті зараз")
        t = region(t, "grid", grid_html(hot))
        t = region(t, "apply", apply_)
        t = region(t, "text", text_section("Напрямки", [], None, live, None))
        t = inner(t, blocks, faq)
        write(path, t)
        sitemap.append((path, TODAY.isoformat(), "monthly", "0.7"))

    # ---------- Конфіденційність ----------
    P = SEC.PAGES["privacy"]
    path = P["path"]
    prose = "".join(f"<h2>{esc(h)}</h2>" + "".join(f"<p>{esc(x)}</p>" for x in ps) for h, ps in SEC.PRIVACY)
    hero = phead(P, False) + f'\n  <section id="about" aria-label="Політика конфіденційності"><div class="prose">{prose}</div></section>\n'
    t = region(tpl, "head", head(P["title"], P["desc"], path, [crumbs_ld([("Головна", "/"), (P["h1"], path)])], {"ids": [v["id"] for v in hot]}))
    t = region(t, "hero", "\n  " + hero + "<style>.marq,#countries,#cos,#vacancies{display:none!important}</style>  ")
    t = region(t, "vach", "Вакансії, відкриті зараз")
    t = region(t, "grid", grid_html(hot))
    t = region(t, "apply", "")
    t = region(t, "text", "")
    t = inner(t, "", "")
    write(path, t)
    sitemap.append((path, TODAY.isoformat(), "yearly", "0.3"))

    # ---------- Роботодавцям ----------
    HIDE_VAC = "<style>.marq,#countries,#cos,#vacancies{display:none!important}</style>"
    P = SEC.PAGES["employers"]
    path = P["path"]
    opt = lambda xs: "".join(f'<option>{esc(x)}</option>' for x in xs)
    emp_form = f'''
  <section id="emp" aria-labelledby="emp-h">
    <div class="apply">
      <div>
        <h2 id="emp-h">Залиште запит на працівників</h2>
        <p class="lead">Опишіть, кого шукаєте, — менеджер зв’яжеться з вами протягом робочого дня й запропонує кандидатів.</p>
        <div class="contacts">
          <a class="contact" href="tel:+380660050060" data-ch="phone"><span class="ic ph" style="color:var(--bg)"><svg class="i"><use href="#i-phone"/></svg></span><span>+380 66 005 00 60<small>Телефон, Telegram, Viber, WhatsApp</small></span><svg class="i chev"><use href="#i-chev"/></svg></a>
          <a class="contact" href="mailto:info@vdalo-robota.com.ua" data-ch="email"><span class="ic ph" style="color:var(--bg)"><svg class="i"><use href="#i-send"/></svg></span><span>info@vdalo-robota.com.ua<small>Пошта для роботодавців і партнерів</small></span><svg class="i chev"><use href="#i-chev"/></svg></a>
          <a class="contact" href="https://t.me/+380660050060" data-ch="telegram"><span class="ic tg"><svg class="i"><use href="#i-send"/></svg></span><span>Telegram<small>Відкрити чат</small></span><svg class="i chev"><use href="#i-chev"/></svg></a>
          <a class="contact" href="https://wa.me/380660050060" data-ch="whatsapp"><span class="ic wa"><svg class="i"><use href="#i-round"/></svg></span><span>WhatsApp<small>Відкрити чат</small></span><svg class="i chev"><use href="#i-chev"/></svg></a>
        </div>
      </div>
      <div class="form-card">
        <form class="lead-form" id="emp-form" method="post" action="#" novalidate>
          <div class="row2">
            <div><label class="lbl" for="e-company">Компанія</label><input id="e-company" name="company" autocomplete="organization" required></div>
            <div><label class="lbl" for="e-contact">Контактна особа</label><input id="e-contact" name="contact_name" autocomplete="name" required></div>
          </div>
          <div class="row2">
            <div><label class="lbl" for="e-phone">Телефон</label><input id="e-phone" name="phone" type="tel" autocomplete="tel" placeholder="+48 …"></div>
            <div><label class="lbl" for="e-email">E-mail</label><input id="e-email" name="email" type="email" autocomplete="email"></div>
          </div>
          <div class="row2">
            <div><label class="lbl" for="e-country">Країна</label><select id="e-country" name="country">{opt(["Польща", "Литва", "Чехія", "Словаччина", "Інша країна"])}</select></div>
            <div><label class="lbl" for="e-city">Місто</label><input id="e-city" name="city"></div>
          </div>
          <div class="row2">
            <div><label class="lbl" for="e-workers">Скільки працівників потрібно</label><input id="e-workers" name="workers" inputmode="numeric" placeholder="10"></div>
            <div><label class="lbl" for="e-start">Коли потрібні</label><input id="e-start" name="start_when" placeholder="З 1 грудня"></div>
          </div>
          <div><label class="lbl" for="e-pos">Позиції та умови</label><textarea id="e-pos" name="positions" required placeholder="Наприклад: комплектувальник на склад, 2 зміни, ставка, житло"></textarea></div>
          <div><label class="lbl" for="e-note">Коментар (необов’язково)</label><textarea id="e-note" name="note"></textarea></div>
          <div class="hp" aria-hidden="true"><label for="e-website">Сайт</label><input id="e-website" name="website" tabindex="-1" autocomplete="off"></div>
          <p class="err" id="emp-err" role="alert"></p>
          <button class="btn wide" type="submit" id="emp-submit">Надіслати запит</button>
          <p class="hint">Надсилаючи запит, ви погоджуєтеся на обробку контактних даних відповідно до <a href="#privacy">політики конфіденційності</a>.</p>
        </form>
        <div class="done" id="emp-sent">
          <div class="sent-ic"><svg class="i"><use href="#i-check"/></svg></div>
          <p><b>Дякуємо! Запит отримано.</b></p>
          <p>Менеджер зв’яжеться з вами протягом робочого дня.</p>
          <button class="btn ghost" type="button" data-emp-again>Надіслати ще один запит</button>
        </div>
        <div class="done" id="emp-fallback">
          <p><b>Залишився один крок.</b> Надішліть запит нам у месенджер — текст уже готовий:</p>
          <div class="msg" id="emp-msg"></div>
          <div class="send-row">
            <a class="msgr" id="emp-wa" href="https://wa.me/380660050060" data-ch="whatsapp"><span class="dot wa"></span>WhatsApp</a>
            <a class="msgr" href="https://t.me/+380660050060" data-ch="telegram" data-emp-copy><span class="dot tg"></span>Telegram</a>
            <a class="msgr" href="viber://chat?number=%2B380660050060" data-ch="viber" data-emp-copy><span class="dot vb"></span>Viber</a>
          </div>
          <button class="btn ghost" type="button" data-emp-again>Заповнити ще раз</button>
        </div>
      </div>
    </div>
  </section>
  <script>addEventListener("DOMContentLoaded", function(){{ {open(os.path.join(ROOT, "app", "employer.js"), encoding="utf-8").read()} }});</script>
'''
    hero = (crumbs([("Головна", "/"), (P["h1"], "")]) + HIDE_VAC
            + f'\n  <section id="hero"><div class="page-head"><h1>{esc(P["h1"])}</h1><p class="lead">{esc(P["lead"])}</p>'
            + '<div class="ph-cta"><a class="btn" href="#emp">Залишити запит</a><a class="btn ghost" href="tel:+380660050060" data-ch="phone">+380 66 005 00 60</a></div></div></section>\n'
            + '\n  <section aria-labelledby="eo-h"><div class="sec-head"><div><h2 id="eo-h">Що ми робимо для роботодавців</h2></div></div>' + cards(SEC.EMP_OFFER) + "</section>\n"
            + '\n  <section aria-labelledby="es-h"><div class="sec-head"><div><h2 id="es-h">Як ми працюємо</h2></div></div>' + cards(SEC.EMP_STEPS, "steps6 s4") + "</section>\n"
            + '\n  <section aria-labelledby="ef-h"><div class="sec-head"><div><h2 id="ef-h">Кого підбираємо</h2><p>Працівників для Польщі, Литви, Чехії та Словаччини — з досвідом і без, поодинці, парами й бригадами.</p></div></div>'
            + '<div class="mn-chips emp-chips">' + "".join(f"<span>{esc(x)}</span>" for x in SEC.EMP_FIELDS) + "</div></section>\n")
    ld = [crumbs_ld([("Головна", "/"), (P["h1"], path)]), ORG]
    t = region(tpl, "head", head(P["title"], P["desc"], path, ld))
    t = region(t, "hero", "\n  " + hero + "  ")
    t = region(t, "vach", "Вакансії")
    t = region(t, "grid", "")
    t = region(t, "apply", emp_form)
    t = region(t, "text", "")
    t = inner(t)
    write(path, t)
    sitemap.append((path, TODAY.isoformat(), "monthly", "0.7"))

    # ---------- Особистий кабінет ----------
    P = SEC.PAGES["cabinet"]
    path = P["path"]
    hero = (crumbs([("Головна", "/"), (P["h1"], "")]) + HIDE_VAC
            + f'\n  <section id="hero"><div class="page-head"><h1>{esc(P["h1"])}</h1><p class="lead">{esc(P["lead"])}</p></div></section>\n'
            + '\n  <section id="cab" aria-live="polite"><div class="cab-load">Завантаження…</div></section>\n'
            + "  <script>addEventListener(\"DOMContentLoaded\", function(){ " + open(os.path.join(ROOT, "app", "kabinet.js"), encoding="utf-8").read() + " });</script>\n")
    t = region(tpl, "head", head(P["title"], P["desc"], path, [crumbs_ld([("Головна", "/"), (P["h1"], path)])], None, robots="noindex"))
    t = region(t, "hero", "\n  " + hero + "  ")
    t = region(t, "vach", "Вакансії")
    t = region(t, "grid", "")
    t = region(t, "apply", "")
    t = region(t, "text", "")
    t = inner(t, sec("how"))
    write(path, t)

    # 404 — для закритих вакансій і старих посилань
    t = region(tpl, "head", head("Сторінку не знайдено | Вдало", "Можливо, вакансію вже закрито. Перегляньте актуальні вакансії.", "/404.html", (), None, robots="noindex"))
    t = region(t, "hero", region(hero_tpl, "h1", h1_block("Цю вакансію вже закрито", "Або сторінку перенесено. Нижче — актуальні вакансії, оновлені сьогодні. Можна також залишити заявку — підберемо схожу.")))
    t = region(t, "vach", "Актуальні вакансії")
    t = region(t, "grid", grid_html(items))
    t = region(t, "text", text_section("Напрямки", [], None, live, None))
    t = inner(t)
    write("404.html", t)

    # видалити посадкові сторінки, які зараз порожні
    for p in PAGES:
        if p not in [x for x, _ in live]:
            d = os.path.join(ROOT, p["slug"])
            if os.path.isdir(d):
                shutil.rmtree(d)

    # ---------- мовні версії /ru/ /en/ /pl/ ----------
    def page_file(p):
        return os.path.join(ROOT, p.strip("/"), "index.html") if p.endswith("/") and p != "/" else os.path.join(ROOT, p.strip("/") or "index.html")
    uk_pages = ["/" if p == "index.html" else p for p in dict.fromkeys(WRITTEN)]
    segs = set(i18n.vacancy_segments(items))
    js = set()
    for p in uk_pages:
        h = open(page_file(p), encoding="utf-8").read()
        segs |= i18n.segments_from_html(h)
        js |= i18n.js_literals(h)
    segs |= js
    months = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня", "вересня", "жовтня", "листопада", "грудня"]
    os.makedirs(i18n.DICT_DIR, exist_ok=True)
    json.dump(sorted(segs), open(os.path.join(i18n.DICT_DIR, "_segments.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    app_keys = {ln.split(" ¦ ")[0].strip() for ln in open(os.path.join(i18n.SRC_DIR, "07_app.txt"), encoding="utf-8") if " ¦ " in ln and not ln.startswith("#")}
    rt_keys = app_keys | js | set(i18n.vacancy_segments(items)) | set(months) | {"Заїзд", "І", "О", "Н", "Л", "Т", "М", "В", "Ю", "Г", "НП", "А", "С", "К", "Р", "Брно", "Вроцлава", "Гданська", "Лодзі", "Любіна", "Острави", "Пльзеня", "Познані", "Гданськ"}
    for p in uk_pages:  # hreflang і на українських сторінках
        if p == "404.html":
            continue
        f = page_file(p)
        h = open(f, encoding="utf-8").read()
        h = re.sub(r'\n<link rel="alternate" hreflang="[^"]*" href="[^"]*">', "", h)
        h = re.sub(r'(<link rel="canonical" href="[^"]*">)', lambda m: m.group(1) + "\n" + i18n.alternates(p, SITE), h, count=1)
        open(f, "w", encoding="utf-8").write(h)
    # описи вакансій і компаній + поля вакансій, яких немає в словнику, — цілими текстами
    whole = i18n.desc_texts(items)
    for lang in i18n.LANGS:
        _t = i18n.Tr(i18n.load(lang), lang)
        whole += [x for x in sorted(i18n.vacancy_segments(items)) if x not in whole and i18n.CYR.search(_t.text(x)) and (lang != "ru" or _t.text(x) == x)]
    i18n.auto_translate(whole)
    for lang in i18n.LANGS:
        d = i18n.load(lang)
        ex = i18n.load_desc(lang)
        ex = {k: v for k, v in ex.items() if k in whole}
        for k, v in ex.items():
            if len(k) <= 60 and k not in d:
                d[k] = v
        frozen = set(x for x in i18n.desc_texts(items) if x not in ex)
        # короткі описи в картках (/statti/, посадкові): або повний переклад, обрізаний так само, або оригінал —
        # без часткової підстановки окремих слів словника
        for x in i18n.desc_texts(items):
            sx = vdesc_short(x)
            if sx == x or not i18n.CYR.search(sx):
                continue
            if x in ex:
                ex[sx] = vdesc_short(ex[x])
            else:
                frozen.add(sx)
        tr = i18n.Tr(d, lang, ex, frozen)
        ldir = os.path.join(ROOT, lang)
        if os.path.isdir(ldir):
            shutil.rmtree(ldir)
        os.makedirs(ldir)
        json.dump({"d": i18n.runtime_dict(d, rt_keys), "x": ex, "k": sorted(frozen), "r": [[rx, rep.replace("\\", "$"), i in i18n.PRE] for i, (rx, rep) in enumerate((r, x[lang]) for r, x in i18n.RULES if lang in x)]},
                  open(os.path.join(ldir, "i18n.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
        for p in uk_pages:
            if p == "404.html":
                continue
            h = open(page_file(p), encoding="utf-8").read()
            out = i18n.translate_html(h, lang, p, SITE, tr)
            f = os.path.join(ldir, p.strip("/"), "index.html") if p != "/" else os.path.join(ldir, "index.html")
            os.makedirs(os.path.dirname(f), exist_ok=True)
            open(f, "w", encoding="utf-8").write(out)
    for path, lm, cf, pr in list(sitemap):
        for lang in i18n.LANGS:
            sitemap.append(("/" + lang + path, lm, cf, pr))

    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, lm, cf, pr in sitemap:
        sm.append(f"  <url><loc>{SITE}{path}</loc><lastmod>{lm}</lastmod><changefreq>{cf}</changefreq><priority>{pr}</priority></url>")
    sm.append("</urlset>")
    open(os.path.join(ROOT, "sitemap.xml"), "w", encoding="utf-8").write("\n".join(sm) + "\n")
    json.dump(new_state, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=0, sort_keys=True)
    print(f"OK: головна + {len(live)} посадкових + {len(items)} сторінок вакансій; sitemap: {len(sitemap)} URL")
    for p, lst in live:
        print(f"  /{p['slug']}/  {len(lst)}")
    # редакторська перевірка статей (посилання, title/desc, FAQ) — лише звіт, збірку не зупиняє
    try:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import check_articles
        check_articles.main([])
    except Exception as e:  # noqa: BLE001
        print("check_articles: не вдалося виконати перевірку:", e)


if __name__ == "__main__":
    main()
