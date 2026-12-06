"""Build scenarios/llamacpp-year.yaml: a year of llama.cpp development, as an agent following it would remember it.

    uv run --project backend python scripts/build_llamacpp_demo.py [--repo ~/Projects/llama.cpp]

Real, read from the repository's git history (the twelve months up to tag b12655, 24 November 2025 to 23 November
2026), never from its working tree:
  - every backend and server feature, model architecture, multimodal and conversion addition named in a merged
    commit subject (date, subject, pull request number); about twenty features per backend, spread over the year;
  - the reverts, which withdraw what they revert;
  - the release tags (the latest build, week by week);
  - the build times of binaries in the local build directory.

Simulated, seeded and marked as such in each evidence text, so the memory has to sort signal from noise:
  - a draft pull request announcing about half of the features before they merged (plans, with the real number);
  - chat rumours before a merge, a few about backends that never got the feature;
  - stale documentation pages contradicting what merged;
  - issue reports of regressions the commits and release notes outrank; equal-weight reports that disagree;
  - benchmark claims, some without the backend or the model they were measured on;
  - release notes corrected by the next edition; "what if" remarks.

No person is named. The output is an ordinary scenario file (the same format as fleet-week.yaml).
"""

from __future__ import annotations

import argparse
import random
import re
import subprocess
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
SINCE, UNTIL = "2025-11-24", "2026-11-23"  # the twelve months up to the newest release tag in the clone
TIP = "b12655"  # history is read from the newest release tag; the checked-out branch is older
R = random.Random(20260830)
H, DAY = timedelta(hours=1), timedelta(days=1)
START = datetime.fromisoformat(SINCE).replace(tzinfo=UTC)
SPAN = (datetime.fromisoformat(UNTIL) - datetime.fromisoformat(SINCE)).days  # days in the window

AREAS = {  # commit prefix -> area id
    "vulkan": "vulkan", "cuda": "cuda", "ggml-cuda": "cuda", "metal": "metal", "ggml-metal": "metal", "sycl": "sycl",
    "ggml-sycl": "sycl", "opencl": "opencl", "ggml-opencl": "opencl", "hip": "hip", "cann": "cann", "ggml-cann": "cann",
    "hexagon": "hexagon", "ggml-hexagon": "hexagon", "webgpu": "webgpu", "ggml-webgpu": "webgpu", "ggml webgpu": "webgpu",
    "rpc": "rpc", "ggml-rpc": "rpc", "ggml-cpu": "cpu", "cpu": "cpu", "server": "server",
}
AREA_NAMES = {"vulkan": "Vulkan", "cuda": "CUDA", "metal": "Metal", "sycl": "SYCL", "opencl": "OpenCL", "hip": "HIP",
              "cann": "CANN", "hexagon": "Hexagon", "webgpu": "WebGPU", "rpc": "RPC", "cpu": "CPU", "server": "Server"}
PER_AREA = {"server": 28, "rpc": 6, "hip": 9, "cann": 12, "cpu": 14}  # features kept per area; others keep 20
VERB = r"(?:add|adds|added|support|supports|implement|implemented|enable|enabled|introduce|introduced)"
SOURCES = {
    "git": ("git_history", "Git history"), "prs": ("pull_requests", "GitHub pull requests"),
    "releases": ("release_notes", "Release notes"), "issues": ("issue_tracker", "Issue tracker"),
    "discord": ("chat", "Discord"), "reddit": ("chat", "r/LocalLLaMA"), "docs": ("docs", "Docs site"),
    "bench": ("benchmark", "llama-bench runs"), "local": ("local_build", "Local build"),
}
ENTITIES: dict[str, dict[str, Any]] = {}
EVENTS: list[dict[str, Any]] = []


def entity(eid: str, kind: str, name: str) -> str:
    ENTITIES.setdefault(eid, {"type": kind, "name": name})
    return eid


def claim(e: str, attribute: str, value: Any, scope: dict | None = None, *, kind: str = "observed", since: datetime | None = None,
          exact: bool | None = None, present: bool | None = None, quote: str | None = None) -> dict:
    c: dict[str, Any] = {"entity": e, "attribute": attribute, "value": value, "modality": kind}
    if scope:
        c["scope"] = scope
    if since is not None:
        c["valid_from"] = since
    if exact is not None:
        c["start_exact"] = exact
    if present is not None:
        c["present"] = present
    if quote:
        c["evidence"] = quote
    return c


