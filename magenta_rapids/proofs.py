"""Conductor request proofs: Ed25519-signed, DPoP-style (RFC 9449), one per request.

A conductor signs every request it makes (HTTP calls to the API, and the relay
WebSocket's connect) with its own key; the private key never leaves it. A proof is a
compact JWS:

    header  {"alg": "EdDSA", "typ": "mr-proof+jwt", "kid": <conductor id>}
    claims  {"htm": method, "htu": url, "iat": seconds, "jti": 128-bit random,
             "bh": base64url SHA-256 of the body (only when there is a body)}

`verify_proof` checks the signature, type, algorithm, method, the URL's *path*
(proxies rewrite scheme and host), freshness (|now - iat| <= max_skew) and the body
hash. Looking up the key by `kid` and making sure a `jti` is used only once (keep it
for NONCE_TTL_SECONDS) are the caller's job.
"""

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

TYP = "mr-proof+jwt"
ALG = "EdDSA"
HEADER = "MR-Proof"
MAX_SKEW_SECONDS = 60
#: how long a used jti must be remembered (comfortably more than 2 x max skew)
NONCE_TTL_SECONDS = 300


class ProofError(Exception):
    """A proof is missing, malformed, or doesn't match the request."""


@dataclass(frozen=True)
class ProofClaims:
    """What a verified proof says."""

    kid: str
    htm: str
    htu: str
    iat: int
    jti: str


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _body_hash(body: bytes) -> str:
    return _b64(hashlib.sha256(body).digest())


def generate_key() -> bytes:
    """A new Ed25519 private key, PEM (PKCS8, unencrypted)."""
    return Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _private(private_pem: bytes) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(private_pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ProofError("not an Ed25519 private key")
    return key


def public_key_b64(private_pem: bytes) -> str:
    """The raw 32-byte public key, base64url without padding (what gets registered)."""
    raw = _private(private_pem).public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return _b64(raw)


def load_public_key(public_b64: str) -> Ed25519PublicKey:
    """A registered public key; raises ProofError if it isn't 32 bytes of base64url."""
    try:
        raw = base64.urlsafe_b64decode(public_b64 + "=" * (-len(public_b64) % 4))
    except (ValueError, TypeError) as exc:
        raise ProofError("public key is not base64url") from exc
    if len(raw) != 32:
        raise ProofError("public key must be 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def make_proof(  # pylint: disable=too-many-arguments
    private_pem: bytes,
    *,
    kid: str,
    method: str,
    url: str,
    body: Optional[bytes] = None,
    now: Optional[float] = None,
) -> str:
    """Sign a proof for one request."""
    claims = {
        "htm": method.upper(),
        "htu": url,
        "iat": int(now if now is not None else time.time()),
        "jti": _b64(secrets.token_bytes(16)),
    }
    if body:
        claims["bh"] = _body_hash(body)
    return jwt.encode(
        claims, _private(private_pem), algorithm=ALG, headers={"typ": TYP, "kid": kid}
    )


def peek_kid(token: str) -> str:
    """The proof's `kid` (conductor id), unverified: to look up its key."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise ProofError("malformed proof") from exc
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise ProofError("proof has no kid")
    return kid


def verify_proof(  # pylint: disable=too-many-arguments
    token: str,
    *,
    public_key: str,
    method: str,
    path: str,
    body: Optional[bytes],
    now: Optional[float] = None,
    max_skew: int = MAX_SKEW_SECONDS,
) -> ProofClaims:
    """Verify a proof against a request; raises ProofError (jti uniqueness: caller)."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise ProofError("malformed proof") from exc
    if header.get("typ") != TYP or header.get("alg") != ALG:
        raise ProofError("wrong proof type or algorithm")
    try:
        claims = jwt.decode(
            token,
            load_public_key(public_key),
            algorithms=[ALG],
            options={"require": ["iat", "jti", "htm", "htu"], "verify_iat": False},
        )
    except jwt.PyJWTError as exc:
        raise ProofError("bad signature or claims") from exc

    if claims["htm"] != method.upper():
        raise ProofError("method doesn't match")
    if urlsplit(claims["htu"]).path != urlsplit(path).path:
        raise ProofError("path doesn't match")
    iat = claims["iat"]
    if isinstance(iat, bool) or not isinstance(iat, int):
        raise ProofError("bad iat")
    if abs((now if now is not None else time.time()) - iat) > max_skew:
        raise ProofError("proof is stale or from the future")
    expected = _body_hash(body) if body else None
    if claims.get("bh") != expected:
        raise ProofError("body doesn't match")
    jti = claims["jti"]
    if not isinstance(jti, str) or not 16 <= len(jti) <= 64:
        raise ProofError("bad jti")
    return ProofClaims(
        kid=str(header.get("kid", "")), htm=claims["htm"], htu=claims["htu"], iat=iat, jti=jti
    )
