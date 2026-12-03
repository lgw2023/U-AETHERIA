"""Disposable PKI for the local spike. No OS trust store modifications."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, AttributeOID

DER = serialization.Encoding.DER
PEM = serialization.Encoding.PEM


def new_key():
    return ec.generate_private_key(ec.SECP256R1())


def public_id(key):
    return sha256(
        key.public_bytes(DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    ).hexdigest()


def name(label):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])


class Issuer:
    def __init__(self):
        self.key = new_key()
        self.cert = self.issue(
            "Disposable spike issuer", self.key.public_key(), ca=True
        )

    def issue(self, label, public, *, ca=False, dns=None, expired=False, client=False):
        now = datetime.now(timezone.utc)
        issuer = name(label) if ca else self.cert.subject
        builder = (
            x509.CertificateBuilder()
            .subject_name(name(label))
            .issuer_name(issuer)
            .public_key(public)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=2))
            .not_valid_after(now + timedelta(days=-1 if expired else 1))
            .add_extension(x509.BasicConstraints(ca, 0 if ca else None), critical=True)
            .add_extension(
                x509.KeyUsage(True, False, False, False, False, ca, ca, False, False),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public), False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(
                    self.key.public_key()
                ),
                False,
            )
        )
        if not ca:
            purpose = (
                ExtendedKeyUsageOID.CLIENT_AUTH
                if client
                else ExtendedKeyUsageOID.SERVER_AUTH
            )
            builder = builder.add_extension(x509.ExtendedKeyUsage([purpose]), False)
        if dns:
            builder = builder.add_extension(
                x509.SubjectAlternativeName([x509.DNSName(dns)]), False
            )
        return builder.sign(self.key, hashes.SHA256())


def enrollment(key, installation, nonce):
    # PKCS#10 signs the subject, public key and one-time challengePassword attribute.
    return (
        x509.CertificateSigningRequestBuilder()
        .subject_name(name(installation))
        .add_attribute(AttributeOID.CHALLENGE_PASSWORD, nonce.encode("ascii"))
        .sign(key, hashes.SHA256())
        .public_bytes(PEM)
        .decode("ascii")
    )


def verified_request(pem, nonce):
    csr = x509.load_pem_x509_csr(pem.encode("ascii"))
    public = csr.public_key()
    if not isinstance(public, ec.EllipticCurvePublicKey) or not isinstance(
        public.curve, ec.SECP256R1
    ):
        raise ValueError("key type")
    if (
        csr.signature_algorithm_oid != x509.SignatureAlgorithmOID.ECDSA_WITH_SHA256
        or not csr.is_signature_valid
    ):
        raise ValueError("proof")
    if csr.attributes.get_attribute_for_oid(
        AttributeOID.CHALLENGE_PASSWORD
    ).value != nonce.encode("ascii"):
        raise ValueError("nonce")
    installation = str(
        UUID(csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value)
    )
    return installation, public


def verified_installation(body):
    import base64
    import json
    from cryptography.exceptions import InvalidSignature

    def decode(field):
        return base64.b64decode(body[field], validate=True)

    raw = decode("statement")
    public = serialization.load_der_public_key(decode("public"))
    if not isinstance(public, ec.EllipticCurvePublicKey) or not isinstance(
        public.curve, ec.SECP256R1
    ):
        raise ValueError("P-256 required")
    try:
        public.verify(decode("signature"), raw, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature as exc:
        raise ValueError("installation proof") from exc
    fields = json.loads(raw)
    if not isinstance(fields, dict):
        raise ValueError("installation fields")
    install, marker = str(UUID(fields["installation"])), str(UUID(fields["marker"]))
    expected = dict(
        protocol="uaetheria-install-c2",
        installation=install,
        marker=marker,
        fingerprint=public_id(public),
        host=body["host"],
        challenge=body["id"],
        nonce=body["nonce"],
        cap=body["cap"],
    )
    if fields != expected:
        raise ValueError("installation binding")
    return install, public, marker
