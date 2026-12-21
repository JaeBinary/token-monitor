package com.jaebinary.tokenmonitor;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import org.json.JSONObject;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** One persistent PC certificate pin. Pairing is a short-lived, foreground-only operation. */
final class SnapshotHub {
    interface Display {
        void showSnapshot(String json);
        void showServerState(String error);
        void showApproval(Approval request);
    }

    static final class Approval {
        final String check;
        final long deadline = SystemClock.elapsedRealtime() + 90000;
        final CountDownLatch done = new CountDownLatch(1);
        volatile boolean accepted;

        Approval(String check) { this.check = check; }
        synchronized void answer(boolean yes) {
            if (done.getCount() == 0) return;
            accepted = yes;
            done.countDown();
        }
    }

    static final String THEME_SYSTEM = "system", THEME_LIGHT = "light", THEME_DARK = "dark";
    private static final String PIN = "trustedClientCertificateSha256", PREF_THEME = "theme";
    private static SnapshotHub instance;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final Context context;
    private final SharedPreferences prefs;
    private final SecureRandom random = new SecureRandom();
    private volatile Display display;
    private volatile String serverError;
    private String trusted, lastSnapshot, code;
    private long expires, lockedUntil;
    private int failures;
    private Approval pending;

    static synchronized SnapshotHub get(Context context) {
        if (instance == null) instance = new SnapshotHub(context.getApplicationContext());
        return instance;
    }

    private SnapshotHub(Context context) {
        this.context = context;
        prefs = context.getSharedPreferences("monitor", Context.MODE_PRIVATE);
        trusted = prefs.getString(PIN, null);
        prefs.edit().remove("accessKey").remove("installId").apply();
        new SnapshotServer(this).start();
    }

    synchronized boolean paired() { return trusted != null; }
    synchronized boolean trusted(String pin) { return trusted != null && trusted.equals(pin); }
    synchronized boolean enrolling() { return display != null && pairingCode() != null; }
    String serverError() { return serverError; }

    String theme() { return prefs.getString(PREF_THEME, THEME_DARK); }
    void setTheme(String theme) { prefs.edit().putString(PREF_THEME, theme).apply(); }

    synchronized void startPairing() {
        if (pending != null) return;
        code = String.format(Locale.ROOT, "%06d", random.nextInt(1_000_000));
        expires = SystemClock.elapsedRealtime() + 600000;
        notifyState();
    }

    synchronized void stopPairing() {
        code = null;
        if (pending != null) cancel(pending);
        notifyState();
    }

    synchronized String pairingCode() {
        if (code != null && SystemClock.elapsedRealtime() >= expires) {
            code = null;
            if (trusted == null && display != null && pending == null) startPairing();
        }
        return code;
    }

    synchronized long pairingExpiresAt() {
        return System.currentTimeMillis() + Math.max(0, expires - SystemClock.elapsedRealtime());
    }

    synchronized Approval begin(String candidate, String check) {
        long now = SystemClock.elapsedRealtime();
        if (pending != null || now < lockedUntil || !enrolling()) return null;
        if (!MessageDigest.isEqual(code.getBytes(StandardCharsets.US_ASCII),
                candidate.getBytes(StandardCharsets.US_ASCII))) {
            if (++failures >= 5) {
                failures = 0;
                lockedUntil = now + 30000;
                startPairing();
            }
            return null;
        }
        Approval request = new Approval(check);
        pending = request;
        code = null;
        ui.post(() -> {
            synchronized (SnapshotHub.this) {
                if (display != null && pending == request) display.showApproval(request);
                else request.answer(false);
            }
        });
        ui.postDelayed(() -> cancel(request), 90000);
        return request;
    }

    boolean complete(Approval request, String pin) throws InterruptedException {
        long left = request.deadline - SystemClock.elapsedRealtime();
        if (left <= 0 || !request.done.await(left, TimeUnit.MILLISECONDS)) return false;
        synchronized (this) {
            if (request != pending || !request.accepted || display == null ||
                    SystemClock.elapsedRealtime() >= request.deadline) return false;
            if (!prefs.edit().putString(PIN, pin).commit()) return false;
            trusted = pin;
            lastSnapshot = null;
            pending = null;
            failures = 0;
            notifyState();
            return true;
        }
    }

    synchronized void cancel(Approval request) {
        if (request != pending) return;
        pending = null;
        request.answer(false);
        if (display != null && trusted == null) startPairing();
        notifyState();
    }

    synchronized boolean accept(String pin, JSONObject snapshot) {
        if (!trusted(pin) || snapshot.optInt("v") != 1 || snapshot.optJSONObject("claude") == null
                || snapshot.optJSONObject("codex") == null) return false;
        String json = snapshot.toString();
        lastSnapshot = json;
        ui.post(() -> {
            if (display != null && trusted(pin)) display.showSnapshot(json);
        });
        return true;
    }

    String deviceName() {
        String name = Settings.Global.getString(context.getContentResolver(), Settings.Global.DEVICE_NAME);
        return name != null && !name.isEmpty() ? name : Build.MODEL;
    }

    String versionName() {
        try {
            return context.getPackageManager().getPackageInfo(context.getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException e) {
            return "";
        }
    }

    private void notifyState() {
        ui.post(() -> { if (display != null) display.showServerState(serverError); });
    }

    synchronized void attach(Display d) {
        display = d;
        if (trusted == null && code == null && pending == null) startPairing();
        d.showServerState(serverError);
        if (lastSnapshot != null) d.showSnapshot(lastSnapshot);
    }

    synchronized void detach(Display d) {
        if (display == d) {
            display = null;
            stopPairing();
        }
    }

    void showServerState(String error) {
        serverError = error;
        notifyState();
    }
}
