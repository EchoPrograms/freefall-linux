# Third-party parts

This repository holds the VoxLock Python code ([voxlock/](voxlock/NOTICE)), and none of these binaries or models. `install.sh` and `phone/android/sdk.sh` download them from their
publishers, and their licences apply to you.

| Part | Version | Licence | Source |
| --- | --- | --- | --- |
| Freefall (base: package and Python 3.12) | 0.3.2 | MIT | https://github.com/walidboulanouar/freefall |
| freefall-wayland input helper, by Ivan Malison | 0.18.1 | MIT | https://github.com/colonelpanic8/freefall |
| Silero VAD (GGUF) | 6.2 | MIT | https://huggingface.co/handy-computer/silero-vad-v6.2-gguf |
| Parakeet unified en 0.6b (GGUF, Q8_0) | revision 843b1b1 | NVIDIA Open Model License | https://huggingface.co/handy-computer/parakeet-unified-en-0.6b-gguf |
| Kokoro 82M model and voices | model files 1.0 | Apache-2.0 | https://github.com/thewh1teagle/kokoro-onnx |
| VoxLock: code and models | 1.4.0 | Apache-2.0 | https://github.com/arbazsiddiqui/voxlock |
| WeSpeaker voice print (ResNet34-LM, trained on VoxCeleb) | revision 7829dca | code Apache-2.0, model as its publisher states | https://github.com/wenet-e2e/wespeaker |
| kokoro-onnx | 0.7.0 | MIT | https://github.com/thewh1teagle/kokoro-onnx |
| transcribe-cpp, transcribe-cpp-native | 0.6.0 | MIT | https://pypi.org/project/transcribe-cpp/ |
| ONNX Runtime | 1.32.0 | MIT | https://github.com/microsoft/onnxruntime |
| NumPy | 2.5.5 | BSD-3-Clause and others | https://numpy.org |
| phonemizer | 3.6.0 | GPL-3.0-or-later | https://pypi.org/project/phonemizer/ |
| espeakng-loader (carries eSpeak NG) | 0.2.4 | eSpeak NG is GPL-3.0-or-later | https://pypi.org/project/espeakng-loader/ |
| Other Python packages: attrs, cloudpickle, dlinfo, flatbuffers, joblib, ml_dtypes, onnx, packaging, protobuf, typing_extensions | pinned in `install.sh` | MIT, BSD, Apache-2.0 or PSF | https://pypi.org |
| Android SDK platform 36 and build tools 36 (only to build the app) | r02, r36 | Android SDK License | https://developer.android.com/studio/terms |
| aioamazondevices (only if you set up Alexa; the app's `Alexa.java` holds a port of its sign-in and requests) | 18.6.0 | Apache-2.0 | https://pypi.org/project/aioamazondevices/ |

The extracted Freefall AppImage carries further Python packages with their own licences. System packages (GTK,
gtk-layer-shell, grim, wtype, PipeWire, Tesseract and others) come from your distribution.

The MIT licence in [LICENSE](LICENSE) covers the code in this repository, apart from `voxlock/`, which has
[its own](voxlock/LICENSE), and the parts of `phone/android/src/app/freefall/phone/Alexa.java` ported from aioamazondevices
(Copyright 2024 Simone Chemelli and contributors, Apache-2.0, the same text as [voxlock/LICENSE](voxlock/LICENSE)).

## Windows preview

The Windows installer downloads packages into a per-user virtual environment. [Windows dependencies](windows/requirements.txt) cover Pillow imaging, pywin32, UIAutomation, pycaw, PyWinRT media controls, screen-brightness-control, WMI and pyvda. WSL, Python for Windows, Tailscale, provider CLIs and optional FastFlowLM are installed separately. The Linux half uses the same model downloads and licences listed above.
