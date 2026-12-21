package org.meshalert.hub;

/** Window-based layout; all breakpoints expressed in Android density-independent pixels. */
public final class DisplayPolicy {
    public static final int[] SCALES={0,75,85,100,115,130,150,175,200};
    public static final int STACKED=0, WIDE=1, COMPACT=2;
    private DisplayPolicy() {}
    public static int safeScale(int selected){
        for(int s:SCALES)if(s==selected)return s;
        return 0;
    }
    private static double font(float factor){
        return Float.isNaN(factor)||Float.isInfinite(factor)||factor<=0?1:Math.max(0.75,Math.min(3,factor));
    }
    public static int textZoom(int selected,float systemFont){
        int v=safeScale(selected);
        return v==0?(int)Math.round(Math.max(75,Math.min(250,font(systemFont)*100))):v;
    }
    public static int mode(int widthDp,int heightDp,float systemFont,boolean forceCompact){
        double f=Math.max(1,font(systemFont));
        if(forceCompact||heightDp>0&&heightDp<440||widthDp>0&&widthDp<232)return COMPACT;
        return widthDp>=720*f?WIDE:STACKED;
    }
    public static boolean iconOnly(int widthDp,float systemFont,int mode){
        double f=Math.max(1,font(systemFont));
        // Space for navigation excludes the brand when shown beside it.
        double nav=mode==WIDE?widthDp*.59:widthDp;
        return nav<370*f||mode==COMPACT&&widthDp<440*f;
    }
    public static int rows(int widthDp){return widthDp>0&&widthDp<232?2:1;}
}
