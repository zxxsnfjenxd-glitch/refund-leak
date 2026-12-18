#!/usr/bin/env python3
"""refund-leak: offline audit of e-commerce refunds & chargebacks.

Reads a transactions CSV (sale / refund / chargeback rows) and flags money
leaks: refunds exceeding the sale, refund+chargeback double-dips, refunds
with no matching sale, duplicate refunds, late refunds, high-value refunds
with no return, currency mismatches, and chargeback/refund rates above
common card-network monitoring thresholds. Zero dependencies, no network,
your order data never leaves the machine.

Exit codes: 0 = no finding at/above --fail-on, 3 = findings, 2 = bad input.
"""
import argparse, csv, json, math, sys
from collections import Counter, defaultdict
from datetime import date, datetime

__version__ = "0.1.0"
SEV = {"low": 1, "medium": 2, "high": 3, "critical": 4}

ALIASES = {
    "date": ["date", "created", "created_at", "transaction_date", "日期", "交易日期", "时间"],
    "order_id": ["order_id", "order", "order_number", "订单号", "订单", "订单编号"],
    "type": ["type", "kind", "transaction_type", "类型", "交易类型"],
    "amount": ["amount", "total", "value", "金额", "交易金额"],
    "currency": ["currency", "ccy", "币种", "货币"],
    "sku": ["sku", "product", "item", "商品", "产品", "货号"],
    "reason": ["reason", "refund_reason", "原因", "退款原因"],
    "returned": ["returned", "return_received", "是否退货", "已退货", "退货"],
    "customer": ["customer", "email", "buyer", "客户", "买家", "邮箱"],
}
TYPE_MAP = {
    "sale": "sale", "order": "sale", "payment": "sale", "charge": "sale",
    "销售": "sale", "订单": "sale", "付款": "sale", "收款": "sale",
    "refund": "refund", "return": "refund", "退款": "refund", "退货退款": "refund",
    "chargeback": "chargeback", "dispute": "chargeback", "拒付": "chargeback", "争议": "chargeback",
}
TRUE = {"1", "true", "yes", "y", "是", "已退", "已退货"}
FALSE = {"0", "false", "no", "n", "否", "未退", "未退货"}


def parse_date(s):
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                "%m/%d/%Y", "%d/%m/%Y", "%Y年%m月%d日"):
        try:
            return datetime.strptime(s[:19] if "T" in s or " " in s else s, fmt).date()
        except ValueError:
            continue
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def parse_amount(s):
    if s is None:
        return None
    t = str(s).strip().replace(",", "").replace("$", "").replace("¥", "").replace("€", "")
    if t.startswith("(") and t.endswith(")"):
        t = "-" + t[1:-1]
    try:
        v = float(t)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def load(path):
    """Return (rows, skipped). Raises ValueError on unusable file."""
    fh = sys.stdin if path == "-" else open(path, newline="", encoding="utf-8-sig")
    try:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError("empty CSV / no header")
        col = {}
        lowered = { (f or "").strip().lower(): f for f in reader.fieldnames }
        for field, names in ALIASES.items():
            for n in names:
                if n.lower() in lowered:
                    col[field] = lowered[n.lower()]
                    break
        missing = [f for f in ("date", "order_id", "type", "amount") if f not in col]
        if missing:
            raise ValueError(f"missing required column(s): {', '.join(missing)}")
        rows, skipped = [], 0
        for i, raw in enumerate(reader, start=2):
            d = parse_date(raw.get(col["date"]))
            amt = parse_amount(raw.get(col["amount"]))
            typ = TYPE_MAP.get(str(raw.get(col["type"]) or "").strip().lower())
            oid = str(raw.get(col["order_id"]) or "").strip()
            if d is None or amt is None or amt == 0 or typ is None or not oid:
                skipped += 1
                continue
            ret_raw = str(raw.get(col["returned"]) or "").strip().lower() if "returned" in col else None
            rows.append({
                "line": i, "date": d, "order_id": oid, "type": typ,
                "amount": abs(amt),
                "currency": (str(raw.get(col["currency"]) or "").strip().upper() or "USD")
                            if "currency" in col else "USD",
                "sku": str(raw.get(col["sku"]) or "").strip() if "sku" in col else "",
                "reason": str(raw.get(col["reason"]) or "").strip() if "reason" in col else "",
                "returned": True if ret_raw in TRUE else (False if ret_raw in FALSE else None),
                "customer": str(raw.get(col["customer"]) or "").strip().lower()
                            if "customer" in col else "",
            })
        return rows, skipped
    finally:
        if fh is not sys.stdin:
            fh.close()


