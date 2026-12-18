// Homepage replay: real EURUSD setups the engine found, played back minute by minute.
// Liquidity -> sweep -> MSS -> FVG -> limit order -> result, drawn as each piece becomes known.
(() => {
  const canvas = document.getElementById("tape");
  const cap = document.getElementById("tape-cap");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const C = { forest: "#163300", black: "#000", white: "#fff", lime: "#9FE870", loss: "#C2362B" };
  const MS_PER_MIN = 45, HOLD = 2600;
  let VISIBLE = 78;
  let scenes = [], si = 0, minute = 0, last = 0, holdUntil = 0, running = false, visible = true;
  let yLo = null, yHi = null, W = 0, H = 0, dpr = 1;

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = canvas.clientWidth; H = canvas.clientHeight;
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    VISIBLE = W < 640 ? 42 : 78;
  }

  // 1-minute rows -> 5-minute candles up to `upto` minutes (the last one may still be forming)
  function candles(s, upto) {
    const out = [];
    for (let i = 0; i < s.t.length && s.t[i] <= upto; i++) {
      const k = Math.floor(s.t[i] / 5), [o, h, l, c] = s.p[i];
      const cur = out[out.length - 1];
      if (!cur || cur.k !== k) out.push({ k, o, h, l, c });
      else { cur.h = Math.max(cur.h, h); cur.l = Math.min(cur.l, l); cur.c = c; }
    }
    return out;
  }

  function label(text, x, y, bg, fg, align = "left") {
    ctx.font = "600 12px 'Instrument Sans', system-ui, sans-serif";
    const w = ctx.measureText(text).width + 12;
    const bx = Math.min(Math.max(align === "right" ? x - w : x, 2), W - w - 2);
    ctx.fillStyle = bg; ctx.beginPath(); ctx.roundRect(bx, y - 10, w, 20, 10); ctx.fill();
    ctx.fillStyle = fg; ctx.fillText(text, bx + 6, y + 4);
  }

  function hline(y, x0, x1, color, dash, width = 1.5) {
    ctx.save(); ctx.strokeStyle = color; ctx.lineWidth = width; ctx.setLineDash(dash);
    ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke(); ctx.restore();
  }

  function draw(s, m) {
    ctx.clearRect(0, 0, W, H);
    const cs = candles(s, m);
    if (!cs.length) return;
    const first = Math.max(cs[cs.length - 1].k - VISIBLE + 4, 0);
    const vis = cs.filter(c => c.k >= first);
    const step = (W - 70) / VISIBLE, bw = Math.max(step * 0.62, 2);
    const X = k => (k - first) * step + step / 2;
    const ordered = m >= s.mss;
    let lo = Math.min(...vis.map(c => c.l), s.sweep.level), hi = Math.max(...vis.map(c => c.h), s.sweep.level);
    if (ordered) { lo = Math.min(lo, s.stop, s.target); hi = Math.max(hi, s.stop, s.target); }
    const pad = (hi - lo) * 0.12 + 1;
    lo -= pad; hi += pad;
    yLo = yLo === null ? lo : yLo + (lo - yLo) * 0.12;
    yHi = yHi === null ? hi : yHi + (hi - yHi) * 0.12;
    const Y = v => 14 + (H - 28) * (1 - (v - yLo) / (yHi - yLo));
    const long = s.side === "long";
    const right = W - 4;

    // liquidity: known before the sweep
    const swept = m >= s.sweep.t;
    hline(Y(s.sweep.level), 0, swept ? X(Math.floor(s.sweep.t / 5)) : right, C.forest, [2, 4], 1.5);
    if (!swept) label(long ? "Sell-side liquidity" : "Buy-side liquidity", 8, Y(s.sweep.level) + (long ? 16 : -16), C.forest, C.lime);

    // FVG box once its third candle has closed
    if (m >= s.fvg.made) {
      const x0 = X(Math.floor(s.fvg.t / 5)) - step / 2;
      const yt = Y(Math.max(s.fvg.lo, s.fvg.hi)), hh = Math.max(Math.abs(Y(s.fvg.lo) - Y(s.fvg.hi)), 3);
      ctx.fillStyle = "rgba(255,255,255,.75)";
      ctx.fillRect(x0, yt, right - x0, hh);
      ctx.strokeStyle = C.forest; ctx.lineWidth = 1; ctx.setLineDash([]);
      ctx.strokeRect(x0 + .5, yt + .5, right - x0 - 1, hh - 1);
    }

    // order levels after the MSS
    if (ordered) {
      const x0 = X(Math.floor(s.mss / 5));
      hline(Y(s.target), x0, right, C.forest, [6, 4], 2);
      hline(Y(s.entry), x0, right, C.white, [], 2.5);
      hline(Y(s.stop), x0, right, C.black, [6, 4], 2);
    }

    // candles
    for (const c of vis) {
      const x = X(c.k), up = c.c >= c.o;
      ctx.strokeStyle = C.forest; ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.moveTo(x, Y(c.h)); ctx.lineTo(x, Y(c.l)); ctx.stroke();
      const y0 = Y(Math.max(c.o, c.c)), hgt = Math.max(Math.abs(Y(c.o) - Y(c.c)), 1.5);
      ctx.fillStyle = up ? C.forest : C.white;
      ctx.fillRect(x - bw / 2, y0, bw, hgt);
      if (!up) { ctx.strokeRect(x - bw / 2, y0, bw, hgt); }
    }

    // annotations
    if (swept) {
      const c = cs.find(c => c.k === Math.floor(s.sweep.t / 5));
      if (c && c.k >= first) label("Sweep", X(c.k) - 18, long ? Y(c.l) + 18 : Y(c.h) - 18, C.black, C.white);
    }
    if (m >= s.fvg.made && m < s.exit) {
      const x0 = X(Math.floor(s.fvg.t / 5)) - step / 2;
      label("FVG", x0 - 4, Y((s.fvg.lo + s.fvg.hi) / 2), C.white, C.forest, "right");
    }
    if (ordered) {
      const c = cs.find(c => c.k === Math.floor((s.mss - 5) / 5));
      if (c && c.k >= first) label("MSS", X(c.k) - 14, long ? Y(c.h) - 18 : Y(c.l) + 18, C.forest, C.lime);
      label(`Target ${(Math.abs(s.target - s.entry) / Math.abs(s.entry - s.stop)).toFixed(1)}R`, right - 4, Y(s.target), C.forest, C.lime, "right");
      label("Stop", right - 4, Y(s.stop), C.black, C.white, "right");
      label(m >= s.fill ? "Filled" : "Limit order", right - 4, Y(s.entry), C.white, C.forest, "right");
    }
    if (m >= s.exit) {
      const win = s.r > 0;
      ctx.font = "800 15px 'Instrument Sans', system-ui, sans-serif";
      label(`${win ? "+" : "−"}${Math.abs(s.r).toFixed(2)}R  ${win ? "target hit" : "stopped out"}`,
            X(Math.floor(s.exit / 5)) - 60, Y(win ? s.target : s.stop) + (win === long ? -22 : 22),
            win ? C.forest : C.loss, win ? C.lime : C.white);
    }
  }

  function caption(s) {
    if (!cap) return;
    const sess = { london: "London", ny_am: "New York AM" }[s.session] || s.session;
    cap.textContent = `Replay of a real ${s.side} setup the engine found: EURUSD, ${s.date}, ${sess} killzone. ` +
      `Losing trades are part of the loop too.`;
  }

  function frame(now) {
    if (!running) return;
    const s = scenes[si];
    if (holdUntil) {
      if (now >= holdUntil) {
        holdUntil = 0; si = (si + 1) % scenes.length; minute = 0; yLo = yHi = null; caption(scenes[si]);
      }
    } else {
      minute += (now - (last || now)) / MS_PER_MIN;
      const end = s.t[s.t.length - 1];
      if (minute >= Math.min(end, s.exit + 60)) { minute = Math.min(end, s.exit + 60); holdUntil = now + HOLD; }
    }
    last = now;
    draw(scenes[si], minute);
    requestAnimationFrame(frame);
  }

  function play() {
    if (running || !visible || document.hidden || !scenes.length) return;
    running = true; last = 0; requestAnimationFrame(frame);
  }
  const pause = () => { running = false; };

  fetch("data/hero.json").then(r => r.ok ? r.json() : null).then(d => {
    if (!d || !d.scenes || !d.scenes.length) return;
    scenes = d.scenes;
    canvas.closest(".tape").hidden = false;
    resize(); caption(scenes[0]);
    if (still) { draw(scenes[0], scenes[0].exit + 30); return; }
    new IntersectionObserver(es => { visible = es[0].isIntersecting; visible ? play() : pause(); }).observe(canvas);
    document.addEventListener("visibilitychange", () => document.hidden ? pause() : play());
    addEventListener("resize", () => { resize(); if (!running) draw(scenes[si], minute); });
    play();
  }).catch(() => {});
})();
