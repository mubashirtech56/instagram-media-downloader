"""Domain exceptions and mapping of library/infrastructure failures.

Human-readable messages surface in the UI; technical detail is logged
separately by the caller.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base class with a user-safe message."""

    def __init__(self, message: str, *, hint: str = ""):
        super().__init__(message)
        self.hint = hint

    @property
    def user_message(self) -> str:
        if self.hint:
            return f"{self.args[0]} {self.hint}"
        return str(self.args[0])


class InvalidUsername(AppError):
    pass


class InvalidProfileURL(AppError):
    pass


class ProfileNotFound(AppError):
    pass


class PrivateProfileUnauthorized(AppError):
    pass


class AuthenticationError(AppError):
    pass


class SessionExpired(AppError):
    pass


class RateLimited(AppError):
    pass


class NetworkError(AppError):
    pass


class MediaUnavailable(AppError):
    pass


class DiskFullError(AppError):
    pass


class PermissionDeniedError(AppError):
    pass


class DependencyMissing(AppError):
    pass


class ChallengeRequired(AppError):
    pass


class CookieSourceError(AppError):
    pass


def _os_hint(exc: OSError) -> str:
    if exc.errno in (28, 122):  # ENOSPC / EDQUOT
        return "There is not enough free space on the target drive."
    if exc.errno in (13, 1):  # EACCES / EPERM
        return "The application does not have permission to write there."
    if exc.errno in (2, 20):  # ENOENT / ENOTDIR
        return "The destination folder does not exist or is misconfigured."
    return ""


def classify_error(exc: BaseException) -> AppError:
    """Convert an arbitrary exception into a user-safe AppError."""
    name = type(exc).__name__

    if isinstance(exc, AppError):
        return exc

    if isinstance(exc, OSError):
        hint = _os_hint(exc)
        if exc.errno in (28, 122):
            return DiskFullError("The disk is full while writing files.", hint=hint)
        if exc.errno in (13, 1):
            return PermissionDeniedError("Permission denied while writing files.", hint=hint)
        return NetworkError(f"Filesystem/I-O failure: {exc.strerror or exc}", hint=hint)

    msg = getattr(exc, "message", "") or getattr(exc, "args", (str(exc),))[0]
    text = str(msg).lower() if not isinstance(msg, str) else msg.lower()

    known_names = (
        "loginrequired", "challengerequired", "twofactorrequired",
        "usernotfound", "userlogngefails", "privateaccount",
        "pleaswaitfewminutes", "ratelimiterror", "clientthrottlederror",
        "clientconnectionerror", "clientincompletereaderror",
        "clientrequesttimeout", "clientunauthorizederror", "clientnotfounderror",
        "mediaunavailable", "badcredentials", "badpassword", "unknownerror",
        "feedbackrequired", "sentryblock",
    )
    if any(k in text for k in known_names) or any(k in name for k in known_names):
        pass  # fall through to precise mapping below

    import instagrapi.exceptions as igx
    if isinstance(exc, igx.UserNotFound):
        return ProfileNotFound("This Instagram profile could not be found.", hint="It may have been deleted, renamed or is temporarily unavailable.")
    if isinstance(exc, igx.PrivateAccount):
        return PrivateProfileUnauthorized(
            "This profile is private.", hint="Log in with an account that is allowed to view it.")
    if isinstance(exc, igx.LoginRequired):
        return SessionExpired("Your Instagram session is no longer valid.", hint="Re-authenticate in the Settings tab.")
    if isinstance(exc, (igx.TwoFactorRequired, igx.ChallengeRequired, igx.FeedbackRequired,
                        igx.SentryBlock, igx.BadPassword, igx.BadCredentials)):
        return AuthenticationError("Instagram rejected the authentication attempt.", hint="Check credentials and complete the security challenge in the Settings tab.")
    if isinstance(exc, (igx.PleaseWaitFewMinutes, igx.RateLimitError, igx.ClientThrottledError)):
        return RateLimited("Instagram is limiting requests.", hint="Wait a few minutes before retrying.")
    if isinstance(exc, (igx.ClientConnectionError, igx.ClientIncompleteReadError,
                        igx.ClientRequestTimeout)):
        return NetworkError("Network failure while contacting Instagram.", hint="Check your connection and retry.")
    if isinstance(exc, igx.ClientUnauthorizedError):
        return SessionExpired("Instagram rejected the session.", hint="Re-authenticate in the Settings tab.")
    if isinstance(exc, igx.MediaUnavailable):
        return MediaUnavailable("This media item is no longer available.")
    if isinstance(exc, (igx.ClientForbiddenError,)):
        return PrivateProfileUnauthorized("Instagram denied access to this content.")
    if isinstance(exc, (igx.ClientNotFoundError,)):
        return ProfileNotFound("The requested profile or media does not exist.")
    if isinstance(exc, igx.UnknownError):
        return NetworkError("Instagram returned an unexpected response.")

    logger.debug("Unmapped exception type=%s", name)
    return NetworkError(f"Unexpected error: {str(exc)[:300]}")


# Re-exported convenience re-raise helper.
def raise_classified(exc: BaseException) -> None:
    raise classify_error(exc) from exc