"""Makes plain test PDFs for the sample vendors. They are clearly marked as samples."""
import io
import zipfile

from fpdf import FPDF


def pdf(title, rows):
    p = FPDF(format="A5")
    p.add_page()
    p.set_font("Helvetica", "B", 10)
    p.cell(0, 8, "SAMPLE - made-up document for testing only", new_x="LMARGIN", new_y="NEXT")
    p.set_font("Helvetica", "B", 15)
    p.cell(0, 14, title, new_x="LMARGIN", new_y="NEXT")
    p.set_font("Helvetica", size=11)
    for k, x in rows:
        p.cell(0, 9, f"{k}: {x}", new_x="LMARGIN", new_y="NEXT")
    return bytes(p.output())


def files_for(s):
    """Documents for one sample. 'doc' holds details that differ from the typed form."""
    d = {**s, **s.get("doc", {})}
    out = {}
    if "PAN card" in s["docs"]:
        out["pan.pdf"] = pdf("Permanent Account Number", [("Name", d["legal_name"]), ("Number", d["pan"].upper().replace(" ", ""))])
    if "GST certificate" in s["docs"]:
        out["gst.pdf"] = pdf("GST Registration Certificate", [("GSTIN", d["gstin"]), ("Legal name", d["legal_name"]), ("Trade name", d["trade_name"])])
    if "Cancelled cheque" in s["docs"]:
        out["cheque.pdf"] = pdf("Cancelled Cheque", [("Account holder", d["bank_name"]), ("Account number", d["account"].replace(" ", "")), ("IFSC", d["ifsc"])])
    if "Invoice" in s["docs"]:
        out["bank_proof.pdf"] = pdf("Tax Invoice", [("Invoice no", "INV-104"), ("Amount", "Rs 42,000")])
    return out


def zip_of(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, x in files.items():
            z.writestr(n, x)
    return b.getvalue()
