package org.meshalert.hub;
import java.net.URI;
public final class EndpointTest {
    private static int n=0;
    private static void check(boolean condition){n++;if(!condition)throw new AssertionError("case "+n);}
    public static void main(String[] args) {
        URI a=Endpoint.parse(Endpoint.PUBLIC);
        check(a.toString().equals(Endpoint.PUBLIC));
        check(Endpoint.parse(" HTTPS://Example.net:443/ ").toString().equals("https://example.net"));
        check(Endpoint.parse(Endpoint.LOCAL).toString().equals(Endpoint.LOCAL));
        check(Endpoint.matches(a,Endpoint.PUBLIC+"/admin"));
        check(Endpoint.matches(a,Endpoint.PUBLIC+":443/login?x=3"));
        check(Endpoint.matches(Endpoint.parse(Endpoint.LOCAL),Endpoint.LOCAL+"/api/auth"));
        check(!Endpoint.matches(a,"http://example.invalid/admin"));
        check(!Endpoint.matches(a,"https://example.invalid.evil.example"));
        check(!Endpoint.matches(a,"https://example.invalid@evil.example"));
        check(!Endpoint.matches(a,"https://evil@example.invalid"));
        check(!Endpoint.matches(a,Endpoint.LOCAL));
        check(!Endpoint.matches(a,Endpoint.PUBLIC+":8443"));
        check(!Endpoint.matches(a,"javascript:alert(1)"));
        check(!Endpoint.matches(a,"file:///etc/passwd"));
        check(!Endpoint.matches(a,"intent://example.invalid"));
        check(!Endpoint.matches(a,null));
        for(String bad:new String[]{"http://192.168.1.50","javascript:alert(1)","https://u:p@example.invalid","https://example.invalid/admin","https://example.invalid?x=1","https://example.invalid/#x","https://example.invalid:0","https://example.invalid:65536","https://","file:///tmp/file","https://[::1]:99999","https://host%2fx"}) {
            boolean rejected=false;try{Endpoint.parse(bad);}catch(IllegalArgumentException ex){rejected=true;}check(rejected);
        }
        System.out.println("EndpointTest: "+n+" checks passed");
    }
}
