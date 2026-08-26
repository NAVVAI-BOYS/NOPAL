"""
The Exposure Window · NopalCyber
Flask wrapper around the single file build in static/index.html

Leads land in three places on purpose, so none of them is a single point of failure:
  1. a LEAD line in the Render log        (survives the free plan, always there)
  2. data/leads.json                      (needs a Render disk plus DATA_DIR to be permanent)
  3. an email via Resend                  (only when RESEND_API_KEY is set)

Endpoints
  GET  /                  the app
  GET  /healthz           health check for Render
  GET  /api/config        what is switched on. The page asks before it claims anything
  POST /api/lead          one completed check
  GET  /admin/leads?key=  call prep sheet, best fit first
  GET  /api/leads.json?key=
  GET  /api/leads.csv?key=
"""

import csv
import io
import json
import os
import threading
from datetime import datetime, timezone

from flask import Flask, Response, jsonify, request, send_from_directory

app = Flask(__name__, static_folder="static", static_url_path="")

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "data"))
LEADS_FILE = os.path.join(DATA_DIR, "leads.json")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
LEAD_TO = os.environ.get("LEAD_TO", "")
LEAD_FROM = os.environ.get("LEAD_FROM", "onboarding@resend.dev")
ORG_NAME = os.environ.get("ORG_NAME", "NopalCyber")

_lock = threading.Lock()

TIER_ORDER = {"PRIORITY": 0, "CORE": 1, "POSSIBLE": 2, "WATCH": 3}


# ----------------------------------------------------------------- storage
def _ensure_dir():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        return True
    except Exception as exc:  # a read only disk should never take the app down
        app.logger.warning("cannot create %s: %s", DATA_DIR, exc)
        return False


def read_leads():
    try:
        with open(LEADS_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return []


def append_lead(lead):
    if not _ensure_dir():
        return False
    with _lock:
        leads = read_leads()
        leads.append(lead)
        tmp = LEADS_FILE + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(leads, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, LEADS_FILE)
            return True
        except Exception as exc:
            app.logger.warning("cannot write %s: %s", LEADS_FILE, exc)
            return False


# ----------------------------------------------------------------- email
def lead_email_html(lead):
    fit = lead.get("fit") or {}
    rows = []

    def row(k, v):
        rows.append(
            "<tr><td style='padding:6px 12px 6px 0;color:#5C6474;"
            "font:12px system-ui;white-space:nowrap'>%s</td>"
            "<td style='padding:6px 0;font:14px system-ui;color:#0A0B0D'>%s</td></tr>"
            % (k, v)
        )

    row("Name", "%s %s" % (lead.get("first", ""), lead.get("last", "")))
    row("Company", lead.get("company", ""))
    row("Email", lead.get("email", ""))
    row("Seat", lead.get("seat", ""))
    row("Verdict", "%s (%s at %s)" % (lead.get("verdict"), lead.get("weakest"), lead.get("weakest_score")))
    row("Days unmeasured", lead.get("days_unmeasured"))
    row("Triage hours a year", lead.get("triage_hours"))
    row("Gaps", len(lead.get("gaps") or []))
    row("Did not know", len(lead.get("unknowns") or []))
    row("Contract", lead.get("contract"))
    row("Goal", lead.get("goal"))
    row("Risk read", lead.get("risk_read"))

    quotes = "".join(
        "<p style='margin:0 0 10px;padding-left:12px;border-left:3px solid #E89B3C;"
        "font:15px system-ui;color:#0A0B0D'>&ldquo;%s&rdquo;<br>"
        "<span style='font:12px system-ui;color:#8A91A0'>%s</span></p>"
        % (q.get("t", ""), q.get("q", ""))
        for q in (lead.get("quotes") or [])
    )

    return """
<div style="font-family:system-ui;max-width:640px">
  <p style="font:12px system-ui;letter-spacing:.16em;text-transform:uppercase;color:#8A5410;margin:0">
    The Exposure Window</p>
  <h2 style="margin:6px 0 4px;font-size:22px">%s %s at %s</h2>
  <p style="margin:0 0 16px;font:14px system-ui;color:#5C6474">
    <b style="color:#0A0B0D">%s</b> &nbsp;·&nbsp; %s points &nbsp;·&nbsp; %s</p>
  <table style="border-collapse:collapse;margin-bottom:18px">%s</table>
  %s
  <p style="font:12px system-ui;color:#8A91A0">Reasons: %s</p>
</div>
""" % (
        lead.get("first", ""),
        lead.get("last", ""),
        lead.get("company", ""),
        fit.get("tier", "WATCH"),
        fit.get("points", 0),
        fit.get("motion", ""),
        "".join(rows),
        ("<h3 style='font-size:15px;margin:0 0 10px'>In their own words</h3>" + quotes) if quotes else "",
        ", ".join(fit.get("why") or []) or "none recorded",
    )


def send_email(lead):
    if not RESEND_API_KEY or not LEAD_TO:
        return
    try:
        import requests

        fit = (lead.get("fit") or {}).get("tier", "WATCH")
        requests.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": "Bearer %s" % RESEND_API_KEY,
                "Content-Type": "application/json",
            },
            json={
                "from": LEAD_FROM,
                "to": [t.strip() for t in LEAD_TO.split(",") if t.strip()],
                "subject": "[%s] Exposure Window · %s %s at %s"
                % (fit, lead.get("first", ""), lead.get("last", ""), lead.get("company", "")),
                "html": lead_email_html(lead),
            },
            timeout=20,
        )
    except Exception as exc:
        app.logger.warning("resend failed: %s", exc)


