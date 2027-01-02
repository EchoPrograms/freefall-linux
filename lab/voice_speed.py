"""Faster ways to make the same sentence with Kokoro. Run with ~/.local/opt/freefall/.venv/bin/python, computer otherwise idle.

The smaller models come from huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX, saved in ~/.cache/ff-latency-research."""
import time
from pathlib import Path
import onnxruntime as ort
from kokoro_onnx import Kokoro
K = Path.home() / ".local/opt/freefall/kokoro"; M = Path.home() / ".cache/ff-latency-research"
T = ["The sky looks blue because air molecules scatter sunlight in all directions.", "About 6 million people live in Denmark."]
for name, path, threads in [("fp32, installed", K / "kokoro-v1.0.onnx", 4), ("fp32", K / "kokoro-v1.0.onnx", 6), ("fp32", K / "kokoro-v1.0.onnx", 8), ("fp32", K / "kokoro-v1.0.onnx", 12),
                            ("fp16", M / "model_fp16.onnx", 8), ("int8", M / "model_quantized.onnx", 4), ("int8", M / "model_quantized.onnx", 8)]:  # q8f16 crashes the runtime.
    o = ort.SessionOptions(); o.intra_op_num_threads = threads
    try:
        k = Kokoro.from_session(ort.InferenceSession(path, o, providers=["CPUExecutionProvider"]), str(K / "voices-v1.0.bin"))
        k.create("Ready.", voice="am_michael")
        out = []
        for t in T:
            r = []
            for _ in range(5):
                s = time.perf_counter(); x, _sr = k.create(t, voice="am_michael", speed=1.3, lang="en-us"); r.append(time.perf_counter() - s)
            out.append(f"{sorted(r)[2] * 1000:.0f} ms for {len(x) / 24000:.1f} s")
        print(f"{name:16} {threads:2} threads", *out, sep="  ", flush=True)
    except Exception as e:
        print(name, threads, "failed", repr(e)[:150], flush=True)
