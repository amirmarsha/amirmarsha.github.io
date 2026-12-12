/* AI PHOTO STUDIO - in-browser editing engine.
 * A faithful JavaScript port of the Python engine (engine/analysis.py + pipeline.py):
 * every photo is measured and receives its own corrections. Runs inside a Web Worker,
 * so photos never leave the photographer's device.
 * Works in browsers (importScripts) and in Node (require) for testing.
 */
(function (root) {
"use strict";

// ------------------------------------------------------------------ styles (same as styles.py)
const BASE = {
  exposure_target: 0.45, skin_target: 0.62, exposure_bias: 0, wb_strength: 0.75, temperature: 0, tint: 0,
  contrast: 10, highlights: -30, shadows: 20, whites: 0, blacks: 0, clarity: 15, vibrance: 15, saturation: 0,
  skin_protect: 0.8, sharpen: 30, denoise: 50, auto_levels: 0.6, fade: 0,
  split_shadow_hue: 0, split_shadow_sat: 0, split_highlight_hue: 0, split_highlight_sat: 0,
};
const PRESETS = {
  wedding: { he: "חתונות", en: "Wedding", p: { exposure_target: 0.52, skin_target: 0.66, temperature: 8, contrast: 4, highlights: -45, shadows: 30, clarity: 8, vibrance: 10, saturation: -4, sharpen: 22, fade: 4, split_highlight_hue: 45, split_highlight_sat: 6 } },
  events: { he: "אירועים", en: "Events", p: { exposure_target: 0.47, wb_strength: 0.9, contrast: 12, highlights: -40, shadows: 40, clarity: 18, vibrance: 18, denoise: 75, sharpen: 28 } },
  portrait: { he: "פורטרט", en: "Portrait", p: { exposure_target: 0.46, skin_target: 0.63, temperature: 4, contrast: 10, clarity: 6, vibrance: 8, skin_protect: 1.0, sharpen: 26, denoise: 60 } },
  fashion: { he: "אופנה", en: "Fashion", p: { exposure_target: 0.47, wb_strength: 0.9, contrast: 22, highlights: -25, shadows: 10, clarity: 22, vibrance: 12, sharpen: 40, auto_levels: 0.8 } },
  newborn: { he: "ניו בורן", en: "Newborn", p: { exposure_target: 0.55, skin_target: 0.68, temperature: 10, tint: -4, contrast: -6, highlights: -35, shadows: 25, clarity: 0, vibrance: -5, saturation: -8, skin_protect: 1.0, sharpen: 12, denoise: 80, fade: 6 } },
  family: { he: "משפחה", en: "Family", p: { exposure_target: 0.49, temperature: 6, contrast: 10, shadows: 25, clarity: 12, vibrance: 16, sharpen: 26 } },
  real_estate: { he: "נדל\"ן", en: "Real Estate", p: { exposure_target: 0.55, wb_strength: 1.0, contrast: 8, highlights: -70, shadows: 60, clarity: 30, vibrance: 10, sharpen: 35, auto_levels: 0.9 } },
  nature: { he: "טבע", en: "Nature", p: { exposure_target: 0.45, wb_strength: 0.5, contrast: 16, highlights: -55, shadows: 35, clarity: 30, vibrance: 30, saturation: 4, sharpen: 38 } },
  commercial: { he: "מסחרי", en: "Commercial", p: { exposure_target: 0.50, wb_strength: 1.0, contrast: 14, highlights: -30, shadows: 20, clarity: 20, vibrance: 6, sharpen: 42, denoise: 70, auto_levels: 0.9 } },
  cinematic: { he: "קולנועי", en: "Cinematic", p: { exposure_target: 0.40, skin_target: 0.58, contrast: 20, highlights: -40, shadows: 5, clarity: 18, vibrance: 5, saturation: -10, sharpen: 24, fade: 10, split_shadow_hue: 200, split_shadow_sat: 22, split_highlight_hue: 38, split_highlight_sat: 16 } },
};
const ADJUSTABLE = { exposure_bias: [-3, 3], temperature: [-100, 100], tint: [-100, 100], contrast: [-100, 100], highlights: [-100, 100], shadows: [-100, 100], clarity: [0, 100], vibrance: [-100, 100], saturation: [-100, 100], sharpen: [0, 100], denoise: [0, 100] };
const ADDITIVE = new Set(["exposure_bias", "temperature", "tint", "contrast", "highlights", "shadows", "vibrance", "saturation"]);

function buildParams(key, overrides, profile, strength) {
  const p = Object.assign({}, BASE, profile ? {} : (PRESETS[key] || PRESETS.portrait).p);
  if (profile) { p.style_profile = profile; p.style_strength = strength ?? 1; }
  for (const [k, v] of Object.entries(overrides || {})) {
    if (!(k in ADJUSTABLE) || v === null || v === undefined || v === "") continue;
    const [lo, hi] = ADJUSTABLE[k], x = +v;
    if (ADDITIVE.has(k)) p[k] = k === "exposure_bias" ? Math.max(lo, Math.min(hi, p[k] + x)) : Math.max(lo * 2, Math.min(hi * 2, p[k] + x));
    else p[k] = Math.max(lo, Math.min(hi, x));
  }
  return p;
}

// ------------------------------------------------------------------ colour helpers
const N = 1 << 16;
const TO_LIN = new Float32Array(N + 1), TO_SRGB = new Float32Array(N + 1);
for (let i = 0; i <= N; i++) {
  const x = i / N;
  TO_LIN[i] = x <= 0.04045 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4);
  TO_SRGB[i] = x <= 0.0031308 ? x * 12.92 : 1.055 * Math.pow(x, 1 / 2.4) - 0.055;
}
function lut(table, x) {          // linear interpolation in a 65k table (error < 1e-6)
  if (x <= 0) return table[0];
  if (x >= 1) return table[N];
  const f = x * N, i = f | 0, t = f - i;
  return table[i] + (table[i + 1] - table[i]) * t;
}
const s2l = x => lut(TO_LIN, x), l2s = x => lut(TO_SRGB, x);
const clamp01 = x => x < 0 ? 0 : x > 1 ? 1 : x;
function smoothstep(e0, e1, x) { const t = clamp01((x - e0) / (e1 - e0)); return t * t * (3 - 2 * t); }

// OpenCV-compatible sRGB(linear) -> Lab (D65), L in 0..100
const XN = 0.950456, ZN = 1.088754;
function fLab(t) { return t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116; }
function linToLab(r, g, b, out, i) {
  const X = (0.412453 * r + 0.357580 * g + 0.180423 * b) / XN;
  const Y = 0.212671 * r + 0.715160 * g + 0.072169 * b;
  const Z = (0.019334 * r + 0.119193 * g + 0.950227 * b) / ZN;
  const fx = fLab(X), fy = fLab(Y), fz = fLab(Z);
  out[0][i] = Y > 0.008856 ? 116 * fy - 16 : 903.3 * Y;
  out[1][i] = 500 * (fx - fy);
  out[2][i] = 200 * (fy - fz);
}
function labToLin(L, a, b) {
  const fy = (L + 16) / 116, fx = fy + a / 500, fz = fy - b / 200;
  const inv = f => { const f3 = f * f * f; return f3 > 0.008856 ? f3 : (f - 16 / 116) / 7.787; };
  const Y = L > 7.9996 ? fy * fy * fy : L / 903.3;
  const X = inv(fx) * XN, Z = inv(fz) * ZN;
  return [3.240479 * X - 1.53715 * Y - 0.498535 * Z, -0.969256 * X + 1.875991 * Y + 0.041556 * Z, 0.055648 * X - 0.204043 * Y + 1.057311 * Z];
}

// ------------------------------------------------------------------ image utilities (planar float images)
function areaResize(src, w, h, nw, nh) {   // box/area downscale, like cv2.INTER_AREA
  const out = new Float32Array(nw * nh), sx = w / nw, sy = h / nh;
  for (let y = 0; y < nh; y++) {
    const y0 = Math.floor(y * sy), y1 = Math.max(y0 + 1, Math.floor((y + 1) * sy));
    for (let x = 0; x < nw; x++) {
      const x0 = Math.floor(x * sx), x1 = Math.max(x0 + 1, Math.floor((x + 1) * sx));
      let s = 0;
      for (let yy = y0; yy < y1; yy++) { const row = yy * w; for (let xx = x0; xx < x1; xx++) s += src[row + xx]; }
      out[y * nw + x] = s / ((y1 - y0) * (x1 - x0));
    }
  }
  return out;
}
function bilinearResize(src, w, h, nw, nh) {
  const out = new Float32Array(nw * nh), sx = w / nw, sy = h / nh;
  for (let y = 0; y < nh; y++) {
    let fy = (y + 0.5) * sy - 0.5; if (fy < 0) fy = 0; let y0 = fy | 0; if (y0 > h - 2) y0 = Math.max(0, h - 2);
    const ty = Math.min(1, fy - y0), y1 = Math.min(h - 1, y0 + 1);
    for (let x = 0; x < nw; x++) {
      let fx = (x + 0.5) * sx - 0.5; if (fx < 0) fx = 0; let x0 = fx | 0; if (x0 > w - 2) x0 = Math.max(0, w - 2);
      const tx = Math.min(1, fx - x0), x1 = Math.min(w - 1, x0 + 1);
      const a = src[y0 * w + x0], b = src[y0 * w + x1], c = src[y1 * w + x0], d = src[y1 * w + x1];
      out[y * nw + x] = (a + (b - a) * tx) + ((c + (d - c) * tx) - (a + (b - a) * tx)) * ty;
    }
  }
  return out;
}
function gaussKernel(sigma) {
  const r = Math.max(1, Math.ceil(sigma * 3)), k = new Float32Array(2 * r + 1);
  let s = 0; for (let i = -r; i <= r; i++) { k[i + r] = Math.exp(-(i * i) / (2 * sigma * sigma)); s += k[i + r]; }
  for (let i = 0; i < k.length; i++) k[i] /= s;
  return k;
}
const refl = (i, n) => i < 0 ? Math.min(n - 1, -i) : i >= n ? Math.max(0, 2 * n - 2 - i) : i;  // reflect101
function gaussBlur(src, w, h, sigma) {      // exact separable Gaussian (small sigmas)
  const k = gaussKernel(sigma), r = (k.length - 1) >> 1, tmp = new Float32Array(w * h), out = new Float32Array(w * h);
  for (let y = 0; y < h; y++) { const row = y * w; for (let x = 0; x < w; x++) { let s = 0; for (let j = -r; j <= r; j++) s += k[j + r] * src[row + refl(x + j, w)]; tmp[row + x] = s; } }
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { let s = 0; for (let j = -r; j <= r; j++) s += k[j + r] * tmp[refl(y + j, h) * w + x]; out[y * w + x] = s; }
  return out;
}
function boxBlur(src, w, h, r) {            // O(n) box filter, reflect borders
  if (r < 1) return Float32Array.from(src);
  const tmp = new Float32Array(w * h), out = new Float32Array(w * h), d = 2 * r + 1;
  for (let y = 0; y < h; y++) {
    const row = y * w; let s = 0;
    for (let j = -r; j <= r; j++) s += src[row + refl(j, w)];
    for (let x = 0; x < w; x++) { tmp[row + x] = s / d; s += src[row + refl(x + r + 1, w)] - src[row + refl(x - r, w)]; }
  }
  for (let x = 0; x < w; x++) {
    let s = 0;
    for (let j = -r; j <= r; j++) s += tmp[refl(j, h) * w + x];
    for (let y = 0; y < h; y++) { out[y * w + x] = s / d; s += tmp[refl(y + r + 1, h) * w + x] - tmp[refl(y - r, h) * w + x]; }
  }
  return out;
}
function bigBlur(src, w, h, sigma) {        // large Gaussian ~ 3 box passes
  const r = Math.max(1, Math.round(Math.sqrt((12 * sigma * sigma) / 3 + 1) / 2 - 0.5));
  return boxBlur(boxBlur(boxBlur(src, w, h, r), w, h, r), w, h, r);
}
function percentiles(arr, ps, step = 1) {   // histogram percentiles for values in [0,1]
  const B = 4096, hist = new Uint32Array(B); let n = 0;
  for (let i = 0; i < arr.length; i += step) { let v = arr[i]; v = v < 0 ? 0 : v > 1 ? 1 : v; hist[Math.min(B - 1, (v * B) | 0)]++; n++; }
  return ps.map(p => { const target = (p / 100) * (n - 1); let c = 0; for (let b = 0; b < B; b++) { c += hist[b]; if (c > target) return (b + 0.5) / B; } return 1; });
}

// ------------------------------------------------------------------ analysis
const PROXY = 1024;
function makeProxy(planes, w, h, size = PROXY) {
  const s = size / Math.max(w, h);
  if (s >= 1) return { planes: planes.map(p => Float32Array.from(p)), w, h };
  const nw = Math.max(1, Math.round(w * s)), nh = Math.max(1, Math.round(h * s));
  return { planes: planes.map(p => areaResize(p, w, h, nw, nh)), w: nw, h: nh };
}
function skinMask(P) {
  const { planes: [r, g, b], w, h } = P, n = w * h, m = new Float32Array(n), Yn = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const R = Math.floor(clamp01(r[i]) * 255), G = Math.floor(clamp01(g[i]) * 255), Bl = Math.floor(clamp01(b[i]) * 255);
    const Y = 0.299 * R + 0.587 * G + 0.114 * Bl, Cr = (R - Y) * 0.713 + 128, Cb = (Bl - Y) * 0.564 + 128;
    const d = ((Cr - 152) / 13) ** 2 + ((Cb - 109) / 14) ** 2;
    m[i] = (Y > 35 && Y < 245) ? Math.exp(-0.5 * d) : 0;
    Yn[i] = Y / 255;
  }
  // skin is smooth: suppress textured skin-coloured regions (fur, wood, sand)
  const mu = boxBlur(Yn, w, h, 3), sq = new Float32Array(n);
  for (let i = 0; i < n; i++) sq[i] = Yn[i] * Yn[i];
  const mu2 = boxBlur(sq, w, h, 3);
  for (let i = 0; i < n; i++) { const sd = Math.sqrt(Math.max(mu2[i] - mu[i] * mu[i], 0)); m[i] *= clamp01(1 - (sd - 0.03) / 0.05); }
  const out = gaussBlur(m, w, h, Math.max(1, w / 300));
  for (let i = 0; i < n; i++) out[i] = clamp01(out[i]);
  return out;
}
function analyze(planes, w, h) {
  const P = makeProxy(planes, w, h), [r, g, b] = P.planes, n = P.w * P.h;
  const lab = [new Float32Array(n), new Float32Array(n), new Float32Array(n)];
  const lr = new Float32Array(n), lg = new Float32Array(n), lb = new Float32Array(n), Y = new Float32Array(n), L = new Float32Array(n);
  let clipHi = 0, clipLo = 0;
  for (let i = 0; i < n; i++) {
    lr[i] = s2l(r[i]); lg[i] = s2l(g[i]); lb[i] = s2l(b[i]);
    Y[i] = 0.2126 * lr[i] + 0.7152 * lg[i] + 0.0722 * lb[i];
    linToLab(lr[i], lg[i], lb[i], lab, i); L[i] = lab[0][i] / 100;
    const mx = Math.max(r[i], g[i], b[i]); if (mx >= 0.995) clipHi++; if (mx <= 0.005) clipLo++;
  }
  const p = percentiles(L, [0.5, 2, 10, 50, 90, 98, 99.5]);
  // illuminant: shades-of-gray (p=6) blended with a grey-pixel estimate
  const valid = []; for (let i = 0; i < n; i++) if (Math.max(r[i], g[i], b[i]) < 0.98 && Y[i] > 0.01) valid.push(i);
  const idx = valid.length >= 100 ? valid : Array.from({ length: n }, (_, i) => i);
  let s0 = 0, s1 = 0, s2 = 0;
  for (const i of idx) { s0 += lr[i] ** 6; s1 += lg[i] ** 6; s2 += lb[i] ** 6; }
  let sog = [Math.pow(s0 / idx.length, 1 / 6) + 1e-6, Math.pow(s1 / idx.length, 1 / 6) + 1e-6, Math.pow(s2 / idx.length, 1 / 6) + 1e-6];
  sog = sog.map(v => v / sog[1]);
  let grayW = 0, illum = sog;
  const cand = idx.filter(i => L[i] > 0.3 && L[i] < 0.97);
  if (cand.length > 200) {
    const C = cand.map(i => Math.hypot(lab[1][i], lab[2][i])).sort((a, b2) => a - b2);
    const thr = C[Math.floor(0.08 * (C.length - 1))];
    let a0 = 0, a1 = 0, a2 = 0, k = 0;
    for (const i of cand) if (Math.hypot(lab[1][i], lab[2][i]) <= thr) { a0 += lr[i]; a1 += lg[i]; a2 += lb[i]; k++; }
    let gp = [a0 / k + 1e-6, a1 / k + 1e-6, a2 / k + 1e-6]; gp = gp.map(v => v / gp[1]);
    grayW = clamp01((25 - thr) / 15) * 0.8;
    illum = [0, 1, 2].map(c => Math.exp(grayW * Math.log(gp[c]) + (1 - grayW) * Math.log(sog[c])));
  }
  // skin
  const sk = skinMask(P);
  let skinCount = 0, sw = 0, sl = 0;
  for (let i = 0; i < n; i++) { if (sk[i] > 0.5) skinCount++; sw += sk[i] + 1e-6; sl += L[i] * (sk[i] + 1e-6); }
  const skinFrac = skinCount / n, skinL = skinFrac > 0.01 ? sl / sw : null;
  // noise: Immerkaer estimator on a full-resolution centre crop
  const cy = h >> 1, cx = w >> 1, rr = 512, y0 = Math.max(0, cy - rr), y1 = Math.min(h, cy + rr), x0 = Math.max(0, cx - rr), x1 = Math.min(w, cx + rr);
  const cw = x1 - x0, ch = y1 - y0, g8 = new Float32Array(cw * ch);
  for (let y = 0; y < ch; y++) for (let x = 0; x < cw; x++) {
    const i = (y + y0) * w + x + x0;
    g8[y * cw + x] = Math.floor(0.299 * Math.floor(clamp01(planes[0][i]) * 255) + 0.587 * Math.floor(clamp01(planes[1][i]) * 255) + 0.114 * Math.floor(clamp01(planes[2][i]) * 255) + 0.5);
  }
  const resp = [];
  for (let y = 1; y < ch - 1; y++) for (let x = 1; x < cw - 1; x++) {
    const i = y * cw + x;
    const v = g8[i - cw - 1] - 2 * g8[i - cw] + g8[i - cw + 1] - 2 * g8[i - 1] + 4 * g8[i] - 2 * g8[i + 1] + g8[i + cw - 1] - 2 * g8[i + cw] + g8[i + cw + 1];
    resp.push(Math.abs(v));
  }
  resp.sort((a, b2) => a - b2);
  const noise = resp.length ? resp[resp.length >> 1] * 1.4826 / 6 * 1.35 : 0;
  // sharpness: Laplacian (OpenCV ksize=3 kernel) relative to local contrast, per tile
  const pw = P.w, ph = P.h, gray = new Float32Array(n);
  for (let i = 0; i < n; i++) gray[i] = Math.floor(0.299 * Math.floor(clamp01(r[i]) * 255) + 0.587 * Math.floor(clamp01(g[i]) * 255) + 0.114 * Math.floor(clamp01(b[i]) * 255) + 0.5) / 255;
  const lap = new Float32Array(n);
  for (let y = 0; y < ph; y++) for (let x = 0; x < pw; x++) {
    const gy = (yy, xx) => gray[refl(yy, ph) * pw + refl(xx, pw)];
    lap[y * pw + x] = 2 * gy(y - 1, x - 1) + 2 * gy(y - 1, x + 1) + 2 * gy(y + 1, x - 1) + 2 * gy(y + 1, x + 1) - 8 * gy(y, x);
  }
  const meanVar = (arr, list) => { let s = 0, s2 = 0; for (const i of list) { s += arr[i]; s2 += arr[i] * arr[i]; } const m = s / list.length; return [m, s2 / list.length - m * m]; };
  const all = Array.from({ length: n }, (_, i) => i);
  const sharpGlobal = meanVar(lap, all)[1] / (meanVar(gray, all)[1] + 1e-4) * 100;
  const tiles = [];
  for (let ty = 0; ty < 6; ty++) for (let tx = 0; tx < 6; tx++) {
    const list = [];
    for (let y = Math.floor(ty * ph / 6); y < Math.floor((ty + 1) * ph / 6); y++) for (let x = Math.floor(tx * pw / 6); x < Math.floor((tx + 1) * pw / 6); x++) list.push(y * pw + x);
    if (!list.length) continue;
    const sd = Math.sqrt(meanVar(gray, list)[1]);
    if (sd > 0.03) tiles.push(meanVar(lap, list)[1] / (sd * sd) * 100);
  }
  tiles.sort((a, b2) => a - b2);
  const sharpPeak = tiles.length ? tiles[Math.min(tiles.length - 1, Math.round(0.9 * (tiles.length - 1)))] : sharpGlobal;
  let sat = 0; for (let i = 0; i < n; i++) sat += Math.max(r[i], g[i], b[i]) - Math.min(r[i], g[i], b[i]);
  return {
    width: w, height: h, L_percentiles: p, median_L: p[3], clipped_highlights: clipHi / n, clipped_shadows: clipLo / n,
    illuminant: illum, wb_confidence: Math.round(grayW * 100) / 100, faces: 0, face_detector: "skin-chroma",
    skin_fraction: skinFrac, skin_L: skinL, noise_sigma: noise, sharpness: sharpGlobal, sharpness_peak: sharpPeak,
    saturation_mean: sat / n, _proxy: P, _skin: sk,
  };
}

