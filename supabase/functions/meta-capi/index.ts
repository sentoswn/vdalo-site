// Передає в Meta (Conversions API для CRM) якість заявок з рекламних форм.
// Кожна заявка fb:<id> отримує події-етапи за статусом у CRM; Meta вчиться шукати людей,
// схожих на тих, хто реально підійшов (ціль «Максимальна кількість кваліфікованих лідів»).
// Ключ: app_secrets.meta_capi_token (Events Manager → набір даних → Налаштування → Conversions API → Створити маркер доступу).
import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const DATASET_ID = "2078454336180862";
const GRAPH = "https://graph.facebook.com/v21.0/";
const CORS = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info", "Access-Control-Allow-Methods": "POST, OPTIONS" };
const json = (o: unknown, status = 200) => new Response(JSON.stringify(o), { status, headers: { ...CORS, "Content-Type": "application/json" } });

// Етапи воронки (назви — як їх побачить Meta). Статус CRM → усі етапи, яких заявка досягла.
const STAGES: Record<string, string[]> = {
  contacted: ["Contacted"], dialog: ["Contacted"], noans: [], call: [], wrote: [],
  waiting: ["Contacted", "Qualified"], matched: ["Contacted", "Qualified"],
  departed: ["Contacted", "Qualified", "Departed"],
  working: ["Contacted", "Qualified", "Departed", "Working"],
  paid: ["Contacted", "Qualified", "Departed", "Working"],
  age: ["Disqualified"], novac: ["Disqualified"], rejected: ["Disqualified"],
};

const ageOf = (a: unknown) => { const n = parseInt((String(a ?? "").match(/\d+/) || [""])[0], 10); return isNaN(n) ? null : n; };

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
  const { data: sec } = await sb.from("app_secrets").select("value").eq("key", "meta_capi_token").maybeSingle();
  const token = sec?.value?.trim();
  if (!token) return json({ ok: false, error: "Ключ Conversions API ще не вставлено (CRM → Налаштування)." });

  // заявки з форм за останні 80 днів (Meta зберігає ліди 90 днів)
  const from = new Date(Date.now() - 80 * 86400e3).toISOString();
  const { data: leads, error } = await sb.from("leads").select("id, ext_id, status, status_at, updated_at, created_at, age")
    .like("ext_id", "fb:%").gte("created_at", from).limit(2000);
  if (error) return json({ ok: false, error: error.message });
  const { data: sent } = await sb.from("meta_capi_sent").select("lead_id, stage").gte("sent_at", from).limit(20000);
  const done = new Set((sent || []).map((x: any) => x.lead_id + ":" + x.stage));

  const now = Math.floor(Date.now() / 1000), week = now - 6 * 86400;
  const ev: any[] = [], marks: { lead_id: number; stage: string }[] = [];
  for (const l of leads || []) {
    const leadId = String(l.ext_id).replace(/\D/g, "");
    if (!leadId) continue;
    const stages = ["Lead", ...(STAGES[l.status] || [])];
    // старші за 60 — одразу «не підходить», навіть якщо менеджер ще не обробив
    const a = ageOf(l.age);
    if (a !== null && a > 60 && !stages.includes("Disqualified") && !stages.includes("Qualified")) stages.push("Disqualified");
    for (const st of stages) {
      if (done.has(l.id + ":" + st)) continue;
      const t = Math.floor(new Date(st === "Lead" ? l.created_at : (l.status_at || l.updated_at || l.created_at)).getTime() / 1000);
      ev.push({
        event_name: st, event_time: Math.min(now, Math.max(t, week)), action_source: "system_generated",
        user_data: { lead_id: Number(leadId) },
        custom_data: { event_source: "crm", lead_event_source: "Vdalo CRM" },
      });
      marks.push({ lead_id: l.id, stage: st });
    }
  }

  let ok = 0; const errors: string[] = [];
  for (let i = 0; i < ev.length; i += 400) {
    const r = await fetch(GRAPH + DATASET_ID + "/events?access_token=" + encodeURIComponent(token), {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ data: ev.slice(i, i + 400) }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.error) { errors.push(j.error?.message || ("HTTP " + r.status)); break; }
    ok += j.events_received || 0;
    await sb.from("meta_capi_sent").upsert(marks.slice(i, i + 400), { onConflict: "lead_id,stage", ignoreDuplicates: true });
  }
  return json({ ok: errors.length === 0, pending: ev.length, sent: ok, errors });
});
