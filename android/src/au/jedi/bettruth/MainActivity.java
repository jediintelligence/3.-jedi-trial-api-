package au.jedi.bettruth;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.SystemClock;
import android.provider.Settings;
import android.webkit.JavascriptInterface;
import android.webkit.DownloadListener;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/** The JEDI app: the screens in a WebView, the data from the JEDI server. */
public class MainActivity extends Activity {
    private static final String HOST = "jedi-trial-api.onrender.com";
    private static final String HOME = "https://" + HOST + "/";
    private static final int BUILD = 4;           // matches versionCode
    private static final long STALE_MS = 60000;   // away this long: load the screens again
    private WebView view;
    private long leftAt;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        view = new WebView(this);
        view.setBackgroundColor(Color.rgb(5, 5, 5));
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        // Follow the phone's text size, up to the 1.3 the layout is tested at.
        settings.setTextZoom(Math.round(Math.min(getResources().getConfiguration().fontScale, 1.3f) * 100));
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        final SharedPreferences prefs = getSharedPreferences("jedi", MODE_PRIVATE);
        view.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView v, String url) {
                // Once per new build: drop saved screens, keep the sign-in.
                if (prefs.getInt("build", 0) != BUILD && url.startsWith(HOME)) {
                    prefs.edit().putInt("build", BUILD).apply();
                    v.evaluateJavascript("window.caches&&caches.keys().then(function(k){return Promise.all("
                            + "k.map(function(n){return caches.delete(n)}))}).then(function(){location.reload()})", null);
                }
            }

            // Called from Android 7 (API 24); the platform 23 jar does not declare it.
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if ("https".equals(uri.getScheme()) && HOST.equals(uri.getHost())) {
                    return false;
                }
                try {  // operator sites, the help line and email open outside the app
                    startActivity(new Intent(Intent.ACTION_VIEW, uri));
                } catch (ActivityNotFoundException ignored) {
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    v.loadData("<body style='background:%23050505;color:%23E8C87A;font-family:sans-serif;"
                            + "text-align:center;padding-top:40vh'><h2>No connection</h2>"
                            + "<a style='color:%23E8C87A' href='" + HOME + "'>Try again</a></body>",
                            "text/html", "utf-8");
                }
            }
        });
        view.addJavascriptInterface(new Phone(), "JediApp");  // only our own pages load here
        view.setDownloadListener(new DownloadListener() {
            @Override  // an update file: hand it to the browser to download
            public void onDownloadStart(String url, String agent, String disposition, String type, long size) {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            }
        });
        setContentView(view);
        view.loadUrl(HOME);
    }

    /** What the page may ask of the phone: an id that survives a reinstall. */
    private final class Phone {
        @JavascriptInterface
        public String deviceId() {
            return Settings.Secure.getString(getContentResolver(), Settings.Secure.ANDROID_ID);
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        leftAt = SystemClock.elapsedRealtime();
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (leftAt > 0 && SystemClock.elapsedRealtime() - leftAt > STALE_MS) {
            view.reload();
        }
    }

    @Override
    public void onBackPressed() {
        if (view.canGoBack()) {
            view.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
