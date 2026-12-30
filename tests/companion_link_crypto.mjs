/* Node check: phone-side companion-link.js crypto matches Python vectors. */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const source = fs.readFileSync(
  path.join(root, "offgrid", "web", "phone", "companion-link.js"),
  "utf8"
);
vm.runInThisContext(source, { filename: "companion-link.js" });
const L = globalThis.OffGridLink;
const hex = (bytes) => Buffer.from(bytes).toString("hex");
const fromHex = (text) => new Uint8Array(Buffer.from(text, "hex"));

assert.equal(
  hex(L.sha256(L.utf8("abc"))),
  "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
);
assert.equal(
  hex(L.hmacSha256(new Uint8Array(20).fill(0x0b), L.utf8("Hi There"))),
  "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7"
);

const shared = L.deriveSharedKey(
  fromHex("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"),
  "pair-test-1"
);
assert.equal(
  hex(shared),
  "eadbc1ba1b1742236994a33aec4fa753bb82b8d6745a94e85e9bd27cadb110fd"
);

assert.equal(
  hex(
    L.x25519(
      fromHex("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4"),
      fromHex("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c")
    )
  ),
  "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552"
);
assert.equal(
  hex(
    L.x25519(
      fromHex("4b66e9d4d1b4673c5ad22691957d6af5c11b6421e0ea01d42ca4169e7918ba0d"),
      fromHex("e5210f12786811d3f4b7959d0538ae2c31dbe7106fc03c3efc4cd549c715a493")
    )
  ),
  "95cbde9476e8907d7aade45cb4b873f88b595a68799fa152e6f8f7647aac7957"
);
const alice = fromHex(
  "77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"
);
const bob = fromHex(
  "5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb"
);
assert.equal(
  hex(L.publicKey(alice)),
  "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"
);
assert.equal(
  hex(L.publicKey(bob)),
  "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"
);
assert.equal(
  hex(L.x25519(alice, L.publicKey(bob))),
  "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"
);
assert.equal(
  hex(L.x25519(bob, L.publicKey(alice))),
  "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"
);

const chachaKey = new Uint8Array(Array.from({ length: 32 }, (_, index) => index));
const chachaNonce = fromHex("000000000000004a00000000");
const chachaPlain = new Uint8Array(
  Buffer.from(
    "Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen would be it."
  )
);
assert.equal(
  hex(L.chacha20Xor(chachaKey, chachaNonce, chachaPlain)),
  "6e2e359a2568f98041ba0728dd0d6981e97e7aec1d4360c20a27afccfd9fae0bf91b65c5524733ab8f593dabcd62b3571639d624e65152ab8f530c359f0861d807ca0dbf500d6a6156a38e088a22b65e52bc514d16ccf806818ce91ab77937365af90bbf74a35be6b40b8eedf2785e42874d"
);

const pythonToken = fromHex(
  "4f474c310000000000000000000000004cae7f770f856a9515a9413213ad1f8802fc51b89f5230b3ca08afc8929ee82cd4556b11d9a5832a058582aab4481fbbf1c5ac944e67f8c3b892c37d8c8df53e6900fb2fc9346c19daed432c07b19fa84a925bef6c20025c25"
);
const aad = L.utf8("offgrid-relay:mb-test-0001");
const opened = L.openSealed(shared, pythonToken, aad);
const packet = JSON.parse(L.utf8Decode(opened));
assert.equal(packet.kind, "alert");
assert.equal(packet.title, "Porch hot");
assert.equal(packet.body, "Sealed test");
const tampered = new Uint8Array(pythonToken);
tampered[tampered.length - 1] ^= 1;
assert.throws(() => L.openSealed(shared, tampered, aad));
assert.throws(() => L.openSealed(shared, pythonToken, L.utf8("offgrid-relay:other")));

const payload = JSON.stringify({
  v: 1,
  kind: "offgrid-link",
  code: "code-1",
  pair_id: "pair-1",
  hub: "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
  relay: "",
});
const parsed = L.parsePairingText(
  "offgrid-link:" + Buffer.from(payload).toString("base64")
);
assert.equal(parsed.code, "code-1");
assert.equal(parsed.pair_id, "pair-1");
assert.throws(() => L.parsePairingText("not-a-code"));

console.log("COMPANION_LINK_CRYPTO_OK");
