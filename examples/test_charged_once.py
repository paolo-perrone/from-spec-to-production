"""The same test with no model in it: when the payment service answers late, the customer is charged once.

    python -m pytest examples/test_charged_once.py

The stand-in takes the charge at once and sends its first reply late, so the shop stops waiting and asks again. It keeps its own list of charges, and the
tests hold the shop's order and log against it. No real payment API is called or copied. This stand-in charges once for each idempotency key, a
name the shop gives one payment and sends again with every retry. Check that your payment service takes such a key, and for how long it remembers one.
"""
import json
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


class LatePayments:
    """Stands in for the payment service: every request it got, and the charges it made."""

    def __init__(self, late):
        self.asked, self.charges, lock, owner = [], {}, threading.Lock(), self

        class Http(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                with lock:
                    first = not owner.asked
                    owner.asked.append(body)
                    key = self.headers.get("idempotency-key") or "request %d, with no key" % len(owner.asked)
                    owner.charges.setdefault(key, body["cents"])  # the charge is made before the reply is sent
                if first:
                    time.sleep(late)
                try:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"paid": true}')
                except OSError:
                    pass  # the shop stopped waiting

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Http)
        self.url = "http://127.0.0.1:%d/charges" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class Shop:
    """A made-up shop: it waits a moment for the payment service, then asks once more."""

    def __init__(self, url, log, one_key=True):
        self.url, self.log, self.one_key = url, log, one_key

    def order(self, cents):
        headers = {"content-type": "application/json", **({"idempotency-key": str(uuid.uuid4())} if self.one_key else {})}  # made once, before the first try
        for _ in range(2):
            request = urllib.request.Request(self.url, json.dumps({"cents": cents}).encode(), headers)
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=0.3) as reply:
                    paid = json.loads(reply.read())["paid"]
            except OSError:  # too late, or no answer
                continue
            self.log.write_text(json.dumps({"charged_cents": cents}) + "\n")
            return "paid" if paid else "refused"
        return "unknown: ask the payment service before you charge again"


@pytest.fixture
def payments():
    s = LatePayments(late=1)
    yield s
    s.server.shutdown()


def test_when_the_payment_service_answers_late_the_customer_is_charged_once(payments, tmp_path):
    shop = Shop(payments.url, tmp_path / "log.jsonl")
    assert shop.order(1999) == "paid"
    assert len(payments.asked) == 2  # the late answer did make the shop ask again, so the moment happened
    assert list(payments.charges.values()) == [1999]
    assert json.loads(shop.log.read_text()) == {"charged_cents": 1999}


def test_a_shop_with_no_key_charges_twice_and_its_own_records_dont_show_it(payments, tmp_path):
    shop = Shop(payments.url, tmp_path / "log.jsonl", one_key=False)
    assert shop.order(1999) == "paid" and json.loads(shop.log.read_text()) == {"charged_cents": 1999}
    assert list(payments.charges.values()) == [1999, 1999]  # only the stand-in's list has the second charge
