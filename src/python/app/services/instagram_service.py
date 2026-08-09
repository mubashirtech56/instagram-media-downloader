"""High-level Instagram operations executed inside the worker thread.

The session manager owns the single instagrapi Client instance; services only
transform its results into plain data the UI can render. Private-profile
access is only attempted when a session exists, and every denial surfaces as
:class:`PrivateProfileUnauthorized` — nothing here attempts to bypass
Instagram access controls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import instagrapi

from app.auth.session_manager import SessionManager
from app.config.logging_setup import get_logger
from app.services.errors import (
    AppError,
    InvalidProfileURL,
    InvalidUsername,
    MediaUnavailable,
    NetworkError,
    PrivateProfileUnauthorized,
    ProfileNotFound,
    SessionExpired,
    classify_error,
)
from app.services.parse import extract_thumbnail_or_cover_url, media_ext_for, parse_username_or_url

logger = get_logger("services.instagram")

DEFAULT_MEDIA_CAP = 1000
# Hard safety ceiling so a giant profile never freezes the app or the worker.
MAX_MEDIA_CAP = 10000


@dataclass
class ProfileInfo:
    username: str
    pk: str = ""
    display_name: str = ""
    biography: str = ""
    followers: Optional[int] = None
    following: Optional[int] = None
    post_count: Optional[int] = None
    is_private: bool = False
    is_verified: bool = False
    external_url: str = ""
    profile_pic_url: str = ""
    can_view_private: bool = False

    def as_dict(self) -> dict:
        return {
            "username": self.username, "pk": self.pk,
            "display_name": self.display_name, "biography": self.biography,
            "followers": self.followers, "following": self.following,
            "post_count": self.post_count, "is_private": self.is_private,
            "is_verified": self.is_verified, "external_url": self.external_url,
            "profile_pic_url": self.profile_pic_url,
            "can_view_private": self.can_view_private,
        }


@dataclass
class MediaItem:
    media_id: str
    username: str
    media_type: int
    url: str
    thumbnail_url: str
    taken_at: Optional[datetime]
    ext: str = ".jpg"
    product_type: str = ""
    parent_id: str = ""
    like_count: Optional[int] = None
    comment_count: Optional[int] = None
    caption: str = ""
    seq: int = 0

    def as_dict(self) -> dict:
        return {
            "media_id": self.media_id, "username": self.username,
            "media_type": self.media_type, "url": self.url,
            "thumbnail_url": self.thumbnail_url,
            "taken_at": self.taken_at.isoformat() if self.taken_at else None,
            "ext": self.ext, "product_type": self.product_type,
            "parent_id": self.parent_id, "like_count": self.like_count,
            "comment_count": self.comment_count, "caption": self.caption,
            "seq": self.seq,
        }


@dataclass
class StoryItem:
    story_id: str
    username: str
    media_type: int
    url: str
    thumbnail_url: str
    taken_at: Optional[datetime]
    ext: str = ".jpg"

    def as_dict(self) -> dict:
        return {
            "story_id": self.story_id, "username": self.username,
            "media_type": self.media_type, "url": self.url,
            "thumbnail_url": self.thumbnail_url,
            "taken_at": self.taken_at.isoformat() if self.taken_at else None,
            "ext": self.ext,
        }


class InstagramService:
    def __init__(self, sessions: SessionManager):
        self._sessions = sessions

    @property
    def client(self) -> instagrapi.Client:
        return self._sessions.client

    @property
    def _authed(self) -> bool:
        return self._sessions.is_logged_in

    # ---- low-level guards -----------------------------------------------------
    def _require_any(self, username: str) -> ProfileInfo:
        try:
            user = self.client.user_info_by_username(username)
        except instagrapi.exceptions.UserNotFound:
            raise ProfileNotFound(
                "This Instagram profile could not be found.",
                hint="It may have been deleted, renamed or is temporarily unavailable.")
        except instagrapi.exceptions.LoginRequired:
            raise SessionExpired("Instagram requires a valid session for this action.",
                                 hint="Re-authenticate in Settings.")
        except Exception as exc:
            if isinstance(exc, (instagrapi.exceptions.ClientConnectionError,
                                instagrapi.exceptions.ClientRequestTimeout,
                                instagrapi.exceptions.ClientThrottledError,
                                instagrapi.exceptions.PleaseWaitFewMinutes)):
                raise classify_error(exc)
            raise classify_error(exc)
        return self._to_profile(user)

    def _to_profile(self, user) -> ProfileInfo:
        return ProfileInfo(
            username=user.username,
            pk=str(getattr(user, "pk", "") or ""),
            display_name=getattr(user, "full_name", "") or "",
            biography=getattr(user, "biography", "") or "",
            followers=_int_or_none(getattr(user, "followers", None)),
            following=_int_or_none(getattr(user, "following", None)),
            post_count=_int_or_none(getattr(user, "media_count", None)),
            is_private=bool(getattr(user, "is_private", False)),
            is_verified=bool(getattr(user, "is_verified", False)),
            external_url=getattr(user, "external_url", "") or "",
            profile_pic_url=getattr(user, "profile_pic_url", "") or "",
        )

    def _require_profile_access(self, username: str) -> ProfileInfo:
        profile = self._require_any(username)
        if not profile.is_private:
            profile.can_view_private = self._authed
            return profile
        if not self._authed:
            raise PrivateProfileUnauthorized(
                "This profile is private. ",
                hint="Log in with an account allowed to view it (Settings tab).")
        # Authenticated: private-only content is reachable only for profiles
        # the account genuinely follows / owns. instagrapi will reject others.
        try:
            # user_info_by_username already returned the profile; verify the
            # authenticated call below resolves media/stories without a denial.
            self.client.user_info(int(profile.pk))
        except instagrapi.exceptions.LoginRequired:
            raise SessionExpired("Instagram requires a valid session.",
                                 hint="Re-authenticate in Settings.")
        except instagrapi.exceptions.PrivateAccount:
            raise PrivateProfileUnauthorized(
                "This private profile is not accessible with the current account.",
                hint="Only profiles the authenticated account follows or owns "
                     "are accessible.")
        except Exception as exc:
            raise classify_error(exc)
        profile.can_view_private = True
        return profile

    # ---- public operations ----------------------------------------------------
    def fetch_profile(self, raw_value: str) -> dict:
        username = self._parse(raw_value)
        profile = self._require_any(username)
        if profile.is_private:
            profile = self._require_profile_access(profile.username)
        profile.profile_pic_url = _hd_profile_url(profile.profile_pic_url)
        return profile.as_dict()

    def fetch_media(self, raw_value: str, amount: Optional[int] = None) -> list[dict]:
        username = self._parse(raw_value)
        profile = self._require_profile_access(username)
        try:
            medias = self.client.user_medias(int(profile.pk), amount=self._cap(amount))
        except instagrapi.exceptions.UserNotFound:
            raise ProfileNotFound("Media unavailable for this profile.")
        except instagrapi.exceptions.PrivateAccount:
            raise PrivateProfileUnauthorized(
                "This private profile's posts are not accessible with the current account.",
                hint="Log in with an account that follows or owns it.")
        except instagrapi.exceptions.LoginRequired:
            raise SessionExpired("Instagram requires a valid session.",
                                 hint="Re-authenticate in Settings.")
        except Exception as exc:
            raise classify_error(exc)
        return [item.as_dict()
                for media in medias for item in self._media_to_items(media, username)]

    def fetch_stories(self, raw_value: str) -> list[dict]:
        username = self._parse(raw_value)
        profile = self._require_profile_access(username)
        try:
            stories = self.client.user_stories(int(profile.pk))
        except instagrapi.exceptions.PrivateAccount:
            raise PrivateProfileUnauthorized(
                "Stories for this private profile are not accessible with the current account.",
                hint="Log in with an account that follows or owns it.")
        except instagrapi.exceptions.LoginRequired:
            raise SessionExpired("Instagram requires a valid session.",
                                 hint="Re-authenticate in Settings.")
        except instagrapi.exceptions.StoryNotFound:
            return []
        except Exception as exc:
            raise classify_error(exc)
        items = []
        for story in stories:
            url, thumbnail, ext = self._deliverable(story)
            if not url:
                continue
            items.append(StoryItem(
                story_id=str(getattr(story, "pk", "")),
                username=username,
                media_type=int(getattr(story, "media_type", 1)),
                url=url,
                thumbnail_url=thumbnail,
                taken_at=getattr(story, "taken_at", None),
                ext=ext,
            ))
        items.sort(key=lambda s: (s.taken_at or datetime.min), reverse=True)
        return [item.as_dict() for item in items]

    def fetch_profile_picture(self, raw_value: str) -> dict:
        return self.fetch_profile(raw_value)

    # ---- mappers ---------------------------------------------------------------
    def _media_to_items(self, media, username: str) -> list[MediaItem]:
        media_id = str(getattr(media, "pk", ""))
        taken_at = getattr(media, "taken_at", None)
        media_type = int(getattr(media, "media_type", 1))
        product_type = getattr(media, "product_type", "") or ""
        caption = getattr(media, "caption_text", "") or ""
        like_count = _int_or_none(getattr(media, "like_count", None))
        comment_count = _int_or_none(getattr(media, "comment_count", None))
        thumb = _as_url_str(getattr(media, "thumbnail_url", ""))
        if media_type == 8:  # carousel / album
            resources = getattr(media, "resources", None) or []
            out = []
            for idx, res in enumerate(resources):
                r_type = int(getattr(res, "media_type", 1))
                r_url, r_thumb, r_ext = self._deliverable(res, default=thumb)
                item_id = f"{media_id}_{idx}"
                out.append(MediaItem(
                    media_id=item_id, username=username, media_type=r_type,
                    url=r_url, thumbnail_url=r_thumb or thumb,
                    taken_at=taken_at, ext=r_ext, product_type=product_type,
                    parent_id=media_id, caption=caption,
                    like_count=like_count, comment_count=comment_count))
            return out
        url, real_thumb, ext = self._deliverable(media, default=thumb)
        if not url:
            return []
        return [MediaItem(
            media_id=media_id, username=username, media_type=media_type,
            url=url,
            thumbnail_url=real_thumb or extract_thumbnail_or_cover_url(
                thumb, getattr(media, "video_url", ""),
                getattr(media, "image_versions2", None),
                getattr(media, "resources", None), media_type),
            taken_at=taken_at, ext=ext, product_type=product_type,
            caption=caption, like_count=like_count, comment_count=comment_count)]

    def _deliverable(self, obj, default: str = "") -> tuple[str, str, str]:
        """Return (download_url, thumbnail_url, extension) or ('', default, ext).

        instagrapi may hand back its own HttpUrl objects; everything is coerced
        to plain strings here so callers and the downloader never see non-str.
        """
        media_type = int(getattr(obj, "media_type", 1))
        video_url = _as_url_str(getattr(obj, "video_url", ""))
        thumb = _as_url_str(getattr(obj, "thumbnail_url", "")) or _as_url_str(default)
        image_url = ""
        image_versions = getattr(obj, "image_versions2", None)
        if image_versions is not None:
            candidates = getattr(image_versions, "candidates", None)
            if candidates:
                candidate = candidates[0]
                candidate_url = candidate.get("url", "") if isinstance(candidate, dict) else getattr(candidate, "url", "")
                image_url = _as_url_str(candidate_url)
        if not image_url and thumb:
            image_url = thumb
        if media_type == 2:
            url = video_url or thumb
        else:
            url = image_url or thumb or video_url
        if not url:
            return "", thumb, ".jpg"
        hit = 2 if (media_type == 2 and video_url) else 1
        ext = media_ext_for(hit, video_url, url)
        return url, thumb or url, ext

    @staticmethod
    def _parse(raw_value: str) -> str:
        try:
            return parse_username_or_url(raw_value)
        except (InvalidUsername, InvalidProfileURL):
            raise InvalidUsername("Enter a valid Instagram username or profile URL.",
                                  hint="Example: photographer or https://instagram.com/photographer")

    @staticmethod
    def _cap(amount: Optional[int]) -> Optional[int]:
        if amount is None:
            return DEFAULT_MEDIA_CAP
        return min(max(1, int(amount)), MAX_MEDIA_CAP)


def _int_or_none(value) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_url_str(value) -> str:
    """Coerce instagrapi HttpUrl objects (and everything else) to a plain str."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        text = str(value)
    except Exception:
        return ""
    return text


def _hd_profile_url(url: str) -> str:
    """Upgrade a profile-picture URL to the larger publicly-signed size.

    Instagram CDN URLs carry the rendered size as ``/sNNNxNNN/``; asking for
    ``s1080x1080`` is a documented public URL convention — not a bypass.
    """
    if not url:
        return ""
    import re
    return re.sub(r"/s\d+x\d+/", "/s1080x1080/", str(url), count=1)