def event(at: datetime, source: str, text: str, claims: list[dict], *, eid: str | None = None, **links: str) -> str:
    eid = eid or f"L{len(EVENTS) + 1:05d}"
    EVENTS.append({"id": eid, "at": at, "source": source, "text": text, "claims": claims, **{k: v for k, v in links.items() if v}})
    return eid


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


NOT_A_FEATURE = re.compile(
    r"\b(?:tests?|testing|newline|clang-format|format|fix|fixes|fixed|missing|check|checks|checking|warning|warnings|debug|"
    r"reset|restore|reserve|typo|comments?|docs|readme|logs?|logging|cmake|ci|job|workflow|refactor|cleanup|clean|remove|"
    r"revert|again|reintroduce|change|update|bump|rename|naming|todo|accessibility|parameters|stricter|env|deprecat\w*|"
    r"pragma|header|headers|include|cmake\w*|use)\b", re.IGNORECASE)
GENERIC = {"ops", "op", "kernels", "kernel", "support", "operators"}


def clean_feature(phrase: str) -> str:
    p = re.sub(r"\s*\(#\d+\)", "", phrase).replace("`", "").strip()
    p = re.sub(r"^(?:(?:add|adds|added|support|supports|implement|enable)\s+)+", "", p, flags=re.IGNORECASE)
    p = re.sub(r"^(?:basic |initial |the |a |an |new )?(?:support for |support of )?(?:for\s+)?", "", p, flags=re.IGNORECASE)
    p = re.split(r",| - | when | if | to allow | because ", p)[0]
    p = re.sub(r"\s+(?:support|op|ops|operation|operator|kernels?|implementation|impl)$", "", p, flags=re.IGNORECASE)
    if p.count("(") > p.count(")"):
        p = p[:p.rindex("(")]
    p = p.strip(" .:-")
    if NOT_A_FEATURE.search(p) or len(p) < 3 or p.lower() in GENERIC:
        return ""
    if len(p) > 40:
        p = p[:40].rsplit(" ", 1)[0] + "…"
    return p[:1].upper() + p[1:]


FAMILIES = {  # lower-case leading word of a model name -> family
    "qwen": "Qwen", "glm": "GLM", "lfm": "LFM", "minimax": "MiniMax", "nemotron": "Nemotron", "deepseek": "DeepSeek",
    "deepseekv": "DeepSeek", "deepseekocr": "DeepSeek", "gemma": "Gemma", "granite": "Granite", "kimi": "Kimi",
    "exaone": "EXAONE", "llama": "Llama", "mistral": "Mistral", "ministral": "Mistral", "devstral": "Mistral",
    "magistral": "Mistral", "pixtral": "Mistral", "voxtral": "Mistral", "phi": "Phi", "hunyuan": "Hunyuan",
    "hunyuanocr": "Hunyuan", "hy": "Hunyuan", "ernie": "ERNIE", "seed": "Seed", "nanbeige": "Nanbeige", "apertus": "Apertus",
    "olmo": "OLMo", "smol": "SmolLM", "smollm": "SmolLM", "jina": "Jina", "bailingmoe": "Ling", "ling": "Ling",
    "dots": "dots", "gpt": "GPT-OSS", "falcon": "Falcon", "internvl": "InternVL", "minicpm": "MiniCPM", "minicpmv": "MiniCPM",
    "mimo": "MiMo", "step": "Step", "solar": "Solar", "kormo": "KORMo", "youtu": "Youtu", "jais": "Jais",
    "paddleocr": "PaddleOCR", "kanana": "Kanana", "sarvam": "Sarvam", "sarashina": "Sarashina", "reka": "Reka",
    "talkie": "Talkie", "mellum": "Mellum", "laguna": "Laguna", "pocket": "Pocket", "rnj": "RNJ", "tiny": "Aya", "aya": "Aya",
    "joyai": "JoyAI", "meralion": "MERaLiON", "rugpt": "ruGPT", "bert": "BERT", "jinabertmodel": "Jina", "modernbert": "BERT",
    "llamabidirectionalmodel": "Llama", "dspark": "DSpark", "lightonocr": "LightOnOCR", "afmoe": "AFMoE", "cogvlm": "CogVLM",
    "gpt-oss": "GPT-OSS", "openai": "GPT-OSS", "arcee": "Arcee", "trillion": "Trillion", "plamo": "PLaMo", "kimi-k": "Kimi",
    "rwkv": "RWKV", "mamba": "Mamba", "jamba": "Jamba", "bitnet": "BitNet", "hunyuanvl": "Hunyuan", "eurobert": "BERT",
    "glm4v": "GLM", "glm4moelite": "GLM", "qwen3": "Qwen", "lfm2": "LFM", "gemma3n": "Gemma", "gemma4": "Gemma",
    "embeddinggemma": "Gemma", "cohere": "Cohere", "command": "Cohere", "zaya": "Zaya", "voxcpm": "VoxCPM", "yue": "YuE",
    "zonos": "Zonos", "higgs": "Higgs", "fish": "Fish Audio", "metis": "Metis", "kolibri": "Kolibri", "sensenova": "SenseNova",
    "domyn": "Domyn", "d": "LFM", "minimaxtext": "MiniMax", "nemotronh": "Nemotron",
}
ORGS = {"liquidai": "LFM", "nvidia": "Nemotron", "google": "Gemma", "ibm": "Granite", "mistralai": "Mistral", "qwen": "Qwen",
        "openai": "GPT-OSS", "deepseek-ai": "DeepSeek", "moonshotai": "Kimi", "zai-org": "GLM", "thudm": "GLM"}
