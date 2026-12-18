"""Remember the PKCE code verifier of each started login, keyed by its state.

This lets the callback finish a login that was started by another client, for
example Postman, whose cookie the browser does not have. The values are kept in
memory, so they are lost on restart and are not shared between server processes.
"""

import time

LOGIN_LIFETIME_SECONDS = 600
pending_logins: dict[str, tuple[str, float]] = {}


def save_code_verifier(state: str, code_verifier: str) -> None:
    """Remember the verifier until the callback asks for it.

    Expired logins are removed here, so the store does not keep growing.

    Args:
        state: The state sent to Okta.
        code_verifier: The PKCE verifier of this login.
    """
    now = time.monotonic()
    for old_state, (_, expires_at) in list(pending_logins.items()):
        if expires_at <= now:
            del pending_logins[old_state]
    pending_logins[state] = (code_verifier, now + LOGIN_LIFETIME_SECONDS)


def take_code_verifier(state: str) -> str | None:
    """Return the verifier of a login and forget it, so it works only once.

    Args:
        state: The state Okta returned.

    Returns:
        str | None: The verifier, or None when the state is unknown or expired.
    """
    code_verifier, expires_at = pending_logins.pop(state, (None, 0.0))
    if expires_at <= time.monotonic():
        return None
    return code_verifier
