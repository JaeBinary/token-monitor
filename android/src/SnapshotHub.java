package com.jaebinary.tokenmonitor;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;

import org.json.JSONException;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Locale;
import java.util.UUID;

/**
 * The one SnapshotServer of the process. Android can create more than one MainActivity (a launcher
 * start and a home start live in different tasks); they all share this hub, and whichever is
 * visible shows the latest snapshot.
 *
 * It also runs pairing: while no PC holds the access key (or after "PC 연결 코드 보기" in the menu)
 * the screen shows a six-digit code, and the PC program sends that code with a key it generated.
 */
final class SnapshotHub implements SnapshotServer.Listener, SnapshotServer.Pairing {
    interface Display {
        void showSnapshot(String json);

        /** Also called when the pairing state changes. */
        void showServerState(String error);
    }

    static final String THEME_SYSTEM = "system";
    static final String THEME_LIGHT = "light";
    static final String THEME_DARK = "dark";
    static final String KEY_PATTERN = "[A-Za-z0-9_-]{24,128}";
    private static final String PREFS = "monitor";
    private static final String PREF_KEY = "accessKey";
    private static final String PREF_THEME = "theme";
    private static final String PREF_INSTALL_ID = "installId";
    private static final long PAIRING_MS = 10 * 60 * 1000;
    private static final int MAX_FAILURES = 5;
    private static final long LOCKOUT_MS = 30 * 1000;
    private static SnapshotHub instance;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final Context context;
    private final SharedPreferences prefs;
    private final SecureRandom random = new SecureRandom();
    private final String installId;
    private volatile String accessKey;
    private Display display;
    private String lastSnapshot;
    private String serverError;
    // Pairing, guarded by this. pairingCode is null when the screen shows no code.
    private String pairingCode;
    private long pairingExpiresAt;
    private int failures;
    private long lockedUntil;

    static synchronized SnapshotHub get(Context context) {
        if (instance == null) instance = new SnapshotHub(context.getApplicationContext());
        return instance;
    }

    private SnapshotHub(Context context) {
        this.context = context;
        prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        accessKey = prefs.getString(PREF_KEY, null);
        String id = prefs.getString(PREF_INSTALL_ID, null);
        if (id == null) {
            id = UUID.randomUUID().toString();
            prefs.edit().putString(PREF_INSTALL_ID, id).apply();
        }
        installId = id;                                  // lets the PC find this Front again after an IP change
        if (accessKey == null) newCode();
        new SnapshotServer(MainActivity.PORT, () -> accessKey, this, this).start();
    }

    String key() {
        return accessKey;
    }

    /** A key from the PC program or from deploy-front.ps1 (over adb); either ends pairing. */
    synchronized void setKey(String key) {
        prefs.edit().putString(PREF_KEY, key).apply();
        accessKey = key;
        pairingCode = null;
        notifyState();
    }

    String serverError() {
        return serverError;
    }

    /** "system" (follow Android's dark theme setting and schedule), "light" or "dark". */
    String theme() {
        return prefs.getString(PREF_THEME, THEME_SYSTEM);
    }

    void setTheme(String theme) {
        prefs.edit().putString(PREF_THEME, theme).apply();
    }

    synchronized void startPairing() {
        newCode();
        notifyState();
    }

    /** Hides the code again; without a paired PC the screen keeps showing one. */
    synchronized void stopPairing() {
        if (accessKey == null) return;
        pairingCode = null;
        notifyState();
    }

    /** The code on screen, or null. An expired code is renewed while no PC is paired, otherwise dropped. */
    synchronized String pairingCode() {
        if (pairingCode != null && System.currentTimeMillis() > pairingExpiresAt) {
            if (accessKey == null) newCode();
            else pairingCode = null;
        }
        return pairingCode;
    }

    synchronized long pairingExpiresAt() {
        return pairingExpiresAt;
    }

    private void newCode() {
        pairingCode = String.format(Locale.ROOT, "%06d", random.nextInt(1_000_000));
        pairingExpiresAt = System.currentTimeMillis() + PAIRING_MS;
        failures = 0;
    }

    @Override
    public synchronized String helloJson() {
        JSONObject hello = new JSONObject();
        try {
            hello.put("app", "tokenmonitor");
            hello.put("id", installId);
            hello.put("name", deviceName());
            hello.put("version", versionName());
            hello.put("paired", accessKey != null);
            hello.put("pairing", pairingCode() != null);
        } catch (JSONException ignored) {
        }
        return hello.toString();
    }

    @Override
    public synchronized int pair(String code, String key) {
        String current = pairingCode();
        if (current == null) return 409;
        long now = System.currentTimeMillis();
        if (now < lockedUntil) return 429;
        if (key == null || !key.matches(KEY_PATTERN)) return 400;
        if (code == null || !MessageDigest.isEqual(code.getBytes(StandardCharsets.UTF_8),
                current.getBytes(StandardCharsets.UTF_8))) {
            if (++failures >= MAX_FAILURES) {
                lockedUntil = now + LOCKOUT_MS;
                newCode();                               // guessing has to start over on a new code
                notifyState();
            }
            return 403;
        }
        setKey(key);
        return 204;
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
        ui.post(() -> {
            if (display != null) display.showServerState(serverError);
        });
    }

    /** Called on the UI thread; replays the current state to the newly visible activity. */
    void attach(Display d) {
        display = d;
        d.showServerState(serverError);
        if (lastSnapshot != null) d.showSnapshot(lastSnapshot);
    }

    void detach(Display d) {
        if (display == d) display = null;
    }

    @Override
    public void onSnapshot(String json) {
        ui.post(() -> {
            lastSnapshot = json;
            if (display != null) display.showSnapshot(json);
        });
    }

    @Override
    public void onServerState(String error) {
        ui.post(() -> {
            serverError = error;
            if (display != null) display.showServerState(error);
        });
    }
}
