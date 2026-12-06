# Retrospective: web checkout launch

The new web checkout went live on 1 September 2025. We met a week later to look back at the launch. Present: the checkout squad, product, and one person from support.

## What went well

- The launch was on time, with no date slip after the plan was agreed in July.
- No data loss: every order placed during the cutover was found in the database and matched to a payment.
- The feature flags let us switch customers over in three steps, so we never had everybody on the new flow at once.
- Support had a short guide before the launch and used it.

## What went badly

- The payment provider timed out repeatedly during the first weekend. Many customers saw a spinner and then an error.
- 2.1 percent of carts were abandoned at the payment step, roughly double the usual rate.
- Alerting was missing: we found out about the timeouts from customer emails, not from our dashboards.
- Nobody owned the payment provider relationship during the weekend, so the first call to them came late.

## Actions

| Action | Owner | Due |
|---|---|---|
| Retry payment calls with backoff | Marcus | 19 September |
| Add an alert for payment timeouts | Tom | 12 September |
| Load test before every launch | Priya | next release |
| Name a weekend contact for the payment provider | Dana | 15 September |

## Notes

The team agreed that a launch is only finished when the dashboards and alerts are in place, not when the code is deployed.
