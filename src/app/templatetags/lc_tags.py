"""Small template helpers for the lemoncore reskin."""

from django import template

register = template.Library()


@register.filter
def lc_sub(value, arg):
    """Return value - arg as an int, or "" when either side isn't a number."""
    try:
        return int(value) - int(arg)
    except (TypeError, ValueError):
        return ""


@register.filter
def lc_pct(value, total):
    """Return value / total as a whole percentage clamped to 0-100, or 0."""
    try:
        total = float(total)
        if total <= 0:
            return 0
        return max(0, min(100, round(float(value) / total * 100)))
    except (TypeError, ValueError):
        return 0
