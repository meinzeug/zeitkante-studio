"use strict";
const $=id=>document.getElementById(id);
const view=$("view"),status=$("status"), nav=[...document.querySelectorAll("nav button")];
const fmt=new Intl.NumberFormat("de-DE",{maximumFractionDigits:2});
const berlin=new Intl.DateTimeFormat("de-DE",{timeZone:"Europe/Berlin",dateStyle:"medium",timeStyle:"short"});
const date=x=>x ? berlin.format(new Date(x)) : "unbekannt";
function publicationDate(v){
 if(v.published_at_precision==="date" && v.published_on){
  const [year,month,day]=v.published_on.split("-");
  return day+"."+month+"."+year+" · Uhrzeit unbekannt";
 }
 return date(v.published_at);
}
const number=x=>x===null||x===undefined ? "nicht messbar" : fmt.format(x);
let page="overview", serial=0, offset=0, keyword="", sort="newest", allow=null;
const el=(tag,value,cls)=>{let n=document.createElement(tag);if(value!==undefined&&value!==null)n.textContent=String(value);if(cls)n.className=cls;return n};
const card=(title,...nodes)=>{let n=el("article",null,"card");n.append(el("h3",title),...nodes);return n};
const grid=(...nodes)=>{let n=el("div",null,"grid");n.append(...nodes);return n};
const p=(s,c)=>el("p",s,c);
const link=(text,url)=>{let n=el("a",text);if(url){try{let u=new URL(url,location.href);if(["https:","http:"].includes(u.protocol)){n.href=u.href;if(u.origin!==location.origin){n.rel="noopener noreferrer";n.target="_blank"}}}catch{}}return n};
function table(headers,rows){let wrap=el("div",null,"tablewrap"),t=el("table"),h=el("thead"),tr=el("tr");for(const a of headers){let th=el("th",a);th.scope="col";tr.append(th)}h.append(tr);t.append(h);let b=el("tbody");for(const row of rows){let r=el("tr");for(const item of row){let cell=el("td");cell.append(item instanceof Node?item:document.createTextNode(item??""));r.append(cell)}b.append(r)}t.append(b);wrap.append(t);return wrap}
function pairs(o){let q=new URLSearchParams(Object.entries(o).filter(x=>x[1]!==""&&x[1]!==null&&x[1]!==undefined));return q.toString()?"?"+q:""}
const berlinOffset=new Intl.DateTimeFormat("en",{timeZone:"Europe/Berlin",timeZoneName:"longOffset"});
function berlinMidnight(day){
 if(!day)return null;
 // Central European changes occur several hours after midnight; midnight UTC has the same offset.
 let part=berlinOffset.formatToParts(new Date(day+"T00:00:00Z")).find(x=>x.type==="timeZoneName");
 const offset=part&&part.value.match(/[+-]\d{2}:\d{2}$/);
 return day+"T00:00:00"+(offset?offset[0]:"+00:00");
}
const f=()=>({platform:$("platform").value,topic:$("topic").value.trim(),format:$("format").value,age_hours:$("age").value,since:berlinMidnight($("since").value)});
async function api(path,filters={}){const r=await fetch("/api/v1/"+path+pairs(filters),{credentials:"same-origin",cache:"no-store"});if(!r.ok)throw Error("Abruf fehlgeschlagen (HTTP "+r.status+").");return await r.json()}
function metricLabel(k){return ({views:"Aufrufe",likes:"Likes",shares:"Geteilt",comments:"Kommentare",saves:"Gespeichert",completion_rate:"Abschlussrate",average_watch_seconds:"Ø Wiedergabezeit",watch_seconds:"Wiedergabezeit gesamt",followers_gained:"Gewonnene Follower",subscribers_gained:"Gewonnene Abos",engaged_views:"Aktive Wiedergaben",shown_in_feed:"Im Shorts-Feed gezeigt",stayed_to_watch:"Weitergeschaut",retention_curve:"Bindungskurve"})[k]||k}
function rateCard(title,m){return card(title,el("p",number(m.value),"metric"),p(m.reason||("Gesamtzuwachs "+number(m.absolute)+" · Median "+number(m.median)+" · "+m.n+" Videos"),"sub"))}
function brief(q){return api("briefing",{platform:q.platform,topic:q.topic,format:q.format,age_hours:q.age_hours})}
async function overview(q){
 const [coverage,b,ideas]=await Promise.all([api("coverage",{platform:q.platform,since:q.since}),brief(q),api("ideas")]);const c=coverage[q.platform];
 const top=ideas.items.slice(0,3).map(i=>card(i.title,p(i.audience_question),p("Dafür: "+(i.supporting||"offen"),"sub"),p("Dagegen: "+(i.objection||"offen"),"sub"),p("Nächster Schritt: "+i.next_step)));
 return [el("h2","Was lohnt sich als Nächstes?"),grid(...(top.length?top:[card("Themen",p("Noch keine belegte Themenkarte angelegt."))]),card("Was schneiden?",p(b.recommended_edit)),card("Woran erkenne ich die Wirkung?",p(b.next_test.comparison),p(b.uncertainty,"warning"))),
 el("h2","Messwerte"),p(c.video_count+" Videos und "+c.photo_count+" Fotos im gewählten Veröffentlichungszeitraum; "+c.date_only_video_count+" Videos ohne genaue Uhrzeit. Briefingwerte: "+q.age_hours+" Stunden Messalter, "+b.sample_size+" passende Videos.","sub"),
 grid(rateCard("Abos/Follower je 1.000 Aufrufe",b.metrics.followers_per_1000_views),rateCard("Geteilt je 1.000 Aufrufe",b.metrics.shares_per_1000_views),rateCard("Kommentare je 1.000 Aufrufe",b.metrics.comments_per_1000_views))];
}
async function archive(q){
 const samples=await api("videos",{platform:q.platform,topic:q.topic,format:q.format,since:q.since,q:keyword,sort,offset,limit:30});
 const detail=el("div"),search=el("input");search.type="search";search.value=keyword;search.placeholder="Titel suchen";search.setAttribute("aria-label","Titel suchen");search.addEventListener("change",()=>{keyword=search.value;offset=0;void render()});
 const sorting=el("select");sorting.setAttribute("aria-label","Sortierung");for(const [v,t] of [["newest","Neueste"],["oldest","Älteste"],["title","Titel A–Z"]]){let option=el("option",t);option.value=v;option.selected=v===sort;sorting.append(option)}sorting.addEventListener("change",()=>{sort=sorting.value;offset=0;void render()});
 const actions=el("div",null,"actions");actions.append(search,sorting);
 const button=(label,fn)=>{let b=el("button",label);b.type="button";b.addEventListener("click",fn);return b};
 const rows=samples.items.map(v=>[button(v.title,async()=>{try{const [res,d]=await Promise.all([api("videos/"+v.id),api("videos/"+v.id+"/diagnosis",{hours:q.age_hours})]);detail.replaceChildren(card(v.title,p("Plattform-ID: "+v.video_id),link("Video öffnen",v.url),p("Datenstand getrennt vom Abruf; keine Addition kumulierter Werte.","sub"),table(["Quelle","Kennzahl","Wert","Datenstand","Abruf"],res.measurements.slice(0,30).map(m=>[m.source,metricLabel(m.metric),number(m.value)+" "+m.unit,date(m.as_of),date(m.fetched_at)])),p(d.time_intervals_reason||"")));detail.scrollIntoView({block:"start"});}catch(e){status.textContent=e.message}}),v.format,publicationDate(v),v.duration_seconds===null?"–":number(v.duration_seconds)+" s"]);
 if(offset>0)actions.append(button("Zurück",()=>{offset=Math.max(0,offset-30);void render()}));
 if(offset+30<samples.total)actions.append(button("Weitere Videos",()=>{offset+=30;void render()}));
 return [el("h2","Videoarchiv"),p(samples.total+" Einträge","sub"),actions,table(["Titel","Format","Veröffentlicht","Dauer"],rows),detail];
}
async function editorial(){
 const [x,y]=await Promise.all([api("ideas"),api("series")]);
 return [el("h2","Redaktion"),p("Themen, Primärquellen und belegte Verfahrensstände.","sub"),grid(...(x.items.length?x.items:[{title:"Noch keine Themenkarte",next_step:"Erster Prüfauftrag steht aus."}]).map(i=>card(i.title,p(i.audience_question||""),p("Rechte: "+(i.rights||"offen")+" · "+(i.stage||"unbekannt"),"sub"),link(i.source_url?"Primärquelle öffnen":"Keine Quelle belegt",i.source_url),p(i.next_step),p(i.due_at?"Wiedervorlage: "+date(i.due_at):"")))),el("h2","Reihen"),grid(...y.items.map(s=>card(s.title,p(s.summary),p(s.metric,"sub"),...s.episodes.map(e=>p(e.title+" · "+date(e.due_at))))))];
}
async function production(q){
 const b=await brief(q), dl=el("button","Briefing als JSON"), t=el("button","Briefing als Text");
 function download(name,content,type){const u=URL.createObjectURL(new Blob([content],{type})),a=el("a");a.href=u;a.download=name;a.click();URL.revokeObjectURL(u)}
 dl.addEventListener("click",()=>download("zeitkante-briefing.json",JSON.stringify(b,null,2),"application/json"));
 t.addEventListener("click",()=>download("zeitkante-briefing.txt",[b.audience_question,b.hypothesis,b.recommended_edit,...b.constraints,b.uncertainty].join("\n"),"text/plain"));
 const a=el("div",null,"actions");a.append(dl,t);
 return [el("h2","Schnittbriefing"),p("Briefing-ID: "+b.briefing_id,"sub"),grid(card("Zuschauerfrage",p(b.audience_question)),card("Ein Schnittversuch",p(b.recommended_edit),p(b.hypothesis,"warning")),card("Belege und Grenzen",p(b.sample_size+" passende Videos · Datenstand "+date(b.data_as_of)),p(b.uncertainty),...b.comparison_videos.map(x=>link(x.title,x.url)))),el("h2","Drei Einstiege"),grid(...b.hook_variants.map(x=>card(x.type,p(x.first_frame),p(x.first_words||"Wortlaut muss aus der Quelle belegt werden.","sub"),p(x.payoff)))),a];
}
async function experiments(q){
 const [x,y]=await Promise.all([api("experiments",{platform:q.platform}),api("reports/weekly")]);const report=y.platforms[q.platform];
 return [el("h2","Experimente"),grid(card("Wochenbericht",p(report.published_video_count+" veröffentlichte Videos"),p(report.keep||"Noch keine belastbare Regel zum Beibehalten."),p(report.next_change),p(report.open_question||"","warning")),...x.items.map(i=>card(i.hypothesis,p(i.change),p(i.comparison,"sub"),p("Prüfen: "+date(i.review_at)),p(i.result||"Ergebnis offen.","warning"))))];
}
async function data(q){
 const [co,j]=await Promise.all([api("coverage",{platform:q.platform,since:q.since}),api("measurement-jobs")]);
 const r=co[q.platform], cols=Object.entries(r.sources);
 return [el("h2","Datenquellen und Messplanung"),p("Quellwerte und kanalweite Messungen bleiben getrennt. „Unbekannt“ ist keine Null.","sub"),
           grid(...cols.map(([name,s])=>card(name,p(s.status==="importiert"?"Import bestätigt":"Kein Import nachgewiesen"),p("Letzter Abruf: "+date(s.last_fetched_at),"sub"),p("Belegter Datenstand: "+date(s.last_known_as_of),"sub"),
            table(["Kennzahl","Abdeckung"],Object.entries(s.metrics).filter(([k,v])=>v.available||["views","completion_rate","average_watch_seconds","followers_gained","subscribers_gained"].includes(k)).map(([k,v])=>[metricLabel(k),v.available+" von "+v.eligible]))))),
           el("h2","Kanalweite Messungen"),table(["Kennzahl","Wert","Zeitraum Ende","Quelle"],r.channel_observations.map(x=>[metricLabel(x.metric),number(x.value),date(x.period_end),x.source])),
           el("h2","Messaufträge"),table(["Video","Messalter","Fällig","Status"],j.items.filter(x=>x.platform===q.platform).map(x=>[x.video_id,x.age_hours+" h",date(x.due_at),({pending:"geplant",leased:"in Bearbeitung",done:"erfasst"})[x.state]])),p(""),link("Geschützte API-Dokumentation","/docs")];
}
const views={overview,archive,editorial,production,experiments,data};
async function render(){let request=++serial;status.textContent="Lade Studio…";try{const result=await views[page](f());if(request===serial){view.replaceChildren(...result);status.textContent=""}}catch(e){if(request===serial){status.textContent=e.message;view.replaceChildren(p("Daten konnten nicht geladen werden. Bitte aktualisieren.","warning"))}}}
for(const button of nav)button.addEventListener("click",()=>{for(const other of nav){other.classList.remove("active");other.removeAttribute("aria-current")}button.classList.add("active");button.setAttribute("aria-current","page");page=button.dataset.page;offset=0;void render()});
for(const key of ["platform","since","topic","format","age"])$(key).addEventListener("change",()=>{offset=0;void render()});
$("refresh").addEventListener("click",()=>void render());
api("health").then(h=>{$("system-state").textContent=h.data_mode==="test"?"Testbetrieb · keine echten Daten":"Privater Betrieb · "+h.version}).catch(()=>{$("system-state").textContent="Zustand unbekannt"});
void render();
