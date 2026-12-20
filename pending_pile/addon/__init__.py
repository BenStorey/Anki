#!/usr/bin/env python3
"""Pending Pile — Anki add-on.

Records the number of pending review cards (limits ignored) at the
start of each Anki day, gap-fills missed days exactly, shows a
yesterday-diff banner on the deck browser, and adds a deck-by-deck
history chart to the stats screen.

Read-only: never modifies the collection. All hooks are wrapped in
try/except; failures go to pending-pile.log next to this file.
"""

from __future__ import annotations

import csv
import datetime
import json
import math
import os
import re
import sqlite3
import sys
import traceback

from aqt import gui_hooks, mw

# ---------------------------------------------------------------- paths

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(ADDON_DIR, "pending-pile.log")
CONFIG_PATH = os.path.join(ADDON_DIR, "config.json")

sys.path.insert(0, ADDON_DIR)
import recon  # noqa: E402


def log(msg: str) -> None:
    try:
        with open(LOG_PATH, "a") as f:
            f.write(f"{datetime.datetime.now().isoformat()} {msg}\n")
    except Exception:
        pass


def load_config() -> dict:
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f)
    except Exception:
        return {"banner_enabled": True, "chart_decks": [], "csv_path": ""}


CONFIG = load_config()


def csv_path() -> str:
    """CSV lives next to the collection by default."""
    p = CONFIG.get("csv_path")
    if p:
        return p
    try:
        base = mw.col.path
        if base:
            return os.path.join(os.path.dirname(base), "pending-pile.csv")
    except Exception:
        pass
    return os.path.join(ADDON_DIR, "pending-pile.csv")


CSV_SCHEMA = ["date", "deck", "pending_review", "pending_learning",
              "pending_new", "source"]


# ----------------------------------------------------------- collection db

def readonly_db() -> sqlite3.Connection | None:
    """Read-only connection to the same collection file Anki has open.

    Safe: SQLite allows multiple readers; we never write.
    """
    try:
        path = mw.col.path
        uri = f"file:{path}?mode=ro&immutable=0"
        return sqlite3.connect(uri, uri=True)
    except Exception:
        log("readonly_db failed:\n" + traceback.format_exc())
        return None


# -------------------------------------------------------------- CSV I/O

def read_csv(path: str) -> list[dict]:
    try:
        with open(path, newline="") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []
    except Exception:
        log("read_csv failed:\n" + traceback.format_exc())
        return []


def append_csv(path: str, rows: list[dict]) -> None:
    try:
        exists = os.path.exists(path)
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=CSV_SCHEMA)
            if not exists:
                w.writeheader()
            w.writerows(rows)
    except Exception:
        log("append_csv failed:\n" + traceback.format_exc())


# -------------------------------------------------------------- snapshot

def learning_new_counts(db: sqlite3.Connection) -> tuple[int, int]:
    """Pending day-learning and new card counts (logged as extra cols)."""
    N = recon.current_day(db)
    lrn = db.execute(
        "SELECT COUNT(*) FROM cards WHERE type=3 AND queue>=0 AND due<=?",
        (N,),
    ).fetchone()[0]
    new = db.execute(
        "SELECT COUNT(*) FROM cards WHERE type=0 AND queue>=0"
    ).fetchone()[0]
    return lrn, new


def _anki_today_date(db: sqlite3.Connection) -> str:
    """Date label of the current ANKI day (crt-based rollover), not the wall date.

    Anki rolls over at the collection's crt-based boundary (03:00 HKT here),
    not at midnight: opening Anki at 00:24 is still the previous Anki day.
    Using date.today() filed that day's count under the new calendar date —
    the 2026-12-19 row read 220 when day 5167 actually started at 337 (Ben
    caught it: "I was closer to 300").
    """
    return recon.day_date(db, recon.current_day(db))


