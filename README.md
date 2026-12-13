# Engine Hub

A Windows tray program for people who run AI models on their own computer.
It lists more than 50 local inference engines (llama.cpp, vLLM, Ollama, Strata, KoboldCpp and many more),
explains each one in plain words (how it works, why it exists, what it is best for, when to use it),
and lets you pick the active engine with a simple radio-style list.

## What it does

- Starts when you sign in and sits in the tray.
- **Auto mode** asks four fixed questions (model format, fit, job, graphics card) and shows its reasons for the engine it picks.
- **Manual mode** shows every engine with its status: installed, downloaded, not downloaded yet, WSL, or read only.
- Every engine page has a link to its project page, so you download from the source.
- **Basalt** (NVIDIA Blackwell cards only, .basalt model files) has a one-click Start like llama.cpp: the Hub writes the Basalt config, picks the Blackwell card and waits until the weights are loaded. Cards before Blackwell (RTX 40 and older) are refused with a clear message.
- **Updates:** Tools > Check engines for updates, Update the selected engine, Update all engines (winget, pip, git, GitHub releases, npm). Old versions are kept, nothing is deleted.
- **Start only through the Hub:** the Hub switches off Windows startup for engines (Ollama, LM Studio, KoboldCpp and others) using the same switch as Task Manager > Startup. Turn it off in Tools if you do not want it. Start and stop from the Hub: llama.cpp, Basalt, Ollama, KoboldCpp, llamafile and llama-swap (all tested with a real model), plus llama-cpp-python, LMDeploy, LitGPT, Modular MAX, TabbyAPI, mistral.rs and ik_llama.cpp once they are installed or built (their start commands are unit-tested). Every other engine page says in plain words why it has no Start button (a library, source code that must be built first, Linux-only, or started by another program such as Strata).
- Linux-only engines are marked **[WSL]** and run inside Windows Subsystem for Linux (WSL2).
- A Read aloud bar (Play/Pause, Stop, Restart) reads any explanation out loud.
- Tooltips can be turned off in Settings. Logs have an off switch.
- It never stops another engine. Switching only records your choice.

## Install

Needs Windows 11 and Python 3.12.

```
pip install -r engine_hub\requirements.txt
pythonw engine_hub\app.py
```

Turn on "Start Engine Hub when I sign in" in Settings if you want it to start with Windows.

## For other programs

The active engine is written to `%APPDATA%\EngineHub\active_engine.json`, so any program can read which engine you chose.

### Using a loaded model

When an engine has started and is healthy, the Hub asks "Where do you want to use this model?" (the "Use this model..." button asks again later):

1. **In my browser** - the engine's own page if it has one (llama.cpp, KoboldCpp, llamafile), otherwise a small built-in chat page the Hub serves on 127.0.0.1.
2. **In another program** - pick a registered program (or "Add a program") and the Hub hands over the address, writing the program's settings where it can.
3. **Just keep it running** - shows the address to copy.

What is running is published (local only) in `%APPDATA%\EngineHub\running_engine.json`, with a second copy in `published\running_engine.json` next to the program
(for programs inside WSL). Fields: `state` (starting, running, stopped), `engine`, `model_name`, `model_path`, `host`, `port`,
`base_url` (OpenAI style, ends in /v1), `api_key`, `gpus`, `started_at`, `stopped_at`. Registered programs live in `%APPDATA%\EngineHub\clients.json`
(built in: Model Lab Recursive Learning and ComfyUI). Starting a model on a graphics card that is already busy asks first. The Hub never stops an engine it did not start.

## Catalog

The engines live in `engine_hub\catalog_a.py` to `catalog_d.py`. Each entry has a name, a short line, how it works,
why, best use, when to use it, and the project link. Entries marked read only cannot be selected
(for example phone-only or single-card engines that do not run on a normal PC).
Adding an engine means adding one entry.

Engines are downloaded to `%USERPROFILE%\AI_Engines` by default. Set the environment variable `ENGINE_HUB_ROOT` to use another folder.

## Engines that start from the Hub, and the Install button

Pick an engine, pick a model file or folder, press **Start**. The Hub starts the engine, waits until it answers, and stops it when you press Stop.
An engine that is not set up yet shows an **Install** button; it runs the engine's recipe (`engine_hub\installer.py`) and leaves a small `.ok` file in `AI_Engines\installed`.

Tested live through the Hub with a real model (start, answer, speed, stop, graphics memory released):
llama.cpp, KoboldCpp, llamafile, llama-swap, llama-cpp-python, ik_llama.cpp, BitNet.cpp, llama2.c, mistral.rs, MNN, OpenVINO GenAI,
ONNX Runtime GenAI, Transformers.js (Node), LitGPT, AirLLM, RAI, Kinetic (all on Windows); vLLM, SGLang, TensorRT-LLM, DeepSpeed-MII,
LightLLM, LMDeploy, Modular MAX (processor only) and Aphrodite (now called Sonar) inside WSL.

Written but not run live on this PC: KTransformers (needs a Mixture-of-Experts model and an AVX-512 processor), TabbyAPI with ExLlamaV2/V3 (needs an EXL model),
Text Generation Inference and LoRAX (Linux source builds, no pip package). Strata, Speedy and PolyStrata are Strata-family engines for very large models;
Candle and Burn are libraries; Reflex needs a CUDA compiler build; WebLLM runs only in a browser. Each of these shows its plain reason on its page.

Engines that run in WSL live in `~/hub_engines/<id>/venv`; Windows ones in `AI_Engines\venvs\<id>`. Tests: `python tools\test_serve_specs.py`, `tools\test_start_buttons.py`, `tools\test_updates.py`.

## Engines are not included

This repository holds only the Hub and its catalog. Each engine keeps its own licence and is downloaded from its own project page.
Read the licence of any engine before you use it in a product.

## Status

Early version. Apple-only engines are not listed yet.

## What is in the window

- Menu bar: File (profiles per model, export/import), View (text size, 10 skins, legend, tooltips), Tools (Auto Mode, Optimize, Check this setup, Start/Stop), Help (About, feedback and support).
- Header: numbered GPUs with VRAM per card, colour legend (tensor, pipeline, both, neither), CUDA/ROCm/oneAPI/Vulkan/MUSA/CANN chips, CPU with P and E cores, memory sticks.
- Memory plan, Why this choice, Performance (estimated vs measured, each saved run improves the estimate).
- MoE tab: only for mixture-of-experts models (grayed out otherwise): experts, shared experts, active size, where each part sits.
- One-click Start/Stop for llama.cpp (including --n-cpu-moe for experts that do not fit).
- Engines are described in `engine_hub/serve_specs.py` (start commands) and `engine_hub/launcher.py` (start, stop, health check, speed test).

Support: support@asp-inc.ca - Feedback: feedback@asp-inc.ca

