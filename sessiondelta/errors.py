"""Fehlertypen mit eigenen Exit-Codes."""

from __future__ import annotations


class SessionDeltaError(Exception):
    exit_code = 2


class InputError(SessionDeltaError):
    """Ungueltige Eingabe, Pfadkollision, kaputtes JSON."""


class SchemaError(InputError):
    """Export entspricht nicht dem erwarteten Schema."""


class UnsafeError(SessionDeltaError):
    """Vergleich ist zu unsicher fuer eine automatische Basisaktualisierung."""

    exit_code = 3


class VerificationError(SessionDeltaError):
    """Geschriebenes Delta liess sich nicht verifizieren."""

    exit_code = 4


class BusyError(SessionDeltaError):
    """Eine andere Instanz arbeitet gerade an derselben Basisdatei."""

    exit_code = 6
