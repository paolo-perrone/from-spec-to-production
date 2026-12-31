"""Offline tests of what surrounds Part 4's baseline: the sign-in proxy with a stand-in for gcloud, the reading of failed
calls, what stops a run, an adapter's sign-in and stream, the comparison, the screening, the retry example, the deploy script.
"""
import itertools
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from gateway import bench
from measure import call_paths, compare, failed_calls, rule_odds, screen_report, thinking_probe
from measure import run as measure_run

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = (ROOT / "bench" / "adapter_template.py").read_text()
PRICES = ["--fast-price-in", "1.5", "--fast-price-out", "7.5", "--strong-price-in", "3", "--strong-price-out", "15"]


def serve(reply):
    """A service that answers each POST with reply(headers) -> (status, text). It keeps the headers it got."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_error(404)

        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            seen.append(dict(self.headers))
            status, text = reply(self.headers)
            self.send_response(status)
            self.send_header("content-length", str(len(text.encode())))
            self.end_headers()
            self.wfile.write(text.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}", seen


# The sign-in proxy

def gcloud(tmp_path, script):
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "gcloud"
    fake.write_text("#!/bin/sh\n" + script)
    fake.chmod(0o755)
    return {**os.environ, "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin"}


def proxy(args, env):
    return subprocess.Popen([sys.executable, str(ROOT / "scripts" / "auth_proxy.py"), *args], env=env, text=True,
                            stderr=subprocess.PIPE)


@pytest.mark.parametrize("args, says", [([], "usage:"), (["8090", ""], "it must be the service's"),
                                        (["8090", "llm-gateway.run.app"], "it must be the service's")])
def test_the_proxy_refuses_a_missing_or_empty_url_in_a_sentence(tmp_path, args, says):
    p = proxy(args, gcloud(tmp_path, "echo token"))
    _, err = p.communicate(timeout=30)
    assert p.returncode == 1 and says in err and "Traceback" not in err


def test_the_proxy_stops_at_its_start_with_gclouds_own_message(tmp_path):
    p = proxy(["8090", "https://x.run.app"], gcloud(tmp_path, "echo 'You do not currently have an active account' >&2; exit 1"))
    _, err = p.communicate(timeout=30)
    assert p.returncode == 1 and "You do not currently have an active account" in err and "gcloud auth login" in err


def test_the_proxy_signs_each_request_and_passes_the_callers_own_headers(tmp_path):
    url, seen = serve(lambda headers: (201, "{}"))
    port = str(free_port())
    p = proxy([port, url], gcloud(tmp_path, "echo the-token"))
    try:
        answered(port)
        mine = {"X-Api-Key": "k", "X-Request-ID": "r-1"}
        assert httpx.post(f"http://127.0.0.1:{port}/api", json={}, headers=mine).status_code == 201
        assert seen[0]["Authorization"] == "Bearer the-token"
        assert {k.lower(): v for k, v in seen[0].items()}["x-api-key"] == "k"
        httpx.post(f"http://127.0.0.1:{port}/api", json={}, headers={"Authorization": "Bearer mine"})
        got = {k.lower(): v for k, v in seen[1].items()}
        assert (got["authorization"], got["x-serverless-authorization"]) == ("Bearer mine", "Bearer the-token")
    finally:
        p.terminate()
        p.communicate()


def test_a_request_the_proxy_cannot_deliver_gets_a_599_with_the_reason(tmp_path):
    port = str(free_port())
    p = proxy([port, f"http://127.0.0.1:{free_port()}"], gcloud(tmp_path, "echo t"))
    try:
        answered(port)
        r = httpx.post(f"http://127.0.0.1:{port}/api", json={})
        assert r.status_code == 599 and "ConnectError" in r.json()["error"]
    finally:
        p.terminate()
        p.communicate()


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def answered(port):
    for _ in range(100):
        try:
            return httpx.get(f"http://127.0.0.1:{port}/")
        except httpx.HTTPError:
            time.sleep(0.05)
    raise AssertionError("the proxy never answered")


# The benchmark

def run(tmp_path, url, *more, adapter=None):
    (tmp_path / "p.jsonl").write_text("".join(json.dumps({"prompt": f"question {n}"}) + "\n" for n in range(12)))
    (tmp_path / "e.jsonl").write_text('{"prompt": "capital of France?", "must_contain": "Paris"}\n')
    if adapter:
        (tmp_path / "a.py").write_text(adapter)
        more = ("--adapter", str(tmp_path / "a.py"), *more)
    out = tmp_path / "out.json"
    bench.main(["--url", url, "--prompts", str(tmp_path / "p.jsonl"), "--evals", str(tmp_path / "e.jsonl"), "--out", str(out),
                *more], env={})
    return json.loads(out.read_text())


def the_gateway(cost):
    body = {"text": "Paris " * 500, "latency_ms": 5.0, "cost_usd": cost, "cached": False}
    return serve(lambda headers: (200, json.dumps(body)))[0]


def test_the_check_before_a_run_sends_the_service_no_request(tmp_path):
    """A request would start the instance that the 15 quiet minutes were for."""
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    assert bench._unreachable(f"http://127.0.0.1:{server.server_address[1]}") is None and asked == []
    assert "names a host" in bench._unreachable("") and "refused" in bench._unreachable(f"http://127.0.0.1:{free_port()}")


def test_the_proxys_own_failures_stop_the_run(tmp_path, capsys):
    url, _ = serve(lambda headers: (599, '{"error": "gcloud gave no identity token"}'))
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, url, *PRICES)
    assert stop.value.code == 1 and "gcloud gave no identity token" in capsys.readouterr().err


def test_prices_the_service_was_not_deployed_with_stop_the_run(tmp_path, capsys):
    typed = ["--fast-price-in", "100", "--fast-price-out", "100", "--strong-price-in", "100", "--strong-price-out", "100"]
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, the_gateway(0.03), *typed)
    assert stop.value.code == 1 and "give the prices the service was deployed with" in capsys.readouterr().err
    assert len((tmp_path / "out.json.partial.jsonl").read_text().splitlines()) == 5  # and pays for 5 answers, never 200


def test_the_right_prices_run_and_the_note_says_what_was_measured(tmp_path):
    data = run(tmp_path, the_gateway(0.03), *PRICES, "--note", "commit 5455cfa, MODEL_TIMEOUT_S=90")
    assert data["result"]["errors"] == 0 and data["log"]["note"] == "commit 5455cfa, MODEL_TIMEOUT_S=90"


def test_an_adapters_sign_in_can_be_a_function_and_a_201_is_an_answer(tmp_path):
    url, seen = serve(lambda headers: (201, '{"answer": "Paris"}'))
    renewed = TEMPLATE.replace("HEADERS = {}", "import itertools\n_n = itertools.count()\n\n\ndef HEADERS():\n"
                                               "    return {'Authorization': f'Bearer {next(_n)}'}")
    assert run(tmp_path, url, adapter=renewed)["result"]["errors"] == 0
    assert len({h["Authorization"] for h in seen}) == 13


def test_the_templates_own_example_reads_a_stream(tmp_path):
    url, _ = serve(lambda headers: (200, 'data: {"text": "Pa"}\n\ndata: {"text": "ris"}\n\ndata: [DONE]\n'))
    head, example = TEMPLATE.split("#\n# def parse", 1)
    data = run(tmp_path, url, adapter=head + "def parse" + example.replace("\n#", "\n"))
    assert data["result"]["errors"] == 0 and data["result"]["eval_pass_rate"] == 1.0


def test_a_failed_reply_keeps_its_status_and_its_text(tmp_path):
    replies = iter([(429, "slow down")] + [(200, '{"answer": "Paris"}')] * 12)
    url, _ = serve(lambda headers: next(replies))
    assert run(tmp_path, url, adapter=TEMPLATE)["rows"][0]["error"] == "status 429: slow down"


def test_your_services_costs_are_never_checked_against_the_gateways_prices(tmp_path, monkeypatch):
    """The page exports the gateway's 4 prices in step 1, and the reader's own service comes last on it."""
    url, _ = serve(lambda headers: (200, '{"answer": "Paris Paris Paris", "cost_usd": 0.0000001}'))
    files = _own(tmp_path)
    out = tmp_path / "out.json"
    prices = {"FAST_PRICE_IN": "1.5", "FAST_PRICE_OUT": "7.5", "STRONG_PRICE_IN": "3", "STRONG_PRICE_OUT": "15"}
    bench.main(["--url", url, "--adapter", str(ROOT / "bench" / "adapter_template.py"), "--out", str(out), *files], env=prices)
    assert json.loads(out.read_text())["prices"] == {}


def _own(tmp_path):
    (tmp_path / "p.jsonl").write_text("".join(json.dumps({"prompt": f"question {n}"}) + "\n" for n in range(12)))
    (tmp_path / "e.jsonl").write_text('{"prompt": "capital of France?", "must_contain": "Paris"}\n')
    return ["--prompts", str(tmp_path / "p.jsonl"), "--evals", str(tmp_path / "e.jsonl")]


def test_a_service_that_turns_everyone_away_stops_after_10_and_one_with_no_answer_writes_no_baseline(tmp_path, capsys):
    url, seen = serve(lambda headers: (403, "forbidden"))
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, url, *PRICES)
    assert stop.value.code == 1 and "with a 403" in capsys.readouterr().err and len(seen) == 10
    (tmp_path / "out.json.partial.jsonl").unlink()
    url, seen = serve(lambda headers: (503, "busy"))
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, url, *PRICES)
    assert stop.value.code == 1 and "the last 10 requests reached the service and got no answer" in capsys.readouterr().err and len(seen) == 10
    (tmp_path / "out.json.partial.jsonl").unlink()
    with pytest.raises(SystemExit) as stop:  # a prompt the model declines never stops a run
        run(tmp_path, serve(lambda headers: (400, '{"error": "blocked"}'))[0], *PRICES)
    said = capsys.readouterr().err
    assert stop.value.code == 1 and "no answers: 12 of 12 requests failed with blocked" in said
    assert not (tmp_path / "out.json").exists()


def test_a_run_stops_at_the_money_it_was_given(tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, the_gateway(0.03), *PRICES, "--max-usd", "0.10")
    assert stop.value.code == 1 and "$0.12 so far, and --max-usd is $0.10" in capsys.readouterr().err
    (tmp_path / "out.json.partial.jsonl").unlink()
    with pytest.raises(SystemExit):
        run(tmp_path, serve(lambda headers: (200, '{"answer": "x"}'))[0], "--max-usd", "1", adapter=TEMPLATE)
    assert "the service reports none" in capsys.readouterr().err


def test_an_eval_case_with_no_answer_is_counted_apart_and_a_question_that_holds_its_answer_is_named(tmp_path, capsys):
    def post(body):
        return (502, {"error": "x"}) if "France" in body["prompt"] else (200, {"text": "x", "latency_ms": 1.0, "cost_usd": 0.0})
    cases = [{"prompt": "France?", "must_contain": "Paris"}, {"prompt": "say x", "must_contain": "x"}]
    result = bench.run(post, ["a"], cases)
    assert (result["eval_pass_rate"], result["eval_no_answer"]) == (0.5, 1)
    assert bench.summary_lines(result, 2)[1].endswith("eval pass rate 0.50 (1 of 2, 1 with no answer)")
    assert bench._passes_on_the_question(cases) == [2]


def test_answers_from_the_cache_are_warned_about_and_never_judged(tmp_path, capsys):
    """No 2 prompts are the same, so a cached answer is an earlier run's: it took no time and cost nothing."""
    body = {"text": "Paris", "latency_ms": 0.1, "cost_usd": 0.0, "cached": True}
    data = run(tmp_path, serve(lambda headers: (200, json.dumps(body)))[0], *PRICES)
    said = capsys.readouterr()
    assert "13 of the 13 answers came from the service's cache" in said.err
    assert "12 answers behind the p99, which is the slowest of them" in said.out
    assert data["result"]["answered"] == 12 and data["result"]["p90_ms"] == 0.1
    (tmp_path / "good.json").write_text(json.dumps({**data, "result": {**data["result"], "cache_hit_rate": 0.0}}))
    assert compare.main([str(tmp_path / "good.json"), str(tmp_path / "out.json")]) == 2
    assert "came from the service's cache" in capsys.readouterr().err
    refused = measure_run.accept_refusals([("good.json", data)], [("out.json", data)])
    assert "100% of the answers in good.json came from the service's cache" in refused[0]


