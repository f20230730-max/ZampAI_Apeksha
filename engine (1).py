"""Vendor onboarding rules. No AI in this file: same input, same decision, every time."""
import re

# ---- Settings you can change ----
WEIGHTS = {
    "high_value": 15,      # expected spend above HIGH_VALUE
    "trade_name": 30,      # bank account is in the trade name, usually honest
    "phone_change": 30,    # existing vendor, new phone: could be step one of a takeover
    "bank_change": 45,     # existing vendor, new bank account
    "name_mismatch": 60,   # bank name matches neither legal nor trade name
    "doc_mismatch": 60,    # a document contradicts the form
    "name_change": 60,     # existing PAN, different legal name
    "entity_type": 60,     # PAN type does not fit the business name
    "shared_bank": 70,     # another vendor already uses this account
    "pan_gstin": 80,       # PAN inside GSTIN belongs to someone else
}
HIGH_VALUE = 1_000_000     # rupees per month
CALL_FROM = 20             # score 20-59: confirm by IVR call
HUMAN_FROM = 60            # score 60+: a person decides
MAX_CALLS = 2              # unanswered calls before a person takes over

STATES = {"06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
          "19": "West Bengal", "24": "Gujarat", "27": "Maharashtra", "29": "Karnataka",
          "32": "Kerala", "33": "Tamil Nadu", "36": "Telangana"}
DOCS = ["PAN card", "GST certificate", "Cancelled cheque"]
REQUIRED = {"legal_name": "Legal name", "pan": "PAN", "gstin": "GSTIN", "state": "State",
            "phone": "Phone number", "bank_name": "Name on bank account",
            "account": "Bank account number", "ifsc": "IFSC code"}
CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_check_char(first14):
    """Official GSTIN check character: catches typing mistakes."""
    total = 0
    for i, c in enumerate(first14):
        p = CHARS.index(c) * (2 if i % 2 else 1)
        total += p // 36 + p % 36
    return CHARS[(36 - total % 36) % 36]


def clean(v):
    """Tidy the input so spaces or lower case never fail a good vendor."""
    v = {k: (x.strip() if isinstance(x, str) else x) for k, x in v.items()}
    for k in ("pan", "gstin", "ifsc"):
        v[k] = re.sub(r"\s", "", v.get(k) or "").upper()
    for k in ("account", "phone"):
        v[k] = re.sub(r"[\s-]", "", v.get(k) or "")
    v["phone"] = re.sub(r"^\+91", "", v["phone"])
    return v


def same_name(a, b):
    def norm(s):
        s = re.sub(r"[^a-z0-9 ]", " ", s.lower().replace("&", " and "))
        words = {"pvt": "private", "ltd": "limited", "co": "company"}
        return " ".join(words.get(w, w) for w in s.split() if w not in ("m", "s"))
    return bool(norm(a)) and norm(a) == norm(b)


def mask(acc):
    return "•••• " + acc[-4:] if acc else "none"


def field_problem(key, v):
    """Format check for one field. Also used for the instant hints on the form."""
    x = v.get(key) or ""
    if not x:
        return None
    if key == "pan" and not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", x):
        return "PAN should be 5 letters, 4 digits, 1 letter, like ABCDE1234F."
    if key == "gstin":
        if not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", x):
            return "GSTIN should be 15 characters: state code, PAN, then 3 more."
        if gstin_check_char(x[:14]) != x[14]:
            return "GSTIN has a typing mistake: its last character does not add up."
    if key == "ifsc" and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", x):
        return "IFSC should be 11 characters with a zero in 5th place, like ABCD0123456."
    if key == "account" and not re.fullmatch(r"\d{9,18}", x):
        return "Account number should be 9 to 18 digits."
    if key == "phone" and not re.fullmatch(r"(\+91)?[6-9]\d{9}", x):
        return "Phone should be a 10-digit Indian mobile number."
    return None