// ------------------------------------------------------------------ culling (quality.py)
function dhash(planes, w, h) {
  const n = w * h, g = new Float32Array(n);
  for (let i = 0; i < n; i++) g[i] = Math.floor(0.299 * Math.floor(clamp01(planes[0][i]) * 255) + 0.587 * Math.floor(clamp01(planes[1][i]) * 255) + 0.114 * Math.floor(clamp01(planes[2][i]) * 255) + 0.5);
  const s = areaResize(g, w, h, 9, 8); let bits = "";
  for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) bits += s[y * 9 + x + 1] > s[y * 9 + x] ? "1" : "0";
  return BigInt("0b" + bits).toString(16).padStart(16, "0");
}
function hamming(a, b) { let x = BigInt("0x" + a) ^ BigInt("0x" + b), c = 0; while (x) { c += Number(x & 1n); x >>= 1n; } return c; }
function assess(a) {
  const flags = [];
  if (a.sharpness_peak < 35) flags.push("blurry"); else if (a.sharpness_peak < 90) flags.push("soft");
  if (a.width * a.height < 2000000) flags.push("low_resolution");
  if (a.clipped_highlights > 0.08) flags.push("overexposed");
  if (a.median_L < 0.12 && a.clipped_shadows > 0.2) flags.push("underexposed");
  if (a.noise_sigma > 8) flags.push("noisy");
  let score = 100 - (flags.includes("blurry") ? 45 : flags.includes("soft") ? 15 : 0) - (flags.includes("low_resolution") ? 10 : 0)
    - (flags.includes("overexposed") ? 10 : 0) - (flags.includes("underexposed") ? 10 : 0) - Math.min(15, a.noise_sigma);
  return { flags, score: Math.round(Math.max(0, score) * 10) / 10 };
}
function groupDuplicates(items, threshold = 8) {   // items: [{id, hash, score}]
  const parent = new Map(items.map(i => [i.id, i.id]));
  const find = x => { while (parent.get(x) !== x) { parent.set(x, parent.get(parent.get(x))); x = parent.get(x); } return x; };
  for (let i = 0; i < items.length; i++) for (let j = i + 1; j < items.length; j++)
    if (hamming(items[i].hash, items[j].hash) <= threshold) parent.set(find(items[i].id), find(items[j].id));
  const groups = new Map(); for (const it of items) { const r = find(it.id); if (!groups.has(r)) groups.set(r, []); groups.get(r).push(it); }
  const out = {}; for (const m of groups.values()) if (m.length > 1) { const best = m.reduce((a, b) => b.score > a.score ? b : a); for (const x of m) if (x.id !== best.id) out[x.id] = best.id; }
  return out;
}


