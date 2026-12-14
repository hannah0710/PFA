"""Which warehouse ships each order.

The rule: of the warehouses that hold enough of every SKU the order needs,
one → that one; several → the nearest to the recipient's state; none → left
for a person to decide. Stock is spent as orders are assigned (oldest order
first), so two orders can't both count on the last few pieces.
"""

import math
from dataclasses import dataclass
from typing import Optional

from pfa_tools.core.i18n import tr

#: Population-weighted-ish centre of each state (lat, lon).
STATE_POINTS: dict[str, tuple[float, float]] = {
    "AL": (32.8, -86.8), "AK": (61.4, -152.3), "AZ": (33.7, -111.4), "AR": (35.0, -92.4),
    "CA": (36.1, -119.7), "CO": (39.1, -105.3), "CT": (41.6, -72.8), "DE": (39.3, -75.5),
    "DC": (38.9, -77.0), "FL": (27.8, -81.7), "GA": (33.0, -83.6), "HI": (21.1, -157.5),
    "ID": (44.2, -114.5), "IL": (40.3, -89.0), "IN": (39.8, -86.3), "IA": (42.0, -93.2),
    "KS": (38.5, -96.7), "KY": (37.7, -84.7), "LA": (31.2, -91.9), "ME": (44.7, -69.4),
    "MD": (39.1, -76.8), "MA": (42.2, -71.5), "MI": (43.3, -84.5), "MN": (45.7, -93.9),
    "MS": (32.7, -89.7), "MO": (38.5, -92.3), "MT": (46.9, -110.5), "NE": (41.1, -98.3),
    "NV": (38.3, -117.1), "NH": (43.5, -71.6), "NJ": (40.3, -74.5), "NM": (34.8, -106.2),
    "NY": (42.2, -74.9), "NC": (35.6, -79.8), "ND": (47.5, -99.8), "OH": (40.4, -82.8),
    "OK": (35.6, -96.9), "OR": (44.6, -122.1), "PA": (40.6, -77.2), "RI": (41.7, -71.5),
    "SC": (33.9, -80.9), "SD": (44.3, -99.4), "TN": (35.7, -86.7), "TX": (31.1, -97.6),
    "UT": (40.2, -111.9), "VT": (44.0, -72.7), "VA": (37.8, -78.2), "WA": (47.4, -121.5),
    "WV": (38.5, -81.0), "WI": (44.3, -89.6), "WY": (42.8, -107.3), "PR": (18.2, -66.6),
}

_NAMES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL",
    "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA",
    "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY", "puerto rico": "PR",
}


def state_code(state: str) -> str:
    s = (state or "").strip()
    if s.upper() in STATE_POINTS:
        return s.upper()
    return _NAMES.get(s.lower(), "")


def miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


@dataclass
class Choice:
    warehouse: str
    note: str


def choose(
    need: dict[str, int],
    state: str,
    stock: dict[str, dict[str, float]],
    points: dict[str, tuple[float, float]],
) -> Choice:
    """need: retail SKU → pieces; stock: retail SKU → {warehouse: pieces}
    (spent in place when a warehouse is chosen)."""
    able = [
        w for w in points
        if need and all(stock.get(sku, {}).get(w, 0) >= qty for sku, qty in need.items())
    ]
    if not able:
        short = [
            f"{sku} " + "/".join(f"{w}:{int(stock.get(sku, {}).get(w, 0))}" for w in points)
            for sku, qty in need.items()
        ]
        return Choice("", tr("没有仓库有足够库存：", "No warehouse has enough stock: ") + "; ".join(short))
    if len(able) == 1:
        chosen, note = able[0], tr("只有这个仓有货", "Only this warehouse has stock")
    else:
        code = state_code(state)
        if code:
            chosen = min(able, key=lambda w: miles(points[w], STATE_POINTS[code]))
            note = tr(f"多仓有货，离 {code} 最近", f"Several have stock; nearest to {code}")
        else:
            chosen, note = able[0], tr(f"多仓有货，州「{state}」认不出，用第一个", f"Several have stock; state \"{state}\" unknown, took the first")
    for sku, qty in need.items():
        stock[sku][chosen] = stock[sku].get(chosen, 0) - qty
    return Choice(chosen, note)


def nearest(state: str, points: dict[str, tuple[float, float]]) -> Optional[str]:
    code = state_code(state)
    if not code:
        return None
    return min(points, key=lambda w: miles(points[w], STATE_POINTS[code]))
