#!/usr/bin/env python3
"""Ledgerline coding eval: run one long coding task against an OpenAI-compatible
endpoint (e.g. a self-hosted Sushi server), score the answer with hidden tests,
and record speed metrics.

Standard library only (pytest is needed to run the tests).

Examples
--------
  # Point at Sushi on the LAN, 3 samples, up to 2 repair rounds
  export SUSHI_API_KEY=...
  python3 harness/run_eval.py --base-url http://mac-studio.local:8080/v1 \
      --model qwen4-35b-a3b --samples 3 --repair-rounds 2 --label sushi

  # Score a solution file you already have (agentic runs, other UIs)
  python3 harness/run_eval.py --solution path/to/ledgerline.py

  # Write the exact prompt to a file without calling any model
  python3 harness/run_eval.py --dump-prompt prompt.md
"""
from __future__ import annotations

import argparse
import ast
import concurrent.futures as cf
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit("run_eval.py needs Python 3.10 or newer")

ROOT = Path(__file__).resolve().parent.parent
TASK_MD = ROOT / "task" / "TASK.md"
PUBLIC_TESTS = ROOT / "task" / "public_tests" / "test_public.py"
HIDDEN_DIR = ROOT / "hidden_tests"
MANIFEST = HIDDEN_DIR / "manifest.json"

SYSTEM_PROMPT = (
    "You are an expert Python engineer. You write complete, correct, efficient code "
    "that follows specifications exactly. This is a plain chat with no tools: you cannot "
    "run code, read files or explore a working directory."
)

OUTPUT_INSTRUCTIONS = """
---

## Public tests

These tests are provided to clarify the API. A much larger hidden test suite
checks every rule in the specification.

```python
{public_tests}
```

---

## Output format

Reply with the complete contents of `ledgerline.py` in a single fenced code block
that starts with ```python. Do not leave anything out, do not use placeholders or
"..." for omitted code, and do not split the file across several blocks. Keep any
explanation short and put it before the code block.
"""

REPAIR_TEMPLATE = """Your ledgerline.py does not pass the public tests yet.

{problem}

Fix the problems (re-read the specification where needed) and reply with the
complete corrected ledgerline.py in a single ```python code block."""

_print_lock = threading.Lock()


def log(msg: str) -> None:
    with _print_lock:
        print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


# ---------------------------------------------------------------- prompt

def build_prompt() -> str:
    task = TASK_MD.read_text(encoding="utf-8")
    public = PUBLIC_TESTS.read_text(encoding="utf-8").rstrip()
    return task.rstrip() + "\n" + OUTPUT_INSTRUCTIONS.format(public_tests=public)


# ---------------------------------------------------------------- LLM client

class ChatResult:
    def __init__(self):
        self.content = ""
        self.reasoning = ""
        self.finish_reason = None
        self.prompt_tokens = None
        self.completion_tokens = None
        self.tokens_estimated = False
        self.ttft = None
        self.total_time = None
        self.decode_tps = None
        self.error = None
        self.server_timings = None

    def to_dict(self):
        return {
            "finish_reason": self.finish_reason,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "tokens_estimated": self.tokens_estimated,
            "ttft_s": _r(self.ttft),
            "total_s": _r(self.total_time),
            "decode_tok_s": _r(self.decode_tps),
            "content_chars": len(self.content),
            "reasoning_chars": len(self.reasoning),
            "error": self.error,
            "server_timings": self.server_timings,
        }


def _r(x, nd=3):
    return None if x is None else round(x, nd)


