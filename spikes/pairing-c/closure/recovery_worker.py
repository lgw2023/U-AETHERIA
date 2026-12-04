import os
import signal
import subprocess
import sys
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from recovery import Recovery

home, old, backup, expected, phase, attest, rotate = sys.argv[1:]


def rollover():
    cert = x509.load_der_x509_certificate(subprocess.check_output([rotate]))
    return cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def checkpoint(name):
    if name == phase:
        os.kill(os.getpid(), signal.SIGKILL)


Recovery(Path(home), lambda: subprocess.check_output([attest])).restore(
    Path(backup), expected, Path(old), lambda: None, lambda: True, rollover, checkpoint
)
