/* Small shared helpers: fetch JSON with CSRF, polling, number formatting, bar chart. No dependencies. */
(function () {
  "use strict";
  const App = {};

  App.cookie = function (name) {
    const m = document.cookie.match(new RegExp("(?:^|; )" + name.replace(/[.$?*|{}()[\]\\/+^]/g, "\\$&") + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : "";
  };
  App.csrf = function () {
    const meta = document.querySelector('meta[name="csrf-cookie"]');
    return meta ? App.cookie(meta.content) : "";
  };
  App.api = async function (url, body, opts) {
    const o = Object.assign({ method: body === undefined ? "GET" : "POST", headers: {} }, opts || {});
    if (body !== undefined) {
      o.headers["Content-Type"] = "application/json";
      o.body = JSON.stringify(body);
      const t = App.csrf();
      if (t) o.headers["X-CSRFToken"] = t;
    }
    o.credentials = "same-origin";
    const r = await fetch(url, o);
    let data = null;
    try { data = await r.json(); } catch (e) { data = { error: "bad response" }; }
    if (!r.ok && !data.error) data.error = "HTTP " + r.status;
    data._status = r.status;
    return data;
  };
  App.poll = function (fn, ms) {
    let stop = false;
    const tick = async () => {
      if (stop) return;
      try { if (!document.hidden) await fn(); } catch (e) { console.warn(e); }
      setTimeout(tick, ms);
    };
    tick();
    return () => { stop = true; };
  };
  App.n = (x) => (x == null ? "—" : Number(x).toLocaleString("en-US"));
  App.pct = (a, b) => (b ? Math.round((a / b) * 1000) / 10 : 0);
  App.esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  App.toast = function (msg, ms) {
    const t = document.createElement("div");
    t.className = "toast";
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), ms || 2200);
  };
  /* Copy text to the clipboard (Clipboard API on https / localhost, textarea fallback on plain http). */
  App.copy = async function (text, msg) {
    try {
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
      else {
        const ta = document.createElement("textarea");
        ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
        document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
      }
      App.toast(msg || "คัดลอกแล้ว");
    } catch (e) { window.prompt("คัดลอกลิงก์นี้", text); }
  };

  /* Single-series bar chart (SVG). data: [{label, value, title?}]. Thin bars, rounded data-ends,
     recessive grid, hover tooltip per bar (hit area is the whole column). */
  App.barChart = function (el, data, opts) {
    opts = Object.assign({ height: 180, color: "#C2570C", unit: "", empty: "ยังไม่มีข้อมูล" }, opts || {});
    el.classList.add("chart");
    if (!data || !data.length || !data.some((d) => d.value > 0)) {
      el.innerHTML = '<div class="muted small" style="padding:40px 0;text-align:center">' + opts.empty + "</div>";
      return;
    }
    const W = Math.max(el.clientWidth || 600, 280), H = opts.height, padL = 40, padB = 22, padT = 8, padR = 4;
    const max = Math.max(...data.map((d) => d.value)) || 1;
    const step = niceStep(max / 4);
    const top = Math.ceil(max / step) * step;
    const iw = W - padL - padR, ih = H - padT - padB;
    const bw = iw / data.length;
    const barW = Math.max(3, Math.min(28, bw * 0.62));
    const y = (v) => padT + ih - (v / top) * ih;
    let s = '<svg viewBox="0 0 ' + W + " " + H + '" height="' + H + '" role="img"><g class="grid">';
    for (let v = 0; v <= top; v += step) s += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + y(v) + '" y2="' + y(v) + '"/>';
    s += '</g><g class="axis">';
    for (let v = 0; v <= top; v += step) s += '<text x="' + (padL - 6) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + App.n(v) + "</text>";
    const every = Math.ceil(data.length / Math.floor(iw / 38));
    data.forEach((d, i) => {
      if (i % every === 0) s += '<text x="' + (padL + bw * i + bw / 2) + '" y="' + (H - 6) + '" text-anchor="middle">' + App.esc(d.label) + "</text>";
    });
    s += "</g><g>";
    data.forEach((d, i) => {
      const x = padL + bw * i + (bw - barW) / 2, h = Math.max(0, y(0) - y(d.value)), r = Math.min(4, barW / 2, h);
      if (d.value > 0) {
        // rounded top only: anchored to the baseline
        s += '<path fill="' + (d.color || opts.color) + '" d="M' + x + "," + y(0) + "V" + (y(0) - h + r) + "Q" + x + "," + (y(0) - h) + " " + (x + r) + "," + (y(0) - h) +
          "H" + (x + barW - r) + "Q" + (x + barW) + "," + (y(0) - h) + " " + (x + barW) + "," + (y(0) - h + r) + "V" + y(0) + 'Z"/>';
      }
      s += '<rect data-i="' + i + '" x="' + (padL + bw * i) + '" y="' + padT + '" width="' + bw + '" height="' + ih + '" fill="transparent"/>';
    });
    s += '</g><line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + y(0) + '" y2="' + y(0) + '" stroke="#CFC3B5"/></svg><div class="tip"></div>';
    el.innerHTML = s;
    const tip = el.querySelector(".tip");
    el.querySelectorAll("rect[data-i]").forEach((r) => {
      r.addEventListener("mouseenter", () => {
        const d = data[+r.dataset.i];
        tip.textContent = (d.title || d.label) + " · " + App.n(d.value) + (opts.unit ? " " + opts.unit : "");
        const box = el.getBoundingClientRect(), rb = r.getBoundingClientRect();
        tip.style.left = rb.left - box.left + rb.width / 2 + "px";
        tip.style.top = (y(d.value) / H) * el.querySelector("svg").getBoundingClientRect().height + "px";
        tip.classList.add("on");
      });
      r.addEventListener("mouseleave", () => tip.classList.remove("on"));
    });
  };
  function niceStep(raw) {
    const p = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1))));
    const f = raw / p;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
  }

  /* Sequential (one hue, light -> dark) colour for 0..1+ progress. Over target keeps the darkest step. */
  App.seq = function (p) {
    const steps = ["#F6EDE3", "#F8DCC2", "#F2B98A", "#E8924F", "#D4701F", "#B4570C", "#8A3F07"];
    if (p <= 0) return steps[0];
    return steps[Math.min(steps.length - 1, 1 + Math.floor(Math.min(p, 1) * (steps.length - 2)))];
  };

  /* Shop status colour (map monitor + dashboard grid). s = {ok, target, devices}.
   * white = not ready (no phone has opened the scan app) · green = ready (scan app open) · gray = target reached. */
  /* Status by share of the target still to hand out (remaining / target):
     white = no phone opened the app · green 100–70% left · yellow 69–40% · orange 39–1% · grey 0% (all handed out).
     A shop with a phone but no target can't be measured → green. */
  App.SHOP_BANDS = [
    { key: "nodev", rgb: [255, 255, 255], label: "ยังไม่เปิดระบบ", dark: false, border: true },
    { key: "high", rgb: [22, 163, 74], label: "พร้อม · เหลือ 100–70%", dark: true },
    { key: "mid", rgb: [234, 179, 8], label: "เหลือ 69–40%", dark: false },
    { key: "low", rgb: [234, 108, 0], label: "เหลือ 39–1%", dark: true },
    { key: "done", rgb: [140, 140, 140], label: "0% · ของหมด (ครบเป้า)", dark: true },
  ];
  const BAND = Object.fromEntries(App.SHOP_BANDS.map((b) => [b.key, b]));
  App.shopBand = function (s) {
    if (s.target && s.ok >= s.target) return BAND.done;
    if (!s.devices && !s.ok) return BAND.nodev;
    if (!s.target) return BAND.high;
    const left = ((s.target - s.ok) / s.target) * 100;
    return left >= 70 ? BAND.high : left >= 40 ? BAND.mid : BAND.low;
  };
  App.remaining = (s) => (s.target ? Math.max(0, s.target - s.ok) : null);
  App.remainText = (s) => { const r = App.remaining(s); return r == null ? App.n(s.ok) : r === 0 ? "ครบ" : "เหลือ " + App.n(r); };
  /* Banner listing shops / water points that stopped contacting the server (flag "lost") and,
     separately, those with no phone logged in yet ("no_device").  rows: shop_rows() output. */
  App.contactAlert = function (el, rows, opts) {
    if (!el) return;
    opts = opts || {};
    const lost = rows.filter((r) => r.flags.includes("lost")).sort((a, b) => (b.contact_min || 0) - (a.contact_min || 0));
    const nodev = rows.filter((r) => r.flags.includes("no_device"));
    const link = (r) => '<a class="mono" href="/admin/shop/shop/?q=' + encodeURIComponent(r.code) + '" title="' +
      App.esc(r.name + (r.contact_min != null ? " · ติดต่อล่าสุด " + r.contact_min + " นาทีก่อน" : "")) + '">' + App.esc(r.code) +
      (r.contact_min != null ? " <small>" + r.contact_min + "′</small>" : "") + "</a>";
    let html = "";
    if (lost.length) {
      html += '<div class="alert bad" style="margin-bottom:10px"><b>📵 ขาดการติดต่อ ' + lost.length + " " + (opts.unit || "ร้าน") +
        "</b> — เครื่องทุกเครื่องของ" + (opts.place || "ร้าน") + "นี้ไม่ได้ติดต่อ server เกิน " + (opts.minutes || "") +
        " นาที (เน็ตหลุด · ปิดจอ/ปิดแอป · แบตหมด) · ส่งคนไปดู: " + lost.slice(0, 40).map(link).join(" · ") +
        (lost.length > 40 ? " …" : "") + "</div>";
    }
    if (nodev.length && !opts.hideNoDevice) {
      html += '<div class="alert warn" style="margin-bottom:10px"><b>ยังไม่มีเครื่องเข้าระบบ ' + nodev.length + " " + (opts.unit || "ร้าน") +
        "</b>: " + nodev.slice(0, 40).map(link).join(" · ") + (nodev.length > 40 ? " …" : "") + "</div>";
    }
    el.innerHTML = html;
    const base = document.title.replace(/^\(\d+\) /, "");
    document.title = (lost.length ? "(" + lost.length + ") " : "") + base;
  };
  App.rgba = (rgb, a) => "rgba(" + rgb.join(",") + "," + (a == null ? 1 : a) + ")";
  App.bandLegendHTML = function () {
    return App.SHOP_BANDS.map((b) => '<span><i style="background:' + App.rgba(b.rgb) + (b.border ? ";box-shadow:inset 0 0 0 1px #8a8178" : "") + '"></i>' + b.label + "</span>").join("");
  };

  /* Feedback on scan: beep + vibrate. */
  let actx = null;
  App.beep = function (ok) {
    try {
      actx = actx || new (window.AudioContext || window.webkitAudioContext)();
      const o = actx.createOscillator(), g = actx.createGain();
      o.frequency.value = ok ? 1046 : 220;
      o.type = ok ? "sine" : "square";
      g.gain.value = 0.08;
      o.connect(g); g.connect(actx.destination);
      o.start(); o.stop(actx.currentTime + (ok ? 0.12 : 0.35));
    } catch (e) { /* audio blocked */ }
    if (navigator.vibrate) navigator.vibrate(ok ? 60 : [120, 60, 120]);
  };

  App.ICON_OK = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  App.ICON_BAD = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M12 6v8" stroke="currentColor" stroke-width="3" stroke-linecap="round"/><circle cx="12" cy="18.5" r="1.8" fill="currentColor"/></svg>';
  App.ICON_WAIT = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" stroke-width="2.5"/><path d="M12 8v4.5l3 2" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"/></svg>';

  window.App = App;
})();
