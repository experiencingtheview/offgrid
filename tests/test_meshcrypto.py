"""RFC test vectors for the stdlib-only crypto used by the hub."""

import unittest

from offgrid.meshcrypto import (
    CryptoError,
    _point_decompress,
    aead_decrypt,
    aead_encrypt,
    b64d,
    b64e,
    canonical_bytes,
    derive_node_id,
    ed25519_public,
    ed25519_sign,
    ed25519_verify,
    hkdf_sha256,
    new_box_private,
    new_channel_key,
    new_signing_seed,
    open_box,
    open_sym,
    seal_box,
    seal_sym,
    x25519,
    x25519_public,
    x25519_shared,
)


def unhex(text):
    return bytes.fromhex("".join(text.split()))


class EncodingTests(unittest.TestCase):
    def test_base64url_round_trip_and_strictness(self):
        self.assertEqual(b64e(b""), "")
        for size in (1, 2, 3, 31, 32, 64, 1000):
            raw = bytes(range(256))[:size]
            text = b64e(raw)
            self.assertNotIn("=", text)
            self.assertEqual(b64d(text), raw)
        for bad in ("", "a+b", "a/b", "a=b", "AAAAA", "!!", None, 42):
            with self.subTest(bad=bad):
                with self.assertRaises(CryptoError):
                    b64d(bad)

    def test_large_base64_payload_round_trips_past_old_cap(self):
        raw = b"\x00" * 9000 + b"tail"
        text = b64e(raw)
        self.assertGreater(len(text), 8192)
        self.assertEqual(b64d(text), raw)

    def test_canonical_bytes_are_order_independent(self):
        self.assertEqual(
            canonical_bytes({"b": 1, "a": [2, {"z": 3, "y": 4}]}),
            b'{"a":[2,{"y":4,"z":3}],"b":1}',
        )


class HkdfTests(unittest.TestCase):
    def test_rfc5869_case_1(self):
        ikm = unhex("0b" * 22)
        salt = unhex("000102030405060708090a0b0c")
        info = unhex("f0f1f2f3f4f5f6f7f8f9")
        expected = unhex(
            "3cb25f25faacd57a90434f64d0362f2a"
            "2d2d0a90cf1a5a4c5db02d56ecc4c5bf"
            "34007208d5b887185865"
        )
        self.assertEqual(hkdf_sha256(ikm, salt, info, 42), expected)


class ChaCha20Poly1305Tests(unittest.TestCase):
    def test_rfc8439_aead_vector(self):
        key = unhex(
            "808182838485868788898a8b8c8d8e8f"
            "909192939495969798999a9b9c9d9e9f"
        )
        nonce = unhex("070000004041424344454647")
        aad = unhex("50515253c0c1c2c3c4c5c6c7")
        plaintext = (
            b"Ladies and Gentlemen of the class of '99: If I could offer you "
            b"only one tip for the future, sunscreen would be it."
        )
        expected_ct = unhex(
            "d31a8d34648e60db7b86afbc53ef7ec2"
            "a4aded51296e08fea9e2b5a736ee62d6"
            "3dbea45e8ca9671282fafb69da92728b"
            "1a71de0a9e060b2905d6a5b67ecd3b36"
            "92ddbd7f2d778b8c9803aee328091b58"
            "fab324e4fad675945585808b4831d7bc"
            "3ff4def08e4b7a9de576d26586cec64b"
            "6116"
        )
        expected_tag = unhex("1ae10b594f09e26a7e902ecbd0600691")
        sealed = aead_encrypt(key, nonce, plaintext, aad)
        self.assertEqual(sealed, expected_ct + expected_tag)
        self.assertEqual(aead_decrypt(key, nonce, sealed, aad), plaintext)

    def test_tampering_and_wrong_aad_are_rejected(self):
        key = new_channel_key()
        sealed = aead_encrypt(key, b"\x01" * 12, b"village alert", b"aad")
        with self.assertRaises(CryptoError):
            aead_decrypt(key, b"\x01" * 12, sealed[:-1] + bytes([sealed[-1] ^ 1]), b"aad")
        with self.assertRaises(CryptoError):
            aead_decrypt(key, b"\x01" * 12, sealed, b"other")
        with self.assertRaises(CryptoError):
            aead_decrypt(new_channel_key(), b"\x01" * 12, sealed, b"aad")
        with self.assertRaises(CryptoError):
            aead_decrypt(key, b"\x01" * 11, sealed, b"aad")

    def test_encrypt_decrypt_various_sizes(self):
        key = new_channel_key()
        nonce = b"\x02" * 12
        for size in (0, 1, 15, 16, 63, 64, 65, 200):
            data = bytes((i * 7) % 256 for i in range(size))
            sealed = aead_encrypt(key, nonce, data, b"")
            self.assertEqual(aead_decrypt(key, nonce, sealed, b""), data)


