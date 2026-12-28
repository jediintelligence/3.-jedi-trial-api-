package au.jedi.bettruth;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/** The JEDI app: the screens in a WebView, the data from the JEDI server. */
public class MainActivity extends Activity {
    private static final String HOST = "jedi-trial-api.onrender.com";
    private static final String HOME = "https://" + HOST + "/";
    private WebView view;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        view = new WebView(this);
        view.setBackgroundColor(Color.rgb(5, 5, 5));
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        view.setWebViewClient(new WebViewClient() {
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
        setContentView(view);
        view.loadUrl(HOME);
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
