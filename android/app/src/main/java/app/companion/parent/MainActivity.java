package app.companion.parent;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.media.*;
import android.media.audiofx.AcousticEchoCanceler;
import android.media.audiofx.NoiseSuppressor;
import android.os.*;
import android.view.*;
import android.widget.*;
import okhttp3.*;
import org.json.*;
import java.io.IOException;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

public final class MainActivity extends Activity {
    private final ExecutorService io=Executors.newSingleThreadExecutor();
    private final ExecutorService player=Executors.newSingleThreadExecutor();
    private final Handler handler=new Handler(Looper.getMainLooper());
    private final OkHttpClient http=new OkHttpClient.Builder().connectTimeout(15,TimeUnit.SECONDS)
            .readTimeout(30,TimeUnit.SECONDS).pingInterval(5,TimeUnit.SECONDS).followRedirects(false).followSslRedirects(false).build();
    private final AtomicInteger generation=new AtomicInteger();
    private Outbox outbox;
    private android.content.SharedPreferences preferences;
    private TextView connection,archiveLabel,motherText,twinText,name;
    private Button start,mute,end,interrupt;
    private CloudView cloud;
    private volatile String sid="";
    private volatile WebSocket socket;
    private volatile boolean recording=false,muted=false,ending=false,connecting=false;
    private volatile boolean foreground=false,destroyed=false;
    private volatile AudioRecord recorder;
    private volatile AudioTrack track;
    private volatile float inputLevel=0,outputLevel=0;
    private AcousticEchoCanceler echo;
    private NoiseSuppressor noise;
    private MediaPlayer historyPlayer;
    private java.io.File historyFile;
    private int historyGeneration=0;
    private int trackGeneration=-1;
    private long trackFrames=0;
    private String exportSession="";
    private boolean enrollmentChecking=false;
    private final Runnable enrollmentPoll=this::pollEnrollment;

