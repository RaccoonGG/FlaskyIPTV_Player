"""Minimal RS256 ID-token verification (no third-party crypto needed).

OpenAI's "Sign in with ChatGPT" documentation asks clients to verify the ID token's signature
against the published JWKS and to check issuer, audience, expiry and nonce. RS256 verification is
plain modular arithmetic plus the PKCS#1 v1.5 SHA-256 padding check, so it is implemented here
instead of adding a dependency to a PyInstaller build.
"""
import base64
import hashlib
import hmac
import json
import time

# DER prefix of DigestInfo for SHA-256 (RFC 8017, section 9.2 note 1).
_SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")
_MAX_TOKEN_CHARS = 16384
_MAX_MODULUS_BITS = 8192


class InvalidToken(Exception):
    pass


def _b64(segment: str) -> bytes:
    if not isinstance(segment, str) or not segment:
        raise InvalidToken("malformed token segment")
    try:
        return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    except (ValueError, TypeError) as exc:
        raise InvalidToken("malformed token segment") from exc


def _json_segment(segment: str) -> dict:
    try:
        value = json.loads(_b64(segment))
    except ValueError as exc:
        raise InvalidToken("malformed token JSON") from exc
    if not isinstance(value, dict):
        raise InvalidToken("malformed token JSON")
    return value


def _int(segment: str) -> int:
    return int.from_bytes(_b64(segment), "big")


def _find_key(jwks: dict, kid: str) -> dict:
    keys = jwks.get("keys") if isinstance(jwks, dict) else None
    if not isinstance(keys, list):
        raise InvalidToken("no signing keys available")
    for key in keys:
        if (isinstance(key, dict) and key.get("kty") == "RSA" and key.get("kid") == kid
                and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"):
            return key
    raise InvalidToken("unknown signing key")


def verify_rs256(token: str, jwks: dict) -> dict:
    """Check the signature and return the claims. Raises InvalidToken."""
    if not isinstance(token, str) or len(token) > _MAX_TOKEN_CHARS:
        raise InvalidToken("malformed token")
    parts = token.split(".")
    if len(parts) != 3:
        raise InvalidToken("malformed token")
    header = _json_segment(parts[0])
    # Never trust the header to choose the algorithm: only RS256 is accepted ("none"/HS256 confusion).
    if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
        raise InvalidToken("unsupported token algorithm")
    key = _find_key(jwks, header["kid"])
    modulus, exponent = _int(key.get("n", "")), _int(key.get("e", ""))
    if modulus.bit_length() < 2048 or modulus.bit_length() > _MAX_MODULUS_BITS or exponent < 3 or exponent % 2 == 0:
        raise InvalidToken("unacceptable signing key")
    signature = _b64(parts[2])
    size = (modulus.bit_length() + 7) // 8
    if len(signature) != size or int.from_bytes(signature, "big") >= modulus:
        raise InvalidToken("bad signature")
    recovered = pow(int.from_bytes(signature, "big"), exponent, modulus).to_bytes(size, "big")
    digest = hashlib.sha256((parts[0] + "." + parts[1]).encode("ascii")).digest()
    suffix = b"\x00" + _SHA256_DIGEST_INFO + digest
    expected = b"\x00\x01" + b"\xff" * (size - len(suffix) - 2) + suffix
    if len(expected) != size or not hmac.compare_digest(recovered, expected):
        raise InvalidToken("bad signature")
    return _json_segment(parts[1])


def verify_id_token(token: str, jwks: dict, *, issuer: str, audience: str, nonce: str | None = None,
                    now: float | None = None, leeway: float = 120.0) -> dict:
    """Signature plus the claim checks the OpenID Connect / OpenAI docs require."""
    claims = verify_rs256(token, jwks)
    now = time.time() if now is None else now
    if claims.get("iss") != issuer:
        raise InvalidToken("wrong issuer")
    aud = claims.get("aud")
    if audience not in (aud if isinstance(aud, list) else [aud]):
        raise InvalidToken("wrong audience")
    exp = claims.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp < now - leeway:
        raise InvalidToken("token expired")
    iat = claims.get("iat")
    if iat is not None and (isinstance(iat, bool) or not isinstance(iat, (int, float)) or iat > now + leeway):
        raise InvalidToken("token issued in the future")
    nbf = claims.get("nbf")
    if nbf is not None and (isinstance(nbf, bool) or not isinstance(nbf, (int, float)) or nbf > now + leeway):
        raise InvalidToken("token not yet valid")
    if nonce is not None and not (isinstance(claims.get("nonce"), str)
                                  and hmac.compare_digest(claims["nonce"].encode(), nonce.encode())):
        raise InvalidToken("wrong nonce")
    return claims
