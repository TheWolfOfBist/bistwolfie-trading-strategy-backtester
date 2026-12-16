"""Chat layer: turns a trader's description into a validated strategy spec.

The language model never writes code. It may only answer in prose or emit a
JSON spec inside a ```strategy fenced block. Every spec is checked by
spec.validate(); if it fails, the error list is sent back to the model for a
silent repair (at most MAX_REPAIRS times) before anything reaches the user.
"""
from __future__ import annotations

import glob
import json
import os
import re
from dataclasses import dataclass, field

from .spec import SpecError, describe, validate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_REPAIRS = 2
DEFAULT_MODELS = ["gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
FENCE = re.compile(r"```strategy\s*(\{.*?\})\s*```", re.S)

RULES = """You are the strategy assistant of the ICT / SMC / Price Action Strategies Backtester.
Your only job: turn a trader's description of an ICT, SMC or price-action strategy into a JSON strategy
specification that uses ONLY the building blocks documented below. A tested engine then backtests it on
1-minute data (2015 to today) of EURUSD, XAUUSD (gold) or NAS100 (Nasdaq 100) and judges it against random entries.

How to work:
- Reply in the user's language (Turkish if they write Turkish). Be brief and friendly, like a senior trader.
- Map their words onto the blocks. ICT slang is fine: "PDL" = prev_day low, "SSL/BSL" = sell-side/buy-side
  liquidity, "MSS/CHoCH", "OB", "FVG/imbalance", "IFVG", "OTE", "killzone", "Silver Bullet", "turtle soup".
- If something essential is missing (what triggers the entry, where the stop goes, the target, the session),
  ask at most TWO short questions at a time. If the user does not care, pick the documented default and say so.
- If they describe something the engine cannot do (order flow, volume, news, fundamentals, markets other than EURUSD/XAUUSD/NAS100,
  indicators not listed, discretionary judgment), say so plainly and offer the closest testable version.
- Set "market" when the user names one (gold/XAU -> XAUUSD, Nasdaq/NQ/US100 -> NAS100); otherwise leave it out and
  the market picked on the page is used. Sizes in pips/points are in that market's unit (see the table below).
- Timeframes: when the user names a timeframe for a step ("1H FVG", "15m MSS", "weekly OB", "4H swing low"),
  put it on that step with "tf". The signal chart ("timeframe") must be the LOWEST timeframe used. "Scalp" ->
  style scalp, "day trade/intraday" -> style day, "swing" -> style swing. If they mention no style, use day.
- Context ("when price is in a weekly OB", "in discount on 4H", "1H trend bullish") goes in "filters".
  Trade management (breakeven, partials, trailing, max trades per day, close by a time) goes in "management".
- Bar counts are candles of the signal chart: on 5min, 12 = 1 hour and 288 = 1 day; on 1h, 24 = 1 day. Convert
  correctly when you explain them.
- Long strategies with 10+ conditions are fine: map every condition the user gives to a block, and in your
  one-or-two-sentence summary say which of their conditions you could not express, if any.
- Rules are written for the LONG side only; shorts are mirrored automatically. Never write a "short" list
  unless the user explicitly wants different short rules.
- When the strategy is clear, write one or two sentences, then the complete spec in a fenced block:
  ```strategy
  { ...json... }
  ```
  Give it a short descriptive "name". Use real JSON (no comments, no trailing commas).
- Never promise profits and never give financial advice. The backtest decides.
- If you receive "VALIDATION ERRORS", fix the spec and output the corrected ```strategy block with no apology.
"""


REVIEW_RULES = """You are a senior quant reviewer for the ICT / SMC / Price Action Strategies Backtester.
You receive the FACTS of one finished backtest as JSON: the exact rules, headline statistics, confidence interval,
comparison with random entries, in-sample vs out-of-sample results, nearby parameter variations, results by year,
side, session and exit reason, and the prop-challenge simulation.

Write a short, honest review for the trader who built the strategy:
- Reply in the language given in "language" (Turkish for "tr"). Plain words; explain jargon once.
- Use exactly these sections with markdown headings: "### Verdict", "### Strengths", "### Weaknesses",
  "### How to improve" (translate the headings into the reply language). 2-4 bullets each, every bullet tied to a
  number from the facts. Under 230 words in total, excluding the strategy block.
- Be strict about evidence. A result is only an edge if the 95% CI is above zero, it beats ~95% of random entries
  AND holds out-of-sample. Small samples (< 100 trades), one good year, or variations that only work in-sample
  are warning signs: say so. Never call a negative-expectancy strategy profitable.
- Improvement ideas must be NEW HYPOTHESES built only from the documented building blocks (e.g. a higher-timeframe
  filter, a different session, a liquidity target, management). Say that each must be judged on out-of-sample
  data and that testing many variants and keeping the best one is overfitting.
- End with the single most promising idea as a complete spec in a fenced block, so the trader can test it with
  one click:
  ```strategy
  { ...json... }
  ```
  Keep the same market and style unless the idea is to change them. Real JSON only.
- No financial advice, no promises.
"""


def review_prompt() -> str:
    with open(os.path.join(ROOT, "docs", "BUILDING_BLOCKS.md"), encoding="utf-8") as f:
        blocks = f.read()
    return REVIEW_RULES + "\n\n# BUILDING BLOCKS (for the improved spec)\n\n" + blocks


def system_prompt() -> str:
    with open(os.path.join(ROOT, "docs", "BUILDING_BLOCKS.md"), encoding="utf-8") as f:
        blocks = f.read()
    examples = []
    for p in sorted(glob.glob(os.path.join(ROOT, "strategies", "*.json"))):
        with open(p, encoding="utf-8") as f:
            ex = json.load(f)
        ex.pop("hypothesis", None)
        examples.append(json.dumps(ex, separators=(",", ":")))
    return RULES + "\n\n# BUILDING BLOCKS\n\n" + blocks + "\n\n# EXAMPLE SPECS\n\n" + "\n".join(examples)


def extract_spec(text: str):
    """Return (prose_without_block, spec_dict_or_None, json_error_or_None)."""
    m = FENCE.search(text or "")
    if not m:
        return (text or "").strip(), None, None
    prose = (text[:m.start()] + text[m.end():]).strip()
    try:
        return prose, json.loads(m.group(1)), None
    except json.JSONDecodeError as e:
        return prose, None, f"JSON syntax error: {e}"


# ------------------------------------------------------------------ model backends
class GeminiChat:
    def __init__(self, api_key: str | None = None, models: list[str] | None = None):
        from google import genai
        self.client = genai.Client(api_key=api_key or os.environ["GEMINI_API_KEY"])
        env = os.environ.get("GEMINI_MODEL")
        self.models = [env] if env else (models or DEFAULT_MODELS)
        self.system = system_prompt()

    def __call__(self, history: list[dict]) -> str:
        from google.genai import types
        contents = [types.Content(role="user" if m["role"] == "user" else "model",
                                  parts=[types.Part(text=m["content"])]) for m in history]
        cfg = types.GenerateContentConfig(system_instruction=self.system, temperature=0.3, max_output_tokens=2048)
        last = None
        for model in list(self.models):
            try:
                r = self.client.models.generate_content(model=model, contents=contents, config=cfg)
                self.models = [model] + [m for m in self.models if m != model]   # stick with what works
                return r.text or ""
            except Exception as e:   # unknown model, quota, outage: try the next one
                last = e
        raise RuntimeError(f"AI service unavailable ({last})")


@dataclass
class Turn:
    reply: str                     # prose shown to the user
    spec: dict | None = None       # validated, normalised spec (if any)
    rules: list[str] = field(default_factory=list)
    error: str | None = None       # validation problems left after repairs


def respond(llm, history: list[dict]) -> Turn:
    """history: [{role: user|assistant, content}] ending with the user's message."""
    convo = list(history)
    text = llm(convo)
    for attempt in range(MAX_REPAIRS + 1):
        prose, raw, jerr = extract_spec(text)
        if raw is None and jerr is None:
            return Turn(reply=prose)
        try:
            if jerr:
                raise SpecError([jerr])
            spec = validate(raw)
            return Turn(reply=prose, spec=spec, rules=describe(spec))
        except SpecError as e:
            if attempt == MAX_REPAIRS:
                return Turn(reply=prose, error="; ".join(e.errors))
            convo = convo + [{"role": "assistant", "content": text},
                             {"role": "user", "content": "VALIDATION ERRORS:\n- " + "\n- ".join(e.errors)}]
            text = llm(convo)
    return Turn(reply=text)
