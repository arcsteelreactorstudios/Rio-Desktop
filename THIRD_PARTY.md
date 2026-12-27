# Things made by others

RioFlow's own code is under the [MIT licence](LICENSE). It builds on the work below, which keeps its own licences.

**In this repository**
- xterm.js (MIT), in `kalibridge/app/dashboard/static/vendor`, with its licence text beside it.
- `data/rio_template_qwen35.jinja` and `data/qwen4_template.jinja` are Qwen's chat templates. The first one is changed.

**Shipped in the installer or downloaded by the app**
- [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT): runs the models.
- Rio-9B, which no longer comes with the app, is a fine-tuned Qwen3.5-9B. See its [model page](https://huggingface.co/howlow3/Rio-9B-GGUF).
- Voice mode: [Supertonic 3](https://huggingface.co/supertone-oss-archive/supertonic-3) speaks and NVIDIA's Parakeet TDT 0.6B v2 listens,
  through sherpa-onnx and ONNX Runtime. Look at the model pages for their terms.
- sherpa-onnx contains [eSpeak NG](https://github.com/espeak-ng/espeak-ng), which is under the GPL, version 3 or later. So the installed program
  as a whole is passed on under the GPL's terms, while RioFlow's own code stays MIT.
- Models from the catalogue have their own licences, shown on their pages.
- KaliBridge downloads Kali Linux and its tools, each under its own licence.
- The Python packages in `requirements.txt`, under MIT, BSD, Apache 2.0 and similar licences.

- RioFlow Companion contains Microsoft's WebView2 SDK (BSD-style licence).

The build puts all of these licence texts into `LICENSES.txt` in the installed folder (`packaging/licences.py`).
