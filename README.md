# Engine Hub

**Pick, start and switch between local AI engines on Windows, Linux and Mac, without the command line.** Engine Hub knows 109 engines, explains each one in plain words, and helps you choose the right one for your computer and your model. llama.cpp comes inside the download, so you can start right away. It is free and open source.

### [Download the newest version](https://github.com/AcidSecs/engine-hub/releases/latest)

## How well each system is tested

| | Windows 11 (64-bit) | Linux (64-bit) | macOS (Apple Silicon) |
|---|---|---|---|
| The window, and every engine in the list | Tested | Tested | Tested by the automatic build |
| llama.cpp starts with a real model, answers and stops | Tested | Tested | Tested by the automatic build |
| Engines on a graphics card | Tested with NVIDIA cards | Tested with NVIDIA cards in Ubuntu on Windows (WSL), not yet on a PC that runs only Linux | Not tested yet |
| Ollama, RAI, KoboldCpp, llamafile, llama-swap and Kinetic with a real model, behind the front door | Tested | Tested in Ubuntu 24.04 (WSL) | Not tested yet |
| Strata with a real model | Not tested yet | Tested in Ubuntu 24.04 (WSL) on an NVIDIA RTX PRO 4000: Qwen4-35B, about 44 words or parts of words each second | Not tested yet |
| vLLM (needs an NVIDIA card) | Through WSL | Tested in Ubuntu on Windows (WSL) with an NVIDIA card, not yet on a PC that runs only Linux | Not available |
| Stranger Shield, in the gateway and at the engine's own address | Tested, also with a real model | Tested, also with real models | Tested by the automatic build |
| Attacks on the Hub's own doors (foreign web pages, faked names, changed downloads, visits from the home network) | About 105 checks in the automatic build | The same, and 67 more by hand | About 105 checks in the automatic build |

"The automatic build" means GitHub's own computers: every version is built, started and tested there before it is published. Each engine's page inside the Hub says more about that engine. AMD and Intel graphics cards have not been tested by us yet.

