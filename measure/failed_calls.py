"""Count the failed model calls in the gateway's log, and the requests a longer deadline would save.

    gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="llm-gateway"' \\
        --project=YOUR_PROJECT_ID --freshness=1d --limit=5000 --format=json > ../log.json
    python -m measure.failed_calls ../log.json --result results/bench-baseline-2.json

--result counts only the requests of that benchmark, by their request ids: a log also holds every other request of its hours.
It also reads a file of the log lines the gateway prints on a laptop. The gateway writes one line per request, and its
"errors" lists each model call that failed, with the reason (SPEC.md, section 4). An answer after 1 failed call came from the
other model, the fallback, and an answer after 2 from the third call. When both calls of one request ran out
of time, no fallback saves that request. Either the deadline is shorter than the model needs, or the calls ran slow or stalled, and no field says which: compare
the deadline with the usual time for that kind of question before you raise it.
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

OUT_OF_TIME = re.compile(r"\b504\b|Timeout|DeadlineExceeded")  # Gemini stops the call, or the client stops waiting


def log_lines(text):
    """The gateway's own lines: jsonPayload in what gcloud writes, or one JSON object on a line."""
    try:
        entries = json.loads(text)
    except ValueError:
        entries = []
        for line in text.splitlines():
            try:
                entries.append(json.loads(line))
            except ValueError:
                pass  # uvicorn's own lines
    entries = entries if isinstance(entries, list) else [entries]
    found = [e.get("jsonPayload", e) for e in entries if isinstance(e, dict)]
    return [e for e in found if "request_id" in e and "status" in e]


def report(lines):
    statuses = Counter(int(e["status"]) for e in lines)
    failed = Counter(f"{x['model']} {x['reason']}" for e in lines for x in e.get("errors") or [])
    both = [e for e in lines if len(e.get("errors") or []) > 1 and all(OUT_OF_TIME.search(x["reason"]) for x in e["errors"])]
    broke_off = [e for e in lines if e.get("interrupted")]  # a stream cut after its first words: status 200 and no whole answer (SPEC.md, section 16)
    saved = [e for e in lines if e.get("errors") and int(e["status"]) == 200 and not e.get("interrupted")]
    by_fallback = [e for e in saved if e.get("fallback")]
    by_third_call = [e for e in saved if len(e["errors"]) == 2]  # both calls turned away, then an answer (SPEC.md, section 2, rule 5)
    # made: after 2 refusals the request was answered, was blocked, or failed a third time. A fallback's stream that broke off has 2 failures too
    made = [e for e in lines if len(e.get("errors") or []) > 2 or (len(e.get("errors") or []) == 2 and int(e["status"]) != 502 and not e.get("fallback"))]
    out = [f"requests {len(lines)}: " + ", ".join(f"{n} with status {s}" for s, n in sorted(statuses.items())),
           f"failed model calls {sum(failed.values())}"]
    out += [f"  {n:>5}  {what}" for what, n in sorted(failed.items(), key=lambda x: (-x[1], x[0]))]
    out += [f"requests the fallback saved {len(by_fallback)}", f"third calls made {len(made)}",
            f"requests the third call saved {len(by_third_call)}", f"requests whose 2 calls both ran out of time {len(both)}"]
    if broke_off:
        out.append(f"streamed answers that broke off, with status 200: {len(broke_off)}")
    if both:
        times = sorted(e["latency_ms"] / 1000 for e in lines if int(e["status"]) == 200 and not e.get("cached") and e.get("latency_ms"))
        if times:
            out.append(f"The answers took {times[(len(times) - 1) // 2]:.1f} s in the middle and {times[-1]:.1f} s at most.")
        out.append("How long does that kind of question usually take? If it is near your deadline or over it, raise MODEL_TIMEOUT_S. "
                   "If it is far\nunder, those calls ran slow or stalled, and a longer deadline may only make the wait longer. No field of the log says which.")
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", help="what gcloud logging read --format=json wrote, or the gateway's own output")
    p.add_argument("--result", help="a result of gateway.bench: count only the requests it sent")
    a = p.parse_args(argv)
    try:
        lines = log_lines(Path(a.file).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        sys.exit(f"cannot read {a.file}: {exc}")
    if not lines:
        sys.exit(f"{a.file} holds no request line of the gateway: check the service's name and --freshness")
    if a.result:
        try:
            ids = {row["request_id"] for row in json.loads(Path(a.result).read_text(encoding="utf-8"))["rows"] if row["request_id"]}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            sys.exit(f"{a.result} is no result with a row for each request: {exc!r}")
        lines = [e for e in lines if e["request_id"] in ids]
        print(f"{len(lines)} of the {len(ids)} requests of {a.result} are in the log")
        if not lines:
            sys.exit("so there is nothing to count: check the log's hours")
    print(report(lines))


if __name__ == "__main__":
    main()
