import {periodOf} from './online.js';
import {compareSales, goalsFor, summarizeRange} from './sales-metrics.js';

const preference = 'shredbound.salesTarget.v1';
const money = value => value.toLocaleString('sv-SE',{maximumFractionDigits:2})+' kr';
const percent = value => value.toLocaleString('sv-SE',{maximumFractionDigits:1})+' %';
const day = date => date.toLocaleDateString('sv-SE',{day:'numeric',month:'short',year:'numeric'});
const clock = date => date.toLocaleTimeString('sv-SE',{hour:'2-digit',minute:'2-digit'});
const span = (start,end) => {
  const last=new Date(end.getTime()-1);
  return day(start)===day(last)?day(start):day(start)+' – '+day(last);
};

export function readTarget() {
  try {
    const setting=JSON.parse(localStorage.getItem(preference));
    if (['week','month'].includes(setting?.mode) && Number.isSafeInteger(setting.amount)
      && setting.amount>=1 && setting.amount<=1e9) return setting;
  } catch {}
  return null;
}

export function activeGoals(now=new Date()) {
  return goalsFor(readTarget(),now);
}

export function bindTargets(root,render,toast) {
  const form=root.querySelector('#sales-goal-form');
  if (!form) return;
  const save=target=>{
    try {
      if (target) localStorage.setItem(preference,JSON.stringify(target));
      else localStorage.removeItem(preference);
    } catch {
      form.querySelector('[role=alert]').textContent='Webbläsaren kunde inte spara målet.';
      return;
    }
    render();
    toast(target?'Försäljningsmålet är sparat.':'Standardmålen är återställda.');
  };
  form.addEventListener('submit',e=>{
    e.preventDefault();
    const mode=form.elements.mode.value, amount=form.elements.amount.valueAsNumber;
    if (!['week','month'].includes(mode)||!Number.isSafeInteger(amount)||amount<1||amount>1e9) return;
    save({mode,amount});
  });
  form.querySelector('[data-goal-reset]').addEventListener('click',()=>save(null));
  form.elements.mode.addEventListener('change',()=>{
    const amount=form.elements.amount;
    if (amount.value===amount.defaultValue) {
      amount.defaultValue=String(activeGoals()[form.elements.mode.value].toFixed(0));
      amount.value=amount.defaultValue;
    }
  });
}

function windowLabel(period) {
  const {start,end}=period;
  if (start.getTime()===end.getTime()) return day(start)+' kl. 00.00';
  if (end.getHours()===0 && end.getMinutes()===0 && end.getSeconds()===0 && end.getMilliseconds()===0)
    return span(start,end);
  return span(start,end)+' kl. '+clock(end);
}

function pyramid(p,max,type) {
  // A triangle's area is proportional to the SEK amount. Equal totals have equal areas.
  const size=p.complete&&max>0 ? 96*Math.sqrt(p.kr/max) : 0;
  const points=Array.from({length:4},(_,i)=>{
    const top=size*i/4,bottom=size*(i+1)/4;
    return `<polygon points="${110-top},${105-size+top} ${110+top},${105-size+top} ${110+bottom},${105-size+bottom} ${110-bottom},${105-size+bottom}" opacity="${1-i*.12}"/>`;
  }).join('');
  return `<figure class="sales-pyramid ${type}">
    <figcaption>${type==='before'?'Föregående':'Nuvarande'} period<small>${windowLabel(p)}</small></figcaption>
    <svg viewBox="0 0 220 112" aria-hidden="true" focusable="false">
      ${size?points:''}<path d="M8 106H212" stroke="currentColor" opacity=".7"/>
    </svg>
    <strong>${p.complete?money(p.kr):'—'}</strong><span>${p.complete?p.count+' köp':'Ofullständiga uppgifter'}</span>
  </figure>`;
}

function difference(delta,baseline,value,unit) {
  if (baseline===0) return value===0?'Oförändrat · 0 '+unit:'Från 0 till '+value+' '+unit;
  if (!Number.isFinite(delta)) return 'Saknar jämförelse';
  if (delta===0) return '±0 %';
  return (delta>0?'+':'−')+(Math.abs(delta)<0.05?'&lt;0,1 %':percent(Math.abs(delta)));
}

