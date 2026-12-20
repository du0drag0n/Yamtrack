"""lemoncore reskin helpers: layout switch, old-show filter, Up Next artwork.

Kept in one module so upstream merges only touch small hooks elsewhere.
"""

import logging
from datetime import timedelta

from django.http import HttpResponseRedirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET

from app.models import MediaTypes, Sources

logger = logging.getLogger(__name__)

LAYOUTS = ("classic", "modern")
LAYOUT_COOKIE = "lc_layout"
STALE_SESSION_KEY = "lc_hide_stale"
STALE_AFTER = timedelta(days=365)


def layout_context(request):
    """Context processor: which reskin layout this browser asked for."""
    layout = request.COOKIES.get(LAYOUT_COOKIE)
    return {"lc_layout": layout if layout in LAYOUTS else "classic"}


@require_GET
def set_layout(request, layout):
    """Remember the chosen layout in a cookie and go back where we came from."""
    target = request.GET.get("next") or "/"
    if not url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        target = "/"
    response = HttpResponseRedirect(target)
    if layout in LAYOUTS:
        response.set_cookie(
            LAYOUT_COOKIE,
            layout,
            max_age=60 * 60 * 24 * 365 * 2,
            samesite="Lax",
            secure=request.is_secure(),
            httponly=True,
        )
    return response


def hide_stale_preference(request):
    """Read ?hide_stale=true|false into the session; default is to hide."""
    value = request.GET.get("hide_stale")
    if value in ("true", "false"):
        request.session[STALE_SESSION_KEY] = value == "true"
    return request.session.get(STALE_SESSION_KEY, True)


def is_stale(media, now=None):
    """True when nothing was watched for over a year (in-progress items only)."""
    last = (
        getattr(media, "progressed_at", None)
        or getattr(media, "start_date", None)
        or getattr(media, "created_at", None)
    )
    if last is None:
        return False
    now = now or timezone.now()
    return now - last > STALE_AFTER


def annotate_next_episodes(media_list):
    """Attach lc_next (still, title, number) for in-progress TMDB seasons.

    Season metadata is cached per season by the TMDB provider, so this is one
    lookup per season the first time and a cache read after that.
    Failures just leave lc_next unset; the card falls back to the poster.
    """
    from app.providers import services  # local import: avoid a cycle at startup

    for media in media_list:
        item = media.item
        if item.media_type != MediaTypes.SEASON.value or item.source != Sources.TMDB.value:
            continue
        number = (media.progress or 0) + 1
        try:
            season = services.get_media_metadata(
                MediaTypes.SEASON.value, item.media_id, item.source, [item.season_number]
            )
        except Exception:  # noqa: BLE001 - artwork is optional
            logger.debug("lc: no season metadata for %s s%s", item.media_id, item.season_number)
            continue
        for episode in season.get("episodes") or []:
            if episode.get("episode_number") == number:
                still = episode.get("still_path")
                media.lc_next = {
                    "number": number,
                    "title": episode.get("name") or "",
                    "still": f"https://image.tmdb.org/t/p/w500{still}" if still else None,
                    "air_date": episode.get("air_date"),
                }
                break


UPCOMING_DAYS = 45
UPCOMING_LIMIT = 12


def upcoming_releases(user, days=UPCOMING_DAYS, limit=UPCOMING_LIMIT):
    """Next release per tracked item over the coming weeks, soonest first.

    Uses the calendar's own event query, so it follows the same rules about
    which shows and statuses count. Each event gets ``lc_when`` (Today,
    Tomorrow, a weekday, or a short date) for the card label.
    """
    from events.models import Event  # noqa: PLC0415

    today = timezone.localdate()
    try:
        events = Event.objects.get_user_events(
            user, today, today + timedelta(days=days)
        )
    except Exception:  # noqa: BLE001
        logger.warning("lemoncore: could not load upcoming releases", exc_info=True)
        return []

    seen, out = set(), []
    for event in events:
        item = event.item
        is_episode = item.season_number is not None
        kind = MediaTypes.TV.value if is_episode else item.media_type
        key = (item.source, item.media_id, kind)
        if event.is_max_datetime or item.season_number == 0 or key in seen:
            continue
        seen.add(key)
        local = timezone.localtime(event.datetime)
        delta = (local.date() - today).days
        if delta <= 0:
            event.lc_when = "Today"
        elif delta == 1:
            event.lc_when = "Tomorrow"
        elif delta < 7:  # noqa: PLR2004
            event.lc_when = local.strftime("%A")
        else:
            event.lc_when = f"{local.day} {local.strftime('%b')}"
        event.lc_time = None if event.is_sentinel_time else local
        out.append(event)
        if len(out) >= limit:
            break
    return out