def test_an_adapter_whose_variable_is_not_set_says_so_in_a_sentence(tmp_path, capsys):
    needs = TEMPLATE.replace("HEADERS = {}", 'HEADERS = {"Authorization": "Bearer " + os.environ["MY_UNSET_TOKEN"]}')
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, "http://127.0.0.1:9", adapter=needs)
    assert stop.value.code == 2 and "reads 'MY_UNSET_TOKEN', which is not set" in capsys.readouterr().err
    later = TEMPLATE.replace("HEADERS = {}", 'def HEADERS():\n    return {"Authorization": os.environ["MY_UNSET_TOKEN"]}')
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, serve(lambda headers: (200, "{}"))[0], adapter=later)
    assert stop.value.code == 1 and "HEADERS failed: KeyError: 'MY_UNSET_TOKEN'" in capsys.readouterr().err


def test_a_result_says_when_the_folder_had_changed_files(tmp_path, monkeypatch):
    for changed in (True, False):
        monkeypatch.setattr(bench, "_changed_files", lambda: changed)
        log = run(tmp_path, the_gateway(0.03), *PRICES)["log"]
        assert log.get("files_changed_since_the_commit", False) is changed
        (tmp_path / "out.json").unlink()


def test_the_probe_takes_your_questions_and_keeps_whole_answers():
    from types import SimpleNamespace as N
    usage = N(thoughts_token_count=1, candidates_token_count=1, prompt_token_count=1)
    reply = N(usage_metadata=usage, candidates=[N(finish_reason="STOP")], text="a" * 300, model_version="m")
    rows = thinking_probe.probe(lambda *a: reply, prompts=["q" * 100], allowances=(0, 512))
    assert [x["allowance"] for x in rows] == [0, 512]
    assert len(rows) == 2 and rows[0]["prompt"] == "q" * 100 and rows[1]["text"] == "a" * 300