// ------------------------------------------------------------------ learned personal style
// A photographer's look is learned from photos she already edited: the tone curve (lightness
// quantiles), overall colour cast, colour intensity, and the tint of shadows / midtones / highlights.
// When before+after pairs are given, the exact tone mapping between them is learned as well.
const QS = [1, 3, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 97, 99];
const BANDS = [[0, 0.33], [0.33, 0.66], [0.66, 1.01]];
function labStats(planes, w, h) {
  const P = makeProxy(planes, w, h, 512), n = P.w * P.h, [r, g, b] = P.planes;
  const lab = [new Float32Array(n), new Float32Array(n), new Float32Array(n)];
  for (let i = 0; i < n; i++) linToLab(s2l(r[i]), s2l(g[i]), s2l(b[i]), lab, i);
  const L = lab[0].map(v => v / 100);
  const q = percentiles(L, QS);
  const bands = BANDS.map(() => ({ a: 0, b: 0, c: 0, k: 0 }));
  let ca = 0, cb = 0, cc = 0;
  for (let i = 0; i < n; i++) {
    const a = lab[1][i], bb = lab[2][i], c = Math.hypot(a, bb); ca += a; cb += bb; cc += c;
    const bi = L[i] < 0.33 ? 0 : L[i] < 0.66 ? 1 : 2, B2 = bands[bi]; B2.a += a; B2.b += bb; B2.c += c; B2.k++;
  }
  return { q, a: ca / n, b: cb / n, chroma: cc / n,
           bands: bands.map(x => x.k ? { a: x.a / x.k, b: x.b / x.k, c: x.c / x.k } : { a: 0, b: 0, c: 0 }) };
}
function avg(list, f) { return list.reduce((s, x) => s + f(x), 0) / list.length; }
const GRID = Array.from({ length: 21 }, (_, i) => i / 20);
/** Learn WHAT THE PHOTOGRAPHER DOES (not what her photos contain): for every example, compare the
 *  engine's neutral automatic correction with her finished photo, and average the tone curve and
 *  per-tone colour change between them. examples: [{after:{planes,w,h}, before?:{planes,w,h}}] */
