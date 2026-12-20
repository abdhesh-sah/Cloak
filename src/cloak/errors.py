"""Exceptions shared by every part of Cloak."""


class CloakError(Exception):
    """Base class for all errors from this package."""


class NotACloakFile(CloakError):
    """The data is not a valid Cloak blob."""


class WrongPasswordOrCorrupted(CloakError):
    """Authentication failed: wrong password, or the data was modified."""


class Cancelled(CloakError):
    """The user cancelled the operation. Nothing was changed."""