def test_the_retry_example_waits_twice_as_long_each_time_and_gives_up_on_another_error():
    import runpy
    retry = runpy.run_path(str(ROOT / "examples" / "wait_and_retry.py"))["wait_and_retry"]
    waits, replies = [], iter([OSError("429"), OSError("429"), "yes"])

    def call():
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply
    busy = lambda exc: "429" in str(exc)
    assert retry(call, busy, sleep=waits.append, more=lambda: 0) == "yes" and waits == [1.0, 2.0]
    replies = iter([OSError("504")])
    with pytest.raises(OSError, match="504"):
        retry(call, busy, sleep=waits.append)
    replies = iter([OSError("429")] * 9)
    with pytest.raises(OSError, match="429"):
        retry(call, busy, sleep=waits.append)
    assert len(waits) == 5


# The comparison

def two(**change):
    base = {"requests": 200, "errors": 4, "error_rate": 0.02, "p50_ms": 1.0, "p99_ms": 70000.0, "p99_ms_uncached": 70000.0,
            "cost_usd_per_request": 0.03, "eval_pass_rate": 1.0, "eval_no_answer": 0, "typical_words": 529, "with_code": 0.4}
    rows = [{"kind": "eval"}] * 20
    return {"result": base, "rows": rows}, {"result": {**base, **change}, "rows": rows}


