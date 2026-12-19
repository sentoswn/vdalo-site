/* Спливаюче вікно «Передзвоніть мені»: номер + будній день + час (9:00–20:00 за Києвом, кожні 15 хв).
   Заявка йде в CRM (Supabase, leads.callback_at → задача «Передзвонити») і в Google-таблицю / Telegram-групу (Apps Script).
   Показується один раз: через 35 с на сайті або коли людина збирається піти (курсор до верху вікна); після закриття — не частіше ніж раз на 3 дні. */
(function(){
  if (window.__vdCb) return; window.__vdCb = 1;
  if (/^\/(crm|kabinet|v|employer|robotodavtsiam)\b/.test(location.pathname)) return;
  var LEADS = "https://script.google.com/macros/s/AKfycbzt87VLFDpZYR13V56RsBHyjLm0q_P1teyIWZAHMQvc8WinxwyTUi4N0Bx27t2kUTGS9Q/exec";
  var K = "vdalo_cb", DAY = 864e5;
  function st(){ try { return JSON.parse(localStorage.getItem(K) || "{}"); } catch (e) { return {}; } }
  function save(o){ try { localStorage.setItem(K, JSON.stringify(o)); } catch (e) {} }
  var s = st(); if (s.done || (s.closed && Date.now() - s.closed < 3 * DAY)) return;
  var lang = (document.documentElement.lang || "uk").slice(0, 2);
  var T = {
    uk: {t: "Передзвонимо вам безкоштовно", p: "Залиште номер — підберемо роботу під вас і розповімо про умови. Оберіть зручний день і час.", ph: "Ваш телефон", nm: "Ім’я (необов’язково)", d: "День", h: "Час (за Києвом)", b: "Чекаю дзвінка", ok: "Дякуємо! Передзвонимо ", err: "Вкажіть номер телефону повністю", fail: "Не вдалося надіслати. Спробуйте ще раз або напишіть нам.", today: "Сьогодні", tom: "Завтра", wd: ["Нд","Пн","Вт","Ср","Чт","Пт","Сб"], at: " о ", close: "Закрити"},
    ru: {t: "Перезвоним вам бесплатно", p: "Оставьте номер — подберём работу под вас и расскажем об условиях. Выберите удобный день и время.", ph: "Ваш телефон", nm: "Имя (необязательно)", d: "День", h: "Время (по Киеву)", b: "Жду звонка", ok: "Спасибо! Перезвоним ", err: "Укажите номер телефона полностью", fail: "Не удалось отправить. Попробуйте ещё раз или напишите нам.", today: "Сегодня", tom: "Завтра", wd: ["Вс","Пн","Вт","Ср","Чт","Пт","Сб"], at: " в ", close: "Закрыть"},
    pl: {t: "Oddzwonimy bezpłatnie", p: "Zostaw numer — dobierzemy pracę dla Ciebie i opowiemy o warunkach. Wybierz dogodny dzień i godzinę.", ph: "Twój telefon", nm: "Imię (opcjonalnie)", d: "Dzień", h: "Godzina (czas kijowski)", b: "Czekam na telefon", ok: "Dziękujemy! Oddzwonimy ", err: "Podaj pełny numer telefonu", fail: "Nie udało się wysłać. Spróbuj ponownie lub napisz do nas.", today: "Dziś", tom: "Jutro", wd: ["Nd","Pn","Wt","Śr","Cz","Pt","Sb"], at: " o ", close: "Zamknij"},
    en: {t: "We'll call you back for free", p: "Leave your number — we'll find a job that suits you and explain the conditions. Pick a convenient day and time.", ph: "Your phone", nm: "Name (optional)", d: "Day", h: "Time (Kyiv)", b: "Call me back", ok: "Thank you! We'll call you ", err: "Please enter your full phone number", fail: "Couldn't send. Please try again or message us.", today: "Today", tom: "Tomorrow", wd: ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"], at: " at ", close: "Close"}
  }[lang] || null;
  if (!T) return;

  /* поточний київський час і зсув від UTC (+2 взимку, +3 влітку) */
  function kyivParts(d){ var o = {}; new Intl.DateTimeFormat("en-GB", {timeZone: "Europe/Kyiv", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", weekday: "short", hourCycle: "h23"})
    .formatToParts(d).forEach(function(p){ o[p.type] = p.value; }); return o; }
  function kyivOffset(y, m, d){ var t = new Date(Date.UTC(y, m - 1, d, 12)); var p = kyivParts(t); return (+p.hour - 12); }
  function days(){
    var out = [], now = new Date(), k = kyivParts(now), base = Date.UTC(+k.year, +k.month - 1, +k.day);
    for (var i = 0; out.length < 5 && i < 10; i++) {
      var dt = new Date(base + i * DAY), wd = dt.getUTCDay(); if (wd === 0 || wd === 6) continue;
      var y = dt.getUTCFullYear(), m = dt.getUTCMonth() + 1, d = dt.getUTCDate(), hours = [];
      for (var t = 9 * 60; t <= 20 * 60; t += 15) if (i > 0 || t >= +k.hour * 60 + +k.minute + 30) hours.push(t);   // кожні 15 хв, сьогодні — не раніше ніж за 30 хв
      if (!hours.length) continue;
      var lbl = (i === 0 ? T.today : i === 1 ? T.tom : T.wd[wd]) + ", " + ("0" + d).slice(-2) + "." + ("0" + m).slice(-2);
      out.push({y: y, m: m, d: d, wd: wd, hours: hours, lbl: lbl});
    }
    return out;
  }

  var css = ".vcb-bg{position:fixed;inset:0;background:rgba(11,12,14,.45);z-index:2147483000;display:flex;align-items:center;justify-content:center;padding:16px;animation:vcbF .2s ease}" +
    ".vcb{background:#fff;color:#0b0c0e;border-radius:20px;max-width:420px;width:100%;padding:22px 20px 18px;box-shadow:0 20px 60px rgba(0,0,0,.25);position:relative;font:15px/1.45 inherit;max-height:calc(100vh - 32px);overflow:auto}" +
    ".vcb h3{margin:0 30px 6px 0;font-size:21px;line-height:1.2}.vcb p{margin:0 0 14px;color:#5a6370;font-size:14px}" +
    ".vcb-x{position:absolute;top:10px;right:10px;width:34px;height:34px;border:0;border-radius:50%;background:#eef1f4;font-size:20px;line-height:1;cursor:pointer;color:#0b0c0e}" +
    ".vcb input,.vcb select{width:100%;box-sizing:border-box;padding:12px 14px;border:1px solid #e2e6ea;border-radius:12px;font:inherit;font-size:16px;margin:0 0 10px;background:#fff;color:inherit}" +
    ".vcb label{display:block;font-size:13px;font-weight:600;margin:2px 0 6px}" +
    ".vcb-days{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 10px}.vcb-days button{flex:1 1 auto;padding:9px 10px;border:1px solid #e2e6ea;border-radius:999px;background:#fff;font:inherit;font-size:13px;font-weight:600;cursor:pointer;color:inherit;white-space:nowrap}" +
    ".vcb-days button[aria-pressed=true]{background:#0b0c0e;color:#fff;border-color:#0b0c0e}" +
    ".vcb-go{width:100%;padding:14px;border:0;border-radius:14px;background:#0b0c0e;color:#fff;font:inherit;font-size:16px;font-weight:700;cursor:pointer;margin-top:4px}.vcb-go:disabled{opacity:.6}" +
    ".vcb-err{color:#b42318;font-size:13px;margin:-4px 0 8px;min-height:0}.vcb-ok{font-size:17px;font-weight:700;padding:8px 40px 4px 0}" +
    "@keyframes vcbF{from{opacity:0}to{opacity:1}}@media(max-width:480px){.vcb-bg{align-items:flex-end;padding:0}.vcb{border-radius:20px 20px 0 0;max-width:none}}";

  function hm(t){ return ("0" + Math.floor(t / 60)).slice(-2) + ":" + ("0" + t % 60).slice(-2); }
  var shown = false;
  function E(x){ return String(x).replace(/[&<>"]/g, function(c){ return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]; }); }
  function show(){
    if (shown || st().done) return; var ds = days(); if (!ds.length) return;
    if ([].some.call(document.querySelectorAll("[aria-modal=true]"), function(x){ return !x.hidden && x.offsetParent !== null; })) { setTimeout(show, 15000); return; }   // не заважаємо відкритій вакансії/формі
    shown = true;
    var stEl = document.createElement("style"); stEl.textContent = css; document.head.appendChild(stEl);
    var bg = document.createElement("div"); bg.className = "vcb-bg";
    bg.innerHTML = '<div class="vcb" role="dialog" aria-modal="true" aria-labelledby="vcb-t"><button class="vcb-x" type="button" aria-label="' + E(T.close) + '">×</button>' +
      '<h3 id="vcb-t">' + E(T.t) + '</h3><p>' + E(T.p) + '</p>' +
      '<form novalidate><input type="tel" name="phone" autocomplete="tel" inputmode="tel" placeholder="' + E(T.ph) + ' +380…" required>' +
      '<input type="text" name="name" autocomplete="given-name" placeholder="' + E(T.nm) + '" maxlength="60">' +
      '<label>' + E(T.d) + '</label><div class="vcb-days">' + ds.map(function(d, i){ return '<button type="button" data-i="' + i + '" aria-pressed="' + (i === 0) + '">' + E(d.lbl) + '</button>'; }).join("") + '</div>' +
      '<label for="vcb-h">' + E(T.h) + '</label><select id="vcb-h" name="hour"></select>' +
      '<input type="text" name="website" tabindex="-1" autocomplete="off" style="position:absolute;left:-9999px;width:1px;height:1px" aria-hidden="true">' +
      '<div class="vcb-err" role="alert"></div><button class="vcb-go" type="submit">' + E(T.b) + '</button></form></div>';
    document.body.appendChild(bg);
    var f = bg.querySelector("form"), sel = f.hour, cur = 0;
    function fillHours(){ var d = ds[cur], v = sel.value; sel.innerHTML = d.hours.map(function(t){ return '<option value="' + t + '">' + hm(t) + '</option>'; }).join("");
      if (v && d.hours.indexOf(+v) >= 0) sel.value = v; }
    fillHours();
    bg.querySelector(".vcb-days").addEventListener("click", function(e){ var b = e.target.closest("button[data-i]"); if (!b) return; cur = +b.getAttribute("data-i");
      bg.querySelectorAll(".vcb-days button").forEach(function(x){ x.setAttribute("aria-pressed", x === b); }); fillHours(); });
    function close(){ bg.remove(); var o = st(); if (!o.done) { o.closed = Date.now(); save(o); } }
    bg.querySelector(".vcb-x").addEventListener("click", close);
    bg.addEventListener("click", function(e){ if (e.target === bg) close(); });
    document.addEventListener("keydown", function(e){ if (e.key === "Escape" && bg.isConnected) close(); });
    setTimeout(function(){ try { f.phone.focus({preventScroll: true}); } catch (e) {} }, 50);
    f.addEventListener("submit", function(e){
      e.preventDefault(); var err = bg.querySelector(".vcb-err"); err.textContent = "";
      if (f.website.value) { close(); return; }
      var raw = f.phone.value.trim(), dg = raw.replace(/\D/g, "");
      if (!/^\s*(\+|00)/.test(raw)) { if (dg.length === 10 && dg[0] === "0") dg = "38" + dg; else if (dg.length === 9) dg = "380" + dg; }
      dg = dg.replace(/^00/, "");
      if (dg.length < 10 || dg.length > 15) { err.textContent = T.err; f.phone.focus(); return; }
      var phone = dg.indexOf("380") === 0 && dg.length === 12 ? "+380 " + dg.slice(3, 5) + " " + dg.slice(5, 8) + " " + dg.slice(8, 10) + " " + dg.slice(10) : "+" + dg;
      var d = ds[cur], tm = +sel.value, h = Math.floor(tm / 60), mi = tm % 60, off = kyivOffset(d.y, d.m, d.d), pad = function(n){ return ("0" + n).slice(-2); };
      var iso = d.y + "-" + pad(d.m) + "-" + pad(d.d) + "T" + pad(h) + ":" + pad(mi) + ":00" + (off >= 0 ? "+" : "-") + pad(Math.abs(off)) + ":00";
      var when = ["Нд","Пн","Вт","Ср","Чт","Пт","Сб"][d.wd] + " " + pad(d.d) + "." + pad(d.m) + " о " + hm(tm) + " (Київ)";
      var name = f.name.value.trim(), note = "📞 Передзвонити: " + when + " — спливаюче вікно на сайті";
      var btn = f.querySelector(".vcb-go"); btn.disabled = true;
      var trk = window.VdaloTrack ? VdaloTrack.lead() : null, label = window.VdaloTrack ? VdaloTrack.label() : "";
      var src = "Спливаюче вікно «Передзвоніть мені»" + (label ? "; " + label : "");
      var row = {name: name || "Без імені", phone: phone, contact_mode: "Дзвінок", note: note, source: src, page: location.href, lang: lang, callback_at: iso};
      var crm = window.Vdalo ? Vdalo.sb().then(function(sbc){ if (!sbc) return; return sbc.from("leads").insert(trk ? Object.assign({}, row, trk) : row).then(function(r){
        if (r && r.error && trk) return sbc.from("leads").insert(row); }); }).catch(function(){}) : Promise.resolve();
      var sheet = fetch(LEADS, {method: "POST", body: JSON.stringify({name: name || "Без імені", phone: phone, vacancyId: "", vacancyTitle: "", mode: "Дзвінок", channel: "",
        note: note, source: src, page: location.href, website: ""})}).then(function(r){ return r.json(); }).then(function(j){ return !!(j && j.ok); }).catch(function(){ return false; });
      Promise.all([sheet, crm]).then(function(r){
        if (!r[0]) { btn.disabled = false; err.textContent = T.fail; return; }
        save({done: Date.now()});
        try { if (window.fbq) fbq("track", "Lead", {content_name: "callback"}); if (window.gtag) gtag("event", "generate_lead", {method: "callback_popup"}); } catch (x) {}
        bg.querySelector(".vcb").innerHTML = '<button class="vcb-x" type="button" aria-label="' + E(T.close) + '">×</button><div class="vcb-ok">' + E(T.ok + d.lbl.toLowerCase() + T.at + hm(tm)) + '</div><p>' + E(phone) + '</p>';
        bg.querySelector(".vcb-x").addEventListener("click", function(){ bg.remove(); });
        setTimeout(function(){ if (bg.isConnected) bg.remove(); }, 6000);
      });
    });
  }
  /* людина вже залишила заявку через основну форму — вікно не показуємо */
  document.addEventListener("submit", function(e){ if (e.target && e.target.id === "lead-form") { var o = st(); o.done = Date.now(); save(o); } }, true);
  setTimeout(show, 35000);
  setTimeout(function(){ document.addEventListener("mouseout", function(e){ if (!e.relatedTarget && e.clientY <= 0) show(); }); }, 8000);
})();
