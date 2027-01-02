package app.freefall.phone;

import android.Manifest;
import android.app.*;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.graphics.drawable.Icon;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.List;

/**
 * Keeps the connection, the microphone and the speech going while no screen of the app is visible, and shows the
 * notification that controls them. Android gives a service the microphone only if it was started from a visible app,
 * so it starts with the connection and not with the way out.
 */
public class Background extends Service {
    private static final String CHANNEL = "background", MESSAGES = "messages", SPOKEN = "spoken";
    private static final String MIC = "mic", VOICE = "voice", STOP = "stop", LEAVE = "leave", REPLY = "reply";
    static Background running;

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable post = this::post;
    private Session session;
    private PowerManager.WakeLock awake;
    private boolean alert;
    private String shown = "";
    private NotificationManager manager;
    private final List<Notification.MessagingStyle.Message> messages = new ArrayList<>(); // since the app was last open

    static void start(Context c) { c.startService(new Intent(c, Background.class)); }

    static boolean mayRecord(Context c) {
        return c.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public void onCreate() {
        super.onCreate();
        session = Session.get(this);
        manager = getSystemService(NotificationManager.class);
        channel(CHANNEL, R.string.channel, false, false).setShowBadge(false);
        channel(MESSAGES, R.string.messages, true, true);
        channel(SPOKEN, R.string.messages_spoken, false, true); // a sound would fall into the speech
        manager.createNotificationChannels(channels);
        // else the phone sleeps with its screen off and the laptop takes it for gone
        awake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "freefall:connection");
        awake.setReferenceCounted(false);
    }

    private final List<NotificationChannel> channels = new ArrayList<>();

