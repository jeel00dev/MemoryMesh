# Extraction results

Summaries written by `mm eval-extract --save` (Qwen3.5-4B IQ4_XS, CPU only, prompt version x1).

| File | What it measures |
|---|---|
| 2026-12-05-dev-x1-first-run.json | Development scenarios, first run (Blender rendering on 10 of 12 threads) |
| 2026-12-05-dev-x1-texts-corrected.json | Development scenarios after correcting 7 texts that omitted what their hand-written facts state |
| 2026-12-05-heldout-x1-clean-run.json | Held-out messages, first and only clean run |
| 2026-12-05-heldout-x1-after-grounding-fix.json | Held-out messages after making the quote check punctuation-insensitive (the set is no longer unseen) |
