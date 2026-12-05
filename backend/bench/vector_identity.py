"""Can vector similarity find the stored fact that a new statement updates?

Memory: 600 facts (60 servers x 2 environments x 5 attributes), one sentence each.
Incoming: 400 updates to stored facts (new value, other wording) and 150 facts about 18
servers that are not in memory, which should be stored as new facts.

Three designs, all with exact cosine search (an upper bound for any approximate index):
  A1  embed the whole fact sentence, search all stored facts
  A2  the same, but the server is already resolved: search only that server's 10 facts
  A3  embed only what the fact is about (server, environment, attribute), not its value
Results and discussion: docs/research/vector-matching.md. Needs fastembed (not a project
dependency) and downloads the models on first use:

    uv run --with fastembed python bench/vector_identity.py --cache /tmp/fastembed
"""

from __future__ import annotations

import argparse
import random
import time

import numpy as np
from fastembed import TextEmbedding

ROLES = ["pay-api", "edge", "db", "cache", "auth", "batch"]
SERVERS = [f"{r}-{i:02d}" for r in ROLES for i in range(1, 11)]
NEW_SERVERS = [f"{r}-{i:02d}" for r in ROLES for i in range(11, 14)]
ENVS = {"prod": ["production", "prod"], "staging": ["staging", "the staging environment"]}
ATTRS = {
    "python": (["default Python", "Python interpreter", "Python runtime"], ["3.9", "3.10", "3.11", "3.12", "3.13"]),
    "os": (["Ubuntu release", "OS version", "operating system"], ["20.04", "22.04", "24.04"]),
    "postgres": (["PostgreSQL version", "Postgres server", "database engine"], ["14", "15", "16", "17"]),
    "openssl": (["OpenSSL version", "TLS library", "OpenSSL"], ["1.1.1w", "3.0.13", "3.2.1", "3.3.2"]),
    "kernel": (["Linux kernel", "kernel version", "kernel"], ["5.15", "6.1", "6.6", "6.8"]),
}
STORED = "Inventory: {env} on {server} runs {attr} {value}."
INCOMING = [
    "Deploy receipt #{n}: {server} {env} upgraded its {attr} to {value}.",
    "fyi {server} ({env}) is on {attr} {value} now",
    "Probe report: {server} {env} reports {attr} {value}.",
    "Change {n}: moved {env} on {server} to {attr} {value}.",
]
KEY_STORED = "{env} {server} {attr}"
KEY_INCOMING = ["{server} {env} {attr}", "{attr} on {server} ({env})", "{server}, {env}: {attr}"]


def dataset(seed: int = 7):
    rng = random.Random(seed)

    def text(template, server, env, attr, value=""):
        return template.format(n=rng.randint(1000, 9999), server=server, env=rng.choice(ENVS[env]),
                               attr=rng.choice(ATTRS[attr][0]), value=value)

    stored, current = [], {}
    for server in SERVERS:
        for env in ENVS:
            for attr, (_, values) in ATTRS.items():
                current[(server, env, attr)] = value = rng.choice(values)
                stored.append(((server, env, attr), text(STORED, server, env, attr, value)))
    updates = []
    for slot in rng.sample(sorted(current), 400):
        value = rng.choice([v for v in ATTRS[slot[2]][1] if v != current[slot]])
        updates.append((slot, text(rng.choice(INCOMING), *slot, value)))
    new = []
    for _ in range(150):
        slot = (rng.choice(NEW_SERVERS), rng.choice(list(ENVS)), rng.choice(list(ATTRS)))
        new.append((slot, text(rng.choice(INCOMING), *slot, rng.choice(ATTRS[slot[2]][1]))))
    keys = ([text(KEY_STORED, *s) for s, _ in stored], [text(rng.choice(KEY_INCOMING), *s) for s, _ in updates],
            [text(rng.choice(KEY_INCOMING), *s) for s, _ in new])
    return stored, updates, new, keys


