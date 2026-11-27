# Operations: routing, budgets, and what to do when a number is over

Stage 5, task "Model routing and budgets" (lesson 5, §7 and §8). The runbook. Every
number here is measured by the service itself and has a budget beside it.

## Routing

Which calls go to the small model, which to the frontier model, and on what signal
(the draft's own confidence, the prompt's length, the purpose). What a failed
escalation does (the small answer stands). How a routing decision is visible (an event,
a span attribute, the ledger).

| Purpose | Default route | Escalates when | Measured saving |
|---|---|---|---|
| | | | |

## Budgets

| Budget | Target | Measured as | Today |
|---|---|---|---|
| Cost per transaction | | | |
| Latency p95 | | | |
| Availability | | | |

Per transaction, not per call, because a transaction is what the user pays for and
waits for. Over the process lifetime, because that is what one replica can know.

## When cost is over

Which calls dominate (read the ledger by purpose), and the three cheapest fixes in order.

## When latency is over

Open a trace and read which span is large; the usual suspects and what to do about each.

## When availability is over

Which breaker opened, what the last error was, and what degrades deliberately.
