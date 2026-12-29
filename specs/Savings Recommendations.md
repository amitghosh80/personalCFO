# Flow 6: Savings Recommendations

**Linear:** AMI-87 · **Status:** Draft for review · **Date:** 2026-12-28 · **Revised:** 2026-12-29 (materiality pass, see below)

## Summary

personalCFO shows people where their money went, but not what they could change. This feature finds spending patterns in a user's own statements and suggests up to three specific changes, each with an estimated monthly saving. The user can accept one, and later imports show whether spending actually fell.

Every number comes from the user's own transactions. There are no outside prices and no generic budgeting tips.

**Revision note:** the first implementation pass surfaced a technically-correct but trivial suggestion ($7.99/month) as the only card for a real account, because it was the single biggest thing inside the original four patterns' scope for that user — dining and rideshare didn't trigger at all, and fees/housing/debt are out of scope. This revision adds a materiality gate (nothing trivial is ever shown, full stop), a fifth pattern (fees & interest, often the single largest *in-scope* lever), and combines subscription overlaps into one card instead of picking only the single biggest service type.

## Decisions made

| Decision | Choice | Consequence |
|---|---|---|
| Source of savings numbers | User's own data only | No "a transit pass is ~$100/mo" claims, no price table, no location needed |
| Patterns in v1 | Dining, subscription overlap, rideshare, small frequent purchases, fees & interest | Five detection rules, each with its own tests |
| Materiality | A card must clear an absolute floor **and** a 1% of total-monthly-spend floor | Trivial finds are suppressed entirely, not shown as a small win |
| Subscription overlap | One combined card summing every qualifying overlap group, not one card per service type | The number reflects the whole opportunity, not just the largest slice |
| Surface | Overview section and Ask CFO | One engine serves both, so the numbers always match |
| User action | Accept and track, or "Not for me" | One new table |

These choices rule out AMI-87's original transit-pass and content-library examples, which need outside data. The subscription and dining examples survive in modified form.

## Goals

- Show a user with 3 or more complete months at least one specific, evidence-backed suggestion when a qualifying pattern exists.
- Show nothing, with a reason, when the data doesn't support a suggestion.
- Report actual results against the target after the user accepts.

## Non-goals (v1)

- Outside prices, live price lookups, or named competitor products
- Price increases, free trials and unused subscriptions (AMI-63)
- Budgets, forecasting, or advice on debt, insurance, housing or investments. The fees & interest pattern only targets avoidable penalty/service fees and interest already charged — never a suggestion about restructuring, refinancing, or paying down debt.
- Emails or push notifications
- Inferring sensitive traits. Health, pharmacy, alcohol, gambling, donations and childcare are never used.
- AI-written card text. Cards use fixed templates, so they add no model cost.

## User experience

### Overview section

A **Ways to spend less** section sits directly below Financial Profile. It holds up to three cards, at most one per pattern.

