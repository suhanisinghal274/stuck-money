# What is real and what is assumed

All payments, merchants, partners and faults are synthetic. I have no knowledge of Stripe's internal systems.

## Taken from public sources (checked 25 December 2026)

| Fact | Source |
|---|---|
| PayNow: SGD only, Singapore only, no dispute process. Funds available after 1 day, counted in business days | [PayNow](https://docs.stripe.com/payments/paynow), [payouts](https://docs.stripe.com/payouts) |
| FPX: MYR only, no dispute process, up to 5 business days, refunds normally take up to 14 days | [FPX](https://docs.stripe.com/payments/fpx) |
| Singapore: 7 calendar days for card funds. Japan: 4 business days once an account qualifies | [Settlement timing](https://docs.stripe.com/payouts) |
| JPY has no decimals: `500` means JPY 500 | [Currencies](https://docs.stripe.com/currencies) |
| Clearing accounts should return to zero; clearing, timeliness and completeness as separate checks | [Stripe's Ledger article](https://stripe.dev/blog/ledger-stripe-system-for-tracking-and-validating-money-movement) |
| Singapore holidays | [Ministry of Manpower](https://www.mom.gov.sg/employment-practices/public-holidays) |
| Japan holidays | Nager.Date public holiday data |
| Malaysia holidays, Kuala Lumpur | [qppstudio](https://www.qppstudio.net/public-holidays/malaysia-kuala-lumpur.htm), from November 2026 only. I assume no Kuala Lumpur holiday in October |

## My assumptions

- **When partners pay the platform:** PayNow and FPX 1 business day, Singapore cards 2, Japan cards 3. The public pages cover when merchants get funds, not this.
- **Other clearing times:** card refunds 5 business days, PayNow refunds 1 calendar day, disputes 2 to 3 business days, payouts 1 business day.
- **Fees, prices, volumes and fault frequency** are made up.
- **SGD equivalents** use fixed rates (MYR 0.30, JPY 0.0085) only to add three currencies into one number.
- Refunds and disputes reduce what a merchant is owed but are not deducted from the simulated payouts.
