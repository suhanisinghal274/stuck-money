"""One static SVG, written by hand so the project needs no plotting library."""
from html import escape

from .world import DECIMALS, TO_SGD

LABEL = {"missing_partner_file": "Partner file never arrived", "duplicate_posting": "File posted twice",
         "missing_ledger_event": "Event missing from ledger", "wrong_business": "Booked to wrong business",
         "currency_scale": "JPY divided by 100", "fee_change": "Partner fee changed",
         "payout_total_wrong": "Payout total wrong", "wrong_reference": "Reference mangled",
         "unexplained": "No SQL rule explains it"}


def stuck_money(con, seed):
    rows = {}
    for cause, ccy, amt, n in con.execute(
            """SELECT cause, currency, SUM(ABS(balance_minor)), COUNT(*) FROM classified
               WHERE cause NOT IN ('in_flight','holiday_delay') GROUP BY 1,2"""):
        v = rows.setdefault(cause, [0, 0])
        v[0] += amt / 10 ** DECIMALS[ccy] * TO_SGD[ccy]
        v[1] += n
    rows = sorted(rows.items(), key=lambda r: (r[0] == "unexplained", -r[1][0]))
    day = con.execute("SELECT day FROM as_of").fetchone()[0]
    top, x0, width, step = 78, 220, 360, 34
    scale = width / max(v[0] for _, v in rows)
    h = top + step * len(rows) + 34
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {h}" width="760" height="{h}" role="img" '
           f'aria-label="Stuck money by cause" font-family="system-ui, Segoe UI, sans-serif">',
           f'<rect width="760" height="{h}" fill="#ffffff"/>',
           '<text x="20" y="30" font-size="17" font-weight="600" fill="#191919">Where is the money stuck?</text>',
           f'<text x="20" y="52" font-size="13" fill="#666666">Test ledger {seed}, {day}. Open balances by cause, '
           'SGD equivalent. Normal waiting is left out.</text>']
    for i, (cause, (v, n)) in enumerate(rows):
        y, w = top + i * step, max(v * scale, 2)
        r = min(4, w / 2)
        fill = "#9c9c9c" if cause == "unexplained" else "#257de0"
        out += [f'<text x="{x0 - 10}" y="{y + 14}" font-size="13" text-anchor="end" fill="#191919">{escape(LABEL[cause])}</text>',
                f'<path d="M{x0},{y} h{w - r:.1f} a{r:.1f},{r:.1f} 0 0 1 {r:.1f},{r:.1f} v{20 - 2 * r:.1f} '
                f'a{r:.1f},{r:.1f} 0 0 1 -{r:.1f},{r:.1f} h-{w - r:.1f} z" fill="{fill}"/>',
                f'<text x="{x0 + w + 8:.1f}" y="{y + 14}" font-size="13" fill="#191919">{v:,.0f} '
                f'<tspan fill="#666666">({n} item{"s" * (n != 1)})</tspan></text>']
    out += [f'<line x1="{x0}" x2="{x0}" y1="{top - 6}" y2="{h - 40}" stroke="#666666"/>',
            f'<text x="20" y="{h - 12}" font-size="11" fill="#666666">Synthetic data. Fixed illustrative rates: '
            f'MYR 1 = SGD {TO_SGD["MYR"]}, JPY 1 = SGD {TO_SGD["JPY"]}.</text>', "</svg>"]
    return "\n".join(out) + "\n"
