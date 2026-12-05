# Models

sha offers these models in the app's **Settings → Model** (SPEC §3.2):

| Model | Files | Card and RAM | Why |
|---|---|---|---|
| **Qwen3.6 35B** | `Qwen3.6-35B-A3B-UD-Q4_K_XL` (22.4 GB) + vision `mmproj-F16` (0.9 GB) | 16 GB, 32 GB | Fast (3B active), sees images, good tool calling; the experts that don't fit stay in RAM. 128k context |
| **Qwen3.6 35B (12 GB)** | The same files | 12 GB, 32 GB | An 8-bit KV cache (128k: 1.4 GB instead of 2.7) leaves more of the card to experts; ~13 GB of experts in RAM. Not measured |
| **Qwen3.6 35B (8 GB)** | `UD-IQ3_XXS` (13.2 GB) + the same vision file | 8 GB, 16 GB | The 4-bit files don't fit 8 + 16 GB. 64k context, 8-bit KV cache (0.7 GB), a 1 GB prompt cache in RAM (8 GB by default); `--fit` keeps ~2.5 GB of experts on the card, ~8 GB in RAM. Less careful than 4 bits in our browsing tests. Not measured on an 8 GB card |
| **Qwen3.8 27B** (trial) | `UD-IQ3_S` (12.0 GB) + vision (0.9 GB) | 16 GB, 16 GB | Dense: fast only all on the card; 64k context, 8-bit KV cache (2.3 GB). First in our browsing tests; ~25 tok/s |

`sha preflight` and `sha init` pick the first of the three Qwen3.6 presets the card and RAM allow (`TIERS`,
`MODEL_NEEDS` in `sha_local/cli.py`). `sha install` gives the model server the household's preset and those
needing no bigger card or more RAM, when their files are here; Settings → Model offers only what the server lists.

Sizing (from the GGUF files): the 35B's experts are 19.7 GB at 4 bits, 11.1 GB at 3 bits; the rest (attention,
shared expert, embeddings) 2.7 and 2.1 GB. Only 10 of its 40 layers have a KV cache (2 KV heads of 256): ~20 KB
per token in f16, ~10.6 KB in q8_0. Guessed: compute buffers ~1 GB on the card, ~4 GB of RAM for the desktop, the
browser and the agent.

Measured on the reference host (RTX 5080 16 GB, 125 GB RAM, Ryzen 7 5700X3D), llama.cpp with `--fit on` and a
128k context: ~65-80 tok/s generation, ~590 tok/s prompt processing. Qwen overthinks unless `reasoning-budget` is
capped (1024).

## Tried and removed (2026-12-01)

What was learnt, for choosing the models for other cards:

| Model | Size | What we saw |
|---|---|---|
| Qwen3-VL 2B (`Q8_0`, 2026-12-02) | 1.8 GB + 0.8 GB vision | Not good enough as the main model on real tasks; nor were the other small Qwens alone. Removed the same day |
| Qwen3.5 9B (`UD-Q6_K_XL`) | 8.8 GB + 0.9 GB vision | Fits on a 16 GB card: ~6,000 tok/s prompt, ~83 tok/s generation; less careful on long tasks. A candidate for 12 GB cards |
| Gemma 4 26B-A4B (`it-qat-UD-Q4_K_XL`) | 14.2 GB + 1.2 GB vision | Answers were poor (2026-11-29); Apache-2.0, 4B active |
| Gemma 4 12B (`it-qat-UD-Q4_K_XL`) | 6.7 GB + 0.2 GB vision | Apache-2.0; a candidate for 8 GB cards |
| Qwen3.8 Flash Next (`UD-IQ4_XS`) | 95 GB + 0.9 GB vision | Vision and computer-use benchmarks, but ~6 tok/s on a 16 GB card; its licence (Qwen Community 1.0) restricts model-as-a-service and "AI work assistant" businesses |
| gpt-oss-120b (`MXFP4`) | 63 GB | ~22 tok/s, text only (no screenshots); strong reasoning |

## Adding a model

Add a section to `deploy/models.ini` (llama.cpp's router presets; a smaller card may need a shorter context
`c`, or an 8-bit KV cache), an entry with the same name in `MODELS` in `sha_local/models.py` (its note says which
card it's best for) and in `MODEL_NEEDS` in `sha_local/cli.py` (card, RAM, disk), its files (model, then vision file) under the same name in `MODEL_FILES` in `sha_local/cli.py`, at a fixed revision (`resolve/<commit>/`, never `main`) with each file's SHA-256 in `FILE_SHA256` (downloads and `sha doctor` check it)
(a test checks that the three agree), and, if it needs one, a prompt file
`sha_local/prompts/models/<name>.md`. Then `sha install && sha restart`. Keep a vision projector (`mmproj`):
approvals and pages are read from screenshots.
