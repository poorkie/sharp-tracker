---
agent:
  instructions: Use this search API to find relevant content across this site with keywords or natural-language queries, instead of crawling individual pages. Results are returned in Markdown.
  endpoint: https://docs.novig.com/.well-known/search?q={query}
  method: GET
  documentation: https://developers.cloudflare.com/ai-search/how-to/search-for-agents/
---

> ## Documentation Index
> Fetch the complete documentation index at: https://docs.novig.com/llms.txt
> Use this file to discover all available pages before exploring further.

# Executions

> Reconcile the parlays your maker filled, and check its open collateral.

Two routes show what your maker filled and what it still has at stake.
Both cover only the subaccount that signs the call.

| Route | Returns |
| - | - |
| [`GET /rfq/v3/executions`](https://docs.novig.com/api-reference/rfq/executions/list-your-executions) | The parlays your maker filled, newest first |
| [`GET /rfq/v3/collateral`](https://docs.novig.com/api-reference/rfq/executions/get-your-collateral) | Your collateral in parlays that haven't settled |

To watch every RFQ execution live, subscribe to `executions` on the [socket](https://docs.novig.com/api/rfq/socket.md#on-executions).

## Cash-outs you bought

`GET /rfq/v3/executions` lists the parlays you backed, your `makerSide` `no` fills. Pass `makerSide=yes` to list the [cash-outs](https://docs.novig.com/api/rfq/socket.md#cash-outs) you bought instead.
Each execution names its `makerSide` and `qty`. On a cash-out, `cost` is the price you paid and `userCost` what the user gave up.

`GET /rfq/v3/collateral` counts both sides: the collateral on parlays you backed, plus the price of cash-outs that haven't settled.
When you hold both the YES and the NO of the same contracts, we pay you \$0.01 per pair right away, and those pairs leave your collateral with what they cost you.
For example, \$61.11 backing 11,111 contracts plus \$36.00 for a 6,000-contract cash-out of it leaves 5,111 contracts open, which shows \$28.11027: 5,111 of 11,111 of the \$61.11.

YES and NO pair only within one subaccount. If you back a parlay in one subaccount and buy its cash-out in another, both stay open until the parlay settles.
To free your collateral early, bid from the subaccount that backed the parlay.

## Read a result

Each execution's `result` describes the parlay.
On a parlay you backed, a `loss` means the user lost and you won the pot.
On a cash-out you bought, you hold the parlay, so a `win` pays you.
[Settlement](https://docs.novig.com/api/rfq/settlement.md) explains each result.

## Page through your history

Pass the `next` value of one page as `after` to get the page after it.
The last page has no `next`.

## Catch up after a reconnect

On the socket, `offset` on each `executed` event goes up and skips numbers, so a jump doesn't show a missed execution.
After you reconnect, page `GET /rfq/v3/executions` from the newest until you reach an `rfqId` you already hold.

The listing holds only your own fills. A gap can also be fills by other makers, which no route lists.


This documentation is built and hosted on [Mintlify](https://mintlify.com), a developer documentation platform.