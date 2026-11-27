package app.companion.parent;

import android.content.Context;
import android.graphics.*;
import android.view.View;

final class CloudView extends View {
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path clip=new Path();
    private RadialGradient gradient;
    private float input=0,output=0;
    boolean reduceMotion=false;
    CloudView(Context context){super(context);setContentDescription("蓝天白云");}
    void levels(float in,float out){input=in;output=out;postInvalidate();}
    @Override protected void onSizeChanged(int w,int h,int oldw,int oldh){
        float x=w/2f,y=h/2f,r=Math.min(x,y)*.83f;
        gradient=new RadialGradient(x-r*.3f,y-r*.4f,Math.max(1,r*1.9f),new int[]{0xffc5e9fa,0xff83bcdf,0xff5093c5},null,Shader.TileMode.CLAMP);
        clip.reset();clip.addCircle(x,y,r,Path.Direction.CW);
    }
    @Override protected void onDraw(Canvas c){
        super.onDraw(c);float x=getWidth()/2f,y=getHeight()/2f,r=Math.min(x,y)*.83f;
        paint.setShader(gradient);
        c.drawCircle(x,y,r,paint);paint.setShader(null);
        c.save();c.clipPath(clip);
        float phase=reduceMotion?0:(float)Math.sin(System.nanoTime()/2e9)*r*.04f;
        float lift=(input+output)*r*.08f;
        for(int i=0;i<3;i++){
            paint.setColor(i==0?0xefffffff:0x8cffffff);
            float cx=x+(i-1)*r*.55f+phase,cy=y+r*.35f+(i%2)*r*.25f-lift;
            c.drawOval(cx-r*.6f,cy-r*.17f,cx+r*.6f,cy+r*.25f,paint);
            c.drawCircle(cx-r*.24f,cy-r*.08f,r*.24f,paint);c.drawCircle(cx+r*.05f,cy-r*.17f,r*.32f,paint);
        }
        c.restore();if(!reduceMotion)postInvalidateDelayed(40);
    }
}
