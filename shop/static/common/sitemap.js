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

    // zoom: the map sits in a scrollable viewport; zooming just grows the map's width (pins are %-placed,
    // so they scale along) and the user pans with the scrollbars. Wheel over the map zooms to the cursor.
    const outer = document.createElement("div");
    outer.className = "smap-outer";
    const scroll = document.createElement("div");
    scroll.className = "smap-scroll";
    el.parentNode.insertBefore(outer, el);
    scroll.appendChild(el);
    outer.appendChild(scroll);
    const zc = document.createElement("div");
    zc.className = "smap-zoom";
    zc.innerHTML = '<button type="button" data-z="in" title="ซูมเข้า">+</button><button type="button" data-z="out" title="ซูมออก">−</button>' +
      '<button type="button" data-z="reset" class="z-reset" title="กลับขนาดพอดีจอ">100%</button>';
    outer.appendChild(zc);
    let zoom = 1;
    const zReset = zc.querySelector(".z-reset");

    function setZoom(z, px, py) {
      z = Math.max(1, Math.min(5, z));
      if (Math.abs(z - zoom) < 0.001) return;
      const r = scroll.getBoundingClientRect();
      const ox = px != null ? px - r.left : r.width / 2, oy = py != null ? py - r.top : r.height / 2;
      const fx = (scroll.scrollLeft + ox) / scroll.scrollWidth, fy = (scroll.scrollTop + oy) / scroll.scrollHeight;
      zoom = z;
      el.style.width = z === 1 ? "" : z * 100 + "%";
      zReset.textContent = Math.round(z * 100) + "%";
      requestAnimationFrame(() => {
        scroll.scrollLeft = fx * scroll.scrollWidth - ox;
        scroll.scrollTop = fy * scroll.scrollHeight - oy;
      });
    }
    zc.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.z === "in") setZoom(zoom * 1.5);
      else if (b.dataset.z === "out") setZoom(zoom / 1.5);
      else setZoom(1);
    });
    scroll.addEventListener("wheel", (e) => {
      if (e.deltaY > 0 && zoom <= 1) return;  // at 100% a down-scroll belongs to the page
      e.preventDefault();
      setZoom(zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15), e.clientX, e.clientY);
    }, { passive: false });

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
      // a press on empty map either pans (mouse drag) or places (a clean click with barely any movement);
      // touch panning is native (touch-action), the browser cancels the pointer once it takes over
      let pan = null;
      el.addEventListener("pointerdown", (e) => {
        const a = e.target.closest(".smap-pin");
        if (a) {
          e.preventDefault();
          drag = { code: a.dataset.code, moved: false };
          // capture on el (never leaves the document) — picking the pin re-renders every pin, so the
          // pin element itself is gone mid-drag; capture on it would die with it
          try { el.setPointerCapture(e.pointerId); } catch (_) { /* synthetic events have no active pointer */ }
          opts.onPick && opts.onPick(a.dataset.code);
          return;
        }
        pan = { x0: e.clientX, y0: e.clientY, sl: scroll.scrollLeft, st: scroll.scrollTop, moved: false, mouse: e.pointerType === "mouse" };
        if (pan.mouse) try { el.setPointerCapture(e.pointerId); } catch (_) {}
      });
      el.addEventListener("pointermove", (e) => {
        if (drag) {
          const f = frac(e);
          drag.moved = true; drag.f = f;
          // move the pin by updating its data and re-rendering — the pin elements are recreated by
          // onPick's render anyway, so dragging a live element reference would silently break
          const it = items.find((i) => i.code === drag.code);
          if (it) { it.x = f.x; it.y = f.y; }
          drawPins();
          tip.classList.add("hidden");
          return;
        }
        if (pan) {
          const dx = e.clientX - pan.x0, dy = e.clientY - pan.y0;
          if (Math.abs(dx) + Math.abs(dy) > 5) pan.moved = true;
          if (pan.moved && pan.mouse) { scroll.scrollLeft = pan.sl - dx; scroll.scrollTop = pan.st - dy; }
        }
      });
      el.addEventListener("pointerup", (e) => {
        if (drag) {
          const d = drag; drag = null;
          if (d.moved && d.f) {  // item position was already updated live during the drag
            drawHeat();
            opts.onMove && opts.onMove(d.code, d.f.x, d.f.y);
          }
          return;
        }
        if (pan) {
          const p = pan; pan = null;
          if (!p.moved && !e.target.closest(".smap-pin")) {
            const f = frac(e);
            opts.onPlace && opts.onPlace(f.x, f.y);
          }
        }
      });
      el.addEventListener("pointercancel", () => { pan = null; drag = null; });
    }

    new ResizeObserver(() => drawHeat()).observe(el);
    img.addEventListener("load", () => drawHeat());
    return { render, el };
  };
})();
