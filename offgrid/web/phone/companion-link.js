/* OffGrid Companion encrypted link: X25519, ChaCha20, SHA-256/HMAC/HKDF.
 * Pure JS so it also works on a plain LAN HTTP page without WebCrypto.
 * Wire format matches offgrid/companion_link.py exactly. */
(function (root) {
  "use strict";

  const P = (1n << 255n) - 19n;
  const A24 = 121665n;
  const MASK_255 = (1n << 255n) - 1n;
  const MAGIC = "OGL1";
  const K256 = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
  ];

  function utf8(text) {
    return new TextEncoder().encode(String(text));
  }

  function utf8Decode(bytes) {
    return new TextDecoder().decode(bytes);
  }

  function b64encode(bytes) {
    const view = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    let binary = "";
    for (let i = 0; i < view.length; i += 1) binary += String.fromCharCode(view[i]);
    return btoa(binary);
  }

  function b64decode(text) {
    const raw = atob(String(text || "").trim());
    const out = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
    return out;
  }

  function concat() {
    let total = 0;
    for (let i = 0; i < arguments.length; i += 1) total += arguments[i].length;
    const out = new Uint8Array(total);
    let offset = 0;
    for (let i = 0; i < arguments.length; i += 1) {
      out.set(arguments[i], offset);
      offset += arguments[i].length;
    }
    return out;
  }

  function equalBytes(a, b) {
    if (a.length !== b.length) return false;
    let diff = 0;
    for (let i = 0; i < a.length; i += 1) diff |= a[i] ^ b[i];
    return diff === 0;
  }

  function randomBytes(length) {
    const out = new Uint8Array(length);
    root.crypto.getRandomValues(out);
    return out;
  }

  // -- X25519 (RFC 7748) ------------------------------------------------
  function leToBig(bytes) {
    let value = 0n;
    for (let i = bytes.length - 1; i >= 0; i -= 1) value = (value << 8n) | BigInt(bytes[i]);
    return value;
  }

  function bigToLe(value, length) {
    const out = new Uint8Array(length);
    let rest = value;
    for (let i = 0; i < length; i += 1) {
      out[i] = Number(rest & 255n);
      rest >>= 8n;
    }
    return out;
  }

  function modPow(base, exponent) {
    let result = 1n;
    let b = base % P;
    let e = exponent;
    while (e > 0n) {
      if ((e & 1n) === 1n) result = (result * b) % P;
      b = (b * b) % P;
      e >>= 1n;
    }
    return result;
  }

  function x25519(scalar, coordinate) {
    const k = new Uint8Array(scalar);
    k[0] &= 248;
    k[31] &= 127;
    k[31] |= 64;
    const kInt = leToBig(k);
    const x1 = leToBig(coordinate) & MASK_255;
    let x2 = 1n;
    let z2 = 0n;
    let x3 = x1;
    let z3 = 1n;
    let swap = 0;
    for (let t = 254; t >= 0; t -= 1) {
      const kt = Number((kInt >> BigInt(t)) & 1n);
      swap ^= kt;
      if (swap) {
        let tmp = x2;
        x2 = x3;
        x3 = tmp;
        tmp = z2;
        z2 = z3;
        z3 = tmp;
      }
      swap = kt;
      const a = (x2 + z2) % P;
      const aa = (a * a) % P;
      const b = (x2 - z2 + P) % P;
      const bb = (b * b) % P;
      const e = (aa - bb + P) % P;
      const c = (x3 + z3) % P;
      const d = (x3 - z3 + P) % P;
      const da = (d * a) % P;
      const cb = (c * b) % P;
      const plus = (da + cb) % P;
      const minus = (da - cb + P) % P;
      x3 = (plus * plus) % P;
      z3 = (x1 * ((minus * minus) % P)) % P;
      x2 = (aa * bb) % P;
      z2 = (e * ((aa + A24 * e) % P)) % P;
    }
    if (swap) {
      let tmp = x2;
      x2 = x3;
      x3 = tmp;
      tmp = z2;
      z2 = z3;
      z3 = tmp;
    }
    const result = (x2 * modPow(z2, P - 2n)) % P;
    return bigToLe(result, 32);
  }

  function publicKey(privateKey) {
    const base = new Uint8Array(32);
    base[0] = 9;
    return x25519(privateKey, base);
  }

  function generateKeypair() {
    const privateKey = randomBytes(32);
    return { privateKey: privateKey, publicKey: publicKey(privateKey) };
  }

  // -- SHA-256, HMAC-SHA256, HKDF-SHA256 --------------------------------
  function rotr(value, bits) {
    return ((value >>> bits) | (value << (32 - bits))) >>> 0;
  }

  function sha256(input) {
    const data = input instanceof Uint8Array ? input : new Uint8Array(input);
    const bitLen = data.length * 8;
    const paddedLen = Math.ceil((data.length + 9) / 64) * 64;
    const msg = new Uint8Array(paddedLen);
    msg.set(data);
    msg[data.length] = 0x80;
    const hi = Math.floor(bitLen / 0x100000000);
    const lo = bitLen >>> 0;
    msg[paddedLen - 8] = (hi >>> 24) & 255;
    msg[paddedLen - 7] = (hi >>> 16) & 255;
    msg[paddedLen - 6] = (hi >>> 8) & 255;
    msg[paddedLen - 5] = hi & 255;
    msg[paddedLen - 4] = (lo >>> 24) & 255;
    msg[paddedLen - 3] = (lo >>> 16) & 255;
    msg[paddedLen - 2] = (lo >>> 8) & 255;
    msg[paddedLen - 1] = lo & 255;
    let h0 = 0x6a09e667;
    let h1 = 0xbb67ae85;
    let h2 = 0x3c6ef372;
    let h3 = 0xa54ff53a;
    let h4 = 0x510e527f;
    let h5 = 0x9b05688c;
    let h6 = 0x1f83d9ab;
    let h7 = 0x5be0cd19;
    const w = new Uint32Array(64);
    for (let offset = 0; offset < paddedLen; offset += 64) {
      for (let i = 0; i < 16; i += 1) {
        const j = offset + i * 4;
        w[i] = (((msg[j] << 24) | (msg[j + 1] << 16) | (msg[j + 2] << 8) | msg[j + 3]) >>> 0);
      }
      for (let i = 16; i < 64; i += 1) {
        const s0 = (rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3)) >>> 0;
        const s1 = (rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10)) >>> 0;
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let a = h0;
      let b = h1;
      let c = h2;
      let d = h3;
      let e = h4;
      let f = h5;
      let g = h6;
      let h = h7;
      for (let i = 0; i < 64; i += 1) {
        const s1 = (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) >>> 0;
        const ch = ((e & f) ^ (~e & g)) >>> 0;
        const temp1 = (h + s1 + ch + K256[i] + w[i]) >>> 0;
        const s0 = (rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) >>> 0;
        const maj = ((a & b) ^ (a & c) ^ (b & c)) >>> 0;
        const temp2 = (s0 + maj) >>> 0;
        h = g;
        g = f;
        f = e;
        e = (d + temp1) >>> 0;
        d = c;
        c = b;
        b = a;
        a = (temp1 + temp2) >>> 0;
      }
      h0 = (h0 + a) >>> 0;
      h1 = (h1 + b) >>> 0;
      h2 = (h2 + c) >>> 0;
      h3 = (h3 + d) >>> 0;
      h4 = (h4 + e) >>> 0;
      h5 = (h5 + f) >>> 0;
      h6 = (h6 + g) >>> 0;
      h7 = (h7 + h) >>> 0;
    }
    const out = new Uint8Array(32);
    const words = [h0, h1, h2, h3, h4, h5, h6, h7];
    for (let i = 0; i < 8; i += 1) {
      out[i * 4] = (words[i] >>> 24) & 255;
      out[i * 4 + 1] = (words[i] >>> 16) & 255;
      out[i * 4 + 2] = (words[i] >>> 8) & 255;
      out[i * 4 + 3] = words[i] & 255;
    }
    return out;
  }

  function hmacSha256(key, data) {
    const rawKey = key instanceof Uint8Array ? key : new Uint8Array(key);
    const blockKey = new Uint8Array(64);
    blockKey.set(rawKey.length > 64 ? sha256(rawKey) : rawKey);
    const inner = new Uint8Array(64 + data.length);
    const outer = new Uint8Array(64 + 32);
    for (let i = 0; i < 64; i += 1) {
      inner[i] = blockKey[i] ^ 0x36;
      outer[i] = blockKey[i] ^ 0x5c;
    }
    inner.set(data, 64);
    outer.set(sha256(inner), 64);
    return sha256(outer);
  }

  function hkdfSha256(ikm, salt, info, length) {
    const saltBytes = salt && salt.length ? salt : new Uint8Array(32);
    const prk = hmacSha256(saltBytes, ikm);
    let output = new Uint8Array(0);
    let block = new Uint8Array(0);
    let counter = 1;
    while (output.length < length) {
      const input = new Uint8Array(block.length + info.length + 1);
      input.set(block);
      input.set(info, block.length);
      input[input.length - 1] = counter;
      block = hmacSha256(prk, input);
      output = concat(output, block);
      counter += 1;
    }
    return output.slice(0, length);
  }

  function deriveSharedKey(ecdhSecret, pairId) {
    if (!ecdhSecret || ecdhSecret.length !== 32) throw new Error("the shared secret must be 32 bytes");
    if (!pairId) throw new Error("the pair id is required");
    return hkdfSha256(ecdhSecret, utf8(String(pairId)), utf8("offgrid-companion-link/v1"), 32);
  }

  // -- ChaCha20 (RFC 8439) ----------------------------------------------
  function rotl32(value, bits) {
    return ((value << bits) | (value >>> (32 - bits))) >>> 0;
  }

  function wordsLE(bytes) {
    const words = new Uint32Array(bytes.length / 4);
    for (let i = 0; i < words.length; i += 1) {
      words[i] = (bytes[i * 4] | (bytes[i * 4 + 1] << 8) | (bytes[i * 4 + 2] << 16) | (bytes[i * 4 + 3] << 24)) >>> 0;
    }
    return words;
  }

  function chachaBlock(keyWords, counter, nonceWords) {
    const state = new Uint32Array(16);
    state[0] = 0x61707865;
    state[1] = 0x3320646e;
    state[2] = 0x79622d32;
    state[3] = 0x6b206574;
    state.set(keyWords, 4);
    state[12] = counter >>> 0;
    state.set(nonceWords, 13);
    const working = new Uint32Array(state);
    function quarter(a, b, c, d) {
      working[a] = (working[a] + working[b]) >>> 0;
      working[d] = rotl32(working[d] ^ working[a], 16);
      working[c] = (working[c] + working[d]) >>> 0;
      working[b] = rotl32(working[b] ^ working[c], 12);
      working[a] = (working[a] + working[b]) >>> 0;
      working[d] = rotl32(working[d] ^ working[a], 8);
      working[c] = (working[c] + working[d]) >>> 0;
      working[b] = rotl32(working[b] ^ working[c], 7);
    }
    for (let round = 0; round < 10; round += 1) {
      quarter(0, 4, 8, 12);
      quarter(1, 5, 9, 13);
      quarter(2, 6, 10, 14);
      quarter(3, 7, 11, 15);
      quarter(0, 5, 10, 15);
      quarter(1, 6, 11, 12);
      quarter(2, 7, 8, 13);
      quarter(3, 4, 9, 14);
    }
    const out = new Uint8Array(64);
    for (let i = 0; i < 16; i += 1) {
      const value = (working[i] + state[i]) >>> 0;
      out[i * 4] = value & 255;
      out[i * 4 + 1] = (value >>> 8) & 255;
      out[i * 4 + 2] = (value >>> 16) & 255;
      out[i * 4 + 3] = (value >>> 24) & 255;
    }
    return out;
  }

  function chacha20Xor(key, nonce, data, counter) {
    if (key.length !== 32 || nonce.length !== 12) throw new Error("invalid ChaCha20 key or nonce length");
    const keyWords = wordsLE(key);
    const nonceWords = wordsLE(nonce);
    let blockCounter = (counter === undefined ? 1 : counter) >>> 0;
    const out = new Uint8Array(data.length);
    for (let offset = 0; offset < data.length; offset += 64) {
      const block = chachaBlock(keyWords, blockCounter, nonceWords);
      blockCounter = (blockCounter + 1) >>> 0;
      const limit = Math.min(64, data.length - offset);
      for (let i = 0; i < limit; i += 1) out[offset + i] = data[offset + i] ^ block[i];
    }
    return out;
  }

  function openSealed(sharedKey, token, aad) {
    const raw = token instanceof Uint8Array ? token : new Uint8Array(token);
    const magic = utf8(MAGIC);
    if (raw.length < 4 + 12 + 32) throw new Error("the sealed packet is truncated");
    for (let i = 0; i < 4; i += 1) {
      if (raw[i] !== magic[i]) throw new Error("the sealed packet has an unknown format");
    }
    const header = raw.slice(0, 16);
    const nonce = raw.slice(4, 16);
    const ciphertext = raw.slice(16, raw.length - 32);
    const tag = raw.slice(raw.length - 32);
    const encKey = hkdfSha256(sharedKey, utf8("offgrid-seal-v1"), utf8("enc"), 32);
    const macKey = hkdfSha256(sharedKey, utf8("offgrid-seal-v1"), utf8("mac"), 32);
    const expected = hmacSha256(macKey, concat(header, aad && aad.length ? aad : new Uint8Array(0), ciphertext));
    if (!equalBytes(expected, tag)) throw new Error("the sealed packet was changed or the key does not match");
    return chacha20Xor(encKey, nonce, ciphertext, 1);
  }

  function parsePairingText(value) {
    const text = String(value || "").trim();
    if (!text.startsWith("offgrid-link:")) throw new Error("That is not an OffGrid link pairing code.");
    let payload;
    try {
      payload = JSON.parse(utf8Decode(b64decode(text.slice("offgrid-link:".length))));
    } catch (error) {
      throw new Error("The link pairing code is damaged.");
    }
    if (!payload || payload.v !== 1 || payload.kind !== "offgrid-link" || !payload.code || !payload.pair_id || !payload.hub) {
      throw new Error("The link pairing code has an unknown format.");
    }
    return payload;
  }

  const api = {
    x25519: x25519,
    publicKey: publicKey,
    generateKeypair: generateKeypair,
    deriveSharedKey: deriveSharedKey,
    hkdfSha256: hkdfSha256,
    hmacSha256: hmacSha256,
    sha256: sha256,
    chacha20Xor: chacha20Xor,
    openSealed: openSealed,
    parsePairingText: parsePairingText,
    utf8: utf8,
    utf8Decode: utf8Decode,
    b64encode: b64encode,
    b64decode: b64decode
  };
  root.OffGridLink = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