def write_today_snapshot() -> None:
    """Append the current Anki day's start-of-day pending rows (once per day).

    The value is the revlog reconstruction of the START of that Anki day (not
    a live read): a live read at desktop-open time undercounts whenever the
    phone has already been reviewed (or before the rollover). Falls back to
    the live count if reconstruction fails.
    """
    path = csv_path()
    rows = read_csv(path)
    db = readonly_db()
    if db is None:
        return
    try:
        N = recon.current_day(db)
        today_date = recon.day_date(db, N)
        if any(r["date"] == today_date for r in rows):
            return  # already snapshotted this Anki day
        last_date = rows[-1]["date"] if rows else None
        counts: dict[str, int] = {}
        source = "recon"
        try:
            counts = dict(recon.reconstruct_series(db, N, N).get(N, {}))
        except Exception:
            log("reconstruct failed:\n" + traceback.format_exc())
        if not counts:
            counts = recon.live_pending(db)  # per-deck incl 'ALL'
            source = "live"
        lrn, new = learning_new_counts(db)
        new_rows = []
        for deck, cnt in sorted(counts.items()):
            new_rows.append({
                "date": today_date,
                "deck": deck,
                "pending_review": cnt,
                "pending_learning": lrn if deck == "ALL" else "",
                "pending_new": new if deck == "ALL" else "",
                "source": source,
            })
        append_csv(path, new_rows)
        log(f"snapshot {today_date}: ALL={counts.get('ALL')} ({source})")
        _gapfill(last_date, today_date, db, path)
    finally:
        db.close()


def _date_day_exact(db: sqlite3.Connection, date_str: str) -> int:
    """Inverse of recon.day_date (the date on which an Anki day starts).

    recon.date_day() is not the exact inverse: with a 03:00 boundary
    date_day('2026-12-19') returns 5166 while day_date(5167) == '2026-12-19'.
    Walk to the N whose day_date matches.
    """
    n = recon.date_day(db, date_str)
    for cand in (n, n - 1, n + 1, n + 2, n - 2):
        if recon.day_date(db, cand) == date_str:
            return cand
    return n


def _gapfill(last_date: str | None, today_date: str,
             db: sqlite3.Connection, path: str) -> None:
    """Fill days between the last snapshot and today exactly.

    On no-open days R=0, so the reconstruction is pure revlog math via
    recon.reconstruct_series (start-of-day per-deck counts).
    If a gapfilled day disagrees with what the anchors pin, the next
    live snapshot self-corrects (live wins on overlap when merged).
    """
    if not last_date:
        return
    try:
        N_last = _date_day_exact(db, last_date)
        N_today = _date_day_exact(db, today_date)
    except Exception:
        log("gapfill date parse failed:\n" + traceback.format_exc())
        return
    if N_today - N_last <= 1:
        return  # no gap
    try:
        series = recon.reconstruct_series(db, N_last + 1, N_today - 1)
        lrn, new = learning_new_counts(db)
        new_rows = []
        for N, counts in sorted(series.items()):
            date = recon.day_date(db, N)
            for deck in sorted(counts):
                new_rows.append({
                    "date": date,
                    "deck": deck,
                    "pending_review": counts[deck],
                    "pending_learning": lrn if deck == "ALL" else "",
                    "pending_new": new if deck == "ALL" else "",
                    "source": "gapfill",
                })
        append_csv(path, new_rows)
        log(f"gapfilled {len(new_rows)} rows "
            f"({N_last + 1}..{N_today - 1})")
    except Exception:
        log("gapfill failed:\n" + traceback.format_exc())


# ------------------------------------------------------------- hooks

def on_collection_did_load(_col) -> None:
    try:
        write_today_snapshot()
    except Exception:
        log("on_collection_did_load failed:\n" + traceback.format_exc())


def on_sync_did_finish() -> None:
    try:
        write_today_snapshot()
    except Exception:
        log("on_sync_did_finish failed:\n" + traceback.format_exc())


