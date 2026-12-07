#!/usr/bin/env python3
"""invest-tracking CLI: track what investment sources say, score it when it comes due, and
keep a journal of your own trades.

Standard library only. Every subcommand prints JSON to stdout, so a skill can read the
result without scraping log text.

  invest.py sources                                      configured sources and their roles
  invest.py posts SOURCE [--pages N] [--all] [--mark-seen]   new Telegram posts since last run
  invest.py episodes [SOURCE ...] [--limit N]            feed items + whether a transcript exists
  invest.py fetch SOURCE ID                              download one episode's audio into the work dir
  invest.py transcribe SOURCE ID                         whisper -> srt/txt in transcripts dir, then QA
  invest.py import SOURCE ID FILE [--srt F] [--date D]   bring your own transcript: corrections + QA
  invest.py qa FILE.txt [FILE.srt] [--duration S]        transcript sanity checks
  invest.py ledger due|scorecard [--today D]             open claims past their check date / hit rate per source
  invest.py decisions sync|due|list [--since D] [--today D]   the user's own trades as a trade journal
  invest.py config                                       print the resolved config and the user-file paths

ID is what `episodes` prints in `id`: an episode number for numbered shows (EP470 or 470),
a date for daily shows (2026-12-04), a video id for YouTube.

Config: $INVEST_TRACKING_HOME/config.json (default ~/.invest-tracking). Keys are documented in
config.example.json at the repo root. No sources are built in: add your own under `sources`,
or switch on a bundled preset with `"presets": ["tw"]`. Everything the tool learns about a
user (lessons, mishearing fixes, whisper prompts) lives in $INVEST_TRACKING_HOME, never in the
plugin directory, so a plugin update cannot erase it.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("INVEST_TRACKING_HOME", Path.home() / ".invest-tracking")).expanduser()
PRESETS = REPO / "presets"

DEFAULTS = {
    # Bundled or user-made source sets: a name under presets/, or a path to a directory
    # holding preset.json (+ optional prompts/ and asr-corrections.tsv).
    "presets": [],
    # Raw transcripts are copyrighted material: they live outside the repo.
    "transcripts_dir": str(HOME / "transcripts"),
    "work_dir": str(HOME / "work"),
    "views_dir": str(HOME / "views"),
    # "mlx" = mlx_whisper (Apple Silicon); "openai" = the openai-whisper CLI and tools
    # that keep its flags (whisper-ctranslate2).
    "whisper_flavor": "mlx",
    "whisper_cmd": None,     # default: mlx_whisper / whisper, by flavor
    "whisper_model": None,   # default: by flavor, see WHISPER_FLAVORS
    "language": None,        # whisper language code; None = auto-detect. A source can override.
    "utc_offset_hours": None,  # episode dates are named in this zone; None = this machine's zone
    "ytdlp_cmd": ["yt-dlp"],
    # First-pass ad label for Telegram posts: an ad word plus a link to one of these hosts.
    "ad_words": ["discount", "promo code", "coupon", "% off", "sponsored", "enroll",
                 "折", "限時", "獨家", "限量", "優惠", "贊助", "團購", "招生", "報名"],
    "ad_link_hosts": ["reurl.cc", "linktr.ee", "s.add.one"],
    # Shell commands printing JSON. Read-only: this tool never writes to the portfolio.
    "holdings_cmd": None,   # {"holdings": [...]} used by invest-digest
    "trades_cmd": None,     # {"trades": [{id, date, symbol, action, ...}]}; --since YYYY-MM-DD is appended
}
WHISPER_FLAVORS = {
    "mlx": {"cmd": ["mlx_whisper"], "model": "mlx-community/whisper-large-v3-turbo"},
    "openai": {"cmd": ["whisper"], "model": "turbo"},
}
UA = "Mozilla/5.0 (invest-tracking)"
TZ: dt.timezone | None = None  # set by load_config from utc_offset_hours


# ---------------------------------------------------------------- config / state

def _expand_cmd(cmd) -> list[str]:
    if isinstance(cmd, str):
        cmd = [cmd]
    return [str(Path(c).expanduser()) if c.startswith("~") else c for c in cmd]


def preset_dir(name: str) -> Path:
    p = Path(name).expanduser()
    return p if p.is_dir() else PRESETS / name


def overlay_dirs(cfg) -> list[Path]:
    """Where prompts and corrections are looked up: the user's files first, then presets."""
    return [HOME] + [preset_dir(n) for n in cfg.get("presets", [])]


