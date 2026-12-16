# Engine Hub

A tray program for Windows, Linux and macOS, for people who run AI models on their own computer.
It lists more than 50 local inference engines (llama.cpp, vLLM, Ollama, Strata, KoboldCpp and many more),
explains each one in plain words (how it works, why it exists, what it is best for, when to use it),
and lets you pick the active engine with a simple radio-style list.

## Download

Get the file for your computer from the [latest release](https://github.com/AcidSecs/engine-hub/releases/latest). Nothing else needs to be installed first, Python is included.

| System | File | How to start it |
|---|---|---|
| Windows 11 (64-bit) | [EngineHub-Windows-x64.zip](https://github.com/AcidSecs/engine-hub/releases/latest/download/EngineHub-Windows-x64.zip) | Unzip, open the folder, double-click `EngineHub.exe`. If Windows says "Windows protected your PC", click More info, then Run anyway (not code-signed yet). |
| Linux (64-bit, Ubuntu 22.04 or newer, or any Linux with glibc 2.35 or newer) | [EngineHub-Linux-x64.tar.gz](https://github.com/AcidSecs/engine-hub/releases/latest/download/EngineHub-Linux-x64.tar.gz) | `tar -xzf EngineHub-Linux-x64.tar.gz` then `./EngineHub/EngineHub`. On Ubuntu or Debian first: `sudo apt install libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1 libxcb-cursor0` |
| macOS (Apple Silicon) | [EngineHub-macOS-AppleSilicon.zip](https://github.com/AcidSecs/engine-hub/releases/latest/download/EngineHub-macOS-AppleSilicon.zip) | Unzip, right-click `EngineHub.app`, choose Open, then Open again (not code-signed yet). If macOS still refuses: `xattr -dr com.apple.quarantine EngineHub.app` |

Intel Macs and older Linux systems: run it from source, see Install below. The release page also has `SHA256SUMS.txt` with a checksum for each file.

How well each system is tested: Windows is tested live with real models. Linux was tested in Ubuntu on Windows (WSL). On macOS only the automatic build test has run so far (the window builds and every engine can be selected), so please report anything odd as an issue.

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

## Install from source

Only needed if you do not use the download above. Needs Python 3.12 on Windows 11, Linux or macOS. The window looks the same on all three (Linux and macOS use the bundled Fira Sans font).

**Linux and macOS:** run `./run_linux_mac.sh`. The first run makes a private Python folder and installs PySide6. On Linux, engines that were "WSL" engines on Windows run directly in your own shell. Windows-only install methods (Visual Studio builds, winget) are not offered yet on Linux and macOS.

**Windows:**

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
ONNX Runtime GenAI, Transformers.js (Node), LitGPT, AirLLM, RAI, Kinetic, ExLlamaV3 and TabbyAPI (all on Windows); vLLM, SGLang,
TensorRT-LLM, DeepSpeed-MII, LightLLM, LMDeploy, Modular MAX (processor only), Aphrodite (now called Sonar), Candle (processor, in WSL)
and Text Generation Inference (processor, in Docker inside WSL).

Written but not run live on this PC: ExLlamaV2 (no EXL2 model on hand), KTransformers (its AVX2 build installs, but it needs a Mixture-of-Experts GGUF it can convert),
LoRAX (Linux image needs a graphics card in Docker). Strata, Speedy and PolyStrata are Strata-family engines for very large models;
Burn is a library; Reflex needs a CUDA compiler build; WebLLM runs only in a browser. Each of these shows its plain reason on its page.

## Studio: chat, code and 3D

The **Studio** button (also Tools > Open Studio, Ctrl+Shift+S, or the tray menu) opens a window with four tabs:
**Chat** (talk to the running engine, attach files, documents and images, read answers aloud), **Code** (the model writes code and saves it to a file),
**3D** (view glb, gltf, obj, stl, ply models and simple scenes the model writes; three.js is bundled) and **Folders**.
The model can only read or write folders you add yourself in the Folders tab (read-only or read and write). Overwritten files are copied to an undo folder first, and nothing is deleted.
The default save folder is `B:\B Drive\Engine_Hub_Studio_Files`.

Two switches sit under the buttons in the main window:
- **Model Lab Recursive Learning:** *Use with Engine Hub* or *Do not use with Engine Hub*.
- **ComfyUI:** *No ComfyUI*, *Automated ComfyUI* or *Regular ComfyUI*. The Hub only stops a ComfyUI it started itself. Starting takes a few minutes.

## Status

Early version (1.0). Apple-only engines are not listed yet. Found a problem or want an engine added? Open an issue on this page.

## What is in the window

- Menu bar: File (profiles per model, export/import), View (text size, 10 skins, legend, tooltips), Tools (Auto Mode, Optimize, Check this setup, Start/Stop), Help (About, feedback and support).
- Header: numbered GPUs with VRAM per card, colour legend (tensor, pipeline, both, neither), CUDA/ROCm/oneAPI/Vulkan/MUSA/CANN chips, CPU with P and E cores, memory sticks.
- Memory plan, Why this choice, Performance (estimated vs measured, each saved run improves the estimate).
- MoE tab: only for mixture-of-experts models (grayed out otherwise): experts, shared experts, active size, where each part sits.
- One-click Start/Stop for llama.cpp (including --n-cpu-moe for experts that do not fit).
- Engines are described in `engine_hub/serve_specs.py` (start commands) and `engine_hub/launcher.py` (start, stop, health check, speed test).

Support: support@asp-inc.ca - Feedback: feedback@asp-inc.ca

