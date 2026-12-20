package com.jaebinary.tokenmonitor;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

/**
 * What the PC program talks to. Requests are tiny, so they are served one at a time with a short
 * socket timeout.
 *   GET  /v1/hello     who this is (no key needed); the PC searches its subnet with it
 *   POST /v1/pair      {"code", "key"}: the code on screen authorizes the key the PC generated
 *   POST /v1/snapshot  "Authorization: Bearer &lt;access key&gt;" and the usage JSON
 */
final class SnapshotServer extends Thread {
    interface Listener {
        void onSnapshot(String json);

        /** Called with null once listening, or with the reason binding failed. */
        void onServerState(String error);
    }

    interface KeySource {
        String key();
    }

    interface Pairing {
        String helloJson();

        /** HTTP status: 204 paired, 400 bad key, 403 wrong code, 409 no code on screen, 429 locked out. */
        int pair(String code, String key);
    }

    private static final int MAX_BODY = 256 * 1024;
    private static final int MAX_PAIR_BODY = 4096;
    private static final int MAX_LINE = 4096;
    private static final int MAX_HEADERS = 64;
    private static final Map<Integer, String> PAIR_STATUS = new HashMap<>();
    static {
        PAIR_STATUS.put(204, "204 No Content");
        PAIR_STATUS.put(400, "400 Bad Request");
        PAIR_STATUS.put(403, "403 Forbidden");
        PAIR_STATUS.put(409, "409 Conflict");
        PAIR_STATUS.put(429, "429 Too Many Requests");
    }

    private final int port;
    private final KeySource keys;
    private final Pairing pairing;
    private final Listener listener;
    private volatile boolean running = true;
    private volatile ServerSocket socket;

    SnapshotServer(int port, KeySource keys, Pairing pairing, Listener listener) {
        super("snapshot-server");
        setDaemon(true);
        this.port = port;
        this.keys = keys;
        this.pairing = pairing;
        this.listener = listener;
    }

    void shutdown() {
        running = false;
        ServerSocket s = socket;
        if (s != null) {
            try {
                s.close();
            } catch (IOException ignored) {
            }
        }
        interrupt();
    }

    @Override
    public void run() {
        while (running) {
            try (ServerSocket s = new ServerSocket()) {
                s.setReuseAddress(true);
                s.bind(new InetSocketAddress(port));
                socket = s;
                listener.onServerState(null);
                while (running && !s.isClosed()) {
                    try (Socket client = s.accept()) {
                        handle(client);
                    } catch (IOException e) {
                        // One bad client (timeout, reset) must not stop the server.
                    }
                }
            } catch (IOException e) {
                if (!running) return;
                listener.onServerState(e.getMessage());
                try {
                    Thread.sleep(3000);
                } catch (InterruptedException interrupted) {
                    return;
                }
            }
        }
    }

    private void handle(Socket client) throws IOException {
        client.setSoTimeout(5000);
        InputStream in = new BufferedInputStream(client.getInputStream());
        OutputStream out = client.getOutputStream();
        String request = readLine(in);
        if (request == null) return;

        int length = -1;
        String auth = null;
        for (int i = 0; i < MAX_HEADERS; i++) {
            String header = readLine(in);
            if (header == null || header.isEmpty()) break;
            int colon = header.indexOf(':');
            if (colon <= 0) continue;
            String name = header.substring(0, colon).trim().toLowerCase(Locale.ROOT);
            String value = header.substring(colon + 1).trim();
            if (name.equals("content-length")) {
                try {
                    length = Integer.parseInt(value);
                } catch (NumberFormatException e) {
                    length = -1;
                }
            } else if (name.equals("authorization")) {
                auth = value;
            }
        }

        String[] parts = request.split(" ");
        String route = parts.length >= 2 ? parts[0] + " " + parts[1] : "";
        if (route.equals("GET /v1/hello")) {
            reply(out, "200 OK", pairing.helloJson());
            return;
        }
        if (route.equals("POST /v1/pair")) {
            if (length < 0 || length > MAX_PAIR_BODY) {
                reply(out, "413 Payload Too Large");
                return;
            }
            JSONObject body;
            try {
                body = new JSONObject(readBody(in, length));
            } catch (JSONException e) {
                reply(out, "400 Bad Request");
                return;
            }
            reply(out, PAIR_STATUS.get(pairing.pair(body.optString("code", null), body.optString("key", null))));
            return;
        }
        if (!route.equals("POST /v1/snapshot")) {
            reply(out, "404 Not Found");
            return;
        }
        String key = keys.key();
        if (key == null) {
            reply(out, "503 Service Unavailable");    // no access key has been provisioned yet
            return;
        }
        if (auth == null || !auth.startsWith("Bearer ")
                || !MessageDigest.isEqual(auth.substring(7).getBytes(StandardCharsets.UTF_8), key.getBytes(StandardCharsets.UTF_8))) {
            reply(out, "401 Unauthorized");
            return;
        }
        if (length < 0 || length > MAX_BODY) {
            reply(out, "413 Payload Too Large");
            return;
        }
        String json = readBody(in, length);
        try {
            new JSONObject(json);
        } catch (JSONException e) {
            reply(out, "400 Bad Request");
            return;
        }
        reply(out, "204 No Content");
        listener.onSnapshot(json);
    }

    private static String readBody(InputStream in, int length) throws IOException {
        byte[] body = new byte[length];
        for (int read = 0; read < length; ) {
            int n = in.read(body, read, length - read);
            if (n < 0) throw new IOException("Body ended early");
            read += n;
        }
        return new String(body, StandardCharsets.UTF_8);
    }

    private static void reply(OutputStream out, String status) throws IOException {
        String length = status.startsWith("204") ? "" : "Content-Length: 0\r\n";
        out.write(("HTTP/1.1 " + status + "\r\n" + length + "Connection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
        out.flush();
    }

    private static void reply(OutputStream out, String status, String json) throws IOException {
        byte[] body = json.getBytes(StandardCharsets.UTF_8);
        out.write(("HTTP/1.1 " + status + "\r\nContent-Type: application/json\r\nContent-Length: " + body.length
                + "\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
        out.write(body);
        out.flush();
    }

    private static String readLine(InputStream in) throws IOException {
        StringBuilder line = new StringBuilder();
        int c;
        while ((c = in.read()) != -1 && c != '\n') {
            if (c != '\r') line.append((char) c);
            if (line.length() > MAX_LINE) throw new IOException("Line too long");
        }
        return c == -1 && line.length() == 0 ? null : line.toString();
    }
}