def _anki_today_iso() -> str:
    """Today's date as the current Anki day (not the wall date)."""
    db = readonly_db()
    if db is None:
        return datetime.date.today().isoformat()
    try:
        return _anki_today_date(db)
    finally:
        db.close()


def _latest_before_today(rows: list[dict]) -> dict | None:
    today = _anki_today_iso()
    for r in reversed(rows):
        if r["deck"] == "ALL" and r["date"] != today:
            return r
    return None


def _today_all(rows: list[dict]) -> dict | None:
    today = _anki_today_iso()
    for r in reversed(rows):
        if r["deck"] == "ALL" and r["date"] == today:
            return r
    return None


def on_deck_browser_will_render_content(_deck_browser, content) -> None:
    try:
        if not CONFIG.get("banner_enabled", True):
            return
        rows = read_csv(csv_path())
        today_row = _today_all(rows)
        if today_row is None:
            return
        n = int(today_row["pending_review"])
        y = _latest_before_today(rows)
        if y is None:
            banner = f"Pending pile: <b>{n:,}</b> review cards"
        else:
            diff = n - int(y["pending_review"])
            base = int(y["pending_review"])
            pct = (diff / base * 100) if base else 0
            # reduction is the goal: pile grew -> red, shrank -> green
            if diff > 0:
                color = "#c0392b"
                arrow = "\u25b2"
            elif diff < 0:
                color = "#27ae60"
                arrow = "\u25bc"
            else:
                color = "#7f8c8d"
                arrow = "\u25cf"
            banner = (
                f"Pending pile: <b>{n:,}</b> review cards"
                f" &nbsp;<span style=\"color:{color};\">"
                f"{arrow} {abs(diff):,} ({abs(pct):.1f}%)</span>"
            )
        content.stats += (
            f'<div style="text-align:center;font-size:1.1em;'
            f'margin:0.4em 0;">{banner}</div>'
        )
    except Exception:
        log("banner failed:\n" + traceback.format_exc())


# --------------------------------------------------------- stats chart

def _nice_ticks(ymax: float) -> list[float]:
    """d3-style 'nice' ticks for the y axis (0..ymax)."""
    if ymax <= 0:
        return [0.0]
    step = 10 ** math.floor(math.log10(ymax / 4))
    for c in (1, 2, 2.5, 5, 10):
        if c * step >= ymax / 4:
            step *= c
            break
    top = math.ceil(ymax / step) * step
    return [i * step for i in range(int(round(top / step)) + 1)]


def _month_labels(dates: list[str]) -> list[tuple[str, str]]:
    """First occurrence of each month: (iso-date, 'Jan 2025')."""
    out, seen = [], set()
    for d in dates:
        y, m = d[:4], d[5:7]
        if (y, m) in seen:
            continue
        seen.add((y, m))
        try:
            dt = datetime.date(int(y), int(m), 1)
            out.append((d, dt.strftime("%b %Y")))
        except ValueError:
            continue
    return out


