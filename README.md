

## New in 1.5.0

- Ready-made engines for brand-new models. Some new models only run on a special version of llama.cpp that you would have to build yourself. We build them for Windows, Linux and Mac on [our engine page](https://github.com/AcidSecs/engine-hub-engines), free, with credit to the people who wrote them. The Hub installs them with one click and checks the download first.
- An engine appears in the Hub only after it ran its real model on at least one system. Each entry says where it was tested and where not. The Hub reads the newest list from that page when it starts, so new engines show up at the next start without a new Hub version. At the release of 1.5.0 the first five (Raon, SenseNova, GigaChat4, Kolibri, Hy4) were still being built and tested.

## New in 1.4.2

- Two more in the list, 109 in total: LocalMaxxer (Qwen 4 on an 8 GB card) and NeuralSplice (a layer in front of your engine that tries to make it faster). Both are for reading only: the Hub does not install or start them, and neither has been tested here yet.

## New in 1.3

- Fermion (Neutrino-2) can be installed and started from the Hub on Windows, Linux and macOS. Fermion is downloaded from the official Python package index; it is not shipped inside Engine Hub. Powered by Neutrino, Fermion Research. Commercial use by larger organisations needs a Fermion licence.
- 23 more engines in the list, read from their GitHub pages on 24 December 2026 (not installed or tested yet), 107 in total.

## Agent tools (new in 1.2)

Tools > Agent tools connects coding agents to whatever engine and model is running. It starts a local gateway that speaks both the OpenAI and the Anthropic style, swaps in the loaded model name, repairs tool calls that small models write as plain text, and streams them back properly.

Stranger Shield (on by default, switch in the same window) keeps any model from obeying orders that a stranger hid in a web page, a mail or a tool answer. Hidden orders are taken out before the model reads them. When the model then wants to send, delete, save or run something the person did not ask for, the person gets a question in the chat and can answer yes. It works for every engine that is used through the gateway. It is not 100%, and programs an AI may run still belong in a sandbox.

- 33 items: 18 coding agents (Claude Code, OpenCode, Codex CLI, Aider, Goose, Qwen Code, Crush, Hermes Agent, Pi, OpenClaw, Linger, Open Interpreter, OpenHands, Cline, Roo Code, Kilo Code, Continue, Zed), plus skills, hooks, connectors (MCP) and plugins.
- One click writes the settings and a start file into Engine Hub's own data folder. Your own tool settings are never touched.
- One test (about nine checks) runs against the running engine and model, then every tool gets a plain verdict: works, works with the Hub's help, does not work yet, or not tested yet.
- Tooltips (can be turned off) and a Read aloud bar on every screen. Linux, macOS and Windows.

Honest status: the gateway, the checks and the catalog are tested on all three systems against a fake engine in CI. Each tool stays marked 'not tested yet' until you run the test with a real engine and model.

## Roadmap (25 ideas)

1. Model benchmark on your own hardware, saved per model
2. One-click best settings per model and GPU
3. Side-by-side engine speed race
4. Auto-pick the fastest engine for a model
5. Disk space planner for model downloads
6. Model downloader with resume and checksum
7. Multi-GPU split advisor
8. Context length vs memory calculator
9. Quantization advisor (BF16, Q8, Q6, Q5, Q4)
10. Crash log reader that explains failures in plain words
11. Health dashboard (temps, VRAM, power)
12. Scheduled engine start and stop
13. Remote control from phone over your own network
14. Shared model library across engines (no duplicate copies)
15. Prompt and chat history search
16. Compare two models on the same prompts
17. Tool-call success score per model
18. Export a ready-made config for every agent tool
19. LoRA and adapter manager
20. Speculative decoding helper
21. Offline mode check (proves nothing leaves the machine)
22. Profiles (work, game, night quiet)
23. Plugin system for community engines
24. Auto-update of engines with rollback
25. Voice control and spoken status
