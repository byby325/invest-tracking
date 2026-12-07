"""Parser and QA tests. Fixtures are synthetic: no real channel or episode content."""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import invest  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


class ParsePosts(unittest.TestCase):
    def setUp(self):
        self.posts = invest.parse_posts((FIX / "channel.html").read_text(encoding="utf-8"))
        self.by_id = {p["id"]: p for p in self.posts}

    def test_sorted_oldest_first(self):
        self.assertEqual([p["id"] for p in self.posts], [100, 101, 102, 103])

    def test_text_keeps_line_breaks_and_links(self):
        p = self.by_id[101]
        self.assertIn("rising,\nbut", p["text"])
        self.assertEqual(p["links"], ["https://example.com/report"])
        self.assertEqual(p["views"], "12.3K")
        self.assertEqual(p["datetime"], "2026-12-01T01:00:00+00:00")
        self.assertEqual(p["kind"], "view")

    def test_media_only_post_is_kept_with_image(self):
        p = self.by_id[102]
        self.assertEqual(p["text"], "")
        self.assertEqual(p["media"], ["https://cdn5.telesco.pe/file/abc123.jpg"])
        self.assertEqual(p["kind"], "media")

    def test_ad_and_episode_labels(self):
        self.assertEqual(self.by_id[100]["kind"], "ad")
        self.assertEqual(self.by_id[103]["kind"], "episode")

    def test_url_only_text_is_a_link(self):
        url = "https://news.example.com/2026/12/a-very-long-press-release-path"
        self.assertEqual(invest.classify_post(url, [url], []), "link")

    def test_episode_with_sponsor_copy_is_still_an_episode(self):
        text = "EP720 | 標題\n本集由某品牌贊助，限時85折"
        self.assertEqual(invest.classify_post(text, ["https://s.add.one/x"], []), "episode")


