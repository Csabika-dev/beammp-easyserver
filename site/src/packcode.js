// Makes an EasyServer mod pack code ("ES1-...") in the browser, with no libraries.
// The dashboard reads it in post_modpack_code: "ES1-" + base64url (no "=") of
// zlib(JSON {"v":1,"ids":[...]}). zlib here means RFC 1950 (2-byte header, deflate data,
// Adler-32), which is what CompressionStream("deflate") writes. ("deflate-raw" would be wrong.)
// Browsers without CompressionStream get the same format with uncompressed (stored) blocks.

export const MAX_IDS = 60;

// ids: whole numbers 0 < id < 10 000 000, no repeats, at most 60. The caller decides the order
// (the website sorts them). Anything else is refused, so a bad code is never made.
export function checkIds(ids) {
  if (!Array.isArray(ids) || ids.length === 0) throw new RangeError("Pick at least one mod.");
  if (ids.length > MAX_IDS) throw new RangeError("At most " + MAX_IDS + " mods fit in one code.");
  const seen = new Set();
  for (const x of ids) {
    if (!Number.isInteger(x) || x <= 0 || x >= 1e7) throw new RangeError("Not a BeamNG repository id: " + x);
    if (seen.has(x)) throw new RangeError("The same mod is in the list twice: " + x);
    seen.add(x);
  }
  return ids;
}

const json = ids => new TextEncoder().encode(JSON.stringify({ v: 1, ids }));

function adler32(data) {
  let a = 1, b = 0;
  for (let i = 0; i < data.length; i++) { a = (a + data[i]) % 65521; b = (b + a) % 65521; }
  return ((b << 16) | a) >>> 0;
}

// zlib with stored (uncompressed) deflate blocks: header 78 01, blocks of at most 65535 bytes,
// then the Adler-32 of the data, big-endian.
export function zlibStored(data) {
  const out = [0x78, 0x01];
  let pos = 0;
  do {
    const len = Math.min(65535, data.length - pos), last = pos + len >= data.length;
    out.push(last ? 1 : 0, len & 255, len >> 8, ~len & 255, (~len >> 8) & 255);
    for (let i = 0; i < len; i++) out.push(data[pos + i]);
    pos += len;
  } while (pos < data.length);
  const s = adler32(data);
  out.push(s >>> 24, (s >>> 16) & 255, (s >>> 8) & 255, s & 255);
  return Uint8Array.from(out);
}

async function viaStream(data) {
  const stream = new Blob([data]).stream().pipeThrough(new CompressionStream("deflate"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

export function base64url(bytes) {
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// The code for these ids. { stored: true } always uses the stored writer (tests, old browsers).
export async function packCode(ids, { stored = false } = {}) {
  const data = json(checkIds(ids));
  let z = null;
  if (!stored && "CompressionStream" in globalThis) {
    try { z = await viaStream(data); } catch { z = null; }   // a browser that has it but refuses: stored
  }
  return "ES1-" + base64url(z || zlibStored(data));
}