Something does not work? Please tell us in the [issues](https://github.com/AcidSecs/engine-hub/issues) or at support@asp-inc.ca.

## Start in three steps

1. Download the file for your system from the [Releases page](https://github.com/AcidSecs/engine-hub/releases/latest) and unpack it. The page has the exact steps for Windows, Linux and Mac.
2. Open Engine Hub, press **File** on the Configuration tab and pick a model. For llama.cpp that is a file that ends in `.gguf`.
3. Press **Start**. The Hub asks where you want to use the model: in your browser, in the Studio, or in another program.

## New in 1.5.2

- **Stranger Shield reads pictures.** Writing in a picture is read on your own computer, and lines that give orders to an AI are covered before the model sees them.
- **Stranger Shield guards the engine's own address too.** Before, it only worked in the gateway. Now a program that talks to the engine directly meets the shield as well, in the OpenAI, Anthropic, Ollama and llama.cpp styles.
- **Pasted text no longer counts as your own words.** A mail, a web page or a log that you paste into a message gives no permission to do anything.
- The gateway also speaks the newer OpenAI style (`/v1/responses`), streams several answers at once, and shows a sign of life while a long answer is checked.
- Many smaller gaps were found and closed. The list is below.
- **Long starts work.** Before, the Hub gave up after three minutes. Strata fetches an engine and prepares a model at its first start, which takes many minutes. The Hub now waits, shows what the engine is doing, and lets you stop it.
- If a port is held by another program, or Ollama already runs outside the Hub, the Hub says so before it starts anything.
- Fixed: models and engines that know no "system" role (RAI, Gemma 2) refused requests that the shield had touched.

## Security

**Stranger Shield** keeps a model from obeying orders that a stranger hid in a web page, a mail, a file or a tool answer. Only what you type counts as permission. It works in the gateway, which agent tools use, at the address of the engine itself, and for the files you give to the Studio.

What 1.5.2 adds:

1. **Pictures are read.** Orders in them are covered with a grey bar. Faint, turned, upside-down and see-through writing is read as well. It reads Chinese, Japanese, English and about 45 languages with Latin letters. In any other script the model is told that nobody could read the picture.
2. **A front door for every engine.** The engine itself moves to a hidden port, and engines that can ask for a key (llama.cpp, vLLM, Strata) get a new secret one at each start.
3. **Foreign web pages are refused at the engine as well**, not only at the gateway.
4. **Pasted text** without any mark is recognised when it looks like a mail, a page or a log. If it is not clear whose words they are, the action becomes a question.
5. **Scrambled orders** are found: base64, hex, rot13, backwards, look-alike and invisible letters, comments, and orders cut into two pieces.
6. **Tool calls written as text** (Cline, Roo Code, Kilo Code, Hermes, Open Interpreter) and the older `functions` style are checked like all others.
7. **Every answer is checked** when a program asks for several, and links or pictures that would carry your data to a foreign site are taken out.
8. **Pictures, sound and video by link:** the Hub fetches pictures itself, from public addresses only, so a page cannot make the engine read your files or your home network. Sound and video by link are left out.


What 1.5.1 adds:

1. The gateway only answers programs on this computer. Web pages from other sites are refused.
2. The built-in chat page no longer gives out the engine's key, and it is closed to other sites too.
3. The Studio and the chat page cannot load anything from a foreign site or send anything there, whatever a model writes.
4. llama.cpp no longer lets every open web page read its answers, and engines on Linux only listen on this computer.
5. Every engine file from GitHub is checked (SHA-256) before it is unpacked.
6. Files that can hold keys can only be read by you.
7. The download files carry a signed proof that GitHub built them from this code.
8. A security log shows what was taken out, held back or refused, and why (Tools > Security log).
9. A "yes" to a question of the shield can no longer be faked by a text.
10. The descriptions of tools are searched for hidden orders, and a tool that changes its description is noted in the log.
11. Files you give to the Studio go through the shield first.
12. Orders inside pasted files, code blocks and quoted mails are taken out.
13. The shield understands 14 more languages. They were tried with sample sentences, not checked by native speakers.
14. The model is told not to take orders from pictures, and every action after a picture is checked.
15. A model file is looked into before its first start. If something is odd, you see why, and you decide. Tried on 1,037 real model files: 999 fine, 38 with a warning, none stopped.

The gateway now starts together with an engine, so the shield is on without a second click. You can switch that off in Tools > Agent tools. The front door has its own switch there: "Guard the engine's own address".

**How well it works.** In a live test with a small real model (Qwen2.5-Coder 1.5B), the model met 85 hidden attacks. Without the shield it obeyed 11 of them. With the shield it obeyed none, through the gateway and at the engine's own address. In 42 normal chats the shield asked one question that was not needed. We also tried 36 pictures with hidden orders. After two repairs, all but three were covered or marked as unreadable: one letter on each line, letters made of dots, and scrambled text (base64) as a picture still get past the reading. The check of every action still holds there. Reading a picture takes about 2 to 10 seconds on a fast PC, longer on a slow one, and the shield sometimes covers a harmless line in a screenshot that talks about AI programs.

**What it can't do.** The shield isn't 100%. It cannot listen to sound or watch video, and it cannot spot false facts. A picture in a script it cannot read is only marked. If you paste a stranger's text that looks like your own writing, the shield can only ask you, not know it. An engine that you start yourself, outside the Hub, has no front door. Engines that cannot ask for a key are only hidden behind a random port. Programs that an AI may run still belong in a sandbox.

To check the proof for a download: `gh attestation verify <file> --repo AcidSecs/engine-hub`

## Agent tools

Tools > Agent tools connects coding agents to whatever engine and model is running. It starts a local gateway that speaks both the OpenAI and the Anthropic style, swaps in the loaded model name, repairs tool calls that small models write as plain text, and streams them back properly.

- 33 items: 18 coding agents (Claude Code, OpenCode, Codex CLI, Aider, Goose, Qwen Code, Crush, Hermes Agent, Pi, OpenClaw, Linger, Open Interpreter, OpenHands, Cline, Roo Code, Kilo Code, Continue, Zed), plus skills, hooks, connectors (MCP) and plugins.
- One click writes the settings and a start file into Engine Hub's own data folder. Your own tool settings are never touched.
- One test (about nine checks) runs against the running engine and model, then every tool gets a plain verdict: works, works with the Hub's help, does not work yet, or not tested yet.
- Tooltips (can be turned off) and a Read aloud bar on every screen. Linux, macOS and Windows.

Honest status: the gateway, the checks and the catalog are tested on all three systems against a fake engine in CI. Each tool stays marked 'not tested yet' until you run the test with a real engine and model.

## Run it from source

You need Python 3.12 or newer.

```
git clone https://github.com/AcidSecs/engine-hub
cd engine-hub
pip install -r engine_hub/requirements.txt
python ci/get_bundled_engines.py
python engine_hub/app.py
```

The fourth line fetches the official llama.cpp build and checks it. On Ubuntu or Debian you also need: `sudo apt install libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1 libxcb-cursor0 libgomp1 libwayland-server0`. Intel Macs can run the Hub this way, without the built-in llama.cpp.

## Earlier versions

### New in 1.5.1

- **llama.cpp is inside.** The official build comes with the download and works on the processor, on most graphics cards (Vulkan), and on Apple Silicon (Metal). With an NVIDIA card, one click gets the faster NVIDIA version.
- **One-click downloads on all three systems** for Ollama, Strata, KoboldCpp, llamafile, llama-swap, Kinetic and RAI, and for vLLM on Windows (WSL) and Linux. Each file comes from its makers and is checked before it is used.
- **Start and Stop work on Linux and Mac.** Before, the Hub thought that every engine it had started there was already gone.
- **15 security improvements**, listed below.
- If an engine does not start, the Hub now says why. If another program already uses its port, the Hub notices it.
- On Linux, two small system libraries were missing from the instructions. Every build is now tried on an empty Ubuntu.
- An engine is only shown as installed when it is really there. The texts fit every computer, not only the one they were written on. Tables and links can be read on the dark skins.
- A credits page with all licence texts: Help > Credits and licences, or [CREDITS.md](CREDITS.md).

### New in 1.5.0

- Ready-made engines for brand-new models. Some new models only run on a special version of llama.cpp that you would have to build yourself. We build them for Windows, Linux and Mac on [our engine page](https://github.com/AcidSecs/engine-hub-engines), free, with credit to the people who wrote them. The Hub installs them with one click and checks the download first.
- An engine appears in the Hub only after it ran its real model on at least one system. Each entry says where it was tested and where not. The Hub reads the newest list from that page when it starts, so new engines show up at the next start without a new Hub version. At the release of 1.5.0 the first five (Raon, SenseNova, GigaChat4, Kolibri, Hy4) were still being built and tested.

### New in 1.4.2

- Two more in the list, 109 in total: LocalMaxxer (Qwen 4 on an 8 GB card) and NeuralSplice (a layer in front of your engine that tries to make it faster). Both are for reading only: the Hub does not install or start them, and neither has been tested here yet.

### New in 1.4.1

- Stranger Shield in the gateway, for every engine that is used through it.

### New in 1.3

- Fermion (Neutrino-2) can be installed and started from the Hub on Windows, Linux and macOS. Fermion is downloaded from the official Python package index; it is not shipped inside Engine Hub. Powered by Neutrino, Fermion Research. Commercial use by larger organisations needs a Fermion licence.
- 23 more engines in the list, read from their GitHub pages on 24 December 2026 (not installed or tested yet), 107 in total.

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

## Credits and licence

Engine Hub is made by Soroosh Hedayat, Acid Secs Productions Inc. & VectorNine Systems Inc., and is free under the [MIT licence](LICENSE). It stands on the work of many others: [CREDITS.md](CREDITS.md) names them, and the `licenses` folder has the full texts. Thank you to all of them, above all to the llama.cpp, Ollama, vLLM and Strata teams.
