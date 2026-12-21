package com.jaebinary.tokenmonitor;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import org.json.JSONObject;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.PrivateKey;
import java.security.Principal;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.security.spec.ECGenParameterSpec;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.RejectedExecutionException;
import javax.net.ssl.*;

/** TLS 1.3 only. Each socket processes one operation. No session survives a change of trust. */
final class SnapshotServer extends Thread {
    private static final String PROTOCOL = "tm-mtls-1";
    private static final String ALIAS = "tm.front.ec.tls.v2";
    private final SnapshotHub hub;
    private final ThreadPoolExecutor workers = new ThreadPoolExecutor(0, 6, 30, TimeUnit.SECONDS,
            new SynchronousQueue<>());
    private Identity identity;

    SnapshotServer(SnapshotHub hub) {
        super("snapshot-server");
        setDaemon(true);
        this.hub = hub;
    }

    private static final class Identity extends X509ExtendedKeyManager {
        private final PrivateKey key;
        private final X509Certificate cert;
        private final byte[] digest;

        Identity() throws Exception {
            KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
            ks.load(null);
            if (!ks.containsAlias(ALIAS)) {
                KeyPairGenerator g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore");
                g.initialize(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_SIGN | KeyProperties.PURPOSE_VERIFY)
                        .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                        // Conscrypt passes an already hashed TLS transcript to the keystore.
                        .setDigests(KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_NONE)
                        .build());
                g.generateKeyPair();
            }
            key = (PrivateKey) ks.getKey(ALIAS, null);
            cert = (X509Certificate) ks.getCertificate(ALIAS);
            cert.checkValidity();
            digest = hash(cert.getEncoded());
        }

        @Override public String[] getClientAliases(String type, Principal[] issuers) { return null; }
        @Override public String chooseClientAlias(String[] types, Principal[] issuers, Socket socket) { return null; }
        @Override public String[] getServerAliases(String type, Principal[] issuers) {
            return "EC".equals(type) ? new String[]{ALIAS} : null;
        }
        @Override public String chooseServerAlias(String type, Principal[] issuers, Socket socket) {
            return "EC".equals(type) ? ALIAS : null;
        }
        @Override public String chooseEngineServerAlias(String type, Principal[] issuers, SSLEngine engine) {
            return chooseServerAlias(type, issuers, null);
        }
        @Override public X509Certificate[] getCertificateChain(String alias) {
            return ALIAS.equals(alias) ? new X509Certificate[]{cert} : null;
        }
        @Override public PrivateKey getPrivateKey(String alias) { return ALIAS.equals(alias) ? key : null; }
    }

    private static byte[] hash(byte[] data) throws CertificateException {
        try { return MessageDigest.getInstance("SHA-256").digest(data); }
        catch (Exception e) { throw new CertificateException(e); }
    }

    static String hex(byte[] data) {
        StringBuilder text = new StringBuilder();
        for (byte b : data) text.append(String.format(java.util.Locale.ROOT, "%02X", b & 255));
        return text.toString();
    }

    private String comparison(byte[] peer) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        md.update(identity.digest);
        String s = hex(md.digest(peer)).substring(0, 32);
        return s.replaceAll("(.{4})(?!$)", "$1 ");
    }

    private final X509TrustManager clients = new X509TrustManager() {
        @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
        @Override public void checkServerTrusted(X509Certificate[] chain, String auth) throws CertificateException {
            throw new CertificateException();
        }
        @Override public void checkClientTrusted(X509Certificate[] chain, String auth) throws CertificateException {
            if (chain == null || chain.length != 1) throw new CertificateException("One client certificate required");
            chain[0].checkValidity();
            // Proof of private key possession is verified by the TLS stack. New clients get only
            // the enrollment operations, and only while the physical screen displays a code.
            if (!hub.trusted(hex(hash(chain[0].getEncoded()))) && !hub.enrolling())
                throw new CertificateException("Unknown PC");
        }
    };

    @Override public void run() {
        while (!isInterrupted()) {
            try (ServerSocket listener = new ServerSocket()) {
                identity = new Identity();
                listener.setReuseAddress(true);
                listener.bind(new InetSocketAddress(MainActivity.PORT), 8);
                hub.showServerState(null);
                while (true) {
                    Socket client = listener.accept();
                    try { workers.execute(() -> serve(client)); }
                    catch (RejectedExecutionException e) { client.close(); }
                }
            } catch (Exception e) {
                hub.showServerState("TLS 시작 오류 · " + e.getClass().getSimpleName());
                try { sleep(5000); } catch (InterruptedException stop) { return; }
            }
        }
    }

    private void serve(Socket raw) {
        try (Socket socket = raw) {
            socket.setSoTimeout(6000);
            SSLContext context = SSLContext.getInstance("TLS");
            context.init(new KeyManager[]{identity}, new TrustManager[]{clients}, null);
            try (SSLSocket tls = (SSLSocket) context.getSocketFactory().createSocket(
                    socket, socket.getInetAddress().getHostAddress(), socket.getPort(), true)) {
                tls.setUseClientMode(false);
                tls.setEnabledProtocols(new String[]{"TLSv1.3"});
                tls.setNeedClientAuth(true);
                tls.setSoTimeout(6000);
                tls.startHandshake();
                byte[] peer = hash(tls.getSession().getPeerCertificates()[0].getEncoded());
                handle(tls, peer);
            }
        } catch (Exception ignored) {
            // Fail closed, including TLS failures, timeouts and malformed frames. Never log peer data.
        }
    }

    private void handle(SSLSocket tls, byte[] peer) throws Exception {
        String pin = hex(peer);
        DataInputStream in = new DataInputStream(tls.getInputStream());
        DataOutputStream out = new DataOutputStream(tls.getOutputStream());
        JSONObject msg = read(in, hub.trusted(pin) ? 256 * 1024 : 1024);
        String type = msg.getString("type");
        if ("hello".equals(type)) {
            boolean known = hub.trusted(pin);
            if (!known && !hub.enrolling()) return;
            JSONObject result = reply("ok").put("trusted", known).put("pairing", hub.enrolling());
            if (known) result.put("name", hub.deviceName()).put("version", hub.versionName());
            write(out, result);
        } else if ("snapshot".equals(type)) {
            if (hub.accept(pin, msg.getJSONObject("data"))) write(out, reply("accepted"));
        } else if ("pair".equals(type)) {
            SnapshotHub.Approval request = hub.begin(msg.optString("code"), comparison(peer));
            if (request == null) { write(out, reply("denied")); return; }
            try {
                write(out, reply("compare"));
                tls.setSoTimeout(95000);
                JSONObject answer = read(in, 1024);
                boolean ok = "confirm".equals(answer.optString("type")) && answer.optBoolean("approved")
                        && hub.complete(request, pin);
                write(out, reply(ok ? "paired" : "denied"));
            } finally { hub.cancel(request); }
        }
    }

    private static JSONObject read(DataInputStream in, int limit) throws Exception {
        int n = in.readInt();
        if (n <= 0 || n > limit) throw new IOException("Frame size");
        byte[] data = new byte[n];
        in.readFully(data);
        return new JSONObject(new String(data, StandardCharsets.UTF_8));
    }

    private static JSONObject reply(String status) throws Exception {
        return new JSONObject().put("protocol", PROTOCOL).put("status", status);
    }

    private static void write(DataOutputStream out, JSONObject obj) throws Exception {
        byte[] data = obj.toString().getBytes(StandardCharsets.UTF_8);
        out.writeInt(data.length);
        out.write(data);
        out.flush();
    }
}
