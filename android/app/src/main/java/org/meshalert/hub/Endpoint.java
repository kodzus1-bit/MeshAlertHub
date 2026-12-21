package org.meshalert.hub;

import java.net.URI;
import java.util.Locale;

/** Exact HTTPS origin only; reject credentials, unexpected paths, queries and fragments. */
public final class Endpoint {
    public static final String PUBLIC = "https://example.invalid";
    public static final String LOCAL = "https://192.168.1.50:8080";
    private Endpoint() {}
    public static URI parse(String raw) {
        try {
            URI u = new URI(raw.trim());
            if (!"https".equalsIgnoreCase(u.getScheme()) || u.getHost()==null || u.getUserInfo()!=null
                    || u.getRawQuery()!=null || u.getRawFragment()!=null || (u.getPort()!=-1 && (u.getPort()<1 || u.getPort()>65535))
                    || (u.getRawPath()!=null && !u.getRawPath().isEmpty() && !"/".equals(u.getRawPath()))) throw new IllegalArgumentException();
            return new URI("https", null, u.getHost().toLowerCase(Locale.ROOT), u.getPort()==443?-1:u.getPort(), null, null, null);
        } catch(Exception e) {
            throw new IllegalArgumentException("Podaj sam adres HTTPS, np. "+PUBLIC, e);
        }
    }
    public static boolean matches(URI a,String value) {
        try {
            URI b=new URI(value);
            return "https".equalsIgnoreCase(b.getScheme()) && b.getUserInfo()==null
                && a.getHost().equalsIgnoreCase(b.getHost()) && port(a)==port(b);
        }catch(Exception e){return false;}
    }
    public static int port(URI u){return u.getPort()==-1?443:u.getPort();}
}
