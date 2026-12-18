import io, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import refund_leak as rl

HDR = "date,order_id,type,amount,currency,sku,reason,returned,customer\n"

def run(csv_text, *args):
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
        f.write(csv_text); path = f.name
    try:
        rows, skipped = rl.load(path)
        return rl.audit(rows), skipped
    finally:
        os.unlink(path)

def codes(findings): return [f["code"] for f in findings]

class TestAudit(unittest.TestCase):
    def test_clean(self):
        (f, s), _ = run(HDR + "2026-12-01,A1,sale,1000,USD,X,,,\n2026-12-05,A1,refund,20,USD,X,damaged,yes,a@x.com\n")
        self.assertEqual(f, []); self.assertEqual(s["refund_rate_pct"], 2.0)

    def test_refund_exceeds_sale(self):
        (f, s), _ = run(HDR + "2026-12-01,A1,sale,100,USD,X,,,\n2026-12-02,A1,refund,80,USD,X,,yes,\n2026-12-20,A1,refund,50,USD,X,,yes,\n")
        self.assertIn("REFUND_EXCEEDS_SALE", codes(f)); self.assertEqual(s["at_risk"], 30.0)

    def test_double_dip_critical(self):
        (f, s), _ = run(HDR + "2026-12-01,A1,sale,100,USD,X,,,\n2026-12-02,A1,refund,100,USD,X,,yes,\n2026-12-10,A1,chargeback,100,USD,X,,,\n")
        d = [x for x in f if x["code"] == "REFUND_AND_CHARGEBACK"][0]
        self.assertEqual(d["severity"], "critical"); self.assertEqual(s["at_risk"], 100.0)

    def test_refund_no_sale(self):
        (f, s), _ = run(HDR + "2026-12-02,A9,refund,40,USD,X,,yes,\n")
        self.assertIn("REFUND_NO_SALE", codes(f)); self.assertEqual(s["at_risk"], 40.0)

    def test_chargeback_no_sale(self):
        (f, _), _ = run(HDR + "2026-12-02,A9,chargeback,40,USD,X,,,\n")
        self.assertIn("CHARGEBACK_NO_SALE", codes(f))

    def test_duplicate_refund(self):
        (f, _), _ = run(HDR + "2026-12-01,A1,sale,300,USD,X,,,\n2026-12-02,A1,refund,50,USD,X,,yes,\n2026-12-03,A1,refund,50,USD,X,,yes,\n")
        self.assertIn("DUPLICATE_REFUND", codes(f))

    def test_duplicate_not_when_far_apart(self):
        (f, _), _ = run(HDR + "2026-12-01,A1,sale,300,USD,X,,,\n2026-12-02,A1,refund,50,USD,X,,yes,\n2026-12-20,A1,refund,50,USD,X,,yes,\n")
        self.assertNotIn("DUPLICATE_REFUND", codes(f))

    def test_late_refund(self):
        (f, _), _ = run(HDR + "2026-01-01,A1,sale,100,USD,X,,,\n2026-12-01,A1,refund,10,USD,X,,yes,\n")
        self.assertIn("LATE_REFUND", codes(f))

    def test_no_return_high_value(self):
        (f, _), _ = run(HDR + "2026-12-01,A1,sale,500,USD,X,,,\n2026-12-02,A1,refund,500,USD,X,,no,\n")
        self.assertIn("NO_RETURN_HIGH_VALUE", codes(f))

    def test_no_return_unknown_not_flagged(self):
        (f, _), _ = run("date,order_id,type,amount\n2026-12-01,A1,sale,500\n2026-12-02,A1,refund,500\n")
        self.assertNotIn("NO_RETURN_HIGH_VALUE", codes(f))

    def test_currency_mismatch(self):
        (f, _), _ = run(HDR + "2026-12-01,A1,sale,100,USD,X,,,\n2026-12-02,A1,refund,10,EUR,X,,yes,\n")
        self.assertIn("CURRENCY_MISMATCH", codes(f))

    def test_chargeback_rate_high(self):
        rows = "".join(f"2026-12-01,A{i},sale,100,USD,X,,,\n" for i in range(50))
        rows += "2026-12-02,A0,chargeback,100,USD,X,,,\n"
        (f, s), _ = run(HDR + rows)
        self.assertIn("CHARGEBACK_RATE_HIGH", codes(f)); self.assertEqual(s["chargeback_rate_pct"], 2.0)

    def test_chargeback_rate_elevated(self):
        rows = "".join(f"2026-12-01,A{i},sale,100,USD,X,,,\n" for i in range(150))
        rows += "2026-12-02,A0,chargeback,100,USD,X,,,\n"
        (f, _), _ = run(HDR + rows)
        self.assertIn("CHARGEBACK_RATE_ELEVATED", codes(f))

    def test_refund_rate_high(self):
        (f, _), _ = run(HDR + "2026-12-01,A1,sale,100,USD,X,,,\n2026-12-02,A1,refund,50,USD,X,,yes,\n")
        self.assertIn("REFUND_RATE_HIGH", codes(f))

    def test_repeat_refunder(self):
        rows = ""
        for i in range(4):
            rows += f"2026-12-01,A{i},sale,100,USD,X,,,bad@x.com\n2026-12-02,A{i},refund,10,USD,X,,yes,bad@x.com\n"
        (f, _), _ = run(HDR + rows)
        self.assertIn("REPEAT_REFUNDER", codes(f))

    def test_reason_concentration(self):
        rows = "2026-12-01,A0,sale,10000,USD,X,,,\n"
        for i in range(6):
            rows += f"2026-12-02,B{i},sale,100,USD,X,,,\n2026-12-03,B{i},refund,5,USD,X,damaged,yes,\n"
        (f, _), _ = run(HDR + rows)
        self.assertIn("REASON_CONCENTRATION", codes(f))

    def test_chinese_headers_and_types(self):
        (f, s), _ = run("日期,订单号,类型,金额,币种,退款原因,已退货\n2026-12-01,A1,销售,100,USD,,\n2026-12-02,A1,退款,150,USD,损坏,是\n")
        self.assertIn("REFUND_EXCEEDS_SALE", codes(f))

    def test_negative_refund_amount_normalized(self):
        (f, s), _ = run(HDR + "2026-12-01,A1,sale,100,USD,X,,,\n2026-12-02,A1,refund,-30,USD,X,,yes,\n")
        self.assertEqual(s["refunds_total"], 30.0)

    def test_invalid_rows_skipped(self):
        (f, s), skipped = run(HDR + "bad,A1,sale,100,USD,X,,,\n2026-12-01,A1,sale,abc,USD,X,,,\n2026-12-01,A1,weird,100,USD,X,,,\n2026-12-01,A1,sale,100,USD,X,,,\n")
        self.assertEqual(skipped, 3); self.assertEqual(s["sales"], 1)

    def test_missing_column_raises(self):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as fh:
            fh.write("date,amount\n2026-12-01,5\n"); p = fh.name
        try:
            with self.assertRaises(ValueError): rl.load(p)
        finally: os.unlink(p)

    def test_parse_amount_variants(self):
        self.assertEqual(rl.parse_amount("$1,234.50"), 1234.50)
        self.assertEqual(rl.parse_amount("(50)"), -50.0)
        self.assertIsNone(rl.parse_amount("nan")); self.assertIsNone(rl.parse_amount("inf"))

    def test_parse_date_variants(self):
        self.assertEqual(str(rl.parse_date("2026/12/01")), "2026-12-01")
        self.assertEqual(str(rl.parse_date("2026-12-01T10:00:00")), "2026-12-01")
        self.assertIsNone(rl.parse_date("nope"))

