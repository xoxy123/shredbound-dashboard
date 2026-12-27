// Posts are device-local. Never write scripts or recordings to public dashboard records.
const local = 'http://127.0.0.1:47328';
const archiveTypes = '.mp4,.mov,.m4v,.webm,.mkv,.wav,.m4a,.aac,.mp3,.flac,.aiff,.ogg';
const key = 'shredbound.posts.v1';
const ig = 'instagram:shredbound.game', tt = 'tiktok:shredbound.official', yt = 'youtube:shredbound';
export const accounts = {
  [ig]: ['Instagram Reels', '@shredbound.game', 'https://www.instagram.com/'],
  [tt]: ['TikTok', '@shredbound.official', 'https://www.tiktok.com/tiktokstudio/upload'],
  [yt]: ['YouTube Shorts', '@ShredBound', 'https://www.youtube.com/upload'],
  'tiktok:shredbound.clips': ['TikTok · klippare', '@shredbound.clips', 'https://www.tiktok.com/tiktokstudio/upload']
};
const escape = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const has = (o,k) => Object.hasOwn(o,k);
const number = n => String(n).padStart(2,'0');
const formats = {
  Dghaf4ix9HK: ['172 000', 'Tänk om', 'En fråga tar bort risken med att krascha. Tittaren hinner välja sitt eget trick innan spelet presenteras.'],
  DgsXEDfIBoY: ['118 000', 'Hur gick det där?', 'En oväntad landning följs av en förklaring. En miss och en ny träff i spelet testar förklaringen.'],
  DhN3avSBnmy: ['106 000', 'Fel favorit', 'Utvecklaren har byggt en park men åker helst utanför den. Varje ny linje visar varför.'],
  'Dg2-jr1xeP_': ['45 600', 'En andra chans', 'Samma fråga om krascher återkommer. Den här gången går berättelsen snabbare vidare till vad spelaren kan prova.']
};
const sourceLink = id => `https://www.instagram.com/skiriders.game/reel/${id}/`;
const generic = (source,i) => ({
  id:'idea-'+i, source, title:formats[source][1], map:'Shredbound', seconds:25,
  target:i===3 ? tt : ig, caption:'', beats:[], why:'Berätta med egen röst över spelet. Öppna på tricket och visa resultatet innan du bjuder in till speltestet.'
});

const languages={en:'Engelska',es:'Spanska',fr:'Franska',de:'Tyska',sv:'Svenska',it:'Italienska'};
const moviePath=(id,pair)=>`/edits/${id}/${pair}.mp4`;
function validLocales(p) {
  if(p.locales===undefined)return p.exports===undefined;
  const available=code=>has(languages,code)&&has(p.locales,code);
  const string=(x,max)=>typeof x==='string'&&x.trim().length>0&&x.length<=max&&!x.includes('\0');
  const lines=x=>Array.isArray(x)&&x.length===p.beats.length&&x.every(line=>string(line,1000));
  if(!p.locales||!available('en')||!p.beats.length)return false;
  for(const [code,x] of Object.entries(p.locales)){
    if(!available(code)||!x||!string(x.title,100)||/[\r\n<>]/.test(x.title)||!string(x.hook,180)||
       !string(x.caption,2200)||!lines(x.voice)||!lines(x.subs)||!string(x.srt,60000)||
       !/^\d{2,}:[0-5]\d:[0-5]\d[,.]\d{3}\s*-->\s*\d{2,}:[0-5]\d:[0-5]\d[,.]\d{3}/m.test(x.srt))return false;
  }
  return p.exports===undefined||!!p.exports&&typeof p.exports==='object'&&!Array.isArray(p.exports)&&
    Object.entries(p.exports).every(([pair,path])=>/^[a-z]{2}-[a-z]{2}$/.test(pair)&&
      pair.split('-').every(available)&&path===moviePath(p.id,pair));
}

export function validPlan(p) {
  return p && typeof p.id==='string' && /^[a-z0-9-]{1,72}$/.test(p.id) &&
    has(accounts,p.target) && typeof p.title==='string' && p.title.trim().length>0 &&
    typeof p.caption==='string' && Array.isArray(p.beats) &&
    p.beats.every(row => Array.isArray(row) && row.length===3 && row.every(x=>typeof x==='string'))&&validLocales(p);
}

export function postText(target,title,copy) {
  if (!has(accounts,target)) throw Error('Välj ett Shredbound-konto.');
  if (target===yt && (!title.trim() || title.trim().length>100 || /[\r\n<>]/.test(title) || /[<>]/.test(copy)))
    throw Error('Ange en titel på högst 100 tecken. Undvik < och > på YouTube.');
  const text = (target===yt ? title.trim()+'\n' : '') + copy.trim();
  if (text.length>2200) throw Error('Förkorta texten till 2 200 tecken inklusive titel.');
  return text;
}

export function stageLabel(d,available=false) {
  if (d.live) return 'Publicerad';
  if (d.prepared) return 'Förberedd';
  if (d.job) return 'I Chrome';
  if (d.filename) return 'Video klar';
  if (available) return 'Finns på Mac';
  return d.checks?.some(Boolean) ? 'Spelar in' : 'Att spela in';
}

