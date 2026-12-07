"""End-to-end: drive the real CLI as a subprocess against a local HTTP server.

The server stands in for t.me/s/Gooaye (two pages, `?before=` pagination), a numbered
podcast feed per show, a daily show keyed by date, a YouTube channel feed, and the audio.
Fake whisper, yt-dlp and trades commands replace the external tools. Every assertion is
on what a user would see: CLI JSON output, exit codes, files on disk, state.json.

Live smoke tests against the real sites run only with INVEST_LIVE=1.
"""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "invest.py"
HERE = Path(__file__).parent
PY = [sys.executable, "-I"]


def post_html(pid, text="", media=None, when="2026-12-01T01:00:00+00:00"):
    body = f'<div class="tgme_widget_message_text js-message_text" dir="auto">{text}</div>' if text else ""
    if media:
        body += f"<a class=\"tgme_widget_message_photo_wrap\" style=\"background-image:url('{media}')\"></a>"
    return (f'<div class="tgme_widget_message_wrap js-widget_message_wrap"><div class="tgme_widget_message" '
            f'data-post="Gooaye/{pid}">{body}<span class="tgme_widget_message_views">1K</span>'
            f'<time datetime="{when}" class="time">x</time></div></div>')


def rss(base, items):
    body = "".join(
        f'<item><title>{t}</title><pubDate>{d}</pubDate><enclosure url="{base}/audio/{a}" type="audio/mpeg"/></item>'
        for t, d, a in items)
    return f'<?xml version="1.0"?><rss><channel>{body}</channel></rss>'.encode()


