import hashlib
import hmac


def verify_meta_signature(
    *, body: bytes, signature_header: str | None, app_secret: str | None,
    app_env: str = "development",
) -> bool:
    """Validate Meta's X-Hub-Signature-256 header.

    In production/staging, the app secret is mandatory — unsigned requests
    are rejected.  In development/test, missing app_secret allows bypass.
    """
    if not app_secret:
        # Production must have signature validation configured.
        return app_env not in {"production", "staging"}
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.HMAC(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)