FAMILY = re.compile(r"^([A-Za-z]+)")
NOT_A_MODEL = re.compile(
    r"\b(?:option|method|error|message|check|checks|test|tests|callback|api|argument|tensors?|metadata|function|binary|"
    r"validations?|fallback|debug|config|hyperparameter|preprocess|resize|tag|statement|return|example|missing|chunks?|"
    r"frame|video|batching|image|device|pos|more|latest|common|contiguous|lora|mixed|dynamic|clip|filter|split|post|load|"
    r"n[_-]embd|endianness|multi-row|sanity|precision|scale|compressed|mmproj|bitmap|tiling|tokens|downsample|graph|"
    r"decode|progress|where|warmup|context|params|conversion|indexer|encoder|series|ocr2?|rollback|recurrent|decision|mode|"
    r"tokenizer|pos_0|fp8|vllm|voca|xing\w*)\b", re.IGNORECASE)


def model_family(name: str) -> str | None:
    m = FAMILY.match(name.replace("_", "-"))
    return FAMILIES.get((m.group(1) if m else "").lower())


def strip_org(name: str) -> tuple[str, str | None]:
    """'LiquidAI/LFM3-1.7B' -> ('LFM3-1.7B', 'LFM'); 'NVIDIA Nemotron-3' -> ('Nemotron-3', 'Nemotron')."""
    for sep in ("/", " "):
        head, _, rest = name.partition(sep)
        if rest and head.lower() in ORGS:
            return rest.strip(), ORGS[head.lower()]
    if "/" in name:
        return name.split("/", 1)[0], None
    return name, None


def clean_model(phrase: str) -> str:
    p = re.sub(r"\s*\(#\d+\)", "", phrase).replace("`", "").strip()
    p = re.sub(r"\(.*?\)", "", p).strip()
    p = re.sub(r"^(?:initial |basic |new )?(?:support for |support |for |the )", "", p, flags=re.IGNORECASE)
    p = re.split(r"\s(?:support|model|models|architecture|arch|with|and|via|using|for|in|to|text|implementations?|"
                 r"llm_type|\+)\b|,", p, maxsplit=1, flags=re.IGNORECASE)[0]
    p = re.sub(r"(?:ForCausalLM\w*|ForConditionalGeneration|Model)$", "", p.strip(" .:-"))
    p = re.sub(r"[\s-]+(?:vision|audio|input|multimodal|exp)(?:[\s+-]+(?:vision|audio|input|multimodal|exp))*$", "", p, flags=re.IGNORECASE)
    return p.strip(" .:-")[:32]


