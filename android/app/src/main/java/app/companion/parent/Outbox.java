package app.companion.parent;

import android.content.Context;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;

/** Disk before network, delete only exact acknowledged event IDs. */
final class Outbox {
    private final File root;
    Outbox(Context context) { root=new File(context.getFilesDir(),"pending"); root.mkdirs(); }
    private void write(File file,String value) throws IOException {
        File tmp=new File(file.getPath()+".tmp");
        try(FileOutputStream out=new FileOutputStream(tmp)){out.write(value.getBytes(StandardCharsets.UTF_8));out.getFD().sync();}
        Files.move(tmp.toPath(),file.toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING,java.nio.file.StandardCopyOption.ATOMIC_MOVE);
    }
    synchronized JSONObject add(String sid,String type,JSONObject body) throws Exception {
        File dir=new File(root,sid);dir.mkdirs();
        File counter=new File(dir,"sequence");
        int seq=counter.exists()?Integer.parseInt(new String(Files.readAllBytes(counter.toPath()),StandardCharsets.UTF_8)):0;
        // Derive from surviving queue too, recovering a crash after event rename.
        for(File f:list(dir,".json")){
            JSONObject old=new JSONObject(new String(Files.readAllBytes(f.toPath()),StandardCharsets.UTF_8));
            seq=Math.max(seq,old.getInt("sequence"));
        }
        seq++;
        body.put("event_id","c_"+UUID.randomUUID().toString().replace("-",""));
        body.put("sequence",seq);body.put("type",type);
        if(type.equals("end"))body.put("last_sequence",seq);
        write(new File(dir,body.getString("event_id")+".json"),body.toString());
        write(counter,Integer.toString(seq));
        return body;
    }
    synchronized void ack(String sid,String id){new File(new File(root,sid),id+".json").delete();}
    synchronized List<JSONObject> pending(String sid) throws Exception {
        List<JSONObject> result=new ArrayList<>();
        for(File f:list(new File(root,sid),".json"))result.add(new JSONObject(new String(Files.readAllBytes(f.toPath()),StandardCharsets.UTF_8)));
        result.sort(Comparator.comparingInt(o->o.optInt("sequence")));return result;
    }
    synchronized List<String> sessions(){List<String> values=new ArrayList<>();File[] dirs=root.listFiles(File::isDirectory);if(dirs!=null)for(File f:dirs)values.add(f.getName());return values;}
    synchronized int count(){int count=0;for(String sid:sessions())count+=list(new File(root,sid),".json").length;return count;}
    synchronized void markPlayback(String sid,String id) throws IOException {
        File dir=new File(root,sid+"-playback");dir.mkdirs();write(new File(dir,id+".pending"),id);
    }
    synchronized void finishPlayback(String sid,String id){new File(new File(root,sid+"-playback"),id+".pending").delete();}
    synchronized void discard(String sid){for(String directory:new String[]{sid,sid+"-playback"}){File dir=new File(root,directory);File[] files=dir.listFiles();if(files!=null)for(File f:files)f.delete();dir.delete();}}
    synchronized void recoverPlayback() throws Exception {
        for(String directory:sessions())if(directory.endsWith("-playback")){
            String sid=directory.substring(0,directory.length()-9);
            for(File f:list(new File(root,directory),".pending")){
                String id=f.getName().replace(".pending","");
                add(sid,"playback",new JSONObject().put("audio_id",id).put("played_ms",JSONObject.NULL).put("state","unknown"));f.delete();
            }
        }
    }
    private File[] list(File dir,String suffix){File[] files=dir.listFiles((d,n)->n.endsWith(suffix));return files==null?new File[0]:files;}
}
