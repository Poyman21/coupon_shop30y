/* Continuous QR scanner: the camera stays open and every new code fires onCode once, as fast as
   the phone can decode.

   - Native BarcodeDetector when the browser has it (Android Chrome); otherwise ZXing-WASM in a
     Web Worker (scan-worker.js), with jsQR in the same worker as the last resort.
   - Decodes every camera frame (requestVideoFrameCallback / rAF), one frame in flight at a time.
   - Only the centre square (where the on-screen frame is) is decoded, so there are fewer pixels.
   - A code that stays in front of the camera fires once per dedupMs.
   The camera needs a secure context (HTTPS or localhost); callers fall back to manual / demo input.
   Debug: add ?scan_engine=jsqr|zxing|native to the page URL to force an engine. */
(function () {
  "use strict";
  const Scanner = {};
  const scriptSrc = (document.currentScript && document.currentScript.src) || "";
  const scriptBase = scriptSrc.replace(/[^/]*(\?.*)?$/, "");
  const scriptQuery = (scriptSrc.match(/\?.*$/) || [""])[0]; // same ?v= for the worker (cache busting)

  Scanner.available = function () {
    return !!(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  };

  async function nativeDetector(forced) {
    if (forced && forced !== "native") return null;
    if (!("BarcodeDetector" in window)) return null;
    try {
      const fmts = await window.BarcodeDetector.getSupportedFormats();
      if (!fmts.includes("qr_code")) return null;
      return new window.BarcodeDetector({ formats: ["qr_code"] });
    } catch (e) { return null; }
  }

  Scanner.start = async function (opts) {
    const video = opts.video, canvas = opts.canvas;
    const dedupMs = opts.dedupMs || 3000;
    const forced = new URLSearchParams(location.search).get("scan_engine");
    if (!Scanner.available()) throw new Error("nocam");

    const stream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30 } },
    });
    video.srcObject = stream;
    video.setAttribute("playsinline", "");
    video.muted = true;
    await video.play();
    const track = stream.getVideoTracks()[0];
    try { // keep refocusing as coupons come and go (Android)
      const caps = track.getCapabilities ? track.getCapabilities() : {};
      if (caps.focusMode && caps.focusMode.includes("continuous")) await track.applyConstraints({ advanced: [{ focusMode: "continuous" }] });
    } catch (e) { /* not supported */ }

    let running = true, busy = false, frames = 0, msSum = 0, engine = "";
    const recent = new Map(); // text -> last time seen

    function emit(text) {
      const now = Date.now();
      const last = recent.get(text);
      recent.set(text, now);
      if (last && now - last < dedupMs) return;
      opts.onCode(text);
    }
    function stat(ms) {
      frames++; msSum += ms;
      if (opts.onStats && frames % 15 === 0) { opts.onStats({ engine, ms: Math.round(msSum / 15) }); msSum = 0; }
    }

    // centre square of the frame -> at most `size` px, RGBA
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    function grab(size) {
      const vw = video.videoWidth, vh = video.videoHeight;
      const side = Math.round(Math.min(vw, vh) * 0.82);
      const out = Math.min(size, side);
      if (canvas.width !== out) { canvas.width = out; canvas.height = out; }
      ctx.drawImage(video, (vw - side) / 2, (vh - side) / 2, side, side, 0, 0, out, out);
      return ctx.getImageData(0, 0, out, out);
    }

    let step;
    const detector = await nativeDetector(forced);
    if (detector) {
      engine = "native";
      step = async () => {
        const t0 = performance.now();
        try {
          const codes = await detector.detect(video);
          if (codes.length && codes[0].rawValue) emit(codes[0].rawValue);
        } catch (e) { /* next frame */ }
        stat(performance.now() - t0);
      };
    } else {
      const worker = new Worker(scriptBase + "scan-worker.js" + scriptQuery);
      engine = await new Promise((resolve) => {
        worker.onmessage = (ev) => { if (ev.data.type === "ready") resolve(ev.data.engine); };
        worker.postMessage({ type: "init", prefer: forced === "jsqr" ? "jsqr" : "zxing" });
      });
      const size = engine === "zxing" ? 720 : 420; // jsQR is much slower per pixel
      let pending = null;
      worker.onmessage = (ev) => {
        const m = ev.data;
        if (m.type !== "result" || !pending) return;
        if (m.text) emit(m.text);
        stat(m.ms);
        const done = pending; pending = null; done();
      };
      step = () => new Promise((resolve) => {
        const img = grab(size);
        pending = resolve;
        worker.postMessage({ type: "frame", id: frames, w: img.width, h: img.height, buf: img.data.buffer }, [img.data.buffer]);
      });
      Scanner._worker = worker;
    }
    if (opts.onStats) opts.onStats({ engine, ms: null });

    const nextFrame = video.requestVideoFrameCallback
      ? (fn) => video.requestVideoFrameCallback(fn)
      : (fn) => requestAnimationFrame(fn);
    async function tick() {
      if (!running) return;
      if (!busy && video.readyState >= 2 && video.videoWidth) {
        busy = true;
        try { await step(); } finally { busy = false; }
      }
      if (running) nextFrame(tick);
    }
    nextFrame(tick);

    return {
      engine,
      stop() {
        running = false;
        stream.getTracks().forEach((t) => t.stop());
        if (Scanner._worker) { Scanner._worker.terminate(); Scanner._worker = null; }
      },
      async torch(on) {
        const caps = track.getCapabilities ? track.getCapabilities() : {};
        if (!caps.torch) return false;
        await track.applyConstraints({ advanced: [{ torch: !!on }] });
        return true;
      },
    };
  };

  window.Scanner = Scanner;
})();