def build(repo: Path, out: Path) -> None:
    log = git(repo, "log", TIP, "--no-merges", f"--since={SINCE}", f"--until={UNTIL} 23:59", "--format=%h%x1f%cI%x1f%s")
    commits = []
    for line in log.splitlines():
        sha, when, subject = line.split("\x1f")
        commits.append((datetime.fromisoformat(when).astimezone(UTC), sha, subject))
    commits.sort()
    def pr(subject: str) -> str | None:
        m = re.search(r"\(#(\d+)\)\s*$", subject)
        return m.group(1) if m else None

    # ---------------------------------------------------------------- features of backends and the server (real)
    entity("llama.cpp", "project", "llama.cpp")
    for area, name in AREA_NAMES.items():
        entity(area, "area", name)
    by_area: dict[str, list[tuple[datetime, str, str, str]]] = defaultdict(list)
    for when, sha, subject in commits:
        m = re.match(r"^([A-Za-z0-9 _.-]{2,20}?) ?: ?" + VERB + r"\b\s*(.+)$", subject, re.IGNORECASE)
        if m and (area := AREAS.get(m.group(1).strip().lower())):
            feature = clean_feature(m.group(2))
            if feature and len(feature) > 2:
                by_area[area].append((when, sha, subject, feature))
    kept: list[tuple[datetime, str, str, str, str]] = []  # (when, sha, subject, area, feature)
    for area, items in by_area.items():
        seen: set[str] = set()
        unique = [i for i in items if not (i[3].lower() in seen or seen.add(i[3].lower()))]
        n = PER_AREA.get(area, 20)
        stride = max(1, len(unique) / n)
        picks = [unique[int(k * stride)] for k in range(min(n, len(unique)))]
        kept += [(w, s, subj, area, f) for w, s, subj, f in picks]

    # ---------------------------------------------------------------- models (real)
    models: dict[str, dict[str, Any]] = {}
    for when, sha, subject in commits:
        for prefix, attribute in (("models?", "model.support"), ("mtmd", "model.multimodal"), ("convert", "model.convert")):
            m = re.match(rf"^{prefix} ?: ?(?:add|adds|added|support|supports|implement)\b\s*(.+)$", subject, re.IGNORECASE)
            if not m:
                continue
            phrase = m.group(1)
            target = re.split(r"\s+(?:for|in|to)\s+", phrase)[-1] if re.search(r"\s(?:for|in)\s", phrase) and attribute == "model.support" else phrase
            name, org_family = strip_org(clean_model(target))
            name = clean_model(name)
            if not name or len(name) < 3 or NOT_A_MODEL.search(name) or len(name.split()) > 3:
                continue
            if not (model_family(name) or org_family) and not re.search(r"\d", name):
                continue
            key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            info = models.setdefault(key, {"name": name, "facts": [], "family": model_family(name) or org_family})
            if attribute not in [f[0] for f in info["facts"]]:
                info["facts"].append((attribute, when, sha, subject))
    model_items = sorted(models.items(), key=lambda kv: min(f[1] for f in kv[1]["facts"]))
    # about 125 facts, spread evenly over the year
    total = sum(len(info["facts"]) for _, info in model_items)
    n = min(len(model_items), round(125 / (total / max(1, len(model_items)))))
    stride = len(model_items) / max(1, n)
    chosen = [model_items[int(k * stride)] for k in range(n)]
    families: dict[str, int] = defaultdict(int)
    for key, info in chosen:
        families[info["family"] or "Other models"] += 1

    def model_id(key: str, info: dict[str, Any]) -> str:
        fam = info["family"] or "Other models"
        if families[fam] < 3 or fam == "Other models":  # a family of one or two goes with others of its kind
            n = info["name"].lower()
            fam = ("Speech and audio models" if re.search(r"tts|stt|speech|audio|voice|voxcpm|zonos|yue|fish|talkie|meralion", n)
                   else "Vision and OCR models" if re.search(r"vl\b|vision|ocr|-v\b", n) else "Other models")
        return entity(f"{fam}/{key}", "model", info["name"])

    # ---------------------------------------------------------------- reverts (real)
    reverts = []
    for when, sha, subject in commits:
        m = re.match(r'^Revert "(.+)"', subject)
        if m:
            original = next(((w, s, subj) for w, s, subj in commits if subj == m.group(1) and w < when), None)
            if original:
                reverts.append((when, sha, subject, original))

    # ---------------------------------------------------------------- emit: git history and release notes
    feature_events: dict[str, str] = {}
    saved_features: list[tuple[datetime, str, str, str, str, str]] = []
    for when, sha, subject, area, feature in sorted(kept):
        eid = event(when, "git", f"{sha} {subject}", [claim(area, "area.supports", feature, since=when, exact=True, quote=subject)])
        feature_events[subject] = eid
        saved_features.append((when, sha, subject, area, feature, eid))
    model_facts: list[tuple[datetime, str, str, str, str]] = []  # (when, entity, attribute, subject, sha)
    for key, info in chosen:
        mid = model_id(key, info)
        for attribute, when, sha, subject in info["facts"]:
            event(when, "git", f"{sha} {subject}", [claim(mid, attribute, "supported", since=when, exact=True, quote=subject)])
            model_facts.append((when, mid, attribute, subject, sha))
    for when, sha, subject, original in reverts:
        o_when, o_sha, o_subject = original
        eid = feature_events.get(o_subject)
        if eid is None:
            # the reverted change is not among the kept features: remember it, then withdraw it
            m = re.match(r"^([A-Za-z0-9 _.-]{2,20}?) ?: ?(.+)$", o_subject)
            area = AREAS.get(m.group(1).strip().lower()) if m else None
            area = area or "server"
            what = m.group(2) if m else o_subject
            name = clean_feature(what) or re.sub(r"\s*\(#\d+\)", "", what).replace("`", "").strip(" .")
            if len(name) > 40:
                name = name[:40].rsplit(" ", 1)[0] + "…"
            eid = event(o_when, "git", f"{o_sha} {o_subject}",
                        [claim(area, "area.supports", name[:1].upper() + name[1:], since=o_when, exact=True, quote=o_subject)])
        event(when, "git", f"{sha} {subject}", [], retracts=eid)

    # release tags: the latest build, week by week (real tags)
    tags = []
    for line in git(repo, "for-each-ref", "--sort=creatordate", "--format=%(creatordate:iso-strict)%09%(refname:short)", "refs/tags").splitlines():
        when, tag = line.split("\t")
        t = datetime.fromisoformat(when).astimezone(UTC)
        if SINCE <= t.strftime("%Y-%m-%d") <= UNTIL and re.fullmatch(r"b\d+", tag):
            tags.append((t, tag))
    weekly: dict[str, tuple[datetime, str]] = {}
    for t, tag in tags:
        weekly[t.strftime("%G-%V")] = (t, tag)
    release_events: list[tuple[datetime, str, str]] = []
    for t, tag in sorted(weekly.values()):
        eid = event(t + 10 * 60 * timedelta(seconds=1), "releases", f"Release {tag}.",
                    [claim("llama.cpp", "project.latest_release", tag, since=t, exact=True)])
        release_events.append((t, tag, eid))

    # the local build (real file times; the checkout's HEAD commit)
    local = entity("local-build", "local", "Local build")
    head = git(repo, "log", "-1", "--format=%h%x1f%cI%x1f%s").strip().split("\x1f")
    head_when = datetime.fromisoformat(head[1]).astimezone(UTC)
    event(head_when + 2 * H, "local", f"Local checkout at {head[0]} ({head_when:%d %b %Y}): {head[2]}",
          [claim(local, "local.commit", head[0], since=head_when + 2 * H)])
    for binary in ("llama-server", "llama-cli", "llama-quantize"):
        path = repo / "build" / "bin" / binary
        if path.exists():
            built = datetime.fromtimestamp(path.stat().st_mtime, UTC).replace(microsecond=0)
            at = max(built, head_when + 2 * H)
            event(at + 5 * 60 * timedelta(seconds=1), "local", f"build/bin/{binary} last compiled {built:%Y-%m-%d %H:%M} UTC.",
                  [claim(local, "local.binary", built.strftime("%Y-%m-%d"), {"binary": binary}, since=built)])

    # the server's default port, and the announced change (real commits)
    port_notice = next(((w, s, subj) for w, s, subj in commits if "default port change" in subj), None)
    port_change = next(((w, s, subj) for w, s, subj in commits if re.search(r"server: use port \d+ by default", subj)), None)
    docker_8080 = next(((w, s, subj) for w, s, subj in commits if "use port 8080" in subj), None)
    event(START + 9 * H, "docs", "Docs: llama-server listens on port 8080 unless --port is given.",
          [claim("server", "server.default_port", "8080")])
    event(START + DAY + 9 * H, "releases", "Release notes: llama-server defaults to port 8080.",
          [claim("server", "server.default_port", "8080", since=START + DAY + 9 * H, exact=False)])
    if docker_8080:
        w, s, subj = docker_8080
        event(w, "git", f"{s} {subj}", [claim("server", "server.default_port", "8080", since=w, exact=False, quote=subj)])
    if port_notice:
        w, s, subj = port_notice
        event(w, "git", f"{s} {subj}", [claim("server", "server.default_port", "9931", kind="planned", since=w + 60 * DAY,
                                              quote=subj)])
    if port_change:
        w, s, subj = port_change
        new_port = re.search(r"port (\d+)", subj).group(1)
        event(w, "git", f"{s} {subj}", [claim("server", "server.default_port", new_port, since=w, exact=True, quote=subj)])
        if (w + 11 * DAY).strftime("%Y-%m-%d") <= UNTIL:
            event(w + 11 * DAY, "docs", "[simulated] Docs: the Docker page still maps -p 8080:8080.",
                  [claim("server", "server.default_port", "8080", since=w + 11 * DAY)])
            event(w + 4 * DAY, "reddit", "[simulated] Did the server port change? Mine is still on 8080.",
                  [claim("server", "server.default_port", "8080", kind="reported", since=w + 4 * DAY)])

    # ---------------------------------------------------------------- simulated: what people and pages say
    def sim(text: str) -> str:
        return f"[simulated] {text}"

    others_pool = list(AREA_NAMES)
    for when, sha, subject, area, feature, eid in saved_features:
        number = pr(subject)
        roll = R.random()
        if number and roll < 0.6:  # a draft PR announced it before it merged: a plan
            opened = when - (2 + R.randint(0, 18)) * DAY
            event(opened, "prs", sim(f"Draft PR #{number} opened: {subject.split(' (#')[0]}."),
                  [claim(area, "area.supports", feature, kind="planned", since=when)])
        if R.random() < 0.42:  # a rumour before the merge: weak, never enough to establish it
            heard = when - (1 + R.randint(0, 25)) * DAY
            src = R.choice(["discord", "reddit"])
            event(heard, src, sim(f"Heard {AREA_NAMES[area]} is getting {feature.lower()} soon."),
                  [claim(area, "area.supports", feature, kind="reported", since=heard)])
        if R.random() < 0.3:  # a docs page that has not caught up
            later = when + (3 + R.randint(0, 40)) * DAY
            if later.strftime("%Y-%m-%d") <= UNTIL:
                event(later, "docs", sim(f"Docs: {AREA_NAMES[area]} backend page lists {feature} as not supported."),
                      [claim(area, "area.supports", feature, present=False, since=later)])
        if area != "server" and R.random() < 0.25:  # a regression report the commits outrank
            later = when + (1 + R.randint(0, 20)) * DAY
            if later.strftime("%Y-%m-%d") <= UNTIL:
                event(later, "issues", sim(f"Issue: {feature} broken on {AREA_NAMES[area]} after the last update?"),
                      [claim(area, "area.supports", feature, present=False, since=later)])
    for when, mid, attribute, subject, sha in model_facts:
        number = pr(subject)
        if number and R.random() < 0.6:
            opened = when - (3 + R.randint(0, 20)) * DAY
            event(opened, "prs", sim(f"Draft PR #{number} opened: {subject.split(' (#')[0]}."),
                  [claim(mid, attribute, "supported", kind="planned", since=when)])
        if R.random() < 0.45:
            heard = when - (1 + R.randint(0, 20)) * DAY
            event(heard, R.choice(["discord", "reddit"]), sim(f"{ENTITIES[mid]['name']} runs in llama.cpp already, someone said."),
                  [claim(mid, attribute, "supported", kind="reported", since=heard)])
        if R.random() < 0.3:
            later = when + (5 + R.randint(0, 50)) * DAY
            if later.strftime("%Y-%m-%d") <= UNTIL:
                event(later, "docs", sim(f"Docs: supported models list does not include {ENTITIES[mid]['name']}."),
                      [claim(mid, attribute, "not supported", since=later)])
    # rumours about features some backends never got
    real = {(a, f.lower()) for *_, a, f, _e in saved_features}
    features = sorted({f for *_, f, _e in saved_features})
    for k in range(55):
        area = others_pool[k % len(others_pool)]
        feature = features[(k * 7) % len(features)]
        if (area, feature.lower()) in real:
            continue
        at = START + timedelta(days=R.randint(21, SPAN - 5), hours=R.randint(8, 22))
        event(at, R.choice(["discord", "reddit"]), sim(f"Pretty sure {AREA_NAMES[area]} supports {feature.lower()} now."),
              [claim(area, "area.supports", feature, kind="reported", since=at)])
    # equal-weight issues that disagree about features no commit has settled
    experimental = ["webgpu", "hexagon", "opencl", "cann", "rpc"]
    for k in range(32):
        area = experimental[k % len(experimental)]
        feature = ["Flash attention on Adreno", "Q4_K MoE", "Speculative decoding", "MUL_MAT_ID", "Async copies", "BF16 matmul",
                   "Graph reuse", "Tensor split", "IQ2_XXS", "FP8 KV cache", "Q8_0 KV cache", "Vision encoder"][k % 12]
        if (area, feature.lower()) in real:
            continue
        at = START + timedelta(days=R.randint(7, SPAN - 20), hours=R.randint(8, 20))
        event(at, "issues", sim(f"Issue: {feature} works fine on {AREA_NAMES[area]} for me."),
              [claim(area, "area.supports", f"{feature} ({AREA_NAMES[area]})", since=at, exact=False)])
        event(at + 20 * 60 * timedelta(seconds=1), "issues", sim(f"Issue: {feature} fails on {AREA_NAMES[area]} here."),
              [claim(area, "area.supports", f"{feature} ({AREA_NAMES[area]})", present=False, since=at, exact=False)])
    # benchmarks: most with their context, some without it (a question), a few pairs that disagree (a dispute)
    bench_last: dict[tuple[str, str], list[float]] = {}  # (model, backend) -> the values standing after the last run
    bench_models = ["Llama-3.1-8B Q4_K_M", "Qwen3-14B Q4_K_M", "Gemma-3-12B Q4_0", "GPT-OSS-20B MXFP4", "Qwen3-30B-A3B Q8_0"]
    bench_backends = ["cuda", "vulkan", "metal", "cpu", "sycl", "hip"]
    for k in range(70):
        at = START + timedelta(days=20 + int(k * 4.9), hours=R.randint(8, 20))
        model, backend = bench_models[k % 5], bench_backends[(k // 5) % 6]
        speed = round({"cuda": 140, "vulkan": 110, "metal": 95, "hip": 105, "sycl": 70, "cpu": 22}[backend]
                      * {0: 1.0, 1: 0.55, 2: 0.65, 3: 0.8, 4: 0.9}[k % 5] * (1 + R.uniform(-0.08, 0.15)), 1)
        if k % 4 == 3:  # no backend named: which one?
            event(at, R.choice(["discord", "reddit"]), sim(f"{model}: {speed} tok/s on my machine."),
                  [claim("llama.cpp", "bench.tokens_per_s", speed, {"model": model}, kind="reported")])
        elif k % 9 == 4:  # two runs disagree at equal weight
            event(at, "bench", sim(f"llama-bench {model} on {AREA_NAMES[backend]}: {speed} tok/s."),
                  [claim("llama.cpp", "bench.tokens_per_s", speed, {"backend": backend, "model": model}, since=at, exact=False)])
            other = round(speed * (0.78 if R.random() < 0.5 else 1.24), 1)
            event(at + 30 * 60 * timedelta(seconds=1), "bench", sim(f"llama-bench {model} on {AREA_NAMES[backend]}, second machine: {other} tok/s."),
                  [claim("llama.cpp", "bench.tokens_per_s", other, {"backend": backend, "model": model}, since=at + 25 * 60 * timedelta(seconds=1), exact=False)])
            bench_last[(model, backend)] = [speed, other]
        else:
            event(at, "bench", sim(f"llama-bench {model} on {AREA_NAMES[backend]}: {speed} tok/s."),
                  [claim("llama.cpp", "bench.tokens_per_s", speed, {"backend": backend, "model": model}, since=at, exact=False)])
            bench_last[(model, backend)] = [speed]
    # release notes that name the wrong feature, corrected by the next edition (same source: an amendment)
    for k, (when, sha, subject, area, feature, eid) in enumerate(saved_features):
        if k % 9 != 0:
            continue
        wrong = others_pool[(others_pool.index(area) + 3) % len(others_pool)]
        notes = event(when + 6 * H, "releases", sim(f"Release notes: {AREA_NAMES[wrong]} gains {feature.lower()}."),
                      [claim(wrong, "area.supports", feature, since=when, exact=False)])
        event(when + 30 * H, "releases", sim(f"Release notes, corrected: it was {AREA_NAMES[area]}, not {AREA_NAMES[wrong]}, that gained {feature.lower()}."),
              [claim(area, "area.supports", feature, since=when, exact=False)], amends=notes)
    # "what if" remarks
    for k in range(22):
        when, sha, subject, area, feature, eid = saved_features[(k * 13) % len(saved_features)]
        other = others_pool[(k * 5 + 2) % len(others_pool)]
        at = when + (1 + k % 9) * DAY
        if at.strftime("%Y-%m-%d") > UNTIL:
            continue
        event(at, R.choice(["discord", "reddit"]), sim(f"If {AREA_NAMES[other]} got {feature.lower()} too, it would close most of the gap."),
              [claim(other, "area.supports", feature, kind="hypothetical")])

    EVENTS.sort(key=lambda e: (e["at"], e["id"]))
    claims = sum(len(e["claims"]) for e in EVENTS)
    scenario = {
        "scenario": "llamacpp-year",
        "title": "A year of llama.cpp development, as an agent following it remembers it",
        "description": (f"Real git history of ggml-org/llama.cpp from {SINCE} to {UNTIL} (features, models, reverts, release tags, "
                        f"the local build), with simulated chatter, stale docs, issue reports, benchmarks and draft PRs marked [simulated]. "
                        f"Built by scripts/build_llamacpp_demo.py."),
        "pack": "oss",
        "sources": {sid: {"kind": kind, "name": name} for sid, (kind, name) in SOURCES.items()},
        "entities": ENTITIES,
        "events": EVENTS,
        "queries": queries(saved_features, release_events, port_change, bench_last) + model_query(model_facts, release_events),
    }
    out.write_text(yaml.safe_dump(scenario, sort_keys=False, allow_unicode=True, width=200))
    kinds: dict[str, int] = defaultdict(int)
    for e in ENTITIES.values():
        kinds[e["type"]] += 1
    print(f"wrote {out}: {len(EVENTS)} events, {claims} claims, {len(ENTITIES)} subjects {dict(kinds)}; "
          f"{len(saved_features)} features, {len(model_facts)} model facts, {len(reverts)} reverts, {len(release_events)} weekly releases")


def queries(saved_features, release_events, port_change, bench_last) -> list[dict[str, Any]]:
    end = release_events[-1][0] + timedelta(hours=1)
    last_tag = release_events[-1][1]
    *_, area, feature, _eid = saved_features[-1]
    q = [
        {"id": "Q1", "question": "What is the latest release?", "entity": "llama.cpp", "attribute": "project.latest_release",
         "valid_at": end, "expect": {"status": "accepted", "value": last_tag}},
        {"id": "Q2", "question": f"Does {AREA_NAMES[area]} support {feature}?", "entity": area, "attribute": "area.supports",
         "member": feature, "valid_at": end, "expect": {"status": "accepted", "value": True}},
    ]
    if port_change:  # the port as it was before the change, and as it is now
        changed = port_change[0]
        new_port = re.search(r"port (\d+)", port_change[2]).group(1)
        q += [
            {"id": "Q3", "question": "What port does llama-server use by default?", "entity": "server",
             "attribute": "server.default_port", "valid_at": end, "expect": {"status": "accepted", "value": new_port}},
            {"id": "Q4", "question": "What port did llama-server use a month before the change?", "entity": "server",
             "attribute": "server.default_port", "valid_at": changed - 30 * DAY, "expect": {"status": "accepted", "value": "8080"}},
        ]
    disputed = [(pair, values) for pair, values in bench_last.items() if len(values) == 2]
    if disputed:
        (model, backend), values = disputed[-1]
        q.append({"id": "Q5", "question": f"How fast is {model} on {AREA_NAMES[backend]}?", "entity": "llama.cpp",
                  "attribute": "bench.tokens_per_s", "scope": {"backend": backend, "model": model}, "valid_at": end,
                  "expect": {"status": "disputed", "values": sorted(values)}})
    return q


def model_query(model_facts, release_events) -> list[dict[str, Any]]:
    _when, mid, attribute, *_ = model_facts[len(model_facts) // 2]
    end = release_events[-1][0] + timedelta(hours=1)
    return [{"id": "Q6", "question": f"{attr_question(attribute)} {ENTITIES[mid]['name']}?", "entity": mid, "attribute": attribute,
             "valid_at": end, "expect": {"status": "accepted", "value": "supported"}}]


def attr_question(attribute: str) -> str:
    return {"model.support": "Does llama.cpp run", "model.multimodal": "Does libmtmd take image or audio input for",
            "model.convert": "Does convert_hf_to_gguf.py convert"}[attribute]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", type=Path, default=Path.home() / "Projects" / "llama.cpp")
    parser.add_argument("--out", type=Path, default=ROOT / "scenarios" / "llamacpp-year.yaml")
    args = parser.parse_args()
    build(args.repo, args.out)
