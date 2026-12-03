# Models

sha offers these models in the app's **Settings → Model** (SPEC §3.2):

| Model | Files | Why |
|---|---|---|
| **Qwen3.6 35B** | `Qwen3.6-35B-A3B-UD-Q4_K_XL` (22 GB) + vision `mmproj-F16` (0.9 GB) | The best model for a 16 GB graphics card: fast (3B active), sees images, good tool calling; the experts that don't fit stay in RAM |
| **Qwen3.6 35B (8 GB)** (2026-12-02) | The same files | The same model for an 8 GB card: a 64k context and an 8-bit KV cache, so the shared layers, cache and vision file fit on the card and the experts stay in RAM (32 GB of RAM). Slower; not measured yet. For now `cpu-moe` keeps every expert in RAM so it can be measured on a 16 GB card; remove it once measured |

Both presets use the same files (`sha models download`); `sha install` gives the model server the household's
`[models] model` and the presets for smaller cards, so a 16 GB household can try the 8 GB one from Settings. Then `sha install` and `sha restart`. Settings →
Model offers only what the server lists. Models for 12 and 24 GB cards will come later, each the best
for its card.

Measured on the reference host (RTX 5080 16 GB, 125 GB RAM, Ryzen 7 5700X3D), llama.cpp with `--fit on` and a
128k context: ~80 tok/s generation, ~590 tok/s prompt processing. Qwen overthinks unless `reasoning-budget` is
capped (1024).

## Tried and removed (2026-12-01)

What was learnt, for choosing the models for other cards:

| Model | Size | What we saw |
|---|---|---|
| Qwen3-VL 2B (`Q8_0`, 2026-12-02) | 1.8 GB + 0.8 GB vision | Not good enough as the main model on real tasks; nor were the other small Qwens alone. Removed the same day |
| Qwen3.5 9B (`UD-Q6_K_XL`) | 8.8 GB + 0.9 GB vision | Fits on a 16 GB card: ~6,000 tok/s prompt, ~83 tok/s generation; less careful on long tasks. A candidate for 12 GB cards |
| Qwen3.6 35B at 3 bits (`UD-IQ3_XXS`) | 13.2 GB | Nearly all on the card, so faster, but less careful: it needed its own prompt (never write an address itself; every reply calls tools or answers; check a send before saying it's done) |
| Gemma 4 26B-A4B (`it-qat-UD-Q4_K_XL`) | 14.2 GB + 1.2 GB vision | Answers were poor (2026-11-29); Apache-2.0, 4B active |
| Gemma 4 12B (`it-qat-UD-Q4_K_XL`) | 6.7 GB + 0.2 GB vision | Apache-2.0; a candidate for 8 GB cards |
| Qwen3.8 27B (`UD-IQ3_S`) | 12.0 GB + 0.9 GB vision | Dense (all 27B per token): fast only when all of it is on the card, so 3 bits, an 8-bit KV cache and a 64k context |
| Qwen3.8 Flash Next (`UD-IQ4_XS`) | 95 GB + 0.9 GB vision | Vision and computer-use benchmarks, but ~6 tok/s on a 16 GB card; its licence (Qwen Community 1.0) restricts model-as-a-service and "AI work assistant" businesses |
| gpt-oss-120b (`MXFP4`) | 63 GB | ~22 tok/s, text only (no screenshots); strong reasoning |

## Adding a model

Add a section to `deploy/models.ini` (llama.cpp's router presets; a smaller card may need a shorter context
`c`, or an 8-bit KV cache), an entry with the same name in `MODELS` in `sha_local/models.py` (its note says which
card it's best for), its files (model, then vision file) under the same name in `MODEL_FILES` in `sha_local/cli.py`, at a fixed revision (`resolve/<commit>/`, never `main`) with each file's SHA-256 in `FILE_SHA256` (downloads and `sha doctor` check it)
(a test checks that the three agree), and, if it needs one, a prompt file
`sha_local/prompts/models/<name>.md`. Then `sha install && sha restart`. Keep a vision projector (`mmproj`):
approvals and pages are read from screenshots.