def test_answers_a_fifth_shorter_are_worse_and_a_run_that_recorded_no_words_is_not_judged_on_them():
    assert "529 to 151" in compare.worse(*two(typical_words=151))[0]
    assert "code" in compare.worse(*two(with_code=0.3))[0] and not compare.worse(*two(typical_words=430, with_code=0.33))
    old, new = two(typical_words=151)
    del old["result"]["typical_words"]
    assert not compare.worse(old, new) and "not recorded" in "\n".join(compare.table(old, new))


def test_a_fall_that_is_all_cases_with_no_answer_is_said():
    assert "explains the whole fall" in compare.no_answer_note(*two(eval_pass_rate=0.95, eval_no_answer=1))
    assert "larger than that" in compare.no_answer_note(*two(eval_pass_rate=0.90, eval_no_answer=1))
    assert compare.no_answer_note(*two(eval_pass_rate=0.95)) is None


def test_the_rule_loses_most_real_wins_and_keeps_almost_no_change_that_does_nothing():
    won, failed = rule_odds.odds(0.5, tries=1500)
    nothing, _ = rule_odds.odds(1.0, tries=1500)
    assert 0.15 < won < 0.40 and nothing < 0.05 and failed["error_guard_held"] > 0.35


def test_requests_lost_on_the_way_are_no_error_of_the_service(tmp_path, capsys):
    replies = iter([(599, '{"error": "ConnectError"}')] * 3 + [(502, "{}")] * 2)
    good = (200, json.dumps({"text": "Paris", "latency_ms": 5.0, "cost_usd": 0.001, "fallback": True}))
    url, _ = serve(lambda headers: next(replies, good))
    data = run(tmp_path, url, *PRICES)
    r, said = data["result"], capsys.readouterr().out
    assert (r["errors"], r["lost"], round(r["error_rate"], 3), r["answered"], r["fallbacks"]) == (2, 3, round(2 / 9, 3), 7, 7)
    assert "failed: 3 never reached the service, 2 with status 502" in said and "errors 2   lost on the way 3   p50" in said
    assert "fallbacks 7" in said and "waited here, failures included, p99" in said
    assert "0 and 3 requests never reached the service" in compare.lost_note({"result": {}}, data)
    assert "3 of the 12 requests of new.json never reached the service" in measure_run.accept_refusals([("old.json", data)], [("new.json", data)])[1]
    on_this_clock = bench.run(lambda body: (0, {"error": "ConnectError"}), ["a"], [])
    assert (on_this_clock["errors"], on_this_clock["lost"]) == (1, 0)  # Part 5's judge: a service here that drops a connection failed


