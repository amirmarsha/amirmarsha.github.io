/* Baseline JPEG encoder with 4:4:4 (no chroma subsampling) - same delivery quality as the
 * server engine (quality 95, full colour resolution). Browsers' built-in encoder subsamples
 * colour, so we encode ourselves. Also copies the camera's EXIF (orientation reset to 1).
 * Based on the public-domain JPEG algorithm (IJG tables, AAN float DCT).
 */
(function (root) {
"use strict";
const ZIGZAG = [0,1,5,6,14,15,27,28,2,4,7,13,16,26,29,42,3,8,12,17,25,30,41,43,9,11,18,24,31,40,44,53,10,19,23,32,39,45,52,54,20,22,33,38,46,51,55,60,21,34,37,47,50,56,59,61,35,36,48,49,57,58,62,63];
const YQT = [16,11,10,16,24,40,51,61,12,12,14,19,26,58,60,55,14,13,16,24,40,57,69,56,14,17,22,29,51,87,80,62,18,22,37,56,68,109,103,77,24,35,55,64,81,104,113,92,49,64,78,87,103,121,120,101,72,92,95,98,112,100,103,99];
const UVQT = [17,18,24,47,99,99,99,99,18,21,26,66,99,99,99,99,24,26,56,99,99,99,99,99,47,66,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99,99];
const STD_DC_L_NRCODES = [0,0,1,5,1,1,1,1,1,1,0,0,0,0,0,0,0], STD_DC_L_VALUES = [0,1,2,3,4,5,6,7,8,9,10,11];
const STD_AC_L_NRCODES = [0,0,2,1,3,3,2,4,3,5,5,4,4,0,0,1,0x7d];
const STD_AC_L_VALUES = [0x01,0x02,0x03,0x00,0x04,0x11,0x05,0x12,0x21,0x31,0x41,0x06,0x13,0x51,0x61,0x07,0x22,0x71,0x14,0x32,0x81,0x91,0xa1,0x08,0x23,0x42,0xb1,0xc1,0x15,0x52,0xd1,0xf0,0x24,0x33,0x62,0x72,0x82,0x09,0x0a,0x16,0x17,0x18,0x19,0x1a,0x25,0x26,0x27,0x28,0x29,0x2a,0x34,0x35,0x36,0x37,0x38,0x39,0x3a,0x43,0x44,0x45,0x46,0x47,0x48,0x49,0x4a,0x53,0x54,0x55,0x56,0x57,0x58,0x59,0x5a,0x63,0x64,0x65,0x66,0x67,0x68,0x69,0x6a,0x73,0x74,0x75,0x76,0x77,0x78,0x79,0x7a,0x83,0x84,0x85,0x86,0x87,0x88,0x89,0x8a,0x92,0x93,0x94,0x95,0x96,0x97,0x98,0x99,0x9a,0xa2,0xa3,0xa4,0xa5,0xa6,0xa7,0xa8,0xa9,0xaa,0xb2,0xb3,0xb4,0xb5,0xb6,0xb7,0xb8,0xb9,0xba,0xc2,0xc3,0xc4,0xc5,0xc6,0xc7,0xc8,0xc9,0xca,0xd2,0xd3,0xd4,0xd5,0xd6,0xd7,0xd8,0xd9,0xda,0xe1,0xe2,0xe3,0xe4,0xe5,0xe6,0xe7,0xe8,0xe9,0xea,0xf1,0xf2,0xf3,0xf4,0xf5,0xf6,0xf7,0xf8,0xf9,0xfa];
const STD_DC_C_NRCODES = [0,0,3,1,1,1,1,1,1,1,1,1,0,0,0,0,0], STD_DC_C_VALUES = [0,1,2,3,4,5,6,7,8,9,10,11];
const STD_AC_C_NRCODES = [0,0,2,1,2,4,4,3,4,7,5,4,4,0,1,2,0x77];
const STD_AC_C_VALUES = [0x00,0x01,0x02,0x03,0x11,0x04,0x05,0x21,0x31,0x06,0x12,0x41,0x51,0x07,0x61,0x71,0x13,0x22,0x32,0x81,0x08,0x14,0x42,0x91,0xa1,0xb1,0xc1,0x09,0x23,0x33,0x52,0xf0,0x15,0x62,0x72,0xd1,0x0a,0x16,0x24,0x34,0xe1,0x25,0xf1,0x17,0x18,0x19,0x1a,0x26,0x27,0x28,0x29,0x2a,0x35,0x36,0x37,0x38,0x39,0x3a,0x43,0x44,0x45,0x46,0x47,0x48,0x49,0x4a,0x53,0x54,0x55,0x56,0x57,0x58,0x59,0x5a,0x63,0x64,0x65,0x66,0x67,0x68,0x69,0x6a,0x73,0x74,0x75,0x76,0x77,0x78,0x79,0x7a,0x82,0x83,0x84,0x85,0x86,0x87,0x88,0x89,0x8a,0x92,0x93,0x94,0x95,0x96,0x97,0x98,0x99,0x9a,0xa2,0xa3,0xa4,0xa5,0xa6,0xa7,0xa8,0xa9,0xaa,0xb2,0xb3,0xb4,0xb5,0xb6,0xb7,0xb8,0xb9,0xba,0xc2,0xc3,0xc4,0xc5,0xc6,0xc7,0xc8,0xc9,0xca,0xd2,0xd3,0xd4,0xd5,0xd6,0xd7,0xd8,0xd9,0xda,0xe2,0xe3,0xe4,0xe5,0xe6,0xe7,0xe8,0xe9,0xea,0xf2,0xf3,0xf4,0xf5,0xf6,0xf7,0xf8,0xf9,0xfa];

function computeHuffman(nrcodes, values) {
  const table = []; let code = 0, pos = 0;
  for (let k = 1; k <= 16; k++) { for (let j = 1; j <= nrcodes[k]; j++) { table[values[pos]] = [code, k]; pos++; code++; } code *= 2; }
  return table;
}
const YDC = computeHuffman(STD_DC_L_NRCODES, STD_DC_L_VALUES), UVDC = computeHuffman(STD_DC_C_NRCODES, STD_DC_C_VALUES);
const YAC = computeHuffman(STD_AC_L_NRCODES, STD_AC_L_VALUES), UVAC = computeHuffman(STD_AC_C_NRCODES, STD_AC_C_VALUES);
const CAT = new Int32Array(65535), BITCODE = new Array(65535);
(function () {
  let nrlower = 1, nrupper = 2;
  for (let cat = 1; cat <= 15; cat++) {
    for (let nr = nrlower; nr < nrupper; nr++) { CAT[32767 + nr] = cat; BITCODE[32767 + nr] = [nr, cat]; }
    for (let nrneg = -(nrupper - 1); nrneg <= -nrlower; nrneg++) { CAT[32767 + nrneg] = cat; BITCODE[32767 + nrneg] = [nrupper - 1 + nrneg, cat]; }
    nrlower <<= 1; nrupper <<= 1;
  }
})();
const AAN = [1.0, 1.387039845, 1.306562965, 1.175875602, 1.0, 0.785694958, 0.541196100, 0.275899379];

function tables(quality) {
  const sf = quality < 50 ? Math.floor(5000 / quality) : Math.floor(200 - quality * 2);
  const YT = new Array(64), UVT = new Array(64), fY = new Float32Array(64), fUV = new Float32Array(64);
  for (let i = 0; i < 64; i++) {
    YT[ZIGZAG[i]] = Math.min(255, Math.max(1, Math.floor((YQT[i] * sf + 50) / 100)));
    UVT[ZIGZAG[i]] = Math.min(255, Math.max(1, Math.floor((UVQT[i] * sf + 50) / 100)));
  }
  let k = 0;
  for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
    fY[k] = 1 / (YT[ZIGZAG[k]] * AAN[r] * AAN[c] * 8); fUV[k] = 1 / (UVT[ZIGZAG[k]] * AAN[r] * AAN[c] * 8); k++;
  }
  return { YT, UVT, fY, fUV };
}

function fDCT(d, fdtbl, out) {
  for (let o = 0; o < 64; o += 8) {
    const t0 = d[o] + d[o + 7], t7 = d[o] - d[o + 7], t1 = d[o + 1] + d[o + 6], t6 = d[o + 1] - d[o + 6];
    const t2 = d[o + 2] + d[o + 5], t5 = d[o + 2] - d[o + 5], t3 = d[o + 3] + d[o + 4], t4 = d[o + 3] - d[o + 4];
    let t10 = t0 + t3; const t13 = t0 - t3; let t11 = t1 + t2; let t12 = t1 - t2;
    d[o] = t10 + t11; d[o + 4] = t10 - t11;
    const z1 = (t12 + t13) * 0.707106781; d[o + 2] = t13 + z1; d[o + 6] = t13 - z1;
    t10 = t4 + t5; t11 = t5 + t6; t12 = t6 + t7;
    const z5 = (t10 - t12) * 0.382683433, z2 = 0.541196100 * t10 + z5, z4 = 1.306562965 * t12 + z5, z3 = t11 * 0.707106781;
    const z11 = t7 + z3, z13 = t7 - z3;
    d[o + 5] = z13 + z2; d[o + 3] = z13 - z2; d[o + 1] = z11 + z4; d[o + 7] = z11 - z4;
  }
  for (let o = 0; o < 8; o++) {
    const t0 = d[o] + d[o + 56], t7 = d[o] - d[o + 56], t1 = d[o + 8] + d[o + 48], t6 = d[o + 8] - d[o + 48];
    const t2 = d[o + 16] + d[o + 40], t5 = d[o + 16] - d[o + 40], t3 = d[o + 24] + d[o + 32], t4 = d[o + 24] - d[o + 32];
    let t10 = t0 + t3; const t13 = t0 - t3; let t11 = t1 + t2; let t12 = t1 - t2;
    d[o] = t10 + t11; d[o + 32] = t10 - t11;
    const z1 = (t12 + t13) * 0.707106781; d[o + 16] = t13 + z1; d[o + 48] = t13 - z1;
    t10 = t4 + t5; t11 = t5 + t6; t12 = t6 + t7;
    const z5 = (t10 - t12) * 0.382683433, z2 = 0.541196100 * t10 + z5, z4 = 1.306562965 * t12 + z5, z3 = t11 * 0.707106781;
    const z11 = t7 + z3, z13 = t7 - z3;
    d[o + 40] = z13 + z2; d[o + 24] = z13 - z2; d[o + 8] = z11 + z4; d[o + 56] = z11 - z4;
  }
  for (let i = 0; i < 64; i++) { const v = d[i] * fdtbl[i]; out[i] = v > 0 ? (v + 0.5) | 0 : (v - 0.5) | 0; }
}

class Writer {
  constructor(size) { this.buf = new Uint8Array(size); this.pos = 0; this.bytenew = 0; this.bytepos = 7; }
  grow(n) { if (this.pos + n > this.buf.length) { const b = new Uint8Array(Math.max(this.buf.length * 2, this.pos + n)); b.set(this.buf); this.buf = b; } }
  byte(v) { this.grow(1); this.buf[this.pos++] = v; }
  word(v) { this.byte((v >> 8) & 0xff); this.byte(v & 0xff); }
  bytes(arr) { this.grow(arr.length); this.buf.set(arr, this.pos); this.pos += arr.length; }
  bits(bs) {
    const value = bs[0]; let posval = bs[1] - 1;
    while (posval >= 0) {
      if (value & (1 << posval)) this.bytenew |= (1 << this.bytepos);
      posval--; this.bytepos--;
      if (this.bytepos < 0) { if (this.bytenew === 0xff) { this.byte(0xff); this.byte(0); } else this.byte(this.bytenew); this.bytepos = 7; this.bytenew = 0; }
    }
  }
}

function processDU(w, CDU, fdtbl, DC, HTDC, HTAC, DU, DU_DCT) {
  fDCT(CDU, fdtbl, DU_DCT);
  for (let j = 0; j < 64; j++) DU[ZIGZAG[j]] = DU_DCT[j];
  const diff = DU[0] - DC; DC = DU[0];
  if (diff === 0) w.bits(HTDC[0]); else { const p = 32767 + diff; w.bits(HTDC[CAT[p]]); w.bits(BITCODE[p]); }
  let end0 = 63; while (end0 > 0 && DU[end0] === 0) end0--;
  if (end0 === 0) { w.bits(HTAC[0x00]); return DC; }
  let i = 1;
  while (i <= end0) {
    const start = i; while (DU[i] === 0 && i <= end0) i++;
    let nrzeroes = i - start;
    if (nrzeroes >= 16) { const lng = nrzeroes >> 4; for (let k = 1; k <= lng; k++) w.bits(HTAC[0xf0]); nrzeroes &= 15; }
    const p = 32767 + DU[i]; w.bits(HTAC[(nrzeroes << 4) + CAT[p]]); w.bits(BITCODE[p]); i++;
  }
  if (end0 !== 63) w.bits(HTAC[0x00]);
  return DC;
}

function writeHuffman(w) {
  w.word(0xffc4); w.word(0x01a2);
  const put = (cls, nr, vals) => { w.byte(cls); for (let i = 1; i <= 16; i++) w.byte(nr[i]); for (const v of vals) w.byte(v); };
  put(0, STD_DC_L_NRCODES, STD_DC_L_VALUES); put(0x10, STD_AC_L_NRCODES, STD_AC_L_VALUES);
  put(1, STD_DC_C_NRCODES, STD_DC_C_VALUES); put(0x11, STD_AC_C_NRCODES, STD_AC_C_VALUES);
}

/** rgba: Uint8ClampedArray (w*h*4). exif: Uint8Array APP1 payload (starting with "Exif\0\0") or null. */
function encode(rgba, width, height, quality = 95, exif = null, dpi = null) {
  const { YT, UVT, fY, fUV } = tables(quality);
  const w = new Writer(Math.max(1 << 16, width * height));
  w.word(0xffd8);
  w.word(0xffe0); w.word(16); w.bytes([0x4a, 0x46, 0x49, 0x46, 0]); w.byte(1); w.byte(1);
  if (dpi) { w.byte(1); w.word(dpi[0]); w.word(dpi[1]); } else { w.byte(0); w.word(1); w.word(1); }
  w.byte(0); w.byte(0);
  if (exif && exif.length + 2 < 65536) { w.word(0xffe1); w.word(exif.length + 2); w.bytes(exif); }
  w.word(0xffdb); w.word(132); w.byte(0); for (let i = 0; i < 64; i++) w.byte(YT[i]); w.byte(1); for (let i = 0; i < 64; i++) w.byte(UVT[i]);
  w.word(0xffc0); w.word(17); w.byte(8); w.word(height); w.word(width); w.byte(3);
  w.byte(1); w.byte(0x11); w.byte(0); w.byte(2); w.byte(0x11); w.byte(1); w.byte(3); w.byte(0x11); w.byte(1);   // 4:4:4
  writeHuffman(w);
  w.word(0xffda); w.word(12); w.byte(3); w.byte(1); w.byte(0); w.byte(2); w.byte(0x11); w.byte(3); w.byte(0x11); w.byte(0); w.byte(0x3f); w.byte(0);
  let DCY = 0, DCU = 0, DCV = 0;
  const YDU = new Float32Array(64), UDU = new Float32Array(64), VDU = new Float32Array(64), DU = new Int32Array(64), DU_DCT = new Int32Array(64);
  for (let y = 0; y < height; y += 8) {
    for (let x = 0; x < width; x += 8) {
      for (let pos = 0; pos < 64; pos++) {
        const row = Math.min(height - 1, y + (pos >> 3)), col = Math.min(width - 1, x + (pos & 7)), p = (row * width + col) * 4;
        const R = rgba[p], G = rgba[p + 1], B = rgba[p + 2];
        YDU[pos] = 0.299 * R + 0.587 * G + 0.114 * B - 128;
        UDU[pos] = -0.16874 * R - 0.33126 * G + 0.5 * B;
        VDU[pos] = 0.5 * R - 0.41869 * G - 0.08131 * B;
      }
      DCY = processDU(w, YDU, fY, DCY, YDC, YAC, DU, DU_DCT);
      DCU = processDU(w, UDU, fUV, DCU, UVDC, UVAC, DU, DU_DCT);
      DCV = processDU(w, VDU, fUV, DCV, UVDC, UVAC, DU, DU_DCT);
    }
  }
  if (w.bytepos >= 0) { const fill = [(1 << (w.bytepos + 1)) - 1, w.bytepos + 1]; w.bits(fill); }
  w.word(0xffd9);
  return w.buf.subarray(0, w.pos);
}

/** Extract the EXIF APP1 payload from an original JPEG, with the orientation tag reset to 1
 *  (the pixels are already rotated by the decoder). Returns null when absent. */
function extractExif(bytes) {
  if (!(bytes[0] === 0xff && bytes[1] === 0xd8)) return null;
  let p = 2;
  while (p + 4 < bytes.length && bytes[p] === 0xff) {
    const marker = bytes[p + 1], len = (bytes[p + 2] << 8) | bytes[p + 3];
    if (marker === 0xda || marker === 0xd9) break;
    if (marker === 0xe1 && bytes[p + 4] === 0x45 && bytes[p + 5] === 0x78 && bytes[p + 6] === 0x69 && bytes[p + 7] === 0x66) {
      const exif = bytes.slice(p + 4, p + 2 + len);
      try { resetOrientation(exif); } catch (e) { /* keep as is */ }
      return exif;
    }
    p += 2 + len;
  }
  return null;
}
function resetOrientation(exif) {
  const t = 6, le = exif[t] === 0x49;
  const u16 = o => le ? exif[o] | (exif[o + 1] << 8) : (exif[o] << 8) | exif[o + 1];
  const u32 = o => le ? (exif[o] | (exif[o + 1] << 8) | (exif[o + 2] << 16) | (exif[o + 3] << 24)) >>> 0 : ((exif[o] << 24) | (exif[o + 1] << 16) | (exif[o + 2] << 8) | exif[o + 3]) >>> 0;
  const ifd = t + u32(t + 4), count = u16(ifd);
  for (let i = 0; i < count; i++) {
    const e = ifd + 2 + i * 12;
    if (u16(e) === 0x0112) { if (le) { exif[e + 8] = 1; exif[e + 9] = 0; } else { exif[e + 8] = 0; exif[e + 9] = 1; } }
  }
}

const API = { encode, extractExif };
if (typeof module !== "undefined" && module.exports) module.exports = API; else root.APSJpeg = API;
})(typeof self !== "undefined" ? self : this);
