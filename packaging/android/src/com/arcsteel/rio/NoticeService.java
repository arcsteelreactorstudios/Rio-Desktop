package com.arcsteel.rio;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;

import javax.net.ssl.HttpsURLConnection;

/** RioFlow's messages while the app is closed. It keeps one request open at the PC (/api/notices), which answers when RioFlow has something to say. */
public class NoticeService extends Service {
    private static final String QUIET = "connection", LOUD = "messages";
    private static final int ONGOING = 1;
    static volatile boolean appOpen;                       // then the app itself shows what RioFlow is doing
    private volatile boolean stopped;
    private volatile HttpsURLConnection waiting;
    private final Object pause = new Object();
    private Link link;
    private ConnectivityManager.NetworkCallback network;

    /** Start it if the phone is connected to a RioFlow, the user wants messages, and Android lets the app show them. */
    static void start(Context context) {
        Link link = new Link(context);
        if (link.saved("key").isEmpty() || link.saved("quiet").equals("yes") || !allowed(context)) return;
        context.startForegroundService(new Intent(context, NoticeService.class));
    }

    static boolean allowed(Context context) {
        return Build.VERSION.SDK_INT < 33 || context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
    }

    @Override
    public void onCreate() {
        super.onCreate();
        link = new Link(this);
        NotificationManager shade = getSystemService(NotificationManager.class);
        NotificationChannel quiet = new NotificationChannel(QUIET, "Connection to your PC", NotificationManager.IMPORTANCE_MIN);
        quiet.setShowBadge(false);
        shade.createNotificationChannel(quiet);
        shade.createNotificationChannel(new NotificationChannel(LOUD, "Messages from RioFlow", NotificationManager.IMPORTANCE_HIGH));
        startForeground(ONGOING, new Notification.Builder(this, QUIET).setSmallIcon(R.drawable.ic_notice)
            .setContentTitle("RioFlow can message you").setContentText("Connected to your PC in the background").setContentIntent(opens("", 0)).setOngoing(true).build());
        network = new ConnectivityManager.NetworkCallback() {     // home Wi-Fi to mobile data and back: don't wait for the old line to time out
            @Override
            public void onAvailable(Network n) { again(); }
        };
        getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(network);
        new Thread(this::listen, "rio-notices").start();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        stopped = true;
        getSystemService(ConnectivityManager.class).unregisterNetworkCallback(network);
        again();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    /** End the open request and any pause, off the main thread. */
    private void again() {
        HttpsURLConnection old = waiting;
        if (old != null) new Thread(old::disconnect).start();
        synchronized (pause) { pause.notifyAll(); }
    }

    private void listen() {
        String host = "";
        long rest = 5000;
        while (!stopped) {
            try {
                if (host.isEmpty()) host = link.reachable();
                if (host.isEmpty()) throw new java.io.IOException("the PC is off or out of reach");
                if (!ask(host)) { stopSelf(); return; }
                rest = 5000;
            } catch (Exception e) {
                host = "";
                if (stopped) return;
                synchronized (pause) { try { pause.wait(rest); } catch (InterruptedException x) { return; } }
                rest = Math.min(rest * 2, 300000);
            }
        }
    }

    /** One request. False when the PC no longer knows this phone. */
    private boolean ask(String host) throws Exception {
        long after = Long.parseLong("0" + link.saved("noticed"));
        HttpsURLConnection c = link.open(host, "/api/notices?after=" + after + "&wait=50");
        c.setReadTimeout(75000);
        waiting = c;
        try {
            int code = c.getResponseCode();
            if (code == 401 || code == 403) return false;
            if (code != 200) throw new java.io.IOException("answer " + code);
            PowerManager.WakeLock awake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "rio:notice");
            awake.acquire(10000);
            try {
                JSONObject answer = new JSONObject(read(c.getInputStream()));
                JSONArray items = answer.getJSONArray("items");
                for (int i = 0; i < items.length(); i++) show(items.getJSONObject(i));
                link.edit().putString("noticed", String.valueOf(answer.getLong("last"))).apply();
            } finally {
                if (awake.isHeld()) awake.release();
            }
            return true;
        } finally {
            waiting = null;
            c.disconnect();
        }
    }

    private static String read(InputStream in) throws Exception {
        ByteArrayOutputStream all = new ByteArrayOutputStream();
        byte[] part = new byte[8192];
        for (int n; (n = in.read(part)) > 0 && all.size() < 1000000; ) all.write(part, 0, n);
        return all.toString("UTF-8");
    }

    private void show(JSONObject n) throws Exception {
        String chat = n.optString("chat"), text = n.optString("text");
        if (appOpen && !n.optString("kind").equals("message")) return;
        if (!chat.matches("[0-9a-f]{0,12}")) chat = "";
        int id = (int) (n.getLong("id") % 1000000000L) + 10;
        getSystemService(NotificationManager.class).notify(id, new Notification.Builder(this, LOUD).setSmallIcon(R.drawable.ic_notice).setColor(0xFF4CC9F0)
            .setContentTitle(n.optString("title")).setContentText(text).setStyle(new Notification.BigTextStyle().bigText(text))
            .setContentIntent(opens(chat, id)).setAutoCancel(true).setVisibility(Notification.VISIBILITY_PRIVATE).build());
    }

    private PendingIntent opens(String chat, int id) {
        return PendingIntent.getActivity(this, id, new Intent(this, MainActivity.class).putExtra("chat", chat),
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }
}