def audit(rows, cb_threshold=0.9, refund_rate_threshold=10.0,
          late_days=90, no_return_min=200.0):
    findings = []
    def add(code, sev, order_id, amount, detail):
        findings.append({"code": code, "severity": sev, "order_id": order_id,
                         "amount": round(amount, 2), "detail": detail})

    by_order = defaultdict(list)
    for r in rows:
        by_order[r["order_id"]].append(r)
    sales = [r for r in rows if r["type"] == "sale"]
    refunds = [r for r in rows if r["type"] == "refund"]
    cbs = [r for r in rows if r["type"] == "chargeback"]
    at_risk = 0.0

    for oid, rs in sorted(by_order.items()):
        s = [r for r in rs if r["type"] == "sale"]
        rf = sorted((r for r in rs if r["type"] == "refund"), key=lambda r: r["date"])
        cb = [r for r in rs if r["type"] == "chargeback"]
        sale_total = sum(r["amount"] for r in s)
        refund_total = sum(r["amount"] for r in rf)
        cb_total = sum(r["amount"] for r in cb)
        sale_ccy = Counter(r["currency"] for r in s).most_common(1)[0][0] if s else None

        if rf and not s:
            add("REFUND_NO_SALE", "high", oid, refund_total,
                f"{len(rf)} refund(s) totalling {refund_total:.2f} with no matching sale row")
            at_risk += refund_total
        if cb and not s:
            add("CHARGEBACK_NO_SALE", "high", oid, cb_total,
                f"{len(cb)} chargeback(s) totalling {cb_total:.2f} with no matching sale row")
            at_risk += cb_total
        if s and refund_total > sale_total + 0.005:
            excess = refund_total - sale_total
            add("REFUND_EXCEEDS_SALE", "critical", oid, excess,
                f"refunds {refund_total:.2f} exceed sale {sale_total:.2f} by {excess:.2f}")
            at_risk += excess
        if rf and cb:
            combined = refund_total + cb_total
            sev = "critical" if s and combined > sale_total + 0.005 else "high"
            add("REFUND_AND_CHARGEBACK", sev, oid, min(refund_total, cb_total),
                f"order was both refunded ({refund_total:.2f}) and charged back "
                f"({cb_total:.2f}); possible double-dip, represent the refund evidence")
            if s and combined > sale_total + 0.005:
                at_risk += combined - sale_total - max(0.0, refund_total - sale_total)
        # duplicate refunds: same amount within 3 days
        for a, b in zip(rf, rf[1:]):
            if abs(a["amount"] - b["amount"]) < 0.005 and (b["date"] - a["date"]).days <= 3:
                add("DUPLICATE_REFUND", "high", oid, b["amount"],
                    f"two refunds of {b['amount']:.2f} on {a['date']} and {b['date']}")
        if s:
            first_sale = min(r["date"] for r in s)
            for r in rf:
                if (r["date"] - first_sale).days > late_days:
                    add("LATE_REFUND", "medium", oid, r["amount"],
                        f"refund {r['amount']:.2f} {(r['date']-first_sale).days} days after sale "
                        f"(policy window {late_days}d)")
                if sale_ccy and r["currency"] != sale_ccy:
                    add("CURRENCY_MISMATCH", "medium", oid, r["amount"],
                        f"refund currency {r['currency']} != sale currency {sale_ccy}")
        for r in rf:
            if r["amount"] >= no_return_min and r["returned"] is False:
                add("NO_RETURN_HIGH_VALUE", "medium", oid, r["amount"],
                    f"refund {r['amount']:.2f} >= {no_return_min:.2f} with no return received")

    # repeat-refund customers
    cust_refunds = Counter(r["customer"] for r in refunds if r["customer"])
    cust_sales = Counter(r["customer"] for r in sales if r["customer"])
    for cust, n in sorted(cust_refunds.items()):
        if n >= 3 and cust_sales.get(cust, 0) and n / cust_sales[cust] >= 0.5:
            amt = sum(r["amount"] for r in refunds if r["customer"] == cust)
            add("REPEAT_REFUNDER", "medium", "", amt,
                f"customer {cust}: {n} refunds on {cust_sales[cust]} sale(s)")

    sale_total = sum(r["amount"] for r in sales)
    refund_total = sum(r["amount"] for r in refunds)
    cb_rate = (len(cbs) / len(sales) * 100) if sales else 0.0
    refund_rate = (refund_total / sale_total * 100) if sale_total else 0.0
    if sales and cb_rate > cb_threshold:
        add("CHARGEBACK_RATE_HIGH", "high", "", sum(r["amount"] for r in cbs),
            f"chargeback rate {cb_rate:.2f}% ({len(cbs)}/{len(sales)}) above {cb_threshold}% "
            f"monitoring threshold; card networks may fine or terminate")
    elif sales and cb_rate > cb_threshold / 2 and cbs:
        add("CHARGEBACK_RATE_ELEVATED", "medium", "", sum(r["amount"] for r in cbs),
            f"chargeback rate {cb_rate:.2f}% ({len(cbs)}/{len(sales)}), over half the "
            f"{cb_threshold}% threshold")
    if sale_total and refund_rate > refund_rate_threshold:
        add("REFUND_RATE_HIGH", "medium", "", refund_total,
            f"refund rate {refund_rate:.1f}% of sales amount above {refund_rate_threshold}%")
    reasons = Counter(r["reason"].lower() for r in refunds if r["reason"])
    if reasons and len(refunds) >= 5:
        top, n = reasons.most_common(1)[0]
        if n / len(refunds) > 0.5:
            add("REASON_CONCENTRATION", "low", "", 0.0,
                f"reason '{top}' is {n}/{len(refunds)} refunds; fix the root cause first")

    findings.sort(key=lambda f: (-SEV[f["severity"]], f["code"], f["order_id"]))
    summary = {
        "sales": len(sales), "sales_total": round(sale_total, 2),
        "refunds": len(refunds), "refunds_total": round(refund_total, 2),
        "chargebacks": len(cbs), "chargebacks_total": round(sum(r["amount"] for r in cbs), 2),
        "refund_rate_pct": round(refund_rate, 2), "chargeback_rate_pct": round(cb_rate, 3),
        "at_risk": round(at_risk, 2),
        "currencies": sorted({r["currency"] for r in rows}),
        "findings": len(findings),
        "by_severity": dict(Counter(f["severity"] for f in findings)),
    }
    return findings, summary