class FakeSites(http.server.BaseHTTPRequestHandler):
    pages = {}   # before-id (None = latest) -> html
    feeds = {}   # path -> bytes
    mp3 = b"\x00" * 2_000_000

    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/s/Gooaye":
            before = parse_qs(u.query).get("before", [None])[0]
            body, ctype = self.pages.get(int(before) if before else None, "<html></html>").encode(), "text/html"
        elif u.path in self.feeds:
            body, ctype = self.feeds[u.path], "application/xml"
        elif u.path.startswith("/audio/"):
            body, ctype = self.mp3, "audio/mpeg"
        else:
            self.send_error(404); return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class E2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeSites)
        b = cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        FakeSites.pages = {
            None: "<html>" + post_html(203, "記憶體價格續強，但估值偏高") + post_html(204, media="https://cdn5.telesco.pe/file/chart.jpg") + "</html>",
            203: "<html>" + post_html(201, "舊觀點一則") + post_html(202, "年終限時85折 <a href=\"https://reurl.cc/x\">連結</a>") + "</html>",
            201: "<html></html>",
        }
        FakeSites.feeds = {
            "/gooaye.xml": rss(b, [("EP720 | test", "Tue, 01 Dec 2026 20:00:00 GMT", "g720.mp3"),
                                   ("EP719 | test", "Sat, 28 Nov 2026 07:00:00 GMT", "g719.mp3")]),
            "/hermit.xml": rss(b, [("EP470｜test", "Thu, 03 Dec 2026 10:00:00 GMT", "h470.mp3")]),
            "/daily.xml": rss(b, [("2026/12/4 test", "Fri, 04 Dec 2026 01:10:22 +0000", "d1204.mp3")]),
            "/yt.xml": (ROOT / "tests/fixtures/youtube.xml").read_bytes(),
        }

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        b = self.base
        self.config = {
            "presets": ["tw"],
            "whisper_cmd": PY + [str(HERE / "fake_whisper.py")],
            "ytdlp_cmd": PY + [str(HERE / "fake_ytdlp.py")],
            "trades_cmd": PY + [str(HERE / "fake_trades.py")],
            "sources": {
                "gooaye": {"feed": f"{b}/gooaye.xml", "telegram": f"{b}/s/Gooaye"},
                "hermit": {"feed": f"{b}/hermit.xml"},
                "yu": {"feed": f"{b}/daily.xml"},
                "lei": {"feed": f"{b}/yt.xml"},
                "cbdog": None,
            },
        }
        self.write_config()
        (self.home / "transcripts").mkdir()
        # EP719 transcribed under the pre-rename file name: it must still count.
        (self.home / "transcripts" / "2026-11-28_gooaye-ep719.txt").write_text("x", encoding="utf-8")

    def write_config(self):
        (self.home / "config.json").write_text(json.dumps(self.config), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args, env_extra=None, expect=0):
        env = dict(os.environ, INVEST_TRACKING_HOME=str(self.home), **(env_extra or {}))
        p = subprocess.run(PY + [str(CLI), *args], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, expect, f"exit {p.returncode}\nstdout:{p.stdout}\nstderr:{p.stderr}")
        return json.loads(p.stdout) if p.stdout.strip().startswith("{") else p

    # ------------------------------------------------------------ posts

    def test_posts_paginate_then_mark_seen_then_nothing_new(self):
        out = self.run_cli("posts", "gooaye", "--pages", "5")
        self.assertEqual([p["id"] for p in out["posts"]], [201, 202, 203, 204])
        self.assertEqual(out["by_kind"], {"view": 2, "ad": 1, "media": 1})
        self.assertEqual(out["posts"][3]["media"], ["https://cdn5.telesco.pe/file/chart.jpg"])
        self.assertFalse((self.home / "state.json").exists(), "plain read must not advance state")

        out = self.run_cli("posts", "gooaye", "--mark-seen")
        self.assertEqual(out["marked_seen"], 204)
        self.assertEqual(json.loads((self.home / "state.json").read_text())["gooaye"]["last_post_id"], 204)
        self.assertEqual(self.run_cli("posts", "gooaye")["count"], 0)

    def test_new_post_after_mark_seen_is_the_only_one_returned(self):
        self.run_cli("posts", "gooaye", "--mark-seen")
        old = FakeSites.pages[None]
        try:
            FakeSites.pages[None] = "<html>" + post_html(204) + post_html(205, "新的一則") + "</html>"
            self.assertEqual([p["id"] for p in self.run_cli("posts", "gooaye")["posts"]], [205])
        finally:
            FakeSites.pages[None] = old

    def test_posts_on_a_source_without_telegram_is_a_clear_error(self):
        p = self.run_cli("posts", "hermit", expect=1)
        self.assertIn("no telegram channel", p.stderr)

    # ------------------------------------------------------------ episodes across sources

    def test_episodes_lists_every_source_with_its_missing_transcripts(self):
        out = self.run_cli("episodes")
        s = out["sources"]
        self.assertEqual(set(s), {"gooaye", "hermit", "yu", "lei"})
        self.assertEqual(s["gooaye"]["missing_transcripts"], ["720"])
        self.assertEqual(s["hermit"]["missing_transcripts"], ["470"])
        self.assertEqual(s["hermit"]["role"], "foundation")
        self.assertEqual(s["yu"]["missing_transcripts"], ["2026-12-04"])
        self.assertFalse(s["yu"]["auto_transcribe"])
        self.assertEqual(s["lei"]["missing_transcripts"], ["AAAAAAAAAAA", "BBBBBBBBBBB"])

    def test_one_dead_feed_is_reported_without_hiding_the_rest(self):
        self.config["sources"]["yu"]["feed"] = f"{self.base}/gone.xml"
        self.write_config()
        out = self.run_cli("episodes", expect=4)
        self.assertIn("yu", out["errors"])
        self.assertEqual(out["sources"]["hermit"]["missing_transcripts"], ["470"])

    def test_foundation_episode_pipeline_fetch_transcribe_qa(self):
        got = self.run_cli("fetch", "hermit", "EP470")
        self.assertEqual(got["bytes"], 2_000_000)

        rep = self.run_cli("transcribe", "hermit", "470")
        self.assertTrue(rep["ok"], rep)
        txt = self.home / "transcripts" / "2026-12-03_hermit-ep470.txt"
        self.assertEqual(rep["transcript"], str(txt))
        self.assertTrue(txt.with_suffix(".srt").exists())
        self.assertIn("歡迎收聽股癌,我是謝孟恭", txt.read_text(encoding="utf-8"))
        self.assertIn("深梦宫->謝孟恭", rep["corrections"])

        args = json.loads((self.home / "work" / "whisper_args.json").read_text(encoding="utf-8"))
        self.assertEqual(args[args.index("--condition-on-previous-text") + 1], "False")
        self.assertIn("隱者", args[args.index("--initial-prompt") + 1], "each source gets its own prompt")

        self.assertEqual(self.run_cli("episodes", "hermit")["sources"]["hermit"]["missing_transcripts"], [])

    def test_openai_flavor_runs_the_same_pipeline(self):
        self.config["whisper_flavor"] = "openai"
        self.write_config()
        self.run_cli("fetch", "hermit", "EP470")
        rep = self.run_cli("transcribe", "hermit", "470")
        self.assertTrue(rep["ok"], rep)
        self.assertTrue((self.home / "transcripts" / "2026-12-03_hermit-ep470.srt").exists())
        args = json.loads((self.home / "work" / "whisper_args.json").read_text(encoding="utf-8"))
        self.assertEqual(args[args.index("--model") + 1], "turbo")
        self.assertEqual(args[args.index("--language") + 1], "zh")
        self.assertIn("隱者", args[args.index("--initial_prompt") + 1])

    def test_missing_whisper_points_to_config_and_import(self):
        self.config["whisper_cmd"] = ["no-such-whisper-binary"]
        self.write_config()
        self.run_cli("fetch", "hermit", "EP470")
        err = self.run_cli("transcribe", "hermit", "470", expect=1).stderr
        self.assertIn("no-such-whisper-binary not found", err)
        self.assertIn("invest.py import", err)

    def test_what_the_user_taught_it_lives_in_home_and_is_applied(self):
        (self.home / "asr-corrections.tsv").write_text("记忆体\t記憶體\n", encoding="utf-8")
        (self.home / "prompts").mkdir()
        (self.home / "prompts" / "hermit.txt").write_text("我自己的詞彙表", encoding="utf-8")
        self.run_cli("fetch", "hermit", "EP470")
        rep = self.run_cli("transcribe", "hermit", "470")
        self.assertIn("记忆体->記憶體", rep["corrections"])
        self.assertIn("深梦宫->謝孟恭", rep["corrections"], "preset fixes still apply")
        args = json.loads((self.home / "work" / "whisper_args.json").read_text(encoding="utf-8"))
        self.assertEqual(args[args.index("--initial-prompt") + 1], "我自己的詞彙表")

    def test_import_a_transcript_made_elsewhere(self):
        mine = self.home / "pasted.txt"
        mine.write_text("欢迎收听古爱\n今天聊利率\n", encoding="utf-8")
        rep = self.run_cli("import", "hermit", "EP470", str(mine))
        self.assertTrue(rep["ok"], rep)
        txt = self.home / "transcripts" / "2026-12-03_hermit-ep470.txt"
        self.assertEqual(rep["transcript"], str(txt))
        self.assertIn("歡迎收聽股癌", txt.read_text(encoding="utf-8"))
        self.assertEqual(self.run_cli("episodes", "hermit")["sources"]["hermit"]["missing_transcripts"], [])

    def test_import_for_a_source_without_a_feed_needs_only_a_date(self):
        self.config["sources"]["newsletter"] = {"name": "A newsletter", "kind": "text"}
        self.write_config()
        mine = self.home / "issue.txt"
        mine.write_text("loop\n" * 30, encoding="utf-8")
        rep = self.run_cli("import", "newsletter", "42", str(mine), "--date", "2026-12-01", expect=3)
        self.assertTrue(rep["transcript"].endswith("2026-12-01_newsletter-ep42.txt"))
        self.assertTrue(any("repetition" in w for w in rep["warnings"]), "imports get the same QA")
        self.assertIn("not found", self.run_cli("import", "newsletter", "43", "nope.txt", "--date", "2026-12-02", expect=1).stderr)

    def test_daily_show_by_date(self):
        self.run_cli("fetch", "yu", "2026-12-04")
        rep = self.run_cli("transcribe", "yu", "2026-12-04")
        self.assertTrue(rep["transcript"].endswith("2026-12-04_yu-20261204.txt"), rep["transcript"])

    def test_youtube_source_downloads_through_ytdlp(self):
        got = self.run_cli("fetch", "lei", "AAAAAAAAAAA")
        self.assertTrue(got["mp3"].endswith("lei-AAAAAAAAAAA.mp3"))
        args = json.loads((self.home / "work" / "ytdlp_args.json").read_text())
        self.assertEqual(args[-1], "https://www.youtube.com/watch?v=AAAAAAAAAAA")
        rep = self.run_cli("transcribe", "lei", "AAAAAAAAAAA")
        self.assertTrue(rep["transcript"].endswith("2026-12-04_lei-AAAAAAAAAAA.txt"))

    def test_repetition_loop_fails_with_exit_3(self):
        self.run_cli("fetch", "gooaye", "EP720")
        rep = self.run_cli("transcribe", "gooaye", "EP720", env_extra={"FAKE_WHISPER_MODE": "loop"}, expect=3)
        self.assertFalse(rep["ok"])
        self.assertTrue(any("repetition" in w for w in rep["warnings"]))

    def test_transcribe_without_fetch_explains_next_step(self):
        p = self.run_cli("transcribe", "gooaye", "EP720", expect=1)
        self.assertIn("fetch gooaye 720", p.stderr)

    def test_unknown_episode_and_source_are_clear_errors(self):
        self.assertIn("not in the feed", self.run_cli("fetch", "gooaye", "EP1", expect=1).stderr)
        self.assertIn("unknown source", self.run_cli("fetch", "nope", "1", expect=1).stderr)

    # ------------------------------------------------------------ ledgers

    def test_decision_ledger_sync_fill_review(self):
        trades = self.home / "trades.json"
        trades.write_text(json.dumps([
            {"id": "t1", "date": "2026-11-20", "symbol": "0050", "name": "元大台灣50", "action": "buy", "quantity": 1000, "price": 84.8},
            {"id": "t2", "date": "2026-12-04", "symbol": "5521", "name": "工信", "action": "buy", "quantity": 2000, "price": 11.4},
        ]), encoding="utf-8")
        env = {"FAKE_TRADES": str(trades)}

        out = self.run_cli("decisions", "sync", "--since", "2026-11-01", env_extra=env)
        self.assertEqual(out["added"], 2)
        self.assertEqual(self.run_cli("decisions", "sync", "--since", "2026-11-01", env_extra=env)["added"], 0,
                         "re-sync must not duplicate trades")

        due = self.run_cli("decisions", "due", "--today", "2026-12-05")
        self.assertEqual([d["trade_id"] for d in due["needs_reason"]], ["t1", "t2"])

        # The digest/review skill records the reason as a new line for the same trade.
        stub = next(d for d in due["needs_reason"] if d["trade_id"] == "t1")
        with (self.home / "views" / "decisions.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({**stub, "status": "reasoned", "sources": ["hermit"], "reason": "core allocation",
                                "thesis_break": "none: long-term core", "review_by": "2026-12-01"}) + "\n")
        due = self.run_cli("decisions", "due", "--today", "2026-12-05")
        self.assertEqual([d["trade_id"] for d in due["needs_reason"]], ["t2"])
        self.assertEqual([d["trade_id"] for d in due["review_due"]], ["t1"])
        self.assertEqual(self.run_cli("decisions", "list")["count"], 2)

    def test_trade_journal_from_a_csv_export(self):
        csv_file = self.home / "trades.csv"
        csv_file.write_text("date,symbol,action,quantity,price\n2026-11-20,ACME,buy,10,42.5\n", encoding="utf-8")
        self.config["trades_cmd"] = PY + [str(ROOT / "scripts" / "csv_adapter.py"), "trades", str(csv_file)]
        self.write_config()
        out = self.run_cli("decisions", "sync", "--since", "2026-11-01")
        self.assertEqual((out["added"], out["new"][0]["symbol"], out["new"][0]["status"]), (1, "ACME", "needs_reason"))
        self.assertEqual(self.run_cli("decisions", "sync", "--since", "2026-11-01")["added"], 0)

    def test_decisions_without_trades_cmd_says_what_to_configure(self):
        del self.config["trades_cmd"]
        self.write_config()
        self.assertIn("trades_cmd is not configured", self.run_cli("decisions", "sync", expect=1).stderr)

    def test_claim_due_and_scorecard(self):
        views = self.home / "views"; views.mkdir()
        lines = [
            {"id": "c1", "type": "claim", "source": "hermit", "topic": "macro", "check_by": "2026-12-01", "result": "open"},
            {"id": "c2", "type": "claim", "source": "gooaye", "topic": "stock", "check_by": "2026-12-31", "result": "open"},
            {"id": "c3", "type": "claim", "source": "gooaye", "topic": "stock", "check_by": "2026-11-01", "result": "open"},
            {"id": "c3", "type": "claim", "source": "gooaye", "topic": "stock", "check_by": "2026-11-01", "result": "hit"},
        ]
        (views / "ledger.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")
        due = self.run_cli("ledger", "due", "--today", "2026-12-05")
        self.assertEqual([d["id"] for d in due["due"]], ["c1"])
        card = self.run_cli("ledger", "scorecard")
        self.assertEqual(card["by_source"]["gooaye"]["hit_rate"], 1.0)
        self.assertEqual(card["by_source"]["hermit"]["resolved"], 0)


