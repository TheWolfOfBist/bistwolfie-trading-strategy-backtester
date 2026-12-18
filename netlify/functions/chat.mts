import type { Config, Context } from "@netlify/functions"
import { getStore } from "@netlify/blobs"
import { REVIEW_PROMPT, SYSTEM_PROMPT } from "../lib/prompt.mjs"

// Proxy between the browser and the Gemini API. The API key never leaves the server.
const DEFAULT_MODELS = ["gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
const MAX_MESSAGES = 40
const MAX_CHARS = 60_000

type Msg = { role: "user" | "assistant"; content: string }

// Daily AI quota: per visitor (salted hash of the IP, never the IP itself) and for the whole site.
const PER_IP_DAILY = Number(Netlify.env.get("AI_PER_IP_DAILY") ?? 25)
const REVIEWS_PER_IP_DAILY = Number(Netlify.env.get("AI_REVIEWS_PER_IP_DAILY") ?? 3)
const SITE_DAILY = Number(Netlify.env.get("AI_SITE_DAILY") ?? 800)
const LIMIT_MSG = "Daily AI limit reached for today. It resets at midnight UTC. / Bugünlük AI kullanım limitine ulaştın, gece yarısı (UTC) sıfırlanır."

async function takeQuota(ip: string, review: boolean): Promise<string | null> {
  const day = new Date().toISOString().slice(0, 10)
  const salt = Netlify.env.get("QUOTA_SALT") ?? Netlify.env.get("GEMINI_API_KEY") ?? ""
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`${day}|${salt}|${ip}`))
  const id = [...new Uint8Array(digest)].slice(0, 12).map(b => b.toString(16).padStart(2, "0")).join("")
  const store = getStore({ name: "ai-quota", consistency: "strong" })
  const bump = async (k: string, limit: number) => {
    const n = Number((await store.get(k)) ?? 0)
    if (n >= limit) return false
    await store.set(k, String(n + 1))
    return true
  }
  try {
    if (!(await bump(`${day}/site`, SITE_DAILY))) return "The AI assistant has reached its daily limit for the whole site. Please try again tomorrow. / Sitenin günlük AI limiti doldu, yarın tekrar dene."
    if (review) {
      if (!(await bump(`${day}/review/${id}`, REVIEWS_PER_IP_DAILY)))
        return "You have used today's 3 AI report reviews. They reset at midnight UTC. / Bugünkü 3 AI rapor yorumu hakkını kullandın, gece yarısı (UTC) yenilenir."
    } else if (!(await bump(`${day}/ip/${id}`, PER_IP_DAILY))) return LIMIT_MSG
  } catch (e) {
    console.error("Quota store error", String(e))   // fail open: a storage hiccup should not break the chat
  }
  return null
}

export default async (req: Request, context: Context) => {
  if (req.method !== "POST") return new Response("Method not allowed", { status: 405 })
  const key = Netlify.env.get("GEMINI_API_KEY")
  if (!key) return Response.json({ error: "The AI assistant is not configured yet (missing GEMINI_API_KEY)." }, { status: 503 })

  let messages: Msg[]
  let review = false
  try {
    const body = await req.json()
    messages = body.messages
    review = body.mode === "review"
  } catch {
    return Response.json({ error: "Bad request" }, { status: 400 })
  }
  if (!Array.isArray(messages) || messages.length === 0 || messages.length > MAX_MESSAGES ||
      messages.some(m => typeof m?.content !== "string" || !["user", "assistant"].includes(m.role)) ||
      messages.reduce((n, m) => n + m.content.length, 0) > MAX_CHARS) {
    return Response.json({ error: "Conversation too long. Refresh the page to start over." }, { status: 400 })
  }
  if (review && messages.length !== 1) return Response.json({ error: "Bad request" }, { status: 400 })
  const blocked = await takeQuota(context.ip ?? "unknown", review)
  if (blocked) return Response.json({ error: blocked }, { status: 429 })

  const payload = (model: string) => JSON.stringify({
    systemInstruction: { parts: [{ text: review ? REVIEW_PROMPT : SYSTEM_PROMPT }] },
    contents: messages.map(m => ({ role: m.role === "user" ? "user" : "model", parts: [{ text: m.content }] })),
    generationConfig: {
      temperature: 0.3,
      maxOutputTokens: 2048,
      // long "thinking" makes replies slow (Gemini 3 defaults to high); this task needs little of it
      thinkingConfig: { thinkingLevel: model.includes("flash-lite") ? "minimal" : "low" },
    },
  })
  const env = Netlify.env.get("GEMINI_MODEL")
  const models = env ? [env] : DEFAULT_MODELS
  let lastError = ""
  const tried: string[] = []          // short, secret-free status per model, returned on failure
  const started = Date.now()
  for (const model of models) {
    const left = Math.min(12_000, 25_000 - (Date.now() - started))   // stay inside the platform's request limit
    if (left < 3_000) break
    const t0 = Date.now()
    let r: Response
    try {
      r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`, {
        method: "POST",
        headers: { "content-type": "application/json", "x-goog-api-key": key },
        body: payload(model),
        signal: AbortSignal.timeout(left),
      })
    } catch (e) {
      lastError = `${model}: ${e instanceof Error ? e.name : "network error"} after ${Date.now() - t0} ms`
      tried.push(`${model}: ${e instanceof Error && e.name === "TimeoutError" ? "timeout" : "network error"} (${Date.now() - t0} ms)`)
      console.error("Gemini error", lastError)
      continue
    }
    if (r.ok) {
      console.log(`Gemini ok: ${model} in ${Date.now() - t0} ms`)
      const data = await r.json()
      const text = (data.candidates?.[0]?.content?.parts ?? []).map((p: { text?: string }) => p.text ?? "").join("")
      return Response.json({ text, model })
    }
    const detail = (await r.text()).slice(0, 400).replace(/\s+/g, " ")
    lastError = `${model}: HTTP ${r.status} ${detail}`
    const code = /"status":\s*"([A-Z_]+)"/.exec(detail)?.[1] ?? ""
    tried.push(`${model}: HTTP ${r.status} ${code}`.trim())
    console.error("Gemini error", lastError)
    if (/API[_ ]KEY|API key/i.test(detail)) {
      return Response.json({ error: "The AI assistant's API key is not valid. The site owner needs to update it." }, { status: 503 })
    }
  }
  console.error("Gemini failed", lastError)
  return Response.json({ error: "The AI service is busy or unavailable. Please try again in a minute.", tried }, { status: 503 })
}

export const config: Config = { path: "/api/chat", method: "POST" }