def load_config() -> dict:
    global TZ, _AD_WORDS, _AD_HOSTS
    path = HOME / "config.json"
    user = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg = {k: v for k, v in DEFAULTS.items()}
    cfg["sources"] = {}
    for name in user.get("presets", []):
        f = preset_dir(name) / "preset.json"
        if not f.exists():
            raise SystemExit(f"unknown preset {name!r}: {f} not found")
        preset = json.loads(f.read_text(encoding="utf-8"))
        cfg.update(preset.get("defaults", {}))
        for sid, s in preset.get("sources", {}).items():
            cfg["sources"][sid] = dict(s)
    for sid, override in (user.pop("sources", None) or {}).items():
        if override is None:  # "sources": {"some-id": null} switches a preset source off
            cfg["sources"].pop(sid, None)
        else:
            cfg["sources"].setdefault(sid, {}).update(override)
    cfg.update(user)
    for key in ("transcripts_dir", "work_dir", "views_dir"):
        cfg[key] = str(Path(cfg[key]).expanduser())
    flavor = cfg["whisper_flavor"]
    if flavor not in WHISPER_FLAVORS:
        raise SystemExit(f"whisper_flavor must be one of {', '.join(WHISPER_FLAVORS)}; got {flavor!r}")
    cfg["whisper_cmd"] = cfg["whisper_cmd"] or WHISPER_FLAVORS[flavor]["cmd"]
    cfg["whisper_model"] = cfg["whisper_model"] or WHISPER_FLAVORS[flavor]["model"]
    for key in ("whisper_cmd", "ytdlp_cmd"):
        cfg[key] = _expand_cmd(cfg[key])
    off = cfg.get("utc_offset_hours")
    TZ = dt.timezone(dt.timedelta(hours=off)) if off is not None else None
    _AD_WORDS = re.compile("|".join(re.escape(w) for w in cfg["ad_words"]) or r"(?!)", re.I)
    _AD_HOSTS = tuple(cfg["ad_link_hosts"])
    return cfg


def get_source(cfg, sid: str) -> dict:
    if sid not in cfg["sources"]:
        have = ", ".join(cfg["sources"]) or "none (add sources or a preset to config.json)"
        raise SystemExit(f"unknown source {sid!r}; configured: {have}")
    return {"id": sid, **cfg["sources"][sid]}


def load_state() -> dict:
    p = HOME / "state.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save_state(state: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def http_get(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def emit(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def today(args) -> str:
    return getattr(args, "today", None) or dt.date.today().isoformat()


# ---------------------------------------------------------------- telegram posts

_BG_URL = re.compile(r"background-image:url\('([^']+)'\)")
_TEXT_DIV = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
_HREF = re.compile(r'href="([^"]+)"')


