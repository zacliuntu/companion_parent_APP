/* Owner-only calibration UI. Audio is fetched with a header, never a token URL. */
Object.assign(messages,{
  prompt_voice_access_unavailable:'当前项目暂不能创建文字声音，请检查项目权限；不会转为录音创建或内置声音。',
  voice_prompt_rejected:'声音描述或试听文字被拒绝，请修改后重新创建。',
  prompt_operation_requires_reconciliation:'上一次创建结果不明，请在下方核对结果后再创建，避免重复声音。',
  reference_size_invalid:'录音不能为空，且不能超过 15 MiB。',
  reference_duration_invalid:'参考录音需要 5–90 秒，建议 30–60 秒。',
  reference_decoder_unavailable:'本机未安装 FFmpeg，暂时无法分析参考录音；文字声音仍可创建。',
  reference_decode_failed:'无法读取这个录音文件，请重新导出为 WAV、M4A 或 MP3。',
  reference_inbox_unavailable:'指定位置未找到可读取的 reference.wav 文件。',
  audition_already_running:'已有一段试听正在生成，请等它结束。',
  audition_confirmation_required:'先完成 GPT-Live 试听，并保存“已听完、文字完整、愿意使用”的评价。',
  audition_current_key_required:'密钥已更换，请重新生成试听、保存评价，再选用。',
  audition_time_limit:'试听超过时限，未获得完整结束。请用更短文字创建候选再试。',
  audition_failed:'试听未完成，可检查网络后重新试听。',
  audition_transcript_missing:'收到了音频，但未获得完整转写；本次不能用于发布。',
  credential_changed_retry_verification:'试听期间密钥已更换，请重新试听。',
  voice_session_error:'GPT-Live 返回会话错误，本次试听未通过。',
  audition_interrupted:'试听被中断，请重新试听。',
  server_restarted:'服务器重启中断了试听，请重新生成。',
  request_id_conflict:'这次请求的内容已变化，请刷新页面后重试。'
});
const calibrationAudio=new Map();
let designPoll=null, designData=null;
function el(tag,text,className){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(className)n.className=className;return n}
function button(label,fn){const b=el('button',label,'secondary');b.type='button';b.onclick=async()=>{b.disabled=true;try{await fn()}catch(e){notify(e.message)}finally{b.disabled=false}};return b}
function voiceMode(){const prompt=$('voiceMode').value==='prompt';$('promptVoiceSection').hidden=!prompt;$('recordingVoiceSection').hidden=prompt;$('recordingReconcileSection').hidden=prompt}
$('voiceMode').addEventListener('change',voiceMode);
function metricTable(reference,audition){
  const table=el('table'),head=el('tr');for(const t of ['参考指标','本人录音','候选试听'])head.append(el('th',t));table.append(head);
  const value=(m,k)=>{if(!m)return '—';if(k==='pitch'){const p=m.pitch_hz_estimate;return p?`${p.median} Hz（${p.p10}–${p.p90}）`:'估算不可靠'}if(k==='active_fraction')return `${Math.round(m[k]*100)}%`;return String(m[k])};
  for(const [label,key] of [['时长（秒）','duration_seconds'],['粗略音高：中位及范围','pitch'],['平均响度（dBFS）','rms_dbfs'],['有声活动比例','active_fraction']]){const row=el('tr');row.append(el('td',label),el('td',value(reference,key)),el('td',value(audition,key)));table.append(row)}return table;
}
function audioControl(group,id){
  const key=group+'/'+id;
  if(calibrationAudio.has(key))return calibrationAudio.get(key).container;
  const container=el('div'),audio=el('audio');audio.controls=true;audio.preload='none';
  const load=button(group==='references'?'载入本人参考录音':'载入 GPT-Live 原音',async()=>{
    const r=await fetch('/admin/api/voice-design/'+key+'/audio',{headers:{'X-Admin-Token':token}});
    if(!r.ok)throw new Error('音频暂时无法读取');
    const url=URL.createObjectURL(await r.blob());audio.src=url;calibrationAudio.get(key).url=url;load.hidden=true;
  });container.append(load,audio);calibrationAudio.set(key,{container,audio,url:null});return container;
}
function formField(form,label,input){const l=el('label',label);l.append(input);form.append(l);return input}
function check(form,text,checked,required=false){const l=el('label',undefined,'check'),input=el('input');input.type='checkbox';input.checked=!!checked;input.required=required;l.append(input,document.createTextNode(text));form.append(l);return input}
function renderCandidates(v){
  const list=$('candidateList');list.replaceChildren();
  const states={creating:'创建中',created:'已创建，待试听／评价',unknown:'创建结果待核对',rejected:'创建被拒绝',cancelled:'已核对：未创建'};
  for(const c of v.candidates){
    const card=el('article',undefined,'candidate');card.append(el('h3',`v${c.version} · ${c.name}`));
    card.append(el('p',states[c.state]||c.state),el('p',c.prompt,'hint'));
    if(c.error)card.append(el('p',messages[c.error]||c.error,'error'));
    const actions=el('div',undefined,'actions');
    actions.append(button('以此为基础调整',async()=>{$('designPrompt').value=c.prompt;$('designScript').value=c.script;$('designName').value=c.name+' · 调整';$('designReference').value=c.reference_id||'';$('designPrompt').focus();notify('已填入描述，每次建议只调整一个特征')}));
    if(c.state==='unknown'){
      const id=el('input');id.placeholder='平台中与此候选相符的 voice_…';id.setAttribute('aria-label','平台中的文字声音 ID');card.append(id);
      actions.append(button('核对并关联平台声音',async()=>{if(!id.value.trim())throw new Error('请填写文字声音 ID');if(!confirm('已在 OpenAI 平台确认：这是同一描述创建的文字声音？关联后仍需 GPT-Live 试听。'))return;await api(`voice-design/candidates/${c.id}/reconcile`,'POST',{platform_checked:true,voice_id:id.value.trim()});await loadDesign()}));
      actions.append(button('确认平台没有创建结果',async()=>{if(!confirm('已检查 OpenAI 平台，确认这次没有创建声音？'))return;await api(`voice-design/candidates/${c.id}/reconcile`,'POST',{platform_checked:true,voice_id:''});await loadDesign()}));
    }
    if(c.state==='created')actions.append(button('生成 GPT-Live 试听',async()=>{await api(`voice-design/candidates/${c.id}/audition`,'POST');await loadDesign();notify('正在生成试听，通常需要几十秒。此过程使用正常 API 额度。')}));
    card.append(actions);
    const auditions=v.auditions.filter(a=>a.candidate_id===c.id);
    for(const a of auditions){
      const details=el('details');details.open=a===auditions[0];
      details.append(el('summary',new Date(a.created_at).toLocaleString()+' · '+({running:'生成中',complete:'原音已保存，待你试听',failed:'未通过',interrupted:'已中断'}[a.state]||a.state)));
      if(a.error)details.append(el('p',messages[a.error]||a.error,'error'));
      if(a.audio_saved)details.append(audioControl('auditions',a.id));
      if(a.transcript)details.append(el('p','实际转写：'+a.transcript));
      const reference=v.references.find(r=>r.id===a.reference_id);
      if(a.metrics)details.append(metricTable(reference?.metrics,a.metrics),el('p','声学数值仅供比较，不是声音身份或克隆相似度。朗读与聊天的文本不同，停顿、语调和录音环境也会影响结果。','hint'));
      if(a.state==='complete'){
        const form=el('form'),f=c.feedback?.audition_id===a.id?c.feedback:{};
        const listened=check(form,'我已实际听过这段声音',f.listened,true);
        const complete=check(form,'试听文字完整，没有截断或多余续说',f.script_complete,true);
        const acceptable=check(form,'我愿意使用这个近似声音版本',f.acceptable);
        const resemblance=el('input');resemblance.type='number';resemblance.min=1;resemblance.max=5;resemblance.value=f.resemblance||'';formField(form,'主观接近程度（1–5，可留空）',resemblance);
        const naturalness=el('input');naturalness.type='number';naturalness.min=1;naturalness.max=5;naturalness.required=true;naturalness.value=f.naturalness||3;formField(form,'自然程度（1–5）',naturalness);
        const notes=el('textarea');notes.rows=2;notes.maxLength=2000;notes.value=f.notes||'';notes.placeholder='例如：音调再低一点，句尾不要太上扬。';formField(form,'下一版调整意见',notes);
        const save=el('button','保存试听评价');save.type='submit';form.append(save);
        form.onsubmit=async e=>{e.preventDefault();save.disabled=true;try{await api(`voice-design/candidates/${c.id}/feedback`,'POST',{audition_id:a.id,listened:listened.checked,script_complete:complete.checked,acceptable:acceptable.checked,resemblance:resemblance.value?Number(resemblance.value):null,naturalness:Number(naturalness.value),notes:notes.value});notify('评价已保存。满意后可选用该候选，再发布。')}catch(error){notify(error.message)}finally{save.disabled=false}};
        form.append(button('选用该候选，等待发布',async()=>{await api(`voice-design/candidates/${c.id}/select`,'POST');await refresh();notify('已选用近似声音，请在“选择陪伴声音”中发布')}));details.append(form);
      }
      card.append(details);
    }
    list.append(card);
  }
  if(!v.candidates.length)list.textContent='还没有候选声音。可先填写描述创建，再添加本人录音做比较。';
}
async function loadDesign(){
  clearTimeout(designPoll);const v=await api('voice-design');const initial=!designData;designData=v;
  if(!$('designPrompt').value)$('designPrompt').value=v.default_prompt;
  if(!$('designScript').value)$('designScript').value=v.default_script;
  $('referenceInbox').textContent=v.reference_inbox;
  const current=initial?(v.references[0]?.id||''):$('designReference').value;$('designReference').replaceChildren(new Option('暂不使用参考录音',''));
  $('referenceList').replaceChildren();
  for(const r of v.references){
    const date=new Date(r.created_at).toLocaleString();$('designReference').append(new Option(date,r.id));
    const row=el('details',undefined,'reference-row');row.append(el('summary','本人参考 · '+date));if(r.provenance)row.append(el('p',r.provenance.source_path.split('/').pop()+` · ${r.provenance.start_seconds}–${r.provenance.end_seconds} 秒，本机截取，原文件保留。`,'hint'));row.append(audioControl('references',r.id),metricTable(r.metrics,null));
    if(r.metrics.warnings.length)row.append(el('p',r.metrics.warnings.map(w=>({quiet:'声音偏轻',clipping:'存在削波，建议降低录音音量',pitch_unreliable:'音高估算不可靠'}[w]||w)).join('；'),'hint'));
    $('referenceList').append(row);
  }
  $('designReference').value=current;renderCandidates(v);
  if(v.auditions.some(a=>a.state==='running'))pollDesign();
}
function pollDesign(){designPoll=setTimeout(async()=>{try{const next=await api('voice-design');if(next.auditions.some(a=>a.state==='running'))pollDesign();else{await loadDesign();notify('试听任务已结束，请查看候选结果并播放原音')}}catch(e){notify(e.message)}},3000)}
action('loadDesign',loadDesign);
$('referenceForm').onsubmit=async e=>{e.preventDefault();const b=e.target.querySelector('button');b.disabled=true;try{const data=new FormData(e.target);data.append('script',$('designScript').value);const saved=await api('voice-design/reference','POST',data);e.target.reset();await loadDesign();$('designReference').value=saved.id;notify('参考录音已在本机保存并分析，没有上传 OpenAI')}catch(error){notify(error.message)}finally{b.disabled=false}};
action('importReference',async()=>{if(!confirm('确认指定文件是你本人的参考录音，并允许在这台电脑分析？'))return;const saved=await api('voice-design/reference/import','POST');await loadDesign();$('designReference').value=saved.id;notify('已导入本人参考录音')});
$('designForm').onsubmit=async e=>{
  e.preventDefault();const b=e.target.querySelector('button');b.disabled=true;
  const data={name:$('designName').value,prompt:$('designPrompt').value,script:$('designScript').value,reference_id:$('designReference').value||null};
  const prior=JSON.parse(sessionStorage.getItem('pendingVoiceDesign')||'null');
  const request=prior&&JSON.stringify(prior.data)===JSON.stringify(data)?prior:{id:crypto.randomUUID(),data};
  sessionStorage.setItem('pendingVoiceDesign',JSON.stringify(request));$('designResult').textContent='正在创建候选，请等待…';
  try{const c=await api('voice-design/candidates','POST',{...data,request_id:request.id});sessionStorage.removeItem('pendingVoiceDesign');$('designResult').textContent=c.state==='created'?'候选已创建，点击下方“生成 GPT-Live 试听”。':messages[c.error]||'创建未确认，请查看下方结果。';await loadDesign()}catch(error){$('designResult').textContent=error.message}finally{b.disabled=false}
};
window.addEventListener('pagehide',()=>{clearTimeout(designPoll);for(const item of calibrationAudio.values()){item.audio.pause();if(item.url)URL.revokeObjectURL(item.url)}});
