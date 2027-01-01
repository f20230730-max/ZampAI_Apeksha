import json
import os
import sqlite3
import time
import urllib.request
from datetime import datetime, timedelta, timezone

import streamlit as st

from engine import (CALL_FROM, DOCS, HIGH_VALUE, HUMAN_FROM, MAX_CALLS, STATES, after_call,
                    clean, decide, field_problem, mask, message, call_script, same_name, stages)
from samples import EXISTING, SAMPLES

DB = os.environ.get("VENDOR_DB", "vendors.db")
IST = timezone(timedelta(hours=5, minutes=30))
ICON = {"Approved": "🟢", "Waiting for IVR call": "📞", "Waiting for vendor": "🟡",
        "Needs human review": "🔴", "Rejected": "⚫"}
FIELDS = ["legal_name", "trade_name", "pan", "gstin", "state", "phone", "bank_name",
          "account", "ifsc", "monthly_value", "docs"]


# ---------- storage ----------
def db():
    c = sqlite3.connect(DB, timeout=10)
    c.execute("CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, at TEXT, vendor TEXT, result TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS vendors(pan TEXT PRIMARY KEY, data TEXT)")
    if not c.execute("SELECT 1 FROM vendors").fetchone():
        c.executemany("INSERT OR IGNORE INTO vendors VALUES(?,?)", [(x["pan"], json.dumps(x)) for x in EXISTING])
    c.commit()
    return c


def load_vendors():
    c = db()
    rows = [json.loads(r[0]) for r in c.execute("SELECT data FROM vendors")]
    c.close()
    return rows


def load_runs():
    c = db()
    rows = [dict(id=i, at=a, v=json.loads(v), r=json.loads(r))
            for i, a, v, r in c.execute("SELECT * FROM runs ORDER BY id DESC")]
    c.close()
    return rows


def now():
    return datetime.now(IST).strftime("%d %b, %I:%M:%S %p")


def log(r, who, what):
    r.setdefault("log", []).append([now(), who, what])


def n8n_url():
    try:
        return st.secrets.get("N8N_WEBHOOK_URL") or os.environ.get("N8N_WEBHOOK_URL")
    except Exception:  # no secrets file
        return os.environ.get("N8N_WEBHOOK_URL")


def notify_n8n(v, r):
    """n8n picks the channel and follow-up plan. If it is down, the decision still stands."""
    url = n8n_url()
    if not url:
        return
    body = json.dumps({"vendor": v["legal_name"], "status": r["status"], "message": r["message"]}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "vendor-onboarding"})
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            plan = json.loads(res.read())
        r["plan"] = f"{plan['action']} ({plan['channel']}). Follow-up: {plan['follow_up']}."
        log(r, "n8n", r["plan"])
    except Exception:
        r.pop("plan", None)
        log(r, "n8n", "Could not be reached. The decision is saved, so follow up by hand.")


def save(run_id, v, r):
    """Save a run. An approved vendor is added to the vendor records."""
    c = db()
    if run_id is None:
        run_id = c.execute("INSERT INTO runs(at,vendor,result) VALUES(?,?,?)",
                           (now(), json.dumps(v), json.dumps(r))).lastrowid
    else:
        c.execute("UPDATE runs SET result=? WHERE id=?", (json.dumps(r), run_id))
    if r["status"] == "Approved":
        c.execute("INSERT OR REPLACE INTO vendors VALUES(?,?)", (v["pan"], json.dumps(v)))
    c.commit()
    c.close()
    return run_id


def reset():
    c = db()
    c.execute("DELETE FROM runs")
    c.execute("DELETE FROM vendors")
    c.commit()
    c.close()
    st.session_state.pop("last", None)


# ---------- shared pieces ----------
def show_result(run, key):
    v, r = run["v"], run["r"]
    text = f"**{ICON[r['status']]} {r['status']}.** {r['why']}"
    {"Approved": st.success, "Needs human review": st.error, "Rejected": st.error}.get(r["status"], st.warning)(text)
    a, b = st.columns([1, 2])
    a.metric("Risk score", f"{r['score']} / 100")
    a.caption(f"Under {CALL_FROM}: approve. {CALL_FROM} to {HUMAN_FROM - 1}: call. {HUMAN_FROM} or more: a person decides.")
    with b:
        st.markdown("**Why this score**")
        for p, t in r["points"]:
            st.markdown(f"- **+{p}** {t}")
        if not r["points"]:
            st.markdown("- No risk signals found.")
        for t in r["fixes"]:
            st.markdown(f"- To fix: {t}")
    st.markdown("**Message drafted for the vendor**")
    st.code(r["message"], language=None, wrap_lines=True)
    if r.get("plan"):
        st.markdown(f"**Next step planned by n8n:** {r['plan']}")
    if r["status"] in ("Waiting for IVR call", "Waiting for vendor"):
        call_box(run, key)
    with st.expander("Audit trail"):
        for at, who, what in r.get("log", []):
            st.markdown(f"`{at}` **{who}:** {what}")


