# Credits

Engine Hub is made by Soroosh Hedayat, Acid Secs Productions Inc. & VectorNine Systems Inc., and is free under the MIT licence. It stands on the work of the people below. Thank you!

The full licence texts are in the `licenses` folder, in this repository and in every download.

## Inside the Engine Hub download

| Part | Made by | Licence | What it does here |
|---|---|---|---|
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | Georgi Gerganov and the ggml authors | MIT | The engine that works right away. It is the official build, unchanged |
| Parts inside llama.cpp | cpp-httplib (Yuji Hirose), JSON for Modern C++ (Niels Lohmann), shaderc (Google), xxHash (Yann Collet), wuffs, miniaudio (David Reid), subprocess.h (Neil Henning), LLVM OpenMP | MIT, Apache 2.0, BSD, public domain | See `licenses/llama.cpp.txt` |
| [Python](https://www.python.org) | Python Software Foundation | PSF licence | The language the Hub is written in |
| [Qt and PySide6](https://doc.qt.io/qtforpython-6/) | The Qt Company and the Qt Project | LGPL 3 | The window. Used unchanged, as separate files that you may replace with your own build. [Source code](https://download.qt.io/official_releases/QtForPython/) |
| [Qt WebEngine](https://doc.qt.io/qt-6/qtwebengine-licensing.html) | The Qt Company, the Chromium authors | LGPL 3, BSD and others | The Studio window |
| [PyInstaller](https://pyinstaller.org) | The PyInstaller team | GPL 2 with an exception for the programs it packs | Packs the Hub into one folder |
| [three.js](https://threejs.org) | The three.js authors | MIT | The 3D view in the Studio |
| [Fira Sans](https://github.com/mozilla/Fira) | Mozilla, Carrois, Edenspiekermann | SIL Open Font License | The letters |
| [PP-OCRv6](https://github.com/PaddlePaddle/PaddleOCR) | The PaddleOCR authors (PaddlePaddle), converted by [RapidOCR](https://github.com/RapidAI/RapidOCR) | Apache 2.0 | The two small models that read the writing in pictures for Stranger Shield |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) | Microsoft and contributors | MIT | Runs these two models on your processor |
| [NumPy](https://github.com/numpy/numpy) | The NumPy developers | BSD | Arithmetic for the pictures |
| [Pillow](https://github.com/python-pillow/Pillow) | Jeffrey A. Clark and contributors, Secret Labs, Fredrik Lundh | MIT-CMU | Opens and saves pictures |
| [zstandard](https://github.com/indygreg/python-zstandard) | Gregory Szorc | BSD | Unpacks downloads on Linux |
| [pywin32](https://github.com/mhammond/pywin32) | Mark Hammond and others | PSF licence | The taskbar button on Windows |

## Fetched by the Hub when you press Download

These are not inside the download, because each one is far bigger than the Hub itself. The Hub gets the official files from their makers and checks them first.

| Engine | Made by | Licence |
|---|---|---|
| [Ollama](https://github.com/ollama/ollama) | Ollama | MIT |
| [vLLM](https://github.com/vllm-project/vllm) | The vLLM team | Apache 2.0 |
| [Strata](https://github.com/Niko1221/Strata) | Niko1221 and the Strata contributors | MIT |
| [KoboldCpp](https://github.com/LostRuins/koboldcpp) | Concedo (LostRuins) | AGPL 3 |
| [llamafile](https://github.com/mozilla-ai/llamafile) | Mozilla | Apache 2.0, parts MIT |
| [llama-swap](https://github.com/mostlygeek/llama-swap) | mostlygeek | MIT |
| [Kinetic](https://github.com/Veloresearch/kinetic) | Velocity | Apache 2.0 |
| [RAI](https://github.com/Classevelabs/rai) | Classevelabs | Apache 2.0 |
| [uv](https://github.com/astral-sh/uv) | Astral | Apache 2.0 or MIT |

The engine for NVIDIA cards needs NVIDIA's own CUDA files. They come from the llama.cpp release page and stay under NVIDIA's licence.

Every other engine in the list belongs to its own project. Its entry in the Hub links to the project's page.

Engine Hub is not made, tested or approved by any of these projects. If something does not work in the Hub, please report it [here](https://github.com/AcidSecs/engine-hub/issues), not to them.
