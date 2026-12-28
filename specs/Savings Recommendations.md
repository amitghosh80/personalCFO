# Flow 6: Savings Recommendations

**Linear:** AMI-87 · **Status:** Draft for review · **Date:** 2026-12-28

## Summary

personalCFO shows people where their money went, but not what they could change. This feature finds spending patterns in a user's own statements and suggests up to three specific changes, each with an estimated monthly saving. The user can accept one, and later imports show whether spending actually fell.

Every number comes from the user's own transactions. There are no outside prices and no generic budgeting tips.

## Decisions made

| Decision | Choice | Consequence |
|---|---|---|
| Source of savings numbers | User's own data only | No "a transit pass is ~$100/mo" claims, no price table, no location needed |
| Patterns in v1 | Dining, subscription overlap, rideshare, small frequent purchases | Four detection rules, each with its own tests |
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
- Budgets, forecasting, or advice on debt, insurance, housing or investments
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
- **Fixed bills:** transactions in `detect_commitments` are excluded from every pattern except subscriptions.
- **No double counting:** a transaction can support only one pattern. Delivery orders count under frequent purchases, not dining.
- **Minimum saving:** $15/month, or $5/month for subscriptions.

### How savings are estimated

1. **Your own lower month (preferred).** Target is the second-lowest eligible month when there are 4 or more, or the lowest when there are 3. The second-lowest avoids anchoring on a fluke. Skip if that month is under 50% of the recent average, since it was probably atypical. Saving = recent average − target.
2. **Fewer purchases (fallback).** Reduce monthly count by one in four, rounded down, minimum one. Saving = purchases removed × median purchase.

### Pattern rules

| Pattern | Matches | Trigger | Estimate |
|---|---|---|---|
| **Dining out** | `restaurant`, `fast_food`, excluding delivery | ≥ 4 visits/month | Lower month, else fewer visits |
| **Subscription overlap** | ≥ 2 active commitments of the same service type | Same type: video, music, audiobooks, cloud storage or news | Price of the cheapest one in the group |
| **Rideshare** | `rideshare`, excluding Uber Eats | ≥ 4 rides/month | Lower month, else fewer rides |
| **Frequent purchases** | Coffee, delivery, convenience, marketplace, each judged separately | ≥ 8/month. Median ≤ $30, except delivery | Lower month, else fewer purchases |

Notes:

- **Dining** also shows grocery spending for the same months. Fewer restaurant meals usually means more groceries, so the card says "before any extra groceries".
- **Rideshare** may compare against transit only when the user has 4 or more transit fares of their own, using their median fare. It never says "commute", because statements carry no trip purpose or time.
- **Subscriptions** list the overlapping services and let the user decide. We don't know what they watch, so the card never says one is unused.

### Worked examples

| Pattern | Data | Result |
|---|---|---|
| Dining | Feb–Jul: $410, $380, $430, $520, $560, $540 | Recent average $540. Second-lowest $410. **Saving $130/month** |
| Rideshare | 18 rides/month, median $19, no lower month | 4 fewer rides × $19. **Saving $76/month** |
| Subscriptions | Video: $17.99, $10.99, $7.99 | Cheapest is $7.99. **Saving $7.99/month, $95.88/year** |

### Confidence and ranking

| Factor | Points |
|---|---|
| 6 eligible months / 3–5 | 0.30 / 0.15 |
| ≥ 8 supporting transactions / 4–7 | 0.25 / 0.15 |
| Under 5% of spending transactions uncategorized / 5–10% | 0.25 / 0.15 |
| Lower-month or exact subscription price / fewer purchases | 0.20 / 0.10 |

Labels use the existing thresholds. Cards below 0.55 are not shown. Rank by saving × confidence.

## Issues found in the current code

1. **Uber Eats can be counted as rideshare.** `UBER *EATS` is categorized as rideshare because the pattern doesn't allow for the asterisk. Fix both patterns in `expense_categorizer.py`. Categories are stored at import, so the engine also needs its own guard for existing rows.
2. **"Streaming" mixes service types.** Netflix, Spotify, Audible and Amazon Prime share one subcategory. Without a service-type map, Netflix and Spotify would be reported as overlapping. Prime is left out of the map because it is a bundle.
3. **Convenience stores have no category.** 7-Eleven falls to Other, so this habit needs a small merchant list.
4. **The ledger omits account identity.** `load_ledger` must also return institution and last four digits for the eligible-month check.
5. **Ask CFO is told not to give financial advice.** The prompt needs a narrow exception: it may present results from the recommendations tool as options.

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

Keys are stable: `dining`, `rideshare`, `subscriptions:<type>`, `habit:<name>`. Status is `ok`, `insufficient_data`, `needs_review` or `none_found`.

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
| **1. Foundations** | Uber Eats fix, account identity in ledger, service-type and merchant lists | Existing tests pass, new cases covered |
| **2. Engine** | Eligible months, four patterns, ranking, copy | Worked examples above pass as tests |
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

## Success measures

- **Acceptance:** at least 20% of responses are "I'll try this"
- **Results:** at least 30% of measured goals reach Met or Partly there
- **Return:** users with an active goal import another month more often than those without one

The targets are starting guesses. The goals table supports the first two. Measuring how many people *see* a card needs real analytics, since `track()` currently only logs to the browser console.

## Risks

- **Too few eligible months.** `month_completeness` treats a month as partial if no file has activity reaching its first or last day. Some users with real 3-month histories may see nothing. Measure this in Phase 6 before loosening the rule.
- **Savings that aren't caused by the suggestion.** Spending varies naturally, so tracker copy says spending "was" lower, not that the suggestion saved the money.
- **Tone.** Suggestions can feel judgmental. The cap of three, neutral copy and easy dismissal limit this.

## Open questions

1. **AMI-71** ("suggest plan / proposal for expenses") is In Review, but no commit or branch mentions it. Is it the same feature? If so, close it as a duplicate.
2. Should the section stay below Financial Profile, or move below Recent Insights?
