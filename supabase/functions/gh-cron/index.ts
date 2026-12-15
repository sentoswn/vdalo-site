// Запуск GitHub Actions за розкладом із бази: розклад самого GitHub ненадійний (пропускає запуски на години й дні).
// Щохвилини pg_cron викликає public.gh_cron_tick(); коли настав час із таблиці gh_cron, вона кличе цю функцію.
// Функція бере в бази, що запускати (gh_cron_due), і запускає workflow через GitHub API (workflow_dispatch).
// Що і коли — вирішує лише база, тому виклик іззовні нічого зайвого не запустить.
// Невдалу спробу база повторює кожні ~5 хв; результат кожної — у public.gh_cron_log.
// Секрет GH_DISPATCH_TOKEN: токен GitHub лише на цей репозиторій з правом Actions — Read and write.
// Його власник додає в секрети репозиторію, а в Supabase переносить .github/workflows/supabase.yml.
// Імпортів немає навмисно: так логіку можна перевірити поза Supabase на підставних відповідях.
const REPO = "sentoswn/vdalo-site";

type Env = (k: string) => string | undefined;
type Due = { wf: string; title: string; slot: string };

export async function run(env: Env, f: typeof fetch) {
  const base = env("SUPABASE_URL"), srk = env("SUPABASE_SERVICE_ROLE_KEY") || "";
  const dbh = { apikey: srk, Authorization: "Bearer " + srk, "Content-Type": "application/json" };
  const rpc = async (fn: string, args: unknown) => {
    const r = await f(base + "/rest/v1/rpc/" + fn, { method: "POST", headers: dbh, body: JSON.stringify(args) });
    if (!r.ok) throw new Error(fn + " " + r.status);
    return await r.json();
  };
  const token = env("GH_DISPATCH_TOKEN");
  const gh = (wf: string, path: string, init: RequestInit = {}) =>
    f("https://api.github.com/repos/" + REPO + "/actions/workflows/" + wf + path, {
      ...init,
      headers: { Authorization: "Bearer " + token, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "vdalo-gh-cron", "Content-Type": "application/json" },
    });

  const due = (await rpc("gh_cron_due", {})) as Due[];
  const out: { wf: string; status: string; note: string }[] = [];
  for (const d of due || []) {
    let status = "fail", note = "";
    try {
      if (!token) note = "GH_DISPATCH_TOKEN не задано";
      else {
        const lr = await gh(d.wf, "/runs?per_page=10");
        if (!lr.ok) note = "GitHub " + lr.status + " (список запусків)";
        else {
          const runs = ((await lr.json()).workflow_runs || []) as { status: string }[];
          if (runs.some((x) => x.status !== "completed")) { status = "skip"; note = "такий запуск уже виконується"; }
          else {
            const r = await gh(d.wf, "/dispatches", { method: "POST", body: JSON.stringify({ ref: "main" }) });
            if (r.status === 204) status = "ok";
            else note = "GitHub " + r.status + " (запуск)";
          }
        }
      }
    } catch (e) {
      note = "мережа: " + String((e as Error)?.message || e).slice(0, 120);
    }
    const alert = await rpc("gh_cron_done", { p_wf: d.wf, p_slot: d.slot, p_status: status, p_note: note || null });
    if (alert === true) await tell(env, f, dbh, "Вдало: база не змогла запустити «" + d.title + "» на GitHub (" + note + "). Працює лише запасний розклад GitHub, а він пропускає запуски. Найчастіша причина — закінчився строк дії токена GH_DISPATCH_TOKEN.");
    out.push({ wf: d.wf, status, note });
  }
  return { ok: true, runs: out };
}

// Повідомлення власникам (адміни CRM) від бота — не частіше ніж раз на день (вирішує gh_cron_done).
async function tell(env: Env, f: typeof fetch, dbh: Record<string, string>, text: string) {
  const bot = env("TELEGRAM_BOT_TOKEN");
  if (!bot) return;
  try {
    const r = await f(env("SUPABASE_URL") + "/rest/v1/profiles?select=tg_id&role=eq.admin&tg_id=not.is.null", { headers: dbh });
    for (const p of (r.ok ? await r.json() : []) as { tg_id: number | string }[]) {
      await f("https://api.telegram.org/bot" + bot + "/sendMessage", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: p.tg_id, text, disable_web_page_preview: true }),
      }).catch(() => null);
    }
  } catch (_e) { /* не вдалося написати — запис у журналі лишається */ }
}

// deno-lint-ignore no-explicit-any
const D = (globalThis as any).Deno;
if (D?.serve) {
  D.serve(async () => {
    let body: unknown, code = 200;
    try { body = await run((k) => D.env.get(k), fetch); }
    catch (e) { body = { ok: false, error: String((e as Error)?.message || e).slice(0, 200) }; code = 500; }
    return new Response(JSON.stringify(body), { status: code, headers: { "Content-Type": "application/json" } });
  });
}
