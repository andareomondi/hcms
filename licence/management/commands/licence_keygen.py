import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.management.base import BaseCommand, CommandError

from licence import keys


class Command(BaseCommand):
    help = ("Creates the vendor's licence signing key. Keep the private key OUTSIDE the repository. "
            "Prints the public key to set as HCMS_LICENCE_PUBLIC_KEY on every install.")

    def add_arguments(self, parser):
        parser.add_argument("--out", required=True, help="Path for the private key PEM file (must not exist).")

    def handle(self, *args, **options):
        out = Path(options["out"])
        if out.exists():
            raise CommandError(f"{out} already exists. Refusing to overwrite a signing key.")
        out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        private_key = Ed25519PrivateKey.generate()
        pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM, format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption())
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(pem)
        self.stdout.write(f"Private key written to {out}. Keep it secret and out of the repository.")
        self.stdout.write(f"HCMS_LICENCE_PUBLIC_KEY={keys.public_key_b64(private_key)}")