def call_box(run, key):
    v, r = run["v"], run["r"]
    with st.container(border=True):
        reminder = r["status"] == "Waiting for vendor"
        st.markdown("**📞 Reminder call (simulated)**" if reminder else "**📞 IVR confirmation call (simulated)**")
        if not r["call_to"]:
            st.caption("No phone number to call yet.")
            return
        where = "the number already on our records, not the one on the new form" if r["called_known_number"] else "the number on the form"
        st.caption(f"Calling {mask(r['call_to'])}, {where}. Call {r['calls'] + 1}.")
        st.info(call_script(v, r))
        labels = ("1: will send today", "2: talk to a person") if reminder else ("1: yes, that's us", "2: no, not us")
        cols = st.columns(3)
        for col, label, ans in zip(cols, (*labels, "No answer"), ("1", "2", "none")):
            if col.button(label, key=f"{key}-{run['id']}-{ans}", width="stretch"):
                before = r["status"]
                what = after_call(r, ans)
                log(r, "IVR", what)
                r["message"] = message(v, r)
                if r["status"] != before:
                    notify_n8n(v, r)
                save(run["id"], v, r)
                st.rerun()


def get_run(run_id):
    return next((x for x in load_runs() if x["id"] == run_id), None)


# ---------- page ----------
st.set_page_config(page_title="Vendor onboarding", page_icon="🧾", layout="wide")
st.title("Vendor onboarding")
st.caption("Safe vendors go straight through. Doubtful ones get a call. Risky ones go to a person.")

with st.sidebar:
    st.subheader("Demo controls")
    st.caption("Use made-up details only. Anyone with this link can see the runs.")
    st.caption("n8n follow-up: " + ("connected" if n8n_url() else "not connected"))
    if st.button("Reset demo data", width="stretch"):
        reset()
        st.rerun()

new, review, dash = st.tabs(["New vendor", "Human review", "Dashboard"])


def fill():
    s = SAMPLES.get(st.session_state.sample)
    for f in FIELDS:
        st.session_state[f] = s[f] if s else {"monthly_value": 0, "docs": [], "state": None}.get(f, "")
    st.session_state.pop("last", None)


with new:
    st.selectbox("Start with a test vendor, or fill the form yourself", ["Blank form", *SAMPLES], key="sample", on_change=fill)
    left, right = st.columns(2, gap="large")

    def field(key, label, **kw):
        st.text_input(label, key=key, **kw)
        problem = field_problem(key, clean({key: st.session_state.get(key, "")}))
        if problem:
            st.caption(f":red[{problem}]")

    with left:
        st.subheader("Business")
        field("legal_name", "Legal name (as on PAN)")
        field("trade_name", "Trade name (optional)")
        field("pan", "PAN")
        field("gstin", "GSTIN")
        st.selectbox("State", list(STATES.values()), index=None, key="state")
        field("phone", "Phone number")
    with right:
        st.subheader("Bank account")
        field("bank_name", "Name on bank account")
        bn, ln, tn = (st.session_state.get(k, "") for k in ("bank_name", "legal_name", "trade_name"))
        if bn and ln and same_name(bn, ln):
            st.caption(":green[Matches the legal name.]")
        elif bn and ln and same_name(bn, tn):
            st.caption(":orange[This is the trade name. That's okay, we'll confirm it with a quick call.]")
        elif bn and ln:
            st.caption(":orange[This doesn't match the business name. Check the cancelled cheque.]")
        field("account", "Account number")
        field("ifsc", "IFSC code")
        st.number_input("Expected spend per month (₹)", min_value=0, step=10000, key="monthly_value",
                        help=f"Above ₹{HIGH_VALUE // 100000} lakh adds to the risk score, because a mistake costs more.")
        st.multiselect("Documents attached", DOCS, key="docs")

    if st.button("Run checks", type="primary", width="stretch"):
        v = clean({f: st.session_state.get(f) for f in FIELDS})
        v["state"] = v["state"] or ""
        vendors, findings, entries = load_vendors(), [], []
        with st.status("Checking vendor...", expanded=True) as box:
            for n, (name, found) in enumerate(stages(v, vendors), 1):
                box.update(label=f"Step {n} of 6: {name}")
                time.sleep(0.6)  # only a pause so people can read each step
                st.markdown(f"**{n}. {name}**")
                for kind, text in found:
                    mark = {"ok": "✅", "fix": "🟡", "info": "➖"}.get(kind, "🔴")
                    st.markdown(f"{mark} {text}")
                    entries.append(f"{name} {text}")
                findings += found
            r = decide(v, findings, vendors)
            st.markdown(f"**6. Decision**\n\n{ICON[r['status']]} {r['status']}, risk score {r['score']}")
            box.update(label=f"Done: {r['status']}", state="complete", expanded=True)
        for e in entries:
            log(r, "Check", e)
        log(r, "Decision", f"{r['status']}, score {r['score']}. {r['why']}")
        notify_n8n(v, r)
        st.session_state.last = save(None, v, r)
    if st.session_state.get("last"):
        run = get_run(st.session_state.last)
        if run:
            show_result(run, "new")

