package com.arcsteel.rio;

import android.app.Activity;
import android.Manifest;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.WindowInsets;
import android.view.inputmethod.InputMethodManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.window.OnBackInvokedDispatcher;

import java.security.cert.X509Certificate;
import java.util.regex.Pattern;

/** RioFlow's own interface, served by RioFlow on the PC over the home Wi-Fi, or Tailscale elsewhere (see desktop/phone.py). */
public class MainActivity extends Activity {
    private static final int PICK_FILES = 1, ASK_MESSAGES = 2, ASK_MICROPHONE = 3;
    private Link link;
    private WebView web;
    private boolean offline;
    private String host = "";                       // the address in use, out of saved("hosts")
    private volatile int attempt;
    private ValueCallback<Uri[]> picked;
    private PermissionRequest listening;             // voice mode waits for Android's microphone question
    private ConnectivityManager.NetworkCallback network;
    private static final Pattern HOSTS = Pattern.compile("\\d{1,3}(\\.\\d{1,3}){3}(,\\d{1,3}(\\.\\d{1,3}){3}){0,3}");

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        link = new Link(this);
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF1B1C1E);
        web = new WebView(this);
        web.setBackgroundColor(0xFF1B1C1E);
        root.addView(web);
        setContentView(root);
        // keep the page clear of the status bar, the navigation bar and the keyboard
        root.setOnApplyWindowInsetsListener((v, all) -> {
            Insets i = all.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            v.setPadding(i.left, i.top, i.right, i.bottom);
            return WindowInsets.CONSUMED;
        });
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.addJavascriptInterface(new Bridge(), "RioPhone");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                String url = r.getUrl().toString();
                if (url.equals("rio://retry")) load();
                else if (url.startsWith(origin())) return false;
                else if (url.startsWith("https://") || url.startsWith("http://")) {
                    try { startActivity(new Intent(Intent.ACTION_VIEW, r.getUrl())); } catch (ActivityNotFoundException e) { /* no browser */ }
                }
                return true;
            }

            /** The PC's certificate is home-made, so Android can't vouch for it: accept exactly the one from the USB setup. */
            @Override
            public void onReceivedSslError(WebView v, SslErrorHandler handler, SslError error) {
                X509Certificate cert = error.getCertificate().getX509Certificate();
                if (error.getUrl().startsWith(origin()) && cert != null && saved("pin").equals(Link.sha256(cert))) {
                    handler.proceed();
                } else {
                    handler.cancel();
                    message("This isn't your PC", "Something else answered at your PC's address, so RioFlow didn't connect. If you reinstalled RioFlow, connect the phone again.");
                }
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (!r.isForMainFrame() || offline) return;
                message("Connecting…", "The connection to the PC was lost. Trying again.");
                web.postDelayed(() -> { if (offline && !isDestroyed()) find(false); }, 1500);
            }
        });
        web.setWebChromeClient(new WebChromeClient() {              // also shows the page's confirm and prompt boxes
            /** Voice mode: only RioFlow's own page, and only the microphone. */
            @Override
            public void onPermissionRequest(PermissionRequest r) {
                String[] wants = r.getResources();
                if (!origin().equals((r.getOrigin() + "/").replaceAll("/+$", "/")) || wants.length != 1 || !wants[0].equals(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) r.deny();
                else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) r.grant(wants);
                else {
                    if (listening != null) listening.deny();
                    listening = r;
                    requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, ASK_MICROPHONE);
                }
            }

            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> done, FileChooserParams params) {
                if (picked != null) picked.onReceiveValue(null);
                picked = done;
                try {
                    startActivityForResult(params.createIntent(), PICK_FILES);
                } catch (ActivityNotFoundException e) {
                    picked = null;
                    return false;
                }
                return true;
            }
        });
        if (Build.VERSION.SDK_INT >= 33) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::back);
        openChat(getIntent());
        load();
        takeLink(getIntent());
        network = new ConnectivityManager.NetworkCallback() {         // home Wi-Fi to mobile data and back
            private boolean first = true;
            @Override
            public void onAvailable(Network n) {
                if (first) first = false;
                else web.postDelayed(() -> { if (NoticeService.appOpen && !saved("key").isEmpty()) find(false); }, 1500);
            }
        };
        getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(network);
    }

    @Override
    protected void onDestroy() {
        attempt++;
        getSystemService(ConnectivityManager.class).unregisterNetworkCallback(network);
        super.onDestroy();
    }

    /** What the page may tell the app. Only RioFlow's own page and the messages below are ever shown in this WebView. */
    private class Bridge {
        @JavascriptInterface
        public void hosts(String list) {
            if (HOSTS.matcher(list).matches()) link.edit().putString("hosts", list).apply();
        }

        @JavascriptInterface
        public void chat(String id) {
            if (id.matches("[0-9a-f]{0,12}")) link.edit().putString("chat", id).apply();
        }

        /** The page put the cursor in a text field by itself, which alone doesn't always bring up the keyboard. */
        @JavascriptInterface
        public void keyboard() {
            runOnUiThread(() -> { web.requestFocus(); getSystemService(InputMethodManager.class).showSoftInput(web, 0); });
        }

        /** Messages while the app is closed: "on", "off", or "blocked" in Android's settings. */
        @JavascriptInterface
        public String messages() {
            return saved("quiet").equals("yes") ? "off" : NoticeService.allowed(MainActivity.this) ? "on" : "blocked";
        }

        @JavascriptInterface
        public void setMessages(boolean on) {
            link.edit().putString("quiet", on ? "no" : "yes").apply();
            runOnUiThread(() -> {
                if (!on) stopService(new Intent(MainActivity.this, NoticeService.class));
                else if (NoticeService.allowed(MainActivity.this)) NoticeService.start(MainActivity.this);
                else startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
            });
        }

        @JavascriptInterface
        public void awake(boolean on) {
            runOnUiThread(() -> web.setKeepScreenOn(on));
        }

        @JavascriptInterface
        public void sideways(boolean on) {
            runOnUiThread(() -> setRequestedOrientation(on ? ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE : ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED));
        }
    }

    private void back() {
        if (offline) finish();
        else web.evaluateJavascript("window.rioBack ? window.rioBack() : false", done -> { if (!"true".equals(done)) moveTaskToBack(true); });
    }

    @Override
    public void onBackPressed() {
        back();
    }

    private String saved(String name) {
        return link.saved(name);
    }

    private String origin() {
        return "https://" + host + ":" + Link.PORT + "/";
    }

    /** RioFlow on the PC opens the app with these when the user connects the phone. Another PC needs the user's yes. */
    private void takeLink(Intent intent) {
        String key = intent.getStringExtra("key"), host = intent.getStringExtra("host"), pin = intent.getStringExtra("pin");
        if (key == null || host == null || pin == null || !key.matches("[A-Za-z0-9_-]{43}")
            || !HOSTS.matcher(host).matches() || !pin.matches("[0-9a-f]{64}")) return;
        Runnable save = () -> {
            link.edit().putString("key", key).putString("hosts", host).putString("pin", pin).remove("noticed").apply();
            load();
        };
        if (saved("pin").isEmpty() || (saved("pin").equals(pin) && saved("key").equals(key))) save.run();
        else new AlertDialog.Builder(this).setTitle("Connect to a different RioFlow?")
            .setMessage("Only continue if you just pressed Connect phone on your PC (" + host + ").")
            .setPositiveButton("Connect", (d, w) -> save.run()).setNegativeButton("Cancel", null).show();
    }

    private void load() {
        if (saved("key").isEmpty()) {
            message("Connect RioFlow", "In RioFlow on your PC, open Settings, then Advanced, and press Connect phone.");
            return;
        }
        find(true);
    }

    /**
     * Look for the PC, and open RioFlow there. It keeps looking while the app is open, so a short gap mends itself.
     * After a change of network (always = false) an open page stays: it says itself that the PC isn't answering.
     */
    private void find(boolean always) {
        int mine = ++attempt;
        if (always) message("Connecting…", "Looking for RioFlow on your PC.");
        new Thread(() -> {
            for (int misses = 1; mine == attempt; misses++) {
                String found = link.reachable();
                if (!found.isEmpty()) {
                    runOnUiThread(() -> { if (mine == attempt && !isDestroyed()) open(found, always); });
                    return;
                }
                if (misses == 3) runOnUiThread(() -> { if (mine == attempt && !isDestroyed() && offline) unreachable(); });
                try { Thread.sleep(misses < 3 ? 1000 : 4000); } catch (InterruptedException e) { return; }
            }
        }).start();
    }

    private void open(String found, boolean always) {
        if (!always && !offline && found.equals(host)) return;
        host = found;
        offline = false;
        messages();
        web.clearHistory();
        web.loadUrl("about:blank");                       // a new #fragment alone would not reload the page
        web.loadUrl(origin() + "#t=" + saved("key") + "&c=" + saved("chat"));
    }

    private void unreachable() {
        message("Can't reach RioFlow", saved("hosts").contains(",100.") || saved("hosts").startsWith("100.")
            ? "Still trying. Check that the PC is on and awake with RioFlow running. Away from home, Tailscale must be connected on this phone and on the PC."
            : "Still trying. Check that the PC is on and awake with RioFlow running, and that this phone is on the same Wi-Fi. To use RioFlow from other networks, set up Tailscale: see Settings, Advanced in RioFlow on the PC.");
    }

    /** RioFlow is connected: let it send messages. Android asks the user the first time. */
    private void messages() {
        if (Build.VERSION.SDK_INT >= 33 && !NoticeService.allowed(this) && saved("asked").isEmpty()) {
            link.edit().putString("asked", "yes").apply();
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, ASK_MESSAGES);
        } else NoticeService.start(this);
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] names, int[] answers) {
        if (request == ASK_MESSAGES) NoticeService.start(this);
        if (request == ASK_MICROPHONE && listening != null) {
            if (answers.length > 0 && answers[0] == PackageManager.PERMISSION_GRANTED) listening.grant(listening.getResources());
            else listening.deny();
            listening = null;
        }
    }

    /** A notification was tapped: open the chat it is about. True when it named one. */
    private boolean openChat(Intent intent) {
        String chat = intent.getStringExtra("chat");
        if (chat == null || !chat.matches("[0-9a-f]{12}")) return false;
        intent.removeExtra("chat");
        link.edit().putString("chat", chat).apply();
        return true;
    }

    @Override
    protected void onStart() {
        super.onStart();
        NoticeService.appOpen = true;
        if (!host.isEmpty()) NoticeService.start(this);              // allowed in Android's settings meanwhile
    }

    @Override
    protected void onStop() {
        NoticeService.appOpen = false;
        attempt++;                                                   // stop looking: nobody is waiting
        super.onStop();
    }

    private void message(String title, String text) {
        offline = true;
        web.loadDataWithBaseURL(null, "<meta name=viewport content='width=device-width'><style>body{background:#1b1c1e;color:#ececec;"
            + "font:16px/1.5 sans-serif;display:grid;place-content:center;text-align:center;height:90vh;padding:0 28px}"
            + "p{color:#b4b6bb}a{background:#4cc9f0;color:#06222e;padding:12px;border-radius:12px;text-decoration:none;font-weight:600}</style>"
            + "<h2>" + title + "</h2><p>" + text + "</p><a href='rio://retry'>Try again</a>", "text/html", "utf-8", null);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        takeLink(intent);
        if (openChat(intent) && !offline) web.evaluateJavascript("typeof openChat === 'function' && openChat('" + saved("chat") + "')", null);
    }

    @Override
    protected void onRestart() {
        super.onRestart();
        if (!saved("key").isEmpty()) find(offline);                  // the PC's address can have changed meanwhile
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        if (request != PICK_FILES || picked == null) return;
        picked.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
        picked = null;
    }
}