def build_svg(series: dict[str, list[tuple[str, int]]], key: str = "") -> str:
    """Anki-native-styled SVG: one line per top-level deck + bold ALL line.

    Mimics the sveltekit graphs: nice y ticks, monthly date ticks, d3
    tick typography (10px, 50% opacity), Anki design-token colors, and
    a native-style hover tooltip (guide line + per-deck table).
    `key` suffixes every DOM id and JS global, so several range-filtered
    copies of the chart can coexist on one page (range selector).
    """
    sig = ("_" + key) if key else ""
    if not series:
        return "<p>No pending-pile history yet.</p>"
    dates = sorted({d for pts in series.values() for d, _ in pts})
    if len(dates) < 2:
        return "<p>Not enough history yet.</p>"
    W, H = 1100, 420
    x0, x1 = 60, W - 140
    y0, y1 = H - 40, 20
    ymax = max(v for pts in series.values() for _, v in pts) or 1
    ticks = _nice_ticks(ymax)
    ytop = ticks[-1] if ticks else ymax
    di = {d: i for i, d in enumerate(dates)}

    def xy(d: str, v: int) -> tuple[float, float]:
        x = x0 + (x1 - x0) * di[d] / (len(dates) - 1)
        y = y0 - (y0 - y1) * v / ytop
        return x, y

    # Anki design tokens (_aqt.colors) for series; chrome uses CSS vars
    # so it follows the light/dark theme like native graphs.
    series_colors = [
        "#3b82f6",  # STATE_NEW
        "#16a34a",  # STATE_REVIEW
        "#6366f1",  # STATE_MARKED
        "#dc2626",  # STATE_LEARN
        "#f59e0b",  # STATE_BURIED
        "#facc15",  # STATE_SUSPENDED
        "#60a5fa",  # ACCENT_CARD
        "#22c55e",  # ACCENT_NOTE
        "#ef4444",  # ACCENT_DANGER
    ]
    parts = [f'<svg viewBox="0 0 {W} {H}" width="100%" '
             f'style="color:var(--fg)" '
             f'xmlns="http://www.w3.org/2000/svg">']

    # y gridlines + tick labels (native look: 10px, 50% opacity)
    for v in ticks:
        y = y0 - (y0 - y1) * v / ytop
        parts.append(f'<line x1="{x0}" y1="{y:.1f}" x2="{x1}" y2="{y:.1f}" '
                     f'stroke="currentColor" stroke-opacity="0.1" '
                     f'stroke-width="1"/>')
        parts.append(f'<text x="{x0 - 6}" y="{y + 3:.1f}" font-size="10" '
                     f'text-anchor="end" fill="currentColor" '
                     f'opacity="0.5">{v:,.0f}</text>')

    # x date ticks: first, last, and evenly spaced months (deduped,
    # collision-avoided)
    ml = _month_labels(dates)
    xt = [dates[0]] + [d for d, _ in ml] + [dates[-1]]
    seen = set()
    xt = [d for d in xt if not (d in seen or seen.add(d))]
    spaced = []
    last_x = -1e9
    for d in xt:
        x = x0 + (x1 - x0) * di[d] / (len(dates) - 1)
        if x - last_x >= 90:
            spaced.append((d, x))
            last_x = x
    for d, x in spaced:
        lab = next((ll for dd, ll in ml if dd == d), d)
        parts.append(f'<line x1="{x:.1f}" y1="{y0}" x2="{x:.1f}" y2="{y0 + 4}" '
                     f'stroke="currentColor" stroke-opacity="0.3" '
                     f'stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="{H - 22}" font-size="10" '
                     f'text-anchor="middle" fill="currentColor" '
                     f'opacity="0.5">{lab}</text>')

    # per-deck series, largest max first; merge everything beyond the
    # top NAMED_LINES decks into a single "Other" line so right-edge
    # labels never squash together (the tooltip still lists every deck).
    NAMED_LINES = 2
    items = [(k, v) for k, v in series.items() if k != "ALL"]
    items.sort(key=lambda kv: -max(p[1] for p in kv[1]))
    named = items[:NAMED_LINES]
    rest = items[NAMED_LINES:]
    if rest:
        dates_set = set(dates)
        merged: dict[str, int] = {}
        for _, pts in rest:
            for d, v in pts:
                if d in dates_set:
                    merged[d] = merged.get(d, 0) + v
        other_pts = sorted(merged.items())
        other_series = [("Other", other_pts)]
    else:
        other_series = []
    lines_to_draw = named + other_series
    for i, (deck, pts) in enumerate(lines_to_draw):
        color = series_colors[i % len(series_colors)]
        pl = " ".join(f"{xy(d, v)[0]:.1f},{xy(d, v)[1]:.1f}" for d, v in pts)
        last_d, last_v = pts[-1]
        lx, ly = xy(last_d, last_v)
        parts.append(f'<polyline points="{pl}" fill="none" '
                     f'stroke="{color}" stroke-width="1.4" opacity="0.85"/>')
        parts.append(f'<text x="{lx + 5}" y="{ly + 4:.1f}" font-size="11" '
                     f'fill="{color}">{deck}</text>')

    # ALL line, bold, on top
    pts = series["ALL"]
    pl = " ".join(f"{xy(d, v)[0]:.1f},{xy(d, v)[1]:.1f}" for d, v in pts)
    parts.append(f'<polyline points="{pl}" fill="none" '
                 f'stroke="currentColor" stroke-width="2.6"/>')
    last_d, last_v = pts[-1]
    lx, ly = xy(last_d, last_v)
    parts.append(f'<text x="{lx + 5}" y="{ly + 4:.1f}" font-size="12" '
                 f'font-weight="bold" fill="currentColor">{last_v:,}</text>')

    # hover interactivity: per-date hit rects + guide line + a tooltip
    # styled exactly like Anki's native one (padding 15px, radius 5px,
    # canvas-overlay bg, 0 2px 8px shadow). The tooltip div is a sibling
    # of the svg inside a relatively-positioned wrapper so it can't be
    # clipped by the svg viewport.
    order = ["ALL"] + [k for k, _ in lines_to_draw]
    other_members = [k for k, _ in rest]
    tooltip_rows = {}
    for d in dates:
        row = []
        for deck in order:
            if deck == "Other":
                # Other total followed by its member decks (detail)
                tot = sum(dict(series[k]).get(d, 0) for k in other_members)
                if tot:
                    row.append(["Other (total)", tot])
                for k in other_members:
                    dv = dict(series[k])
                    if d in dv and dv[d]:
                        row.append(["   " + k, dv[d]])
            else:
                dv = dict(series[deck])
                if d in dv:
                    row.append([deck, dv[d]])
        tooltip_rows[d] = row
    col_w = (x1 - x0) / max(len(dates) - 1, 1)
    parts.append(f'<line id="pp-guide{sig}" x1="{x0}" y1="{y1}" x2="{x0}" '
                 f'y2="{y0}" stroke="currentColor" stroke-opacity="0.35" '
                 f'stroke-width="1" visibility="hidden"/>')
    for i, d in enumerate(dates):
        cx = x0 + (x1 - x0) * i / (len(dates) - 1)
        hx0 = x0 + (x1 - x0) * (i - 0.5) / (len(dates) - 1)
        parts.append(
            f'<rect x="{hx0:.1f}" y="{y1}" width="{col_w:.1f}" '
            f'height="{y0 - y1}" fill="none" pointer-events="all" '
            f'data-date="{d}" '
            f'onmouseover="pp_hover{sig}(this,{cx:.1f})" '
            f'onmouseout="pp_out{sig}(this)" '
            f'/>')
    parts.append("</svg>")
    data_json = json.dumps(tooltip_rows).replace("</", "<\\/")
    tip = (
        f'<div id="pp-tip{sig}" style="position:absolute;display:none;'
        'white-space:nowrap;padding:15px;border-radius:5px;'
        'font-family:inherit;font-size:15px;color:var(--fg);'
        'background:var(--canvas-overlay);box-shadow:0 2px 8px #00000026;'
        'pointer-events:none;z-index:1000;">'
        f'<div id="pp-tip-date{sig}" style="font-weight:bold;margin-bottom:6px;">'
        "</div>"
        f'<table id="pp-tip-table{sig}" style="border-spacing:1em 0;font-size:13px;">'
        "</table></div>"
    )
    script = (
        "<script>"
        f"window._ppData{sig}=" + data_json + ";"
        f"function pp_hover{sig}(r,cx){{"
        "var wrap=r.ownerSVGElement.parentNode,"
        f'g=wrap.querySelector("#pp-guide{sig}"),tip=wrap.querySelector("#pp-tip{sig}");'
        "if(!g||!tip)return;"
        'g.setAttribute("x1",cx);g.setAttribute("x2",cx);'
        'g.setAttribute("visibility","visible");'
        f'var dt=tip.querySelector("#pp-tip-date{sig}"),'
        f'tb=tip.querySelector("#pp-tip-table{sig}");'
        "if(!dt||!tb)return;"
        f'var rows=window._ppData{sig}[r.getAttribute("data-date")]||[];'
        'if(!rows.length){tip.style.display="none";return;}'
        'dt.textContent=r.getAttribute("data-date");tb.innerHTML="";'
        'for(var i=0;i<rows.length;i++){var tr=document.createElement("tr");'
        'var td1=document.createElement("td");td1.textContent=rows[i][0];'
        'var td2=document.createElement("td");'
        'td2.textContent=rows[i][1].toLocaleString();'
        'td2.style.textAlign="right";tr.appendChild(td1);'
        'tr.appendChild(td2);tb.appendChild(tr);}'
        'var svg=r.ownerSVGElement,sr=wrap.getBoundingClientRect();'
        'var k=sr.width/1100;'  # svg scales to container width
        'tip.style.left=Math.min(cx*k+12,sr.width-260)+"px";'
        'tip.style.top="20px";tip.style.display="block";}'
        f'function pp_out{sig}(r){{var wrap=r.ownerSVGElement.parentNode,'
        f'g=wrap.querySelector("#pp-guide{sig}"),tip=wrap.querySelector("#pp-tip{sig}");'
        'if(g)g.setAttribute("visibility","hidden");'
        'if(tip)tip.style.display="none";}'
        "</script>"
    )
    return ('<div style="position:relative">' + "".join(parts) + tip
            + "</div>" + script)