with review:
    queue = [x for x in load_runs() if x["r"]["status"] == "Needs human review"]
    if not queue:
        st.info("Nothing to review. Risky vendors and failed calls will show up here.")
    else:
        st.markdown(f"**{len(queue)} waiting for a decision**")
    for run in queue:
        v, r = run["v"], run["r"]
        with st.container(border=True):
            st.markdown(f"**#{run['id']} {v['legal_name'] or 'No name given'}** · score {r['score']} · ₹{v['monthly_value'] or 0:,} a month")
            st.markdown(f"{r['why']}")
            for _, t in r["points"]:
                st.markdown(f"- {t}")
            for t in r["fixes"]:
                st.markdown(f"- Still to fix: {t}")
            note = st.text_input("Reason for your decision (required)", key=f"note{run['id']}")
            a, b = st.columns(2)
            yes = a.button("Approve", key=f"yes{run['id']}", width="stretch", disabled=bool(r["fixes"]),
                           help="Missing details must be fixed first." if r["fixes"] else None)
            no = b.button("Reject", key=f"no{run['id']}", width="stretch")
            if (yes or no) and not note.strip():
                st.error("Add a reason first, so there is a record of why.")
            elif yes or no:
                r["status"] = "Approved" if yes else "Rejected"
                r["why"] = f"Reviewer's reason: {note.strip()}"
                r["message"] = message(v, r)
                log(r, "Reviewer", f"{r['status']}. {note.strip()}")
                notify_n8n(v, r)
                save(run["id"], v, r)
                st.rerun()

with dash:
    runs = load_runs()
    if not runs:
        st.info("No runs yet. Run a test vendor first.")
    else:
        count = lambda s: sum(x["r"]["status"] == s for x in runs)
        reviewed = [x for x in runs if x["r"]["status"] == "Needs human review"
                    or any(e[1] == "Reviewer" for e in x["r"]["log"])]
        calls = sum(x["r"]["calls"] for x in runs)
        c = st.columns(5)
        for col, label, val in zip(c, ("Total runs", "Approved", "Waiting on vendor", "Needs a person", "Calls made"),
                                   (len(runs), count("Approved"), count("Waiting for vendor") + count("Waiting for IVR call"),
                                    count("Needs human review"), calls)):
            col.metric(label, val)

        st.subheader("Cost compared with doing it by hand")
        st.caption("These are assumptions, not measured numbers. Change them to match the company.")
        i = st.columns(4)
        by_hand = i[0].number_input("Minutes per vendor by hand", 1, 600, 45)
        per_review = i[1].number_input("Minutes per human review", 1, 600, 15)
        rate = i[2].number_input("Staff cost per hour (₹)", 1, 10000, 400)
        per_call = i[3].number_input("Cost per IVR call (₹)", 0.0, 100.0, 2.0)
        old = len(runs) * by_hand * rate / 60
        cur = len(reviewed) * per_review * rate / 60 + calls * per_call
        m = st.columns(3)
        m[0].metric("All by hand", f"₹{old:,.0f}")
        m[1].metric("With this process", f"₹{cur:,.0f}")
        m[2].metric("Saved per vendor", f"₹{(old - cur) / len(runs):,.0f}")
        st.caption("Leaves out hosting, setup and the cost of any fraud avoided.")

        st.subheader("Where vendors get stuck")
        reasons = {}
        names = {"trade_name": "Account in trade name", "bank_change": "Bank account changed",
                 "shared_bank": "Account shared with another vendor", "name_mismatch": "Bank name doesn't match",
                 "pan_gstin": "PAN and GSTIN don't match",
                 "phone_change": "Phone number changed", "name_change": "Legal name changed",
                 "entity_type": "PAN type doesn't fit the name"}
        for x in runs:
            keys = [names[k] for k in x["r"]["risks"]] + (["Missing or wrong details"] if x["r"]["fixes"] else [])
            for k in keys:
                reasons[k] = reasons.get(k, 0) + 1
        if reasons:
            st.dataframe([{"Reason": k, "Vendors": n} for k, n in sorted(reasons.items(), key=lambda z: -z[1])],
                         hide_index=True, width="stretch")
        else:
            st.caption("Nobody has been stopped yet.")

        st.subheader("Past runs")
        st.dataframe([{"Run": x["id"], "Time": x["at"], "Vendor": x["v"]["legal_name"], "Status": f"{ICON[x['r']['status']]} {x['r']['status']}",
                       "Risk": x["r"]["score"], "Calls": x["r"]["calls"], "Reason": x["r"]["why"]} for x in runs],
                     hide_index=True, width="stretch")
        pick = st.selectbox("Open a run", [x["id"] for x in runs],
                            format_func=lambda n: next(f"#{x['id']} {x['v']['legal_name'] or 'No name'}" for x in runs if x["id"] == n))
        show_result(get_run(pick), "dash")
