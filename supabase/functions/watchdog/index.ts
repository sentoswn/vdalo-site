// Сторож робочого часу: надсилає власникам у Telegram сповіщення про менеджерів
// (хто не з’явився, хто довго неактивний) і підсумок робочого дня.
// Кожні 10 хв її викликає сама база (pg_cron + pg_net, див. schema.sql) — розклад GitHub Actions ненадійний.
// Що саме і кому писати, вирішує public.work_alerts(): вона ж позначає надіслане, тож повторний виклик
// (звідси, з GitHub чи ззовні) нічого не дублює.
// Кожен запуск лишає рядок у public.watchdog_log (час, скільки доставлено, помилка) — без імен і текстів.
import { createClient } from "npm:@supabase/supabase-js@2";

const json = (o: unknown, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// Одне повідомлення, до 3 спроб (мережа, 429, 5xx). Повертає "" або причину відмови.
async function send(bot: string, chat: number | string, text: string): Promise<string> {
  let err = "";
  for (let i = 0; i < 3; i++) {
    try {
      const r = await fetch("https://api.telegram.org/bot" + bot + "/sendMessage", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chat, text, disable_web_page_preview: true }),
      });
      const j = await r.json().catch(() => ({}));
      if (r.ok && j.ok) return "";
      err = "Telegram " + r.status + (j.description ? ": " + String(j.description).slice(0, 120) : "");
      if (r.status !== 429 && r.status < 500) return err;      // заблокував бота, немає чату — повтор не допоможе
      await sleep(1000 * (Number(j.parameters?.retry_after) || i + 1));
    } catch (e) {
      err = "мережа: " + String((e as Error)?.message || e).slice(0, 120);
      await sleep(1000 * (i + 1));
    }
  }
  return err;
}

Deno.serve(async () => {
  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
  const bot = Deno.env.get("TELEGRAM_BOT_TOKEN");
  let sent = 0, failed = 0, note = "";
  if (!bot) note = "TELEGRAM_BOT_TOKEN не задано";
  else {
    const { data, error } = await sb.rpc("work_alerts");
    if (error) note = "work_alerts: " + error.message.slice(0, 200);
    else for (const row of (data || []) as { chat: number | string; msg: string }[]) {
      const e = await send(bot, row.chat, row.msg);
      if (e) { failed++; if (!note) note = e; } else sent++;
    }
  }
  await sb.from("watchdog_log").insert({ sent, failed, note: note || null });
  // журнал тримаємо 14 днів
  await sb.from("watchdog_log").delete().lt("at", new Date(Date.now() - 14 * 86400e3).toISOString());
  return json({ ok: !note, sent, failed, note: note || undefined });
});
