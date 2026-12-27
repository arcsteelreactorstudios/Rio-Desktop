package com.arcsteel.rio;

import android.content.Context;
import android.content.SharedPreferences;

import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/** The way to the user's own RioFlow: its saved addresses, key and certificate. Only that exact certificate is accepted. */
final class Link {
    static final int PORT = 47615;
    private final SharedPreferences prefs;

    Link(Context context) {
        prefs = context.getSharedPreferences("MainActivity", Context.MODE_PRIVATE);      // the name getPreferences() used in version 1.1
    }

    String saved(String name) {
        return prefs.getString(name, "");
    }

    SharedPreferences.Editor edit() {
        return prefs.edit();
    }

    /** The first saved address where this user's own RioFlow answers: its certificate is checked before anything is sent. */
    String reachable() {
        String[] all = saved("hosts").isEmpty() ? new String[]{saved("host")} : saved("hosts").split(",");
        List<Future<Boolean>> tries = new ArrayList<>();
        ExecutorService pool = Executors.newFixedThreadPool(all.length);
        for (String h : all) tries.add(pool.submit(() -> isRio(h)));
        pool.shutdown();
        for (int i = 0; i < all.length; i++) {
            try { if (tries.get(i).get()) return all[i]; } catch (Exception e) { /* the next one */ }
        }
        return "";
    }

    private boolean isRio(String h) throws Exception {
        try (Socket plain = new Socket()) {
            plain.connect(new InetSocketAddress(h, PORT), 4000);
            plain.setSoTimeout(4000);
            try (SSLSocket s = (SSLSocket) pinned().createSocket(plain, h, PORT, true)) {
                s.startHandshake();
                return true;
            }
        }
    }

    HttpsURLConnection open(String host, String path) throws Exception {
        HttpsURLConnection c = (HttpsURLConnection) new URL("https://" + host + ":" + PORT + path).openConnection();
        c.setSSLSocketFactory(pinned());
        c.setHostnameVerifier((name, session) -> true);      // the certificate itself is checked, which says more than a name
        c.setRequestProperty("X-Rio-Token", saved("key"));
        c.setInstanceFollowRedirects(false);
        c.setConnectTimeout(6000);
        return c;
    }

    private SSLSocketFactory pinned() throws GeneralSecurityException {
        String pin = saved("pin");
        SSLContext ssl = SSLContext.getInstance("TLS");
        ssl.init(null, new TrustManager[]{new X509TrustManager() {
            public void checkClientTrusted(X509Certificate[] c, String a) throws CertificateException { throw new CertificateException(); }
            public void checkServerTrusted(X509Certificate[] c, String a) throws CertificateException {
                if (pin.isEmpty() || !pin.equals(sha256(c[0]))) throw new CertificateException("not this user's RioFlow");
            }
            public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
        }}, null);
        return ssl.getSocketFactory();
    }

    static String sha256(X509Certificate cert) {
        try {
            StringBuilder hex = new StringBuilder();
            for (byte b : MessageDigest.getInstance("SHA-256").digest(cert.getEncoded())) hex.append(String.format("%02x", b));
            return hex.toString();
        } catch (GeneralSecurityException e) {
            return "";
        }
    }
}