def stages(v, vendors):
    """Runs the checks one stage at a time. Yields (stage name, list of findings).
    A finding is (kind, text) where kind is ok / fix / risk:<weight> / info."""
    # 1. Completeness
    out = [("fix", f"{label} is missing.") for k, label in REQUIRED.items() if not v.get(k)]
    out += [("fix", f"{d} is not attached.") for d in DOCS if d not in v.get("docs", [])]
    for d in v.get("read", []):
        if d["type"] == "Unreadable":
            out.append(("fix", f"{d['file']} could not be read. Please send a clear copy."))
        elif d["type"] not in DOCS:
            out.append(("fix", f"{d['file']} is the wrong document" + (": it is an invoice." if d["type"] == "Invoice" else ".")))
    yield "Is anything missing?", out or [("ok", "All details and documents are here.")]

    # 2. Format
    bad = {k: field_problem(k, v) for k in ("pan", "gstin", "phone", "account", "ifsc")}
    out = [("fix", p) for p in bad.values() if p]
    yield "Are the numbers in the right format?", out or [("ok", "No format problems found.")]

    # 3. Do the documents back up what was typed?
    out = []
    for d in v.get("read", []):
        if d["type"] not in DOCS:
            continue
        got, clashes, same = clean(d["fields"]), [], []
        for k, label in {"legal_name": "legal name", "pan": "PAN", "gstin": "GSTIN", "bank_name": "account holder",
                         "account": "account number", "ifsc": "IFSC"}.items():
            if got.get(k) and v.get(k):
                match = same_name(got[k], v[k]) if k in ("legal_name", "bank_name") else got[k] == v[k]
                if match:
                    same.append(label)
                else:
                    a, b = (mask(got[k]), mask(v[k])) if k == "account" else (got[k], v[k])
                    clashes.append(f"{label} is {a} on the document but {b} on the form")
        if clashes:
            out.append(("risk:doc_mismatch", f"{d['type']}: {'; '.join(clashes)}."))
        elif same:
            out.append(("ok", f"{d['type']} matches the form: {', '.join(same)}."))
        else:
            out.append(("fix", f"{d['type']} has no readable details. Please send a clear copy."))
    yield "Do the documents match the form?", out or [("info", "Skipped: no readable documents.")]

    # 4. Tax identity
    out = []
    if v["pan"] and v["gstin"] and not bad["pan"] and not bad["gstin"]:
        if v["gstin"][2:12] == v["pan"]:
            out.append(("ok", "The PAN inside the GSTIN matches the PAN given."))
        else:
            out.append(("risk:pan_gstin", f"PAN given is {v['pan']}, but the GSTIN belongs to PAN {v['gstin'][2:12]}."))
        if v["state"] and STATES.get(v["gstin"][:2]) != v["state"]:
            out.append(("fix", f"GSTIN is registered in {STATES.get(v['gstin'][:2], 'another state')}, but the form says {v['state']}."))
    if v["pan"] and not bad["pan"]:
        # 4th letter of a PAN is the holder type: C = company, F = firm or LLP
        name = v["legal_name"].lower()
        want = "F" if re.search(r"\bllp\b|limited liability partnership", name) else "C" if re.search(r"\b(ltd|limited)\b", name) else None
        if want and v["pan"][3] != want:
            out.append(("risk:entity_type", f"The name says {'LLP' if want == 'F' else 'company'}, but this PAN was issued to a different type of holder."))
    yield "Do the tax IDs belong together?", out or [("info", "Skipped: needs a valid PAN and GSTIN first.")]

    # 5. Bank ownership
    out = []
    if v["bank_name"] and v["legal_name"]:
        if same_name(v["bank_name"], v["legal_name"]):
            out.append(("ok", "Bank account is in the legal name."))
        elif same_name(v["bank_name"], v.get("trade_name") or ""):
            out.append(("risk:trade_name", f"Bank account is in the trade name '{v['bank_name']}', not the legal name '{v['legal_name']}'."))
        else:
            out.append(("risk:name_mismatch", f"Bank account name '{v['bank_name']}' matches neither the legal nor the trade name."))
    yield "Who owns the bank account?", out or [("info", "Skipped: needs the names first.")]

    # 6. Vendor records
    out = []
    known = next((x for x in vendors if x["pan"] == v["pan"]), None) if v["pan"] else None
    if known and v["account"]:
        if (known["account"], known["ifsc"]) != (v["account"], v["ifsc"]):
            out.append(("risk:bank_change", f"{known['legal_name']} is already a vendor, but the bank account changed from {mask(known['account'])} to {mask(v['account'])}."))
        else:
            out.append(("ok", "Already a vendor and the bank details are unchanged."))
    if known and v["legal_name"] and not same_name(known["legal_name"], v["legal_name"]):
        out.append(("risk:name_change", f"This PAN is on our records as {known['legal_name']}, not {v['legal_name']}."))
    if known and v["phone"] and known["phone"] != v["phone"]:
        out.append(("risk:phone_change", f"The phone number changed from {mask(known['phone'])} to {mask(v['phone'])}."))
    other = next((x for x in vendors if v["account"] and x["pan"] != v["pan"]
                  and (x["account"], x["ifsc"]) == (v["account"], v["ifsc"])), None)
    if other:
        out.append(("risk:shared_bank", f"This bank account already belongs to another vendor, {other['legal_name']}."))
    yield "Have we seen this vendor or account before?", out or [("ok", "New vendor, and nobody else uses this bank account.")]


