"""Run sql/reports.sql on one ledger, save the CSVs and draw the dashboard."""
import csv
import re

from .pipeline import ROOT
from .world import TO_SGD

RAIL = {"sg_card": "Singapore cards", "paynow": "PayNow", "fpx": "FPX", "jp_card": "Japan cards"}
ACCOUNT = {"partner_clearing": "partner", "refund_clearing": "refunds",
           "dispute_clearing": "disputes", "payout_clearing": "payouts"}


def run_reports(con):
    """Returns {name: (columns, rows)}."""
    con.execute("CREATE TEMP TABLE IF NOT EXISTS fx_sgd (currency TEXT PRIMARY KEY, to_sgd REAL)")
    decimals = dict(con.execute("SELECT currency, decimals FROM currencies"))
    con.executemany("INSERT OR REPLACE INTO fx_sgd VALUES (?,?)",
                    [(c, r / 10 ** decimals[c]) for c, r in TO_SGD.items()])
    out = {}
    text = (ROOT / "sql/reports.sql").read_text(encoding="utf-8")
    for name, sql in re.findall(r"-- name: (\w+)\n(.*?;)", text, re.S):
        cur = con.execute(sql)
        out[name] = [c[0] for c in cur.description], cur.fetchall()
    return out


def save_csv(reports, folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name, (cols, rows) in reports.items():
        with open(folder / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows([cols, *rows])


def _bar(x, y, w, h, fill):
    return f'<rect x="{x}" y="{y}" width="{max(w, 1):.1f}" height="{h}" rx="2" fill="{fill}"/>'


def dashboard(reports, seed, day):
    rows = {n: [dict(zip(c, r)) for r in rs] for n, (c, rs) in reports.items()}
    k = rows["kpi_summary"][0]
    ink, soft, blue, grey = "#191919", "#666666", "#257de0", "#9c9c9c"
    text = lambda x, y, s, size=13, fill=ink, extra="": f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" {extra}>{s}</text>'
    bold, right = 'font-weight="600"', 'text-anchor="end"'
    nets = rows["net_vs_gross"][:6]
    h = max(196 + 46 * len(nets) + 60, 196 + 44 * len(rows["ageing"]) + 60)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 {h}" width="960" height="{h}" role="img" '
           'aria-label="Clearing account dashboard" font-family="system-ui, Segoe UI, sans-serif">',
           f'<rect width="960" height="{h}" fill="#ffffff"/>',
           text(24, 34, "Clearing accounts: what needs action", 19, ink, bold),
           text(24, 56, f"Synthetic ledger {seed}, {day}. All values in SGD equivalent.", 13, soft)]
    tiles = [("Open items", f"{k['open_items']:,}"), ("Waiting normally", f"{k['waiting_normally']:,}"),
             ("Need action", f"{k['need_action']:,}"), ("No cause found yet", f"{k['no_cause_found']:,}"),
             ("Value needing action", f"{k['need_action_sgd']:,.0f}")]
    for i, (label, value) in enumerate(tiles):
        x = 24 + i * 184
        out += [f'<rect x="{x}" y="74" width="172" height="66" rx="4" fill="#f4f4f5"/>',
                text(x + 12, 96, label, 12, soft), text(x + 12, 126, value, 22, ink, bold)]
    out += [text(24, 176, "Net balances hide the problem", 15, ink, bold),
            f'<rect x="272" y="166" width="10" height="10" fill="{blue}"/>', text(287, 176, "gross", 12, soft),
            f'<rect x="332" y="166" width="10" height="10" fill="{grey}"/>', text(347, 176, "net", 12, soft)]
    scale = 250 / max(r["gross_sgd"] for r in nets)
    for i, r in enumerate(nets):
        y = 196 + i * 46
        out += [text(180, y + 20, f"{RAIL[r['rail']]}, {ACCOUNT[r['account']]}", 13, ink, right),
                _bar(190, y, r["gross_sgd"] * scale, 14, blue), _bar(190, y + 16, r["net_sgd"] * scale, 14, grey),
                text(f"{196 + r['gross_sgd'] * scale:.1f}", y + 12, f"{r['gross_sgd']:,.0f}", 12),
                text(f"{196 + r['net_sgd'] * scale:.1f}", y + 28, f"{r['net_sgd']:,.0f}", 12, soft)]
    out.append(text(550, 176, "How late is it?", 15, ink, bold))
    ages = rows["ageing"]
    scale = 170 / max(r["gross_sgd"] for r in ages)
    for i, r in enumerate(ages):
        y, w = 196 + i * 44, r["gross_sgd"] * scale
        out += [text(640, y + 16, r["bucket"][3:], 13, ink, right), _bar(650, y, w, 22, blue),
                text(f"{656 + w:.1f}", y + 16, f"{r['gross_sgd']:,.0f} ({r['items']} items)", 12)]
    out += [text(24, h - 14, f"Fixed illustrative rates: MYR 1 = SGD {TO_SGD['MYR']}, JPY 1 = SGD {TO_SGD['JPY']}. "
                             "Net shows the size of the balance, without its sign.", 11, soft), "</svg>"]
    return "\n".join(out) + "\n"
