package org.meshalert.hub;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.Configuration;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.os.Build;
import android.security.KeyChain;
import android.view.Gravity;
import android.view.View;
import android.webkit.*;
import android.widget.*;
import java.net.URI;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;

public final class MainActivity extends Activity {
    private static final int PICK_FILE=11;
    private static final int BG=0xff0d141e, CARD=0xff152333, TEXT=0xffeaf1f7, MUTED=0xffa3b2c5, MINT=0xff78d6b7;
    private SharedPreferences prefs;
    private URI endpoint;
    private WebView web;
    private ProgressBar progress;
    private TextView host, errorMessage;
    private LinearLayout root, toolbar;
    private ScrollView errorView;
    private int scale=0, toolbarKey=-1;
    private boolean compact=false, fitWidth=true;
    private ValueCallback<Uri[]> chooser;
    private boolean failed=false, certEnabled=false;
    private String lastPage="/";

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        prefs=getSharedPreferences("connection",MODE_PRIVATE);
        try { endpoint=Endpoint.parse(prefs.getString("origin",Endpoint.PUBLIC)); }
        catch(IllegalArgumentException ex){endpoint=Endpoint.parse(Endpoint.PUBLIC);}
        certEnabled=prefs.getBoolean("client_cert",false);
        scale=DisplayPolicy.safeScale(prefs.getInt("text_scale",0));
        compact=prefs.getBoolean("compact_toolbar",false);
        fitWidth=prefs.getBoolean("fit_width",true);
        buildUi();
        configureWeb();
        if(endpoint.toString().equals(Endpoint.PUBLIC)) connectionDialog();
        else if(state==null || web.restoreState(state)==null || !Endpoint.matches(endpoint,web.getUrl())) go("/");
    }

    private int dp(float v){return Math.round(v*getResources().getDisplayMetrics().density);}
    private GradientDrawable shape(int color,int radius){
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;
    }
    private TextView label(String t,int size,int color){
        TextView v=new TextView(this);v.setText(t);v.setTextSize(size);v.setTextColor(color);return v;
    }
    private Button btn(String t,View.OnClickListener action){
        Button b=new Button(this);b.setText(t);b.setTextColor(TEXT);b.setTextSize(14);b.setAllCaps(false);
        b.setMinHeight(dp(48));b.setMinimumHeight(dp(48));b.setMinWidth(0);b.setMinimumWidth(0);
        b.setPadding(dp(10),dp(8),dp(10),dp(8));b.setBackground(shape(CARD,9));b.setOnClickListener(action);
        return b;
    }
    private void addNav(LinearLayout row,String t,String description,int icon,boolean iconOnly,View.OnClickListener action){
        final View button;
        if(iconOnly){
            ImageButton b=new ImageButton(this);
            b.setImageResource(icon);b.setScaleType(ImageView.ScaleType.CENTER);b.setBackground(shape(CARD,9));
            b.setMinimumHeight(dp(48));b.setMinimumWidth(dp(48));b.setPadding(dp(8),dp(8),dp(8),dp(8));
            b.setOnClickListener(action);button=b;
        }else{
            Button b=btn(t,action);b.setTextSize(13);b.setPadding(dp(4),dp(8),dp(4),dp(8));b.setSingleLine(true);button=b;
        }
        button.setContentDescription(description);
        if(Build.VERSION.SDK_INT>=26)button.setTooltipText(description);
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1f);lp.setMargins(dp(3),0,dp(3),0);
        row.addView(button,lp);
    }
    private LinearLayout branding(){
        LinearLayout branding=new LinearLayout(this);branding.setGravity(Gravity.CENTER_VERTICAL);
        ImageView icon=new ImageView(this);icon.setImageResource(R.drawable.ic_launcher);
        icon.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        branding.addView(icon,new LinearLayout.LayoutParams(dp(36),dp(36)));
        LinearLayout words=new LinearLayout(this);words.setOrientation(LinearLayout.VERTICAL);words.setPadding(dp(10),0,0,0);
        TextView title=label("MeshAlertHub",17,TEXT);title.setTypeface(null,Typeface.BOLD);
        title.setMaxLines(2);title.setEllipsize(android.text.TextUtils.TruncateAt.END);words.addView(title);
        host=label("",11,MUTED);host.setMaxLines(1);host.setEllipsize(android.text.TextUtils.TruncateAt.END);words.addView(host);
        branding.addView(words,new LinearLayout.LayoutParams(0,-2,1));updateHost();return branding;
    }
    private LinearLayout navRow(boolean icons,int begin,int end){
        LinearLayout row=new LinearLayout(this);row.setGravity(Gravity.CENTER_VERTICAL);
        String[] labels={"Start","Panel","Odśwież","Opcje"};
        String[] desc={"Widok publiczny","Panel administracyjny","Odśwież stronę","Opcje aplikacji"};
        int[] drawables={R.drawable.nav_home,R.drawable.nav_panel,R.drawable.nav_refresh,R.drawable.nav_options};
        // The root now resumes a valid session; Start intentionally remains public.
        View.OnClickListener[] actions={v->go("/status"),v->go("/admin"),v->retry(),this::optionsMenu};
        for(int i=begin;i<end;i++)addNav(row,labels[i],desc[i],drawables[i],icons,actions[i]);
        return row;
    }
    private void updateToolbar(boolean force){
        Configuration conf=getResources().getConfiguration();
        int width=root.getWidth()>0?Math.round(root.getWidth()/getResources().getDisplayMetrics().density):conf.screenWidthDp;
        int height=conf.screenHeightDp;
        int mode=DisplayPolicy.mode(width,height,conf.fontScale,compact);
        boolean icons=DisplayPolicy.iconOnly(width,conf.fontScale,mode);
        int rows=DisplayPolicy.rows(width);
        int key=mode*100+(icons?10:0)+rows;
        if(!force&&key==toolbarKey)return;
        toolbarKey=key;toolbar.removeAllViews();host=null;
        toolbar.setOrientation(mode==DisplayPolicy.WIDE?LinearLayout.HORIZONTAL:LinearLayout.VERTICAL);
        toolbar.setGravity(Gravity.CENTER_VERTICAL);
        toolbar.setPadding(dp(8),dp(mode==DisplayPolicy.COMPACT?4:8),dp(8),dp(mode==DisplayPolicy.COMPACT?4:8));
        if(mode!=DisplayPolicy.COMPACT){
            LinearLayout b=branding();
            if(mode==DisplayPolicy.WIDE)toolbar.addView(b,new LinearLayout.LayoutParams(0,-2,2f));
            else{
                LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.bottomMargin=dp(8);lp.leftMargin=dp(5);lp.rightMargin=dp(5);toolbar.addView(b,lp);
            }
        }
        if(rows==2){
            toolbar.addView(navRow(true,0,2),new LinearLayout.LayoutParams(-1,-2));
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(4);
            toolbar.addView(navRow(true,2,4),lp);
        }else if(mode==DisplayPolicy.WIDE)toolbar.addView(navRow(icons,0,4),new LinearLayout.LayoutParams(0,-2,3f));
        else toolbar.addView(navRow(icons,0,4),new LinearLayout.LayoutParams(-1,-2));
    }
    private void buildUi(){
        root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);root.setBackgroundColor(BG);
        toolbar=new LinearLayout(this);toolbar.setBackgroundColor(0xff111b26);root.addView(toolbar,new LinearLayout.LayoutParams(-1,-2));
        progress=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);
        progress.setMax(100);progress.setProgressTintList(android.content.res.ColorStateList.valueOf(MINT));root.addView(progress,new LinearLayout.LayoutParams(-1,dp(3)));
        FrameLayout content=new FrameLayout(this);
        web=new WebView(this);web.setBackgroundColor(BG);content.addView(web,new FrameLayout.LayoutParams(-1,-1));
        errorView=new ScrollView(this);errorView.setFillViewport(true);errorView.setBackgroundColor(BG);errorView.setClickable(true);
        LinearLayout details=new LinearLayout(this);details.setOrientation(LinearLayout.VERTICAL);details.setGravity(Gravity.CENTER);
        details.setPadding(dp(20),dp(16),dp(20),dp(16));
        TextView heading=label("Nie udało się połączyć",21,TEXT);heading.setTypeface(null,Typeface.BOLD);heading.setGravity(Gravity.CENTER);details.addView(heading);
        errorMessage=label("",14,MUTED);errorMessage.setGravity(Gravity.CENTER);errorMessage.setPadding(0,dp(14),0,dp(20));details.addView(errorMessage);
        Button again=btn("Spróbuj ponownie",v->retry());again.setBackground(shape(MINT,9));again.setTextColor(BG);details.addView(again,new LinearLayout.LayoutParams(-1,-2));
        Button change=btn("Zmień połączenie",v->connectionDialog());LinearLayout.LayoutParams cp=new LinearLayout.LayoutParams(-1,-2);cp.topMargin=dp(10);details.addView(change,cp);
        errorView.addView(details,new ScrollView.LayoutParams(-1,-2));
        errorView.setVisibility(View.GONE);content.addView(errorView,new FrameLayout.LayoutParams(-1,-1));
        root.addView(content,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(root);updateToolbar(true);
        root.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->{if(r-l!=or-ol)root.post(()->updateToolbar(false));});
    }
    private void updateHost(){if(host!=null)host.setText(endpoint.toString().equals(Endpoint.PUBLIC)?"Ustaw adres serwera":"HTTPS · "+endpoint.getAuthority());}
    private void applyDisplay(){
        if(web==null)return;
        web.getSettings().setTextZoom(DisplayPolicy.textZoom(scale,getResources().getConfiguration().fontScale));
        web.getSettings().setLoadWithOverviewMode(fitWidth);
    }
    private void optionsMenu(View anchor){
        PopupMenu menu=new PopupMenu(this,anchor);
        menu.getMenu().add(0,1,0,"Połączenie z botem");
        menu.getMenu().add(0,2,1,"Rozmiar i układ");
        menu.getMenu().add(0,3,2,"Dopasuj widok od nowa");
        menu.getMenu().add(0,4,3,"Otwórz w przeglądarce");
        menu.setOnMenuItemClickListener(item->{
            switch(item.getItemId()){
                case 1:connectionDialog();return true;
                case 2:displayDialog();return true;
                case 3:web.setInitialScale(0);retry();return true;
                case 4:openExternal(endpoint.toString()+currentPage());return true;
                default:return false;
            }
        });
        menu.show();
    }
    private ScrollView dialogScroll(LinearLayout box){
        ScrollView scroll=new ScrollView(this);scroll.setFillViewport(false);scroll.addView(box,new ScrollView.LayoutParams(-1,-2));return scroll;
    }
    private void displayDialog(){
        LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(6),dp(20),dp(8));
        TextView description=label("Rozmiar tekstu strony",15,TEXT);description.setTypeface(null,Typeface.BOLD);box.addView(description);
        String[] names=new String[DisplayPolicy.SCALES.length];int chosen=0;
        for(int i=0;i<names.length;i++){
            int v=DisplayPolicy.SCALES[i];names[i]=v==0?"Automatyczny (system)":v+"%";
            if(v==scale)chosen=i;
        }
        Spinner sizes=new Spinner(this,Spinner.MODE_DIALOG);
        ArrayAdapter<String> adapter=new ArrayAdapter<>(this,android.R.layout.simple_spinner_item,names);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);sizes.setAdapter(adapter);sizes.setSelection(chosen);
        sizes.setMinimumHeight(dp(48));box.addView(sizes,new LinearLayout.LayoutParams(-1,-2));
        TextView note=label("Możesz również powiększać stronę dwoma palcami. Układ jest dopasowany do szerokości ekranu.",13,MUTED);
        note.setPadding(0,dp(6),0,dp(12));box.addView(note);
        CheckBox compactBar=new CheckBox(this);compactBar.setText("Zawsze kompaktowy pasek");compactBar.setChecked(compact);box.addView(compactBar);
        CheckBox overview=new CheckBox(this);overview.setText("Dopasuj szerokie strony do ekranu");overview.setChecked(fitWidth);box.addView(overview);
        TextView hint=label("Po obróceniu telefonu lub w małym oknie pasek dopasowuje się automatycznie. Jeśli strona jest za mała, zwiększ tekst lub wyłącz dopasowanie szerokich stron.",13,MUTED);
        hint.setPadding(0,dp(8),0,dp(8));box.addView(hint);
        AlertDialog d=new AlertDialog.Builder(this).setTitle("Rozmiar i układ").setView(dialogScroll(box))
            .setNegativeButton("Anuluj",null).setNeutralButton("Domyślne",null).setPositiveButton("Zapisz",null).create();
        d.setOnShowListener(v->{
            d.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener(x->{sizes.setSelection(0);compactBar.setChecked(false);overview.setChecked(true);});
            d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(x->{
                int selection=sizes.getSelectedItemPosition();
                scale=DisplayPolicy.safeScale(selection<0?0:DisplayPolicy.SCALES[selection]);
                compact=compactBar.isChecked();boolean refit=fitWidth!=overview.isChecked();fitWidth=overview.isChecked();
                prefs.edit().putInt("text_scale",scale).putBoolean("compact_toolbar",compact).putBoolean("fit_width",fitWidth).apply();
                applyDisplay();updateToolbar(true);d.dismiss();
                if(refit){web.setInitialScale(0);retry();}
            });
        });
        d.show();
    }
    private void configureWeb(){
        WebSettings s=web.getSettings();
        s.setJavaScriptEnabled(true);s.setDomStorageEnabled(true);s.setAllowFileAccess(false);s.setAllowContentAccess(false);
        s.setAllowFileAccessFromFileURLs(false);s.setAllowUniversalAccessFromFileURLs(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setJavaScriptCanOpenWindowsAutomatically(false);s.setSupportMultipleWindows(false);
        s.setMediaPlaybackRequiresUserGesture(true);s.setSupportZoom(true);s.setBuiltInZoomControls(true);s.setDisplayZoomControls(false);
        s.setUseWideViewPort(true);applyDisplay();
        if(Build.VERSION.SDK_INT>=26)s.setSafeBrowsingEnabled(true);
        WebView.setWebContentsDebuggingEnabled(false);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
        web.setWebViewClient(new WebViewClient(){
            @Override public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest r){
                if(!r.isForMainFrame())return !"https".equalsIgnoreCase(r.getUrl().getScheme());
                String url=r.getUrl().toString();
                if(Endpoint.matches(endpoint,url))return false;
                if("https".equalsIgnoreCase(r.getUrl().getScheme())&&r.hasGesture())openExternal(url);
                return true;
            }
            @Override public boolean shouldOverrideUrlLoading(WebView w,String url){
                return !Endpoint.matches(endpoint,url);
            }
            @Override public void onPageStarted(WebView w,String url,android.graphics.Bitmap icon){
                if(!Endpoint.matches(endpoint,url)){w.stopLoading();return;}
                failed=false;errorView.setVisibility(View.GONE);progress.setVisibility(View.VISIBLE);
                try{URI u=new URI(url);lastPage=u.getRawPath()==null||u.getRawPath().isEmpty()?"/":u.getRawPath()+(u.getRawQuery()!=null?"?"+u.getRawQuery():"");}catch(Exception ignored){}
            }
            @Override public void onPageFinished(WebView w,String url){
                progress.setVisibility(View.INVISIBLE);CookieManager.getInstance().flush();
            }
            @Override public void onReceivedError(WebView w,WebResourceRequest req,WebResourceError e){
                if(req.isForMainFrame()&&!failed)showError("Sprawdź połączenie Wi-Fi, dane mobilne lub WireGuard oraz adres i port serwera.");
            }
            @Override public void onReceivedHttpError(WebView w,WebResourceRequest req,WebResourceResponse r){
                if(req.isForMainFrame()&&r.getStatusCode()==403)showError("Serwer odrzucił dostęp (403). Sprawdź konfigurację 2FA, wymagania certyfikatu klienta i uprawnienia bramy.");
            }
            @Override public void onReceivedSslError(WebView w,SslErrorHandler h,SslError e){
                h.cancel();
                if(e.getUrl()!=null&&Endpoint.matches(endpoint,e.getUrl()))showError("Certyfikat HTTPS nie jest zaufany lub stracił ważność. Sprawdź certyfikat serwera i datę urządzenia. Dla lokalnego IP zainstaluj właściwy lokalny CA. Aplikacja nie omija weryfikacji TLS.");
            }
            @Override public void onReceivedClientCertRequest(WebView w,ClientCertRequest r){
                if(!certEnabled || !endpoint.getHost().equalsIgnoreCase(r.getHost()) || Endpoint.port(endpoint)!=r.getPort()){r.ignore();return;}
                KeyChain.choosePrivateKeyAlias(MainActivity.this,alias->{
                    if(alias==null){runOnUiThread(r::ignore);return;}
                    new Thread(()->{
                        try{
                            PrivateKey key=KeyChain.getPrivateKey(MainActivity.this,alias);
                            X509Certificate[] chain=KeyChain.getCertificateChain(MainActivity.this,alias);
                            runOnUiThread(()->{if(key!=null&&chain!=null&&chain.length>0&&certEnabled&&endpoint.getHost().equalsIgnoreCase(r.getHost())&&Endpoint.port(endpoint)==r.getPort())r.proceed(key,chain);else r.ignore();});
                        }catch(Exception e){runOnUiThread(r::ignore);}
                    },"client-cert").start();
                },r.getKeyTypes(),r.getPrincipals(),r.getHost(),r.getPort(),null);
            }
        });
        web.setWebChromeClient(new WebChromeClient(){
            @Override public void onProgressChanged(WebView w,int value){progress.setProgress(value);progress.setVisibility(value>=100||failed?View.INVISIBLE:View.VISIBLE);}
            @Override public boolean onShowFileChooser(WebView w,ValueCallback<Uri[]> cb,FileChooserParams params){
                if(!Endpoint.matches(endpoint,w.getUrl())){cb.onReceiveValue(null);return true;}
                if(chooser!=null)chooser.onReceiveValue(null);chooser=cb;
                try{startActivityForResult(params.createIntent(),PICK_FILE);}catch(Exception e){chooser.onReceiveValue(null);chooser=null;Toast.makeText(MainActivity.this,"Brak selektora plików",Toast.LENGTH_SHORT).show();}
                return true;
            }
            @Override public void onPermissionRequest(PermissionRequest r){r.deny();}
        });
    }
    private void showError(String message){failed=true;progress.setVisibility(View.INVISIBLE);errorMessage.setText(message);errorView.setVisibility(View.VISIBLE);}
    private void go(String path){if(endpoint.toString().equals(Endpoint.PUBLIC)){connectionDialog();return;}lastPage=path;failed=false;errorView.setVisibility(View.GONE);web.loadUrl(endpoint.toString()+path);}
    private String currentPage(){
        String raw=web.getUrl();
        if(Endpoint.matches(endpoint,raw))try{
            URI u=new URI(raw);String path=u.getRawPath();
            return (path==null||path.isEmpty()?"/":path)+(u.getRawQuery()==null?"":"?"+u.getRawQuery())+(u.getRawFragment()==null?"":"#"+u.getRawFragment());
        }catch(Exception ignored){}
        return lastPage;
    }
    private void retry(){go(failed?lastPage:currentPage());}
    private void openExternal(String url){
        try{
            Uri u=Uri.parse(url);if(!"https".equalsIgnoreCase(u.getScheme())||u.getHost()==null)return;
            Intent i=new Intent(Intent.ACTION_VIEW,u);i.addCategory(Intent.CATEGORY_BROWSABLE);startActivity(i);
        }catch(Exception e){Toast.makeText(this,"Brak przeglądarki do otwarcia linku.",Toast.LENGTH_SHORT).show();}
    }
    private void connectionDialog(){
        LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(6),dp(20),dp(4));
        TextView note=label("Wybierz adres serwera. Dostęp lokalny wymaga zaufanego certyfikatu HTTPS.",13,MUTED);box.addView(note);
        EditText address=new EditText(this);address.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);
        address.setText(endpoint.toString().equals(Endpoint.PUBLIC)?"":endpoint.toString());address.setHint("https://twoj-serwer.example");address.setSingleLine(true);address.setSelectAllOnFocus(true);
        Button pub=btn("Przykład HTTPS",v->address.setText("https://twoj-serwer.example"));
        Button lan=btn("Przykład LAN / WireGuard",v->address.setText(Endpoint.LOCAL));
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(8);box.addView(pub,p);
        LinearLayout.LayoutParams p2=new LinearLayout.LayoutParams(-1,-2);p2.topMargin=dp(8);box.addView(lan,p2);
        box.addView(address,new LinearLayout.LayoutParams(-1,-2));
        CheckBox cert=new CheckBox(this);cert.setText("Używaj certyfikatu klienta z Androida");cert.setChecked(certEnabled);box.addView(cert);
        Button browser=btn("Otwórz aktualny panel w przeglądarce",v->openExternal(endpoint.toString()+currentPage()));box.addView(browser,new LinearLayout.LayoutParams(-1,-2));
        AlertDialog d=new AlertDialog.Builder(this).setTitle("Połączenie z botem").setView(dialogScroll(box))
            .setNegativeButton("Anuluj",null).setPositiveButton("Połącz",null).create();
        d.setOnShowListener(v->d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(x->{
            try{
                URI next=Endpoint.parse(address.getText().toString());
                if(next.toString().equals(Endpoint.PUBLIC))throw new IllegalArgumentException("Wpisz właściwy adres serwera.");
                boolean changed=!next.equals(endpoint)||cert.isChecked()!=certEnabled;
                if(changed){web.stopLoading();web.clearHistory();WebView.clearClientCertPreferences(null);}
                endpoint=next;certEnabled=cert.isChecked();
                prefs.edit().putString("origin",endpoint.toString()).putBoolean("client_cert",certEnabled).apply();
                updateHost();d.dismiss();go("/");
            }catch(IllegalArgumentException ex){address.setError(ex.getMessage());}
        }));
        d.show();
    }
    @Override protected void onActivityResult(int requestCode,int resultCode,Intent data){
        super.onActivityResult(requestCode,resultCode,data);
        if(requestCode==PICK_FILE&&chooser!=null){ValueCallback<Uri[]> c=chooser;chooser=null;c.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode,data));}
    }
    @Override protected void onSaveInstanceState(Bundle out){super.onSaveInstanceState(out);web.saveState(out);CookieManager.getInstance().flush();}
    @Override public void onConfigurationChanged(Configuration c){super.onConfigurationChanged(c);applyDisplay();root.post(()->updateToolbar(true));}
    @Override public void onBackPressed(){if(errorView.getVisibility()==View.VISIBLE){go("/");return;}if(web.canGoBack()){web.goBack();}else super.onBackPressed();}
    @Override protected void onPause(){super.onPause();CookieManager.getInstance().flush();}
    @Override protected void onStop(){super.onStop();CookieManager.getInstance().flush();}
    @Override protected void onDestroy(){if(chooser!=null){chooser.onReceiveValue(null);chooser=null;}if(web!=null){web.stopLoading();CookieManager.getInstance().flush();web.destroy();}super.onDestroy();}
}
