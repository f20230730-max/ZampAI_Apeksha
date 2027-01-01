"""Made-up vendors. PANs use 0000, which is not a real PAN series, so nobody real is in here."""
from engine import DOCS, gstin_check_char


def gst(state, pan):
    x = f"{state}{pan}1Z"
    return x + gstin_check_char(x)


def v(legal, trade, pan, state_code, state, phone, bank, acc, ifsc, value, docs=DOCS, gst_pan=None):
    return dict(legal_name=legal, trade_name=trade, pan=pan, gstin=gst(state_code, gst_pan or pan),
                state=state, phone=phone, bank_name=bank, account=acc, ifsc=ifsc,
                monthly_value=value, docs=list(docs))


# Vendors we already pay
EXISTING = [
    v("Kaveri Print Works LLP", "Kaveri Prints", "AAKFK0000K", "29", "Karnataka", "9000000011",
      "Kaveri Print Works LLP", "500100200311", "DEMO0000101", 250000),
    v("Northline Logistics Private Limited", "Northline", "AANCN0000N", "06", "Haryana", "9000000022",
      "Northline Logistics Pvt Ltd", "500100200322", "DEMO0000102", 600000),
]

SAMPLES = {
    "1. Good vendor, messy typing": {**v("Meera Office Supplies Private Limited", "Meera Supplies", "AAMCM0000M", "29",
        "Karnataka", "+91 90000 00033", "M/s MEERA OFFICE SUPPLIES PVT. LTD.", "5001 0020 0333", "DEMO0000103", 150000),
        "pan": "aamcm 0000m"},
    "2. Bank account in trade name": v("RS Enterprises Private Limited", "Sharma Packaging", "AARCR0000R", "27",
        "Maharashtra", "9000000044", "Sharma Packaging", "500100200344", "DEMO0000104", 300000),
    "3. Existing vendor, new bank account": {**EXISTING[0], "account": "500100200999", "ifsc": "DEMO0000109"},
    "4. Two vendors, one bank account": v("Bluepeak Transport Private Limited", "Bluepeak", "AABCB0000B", "06",
        "Haryana", "9000000055", "Northline Logistics Pvt Ltd", "500100200322", "DEMO0000102", 400000),
    "5. Only the phone number changed": {**EXISTING[1], "phone": "9000000088"},
    "6. Perfect form, but the cheque disagrees": {**v("Arohan Packaging Private Limited", "Arohan Packaging", "AAECA0000A", "29",
        "Karnataka", "9000000111", "Arohan Packaging Pvt Ltd", "500100200411", "DEMO0000111", 350000),
        "doc": {"bank_name": "Vikram Traders", "account": "500100200777", "ifsc": "DEMO0000117"}},
    "Extra: PAN hidden in GSTIN is different": v("Zenith Hardware Private Limited", "Zenith Hardware", "AAZCZ0000Z", "27",
        "Maharashtra", "9000000077", "Zenith Hardware Pvt Ltd", "500100200377", "DEMO0000107", 200000, gst_pan="AAXCX0000X"),
    "Extra: Incomplete form": v("Tulsi Catering Services Private Limited", "Tulsi Catering", "AATCT0000T", "29",
        "Karnataka", "9000000066", "Tulsi Catering Services Private Limited", "50010", "DEMO0000106", 80000,
        docs=["PAN card", "GST certificate", "Invoice"]),
}
