package app.freefall.phone;

import android.content.Context;
import android.media.*;
import android.media.audiofx.AcousticEchoCanceler;
import android.media.audiofx.NoiseSuppressor;

import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.ObjIntConsumer;

/** The microphone (main thread) and the speech (any thread). */
final class Sound {
    private final AudioManager manager;
    private final Runnable speakingChanged;
    private final BlockingQueue<byte[]> queue = new LinkedBlockingQueue<>(4096);
    private AtomicBoolean mic;
    private volatile boolean communication;
    volatile boolean speaking;
    private volatile boolean taken; // by a phone call, or by whoever else wants to be heard alone

    // guarded by this
    private AudioTrack track;
    private boolean trackCommunication;
    private int generation, written;

    private final AudioDeviceCallback devices = new AudioDeviceCallback() {
        @Override public void onAudioDevicesAdded(AudioDeviceInfo[] added) { if (communication) route(); }
        @Override public void onAudioDevicesRemoved(AudioDeviceInfo[] removed) { if (communication) route(); }
    };

    Sound(Context context, Runnable speakingChanged) {
        manager = context.getSystemService(AudioManager.class);
        this.speakingChanged = speakingChanged;
        manager.registerAudioDeviceCallback(devices, null);
        Thread t = new Thread(this::playLoop, "speech");
        t.setDaemon(true);
        t.start();
    }

    boolean recording() { return mic != null; }

    /**
     * The caller holds RECORD_AUDIO. False if the microphone cannot be opened.
     * talks: as in a call, without what the loudspeaker plays. Else the music and headsets of other apps stay as they are.
     */
    boolean startMic(boolean talks, ObjIntConsumer<byte[]> sink, Runnable failed) {
        stopMic();
        AudioRecord record;
        try {
            int min = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
            if (talks) {
                communication = true;
                manager.setMode(AudioManager.MODE_IN_COMMUNICATION);
                route();
            }
            record = new AudioRecord(talks ? MediaRecorder.AudioSource.VOICE_COMMUNICATION : MediaRecorder.AudioSource.VOICE_RECOGNITION, 16000,
                    AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, Math.max(min, 5120));
            if (record.getState() != AudioRecord.STATE_INITIALIZED) {
                record.release();
                restore();
                return false;
            }
            record.startRecording();
        } catch (RuntimeException e) {
            restore();
            return false;
        }
        AtomicBoolean on = mic = new AtomicBoolean(true);
        new Thread(() -> {
            AcousticEchoCanceler echo = null;
            NoiseSuppressor noise = null;
            try {
                if (AcousticEchoCanceler.isAvailable()) echo = AcousticEchoCanceler.create(record.getAudioSessionId());
                if (NoiseSuppressor.isAvailable()) noise = NoiseSuppressor.create(record.getAudioSessionId());
                if (echo != null) echo.setEnabled(true);
                if (noise != null) noise.setEnabled(true);
                byte[] frame = new byte[1280]; // 40 ms
                while (on.get()) {
                    int n = record.read(frame, 0, frame.length);
                    if (n <= 0) break;
                    if (on.get()) sink.accept(frame, n);
                }
            } catch (RuntimeException ignored) {
                // reported below
            } finally {
                if (echo != null) echo.release();
                if (noise != null) noise.release();
                record.release();
                if (on.get()) failed.run();
            }
        }, "microphone").start();
        return true;
    }

    void stopMic() {
        if (mic == null) return;
        mic.set(false);
        mic = null;
        restore();
    }

    private void restore() {
        communication = false;
        manager.clearCommunicationDevice();
        manager.setMode(AudioManager.MODE_NORMAL);
    }

    /** A headset if there is one, else the loudspeaker. */
    private void route() {
        AudioDeviceInfo best = null;
        int rank = 0;
        for (AudioDeviceInfo d : manager.getAvailableCommunicationDevices()) {
            int t = d.getType();
            int r = t == AudioDeviceInfo.TYPE_BLUETOOTH_SCO || t == AudioDeviceInfo.TYPE_BLE_HEADSET ? 3
                    : t == AudioDeviceInfo.TYPE_WIRED_HEADSET || t == AudioDeviceInfo.TYPE_WIRED_HEADPHONES
                    || t == AudioDeviceInfo.TYPE_USB_HEADSET ? 2
                    : t == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER ? 1 : 0;
            if (r > rank) {
                best = d;
                rank = r;
            }
        }
        try {
            if (best != null) manager.setCommunicationDevice(best);
        } catch (RuntimeException ignored) {
            // it went away just now
        }
    }

    void play(byte[] pcm) { queue.offer(pcm); }

    synchronized void hush() {
        generation++;
        queue.clear();
        written = 0;
        if (track != null) {
            track.pause();
            track.flush();
            track.play();
        }
    }

    private static AudioAttributes attributes(boolean call) {
        return new AudioAttributes.Builder()
                .setUsage(call ? AudioAttributes.USAGE_VOICE_COMMUNICATION : AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build();
    }

    private synchronized AudioTrack track() {
        if (track != null && trackCommunication != communication) {
            track.release();
            track = null;
        }
        if (track == null) {
            trackCommunication = communication;
            track = new AudioTrack.Builder()
                    .setAudioAttributes(attributes(trackCommunication))
                    .setAudioFormat(new AudioFormat.Builder().setSampleRate(24000)
                            .setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                    .setBufferSizeInBytes(Math.max(9600, AudioTrack.getMinBufferSize(24000,
                            AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)))
                    .build();
            track.setStartThresholdInFrames(1); // or a short answer stays in the buffer
            track.play();
            written = 0;
        }
        return track;
    }

    private void playLoop() {
        AudioFocusRequest focus = null;
        long last = 0;
        while (true) {
            try {
                byte[] pcm = speaking ? queue.poll(100, TimeUnit.MILLISECONDS) : queue.take();
                if (pcm == null) {
                    boolean played;
                    synchronized (this) { played = track == null || track.getPlaybackHeadPosition() >= written; }
                    if (played || System.currentTimeMillis() - last > 1500) {
                        speaking = false;
                        if (focus != null) manager.abandonAudioFocusRequest(focus);
                        focus = null;
                        speakingChanged.run();
                    }
                    continue;
                }
                int g;
                synchronized (this) { g = generation; }
                if (!speaking) {
                    focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                            .setAudioAttributes(attributes(communication))
                            .setOnAudioFocusChangeListener(c -> taken = c == AudioManager.AUDIOFOCUS_LOSS || c == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT)
                            .build();
                    taken = manager.requestAudioFocus(focus) == AudioManager.AUDIOFOCUS_REQUEST_FAILED;
                    speaking = true;
                    speakingChanged.run();
                }
                // 100 ms at a time, so that hush and a change of route take effect soon
                for (int off = 0; !taken && off + 1 < pcm.length; ) {
                    AudioTrack t = track();
                    synchronized (this) { if (g != generation) break; }
                    int n = t.write(pcm, off, Math.min(4800, pcm.length - off) & ~1);
                    if (n <= 0) break;
                    off += n;
                    synchronized (this) { if (g == generation) written += n / 2; }
                }
                last = System.currentTimeMillis();
            } catch (InterruptedException e) {
                return;
            } catch (RuntimeException e) {
                // a broken track is rebuilt for the next sound
                synchronized (this) {
                    if (track != null) track.release();
                    track = null;
                }
            }
        }
    }
}