# ----------------------------------------------------------------- routes
@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/healthz")
def healthz():
    return "ok", 200


@app.route("/api/config")
def config():
    """The page asks what is switched on before it says anything about it."""
    return jsonify({"live": True, "email": bool(RESEND_API_KEY and LEAD_TO), "org": ORG_NAME})


@app.route("/api/lead", methods=["POST"])
def lead():
    data = request.get_json(silent=True) or {}
    data["received_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    data["ua"] = request.headers.get("User-Agent", "")[:200]

    fit = data.get("fit") or {}
    app.logger.warning(
        "LEAD %s",
        json.dumps(
            {
                "at": data["received_at"],
                "name": "%s %s" % (data.get("first", ""), data.get("last", "")),
                "company": data.get("company", ""),
                "email": data.get("email", ""),
                "tier": fit.get("tier"),
                "points": fit.get("points"),
                "verdict": data.get("verdict"),
                "weakest": data.get("weakest"),
                "days": data.get("days_unmeasured"),
                "hours": data.get("triage_hours"),
                "gaps": len(data.get("gaps") or []),
                "motion": fit.get("motion"),
            },
            ensure_ascii=False,
        ),
    )

    stored = append_lead(data)
    threading.Thread(target=send_email, args=(data,), daemon=True).start()
    return jsonify({"ok": True, "stored": stored})


def _authed():
    return ADMIN_KEY and request.args.get("key", "") == ADMIN_KEY


@app.route("/api/leads.json")
def leads_json():
    if not _authed():
        return jsonify({"error": "unauthorised"}), 401
    return jsonify(read_leads())


@app.route("/api/leads.csv")
def leads_csv():
    if not _authed():
        return Response("unauthorised", status=401)
    leads = read_leads()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "received_at", "first", "last", "email", "company", "seat", "stack", "contract",
            "tier", "points", "motion", "verdict", "weakest", "weakest_score",
            "days_unmeasured", "changes_in_window", "triage_hours", "triage_cost",
            "gaps", "did_not_know", "goal", "risk_read", "quotes",
        ]
    )
    for d in leads:
        fit = d.get("fit") or {}
        w.writerow(
            [
                d.get("received_at"), d.get("first"), d.get("last"), d.get("email"),
                d.get("company"), d.get("seat"), d.get("stack"), d.get("contract"),
                fit.get("tier"), fit.get("points"), fit.get("motion"),
                d.get("verdict"), d.get("weakest"), d.get("weakest_score"),
                d.get("days_unmeasured"), d.get("changes_in_window"),
                d.get("triage_hours"), d.get("triage_cost"),
                len(d.get("gaps") or []), len(d.get("unknowns") or []),
                d.get("goal"), d.get("risk_read"),
                " | ".join((q.get("t") or "") for q in (d.get("quotes") or [])),
            ]
        )
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=exposure-window-leads.csv"},
    )


