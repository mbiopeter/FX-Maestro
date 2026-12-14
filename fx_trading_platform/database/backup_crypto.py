"""Portable authenticated backup envelope and local signing identity."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import tempfile
import zlib
from pathlib import Path

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from fx_trading_platform.application.lease import try_lease

MAGIC = b"FXMAESTRO-BACKUP\x00"
FORMAT_VERSION = 1
MAX_FILE_MB = 200
MAX_FILE_BYTES = MAX_FILE_MB * 1024**2
MAX_DATA_BYTES = 512 * 1024**2
HEADER_SIZE = len(MAGIC) + 1 + 32 + 16 + 12
SIGNATURE_SIZE = 64
SIGNATURE_CONTEXT = b"FX-Maestro backup envelope SHA-512 v1\x00"


class BackupError(Exception):
    """A backup operation failed with a message suitable for the dashboard."""


class CompatibilityError(BackupError):
    """The file or database uses an unsupported schema or format."""


def write_atomic(path: Path, data: bytes) -> None:
    """Write privately and publish only after flushing the entire file."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
        if os.name != "nt":
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    finally:
        temporary.unlink(missing_ok=True)


def signing_key(db_path: Path) -> Ed25519PrivateKey:
    path = db_path.with_suffix(db_path.suffix + ".backup.key")
    if not path.exists():
        lease = try_lease(path.with_suffix(".key.lock"))
        if lease is None:
            raise BackupError("Backup signing identity is being created. Try again.")
        with lease:
            if not path.exists():
                write_atomic(path, Ed25519PrivateKey.generate().private_bytes_raw())
    if os.name != "nt" and path.stat().st_mode & 0o077:
        raise BackupError("The local backup signing key must be readable only by its owner.")
    try:
        return Ed25519PrivateKey.from_private_bytes(path.read_bytes())
    except ValueError as exc:
        raise BackupError("The local backup signing key is damaged.") from exc


def fingerprint(public_key: bytes) -> str:
    hex_digest = hashlib.sha256(public_key).hexdigest().upper()
    return "-".join(hex_digest[index:index + 8] for index in range(0, len(hex_digest), 8))


def _derive(passphrase: str, salt: bytes) -> bytes:
    encoded = passphrase.encode("utf-8")
    if len(passphrase) < 16 or len(encoded) > 1024 or not passphrase.strip():
        raise BackupError("Enter a backup passphrase of at least 16 characters and at most 1024 UTF-8 bytes.")
    return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(encoded)


def _signed_message(header: bytes, ciphertext: bytes | memoryview) -> bytes:
    digest = hashlib.sha512(header)
    digest.update(ciphertext)
    return SIGNATURE_CONTEXT + digest.digest()


def seal(data: bytes, passphrase: str, key: Ed25519PrivateKey) -> bytes:
    if len(data) > MAX_DATA_BYTES:
        raise BackupError("The database exceeds the backup format's unpacked size limit.")
    compressed = zlib.compress(data)
    if len(compressed) + HEADER_SIZE + 16 + SIGNATURE_SIZE > MAX_FILE_BYTES:
        raise BackupError(f"The encrypted backup exceeds {MAX_FILE_MB} MB.")
    salt, nonce = os.urandom(16), os.urandom(12)
    header = MAGIC + bytes([FORMAT_VERSION]) + key.public_key().public_bytes_raw() + salt + nonce
    ciphertext = AESGCM(_derive(passphrase, salt)).encrypt(nonce, compressed, header)
    return header + ciphertext + key.sign(_signed_message(header, ciphertext))


def open_backup(file: bytes, passphrase: str, expected_fingerprint: str) -> bytes:
    if not file.startswith(MAGIC) or not HEADER_SIZE + 16 + SIGNATURE_SIZE <= len(file) <= MAX_FILE_BYTES:
        raise BackupError("Choose a valid FX-Maestro backup file within the upload size limit.")
    if file[len(MAGIC)] != FORMAT_VERSION:
        raise CompatibilityError("This backup format version is unsupported. Use a compatible FX-Maestro release.")
    header = file[:HEADER_SIZE]
    public_key, salt, nonce = header[-60:-28], header[-28:-12], header[-12:]
    expected = re.sub(r"[\s-]", "", expected_fingerprint).upper()
    if not re.fullmatch(r"[0-9A-F]{64}", expected):
        raise BackupError("Enter the full source fingerprint saved separately from the backup.")
    if not hmac.compare_digest(expected, fingerprint(public_key).replace("-", "")):
        raise BackupError("The signing fingerprint differs from the trusted source fingerprint.")
    ciphertext = memoryview(file)[HEADER_SIZE:-SIGNATURE_SIZE]
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            file[-SIGNATURE_SIZE:], _signed_message(header, ciphertext),
        )
    except InvalidSignature as exc:
        raise BackupError("The backup signature is invalid. The file may have been modified.") from exc
    try:
        compressed = AESGCM(_derive(passphrase, salt)).decrypt(nonce, ciphertext, header)
    except InvalidTag as exc:
        raise BackupError("Backup authentication failed. Check the passphrase.") from exc
    try:
        decoder = zlib.decompressobj()
        data = decoder.decompress(compressed, MAX_DATA_BYTES + 1)
    except zlib.error as exc:
        raise BackupError("The authenticated backup contains invalid compressed data.") from exc
    if len(data) > MAX_DATA_BYTES or not decoder.eof or decoder.unused_data:
        raise BackupError("The backup exceeds the unpacked size limit or contains invalid compressed data.")
    return data
