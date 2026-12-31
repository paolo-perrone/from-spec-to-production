# Compare your log with the bill

Your log can't show a call it never wrote. The provider's bill holds it. So once a month, set the 2 side by side, by model and by day.

> Status: on 2026-12-30 we ran the script below on the made-up log beside it, and read Google's and OpenAI's own pages for the rest. We have not laid a log of ours beside a bill.

## 1. Add up your log

The script needs Python 3.11 or later, and a log with one JSON object a line, with a time, a model and a cost in each. This is a made-up one, `calls.jsonl`. Its first line is one the server wrote when it started, and its last call has no cost, as when
a stream is interrupted:

```text
Application startup complete.
{"time": "2026-12-01T07:30:00Z", "model": "gemini-4-hydrogen", "cost_usd": 0.006}
{"time": "2026-12-01T18:00:00Z", "model": "gemini-4-hydrogen", "cost_usd": 0.004}
{"time": "2026-12-01T18:00:02Z", "model": "gemini-4-neon", "cost_usd": 0.02}
{"time": "2026-12-01T19:10:00Z", "model": "gemini-4-neon", "cost_usd": null}
```

Put your log's name in the first line, and your 3 field names and the bill's time zone in the third:

```
python3 - calls.jsonl <<'PY'
import collections, datetime, json, sys, zoneinfo
TIME, MODEL, COST, ZONE = "time", "model", "cost_usd", "America/Los_Angeles"
total, no_cost, left_out = collections.Counter(), collections.Counter(), 0
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    try:
        row = json.loads(line)
    except ValueError:
        row = None
    if not isinstance(row, dict) or not row.get(TIME) or not row.get(MODEL):
        left_out += 1
        continue
    day = datetime.datetime.fromisoformat(row[TIME]).astimezone(zoneinfo.ZoneInfo(ZONE)).date()
    total[str(day), row[MODEL]] += row.get(COST) or 0
    no_cost[str(day), row[MODEL]] += row.get(COST) is None
for call, cost in sorted(total.items()):
    print(*call, "$%.4f" % cost + (" and %d with no cost" % no_cost[call] if no_cost[call] else ""))
print("lines with no cost:", sum(no_cost.values()))
print("lines left out, not JSON or with no time or model:", left_out)
PY
```

It prints a line for each model and day, then what it couldn't add up. The first call is on November 30, because it was still evening in California:

```text
2026-11-30 gemini-4-hydrogen $0.0060
2026-12-01 gemini-4-hydrogen $0.0040
2026-12-01 gemini-4-neon $0.0200 and 1 with no cost
lines with no cost: 1
lines left out, not JSON or with no time or model: 1
```

- **A line with no cost is a call to look for on the bill:** it may have been paid for, and your total doesn't hold it. Section 3 starts there.
- **When most lines are left out,** a field name in the script's third line isn't your log's.
- **One line a request isn't enough when a request calls 2 models.** Its one cost can't be split by model. Log each call with its own model and cost, or compare the day's total alone.
- **This course's gateway writes no time in its line.** Cloud Logging adds one, in a field of its own.

## 2. Open the bill with the same split

| | Google | OpenAI |
|---|---|---|
| Where | Google Cloud's [billing reports](https://console.cloud.google.com/billing/reports) | **Analytics**, then **Spend** |
| By model | Set **Group by** to **SKU** and **Services** to **Gemini API**, as [Google's page](https://ai.google.dev/gemini-api/docs/billing#evaluate-spend) says. A SKU is Google's name for one thing it bills | The **Models** and **Line items** tabs under the table, on [OpenAI's page](https://help.openai.com/en/articles/10478918-api-usage-dashboard) |
| By day | [The preset report](https://docs.cloud.google.com/billing/docs/how-to/reports) of SKUs with daily costs this month groups by date, then SKU | Pick the dates. A script can read the Costs API, one bucket a day, grouped by `line_item` ([OpenAI's example](https://cookbook.openai.com/examples/completions_usage_api)) |
| A day starts | At midnight Pacific time: `America/Los_Angeles` | At midnight UTC: put `"UTC"` in the script |
| As a file | **Download CSV** above the table, or the [BigQuery export](https://docs.cloud.google.com/billing/docs/how-to/export-data-bigquery-tables/standard-usage): `usage_start_time`, `sku.description` and `cost` | **Export CSV** |

**Gemini API** is the name for calls made with a Gemini API key. Calls through a Google Cloud project's own Gemini service may stand under another one: we haven't looked it up.

Wait 2 days before you compare one. Google says that costs are typically there within a day and can take more than 24 hours, and OpenAI that recent usage may take time to appear.

## 3. When the bill is higher, look here first

1. **Calls you stopped waiting for, and calls you made again.** Search your log for timeouts and retries on that day, and the calls with no cost, which the script counts by day and model. That is where a paid call goes missing.
2. **The tokens the model thinks with.** [Google](https://ai.google.dev/gemini-api/docs/generate-content/thinking) and [OpenAI](https://platform.openai.com/docs/guides/reasoning) both bill them as output. OpenAI's count of output tokens holds them already. Gemini names them in a field of their own, `thoughtsTokenCount`, and
   [7 of our 30 builds](../ten-builds/README.md#does-it-count-the-tokens-the-model-thinks-with) left them out. `ask_twice.py --thinking 2000` tests yours for $0.
3. **Another app on the same key or project.** The bill holds its calls too.

What a call costs when it ends badly, [by Google's own table](https://ai.google.dev/gemini-api/docs/billing#am-i-charged-for-failed-requests) for the Gemini API, read on 2026-12-30:

| How it ended | What Google bills |
|---|---|
| An error, 4xx or 5xx | Nothing |
| The prompt was blocked, with no answer | Nothing. The reply can hold a token count all the same |
| You canceled a stream before its first piece | Nothing |
| You canceled a stream after its first piece | It may bill the input, and the output up to the last piece it delivered |

The table doesn't say what a plain call costs, one that isn't streamed, when you stop waiting for it. So count it as one you may pay for, and let the bill tell you.