def main(argv=None):
    p = argparse.ArgumentParser(prog="refund-leak", description=__doc__)
    p.add_argument("csv", help="transactions CSV path, or - for stdin")
    p.add_argument("--json", action="store_true", help="emit JSON")
    p.add_argument("--csv-out", help="write findings to this CSV path")
    p.add_argument("--fail-on", choices=list(SEV), default="high",
                   help="minimum severity that exits 3 (default high)")
    p.add_argument("--cb-threshold", type=float, default=0.9,
                   help="chargeback-rate %% threshold (default 0.9)")
    p.add_argument("--refund-rate-threshold", type=float, default=10.0)
    p.add_argument("--late-days", type=int, default=90)
    p.add_argument("--no-return-min", type=float, default=200.0)
    p.add_argument("--version", action="version", version=f"refund-leak {__version__}")
    a = p.parse_args(argv)
    for name in ("cb_threshold", "refund_rate_threshold", "no_return_min"):
        v = getattr(a, name)
        if not math.isfinite(v) or v < 0:
            p.error(f"--{name.replace('_','-')} must be a finite non-negative number")
    if a.late_days < 0:
        p.error("--late-days must be non-negative")
    try:
        rows, skipped = load(a.csv)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if not rows:
        print("error: no valid transaction rows", file=sys.stderr)
        return 2
    findings, summary = audit(rows, a.cb_threshold, a.refund_rate_threshold,
                              a.late_days, a.no_return_min)
    summary["skipped_rows"] = skipped
    if a.csv_out:
        try:
            with open(a.csv_out, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["code", "severity", "order_id", "amount", "detail"])
                w.writeheader(); w.writerows(findings)
        except OSError as e:
            print(f"error: cannot write --csv-out: {e}", file=sys.stderr)
            return 2
    if a.json:
        print(json.dumps({"summary": summary, "findings": findings},
                         ensure_ascii=False, indent=2))
    else:
        print(f"sales {summary['sales']} ({summary['sales_total']:.2f})  "
              f"refunds {summary['refunds']} ({summary['refunds_total']:.2f}, "
              f"{summary['refund_rate_pct']}%)  "
              f"chargebacks {summary['chargebacks']} ({summary['chargeback_rate_pct']}%)  "
              f"at-risk {summary['at_risk']:.2f}")
        if skipped:
            print(f"warning: {skipped} invalid row(s) skipped", file=sys.stderr)
        for f in findings:
            print(f"[{f['severity'].upper()}] {f['code']} {f['order_id'] or '-'} "
                  f"{f['amount']:.2f}  {f['detail']}")
        if not findings:
            print("no findings")
    return 3 if any(SEV[f["severity"]] >= SEV[a.fail_on] for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
