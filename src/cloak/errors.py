"""Exceptions shared by every part of Cloak."""


class CloakError(Exception):
    """Base class for all errors from this package."""


class NotACloakFile(CloakError):
    """The data is not a valid Cloak blob."""


class WrongPasswordOrCorrupted(CloakError):
    """Authentication failed: wrong password, or the data was modified."""


class Cancelled(CloakError):
    """The user cancelled the operation. Nothing was changed."""


class LockedFileChanged(CloakError):
    """The .locked file was changed by something else while the folder was open."""


class SessionEnded(CloakError):
    """This editing session has already saved its result and cannot lock again."""
