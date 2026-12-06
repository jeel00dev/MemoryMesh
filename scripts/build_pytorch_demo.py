"""Build scenarios/pytorch-bughunt.yaml from a real bug hunt in the PyTorch repository.

    uv run --project backend python scripts/build_pytorch_demo.py [--agent-space ~/Projects/pytorch/agent_space]

The source is the agent workspace of an eight-day bug hunt and contribution effort on PyTorch (11 to 19 November
2026): fuzzing logs with one line per operator, verification logs per torch version, and two journals. Every
operator result below is read from those logs; every other event restates a journal entry, a report, a log or a
commit date from the repository's git history. Times in the journals and file times are IST (UTC+5:30) and are
converted to UTC. Names of people are left out; upstream issue and PR numbers are public.

The output is an ordinary scenario file (the same format as fleet-week.yaml), replayed with
`mm demo --memory pytorch`.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
IST = timezone(timedelta(hours=5, minutes=30))


def t(stamp: str, second: int = 0) -> datetime:
    """'11-16 22:40' in IST (journal and file times) as UTC."""
    day, hm = stamp.split(" ")
    month, dom = day.split("-")
    hour, minute = hm.split(":")
    return datetime(2026, int(month), int(dom), int(hour), int(minute), second, tzinfo=IST).astimezone(UTC)


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


# --------------------------------------------------------------------------- sources
SOURCES = {
    "journal": ("agent_notes", "Bug-hunt journal"),
    "contrib": ("agent_notes", "Contribution journal"),
    "reading": ("code_reading", "Source reading"),
    "verify": ("test_run", "Verification runs"),
    "suites": ("test_run", "Test suites"),
    "tsan": ("test_run", "TSAN harness"),
    "bench": ("test_run", "Benchmarks"),
    "github": ("issue_tracker", "GitHub tracker"),
    "bot": ("triage_bot", "Triage bot"),
    "git": ("git_history", "Git history"),
    "pypi": ("package_index", "PyPI and nightly index"),
    "build": ("build_log", "Build logs"),
    "reviewer": ("reviewer", "Reviewer"),
    "analysis": ("analysis", "Triage analysis"),
    "fz-vmap": ("fuzzer", "vmap vs loop fuzzer"),
    "fz-vmap-idx": ("fuzzer", "vmap indexing fuzzer"),
    "fz-layout": ("fuzzer", "Mixed-layout fuzzer"),
    "fz-versions": ("fuzzer", "Version differ"),
    "fz-cap": ("fuzzer", "Scalar vs AVX2 differ"),
    "fz-numpy": ("fuzzer", "NumPy differentials"),
    "fz-attention": ("fuzzer", "Fast-path fuzzer"),
    "fz-threads": ("fuzzer", "Thread-count fuzzer"),
    "fz-mathbits": ("fuzzer", "Math-bits probe"),
    "fz-onednn": ("fuzzer", "oneDNN differ"),
    "fz-linalg": ("fuzzer", "Linalg flags fuzzer"),
    "fz-autograd": ("fuzzer", "Autograd program fuzzer"),
    "fz-reference": ("fuzzer", "Reference-formula checks"),
}

# --------------------------------------------------------------------------- entities
ENTITIES: dict[str, dict] = {}


def entity(eid: str, kind: str, name: str | None = None, aliases: list[str] | None = None) -> str:
    ENTITIES.setdefault(eid, {"type": kind, "name": name or eid, **({"aliases": aliases} if aliases else {})})
    return eid


BUGS = {
    "bug-1": ("Bug 1 · roll under vmap", ["bug 1"]),
    "bug-2": ("Bug 2 · index_fill under vmap", ["bug 2"]),
    "bug-3": ("Bug 3 · in-place indexing under vmap", ["bug 3"]),
    "bug-4": ("Bug 4 · 0-dim index under vmap", ["bug 4"]),
    "bug-5": ("Bug 5 · CPU fused optimizers", ["bug 5"]),
    "bug-6": ("Bug 6 · DLPack math bits", ["bug 6"]),
    "bug-7": ("Bug 7 · complex log2 (generic CPU)", ["bug 7"]),
    "bug-8": ("Bug 8 · ldl_solve broadcasting", ["bug 8"]),
    "cdist-jacrev": ("cdist backward under vmap", ["jacrev cdist"]),
    "median-stride0": ("median with stride 0", []),
    "scatter-wide-self": ("scatter with expanded index", []),
    "nll-loss-cl": ("nll_loss backward, channels_last", []),
    "take-along-dim": ("take_along_dim, non-contiguous", []),
    "pinv-empty": ("pinv, empty batched input", []),
    "lstsq-empty": ("lstsq, empty input (gels)", []),
    "antialias-width1": ("antialiased resize to width 1", []),
    "bessel-cephes": ("float64 Bessel near x=5", []),
    "intdiv-sigfpe": ("INT_MIN // -1 (trunc)", []),
    "fastpath-mask": ("fast path with a float mask", []),
    "out-alias": ("out= aliasing an input", []),
    "kron-transposed": ("kron with a transposed input", []),
}
for bid, (name, aliases) in BUGS.items():
    entity(bid, "bug", name, aliases)

ISSUES = {
    "#88691": "forward AD for cdist", "#67653": "TSAN race in set_next_edges", "#154128": "matmul memory with broadcast batches",
    "#94336": "scatter src gradient shape", "#65083": "subclass dealloc error state", "#144580": "_foreach_mul autograd",
    "#90481": "save_for_backward view under checkpoint", "#64931": "codegen: argument named grad", "#81417": "grad mutation in backward",
    "#159622": "ELU inplace memory", "#83510": "cdist double backward", "#76783": "gradcheck for trace",
    "#153231": "channel_shuffle FPE", "#84530": "tensordot int32", "#155981": "fold FPE",
    "#197099": "pdist backward crash", "#203729": "resize_ after share_memory_", "#203418": "CPU cumsum on inner dims",
    "#196214": "empty CSR reductions", "#200600": "linalg.solve forward-over-reverse", "#198580": "Laplace cdf gradient",
    "#205112": "jacrev of cdist is wrong", "#205497": "CPU fused optimizers ignore strides", "#175084": "nll_loss backward non-contiguous",
    "#205063": "median with stride-0 dim", "#203078": "scatter with expanded index", "#200568": "antialias resize width 1",
    "#198583": "Bessel functions accuracy", "#138425": "INT_MIN / -1 SIGFPE", "#161500": "fast path float mask",
    "#199054": "fast path fully masked rows", "#200760": "out= partial aliasing", "#124423": "vmap getitem 0-dim index",
    "#55907": "addbmm_ resizes self", "#185650": "kron with transposed input",
}
for iid, name in ISSUES.items():
    entity(iid, "issue", f"{iid} {name}")

PATCHES = {
    "patch-88691": "Patch · cdist forward AD",
    "patch-cdist-vmap": "Patch · cdist vmap backward",
    "patch-67653": "Patch · atomic has_parent_",
    "patch-154128": "Patch · matmul fold broadcast",
}
for pid, name in PATCHES.items():
    entity(pid, "patch", name)

entity("build-main", "build", "Local build tree")
entity("env-nightly", "environment", "nightly venv")
entity("env-release", "environment", "release venv")
entity("env-old", "environment", "old-release venv")
entity("env-system", "environment", "system Python")
entity("pytorch", "repository", "pytorch/pytorch")

CAMPAIGNS = {
    "cmp-vmap": "vmap vs loop (float64)", "cmp-vmap-inplace": "vmap in-place, 4 dtypes", "cmp-versions": "2.15.0 vs nightly",
    "cmp-old": "2.12.1 vs nightly", "cmp-reductions": "Reductions vs NumPy", "cmp-outalias": "out= aliasing probe",
    "cmp-indexing": "Indexing vs NumPy", "cmp-einsum": "einsum vs NumPy", "cmp-attention": "Transformer fast path",
    "cmp-vmap-indexing": "vmap over indexing", "cmp-layout": "Mixed layouts", "cmp-threads": "1 vs 6 threads",
    "cmp-cap": "Scalar vs AVX2 kernels", "cmp-mathbits": "Conjugate and negative bits", "cmp-onednn": "oneDNN vs native",
    "cmp-linalg": "Linalg solver flags", "cmp-indexsem": "Index and scatter semantics", "cmp-checkpoint": "Gradient checkpointing",
    "cmp-special": "Special functions vs SciPy", "cmp-fwad": "Forward AD with views", "cmp-losses": "Losses vs formulas",
    "cmp-sobol": "SobolEngine properties", "cmp-intdiv": "Integer division edge cases", "cmp-fused-optim": "Fused vs for-loop optimizers",
    "cmp-uint8-resize": "uint8 resize layouts", "cmp-broadcast": "Batch broadcasting in linalg",
}
for cid, name in CAMPAIGNS.items():
    entity(cid, "campaign", name)

# --------------------------------------------------------------------------- events
EVENTS: list[dict] = []


def claim(entity_id: str, attribute: str, value, *, scope: dict | None = None, kind: str = "observed",
          since: datetime | None = None, exact: bool | None = None, quote: str | None = None,
          present: bool | None = None) -> dict:
    c: dict = {"entity": entity_id, "attribute": attribute, "value": value, "modality": kind}
    if scope:
        c["scope"] = scope
    if since is not None:
        c["valid_from"] = since
    if exact is not None:
        c["start_exact"] = exact
    if quote:
        c["evidence"] = quote
    if present is not None:
        c["present"] = present
    return c


def event(at: datetime, source: str, text: str, claims: list[dict], *, eid: str | None = None,
          amends: str | None = None, quotes: str | None = None) -> str:
    eid = eid or f"E{len(EVENTS) + 1:04d}"
    e = {"id": eid, "at": at, "source": source, "text": text, "claims": claims}
    if amends:
        e["amends"] = amends
    if quotes:
        e["quotes"] = quotes
    EVENTS.append(e)
    return eid


def labels(issue_id: str, names: list[str], kind: str = "observed") -> list[dict]:
    """Many-valued attributes take the member as the value (present by default)."""
    return [claim(issue_id, "issue.labels", n, kind=kind) for n in names]


def findings(campaign_id: str, names: list[str]) -> list[dict]:
    return [claim(campaign_id, "campaign.findings", n) for n in names]


# --------------------------------------------------------------------------- operator campaigns
CHECKS = {
    # check label: (source, files, when the last file was written, summary text)
    "vmap": ("fz-vmap", ["vmap_f64.jsonl"], "11-16 22:52",
             "vmap vs a per-sample loop, float64, every layer, 24 samples per op, distinct values per batch entry: "
             "702 ops, 77,949 comparisons, 3,710 vmap errors, 1 timeout (grid_sampler_3d)."),
    "vmap in-place": ("fz-vmap", ["vmap2_f64_F.jsonl", "vmap2_i64_F.jsonl", "vmap2_bool_F.jsonl", "vmap2_c128_F.jsonl"],
                      "11-16 23:34",
                      "Second vmap scan, layers F and FI (in-place), float64, int64, bool and complex128, up to 60 "
                      "samples per op: 703 ops per dtype, 217,585 comparisons. Stage 5 was stopped for low memory."),
    "layouts": ("fz-layout", ["layout_f64.jsonl", "layout_grad_f64.jsonl", "layout_expand_f64.jsonl", "layout_bf16.jsonl",
                              "layout_f32.jsonl"], "11-17 12:19",
                "Mixed-layout differential: every tensor argument gets its own layout (permuted, channels_last, "
                "strided slice, storage offset, stride 0) and must match all-contiguous clones. float64 forward, "
                "gradients and expanded inputs, bfloat16, float32: 169,173 comparisons."),
    "2.15.0 diff": ("fz-versions", ["diff_float32.jsonl", "diff_float64.jsonl", "diff_int64.jsonl", "diff_bool.jsonl",
                                    "diff_complex64.jsonl"], "11-16 23:00",
                    "Release 2.15.0 vs nightly 2.16.0.dev20261116 on identical OpInfo inputs: float32, float64, int64, "
                    "bool and complex64, about 8,000 samples per float dtype."),
    "2.12.1 diff": ("fz-versions", ["old_2.12.1/diff_float32.jsonl", "old_2.12.1/diff_float64.jsonl",
                                    "old_2.12.1/diff_int64.jsonl", "old_2.12.1/diff_bool.jsonl",
                                    "old_2.12.1/diff_complex64.jsonl"], "11-16 22:55",
                    "Release 2.12.1 vs nightly 2.16.0.dev20261116 on identical OpInfo inputs, five dtypes."),
    "AVX2 vs scalar": ("fz-cap", ["cap/cap_f32_refs.jsonl", "cap/cap_bfloat16_refs.jsonl", "cap/cap_float16_refs.jsonl",
                                  "cap/cap_complex64_refs.jsonl", "cap/cap_int32_refs.jsonl", "cap/cap_int8_refs.jsonl",
                                  "cap/cap_uint8_refs.jsonl"], "11-17 12:29",
                       "Every OpInfo op recorded with ATEN_CPU_CAPABILITY=default and replayed on the AVX2 kernels of "
                       "the same nightly, with extremal reference inputs: float32 674 ops / 14,548 samples, bfloat16, "
                       "float16, complex64, int32, int8, uint8."),
}
# The `check` context of an operator's verdict is the campaign that ran it (a subject, so the graph links them).
CHECK_CAMPAIGN = {"vmap": "cmp-vmap", "vmap in-place": "cmp-vmap-inplace", "layouts": "cmp-layout", "2.15.0 diff": "cmp-versions",
                  "2.12.1 diff": "cmp-old", "AVX2 vs scalar": "cmp-cap"}
# The bug (or known issue) behind an operator's mismatch.
FINDING = {"roll": "bug-1", "index_fill": "bug-2", "cdist": "cdist-jacrev", "masked.median": "median-stride0", "log2": "bug-7",
           "take_along_dim": "take-along-dim", "nn.functional.nll_loss": "nll-loss-cl", "kron": "kron-transposed",
           "linalg.lstsq": "lstsq-empty", "linalg.lstsq.grad_oriented": "lstsq-empty", "linalg.pinv": "pinv-empty"}
BAD = {"MISMATCH", "INTERNAL", "VALUES"}
ERR = {"VMAP_ERROR", "VARIANT_ERROR", "harness_error", "old_error_only", "unloadable_in_old", "op_missing_in_old", "timeout"}


def op_campaigns(logs: Path) -> dict[str, dict[str, tuple[str, str]]]:
    """check -> op -> (value, quote) read from the logs."""
    out: dict[str, dict[str, tuple[str, str]]] = {}
    for check, (_, files, _, _) in CHECKS.items():
        per_op: dict[str, Counter] = defaultdict(Counter)
        runs: dict[str, set] = defaultdict(set)
        for name in files:
            label = name.split("/")[-1].removesuffix(".jsonl").removeprefix("cap_").removesuffix("_refs")
            for line in (logs / name).read_text().splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                op, kind = r.get("op"), r.get("kind")
                if not op or op.startswith("case_"):
                    continue
                runs[op].add(label)
                if kind == "done":
                    per_op[op]["compared"] += int(r.get("compared", r.get("comparisons", 1)) or 0)
                elif kind in BAD:
                    per_op[op]["bad"] += 1
                elif kind in ERR:
                    per_op[op]["errors"] += 1
                else:
                    per_op[op]["seen"] += 0
        result = {}
        for op, c in per_op.items():
            value = "mismatch" if c["bad"] else "errors" if c["errors"] else "clean"
            parts = [f"{len(runs[op])} run{'s' if len(runs[op]) > 1 else ''}"]
            if c["compared"]:
                parts.append(f"{c['compared']:,} compared")
            if c["bad"]:
                parts.append(f"{c['bad']} mismatch{'es' if c['bad'] > 1 else ''}")
            if c["errors"]:
                parts.append(f"{c['errors']} error{'s' if c['errors'] > 1 else ''}")
            result[op] = (value, " · ".join(parts))
        for op in runs:
            result.setdefault(op, ("clean", f"{len(runs[op])} runs"))
        out[check] = result
    return out


# Triage of every operator mismatch, as the bug-hunt journal records it: (check, ops, verdict, IST time, note).
TRIAGE = [
    ("vmap", ["roll"], "new bug", "11-16 22:58", "Bug 1: roll_batch_rule unsqueezes a 0-dim sample at dim 0 and rolls across the batch."),
    ("vmap", ["index_fill"], "new bug", "11-16 22:58", "Bug 2: the per-sample loop writes into an expanded self; every sample gets the last value."),
    ("vmap", ["cdist"], "known issue", "11-16 22:58", "cdist backward under vmap: already reported by the reviewer as #205112."),
    ("vmap", ["as_strided", "as_strided.partial_views", "as_strided_copy"], "not a bug", "11-16 22:58",
     "Also fails with a repeated batch: vmap semantics of as_strided, upstream xfails it."),
    ("vmap", ["empty_like", "new_empty", "new_empty_strided"], "not a bug", "11-16 22:58", "Uninitialized memory."),
    ("vmap", ["resize_"], "not a bug", "11-16 22:58", "Internal assert 'NYI: resize_ batch rule for batch dim != 0': stated as not implemented."),
    ("vmap", ["linalg.pinv"], "minor", "11-16 23:10", "Empty input with a batched rtol returns (0, 0) instead of (3, 0, 0). Edge case, not worth a report alone."),
    ("2.12.1 diff", ["empty_like", "empty_permuted", "empty_strided", "new_empty", "new_empty_strided"], "not a bug", "11-16 23:10", "Uninitialized memory."),
    ("2.12.1 diff", ["linalg.lstsq", "linalg.lstsq.grad_oriented"], "fixed on nightly", "11-16 23:10",
     "lstsq(A[3,0], B, driver='gels'): the release returns zero residuals, nightly returns ||B||^2."),
    ("2.12.1 diff", ["masked.amax", "masked.amin", "masked.argmax", "masked.argmin", "masked.logsumexp", "masked.mean",
                     "masked.prod", "masked.sum"], "harness artifact", "11-16 23:10",
     "Recorder artifact: the OpInfo generator mutates a shared input after yielding; the recorder kept a reference."),
    ("2.12.1 diff", ["svd_lowrank", "pca_lowrank", "rand_like"], "not a bug", "11-16 23:10", "Randomized: both versions reconstruct to 4e-7."),
    ("2.12.1 diff", ["atan2", "fft.fft", "fft.hfft", "fft.ifft", "fft.ihfft", "fft.ihfft2", "fft.ihfftn", "fft.rfft",
                     "fft.rfft2", "fft.rfftn"], "accuracy only", "11-16 23:10", "Last-bit differences on bool and int64 inputs."),
    ("2.15.0 diff", ["empty", "empty_like", "empty_permuted", "empty_strided", "new_empty", "new_empty_strided"], "not a bug", "11-16 23:10", "Uninitialized memory."),
    ("2.15.0 diff", ["linalg.lstsq", "linalg.lstsq.grad_oriented"], "fixed on nightly", "11-16 23:10",
     "lstsq(A[3,0], B, driver='gels'): 2.15.0 returns zero residuals, nightly returns ||B||^2. Fixed on nightly."),
    ("2.15.0 diff", ["masked.amax", "masked.amin", "masked.argmax", "masked.argmin", "masked.logsumexp", "masked.mean",
                     "masked.prod", "masked.sum"], "harness artifact", "11-16 23:10",
     "Recorder artifact: the OpInfo generator mutates a shared input after yielding; the recorder kept a reference."),
    ("2.15.0 diff", ["svd_lowrank", "pca_lowrank"], "not a bug", "11-16 23:10", "Randomized: both versions reconstruct a rank-2 matrix to 4e-7."),
    ("2.15.0 diff", ["atan2", "fft.fft", "fft.hfft", "fft.ifft", "fft.ihfft", "fft.ihfft2", "fft.ihfftn", "fft.rfft",
                     "fft.rfft2", "fft.rfftn"], "accuracy only", "11-16 23:10", "Last-bit differences on bool and int64 inputs."),
    ("vmap in-place", ["addmv", "baddbmm"], "not a bug", "11-17 03:15",
     "int64 with float alpha/beta: vmap returns float32 where eager returns int64; the docs require integer scalars for integer tensors."),
    ("vmap in-place", ["addbmm"], "known issue", "11-17 03:15", "Eager addbmm_ silently resizes self when it needs broadcasting (likely #55907)."),
    ("vmap in-place", ["fft.ifft", "fft.ihfft", "fft.irfft2"], "accuracy only", "11-17 03:15", "1e-8 on int64 and bool inputs."),
    ("vmap in-place", ["ldexp"], "accuracy only", "11-17 03:15", "complex128 ldexp_: inf/nan at extreme reference values."),
    ("vmap in-place", ["as_strided", "as_strided.partial_views", "as_strided_copy"], "not a bug", "11-17 03:15", "as_strided semantics under vmap, as in the first scan."),
    ("vmap in-place", ["empty_like", "new_empty", "new_empty_strided"], "not a bug", "11-17 03:15", "Uninitialized memory."),
    ("vmap in-place", ["resize_"], "not a bug", "11-17 03:15", "Stated as not implemented."),
    ("vmap in-place", ["roll"], "new bug", "11-17 03:15", "Bug 1 again."),
    ("vmap in-place", ["index_fill"], "new bug", "11-17 03:15", "Bug 2 again."),
    ("vmap in-place", ["linalg.pinv"], "minor", "11-17 03:15", "Same empty-input case as the first scan."),
    ("layouts", ["masked.median"], "known issue", "11-17 12:24",
     "median / nanmedian with stride 0 along dim read out of bounds (Sorting.cpp:686). Already reported: #205063, fix PR #203894."),
    ("layouts", ["nn.functional.nll_loss"], "known issue", "11-17 12:24",
     "Backward on channels_last 4-D input: 'grad_input must be contiguous'. #175084, closed but its fix was reverted."),
    ("layouts", ["kron"], "known issue", "11-17 12:24", "View error with one transposed input: #185650, #54135, #74442."),
    ("layouts", ["take_along_dim"], "minor", "11-17 12:24", "Without dim, a non-contiguous input raises 'view size is not compatible' (view(-1) at TensorAdvancedIndexing.cpp:2739). New, minor."),
    ("layouts", ["nn.functional.max_unpool2d", "nn.functional.max_unpool3d", "stft"], "minor", "11-17 12:24",
     "Backward raises a view error only for unusual layouts (permuted indices, odd storage offset). Not pursued."),
    ("layouts", ["torch.ops.aten._scaled_dot_product_flash_attention_for_cpu"], "minor", "11-17 12:24",
     "Private op, wrong when last-dim stride != 1; public scaled_dot_product_attention was right in 1,000 cases."),
    ("layouts", ["argsort", "sort"], "not a bug", "11-17 12:24", "Ties on constant input: any order is valid."),
    ("layouts", ["resize_", "svd_lowrank"], "not a bug", "11-17 12:24", "resize_ reinterprets memory; svd_lowrank is randomized."),
    ("layouts", ["addbmm"], "known issue", "11-17 12:24", "In-place resize of self (likely #55907)."),
    ("AVX2 vs scalar", ["log2"], "new bug", "11-17 12:35", "Bug 7: complex log2 of 0 and inf has a NaN imaginary part on the generic path; AVX2 is right."),
    ("AVX2 vs scalar", ["square"], "minor", "11-17 12:35", "complex64 square overflows to a NaN real part for huge inputs on both paths."),
    ("AVX2 vs scalar", ["empty", "empty_like", "empty_permuted", "empty_strided", "new_empty", "new_empty_strided"], "not a bug", "11-17 12:35", "Uninitialized memory."),
    ("AVX2 vs scalar", ["svd_lowrank"], "not a bug", "11-17 12:35", "Randomized."),
    ("AVX2 vs scalar", ["atan2", "addcmul", "mvlgamma.mvlgamma_p_1", "mvlgamma.mvlgamma_p_3", "mvlgamma.mvlgamma_p_5",
                        "nn.functional.triplet_margin_loss", "nn.functional.triplet_margin_with_distance_loss",
                        "special.airy_ai", "special.bessel_j0", "special.bessel_j1", "special.bessel_y0", "special.bessel_y1",
                        "special.chebyshev_polynomial_t", "special.chebyshev_polynomial_u", "special.chebyshev_polynomial_v",
                        "special.chebyshev_polynomial_w", "special.hermite_polynomial_h", "special.laguerre_polynomial_l",
                        "special.legendre_polynomial_p", "special.shifted_chebyshev_polynomial_t",
                        "special.shifted_chebyshev_polynomial_u", "special.shifted_chebyshev_polynomial_v",
                        "special.shifted_chebyshev_polynomial_w"], "accuracy only", "11-17 12:35",
     "Integer inputs to float ops: last-bit float32 rounding."),
    ("layouts", ["nn.functional.conv_transpose2d"], "accuracy only", "11-17 12:40",
     "bf16 conv_transpose2d rounds intermediates to bf16 on both layouts (normalized error ~0.011): accuracy, not a layout bug."),
]


def add_operator_events(logs: Path) -> dict[str, dict[str, tuple[str, str]]]:
    results = op_campaigns(logs)
    for check, (source, _, when, text) in CHECKS.items():
        claims = []
        for op, (value, quote) in sorted(results[check].items()):
            entity(op, "op")
            claims.append(claim(op, "op.verdict", value, scope={"check": CHECK_CAMPAIGN[check]}, quote=quote))
        event(t(when), source, text, claims, eid=f"RUN-{check.replace(' ', '-').replace('.', '')}")
    for check, ops, verdict, when, note in TRIAGE:
        present = [op for op in ops if op in results[check]]
        if not present:
            continue
        event(t(when, 30), "analysis", f"{check}: {', '.join(present)}. {note}",
              [claim(op, "op.verdict", verdict, scope={"check": CHECK_CAMPAIGN[check]}, quote=note) for op in present]
              + [claim(op, "op.finding", FINDING[op], quote=note) for op in present
                 if op in FINDING and verdict in ("new bug", "known issue", "minor", "fixed on nightly")])
    return results


# --------------------------------------------------------------------------- the story
S = {"where": "local"}
U = {"where": "upstream"}


def add_story() -> None:

    # ---- 11-11 / 12: onboarding, issue discovery, first build ------------------------------------------
    event(t("11-11 23:46"), "git", "Fresh clone of pytorch/pytorch, main at 7783ff41354 (2026-11-11 17:40 UTC), version 2.16.0a0.", [
        claim("pytorch", "repo.head", "7783ff4", scope=S, since=utc("2026-11-11T17:40:20Z"), exact=False),
        claim("pytorch", "repo.head", "7783ff4", scope=U, since=utc("2026-11-11T17:40:20Z"), exact=True),
    ])
    event(t("11-12 00:05"), "contrib", "Environment: torch 2.12.1+cu130 for system Python 3.14 in ~/.local, a handy 'last release' reference. CPU only: CUDA, ROCm and MPS issues are out of scope.", [
        claim("env-system", "env.torch", "2.12.1+cu130", kind="reported"),
    ])
    ranked = ["#88691", "#67653", "#154128", "#94336", "#65083", "#144580", "#90481", "#64931", "#81417", "#159622"]
    stale_open = ["#83510", "#76783", "#153231", "#84530", "#155981"]
    with_prs = ["#197099", "#203729", "#203418", "#196214", "#200600", "#198580"]
    claims = []
    for iid in ranked + stale_open + with_prs:
        claims.append(claim(iid, "issue.state", "open"))
        claims += labels(iid, ["actionable", "triaged"])
    for iid in ranked + stale_open:
        claims.append(claim(iid, "issue.resolved", False, kind="reported"))
    event(t("11-12 00:30"), "contrib",
          "Issue discovery: gh issue list --label actionable --state open gives 586 issues, 498 unassigned; 271 pass the "
          "'unassigned and no open PR' filter. Candidates ranked in BACKLOG.md.", claims)
    event(t("11-12 00:31"), "github", "Tracker check of the candidates: labels and linked pull requests.", [
        claim("#88691", "issue.linked_pr", "none"), claim("#67653", "issue.linked_pr", "none"),
        claim("#154128", "issue.linked_pr", "#189519 (closed by the stale bot)"),
        claim("#94336", "issue.linked_pr", "#188843 (closed by the stale bot)"),
        claim("#197099", "issue.linked_pr", "#199928 (open)"), claim("#203729", "issue.linked_pr", "#204361 (open)"),
        claim("#203418", "issue.linked_pr", "#204295 (open)"), claim("#196214", "issue.linked_pr", "#196216 (open)"),
        claim("#200600", "issue.linked_pr", "#200609 (open)"), claim("#198580", "issue.linked_pr", "#199666 (open)"),
        *labels("#88691", ["module: autograd", "module: forward ad", "module: functorch"]),
        *labels("#67653", ["module: autograd", "module: sanitizers"]),
        *labels("#154128", ["module: memory usage", "matrix multiplication", "has workaround"]),
    ])
    # The merge bot closes merged PRs, so some 'free' issues are already fixed: late evidence from git history.
    event(t("11-12 00:38"), "git", "Merged fixes for issues that are still open: the merge bot closed the PRs as 'Merged', the issues went stale-open.", [
        claim("#83510", "issue.resolved", True, since=utc("2026-07-11T22:51:24Z"), exact=True, quote="Implement Double Backward for cdist and pdist (#188901)"),
        claim("#76783", "issue.resolved", True, since=utc("2026-02-20T17:18:30Z"), exact=True, quote="Fix torch.trace backward for non-square matrices (#175068)"),
        claim("#153231", "issue.resolved", True, since=utc("2025-04-29T23:38:54Z"), exact=True, quote="Native channel shuffle floating point exception (#144010)"),
        claim("#155981", "issue.resolved", True, since=utc("2025-09-19T18:15:01Z"), exact=True, quote="Handling overflow ... product of kernel_height (#155989)"),
    ])
    event(t("11-12 00:39"), "github", "#84530 (tensordot with int32): a comment on the issue reports it fixed on main.", [
        claim("#84530", "issue.resolved", True, kind="reported"),
    ])
    event(t("11-12 00:40"), "build", "build.sh started: MAX_JOBS=4, 1,819 ninja steps, MKL static, CPU only.", [
        claim("build-main", "build.state", "running"), claim("build-main", "build.tree", "main 7783ff4"),
    ])
    event(t("11-12 00:45"), "contrib", "Worktrees cdist-forward-ad and node-has-parent-atomic created from 7783ff4; patches written, not built.", [
        claim("patch-88691", "patch.status", "written, unverified", kind="reported"),
        claim("patch-67653", "patch.status", "written, unverified", kind="reported"),
        claim("patch-88691", "patch.fixes", "#88691", kind="reported"), claim("patch-67653", "patch.fixes", "#67653", kind="reported"),
        claim("patch-154128", "patch.fixes", "#154128", kind="reported"),
    ])
    event(t("11-12 00:50"), "tsan", "Standalone TSAN harness linked to the 2.12.1 libtorch: data race in Node::topological_nr() from two threads, 4 of 4 runs; with the patched header 0 warnings in 3 of 3.", [
        claim("patch-67653", "patch.suite", "race 4/4 before, 0/3 after", scope={"suite": "TSAN harness, 2.12.1 headers"}),
    ])
    event(t("11-12 03:10"), "build", "Build stopped at step 860/1819 by Claude Code: the system was critically low on memory. No compiler error.", [
        claim("build-main", "build.state", "stopped (low memory)"),
    ])
    event(t("11-12 10:40"), "contrib", "matmul fold prototype for #154128: 3,000 random shape pairs equal to torch.matmul, gradients equal; issue pattern 263 MB -> 11.5 MB extra peak.", [
        claim("patch-154128", "patch.status", "prototype", kind="reported"),
    ])
    event(t("11-12 11:13"), "build", "Build resumed at step 863/1819 with MAX_JOBS=2 and the memory governor.", [
        claim("build-main", "build.state", "running"),
    ])
    event(t("11-12 13:17"), "build", "Build finished: exit 0 after 2 h 05 min (956 steps, 159 governor stops, largest compiler job 3,463 MB). torch 2.16.0a0+git7783ff4.", [
        claim("build-main", "build.state", "finished"),
    ])
    event(t("11-12 16:11"), "suites", "#88691 on unmodified main: repro raises NotImplementedError in 20 of 20 jvp/hessian calls; with the test-only patch, test_autograd -k cdist FAILED (errors=16).", [
        claim("patch-88691", "patch.suite", "FAILED (errors=16)", scope={"suite": "test_autograd -k cdist"}),
    ])
    event(t("11-12 16:13"), "git", "Upstream main is now f0129b28468; all three cdist patch files still apply (git apply --check).", [
        claim("pytorch", "repo.head", "f0129b28468", scope=U, since=utc("2026-11-12T09:25:12Z"), exact=True),
        claim("patch-88691", "patch.applies_to_main", True),
    ])
    event(t("11-12 16:22"), "build", "Rebuild with the forward-AD patch: 24 steps, 9 min, exit 0.", [
        claim("build-main", "build.tree", "7783ff4 + cdist forward AD"),
    ])
    event(t("11-12 16:46"), "suites", "Patched build: test_autograd -k cdist 4 OK, test_ops_fwd_gradients 2 OK, functorch test_ops 14 OK (both xfails removed), test_ops 19 OK.", [
        claim("patch-88691", "patch.suite", "4 OK", scope={"suite": "test_autograd -k cdist"}),
        claim("patch-88691", "patch.suite", "14 OK", scope={"suite": "functorch test_ops -k cdist"}),
        claim("patch-88691", "patch.status", "verified locally"),
    ])
    event(t("11-12 16:47"), "verify", "repro_jacrev_cdist_minimal.py: jacrev(cdist, p=1) differs from autograd.functional.jacobian by 2.0, on 2.12.1 and on main. Every row is the vjp of the first cotangent.", [
        claim("cdist-jacrev", "bug.reproduces", "wrong result", scope={"torch": "2.12.1+cu130"}),
        claim("cdist-jacrev", "bug.reproduces", "wrong result", scope={"torch": "2.16.0a0+git7783ff4"}),
    ])
    event(t("11-12 16:48"), "reading", "cdist_backward_batch_rule (BatchRulesBinaryOps.cpp) handles 'cdist batched' and 'x1/x2 batched', not 'only grad batched'.", [
        claim("cdist-jacrev", "bug.root_cause", "BatchRulesBinaryOps.cpp cdist_backward_batch_rule"),
        claim("cdist-jacrev", "bug.kind", "silent wrong result"),
    ])
    event(t("11-12 16:50"), "contrib", "New finding while verifying #88691: vmap over _cdist_backward is wrong when only the cotangent is batched. No upstream report found; draft written.", [
        claim("cdist-jacrev", "bug.status", "verified", kind="reported"),
        claim("cdist-jacrev", "bug.duplicate_of", "none found", kind="reported"),
        claim("patch-cdist-vmap", "patch.status", "written, unverified", kind="reported"),
    ])
    event(t("11-12 21:10"), "contrib", "has_parent_ as std::atomic<bool> with relaxed order: the store and the load compile to the same instructions as the plain bool.", [
        claim("patch-67653", "patch.overhead", "none: same instructions as a plain bool", kind="reported"),
    ], eid="NOTE-CODEGEN")
    event(t("11-12 21:12"), "tsan", "TSAN harness against main's headers and libs: main's node.h races in 5 of 5 runs (node.h:410, write/write in AccumulateGrad); the patched header gives 0 warnings in 5 of 5.", [
        claim("patch-67653", "patch.suite", "race 5/5 before, 0/5 after", scope={"suite": "TSAN harness, main"}),
    ])
    event(t("11-12 21:34"), "suites", "Batching fix alone: repro error 0 (was 2.0), test_vmap -k cdist 3 OK, BatchedGradient 39 OK, jacrev/hessian 60 OK, spin lint clean.", [
        claim("patch-cdist-vmap", "patch.suite", "3 OK", scope={"suite": "test_vmap -k cdist"}),
        claim("patch-cdist-vmap", "patch.lint", "clean"),
        claim("patch-cdist-vmap", "patch.status", "verified locally"),
        claim("cdist-jacrev", "bug.reproduces", "correct", scope={"torch": "main + batching fix"}),
    ])
    event(t("11-12 21:38"), "build", "Rebuild with the matmul fold patch (LinearAlgebra.cpp + relink, about one minute).", [
        claim("build-main", "build.tree", "7783ff4 + matmul fold"),
    ])
    event(t("11-12 22:30"), "bench", "First matmul fold build: +704 instructions per call on a tiny 3D @ 3D matmul with equal batch (+2.5%).", [
        claim("patch-154128", "patch.overhead", "+704 instructions per call (+2.5%)"),
    ])
    event(t("11-12 23:40"), "bench", "Helper restructured (early returns before building size vectors): +252 instructions per call (+0.9%).", [
        claim("patch-154128", "patch.overhead", "+252 instructions per call (+0.9%)"),
    ])
    event(t("11-12 23:55"), "bench", "Issue shapes [4096,256,1,100] @ [256,100,100]: 2.12.1 asks for 41.9 GB; the patched build returns the right values with +0.79 GiB peak. Scaled pattern: 263.9 -> 12.1 MB, 98.0 -> 3.56 ms.", [
        claim("patch-154128", "patch.suite", "263.9 -> 12.1 MB, 98.0 -> 3.56 ms", scope={"suite": "benchmark, scaled issue shape"}),
    ])
    event(t("11-13 00:01"), "suites", "#154128 on the final patch: test_linalg.py 2,746 OK, 936 skipped; test_ops -k matmul 53 OK; spin lint clean.", [
        claim("patch-154128", "patch.suite", "2746 OK", scope={"suite": "test_linalg.py"}),
        claim("patch-154128", "patch.lint", "clean"),
        claim("patch-154128", "patch.status", "ready for review"),
    ])
    event(t("11-13 00:03"), "build", "Rebuild with the node.h patch: 460 steps (node.h is included almost everywhere).", [
        claim("build-main", "build.state", "running"), claim("build-main", "build.tree", "7783ff4 + atomic has_parent_"),
    ])
    event(t("11-13 01:10"), "build", "node.h rebuild finished: 67 min 46 s, exit 0.", [claim("build-main", "build.state", "finished")])
    event(t("11-13 01:12"), "suites", "test_tsan.py 5 OK including the new test_concurrent_graph_construction; test_autograd.py 822 OK; spin lint clean.", [
        claim("patch-67653", "patch.suite", "822 OK", scope={"suite": "test_autograd.py"}),
        claim("patch-67653", "patch.lint", "clean"),
        claim("patch-67653", "patch.status", "ready for review"),
    ])
    event(t("11-13 04:31"), "git", "Upstream main is 267e1246a2a (116 commits after the base). All four patches apply, one by one and together.", [
        claim("pytorch", "repo.head", "267e1246a2a", scope=U, since=utc("2026-11-12T22:44:18Z"), exact=True),
        *[claim(p, "patch.applies_to_main", True) for p in PATCHES],
    ])
    event(t("11-13 04:34"), "build", "Build tree restored to plain main 7783ff4: 453 steps, 67 min 38 s.", [
        claim("build-main", "build.state", "running"), claim("build-main", "build.tree", "main 7783ff4"),
    ])
    event(t("11-13 05:42"), "build", "Restore finished: checkout and build tree are both plain main at 7783ff4.", [claim("build-main", "build.state", "finished")])
    # The codegen note was wrong for gcc's load: the journal corrects itself.
    event(t("11-13 05:44"), "contrib", "Codegen on the real header (gcc 14 and clang 21, -O2): the store is unchanged; gcc's load gains a testb (one instruction more per call), clang's is identical. The earlier note was wrong for gcc.", [
        claim("patch-67653", "patch.overhead", "one extra instruction per load", scope={"compiler": "gcc 14"}, kind="reported"),
        claim("patch-67653", "patch.overhead", "none", scope={"compiler": "clang 21"}, kind="reported"),
    ], amends="NOTE-CODEGEN")
    event(t("11-13 05:50"), "bench", "Instructions per call, 1 thread: chain of 20 ops 431,360 on the patched build vs 430,975..431,083 on main (+0.06% to +0.09%).", [
        claim("patch-67653", "patch.overhead", "+0.06% to +0.09% per call (20-op chain)", scope={"compiler": "gcc 14 (whole build)"}),
    ])
    event(t("11-13 05:53"), "build", "Both cdist patches built on main 7783ff4: 27 steps, 9 min 23 s.", [
        claim("build-main", "build.tree", "7783ff4 + both cdist patches"), claim("build-main", "build.state", "finished"),
    ])

    # ---- 11-16: the reviewer's question, upstream moves, the bug hunt begins ------------------------------
    event(t("11-16 12:39"), "analysis", "Independent check (analytic Jacobians and float64 finite differences, not autograd): jacrev(cdist) is wrong on 2.12.1 for p in {0.5, 1, 1.5, 2 (<=25 rows), 3, inf}, errors 0.99 to 22.5; the patched build passes.", [
        claim("cdist-jacrev", "bug.reproduces", "wrong result", scope={"torch": "2.12.1+cu130"}),
        claim("cdist-jacrev", "bug.status", "verified"),
    ])
    event(t("11-16 12:40"), "suites", "Final cdist checks: test_autograd 4 OK, functorch test_vmap 3 OK, optional hessian test OK, transpose check 160 comparisons with 0 failing; spin lint clean.", [
        claim("patch-88691", "patch.suite", "4 OK", scope={"suite": "test_autograd -k cdist"}),
        claim("patch-88691", "patch.lint", "clean"), claim("patch-88691", "patch.status", "ready for review"),
        claim("patch-cdist-vmap", "patch.status", "ready for review"),
    ])
    event(t("11-16 12:45"), "git", "origin/main is cebf82915f9 (264 commits after the base); all four patches still apply; cdist_backward_batch_rule unchanged upstream.", [
        claim("pytorch", "repo.head", "cebf82915f9", scope=U, since=utc("2026-11-16T06:11:27Z"), exact=True),
        *[claim(p, "patch.applies_to_main", True) for p in PATCHES],
    ])
    event(t("11-16 13:00"), "reviewer", "Reproduced the jacrev/cdist bug myself on 2.9.0, 2.12.1 and nightly 2.16.0.dev20261115; writing the issue from the draft. Pause the PR work and hunt for critical bugs first.", [
        claim("cdist-jacrev", "bug.reproduces", "wrong result", scope={"torch": "2.9.0"}),
        claim("cdist-jacrev", "bug.reproduces", "wrong result", scope={"torch": "2.16.0.dev20261115"}),
        *[claim(p, "patch.status", "parked") for p in PATCHES],
    ])
    event(t("11-16 22:30"), "git", "Main checkout pulled to 28422027002 (2026-11-16 17:06 UTC), 281 commits after 7783ff4. The build tree was not rebuilt.", [
        claim("pytorch", "repo.head", "28422027002", scope=S, since=utc("2026-11-16T17:00:00Z"), exact=False),
        claim("pytorch", "repo.head", "28422027002", scope=U, since=utc("2026-11-16T17:06:04Z"), exact=True),
    ])
    event(t("11-16 22:38"), "journal", "The build tree is stale: C++ from 7783ff4 plus both cdist patches, Python from 28422027002. Do not use .venv's torch until a full rebuild (about 2.5 h; the machine has under 1 GB free).", [
        claim("build-main", "build.state", "stale"),
    ])
    event(t("11-16 22:39"), "journal", "Verification binary for the bug hunt: nightly torch 2.16.0.dev20261116+cpu in pytorch-envs/nightly (uv venv, CPython 3.12).", [
        claim("env-nightly", "env.torch", "2.16.0.dev20261116+cpu"),
    ])
    event(t("11-16 22:40"), "journal", "Release reference for the bug hunt: torch 2.12.1, the build under system Python.", [
        claim("pytorch", "repo.latest_release", "2.12.1", kind="reported", since=t("11-16 22:40"), exact=False),
    ], eid="SETUP")
    add_hunt_round_one()


def add_hunt_round_one() -> None:
    event(t("11-16 22:45"), "fz-vmap", "Control run of the vmap fuzzer: cdist flagged in layer V1 (10 mismatches, all pass with a repeated batch); add, dist, gather and pdist clean.", [
        claim("cmp-vmap", "campaign.state", "running"),
    ])
    event(t("11-16 22:53"), "fz-vmap", "vmap scan finished: 702 ops, 77,949 vmap-vs-loop comparisons, 3,710 vmap errors (not triaged yet), 1 timeout.", [
        claim("cmp-vmap", "campaign.state", "finished"), claim("cmp-vmap", "campaign.comparisons", 77949),
    ])
    event(t("11-16 22:56"), "verify", "Minimal scripts on nightly 2.16.0.dev20261116 and 2.12.1: vmap of roll on 0-dim samples gives [3, 1, 2] for [1, 2, 3]; index_fill with per-sample values gives the last value in every row.", [
        claim("bug-1", "bug.reproduces", "wrong result", scope={"torch": "2.16.0.dev20261116+cpu"}),
        claim("bug-1", "bug.reproduces", "wrong result", scope={"torch": "2.12.1+cu130"}),
        claim("bug-2", "bug.reproduces", "wrong result", scope={"torch": "2.16.0.dev20261116+cpu"}),
        claim("bug-2", "bug.reproduces", "wrong result", scope={"torch": "2.12.1+cu130"}),
    ])
    event(t("11-16 22:57"), "reading", "roll_batch_rule (BatchRulesViews.cpp:331) unsqueezes a 0-dim sample at dim 0 and rolls dim 1, the batch; index_fill_int_tensor_batch_rule_impl (BatchRulesScatterOps.cpp:1270-1287) writes into an expanded self.", [
        claim("bug-1", "bug.root_cause", "BatchRulesViews.cpp:331 roll_batch_rule"),
        claim("bug-2", "bug.root_cause", "BatchRulesScatterOps.cpp:1270 index_fill batch rule"),
        claim("bug-1", "bug.kind", "silent wrong result"), claim("bug-2", "bug.kind", "silent wrong result"),
    ])
    event(t("11-16 22:58"), "journal", "First findings of method 1: bugs 1 and 2 confirmed with minimal scripts. Not bugs: as_strided, empty_like / new_empty, resize_.", [
        claim("bug-1", "bug.status", "verified", kind="reported"), claim("bug-2", "bug.status", "verified", kind="reported"),
        *findings("cmp-vmap", ["bug-1", "bug-2", "#205112"]),
    ])
    event(t("11-16 22:59"), "git", "First release with each rule: #95048 'roll: fix batching rule for scalar tensor' (2023-02-19, v2.1.0); #99229 per-sample index_fill loop (2023-04-20, v2.1.0).", [
        claim("bug-1", "bug.introduced_in", "2.1.0 (#95048)"), claim("bug-2", "bug.introduced_in", "2.1.0 (#99229)"),
    ])
    event(t("11-16 23:00"), "fz-numpy", "Reductions, cumulative and ordering ops vs NumPy: 4,056 arrays, about 60 checks each, sizes up to 200,003, NaN/inf/signed zeros, 1 and 6 threads. No difference found.", [
        claim("cmp-reductions", "campaign.state", "finished"), claim("cmp-reductions", "campaign.comparisons", 243360),
    ])
    event(t("11-16 23:05"), "pypi", "PyPI: the latest stable torch is 2.15.0. Installed 2.15.0+cpu into pytorch-envs/release.", [
        claim("pytorch", "repo.latest_release", "2.15.0"),
        claim("env-release", "env.torch", "2.15.0+cpu"),
    ])
    event(t("11-16 23:10"), "journal", "Correction: the latest stable release is 2.15.0 (PyPI), not 2.12.1. 2.12.1 stays under system Python as an older reference.", [
        claim("pytorch", "repo.latest_release", "2.15.0", kind="reported", since=t("11-16 22:40"), exact=False),
    ], amends="SETUP")
    event(t("11-16 23:10", 10), "github", "The reviewer's cdist report is filed: #205112.", [
        claim("cdist-jacrev", "bug.status", "filed"), claim("cdist-jacrev", "bug.issue", "#205112"),
        claim("#205112", "issue.state", "open"), claim("patch-cdist-vmap", "patch.fixes", "#205112"),
    ])
    event(t("11-16 23:10", 20), "fz-versions", "Release vs nightly on identical OpInfo inputs, five dtypes each against 2.15.0 and 2.12.1: no regression; every difference explained. 2.12.1 only: torch.arange crashed with SIGFPE on one int64 sample.", [
        claim("cmp-versions", "campaign.state", "finished"), claim("cmp-old", "campaign.state", "finished"),
        *findings("cmp-versions", ["lstsq-empty"]),
    ])
    event(t("11-16 23:10", 30), "verify", "linalg.lstsq(A[3,0], B, driver='gels'): 2.15.0 returns zero residuals, nightly returns ||B||^2.", [
        claim("lstsq-empty", "bug.reproduces", "wrong result", scope={"torch": "2.15.0+cpu"}),
        claim("lstsq-empty", "bug.reproduces", "correct", scope={"torch": "2.16.0.dev20261116+cpu"}),
        claim("lstsq-empty", "bug.status", "fixed on nightly", kind="observed"),
        claim("pinv-empty", "bug.reproduces", "wrong result", scope={"torch": "2.16.0.dev20261116+cpu"}),
        claim("pinv-empty", "bug.status", "minor"), claim("pinv-empty", "bug.kind", "silent wrong result"),
    ])
    event(t("11-16 23:10", 40), "fz-numpy", "out= aliasing an input (mm, matmul, mv, bmm, baddbmm, matrix_power; sum/mean/prod/amax into a slice): silently wrong on nightly. Already reported: #200760 (open, release triage), umbrella #203042.", [
        claim("cmp-outalias", "campaign.state", "finished"),
        claim("out-alias", "bug.status", "known issue"), claim("out-alias", "bug.duplicate_of", "#200760"),
        claim("out-alias", "bug.kind", "silent wrong result"),
        claim("#200760", "issue.state", "open"), *labels("#200760", ["module: partial aliasing", "release triage"]),
    ])
    event(t("11-16 23:11"), "fz-numpy", "Indexing vs NumPy: 300,000 x[idx] and 258,481 x[idx] = v. All differences are NumPy-compatibility divergences (0-dim index next to arrays, empty Ellipsis, nested lists #119548).", [
        claim("cmp-indexing", "campaign.state", "finished"), claim("cmp-indexing", "campaign.comparisons", 558481),
    ])
    event(t("11-16 23:12"), "fz-numpy", "einsum vs NumPy: 100,000 random equations, 99,212 agree, 0 mismatches; 788 are equations NumPy rejects.", [
        claim("cmp-einsum", "campaign.state", "finished"), claim("cmp-einsum", "campaign.comparisons", 100000),
    ])
    event(t("11-16 23:13"), "fz-attention", "Transformer fast path vs regular path: 3,000 configurations. A float src_mask gives NaN on the fast path (masked_softmax converts it with .to(kBool)); fully masked rows give NaN. Both already reported.", [
        claim("cmp-attention", "campaign.state", "finished"), claim("cmp-attention", "campaign.comparisons", 3000),
        *findings("cmp-attention", ["#161500", "#199054"]),
        claim("fastpath-mask", "bug.status", "known issue"), claim("fastpath-mask", "bug.duplicate_of", "#161500"),
        claim("fastpath-mask", "bug.kind", "silent wrong result"),
        claim("#161500", "issue.state", "open"), claim("#199054", "issue.state", "open"),
    ])
    event(t("11-16 23:13", 30), "verify", "candidates/fastpath_float_mask.py: a float src_mask with one -1.0 entry gives NaN (or numbers off by up to 0.034) on the fast path of TransformerEncoderLayer, correct values on the regular path.", [
        claim("fastpath-mask", "bug.reproduces", "wrong result", scope={"torch": v}) for v in ("2.16.0.dev20261116+cpu", "2.15.0+cpu", "2.12.1+cu130")
    ])
    event(t("11-16 23:14"), "journal", "Duplicate search for bugs 1 and 2 (issues and PRs, pytorch and functorch): nothing describes either. Related: #91177/#91364, open PR #194521 (different bug).", [
        claim("bug-1", "bug.duplicate_of", "none found", kind="reported"), claim("bug-2", "bug.duplicate_of", "none found", kind="reported"),
    ])
    event(t("11-16 23:15"), "fz-vmap", "Second vmap scan started: layers F and FI with reference inputs, five stages.", [
        claim("cmp-vmap-inplace", "campaign.state", "running"),
    ])
    event(t("11-16 23:34"), "fz-vmap", "Second vmap scan stopped by Claude Code at stage 5 of 5 (float64 autograd layers, 31 ops done): the machine was low on memory. Four stages finished.", [
        claim("cmp-vmap-inplace", "campaign.state", "stopped (low memory)"),
        claim("cmp-vmap-inplace", "campaign.comparisons", 217585),
    ])

    # ---- 11-17: more methods; bugs 3 and 4 --------------------------------------------------------------
    event(t("11-17 03:12"), "verify", "torch.div(a, b, rounding_mode='trunc') with a = INT_MIN, b = -1 kills the process with SIGFPE (int32, int64) on nightly, 2.15.0 and 2.12.1.", [
        claim("intdiv-sigfpe", "bug.reproduces", "SIGFPE", scope={"torch": "2.16.0.dev20261116+cpu"}),
        claim("intdiv-sigfpe", "bug.reproduces", "SIGFPE", scope={"torch": "2.15.0+cpu"}),
        claim("intdiv-sigfpe", "bug.kind", "hard crash"), claim("cmp-intdiv", "campaign.state", "finished"),
    ])
    event(t("11-17 03:13"), "github", "#138425 (open since 2024-10, 'High-pri for crash', assigned); its fix PR #138684 was closed unmerged.", [
        claim("#138425", "issue.state", "open"), *labels("#138425", ["high priority", "module: crash"]),
        claim("#138425", "issue.linked_pr", "#138684 (closed, unmerged)"),
        claim("intdiv-sigfpe", "bug.duplicate_of", "#138425"), claim("intdiv-sigfpe", "bug.status", "known issue"),
    ])
    event(t("11-17 03:14"), "fz-vmap-idx", "vmap over x[idx], x[idx] = v and index_put against a loop with different values and index tensors per sample: 13,290 reads, 6,783 writes, 3,082 index_put; 90 mismatches with two root causes.", [
        claim("cmp-vmap-indexing", "campaign.state", "finished"), claim("cmp-vmap-indexing", "campaign.comparisons", 23155),
        *findings("cmp-vmap-indexing", ["bug-3", "bug-4"]),
        claim("bug-3", "bug.status", "candidate", kind="reported"), claim("bug-4", "bug.status", "candidate", kind="reported"),
    ])
    event(t("11-17 03:20"), "reading", "Bug 3: the in-place rules index_put__batch_rule (:492) and _index_put_impl__batch_rule (:531) skip maybe_permute_values. Bug 4: handleDimInMultiDimIndexing (TensorIndexing.h:594-600) records a batched 0-dim index as an advanced index since #172806.", [
        claim("bug-3", "bug.root_cause", "BatchRulesScatterOps.cpp:492 in-place index_put_ rule"),
        claim("bug-4", "bug.root_cause", "TensorIndexing.h:594 handleDimInMultiDimIndexing"),
        claim("bug-3", "bug.kind", "silent wrong result"), claim("bug-4", "bug.kind", "silent wrong result"),
        claim("bug-3", "bug.introduced_in", "all versions run (rule from 2022)"),
    ])
    event(t("11-17 03:22"), "git", "#172806 'Fix data dependent error' (2026-01-29) made batched 0-dim index tensors advanced indices; git tag --contains: first in v2.11.0.", [
        claim("bug-4", "bug.introduced_in", "2.11.0 (#172806)"),
    ])
    for ver, at in [("nightly", "11-17 07:18"), ("2.15.0", "11-17 07:18"), ("2.12.1", "11-17 07:19")]:
        torch = {"nightly": "2.16.0.dev20261116+cpu", "2.15.0": "2.15.0+cpu", "2.12.1": "2.12.1+cu130"}[ver]
        event(t(at), "verify", f"Verification scripts of bugs 1-4 on torch {torch}: every draft's output reproduced exactly.", [
            claim(b, "bug.reproduces", "wrong result", scope={"torch": torch}) for b in ("bug-1", "bug-2", "bug-3", "bug-4")
        ])
    event(t("11-17 07:20"), "verify", "torch 2.10.0: the first install pulled the CUDA wheel from PyPI (uv prefers --extra-index-url).", [
        claim("env-old", "env.torch", "2.10.0 (CUDA wheel)"),
    ])
    event(t("11-17 07:21"), "verify", "Stopped and reinstalled from the CPU index only: torch 2.10.0+cpu.", [
        claim("env-old", "env.torch", "2.10.0+cpu"),
    ])
    event(t("11-17 07:23"), "verify", "Verification scripts on torch 2.10.0+cpu: bugs 1, 2 and 3 are wrong; bug 4 raises the vmap .item() error instead (the calls failed before #172806).", [
        claim("bug-1", "bug.reproduces", "wrong result", scope={"torch": "2.10.0+cpu"}),
        claim("bug-2", "bug.reproduces", "wrong result", scope={"torch": "2.10.0+cpu"}),
        claim("bug-3", "bug.reproduces", "wrong result", scope={"torch": "2.10.0+cpu"}),
        claim("bug-4", "bug.reproduces", "raises an error", scope={"torch": "2.10.0+cpu"}),
    ])
    # 2.11.0 was never run: a build counts as affected only when something ran on it.
    event(t("11-17 07:23", 20), "reading", "2.11.0 was not run. By git tag --contains, #172806 is first in v2.11.0, so bug 4 should already be there.", [
        claim("bug-4", "bug.reproduces", "wrong result", scope={"torch": "2.11.0"}, kind="reported"),
    ])
    event(t("11-17 07:24"), "journal", "Bugs 3 and 4 verified and written up; drafts for bugs 1-4 in reports/, each draft's code block re-run on four versions. Nothing posted.", [
        claim("bug-1", "bug.status", "drafted", kind="reported"), claim("bug-2", "bug.status", "drafted", kind="reported"),
        claim("bug-3", "bug.status", "drafted", kind="reported"), claim("bug-4", "bug.status", "drafted", kind="reported"),
        claim("bug-3", "bug.duplicate_of", "none found", kind="reported"), claim("bug-4", "bug.duplicate_of", "none found", kind="reported"),
    ])
    event(t("11-17 11:50"), "reading", "FusedAdamKernel.cpp indexes the raw data_ptr of param, grad and state with one linear offset; grad_contiguous is computed and unused (same in SGD and Adagrad); CUDA calls check_fast_path_restrictions, CPU does not.", [
        claim("bug-5", "bug.status", "candidate", kind="reported"),
        claim("bug-5", "bug.root_cause", "FusedAdamKernel.cpp: one linear offset for all tensors"),
    ])
    event(t("11-17 11:52"), "git", "CPU fused kernels arrived with #123074 (Adam/AdamW, 2024-04-19), #123629 (SGD) and #124905 (Adagrad): first in v2.4.0.", [
        claim("bug-5", "bug.introduced_in", "2.4.0 (#123074)"),
    ])
    for torch in ("2.16.0.dev20261116+cpu", "2.15.0+cpu", "2.12.1+cu130", "2.10.0+cpu"):
        event(t("11-17 12:00"), "verify", f"bug5_fused_optim_layout.py on torch {torch}: resuming across memory formats differs from the for-loop by 4.5e-2 after 3 steps; a sliced parameter writes outside the view; an expanded parameter aborts in glibc.", [
            claim("bug-5", "bug.reproduces", "wrong result and crash", scope={"torch": torch}),
        ])
    event(t("11-17 12:01"), "journal", "Bug 5 verified on four versions and drafted: High, silent wrong training plus heap corruption. Pattern scan: only these three kernels have unused .contiguous() copies.", [
        claim("bug-5", "bug.status", "drafted", kind="reported"), claim("bug-5", "bug.kind", "silent wrong result and crash"),
        claim("bug-5", "bug.duplicate_of", "none found", kind="reported"),
    ])
    event(t("11-17 12:08"), "fz-layout", "Mixed-layout trial run: the harness's relayout sometimes returned the base tensor itself, so in-place variants accumulated. Harness bug, fixed; re-run.", [
        claim("cmp-layout", "campaign.state", "harness bug"),
    ])
    event(t("11-17 12:09"), "fz-layout", "Mixed-layout campaign restarted with the fixed harness.", [claim("cmp-layout", "campaign.state", "running")])
    event(t("11-17 12:19", 50), "fz-layout", "Mixed-layout campaign finished: five runs, 169,173 comparisons.", [
        claim("cmp-layout", "campaign.state", "finished"), claim("cmp-layout", "campaign.comparisons", 169173),
        *findings("cmp-layout", ["#205063", "#175084", "take-along-dim"]),
    ])
    event(t("11-17 12:20"), "verify", "torch.median / nanmedian with stride 0 along dim: wrong values and out-of-bounds reads; nanmedian of 20M expanded copies of 1.5 segfaults (exit 139).", [
        claim("median-stride0", "bug.reproduces", "wrong result and crash", scope={"torch": "2.16.0.dev20261116+cpu"}),
        claim("median-stride0", "bug.kind", "silent wrong result and crash"),
        claim("median-stride0", "bug.root_cause", "Sorting.cpp:686 lets stride 0 through"),
    ])
    event(t("11-17 12:21"), "journal", "Duplicate search for median stride 0 with specific queries: nothing found. Looks new.", [
        claim("median-stride0", "bug.duplicate_of", "none found", kind="reported", since=t("11-17 12:21"), exact=False),
        claim("median-stride0", "bug.status", "verified", kind="reported", since=t("11-17 12:21"), exact=False),
    ], eid="MEDIAN-DUP")
    event(t("11-17 12:24"), "journal", "Correction: the broad query 'nanmedian' finds #205063 (open, 2026-11-15) with fix PR #203894. My specific queries missed it. Rule from now on: always finish with a broad op-name search.", [
        claim("median-stride0", "bug.duplicate_of", "#205063", kind="reported", since=t("11-17 12:21"), exact=False),
        claim("median-stride0", "bug.status", "known issue", kind="reported", since=t("11-17 12:21"), exact=False),
    ], amends="MEDIAN-DUP")
    event(t("11-17 12:25"), "github", "#205063 is open; fix PR #203894 '[CPU] Copy expanded reduction dims in median and nanmedian' (2026-11-07) is open. #203078 (scatter with expanded index) open, fix PR #203895.", [
        claim("#205063", "issue.state", "open"), claim("#205063", "issue.linked_pr", "#203894 (open)"),
        claim("#203078", "issue.state", "open"), claim("#203078", "issue.linked_pr", "#203895 (open)"),
        claim("#205063", "issue.resolved", False), claim("#203078", "issue.resolved", False),
    ])
    event(t("11-17 12:26"), "verify", "cpu_scatter_reduce_expanded_index steps self rows by the index row length: a self wider than the index gets rows written to the wrong place, on all four versions.", [
        claim("scatter-wide-self", "bug.reproduces", "wrong result", scope={"torch": "2.16.0.dev20261116+cpu"}),
        claim("scatter-wide-self", "bug.kind", "silent wrong result"),
        claim("scatter-wide-self", "bug.duplicate_of", "#203078"), claim("scatter-wide-self", "bug.status", "known issue"),
    ])
    event(t("11-17 12:26", 30), "fz-threads", "Thread count: 143 cases above the grain size, 16 rounds, 2,288 comparisons of 1 vs 6 threads: all equal.", [
        claim("cmp-threads", "campaign.state", "finished"), claim("cmp-threads", "campaign.comparisons", 2288),
    ])
    event(t("11-17 12:27"), "fz-mathbits", "Lazy conjugate / negative bits: 99 checks on ops that skip the math-bit fallback and on paths outside the dispatcher; 96 fine. DLPack export drops the negative bit; to_dlpack also drops the conjugate bit.", [
        claim("cmp-mathbits", "campaign.state", "finished"), claim("cmp-mathbits", "campaign.comparisons", 99),
        *findings("cmp-mathbits", ["bug-6"]),
        claim("bug-6", "bug.status", "candidate", kind="reported"), claim("bug-6", "bug.kind", "silent wrong result"),
    ])
    event(t("11-17 12:29", 30), "fz-cap", "Scalar vs AVX2 kernels finished: 7 dtypes. Differences: complex log2 (bug 7), square overflow, last-bit rounding for integer inputs, uninitialized memory.", [
        claim("cmp-cap", "campaign.state", "finished"), claim("cmp-cap", "campaign.comparisons", 14548),
        *findings("cmp-cap", ["bug-7"]),
        claim("bug-7", "bug.status", "candidate", kind="reported"),
    ])
    event(t("11-17 12:31"), "verify", "take_along_dim(x, idx) without dim raises 'view size is not compatible' when x or idx is non-contiguous, on all four versions.", [
        claim("take-along-dim", "bug.reproduces", "raises an error", scope={"torch": "2.16.0.dev20261116+cpu"}),
        claim("take-along-dim", "bug.kind", "raises an error"), claim("take-along-dim", "bug.status", "minor"),
        claim("take-along-dim", "bug.root_cause", "TensorAdvancedIndexing.cpp:2739 view(-1)"),
        claim("take-along-dim", "bug.duplicate_of", "none found", kind="reported"),
        claim("kron-transposed", "bug.status", "known issue"), claim("kron-transposed", "bug.duplicate_of", "#185650"),
        claim("#185650", "issue.state", "open"),
    ])
    # #175084: the tracker says fixed, git history says the fix was reverted, and the bug still fails on nightly.
    event(t("11-17 12:33"), "github", "#175084 is closed as completed by PR #175246.", [
        claim("#175084", "issue.state", "closed (completed)"),
        claim("#175084", "issue.resolved", True, since=utc("2026-02-22T04:32:49Z"), exact=True, kind="reported"),
    ])
    event(t("11-17 12:34"), "git", "64b6bfdd9a2 (2026-02-23) reverts 'Fix NLLLoss backward failure for non-contiguous 4D inputs (#175246)': internal regressions. The re-done PR went stale and was closed.", [
        claim("#175084", "issue.resolved", False, since=utc("2026-02-23T22:13:40Z"), exact=True),
    ])
    event(t("11-17 12:35"), "verify", "F.nll_loss backward on a channels_last 4-D input: 'grad_input must be contiguous' on nightly, 2.15.0, 2.12.1 and 2.10.0.", [
        claim("nll-loss-cl", "bug.reproduces", "raises an error", scope={"torch": "2.16.0.dev20261116+cpu"}),
        claim("nll-loss-cl", "bug.reproduces", "raises an error", scope={"torch": "2.15.0+cpu"}),
        claim("nll-loss-cl", "bug.kind", "raises an error"), claim("nll-loss-cl", "bug.duplicate_of", "#175084"),
        claim("nll-loss-cl", "bug.status", "known issue"),
    ])
    event(t("11-17 12:36"), "journal", "Plan: a comment on #175084 asking to reopen it; draft in minor-and-known.md. The reviewer decides.", [
        claim("#175084", "issue.state", "open", kind="planned", since=t("11-20 10:00")),
    ])
    event(t("11-17 12:40"), "fz-reference", "Fused vs for-loop optimizers with matching layouts, 4 dtypes x 12 sizes x option combinations: fine. fp16 for-loop Adam gives inf/NaN (eps underflow, known).", [
        claim("cmp-fused-optim", "campaign.state", "finished"), claim("cmp-fused-optim", "campaign.comparisons", 1152),
    ])

    # ---- 11-18: bug 5 filed; bugs 6, 7, 8; the third build -------------------------------------------------
    event(t("11-18 08:30"), "pypi", "Nightly updated: torch 2.16.0.dev20261117+cpu (d4a0a1698b).", [
        claim("env-nightly", "env.torch", "2.16.0.dev20261117+cpu"),
    ])
    event(t("11-18 08:40"), "reviewer", "Bug 5 confirmed with my own tests: all four optimizers, all float dtypes, transposed and strided layouts, end-to-end, two param groups; foreach=True is correct; an expanded param corrupts the heap.", [
        claim("bug-5", "bug.reproduces", "wrong result and crash", scope={"torch": "2.16.0.dev20261117+cpu"}),
        claim("bug-5", "bug.status", "verified"),
    ])
    event(t("11-18 09:02"), "verify", "Bugs 6 and 7 on nightly, 2.15.0 and 2.12.1: identical output. Bug 7 is wrong with ATEN_CPU_CAPABILITY=default and right with AVX2.", [
        *[claim("bug-6", "bug.reproduces", "wrong result", scope={"torch": v}) for v in ("2.16.0.dev20261116+cpu", "2.15.0+cpu", "2.12.1+cu130")],
        *[claim("bug-7", "bug.reproduces", "wrong result", scope={"torch": v, "cpu": "default"}) for v in ("2.16.0.dev20261116+cpu", "2.15.0+cpu", "2.12.1+cu130")],
        *[claim("bug-7", "bug.reproduces", "correct", scope={"torch": v, "cpu": "avx2"}) for v in ("2.16.0.dev20261116+cpu", "2.15.0+cpu")],
    ])
    event(t("11-18 09:03"), "reading", "Bug 6: Tensor.__dlpack__ checks is_conj() but not is_neg(); toDLPackImpl checks neither. Bug 7: complex_math.h:46-49 divides by the complex (ln 2, 0); AVX2 divides by a real.", [
        claim("bug-6", "bug.root_cause", "_tensor.py:1642 __dlpack__ has no is_neg() check"),
        claim("bug-7", "bug.root_cause", "complex_math.h:46 divides by complex ln 2"),
        claim("bug-7", "bug.kind", "silent wrong result"),
        claim("bug-6", "bug.status", "drafted", kind="reported"), claim("bug-7", "bug.status", "drafted", kind="reported"),
        claim("bug-6", "bug.duplicate_of", "none found", kind="reported"), claim("bug-7", "bug.duplicate_of", "none found", kind="reported"),
    ])
    event(t("11-18 14:15"), "github", "Bug 5 filed by the reviewer as #205497: four examples (by-hand SGD step, checkpoint resume, view param, expanded param).", [
        claim("bug-5", "bug.status", "filed"), claim("bug-5", "bug.issue", "#205497"),
        claim("#205497", "issue.state", "open"),
    ])
    event(t("11-18 14:15", 20), "github", "#205497 body: the examples fail as described. Versions section: 'PyTorch version: N/A'.", [
        claim("bug-5", "bug.reproduces", "wrong result and crash", quote="PyTorch version: N/A"),
    ], eid="ISSUE-205497")
    event(t("11-18 14:20"), "journal", "Posted #205497 checked: the description equals the verified draft. Two edits needed: Versions shows N/A (collect_env ran inside the source checkout) and the description prose has no AI label.", [
        claim("#205497", "issue.text_check", "Versions N/A", kind="reported"),
    ])
    event(t("11-18 14:25"), "bot", "Triage bot labels on #205497.", labels("#205497", [
        "triage review", "release triage", "module: correctness (silent)", "module: crash", "module: error checking",
        "module: optimizer", "module: cpu", "module: memory format"]))
    event(t("11-18 14:30"), "journal", "Assessment for the reviewer: likely high priority + actionable (precedent #191763: CPU fused SGD silent bug, fixed in 8 days).", [
        *labels("#205497", ["high priority", "actionable"], kind="hypothetical"),
    ])
    event(t("11-18 15:10"), "github", "#205497 edited: the Versions section now shows torch 2.16.0.dev20261117+cpu and numpy 2.5.5.", [
        claim("bug-5", "bug.reproduces", "wrong result and crash", scope={"torch": "2.16.0.dev20261117+cpu"}),
    ], amends="ISSUE-205497")
    event(t("11-18 15:12"), "journal", "Versions section of #205497 fixed by the reviewer; the AI label on the description is still missing.", [
        claim("#205497", "issue.text_check", "AI label missing", kind="reported"),
    ])
    event(t("11-18 23:28"), "git", "Main pulled to b2f99f7facb (181 commits), submodules synced.", [
        claim("pytorch", "repo.head", "b2f99f7facb", scope=S, since=utc("2026-11-18T17:45:00Z"), exact=False),
        claim("pytorch", "repo.head", "b2f99f7facb", scope=U, since=utc("2026-11-18T17:40:30Z"), exact=True),
    ])
    event(t("11-18 23:30"), "build", "Full build of b2f99f7facb started: MAX_JOBS=2 and the governor.", [
        claim("build-main", "build.state", "running"), claim("build-main", "build.tree", "main b2f99f7facb"),
    ])
    event(t("11-18 23:31"), "fz-reference", "uint8 resize: 2,370 layout comparisons bit-identical. Antialiased resize to width 1 repeats the first row: already reported, #200568 with fix PR #204534.", [
        claim("cmp-uint8-resize", "campaign.state", "finished"), claim("cmp-uint8-resize", "campaign.comparisons", 2370),
        claim("antialias-width1", "bug.status", "known issue"), claim("antialias-width1", "bug.duplicate_of", "#200568"),
        claim("antialias-width1", "bug.kind", "silent wrong result"),
        claim("#200568", "issue.state", "open"), claim("#200568", "issue.linked_pr", "#204534 (open)"),
    ])
    event(t("11-18 23:36"), "fz-onednn", "oneDNN vs native: conv, conv_transpose, linear, matmul, LSTM/GRU/RNN, forward and all gradients vs float64: 8,951 valid cases, no disagreement.", [
        claim("cmp-onednn", "campaign.state", "finished"), claim("cmp-onednn", "campaign.comparisons", 8951),
    ])
    event(t("11-18 23:38"), "fz-linalg", "Linalg solver flags: the first run segfaulted at case 18 in torch.linalg.ldl_solve with a broadcast B.", [
        claim("cmp-linalg", "campaign.state", "running"),
        claim("bug-8", "bug.status", "candidate", kind="reported"),
        claim("bug-8", "bug.kind", "silent wrong result and crash"),
    ])
    for torch, at in [("2.16.0.dev20261117+cpu", "11-18 23:42"), ("2.15.0+cpu", "11-18 23:42"), ("2.12.1+cu130", "11-18 23:43"), ("2.10.0+cpu", "11-18 23:43")]:
        event(t(at), "verify", f"bug8_ldl_solve_broadcast.py on torch {torch}: ldl_solve dies with signal 11 when B broadcasts to more batches than LD; lu_solve is correct with the same shapes.", [
            claim("bug-8", "bug.reproduces", "segfault", scope={"torch": torch}),
        ])
    event(t("11-18 23:44"), "reading", "Meta sizes the output for the broadcast shape, but apply_ldl_solve indexes LD and pivots by the output batch (no BroadcastLinearIndices, unlike lu_solve).", [
        claim("bug-8", "bug.root_cause", "BatchLinearAlgebra apply_ldl_solve indexes by output batch"),
        claim("bug-8", "bug.introduced_in", "1.12.0 (ldl_solve added)"),
        claim("bug-8", "bug.status", "drafted", kind="reported"), claim("bug-8", "bug.duplicate_of", "none found", kind="reported"),
    ])
    event(t("11-18 23:46"), "fz-linalg", "Linalg flags rerun with the ldl_solve case excluded and a harness bug fixed: 6,876 valid calls, one mismatch (the documented vector-batch case of solve).", [
        claim("cmp-linalg", "campaign.state", "finished"), claim("cmp-linalg", "campaign.comparisons", 6876),
        *findings("cmp-linalg", ["bug-8"]),
    ])
    event(t("11-18 23:46", 30), "journal", "Suggested order to file: 8, 3, 4, 6, 2, 7, 1. Each is a separate root cause, so one issue each.", [
        claim(b, "bug.status", "filed", kind="planned", since=t(f"11-{day} 10:00"))
        for b, day in [("bug-8", "20"), ("bug-3", "21"), ("bug-4", "22"), ("bug-6", "23"), ("bug-2", "24"), ("bug-7", "25"), ("bug-1", "26")]
    ])
    event(t("11-18 23:49"), "fz-reference", "Index and scatter semantics (scatter_reduce, index_reduce, segment_reduce, embedding_bag, searchsorted) vs Python loops: 4,000 flag combinations agree.", [
        claim("cmp-indexsem", "campaign.state", "finished"), claim("cmp-indexsem", "campaign.comparisons", 4000),
    ])
    event(t("11-18 23:51"), "fz-autograd", "Gradient checkpointing: 1,054 random programs (dropout, in-place, views, nested, reentrant and not, bf16 autocast): outputs and gradients identical.", [
        claim("cmp-checkpoint", "campaign.state", "finished"), claim("cmp-checkpoint", "campaign.comparisons", 1054),
    ])
    event(t("11-18 23:52"), "fz-reference", "Special functions vs SciPy: float64 bessel_j0/j1/y0/y1 errors up to 8.7e-7 near x=5 (Cephes p1evl without the leading 1). Already reported: #198583, fix PR #201324.", [
        claim("cmp-special", "campaign.state", "finished"), *findings("cmp-special", ["#198583"]),
        claim("bessel-cephes", "bug.status", "known issue"), claim("bessel-cephes", "bug.duplicate_of", "#198583"),
        claim("bessel-cephes", "bug.kind", "numerical accuracy"),
        claim("#198583", "issue.state", "open"), claim("#198583", "issue.linked_pr", "#201324 (open)"),
    ])
    event(t("11-18 23:55"), "fz-reference", "SobolEngine: fast_forward, chunked draws, reset, draw_base2, exact match with SciPy up to 21,201 dims, balance: 300 configs, all hold.", [
        claim("cmp-sobol", "campaign.state", "finished"), claim("cmp-sobol", "campaign.comparisons", 300),
    ])
    event(t("11-18 23:56"), "fz-autograd", "Forward AD with views and in-place: 1,500 random programs vs float64 central differences, all agree.", [
        claim("cmp-fwad", "campaign.state", "finished"), claim("cmp-fwad", "campaign.comparisons", 1500),
    ])
    event(t("11-18 23:57"), "fz-reference", "Losses vs documented formulas: 5,000 cases, all agree (cosine_embedding within 1e-8 of its internal epsilon). Batch broadcasting in 8 more linalg-style ops: no crash, no wrong value.", [
        claim("cmp-losses", "campaign.state", "finished"), claim("cmp-losses", "campaign.comparisons", 5000),
        claim("cmp-broadcast", "campaign.state", "finished"), claim("cmp-broadcast", "campaign.comparisons", 48),
    ])
    event(t("11-19 00:46"), "build", "Build of b2f99f7facb stopped by Claude Code for low system memory at step 548/1247 (governor: min available 385 MB, largest job 3.1 GB, 158 pauses). Not restarted.", [
        claim("build-main", "build.state", "stopped (low memory)"),
    ])


QUERIES = [
    {"id": "Q1", "question": "Is #83510 fixed? It is still open on the tracker.", "entity": "#83510", "attribute": "issue.resolved",
     "valid_at": "2026-11-18T12:00:00Z", "expect": {"status": "accepted", "value": True}},
    {"id": "Q2", "question": "What did the agent believe about #83510 on the morning of 12 November?", "entity": "#83510",
     "attribute": "issue.resolved", "valid_at": "2026-11-11T20:00:00Z", "known_by": "2026-11-11T19:05:00Z",
     "expect": {"status": "accepted", "value": False}},
    {"id": "Q3", "question": "Is #175084 resolved? The tracker closed it as completed.", "entity": "#175084", "attribute": "issue.resolved",
     "valid_at": "2026-11-18T12:00:00Z", "expect": {"status": "accepted", "value": False}},
    {"id": "Q4", "question": "What is the latest stable release?", "entity": "pytorch", "attribute": "repo.latest_release",
     "valid_at": "2026-11-18T12:00:00Z", "expect": {"status": "accepted", "value": "2.15.0"}},
    {"id": "Q5", "question": "Does bug 4 reproduce on 2.11.0? Nothing ran there.", "entity": "bug-4", "attribute": "bug.reproduces",
     "scope": {"torch": "2.11.0"}, "valid_at": "2026-11-18T12:00:00Z", "expect": {"status": "unknown"}},
    {"id": "Q6", "question": "Is the local build usable?", "entity": "build-main", "attribute": "build.needs_rebuild",
     "valid_at": "2026-11-19T00:00:00Z", "expect": {"status": "accepted", "value": True}},
    {"id": "Q7", "question": "What does bug 7 do on the AVX2 path?", "entity": "bug-7", "attribute": "bug.reproduces",
     "scope": {"torch": "2.15.0+cpu", "cpu": "avx2"}, "valid_at": "2026-11-18T12:00:00Z", "expect": {"status": "accepted", "value": "correct"}},
    {"id": "Q8", "question": "Is median with stride 0 a new bug?", "entity": "median-stride0", "attribute": "bug.duplicate_of",
     "valid_at": "2026-11-18T12:00:00Z", "expect": {"status": "accepted", "value": "#205063"}},
]


def build(agent_space: Path, out: Path) -> None:
    logs = agent_space / "bughunt" / "logs"
    results = add_operator_events(logs)
    add_story()
    EVENTS.sort(key=lambda e: e["at"])
    ops = sum(1 for e in ENTITIES.values() if e["type"] == "op")
    untriaged = []
    triaged = {(check, op) for check, ops_, *_ in TRIAGE for op in ops_}
    for check, per_op in results.items():
        untriaged += [f"{op} ({check})" for op, (value, _) in per_op.items() if value == "mismatch" and (check, op) not in triaged]
    claims = sum(len(e["claims"]) for e in EVENTS)
    scenario = {
        "scenario": "pytorch-bughunt",
        "title": "Eight days of an agent hunting bugs in PyTorch",
        "description": (
            "Real data: the workspace of a bug hunt and contribution effort on pytorch/pytorch, 11 to 19 November 2026. "
            f"{ops} operators across six fuzzing campaigns, {len(BUGS)} bugs, {len(ISSUES)} upstream issues, "
            f"{len(PATCHES)} patches, the local build, four environments. Built by scripts/build_pytorch_demo.py."
        ),
        "pack": "codebase",
        "sources": {sid: {"kind": kind, "name": name} for sid, (kind, name) in SOURCES.items()},
        "entities": ENTITIES,
        "events": EVENTS,
        "queries": QUERIES,
    }
    out.write_text(yaml.safe_dump(scenario, sort_keys=False, allow_unicode=True, width=200))
    print(f"wrote {out}: {len(EVENTS)} events, {claims} claims, {len(ENTITIES)} subjects ({ops} operators)")
    if untriaged:
        print(f"{len(untriaged)} mismatches without triage: {', '.join(untriaged[:20])}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--agent-space", type=Path, default=Path.home() / "Projects" / "pytorch" / "agent_space")
    parser.add_argument("--out", type=Path, default=ROOT / "scenarios" / "pytorch-bughunt.yaml")
    args = parser.parse_args()
    build(args.agent_space, args.out)
