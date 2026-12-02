// tools/ewl-welink.js — збір вакансій EWL з платформи WeLink (https://platform-prod.ewl.com.pl/recruitment/job-advertisements).
// Запускається у вкладці платформи (користувач має бути залогінений). Токени не читаються: скрипт лише
// перехоплює відповіді, які сторінка сама отримує, і по черзі відкриває кожне оголошення.
// Номери на сайті: vacancies.json → ewlIds {correlationId: №}; нові оголошення отримують № = 10000 + jobPositionId.
// Використання (кожен виклик javascript_tool коротший за 40 с):
//   1) eval(<цей файл>)            — ставить перехоплювач і перезавантажує список (сторінка 1)
//   2) await window.__ewlStep()     — повторювати, доки state !== 'done' (кожен виклик ~20 с)
//   3) await window.__ewlBuild()    — window.__ew (масив вакансій), window.__eb64 (gzip+base64url)
// Службові поля: corr (correlationId), jp (jobPositionId), _co/_coFull/_about/_loc/_addr, _e (оплата за кандидата
// з платформи: rateForMale або rateForFemale для жіночих вакансій, максимум по приїздах), _pd (оплата по кожній даті приїзду), _seats (вільні місця).
(function(){
window.__cap=window.__cap||{};
if(!window.__ewlHooked){window.__ewlHooked=1;
 const oo=XMLHttpRequest.prototype.open,os=XMLHttpRequest.prototype.send;
 XMLHttpRequest.prototype.open=function(m,u){this.__u=u;return oo.apply(this,arguments)};
 XMLHttpRequest.prototype.send=function(){this.addEventListener('load',()=>{try{const u=String(this.__u);if(/all-job-advertisements/.test(u))window.__cap[u]=this.responseText}catch(e){}});return os.apply(this,arguments)};
 const of=window.fetch;window.fetch=async function(i){const r=await of.apply(this,arguments);try{const u=String(i&&i.url||i);if(/all-job-advertisements/.test(u))r.clone().text().then(t=>window.__cap[u]=t)}catch(e){}return r}}
const sl=ms=>new Promise(r=>setTimeout(r,ms));
const have=()=>new Set(Object.keys(window.__cap).filter(u=>/\/current\//.test(u)).map(u=>u.split('/current/')[1].split('?')[0]));
const pageNo=()=>{const t=(document.querySelector('.mat-mdc-paginator')||{}).innerText||'';const m=t.match(/(\d+)\s*-\s*\d+\s*з\s*(\d+)/);return m?Math.floor((+m[1]-1)/35)+1:1};
const total=()=>{const t=(document.querySelector('.mat-mdc-paginator')||{}).innerText||'';const m=t.match(/з\s*(\d+)/);return m?+m[1]:0};
const tilesFor=pg=>{const k=Object.keys(window.__cap).filter(u=>/tiles/.test(u)&&u.includes('$skip='+((pg-1)*35)+'&')&&!/searchText=/.test(u));return k.length?JSON.parse(window.__cap[k[k.length-1]]).value.map(v=>v.correlationId):null};
window.__ewlStep=async function(budget){budget=budget||20000;const t0=Date.now();
 if(/b2clogin|signin/i.test(location.href))return {state:'login'};
 const nx=document.querySelector('.mat-mdc-paginator-navigation-next'),pv=document.querySelector('.mat-mdc-paginator-navigation-previous');
 const pg=pageNo();let tiles=tilesFor(pg);
 if(!tiles){ // список завантажився до перехоплювача — перезавантажуємо його через пагінатор
  if(nx&&!nx.disabled){nx.click();await sl(3000);document.querySelector('.mat-mdc-paginator-navigation-previous').click();await sl(3000)}
  else if(pv&&!pv.disabled){pv.click();await sl(3000);document.querySelector('.mat-mdc-paginator-navigation-next').click();await sl(3000)}
  return {state:'tiles',pg,ok:!!tilesFor(pageNo())}}
 const rows=[...document.querySelectorAll('tbody tr')];
 for(let i=0;i<tiles.length;i++){const c=tiles[i];if(have().has(c))continue;if(Date.now()-t0>budget)return {state:'page',pg,got:have().size,total:total()};
  rows[i].click();let k=0;while(!have().has(c)&&k<25){await sl(150);k++}}
 const miss=tiles.filter(c=>!have().has(c)).length;if(miss)return {state:'page',pg,missing:miss,got:have().size,total:total()};
 if(nx&&!nx.disabled){nx.click();await sl(3500);return {state:'next',pg:pageNo(),got:have().size,total:total()}}
 return {state:'done',got:have().size,total:total()}};
window.__ewlBuild=async function(){
 const D=Object.keys(window.__cap).filter(u=>/\/current\//.test(u)).map(k=>JSON.parse(window.__cap[k])).filter(j=>j.status==='Published'&&!j.isWithdrawn);
 window.__det=D;
 const dec=s=>{const t=document.createElement('textarea');t.innerHTML=s;return t.value};
 const txt=h=>dec(String(h||'').replace(/<br\s*\/?>/gi,'\n').replace(/<\/(p|li|div|ul)>/gi,'\n').replace(/<li[^>]*>/gi,'\n- ').replace(/<span class='label(?:-bigger)?'>([^<]+)<\/span>/g,'\n§$1§ ').replace(/<span class='comment'>/g,'\n§comment§ ').replace(/<[^>]+>/g,' ')).replace(/ /g,' ').replace(/[ \t]+/g,' ').replace(/\n\s*/g,'\n');
 const sec=t=>{const o={};const parts=t.split(/§([^§]+)§/);for(let i=1;i<parts.length;i+=2){const k=parts[i].replace(/:$/,'').trim().toLowerCase();const v=parts[i+1].trim();if(!(k in o))o[k]=v;}return o};
 const full=(t,n)=>{t=(t||'').replace(/^[\s\-–◾•]+/gm,'').replace(/\s+/g,' ').trim();return t.length>n?t.slice(0,n).replace(/\s\S*$/,'')+'…':t};
 const num=s=>parseFloat(String(s).replace(/\s/g,'').replace(',','.'));
 const CUR=c=>/zł|зл|злот|pln/i.test(c)?'PLN':/€|євро|eur/i.test(c)?'EUR':/kč|czk/i.test(c)?'CZK':'';
 function grossOf(s){const cm=(s||'').match(/PLN|EUR|CZK|€|Kč|злотих|зл/i);if(!cm)return null;const all=(s.match(/\d[\d\s]*(?:[.,]\d+)?(?=\s*(?:PLN|EUR|CZK))/g)||[]).map(num).filter(x=>x>0);if(!all.length)return null;return {min:Math.min(...all),max:Math.max(...all),unit:/год/i.test(s)?'год':'міс',cur:CUR(cm[0])};}
 function netInfo(sal,firstLine){const g=grossOf(firstLine);if(!g)return null;const hr=[],mo=[];let upto=false,from=false;
  (sal||'').split(/\n|;|◾/).forEach(line=>{if(!/нетто|netto|чистими/i.test(line)||/прем|бонус|доплат|надбав|аванс|TRC|резидент|студент/i.test(line))return;
   const re=/(?:від\s*(\d[\d\s]*(?:[.,]\d+)?)\s*до\s*)?(\d[\d\s]*(?:[.,]\d+)?)(?:\s*[–-]\s*(\d[\d\s]*(?:[.,]\d+)?))?\s*(?:PLN|zł|злотих|зл|EUR|€|євро|CZK|Kč)?\.?\s*(?:нетто|netto)/gi;let m;
   while((m=re.exec(line))){const pre=line.slice(Math.max(0,m.index-18),m.index);if(/до\s*(?:приблизно\s*|близько\s*|≈\s*)?$/i.test(pre))upto=true;if(/від\s*$/i.test(pre))from=true;
    [m[1],m[2],m[3]].filter(Boolean).map(num).forEach(x=>{const big=g.cur==='CZK'?x>2000:x>200;
     if(!big&&g.unit==='год'){if(x<g.max*0.97&&x>g.min*0.6)hr.push(x);} else if(big){ if(g.unit==='год'||(x>=g.min*0.5&&x<g.max))mo.push(x);} });}});
  const use=hr.length?hr:mo; if(!use.length)return null; const mn=Math.min(...use),mx=Math.max(...use);
  return [mn,mx,hr.length?'год':'міс',g.cur,mn===mx?(upto?'до':from?'від':''):''];}
 const CO={poland:'Польща',polska:'Польща',lithuania:'Литва',litwa:'Литва','czech republic':'Чехія',czechia:'Чехія',czechy:'Чехія',slovakia:'Словаччина',słowacja:'Словаччина',netherlands:'Нідерланди',holandia:'Нідерланди',germany:'Німеччина',niemcy:'Німеччина'};
 const clean=s=>(s||'').replace(/https?:\/\/\S+/g,'').replace(/\b[\w.+-]+@[\w-]+\.[\w.]+/g,'').replace(/\+?\d[\d\s-]{8,}\d/g,'').replace(/[^.;]*координатор[^.;]*(підтримк|допомог|супровід)[^.;]*[.;]?/gi,'').replace(/[^.;]*(підтримк|допомог|супровід)[^.;]*координатор[^.;]*[.;]?/gi,'').replace(/\bEWL\b\s*/g,'').replace(/\s{2,}/g,' ').trim();
 const NO=/^(ні|немає|нема|відсутні|відсутність|не передбачені|не передбачено|брак|—|-)\.?$/i;
 const today=new Date();today.setHours(0,0,0,0);
 // Дати приїзду (projectEndDate) окремо для чоловіків і жінок — лише проєкти з вільними місцями для цієї статі.
 const tripsOf=(P,g)=>{const pl=n=>{const a=n%10,b=n%100;return n+' '+(a===1&&b!==11?'місце':a>=2&&a<=4&&(b<12||b>14)?'місця':'місць')};
  const M=new Map(),W=new Map();P.forEach(p=>{if(!p.projectEndDate)return;const d=new Date(p.projectEndDate);if(d<today)return;const v=p.vacancies||{};
  const m=v.currentNumberOfManAndAnyVacancies!=null?v.currentNumberOfManAndAnyVacancies:(p.numberOfManVacancies||0)+(p.numberOfAnyGenderVacancies||0);
  const w=v.currentNumberOfWomanAndAnyVacancies!=null?v.currentNumberOfWomanAndAnyVacancies:(p.numberOfWomanVacancies||0)+(p.numberOfAnyGenderVacancies||0);
  if(p.allowGender!=='Female'&&g!=='Жінки'&&m>0)M.set(+d,(M.get(+d)||0)+m);if(p.allowGender!=='Male'&&g!=='Чоловіки'&&w>0)W.set(+d,(W.get(+d)||0)+w)});
  const f=x=>[...x.keys()].sort((a,b)=>a-b).map(k=>{const y=new Date(k);return y.getUTCDate()+'.'+String(y.getUTCMonth()+1).padStart(2,'0')+' ('+pl(x.get(k))+')'}).join(', ');
  const a=f(M),b=f(W);if(!a&&!b)return '';
  return 'Приїзд: '+[a?'чоловіки — '+a:'',b?'жінки — '+b:''].filter(Boolean).join('; ')};
 const out=D.map(j=>{
  const a=txt(j.advertisementHtml),d=txt(j.advertisementDetailsHtml);const A=sec(a),S=sec(d);
  const nameM=(j.advertisementHtml||'').match(/template-list-job-position-name'>([^<]*)</);const title=dec(nameM?nameM[1]:j.jobPositionName||'').trim();
  const salLine=(A['заробітна плата']||'').split('\n')[0];const comment=A['comment']||'';
  const P=(j.recruitmentProjects||[]).filter(p=>p.isActive!==false);
  const country=CO[String((P[0]||{}).countryName||'').toLowerCase()]||'';
  const city=String(j.cityNames||(P[0]||{}).cityName||'').split(/[,;]/)[0].trim();
  const man=P.reduce((s,p)=>s+(p.numberOfManVacancies||0),0),wom=P.reduce((s,p)=>s+(p.numberOfWomanVacancies||0),0),any=P.reduce((s,p)=>s+(p.numberOfAnyGenderVacancies||0),0);
  const g=j.allowGender==='Female'?'Жінки':j.allowGender==='Male'?'Чоловіки':j.allowGender==='Any'?'Жінки та чоловіки':(!any&&wom&&!man)?'Жінки':(!any&&man&&!wom)?'Чоловіки':'Жінки та чоловіки';
  let age=null;const am=(A['вікові обмеження']||'').match(/(\d{2})\D+(\d{2})/);if(j.minAge&&j.maxAge)age=[j.minAge,j.maxAge];else if(am)age=[+am[1],+am[2]];
  const seats=P.reduce((s,p)=>s+(p.numberOfVacancies||0),0);
  const trips=tripsOf(P,g);
  const rate=Math.max(0,...P.map(p=>g==='Жінки'?(p.rateForFemale||0):(p.rateForMale||0)));
  // _pd — оплата за кандидата окремо по кожній даті приїзду: [[YYYY-MM-DD, чоловіки zł, жінки zł, місць ч, місць ж], …]
  const _pd=(()=>{const m=new Map();P.forEach(p=>{if(!p.projectEndDate)return;const d=new Date(p.projectEndDate);if(d<today)return;const v=p.vacancies||{};
   const k=d.getUTCFullYear()+'-'+String(d.getUTCMonth()+1).padStart(2,'0')+'-'+String(d.getUTCDate()).padStart(2,'0');
   const sm=v.currentNumberOfManAndAnyVacancies!=null?v.currentNumberOfManAndAnyVacancies:(p.numberOfManVacancies||0)+(p.numberOfAnyGenderVacancies||0);
   const sw=v.currentNumberOfWomanAndAnyVacancies!=null?v.currentNumberOfWomanAndAnyVacancies:(p.numberOfWomanVacancies||0)+(p.numberOfAnyGenderVacancies||0);
   const rm=g==='Жінки'||p.allowGender==='Female'?0:(p.rateForMale||0),rw=g==='Чоловіки'||p.allowGender==='Male'?0:(p.rateForFemale||0);
   const o=m.get(k)||[k,0,0,0,0];o[1]=Math.max(o[1],Math.round(rm));o[2]=Math.max(o[2],Math.round(rw));o[3]+=rm?sm:0;o[4]+=rw?sw:0;m.set(k,o)});
   return [...m.values()].filter(x=>x[1]||x[2]).sort((a,b)=>a[0]<b[0]?-1:1)})();
  const r={id:'',src:'trello',corr:j.correlationId,jp:j.jobPositionId,title,_co:(j.orgUnitFriendlyName||'').trim(),_coFull:j.companyName,_about:full(S['про компанію'],400),country,city,_loc:full(A['локація'],100),_addr:full(S['адреса місця роботи'],200),
   salary:full(salLine,80),net:netInfo(salLine+'\n'+comment,salLine)||'',stud:(/студент/i.test(comment)&&/нетто|netto/i.test(comment))?1:'',
   hours:full(A['місячна кількість годин'],30).replace(/\s*-\s*/,'–'),contract:full(A['тип контракту'],60),
   housing:clean(full(S['проживання'],700)),food:clean(full(S['харчування'],300)),who:g+(age?`, ${age[0]}–${age[1]} р.`:''),trips,
   desc:clean(full([S['опис посади'],S["обов'язки"]].filter(Boolean).join(' '),900)),schedule:clean(full([S['система змін'],S['години роботи та графік']].filter(Boolean).join('. '),500)),night:full(S['нічні зміни'],200),
   transport:clean(full(S['транспорт до роботи'],500)),req:clean(full([S['вимоги'],S['умови на робочому місці']?'Умови роботи: '+S['умови на робочому місці']:''].filter(Boolean).join(' '),700)),
   perks:clean(full([S['пільги'],S['премії та фінансові надбавки']].filter(x=>x&&!NO.test(x.trim())).join(' '),900)),own:full(S['доплата за власне житло'],80),
   age:age||[18,55],_e:rate,_pd,_seats:seats,left:seats>=30?'30+':seats>0?String(seats):''};
  ['housing','food','perks','transport','own'].forEach(k=>{if(NO.test((r[k]||'').trim())||/^0([.,]0+)?\s*(PLN|zł)?$/i.test(r[k]||''))r[k]=''});
  ['housing','food'].forEach(k=>{if(/^(так|tak)\.?$/i.test(r[k]))r[k]='Надається'});if(/^(так|tak)\.?$/i.test(r.transport))r.transport='Організований';
  Object.keys(r).forEach(k=>{if(r[k]===''||r[k]===false||r[k]==null)delete r[k]});return r});
 window.__ew=out;
 const s=new Blob([JSON.stringify(out)]).stream().pipeThrough(new CompressionStream('gzip'));const buf=new Uint8Array(await new Response(s).arrayBuffer());let b='';for(const x of buf)b+=String.fromCharCode(x);window.__eb64=btoa(b).replace(/\+/g,'-').replace(/\//g,'_');
 return {n:out.length,total:total(),b64:window.__eb64.length,noCity:out.filter(v=>!v.city).length}};
return 'ewl ready';})()