def test_evals_served_from_the_cache_are_an_earlier_runs(tmp_path):
    good, _ = two()
    assert compare.from_the_cache("a.json", good) is None
    good["result"]["eval_cached"] = 3
    assert "3 of the eval answers in a.json came from the service's cache" in compare.from_the_cache("a.json", good)
    older = {"result": {**two()[0]["result"]}, "rows": [{"kind": "eval", "cached": True}]}
    assert "1 of the eval answers" in compare.from_the_cache("b.json", older)


def test_prompts_that_repeat_are_warned_about(tmp_path, capsys):
    files = _own(tmp_path)
    (tmp_path / "p.jsonl").write_text('{"prompt": "same"}\n' * 3)
    bench.main(["--url", the_gateway(0.03), "--out", str(tmp_path / "out.json"), *files, *PRICES], env={})
    assert "2 of the 3 prompts repeat an earlier one" in capsys.readouterr().err


def test_your_own_limits_fail_a_run_that_held(tmp_path, capsys):
    old, new = two()
    for name, data in (("a.json", old), ("b.json", new)):
        (tmp_path / name).write_text(json.dumps(data))
    files = [str(tmp_path / "a.json"), str(tmp_path / "b.json")]
    assert compare.main(files) == 0 and compare.main([*files, "--max-errors", "2", "--max-p99", "70"]) == 0
    assert compare.main([*files, "--max-errors", "1", "--max-p99", "60"]) == 1
    said = capsys.readouterr().out
    assert "2.0% of requests failed, and your limit is 1%" in said and "the p99 is 70.0 s, and your limit is 60 s" in said


def test_accept_judges_a_service_with_no_cost_and_refuses_in_sentences(tmp_path, capsys):
    def files(side, p99, cost, hour):
        out = []
        for n in range(3):
            data = two(p99_ms_uncached=p99 + n, cost_usd_per_request=cost)[1]
            data["log"] = {"time": f"2026-12-10T{hour + 2 * n:02}:00:00Z"}
            (tmp_path / f"{side}{n}.json").write_text(json.dumps(data))
            out.append(str(tmp_path / f"{side}{n}.json"))
        return out
    old, new = files("old", 5000, None, 1), files("new", 1000, None, 2)
    accept = lambda o, n: measure_run.main(["accept", "--id", "x", "--dry-run", "--old", *o, "--new", *n])
    accept(old, new)
    said = capsys.readouterr().out
    assert "KEEP the change" in said and "cost not judged, none recorded" in said
    for o, n, why in ((old[:1], new[:1], "at least 3 old runs"), (old, files("new", 1000, 0.03, 2), "some didn't"),
                      ([str(tmp_path / "none.json")], new, "No such file")):
        with pytest.raises(SystemExit) as stop:
            accept(o, n)
        assert "REFUSED" in str(stop.value) and why in str(stop.value)


def test_the_width_of_chance_is_what_our_own_3_runs_moved():
    runs = [json.loads((ROOT / "results" / f"part5-old-{n}.json").read_text())["result"] for n in (1, 2, 3)]
    for key, width in (("error_rate", compare.ERRORS_MOVED), ("eval_pass_rate", compare.EVALS_MOVED)):
        assert round(max(r[key] for r in runs) - min(r[key] for r in runs), 6) == width
    for row, r in zip(rule_odds.RUNS, runs):
        assert row == (r["error_rate"], r["eval_pass_rate"], round(r["cost_usd_per_request"], 4), round(r["p99_ms_uncached"]))


