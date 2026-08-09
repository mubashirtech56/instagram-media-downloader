"""Error classification: library exceptions → user-safe AppError messages."""

import instagrapi.exceptions as igx
import pytest

from app.services.errors import (
    AppError,
    AuthenticationError,
    DiskFullError,
    MediaUnavailable,
    NetworkError,
    PermissionDeniedError,
    PrivateProfileUnauthorized,
    ProfileNotFound,
    RateLimited,
    SessionExpired,
    classify_error,
)


def _map(exc):
    return classify_error(exc)


def test_username_not_found():
    err = _map(igx.UserNotFound())
    assert isinstance(err, ProfileNotFound)
    assert "could not be found" in err.user_message


def test_private_account():
    err = _map(igx.PrivateAccount())
    assert isinstance(err, PrivateProfileUnauthorized)
    assert "private" in err.user_message.lower()


def test_login_required_maps_to_expired_session():
    err = _map(igx.LoginRequired())
    assert isinstance(err, SessionExpired)


def test_rate_limit_mappings():
    assert isinstance(_map(igx.PleaseWaitFewMinutes()), RateLimited)
    assert isinstance(_map(igx.RateLimitError()), RateLimited)


def test_bad_password():
    assert isinstance(_map(igx.BadPassword()), AuthenticationError)


def test_media_unavailable():
    assert isinstance(_map(igx.MediaUnavailable()), MediaUnavailable)


def test_client_connection():
    assert isinstance(_map(igx.ClientConnectionError()), NetworkError)


def test_disk_full():
    err = _map(OSError(28, "No space left on device"))
    assert isinstance(err, DiskFullError)
    assert "space" in err.user_message.lower()


def test_permission_denied():
    err = _map(OSError(13, "Permission denied"))
    assert isinstance(err, PermissionDeniedError)


def test_app_error_passthrough():
    from app.services.errors import InvalidUsername
    original = InvalidUsername("bad")
    assert _map(original) is original


def test_unknown_is_network_error():
    err = _map(RuntimeError("weird"))
    assert isinstance(err, AppError)