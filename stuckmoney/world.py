"""Fixed facts: rails, timings, holidays and merchants. Sources are in docs/ASSUMPTIONS.md."""
from datetime import date, timedelta

DECIMALS = {"SGD": 2, "MYR": 2, "JPY": 0}
# Illustrative rates, used only to add three currencies into one headline number.
TO_SGD = {"SGD": 1.0, "MYR": 0.30, "JPY": 0.0085}

# rail: currency, country, disputes?, partner fee bps, merchant fee bps,
#       (days, day type) until funds are available to the merchant
RAILS = {
    "sg_card": ("SGD", "SG", 1, 150, 300, (7, "calendar")),
    "paynow":  ("SGD", "SG", 0, 30, 100, (1, "business")),
    "fpx":     ("MYR", "MY", 0, 50, 200, (5, "business")),
    "jp_card": ("JPY", "JP", 1, 150, 300, (4, "business")),
}
SLA = {  # how long each clearing account may stay open
    "partner_clearing": {"sg_card": (2, "business"), "paynow": (1, "business"),
                         "fpx": (1, "business"), "jp_card": (3, "business")},
    "refund_clearing": {"sg_card": (5, "business"), "paynow": (1, "calendar"),
                        "fpx": (14, "calendar"), "jp_card": (5, "business")},
    "dispute_clearing": {"sg_card": (2, "business"), "jp_card": (3, "business")},
    "payout_clearing": {r: (1, "business") for r in RAILS},
}
HOLIDAYS = {
    "SG": {"2026-11-09": "Deepavali (observed)", "2026-12-25": "Christmas Day"},
    "MY": {"2026-11-09": "Deepavali (observed, Kuala Lumpur)", "2026-12-25": "Christmas Day"},
    "JP": {"2026-09-21": "Respect for the Aged Day", "2026-09-23": "Autumnal Equinox Day",
           "2026-10-12": "Sports Day", "2026-11-03": "Culture Day",
           "2026-11-23": "Labour Thanksgiving Day"},
}
MERCHANTS = [
    ("biz_sg1", "Kopi Lane", "SG"), ("biz_sg2", "Merlion Books", "SG"),
    ("biz_sg3", "Tanjong Fitness", "SG"), ("biz_sg4", "Orchid Home", "SG"),
    ("biz_my1", "Penang Prints", "MY"), ("biz_my2", "Klang Cycles", "MY"),
    ("biz_my3", "Batik Studio", "MY"),
    ("biz_jp1", "Asakusa Ceramics", "JP"), ("biz_jp2", "Umi Outdoor", "JP"),
    ("biz_jp3", "Kanda Stationery", "JP"),
]
PRICES = {"SGD": [590, 1290, 2990, 4500, 8800, 12900, 24900],
          "MYR": [1500, 3990, 7900, 12000, 25900, 49900],
          "JPY": [500, 1200, 2980, 5400, 9800, 19800]}


def is_business(country, d, holidays=True):
    return d.weekday() < 5 and not (holidays and d.isoformat() in HOLIDAYS[country])


def add_days(country, d, n, day_type, holidays=True):
    """T+n. A business-day clock that starts on a closed day starts on the next open one."""
    if day_type == "calendar":
        return d + timedelta(days=n)
    while not is_business(country, d, holidays):
        d += timedelta(days=1)
    while n:
        d += timedelta(days=1)
        n -= is_business(country, d, holidays)
    return d


def bps(amount, rate):
    return (amount * rate + 5000) // 10000


D = date.fromisoformat