# The failed calls

def line(status, *reasons):
    return {"request_id": "r", "status": status, "fallback": len(reasons) == 1, "errors": [{"model": f"m{n}", "reason": r} for n, r in enumerate(reasons)]}


def test_failed_calls_tells_what_the_fallback_saved_from_what_the_third_call_saved():
    said = failed_calls.report([line(200), line(200, "ClientError 429"), line(200, "ServerError 504"), line(200, "ClientError 429", "ClientError 429"),
                                line(502, "ClientError 429", "ClientError 429", "ClientError 429"), line(400, "ClientError 429", "ClientError 429"),
                                line(502, "ClientError 429", "ServerError 504")])
    assert "requests the fallback saved 2\nthird calls made 3\nrequests the third call saved 1\n" in said


def test_failed_calls_counts_no_broken_stream_as_saved():
    broken = [{**line(200, "ServerError 503"), "interrupted": True}, {**line(200, "ServerError 504", "ServerError 503"), "fallback": True, "interrupted": True}]
    said = failed_calls.report([line(200, "ClientError 429"), *broken])
    assert "requests the fallback saved 1\nthird calls made 0\nrequests the third call saved 0\n" in said
    assert said.endswith("streamed answers that broke off, with status 200: 2") and "broke off" not in failed_calls.report([line(200)])


def test_failed_calls_counts_a_third_call_whose_stream_broke_off_or_was_blocked():
    twice = ["ClientError 429", "ClientError 429"]
    blocked, broken = ({**line(200, *twice, *more), "interrupted": True} for more in ([], ["ServerError 503"]))  # a block is no failed call
    said = failed_calls.report([blocked, broken])
    assert "third calls made 2\nrequests the third call saved 0\n" in said and said.endswith("with status 200: 2")


def test_failed_calls_reads_what_gcloud_writes_and_what_a_laptop_prints(tmp_path, capsys):
    lines = [{**line(200), "latency_ms": 3000}, {**line(200, "ServerError 504"), "latency_ms": 5000}, line(502, "ServerError 504", "ReadTimeout"),
             line(502, "ClientError 429", "ServerError 504")]
    said = failed_calls.report(failed_calls.log_lines(json.dumps([{"jsonPayload": x, "severity": "INFO"} for x in lines]
                                                                 + [{"textPayload": "started"}])))
    assert "requests 4: 2 with status 200, 2 with status 502" in said and "failed model calls 5" in said
    assert "The answers took 3.0 s in the middle and 5.0 s at most" in said and "raise MODEL_TIMEOUT_S" in said and "stalled" in said
    assert "requests whose 2 calls both ran out of time 1" in said and "requests the fallback saved 1" in said
    (tmp_path / "log.json").write_text(json.dumps([{**x, "request_id": f"r{n}"} for n, x in enumerate(lines)]))
    (tmp_path / "result.json").write_text(json.dumps({"rows": [{"request_id": "r1"}, {"request_id": "r9"}, {"request_id": None}]}))
    failed_calls.main([str(tmp_path / "log.json"), "--result", str(tmp_path / "result.json")])
    mine = capsys.readouterr().out
    assert "1 of the 2 requests of" in mine and "failed model calls 1" in mine
    laptop = "INFO:     Started server\n" + "\n".join(json.dumps(x) for x in lines)
    assert failed_calls.report(failed_calls.log_lines(laptop)) == said
    (tmp_path / "empty.json").write_text("[]")
    with pytest.raises(SystemExit, match="holds no request line"):
        failed_calls.main([str(tmp_path / "empty.json")])


# The eval cases

def case(n, fast, strong, auto):
    return {"prompt": f"q{n}", "must_contain": "x", "fast_passes": fast, "strong_passes": strong, "stable": True,
            "auto_to_strong": auto}