def decide(v, findings, vendors):
    """One score, three lanes. Missing details go back to the vendor first."""
    fixes = [t for k, t in findings if k == "fix"]
    risks = [(k.split(":")[1], t) for k, t in findings if k.startswith("risk:")]
    points = [(WEIGHTS[k], t) for k, t in risks]
    if (v.get("monthly_value") or 0) > HIGH_VALUE:
        points.append((WEIGHTS["high_value"], f"Expected spend is above ₹{HIGH_VALUE // 100000} lakh a month."))
    score = min(100, sum(p for p, _ in points))
    known = next((x for x in vendors if x["pan"] == v["pan"]), None) if v["pan"] else None
    # A fraudster can put their own number on the form, so call the number we already trust.
    call_to = known["phone"] if known else v["phone"]
    if score >= HUMAN_FROM:
        status, why = "Needs human review", "The risk is too high for a phone call to settle."
    elif fixes:
        status, why = "Waiting for vendor", "Something is missing or wrong, and the vendor can fix it."
    elif score >= CALL_FROM:
        status, why = "Waiting for IVR call", "Probably fine, but we need the vendor to confirm by phone."
    else:
        status, why = "Approved", "Every check passed, so nobody needs to touch this one."
    r = dict(status=status, why=why, score=score, points=points, fixes=fixes,
             risks=[k for k, _ in risks], call_to=call_to, called_known_number=bool(known), calls=0)
    r["message"] = message(v, r)
    r["call_script"] = call_script(v, r)
    return r


def message(v, r):
    name = v.get("legal_name") or "there"
    if r["status"] == "Approved":
        return f"Hi {name}, you're approved as a vendor. You can start sending invoices."
    if r["status"] == "Rejected":
        return f"Hi {name}, we can't approve your vendor application. Please contact our procurement team if you have questions."
    if r["status"] == "Waiting for vendor":
        items = "\n".join(f"{i}. {t}" for i, t in enumerate(r["fixes"], 1))
        return f"Hi {name}, we need a few fixes before we can approve you:\n{items}\nPlease send everything together, so we only need to check once."
    if r["status"] == "Waiting for IVR call":
        return f"Hi {name}, your details are in. You'll get a short automated call to confirm your details. We will never ask for an OTP or PIN."
    # Neutral on purpose: never tell a possible fraudster what gave them away.
    return f"Hi {name}, we're verifying your details. Our team will contact you about the next step."


def call_script(v, r):
    if r["status"] == "Waiting for vendor":
        n = len(r["fixes"])
        return (f"Hello, this is an automated call from the vendor team for {v.get('legal_name') or 'your company'}. "
                f"Your application is on hold because {n} {'item needs' if n == 1 else 'items need'} fixing. "
                "The full list is in the message we sent you. Press 1 if you will send it today. Press 2 to talk to a person.")
    if r["status"] != "Waiting for IVR call":
        return ""
    end = " ".join(v["account"][-4:])
    if "bank_change" in r["risks"]:
        ask = f"We received a request to change your bank account to one ending in {end}. Press 1 if you made this request. Press 2 if you did not."
    elif "phone_change" in r["risks"]:
        ask = f"We received a request to change your phone number to one ending in {' '.join(v['phone'][-4:])}. Press 1 if you made this request. Press 2 if you did not."
    else:
        ask = f"Your bank account ending in {end} is in the name {v['bank_name']}. Press 1 to confirm this account belongs to your business. Press 2 if it does not."
    return f"Hello, this is an automated call from the vendor team for {v['legal_name']}. {ask} We will never ask for an OTP or PIN."


def after_call(r, answer):
    """What happens after the IVR call. answer: '1', '2' or 'none'."""
    r["calls"] += 1
    if r["status"] == "Waiting for vendor":
        if answer == "2":
            r["status"], r["why"] = "Needs human review", "Vendor asked to talk to a person."
            return "Vendor pressed 2 and asked for a person."
        return "Vendor pressed 1 and will send the fixes." if answer == "1" else "No answer to the reminder call."
    if answer == "1":
        r["status"], r["why"] = "Approved", "Vendor confirmed the details on the call."
        return "Vendor pressed 1 and confirmed."
    if answer == "2":
        r["status"], r["why"] = "Needs human review", "Vendor did NOT confirm the details on the call."
        return "Vendor pressed 2 and denied it. Sent to a person."
    if r["calls"] >= MAX_CALLS:
        r["status"], r["why"] = "Needs human review", f"No answer after {MAX_CALLS} calls."
        return f"No answer on call {r['calls']}. Sent to a person."
    return f"No answer on call {r['calls']}. Will try once more."