def chat(cfg, messages, seed=None) -> ChatResult:
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": cfg.model,
        "messages": messages,
        "temperature": cfg.temperature,
        "top_p": cfg.top_p,
        "max_tokens": cfg.max_tokens,
        "stream": cfg.stream,
    }
    if seed is not None:
        body["seed"] = seed
    if cfg.stream:
        body["stream_options"] = {"include_usage": True}
    if cfg.thinking in ("on", "off"):
        body["chat_template_kwargs"] = {"enable_thinking": cfg.thinking == "on"}
    body.update(cfg.extra_body)

    attempts = cfg.retries + 1
    last = None
    for attempt in range(attempts):
        try:
            return _chat_once(cfg, url, body)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:500]
            if e.code == 400 and "stream_options" in body:
                body = {k: v for k, v in body.items() if k != "stream_options"}
                last = f"HTTP 400 ({detail}); retrying without stream_options"
                continue
            last = f"HTTP {e.code}: {detail}"
            if e.code in (401, 403, 404):
                break
        except Exception as e:  # network errors, timeouts, bad JSON
            last = f"{type(e).__name__}: {e}"
        if attempt + 1 < attempts:
            time.sleep(min(30, 5 * (attempt + 1)))
    res = ChatResult()
    res.error = last
    return res


def _chat_once(cfg, url, body) -> ChatResult:
    headers = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    if body.get("stream"):
        headers["Accept"] = "text/event-stream"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    res = ChatResult()
    t0 = time.perf_counter()
    t_first = None
    chunks = 0
    content, reasoning = [], []
    with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
        if not body.get("stream"):
            data = json.loads(resp.read().decode("utf-8"))
            t_first = time.perf_counter()
            msg = (data.get("choices") or [{}])[0].get("message", {}) or {}
            content.append(msg.get("content") or "")
            reasoning.append(msg.get("reasoning_content") or msg.get("reasoning") or "")
            res.finish_reason = (data.get("choices") or [{}])[0].get("finish_reason")
            usage = data.get("usage") or {}
            res.server_timings = data.get("timings")
        else:
            usage = {}
            for raw_line in resp:
                line = raw_line.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if chunk.get("usage"):
                    usage = chunk["usage"]
                if chunk.get("timings"):
                    res.server_timings = chunk["timings"]
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    c = delta.get("content")
                    r = delta.get("reasoning_content") or delta.get("reasoning")
                    if c or r:
                        if t_first is None:
                            t_first = time.perf_counter()
                        chunks += 1
                        if c:
                            content.append(c)
                        if r:
                            reasoning.append(r)
                    if choice.get("finish_reason"):
                        res.finish_reason = choice["finish_reason"]
    t_end = time.perf_counter()
    res.content = "".join(content)
    res.reasoning = "".join(reasoning)
    res.total_time = t_end - t0
    res.ttft = (t_first - t0) if t_first is not None else None
    res.prompt_tokens = usage.get("prompt_tokens")
    res.completion_tokens = usage.get("completion_tokens")
    if res.completion_tokens is None:
        res.tokens_estimated = True
        res.completion_tokens = chunks if chunks else round((len(res.content) + len(res.reasoning)) / 3.5)
    if t_first is not None and res.completion_tokens and t_end > t_first and body.get("stream"):
        res.decode_tps = res.completion_tokens / (t_end - t_first)
    elif res.completion_tokens and res.total_time:
        res.decode_tps = res.completion_tokens / res.total_time  # non-streaming: includes prefill
    return res


# ---------------------------------------------------------------- extraction & static checks

THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
FENCE_RE = re.compile(r"```[ \t]*(?:python|py|python3)?[ \t]*\r?\n(.*?)```", re.S | re.I)
OPEN_FENCE_RE = re.compile(r"```[ \t]*(?:python|py|python3)?[ \t]*\r?\n(.*)\Z", re.S | re.I)