async function bridge(path,options={}) {
  const {headers,...rest}=options;
  const res=await fetch(local+path,{
    credentials:'omit',cache:'no-store',redirect:'error',...rest,
    headers:{'X-Shredbound-Posts':'1',...headers}
  });
  const data=await res.json();
  if (!res.ok) throw Error(data.error || 'Kunde inte öppna redigeraren.');
  return data;
}

function downloadFile(name,blob) {
  const link=document.createElement('a');
  link.download=name;
  link.href=URL.createObjectURL(blob);
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}

// Store blobs separately so that keystrokes never rewrite a 4K video.
let db;
async function recording(id, file) {
  if (!db) db=await new Promise((resolve,reject)=>{
    const req=indexedDB.open(key,1);
    req.onupgradeneeded=()=>req.result.createObjectStore('videos');
    req.onerror=()=>reject(req.error);
    req.onsuccess=()=>resolve(req.result);
  });
  return new Promise((resolve,reject)=>{
    const tx=db.transaction('videos',file===undefined?'readonly':'readwrite');
    const store=tx.objectStore('videos');
    const req=file===undefined?store.get(id):file===null?store.delete(id):store.put(file,id);
    tx.oncomplete=()=>resolve(req.result);
    tx.onabort=()=>reject(tx.error);
  });
}

export function recommendation(p) {
  return accounts[p.target].slice(0,2).join(' · ');
}