def test_the_cases_come_from_the_record_with_the_hard_ones_first(tmp_path, capsys):
    record = tmp_path / "r.json"
    screened = [case(1, 0, 5, True), case(2, 0, 5, False), *(case(n, 5, 5, False) for n in range(3, 8))]
    record.write_text(json.dumps({"result": {"screened": screened}}))
    screen_report.main([str(record), "--cases-out", str(tmp_path / "c.jsonl"), "--cases", "5"])
    said = capsys.readouterr().out
    assert "auto sends 1 of them to it" in said and "your routing rule misses these" in said and "1 hard and 4 easy" in said
    kept = [json.loads(x)["prompt"] for x in (tmp_path / "c.jsonl").read_text().splitlines()]
    assert kept == ["q1", "q3", "q4", "q5", "q6"]
    with pytest.raises(SystemExit, match="fewer than 20 cases"):
        screen_report.main([str(record), "--cases-out", str(tmp_path / "d.jsonl")])
    assert not (tmp_path / "d.jsonl").exists()


def test_part_4s_record_gives_its_20_committed_cases(tmp_path):
    out = tmp_path / "cases.jsonl"
    screen_report.main([str(ROOT / "results" / "build1-eval-screen-4.json"), "--cases-out", str(out)])
    read = lambda f: [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    assert read(out) == read(ROOT / "evals" / "cases.jsonl")


@pytest.fixture
def screening(tmp_path, monkeypatch):
    monkeypatch.setattr(measure_run, "RESULTS", tmp_path / "results")
    (tmp_path / "q.jsonl").write_text("".join(json.dumps({"prompt": q, "must_contain": "yes"}) + "\n" for q in ("hard", "easy", "bad")))

    def go(url, *adapters, more=()):
        files = []
        for n, text in enumerate(adapters):
            (tmp_path / f"a{n}.py").write_text(text)
            files += ["--adapter", str(tmp_path / f"a{n}.py")]
        measure_run.main(["screen-evals", "--id", "s", "--url", url, "--candidates", str(tmp_path / "q.jsonl"), "--runs", "2",
                          "--cases-out", str(tmp_path / "cases.jsonl"), *files, *more])
        return [json.loads(x)["prompt"] for x in (tmp_path / "cases.jsonl").read_text().splitlines()]
    return go


def a_service_with_2_models():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
            model = asked.get("model") or ("big" if asked["question"] == "hard" else "small")
            good = {"hard": model == "big", "easy": True, "bad": False}[asked["question"]]
            data = json.dumps({"answer": "yes" if good else "no", "model": model}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def adapter_for(model):
    ask = '{"question": prompt, "max_tokens": max_tokens}'
    named = ask if model is None else ask.replace("{", '{"model": "%s", ' % model, 1)
    return TEMPLATE.replace("return " + ask, "return " + named) + '\n\ndef model(reply):\n    return reply["model"]\n'


def test_your_own_services_models_are_screened_through_an_adapter_each(screening, tmp_path, capsys):
    url = a_service_with_2_models()
    assert screening(url, adapter_for("small"), adapter_for("big"), more=["--hard", "1", "--easy", "1"]) == ["hard", "easy"]
    assert "suspect" in capsys.readouterr().out
    row = json.loads((tmp_path / "results" / "s.json").read_text())["result"]["screened"][0]
    assert (row["fast_passes"], row["strong_passes"], len(row["answers"])) == (0, 2, 4)
    screen_report.main([str(tmp_path / "results" / "s.json")])
    said = capsys.readouterr().out
    assert said.count("not asked") == 1 and said.splitlines()[5].endswith("not asked")
    assert "1 of the questions needed the bigger model. Nothing asked where your service sends them" in said


def test_one_adapter_keeps_what_the_model_passes_and_three_show_where_the_service_sends_a_question(screening, tmp_path):
    url = a_service_with_2_models()
    assert screening(url, adapter_for("small"), more=["--easy", "1"]) == ["easy"]
    said = screen_report.report(screen_report.counts(json.loads((tmp_path / "results" / "s.json").read_text())["result"]["screened"]))
    assert said.count("not asked") == 3 and "Only one model was asked" in said
    for f in [*(tmp_path / "results").iterdir(), tmp_path / "cases.jsonl"]:
        f.unlink()
    assert screening(url, adapter_for("small"), adapter_for("big"), adapter_for(None), more=["--hard", "1", "--easy", "1"]) == ["hard", "easy"]
    rows = json.loads((tmp_path / "results" / "s.json").read_text())["result"]["screened"]
    assert [r["auto_to_strong"] for r in rows] == [True, False, False] and len(rows[0]["answers"]) == 5


def test_a_stopped_screening_can_be_read_and_the_times_and_the_cache_are_kept(screening, tmp_path, capsys):
    n = [0]

    def reply(headers):
        n[0] += 1
        return 200, json.dumps({"answer": "yes", "latency_ms": 1000 * n[0], "cost_usd": 0.01, "cached": n[0] % 2 == 0})
    with pytest.raises(SystemExit, match="cost \\$0.05, and --max-usd is \\$0.05"):
        screening(serve(reply)[0], TEMPLATE, TEMPLATE, more=["--max-usd", "0.05"])
    screen_report.main([str(tmp_path / "results" / "s.rows.jsonl")])
    said = capsys.readouterr().out
    assert "questions screened" in said and "slowest answer of the fast model: 1.0 s" in said and "the smart model: 3.0 s" in said
    (tmp_path / "results" / "s.rows.jsonl").unlink()
    screening(serve(reply)[0], TEMPLATE, more=["--easy", "3"])
    assert "3 of the 6 answers came from the service's cache" in capsys.readouterr().err
    assert json.loads((tmp_path / "results" / "s.json").read_text())["result"]["cost_usd"] == 0.06


def test_a_screening_nothing_answers_stops_after_3_candidates(screening, tmp_path):
    with pytest.raises(SystemExit, match="the first 3 candidates got an answer: the last came back with status 403"):
        screening(serve(lambda headers: (403, "no"))[0], TEMPLATE)


# The paths

def test_call_paths_prints_what_the_platform_answers_and_fails_on_a_404(tmp_path, capsys):
    url, _ = serve(lambda headers: (201, "made"))                 # it answers a GET with a 404, as Cloud Run does on /healthz
    assert call_paths.main([url, "--post", "/x", '{"a": 1}']) == 0
    assert call_paths.main([url, "/healthz", "--out", str(tmp_path / "paths.json")]) == 1
    said = capsys.readouterr().out
    assert "201  POST /x  made" in said and "404  GET /healthz" in said
    assert json.loads((tmp_path / "paths.json").read_text())["paths"][0]["status"] == 404
    assert call_paths.main([f"http://127.0.0.1:{free_port()}", "/"]) == 1 and "no answer  GET /  ConnectError" in capsys.readouterr().out


# The deploy script

def test_the_deploy_uses_the_baselines_settings_unless_a_variable_says_otherwise():
    def dry(cmd, **env):
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("FAST_", "STRONG_", "MODEL_", "REGION", "AUTO_",
                                                                                "THINKING_", "CACHE_", "CONCURRENCY", "SERVICE"))}
        return subprocess.run(["bash", str(ROOT / "deploy" / "cloud-run.sh"), cmd, "p"], env={**clean, "DRY_RUN": "1", **env},
                              capture_output=True, text=True, check=True).stdout.replace("\\", "")
    said = dry("deploy")
    assert ("FAST_MODEL=gemini-4-hydrogen,STRONG_MODEL=gemini-4-neon,FAST_PRICE_IN=1.5,FAST_PRICE_OUT=7.5,STRONG_PRICE_IN=3,"
            "STRONG_PRICE_OUT=15,MODEL_TIMEOUT_S=90,GOOGLE_GENAI_USE_VERTEXAI=true") in said
    assert "--no-allow-unauthenticated" in said and "--region=us-central1" in said
    assert "FAST_PRICE_IN=2," in dry("deploy", FAST_PRICE_IN="2", REGION="europe-west1")
    said = dry("deploy", FAST_THINKING="low", AUTO_STRONG_ABOVE_TOKENS="8000", CONCURRENCY="40", SERVICE="llm-gateway-new")
    assert ",FAST_THINKING=low,AUTO_STRONG_ABOVE_TOKENS=8000," in said and "--concurrency=40" in said
    assert "run deploy llm-gateway-new" in said and "--labels=commit=" in said and "THINKING" not in dry("deploy")
    assert dry("setup").count("--condition=None") == 2 and "service-accounts" not in dry("undo", SERVICE="llm-gateway-new")
    with pytest.raises(subprocess.CalledProcessError) as refused:
        dry("deploy", STRONG_MODEL="gemini-4-hydrogen")
    assert refused.value.returncode == 2 and "the same model" in refused.value.stderr
    assert "services delete llm-gateway" in dry("undo") and "service-accounts delete llm-gateway@p." in dry("undo")