    @Override public void onCreate(Bundle state){
        super.onCreate(state);getWindow().setStatusBarColor(0xffeff7fb);getWindow().setNavigationBarColor(0xffeff7fb);
        preferences=getSharedPreferences("connection",MODE_PRIVATE);outbox=new Outbox(this);if(state!=null)exportSession=state.getString("exportSession","");buildUI();
        io.execute(()->{try{outbox.recoverPlayback();syncPending();}catch(Exception e){message("已有记录等待同步");}});
    }
    private int dp(int v){return (int)(v*getResources().getDisplayMetrics().density);}
    private TextView text(String s,int size){TextView t=new TextView(this);t.setText(s);t.setTextSize(size);t.setTextColor(0xff24475a);t.setPadding(0,dp(6),0,dp(6));return t;}
    private Button button(String label,Runnable click){Button b=new Button(this);b.setText(label);b.setTextSize(18);b.setAllCaps(false);b.setOnClickListener(v->click.run());return b;}
    private void buildUI(){
        ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);LinearLayout root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);root.setPadding(dp(24),dp(36),dp(24),dp(24));root.setGravity(Gravity.CENTER_HORIZONTAL);root.setBackgroundColor(0xffeff7fb);scroll.addView(root);setContentView(scroll);
        name=text("儿子 · 陪伴",28);root.addView(name);root.addView(text("AI 分身",12));
        connection=text("准备好后，点一下开始聊天",16);root.addView(connection);
        cloud=new CloudView(this);cloud.reduceMotion=preferences.getBoolean("reduceMotion",false);root.addView(cloud,new LinearLayout.LayoutParams(-1,dp(260)));
        motherText=text("",preferences.getInt("textSize",21));twinText=text("",preferences.getInt("textSize",21));
        root.addView(motherText,new LinearLayout.LayoutParams(-1,-2));root.addView(twinText,new LinearLayout.LayoutParams(-1,-2));
        motherText.setTextColor(0xff65808f);motherText.setVisibility(preferences.getBoolean("captions",true)?View.VISIBLE:View.GONE);twinText.setVisibility(motherText.getVisibility());
        start=button("开始聊天",this::begin);root.addView(start,new LinearLayout.LayoutParams(-1,dp(62)));
        LinearLayout row=new LinearLayout(this);row.setGravity(Gravity.CENTER);mute=button("静音",this::toggleMute);interrupt=button("我来说",this::interruptSpeech);end=button("结束",this::finishChat);
        for(Button b:new Button[]{mute,interrupt,end})row.addView(b,new LinearLayout.LayoutParams(0,dp(58),1));root.addView(row,new LinearLayout.LayoutParams(-1,-2));
        mute.setEnabled(false);interrupt.setEnabled(false);end.setEnabled(false);
        archiveLabel=text("对话文本与双方原音保存到家中电脑",13);root.addView(archiveLabel);
        root.addView(button("连接与显示设置",this::settings));root.addView(button("我的聊天记录",this::history));root.addView(button("同步已有记录",()->io.execute(()->{try{syncPending();}catch(Exception e){message("暂时连接不到服务器，记录仍保留");}})));
    }
    private void settings(){
        if(recording||connecting){message("请先结束当前聊天");return;}
        LinearLayout form=new LinearLayout(this);form.setOrientation(LinearLayout.VERTICAL);form.setPadding(dp(22),0,dp(22),0);
        EditText url=new EditText(this);url.setSingleLine();url.setHint("https://你的后台地址");url.setText(preferences.getString("server",""));
        CheckBox captions=new CheckBox(this);captions.setText("显示字幕");captions.setChecked(preferences.getBoolean("captions",true));
        CheckBox motion=new CheckBox(this);motion.setText("减少动画");motion.setChecked(preferences.getBoolean("reduceMotion",false));
        CheckBox slow=new CheckBox(this);slow.setText("说话慢一些");slow.setChecked(preferences.getBoolean("slowSpeech",false));
        SeekBar size=new SeekBar(this);size.setMax(14);size.setProgress(preferences.getInt("textSize",21)-16);
        form.addView(text("本机后台地址",16));form.addView(url);form.addView(text("首次连接需由家中电脑允许。",16));form.addView(captions);form.addView(motion);form.addView(slow);form.addView(text("字幕大小",16));form.addView(size);
        new AlertDialog.Builder(this).setTitle("连接与显示设置").setView(form).setNegativeButton("取消",null).setPositiveButton("保存",(d,w)->{
            String address=url.getText().toString().trim().replaceAll("/+$","");HttpUrl parsed=HttpUrl.parse(address);
            boolean local=parsed!=null&&Arrays.asList("localhost","127.0.0.1","10.0.2.2").contains(parsed.host());
            if(parsed==null||(!parsed.isHttps()&&!local)||!parsed.encodedPath().equals("/")||parsed.query()!=null||!parsed.username().isEmpty()||!parsed.password().isEmpty()) {message("请填写有效 HTTPS 地址；本机模拟器可用 HTTP");return;}
            if(!address.equals(server())&&outbox.count()>0){message("请先将已有记录同步后再更换服务器");return;}
            if(!address.equals(server()))preferences.edit().remove("deviceToken").putBoolean("consent",false).commit();
            preferences.edit().putString("server",address).putBoolean("captions",captions.isChecked()).putBoolean("reduceMotion",motion.isChecked()).putBoolean("slowSpeech",slow.isChecked()).putInt("textSize",16+size.getProgress()).apply();buildUI();
            scheduleEnrollment(0);
        }).show();
    }
    private String server(){return preferences.getString("server","");}
    private String deviceName(){String label=Build.MANUFACTURER+" "+Build.MODEL;return label.substring(0,Math.min(label.length(),80));}
    private void scheduleEnrollment(long delay){handler.removeCallbacks(enrollmentPoll);if(foreground&&!destroyed&&!server().isEmpty())handler.postDelayed(enrollmentPoll,delay);}
    private void pollEnrollment(){
        if(!foreground||destroyed||recording||connecting||enrollmentChecking||server().isEmpty())return;
        enrollmentChecking=true;String target=server();
        io.execute(()->{try{
            String state=call("/api/device/request",new JSONObject().put("device_name",deviceName())).optString("state");
            runOnUiThread(()->{enrollmentChecking=false;if(destroyed||!target.equals(server()))return;if(!recording&&!connecting){
                start.setEnabled(state.equals("approved"));
                connection.setText(state.equals("approved")?"手机已获允许，点一下开始聊天":state.equals("revoked")?"这部手机已停用，请在家中电脑重新允许":"等待家中电脑允许");
            }if(state.equals("pending"))scheduleEnrollment(3000);});
        }catch(Exception e){runOnUiThread(()->{enrollmentChecking=false;if(destroyed||!target.equals(server()))return;if(!recording&&!connecting)connection.setText("暂时连接不到家中电脑，请检查地址或稍后重试");scheduleEnrollment(10000);});}});
    }
    private void history(){
        if(recording||connecting){message("请先结束当前聊天");return;}
        io.execute(()->{try{JSONArray sessions=call("/api/history",null).getJSONArray("sessions");String[] labels=new String[sessions.length()];for(int i=0;i<labels.length;i++)labels[i]=sessions.getJSONObject(i).getString("created");
            runOnUiThread(()->new AlertDialog.Builder(this).setTitle("我的聊天记录").setItems(labels,(d,index)->io.execute(()->{try{showRecord(sessions.getJSONObject(index).getString("id"));}catch(Exception e){message("记录暂时无法读取");}})).setNegativeButton("关闭",null).show());
        }catch(Exception e){message("请检查后台连接，并在家中电脑允许这部手机");}});
    }
    private void showRecord(String session) throws Exception {
        JSONObject record=call("/api/sessions/"+session+"/record",null);
        runOnUiThread(()->{AlertDialog[] view=new AlertDialog[1];ScrollView scroll=new ScrollView(this);LinearLayout body=new LinearLayout(this);body.setOrientation(LinearLayout.VERTICAL);body.setPadding(dp(20),0,dp(20),0);scroll.addView(body);TextView words=text(record.optString("text"),17);words.setTextIsSelectable(true);body.addView(words);
            body.addView(button("回听母亲原音",()->replayTrack(session,"mother")));
            body.addView(button("回听 AI 分身原音",()->replayTrack(session,"ai_twin")));
            body.addView(button("更正我的转写",()->{view[0].dismiss();editFragment(session,record,false);}));
            body.addView(button("忘记其中一条",()->{view[0].dismiss();editFragment(session,record,true);}));
            body.addView(button("导出文本与原音",()->{view[0].dismiss();exportSession=session;Intent save=new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/zip").putExtra(Intent.EXTRA_TITLE,"conversation-"+session+".zip");startActivityForResult(save,31);}));
            body.addView(button("删除这次聊天",()->new AlertDialog.Builder(this).setTitle("删除这次聊天？").setMessage("将删除家中电脑上这次聊天的文本、双方录音、修订和检索记录，以及本机待同步副本。已自行导出的文件需另行处理。此操作不可撤销。")
                .setNegativeButton("取消",null).setPositiveButton("删除",(d,w)->{view[0].dismiss();io.execute(()->{try{call("/api/sessions/"+session+"/delete",new JSONObject().put("confirmed_session_id",session));outbox.discard(session);if(sid.equals(session))sid="";message("这次聊天已删除");}catch(Exception e){message("删除尚未确认，请重新查看记录");}});}).show()));
            AlertDialog dialog=new AlertDialog.Builder(this).setTitle("文本与原音").setView(scroll).setPositiveButton("关闭",null).setNeutralButton("整段不再用于记忆",(d,w)->io.execute(()->{try{call("/api/sessions/"+session+"/forget",new JSONObject());message("已停用这段记忆，原始记录保留");}catch(Exception e){message("未能停用，请重试");}})).create();view[0]=dialog;dialog.setOnDismissListener(d->stopHistory());dialog.show();
        });
    }
    private void editFragment(String session,JSONObject record,boolean forget){
        JSONArray rows=record.optJSONArray("transcripts");List<JSONObject> choices=new ArrayList<>();List<String> labels=new ArrayList<>();
        if(rows!=null)for(int i=0;i<rows.length();i++){JSONObject item=rows.optJSONObject(i);if(item==null||!forget&&!item.optString("speaker_role").equals("mother"))continue;choices.add(item);String value=item.optString("text");labels.add((item.optString("speaker_role").equals("mother")?"母亲：":"AI 分身：")+value.substring(0,Math.min(value.length(),80)));}
        new AlertDialog.Builder(this).setTitle(forget?"选一条停止用于记忆":"选一条更正文字").setItems(labels.toArray(new String[0]),(d,index)->{
            JSONObject item=choices.get(index);EditText input=new EditText(this);input.setText(item.optString("text"));input.setMinLines(3);
            AlertDialog.Builder confirm=new AlertDialog.Builder(this).setTitle(forget?"忘记这条记忆？":"更正转写（原音保留）").setNegativeButton("取消",null);
            if(forget)confirm.setMessage("之后不再检索这条内容，原始档案保留。");else confirm.setView(input);
            confirm.setPositiveButton(forget?"忘记":"保存",(dialog,w)->{String revisedText=input.getText().toString();io.execute(()->{try{JSONObject body=new JSONObject().put("target_id",item.getString("event_id"));if(!forget)body.put("text",revisedText).put("revision",item.getInt("revision"));call("/api/sessions/"+session+(forget?"/forget-fragment":"/correction"),body);message(forget?"已停用这条记忆":"更正已保存，旧文字停止检索");showRecord(session);}catch(Exception e){message("未能保存，请重新打开记录后重试");}});}).show();
        }).setNegativeButton("取消",null).show();
    }
    @Override protected void onSaveInstanceState(Bundle state){state.putString("exportSession",exportSession);super.onSaveInstanceState(state);}
    @Override protected void onActivityResult(int requestCode,int resultCode,Intent data){
        super.onActivityResult(requestCode,resultCode,data);if(requestCode!=31||resultCode!=RESULT_OK||data==null||data.getData()==null)return;
        String session=exportSession;android.net.Uri destination=data.getData();exportSession="";
        io.execute(()->{try(Response response=http.newCall(request("/api/sessions/"+session+"/export").build()).execute()){
            if(!response.isSuccessful())throw new IOException();try(java.io.OutputStream output=getContentResolver().openOutputStream(destination,"w");java.io.InputStream input=response.body().byteStream()){if(output==null)throw new IOException();byte[] buffer=new byte[65536];int n;while((n=input.read(buffer))!=-1)output.write(buffer,0,n);}message("文本与双方原音已导出");
        }catch(Exception e){message("导出未完成，请重试；未完成的文件不要作为备份");}});
    }
    private void stopHistory(){historyGeneration++;if(historyPlayer!=null){historyPlayer.release();historyPlayer=null;}if(historyFile!=null){historyFile.delete();historyFile=null;}}
    private void replayTrack(String session,String role){
        stopHistory();int ticket=historyGeneration;message("正在读取原音…");
        io.execute(()->{java.io.File file=null;try(Response r=http.newCall(request("/api/sessions/"+session+"/tracks/"+role).build()).execute()){
            if(!r.isSuccessful())throw new IOException();file=java.io.File.createTempFile("replay-",".wav",getCacheDir());
            try(java.io.InputStream input=r.body().byteStream();java.io.FileOutputStream output=new java.io.FileOutputStream(file)){byte[] buffer=new byte[8192];int n;long total=0;while((n=input.read(buffer))!=-1){total+=n;if(total>256L*1024*1024||getCacheDir().getUsableSpace()<5*1024*1024)throw new IOException();output.write(buffer,0,n);}}
            java.io.File ready=file;runOnUiThread(()->{if(ticket!=historyGeneration){ready.delete();return;}try{stopHistory();historyFile=ready;historyPlayer=new MediaPlayer();historyPlayer.setDataSource(ready.getPath());historyPlayer.setOnCompletionListener(m->stopHistory());historyPlayer.setOnErrorListener((m,a,b)->{stopHistory();return true;});historyPlayer.prepare();historyPlayer.start();}catch(Exception e){stopHistory();message("暂时无法播放");}});
        }catch(Exception e){if(file!=null)file.delete();message("原音暂时无法读取");}});
    }
    private synchronized String deviceCredential(){
        String value=preferences.getString("deviceToken","");
        if(value.isEmpty()){byte[] random=new byte[32];new java.security.SecureRandom().nextBytes(random);value=android.util.Base64.encodeToString(random,android.util.Base64.NO_WRAP|android.util.Base64.URL_SAFE|android.util.Base64.NO_PADDING);if(!preferences.edit().putString("deviceToken",value).commit())throw new IllegalStateException("device_storage_failed");}
        return value;
    }
    private Request.Builder request(String path){return new Request.Builder().url(server()+path).header("Authorization","Bearer "+deviceCredential());}
    private JSONObject call(String path,JSONObject body) throws Exception {
        Request.Builder b=request(path);if(body!=null)b.post(RequestBody.create(body.toString(),MediaType.get("application/json")));
        try(Response r=http.newCall(b.build()).execute()){
            if(r.code()==410&&path.endsWith("/sync")){JSONObject gone=new JSONObject(r.body().string());if(gone.optBoolean("discard_pending")){String old=path.split("/")[3];outbox.discard(old);if(old.equals(sid))sid="";return new JSONObject().put("receipts",new JSONArray());}}
            if(!r.isSuccessful())throw new IOException("HTTP "+r.code());return new JSONObject(r.body().string());
        }
    }
    private void begin(){
        if(connecting||recording||!foreground)return;
        if(server().isEmpty()){settings();return;}
        if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},7);return;}
        if(!preferences.getBoolean("consent",false)){
            new AlertDialog.Builder(this).setTitle("熟悉的声音，陪你聊聊").setMessage("这是儿子的 AI 分身，声音与回复由系统生成。聊天时会自动保存双方文字和原始录音到家中电脑；当前 APP 尚未开放其他人的谈话查看功能。只有点开始后才收音，结束后停止。")
                .setNegativeButton("暂不使用",null).setPositiveButton("了解并同意",(d,w)->{preferences.edit().putBoolean("consent",true).apply();begin();}).show();return;
        }
        connecting=true;start.setEnabled(false);connection.setText("正在连接家中电脑…");
        io.execute(()->{
            try{
                JSONObject enrollment=call("/api/device/request",new JSONObject().put("device_name",deviceName()));
                if(!enrollment.optString("state").equals("approved")){offline("等待家中电脑允许");runOnUiThread(()->scheduleEnrollment(0));return;}
                syncPending();JSONObject status=call("/api/status",null);
                if(!status.optString("voice").equals("configured")){offline("家中电脑已连接，语音服务暂未就绪");return;}
                runOnUiThread(()->name.setText(status.optString("name","儿子")+" · 陪伴"));
                boolean approximate=status.optString("voice_origin").equals("prompt");
                boolean preview=status.optBoolean("development")||status.optBoolean("preview");
                if(preview||(approximate&&!preferences.getBoolean("approximateVoiceUnderstood",false))){
                    runOnUiThread(()->new AlertDialog.Builder(this).setTitle(status.optBoolean("development")?"开发联调":approximate?"熟悉的语气，陪你聊聊":"声音试听")
                        .setMessage(status.optBoolean("development")?"目前使用内置声音，还不是儿子的声音。是否继续测试？":approximate?"这是儿子设置的近似声音，由文字设计，并非他的录音复刻。日常聊天会沿用你们熟悉的称呼和语气。":"这是待确认发布的本人声音，请试听音色与说话方式。")
                        .setNegativeButton("取消",(d,w)->reset()).setPositiveButton("继续",(d,w)->{if(approximate)preferences.edit().putBoolean("approximateVoiceUnderstood",true).apply();io.execute(()->connectLive(preview));}).show());
                }else connectLive(false);
            }catch(Exception e){offline("暂时连接不到家中电脑，请稍后重试");}
        });
    }
    private void connectLive(boolean development){
        try{
            if(!foreground||destroyed){runOnUiThread(this::reset);return;}
            JSONObject created=call("/api/sessions",new JSONObject().put("recording_consent",true).put("identity_disclosed",true).put("development_acknowledged",development).put("approximate_voice_acknowledged",preferences.getBoolean("approximateVoiceUnderstood",false)).put("speech_pace",preferences.getBoolean("slowSpeech",false)?"slow":"normal"));
            sid=created.getString("session_id");ending=false;muted=false;generation.incrementAndGet();
            Request req=request("/api/sessions/"+sid+"/live").build();String session=sid;
            socket=http.newWebSocket(req,new WebSocketListener(){
                @Override public void onMessage(WebSocket ws,String message){
                    if(!session.equals(sid)||destroyed)return;
                    try{
                        JSONObject e=new JSONObject(message);String type=e.getString("type");
                        if(type.equals("ready")){if(!foreground){ws.close(1000,"background");offline("已暂停聊天");return;}connecting=false;startAudio();runOnUiThread(()->{connection.setText(development?"试听中 · 已连接":"我在，慢慢说");mute.setEnabled(true);interrupt.setEnabled(true);end.setEnabled(true);start.setEnabled(false);archiveLabel.setText("正在保存文本与双方原音");});}
                        else if(type.equals("ack")){outbox.ack(session,e.getString("event_id"));}
                        else if(type.equals("audio")){queueAudio(session,e);}
                        else if(type.equals("transcript")){runOnUiThread(()->{TextView label=e.optString("speaker_role").equals("mother")?motherText:twinText;String old=label.getText().toString();label.setText((old+e.optString("text")).substring(Math.max(0,old.length()+e.optString("text").length()-500)));});}
                        else if(type.equals("voice_closed")){stopCapture();flushPlayback();ws.close(1000,"finished");socket=null;player.execute(()->io.execute(()->{try{outbox.add(session,"end",new JSONObject());syncPending();}catch(Exception x){message("记录等待同步");}}));runOnUiThread(()->{reset();connection.setText("今天先聊到这里");});}
                        else if(type.equals("error")){offline("语音连接中断，已有记录等待同步");}
                    }catch(Exception error){offline("记录或音频处理失败，已暂停聊天");}
                }
                @Override public void onFailure(WebSocket ws,Throwable t,Response response){if(session.equals(sid))offline("暂时连接不到服务器，记录仍在本机等待同步");}
                @Override public void onClosed(WebSocket ws,int code,String reason){if(recording)offline("连接已结束，记录等待同步");}
            });
        }catch(Exception e){offline("语音尚未就绪，请检查本机服务设置");}
    }
    private void emit(String type,JSONObject body) throws Exception {
        String session=sid;if(session.isEmpty())return;
        if(getFilesDir().getUsableSpace()<5*1024*1024||outbox.count()>3000)throw new IOException("queue_full");
        JSONObject event=outbox.add(session,type,body);WebSocket ws=socket;
        if(ws!=null&&!ws.send(event.toString()))throw new IOException("socket_unavailable");
    }
    private void startAudio() throws Exception {
        if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED)
            throw new SecurityException("microphone_permission_required");
        int min=AudioRecord.getMinBufferSize(24000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT);
        if(min<=0)throw new IOException("sample_rate_unsupported");
        AudioManager manager=(AudioManager)getSystemService(AUDIO_SERVICE);manager.setMode(AudioManager.MODE_IN_COMMUNICATION);manager.setSpeakerphoneOn(true);
        AudioRecord rec=new AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION,24000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT,Math.max(min*2,9600));
        if(rec.getState()!=AudioRecord.STATE_INITIALIZED){rec.release();throw new IOException("microphone_unavailable");}
        recorder=rec;if(AcousticEchoCanceler.isAvailable()){echo=AcousticEchoCanceler.create(rec.getAudioSessionId());if(echo!=null)echo.setEnabled(true);}if(NoiseSuppressor.isAvailable()){noise=NoiseSuppressor.create(rec.getAudioSessionId());if(noise!=null)noise.setEnabled(true);}
        rec.startRecording();recording=true;
        new Thread(()->{
            byte[] buffer=new byte[4800];
            try{while(recording&&recorder==rec){int n=rec.read(buffer,0,buffer.length);if(n<=0)throw new IOException("capture_failed");if(!recording||recorder!=rec)break;if(muted)continue;
                byte[] bytes=Arrays.copyOf(buffer,n);inputLevel=level(bytes);cloud.levels(inputLevel,outputLevel);
                emit("audio",new JSONObject().put("audio",android.util.Base64.encodeToString(bytes,android.util.Base64.NO_WRAP)));
            }}catch(Exception e){if(recording&&recorder==rec)offline("收音或保存暂不可用，已停止聊天");}
            finally{rec.release();if(recorder==rec)recorder=null;}
        },"companion-microphone").start();
    }
    private static float level(byte[] data){double sum=0;for(int i=0;i+1<data.length;i+=2){short sample=(short)((data[i]&255)|(data[i+1]<<8));sum+=Math.abs(sample);}return Math.min(1f,(float)(sum/Math.max(1,data.length/2)/7000));}
    private void queueAudio(String session,JSONObject event) throws Exception {
        String id=event.getString("audio_id");byte[] bytes=android.util.Base64.decode(event.getString("audio"),android.util.Base64.DEFAULT);
        outbox.markPlayback(session,id);int gen=generation.get();
        player.execute(()->{
            double played=0;String state="not_played";
            try{
                if(gen==generation.get()&&!ending){
                    if(track==null||trackGeneration!=gen){
                        if(track!=null)track.release();
                        track=new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                        .setAudioFormat(new AudioFormat.Builder().setSampleRate(24000).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                        .setBufferSizeInBytes(Math.max(24000,AudioTrack.getMinBufferSize(24000,AudioFormat.CHANNEL_OUT_MONO,AudioFormat.ENCODING_PCM_16BIT))).setTransferMode(AudioTrack.MODE_STREAM).build();
                        trackGeneration=gen;trackFrames=0;track.play();
                    }
                    AudioTrack audio=track;long beginFrame=trackFrames;
                    int wrote=audio.write(bytes,0,bytes.length);if(wrote!=bytes.length)throw new IOException("playback_write_failed");trackFrames+=bytes.length/2;
                    long deadline=SystemClock.elapsedRealtime()+5000+(bytes.length/48);
                    while(gen==generation.get()&&!ending&&Integer.toUnsignedLong(audio.getPlaybackHeadPosition())<trackFrames&&SystemClock.elapsedRealtime()<deadline){outputLevel=level(bytes);cloud.levels(inputLevel,outputLevel);Thread.sleep(4);}
                    played=Math.min(bytes.length/48.0,Math.max(0,Integer.toUnsignedLong(audio.getPlaybackHeadPosition())-beginFrame)/24.0);
                    state=played+1>=bytes.length/48.0?"played":"interrupted";
                    if(gen!=generation.get()||ending){audio.pause();audio.flush();audio.release();if(track==audio)track=null;}
                }
                JSONObject receipt=new JSONObject().put("audio_id",id).put("played_ms",played).put("state",state);
                // Use the session that received this audio, even if a new session started.
                JSONObject queued=outbox.add(session,"playback",receipt);outbox.finishPlayback(session,id);
                if(session.equals(sid)&&socket!=null)socket.send(queued.toString());
            }catch(Exception e){message("播放状态尚未确认，记录将标记缺口");}
            finally{outputLevel=0;cloud.levels(inputLevel,0);}
        });
    }
    private void stopCapture(){recording=false;AudioRecord rec=recorder;if(rec!=null)try{rec.stop();}catch(Exception ignored){}if(echo!=null){echo.release();echo=null;}if(noise!=null){noise.release();noise=null;}inputLevel=0;cloud.levels(0,0);((AudioManager)getSystemService(AUDIO_SERVICE)).setMode(AudioManager.MODE_NORMAL);}
    private void flushPlayback(){generation.incrementAndGet();AudioTrack audio=track;if(audio!=null)try{audio.pause();}catch(Exception ignored){}if(!player.isShutdown())player.execute(()->{if(track==audio&&audio!=null){try{audio.flush();audio.release();}catch(Exception ignored){}track=null;}});}
    private void interruptSpeech(){flushPlayback();io.execute(()->{try{emit("interrupt",new JSONObject());}catch(Exception e){offline("连接暂不可用");}});}
    private void toggleMute(){muted=!muted;mute.setText(muted?"继续说":"静音");io.execute(()->{try{emit("mute",new JSONObject().put("muted",muted));}catch(Exception e){offline("连接暂不可用");}});}
    private void finishChat(){if(ending)return;ending=true;stopCapture();flushPlayback();end.setEnabled(false);connection.setText("正在结束并保存…");player.execute(()->io.execute(()->{try{emit("stop",new JSONObject());}catch(Exception e){offline("已结束，记录等待同步");}}));}
    private void offline(String label){if(destroyed)return;stopCapture();flushPlayback();WebSocket ws=socket;socket=null;if(ws!=null)ws.cancel();ending=true;runOnUiThread(()->{reset();connection.setText(label);archiveLabel.setText("待同步记录："+outbox.count()+" 项");});}
    private void reset(){connecting=false;start.setEnabled(true);mute.setEnabled(false);interrupt.setEnabled(false);end.setEnabled(false);}
    private void syncPending() throws Exception {
        if(server().isEmpty())return;
        for(String session:outbox.sessions()){
            if(session.endsWith("-playback")||session.equals(sid)&&socket!=null)continue;
            List<JSONObject> events=outbox.pending(session);
            for(int i=0;i<events.size();i+=15){JSONArray batch=new JSONArray();for(int j=i;j<Math.min(i+15,events.size());j++)batch.put(events.get(j));
                JSONObject answer=call("/api/sessions/"+session+"/sync",new JSONObject().put("events",batch));JSONArray acks=answer.getJSONArray("receipts");for(int j=0;j<acks.length();j++){JSONObject ack=acks.getJSONObject(j);if(ack.optBoolean("persisted"))outbox.ack(session,ack.getString("event_id"));}
            }
        }
        String current=sid;String label="待同步记录："+outbox.count()+" 项";
        if(!current.isEmpty()&&socket==null){JSONObject status=call("/api/sessions/"+current,null);String state=status.optString("archive_state");label=state.equals("synced")?"文本与双方原音已保存":state.equals("incomplete")?"记录已保存，但存在连接或播放缺口":"记录等待完整对账";}
        String result=label;runOnUiThread(()->{if(!recording&&!connecting)archiveLabel.setText(result);});
    }
    private void message(String value){runOnUiThread(()->Toast.makeText(this,value,Toast.LENGTH_LONG).show());}
    @Override protected void onStart(){super.onStart();foreground=true;scheduleEnrollment(0);}
    @Override protected void onStop(){foreground=false;handler.removeCallbacks(enrollmentPoll);super.onStop();stopHistory();if(recording||connecting)finishChat();}
    @Override protected void onDestroy(){destroyed=true;ending=true;stopCapture();flushPlayback();WebSocket ws=socket;if(ws!=null)ws.cancel();io.shutdown();player.shutdown();handler.removeCallbacksAndMessages(null);super.onDestroy();}
}