const Base = globalThis.HTMLElement ?? class {};
class Posts extends Base {
  connectedCallback() {
    this.plans=[];
    this.drafts={};
    this.folders=new Map();
    this.uploads=[];
    this.index=0;
    this.innerHTML='<div class="loading">Hämtar inspelningslistan…</div>';
    this.start();
  }
  disconnectedCallback() {
    this.release();
    clearTimeout(this.timer);
  }
  release() {
    this.loadingMovie?.abort();
    this.loadingMovie=null;
    if (this.url) URL.revokeObjectURL(this.url);
    this.url=null;
    this.file=null;
    this.loaded=false;
    this.selection=(this.selection||0)+1;
  }
  async start() {
    let saved={};
    try { saved=JSON.parse(localStorage.getItem(key))||{}; } catch {}
    this.drafts=saved.drafts||{};
    this.choices=saved.choices||{};
    for(const d of Object.values(this.drafts))delete d.busy;
    this.plans=(saved.plans||[]).filter(validPlan);
    try {
      const plans=await bridge('/plans',{signal:AbortSignal.timeout(5000)});
      this.connected=true;
      if(plans.length) this.merge(plans);
      this.helperPlans=new Set(plans.map(p=>p.id));
    } catch { this.connected=false; }
    if(!this.isConnected)return;
    if(!this.plans.length)this.plans=Object.keys(formats).map(generic);
    const params=new URLSearchParams(location.search), requested=params.get('plan');
    const selected=this.plans.some(p=>p.id===requested)?requested:saved.selected;
    this.index=Math.max(0,this.plans.findIndex(p=>p.id===selected));
    if(this.plan.id===requested&&this.plan.locales) {
      const choice=this.variant();
      this.choices[requested]={voice:params.get('voice')||choice.voice,text:params.get('text')||choice.text};
    }
    this.innerHTML=`
      <div class="post-head">
        <div><h1>Posts</h1><span class="post-sub">Shredbound · Gameplay med berättarröst</span></div>
        <div class="actions">
          <button class="text-button" data-act="import">Läs in manus</button>
          <input type="file" hidden accept=".json" data-import>
          <button class="button secondary" data-act="new">＋ Nytt inlägg</button>
        </div>
      </div>
      <div class="post-notice" role="status"></div>
      <div class="post-storage" role="alert"></div>
      <div class="post-grid">
        <aside><section class="panel">
          <div class="panel-header"><h2>Inspelningslista</h2><span data-count></span></div>
          <div data-list></div>
        </section>
        <details class="post-research panel">
          <summary>Varför de här formaten?</summary>
          <p>Den 26 december 2026 visade <a href="https://www.instagram.com/skiriders.game/reels/" target="_blank" rel="noopener noreferrer">@skiriders.game ↗</a> 52 Reels med 5 523 visningar i median. Fyra exempel med tal låg långt över medianen. Visningarna är avrundade och gäller originalen.</p>
          ${Object.entries(formats).map(([id,[views,title,note]])=>`<p><a href="${sourceLink(id)}" target="_blank" rel="noopener noreferrer">${title} · ${views} ↗</a><br>${note}</p>`).join('')}
        </details>
        <div class="post-tip">Filma stående 9:16 i 4K/60. Använd varje åk en gång, högst 48 timmar gammalt. Lägg en kort textrad åt gången på klipp eller slag. Anpassa rösten efter vad du faktiskt landar.</div>
        </aside>
        <section data-selected></section>
      </div>`;
    this.onclick=e=>this.clickAction(e).catch(err=>this.warn(err.message));
    this.oninput=e=>this.edit(e.target);
    this.onchange=e=>this.change(e.target).catch(err=>this.warn(err.message));
    this.ondragover=e=>{if(e.target.closest('[data-drop],[data-originals]'))e.preventDefault();};
    this.ondrop=e=>{
      if(e.target.closest('[data-originals]')) {
        e.preventDefault();
        this.addOriginals([...e.dataTransfer.files]);
        return;
      }
      if(!e.target.closest('[data-drop]'))return;
      e.preventDefault();
      this.attach(e.dataTransfer.files[0]).catch(err=>this.warn(err.message));
    };
    if(!this.connected)this.offline();
    this.show();
    this.poll();
    if(location.origin===local)this.loadFolders();
  }
  async loadFolders() {
    try {
      const {plans}=await bridge('/archive',{signal:AbortSignal.timeout(10000)});
      for(const [id,item] of Object.entries(plans)) {
        if(/^https:\/\/drive\.google\.com\/drive\/folders\/[\w-]+\/?$/.test(item?.url) &&
          Number.isSafeInteger(item.count) && item.count>=0)this.folders.set(id,item);
      }
      this.folderError=false;
    } catch { this.folderError=true; }
    this.drawArchive();
  }
  drawArchive() {
    const box=this.find('[data-originals]');
    if(!box)return;
    const id=this.plan.id, folder=this.folders.get(id);
    if(!folder) {
      if(!this.helperPlans?.has(id))return;
      if(location.origin!==local){
        const {voice,text,spoken}=this.variant();
        const query=spoken?'&amp;voice='+voice+'&amp;text='+text:'';
        box.innerHTML=`<a href="${local}/?plan=${id}${query}" target="_blank" rel="noopener noreferrer">Arkivera original i Drive ↗</a>`;
      } else if(this.folderError)box.innerHTML='<button class="text-button" data-act="folders">Drive kunde inte nås. Försök igen</button>';
      return;
    }
    const items=this.uploads.filter(x=>x.id===id);
    const done=items.filter(x=>x.done).length;
    if(!box.querySelector('[data-takes]'))box.innerHTML=`<article class="panel post-archive">
      <div class="panel-header"><h2>Original till Drive</h2><span data-pairs></span></div>
      <div class="post-block">
        <button class="post-file" data-act="originals">
          <b>Välj eller släpp råklipp och röstinspelningar</b>
          <small>Uppladdningen startar direkt · två kopior per fil · max 20 GiB per fil</small>
        </button>
        <input type="file" hidden multiple data-takes accept="${archiveTypes}">
        <div role="status" aria-live="polite" data-take-progress></div>
        <p class="post-tip">Behåll originalen tills båda kopiorna har verifierats. <a href="${escape(folder.url)}" target="_blank" rel="noopener noreferrer">Öppna Drive-mappen ↗</a> Manuell uppladdning ger en kopia.</p>
      </div></article>`;
    box.querySelector('[data-pairs]').textContent=`${folder.count} ${folder.count===1?'verifierat filpar':'verifierade filpar'}`;
    box.querySelector('[data-take-progress]').innerHTML=items.length?`
      <p>${done} av ${items.length} filer klara i den här omgången</p>
      ${items.map(x=>`<div class="post-take"><span>${escape(x.name)}</span>
        <span class="${x.error?'take-error':''}">${escape(x.error||x.status)}</span>
        ${x.error&&x.file?`<button class="text-button" data-act="retry-take" data-index="${this.uploads.indexOf(x)}">Försök igen</button>`:''}</div>`).join('')}`:'';
  }
  addOriginals(files) {
    const id=this.plan.id;
    if(location.origin!==local||!this.folders.has(id))return;
    for(const file of files) {
      const ext=file.name.slice(file.name.lastIndexOf('.')).toLowerCase();
      const error=!archiveTypes.split(',').includes(ext)?'Välj en ljud- eller videofil.':
        !file.size||file.size>20*1024**3?'Filen är tom eller större än 20 GiB.':'';
      this.uploads.push({id,ticket:crypto.randomUUID().replaceAll('-',''),name:file.name,file:error?null:file,error,status:'I kö'});
    }
    this.sendOriginals();
  }
  async sendOriginals() {
    this.drawArchive();
    if(this.sending)return;
    this.sending=true;
    try {
      let item;
      while((item=this.uploads.find(x=>x.file&&!x.error))) {
        item.status='Laddar upp och verifierar…';
        this.drawArchive();
        try {
          const result=await bridge('/archive/'+item.id,{method:'POST',body:item.file,headers:{
            'Content-Type':'application/octet-stream','X-Upload-Id':item.ticket,'X-File-Name':encodeURIComponent(item.name)
          }});
          if(!result.name||!Number.isSafeInteger(result.count)||result.count<1)throw Error('Kunde inte bekräfta båda kopiorna.');
          this.folders.get(item.id).count=result.count;
          Object.assign(item,{done:true,file:null,status:'Två kopior verifierade ✓'});
        } catch(err) {
          item.error=err instanceof TypeError?'Kontakten bröts. Behåll originalet.':err.message||'Behåll originalet och försök igen.';
        }
        this.drawArchive();
      }
    } finally {this.sending=false;}
  }
  find(selector) { return this.querySelector(selector); }
  get plan(){ return this.plans[this.index]; }
  variant(p=this.plan) {
    const selected=this.choices[p.id];
    const code=name=>p.locales&&has(p.locales,selected?.[name])?selected[name]:'en';
    const voice=code('voice'),text=code('text'),pair=voice+'-'+text;
    // Older English drafts and their IndexedDB entries use the unmodified plan ID.
    const id=pair==='en-en'?p.id:p.id+':'+pair;
    const path=moviePath(p.id,pair);
    const available=p.exports?.[pair]===path;
    const movie=location.origin===local&&available?path:null;
    return {voice,text,pair,id,movie,available,spoken:p.locales?.[voice],written:p.locales?.[text]};
  }
  draft(p=this.plan) {
    const {id,written}=this.variant(p);
    const fresh=locale=>({target:p.target,copy:locale?.caption??p.caption,title:locale?.title??p.title});
    if(!has(this.drafts,p.id))this.drafts[p.id]={...fresh(p.locales?.en),checks:[]};
    if(!has(this.drafts,id))this.drafts[id]=fresh(written);
    // Rejoin the shared capture checklist after restoring drafts from JSON.
    this.drafts[id].checks=this.drafts[p.id].checks;
    return this.drafts[id];
  }
  setLanguages(voice,text) {
    const p=this.plan;
    if(!p.locales||!has(p.locales,voice)||!has(p.locales,text))return;
    this.choices[p.id]={voice,text};
    this.show();
  }
  merge(plans) {
    if(!Array.isArray(plans)||!plans.length||!plans.every(validPlan)) throw Error('Välj filen Recording plans.json.');
    const extra=this.plans.filter(p=>!plans.some(x=>x.id===p.id)&&(!p.id.startsWith('idea-')||has(this.drafts,p.id)&&this.drafts[p.id].filename));
    this.plans=[...new Map([...plans,...extra].map(p=>[p.id,p])).values()];
  }
  save() {
    try {
      localStorage.setItem(key,JSON.stringify({plans:this.plans,drafts:this.drafts,choices:this.choices,selected:this.plan.id}));
    } catch { this.find('.post-storage').textContent='Webbläsaren kunde inte spara utkastet. Behåll din originalfil.'; }
  }
  offline() {
    this.find('.post-notice').innerHTML=`Manus och automatisk förberedelse finns på din Mac. Tillåt lokalt nätverk i webbläsaren om den frågar. <a class="button secondary" href="${local}/" target="_blank" rel="noopener noreferrer">Öppna Posts på din Mac ↗</a> Du kan också läsa in Recording plans.json och ladda upp manuellt.`;
  }
  warn(message) {
    const el=this.find('[data-status]');
    if(el)el.textContent=message;
  }
  list() {
    this.find('[data-count]').textContent=`${this.plans.filter(p=>this.draft(p).live).length} / ${this.plans.length} ute`;
    this.find('[data-list]').innerHTML=this.plans.map((p,i)=>{
      const d=this.draft(p);
      return `<button class="post-item" data-pick="${i}" aria-pressed="${i===this.index}">
        <span>${number(i+1)}</span><span><strong>${escape(p.title)}</strong>
        <small>${p.locales?this.variant(p).pair.toUpperCase()+' · ':''}${accounts[d.target][1]} · ${stageLabel(d,this.variant(p).available)}</small></span></button>`;
    }).join('');
  }
  languagePanel({voice,text,written,movie,available,pair}) {
    if(!written)return '';
    const p=this.plan;
    const select=(name,label,value)=>`<label>${label}<select data-lang="${name}">
      ${Object.entries(languages).filter(([code])=>has(p.locales,code)).map(([code,name])=>
        `<option value="${code}" ${code===value?'selected':''}>${name}</option>`).join('')}</select></label>`;
    const hook=written.hook.split(/[|\n]+/).map(s=>s.trim()).filter(Boolean);
    if(hook.length===1&&hook[0].includes(' ')){
      const words=hook.pop().split(/\s+/), split=Math.ceil(words.length/2);
      hook.push(words.slice(0,split).join(' '),words.slice(split).join(' '));
    }
    return `<div class="post-languages">
      <div class="post-selects">${select('voice','Röst',voice)}${select('text','Text',text)}</div>
      <div class="post-tools">
        ${p.locales.es&&p.locales.fr?`<button class="button secondary" data-act="preset" aria-pressed="${pair==='es-fr'}">Spansk röst + fransk text</button>`:''}
        <button class="text-button" data-act="srt">Hämta undertexter · ${text.toUpperCase()}.srt ↓</button>
      </div>
      <div class="post-artwork">
        <div class="post-hook" lang="${text}">${hook.map(line=>`<span>${escape(line)}</span>`).join(' ')}</div>
        ${movie?`<img data-cover alt="Omslag · ${languages[text]}" width="108" height="192" decoding="async">
          <small hidden data-cover-error>Omslaget kunde inte visas.</small>`:''}
      </div>
      <p class="post-tip">Öppna med en kort rad i vitt och lyft sista orden i limegrönt. <a href="https://www.instagram.com/endlesspeaks.game/reel/DhFvhKdPZ5V/" target="_blank" rel="noopener noreferrer">Se exemplet från @endlesspeaks.game ↗</a></p>
      <p class="post-tip">${available&&!movie?
        `<a href="${local}/?plan=${p.id}&amp;voice=${voice}&amp;text=${text}" target="_blank" rel="noopener noreferrer">Öppna färdig film och omslag på din Mac ↗</a>`:movie?
        'Lyssna igenom den syntetiska berättarrösten och kontrollera undertexterna. <b>Använd video</b> lägger just den här filmen i ditt utkast. Du publicerar själv.':
        `Spela in rösten på ${languages[voice].toLowerCase()} och bifoga ljudet när du gör filmen. Kontrollera tiderna i SRT-mallen mot rösten. Språkvalet byter bara manus och text.`}</p>
      ${movie?`<div class="post-export">
        <strong>Färdig film · ${pair.toUpperCase()}</strong>
        <div class="actions">
          <a data-export="movie" download="${p.id}-${pair}.mp4" href="${movie}">Video ↓</a>
          <a data-export="cover" download="${p.id}-${pair}.cover.jpg" href="${movie.replace('.mp4','.cover.jpg')}">Omslag ↓</a>
          <button class="button" data-act="use-video">Använd video</button>
        </div>
        <span role="status" data-edit-status></span>
      </div>`:''}
    </div>`;
  }
  show() {
    this.release();
    this.list();
    const p=this.plan,d=this.draft(), ref=has(formats,p.source)?formats[p.source]:null;
    const variant=this.variant(),{voice,text,spoken,written}=variant;
    if(location.origin===local&&new URLSearchParams(location.search).has('plan')){
      history.replaceState(null,'','?plan='+p.id+(spoken?'&voice='+voice+'&text='+text:'')+location.hash);
    }
    const [platform,handle,editor]=accounts[d.target];
    const youtube=d.target===yt;
    this.find('[data-selected]').innerHTML=`
      <article class="panel post-script">
        <div class="post-block">
          <div class="post-kicker">${escape(p.map)} ${p.seconds?' · '+Number(p.seconds)+' s':''}</div>
          <h3 lang="${text}">${escape(written?.title??p.title)}</h3>
          ${ref?`<a href="${sourceLink(p.source)}" target="_blank" rel="noopener noreferrer">Original · ${ref[0]} visningar ↗</a>`:''}
        </div>
        ${this.languagePanel(variant)}
        ${p.beats.length?`<div class="panel-header"><h2>Manus & bild</h2><button class="text-button" data-act="script">Kopiera manus</button></div>
          ${p.beats.map(([time,line,shot],i)=>`<label class="post-beat">
          <input type="checkbox" data-shot="${i}" ${d.checks[i]?'checked':''} aria-label="Åk ${i+1} inspelat">
          <span>${escape(time)} s</span><span><b lang="${voice}">${escape(spoken?.voice[i]??line)}</b>
          ${written?`<span class="post-subtitle" lang="${text}">${escape(written.subs[i])}</span>`:''}
          <small>${escape(shot)}</small></span>
          </label>`).join('')}`:`<div class="post-block">${escape(ref?.[2]||'Lägg till din färdiga Shredbound-video nedan.')}</div>`}
      </article>
      <div data-originals></div>
      <article class="panel post-publish">
        <div class="panel-header"><h2>Video & konto</h2><span data-state></span></div>
        <div class="post-block">
          <p class="post-recommend">Förslag · ${recommendation(p)}</p><p>${escape(p.why)}</p>
          <div class="post-fields">
            <div data-drop>
              <video controls playsinline preload="metadata" hidden aria-label="Förhandsvisning"></video>
              <button class="post-file" data-act="file">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M12 15V3M7 8l5-5 5 5M4 15v5h16v-5"/></svg>
                <b>Välj färdig video</b><small>MP4 / MOV · max 1 GiB</small>
              </button>
              <input type="file" hidden data-video accept="video/mp4,video/quicktime,.mov,.mp4">
              <small data-info></small>
              <button class="text-button" data-act="remove" hidden>Ta bort video</button>
            </div>
            <div class="post-copy">
              <label>Konto<select data-field="target">${Object.entries(accounts).map(([id,[name,tag]])=>`<option value="${id}" ${d.target===id?'selected':''}>${name} · ${tag}</option>`).join('')}</select></label>
              ${youtube?`<label>Titel<input data-field="title" lang="${text}" maxlength="100" value="${escape(d.title)}"></label>`:''}
              <label>${youtube?'Beskrivning':'Inläggstext'}<textarea data-field="copy" lang="${text}" rows="4" maxlength="2200">${escape(d.copy)}</textarea></label>
              <div class="post-tools"><button class="text-button" data-act="copy">Kopiera text</button>
                <button class="button" data-act="post" disabled>Post ↗</button></div>
            </div>
          </div>
          <div data-status role="status" aria-live="polite"></div>
          <p class="post-tip">${this.connected?'Post öppnar '+platform+' i Chrome. Logga in som '+handle+'. När kontot är bekräftat fylls video och text i. Granska och publicera själv.':'Post öppnar '+platform+' för manuell uppladdning. Kontrollera '+handle+' innan du väljer filen.'}${youtube?' Studio kan spara ett privat utkast.':''}</p>
          <div class="post-tools"><details><summary>Öppna manuellt</summary>
            <p>Kontrollera ${handle} innan du bifogar filen.</p>
            <div class="actions"><a data-download hidden>Ladda ner video</a><button class="text-button" data-act="copy">Kopiera text</button>
              <a href="${editor}" target="_blank" rel="noopener noreferrer">${platform} ↗</a></div>
          </details><button class="text-button" data-act="mark" hidden></button></div>
        </div>
      </article>`;
    const cover=this.find('[data-cover]');
    if(cover){
      cover.onerror=()=>{cover.hidden=true;cover.nextElementSibling.hidden=false;};
      cover.src=variant.movie.replace('.mp4','.cover.jpg');
    }
    this.drawArchive();
    this.save();
    this.refresh();
    const item=this.find('[data-pick][aria-pressed=true]');
    if(item&&matchMedia('(max-width: 760px)').matches)this.find('[data-list]').scrollLeft=item.offsetLeft-this.find('[data-list]').offsetLeft;
    const token=this.selection;
    if(d.filename)recording(variant.id).then(file=>{
      if(this.selection!==token)return;
      if(!file||file.name!==d.filename||file.size!==d.bytes||file.lastModified!==d.modified)throw Error();
      this.preview(file);
    }).catch(()=>{if(this.selection===token)this.warn('Välj originalfilen igen. Webbläsaren hittar inte den sparade videon.');});
  }
  preview(file) {
    this.file=file;
    const video=this.find('video'), download=this.find('[data-download]');
    video.hidden=download.hidden=this.find('[data-act=remove]').hidden=false;
    const token=this.selection;
    const info=this.find('[data-info]');
    info.textContent=file.name;
    video.onloadedmetadata=()=>{
      if(this.selection!==token)return;
      this.loaded=!!(video.videoWidth && video.videoHeight && Number.isFinite(video.duration)&&video.duration>0);
      info.textContent=`${file.name} · ${video.videoWidth} × ${video.videoHeight} · ${video.duration.toFixed(1)} s`;
      this.refresh();
    };
    video.onerror=()=>{
      if(this.selection!==token)return;
      this.loaded=false;
      this.refresh();
      this.warn('Videon kan inte visas här. Prova MP4 med H.264 eller välj manuell uppladdning.');
    };
    this.url=URL.createObjectURL(file);
    video.src=download.href=this.url;
    download.download=file.name;
    this.find('[data-act=file] b').textContent='Byt video';
    this.refresh();
  }
  async localEdit(action) {
    const {movie,pair}=this.variant(),p=this.plan,d=this.draft(),token=this.selection;
    const attach=action==='use-video', cover=action==='cover';
    if(!movie||this.loadingMovie||(attach&&(d.live||d.job||d.busy||this.storing)))return;
    if(attach&&d.filename&&!confirm('Byt ut den sparade videon i den här språkversionen?'))return;
    const controller=this.loadingMovie=new AbortController();
    this.refresh();
    const status=this.find('[data-edit-status]');
    status.textContent=cover?'Hämtar omslaget…':'Hämtar filmen…';
    const name=p.id+'-'+pair+(cover?'.cover.jpg':'.mp4');
    let blob;
    try {
      // WebKit navigation downloads can omit Sec-Fetch-Site. Keep the helper
      // same-origin only by fetching the validated path before saving the blob.
      const path=cover?movie.replace('.mp4','.cover.jpg'):movie;
      const res=await fetch(path,{credentials:'omit',redirect:'error',cache:'no-store',signal:controller.signal});
      if(!res.ok||!res.headers.get('content-type')?.startsWith(cover?'image/jpeg':'video/mp4'))throw Error();
      if(attach&&Number(res.headers.get('content-length'))>1024**3){
        status.textContent='Filmen är större än 1 GiB. Hämta den för manuell uppladdning.';
        return;
      }
      blob=await res.blob();
      if(!blob.size)throw Error();
      status.textContent='';
    } catch {
      status.textContent='Kunde inte hämta filen. Kontrollera den på din Mac.';
      return;
    } finally {
      if(this.loadingMovie===controller){this.loadingMovie=null;this.refresh();}
    }
    if(this.selection!==token)return;
    if(attach) {
      await this.attach(new File([blob],name,{type:'video/mp4'}));
      if(this.draft()===d&&d.filename===name)this.find('.post-publish').scrollIntoView({block:'start'});
    } else downloadFile(name,blob);
  }
  async attach(file) {
    const d=this.draft(), {id}=this.variant(),token=this.selection;
    if(!file||d.live||d.job||d.busy||this.storing||this.loadingMovie)return;
    if(!/\.(mp4|mov)$/i.test(file.name)||file.size<12||file.size>1024**3)
      throw Error('Välj en MP4- eller MOV-video på högst 1 GiB.');
    if(await file.slice(4,8).text()!=='ftyp')throw Error('Filen ser inte ut som en MP4- eller MOV-video.');
    if(this.selection!==token||d.job||d.busy||d.live||this.storing||this.loadingMovie)return;
    this.storing=true;
    this.refresh();
    this.warn('Sparar videon i webbläsaren…');
    try {
      await recording(id,file);
      Object.assign(d,{filename:file.name,bytes:file.size,modified:file.lastModified,prepared:false,message:''});
      this.save();
      if(this.draft()===d)this.show();
    } catch {
      this.find('.post-storage').textContent='Videon kunde inte sparas lokalt. Använd ett vanligt fönster och kontrollera ledigt utrymme.';
    } finally { this.storing=false; this.refresh(); }
  }
  refresh() {
    if(!this.isConnected||!this.plan)return;
    const d=this.draft(), video=this.find('video');
    const locked=!!(d.job||d.live||d.busy||this.storing||this.loadingMovie);
    this.querySelectorAll('[data-field],[data-act=file],[data-act=remove],[data-act=use-video]').forEach(el=>el.disabled=locked);
    const invalid=d.target===yt && this.loaded && (video.videoWidth>video.videoHeight || video.duration>180);
    this.find('[data-act=post]').disabled=locked||!this.loaded||invalid;
    const mark=this.find('[data-act=mark]');
    mark.hidden=!d.filename;
    mark.disabled=Boolean(this.storing||this.loadingMovie||d.busy||(d.job&&!d.prepared&&!d.manual));
    mark.textContent=d.live?'Ångra publiceringsmarkering':'Markera som publicerad';
    this.find('[data-state]').textContent=stageLabel(d,this.variant().available);
    this.warn(invalid?'Shorts kräver stående eller kvadratisk video på högst tre minuter.':
      d.live?'Markerad som publicerad av dig.':d.message || '');
    this.list();
  }
  edit(field) {
    const d=this.draft();
    const name=field.dataset.field;
    if(!['title','copy'].includes(name)||d.live||d.job||d.busy)return;
    d[name]=field.value;
    d.prepared=false;
    d.message='';
    this.save();
    this.refresh();
  }
  async change(field) {
    const d=this.draft();
    if(field.matches('[data-lang]')) {
      this.setLanguages(this.find('[data-lang=voice]').value,this.find('[data-lang=text]').value);
    } else if(field.matches('[data-takes]')) {
      const files=[...field.files];field.value='';
      this.addOriginals(files);
    } else if(field.matches('[data-video]')) {
      const file=field.files[0];field.value='';
      await this.attach(file);
    } else if(field.matches('[data-import]')) {
      const file=field.files[0];field.value='';
      if(!file)return;
      if(file.size>1000000)throw Error('Välj en mindre manusfil.');
      try {
        this.merge(JSON.parse(await file.text()));
        this.index=0;
        this.show();
      }catch { this.find('.post-storage').textContent='Kunde inte läsa filen. Välj Recording plans.json.'; }
    } else if(field.matches('[data-shot]')) {
      d.checks[Number(field.dataset.shot)]=field.checked;
      this.save();this.refresh();
    } else if(field.dataset.field==='target'&&has(accounts,field.value)&&!d.live&&!d.job&&!d.busy) {
      d.target=field.value;
      d.prepared=false;
      d.message='';
      this.show();
    }
  }
  async clickAction(event) {
    const link=event.target.closest('a[data-export]');
    if(link){
      event.preventDefault();
      return this.localEdit(link.dataset.export);
    }
    const el=event.target.closest('button');
    if(!el||el.disabled)return;
    const d=this.draft(),p=this.plan;
    if(el.hasAttribute('data-pick')) {
      this.index=Number(el.dataset.pick);
      this.show();
      if(matchMedia('(max-width: 760px)').matches)this.find('[data-selected]').scrollIntoView({block:'start'});
      return;
    }
    switch(el.dataset.act) {
      case 'preset': this.setLanguages('es','fr');break;
      case 'use-video': await this.localEdit('use-video');break;
      case 'srt': {
        const {written,pair}=this.variant();
        downloadFile(p.id+'-'+pair+'.srt',new Blob([written.srt],{type:'application/x-subrip;charset=utf-8'}));
        break;
      }
      case 'folders': await this.loadFolders();break;
      case 'originals': this.find('[data-takes]').click();break;
      case 'retry-take': {
        const item=this.uploads[Number(el.dataset.index)];
        if(item?.id===p.id&&item.file&&item.error){item.error='';item.status='I kö';this.sendOriginals();}
        break;
      }
      case 'import': this.find('[data-import]').click(); break;
      case 'new': {
        const title=prompt('Vad ska videon heta?')?.trim();
        if(!title)return;
        const target=/klippare|clipper|recruit/i.test(title)?'tiktok:shredbound.clips':
          /shorts|tutorial|guide/i.test(title)?yt:/pov|challenge|förstaperson/i.test(title)?tt:ig;
        const why=target===ig?'Prova berättelsen på spelets Instagram.':target===tt?'Visa utmaningen i första sekunden.':
          target===yt?'Använd en titel som berättar vad du testar.':'Avsluta med INFO: LINK IN BIO för klippare.';
        this.index=this.plans.push({id:crypto.randomUUID(),title:title.slice(0,100),map:'Shredbound',target,why,caption:'',beats:[]})-1;
        this.show();break;
      }
      case 'file': this.find('[data-video]').click();break;
      case 'remove':
        if(!confirm('Ta bort videokopian från det här utkastet? Originalfilen finns kvar.'))return;
        await recording(this.variant().id,null);
        Object.assign(d,{filename:'',prepared:false,message:''});this.save();this.show();break;
      case 'script':
      case 'copy': {
        const text=el.dataset.act==='script'?(this.variant().spoken?.voice??p.beats.map(b=>b[1])).join('\n'):postText(d.target,d.title,d.copy);
        try {await navigator.clipboard.writeText(text);el.textContent='Kopierat ✓';}
        catch {if(el.dataset.act==='copy')this.find('textarea').select();this.warn('Markera och kopiera texten manuellt.');}
        break;
      }
      case 'mark':
        if(!d.live && !confirm(`Har du publicerat videon på ${accounts[d.target][1]}? Det här ändrar bara din lista.`))return;
        d.live=!d.live;this.save();this.refresh();break;
      case 'post': await this.prepare(d);break;
    }
  }
  async prepare(d) {
    if(!this.file||!this.loaded||d.live||d.busy||d.job||this.storing)return;
    const caption=postText(d.target,d.title,d.copy);
    const [platform,handle,editor]=accounts[d.target];
    if(!this.connected) {
      this.find('.post-publish details').open=true;
      this.warn(`Kontrollera ${handle} i ${platform}. Bifoga videon och klistra in texten manuellt.`);
      window.open(editor,'_blank','noopener,noreferrer');
      return;
    }
    d.busy=true;
    d.prepared=d.manual=false;
    d.message='Förbereder i Chrome…';
    this.refresh();
    try {
      const {id}=await bridge('/prepare',{method:'POST',body:this.file,headers:{
        'Content-Type':/\.mov$/i.test(this.file.name)?'video/quicktime':'video/mp4',
        'X-Target':d.target,'X-Caption':encodeURIComponent(caption)
      }});
      if(!/^[0-9a-f]{32}$/.test(id))throw Error('Kunde inte läsa status.');
      d.job=id;
      d.message=`Logga in som ${handle} i Chrome. Du publicerar själv.`;
    } catch(err) {
      d.message=err instanceof TypeError?'Ingen kontakt med Mac-hjälpen. Kontrollera Chrome och fortsätt manuellt.':err.message;
      if(this.draft()===d)this.find('.post-publish details').open=true;
    } finally {
      delete d.busy;
      this.save();this.refresh();this.poll();
    }
  }
  async poll() {
    if(!this.isConnected||this.polling)return;
    clearTimeout(this.timer);
    this.polling=true;
    const pending=Object.values(this.drafts).filter(d=>d.job);
    await Promise.all(pending.map(async d=>{
      try {
        if(!/^[0-9a-f]{32}$/.test(d.job))throw Error();
        const status=await bridge('/status/'+d.job,{signal:AbortSignal.timeout(4500)});
        if(status.stage==='review')d.prepared=true;
        d.manual=status.stage==='manual';
        d.message=status.message;
        if(!status.active)delete d.job;
      } catch {
        d.message='Status saknas. Kontrollera Chrome innan du försöker igen.';
        delete d.job;
      }
    }));
    this.polling=false;
    if(!this.isConnected)return;
    if(pending.length){
      this.save();this.refresh();
      if(this.draft().manual)this.find('.post-publish details').open=true;
    }
    if(Object.values(this.drafts).some(d=>d.job))this.timer=setTimeout(()=>this.poll(),1500);
  }
}
if(globalThis.customElements) customElements.define('sb-posts',Posts);

// The loopback helper runs Posts outside the main dashboard router.
if(globalThis.document?.querySelector('#posts-helper')){
  const panel=document.querySelector('#farm-panel');
  function helperTab(){
    const farm=location.hash==='#farm';
    document.querySelector('#post-panel').hidden=farm;
    panel.hidden=!farm;
    for(const link of document.querySelectorAll('nav a[href^="#"]')){
      if(link.hash===(farm?'#farm':'#posts'))link.setAttribute('aria-current','page');
      else link.removeAttribute('aria-current');
    }
    if(!farm)panel.replaceChildren();
    else if(!panel.firstChild){
      const frame=document.createElement('iframe');
      frame.className='farm-frame';
      frame.title='Shredbound · Farm';
      frame.referrerPolicy='no-referrer';
      frame.src='https://shredbound-dashboard.gabriel-erikss137086.chatgpt.site/farm/?company=shredbound';
      panel.append(frame);
    }
  }
  window.addEventListener('hashchange',helperTab);
  helperTab();
}
