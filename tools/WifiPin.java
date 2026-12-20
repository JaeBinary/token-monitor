import android.net.wifi.WifiInfo;
import android.os.IBinder;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.List;
import java.util.Locale;

/**
 * Pins the saved Wi-Fi network the Front is connected to onto one access point (BSSID), or removes the pin.
 * Android then only connects to that BSSID and stops roaming between the router's 2.4 GHz and 5 GHz radios.
 *
 * Run on the device as the adb shell user, which holds NETWORK_SETTINGS (pin-front-wifi.ps1 does this):
 *   CLASSPATH=/data/local/tmp/wifi-pin.jar app_process / WifiPin [show | pin <bssid> | clear]
 *
 * Only the BSSID field changes. The saved password comes back masked and Android keeps the stored one,
 * and the current connection stays up. WifiConfiguration is deprecated for apps but is what the service
 * takes; it is written out in full because under -source 8 importing it warns despite @SuppressWarnings.
 */
@SuppressWarnings("deprecation")
public final class WifiPin {
    private static final String PACKAGE = "com.android.shell";
    private static final String ANY = "any";                  // Android's value for "no BSSID pinned"

    public static void main(String[] args) {
        try {
            run(args);
        } catch (InvocationTargetException e) {
            fail(String.valueOf(e.getCause()));
        } catch (ReflectiveOperationException e) {
            fail(e.toString());
        }
    }

    private static void run(String[] args) throws ReflectiveOperationException {
        String action = args.length > 0 ? args[0] : "show";
        String bssid = null;
        if (action.equals("pin") && args.length == 2) {
            bssid = args[1].toLowerCase(Locale.ROOT);
            if (!bssid.matches("([0-9a-f]{2}:){5}[0-9a-f]{2}")) fail("Not a BSSID: " + args[1]);
        } else if (!(action.equals("show") || action.equals("clear")) || args.length > 1) {
            fail("usage: WifiPin [show | pin <bssid> | clear]");
        }

        IBinder binder = (IBinder) Class.forName("android.os.ServiceManager")
                .getMethod("getService", String.class).invoke(null, "wifi");
        Object wifi = Class.forName("android.net.wifi.IWifiManager$Stub")
                .getMethod("asInterface", IBinder.class).invoke(null, binder);
        WifiInfo info = (WifiInfo) call(wifi, "getConnectionInfo", null);
        android.net.wifi.WifiConfiguration config = savedNetwork(wifi, info.getNetworkId());
        if (config == null) fail("The Front is not connected to a saved Wi-Fi network.");

        if (!action.equals("show")) {
            config.BSSID = bssid != null ? bssid : ANY;
            int result = (Integer) call(wifi, "addOrUpdateNetwork", config);
            if (result != config.networkId) fail("Android refused the update (result " + result + ").");
            config = savedNetwork(wifi, config.networkId);
        }
        String pin = config.BSSID == null || config.BSSID.equals(ANY) ? "none" : config.BSSID;
        System.out.println("Network " + config.networkId + " " + config.SSID + ": connected to " + info.getBSSID()
                + " (" + info.getFrequency() + " MHz, " + info.getRssi() + " dBm), pinned BSSID: " + pin);
    }

    private static android.net.wifi.WifiConfiguration savedNetwork(Object wifi, int networkId)
            throws ReflectiveOperationException {
        Object slice = call(wifi, "getConfiguredNetworks", null);
        for (Object item : (List<?>) slice.getClass().getMethod("getList").invoke(slice)) {
            android.net.wifi.WifiConfiguration config = (android.net.wifi.WifiConfiguration) item;
            if (config.networkId == networkId) return config;
        }
        return null;
    }

    /**
     * Calls an IWifiManager method whatever its parameter list on this Android version: the first String is
     * the calling package, any later String (an attribution tag) is null.
     */
    private static Object call(Object wifi, String name, android.net.wifi.WifiConfiguration config)
            throws ReflectiveOperationException {
        for (Method method : wifi.getClass().getMethods()) {
            if (!method.getName().equals(name)) continue;
            Class<?>[] types = method.getParameterTypes();
            Object[] values = new Object[types.length];
            boolean usable = true;
            boolean packageSet = false;
            for (int i = 0; i < types.length; i++) {
                if (types[i] == String.class) {
                    values[i] = packageSet ? null : PACKAGE;
                    packageSet = true;
                } else if (types[i] == android.net.wifi.WifiConfiguration.class && config != null) {
                    values[i] = config;
                } else {
                    usable = false;
                }
            }
            if (usable) return method.invoke(wifi, values);
        }
        throw new NoSuchMethodException("IWifiManager." + name);
    }

    private static void fail(String message) {
        System.err.println(message);
        System.exit(1);
    }
}