def on_stats_dialog_will_show(dialog) -> None:
    """Add a Pending Pile panel to the stats dialog.

    The modern stats dialog loads a sveltekit page which REPLACES the DOM
    after this hook fires, so we subscribe to the webview's loadFinished
    signal and inject once the page has actually rendered (with retries
    for the SPA's async mount).
    """
    try:
        web = getattr(getattr(dialog, "form", None), "web", None)
        if web is None:
            return

        from aqt.qt import QTimer

        attempts = {"n": 0}

        def inject() -> None:
            attempts["n"] += 1
            try:
                rows = read_csv(csv_path())
                if not rows:
                    return
                by_deck: dict[str, dict[str, int]] = {}
                for r in rows:
                    try:
                        by_deck.setdefault(r["deck"], {})[r["date"]] = int(
                            r["pending_review"]
                        )
                    except (ValueError, KeyError):
                        continue
                series = {
                    deck: sorted(dv.items()) for deck, dv in by_deck.items()
                }
                # Range selector like Anki's own graphs: 1 month / 3 months /
                # 1 year / all. Each range gets its own filtered SVG (unique
                # ids/handlers) and a button toggles which panel is shown.
                all_dates = sorted({d for pts in series.values() for d, _ in pts})
                latest = all_dates[-1] if all_dates else None
                ranges = [("1m", "1 month", 30), ("3m", "3 months", 90),
                          ("1y", "1 year", 365), ("all", "all", None)]
                blocks = []
                for key, label, days in ranges:
                    if days is None or latest is None:
                        s2 = series
                    else:
                        cut = (datetime.date.fromisoformat(latest)
                               - datetime.timedelta(days=days)).isoformat()
                        s2 = {k: [(d, v) for d, v in pts if d >= cut]
                              for k, pts in series.items()}
                        s2 = {k: pts for k, pts in s2.items() if pts}
                    blocks.append((key, label, build_svg(s2, key)))
                btn_style = (
                    "padding:0.25em 0.8em;border:1px solid var(--border, #888);"
                    "border-radius:6px;background:transparent;color:inherit;"
                    "cursor:pointer;font-size:0.9em;")
                buttons = "".join(
                    f'<button class="pp-range-btn" data-key="{key}" '
                    f'onclick="pp_showRange(\'{key}\')" style="{btn_style}">'
                    f'{label}</button>' for key, label, _svg in blocks)
                default_key = "all"
                panels = "".join(
                    f'<div class="pp-range" data-key="{key}" '
                    f'style="display:{"block" if key == default_key else "none"}">'
                    f'{svg}</div>' for key, _label, svg in blocks)
                html = (
                    f'<div id="pendingpile" style="margin:1em;'
                    f'padding:0.5em 1em;">'
                    f'<h2 style="font-size:1.2em;margin:0.2em 0;">'
                    f'Pending Pile</h2>'
                    f'<div style="display:flex;gap:0.4em;margin:0.4em 0;">'
                    f'{buttons}</div>{panels}</div>'
                )
                import json as _json
                payload = _json.dumps(html)
                js = (
                    "var pp=document.getElementById('pendingpile');"
                    "if(!pp){"
                    "document.body.insertAdjacentHTML('afterbegin',"
                    + payload + ");"
                    "window.scrollTo(0,0);}"
                )
                web.eval(js)
                # scripts inside insertAdjacentHTML do not execute, so
                # eval each chart's hover script separately
                for _sc in re.findall(r"<script>(.*?)</script>", html, re.S):
                    web.eval(_sc)
                web.eval(
                    "function pp_showRange(k){"
                    "var root=document.getElementById('pendingpile');"
                    "if(!root)return;"
                    "var blocks=root.querySelectorAll('.pp-range');"
                    "for(var i=0;i<blocks.length;i++){"
                    "blocks[i].style.display="
                    "blocks[i].getAttribute('data-key')===k?'block':'none';}"
                    "var btns=root.querySelectorAll('.pp-range-btn');"
                    "for(var j=0;j<btns.length;j++){"
                    "var on=btns[j].getAttribute('data-key')===k;"
                    "btns[j].style.background=on?'var(--accent,#3b82f6)':'transparent';"
                    "btns[j].style.color=on?'#fff':'inherit';}}"
                    f"pp_showRange('{default_key}');"
                )

                def _probe(val: object) -> None:  # noqa: ARG001
                    # evalWithCallback invokes cb(val) with a single arg
                    log(f"inject probe: res={val}")

                # NB: typeof before !== to avoid precedence bugs
                web.evalWithCallback(
                    "(typeof pp_showRange!=='undefined')"
                    "+','+!!document.getElementById('pendingpile')"
                    "+','+!!document.getElementById('pp-tip_all')",
                    _probe,
                )
                # a few retries in case the SPA mounts late
                if attempts["n"] < 5:
                    QTimer.singleShot(1500, inject)
            except Exception:
                log("stats chart inject failed:\n" + traceback.format_exc())

        # inject after the sveltekit page loads; also try immediately
        web.loadFinished.connect(inject)
        inject()
    except Exception:
        log("stats chart failed:\n" + traceback.format_exc())


# --------------------------------------------------------- init

_hooks_installed = False


def _install_hooks() -> None:
    global _hooks_installed
    if _hooks_installed:
        return
    _hooks_installed = True
    gui_hooks.collection_did_load.append(on_collection_did_load)
    gui_hooks.sync_did_finish.append(on_sync_did_finish)
    gui_hooks.deck_browser_will_render_content.append(
        on_deck_browser_will_render_content
    )
    gui_hooks.stats_dialog_will_show.append(on_stats_dialog_will_show)
    log("hooks installed")


def on_profile_did_open() -> None:
    try:
        gui_hooks.profile_did_open.remove(on_profile_did_open)
    except Exception:
        pass
    _install_hooks()
    try:
        write_today_snapshot()
    except Exception:
        log("initial snapshot failed:\n" + traceback.format_exc())


try:
    if mw.col is not None:
        # imported after profile load
        _install_hooks()
        write_today_snapshot()
    else:
        gui_hooks.profile_did_open.append(on_profile_did_open)
except Exception:
    log("module init failed:\n" + traceback.format_exc())
