"""A small in-memory stand-in for Supabase, for tests only.

It answers the requests the app makes: email sign-up, sign-in and sign-out,
and reading, adding, updating and deleting in the profiles, transactions
and budgets tables. Like Row Level Security, it only shows or
changes rows that belong to the signed-in caller. Amounts come back as JSON
numbers, as PostgREST returns numeric columns.
"""

import base64
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

OPERATORS = {
    "eq": lambda a, b: a == b,
    "gte": lambda a, b: a >= b,
    "lte": lambda a, b: a <= b,
    "lt": lambda a, b: a < b,
}
FILTER_FIELDS = ("type", "category", "transaction_date", "month")


def _b64(data) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")


class FakeSupabase:
    """Start with FakeSupabase(); stop with .stop(). The URL is .url."""

    def __init__(self, max_rows: int = 1000):
        self.max_rows = max_rows  # rows per request, like the API's cap
        self.users: dict[str, dict] = {}
        self.profiles: dict[str, dict] = {}
        self.tables: dict[str, list[dict]] = {"transactions": [], "budgets": []}
        self.queries: list[str] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, data=None):
                body = b"" if data is None else json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def caller(self):
                try:
                    token = self.headers["Authorization"].split()[1]
                    return json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))["sub"]
                except Exception:
                    return None

            def body(self):
                length = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(length) or b"null")

            def denied(self):
                self.reply(403, {"code": "42501", "message": "row-level security", "details": None, "hint": None})

            def session(self, user):
                exp = int(time.time()) + 3600
                token = f"{_b64({'alg': 'HS256'})}.{_b64({'sub': user['id'], 'exp': exp})}.c2ln"
                return {
                    "access_token": token, "refresh_token": "r", "token_type": "bearer",
                    "expires_in": 3600, "expires_at": exp,
                    "user": {"id": user["id"], "email": user["email"], "aud": "authenticated",
                             "app_metadata": {}, "user_metadata": {}, "created_at": "2026-01-01T00:00:00Z",
                             "identities": [{"id": user["id"], "identity_id": user["id"],
                                             "user_id": user["id"], "identity_data": {},
                                             "provider": "email", "created_at": "2026-01-01T00:00:00Z"}]},
                }

            def do_POST(self):
                url, data = urlparse(self.path), self.body()
                if url.path == "/auth/v1/signup":
                    user = {"id": str(uuid.uuid4()), "email": data["email"], "password": data["password"]}
                    fake.users[user["id"]] = user
                    return self.reply(200, self.session(user))
                if url.path == "/auth/v1/token":
                    user = next((u for u in fake.users.values() if u["email"] == data["email"]), None)
                    if not user or user["password"] != data["password"]:
                        return self.reply(400, {"code": 400, "error_code": "invalid_credentials",
                                                "msg": "Invalid login credentials"})
                    return self.reply(200, self.session(user))
                if url.path == "/auth/v1/logout":
                    return self.reply(204)
                if url.path == "/rest/v1/profiles":
                    if data["id"] != self.caller():
                        return self.denied()
                    fake.profiles[data["id"]] = data
                    return self.reply(201, [data])
                table = fake.tables.get(url.path.removeprefix("/rest/v1/"))
                if table is None:
                    return self.reply(404, {})
                rows = data if isinstance(data, list) else [data]
                if any(row["user_id"] != self.caller() for row in rows):
                    return self.denied()
                added = []
                for row in rows:
                    row = dict(row, amount=float(row["amount"]))
                    if url.path.endswith("budgets"):
                        keys = ("user_id", "month", "category")
                        old = next((r for r in table if all(r[k] == row[k] for k in keys)), None)
                        if old:
                            old.update(row)
                            added.append(old)
                            continue
                    row.update(id=str(uuid.uuid4()), created_at=f"2026-01-01T00:00:{len(table):06d}")
                    table.append(row)
                    added.append(row)
                self.reply(201, added)

            def do_GET(self):
                url = urlparse(self.path)
                if url.path == "/rest/v1/profiles":
                    wanted = parse_qs(url.query)["id"][0].removeprefix("eq.")
                    found = wanted in fake.profiles and wanted == self.caller()
                    return self.reply(200, [{"id": wanted}] if found else [])
                table = fake.tables.get(url.path.removeprefix("/rest/v1/"))
                if table is None:
                    return self.reply(404, {})
                fake.queries.append(url.query)
                q = parse_qs(url.query)
                me = self.caller()
                rows = [r for r in table if r["user_id"] == me]
                for field in ("user_id",) + FILTER_FIELDS:
                    for condition in q.get(field, []):
                        op, value = condition.split(".", 1)
                        rows = [r for r in rows if OPERATORS[op](str(r[field]), value)]
                if url.path.endswith("transactions"):
                    rows.sort(key=lambda r: (r["transaction_date"], r["created_at"]), reverse=True)
                else:
                    rows.sort(key=lambda r: r["category"])
                start = int(q.get("offset", ["0"])[0])
                limit = min(int(q.get("limit", [str(fake.max_rows)])[0]), fake.max_rows)
                self.reply(200, rows[start:start + limit])

            def matching(self):
                """The caller's rows in the table named by the path that match its id filter."""
                url = urlparse(self.path)
                table = fake.tables.get(url.path.removeprefix("/rest/v1/"))
                if table is None:
                    return None, []
                wanted = parse_qs(url.query).get("id", [""])[0].removeprefix("eq.")
                return table, [r for r in table if r["id"] == wanted and r["user_id"] == self.caller()]

            def do_PATCH(self):
                table, rows = self.matching()
                if table is None:
                    return self.reply(404, {})
                data = self.body()
                if "user_id" in data and data["user_id"] != self.caller():
                    return self.denied()
                if "amount" in data:
                    data["amount"] = float(data["amount"])
                for row in rows:
                    row.update(data)
                self.reply(200, rows)

            def do_DELETE(self):
                table, rows = self.matching()
                if table is None:
                    return self.reply(404, {})
                for row in rows:
                    table.remove(row)
                self.reply(200, rows)

        return Handler


def log_in(app, email, password, form="login"):
    """Log in (or sign up) on the landing page as a user would: open the account
    dialog from the top row, fill in the form and submit it. Returns the app."""
    app.button(key="top_log_in" if form == "login" else "top_sign_up").click().run()
    app.text_input(key=f"{form}_email").input(email)
    app.text_input(key=f"{form}_password").input(password)
    app.button(key=f"{form}_submit").click().run()
    return app