    private NotificationChannel channel(String id, int name, boolean sound, boolean vibrates) {
        NotificationChannel c = new NotificationChannel(id, getString(name), NotificationManager.IMPORTANCE_HIGH);
        if (!sound) c.setSound(null, null);
        c.enableVibration(vibrates);
        channels.add(c);
        return c;
    }

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        String what = intent == null ? null : intent.getAction();
        if (!session.alive()) end();
        else if (MIC.equals(what)) {
            Runnable failed = () -> Toast.makeText(this, R.string.mic_failed, Toast.LENGTH_LONG).show();
            if (session.sound.recording()) session.micDown();
            else if (!session.micOn(failed)) failed.run();
        } else if (STOP.equals(what)) session.halt();
        else if (VOICE.equals(what)) session.setSound(!session.soundOn());
        else if (REPLY.equals(what)) {
            Bundle typed = RemoteInput.getResultsFromIntent(intent);
            String text = typed == null ? "" : String.valueOf(typed.getCharSequence(REPLY, "")).trim();
            if (!text.isEmpty() && session.connected) {
                session.say(text);
                add(text, null);
            }
            showMessages(false); // also without a text: else the field shows a spinner for ever
        } else if (LEAVE.equals(what)) {
            if (waitsForSignIn()) session.cancelSignIn();
            else session.disconnect(false);
        }
        else foreground();
        return START_NOT_STICKY;
    }

    /** Again after the microphone was allowed: only then it may be one of the types. */
    private void foreground() {
        try {
            startForeground(1, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK
                    | (mayRecord(this) ? ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE : 0));
            awake.acquire();
            running = this;
        } catch (RuntimeException e) { // the app went out of sight just now
            if (running == null) end();
        }
    }

    void end() {
        running = null;
        main.removeCallbacks(post);
        awake.release();
        stopForeground(STOP_FOREGROUND_REMOVE); // the messages stay to be read
        stopSelf();
    }

    @Override public void onDestroy() {
        end();
        super.onDestroy();
    }

    /** Something may have changed. alert: it pops up again. */
    void update(boolean alert) {
        if (!session.alive()) {
            end();
            return;
        }
        if (session.visible() && !messages.isEmpty()) {
            messages.clear();
            manager.cancel(2);
        }
        this.alert |= alert;
        if (!main.hasCallbacks(post)) main.postDelayed(post, 250); // Android drops updates that come too fast
    }

    private void post() {
        String now = title() + "\n" + words() + "\n" + waitsForSignIn() + session.visible() + session.halts() + session.connected + session.soundOn() + mayRecord(this);
        if (!alert && now.equals(shown)) return;
        shown = now;
        manager.notify(1, notification());
        alert = false;
    }

    private String name() { return session.name.isEmpty() ? getString(R.string.app_name) : session.name; }

    private boolean waitsForSignIn() { return session.signing() && !session.connected; }

    private String title() {
        if (waitsForSignIn()) return getString(R.string.app_name);
        return name() + " \u00b7 " + getString(!session.connected ? R.string.not_connected : !session.sound.recording() ? R.string.muted
                : session.standby ? R.string.standby : R.string.listening);
    }

    private String words() {
        if (waitsForSignIn()) return getString(R.string.sign_in_waiting);
        return session.atLaptop ? session.status : !session.line.isEmpty() ? session.line : session.standby ? getString(R.string.say_name, name())
                : session.halts() ? session.status : ""; // else the title says it
    }

    void message(String text) {
        add(MainActivity.marked(text.length() > 1000 ? text.substring(0, 1000) + "\u2026" : text), new Person.Builder().setName(name()).build());
        showMessages(true);
    }

    private void add(CharSequence text, Person from) {
        messages.add(new Notification.MessagingStyle.Message(text, System.currentTimeMillis(), from));
        if (messages.size() > 8) messages.remove(0);
    }

    private void showMessages(boolean alert) {
        if (messages.isEmpty()) return;
        Notification.MessagingStyle style = new Notification.MessagingStyle(new Person.Builder().setName(getString(R.string.you)).build());
        for (Notification.MessagingStyle.Message m : messages) style.addMessage(m);
        PendingIntent reply = PendingIntent.getService(this, 0, new Intent(this, Background.class).setAction(REPLY),
                PendingIntent.FLAG_MUTABLE); // Android puts the typed text into it
        Notification.Builder b = new Notification.Builder(this, session.soundOn() ? SPOKEN : MESSAGES)
                .setSmallIcon(R.drawable.ic_message).setStyle(style).setContentIntent(open()).setAutoCancel(true)
                .setCategory(Notification.CATEGORY_MESSAGE).setGroup(MESSAGES).setOnlyAlertOnce(!alert)
                .addAction(new Notification.Action.Builder(Icon.createWithResource(this, R.drawable.ic_send), getString(R.string.reply), reply)
                        .addRemoteInput(new RemoteInput.Builder(REPLY).setLabel(getString(R.string.type_hint)).build()).build());
        if (!session.sound.recording()) b.addAction(micAction());
        manager.notify(2, b.build());
    }

    private Notification notification() {
        // The words stay hidden on a locked phone if its settings say so, the buttons do not.
        Notification.Builder b = builder().setPublicVersion(builder().build()).setContentText(words());
        b.setGroup(CHANNEL); // else Android folds it together with the messages
        if (session.visible()) b.setGroupAlertBehavior(Notification.GROUP_ALERT_SUMMARY); // no pop-up over the app
        return b.setOnlyAlertOnce(!alert).build();
    }

    private Notification.Builder builder() {
        boolean speaks = session.soundOn();
        Notification.Builder b = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(session.sound.recording() ? R.drawable.ic_mic : R.drawable.ic_mic_off)
                .setContentTitle(title()).setContentIntent(open()).setOngoing(true).setShowWhen(false)
                .setCategory(Notification.CATEGORY_SERVICE);
        if (waitsForSignIn()) return b.addAction(action(R.drawable.ic_close, R.string.cancel, to(LEAVE)));
        if (session.connected) b.addAction(micAction()).addAction(
                action(speaks ? R.drawable.ic_sound_off : R.drawable.ic_sound, speaks ? R.string.voice_off : R.string.voice_on, to(VOICE)));
        // Android shows three at most
        return b.addAction(session.halts() ? action(R.drawable.ic_stop, R.string.stop, to(STOP))
                : action(R.drawable.ic_back, R.string.end, to(LEAVE)));
    }

    private Notification.Action micAction() {
        boolean on = session.sound.recording();
        return action(on ? R.drawable.ic_mic_off : R.drawable.ic_mic, !on ? R.string.unmute : session.standby ? R.string.mute : R.string.standby,
                mayRecord(this) ? to(MIC) : open()); // only a screen can ask for the permission
    }

    private PendingIntent open() {
        return PendingIntent.getActivity(this, 0,
                getPackageManager().getLaunchIntentForPackage(getPackageName()), PendingIntent.FLAG_IMMUTABLE);
    }

    private Notification.Action action(int icon, int label, PendingIntent does) {
        return new Notification.Action.Builder(Icon.createWithResource(this, icon), getString(label), does).build();
    }

    private PendingIntent to(String action) {
        return PendingIntent.getService(this, 0, new Intent(this, Background.class).setAction(action), PendingIntent.FLAG_IMMUTABLE);
    }
}