class X25519Tests(unittest.TestCase):
    def test_rfc7748_scalar_multiply_vectors(self):
        out1 = x25519(
            unhex("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4"),
            unhex("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c"),
        )
        self.assertEqual(
            out1.hex(),
            "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552",
        )
        out2 = x25519(
            unhex("4b66e9d4d1b4673c5ad22691957d6af5c11b6421e0ea01d42ca4169e7918ba0d"),
            unhex("e5210f12786811d3f4b7959d0538ae2c31dbe7106fc03c3efc4cd549c715a493"),
        )
        self.assertEqual(
            out2.hex(),
            "95cbde9476e8907d7aade45cb4b873f88b595a68799fa152e6f8f7647aac7957",
        )

    def test_rfc7748_diffie_hellman(self):
        alice_private = unhex(
            "77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"
        )
        alice_public = unhex(
            "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"
        )
        bob_private = unhex(
            "5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb"
        )
        bob_public = unhex(
            "de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"
        )
        expected = unhex(
            "4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"
        )
        self.assertEqual(x25519_public(alice_private), alice_public)
        self.assertEqual(x25519_public(bob_private), bob_public)
        self.assertEqual(x25519_shared(alice_private, bob_public), expected)
        self.assertEqual(x25519_shared(bob_private, alice_public), expected)

    def test_all_zero_shared_secret_is_rejected(self):
        with self.assertRaises(CryptoError):
            x25519_shared(new_box_private(), b"\x00" * 32)


class Ed25519Tests(unittest.TestCase):
    VECTORS = [
        (
            "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
            "",
            "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
        ),
        (
            "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
            "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
            "72",
            "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
        ),
        (
            "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
            "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
            "af82",
            "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
        ),
    ]

    def test_rfc8032_vectors(self):
        for seed_hex, pub_hex, msg_hex, sig_hex in self.VECTORS:
            with self.subTest(seed=seed_hex[:8]):
                seed = unhex(seed_hex)
                public = ed25519_public(seed)
                self.assertEqual(public.hex(), pub_hex)
                message = unhex(msg_hex)
                signature = ed25519_sign(seed, message)
                self.assertEqual(signature.hex(), sig_hex)
                self.assertTrue(ed25519_verify(public, message, signature))

    def test_tampered_signature_message_and_key_fail(self):
        seed = new_signing_seed()
        public = ed25519_public(seed)
        other = ed25519_public(new_signing_seed())
        message = b"offgrid alert"
        signature = ed25519_sign(seed, message)
        self.assertFalse(ed25519_verify(public, b"offgrid alert!", signature))
        self.assertFalse(ed25519_verify(public, message, signature[:-1] + bytes([signature[-1] ^ 1])))
        self.assertFalse(ed25519_verify(public, message, b"\x00" * 32 + signature[32:]))
        self.assertFalse(ed25519_verify(other, message, signature))
        self.assertFalse(ed25519_verify(public, message, signature[:60]))
        self.assertFalse(ed25519_verify(b"\x00" * 32, message, signature))

    def test_small_order_public_keys_are_rejected(self):
        identity = b"\x01" + b"\x00" * 31
        self.assertFalse(ed25519_verify(identity, b"x", b"\x00" * 64))

    def test_off_curve_public_key_is_rejected_by_decompression(self):
        off_curve = (2).to_bytes(32, "little")
        self.assertIsNone(_point_decompress(off_curve))
        self.assertFalse(ed25519_verify(off_curve, b"x", b"\x00" * 64))
        seed = new_signing_seed()
        self.assertFalse(ed25519_verify(off_curve, b"x", ed25519_sign(seed, b"x")))
        # A valid compressed point still decompresses (RFC 8032 vector 1 key).
        valid = unhex(
            "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
        )
        self.assertIsNotNone(_point_decompress(valid))

    def test_node_id_is_a_public_key_fingerprint(self):
        public = ed25519_public(new_signing_seed())
        node_id = derive_node_id(public)
        self.assertRegex(node_id, r"^[0-9a-f]{24}$")
        self.assertEqual(node_id, derive_node_id(public))
        self.assertNotEqual(node_id, derive_node_id(ed25519_public(new_signing_seed())))