class ParseFeeds(unittest.TestCase):
    def setUp(self):  # what `"utc_offset_hours": 8` in config does
        invest.TZ = dt.timezone(dt.timedelta(hours=8))
        self.addCleanup(setattr, invest, "TZ", None)

    def test_without_a_configured_zone_dates_use_this_machines_zone(self):
        invest.TZ = None
        when = dt.datetime(2026, 12, 1, 20, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(invest._local_date(when), when.astimezone().date().isoformat())

    def test_episode_fields_and_taiwan_date(self):
        eps = invest.parse_rss((FIX / "feed.xml").read_bytes())
        self.assertEqual(eps[0]["ep"], 999)
        self.assertEqual(eps[0]["id"], "999")
        # 20:00 GMT on Dec 1 is Dec 2 in Taiwan; files are named by Taiwan date.
        self.assertEqual(eps[0]["date"], "2026-12-02")
        self.assertEqual(eps[0]["audio"], "https://example.com/ep999.mp3")
        self.assertEqual(eps[0]["description"], "sample notes")
        self.assertIsNone(eps[1]["ep"])
        self.assertIsNone(eps[1]["id"], "an unnumbered special in a numbered show has no id")

    def test_leading_number_pattern(self):
        xml = (FIX / "feed.xml").read_bytes().replace(b"EP999 | sample title", b"584.[tag] sample title")
        eps = invest.parse_rss(xml, r"^(\d{1,4})\.")
        self.assertEqual(eps[0]["id"], "584")

    def test_daily_show_is_keyed_by_taiwan_date(self):
        eps = invest.parse_rss((FIX / "daily.xml").read_bytes(), None)
        self.assertEqual([e["id"] for e in eps], ["2026-12-04", "2026-12-03"])
        self.assertEqual(invest.slug(eps[0]), "20261204")

    def test_youtube_feed(self):
        items = invest.parse_youtube_feed((FIX / "youtube.xml").read_bytes())
        self.assertEqual(items[0]["id"], "AAAAAAAAAAA")
        self.assertEqual(items[0]["date"], "2026-12-04")  # 17:30 UTC is next morning in Taiwan
        self.assertEqual(items[0]["audio"], "https://www.youtube.com/watch?v=AAAAAAAAAAA")

    def test_id_normalization(self):
        self.assertEqual(invest.normalize_id("EP0470"), "470")
        self.assertEqual(invest.normalize_id("ep 12"), "12")
        self.assertEqual(invest.normalize_id("2026-12-04"), "2026-12-04")


class Corrections(unittest.TestCase):
    """Prompts and corrections come from the user's data dir first, then from presets."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(setattr, invest, "HOME", invest.HOME)
        invest.HOME = Path(self.tmp.name)
        self.cfg = {"presets": ["tw"]}

    def test_nothing_is_built_in_without_a_preset(self):
        self.assertEqual(invest.load_corrections({"presets": []}), [])
        self.assertEqual(invest.load_prompt({"presets": []}, "anything"), "")

    def test_users_files_win_over_the_preset(self):
        (invest.HOME / "prompts").mkdir()
        (invest.HOME / "prompts" / "gooaye.txt").write_text("# note\nmy own vocabulary\n", encoding="utf-8")
        (invest.HOME / "asr-corrections.tsv").write_text("古爱\t我的版本\nACNE\tACME\n", encoding="utf-8")
        self.assertEqual(invest.load_prompt(self.cfg, "gooaye"), "my own vocabulary")
        self.assertIn("隱者", invest.load_prompt(self.cfg, "hermit"), "other sources still use the preset")
        pairs = dict(invest.load_corrections(self.cfg))
        self.assertEqual(pairs["古爱"], "我的版本")
        self.assertEqual(pairs["ACNE"], "ACME")
        self.assertEqual(pairs["深梦宫"], "謝孟恭", "preset entries the user did not override stay")

    def test_longer_entries_apply_before_the_ones_they_contain(self):
        (invest.HOME / "asr-corrections.tsv").write_text("ab\tX\nabc\tY\n", encoding="utf-8")
        fixed, _ = invest.apply_corrections("abc ab", invest.load_corrections({"presets": []}))
        self.assertEqual(fixed, "Y X")

    def test_table_is_well_formed_and_applies(self):
        pairs = invest.load_corrections(self.cfg)
        self.assertTrue(pairs)
        fixed, hits = invest.apply_corrections("欢迎收听古爱,我是深梦宫", pairs)
        self.assertEqual(fixed, "歡迎收聽股癌,我是謝孟恭")
        self.assertIn("深梦宫->謝孟恭", hits)

    def test_every_preset_source_has_a_prompt(self):
        preset = json.loads((invest.PRESETS / "tw" / "preset.json").read_text(encoding="utf-8"))
        for sid in preset["sources"]:
            self.assertTrue((invest.PRESETS / "tw" / "prompts" / f"{sid}.txt").exists(), sid)
        prompt = invest.load_prompt(self.cfg, "gooaye")
        self.assertIn("股癌", prompt)
        self.assertNotIn("#", prompt)
        self.assertIn("財經節目", invest.load_prompt(self.cfg, "no-such-source"))


def srt(entries):
    out = []
    for i, (a, b, t) in enumerate(entries, 1):
        out.append(f"{i}\n{a} --> {b}\n{t}\n")
    return "\n".join(out)


class QaReport(unittest.TestCase):
    def write(self, d, lines, entries):
        txt = Path(d) / "t.txt"; txt.write_text("\n".join(lines), encoding="utf-8")
        s = Path(d) / "t.srt"; s.write_text(srt(entries), encoding="utf-8")
        return txt, s

    def test_clean_transcript_passes(self):
        with tempfile.TemporaryDirectory() as d:
            txt, s = self.write(d, ["第一句", "第二句"], [
                ("00:00:00,000", "00:00:05,000", "第一句"), ("00:00:06,000", "00:59:50,000", "第二句")])
            rep = invest.qa_report(txt, s, duration=3600)
            self.assertTrue(rep["ok"], rep)

    def test_distinct_chinese_lines_are_not_merged(self):
        # macOS `sort | uniq` collation once counted these as one line.
        with tempfile.TemporaryDirectory() as d:
            txt, s = self.write(d, ["然后再来就是", "然后再讲说", "下面一位"], [])
            rep = invest.qa_report(txt, None, None)
            self.assertEqual(rep["top_repeats"][0][1], 1)

    def test_repetition_gap_and_truncation_are_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            txt, s = self.write(d, ["循環"] * 25, [
                ("00:00:00,000", "00:00:05,000", "a"), ("00:02:00,000", "00:10:00,000", "b")])
            rep = invest.qa_report(txt, s, duration=3000)
            self.assertFalse(rep["ok"])
            joined = " ".join(rep["warnings"])
            self.assertIn("repetition", joined)
            self.assertIn("gap", joined)
            self.assertIn("ends at", joined)


class Ledgers(unittest.TestCase):
    def test_later_line_replaces_earlier_by_key(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "l.jsonl"
            invest.append_jsonl(p, [{"id": "a", "result": "open"}, {"type": "stance"}, {"id": "a", "result": "hit"}])
            rows = invest.read_latest(p, "id")
            self.assertEqual(len(rows), 2)
            self.assertIn({"id": "a", "result": "hit"}, rows)

    def test_bad_line_names_file_and_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "l.jsonl"; p.write_text('{"id":"a"}\n{oops\n', encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                invest.read_latest(p, "id")
            self.assertIn("l.jsonl:2", str(cm.exception))

    def test_scorecard_counts_partial_half_and_keeps_uncheckable_out(self):
        rows = [{"type": "claim", "source": "s", "topic": "macro", "result": r}
                for r in ("hit", "partial", "miss", "uncheckable", "open")]
        rows.append({"type": "stance", "source": "s"})
        card = invest.scorecard(rows)["by_source"]["s"]
        self.assertEqual(card["resolved"], 3)
        self.assertEqual(card["hit_rate"], 0.5)
        self.assertEqual(card["uncheckable_share"], 0.2)
        self.assertTrue(card["small_sample"])
        self.assertEqual(card["missing_evidence"], 3)

    def test_scorecard_counts_only_resolved_claims_without_evidence(self):
        rows = [{"type": "claim", "source": "s", "result": "hit", "evidence": "https://example.com"},
                {"type": "claim", "source": "s", "result": "miss"},
                {"type": "claim", "source": "s", "result": "uncheckable"}]
        card = invest.scorecard(rows)["by_source"]["s"]
        self.assertEqual(card["missing_evidence"], 1)
        self.assertEqual(card["uncheckable_share"], 0.33)


class Cli(unittest.TestCase):
    def test_config_merges_source_overrides(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "config.json").write_text(json.dumps({
                "presets": ["tw"], "views_dir": "~/x",
                "sources": {"gooaye": {"auto_transcribe": False}, "yu": None, "new": {"kind": "podcast", "feed": "u"}},
            }), encoding="utf-8")
            out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/invest.py"), "config"],
                                 env=dict(os.environ, INVEST_TRACKING_HOME=d), capture_output=True, text=True, check=True)
            cfg = json.loads(out.stdout)
            self.assertEqual(cfg["INVEST_TRACKING_HOME"], d)
            self.assertFalse(cfg["sources"]["gooaye"]["auto_transcribe"])
            self.assertEqual(cfg["sources"]["gooaye"]["telegram"], "https://t.me/s/Gooaye")
            self.assertNotIn("yu", cfg["sources"])
            self.assertIn("new", cfg["sources"])
            self.assertEqual(cfg["views_dir"], str(Path("~/x").expanduser()))
            self.assertEqual(cfg["transcripts_dir"], str(Path(d) / "transcripts"))
            self.assertEqual(cfg["language"], "zh", "a preset can set config defaults")
            self.assertEqual(cfg["user_files"]["lessons"], str(Path(d) / "lessons.md"))

    def run_cli(self, home, *args):
        return subprocess.run([sys.executable, "-I", str(ROOT / "scripts/invest.py"), *args],
                              env=dict(os.environ, INVEST_TRACKING_HOME=str(home)), capture_output=True, text=True)

    def test_a_fresh_install_has_no_sources(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(json.loads(self.run_cli(d, "sources").stdout), {"sources": []})
            p = self.run_cli(d, "episodes", "gooaye")
            self.assertEqual(p.returncode, 1)
            self.assertIn("add sources or a preset", p.stderr)

    def test_unknown_preset_and_flavor_are_clear_errors(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "config.json").write_text('{"presets": ["nope"]}', encoding="utf-8")
            self.assertIn("unknown preset 'nope'", self.run_cli(d, "config").stderr)
            Path(d, "config.json").write_text('{"whisper_flavor": "x"}', encoding="utf-8")
            self.assertIn("whisper_flavor must be one of", self.run_cli(d, "config").stderr)

    def test_openai_flavor_gets_its_own_command_model_and_flags(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "config.json").write_text('{"whisper_flavor": "openai", "language": "en"}', encoding="utf-8")
            cfg = json.loads(self.run_cli(d, "config").stdout)
            self.assertEqual((cfg["whisper_cmd"], cfg["whisper_model"]), (["whisper"], "turbo"))
        argv = invest.whisper_argv({**cfg, "presets": []}, {"id": "s"}, Path("/w/a.mp3"), Path("/w"), "a")
        self.assertEqual(argv[argv.index("--output_dir") + 1], "/w")
        self.assertEqual(argv[argv.index("--condition_on_previous_text") + 1], "False")
        self.assertEqual(argv[argv.index("--language") + 1], "en")
        self.assertNotIn("--initial_prompt", argv, "no prompt file means no prompt flag")
        self.assertNotIn("--output-name", argv)


class CsvAdapter(unittest.TestCase):
    ADAPTER = ROOT / "scripts" / "csv_adapter.py"

    def run_adapter(self, *args):
        return subprocess.run([sys.executable, "-I", str(self.ADAPTER), *args], capture_output=True, text=True)

    def test_trades_get_stable_ids_numbers_and_since_filter(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.csv"
            f.write_text("Date,Symbol,Action,Quantity,Price,Name\n"
                         "2026-03-12,ACME,BUY,\"1,000\",42.5,Acme\n"
                         "2026-05-20,NORTH,sell,300,18.2,\n\n", encoding="utf-8-sig")
            first = json.loads(self.run_adapter("trades", str(f)).stdout)["trades"]
            again = json.loads(self.run_adapter("trades", str(f)).stdout)["trades"]
            self.assertEqual([t["id"] for t in first], [t["id"] for t in again])
            self.assertEqual(len({t["id"] for t in first}), 2)
            self.assertEqual((first[0]["quantity"], first[0]["action"], first[0]["name"]), (1000.0, "buy", "Acme"))
            self.assertNotIn("name", first[1])
            late = json.loads(self.run_adapter("trades", str(f), "--since", "2026-04-01").stdout)["trades"]
            self.assertEqual([t["symbol"] for t in late], ["NORTH"])

    def test_missing_column_and_bad_number_name_the_problem(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.csv"
            f.write_text("date,symbol\n2026-01-01,A\n", encoding="utf-8")
            self.assertIn("missing column(s) action, quantity, price", self.run_adapter("trades", str(f)).stderr)
            f.write_text("symbol,quantity\nA,lots\n", encoding="utf-8")
            self.assertIn("t.csv:2: quantity is not a number", self.run_adapter("holdings", str(f)).stderr)


class Demo(unittest.TestCase):
    """The README's one-minute demo: fictional data, no network, no whisper."""

    def test_scorecard_matches_the_table_in_the_readme(self):
        out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts/invest.py"), "ledger", "scorecard"],
                             env=dict(os.environ, INVEST_TRACKING_HOME=str(ROOT / "examples" / "demo-home")),
                             capture_output=True, text=True, check=True)
        by = json.loads(out.stdout)["by_source"]
        self.assertEqual({s: (c["resolved"], c["hit_rate"]) for s, c in by.items()},
                         {"harbor": (6, 0.75), "chipchat": (6, 0.42), "moonshot": (2, 0.5)})
        self.assertEqual(by["moonshot"]["uncheckable_share"], 0.4)
        self.assertTrue(by["moonshot"]["small_sample"])
        self.assertEqual(by["chipchat"]["missing_evidence"], 1)


if __name__ == "__main__":
    unittest.main()