> **Dining out: about $130/month less**
> You've averaged $540/month on restaurants over the last 3 complete months. In February you spent $410.
> *Based on 41 transactions, Feb–Jul · High confidence*
> **[I'll try this]** **[Not for me]** · See transactions · Ask CFO

Rules for the copy:

- State what happened, then the option. Never "you should", "overspending" or "wasteful".
- Name the period and the number of transactions behind every figure.
- Say "about" for estimates.
- Annualize only subscriptions, which are fixed charges.
- Reuse the existing "not financial advice" line.

### After accepting

The card becomes a tracker: **"Target: $410/month. First result: January, once you import that month's statements."**

Tracking starts with the first full calendar month after acceptance. A user who accepts on December 28 and imports December statements next week won't see a result yet, so the card must say which month counts.

| State | Condition |
|---|---|
| Waiting | No eligible month since acceptance |
| Met | Actual is at or below target |
| Partly there | At least 25% of the planned saving was achieved |
| No change yet | Anything else |

After three measured months the goal closes. The user can stop tracking at any time.

### "Not for me"

Hides that suggestion for 180 days, with an immediate Undo. No reason is required.

### Ask CFO

"How can I cut my spending?" calls the same engine through a new tool. Ask CFO explains the results and may not add suggestions of its own.

### Empty states

| Situation | What the user sees |
|---|---|
| Fewer than 3 eligible months | "Import N more complete months to get suggestions." |
| Too much uncategorized spending | Link to Review Queue |
| Enough data, nothing qualifies | "No clear savings patterns in your recent spending." |
| No transactions | Section is hidden |

## Detection rules

### Shared rules

- **Ledger:** `load_ledger` and `is_spending_txn`. No new ledger math.
- **Eligible month:** complete under `month_completeness`, **and** every account that contributes to the pattern has transactions in that month. Without the second check, a missing card statement looks like a cheap month and creates a false saving.
- **Window:** the last 3 eligible months give the recent average. Look back up to 6 for a lower month.
- **Data gate:** no cards when `uncategorized_status` reports the user is over threshold.
- **Fixed bills:** transactions in `detect_commitments` are excluded from every pattern except subscriptions. (Fee transactions are never commitment-eligible in the first place, so this doesn't interact with the fees pattern.)
- **No double counting:** a transaction can support only one pattern. Delivery orders count under frequent purchases, not dining.
- **Minimum saving (absolute floor):** $30/month, or $10/month for subscriptions.
- **Minimum saving (relative floor):** also at least 1% of the user's total monthly spend over the same window, whichever is bigger. A card must clear *both* floors. Total monthly spend is the average of `is_spending_txn` totals across the window's eligible months — no new dependency, it's already in the loaded ledger.

### How savings are estimated

1. **Your own lower month (preferred).** Target is the second-lowest eligible month when there are 4 or more, or the lowest when there are 3. The second-lowest avoids anchoring on a fluke. Skip if that month is under 50% of the recent average, since it was probably atypical. Saving = recent average − target.
2. **Fewer purchases (fallback).** Reduce monthly count by one in four, rounded down, minimum one. Saving = purchases removed × median purchase.
3. **Full elimination (fees only).** Fees and interest are waste, not a lifestyle choice — there's no "fewer fees" habit to cut. Target is always $0. Saving = the recent average fee/interest total itself.

### Pattern rules

| Pattern | Matches | Trigger | Estimate |
|---|---|---|---|
| **Dining out** | `restaurant`, `fast_food`, excluding delivery | ≥ 4 visits/month | Lower month, else fewer visits |
| **Subscription overlap** | ≥ 2 active commitments of the same service type, for every qualifying type, combined into one card | Same type: video, music, audiobooks, cloud storage or news | Sum, across every qualifying type, of the cheapest commitment in that type's group |
| **Rideshare** | `rideshare`, excluding Uber Eats | ≥ 4 rides/month | Lower month, else fewer rides |
| **Frequent purchases** | Coffee, delivery, convenience, marketplace, each judged separately | ≥ 8/month. Median ≤ $30, except delivery | Lower month, else fewer purchases |
| **Fees & interest** | Overdraft, late, bank, and card fees, plus interest charges (`profile_engine`'s existing fee detection, promoted to a shared, public function instead of duplicated) | Any amount in the window that clears the materiality floor | Full elimination — target $0 |

Notes:

- **Dining** also shows grocery spending for the same months. Fewer restaurant meals usually means more groceries, so the card says "before any extra groceries".
- **Rideshare** may compare against transit only when the user has 4 or more transit fares of their own, using their median fare. It never says "commute", because statements carry no trip purpose or time.
- **Subscriptions** list every overlapping group and every service within it, and let the user decide which to drop. We don't know what they watch, so the card never says one is unused. One card total, even if 3 different service types all qualify — the title and number cover the combined opportunity, not just the biggest single group. A card for this pattern is only produced once all qualifying groups clear the materiality floor *as a sum*; an individual group's own saving may be below the floor and still count toward the total.
- **Fees & interest** doesn't use "visits per month" or a lower-month comparison — a single $40 overdraft fee is just as real and just as avoidable as four $10 ones. The card lists each fee/interest transaction, not a category total, so "every figure traces to its supporting transactions" still holds.

### Worked examples

| Pattern | Data | Result |
|---|---|---|
| Dining | Feb–Jul: $410, $380, $430, $520, $560, $540 | Recent average $540. Second-lowest $410. **Saving $130/month** |
| Rideshare | 18 rides/month, median $19, no lower month | 4 fewer rides × $19. **Saving $76/month** |
| Subscriptions, one group | Video: $17.99, $10.99, $7.99 | Cheapest is $7.99. **Saving $7.99/month, $95.88/year** |
| Subscriptions, combined | Video: $17.99, $10.99, $7.99 (cheapest $7.99). Music: $12.99, $9.99 (cheapest $9.99) | Two groups both qualify. **Saving $17.98/month, $215.76/year combined** — not just the $9.99 music group alone |
| Fees & interest | 3 overdraft fees ($35 each) + 1 late fee ($29) over the window, averaging $43.75/month | Target $0. **Saving $43.75/month** |

A standalone $7.99/month subscription find like the single-group row above no longer reaches a card on its own — it's under the new $10 subscription floor and almost certainly under the 1% of total-spend floor too. It only ever surfaces as part of a combined total, as in the second row.

### Confidence and ranking

| Factor | Points |
|---|---|
| 6 eligible months / 3–5 | 0.30 / 0.15 |
| ≥ 8 supporting transactions / 4–7 | 0.25 / 0.15 |
| Under 5% of spending transactions uncategorized / 5–10% | 0.25 / 0.15 |
| Lower-month, exact subscription price, or full fee elimination / fewer purchases | 0.20 / 0.10 |

Labels use the existing thresholds. Cards below 0.55 are not shown. Rank by saving × confidence.

The combined subscriptions card's confidence is a saving-weighted average across its component groups — a card combining one high-confidence group and one low-confidence group reads as medium overall, not as confident as its strongest piece alone.

## Issues found in the current code

1. **Uber Eats can be counted as rideshare.** `UBER *EATS` is categorized as rideshare because the pattern doesn't allow for the asterisk. Fix both patterns in `expense_categorizer.py`. Categories are stored at import, so the engine also needs its own guard for existing rows.
2. **"Streaming" mixes service types.** Netflix, Spotify, Audible and Amazon Prime share one subcategory. Without a service-type map, Netflix and Spotify would be reported as overlapping. Prime is left out of the map because it is a bundle.
3. **Convenience stores have no category.** 7-Eleven falls to Other, so this habit needs a small merchant list.
4. **The ledger omits account identity.** `load_ledger` must also return institution and last four digits for the eligible-month check.
5. **Ask CFO is told not to give financial advice.** The prompt needs a narrow exception: it may present results from the recommendations tool as options.
6. **Fee detection is private and single-purpose.** `profile_engine._fee_subtype` / `_FEE_SUBTYPES` already do exactly the merchant-pattern matching the new fees pattern needs, but they're underscore-private and only reachable through the bundled `get_financial_profile()` response. Promote them to public names (`fee_subtype`, `FEE_SUBTYPES`) in `profile_engine.py` and import them, rather than duplicating the regex lists — same reasoning as reusing `detect_commitments`, which is already public.

## Technical design

### Engine

New `backend/app/services/recommendation_engine.py`. It is deterministic, takes an injectable `today`, and returns:

```json
{
  "status": "ok",
  "recommendations": [{
    "key": "dining",
    "title": "Dining out: about $130/month less",
    "explanation": "…",
    "method": "lower_month",
    "recent_monthly": 540.00,
    "target_monthly": 410.00,
    "estimated_monthly_saving": 130.00,
    "period": {"start": "2026-02", "end": "2026-07"},
    "confidence": 1.0,
    "confidence_label": "high",
    "supporting_transactions": []
  }],
  "goals": []
}
```

Keys are stable: `dining`, `rideshare`, `subscriptions` (one key — every qualifying overlap group combined), `fees`, `habit:<name>`. Status is `ok`, `insufficient_data`, `needs_review` or `none_found`.

A candidate — from any pattern — only becomes a recommendation if its saving clears both the absolute and the relative-to-spend floor (see Shared rules). This replaces the flat per-pattern minimum from the original draft; it's a single gate applied uniformly after every pattern computes its own number, so a technically-valid but trivial find is suppressed rather than shown.

### Data model

New table `savings_goal`. Suggestions themselves are computed on request and never stored.

| Field | Type | Notes |
|---|---|---|
| id, user_id | int | user_id indexed, FK to `app_user.id` |
| recommendation_key | string | |
| status | string | `active`, `dismissed`, `completed`, `stopped` |
| baseline_monthly_cents, target_monthly_cents | int, nullable | Null when dismissed |
| snapshot | bytes, nullable | Encrypted card content, since it can include merchant names |
| responded_at, closed_at | datetime | Timezone-aware |

Goal results are computed from the ledger on read, so they stay correct after re-imports or category edits. The delete-all-data endpoint and the onboarding reset script must also clear this table.

### API

| Endpoint | Purpose |
|---|---|
| `GET /api/recommendations` | Current suggestions and goals |
| `POST /api/recommendations/{key}/accept` | Start tracking |
| `POST /api/recommendations/{key}/dismiss` | "Not for me" |
| `DELETE /api/recommendations/goals/{id}` | Undo a dismissal or stop tracking |

Accept recomputes the suggestion on the server and never trusts amounts from the browser. It returns 409 if the suggestion no longer applies. Repeating a request creates no duplicates. All endpoints are limited to the signed-in user.

### Rollout

Add a `savings_recommendations_enabled` setting. Turn it on for your own account first, check the suggestions against real statements, then enable it for everyone. Leave the public sandbox out of v1: its demo user is seeded only once and has too little matching spending to show the feature well.

## Implementation plan

| Phase | Work | Done when |
|---|---|---|
| **0. Prepare** | Commit the unfinished Home module, then branch for AMI-87 | Clean tree, one migration head |
| **1. Foundations** | Uber Eats fix, account identity in ledger, service-type and merchant lists, promote fee detection to public | Existing tests pass, new cases covered |
| **2. Engine** | Eligible months, five patterns (incl. fees), materiality gate, subscription combining, ranking, copy | Worked examples above pass as tests |
| **3. Goals and API** | Table, migration, endpoints, result tracking, data deletion | Accept, dismiss, undo and tracking tests pass |
| **4. Overview** | Section, cards, tracker, empty states | Works at desktop and mobile widths |
| **5. Ask CFO** | New tool, prompt exception, starter question | Answers match the cards exactly |
| **6. Validate** | Run on real statements, tune thresholds, turn on | You'd act on most of what it shows |

Phase 0 matters because the uncommitted Home work edits files this feature also needs (`chat_service.py`, `main.py`, `models/__init__.py`, `api.ts`, `types.ts`), and its migration is the current head.

CI lists test files by name, so the new tests must be added to `ci.yml` or they won't run there.

## Acceptance criteria

1. A user with 3+ eligible months and a qualifying pattern sees 1–3 cards, each with a period, transaction count and estimated saving.
2. Every figure on a card can be reproduced from its supporting transactions.
3. A month missing one card's statement never serves as the lower month.
4. Netflix plus Spotify is not reported as an overlap. Netflix plus Hulu is.
5. Uber Eats orders never count as rides.
6. No transaction supports two cards.
7. Accepting on December 28 makes January the first measured month.
8. "Not for me" survives a new import and expires after 180 days.
9. Ask CFO gives the same amounts as Overview and adds no outside numbers.
10. No user can read or change another user's goals.
11. Deleting all data removes goals.
12. A card whose saving is under $30/month ($10 for subscriptions) or under 1% of the user's total monthly spend is never shown — not even as a technically-valid small find.
13. A user with 3 qualifying subscription overlap groups sees one subscriptions card summing all 3, not the single largest group alone.
14. A user with recurring overdraft/late fees sees a fees card with target $0, even if no dining/rideshare/habit pattern exists at all.

## Success measures

- **Acceptance:** at least 20% of responses are "I'll try this"
- **Results:** at least 30% of measured goals reach Met or Partly there
- **Return:** users with an active goal import another month more often than those without one

The targets are starting guesses. The goals table supports the first two. Measuring how many people *see* a card needs real analytics, since `track()` currently only logs to the browser console.

## Risks

- **Too few eligible months.** `month_completeness` treats a month as partial if no file has activity reaching its first or last day. Some users with real 3-month histories may see nothing. Measure this in Phase 6 before loosening the rule.
- **The materiality gate trades recall for trust.** Raising the floor and requiring it twice (absolute and relative) means more users land on "No clear savings patterns" instead of a small-but-real find. That's the point — a trivial card erodes trust in the bigger ones — but it also makes the ≥20% acceptance success measure harder to hit by construction. Watch the "none_found" rate in Phase 6 alongside acceptance; if it's very high, the floor (not the engine) is probably what needs tuning.
- **Savings that aren't caused by the suggestion.** Spending varies naturally, so tracker copy says spending "was" lower, not that the suggestion saved the money.
- **Tone.** Suggestions can feel judgmental. The cap of three, neutral copy and easy dismissal limit this.

## Open questions

1. **AMI-71** ("suggest plan / proposal for expenses") is In Review, but no commit or branch mentions it. Is it the same feature? If so, close it as a duplicate.
2. Should the section stay below Financial Profile, or move below Recent Insights?
