/* Processing worker: decode -> analyse -> edit -> encode, all on the photographer's device. */
importScripts("engine.js?v=2", "jpeg.js?v=2", "zip.js?v=2");
const E = self.APSEngine, J = self.APSJpeg, Z = self.APSZip;

async function decode(file) {
  const bmp = await createImageBitmap(file, { imageOrientation: "from-image", premultiplyAlpha: "none" });
  const w = bmp.width, h = bmp.height, c = new OffscreenCanvas(w, h), ctx = c.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(bmp, 0, 0);
  const data = ctx.getImageData(0, 0, w, h).data;
  return { bmp, w, h, data };
}
function toPlanes(data, n) {
  const r = new Float32Array(n), g = new Float32Array(n), b = new Float32Array(n);
  let hasAlpha = false;
  for (let i = 0, p = 0; i < n; i++, p += 4) { r[i] = data[p] / 255; g[i] = data[p + 1] / 255; b[i] = data[p + 2] / 255; if (data[p + 3] !== 255) hasAlpha = true; }
  return { planes: [r, g, b], hasAlpha };
}
async function preview(source, w, h, max, quality) {
  const s = Math.min(1, max / Math.max(w, h)), nw = Math.max(1, Math.round(w * s)), nh = Math.max(1, Math.round(h * s));
  const c = new OffscreenCanvas(nw, nh), ctx = c.getContext("2d");
  ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = "high";
  ctx.drawImage(source, 0, 0, nw, nh);
  return c.convertToBlob({ type: "image/jpeg", quality });
}
function kindOf(file) {
  const t = (file.type || "").toLowerCase(), n = (file.name || "").toLowerCase();
  if (t.includes("png") || n.endsWith(".png")) return "png";
  if (t.includes("webp") || n.endsWith(".webp")) return "webp";
  return "jpeg";
}

async function smallPlanes(file) {
  const { bmp, w, h, data } = await decode(file); bmp.close();
  const n = w * h, { planes } = toPlanes(data, n), P = E.makeProxy(planes, w, h, 1600);
  return { planes: P.planes, w: P.w, h: P.h };
}

self.onmessage = async ev => {
  const { id, type, file, style, overrides, profile, strength, before } = ev.data;
  try {
    if (type === "learn") {
      const ex = { after: await smallPlanes(file) };
      if (before) ex.before = await smallPlanes(before);
      self.postMessage({ id, ok: true, type, part: E.learnOne(ex) });
      return;
    }
    const t0 = performance.now();
    const { bmp, w, h, data } = await decode(file);
    const n = w * h, { planes, hasAlpha } = toPlanes(data, n);
    const a = E.analyze(planes, w, h);
    if (type === "inspect") {
      const q = E.assess(a), hash = E.dhash(a._proxy.planes, a._proxy.w, a._proxy.h);
      const before = await preview(bmp, w, h, 1600, 0.85), thumb = await preview(bmp, w, h, 420, 0.8);
      bmp.close();
      self.postMessage({ id, ok: true, type, w, h, flags: q.flags, score: q.score, hash, before, thumb });
      return;
    }
    const params = E.buildParams(style, overrides, profile, strength);
    const res = E.process(planes, w, h, params, a);
    const out = new Uint8ClampedArray(n * 4), [R, G, B] = res.planes;
    for (let i = 0, p = 0; i < n; i++, p += 4) {
      out[p] = R[i] * 255 + 0.5; out[p + 1] = G[i] * 255 + 0.5; out[p + 2] = B[i] * 255 + 0.5; out[p + 3] = data[p + 3];
    }
    const kind = kindOf(file);
    let blob;
    if (kind === "jpeg") {
      const orig = new Uint8Array(await file.arrayBuffer());
      const bytes = J.encode(out, w, h, 95, J.extractExif(orig));
      blob = new Blob([bytes], { type: "image/jpeg" });
    } else {
      const c = new OffscreenCanvas(w, h); c.getContext("2d").putImageData(new ImageData(out, w, h), 0, 0);
      blob = await c.convertToBlob(kind === "png" ? { type: "image/png" } : { type: "image/webp", quality: 0.95 });
    }
    const crc = Z.crc32(new Uint8Array(await blob.arrayBuffer()));
    const outBmp = await createImageBitmap(new ImageData(out, w, h));
    const after = await preview(outBmp, w, h, 1600, 0.85), thumbAfter = await preview(outBmp, w, h, 420, 0.8);
    outBmp.close(); bmp.close();
    res.report.seconds = Math.round((performance.now() - t0) / 100) / 10;
    self.postMessage({ id, ok: true, type, blob, crc, size: blob.size, after, thumbAfter, report: res.report, hasAlpha });
  } catch (e) {
    self.postMessage({ id, ok: false, type, error: String(e && e.message || e) });
  }
};
