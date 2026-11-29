"""Tests for conductor request proofs (Ed25519, DPoP-style)."""
# pylint: disable=missing-function-docstring

import base64
import time

import jwt
import pytest

from magenta_rapids.proofs import (
    ProofError,
    generate_key,
    make_proof,
    peek_kid,
    public_key_b64,
    verify_proof,
)

KID = "2b4c1d7e-0f3a-4a58-9d2e-6b1f0c8e7a11"
URL = "https://api.test.magentarapids.io/api/v1/conductor/me"


@pytest.fixture(scope="module")
def key():
    return generate_key()


def verify(token, key, **kw):
    args = {"public_key": public_key_b64(key), "method": "GET", "path": "/api/v1/conductor/me", "body": None}
    args.update(kw)
    return verify_proof(token, **args)


def test_round_trip(key):
    token = make_proof(key, kid=KID, method="GET", url=URL)
    claims = verify(token, key)
    assert (claims.kid, claims.htm, claims.htu) == (KID, "GET", URL)
    assert abs(claims.iat - time.time()) < 5


def test_body_hash_bound(key):
    token = make_proof(key, kid=KID, method="PUT", url=URL, body=b'{"version": 2}')
    verify(token, key, method="PUT", body=b'{"version": 2}')
    with pytest.raises(ProofError):
        verify(token, key, method="PUT", body=b'{"version": 3}')


def test_no_body_means_no_bh_and_body_must_be_empty(key):
    token = make_proof(key, kid=KID, method="PUT", url=URL)
    verify(token, key, method="PUT", body=b"")
    with pytest.raises(ProofError):
        verify(token, key, method="PUT", body=b"{}")


def test_method_and_path_bound(key):
    token = make_proof(key, kid=KID, method="GET", url=URL + "?x=1")
    verify(token, key)  # the query is ignored
    with pytest.raises(ProofError):
        verify(token, key, method="DELETE")
    with pytest.raises(ProofError):
        verify(token, key, path="/api/v1/conductor/channels")


@pytest.mark.parametrize("offset", [-61, 61])
def test_stale_and_future_iat_rejected(key, offset):
    token = make_proof(key, kid=KID, method="GET", url=URL, now=time.time() + offset)
    with pytest.raises(ProofError):
        verify(token, key)


def test_wrong_key_rejected(key):
    token = make_proof(generate_key(), kid=KID, method="GET", url=URL)
    with pytest.raises(ProofError):
        verify(token, key)


def test_wrong_typ_or_alg_rejected(key):
    claims = {"htm": "GET", "htu": URL, "iat": int(time.time()), "jti": "x" * 22}
    hs = jwt.encode(claims, "secret-0123456789abcdef0123456789", algorithm="HS256",
                    headers={"typ": "mr-proof+jwt", "kid": KID})
    with pytest.raises(ProofError):
        verify(hs, key)
    wrong_typ = jwt.encode(claims, key, algorithm="EdDSA", headers={"typ": "JWT", "kid": KID})
    with pytest.raises(ProofError):
        verify(wrong_typ, key)


def test_garbage_rejected(key):
    for token in ("", "not.a.jwt", "a.b.c"):
        with pytest.raises(ProofError):
            verify(token, key)


def test_peek_kid(key):
    assert peek_kid(make_proof(key, kid=KID, method="GET", url=URL)) == KID
    with pytest.raises(ProofError):
        peek_kid("garbage")


def test_jti_is_random_128_bit(key):
    a = verify(make_proof(key, kid=KID, method="GET", url=URL), key).jti
    b = verify(make_proof(key, kid=KID, method="GET", url=URL), key).jti
    assert a != b
    assert len(base64.urlsafe_b64decode(a + "==")) == 16


def test_public_key_is_32_bytes_b64url(key):
    raw = public_key_b64(key)
    assert "=" not in raw
    assert len(base64.urlsafe_b64decode(raw + "=")) == 32
