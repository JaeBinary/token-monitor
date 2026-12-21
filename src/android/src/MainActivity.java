package com.jaebinary.tokenmonitor;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.net.wifi.WifiManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.util.Collections;

/** Full-screen dashboard: the page is assets/ui, snapshots arrive through SnapshotServer. */
public final class MainActivity extends Activity implements SnapshotHub.Display {
    static final int PORT = 9000;
    private static final long TICK_MS = 3000;
    private static final int PAGE_LIGHT = 0xFFF2F4F6;            // --greyBackground in app.css, shown before the page paints
    private static final int PAGE_DARK = 0xFF101013;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private SnapshotHub hub;
    private WifiManager.WifiLock wifiLock;
    private WebView web;
    private String lastSnapshot;
    private boolean pageReady;
    private AlertDialog approval;

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            sendStatus();
            ui.postDelayed(this, TICK_MS);
        }
    };

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        // Always-on display: stay above the lock screen after a reboot. Anything the menu opens
        // (Settings, home picker) still asks Android to unlock first.
        setShowWhenLocked(true);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().setDecorFitsSystemWindows(false);
        hub = SnapshotHub.get(this);
        // Keep the radio out of power save while the dashboard is shown (onStart to onStop). Pushes stall on
        // packet loss, which the agent's timeout absorbs; this keeps power save from adding delay on top. Not
        // the low-latency lock: JBK-Front's Wi-Fi HAL advertises it but rejects it (ERROR_NOT_SUPPORTED), and
        // Android then leaves power save on. It also wins over a high-perf lock held with it, so only this one.
        WifiManager wifi = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
        if (wifi != null) {
            wifiLock = wifi.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "TokenMonitor:pushes");
            wifiLock.setReferenceCounted(false);
        }

        web = new WebView(this);
        web.setBackgroundColor(isDark() ? PAGE_DARK : PAGE_LIGHT);
        web.setVerticalScrollBarEnabled(false);
        web.setHorizontalScrollBarEnabled(false);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.setHapticFeedbackEnabled(false);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setAllowFileAccess(false);         // assets stay reachable through file:///android_asset
        settings.setAllowContentAccess(false);
        settings.setBlockNetworkLoads(true);
        settings.setBuiltInZoomControls(true);
        settings.setDisplayZoomControls(false);
        settings.setTextZoom(100);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return true;                         // the dashboard never navigates away
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                pageReady = true;
                sendStatus();
                if (lastSnapshot != null) call("snapshot", lastSnapshot);
            }
        });
        web.setOnLongClickListener(v -> {
            showMenu();
            return true;
        });
        setContentView(web);
        web.loadUrl("file:///android_asset/ui/index.html");

        ui.post(tick);
    }

    @Override
    protected void onStart() {
        super.onStart();
        hub.attach(this);
        if (wifiLock != null) wifiLock.acquire();
    }

    @Override
    protected void onStop() {
        if (wifiLock != null && wifiLock.isHeld()) wifiLock.release();
        hub.detach(this);
        if (approval != null) approval.dismiss();
        super.onStop();
    }

    @Override
    protected void onDestroy() {
        ui.removeCallbacks(tick);
        web.destroy();
        super.onDestroy();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (!hasFocus) return;
        WindowInsetsController bars = getWindow().getInsetsController();
        if (bars != null) {
            bars.hide(WindowInsets.Type.systemBars());
            bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        }
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_MENU || keyCode == KeyEvent.KEYCODE_F10) {
            if (event.getRepeatCount() == 0) showMenu();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    public void onBackPressed() {
        // This is the home screen; there is nothing to go back to.
    }

    @Override
    public void onConfigurationChanged(Configuration config) {
        super.onConfigurationChanged(config);
        applyTheme();                                // Android's dark theme was switched or its schedule fired
    }

    private boolean isDark() {
        String theme = hub.theme();
        if (SnapshotHub.THEME_SYSTEM.equals(theme)) {
            return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        }
        return SnapshotHub.THEME_DARK.equals(theme);
    }

    private void applyTheme() {
        web.setBackgroundColor(isDark() ? PAGE_DARK : PAGE_LIGHT);
        sendStatus();
    }

    @Override
    public void showSnapshot(String json) {
        lastSnapshot = json;
        if (pageReady) call("snapshot", json);
    }

    @Override
    public void showServerState(String error) {
        sendStatus();
    }

    private void sendStatus() {
        if (!pageReady) return;
        JSONObject status = new JSONObject();
        try {
            String address = localAddress();
            String error = hub.serverError();
            status.put("address", address == null ? JSONObject.NULL : address);
            status.put("port", PORT);
            status.put("keySet", hub.paired());
            status.put("error", error == null ? JSONObject.NULL : error);
            status.put("theme", isDark() ? SnapshotHub.THEME_DARK : SnapshotHub.THEME_LIGHT);
            status.put("version", versionName());
            status.put("deviceName", hub.deviceName());
            String code = hub.pairingCode();
            web.setContentDescription(code == null ? null : "PC 연결 코드 " + code);
            if (code == null) {
                status.put("pairing", JSONObject.NULL);
            } else {
                JSONObject pairing = new JSONObject();
                pairing.put("code", code);
                pairing.put("expiresAt", hub.pairingExpiresAt());
                status.put("pairing", pairing);
            }
        } catch (JSONException e) {
            return;
        }
        call("status", status.toString());
    }

    private void call(String method, String json) {
        web.evaluateJavascript("window.TokenMonitor&&TokenMonitor." + method + "(" + JSONObject.quote(json) + ")", null);
    }

    @Override public void showApproval(SnapshotHub.Approval request) {
        String check = request.check.substring(0, 19) + "\n" + request.check.substring(20);
        AlertDialog ask = dialog().setTitle("PC 인증서 확인")
                .setMessage(check + "\n\nPC와 두 줄이 모두 일치할 때만 승인하세요. 기존 PC 연결은 교체됩니다.")
                .setNegativeButton("취소", (d, which) -> hub.cancel(request))
                .setPositiveButton("일치함", (d, which) -> request.answer(true))
                .setOnCancelListener(d -> hub.cancel(request)).create();
        if (approval != null) approval.dismiss();
        approval = ask;
        ask.show();
        ask.getButton(AlertDialog.BUTTON_POSITIVE).setFilterTouchesWhenObscured(true);
        Runnable timeout = () -> { if (ask.isShowing()) ask.cancel(); };
        ui.postDelayed(timeout, 90000);
        ask.setOnDismissListener(d -> {
            if (approval == ask) approval = null;
            ui.removeCallbacks(timeout);
        });
    }

    private static String localAddress() {
        try {
            for (NetworkInterface nic : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!nic.isUp() || nic.isLoopback()) continue;
                for (InetAddress address : Collections.list(nic.getInetAddresses())) {
                    if (address instanceof Inet4Address) return address.getHostAddress();
                }
            }
        } catch (IOException ignored) {
        }
        return null;
    }

    private String versionName() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException e) {
            return "";
        }
    }

    private AlertDialog.Builder dialog() {
        return new AlertDialog.Builder(this, isDark()
                ? android.R.style.Theme_DeviceDefault_Dialog_Alert
                : android.R.style.Theme_DeviceDefault_Light_Dialog_Alert);
    }

    private void showMenu() {
        // With a paired PC the code can be shown to pair another one, and hidden again.
        boolean hideCode = hub.paired() && hub.pairingCode() != null;
        String[] items = {"화면 테마", hideCode ? "PC 연결 코드 닫기" : "PC 연결 코드 보기", "화면 새로고침",
                "Android 설정 열기", "홈 앱 변경"};
        dialog().setTitle(getApplicationInfo().loadLabel(getPackageManager()) + " " + versionName())
                .setItems(items, (d, which) -> {
                    if (which == 0) {
                        showThemeMenu();
                    } else if (which == 1) {
                        if (hideCode) hub.stopPairing();
                        else hub.startPairing();
                    } else if (which == 2) {
                        pageReady = false;
                        web.reload();
                    } else if (which == 3) {
                        startActivity(new Intent(Settings.ACTION_SETTINGS));
                    } else {
                        startActivity(new Intent(Settings.ACTION_HOME_SETTINGS));
                    }
                })
                .setNegativeButton("닫기", null)
                .show();
    }

    private void showThemeMenu() {
        String[] values = {SnapshotHub.THEME_SYSTEM, SnapshotHub.THEME_LIGHT, SnapshotHub.THEME_DARK};
        String[] labels = {"시스템 설정 따름", "라이트", "다크"};
        int current = java.util.Arrays.asList(values).indexOf(hub.theme());
        dialog().setTitle("화면 테마")
                .setSingleChoiceItems(labels, current, (d, which) -> {
                    hub.setTheme(values[which]);
                    applyTheme();
                    d.dismiss();
                })
                .setNegativeButton("닫기", null)
                .show();
    }
}