def extract_code(text: str):
    """Return (code or None, note)."""
    text = THINK_RE.sub("", text)
    if "</think>" in text.lower():
        text = re.split(r"</think>", text, flags=re.I)[-1]
    blocks = FENCE_RE.findall(text)
    if blocks:
        with_wb = [b for b in blocks if "class Workbook" in b]
        if with_wb:
            # Models often write a file, find problems and rewrite it, so the last
            # complete version is the final answer. Skip versions that do not compile.
            compiling = [b for b in with_wb if _compiles(b)]
            pick = (compiling or with_wb)[-1]
            if len(blocks) == 1:
                note = "fenced"
            else:
                note = f"fenced ({len(blocks)} blocks, picked last complete one with Workbook"
                note += ", skipping ones that do not compile)" if compiling and compiling[-1] is not with_wb[-1] else ")"
        else:
            pick = max(blocks, key=len)
            note = f"fenced ({len(blocks)} blocks, none with Workbook, picked longest)"
        if text.count("```") % 2 == 1:
            note += "; a later rewrite was cut off and ignored"
        return pick, note
    m = OPEN_FENCE_RE.search(text)
    if m and "class Workbook" in m.group(1):
        return m.group(1), "unterminated fence (likely truncated)"
    if "class Workbook" in text:
        return text, "no fence, used whole reply"
    return None, "no code found"


def _compiles(code: str) -> bool:
    try:
        ast.parse(code)
        return True
    except SyntaxError:
        return False


def static_checks(code: str) -> dict:
    info = {"lines": code.count("\n") + 1, "syntax_ok": True, "syntax_error": None,
            "non_stdlib_imports": [], "uses_eval_exec_compile": False,
            "defines_workbook": False, "defines_cellerror": False}
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        info["syntax_ok"] = False
        info["syntax_error"] = f"line {e.lineno}: {e.msg}"
        return info
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    bad = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                top = a.name.split(".")[0]
                if top not in stdlib:
                    bad.add(top)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                top = node.module.split(".")[0]
                if top not in stdlib:
                    bad.add(top)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in ("eval", "exec", "compile"):
                info["uses_eval_exec_compile"] = True
    for node in tree.body:
        names = []
        if isinstance(node, ast.ClassDef):
            names = [node.name]
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        if "Workbook" in names:
            info["defines_workbook"] = True
        if "CellError" in names:
            info["defines_cellerror"] = True
    info["non_stdlib_imports"] = sorted(bad)
    return info


# ---------------------------------------------------------------- running tests

def _test_env(solution_dir: Path) -> dict:
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP")
           if k in os.environ}
    env["PYTHONPATH"] = str(solution_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONHASHSEED"] = "0"
    for k in ("LEDGERLINE_TEST_TIMEOUT", "LEDGERLINE_PERF_TIMEOUT"):
        if k in os.environ:
            env[k] = os.environ[k]
    return env


def run_pytest(test_path: Path, solution_dir: Path, junit: Path, timeout: float, tb: str = "line"):
    cmd = [sys.executable, "-m", "pytest", str(test_path), "-q", "-p", "no:cacheprovider",
           "-o", "addopts=", f"--rootdir={test_path.parent}", f"--junitxml={junit}", f"--tb={tb}", "-rN"]
    try:
        proc = subprocess.run(cmd, cwd=str(solution_dir), env=_test_env(solution_dir),
                              capture_output=True, text=True, timeout=timeout)
        out = proc.stdout + proc.stderr
        timed_out = False
    except subprocess.TimeoutExpired as e:
        out = ((e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))
        out += f"\n[harness] pytest killed after {timeout:.0f}s"
        timed_out = True
    passed, failed_names, total_seen = 0, [], 0
    if junit.exists() and not timed_out:
        try:
            for tc in ET.parse(junit).getroot().iter("testcase"):
                total_seen += 1
                name = f"{tc.get('classname', '')}::{tc.get('name', '')}"
                if any(child.tag in ("failure", "error", "skipped") for child in tc):
                    failed_names.append(name)
                else:
                    passed += 1
        except ET.ParseError:
            pass
    return {"passed": passed, "seen": total_seen, "failed": failed_names, "timed_out": timed_out, "output": out}


def load_manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def score_solution(code: str, workdir: Path, manifest: dict) -> dict:
    """Write code to workdir/ledgerline.py, run public + hidden tests, return results."""
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "ledgerline.py").write_text(code, encoding="utf-8")
    pub_dir = workdir / "public"
    pub_dir.mkdir(exist_ok=True)
    shutil.copy(PUBLIC_TESTS, pub_dir / "test_public.py")
    public = run_pytest(pub_dir / "test_public.py", workdir, workdir / "public_junit.xml", timeout=300, tb="short")
    public_total = manifest["public"]["count"]
    (workdir / "public_output.txt").write_text(public["output"], encoding="utf-8")

    categories = {}
    total_weight = sum(c["weight"] for c in manifest["hidden"].values())
    score = 0.0
    for fname, meta in manifest["hidden"].items():
        timeout = 900 if meta.get("perf") else 300
        res = run_pytest(HIDDEN_DIR / fname, workdir, workdir / f"hidden_{fname}.xml", timeout=timeout)
        passed = min(res["passed"], meta["count"])
        frac = passed / meta["count"] if meta["count"] else 0.0
        score += meta["weight"] * frac
        categories[meta["category"]] = {
            "passed": passed, "total": meta["count"], "weight": meta["weight"],
            "points": round(meta["weight"] * frac, 2), "timed_out": res["timed_out"],
            "failed": res["failed"][:200],
        }
    return {
        "public_passed": min(public["passed"], public_total),
        "public_total": public_total,
        "public_output": public["output"],
        "hidden_score": round(100.0 * score / total_weight, 2),
        "categories": categories,
    }


