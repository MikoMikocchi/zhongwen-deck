"""Small constructors for roadmap content blocks (tuples consumed by guide.render_blocks)."""

from __future__ import annotations


def box(t, **o):
    return ("box", t, o)


def dark(t, **o):
    return ("box", t, {**o, "variant": "dark"})


def pill(t, **o):
    return ("box", t, {**o, "variant": "pill"})


def warn(t, **o):
    return ("box", t, {**o, "variant": "warn"})


def head(t, **o):
    return ("head", t, o)


def note(t, **o):
    return ("note", t, o)


def space(h):
    return ("space", h)


def img(i, h=104, **o):
    return ("img", {"id": i}, {"h": h, **o})


def flow(steps, loop=False, **o):
    return ("flow", {"steps": steps, "loop": loop}, o)


def donut(segments, center=None, center_sub=None, size=136, legend=True):
    return ("donut", {"segments": segments, "center": center, "center_sub": center_sub,
                      "legend": legend}, {"size": size})


def donut3(jp, kr, zh, center, sub, size=132):
    return donut([("японский", jp, "#d0675a"), ("корейский", kr, "#4f86d0"),
                  ("китайский", zh, "#d6a520")], center, sub, size=size)


def glist(title, items, **o):
    return ("group", {"title": title, "items": items, "variant": "list", **o}, {})


def gpills(title, items, **o):
    return ("group", {"title": title, "items": items, "variant": "pills", **o}, {})


def gtext(title, items, **o):
    return ("group", {"title": title, "items": items, "variant": "text", **o}, {})


def gsteps(title, items, **o):
    return ("group", {"title": title, "items": items, "variant": "steps", **o}, {})


def gkv(title, rows, **o):
    return ("group", {"title": title, "items": rows, "variant": "kv", **o}, {})


def gtable(headers, rows, widths=None, **o):
    return ("table", {"headers": headers, "rows": rows,
                      "widths": widths or [1] * len(headers), **o}, {})