function learnOne(e) {
  const src = e.before || e.after;
  const corrected = process(src.planes, src.w, src.h, Object.assign({}, BASE));
  const c = labStats(corrected.planes, src.w, src.h), t = labStats(e.after.planes, e.after.w, e.after.h);
  const xs = monotone(c.q), ys = monotone(t.q);
  return { pair: !!e.before, curve: GRID.map(x => clamp01(interp(x, xs, ys))),
           shifts: BANDS.map((_, k) => ({ a: t.bands[k].a - c.bands[k].a, b: t.bands[k].b - c.bands[k].b,
                                          g: Math.max(0.5, Math.min(1.8, t.bands[k].c / Math.max(1, c.bands[k].c))) })) };
}
function combineStyle(parts, name) {
  return { version: 2, name: name || "", count: parts.length, pairs: parts.filter(p => p.pair).length,
           curve: GRID.map((_, k) => avg(parts, p => p.curve[k])),
           bands: BANDS.map((_, k) => ({ a: avg(parts, p => p.shifts[k].a), b: avg(parts, p => p.shifts[k].b), g: Math.exp(avg(parts, p => Math.log(p.shifts[k].g))) })) };
}
function learnStyle(examples, name) { return combineStyle(examples.map(learnOne), name); }
function interp(x, xs, ys) {
  if (x <= xs[0]) return ys[0] + (x - xs[0]) * ((ys[1] - ys[0]) / Math.max(1e-6, xs[1] - xs[0]));
  for (let i = 1; i < xs.length; i++) if (x <= xs[i]) { const t = (x - xs[i - 1]) / Math.max(1e-6, xs[i] - xs[i - 1]); return ys[i - 1] + t * (ys[i] - ys[i - 1]); }
  const m = xs.length - 1; return ys[m] + (x - xs[m]) * ((ys[m] - ys[m - 1]) / Math.max(1e-6, xs[m] - xs[m - 1]));
}
function monotone(arr) { const o = arr.slice(); for (let i = 1; i < o.length; i++) o[i] = Math.max(o[i], o[i - 1] + 1e-4); return o; }
/** Apply a learned look to an already-corrected image (L 0..1, a, b), in place. */
function applyStyle(L, A, B, n, prof, strength, skin) {
  if (!prof || !prof.curve || strength <= 0) return;
  const s = Math.min(1.2, strength), curve = monotone(prof.curve);
  const lutT = new Float32Array(1025);
  for (let i = 0; i <= 1024; i++) { const x = i / 1024; lutT[i] = clamp01(x + s * (clamp01(interp(x, GRID, curve)) - x)); }
  const mids = [0.165, 0.495, 0.83], bd = prof.bands;
  for (let i = 0; i < n; i++) {
    const l = L[i], t = l <= mids[0] ? [1, 0, 0] : l >= mids[2] ? [0, 0, 1] : l < mids[1] ? [(mids[1] - l) / (mids[1] - mids[0]), (l - mids[0]) / (mids[1] - mids[0]), 0] : [0, (mids[2] - l) / (mids[2] - mids[1]), (l - mids[1]) / (mids[2] - mids[1])];
    let da = 0, db = 0, gg = 0;
    for (let k = 0; k < 3; k++) { da += t[k] * bd[k].a; db += t[k] * bd[k].b; gg += t[k] * bd[k].g; }
    const cs = s * (skin ? 1 - 0.35 * skin[i] : 1);     // a little gentler on skin
    A[i] = A[i] * (1 + (gg - 1) * cs) + da * cs;
    B[i] = B[i] * (1 + (gg - 1) * cs) + db * cs;
    const f = l * 1024, j = f | 0; L[i] = j >= 1024 ? lutT[1024] : lutT[j] + (lutT[j + 1] - lutT[j]) * (f - j);
  }
}