# ---------------------------------------------------------------- one sample

def run_sample(cfg, idx: int, prompt: str, manifest: dict, out_dir: Path) -> dict:
    sdir = out_dir / f"sample_{idx:02d}"
    sdir.mkdir(parents=True, exist_ok=True)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]
    rounds = []
    final = None
    for rnd in range(cfg.repair_rounds + 1):
        rdir = sdir / f"round_{rnd}"
        rdir.mkdir(exist_ok=True)
        log(f"sample {idx} round {rnd}: requesting completion")
        seed = None if cfg.seed is None else cfg.seed + idx - 1
        res = chat(cfg, messages, seed=seed)
        (rdir / "response.md").write_text(res.content, encoding="utf-8")
        if res.reasoning:
            (rdir / "reasoning.md").write_text(res.reasoning, encoding="utf-8")
        entry = {"round": rnd, "llm": res.to_dict()}
        if res.error:
            log(f"sample {idx} round {rnd}: request failed: {res.error}")
            entry["error"] = res.error
            rounds.append(entry)
            break
        code, note = extract_code(res.content)
        entry["extraction"] = note
        if code is None:
            problem = ("I could not find a ```python code block containing `class Workbook` in your "
                       "reply.")
            entry["static"] = None
            entry["scores"] = None
            log(f"sample {idx} round {rnd}: no code extracted (finish_reason={res.finish_reason})")
        else:
            st = static_checks(code)
            entry["static"] = st
            scores = score_solution(code, rdir, manifest)
            entry["scores"] = {k: v for k, v in scores.items() if k != "public_output"}
            final = entry
            log(f"sample {idx} round {rnd}: hidden score {scores['hidden_score']:.1f}/100, "
                f"public {scores['public_passed']}/{scores['public_total']}, "
                f"{res.completion_tokens} tok, {_fmt(res.decode_tps)} tok/s decode")
            if not st["syntax_ok"]:
                problem = f"Your file does not compile: {st['syntax_error']}"
            elif scores["public_passed"] < scores["public_total"]:
                tail = scores["public_output"][-cfg.feedback_chars:]
                problem = f"pytest output (truncated):\n```\n{tail}\n```"
            else:
                problem = None
        rounds.append(entry)
        if problem is None or rnd == cfg.repair_rounds:
            break
        messages.append({"role": "assistant", "content": res.content})
        messages.append({"role": "user", "content": REPAIR_TEMPLATE.format(problem=problem)})

    summary = {
        "sample": idx,
        "final_hidden_score": final["scores"]["hidden_score"] if final else 0.0,
        "first_round_hidden_score": (rounds[0].get("scores") or {}).get("hidden_score", 0.0) if rounds else 0.0,
        "rounds_used": len(rounds),
        "rounds": rounds,
    }
    (sdir / "sample.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def _fmt(x):
    return "n/a" if x is None else f"{x:.1f}"


# ---------------------------------------------------------------- reporting

def aggregate(samples: list, manifest: dict) -> dict:
    finals = [s["final_hidden_score"] for s in samples]
    firsts = [s["first_round_hidden_score"] for s in samples]
    llm_rounds = [r["llm"] for s in samples for r in s["rounds"] if r.get("llm") and not r["llm"].get("error")]

    def mean(xs):
        xs = [x for x in xs if x is not None]
        return round(statistics.mean(xs), 2) if xs else None

    cats = {}
    for meta in manifest["hidden"].values():
        name = meta["category"]
        vals = []
        for s in samples:
            last = next((r for r in reversed(s["rounds"]) if r.get("scores")), None)
            if last:
                c = last["scores"]["categories"][name]
                vals.append(100.0 * c["passed"] / c["total"])
            else:
                vals.append(0.0)
        cats[name] = mean(vals)
    return {
        "samples": len(samples),
        "mean_final_score": mean(finals),
        "stdev_final_score": round(statistics.stdev(finals), 2) if len(finals) > 1 else 0.0,
        "best_final_score": max(finals) if finals else None,
        "worst_final_score": min(finals) if finals else None,
        "mean_first_round_score": mean(firsts),
        "category_pass_rate_pct": cats,
        "mean_completion_tokens": mean([r["completion_tokens"] for r in llm_rounds]),
        "mean_prompt_tokens": mean([r["prompt_tokens"] for r in llm_rounds]),
        "mean_ttft_s": mean([r["ttft_s"] for r in llm_rounds]),
        "mean_decode_tok_s": mean([r["decode_tok_s"] for r in llm_rounds]),
        "mean_request_s": mean([r["total_s"] for r in llm_rounds]),
        "truncated_responses": sum(1 for r in llm_rounds if r.get("finish_reason") == "length"),
        "tokens_estimated": any(r.get("tokens_estimated") for r in llm_rounds),
    }


def write_report(out_dir: Path, cfg_public: dict, agg: dict, samples: list) -> Path:
    lines = [f"# Ledgerline eval: {cfg_public.get('label') or cfg_public.get('model')}", ""]
    lines.append(f"- Model: `{cfg_public.get('model')}` at `{cfg_public.get('base_url')}`")
    lines.append(f"- Samples: {agg['samples']}, repair rounds allowed: {cfg_public.get('repair_rounds')}, "
                 f"temperature {cfg_public.get('temperature')}, top_p {cfg_public.get('top_p')}, "
                 f"max_tokens {cfg_public.get('max_tokens')}, thinking {cfg_public.get('thinking')}")
    lines.append(f"- Run at {cfg_public.get('started')}")
    lines.append("")
    lines.append("## Score (hidden tests, 0 to 100)")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    lines.append(f"| Mean final score | **{agg['mean_final_score']}** |")
    lines.append(f"| Std dev | {agg['stdev_final_score']} |")
    lines.append(f"| Best / worst | {agg['best_final_score']} / {agg['worst_final_score']} |")
    lines.append(f"| Mean first-attempt score | {agg['mean_first_round_score']} |")
    lines.append("")
    lines.append("## Pass rate by category (final round, mean across samples)")
    lines.append("")
    lines.append("| Category | Pass rate |")
    lines.append("|---|---|")
    for name, pct in agg["category_pass_rate_pct"].items():
        lines.append(f"| {name} | {pct}% |")
    lines.append("")
    est = " (estimated: server sent no usage)" if agg["tokens_estimated"] else ""
    lines.append("## Speed (per request)")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    lines.append(f"| Mean prompt tokens | {agg['mean_prompt_tokens']} |")
    lines.append(f"| Mean completion tokens{est} | {agg['mean_completion_tokens']} |")
    lines.append(f"| Mean time to first token (s) | {agg['mean_ttft_s']} |")
    lines.append(f"| Mean decode speed (tok/s) | {agg['mean_decode_tok_s']} |")
    lines.append(f"| Mean request time (s) | {agg['mean_request_s']} |")
    lines.append(f"| Responses cut off by max_tokens | {agg['truncated_responses']} |")
    lines.append("")
    lines.append("## Samples")
    lines.append("")
    lines.append("| # | First score | Final score | Rounds | Public (final) | Lines | Flags |")
    lines.append("|---|---|---|---|---|---|---|")
    for s in samples:
        last = next((r for r in reversed(s["rounds"]) if r.get("scores")), None)
        pub = f"{last['scores']['public_passed']}/{last['scores']['public_total']}" if last else "-"
        st = (last or {}).get("static") or {}
        flags = []
        if st.get("non_stdlib_imports"):
            flags.append("non-stdlib: " + ", ".join(st["non_stdlib_imports"]))
        if st.get("uses_eval_exec_compile"):
            flags.append("uses eval/exec/compile")
        if st and not st.get("syntax_ok", True):
            flags.append("syntax error")
        errs = [r.get("error") for r in s["rounds"] if r.get("error")]
        if errs:
            flags.append("request error")
        lines.append(f"| {s['sample']} | {s['first_round_hidden_score']} | {s['final_hidden_score']} | "
                     f"{s['rounds_used']} | {pub} | {st.get('lines', '-')} | {'; '.join(flags) or '-'} |")
    lines.append("")
    path = out_dir / "report.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ---------------------------------------------------------------- main

def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Ledgerline long coding eval for OpenAI-compatible endpoints")
    p.add_argument("--base-url", default=os.environ.get("SUSHI_BASE_URL", "http://localhost:8080/v1"),
                   help="OpenAI-compatible base URL ending in /v1 (env SUSHI_BASE_URL)")
    p.add_argument("--api-key", default=os.environ.get("SUSHI_API_KEY", ""),
                   help="API key, sent as a Bearer token (env SUSHI_API_KEY)")
    p.add_argument("--model", default=os.environ.get("SUSHI_MODEL", "qwen4-35b-a3b"))
    p.add_argument("--label", default="", help="name for this run, e.g. sushi-4bpw")
    p.add_argument("--samples", type=int, default=1, help="independent attempts")
    p.add_argument("--concurrency", type=int, default=1, help="parallel samples (Sushi allows up to 4)")
    p.add_argument("--repair-rounds", type=int, default=0,
                   help="follow-up turns that show public test failures (0 = single shot)")
    p.add_argument("--temperature", type=float, default=0.6)
    p.add_argument("--top-p", type=float, default=0.95)
    p.add_argument("--max-tokens", type=int, default=65536)
    p.add_argument("--seed", type=int, default=None,
                   help="base seed; sample N uses seed+N-1 (only if the server honours seeds)")
    p.add_argument("--thinking", choices=["default", "on", "off"], default="default",
                   help="send chat_template_kwargs.enable_thinking (ignored by servers that do not support it)")
    p.add_argument("--extra-body", default="{}", help="JSON merged into every request body")
    p.add_argument("--no-stream", action="store_true", help="disable streaming (no TTFT / decode split)")
    p.add_argument("--timeout", type=float, default=3600, help="seconds per request")
    p.add_argument("--retries", type=int, default=1, help="retries for failed requests")
    p.add_argument("--feedback-chars", type=int, default=6000, help="max chars of pytest output in repair turns")
    p.add_argument("--out", default="", help="output directory (default results/<label>_<time>)")
    p.add_argument("--solution", default="", help="score an existing ledgerline.py and exit")
    p.add_argument("--dump-prompt", default="", help="write the full prompt to this file and exit")
    args = p.parse_args(argv)
    args.stream = not args.no_stream
    try:
        args.extra_body = json.loads(args.extra_body)
        assert isinstance(args.extra_body, dict)
    except Exception:
        p.error("--extra-body must be a JSON object")
    if args.samples < 1 or args.concurrency < 1 or args.repair_rounds < 0:
        p.error("samples and concurrency must be >= 1, repair-rounds >= 0")
    return args


def check_pytest():
    try:
        subprocess.run([sys.executable, "-m", "pytest", "--version"], check=True, capture_output=True)
    except Exception:
        sys.exit("pytest is required to score solutions: python3 -m pip install pytest")


def main(argv=None):
    cfg = parse_args(argv)
    prompt = build_prompt()
    if cfg.dump_prompt:
        Path(cfg.dump_prompt).write_text(SYSTEM_PROMPT + "\n\n" + prompt, encoding="utf-8")
        print(f"Prompt written to {cfg.dump_prompt} ({len(prompt):,} chars)")
        return 0
    check_pytest()
    manifest = load_manifest()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    label = re.sub(r"[^A-Za-z0-9_.-]+", "-", cfg.label or ("solution" if cfg.solution else cfg.model))
    out_dir = Path(cfg.out) if cfg.out else ROOT / "results" / f"{label}_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)

    if cfg.solution:
        code = Path(cfg.solution).read_text(encoding="utf-8")
        st = static_checks(code)
        scores = score_solution(code, out_dir / "solution", manifest)
        result = {"static": st, **{k: v for k, v in scores.items() if k != "public_output"}}
        (out_dir / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"\nHidden score: {scores['hidden_score']:.1f}/100   "
              f"public tests: {scores['public_passed']}/{scores['public_total']}")
        for name, c in scores["categories"].items():
            print(f"  {name:<34} {c['passed']:>3}/{c['total']:<3}  {c['points']:>5.1f}/{c['weight']} pts")
        flags = []
        if st["non_stdlib_imports"]:
            flags.append("non-stdlib imports: " + ", ".join(st["non_stdlib_imports"]))
        if st["uses_eval_exec_compile"]:
            flags.append("uses eval/exec/compile")
        if flags:
            print("Flags: " + "; ".join(flags))
        print(f"Details: {out_dir}")
        return 0

    started = datetime.now().isoformat(timespec="seconds")
    cfg_public = {k: v for k, v in vars(cfg).items() if k != "api_key"}
    cfg_public["started"] = started
    cfg_public["api_key_set"] = bool(cfg.api_key)
    (out_dir / "config.json").write_text(json.dumps(cfg_public, indent=2), encoding="utf-8")
    (out_dir / "prompt.md").write_text(SYSTEM_PROMPT + "\n\n" + prompt, encoding="utf-8")
    log(f"Ledgerline eval: {cfg.samples} sample(s) of {cfg.model} at {cfg.base_url}, "
        f"repair rounds {cfg.repair_rounds}, output {out_dir}")

    samples = []
    with cf.ThreadPoolExecutor(max_workers=cfg.concurrency) as pool:
        futs = [pool.submit(run_sample, cfg, i + 1, prompt, manifest, out_dir) for i in range(cfg.samples)]
        for f in cf.as_completed(futs):
            samples.append(f.result())
    samples.sort(key=lambda s: s["sample"])
    agg = aggregate(samples, manifest)
    (out_dir / "summary.json").write_text(json.dumps({"config": cfg_public, "aggregate": agg,
                                                       "samples": samples}, indent=2), encoding="utf-8")
    report = write_report(out_dir, cfg_public, agg, samples)
    print()
    print(report.read_text(encoding="utf-8"))
    print(f"Full results: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