@unittest.skipUnless(os.environ.get("INVEST_LIVE") == "1", "set INVEST_LIVE=1 to hit the real sites")
class LiveSmoke(unittest.TestCase):
    """Catches upstream markup or feed changes in the `tw` preset. Read-only; never marks state."""

    def run_cli(self, *args):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "config.json").write_text('{"presets": ["tw"]}', encoding="utf-8")
            p = subprocess.run(PY + [str(CLI), *args], env=dict(os.environ, INVEST_TRACKING_HOME=d),
                               capture_output=True, text=True, timeout=180)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            return json.loads(p.stdout)

    def test_real_channel_parses(self):
        out = self.run_cli("posts", "gooaye", "--all", "--pages", "1")
        self.assertGreaterEqual(out["count"], 5)
        self.assertTrue(all(p["datetime"] for p in out["posts"]))
        self.assertTrue(any(p["text"] for p in out["posts"]))

    def test_every_real_feed_parses(self):
        out = self.run_cli("episodes", "--limit", "2")
        self.assertEqual(out["errors"], {})
        for sid, s in out["sources"].items():
            self.assertEqual(len(s["episodes"]), 2, sid)
            self.assertTrue(all(e["id"] and e["audio"] and e["date"] for e in s["episodes"]), sid)


if __name__ == "__main__":
    unittest.main()
