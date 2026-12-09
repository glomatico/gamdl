"""Installed-wheel checks using a throwaway certificate, without Apple services."""

import datetime
import json
import unittest
from importlib.resources import files

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from gamdl._vendor.kotone import generator


def make_certificate():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name(
        [x509.NameAttribute(x509.NameOID.COMMON_NAME, "Gamdl packaging test")]
    )
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(private_key, hashes.SHA256())
        .public_bytes(serialization.Encoding.DER)
    )
    return private_key, certificate


class BundledKotoneTests(unittest.TestCase):
    def test_private_package_can_build_and_decrypt_a_challenge(self):
        private_key, certificate = make_certificate()
        request = generator.SpcRequest(
            cert_der=certificate,
            key_uri="skd://example.invalid/synthetic",
            adam_id=12345,
        )
        result = generator.generate(request)
        inspected = generator.inspect_spc(
            result.data, expected_cert_der=certificate, private_key=private_key
        )
        self.assertTrue(inspected["valid"])
        self.assertTrue(inspected["decrypted"])
        self.assertNotEqual(result.data, generator.generate(request).data)

    def test_both_private_packages_ship_provenance_and_licenses(self):
        for name in ("apple_auth", "kotone"):
            with self.subTest(name=name):
                package = files(f"gamdl._vendor.{name}")
                pin = json.loads(package.joinpath("UPSTREAM.json").read_text())
                self.assertRegex(pin["commit"], r"^[a-f0-9]{40}$")
                self.assertIn("MIT License", package.joinpath("LICENSE").read_text())