class SealedPayloadTests(unittest.TestCase):
    def test_box_round_trip_and_context_binding(self):
        alice_priv, bob_priv = new_box_private(), new_box_private()
        alice_pub, bob_pub = x25519_public(alice_priv), x25519_public(bob_priv)
        sealed = seal_box(alice_priv, bob_pub, b"hello bob", b"envelope-1")
        self.assertNotIn(b"hello bob", str(sealed).encode())
        self.assertEqual(open_box(bob_priv, alice_pub, sealed, b"envelope-1"), b"hello bob")
        with self.assertRaises(CryptoError):
            open_box(bob_priv, alice_pub, sealed, b"envelope-2")
        with self.assertRaises(CryptoError):
            open_box(new_box_private(), alice_pub, sealed, b"envelope-1")
        with self.assertRaises(CryptoError):
            open_box(bob_priv, x25519_public(new_box_private()), sealed, b"envelope-1")
        broken = dict(sealed)
        broken["alg"] = "plain"
        with self.assertRaises(CryptoError):
            open_box(bob_priv, alice_pub, broken, b"envelope-1")

    def test_max_size_answer_seals_and_opens(self):
        alice_priv, bob_priv = new_box_private(), new_box_private()
        alice_pub, bob_pub = x25519_public(alice_priv), x25519_public(bob_priv)
        answer = b"a" * 8000
        sealed = seal_box(alice_priv, bob_pub, answer, b"envelope-aad")
        self.assertGreater(len(sealed["ct"]), 8192)
        self.assertEqual(
            open_box(bob_priv, alice_pub, sealed, b"envelope-aad"), answer
        )

    def test_sym_round_trip_and_tamper(self):
        key = new_channel_key()
        sealed = seal_sym(key, b"village alert", b"channel-aad")
        self.assertEqual(open_sym(key, sealed, b"channel-aad"), b"village alert")
        with self.assertRaises(CryptoError):
            open_sym(new_channel_key(), sealed, b"channel-aad")
        with self.assertRaises(CryptoError):
            open_sym(key, {**sealed, "v": 2}, b"channel-aad")
        tampered = dict(sealed)
        raw = bytearray(b64d(tampered["ct"]))
        raw[0] ^= 1
        tampered["ct"] = b64e(bytes(raw))
        with self.assertRaises(CryptoError):
            open_sym(key, tampered, b"channel-aad")

    def test_fresh_nonces_each_time(self):
        key = new_channel_key()
        first = seal_sym(key, b"same", b"aad")
        second = seal_sym(key, b"same", b"aad")
        self.assertNotEqual(first["nonce"], second["nonce"])
        self.assertNotEqual(first["ct"], second["ct"])


if __name__ == "__main__":
    unittest.main()
