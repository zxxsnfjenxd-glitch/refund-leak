# refund-leak

Offline audit of e-commerce refunds & chargebacks. Point it at a transactions
CSV exported from Shopify / Stripe / WooCommerce / your ERP and it flags the
money leaks hosted dashboards bury: refunds exceeding the sale, refund +
chargeback double-dips, refunds with no matching sale, duplicate refunds,
late refunds, high-value refunds with no return received, currency
mismatches, repeat refunders, and chargeback/refund rates above common
card-network monitoring thresholds (default chargeback threshold 0.9%).

Zero dependencies (Python 3.9+ stdlib only), no network, no account. Your
order data never leaves the machine — that is the point: chargeback-alert
SaaS tools charge per alert / per month and require connecting your store;
this runs in cron/CI on the export you already have.

## Usage

```bash
python3 refund_leak.py transactions.csv
python3 refund_leak.py transactions.csv --json
python3 refund_leak.py transactions.csv --csv-out findings.csv --fail-on medium
python3 refund_leak.py examples/dirty.csv   # exit 3, at-risk 260.00
python3 refund_leak.py examples/clean.csv   # exit 0
```

Exit codes: `0` no finding at/above `--fail-on` (default `high`),
`3` findings, `2` bad input. Options: `--cb-threshold`,
`--refund-rate-threshold`, `--late-days`, `--no-return-min`.

Input columns (English or Chinese headers): `date, order_id, type, amount`
required; `currency, sku, reason, returned, customer` optional.
`type` ∈ sale/refund/chargeback (销售/退款/拒付 also accepted). Amounts may
be signed; refunds/chargebacks are taken as absolute values.

## Findings

| Code | Severity | Meaning |
|---|---|---|
| REFUND_EXCEEDS_SALE | critical | Refunds for an order exceed its sale total |
| REFUND_AND_CHARGEBACK | critical/high | Same order refunded and charged back (double-dip) |
| REFUND_NO_SALE / CHARGEBACK_NO_SALE | high | Money out with no matching sale row |
| DUPLICATE_REFUND | high | Same amount refunded twice within 3 days |
| CHARGEBACK_RATE_HIGH | high | Chargeback rate above threshold (default 0.9%) |
| CHARGEBACK_RATE_ELEVATED / REFUND_RATE_HIGH | medium | Rate over half the threshold / over 10% |
| LATE_REFUND | medium | Refund beyond policy window (default 90 days) |
| NO_RETURN_HIGH_VALUE | medium | Refund ≥ 200 with `returned=no` |
| CURRENCY_MISMATCH | medium | Refund currency ≠ sale currency |
| REPEAT_REFUNDER | medium | Customer refunds ≥ 50% of their orders (≥3 refunds) |
| REASON_CONCENTRATION | low | One reason is >50% of refunds |

`at_risk` sums the excess / unmatched / double-dip amounts (approximate,
de-duplicated where findings overlap).

## Limitations

Heuristic audit, not accounting or legal advice. Thresholds are configurable
defaults, not a guarantee of any card network's current program rules —
verify with your processor. It only sees rows you export: a refund whose
sale predates the export window will read as REFUND_NO_SALE. Blank
`returned` means unknown and is not flagged. Multi-currency totals are
summed as-is; split exports by currency for exact rates.

## Tests

```bash
python3 -m unittest discover -s tests   # 28 tests
```

## Support / monetization

Free and open source (MIT). If it saves you a double-dip, donations in
crypto are welcome:

- EVM / Base: `0xA1F1941506de0ba53f35EEF613EEB40AB5a38CAf`
- TRON: `TDu5so5PQ1myMa8BCm77onFMkUWFXh3ie2`

Roadmap to revenue: (1) open source + crypto donations; (2) paid one-off
audit reports (USDC per report) for stores that send an export; (3) hosted
weekly monitoring / x402 pay-per-check API for agencies managing many stores.

Built with AI assistance; reviewed and tested before release.

---

# refund-leak（中文）

电商退款与拒付离线审计工具。把 Shopify / Stripe / WooCommerce / ERP 导出的
交易 CSV 喂给它，它会揪出托管仪表盘里埋没的漏钱点：退款超过订单金额、
退款+拒付双重赔付（double-dip）、无对应销售记录的退款、重复退款、超期
退款、高金额未退货退款、币种不一致、惯犯退款客户，以及拒付率/退款率
超过卡组织常见监控阈值（拒付率默认 0.9%）。

零依赖（仅 Python 3.9+ 标准库）、不联网、不注册。订单数据不出本机——
这正是卖点：拒付告警 SaaS 按条/按月收费且要绑定店铺，本工具直接跑在
你已有的导出文件上，可挂 cron/CI。

用法、退出码（0 干净 / 3 有发现 / 2 输入错误）、发现代码表见上文英文版。
表头支持中文（日期/订单号/类型/金额/币种/退款原因/已退货），类型支持
销售/退款/拒付。

局限：启发式审计，非会计或法律意见；阈值为可配置默认值，不保证与卡组织
现行规则一致，请向收单机构核实；导出窗口之前的销售不在数据内会误报
REFUND_NO_SALE；`returned` 留空视为未知不报警；多币种金额直接相加，
精确费率请按币种拆分导出。

变现路径：开源 + 加密捐赠（地址见上）→ USDC 按份付费审计报告 →
托管周度监控 / x402 按次 API（面向代运营多店铺的服务商）。
本工具由 AI 辅助构建，发布前经人工复核与测试。