class TestCLI(unittest.TestCase):
    def _file(self, text):
        fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
        fh.write(text); fh.close(); self.addCleanup(os.unlink, fh.name); return fh.name

    def test_exit_clean(self):
        p = self._file(HDR + "2026-12-01,A1,sale,1000,USD,X,,,\n")
        self.assertEqual(rl.main([p]), 0)

    def test_exit_findings(self):
        p = self._file(HDR + "2026-12-01,A1,sale,100,USD,X,,,\n2026-12-02,A1,refund,150,USD,X,,yes,\n")
        self.assertEqual(rl.main([p]), 3)

    def test_exit_bad_input(self):
        self.assertEqual(rl.main(["/nonexistent/x.csv"]), 2)

    def test_fail_on_medium(self):
        p = self._file(HDR + "2026-01-01,A1,sale,1000,USD,X,,,\n2026-12-01,A1,refund,10,USD,X,,yes,\n")
        self.assertEqual(rl.main([p]), 0)
        self.assertEqual(rl.main([p, "--fail-on", "medium"]), 3)

    def test_json_output(self):
        p = self._file(HDR + "2026-12-01,A1,sale,100,USD,X,,,\n")
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(rl.main([p, "--json"]), 0)
        self.assertEqual(json.loads(buf.getvalue())["summary"]["sales"], 1)

    def test_csv_out(self):
        p = self._file(HDR + "2026-12-01,A1,sale,100,USD,X,,,\n2026-12-02,A1,refund,150,USD,X,,yes,\n")
        out = p + ".out.csv"; self.addCleanup(lambda: os.path.exists(out) and os.unlink(out))
        self.assertEqual(rl.main([p, "--csv-out", out]), 3)
        self.assertIn("REFUND_EXCEEDS_SALE", open(out).read())

if __name__ == "__main__":
    unittest.main()