@app.route("/admin/leads")
def admin_leads():
    """A call prep sheet, best fit first."""
    if not _authed():
        return Response("unauthorised", status=401)
    leads = read_leads()
    leads.sort(
        key=lambda d: (
            TIER_ORDER.get(((d.get("fit") or {}).get("tier")), 9),
            -((d.get("fit") or {}).get("points") or 0),
            d.get("received_at", ""),
        )
    )

    def esc(v):
        return (
            str(v if v is not None else "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    cards = []
    for d in leads:
        fit = d.get("fit") or {}
        gaps = "".join(
            "<li>%s &middot; %s <b>%s</b></li>" % (esc(g.get("area")), esc(g.get("answer")), esc(g.get("score")))
            for g in (d.get("gaps") or [])[:4]
        )
        quotes = "".join(
            "<p class='q'>&ldquo;%s&rdquo;<span>%s</span></p>" % (esc(q.get("t")), esc(q.get("q")))
            for q in (d.get("quotes") or [])
        )
        unknown = "".join("<li>%s</li>" % esc(u) for u in (d.get("unknowns") or []))
        cards.append(
            """
<article class="c">
  <header>
    <span class="t t%s">%s</span>
    <h2>%s %s <span>at %s</span></h2>
    <p class="m">%s &nbsp;·&nbsp; %s &nbsp;·&nbsp; %s points &nbsp;·&nbsp; %s</p>
  </header>
  <div class="g">
    <div><span class="k">Verdict</span>%s, %s at %s</div>
    <div><span class="k">Days unmeasured</span>%s</div>
    <div><span class="k">Triage hours a year</span>%s, about $%s</div>
    <div><span class="k">Contract</span>%s</div>
    <div><span class="k">Goal</span>%s</div>
    <div><span class="k">Where they think it comes from</span>%s</div>
  </div>
  <p class="m"><b>Motion:</b> %s</p>
  <p class="m"><b>Why:</b> %s</p>
  %s
  %s
  %s
</article>"""
            % (
                esc(fit.get("tier", "WATCH")).lower(),
                esc(fit.get("tier", "WATCH")),
                esc(d.get("first")), esc(d.get("last")), esc(d.get("company")),
                esc(d.get("email")), esc(d.get("received_at")),
                esc(fit.get("points")), esc(d.get("seat")),
                esc(d.get("verdict")), esc(d.get("weakest")), esc(d.get("weakest_score")),
                esc(d.get("days_unmeasured")),
                esc(d.get("triage_hours")), esc(d.get("triage_cost")),
                esc(d.get("contract")),
                esc(d.get("goal")),
                esc(d.get("risk_read")),
                esc(fit.get("motion")),
                esc(", ".join(fit.get("why") or [])),
                ("<h3>Worst answers</h3><ul>%s</ul>" % gaps) if gaps else "",
                ("<h3>Did not know</h3><ul>%s</ul>" % unknown) if unknown else "",
                ("<h3>In their own words</h3>%s" % quotes) if quotes else "",
            )
        )

    html = """<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Exposure Window leads</title><style>
body{margin:0;background:#0A0B0D;color:#EDEFF3;font-family:system-ui;padding:28px}
h1{font-size:22px;margin:0 0 6px}
.top{max-width:960px;margin:0 auto 22px}
.top a{color:#E89B3C}
.c{max-width:960px;margin:0 auto 16px;background:#12141A;border:1px solid #262A33;border-radius:3px;padding:20px}
.c h2{font-size:19px;margin:8px 0 4px}
.c h2 span{color:#8A91A0;font-weight:400}
.c h3{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:#8A91A0;margin:16px 0 6px}
.t{display:inline-block;font:11px ui-monospace;letter-spacing:.14em;padding:3px 9px;border-radius:2px;background:#3A3F4A;color:#fff}
.tpriority{background:#E89B3C;color:#171008}.tcore{background:#3B6EF0}.tpossible{background:#2F3540}.twatch{background:#22262E;color:#8A91A0}
.m{font-size:13.5px;color:#A7AEBB;margin:6px 0}
.g{display:grid;grid-template-columns:1fr 1fr;gap:8px 18px;margin:14px 0;font-size:14px}
.g .k{display:block;font:11px ui-monospace;letter-spacing:.12em;text-transform:uppercase;color:#8A91A0}
ul{margin:0;padding-left:18px;font-size:14px}li{margin-bottom:5px}
.q{margin:0 0 10px;padding-left:12px;border-left:3px solid #E89B3C;font-size:15px}
.q span{display:block;font-size:12px;color:#8A91A0;margin-top:3px}
@media(max-width:700px){.g{grid-template-columns:1fr}}
</style></head><body>
<div class="top"><h1>The Exposure Window &middot; %d completed</h1>
<p class="m">Best fit first. <a href="/api/leads.csv?key=%s">Download CSV</a> &nbsp;&middot;&nbsp;
<a href="/api/leads.json?key=%s">JSON</a></p></div>
%s
</body></html>""" % (
        len(leads),
        request.args.get("key", ""),
        request.args.get("key", ""),
        "".join(cards) or "<div class='c'><p class='m'>Nothing yet.</p></div>",
    )
    return Response(html, mimetype="text/html")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
