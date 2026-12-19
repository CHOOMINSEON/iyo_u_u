/* 4. 캡션 자막 탭: 생성, 자막 추가, 자막 목록(시작·끝 시간 + 문구 + 삭제). 문구를 고치면 미리보기 자막이 바로 바뀌고 잠시 뒤 저장된다.
   SRT는 최종 편집본을 만들 때 MP4와 함께 저장된다(따로 받는 버튼 없음). */
(function(){
const list=$('cap-list');if(!list)return;
let saveTimer=null,pending=null;
const items=()=>project?.state.captions?.items||[];
const tc=t=>{const m=Math.floor(t/60),r=(t-m*60).toFixed(2).padStart(5,'0');return m+':'+r;};
const parseTc=v=>{v=String(v).trim();const m=/^(?:(\d+):)?(\d+(?:\.\d+)?)$/.exec(v);if(!m)return NaN;return (+(m[1]||0))*60+(+m[2]);};
const autosize=t=>{t.style.height='auto';t.style.height=t.scrollHeight+'px';};
function render(force){
  if(!project)return;const a=document.activeElement;if(!force&&a&&list.contains(a)&&(a.tagName==='TEXTAREA'||a.tagName==='INPUT'))return; // 쓰는 중에는 다시 그리지 않음
  const caps=items();
  list.innerHTML=(caps.length&&!captionSynced()?'<p class="cap-warn">컷이 바뀌었어요. 생성을 다시 눌러 주세요.</p>':'')+
    caps.map((c,i)=>`<div class="cap-row" data-row="${i}"><div class="cap-times"><input class="cap-t" data-cap-start="${i}" value="${tc(c.start)}" title="시작 (분:초.소수)" spellcheck="false"><input class="cap-t" data-cap-end="${i}" value="${tc(c.end)}" title="끝 (분:초.소수)" spellcheck="false"></div><textarea data-cap="${i}" rows="1" spellcheck="false">${esc(c.text)}</textarea><button type="button" class="cap-del" data-cap-del="${i}" title="이 자막 삭제 (영상은 그대로)">✕</button></div>`).join('')||'<p class="muted">생성을 누르거나 ＋ 자막 추가로 직접 넣어 주세요.</p>';
  list.querySelectorAll('textarea').forEach(autosize);mark();
}
const orig=window.drawCaptions;
window.drawCaptions=function(){orig?.apply(this,arguments);render();};
// 재생 위치의 자막 줄 표시
function mark(){if(!project||mode!=='edited')return;const t=editedPosition();
  list.querySelectorAll('.cap-row').forEach(r=>{const c=items()[+r.dataset.row];r.classList.toggle('now',!!c&&c.start<=t&&c.end>t);});}
$('player').addEventListener('timeupdate',()=>{mark();if(pending)overlay(pending.i,pending.text);});
$('player').addEventListener('seeked',()=>{if(pending)overlay(pending.i,pending.text);});
function overlay(i,text){const c=items()[i];if(!c||mode!=='edited'||!$('show-captions')?.checked)return;const t=editedPosition();if(c.start<=t&&c.end>t)$('caption-overlay').textContent=text;}
function save(){if(!pending)return Promise.resolve();const {i,text}=pending;clearTimeout(saveTimer);
  return mutate(s=>{const c=s.captions.items[i];if(c&&c.text!==text)Object.assign(c,{text,edited:true,review:true,review_token:''});}).then(()=>{if(pending&&pending.i===i&&pending.text===text)pending=null;}).catch(e=>{pending=null;toast(e.message);});}
list.addEventListener('input',e=>{const t=e.target.closest('[data-cap]');if(!t)return;autosize(t);const i=+t.dataset.cap;
  overlay(i,t.value);pending={i,text:t.value};clearTimeout(saveTimer);saveTimer=setTimeout(save,500);});
// Ctrl+Enter: 커서 위치에서 자막을 두 칸으로 나눔(뒷부분은 바로 아래 새 칸, 시간은 글자 수 비율로). 그냥 Enter는 줄바꿈.
let splitting=false;
list.addEventListener('keydown',e=>{const t=e.target.closest('[data-cap]');if(!t||e.key!=='Enter'||!(e.ctrlKey||e.metaKey)||e.isComposing)return;
  e.preventDefault();if(splitting)return;const i=+t.dataset.cap,c=items()[i];if(!c)return;
  const before=t.value.slice(0,t.selectionStart).replace(/\s+$/,''),after=t.value.slice(t.selectionEnd).replace(/^\s+/,'');
  const total=before.length+after.length,ratio=before&&after?Math.min(.85,Math.max(.15,before.length/total)):.5;
  const middle=Math.round((c.start+(c.end-c.start)*ratio)*1000)/1000,id=uuid();
  clearTimeout(saveTimer);pending=null;splitting=true;
  mutate(s=>{const x=s.captions.items[i];if(!x)return;const pad=Math.min(.05,(x.end-x.start)/4),mid=Math.min(Math.max(middle,x.start+pad),x.end-pad);
    s.captions.items.splice(i,1,{...x,end:mid,text:before,edited:true,review:true,review_token:''},{...x,id,start:mid,text:after,edited:true,review:true,review_token:''});})
  .then(()=>{render(true);const n=items().findIndex(x=>x.id===id),box=list.querySelector(`[data-cap="${n}"]`);if(box){box.focus();box.setSelectionRange(0,0);box.scrollIntoView({block:'nearest'});}})
  .catch(err=>toast(err.message)).finally(()=>{splitting=false;});});
list.addEventListener('focusout',e=>{if(e.target.closest('[data-cap]'))save().then(()=>setTimeout(render,0));});
// 시작·끝 시간 고치기(Enter 또는 칸을 벗어나면 저장). 앞뒤 자막과 겹치면 저장하지 않고 알려 준다.
function saveTime(input){const i=+(input.dataset.capStart??input.dataset.capEnd),key=input.dataset.capStart!==undefined?'start':'end',c=items()[i];if(!c)return;
  const v=Math.round(parseTc(input.value)*1000)/1000;if(!Number.isFinite(v)){input.value=tc(c[key]);toast('시간은 분:초.소수 (예: 1:05.20) 형식으로 써 주세요.');return;}
  if(Math.abs(v-c[key])<.0005){input.value=tc(c[key]);return;}
  mutate(s=>{const x=s.captions.items[i];if(!x)return;const n={...x,[key]:v};
    if(!(n.start>=0&&n.end>n.start))throw Error('끝 시간이 시작보다 뒤여야 해요.');
    const prev=s.captions.items[i-1],next=s.captions.items[i+1];
    if(prev&&n.start<prev.end-.001)throw Error('앞 자막과 겹쳐요. 앞 자막 끝('+tc(prev.end)+') 이후로 정해 주세요.');
    if(next&&n.end>next.start+.001)throw Error('다음 자막과 겹쳐요. 다음 자막 시작('+tc(next.start)+') 이전으로 정해 주세요.');
    Object.assign(x,{[key]:v,edited:true,review:true,review_token:''});}).then(()=>render(true)).catch(err=>{input.value=tc(c[key]);toast(err.message);});}
list.addEventListener('keydown',e=>{const t=e.target.closest('.cap-t');if(t&&e.key==='Enter'){e.preventDefault();t.blur();}});
list.addEventListener('change',e=>{const t=e.target.closest('.cap-t');if(t)saveTime(t);});
// 자막 한 줄 삭제(영상 컷은 그대로)
list.addEventListener('click',e=>{const b=e.target.closest('[data-cap-del]');if(!b)return;e.stopPropagation();const i=+b.dataset.capDel;
  clearTimeout(saveTimer);pending=null;mutate(s=>{s.captions.items.splice(i,1);}).then(()=>render(true)).catch(err=>toast(err.message));},true);
// 줄을 누르면 그 자막 시간으로 이동(멈춤). 시간 칸·삭제 버튼은 제외
list.addEventListener('click',e=>{if(e.target.closest('.cap-t,[data-cap-del]'))return;const r=e.target.closest('.cap-row');const i=r?+r.dataset.row:null;
  if(i===null||!items()[i])return;$('player').pause();seekEdited(items()[i].start+.01,false);setTimeout(()=>window.timelineKeepVisible?.(),150);});
action('cap-generate',async()=>{await save();$('generate-captions').click();});
// ＋ 자막 추가: 재생 위치(없으면 끝)에서 다음 자막 전까지, 최대 2초짜리 빈 자막
action('cap-add',()=>{requireProject();const len=editedLength();if(!len)throw Error('먼저 유지 구간을 추가해 주세요.');
  const caps=items();if(caps.length&&!captionSynced())throw Error('컷이 바뀌었어요. 생성을 다시 눌러 자막을 맞춘 뒤 추가해 주세요.');
  let at=mode==='edited'?editedPosition():(caps.at(-1)?.end||0);at=Math.round(Math.min(at,len)*1000)/1000;
  const inside=caps.find(c=>c.start<=at&&c.end>at);if(inside)at=inside.end;
  const next=caps.find(c=>c.start>=at-.0005),end=Math.round(Math.min(len,at+2,next?next.start:len)*1000)/1000;
  if(end-at<.1)throw Error('이 위치에는 자막을 넣을 틈이 없어요. 재생 위치를 옮기거나 옆 자막 시간을 줄여 주세요.');
  const id=uuid();
  return mutate(s=>{s.captions=s.captions||{items:[]};if(!s.captions.items.length)s.captions.signature=project.signature;
    const k=s.captions.items.findIndex(c=>c.start>at);s.captions.items.splice(k<0?s.captions.items.length:k,0,{id,start:at,end,text:'',edited:true,review:true});})
  .then(()=>{render(true);const n=items().findIndex(c=>c.id===id),box=list.querySelector(`[data-cap="${n}"]`);if(box){box.focus();box.scrollIntoView({block:'nearest'});}});});
// 최종 편집본을 만들 때: 쓰던 문구를 저장하고, 이 목록에서 확인한 자막을 검수 완료로 표시(SRT가 MP4와 함께 저장되도록)
window.prepareCaptionsForExport=async()=>{await save();await saveQueue;const caps=items();if(!caps.length)return;
  if(!captionSynced())throw Error('컷이 바뀌었어요. 자막 탭에서 생성을 다시 눌러 주세요.');
  const todo=caps.filter(c=>c.text.trim()&&!c.reviewed);if(!todo.length)return;
  const old=clone(project.state);project=await api('/projects/'+project.id+'/captions/review',{method:'POST',body:JSON.stringify({revision:project.revision,caption_ids:todo.map(c=>c.id)})});remember(old);draw();};
render();
// 자막 만드는 동안(1~3분) 생성 버튼에 진행 중임을 보여 준다
setInterval(()=>{const b=$('cap-generate');if(!b)return;const busy=!!window.__speechJob;if(b.disabled!==busy){b.disabled=busy;b.textContent=busy?'자막 만드는 중… (1~3분)':'생성';}},400);
})();