def html_to_text(fragment: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", fragment)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def parse_posts(page: str) -> list[dict]:
    """Parse a t.me/s/<channel> page into posts, oldest first.

    A post that is only a photo/video still matters: hosts often post the text and the
    chart as two consecutive messages, and the chart carries the numbers. So media URLs
    are kept even when text is empty.
    """
    posts = []
    for chunk in page.split('<div class="tgme_widget_message_wrap')[1:]:
        m = re.search(r'data-post="([^"/]+)/(\d+)"', chunk)
        if not m:
            continue
        channel, pid = m.group(1), int(m.group(2))
        tm = re.search(r'<time datetime="([^"]+)"', chunk)
        vm = re.search(r'class="tgme_widget_message_views">([^<]+)<', chunk)
        txt_m = _TEXT_DIV.search(chunk)
        text = html_to_text(txt_m.group(1)) if txt_m else ""
        links = []
        if txt_m:
            links = [html.unescape(h) for h in _HREF.findall(txt_m.group(1)) if not h.startswith("?q=")]
        media = [u for u in _BG_URL.findall(chunk) if "telesco.pe/file/" in u]
        posts.append({
            "id": pid,
            "url": f"https://t.me/{channel}/{pid}",
            "datetime": tm.group(1) if tm else None,
            "views": vm.group(1).strip() if vm else None,
            "text": text,
            "links": links,
            "media": media,
            "kind": classify_post(text, links, media),
        })
    posts.sort(key=lambda p: p["id"])
    return posts


_AD_WORDS = re.compile("|".join(re.escape(w) for w in DEFAULTS["ad_words"]), re.I)
_AD_HOSTS = tuple(DEFAULTS["ad_link_hosts"])
_EP_TAG = re.compile(r"\bEP\s?\d{3,4}\b", re.I)


def classify_post(text: str, links: list[str], media: list[str]) -> str:
    """Rough first-pass label. The digest skill makes the real call.

    ad       sponsor / course / discount copy
    episode  new-episode announcement
    link     a bare link with little commentary (fetch the link to judge)
    media    image/video only (read the image: often a guidance table or chart)
    view     everything else: market, sector or stock commentary
    """
    if not text and media:
        return "media"
    # Judge length on the words, not the URLs: a post that is only a long URL is a link.
    bare = re.sub(r"https?://\S+", "", text).strip()
    short = len(bare) < 40
    # Episode announcements open with the EP tag and carry sponsor copy after it;
    # they are episode news first, so this check runs before the ad check.
    if _EP_TAG.match(bare):
        return "episode"
    has_ad_link = any(h in l for l in links for h in _AD_HOSTS)
    if has_ad_link and _AD_WORDS.search(text):
        return "ad"
    if (links or bare != text) and short:
        return "link"
    if not text:
        return "media" if media else "empty"
    return "view"


def cmd_posts(args, cfg) -> int:
    src = get_source(cfg, args.source)
    base = src.get("telegram")
    if not base:
        raise SystemExit(f"source {src['id']!r} has no telegram channel configured")
    state = load_state()
    sstate = state.setdefault(src["id"], {})
    last_seen = sstate.get("last_post_id", 0)
    seen: dict[int, dict] = {}
    url = base
    for _ in range(max(1, args.pages)):
        batch = parse_posts(http_get(url).decode("utf-8", "replace"))
        if not batch:
            break
        for p in batch:
            seen[p["id"]] = p
        oldest = batch[0]["id"]
        if not args.all and oldest <= last_seen:
            break
        url = f"{base}?before={oldest}"
    posts = sorted(seen.values(), key=lambda p: p["id"])
    if not args.all:
        posts = [p for p in posts if p["id"] > last_seen]
    out = {
        "source": src["id"],
        "last_seen_before": last_seen,
        "count": len(posts),
        "by_kind": dict(Counter(p["kind"] for p in posts)),
        "posts": posts,
    }
    if args.mark_seen and posts:
        sstate["last_post_id"] = max(p["id"] for p in posts)
        sstate["last_post_check"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        save_state(state)
        out["marked_seen"] = sstate["last_post_id"]
    emit(out)
    return 0


# ---------------------------------------------------------------- feeds

def _local_date(when: dt.datetime) -> str:
    """Air date in the configured zone (utc_offset_hours), else this machine's zone:
    files are named by the date the listener saw."""
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return when.astimezone(TZ).date().isoformat()


def _parse_pubdate(pub: str) -> str | None:
    for fmt in ("%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z"):
        try:
            return _local_date(dt.datetime.strptime(pub.strip(), fmt))
        except ValueError:
            continue
    return None


def parse_rss(xml_bytes: bytes, id_pattern: str | None = r"EP\s?(\d{1,4})\b") -> list[dict]:
    """Podcast RSS -> items, newest first as the feed lists them.

    `id` is the episode number when the title carries one (per-source pattern); shows
    without numbers (daily shows) use the air date. `ep` keeps the integer when there is one.
    """
    pat = re.compile(id_pattern, re.I) if id_pattern else None
    eps = []
    for item in ET.fromstring(xml_bytes).iter("item"):
        title = (item.findtext("title") or "").strip()
        m = pat.search(title) if pat else None
        enc = item.find("enclosure")
        date = _parse_pubdate(item.findtext("pubDate") or "")
        num = int(m.group(1)) if m else None
        eps.append({
            "id": str(num) if num is not None else (date if not pat else None),
            "ep": num,
            "title": title,
            "date": date,
            "audio": enc.get("url") if enc is not None else None,
            "description": html_to_text(item.findtext("description") or "")[:600],
        })
    return eps


_ATOM = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


def parse_youtube_feed(xml_bytes: bytes) -> list[dict]:
    """YouTube channel Atom feed (latest ~15 uploads) -> items; id is the video id."""
    out = []
    for e in ET.fromstring(xml_bytes).findall("a:entry", _ATOM):
        vid = e.findtext("yt:videoId", namespaces=_ATOM)
        pub = e.findtext("a:published", namespaces=_ATOM) or ""
        try:
            date = _local_date(dt.datetime.fromisoformat(pub))
        except ValueError:
            date = None
        out.append({
            "id": vid, "ep": None,
            "title": (e.findtext("a:title", namespaces=_ATOM) or "").strip(),
            "date": date,
            "audio": f"https://www.youtube.com/watch?v={vid}",
            "description": "",
        })
    return out


def load_items(src: dict) -> list[dict]:
    raw = http_get(src["feed"], timeout=60)
    if src["kind"] == "youtube":
        return parse_youtube_feed(raw)
    return parse_rss(raw, src.get("id_pattern"))


def slug(item: dict) -> str:
    return f'ep{item["ep"]}' if item.get("ep") is not None else str(item["id"]).replace("-", "")


def transcript_base(cfg, src: dict, item: dict) -> Path:
    return Path(cfg["transcripts_dir"]) / f'{item["date"]}_{src["id"]}-{slug(item)}'


def find_transcript(cfg, src: dict, item: dict) -> Path | None:
    d = Path(cfg["transcripts_dir"])
    if not d.is_dir():
        return None
    hits = sorted(d.glob(f'*_{src["id"]}-{slug(item)}.txt'))
    return hits[-1] if hits else None


def normalize_id(label: str) -> str:
    m = re.fullmatch(r"(?:EP\s?)?(\d{1,4})", label.strip(), re.I)
    return str(int(m.group(1))) if m else label.strip()


def get_item(cfg, src: dict, label: str) -> dict:
    want = normalize_id(label)
    for item in load_items(src):
        if item["id"] == want:
            return item
    raise SystemExit(f"{src['id']}: {label} is not in the feed (try `invest.py episodes {src['id']}`)")


def cmd_sources(args, cfg) -> int:
    rows = []
    for sid, s in cfg["sources"].items():
        rows.append({"id": sid, "name": s.get("name"), "role": s.get("role", "view"), "kind": s.get("kind"),
                     "auto_transcribe": s.get("auto_transcribe", False), "telegram": bool(s.get("telegram"))})
    emit({"sources": rows})
    return 0


def cmd_episodes(args, cfg) -> int:
    ids = args.source or [sid for sid, s in cfg["sources"].items() if s.get("feed")]
    out, errors = {}, {}
    for sid in ids:
        src = get_source(cfg, sid)
        try:
            items = [i for i in load_items(src) if i["id"]][: args.limit]
        except Exception as e:  # one dead feed must not hide the others
            errors[sid] = f"{type(e).__name__}: {e}"
            continue
        for i in items:
            t = find_transcript(cfg, src, i)
            i["transcript"] = str(t) if t else None
            i.pop("description", None)
        missing = [i["id"] for i in items if not i["transcript"]]
        out[sid] = {
            "name": src.get("name"), "role": src.get("role", "view"),
            "auto_transcribe": src.get("auto_transcribe", False),
            "episodes": items, "missing_transcripts": missing,
        }
    emit({"sources": out, "errors": errors})
    return 0 if not errors else 4


def cmd_fetch(args, cfg) -> int:
    src = get_source(cfg, args.source)
    item = get_item(cfg, src, args.id)
    work = Path(cfg["work_dir"])
    work.mkdir(parents=True, exist_ok=True)
    out = work / f'{src["id"]}-{slug(item)}.mp3'
    if not out.exists() or out.stat().st_size < 1_000_000:
        if src["kind"] == "youtube":
            cmd = cfg["ytdlp_cmd"] + ["-x", "--audio-format", "mp3", "-o", str(out.with_suffix(".%(ext)s")), item["audio"]]
            if subprocess.run(cmd).returncode != 0 or not out.exists():
                raise SystemExit(f"yt-dlp failed for {item['audio']}")
        else:
            out.write_bytes(http_get(item["audio"], timeout=600))
    emit({"source": src["id"], "id": item["id"], "mp3": str(out), "bytes": out.stat().st_size})
    return 0


# ---------------------------------------------------------------- transcription + QA

def load_prompt(cfg, source_id: str) -> str:
    """Whisper initial prompt: the source's own file wins over a `_default.txt`, and the
    user's files win over a preset's. No file at all means no prompt."""
    for name in (f"{source_id}.txt", "_default.txt"):
        for d in overlay_dirs(cfg):
            p = d / "prompts" / name
            if p.exists():
                return " ".join(l.strip() for l in p.read_text(encoding="utf-8").splitlines()
                                if l.strip() and not l.startswith("#"))
    return ""


def load_corrections(cfg) -> list[tuple[str, str]]:
    """wrong -> right pairs from the user's table and every preset's; the user's entry wins.
    Longest first, so an entry that contains another is applied before it."""
    pairs: dict[str, str] = {}
    for d in reversed(overlay_dirs(cfg)):
        f = d / "asr-corrections.tsv"
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            if not line.strip() or line.startswith("#") or len(parts) < 2:
                continue
            pairs[parts[0]] = parts[1]
    return sorted(pairs.items(), key=lambda kv: -len(kv[0]))


def apply_corrections(text: str, pairs: list[tuple[str, str]]) -> tuple[str, dict]:
    hits = {}
    for wrong, right in pairs:
        n = text.count(wrong)
        if n:
            text = text.replace(wrong, right)
            hits[f"{wrong}->{right}"] = n
    return text, hits


def _ts(s: str) -> float:
    h, m, rest = s.split(":")
    sec, ms = rest.replace(".", ",").split(",")
    return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000


def qa_report(txt: Path, srt: Path | None, duration: float | None) -> dict:
    """The three checks that caught silent whisper failures before.

    1. most repeated line: a repetition loop shows up as one line hundreds of times
    2. last timestamp vs audio length: a truncated run ends early
    3. gaps over 30s: a swallowed middle section
    Python compares strings exactly, so the macOS CJK collation trap of `sort | uniq`
    (distinct Chinese lines counted as equal) does not apply here.
    """
    lines = [l.strip() for l in txt.read_text(encoding="utf-8").splitlines() if l.strip()]
    top = Counter(lines).most_common(3)
    rep = {"lines": len(lines), "top_repeats": top, "warnings": []}
    if top and top[0][1] >= 20:
        rep["warnings"].append(f"line repeated {top[0][1]}x: possible repetition loop")
    if srt and srt.exists():
        stamps = re.findall(r"(\d\d:\d\d:\d\d[,.]\d{3}) --> (\d\d:\d\d:\d\d[,.]\d{3})", srt.read_text(encoding="utf-8"))
        if stamps:
            last = _ts(stamps[-1][1])
            rep["last_timestamp_s"] = round(last)
            gaps, prev_end = [], None
            for a, b in stamps:
                start = _ts(a)
                if prev_end is not None and start - prev_end > 30:
                    gaps.append({"before": a, "gap_s": round(start - prev_end)})
                prev_end = _ts(b)
            rep["gaps_over_30s"] = gaps
            if gaps:
                rep["warnings"].append(f"{len(gaps)} gap(s) over 30s")
            if duration and last < duration - 120:
                rep["warnings"].append(f"transcript ends at {round(last)}s, audio is {round(duration)}s")
    rep["ok"] = not rep["warnings"]
    return rep


def audio_duration(path: Path) -> float | None:
    if shutil.which("afinfo"):  # macOS
        out = subprocess.run(["afinfo", str(path)], capture_output=True, text=True).stdout
        m = re.search(r"estimated duration: ([\d.]+)", out)
        if m:
            return float(m.group(1))
    if shutil.which("ffprobe"):
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True).stdout
        try:
            return float(out.strip())
        except ValueError:
            pass
    return None


def finish_transcript(cfg, src: dict, item: dict, txt: Path, srt: Path | None, duration: float | None) -> dict:
    """Apply the correction tables, file the transcript under its date and source, run QA."""
    pairs = load_corrections(cfg)
    dest = transcript_base(cfg, src, item)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fixes: dict = {}
    for ext, p in (("txt", txt), ("srt", srt)):
        if p is None or not p.exists():
            continue
        text, hits = apply_corrections(p.read_text(encoding="utf-8"), pairs)
        dest.with_suffix(f".{ext}").write_text(text, encoding="utf-8")
        if ext == "txt":
            fixes = hits
    has_srt = srt is not None and srt.exists()
    rep = qa_report(dest.with_suffix(".txt"), dest.with_suffix(".srt") if has_srt else None, duration)
    rep.update({"source": src["id"], "id": item["id"], "transcript": str(dest.with_suffix(".txt")),
                "corrections": fixes})
    return rep


def whisper_argv(cfg, src: dict, mp3: Path, work: Path, name: str) -> list[str]:
    # condition-on-previous-text off: otherwise the model feeds on its own output and can
    # loop for thousands of lines with exit code 0.
    if cfg["whisper_flavor"] == "openai":  # writes <audio stem>.<ext> into --output_dir
        cmd = cfg["whisper_cmd"] + [
            str(mp3), "--model", cfg["whisper_model"], "--output_dir", str(work), "--output_format", "all",
            "--condition_on_previous_text", "False", "--verbose", "False"]
        prompt_flag = "--initial_prompt"
    else:
        cmd = cfg["whisper_cmd"] + [
            str(mp3), "--model", cfg["whisper_model"], "--output-dir", str(work), "--output-name", name,
            "--output-format", "all", "--condition-on-previous-text", "False", "--verbose", "False"]
        prompt_flag = "--initial-prompt"
    lang = src.get("language") or cfg.get("language")
    if lang:
        cmd += ["--language", lang]
    prompt = load_prompt(cfg, src["id"])
    if prompt:
        cmd += [prompt_flag, prompt]
    return cmd


def cmd_transcribe(args, cfg) -> int:
    src = get_source(cfg, args.source)
    item = get_item(cfg, src, args.id)
    work = Path(cfg["work_dir"])
    name = f'{src["id"]}-{slug(item)}'
    mp3 = work / f"{name}.mp3"
    if not mp3.exists():
        raise SystemExit(f"{mp3} missing: run `invest.py fetch {src['id']} {item['id']}` first")
    cmd = whisper_argv(cfg, src, mp3, work, name)
    try:
        proc = subprocess.run(cmd, env=dict(os.environ, HF_HUB_DISABLE_XET="1"))
    except FileNotFoundError:
        raise SystemExit(f"{cmd[0]} not found: install it, or set whisper_cmd / whisper_flavor in config.json; "
                         f"a transcript made elsewhere can come in through `invest.py import`")
    if proc.returncode != 0:
        raise SystemExit(f"whisper exited {proc.returncode}")
    rep = finish_transcript(cfg, src, item, work / f"{name}.txt", work / f"{name}.srt", audio_duration(mp3))
    emit(rep)
    return 0 if rep["ok"] else 3


def cmd_import(args, cfg) -> int:
    """A transcript made elsewhere (pasted text, platform captions, another ASR tool)."""
    src = get_source(cfg, args.source)
    if args.date:  # no feed lookup: works for sources that have no feed at all
        want = normalize_id(args.id)
        item = {"id": want, "ep": int(want) if want.isdigit() else None, "date": args.date}
    else:
        item = get_item(cfg, src, args.id)
    txt = Path(args.file).expanduser()
    if not txt.exists():
        raise SystemExit(f"{txt} not found")
    rep = finish_transcript(cfg, src, item, txt, Path(args.srt).expanduser() if args.srt else None, None)
    emit(rep)
    return 0 if rep["ok"] else 3


def cmd_qa(args, cfg) -> int:
    txt = Path(args.txt)
    rep = qa_report(txt, Path(args.srt) if args.srt else txt.with_suffix(".srt"), args.duration)
    emit(rep)
    return 0 if rep["ok"] else 3


# ---------------------------------------------------------------- ledgers

def read_latest(path: Path, key: str) -> list[dict]:
    """Append-only JSONL where a later line with the same `key` replaces the earlier one.

    Resolving a claim or filling in a decision's reason is a new line, never an edit,
    so the file keeps its own history. Lines without the key are kept as they are.
    """
    if not path.exists():
        return []
    latest: dict[str, dict] = {}
    loose = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise SystemExit(f"{path}:{n}: not valid JSON ({e.msg})")
        if row.get(key):
            latest[row[key]] = row
        else:
            loose.append(row)
    return loose + list(latest.values())


def append_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


RESOLVED = {"hit": 1.0, "partial": 0.5, "miss": 0.0}


def scorecard(rows: list[dict]) -> dict:
    """Hit rate per source, and per source x claim topic.

    Each call stands on its own evidence: a resolved claim without an `evidence` field is
    counted in `missing_evidence` so the reader knows how much of the score can be rechecked.

    partial counts half. `uncheckable` is tracked but stays out of the hit rate: it says
    how much of a source's talk carries information, which is a different question.
    """
    def blank():
        return Counter()

    by_source: dict[str, Counter] = defaultdict(blank)
    by_topic: dict[tuple, Counter] = defaultdict(blank)
    for r in rows:
        if r.get("type") != "claim":
            continue
        res = r.get("result", "open")
        src = r.get("source", "?")
        by_source[src][res] += 1
        by_topic[(src, r.get("topic", "other"))][res] += 1
        if res in RESOLVED and not r.get("evidence"):
            by_source[src]["missing_evidence"] += 1

    def summarize(c: Counter) -> dict:
        resolved = sum(c[k] for k in RESOLVED)
        out = {k: c[k] for k in ("open", "hit", "partial", "miss", "uncheckable") if c[k]}
        out["resolved"] = resolved
        out["hit_rate"] = round(sum(RESOLVED[k] * c[k] for k in RESOLVED) / resolved, 2) if resolved else None
        total = sum(c[k] for k in ('open', 'hit', 'partial', 'miss', 'uncheckable'))
        out["uncheckable_share"] = round(c["uncheckable"] / total, 2) if total else None
        out["small_sample"] = resolved < 5
        if c["missing_evidence"]:  # resolved with no primary source recorded: recheck these
            out["missing_evidence"] = c["missing_evidence"]
        return out

    return {
        "by_source": {s: summarize(c) for s, c in sorted(by_source.items())},
        "by_topic": [{"source": s, "topic": t, **summarize(c)} for (s, t), c in sorted(by_topic.items())],
    }


def cmd_ledger(args, cfg) -> int:
    rows = read_latest(Path(cfg["views_dir"]) / "ledger.jsonl", "id")
    if args.action == "due":
        t = today(args)
        due = [r for r in rows if r.get("type") == "claim" and r.get("result", "open") == "open"
               and r.get("check_by") and r["check_by"] <= t]
        emit({"today": t, "count": len(due), "due": sorted(due, key=lambda r: r["check_by"])})
    else:
        emit(scorecard(rows))
    return 0


DECISION_STUB = {"sources": [], "reason": None, "thesis_break": None, "review_by": None,
                 "result": "open", "status": "needs_reason"}


def run_json_cmd(cmd, extra: list[str]) -> dict:
    if not cmd:
        raise SystemExit("trades_cmd is not configured (see config.example.json)")
    argv = (cmd.split() if isinstance(cmd, str) else list(cmd)) + extra
    p = subprocess.run([str(Path(a).expanduser()) if a.startswith("~") else a for a in argv],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"trades_cmd exited {p.returncode}: {p.stderr.strip()[:300]}")
    return json.loads(p.stdout)


def cmd_decisions(args, cfg) -> int:
    path = Path(cfg["views_dir"]) / "decisions.jsonl"
    rows = read_latest(path, "trade_id")
    if args.action == "sync":
        since = args.since or (dt.date.today() - dt.timedelta(days=120)).isoformat()
        trades = run_json_cmd(cfg.get("trades_cmd"), ["--since", since]).get("trades", [])
        known = {r["trade_id"] for r in rows if r.get("trade_id")}
        new = []
        for t in sorted(trades, key=lambda t: (t.get("date") or "", t["id"])):
            if t["id"] in known:
                continue
            new.append({"trade_id": t["id"], "date": t.get("date"), "market": t.get("market"),
                        "symbol": t.get("symbol"), "name": t.get("name"), "action": t.get("action"),
                        "quantity": t.get("quantity"), "price": t.get("price"),
                        **DECISION_STUB, "logged": dt.date.today().isoformat()})
        append_jsonl(path, new)
        emit({"since": since, "trades_seen": len(trades), "added": len(new), "new": new})
    elif args.action == "due":
        t = today(args)
        emit({
            "today": t,
            "needs_reason": [r for r in rows if r.get("status") == "needs_reason"],
            "review_due": sorted([r for r in rows if r.get("result", "open") == "open" and r.get("review_by")
                                  and r["review_by"] <= t], key=lambda r: r["review_by"]),
        })
    else:
        emit({"count": len(rows), "decisions": sorted(rows, key=lambda r: r.get("date") or "")})
    return 0


def cmd_config(args, cfg) -> int:
    emit({"INVEST_TRACKING_HOME": str(HOME), **cfg, "user_files": {
        # Written by the skills as they learn; read on every run. Missing files are fine.
        "lessons": str(HOME / "lessons.md"),
        "principles_override": str(HOME / "principles.md"),
        "asr_corrections": str(HOME / "asr-corrections.tsv"),
        "prompts_dir": str(HOME / "prompts"),
    }})
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="invest.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sources")
    p = sub.add_parser("posts"); p.add_argument("source")
    p.add_argument("--pages", type=int, default=3)
    p.add_argument("--all", action="store_true", help="ignore state, return every post on the fetched pages")
    p.add_argument("--mark-seen", action="store_true", help="advance last_post_id after printing")
    p = sub.add_parser("episodes"); p.add_argument("source", nargs="*")
    p.add_argument("--limit", type=int, default=5)
    p = sub.add_parser("fetch"); p.add_argument("source"); p.add_argument("id")
    p = sub.add_parser("transcribe"); p.add_argument("source"); p.add_argument("id")
    p = sub.add_parser("import"); p.add_argument("source"); p.add_argument("id"); p.add_argument("file")
    p.add_argument("--srt"); p.add_argument("--date", help="air date YYYY-MM-DD; skips the feed lookup")
    p = sub.add_parser("qa"); p.add_argument("txt"); p.add_argument("srt", nargs="?")
    p.add_argument("--duration", type=float)
    p = sub.add_parser("ledger"); p.add_argument("action", choices=["due", "scorecard"])
    p.add_argument("--today")
    p = sub.add_parser("decisions"); p.add_argument("action", choices=["sync", "due", "list"])
    p.add_argument("--since"); p.add_argument("--today")
    sub.add_parser("config")
    args = ap.parse_args(argv)
    cfg = load_config()
    return {"sources": cmd_sources, "posts": cmd_posts, "episodes": cmd_episodes, "fetch": cmd_fetch,
            "transcribe": cmd_transcribe, "import": cmd_import, "qa": cmd_qa, "ledger": cmd_ledger, "decisions": cmd_decisions,
            "config": cmd_config}[args.cmd](args, cfg)


if __name__ == "__main__":
    sys.exit(main())
