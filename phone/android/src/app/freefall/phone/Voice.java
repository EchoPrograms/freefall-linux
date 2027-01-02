package app.freefall.phone;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;

import java.util.ArrayList;
import java.util.List;

/** Speech on the phone itself, for when there is no laptop: Android recognises and reads aloud. Main thread only. */
final class Voice {
    interface Listener {
        /** What is heard so far; final: a finished request, or "" for nothing after all. */
        void heard(String text, boolean done);
        void failed(String sentence);
        void voiceChanged();
    }

    private final Context context;
    private final Listener listener;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable listen = this::listen;
    private SpeechRecognizer recognizer;
    private boolean onDevice;
    private boolean on;

    private TextToSpeech tts;
    private boolean ttsReady, told; // told: that there is none
    private final List<String> waiting = new ArrayList<>(); // until the engine is there
    private int pending, utterance, speed = 100;
    private int spoken; // how much of the current answer has gone to the engine

    Voice(Context context, Listener listener) {
        this.context = context;
        this.listener = listener;
    }

    boolean on() { return on; }
    boolean speaking() { return pending > 0; }

    /** The caller holds RECORD_AUDIO. */
    void start() {
        onDevice = SpeechRecognizer.isOnDeviceRecognitionAvailable(context);
        if (!onDevice && !SpeechRecognizer.isRecognitionAvailable(context)) {
            listener.failed(context.getString(R.string.no_recognizer));
            return;
        }
        on = true;
        listen();
        listener.voiceChanged();
    }

    void stop() {
        if (!on) return;
        on = false;
        deaf();
        listener.heard("", true);
        listener.voiceChanged();
    }

    /** A new recogniser each time: a cancelled one still calls back and is often busy. */
    private void deaf() {
        main.removeCallbacks(listen);
        SpeechRecognizer r = recognizer;
        recognizer = null;
        if (r != null) r.destroy();
    }

    private void listen() {
        deaf();
        if (!on || speaking()) return; // never while it speaks, it would hear itself
        SpeechRecognizer r = recognizer = onDevice ? SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
                : SpeechRecognizer.createSpeechRecognizer(context);
        r.setRecognitionListener(new RecognitionListener() {
            private String words(Bundle b) {
                List<String> all = b.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                return all == null || all.isEmpty() ? "" : all.get(0).trim();
            }
            @Override public void onPartialResults(Bundle b) {
                if (r == recognizer && !words(b).isEmpty()) listener.heard(words(b), false);
            }
            @Override public void onResults(Bundle b) {
                if (r != recognizer) return;
                again();
                listener.heard(words(b), true);
            }
            @Override public void onError(int error) {
                if (r != recognizer) return;
                listener.heard("", true);
                if (error == SpeechRecognizer.ERROR_NO_MATCH || error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT) again();
                else if (onDevice && (error == SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED || error == SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE)
                        && SpeechRecognizer.isRecognitionAvailable(context)) {
                    onDevice = false; // the phone's own lacks the language: the default one may have it
                    again();
                } else {
                    Voice.this.stop();
                    listener.failed(context.getString(R.string.recognizer_failed, error));
                }
            }
            @Override public void onReadyForSpeech(Bundle b) {}
            @Override public void onBeginningOfSpeech() {}
            @Override public void onRmsChanged(float db) {}
            @Override public void onBufferReceived(byte[] buffer) {}
            @Override public void onEndOfSpeech() {}
            @Override public void onEvent(int type, Bundle b) {}
        });
        r.startListening(new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true));
    }

    private void again() {
        main.removeCallbacks(listen);
        main.postDelayed(listen, 150);
    }

    /** The answer so far: every sentence that is complete goes to the engine. */
    void answer(String text, boolean done, int percent) {
        if (spoken > text.length()) spoken = 0;
        int end = done ? text.length() : Local.sentenceEnd(text, spoken);
        if (end > spoken) say(text.substring(spoken, end), percent);
        spoken = done ? 0 : end;
    }

    void say(String text, int percent) {
        text = Local.speakable(text);
        if (text.isEmpty()) return;
        speed = percent;
        if (tts == null) {
            tts = new TextToSpeech(context, status -> main.post(() -> ready(status == TextToSpeech.SUCCESS)));
            tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                @Override public void onStart(String id) {}
                @Override public void onDone(String id) { main.post(() -> spokenOne(id)); }
                @Deprecated @Override public void onError(String id) { main.post(() -> spokenOne(id)); }
            });
        }
        pending++;
        if (pending == 1) deaf();
        if (ttsReady) engine(text);
        else waiting.add(text);
    }

    private void engine(String text) {
        tts.setSpeechRate(speed / 100f);
        // the engine refuses very long texts
        if (text.length() > TextToSpeech.getMaxSpeechInputLength()) text = text.substring(0, TextToSpeech.getMaxSpeechInputLength());
        if (tts.speak(text, TextToSpeech.QUEUE_ADD, null, String.valueOf(utterance)) != TextToSpeech.SUCCESS)
            spokenOne(String.valueOf(utterance));
    }

    private void ready(boolean ok) {
        if (tts == null) return;
        if (!ok) {
            tts.shutdown();
            tts = null;
            waiting.clear();
            pending = 0;
            if (!told) listener.failed(context.getString(R.string.no_tts));
            told = true;
            spokenOne(String.valueOf(utterance));
            return;
        }
        ttsReady = true;
        for (String text : List.copyOf(waiting)) engine(text);
        waiting.clear();
    }

    /** id: the generation, so that what hush() stopped does not count. */
    private void spokenOne(String id) {
        if (!id.equals(String.valueOf(utterance))) return;
        if (pending > 0) pending--;
        if (pending > 0) return;
        if (on) again();
        listener.voiceChanged();
    }

    void hush() {
        spoken = 0;
        utterance++;
        waiting.clear();
        if (tts != null && ttsReady) tts.stop();
        if (pending == 0) return;
        pending = 0;
        if (on) again();
    }
}
