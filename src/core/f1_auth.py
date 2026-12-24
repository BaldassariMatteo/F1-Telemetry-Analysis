"""Non-blocking Formula 1 / F1 TV account management for FastF1 v3.9+."""

from __future__ import annotations

from datetime import datetime
import logging

from fastf1.exceptions import F1AuthError

logger = logging.getLogger(__name__)


def disable_interactive_cli_prompt() -> None:
    """Prevent FastF1 from ever calling blocking input()/getpass() on console stdin."""
    try:
        from fastf1.internals import f1account

        def _non_blocking_no_auth():
            raise F1AuthError(
                "Nessun token F1 TV configurato (usa il pulsante '🔑 F1 TV' nell'interfaccia)."
            )

        f1account.token_manager._default_auth_func = _non_blocking_no_auth
    except Exception as exc:
        logger.debug("FastF1 f1account hook skipped: %s", exc)


def has_valid_f1tv_token() -> tuple[bool, str]:
    """Check whether FastF1 currently holds a valid stored F1 TV token without network calls."""
    try:
        from fastf1.internals.f1account import token_manager

        token = token_manager.get_stored()
        if token is None:
            return False, "Modalità OpenF1 Gratuita attiva (nessun login F1 TV)"
        if token.is_valid():
            exp = datetime.fromtimestamp(token.expires_at).strftime("%d/%m/%Y %H:%M")
            sub = token.claims.get("SubscribedProduct") or "F1 TV"
            return True, f"Connesso a {sub} (scade il {exp})"
        return False, "Token F1 TV scaduto — Modalità OpenF1 Gratuita attiva"
    except Exception:
        return False, "Modalità OpenF1 Gratuita attiva"


def sign_in_f1tv(email: str, password: str) -> str:
    """Authenticate against Formula 1 with email & password and store the token for FastF1."""
    from fastf1.internals.f1account import token_manager
    from fastf1.internals.f1account.login import login

    if not email.strip() or not password:
        raise ValueError("Inserisci sia l'email che la password dell'account Formula 1 / F1 TV.")

    token = login(email.strip(), password)
    token_manager._token = token
    token_manager.store(token)
    exp = datetime.fromtimestamp(token.expires_at).strftime("%d/%m/%Y %H:%M")
    sub = token.claims.get("SubscribedProduct") or "F1 TV"
    return f"Accesso effettuato ({sub} — valido fino al {exp})."


def sign_out_f1tv() -> None:
    """Clear stored F1 TV token from memory and disk."""
    try:
        from fastf1.internals.f1account import clear_token

        clear_token()
    except Exception as exc:
        logger.warning("Errore rimozione token F1 TV: %s", exc)
