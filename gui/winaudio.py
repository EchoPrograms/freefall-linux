"""Keep WSLg's PulseAudio defaults intact. Only Freefall talks to this private server."""
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path


def start(launch):
    server = os.environ.get("PULSE_SERVER", "unix:/mnt/wslg/PulseServer")
    if not shutil.which("pulseaudio") or not server.startswith("unix:/") or any(c.isspace() for c in server):
        return None
    runtime = tempfile.TemporaryDirectory(prefix="ff-aec-")
    env = dict(os.environ, PULSE_RUNTIME_PATH=runtime.name)
    env.pop("PULSE_SERVER", None)
    # Never register the private daemon as the desktop's session sound service.
    env["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=" + runtime.name + "/no-bus"
    socket = str(Path(runtime.name) / "native")
    args = ["pulseaudio", "-n", "--daemonize=no", "--disable-shm=yes", "--exit-idle-time=-1", "--use-pid-file=no",
            "-L", f"module-tunnel-sink-new server={server} sink_name=speakers",
            "-L", f"module-tunnel-source-new server={server} source_name=microphone",
            "-L", f"module-native-protocol-unix socket={socket}"]
    try:
        proc = launch(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, log="echo")
    except OSError:
        runtime.cleanup()
        return None
    proc.audio_socket = socket
    proc.filtered = False

    def cleanup():
        proc.wait()
        runtime.cleanup()

    threading.Thread(target=cleanup, daemon=True).start()
    return proc


def wait(proc):
    if proc is None:
        return
    # PulseAudio registers tunnel devices asynchronously after the server starts.
    cmd = ["pactl", "--server=unix:" + proc.audio_socket]
    try:
        for _ in range(40):
            if proc.poll() is not None or proc.filtered:
                return
            if Path(proc.audio_socket).is_socket():
                result = subprocess.run([*cmd, "load-module", "module-echo-cancel",
                                         "source_master=microphone", "sink_master=speakers",
                                         "source_name=ffguide_in", "sink_name=ffguide_out",
                                         "aec_method=webrtc", "channels=1", "rate=48000"],
                                        timeout=1, capture_output=True)
                if result.returncode == 0:
                    proc.filtered = True
                    return
            time.sleep(.05)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if proc.poll() is None:
        proc.terminate()


def route(proc, device):
    if proc and proc.filtered and proc.poll() is None:
        return ["--server=unix:" + proc.audio_socket, "--device=" + device]
    return []  # Missing WebRTC or tunnel modules. Use WSLg directly.
