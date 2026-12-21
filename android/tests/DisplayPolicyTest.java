package org.meshalert.hub;
public final class DisplayPolicyTest {
    private static int n=0;
    private static void check(boolean b){n++;if(!b)throw new AssertionError("case "+n);}
    public static void main(String[] args){
        check(DisplayPolicy.textZoom(0,1.0f)==100);
        check(DisplayPolicy.textZoom(0,1.3f)==130);
        check(DisplayPolicy.textZoom(0,2.0f)==200);
        check(DisplayPolicy.textZoom(0,3.0f)==250);
        check(DisplayPolicy.textZoom(0,0.5f)==75);
        check(DisplayPolicy.textZoom(0,Float.NaN)==100);
        check(DisplayPolicy.textZoom(0,Float.POSITIVE_INFINITY)==100);
        check(DisplayPolicy.safeScale(35)==0);
        check(DisplayPolicy.textZoom(35,1.5f)==150);
        for(int p:DisplayPolicy.SCALES)if(p!=0)check(DisplayPolicy.textZoom(p,2f)==p);
        int stacked=DisplayPolicy.STACKED,wide=DisplayPolicy.WIDE,compact=DisplayPolicy.COMPACT;
        check(DisplayPolicy.mode(320,640,1f,false)==stacked);
        check(DisplayPolicy.iconOnly(320,1f,stacked));
        check(DisplayPolicy.mode(393,800,1f,false)==stacked);
        check(!DisplayPolicy.iconOnly(393,1f,stacked));
        check(DisplayPolicy.iconOnly(393,1.5f,stacked));
        check(DisplayPolicy.mode(800,393,1f,false)==compact);
        check(!DisplayPolicy.iconOnly(800,1f,compact));
        check(DisplayPolicy.mode(800,1080,1f,false)==wide);
        check(!DisplayPolicy.iconOnly(800,1f,wide));
        check(DisplayPolicy.mode(800,1080,1.8f,false)==stacked);
        check(DisplayPolicy.iconOnly(800,3f,stacked));
        check(DisplayPolicy.mode(1280,800,1.2f,false)==wide);
        check(DisplayPolicy.mode(1280,800,1f,true)==compact);
        check(DisplayPolicy.mode(210,600,1f,false)==compact);
        check(DisplayPolicy.rows(210)==2);
        check(DisplayPolicy.rows(232)==1);
        // All common resolutions / split screen modes and font scales.
        for(int width:new int[]{210,240,280,320,360,393,411,480,600,720,800,1024,1280})
          for(int height:new int[]{320,393,480,640,800,1080})
            for(float font:new float[]{.85f,1f,1.15f,1.3f,1.5f,2f,2.5f}){
              int d=DisplayPolicy.mode(width,height,font,false);
              check(d==stacked||d==wide||d==compact);
              if(height<440)check(d==compact);
              if(width<232)check(d==compact&&DisplayPolicy.rows(width)==2);
              if(d==wide)check(width>=720*Math.max(1,font));
              if(!DisplayPolicy.iconOnly(width,font,d))
                check((d==wide?width*.59:width)>=370*Math.max(1,font));
            }
        System.out.println("DisplayPolicyTest: "+n+" checks passed");
    }
}