// ------------------------------------------------------------------ the pipeline (pipeline.py)
const lightnessToY = L => { const L100 = L * 100; return L100 > 8 ? ((L100 + 16) / 116) ** 3 : L100 / 903.3; };
function shoulder(x, k) { return x <= k ? x : k + (1 - k) * Math.tanh((x - k) / (1 - k)); }

function process(planes, w, h, params, a) {
  a = a || analyze(planes, w, h);
  const n = w * h, rep = {}, sizeFactor = Math.max(w, h) / 1024;
  const [R, G, B] = planes;

  // white balance gains
  let gains = a.illuminant.map(v => 1 / v);
  let strength = params.wb_strength * (0.35 + 0.65 * (a.wb_confidence ?? 1));
  if (Math.max(...gains) / Math.min(...gains) > 1.6) strength *= 0.55;
  gains = gains.map(g => Math.pow(g, strength));
  const t = params.temperature / 100; gains[0] *= 1 + 0.16 * t; gains[2] *= 1 - 0.16 * t; gains[1] *= 1 - 0.10 * (params.tint / 100);
  const norm = 0.2126 * gains[0] + 0.7152 * gains[1] + 0.0722 * gains[2];
  gains = gains.map(g => Math.max(0.5, Math.min(2, g / norm)));
  const gmean = (gains[0] + gains[1] + gains[2]) / 3;
  rep.white_balance_gains = gains.map(g => Math.round(g * 1000) / 1000);

  // exposure metering on the proxy
  const P = a._proxy || makeProxy(planes, w, h), pn = P.w * P.h, Yp = new Float32Array(pn);
  for (let i = 0; i < pn; i++) Yp[i] = 0.2126 * s2l(P.planes[0][i]) * gains[0] + 0.7152 * s2l(P.planes[1][i]) * gains[1] + 0.0722 * s2l(P.planes[2][i]) * gains[2];
  let Yc = Array.from(Yp).filter(v => v > 0.002 && v < 0.98); if (Yc.length < 50) Yc = Array.from(Yp);
  Yc.sort((x, y) => x - y);
  const median = Yc.length % 2 ? Yc[Yc.length >> 1] : (Yc[Yc.length / 2 - 1] + Yc[Yc.length / 2]) / 2;
  let lsum = 0; for (const v of Yc) lsum += Math.log(v + 1e-4);
  const key = 0.5 * median + 0.5 * Math.exp(lsum / Yc.length);
  const evScene = Math.log2(lightnessToY(params.exposure_target) / Math.max(key, 1e-4));
  let ev = evScene;
  const skP = a._skin || skinMask(P);
  if (a.skin_L !== null && (a.faces || (a.skin_fraction > 0.015 && a.skin_fraction < 0.45))) {
    let ws = 0, wy = 0; for (let i = 0; i < pn; i++) { const wgt = skP[i] + 1e-6; ws += wgt; wy += wgt * Yp[i]; }
    const evSkin = Math.log2(lightnessToY(params.skin_target) / Math.max(wy / ws, 1e-4));
    const wsk = a.faces ? 0.65 : 0.5; ev = wsk * evSkin + (1 - wsk) * evScene; rep.metering = "skin-weighted";
  } else rep.metering = "scene";
  ev = Math.max(-1.5, Math.min(2.5, ev * 0.85)) + params.exposure_bias;
  const gainEv = Math.pow(2, ev);
  rep.exposure_ev = Math.round(ev * 100) / 100;
  const knee = Math.max(0.5, Math.min(0.97, 0.80 + 0.18 * params.highlights / 100));
  rep.highlight_knee = Math.round(knee * 100) / 100;

  // linear light -> Lab (WB, exposure, hue-preserving highlight shoulder)
  const L = new Float32Array(n), A = new Float32Array(n), Bb = new Float32Array(n), lab = [L, A, Bb];
  for (let i = 0; i < n; i++) {
    const mx = Math.max(R[i], G[i], B[i]), cwt = smoothstep(0.93, 0.995, mx);
    let r = s2l(R[i]) * (gains[0] * (1 - cwt) + cwt * gmean) * gainEv;
    let g = s2l(G[i]) * (gains[1] * (1 - cwt) + cwt * gmean) * gainEv;
    let b = s2l(B[i]) * (gains[2] * (1 - cwt) + cwt * gmean) * gainEv;
    const m = Math.max(r, g, b);
    if (m > knee && m > 1e-6) { const s = shoulder(m, knee) / m; r *= s; g *= s; b *= s; }
    linToLab(clamp01(r), clamp01(g), clamp01(b), lab, i);
    L[i] /= 100;
  }

  let skinFull = null;
  if (a.skin_fraction > 0.005) { skinFull = bilinearResize(skP, P.w, P.h, w, h); for (let i = 0; i < n; i++) skinFull[i] *= params.skin_protect; }

  // denoise: edge-preserving guided filter on lightness + chroma smoothing
  const sigma = a.noise_sigma * (params.denoise / 50);
  rep.noise_sigma = Math.round(a.noise_sigma * 100) / 100;
  if (sigma > 3) {
    const hh = Math.max(2, Math.min(14, sigma * 0.9)), rad = Math.max(2, Math.round(2 * Math.sqrt(Math.max(1, sizeFactor)))), eps = (hh / 255) ** 2 * 1.6;
    const sq = new Float32Array(n); for (let i = 0; i < n; i++) sq[i] = L[i] * L[i];
    const mI = boxBlur(L, w, h, rad), mII = boxBlur(sq, w, h, rad), av = new Float32Array(n), bv = new Float32Array(n);
    for (let i = 0; i < n; i++) { const v = mII[i] - mI[i] * mI[i], aa = v / (v + eps); av[i] = aa; bv[i] = mI[i] - aa * mI[i]; }
    const ma = boxBlur(av, w, h, rad), mb = boxBlur(bv, w, h, rad);
    for (let i = 0; i < n; i++) L[i] = clamp01(ma[i] * L[i] + mb[i]);
    const cs = 1 + Math.min(sigma, 10) * 0.25 * Math.sqrt(Math.max(1, sizeFactor));
    const A2 = gaussBlurLarge(A, w, h, cs), B2 = gaussBlurLarge(Bb, w, h, cs); A.set(A2); Bb.set(B2);
    rep.denoise_strength = Math.round(hh * 10) / 10;
  } else rep.denoise_strength = 0;

  // tone: levels, shadows/blacks/whites, S-curve
  const step = n > 4000000 ? 4 : 1;
  const [lo, , hi] = percentiles(L, [0.3, 50, 99.7], step);
  const sa = params.auto_levels, bp = Math.min(lo, 0.08) * sa, wp = 1 - Math.min(Math.max(0, 1 - hi), 0.12) * sa;
  const doLevels = wp - bp > 0.5;
  rep.levels = [Math.round(bp * 1000) / 1000, Math.round(wp * 1000) / 1000];
  const sh = params.shadows / 100, bl = params.blacks / 100, wh = params.whites / 100;
  for (let i = 0; i < n; i++) {
    let v = L[i]; if (doLevels) v = clamp01((v - bp) / (wp - bp));
    v = v + sh * 0.55 * v * (1 - v) ** 3 * 2.5; v = v + bl * 0.06 * (1 - v) ** 6; v = v + wh * 0.06 * v ** 6;
    L[i] = clamp01(v);
  }
  const [p3, med, p97] = percentiles(L, [3, 50, 97], step);
  const spread = p97 - p3, autoC = spread < 0.55 ? 0.12 : spread < 0.7 ? 0.05 : 0;
  const gma = Math.max(0.5, Math.min(1.8, 1 + params.contrast / 100 * 0.6 + autoC));
  const pivot = Math.max(0.2, Math.min(0.8, med * 0.5 + 0.25));
  for (let i = 0; i < n; i++) {
    const v = L[i];
    L[i] = v < pivot ? pivot * Math.pow(clamp01(v / pivot), gma) : 1 - (1 - pivot) * Math.pow(clamp01((1 - v) / (1 - pivot)), gma);
  }
  rep.contrast_gamma = Math.round(gma * 100) / 100;

  // clarity: large-radius local contrast on a 512px base, midtone weighted, softer on skin
  const cl = params.clarity / 100;
  if (cl > 0.01) {
    const s = 512 / Math.max(w, h), sw = s < 1 ? Math.max(1, Math.round(w * s)) : w, shh = s < 1 ? Math.max(1, Math.round(h * s)) : h;
    const small = s < 1 ? areaResize(L, w, h, sw, shh) : Float32Array.from(L);
    const base = bilinearResize(bigBlur(small, sw, shh, Math.max(sw, shh) / 40), sw, shh, w, h);
    for (let i = 0; i < n; i++) {
      const mid = 4 * L[i] * (1 - L[i]); let amt = cl * 0.9 * mid; if (skinFull) amt *= 1 - 0.6 * skinFull[i];
      L[i] = clamp01(L[i] + amt * (L[i] - base[i]));
    }
  }

  // colour: vibrance, saturation, skin refinement, split toning, fade
  const vib = params.vibrance / 100, satf = 1 + params.saturation / 100, target = 55 * Math.PI / 180, near = 35 * Math.PI / 180;
  const sps = params.split_shadow_sat / 100 * 22, sph = params.split_shadow_hue * Math.PI / 180;
  const shs = params.split_highlight_sat / 100 * 22, shh2 = params.split_highlight_hue * Math.PI / 180;
  const fade = params.fade / 100 * 0.12;
  for (let i = 0; i < n; i++) {
    let a1 = A[i], b1 = Bb[i];
    const C = Math.sqrt(a1 * a1 + b1 * b1);
    let vw = vib * clamp01(1 - C / 60); if (skinFull) vw *= 1 - 0.7 * skinFull[i];
    const f = Math.max(0, Math.min(3, (1 + vw) * satf)); a1 *= f; b1 *= f;
    if (skinFull && params.skin_protect > 0 && skinFull[i] > 0) {
      const hue = Math.atan2(b1, a1), dh = Math.atan2(Math.sin(target - hue), Math.cos(target - hue));
      if (Math.abs(dh) < near) { const rot = dh * skinFull[i] * 0.30, c2 = Math.sqrt(a1 * a1 + b1 * b1); a1 = c2 * Math.cos(hue + rot); b1 = c2 * Math.sin(hue + rot); }
    }
    const l = L[i];
    if (sps > 0) { const ws = (1 - l) * (1 - l); a1 += Math.cos(sph) * sps * ws; b1 += Math.sin(sph) * sps * ws; }
    if (shs > 0) { const wh2 = l * l; a1 += Math.cos(shh2) * shs * wh2; b1 += Math.sin(shh2) * shs * wh2; }
    A[i] = a1; Bb[i] = b1;
    if (fade > 0) L[i] = fade + l * (1 - fade);
  }

  // learned personal look (photographer's own style), before sharpening
  if (params.style_profile) applyStyle(L, A, Bb, n, params.style_profile, params.style_strength ?? 1, skinFull);

  // edge-aware sharpening on lightness
  const shp = params.sharpen / 100;
  if (shp > 0.01) {
    const rad = 0.8 * Math.max(1, Math.max(w, h) / 3000), blur = gaussBlur(L, w, h, rad), detail = new Float32Array(n);
    for (let i = 0; i < n; i++) detail[i] = L[i] - blur[i];
    const dg = gaussBlur(detail, w, h, 1.0), nf = 0.004 + a.noise_sigma / 255 * 1.5;
    for (let i = 0; i < n; i++) {
      let amt = shp * 1.3 * smoothstep(nf, nf * 4, Math.abs(dg[i]) * 3); if (skinFull) amt *= 1 - 0.6 * skinFull[i];
      L[i] = clamp01(L[i] + amt * detail[i]);
    }
  }

  // Lab -> sRGB 8-bit
  const out = [new Float32Array(n), new Float32Array(n), new Float32Array(n)];
  for (let i = 0; i < n; i++) {
    const [r, g, b] = labToLin(L[i] * 100, A[i], Bb[i]);
    out[0][i] = l2s(clamp01(r)); out[1][i] = l2s(clamp01(g)); out[2][i] = l2s(clamp01(b));
  }
  rep.faces = a.faces; rep.skin_detected = !!skinFull;
  return { planes: out, report: rep };
}
function gaussBlurLarge(src, w, h, sigma) { return sigma <= 3 ? gaussBlur(src, w, h, sigma) : bigBlur(src, w, h, sigma); }

const API = { BASE, PRESETS, ADJUSTABLE, buildParams, analyze, process, learnStyle, learnOne, combineStyle, labStats, assess, dhash, hamming, groupDuplicates, makeProxy };
if (typeof module !== "undefined" && module.exports) module.exports = API; else root.APSEngine = API;
})(typeof self !== "undefined" ? self : this);
