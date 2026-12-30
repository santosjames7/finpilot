"""Tests for navigation, login and log out (app/Home.py, app/login.py).

Uses a stand-in Supabase and a scripted model, so no real account or LLM.
"""

import os
import sys
import unittest
from datetime import date
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import no_tracing  # noqa: E402,F401  (before any app import: tracing off in tests)

import streamlit as st  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402
from supabase import create_client  # noqa: E402

import agent.graph as graph  # noqa: E402
import services.auth as auth  # noqa: E402
from fake_supabase import FakeSupabase, log_in  # noqa: E402
from services.budgets import set_budget  # noqa: E402
from services.transactions import add_transaction  # noqa: E402
from ui import month_name  # noqa: E402
from test_agent_loop import call, scripted  # noqa: E402

PASSWORD = "test-pass-123"
A, B = "nav-a@example.test", "nav-b@example.test"
PAGES = {"Dashboard": "pages/1_Dashboard.py", "Transactions": "pages/2_Transactions.py",
         "Budgets": "pages/3_Budgets.py", "Assistant": "pages/4_Assistant.py"}
A_AMOUNT = "7,345.00"  # only user A has this amount
TODAY = date.today()
DASHBOARD = month_name(TODAY)  # the Dashboard's title is the month
LANDING_BUTTONS = ["top_log_in", "top_sign_up", "hero_create"]  # the logged-out page


def all_text(app) -> str:
    """Everything a person could read on the page, sidebar included."""
    parts = [e.value for kind in ("markdown", "title", "caption", "info", "error", "success", "warning",
                                  "text", "code")
             for e in getattr(app, kind)]
    parts += [e.label for e in app.expander]
    parts += [str(e.value) for e in app.dataframe] if hasattr(app, "dataframe") else []
    return "\n".join(str(p) for p in parts)


class NavigationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = FakeSupabase()
        os.environ["SUPABASE_URL"] = cls.fake.url
        os.environ["SUPABASE_ANON_KEY"] = "test-anon-key"
        st.cache_resource.clear()
        client = create_client(cls.fake.url, "test-anon-key")
        a_id = client.auth.sign_up({"email": A, "password": PASSWORD}).user.id
        add_transaction(client, a_id, TODAY.replace(day=1), "A's secret rent", "7345", "expense", "Housing")
        set_budget(client, a_id, TODAY.replace(day=1), "Housing", "9000")
        client.auth.sign_out({"scope": "local"})
        client.auth.sign_up({"email": B, "password": PASSWORD})
        cls.models = []
        cls.real_get_chat_model = graph.get_chat_model
        graph.get_chat_model = lambda: cls.models.pop(0)

    @classmethod
    def tearDownClass(cls):
        graph.get_chat_model = cls.real_get_chat_model
        st.cache_resource.clear()
        cls.fake.stop()

    def open_app(self):
        return AppTest.from_file(str(APP / "Home.py"), default_timeout=30).run()

    def log_in(self, app, email, password=PASSWORD, form="login"):
        return log_in(app, email, password, form)

    def log_out(self, app):
        # What choosing Log out in the account menu opens.
        app.switch_page("log_out.py").run()
        return app

    # --- Logged out -------------------------------------------------------------

    def test_logged_out_shows_only_the_login_page(self):
        app = self.open_app()
        self.assertFalse(app.exception)
        # The landing page: no forms until a button opens the dialog.
        self.assertEqual([(b.key, b.label, b.proto.type) for b in app.button],
                         [("top_log_in", "Log in", "tertiary"), ("top_sign_up", "Sign up", "primary"),
                          ("hero_create", "Create account", "primary")])
        self.assertEqual(len(app.text_input), 0)
        self.assertEqual(len(app.sidebar), 0)  # no sidebar and no page menu
        text = all_text(app)
        for part in ("Know where your money goes, and what to do next",
                     "Track spending in pesos, set monthly budgets and ask an assistant that uses your own numbers",
                     'href="#how-it-works">See how it works</a>', 'id="how-it-works"',
                     "Add or import transactions", "Set monthly budgets", "Ask the assistant"):
            self.assertIn(part, text)
        # Nothing made up: no sample figures, testimonials, trials or extra links.
        for made_up in ("Sample data", "Budgets this month", "Pricing", "About", "Contact", "trial",
                        "testimonial"):
            self.assertNotIn(made_up, text)

    def test_hero_image_has_alt_text(self):
        app = self.open_app()
        logo, hero = [image.proto.imgs[0] for image in app.get("image")]
        self.assertTrue(hero.url.endswith(".png"))
        self.assertIn("peso coins", hero.alt)

    def test_each_button_opens_the_right_form(self):
        for key, tab in (("top_log_in", "Log in"), ("top_sign_up", "Sign up"), ("hero_create", "Sign up")):
            app = self.open_app()
            app.button(key=key).click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["auth_dialog"], tab, key)
            # Both forms are in the dialog, on tabs; the chosen one is open.
            self.assertEqual([t.label for t in app.tabs], ["Log in", "Sign up"])
            self.assertTrue({b.key for b in app.button} >= {"login_submit", "register_submit"})

    def test_page_addresses_do_not_exist_while_logged_out(self):
        app = self.open_app()
        for path in PAGES.values():
            with self.assertRaises(ValueError, msg=path):
                app.switch_page(path)

    def test_clear_error_messages(self):
        cases = [
            ("", PASSWORD, "Enter both your email and your password."),
            ("not-an-email", PASSWORD, "does not look right"),
            (A, "wrong-password", "Wrong email or password."),
        ]
        for email, password, expected in cases:
            app = self.log_in(self.open_app(), email, password)
            self.assertFalse(app.exception)
            self.assertEqual(len(app.error), 1, email)
            self.assertIn(expected, app.error[0].value)
            self.assertNotIn("user", app.session_state)
            self.assertEqual(app.session_state["auth_dialog"], "Log in")  # the dialog stays open
            self.assertEqual(app.button(key="login_submit").label, "Log in")  # not stuck busy
            self.assertFalse(app.button(key="login_submit").disabled)

    def test_button_is_busy_while_logging_in(self):
        # Record how the Log in button is drawn, and when Supabase is called.
        import login
        events = []
        real_button, real_action = st.form_submit_button, login.ACTIONS["login"]

        def watching_button(label, **kwargs):
            events.append(("button", label, kwargs.get("disabled", False)))
            return real_button(label, **kwargs)

        def watching_sign_in(email, password):
            events.append(("sign_in",))
            return real_action[2](email, password)

        st.form_submit_button = watching_button
        login.ACTIONS["login"] = (real_action[0], real_action[1], watching_sign_in)
        try:
            app = self.log_in(self.open_app(), A)
        finally:
            st.form_submit_button = real_button
            login.ACTIONS["login"] = real_action
        calls = events.index(("sign_in",))
        # While Supabase is called, the Log in button is drawn disabled with a busy label.
        self.assertIn(("button", "Logging in…", True), events[:calls])
        self.assertEqual(app.title[0].value, DASHBOARD)
        self.assertNotIn("auth_pending", app.session_state)

    # --- Logged in --------------------------------------------------------------

    def test_login_goes_straight_to_the_dashboard(self):
        app = self.log_in(self.open_app(), A)
        self.assertFalse(app.exception)
        self.assertEqual(app.title[0].value, DASHBOARD)
        self.assertIn(A_AMOUNT, all_text(app))
        self.assertNotIn("Log in", [b.label for b in app.button])  # the old logged-in Home view is gone

    def test_registration_goes_straight_to_the_dashboard(self):
        app = self.log_in(self.open_app(), "nav-new@example.test", form="register")
        self.assertFalse(app.exception)
        self.assertEqual(app.title[0].value, DASHBOARD)

    def test_top_navigation_with_an_account_menu(self):
        # A top bar: the four pages, then a section named by the email holding Log out.
        source = (APP / "Home.py").read_text(encoding="utf-8")
        self.assertIn('st.navigation({"": PAGES, user.email: [LOG_OUT]}, position="top")', source)
        self.assertIn('LOG_OUT = st.Page("log_out.py", title="Log out", url_path="logout")', source)
        self.assertNotIn("st.sidebar", source)

    def test_every_page_without_a_sidebar_and_log_out_from_each(self):
        for title, path in PAGES.items():
            app = self.log_in(self.open_app(), A)
            app.switch_page(path).run()
            self.assertFalse(app.exception, title)
            self.assertEqual(app.title[0].value, DASHBOARD if title == "Dashboard" else title)
            self.assertEqual(len(app.sidebar), 0, title)
            self.log_out(app)
            self.assertNotIn("user", app.session_state, title)
            self.assertEqual([b.key for b in app.button], LANDING_BUTTONS, title)

    def test_top_bar_has_text_labels_only(self):
        import ast
        source = (APP / "Home.py").read_text(encoding="utf-8")
        pages = [node for node in ast.walk(ast.parse(source))
                 if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "Page"]
        self.assertGreaterEqual(len(pages), 6)  # four pages, Log out, the login page
        for page in pages:
            keywords = {kw.arg: kw.value for kw in page.keywords}
            self.assertNotIn("icon", keywords)
            title = ast.literal_eval(keywords["title"])
            self.assertTrue(title.replace(" ", "").isalpha(), title)  # no emoji in a label

    # --- Log out ----------------------------------------------------------------

    def test_log_out_signs_out_and_clears_the_session(self):
        signed_out = []
        real_sign_out = auth.sign_out
        auth.sign_out = lambda: (signed_out.append(1), real_sign_out())
        try:
            app = self.log_in(self.open_app(), A)
            app.session_state["chat"] = [{"role": "user", "content": "hi"}]
            app.session_state["page_state"] = 1
            self.log_out(app)
        finally:
            auth.sign_out = real_sign_out
        self.assertEqual(signed_out, [1])
        self.assertFalse(app.exception)
        for key in ("user", "session", "chat", "page_state"):
            self.assertNotIn(key, app.session_state)
        self.assertEqual([b.key for b in app.button], LANDING_BUTTONS)
        self.assertEqual(len(app.sidebar), 0)
        with self.assertRaises(ValueError):
            app.switch_page(PAGES["Dashboard"])

    def test_after_log_out_user_b_sees_none_of_user_a(self):
        app = self.log_in(self.open_app(), A)
        app.switch_page(PAGES["Assistant"]).run()
        self.models[:] = [scripted(
            AIMessage("", tool_calls=[call("get_transactions", {}, "c1")]),
            AIMessage(f"Your rent was ₱{A_AMOUNT}."),
        )]
        app.chat_input[0].set_value("What did I pay for rent?").run()
        self.assertIn(A_AMOUNT, all_text(app))
        self.assertEqual(len(app.session_state["chat"]), 2)

        self.log_out(app)
        self.log_in(app, B)
        self.assertEqual(app.title[0].value, DASHBOARD)
        self.assertEqual(app.session_state["user"].email, B)
        for title, path in PAGES.items():
            app.switch_page(path).run()
            self.assertFalse(app.exception, title)
            text = all_text(app)
            self.assertNotIn(A_AMOUNT, text, title)
            self.assertNotIn("secret rent", text, title)
            self.assertNotIn(A, text, title)
        # The Assistant starts empty for B, and its tools see only B's data.
        self.assertEqual(len(app.chat_message), 0)
        self.assertEqual(app.session_state["chat"], [])
        model = scripted(AIMessage("", tool_calls=[call("get_transactions", {}, "c2")]), AIMessage("Done."))
        self.models[:] = [model]
        app.chat_input[0].set_value("What did I pay for rent?").run()
        tool_result = next(m for m in model.seen[1] if m.type == "tool").content
        self.assertNotIn("7345", tool_result)
        self.assertEqual(len(app.session_state["chat"]), 2)
        self.assertNotIn("What did I pay for rent?\n", str(app.session_state["chat"][0]))


if __name__ == "__main__":
    unittest.main()
