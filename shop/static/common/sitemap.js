/* Site map: photo + heat layer (canvas) + pins (HTML). Used by the live monitor and the Admin editor.
 *
 * Positions are fractions of the image (0..1), so the same numbers work at any display size.
 *   const m = SiteMap.create(el, {src, w, h, editable, onPlace(x,y), onMove(code,x,y), onPick(code)});
 *   m.render(items, {heat:true, labels:true, selected:"S001"});
 *   item = {code, x, y, label, kind:"FOOD"|"WATER_POINT", rgb:[r,g,b] (App.shopBand), text, title, href, warn}
 */
(function () {
  const SiteMap = (window.SiteMap = {});

  // colours come from App.shopBand (item.rgb); items without one (the editor) use a neutral orange
  const NEUTRAL = [194, 87, 12];
  const rgbOf = (it) => it.rgb || NEUTRAL;

  SiteMap.legendHTML = function () {
    return '<div class="legend">' + App.bandLegendHTML() + '<span><i style="background:#1D6FD8;border-radius:2px"></i>จุดแจกน้ำ</span></div>';
  };

  SiteMap.create = function (el, opts) {
    el.classList.add("smap");
    el.style.aspectRatio = opts.w + " / " + opts.h;
    el.innerHTML = '<img alt="แผนที่งาน" draggable="false" src="' + opts.src + '"><canvas></canvas><div class="smap-pins"></div><div class="smap-tip hidden"></div>';
    const img = el.querySelector("img"), cv = el.querySelector("canvas"), pins = el.querySelector(".smap-pins"), tip = el.querySelector(".smap-tip");
    let items = [], ro = {}, drag = null;

    function frac(ev) {
      const r = el.getBoundingClientRect();
      return { x: Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)), y: Math.max(0, Math.min(1, (ev.clientY - r.top) / r.height)) };
    }

    function drawHeat() {
      const W = el.clientWidth, H = el.clientHeight, dpr = window.devicePixelRatio || 1;
      cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
      cv.style.width = W + "px"; cv.style.height = H + "px";
      const g = cv.getContext("2d");
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, W, H);
      if (!ro.heat) return;
      const R = (ro.radius || 0.075) * Math.max(W, H);
      items.forEach((it) => {
        if (it.x == null || it.kind !== "FOOD" || it.hidden) return;
        const cx = it.x * W, cy = it.y * H;
        const grad = g.createRadialGradient(cx, cy, 0, cx, cy, R);
        grad.addColorStop(0, App.rgba(rgbOf(it), 0.62));
        grad.addColorStop(0.45, App.rgba(rgbOf(it), 0.34));
        grad.addColorStop(1, App.rgba(rgbOf(it), 0));
        g.fillStyle = grad;
        g.beginPath(); g.arc(cx, cy, R, 0, Math.PI * 2); g.fill();
      });
    }

    function drawPins() {
      pins.innerHTML = items.filter((it) => it.x != null && !it.hidden).map((it) => {
        const water = it.kind !== "FOOD";
        const sel = ro.selected === it.code ? " sel" : "";
        const dot = water ? "" : ' style="background:' + App.rgba(rgbOf(it)) + '"';
        const lab = ro.labels === false ? "" : '<span class="smap-lab">' + App.esc(it.label || it.code) + (it.text ? " <b>" + App.esc(it.text) + "</b>" : "") + (it.warn ? " ⚠️" : "") + "</span>";
        return '<a class="smap-pin' + (water ? " water" : "") + sel + '" data-code="' + App.esc(it.code) + '"' + (it.href && !opts.editable ? ' href="' + it.href + '"' : "") +
          ' style="left:' + it.x * 100 + "%;top:" + it.y * 100 + '%"><span class="smap-dot' + (water ? " water" : "") + '"' + dot + "></span>" + lab + "</a>";
      }).join("");
    }

    function render(list, o) {
      items = list || items; ro = Object.assign(ro, o || {});
      drawPins(); drawHeat();
    }

    // tooltip
    pins.addEventListener("pointerover", (e) => {
      const a = e.target.closest(".smap-pin"); if (!a) return;
      const it = items.find((i) => i.code === a.dataset.code); if (!it || !it.title) return;
      tip.innerHTML = it.title; tip.classList.remove("hidden");
      const r = el.getBoundingClientRect(), pr = a.getBoundingClientRect();
      tip.style.left = Math.min(r.width - 230, Math.max(0, pr.left - r.left + 14)) + "px";
      tip.style.top = (pr.top - r.top + (pr.top - r.top > r.height - 110 ? -96 : 18)) + "px";
    });
    pins.addEventListener("pointerout", (e) => { if (e.target.closest(".smap-pin")) tip.classList.add("hidden"); });

    if (opts.editable) {
      el.classList.add("edit");
      el.addEventListener("pointerdown", (e) => {
        const a = e.target.closest(".smap-pin");
        if (a) {
          e.preventDefault();
          drag = { code: a.dataset.code, a, moved: false };
          a.setPointerCapture(e.pointerId);
          opts.onPick && opts.onPick(a.dataset.code);
        }
      });
      el.addEventListener("pointermove", (e) => {
        if (!drag) return;
        const f = frac(e);
        drag.moved = true; drag.f = f;
        drag.a.style.left = f.x * 100 + "%"; drag.a.style.top = f.y * 100 + "%";
        tip.classList.add("hidden");
      });
      el.addEventListener("pointerup", (e) => {
        if (drag) {
          const d = drag; drag = null;
          if (d.moved && d.f) {
            const it = items.find((i) => i.code === d.code);
            if (it) { it.x = d.f.x; it.y = d.f.y; }
            drawHeat();
            opts.onMove && opts.onMove(d.code, d.f.x, d.f.y);
          }
          return;
        }
        if (e.target.closest(".smap-pin")) return;
        const f = frac(e);
        opts.onPlace && opts.onPlace(f.x, f.y);
      });
    }

    new ResizeObserver(() => drawHeat()).observe(el);
    img.addEventListener("load", () => drawHeat());
    return { render, el };
  };
})();