export function trendView(stripe,kind,now=new Date()) {
  if(!stripe?.admin||!stripe.connected)return '';
  const {current,previous,krChange,countChange,clamped}=compareSales(stripe,kind,now);
  const complete=current.complete&&previous.complete;
  const max=Math.max(current.kr,previous.kr);
  const trend=krChange>0?'up':krChange<0?'down':'flat';
  const headline=complete?difference(krChange,previous.kr,current.kr.toLocaleString('sv-SE'),'kr'):'—';
  const label=krChange>0?'Försäljningen ökade':krChange<0?'Försäljningen minskade':'Försäljning';
  const reason=!complete?'Underlaget är ofullständigt. Kontrollera Stripe innan du jämför perioderna.':
    previous.kr===0||previous.count===0?'Procentuell förändring kan inte beräknas från noll.':'';
  return `<section class="panel sales-trend">
    <div class="panel-header"><h2>Försäljningspyramid</h2><span>Stripe · SEK</span></div>
    <div class="pyramid-grid">
      ${pyramid(previous,max,'before')}
      <div class="sales-delta ${trend}"><span>${label}</span><b>${headline}</b>
        ${complete?`<span>${current.kr>previous.kr?'+':''}${money(Math.round((current.kr-previous.kr)*100)/100)}</span>
        <small>Antal köp · ${difference(countChange,previous.count,current.count,'köp')}</small>`:''}
      </div>
      ${pyramid(current,max,'now')}
    </div>
    <p class="sales-note">${reason} ${clamped?'Bara hela dagar som finns i båda månaderna jämförs.':'Samma tid i båda perioderna, lokal tid.'} Pyramidens yta visar försäljningen efter återbetalningar, före avgifter.</p>
  </section>`;
}

function progress(label,period,goal,actual) {
  const ratio=actual.complete&&goal>0?actual.kr*100/goal:null;
  const remaining=Math.round((goal-actual.kr)*100)/100;
  return `<div class="target-progress">
    <span class="target-label">${label}</span>
    <span class="target-dates">${span(period.start,period.end)}</span>
    <strong class="target-percent">${ratio==null?'—':percent(ratio)}</strong>
    <span>${actual.complete?money(actual.kr):'—'} av ${money(goal)}</span>
    <div class="meter" role="img" aria-label="${label} · ${ratio==null?'Underlag saknas':percent(ratio)}">
      <i style="width:${Math.min(100,ratio??0)}%"></i>
    </div>
    <small>${ratio==null?'Underlaget är ofullständigt':remaining>0?money(remaining)+' kvar':remaining===0?'Målet är nått':money(-remaining)+' över målet'}</small>
  </div>`;
}

export function targetView(stripe,now=new Date()) {
  if (!stripe?.admin||!stripe.connected)return '';
  const setting=readTarget(), monthly=setting?.mode==='month', goals=goalsFor(setting,now);
  const week={start:goals.weekStart,end:goals.weekEnd}, month=periodOf('month',now);
  const total=range=>summarizeRange(stripe,range.start,new Date(Math.min(now,range.end)));
  const weeks=monthly?`<details class="week-split">
    <summary>Se månadens ${goals.weeks.length} veckomål</summary>
    ${goals.weeks.map(w=>{
      const active=now>=w.start&&now<w.end;
      const actual=w.start>now?null:total(w);
      return `<div data-week-goal="${w.goal}" ${active?'aria-current="date"':''}>
        <span>${span(w.start,w.end)}${active?' · nu':''}</span><strong>${money(w.goal)}</strong>
        <span>${!actual?'Kommande':actual.complete?percent(actual.kr*100/w.goal):'Saknas'}</span>
      </div>`;
    }).join('')}
  </details>`:'';
  return `<section class="panel sales-targets">
    <div class="panel-header"><h2>Andel av målet</h2><span>${monthly?'Automatiska veckomål':setting?'Fast veckomål':'Standardmål'}</span></div>
    <div class="target-grid">
      ${progress(monthly?'Veckans del av månaden':'Veckomål',week,goals.week,total(week))}
      ${progress(setting?.mode==='week'?'Månadsnivå vid samma takt':'Månadsmål',month,goals.month,total(month))}
    </div>
    <p class="sales-note">${monthly?'Månadsmålet fördelas per kalenderdag. Korta veckor vid månadsskiften får en mindre andel.':setting?'Veckan börjar på måndag. Månadsnivån motsvarar veckomålet delat med sju, gånger antal dagar i månaden.':'Välj ett veckomål eller ange ett månadsmål för att räkna ut varje veckas andel.'}</p>
    ${weeks}
    <form id="sales-goal-form">
      <label>Period<select name="mode"><option value="week">Vecka</option><option value="month" ${monthly?'selected':''}>Månad</option></select></label>
      <label>Mål i kronor<input type="number" required min="1" step="1" max="1000000000" name="amount" value="${setting?.amount??goals.week}"></label>
      <button type="submit" class="button">Spara mål</button>
      <button type="button" class="text-button" data-goal-reset>Återställ</button>
      <small>Gäller Försäljning och Mål i den här webbläsaren tills du ändrar det.</small>
      <div role="alert"></div>
    </form>
  </section>`;
}
