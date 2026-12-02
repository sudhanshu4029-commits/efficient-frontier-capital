"""Views → Black–Litterman inputs."""

from efc.portfolio.black_litterman import ViewSpec
from efc.views.schema import View


def to_viewspec(v: View) -> ViewSpec:
    return ViewSpec(kind=v.kind, long=v.long, short=v.short, q=v.q, confidence=v.confidence)
