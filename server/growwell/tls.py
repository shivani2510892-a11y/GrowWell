"""Certificates for a hub that has no internet name.

Browsers only allow offline apps (service workers) on HTTPS pages with a trusted
certificate. The hub makes its own small certificate authority; each phone trusts it once.
The authority is limited to .local names and private addresses, so even if its key were
stolen it could not be used to impersonate a bank or any other real website.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import os
import socket
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

PRIVATE = [ipaddress.ip_network(n) for n in
           ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8")]


def lan_ips() -> list[str]:
    """This computer's local addresses, with the one phones can most likely reach first."""
    import ifaddr
    return rank_ips({ip.ip for a in ifaddr.get_adapters() for ip in a.ips if ip.is_IPv4}, _routed_ip())


def rank_ips(found: set[str], routed: str | None) -> list[str]:
    ips = [ip for ip in found if not ip.startswith("127.") and any(ipaddress.ip_address(ip) in n for n in PRIVATE)]
    # Windows gives 169.254 addresses to adapters that aren't connected to anything. They
    # matter only if there is nothing else, such as two computers joined by a cable.
    real = [ip for ip in ips if not ip.startswith("169.254.")]
    return sorted(real or ips, key=lambda ip: (ip != routed, not ip.startswith("192.168."), ipaddress.ip_address(ip)))


def _routed_ip() -> str | None:
    """The address used to reach other networks. Connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:  # No router. The order above is the best guess.
            return None


def _name(text: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def _write_key(path: Path, key) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))


class Certificates:
    def __init__(self, folder: Path, hostname: str):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.hostname = f"{hostname}.local"
        self.ca_cert, self.ca_key = folder / "ca.crt", folder / "ca.key"
        self.cert, self.key = folder / "hub.crt", folder / "hub.key"
        if not (self.ca_cert.exists() and self.ca_key.exists()):
            self._make_ca()

    def _make_ca(self) -> None:
        key = ec.generate_private_key(ec.SECP256R1())
        now = dt.datetime.now(dt.timezone.utc)
        # A random suffix tells two hubs apart in a phone's certificate list.
        name = _name(f"GrowWell Hub {os.urandom(2).hex()}")
        cert = (
            x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=30)).not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.NameConstraints(
                permitted_subtrees=[x509.DNSName("local"), x509.DNSName("localhost"), *(x509.IPAddress(n) for n in PRIVATE)],
                excluded_subtrees=None), critical=True)
            .sign(key, hashes.SHA256())
        )
        _write_key(self.ca_key, key)
        self.ca_cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    def ca_der(self) -> bytes:
        return x509.load_pem_x509_certificate(self.ca_cert.read_bytes()).public_bytes(serialization.Encoding.DER)

    def ensure(self, ips: list[str]) -> bool:
        """Make a hub certificate covering these addresses. Returns True if it changed."""
        wanted = {"127.0.0.1", *ips}
        now = dt.datetime.now(dt.timezone.utc)
        if self.cert.exists() and self.key.exists():
            old = x509.load_pem_x509_certificate(self.cert.read_bytes())
            names = old.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            covered = {str(i) for i in names.get_values_for_type(x509.IPAddress)}
            if (wanted <= covered and self.hostname in names.get_values_for_type(x509.DNSName)
                    and old.not_valid_after_utc > now + dt.timedelta(days=30)):
                return False
            wanted |= covered  # Old addresses often come back, so keep them.
        ca = x509.load_pem_x509_certificate(self.ca_cert.read_bytes())
        ca_key = serialization.load_pem_private_key(self.ca_key.read_bytes(), None)
        key = ec.generate_private_key(ec.SECP256R1())
        cert = (
            x509.CertificateBuilder().subject_name(_name(self.hostname)).issuer_name(ca.subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=2)).not_valid_after(now + dt.timedelta(days=395))
            .add_extension(x509.SubjectAlternativeName(
                [x509.DNSName(self.hostname), x509.DNSName("localhost"),
                 *(x509.IPAddress(ipaddress.ip_address(i)) for i in sorted(wanted))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256())
        )
        _write_key(self.key, key)
        self.cert.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return True
