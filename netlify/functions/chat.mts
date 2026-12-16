import type { Config } from "@netlify/functions"
import { SYSTEM_PROMPT } from "../lib/prompt.mjs"

// Proxy between the browser and the Gemini API. The API key never leaves the server.
const DEFAULT_MODELS = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-2.5-flash"]
const MAX_MESSAGES = 40
const MAX_CHARS = 60_000

type Msg = { role: "user" | "assistant"; content: string }

export default async (req: Request) => {
  if (req.method !== "POST") return new Response("Method not allowed", { status: 405 })
  const key = Netlify.env.get("GEMINI_API_KEY")
  if (!key) return Response.json({ error: "The AI assistant is not configured yet (missing GEMINI_API_KEY)." }, { status: 503 })

  let messages: Msg[]
  try {
    messages = (await req.json()).messages
  } catch {
    return Response.json({ error: "Bad request" }, { status: 400 })
  }
  if (!Array.isArray(messages) || messages.length === 0 || messages.length > MAX_MESSAGES ||
      messages.some(m => typeof m?.content !== "string" || !["user", "assistant"].includes(m.role)) ||
      messages.reduce((n, m) => n + m.content.length, 0) > MAX_CHARS) {
    return Response.json({ error: "Conversation too long. Refresh the page to start over." }, { status: 400 })
  }

  const body = JSON.stringify({
    systemInstruction: { parts: [{ text: SYSTEM_PROMPT }] },
    contents: messages.map(m => ({ role: m.role === "user" ? "user" : "model", parts: [{ text: m.content }] })),
    generationConfig: { temperature: 0.3, maxOutputTokens: 2048 },
  })
  const env = Netlify.env.get("GEMINI_MODEL")
  const models = env ? [env] : DEFAULT_MODELS
  let lastError = ""
  const started = Date.now()
  for (const model of models) {
    const left = 24_000 - (Date.now() - started)          // stay inside the platform's request limit
    if (left < 3_000) break
    let r: Response
    try {
      r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`, {
        method: "POST",
        headers: { "content-type": "application/json", "x-goog-api-key": key },
        body,
        signal: AbortSignal.timeout(left),
      })
    } catch (e) {
      lastError = `${model}: ${e instanceof Error ? e.name : "network error"}`
      continue
    }
    if (r.ok) {
      const data = await r.json()
      const text = (data.candidates?.[0]?.content?.parts ?? []).map((p: { text?: string }) => p.text ?? "").join("")
      return Response.json({ text, model })
    }
    const detail = (await r.text()).slice(0, 400).replace(/\s+/g, " ")
    lastError = `${model}: HTTP ${r.status} ${detail}`
    console.error("Gemini error", lastError)
    if (/API[_ ]KEY|API key/i.test(detail)) {
      return Response.json({ error: "The AI assistant's API key is not valid. The site owner needs to update it." }, { status: 503 })
    }
  }
  console.error("Gemini failed", lastError)
  return Response.json({ error: "The AI service is busy or unavailable. Please try again in a minute." }, { status: 503 })
}

export const config: Config = { path: "/api/chat", method: "POST" }
