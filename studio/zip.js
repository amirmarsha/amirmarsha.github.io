/* Minimal ZIP writer (stored, no recompression - photos are already compressed).
 * Builds the archive as a Blob from existing Blobs, so nothing large is copied in memory.
 * UTF-8 (Hebrew) file names. Parts are kept under ~1.8GB so every OS can open them. */
(function (root) {
"use strict";
const CRC_TABLE = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
function crc32(bytes) { let c = 0xffffffff; for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; }

function dosTime(d) {
  return { time: (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1),
           date: ((d.getFullYear() - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate() };
}
/** entries: [{name, blob, crc, size}] -> Blob */
function build(entries) {
  const enc = new TextEncoder(), parts = [], central = [], now = dosTime(new Date());
  let offset = 0;
  for (const e of entries) {
    const name = enc.encode(e.name), h = new DataView(new ArrayBuffer(30));
    h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(6, 0x0800, true); h.setUint16(8, 0, true);
    h.setUint16(10, now.time, true); h.setUint16(12, now.date, true); h.setUint32(14, e.crc, true);
    h.setUint32(18, e.size, true); h.setUint32(22, e.size, true); h.setUint16(26, name.length, true); h.setUint16(28, 0, true);
    parts.push(h.buffer, name, e.blob);
    const c = new DataView(new ArrayBuffer(46));
    c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(8, 0x0800, true);
    c.setUint16(10, 0, true); c.setUint16(12, now.time, true); c.setUint16(14, now.date, true); c.setUint32(16, e.crc, true);
    c.setUint32(20, e.size, true); c.setUint32(24, e.size, true); c.setUint16(28, name.length, true);
    c.setUint32(42, offset, true);
    central.push(c.buffer, name);
    offset += 30 + name.length + e.size;
  }
  const cdSize = central.reduce((s, x) => s + (x.byteLength ?? x.length), 0), end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, entries.length, true); end.setUint16(10, entries.length, true);
  end.setUint32(12, cdSize, true); end.setUint32(16, offset, true);
  return new Blob([...parts, ...central, end.buffer], { type: "application/zip" });
}
/** Split into parts below `limit` bytes. */
function buildParts(entries, limit = 1.8e9) {
  const groups = [[]]; let size = 0;
  for (const e of entries) {
    if (size + e.size > limit && groups[groups.length - 1].length) { groups.push([]); size = 0; }
    groups[groups.length - 1].push(e); size += e.size + 100;
  }
  return groups.map(build);
}
const API = { crc32, build, buildParts };
if (typeof module !== "undefined" && module.exports) module.exports = API; else root.APSZip = API;
})(typeof self !== "undefined" ? self : this);
