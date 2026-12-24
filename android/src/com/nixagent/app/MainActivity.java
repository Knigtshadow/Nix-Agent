package com.nixagent.app;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.Message;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final String PREFS = "nix_agent_prefs";
    private static final String KEY_SERVER_URL = "server_url";
    private static final int FILE_CHOOSER_REQ = 1001;

    private static final String[] DEFAULT_CANDIDATES = new String[] {
        // The PC running Nix Agent 2 on the local network. Loading the UI from
        // this server keeps the tablet wired to the project's core files.
        "http://192.168.100.114:8081",
        "http://127.0.0.1:8081",
        "http://127.0.0.1:8080",
        "http://localhost:8080"
    };

    private WebView webView;
    private LinearLayout splashOverlay;
    private TextView statusText;
    private ProgressBar progressBar;
    private LinearLayout manualBox;
    private EditText urlInput;
    private String activeBaseUrl = "http://127.0.0.1:8080";
    private ValueCallback<Uri[]> filePathCallback;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService executor = Executors.newSingleThreadExecutor();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        Window win = getWindow();
        win.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
        win.setStatusBarColor(Color.parseColor("#111114"));
        win.setNavigationBarColor(Color.parseColor("#111114"));

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#111114"));

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#111114"));
        configureWebView(webView);
        root.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        splashOverlay = buildSplashView();
        root.addView(splashOverlay, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        setContentView(root);
        discoverAndConnect(false);
    }

    private LinearLayout buildSplashView() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setPadding(64, 64, 64, 64);
        box.setBackgroundColor(Color.parseColor("#111114"));

        TextView title = new TextView(this);
        title.setText("Nix Agent 2.0");
        title.setTextColor(Color.WHITE);
        title.setTextSize(26);
        title.setGravity(Gravity.CENTER);
        box.addView(title);

        statusText = new TextView(this);
        statusText.setText("Connecting to Nix Agent engine…");
        statusText.setTextColor(Color.parseColor("#94A3B8"));
        statusText.setTextSize(14);
        statusText.setGravity(Gravity.CENTER);
        statusText.setPadding(0, 20, 0, 32);
        box.addView(statusText);

        progressBar = new ProgressBar(this);
        progressBar.setIndeterminate(true);
        box.addView(progressBar);

        manualBox = new LinearLayout(this);
        manualBox.setOrientation(LinearLayout.VERTICAL);
        manualBox.setGravity(Gravity.CENTER);
        manualBox.setPadding(0, 36, 0, 0);
        manualBox.setVisibility(View.GONE);

        urlInput = new EditText(this);
        urlInput.setHint("http://192.168.100.114:8081 or http://<lan-ip>:8081");
        urlInput.setTextColor(Color.WHITE);
        urlInput.setHintTextColor(Color.parseColor("#64748B"));
        urlInput.setSingleLine(true);
        urlInput.setBackgroundColor(Color.parseColor("#1E2028"));
        urlInput.setPadding(24, 18, 24, 18);
        LinearLayout.LayoutParams inpLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        inpLp.setMargins(0, 0, 0, 20);
        manualBox.addView(urlInput, inpLp);

        Button retryBtn = new Button(this);
        retryBtn.setText("Connect & Launch");
        retryBtn.setTextColor(Color.WHITE);
        retryBtn.setBackgroundColor(Color.parseColor("#2F71E3"));
        retryBtn.setOnClickListener(v -> {
            String custom = urlInput.getText().toString().trim();
            if (!custom.isEmpty()) {
                if (!custom.startsWith("http://") && !custom.startsWith("https://")) {
                    custom = "http://" + custom;
                }
                while (custom.endsWith("/")) {
                    custom = custom.substring(0, custom.length() - 1);
                }
                getSharedPreferences(PREFS, MODE_PRIVATE)
                        .edit().putString(KEY_SERVER_URL, custom).apply();
            }
            discoverAndConnect(false);
        });
        manualBox.addView(retryBtn);

        Button offlineBtn = new Button(this);
        offlineBtn.setText("Open Embedded UI");
        offlineBtn.setTextColor(Color.parseColor("#CBD5E1"));
        offlineBtn.setBackgroundColor(Color.parseColor("#23242B"));
        LinearLayout.LayoutParams offLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        offLp.setMargins(0, 16, 0, 0);
        offlineBtn.setOnClickListener(v -> {
            splashOverlay.setVisibility(View.GONE);
            webView.loadUrl("file:///android_asset/nix_ui.html");
        });
        manualBox.addView(offlineBtn, offLp);

        box.addView(manualBox);
        return box;
    }

    @SuppressWarnings("deprecation")
    private void configureWebView(WebView wv) {
        WebSettings s = wv.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        // OAuth providers (Nous Portal, Google, GitHub…) call window.open(). Without
        // multiple-window support the WebView silently drops or traps that navigation
        // inside the app, which breaks the Portal's Vercel security checkpoint.
        // onCreateWindow below forwards every popup to the real external browser.
        s.setSupportMultipleWindows(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);
        s.setAllowFileAccessFromFileURLs(false);
        s.setAllowUniversalAccessFromFileURLs(false);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(true);
        s.setBuiltInZoomControls(false);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            s.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        }
        if (Build.VERSION.SDK_INT >= 33) {
            s.setAlgorithmicDarkeningAllowed(false);
        }

        wv.addJavascriptInterface(new NixBridge(), "NixAndroid");

        wv.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (request != null && request.getUrl() != null && request.isForMainFrame()) {
                    String u = request.getUrl().toString();
                    if (isExternalAuthOrPortalUrl(u)) {
                        openInExternalChrome(u);
                        return true;
                    }
                }
                return false;
            }

            @SuppressWarnings("deprecation")
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                if (url != null && isExternalAuthOrPortalUrl(url)) {
                    openInExternalChrome(url);
                    return true;
                }
                return false;
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                if (url != null && isExternalAuthOrPortalUrl(url)) {
                    view.stopLoading();
                    if (view.canGoBack()) {
                        view.goBack();
                    }
                    openInExternalChrome(url);
                    return;
                }
                super.onPageStarted(view, url, favicon);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                if (url != null && (url.startsWith("http://") || url.startsWith("https://") || url.startsWith("file:///android_asset/"))) {
                    splashOverlay.setVisibility(View.GONE);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    mainHandler.post(() -> {
                        splashOverlay.setVisibility(View.VISIBLE);
                        statusText.setText("Reconnecting to Nix Agent server…");
                        mainHandler.postDelayed(() -> discoverAndConnect(true), 1500);
                    });
                }
            }
        });

        wv.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onCreateWindow(WebView view, boolean isDialog, boolean isUserGesture, Message resultMsg) {
                if (resultMsg == null) return false;
                // Prefer the URL the user actually clicked (target="_blank" links).
                WebView.HitTestResult hit = view.getHitTestResult();
                String hitUrl = hit != null ? hit.getExtra() : null;
                if (hitUrl != null && isExternalAuthOrPortalUrl(hitUrl)) {
                    openInExternalChrome(hitUrl);
                    return false;
                }
                // For JavaScript window.open() there is no hit-test URL. Create a
                // throwaway WebView, intercept its first navigation, and send that URL
                // to the device browser instead of rendering it inside Nix Agent.
                WebView popup = new WebView(MainActivity.this);
                final boolean[] opened = {false};
                popup.setWebViewClient(new WebViewClient() {
                    private boolean forward(String url, final WebView v) {
                        if (!opened[0] && url != null && !url.startsWith("about:")) {
                            opened[0] = true;
                            openInExternalChrome(url);
                            mainHandler.post(() -> {
                                try {
                                    v.stopLoading();
                                    v.destroy();
                                } catch (Exception ignored) {
                                }
                            });
                        }
                        return true;
                    }

                    @Override
                    public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                        return forward(req != null && req.getUrl() != null ? req.getUrl().toString() : null, v);
                    }

                    @SuppressWarnings("deprecation")
                    @Override
                    public boolean shouldOverrideUrlLoading(WebView v, String url) {
                        return forward(url, v);
                    }

                    @Override
                    public void onPageStarted(WebView v, String url, android.graphics.Bitmap favicon) {
                        forward(url, v);
                    }
                });
                WebView.WebViewTransport transport = (WebView.WebViewTransport) resultMsg.obj;
                transport.setWebView(popup);
                resultMsg.sendToTarget();
                return true;
            }

            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                mainHandler.post(() -> {
                    Uri origin = request.getOrigin();
                    String originStr = origin != null ? origin.toString() : "";
                    if (activeBaseUrl == null || !originStr.startsWith(activeBaseUrl)) {
                        try {
                            request.deny();
                        } catch (Exception ignored) {
                        }
                        return;
                    }
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M &&
                            checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                        requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1002);
                    }
                    try {
                        java.util.List<String> allowed = new java.util.ArrayList<>();
                        for (String r : request.getResources()) {
                            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r)) {
                                allowed.add(r);
                            }
                        }
                        if (!allowed.isEmpty()) {
                            request.grant(allowed.toArray(new String[0]));
                        } else {
                            request.deny();
                        }
                    } catch (Exception ignored) {
                    }
                });
            }

            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                }
                filePathCallback = cb;
                try {
                    Intent intent = params.createIntent();
                    startActivityForResult(intent, FILE_CHOOSER_REQ);
                    return true;
                } catch (Exception e) {
                    filePathCallback = null;
                    return false;
                }
            }
        });
    }

    private void discoverAndConnect(boolean silent) {
        if (!silent) {
            splashOverlay.setVisibility(View.VISIBLE);
            manualBox.setVisibility(View.GONE);
            progressBar.setVisibility(View.VISIBLE);
            statusText.setText("Connecting to Nix Agent engine…");
        }
        executor.execute(() -> {
            List<String> candidates = new ArrayList<>();
            SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
            String saved = prefs.getString(KEY_SERVER_URL, "");
            if (saved != null && !saved.trim().isEmpty()) {
                candidates.add(saved.trim());
            }
            for (String c : DEFAULT_CANDIDATES) {
                if (!candidates.contains(c)) {
                    candidates.add(c);
                }
            }

            String found = null;
            for (String base : candidates) {
                if (isHealthy(base)) {
                    found = base;
                    break;
                }
            }

            final String target = found;
            mainHandler.post(() -> {
                if (target != null) {
                    activeBaseUrl = target;
                    statusText.setText("Connected: " + target);
                    webView.loadUrl(target + "/?app=android&v=" + System.currentTimeMillis());
                } else {
                    progressBar.setVisibility(View.GONE);
                    statusText.setText("Nix Agent server not reachable yet.\nStart Nix Agent or enter server URL below:");
                    if (urlInput.getText().length() == 0) {
                        urlInput.setText("http://192.168.100.114:8081");
                    }
                    manualBox.setVisibility(View.VISIBLE);
                }
            });
        });
    }

    private boolean isHealthy(String baseUrl) {
        HttpURLConnection conn = null;
        try {
            URL url = new URL(baseUrl + "/api/health");
            conn = (HttpURLConnection) url.openConnection();
            conn.setConnectTimeout(1500);
            conn.setReadTimeout(1500);
            conn.setRequestMethod("GET");
            int code = conn.getResponseCode();
            return code == 200;
        } catch (Exception e) {
            return false;
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == FILE_CHOOSER_REQ) {
            if (filePathCallback != null) {
                Uri[] results = WebChromeClient.FileChooserParams.parseResult(resultCode, data);
                filePathCallback.onReceiveValue(results);
                filePathCallback = null;
            }
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    public void onBackPressed() {
        if (webView != null) {
            webView.evaluateJavascript("window.nixNavigateBack ? String(window.nixNavigateBack()) : 'false'", val -> {
                if ("\"true\"".equals(val) || "true".equals(val)) {
                    return;
                }
                if (webView.canGoBack()) {
                    webView.goBack();
                } else {
                    MainActivity.super.onBackPressed();
                }
            });
            return;
        }
        super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        executor.shutdownNow();
        super.onDestroy();
    }

    private boolean isExternalAuthOrPortalUrl(String url) {
        if (url == null) return false;
        String low = url.trim().toLowerCase();
        if (low.startsWith("intent://")) return true;
        if (!low.startsWith("http://") && !low.startsWith("https://")) return false;
        if (low.contains("portal.nousresearch.com") || low.contains("accounts.google.com") ||
                low.contains("github.com/login") || low.contains("auth0.com") || low.contains("privy.io")) {
            return true;
        }
        try {
            Uri uri = Uri.parse(url);
            String host = uri.getHost();
            if (host == null) return false;
            String h = host.toLowerCase();
            if (h.equals("127.0.0.1") || h.equals("localhost") || h.startsWith("10.") ||
                    h.startsWith("192.168.") || h.startsWith("172.")) {
                return false;
            }
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    private void openInExternalChrome(String url) {
        if (url == null || url.trim().isEmpty()) return;
        final String targetUrl = url.trim();
        mainHandler.post(() -> {
            try {
                if (targetUrl.startsWith("intent://")) {
                    Intent parsed = Intent.parseUri(targetUrl, Intent.URI_INTENT_SCHEME);
                    parsed.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(parsed);
                    return;
                }
            } catch (Exception ignored) {
            }
            try {
                Intent chromeIntent = new Intent(Intent.ACTION_VIEW, Uri.parse(targetUrl));
                chromeIntent.addCategory(Intent.CATEGORY_BROWSABLE);
                chromeIntent.setPackage("com.android.chrome");
                chromeIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(chromeIntent);
                return;
            } catch (Exception ignored) {
            }
            try {
                Intent fallbackIntent = new Intent(Intent.ACTION_VIEW, Uri.parse(targetUrl));
                fallbackIntent.addCategory(Intent.CATEGORY_BROWSABLE);
                fallbackIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(fallbackIntent);
            } catch (Exception e) {
                Toast.makeText(MainActivity.this, "Could not open external browser: " + e.getMessage(), Toast.LENGTH_LONG).show();
            }
        });
    }

    private class NixBridge {
        @JavascriptInterface
        public boolean isNativeApp() { return true; }

        @JavascriptInterface
        public String getVersion() {
            try {
                return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
            } catch (Exception e) {
                return "2.8";
            }
        }

        @JavascriptInterface
        public void notifyUpdate(String title, String message) {
            mainHandler.post(() -> Toast.makeText(
                MainActivity.this,
                (title != null && !title.isEmpty() ? title + ": " : "Nix Agent Update: ") + (message != null ? message : "New update package available"),
                Toast.LENGTH_LONG
            ).show());
        }

        @JavascriptInterface
        public void openExternalChrome(String url) {
            openInExternalChrome(url);
        }

        @JavascriptInterface
        public void openExternal(String url) {
            openInExternalChrome(url);
        }

        @JavascriptInterface
        public void installApk(String apkPathOrUrl) {
            executor.execute(() -> {
                try {
                    String fullUrl = apkPathOrUrl;
                    if (fullUrl == null || fullUrl.trim().isEmpty()) {
                        fullUrl = activeBaseUrl + "/Nix-Agent.apk";
                    } else if (fullUrl.startsWith("/")) {
                        fullUrl = activeBaseUrl + fullUrl;
                    }
                    if (activeBaseUrl == null || !fullUrl.startsWith(activeBaseUrl + "/")) {
                        throw new SecurityException("APK URL must originate from active Nix server");
                    }
                    URL url = new URL(fullUrl);
                    HttpURLConnection conn = (HttpURLConnection) url.openConnection();
                    conn.setConnectTimeout(10000);
                    conn.setReadTimeout(30000);
                    if (conn.getResponseCode() != 200) {
                        throw new Exception("HTTP " + conn.getResponseCode());
                    }
                    File out = new File(getFilesDir(), "Nix-Agent-update.apk");
                    try (InputStream in = conn.getInputStream(); FileOutputStream fos = new FileOutputStream(out)) {
                        byte[] buf = new byte[16384];
                        int n;
                        while ((n = in.read(buf)) > 0) {
                            fos.write(buf, 0, n);
                        }
                    }
                    Uri apkUri = Uri.parse("content://com.nixagent.app.apkprovider/Nix-Agent-update.apk");
                    Intent intent = new Intent(Intent.ACTION_VIEW);
                    intent.setDataAndType(apkUri, "application/vnd.android.package-archive");
                    intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    mainHandler.post(() -> startActivity(intent));
                } catch (Exception e) {
                    mainHandler.post(() -> Toast.makeText(MainActivity.this, "APK install error: " + e.getMessage(), Toast.LENGTH_LONG).show());
                }
            });
        }

        @JavascriptInterface
        public String getServerUrl() { return activeBaseUrl; }

        @JavascriptInterface
        public void setServerUrl(String url) {
            if (url == null || url.trim().isEmpty()) return;
            String clean = url.trim();
            while (clean.endsWith("/")) clean = clean.substring(0, clean.length() - 1);
            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString(KEY_SERVER_URL, clean).apply();
            mainHandler.post(() -> discoverAndConnect(false));
        }

        @JavascriptInterface
        public void toast(String msg) {
            mainHandler.post(() -> Toast.makeText(MainActivity.this, msg, Toast.LENGTH_SHORT).show());
        }

        @JavascriptInterface
        public void reload() {
            mainHandler.post(() -> webView.reload());
        }
    }
}
