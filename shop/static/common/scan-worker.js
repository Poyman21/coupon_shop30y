/* QR decoding off the main thread, so the camera preview and the UI never stall.
   ZXing (WebAssembly, vendor/zxing-reader.js + zxing_reader.wasm) first; jsQR if that cannot load.
   Message in : {type:"init", prefer?} | {type:"frame", id, w, h, buf}  (buf = RGBA ArrayBuffer, transferred)
   Message out: {type:"ready", engine} | {type:"result", id, text|null, ms, buf}  (buf handed back for reuse) */
"use strict";
const BASE = self.location.href.replace(/[^/]*(\?.*)?$/, "");   // .../static/common/
let engine = null;
let loading = null;

function load(prefer) {
  if (loading) return loading;
  loading = (async () => {
    if (prefer !== "jsqr") {
      try {
        importScripts(BASE + "vendor/zxing-reader.js");
        self.ZXingWASM.prepareZXingModule({
          overrides: { locateFile: (p, prefix) => (p.endsWith(".wasm") ? BASE + "vendor/zxing_reader.wasm" : prefix + p) },
        });
        await self.ZXingWASM.readBarcodes(new ImageData(16, 16), { formats: ["QRCode"] }); // compile + warm up
        engine = "zxing";
        return engine;
      } catch (e) { /* fall through to jsQR */ }
    }
    importScripts(BASE + "vendor/jsQR.js");
    engine = "jsqr";
    return engine;
  })();
  return loading;
}

const ZX_OPTS = { formats: ["QRCode"], maxNumberOfSymbols: 1, tryHarder: true, tryRotate: false, tryInvert: false };

self.onmessage = async (ev) => {
  const m = ev.data;
  if (m.type === "init") {
    self.postMessage({ type: "ready", engine: await load(m.prefer) });
    return;
  }
  await load();
  const t0 = performance.now();
  let text = null;
  try {
    const data = new Uint8ClampedArray(m.buf);
    if (engine === "zxing") {
      const res = await self.ZXingWASM.readBarcodes(new ImageData(data, m.w, m.h), ZX_OPTS);
      const hit = res.find((r) => r.isValid && r.text);
      text = hit ? hit.text : null;
    } else {
      const r = self.jsQR(data, m.w, m.h, { inversionAttempts: "dontInvert" });
      text = r ? r.data : null;
    }
  } catch (e) { text = null; }
  self.postMessage({ type: "result", id: m.id, text, ms: performance.now() - t0, buf: m.buf }, [m.buf]);
};