def best_threshold(right_top1: np.ndarray, top1_sim: np.ndarray, new_sim: np.ndarray) -> tuple[float, int]:
    """Best total of updates applied to the right fact plus new facts kept new, over all thresholds."""
    best = (0.0, -1)
    for tau in np.arange(0.50, 1.00, 0.01):
        correct = int((right_top1 & (top1_sim >= tau)).sum() + (new_sim < tau).sum())
        best = max(best, (round(float(tau), 2), correct), key=lambda b: b[1])
    return best


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", required=True, help="directory for downloaded models")
    parser.add_argument("--models", default="sentence-transformers/all-MiniLM-L6-v2,BAAI/bge-base-en-v1.5")
    args = parser.parse_args()
    stored, updates, new, (stored_keys, update_keys, new_keys) = dataset()
    slots = [s for s, _ in stored]
    target = np.array([slots.index(s) for s, _ in updates])
    server_of = np.array([SERVERS.index(s[0]) for s in slots])
    total = len(updates) + len(new)

    for name in args.models.split(","):
        model = TextEmbedding(model_name=name, cache_dir=args.cache, threads=4)

        def embed(texts, model=model):
            v = np.array(list(model.embed(texts)), dtype=np.float32)
            return v / np.linalg.norm(v, axis=1, keepdims=True)

        embed(["warm up"])
        t = time.perf_counter()
        for _, s in updates[:50]:
            embed([s])
        single_ms = (time.perf_counter() - t) * 1000 / 50
        S, U, N = embed([s for _, s in stored]), embed([s for _, s in updates]), embed([s for _, s in new])
        sims = U @ S.T
        order = np.argsort(-sims, axis=1)
        top1 = order[:, 0]
        right = top1 == target
        top5 = sum(target[i] in order[i, :5] for i in range(len(updates)))
        wrong_as_close = int(sum(np.delete(sims[i], target[i]).max() >= sims[i, target[i]] for i in range(len(updates))))
        new_sim = (N @ S.T).max(axis=1)
        tau, ok = best_threshold(right, sims[np.arange(len(updates)), top1], new_sim)

        own = np.array([server_of[target[i]] for i in range(len(updates))])
        filtered = np.where(server_of[None, :] == own[:, None], sims, -2.0)
        a2 = int((filtered.argmax(axis=1) == target).sum())

        SK, UK, NK = embed(stored_keys), embed(update_keys), embed(new_keys)
        ksims = UK @ SK.T
        k_right = ksims.argmax(axis=1) == target
        k_tau, k_ok = best_threshold(k_right, ksims.max(axis=1), (NK @ SK.T).max(axis=1))

        misses: dict[str, int] = {}
        for i in np.flatnonzero(~right):
            want, got = slots[target[i]], slots[top1[i]]
            kind = ("same server and attribute, other environment" if (got[0], got[2]) == (want[0], want[2])
                    else "same server, other attribute" if got[0] == want[0]
                    else "other server, same environment and attribute" if got[1:] == want[1:]
                    else "other server and attribute")
            misses[kind] = misses.get(kind, 0) + 1
        right_sim = float(np.median(sims[np.arange(len(updates)), target]))

        print(f"\n{name} ({S.shape[1]} dimensions, {single_ms:.1f} ms to embed one text on this CPU)")
        print(f"  A1 whole sentence, all facts : nearest is right {int(right.sum())}/400, in top 5 {top5}/400; "
              f"a wrong fact at least as similar for {wrong_as_close}/400")
        print(f"     wrong nearest facts: {misses}")
        print(f"     median similarity: right fact {right_sim:.3f}; nearest fact for a server not in memory "
              f"{float(np.median(new_sim)):.3f}")
        print(f"     best threshold {tau}: {ok}/{total} handled correctly (updates applied right + new facts kept new)")
        print(f"  A2 server already resolved   : nearest of that server's facts is right {a2}/400")
        print(f"  A3 key only, no value        : nearest is right {int(k_right.sum())}/400; "
              f"best threshold {k_tau}: {k_ok}/{total} handled correctly")


if __name__ == "__main__":
    main()
