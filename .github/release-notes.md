Engine Hub picks and switches between local AI engines (llama.cpp, vLLM, Ollama, Strata and 100+ more) and explains each one in plain words. Download the file for your computer below. Nothing needs to be installed first, Python is included.

New in 1.3.1: one engine description reworded. New in 1.3: install and start Fermion (Neutrino-2), downloaded from its official source; it needs an NVIDIA card with 8 GB or more, or an Apple Silicon Mac with macOS 26 or newer. Plus 23 more engines in the list. Fermion has not been started from the Hub with a real model yet.

**Windows 11 (64-bit):** download `EngineHub-Windows-x64.zip`, unzip it, open the folder and double-click `EngineHub.exe`. If Windows says "Windows protected your PC", click More info, then Run anyway. The program is not code-signed yet.

**Linux (64-bit, Ubuntu 22.04 or newer, or any Linux with glibc 2.35 or newer):** download `EngineHub-Linux-x64.tar.gz`, then in a terminal:
`tar -xzf EngineHub-Linux-x64.tar.gz` and `./EngineHub/EngineHub`
On Ubuntu or Debian it needs these system libraries: `sudo apt install libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1 libxcb-cursor0`

**macOS (Apple Silicon, M1 or newer):** download `EngineHub-macOS-AppleSilicon.zip` and unzip it. The first time, right-click `EngineHub.app`, choose Open, then Open again. The app is not code-signed yet. If macOS still refuses, run `xattr -dr com.apple.quarantine EngineHub.app` once. Intel Macs: run it from source (see the README).

`SHA256SUMS.txt` lists the checksum of each file.

How well each system is tested: Windows is tested live with real models. Linux was tested in Ubuntu on Windows (WSL). On macOS only the automatic build test has run so far (the window builds and every engine can be selected), so please report anything odd.
