"use strict";

const $ = id => document.getElementById(id);
const view = $("view");
const fmt = new Intl.NumberFormat("de-DE", {maximumFractionDigits: 2});
const number = value => value == null ? "unbekannt" : fmt.format(value);
const berlin = options => new Intl.DateTimeFormat("de-DE", {timeZone:"Europe/Berlin", ...options});
const stamp = berlin({dateStyle:"medium", timeStyle:"short"});
const date = value => value ? stamp.format(new Date(value)) : "unbekannt";
const day = value => value ? value.split("-").reverse().join(".") : "unbekannt";
const published = v => v.published_at ? date(v.published_at) : day(v.published_on) + " · Uhrzeit unbekannt";
const platforms = {tiktok:"TikTok", youtube:"YouTube"};
const formats = {short:"Short", long:"Langvideo", video:"Video", photo:"Foto"};
const windows = {1:"1 Stunde",6:"6 Stunden",24:"24 Stunden",72:"72 Stunden",168:"7 Tage",672:"28 Tage"};
const sources = {youtube_studio:"YouTube Studio", tiktok_studio:"TikTok Studio", metricool:"Metricool",
  youtube_data_api:"YouTube Data API", youtube_analytics:"YouTube Analytics", tiktok_api:"TikTok API", csv:"CSV", manual:"Manuelle Eingabe"};
const metrics = {views:"Aufrufe", shares:"Geteilt", likes:"Likes", comments:"Kommentare", saves:"Gespeichert",
  followers_gained:"Gewonnene Follower", subscribers_gained:"Gewonnene Abos", retention_curve:"Bindungskurve",
  completion_rate:"Abschlussrate", average_watch_seconds:"Ø Wiedergabezeit", watch_seconds:"Wiedergabezeit gesamt", watch_hours:"Wiedergabezeit gesamt",
  engaged_views:"Engaged Views", shown_in_feed:"Im Shorts-Feed gezeigt", stayed_to_watch:"Weitergeschaut",
  shorts_feed_reported_watch_share:"Shorts-Feed · angesehen",shorts_feed_reported_swipe_share:"Shorts-Feed · weggewischt",
  traffic_shorts_feed:"Aufrufe aus dem Shorts-Feed",net_subscribers:"Abos (netto)",net_followers:"Follower (netto)",
  early_retention:"Bindung am Anfang", reach:"Reichweite", returning_viewers:"Wiederkehrende Zuschauer",
  impressions:"Impressionen", average_viewed_percentage:"Ø Wiedergabe in Prozent", impressions_click_through_rate:"Klickrate"};
const units = {seconds:"s", hours:"Std.", percent:"%", count:"", ratio:"Anteil", percentage:"%"};
const rights = {pending:"Prüfung offen",verified:"geprüft",not_granted:"nicht erteilt"};
const stages = {announcement:"Ankündigung",motion:"Antrag",debate:"Debatte",decision:"Entscheidung",effective:"in Kraft",unknown:"unbekannt"};
const results = {open:"offen",passed:"bestanden",failed:"nicht bestanden"};
const growth = platform => platform === "youtube" ? "subscribers_gained" : "followers_gained";
const growthName = platform => platform === "youtube" ? "Abos" : "Follower";
const label = key => Object.hasOwn(metrics,key) ? metrics[key] : key;
const valueWithUnit = m => (m.kind==="estimate" ? "≈ " : "")+number(m.value) + " " + (Object.hasOwn(units,m.unit) ? units[m.unit] : m.unit);
const unitName = key => ({seconds:"Sekunden",hours:"Stunden",count:"Anzahl",percent:"Prozent",ratio:"Anteil"})[key] || key;
const period = m => m.period_from_on ? day(m.period_from_on)+" – "+day(m.period_through_on) :
  m.period_start ? date(m.period_start)+" – "+date(m.period_end) : "Seit Veröffentlichung";
function duration(seconds) {
  if (seconds == null) return "Dauer offen";
  const n = Math.round(seconds);
  return [n >= 3600 ? Math.floor(n / 3600) : null, Math.floor(n / 60) % 60, n % 60]
    .filter(x => x !== null).map((part,i) => i ? String(part).padStart(2,"0") : part).join(":");
}

function node(tag, cls, ...children) {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  item.append(...children.flat().filter(x => x != null));
  return item;
}
const p = (text,cls="") => node("p",cls,text);
const h = (text,level=2) => node("h"+level,"",text);
const row = (...items) => node("div","row",...items);
const group = (...items) => node("div","grid",...items);
const card = (...items) => node("article","panel",...items);
const section = (title,action) => node("div","section",h(title),action);
const details = (title,...items) => node("details","",node("summary","",title),...items);
const hint = text => p(text,"sub");
const note = text => p(text,"note");
const kicker = text => node("span","kicker",text);
const symbols = {
  refresh:"M20 6v5h-5 M4 18v-5h5 M4.5 9a8 8 0 0 1 14.8-1L20 11 M4 13l.7 3a8 8 0 0 0 14.8-1",
  arrow:"M4 12h16m-6-6 6 6-6 6", back:"M20 12H4m6-6-6 6 6 6",
  open:"M14 4h6v6m0-6L10 14 M10 5H5v14h14v-5",
  video:"M3 5h13v14H3z M16 10l5-3v10l-5-3",
  photo:"M3 4h18v16H3z M3 17l5-5 4 4 4-5 5 6 M8 8h1v1H8z",
  cards:"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  rows:"M3 5h18M3 12h18M3 19h18",
  edit:"M8.5 8.5a3.5 3.5 0 1 1-5-5 3.5 3.5 0 0 1 5 5Zm0 7a3.5 3.5 0 1 0-5 5 3.5 3.5 0 0 0 5-5ZM8.5 8.5 20 20M8.5 15.5 20 4",
  chart:"M4 20v-6m7 6V9m7 11V4", topic:"M4 4h16v13H9l-5 4V4z M8 9h8m-8 4h4",
  growth:"M3 18l7-7 4 4 7-9 M15 6h6v6",
  share:"M4 19c0-7 3-10 10-10V4l7 7-7 7v-5c-5 0-7 2-10 6z",
  calendar:"M3 6h18v15H3z M3 11h18 M8 3v6m8-6v6",
  search:"M16 16l5 5 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0",
};
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns,"svg"), path = document.createElementNS(ns,"path");
  svg.setAttribute("viewBox","0 0 24 24");
  svg.setAttribute("class","glyph");
  svg.setAttribute("aria-hidden","true");
  path.setAttribute("d",symbols[name]);
  svg.append(path);
  return svg;
}
function button(title, action, cls="") {
  const b = node("button",cls,title);
  b.type = "button";
  b.addEventListener("click",action);
  return b;
}
function query(options) {
  const params = new URLSearchParams(Object.entries(options).filter(([,v]) => v != null && v !== ""));
  return params.size ? "?" + params : "";
}
const route = (page,options={}) => "#" + page + query(options);
function link(href, cls, ...items) {
  const a = node("a",cls,...items);
  a.href = href;
  return a;
}
const action = (title,href) => link(href,"cta",title,icon("arrow"));
function external(title,url) {
  try {
    const parsed = new URL(url);
    if (["https:","http:"].includes(parsed.protocol) && !parsed.username && !parsed.password) {
      const a = link(parsed.href,"cta",title,icon("open"));
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      return a;
    }
  } catch { /* Missing or invalid source. */ }
  return hint(title + " · nicht hinterlegt");
}
function original(v) {
  if (v.platform === "tiktok" && v.kind === "PHOTO" && /^@[a-zA-Z0-9._]+$/.test(v.channel_id)
      && /^\d{12,25}$/.test(v.video_id)) return "https://www.tiktok.com/" + v.channel_id + "/photo/" + v.video_id;
  return v.url;
}
function field(name,title,control) {
  control.name = name;
  control.id = "field-" + name;
  return node("label","field",title,control);
}
function choice(name,title,options,selected="") {
  const select = node("select");
  for (const [key,label] of Object.entries(options)) select.add(new Option(label,key,false,key===String(selected)));
  return field(name,title,select);
}
function input(name,title,type,value="",placeholder="") {
  const control = node("input");
  Object.assign(control,{type,value,placeholder});
  if (type === "search") control.maxLength = 150;
  return field(name,title,control);
}
function table(headers,rows) {
  if (!rows.length) return hint("Noch keine Einträge.");
  const list = node("tbody");
  for (const values of rows) {
    const tr = node("tr","",values.map((v,i) => {
      const td = node("td","",v ?? "unbekannt");
      td.dataset.label = headers[i];
      return td;
    }));
    const target = tr.querySelector("a.entry");
    if (target) {
      tr.className = "clickable";
      tr.addEventListener("click",e => {
        if (!e.target.closest("a") && !getSelection().toString()) target.click();
      });
    }
    list.append(tr);
  }
  return node("div","tablewrap",node("table","",node("thead","",node("tr","",headers.map(title => {
    const th = node("th","",title); th.scope = "col"; return th;
  }))),list));
}
async function api(path,params={}) {
  const response = await fetch("/api/v1/" + path + query(params),{credentials:"same-origin",cache:"no-store",
    redirect:"error",signal:AbortSignal.timeout(15000)});
  if (!response.ok) throw new Error(({401:"Anmeldung erforderlich.",403:"Der Zugang hat keine Leserechte.",
    404:"Der Eintrag wurde nicht gefunden.",422:"Bitte die Filter prüfen."})[response.status] || "Datenabruf fehlgeschlagen (HTTP " + response.status + ").");
  return response.json();
}
function context(q) {
  return {platform:Object.hasOwn(platforms,q.platform) ? q.platform : "tiktok",
    age_hours:Object.hasOwn(windows,q.age_hours) ? q.age_hours : "24"};
}
function scope(page,q,extended=false) {
  const {platform,age_hours} = context(q);
  const fields = [choice("platform","Plattform",platforms,platform),choice("age_hours","Messalter",windows,age_hours)];
  if (extended) fields.push(choice("format","Format",{"":"Alle Videoformate",short:"Short",video:"Video",long:"Langvideo"},q.format));
  const controls = node("div","scope",fields);
  controls.addEventListener("change",e => {
    navigate(route(page,{...q,[e.target.name]:e.target.value}));
  });
  return controls;
}
function heading(title,sub,controls) {
  return node("div","heading",node("div","",sub ? kicker(sub) : null,h(title,1)),controls);
}
function preview(v,mode="") {
  const photo = v.kind === "PHOTO";
  const wrap = node("div","preview " + mode);
  const fallback = () => {
    wrap.classList.add("placeholder");
    wrap.querySelector("img")?.remove();
    wrap.prepend(node("span","fallback",icon(photo ? "photo" : "video"),photo ? "Keine Fotovorschau" : "Keine Videovorschau"));
  };
  if (v.preview_url === "/api/v1/videos/" + v.id + "/preview") {
    const img = node("img");
    Object.assign(img,{loading:"lazy",decoding:"async",width:480,height:600,alt:""});
    img.addEventListener("error",fallback,{once:true});
    img.src = v.preview_url;
    wrap.append(img);
  } else fallback();
  if (mode !== "large") {
    wrap.append(node("span","type",icon(photo ? "photo" : "video"),formats[v.format]));
    if (!photo) wrap.append(node("span","duration",duration(v.duration_seconds)));
  }
  return wrap;
}
function postRoute(id,back) {
  const age_hours = context(Object.fromEntries(new URLSearchParams(back.split("?")[1]))).age_hours;
  return route("beitrag",{id,back,age_hours});
}
function tile(v,back) {
  const a = link(postRoute(v.id,back),"tile",preview(v),
    node("div","tileinfo",node("div","byline",node("strong","",platforms[v.platform]),day(v.published_on)),h(v.title,3)));
  a.id = "post-" + v.id;
  return a;
}
const gallery = (items,back) => node("div","gallery",items.map(v => tile(v,back)));
function metric(title,value,sub,target,symbol) {
  return link(target,"stat",node("span","statname",icon(symbol),title),node("strong","",value),node("span","sub",sub,icon("arrow")));
}
function sourceRoute(q,key,video,provider) {
  const {platform,age_hours} = context(q);
  return route("quellen",{platform,age_hours,metric:key,video,source:provider || platform+"_studio",back:video ? current() : null});
}
function ideaLink(i,q,page="thema") {
  return route(page,{...context(q),format:q.format,idea:i.id});
}
function proposal(q) {
  return route("thema",{...context(q),from:q.from});
}
function overviewTopic(i,ref,q) {
  if (i) return {title:i.title,body:i.audience_question,url:ideaLink(i,q),cta:"Themenkarte öffnen"};
  if (ref) return {title:ref.topic || ref.title,body:"Recherchevorschlag aus dem Archiv. Was ist seitdem passiert?",
    url:proposal({...q,from:ref.id}),cta:"Themenkarte öffnen"};
  return {title:"Thema noch offen",body:"Für die erste Themenkarte fehlt eine belegte Quelle.",url:"#redaktion",cta:"Redaktion öffnen"};
}
function task(symbol,title,line,body,target,cta) {
  return link(target,"task "+symbol,node("div","tasklabel",icon(symbol),title),h(line,2),p(body),
    node("span","cta",cta,icon("arrow")));
}
function rateInfo(m) {
  return m.value == null ? "Datenquelle prüfen" : number(m.absolute)+" bei "+number(m.views)+" Aufrufen · "+m.n+" Videos";
}
async function overview(q) {
  const ctx = context(q), {platform,age_hours} = ctx;
  const [coverage,b,ideas,refs,latest] = await Promise.all([api("coverage",{platform}),api("briefing",ctx),
    api("ideas"),api("videos",{has_source:true,kind:"VIDEO",limit:1}),api("videos",{platform,limit:4})]);
  const c = coverage[platform], m = b.metrics.followers_per_1000_views, shares = b.metrics.shares_per_1000_views;
  const topic = overviewTopic(ideas.items.find(i => i.rights !== "not_granted"),refs.items[0],ctx);
  const drill = (rate,key) => rate.value == null ? sourceRoute(ctx,key) : route("experimente",ctx);
  const archive = route("archiv",ctx);
  return [heading("Heute in der Redaktion",berlin({dateStyle:"full"}).format(new Date()),scope("uebersicht",ctx)),
    node("div","tasks",
      task("topic","Welches Thema lohnt sich?",topic.title,topic.body,topic.url,topic.cta),
      task("edit","Was ändern wir im Schnitt?","Mit dem O-Ton einsteigen","Im ersten Bild Sprecher und Thema zeigen. Den ersten Satz vollständig lassen.",route("produktion",ctx),"Briefing öffnen"),
      task("chart","Woran messen wir es?",growthName(platform)+" je 1.000 Aufrufe","Nach "+windows[age_hours]+" prüfen. "+(m.n<5 ? "Für einen Vergleich fehlen passende Videos." : "Mit ähnlichen Videos vergleichen."),
        drill(m,growth(platform)),m.value == null ? "Datenlücke prüfen" : "Zum Vergleich")),
    section("Archiv und Wirkung",link(archive,"more",platforms[platform],icon("arrow"))),
    node("div","stats",
      metric("Videos",number(c.video_count),"Im Archiv",route("archiv",{...ctx,kind:"VIDEO"}),"video"),
      metric("Fotos",number(c.photo_count),"Im Archiv",route("archiv",{...ctx,kind:"PHOTO"}),"photo"),
      metric(growthName(platform)+" / 1.000",m.value == null ? "Nicht messbar" : number(m.value),rateInfo(m),drill(m,growth(platform)),"growth"),
      metric("Geteilt / 1.000",shares.value == null ? "Nicht messbar" : number(shares.value),rateInfo(shares),drill(shares,"shares"),"share")),
    row(action("Einzelberichte und Wochenvergleich",route("experimente",ctx))),
    details("Wie wird verglichen?",hint("Archivzahlen umfassen alle Veröffentlichungen auf "+platforms[platform]+". Die Raten beziehen sich auf Videos mit belegtem Messalter von "+windows[age_hours]+"."),
      hint("Die Übersicht umfasst alle Themen, Formate und Laufzeiten. "+b.uncertainty),hint("Für den nächsten Versuch: "+b.next_test.comparison),action("Zu den Messwerten",route("experimente",ctx))),
    section("Zuletzt veröffentlicht",action("Alle Beiträge",archive)),
    latest.items.length ? gallery(latest.items,location.hash || "#uebersicht") : hint("Auf dieser Plattform sind noch keine Beiträge im Archiv.")];
}

// Dates are Berlin calendar days, including changes between summer and winter time.
function boundary(value,end=false) {
  if (!value) return null;
  const time = end ? "T23:59:59.999999" : "T00:00:00";
  const parts = berlin({timeZoneName:"longOffset"}).formatToParts(new Date(value+time+"Z"));
  return value+time+parts.find(x => x.type === "timeZoneName").value.slice(-6);
}
const cleanArchive = q => Object.fromEntries(["platform","age_hours","kind","topic","format","coverage","q","since","until","sort","offset","layout"]
  .filter(key => q[key]).map(key => [key,q[key]]));
function archiveForm(q,topics) {
  const box = node("form","filters");
  const controls = [
    input("q","Suche","search",q.q,"Titel suchen"),
    choice("platform","Plattform",{"":"Alle Plattformen",...platforms},q.platform),
    choice("kind","Beitragstyp",{"":"Alle Beiträge",VIDEO:"Videos",PHOTO:"Fotos"},q.kind),
    choice("format","Format",{"":"Alle Formate",...formats},q.format),
    choice("sort","Sortieren", {newest:"Neueste zuerst",oldest:"Älteste zuerst",title:"Titel A–Z"},q.sort),
    choice("topic","Thema",Object.fromEntries([["","Alle Themen"],...topics.map(t=>[t,t])]),q.topic),
    input("since","Von","date",q.since),input("until","Bis","date",q.until),
    choice("coverage","Messwerte für Videos",{"":"Alle Datenstände",measured:"Mit Messwerten",unmeasured:"Ohne Messwerte",
      dated:"Mit Datenstand",undated:"Ohne Datenstand",missing_growth:"Ohne Zuwachswert"},q.coverage)
  ];
  const submit = node("button","primary","Anwenden"); submit.type = "submit";
  const actions = row(submit,link(route("archiv",{layout:q.layout}),"clear","Zurücksetzen"));
  const summary = Object.entries({platform:platforms,kind:{VIDEO:"Videos",PHOTO:"Fotos"},format:formats,topic:{},since:{},until:{},coverage:{}})
    .filter(([name])=>q[name]).map(([name,names])=>Object.hasOwn(names,q[name]) ? names[q[name]] :
      name === "topic" ? q[name] : name === "coverage" ? "Messwerte" : day(q[name]));
  const advanced = details("Filter und Sortierung"+(summary.length ? " · "+summary.join(" · ") : ""),node("div","advanced",controls.slice(1)));
  const narrow = matchMedia("(max-width:680px)");
  if (narrow.matches) box.append(controls[0],advanced,actions);
  else box.append(...controls,actions);
  const form = box.elements;
  form.kind.onchange = () => {
    if (form.kind.value === "PHOTO") {
      form.format.value = "photo"; form.coverage.value = "";
    } else if (form.format.value === "photo") form.format.value = "";
  };
  form.format.onchange = () => {
    if (form.format.value) form.kind.value = form.format.value === "photo" ? "PHOTO" : "VIDEO";
    if (form.format.value === "photo") form.coverage.value = "";
  };
  form.coverage.onchange = () => {
    if (form.coverage.value) {
      form.kind.value = "VIDEO";
      if (form.format.value === "photo") form.format.value = "";
    }
  };
  box.addEventListener("submit",event => {
    event.preventDefault();
    form.until.setCustomValidity(form.since.value && form.until.value && form.since.value > form.until.value ?
      "Das Ende liegt vor dem Beginn." : "");
    if (!form.until.validity.valid) advanced.open = true;
    if (box.reportValidity()) go(route("archiv",{...Object.fromEntries(new FormData(box)),age_hours:q.age_hours,layout:q.layout}));
  });
  box.addEventListener("input",() => form.until.setCustomValidity(""));
  return box;
}
async function archive(params) {
  const q = cleanArchive(params), {layout,since,until,age_hours,...filters} = q;
  const data = await api("videos",{...filters,since:boundary(since),until:boundary(until,true),limit:20});
  const compact = layout === "tabelle";
  const toggle = node("div","switch",...[["karten","Karten","cards"],["tabelle","Tabelle","rows"]].map(([key,title,name]) => {
    const a = link(route("archiv",{...q,layout:key}),"",icon(name),title);
    if (compact === (key==="tabelle")) a.setAttribute("aria-current","true");
    return a;
  }));
  const back = route("archiv",q);
  const pager = row();
  if (data.offset) pager.append(link(route("archiv",{...q,offset:Math.max(0,data.offset-data.limit)}),"btn",icon("back"),"Zurück"));
  if (data.offset+data.limit < data.total) pager.append(link(route("archiv",{...q,offset:data.offset+data.limit}),"btn","Weiter",icon("arrow")));
  const rows = data.items.map(v => {
    const a = link(postRoute(v.id,back),"entry",v.title); a.id = "post-"+v.id;
    return [a,platforms[v.platform],formats[v.format],published(v),v.kind === "PHOTO" ? "" : duration(v.duration_seconds),
      v.kind === "PHOTO" ? "Foto" : !v.measurement_count ? "Keine Messwerte" : v.last_as_of ? date(v.last_as_of) : "Stand offen"];
  });
  const title = data.total === 1 ? "1 Beitrag" : number(data.total)+" Beiträge";
  return [heading("Videoarchiv","Videos und Fotos",toggle), archiveForm(q,data.topics),
    node("div","resultline",node("strong","",title),data.total>data.limit ? hint((data.offset+1)+"–"+(data.offset+data.items.length)+" von "+data.total) : null),
    !data.items.length ? card(h("Keine passenden Beiträge"),hint("Prüfe Suchbegriff, Zeitraum und Filter."),action("Alle Beiträge anzeigen","#archiv")) :
      compact ? table(["Titel","Plattform","Format","Veröffentlicht","Laufzeit","Datenstand"],rows) : gallery(data.items,back), pager];
}
function backLink(q) {
  const dest = /^#(archiv|uebersicht|experimente|redaktion|entwurf)(\?|$)/.test(q.back || "") ? q.back : "#archiv";
  const a = link(dest,"back",icon("back"),dest.startsWith("#archiv") ? "Zum Videoarchiv" : dest.startsWith("#experimente") ? "Zum Bericht" : dest.startsWith("#redaktion") ? "Zur Redaktion" : dest.startsWith("#entwurf") ? "Zum Entwurf" : "Zur Übersicht");
  a.addEventListener("click",event => {
    if (history.state?.from === dest && !event.ctrlKey && !event.metaKey) {
      event.preventDefault(); history.back();
    }
  });
  return a;
}
function curveCards(rows) {
  const groups = new Map();
  for (const m of rows) {
    if (m.metric!=="retention_curve" || m.position_seconds==null || m.unit!=="percent") continue;
    const key = JSON.stringify([m.source,m.definition,m.kind,m.as_of,m.fetched_at,period(m)]);
    if (!groups.has(key)) groups.set(key,[]);
    groups.get(key).push(m);
  }
  return [...groups.values()].map(points=>{
    const ref = points[0];
    points.sort((a,b)=>a.position_seconds-b.position_seconds);
    const marks = points.map(pt=>{
      const meter=node("meter");
      meter.min=0; meter.max=Math.max(100,pt.value); meter.value=pt.value;
      meter.setAttribute("aria-label","Bindung bei "+number(pt.position_seconds)+" Sekunden");
      return node("div","point",node("span","",number(pt.position_seconds)+" s"),meter,node("strong","",valueWithUnit(pt)));
    });
    return details("Bindung · "+points.length+" Messpunkte · "+sources[ref.source],
      hint("Stand: "+date(ref.as_of)+" · Abgerufen: "+date(ref.fetched_at)+". Nur abgelesene Positionen."),node("div","curve",marks));
  });
}
function measurementTable(rows) {
  return table(["Kennzahl","Wert","Quelle","Bezugszeitraum","Datenstand","Abgerufen"],rows.map(m=>[
    details(label(m.metric)+(m.position_seconds!=null ? " · "+duration(m.position_seconds) : ""),hint(m.definition),
      hint("Einheit: "+unitName(m.unit)+" · "+({interval:"Zeitraum",cumulative:"kumuliert",estimate:"gerundete Anzeige"})[m.kind]),
      m.original_label ? hint("Quellbezeichnung: "+m.original_label) : null,
      m.position_seconds != null ? hint("Position "+number(m.position_seconds)+" s") : null,
      m.period_start ? hint(date(m.period_start)+" – "+date(m.period_end)) : null),
    valueWithUnit(m),sources[m.source],period(m),date(m.as_of),date(m.fetched_at)]));
}
function diagnosis(d,v,ctx) {
  const stages = d.stages.filter(s=>!["followers_gained","subscribers_gained","shown_in_feed","stayed_to_watch"].includes(s.metric)
    || s.metric === growth(v.platform) || (v.platform === "youtube" && v.format === "short" && ["shown_in_feed","stayed_to_watch"].includes(s.metric)));
  return details("Vergleich nach "+windows[ctx.age_hours],hint(d.time_intervals_reason || "Eine zeitlich aufgelöste Bindungskurve liegt vor."),
    stages.length ? table(["Kennzahl","Wert","Median","Vergleichsvideos"],stages.map(s => [
      label(s.metric),s.value == null ? action("Wert fehlt",sourceRoute(ctx,s.metric,v.id)) : valueWithUnit(s),
      s.median == null ? "nicht belastbar" : number(s.median),String(s.n)])) : null,
    d.time_intervals ? table(["Position","Bindung"],d.time_intervals.points.map(x=>[duration(x.position_seconds),valueWithUnit({...x,unit:d.time_intervals.unit})])) : null,
    hint("Unter fünf Fällen bleibt der Vergleich offen. Auch die Nachrichtenlage kann das Ergebnis beeinflussen."));
}
function publicationEvidence(v, evidence) {
  if (v.kind !== "VIDEO" || !evidence) return null;
  const {source, original_filename, checked_at, published_at, time_source, note:comment} = evidence;
  const linked = evidence.linked === true;
  const provider = Object.hasOwn(sources,source) ? sources[source] : "Studio";
  const when = published_at ? berlin({dateStyle:"medium",timeStyle:"medium"}).format(new Date(published_at))
    + (time_source === "youtube_feed" ? " · YouTube-Feed" : "")
    : v.published_at ? published(v) : day(v.published_on) + " · Uhrzeit nicht belegt";
  // Keep the filename isolated from surrounding text. Never interpret a path,
  // filename or provider note as markup or a link.
  const filename = typeof original_filename === "string" ? original_filename.split(/[\\/]/).pop() : "";
  const fact = (title,value,cls="") => node("div","",node("dt","sub",title),node("dd",cls,value));
  return node("article","panel upload-evidence",
    row(h("Upload und Export"),hint(provider+" · Quelle geprüft am "+date(checked_at))),
    node("dl","",fact("Veröffentlichung",when),
      fact("Dateiname beim Upload",filename ? node("bdi","",filename) : "Nicht belegt"),
      fact("Zuordnung zur Exportprüfung",linked ? "Export zugeordnet" : "Exportzuordnung offen",linked ? "" : "note")),
    linked ? hint("Für die Abnahme zählt der Prüfbefund zur exakten Exportdatei.") :
      p("Im Uploadprotokoll die verwendete Datei nachweisen und ihre SHA-256-Prüfsumme mit der Exportprüfung abgleichen. Der Dateiname allein reicht nicht. Keinen neuen Upload starten."),
    comment ? details("Hinweis zur Quelle",hint(comment)) : null);
}
async function post(q) {
  const res = await api("videos/"+positiveId(q.id)), v = res.video, photo = v.kind === "PHOTO";
  const ctx = context({...q,platform:v.platform}), rows = res.measurements;
  const d = photo ? null : await api("videos/"+v.id+"/diagnosis",{hours:ctx.age_hours});
  const missing = !v.published_at ? "published_at" : !v.measurement_count ? "views" : !v.last_as_of ? "as_of" :
    !v.has_growth ? growth(v.platform) : null;
  const next = photo ? external("Fotobeitrag prüfen",original(v)) : missing ?
    action(({published_at:"Uhrzeit prüfen",as_of:"Datenstand prüfen",views:"Messwerte prüfen"})[missing] || growthName(v.platform)+" prüfen",sourceRoute(ctx,missing,v.id,missing === "as_of" ? rows[0]?.source : null))
    : action("Zum Vergleich",route("experimente",ctx));
  return [backLink(q),node("article","feature",preview(v,"large"),node("div","featuretext",
    kicker(platforms[v.platform]+" · "+formats[v.format]),h(v.title,1),
    hint(published(v)+(photo ? "" : " · "+duration(v.duration_seconds))),
    row(external("Originalbeitrag",original(v)),external("Primärquelle",v.source_url)),
    hint("Plattform-ID: "+v.video_id+(v.topic ? " · "+v.topic : "")),
    v.attributes?.archive_duration_exception ? note("Studio führt dieses bestehende Short mit 3:01. Für neue Shorts bleibt die Exportgrenze bei 180 Sekunden.") : null,
    photo ? hint("Fotos werden getrennt geführt. Sie zählen nicht in die Videostatistik.") :
      hint("Letzter belegter Datenstand: "+date(v.last_as_of)),
    h("Nächster Schritt",3),next)),
    publicationEvidence(v,res.publication_evidence),
    photo ? null : section("Messwerte",node("span","sub",number(v.measurement_count)+" Beobachtungen")),
    !photo && res.data_quality.conflicting.length ? note("Widersprüchliche Werte zum selben Stand. Bitte die Einzelbelege prüfen.") : null,
    !photo && res.data_quality.unknown_as_of ? hint("Bei "+res.data_quality.unknown_as_of+" Beobachtungen fehlt der exakte Datenstand. Abruf und Berichtszeitraum werden getrennt angezeigt.") : null,
    ...curveCards(rows),
    !photo && !rows.length ? card(h("Keine Messwerte"),action("Datenquelle prüfen",sourceRoute(ctx,"views",v.id))) : null,
    rows.length ? measurementTable(rows.slice(0,12)) : null,
    rows.length>12 ? details("Weitere Beobachtungen ("+(rows.length-12)+")",measurementTable(rows.slice(12))) : null,
    rows.length === res.data_quality.history_limit ? note("Die Ansicht ist auf die letzten "+rows.length+" Beobachtungen begrenzt.") : null,
    d ? diagnosis(d,v,ctx) : null];
}

function positiveId(input) {
  if (!/^[1-9]\d{0,17}$/.test(input || "")) throw new Error("Unbekannte Beitrags-ID.");
  return input;
}
function uuid(input) {
  if (!/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(input || "")) throw new Error("Unbekannte Kennung.");
  return input;
}
async function selectedTopic(q) {
  if (q.idea) {
    const i = (await api("ideas")).items.find(x => x.id === uuid(q.idea));
    if (!i) throw new Error("Diese Themenkarte ist nicht verfügbar.");
    return i;
  }
  if (q.from) {
    const {video:v} = await api("videos/"+positiveId(q.from));
    return {title:v.topic || v.title,reference:v.title,audience_question:"Was ist seit dem Beitrag passiert und welchen nächsten Schritt belegt die Quelle?",
      source_url:v.source_url,rights:"pending",stage:"unknown",source_segments:v.source_segments,
      missing:"Aktueller Verfahrensstand und Freigabe müssen geprüft werden.",
      next_step:"Originalbeitrag mit der Primärquelle abgleichen und nach einem neuen Beschluss suchen."};
  }
  return null;
}
const hookNames = {originalton:"Originalton",zuschauerfrage:"Zuschauerfrage",belegte_folge:"Belegte Folge"};
const openingNames = {context_summary:"Kurze Zusammenfassung im Originalton",direct_original:"Direkter Originalton",question:"Konkrete Einstiegsfrage"};
function openingStandard() {
  return card(kicker("Schnittstandard"),h("Der Einstieg muss ohne Vorwissen verständlich sein",3),
    p("Thema im ersten Bild benennen. Wenn der Ausschnitt sonst unklar bleibt, die wichtigsten Positionen kurz, aber vollständig zeigen. Eine Montage als Vorschau kennzeichnen. Einzelne Zurufe bleiben im Hauptteil, wenn sie erst dort verständlich sind."),
    hint("Wortlaut, Sprecher und Originalzeit sichern. Satzenden, Gegenpositionen und Sinn nach dem Schnitt prüfen. Keine starre Sekundenvorgabe und kein vermeintlicher Reichweitengewinn ohne Daten."));
}
function openingRecord(o) {
  return o ? card(kicker("Dokumentierter Auftakt"),h(openingNames[o.kind] || "Auftakt",3),
    p(o.summary),hint("Länge: "+number(o.duration_seconds)+" s"),p(o.cut_rationale),
    segmentList(o.source_segments)) : card(kicker("Dokumentierter Auftakt"),p("Für diesen Entwurf ist kein Auftakt strukturiert erfasst."));
}
function questionCard(item,q) {
  const count = item.archive_ids.length;
  const topic = route("thema",{...context(q),platform:item.platforms[0],idea:item.idea_id});
  return card(kicker(item.platforms.map(p=>platforms[p]).join(" · ")+" · "+count+(count===1 ? " Beitrag" : " Beiträge")),
    h(item.question,3),item.idea_id ? action("Themenkarte öffnen",topic) : hint("Noch keiner Themenkarte zugeordnet."),
    item.due_at ? hint("Wiedervorlage am "+date(item.due_at)) : null,
    ...item.drafts.map(d=>action(platforms[d.platform]+" · Entwurf · Prüfung "+(results[d.check_status] || "ausstehend"),route("entwurf",{id:d.id}))),
    details("Beiträge zur Frage",hint("Zuletzt erfasst am "+date(item.last_seen_at)),
      ...item.archive_ids.map(id=>link(route("beitrag",{id,back:"#redaktion"}),"more","Archivbeitrag "+id,icon("arrow")))));
}
const exchangeTypes={direct_exchange:"Direkter Wortwechsel",interjection_and_response:"Zwischenruf mit Antwort",opposing_statements:"Belegte Gegenpositionen"};
const candidateStates={eligible_for_editorial_review:"Redaktionell prüfbar",needs_source:"Quelle fehlt",rights_unverified:"Rechte offen",needs_context:"Kontext offen"};
function evidencePanel(e,full=false) {
  if (!e) return null;
  const r=e.recommendation;
  const m=e.primary_metric;
  return card(kicker("Messdaten, keine KI-Prognose"),
    h(r ? "Vorschlag für einen Vergleichstest" : "Noch keine klare Empfehlung",3),
    p(e.message),r ? hint((openingNames[r.opening_kind] || r.opening_kind)+" · "+number(r.median_gap_pp)+" Prozentpunkte Unterschied im beobachteten Median") : null,
    full && m ? hint((m.metric==="stayed_to_watch" ? "Im Feed weitergeschaut" : "Zuschauerbindung")
      +(m.position_seconds!=null ? " bei "+number(m.position_seconds)+" s" : "")+" · "+m.source+" · Datenstand "+date(e.data_as_of)) : null,
    full && e.groups.length ? table(["Auftakt","Vergleichsvideos","Median"],e.groups.map(g=>[
      openingNames[g.opening_kind] || g.opening_kind,number(g.n),number(g.median_percent)+" %"])) : null,
    full && e.growth?.reason ? hint("Direkt zurechenbares Wachstum: "+e.growth.reason) : null,
    full && r ? p(r.action) : null);
}
function channelProfile(profile,check) {
  if (!profile) return null;
  const labels={documented:"AfD-Mitwirkung belegt",missing:"AfD-Mitwirkung noch nicht belegt",unusable:"Beleg zur AfD-Mitwirkung nicht verwendbar"};
  const e=check?.evidence;
  return card(kicker("Kanalprofil"),h("Zeitkante · AfD-Schwerpunkt",3),
    p(profile.presence_requirement),hint(profile.context_requirement),
    check ? h(labels[check.status] || "Mitwirkung ungeprüft",4) : null,
    check ? hint(check.reason) : null,
    e ? p(e.name+" · Originalzeit "+number(e.start_seconds)+"–"+number(e.end_seconds)+" s") : null,
    e ? external("Beleg zur Parteizugehörigkeit",e.affiliation_url) : null);
}
function candidateCard(c,q) {
  const segments=c.exchange_segments || [];
  return card(kicker(candidateStates[c.readiness.status] || "Prüfstatus offen"),h(c.title,3),
    c.exchange_documented ? p(exchangeTypes[c.exchange_kind] || "Belegter Austausch") : null,
    hint(c.evidence_reason),
    c.afd_presence_check ? hint(c.afd_presence_check.reason) : null,
    segments.length ? details("Originalstellen des Wortwechsels",...segments.map(x=>
      p(x.speaker+" · "+number(x.start_seconds)+"–"+number(x.end_seconds)+" s")),
      c.exchange_evidence_note ? p(c.exchange_evidence_note) : null) : null,
    hint(c.opening_evidence.message),
    c.opening_evidence.recommendation ? p(c.opening_evidence.recommendation.action) : null,
    p(c.editorial_next_step),action("Themenkarte öffnen",ideaLink({id:c.idea_id},q)));
}
async function editorial(q) {
  const ctx=context(q);
  const format=["short","video","long"].includes(q.format) ? q.format : ctx.platform==="youtube" ? "short" : "video";
  const [ideas,series,refs,questions,calendar,candidates] = await Promise.all([api("ideas"),api("series"),
    api("videos",{kind:"VIDEO",has_source:true,limit:4}),api("editorial/questions"),api("editorial/calendar"),
    api("candidate-assessments",{...ctx,format,limit:12}).catch(()=>null)]);
  const events={event:"Ereignis",follow_up:"Wiedervorlage",series_review:"Reihenprüfung"};
  const entries = calendar.items.map(e=>[
    date(e.at),events[e.kind],e.idea_id ? link(ideaLink({id:e.idea_id},q),"entry",e.title) : e.title,e.next_step
  ]);
  return [heading("Redaktion","Themen und Reihen",scope("redaktion",{...q,format},true)),
    channelProfile(candidates?.editorial_profile),section("Kandidaten nach Quellenlage und Wortwechsel"),
    candidates ? hint(candidates.ranking+" Vergleich nach Plattform, Format, Messalter, Thema und ähnlicher Schnittdauer.") : hint("Die Kandidatenprüfung ist derzeit nicht abrufbar."),
    candidates?.items.length ? group(candidates.items.map(c=>candidateCard(c,{...q,format}))) :
      candidates ? hint("Noch keine dokumentierten Kandidaten.") : null,
    section("Themenkarten"),
    ideas.items.length ? group(ideas.items.map(i => link(ideaLink(i,q),"panel",kicker(rights[i.rights]),h(i.title,3),p(i.audience_question),hint(i.next_step)))) :
      hint("Noch keine gespeicherte Themenkarte."),
    section("Zuschauerfragen"),questions.items.length ? group(questions.items.map(i=>questionCard(i,q))) :
      hint("Noch keine anonymisierten Fragen erfasst. Eigene Antworten zählen nicht mit."),
    section("Redaktionskalender"),entries.length ? table(["Termin","Anlass","Thema","Nächster Schritt"],entries) :
      hint("Noch keine Ereignisse oder Wiedervorlagen eingetragen."),
    section("Reihen"),group(series.items.map(s => card(h(s.title,3),p(s.summary),hint(s.metric),
      s.review_at ? hint("Reihe prüfen am "+date(s.review_at)) : null,
      ...s.episodes.map(e=>link(ideaLink(e,q),"more",e.title+" · "+date(e.due_at)))))),
    refs.items.length ? section("Recherchevorschläge aus dem Archiv") : null,
    group(refs.items.map(v => link(proposal({...q,from:v.id}),"panel",kicker(v.topic || platforms[v.platform]),h(v.title,3),p("Was ist seitdem passiert?"),node("span","cta","Themenkarte öffnen",icon("arrow")))))];
}
function aiAvailability(status,idea) {
  const available=status?.enabled && status?.configured;
  const eligible=idea?.rights==="verified" && idea?.id;
  return card(kicker("Optionale KI-Redaktionshilfe"),h("Auftaktstellen aus der Originalquelle",3),
    p(available ? "Die Assistenz kann im Produktionsclient gezielt angefragt werden." :
      status ? "Die Assistenz ist derzeit nicht betriebsbereit. Die Redaktion funktioniert ohne sie." :
        "Der Status der Assistenz ist derzeit nicht abrufbar."),
    available && status.routing==="eligible" ? hint("OpenRouter wählt einen geeigneten Anbieter für das feste Modell. Keine erzwungene Region.") : null,
    hint("Der Browser bleibt schreibgeschützt. Erst öffentliche Quelle prüfen, dann am Original vergleichen. Es wird nichts automatisch übernommen oder veröffentlicht."),
    available && eligible ? p("Themenkarten-ID: "+idea.id) : null,
    available && !eligible ? hint("Nur gespeicherte Themenkarten mit bestätigter Quellenfreigabe können vorgeschlagen werden.") : null);
}
async function topic(q) {
  const i = await selectedTopic(q);
  if (!i) throw new Error("Themenkarte fehlt.");
  const [resultsForIdea,ai] = await Promise.all([api("productions",{idea_id:q.idea}),
    api("editorial/openrouter-status").catch(()=>null)]);
  const drafts = resultsForIdea.items.filter(d => d.source_url && d.source_url === i.source_url);
  const same = q.idea && drafts.find(x=>x.platform===context(q).platform);
  const next = same ? route("produktion",{saved:same.id}) : route("produktion",{...context(q),idea:q.idea,from:q.from,format:q.format});
  return [link("#redaktion","back",icon("back"),"Redaktion"),heading(i.title,i.reference ? "Recherchevorschlag aus dem Archiv" : "Themenkarte"),
    group(card(kicker(i.reference ? "Redaktionelle Prüffrage" : "Zuschauerfrage"),h(i.audience_question),i.reference ? hint(i.reference) : null,external("Primärquelle",i.source_url)),
      card(kicker("Nächster Schritt"),h(i.next_step),action("Briefing öffnen",next))),
    section("Prüfstand"),group(card(h("Verfahren und Rechte",3),p(stages[i.stage]+" · Rechte: "+rights[i.rights]),i.due_at ? hint("Wiedervorlage: "+date(i.due_at)) : null),
      card(h("Belege und Unsicherheit",3),p(i.supporting || "Bestätigung steht aus."),hint(i.objection || i.missing || "Gegenargument noch offen."))),
    aiAvailability(ai,i),
    ...drafts.map(d => action("Gespeichertes Briefing zur selben Quelle · "+platforms[d.platform],route("produktion",{saved:d.id})))];
}
function download(name,content,type) {
  const url = URL.createObjectURL(new Blob([content],{type})), a = link(url,"");
  a.download = "zeitkante-"+name;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
}
function segmentList(segments) {
  return segments?.length ? table(["Originalzeit","Sprecher","Originalwortlaut","Schnitt"],segments.map(s=>[
    number(s.start_seconds)+" – "+number(s.end_seconds)+" s",s.speaker,s.original_quote,s.edited_quote || "Keine Änderung dokumentiert"
  ])) : hint("Wortlaut, Sprecher und Originalzeit sind noch zu belegen.");
}
function draftList(items) {
  return items.map(d=>card(kicker(platforms[d.platform]+" · "+date(d.created_at)),h(d.topic || d.variant,3),
    row(action("Gespeichertes Briefing",route("produktion",{saved:d.id})),action("Schnittentwurf öffnen",route("entwurf",{id:d.id})))));
}
async function production(q) {
  const ctx = context(q), i = await selectedTopic(q);
  const saved = q.saved ? (await api("productions/"+uuid(q.saved))).production : null;
  const b = saved ? {...saved.briefing,briefing_id:saved.briefing_id} :
    await api("briefing",{...ctx,idea_id:q.idea,archive_id:q.from,topic:q.topic,format:q.format});
  const library = (await api("productions")).items;
  const match = saved || library.find(d => d.briefing_id === b.briefing_id);
  const related = i?.source_url ? library.filter(d=>d.source_url===i.source_url && d.id !== match?.id) : [];
  const hooks = saved?.decisions?.variants || b.hook_variants;
  const question = i?.audience_question || b.audience_question;
  return [heading("Schnittbriefing",saved ? "Gespeichertes Briefing · "+platforms[b.platform] : "Produktion",saved ? null : scope("produktion",q,true)),
    i ? h(i.title) : null,group(card(kicker(i?.reference ? "Prüffrage" : "Zuschauerfrage"),h(question),external("Primärquelle",i?.source_url || saved?.source_url)),
      card(kicker("Schnittentscheidung"),p(b.recommended_edit),match ? action("Schnittentwurf öffnen",route("entwurf",{id:match.id})) :
        action("Schnittentwurf öffnen",route("entwurf",{...ctx,idea:q.idea,from:q.from,format:q.format,topic:q.topic,brief:b.briefing_id})))),
    channelProfile(b.editorial_profile,b.afd_presence_check),openingStandard(),evidencePanel(b.opening_evidence,true),saved ? openingRecord(saved.decisions.opening) : null,
    section("Drei Einstiege"),group(hooks.map(x=>card(h(hookNames[x.type] || x.type,3),p(x.first_frame),
      hint(x.first_words || "Wortlaut aus der Quelle belegen."),p(x.payoff)))),
    details("Belege, Grenzen und Vorgaben",p(b.hypothesis),p(b.uncertainty),
      hint(b.sample_size+" passende Videos · Datenstand "+date(b.data_as_of)),...b.constraints.map(x=>p(x)),
      ...b.comparison_videos.map(x=>external(x.title,x.url)),hint("Briefing-ID: "+b.briefing_id)),
    row(button("Briefing als JSON",()=>download("briefing.json",JSON.stringify(b,null,2),"application/json")),
      button("Als Text",()=>download("briefing.txt",[question,b.hypothesis,b.recommended_edit,...b.constraints,b.uncertainty].join("\n"),"text/plain"))),
    !saved && library.length ? section(related.length ? "Gespeicherte Entwürfe zur selben Quelle" : "Weitere gespeicherte Entwürfe") : null,
    !saved && library.length ? group(draftList(related.length ? related : library)) : null];
}
async function draft(q) {
  if (!q.id) {
    const i = await selectedTopic(q), ctx = context(q);
    const b = await api("briefing",{...ctx,idea_id:q.idea,archive_id:q.from,topic:q.topic,format:q.format});
    if (b.briefing_id !== q.brief) return [heading("Briefing hat sich geändert"),action("Briefing erneut öffnen",route("produktion",{...ctx,from:q.from,idea:q.idea,format:q.format,topic:q.topic}))];
    const segments = b.source_segments || [];
    const select = choice("variant","Einstieg",{"originalton":"Originalton","zuschauerfrage":"Zuschauerfrage","belegte_folge":"Belegte Folge"},"originalton");
    const renderVariant = () => {
      const current = b.hook_variants.find(x => x.type === select.querySelector("select").value);
      frame.replaceChildren(h(current.first_frame,3),p(current.first_words || "Originalsatz noch zu prüfen."),hint(current.payoff));
    };
    const frame = node("div","variant"); renderVariant();
    select.addEventListener("change",renderVariant);
    const mode = choice("opening-kind","Art des Auftakts",openingNames,"context_summary");
    const summary=node("input"); summary.maxLength=250;
    const length=node("input"); length.type="number"; length.min=".1"; length.max="60"; length.step=".1";
    const reason=node("input"); reason.maxLength=250;
    const controls=segments.map((s,index)=>{
      const input=node("input");input.type="checkbox";
      input.disabled=!(s.speaker && s.original_quote);
      return {input,index,label:node("label","",input," "+(s.speaker || "Sprecher offen")
        +" · "+number(s.start_seconds)+" s · "+(s.original_quote || "Originalwortlaut fehlt"))};
    });
    const error=hint("");error.setAttribute("role","status");
    const prep=card(kicker("Optionale Arbeitsnotiz"),h("Auftakt und Schnitt dokumentieren",3),
      mode,node("label","", "Kurze Zusammenfassung",summary),node("label","","Auftaktlänge in Sekunden",length),
      node("label","","Warum ergibt diese Reihenfolge Sinn?",reason),
      ...controls.map(x=>x.label),hint("Markiere nur belegte Originalstellen in ihrer ursprünglichen Reihenfolge."),error);
    const save = button("Entwurf herunterladen",()=>{
      const payload = {briefing_id:b.briefing_id,variant:select.querySelector("select").value,source_url:i?.source_url || b.source_url || null,
        source_segments:segments,decisions:{question:i?.audience_question || b.audience_question,change:b.recommended_edit}};
      const selected=controls.filter(x=>x.input.checked).map(x=>x.index);
      if (summary.value.trim() || length.value || reason.value.trim() || selected.length) {
        if (!summary.value.trim() || !reason.value.trim() || !length.checkValidity() || !Number(length.value)
            || selected.length<1 || selected.length>6
            || selected.some((n,k)=>k && segments[selected[k-1]].end_seconds>segments[n].start_seconds)) {
          error.textContent="Für den Auftakt sind Kurzfassung, Länge bis 60 Sekunden, Begründung und ein bis sechs belegte, nicht überlappende Ausschnitte erforderlich.";
          return;
        }
        payload.decisions.opening={kind:mode.querySelector("select").value,summary:summary.value.trim(),
          duration_seconds:Number(length.value),cut_rationale:reason.value.trim(),segment_indices:selected};
      }
      error.textContent="";
      download("schnittentwurf.json",JSON.stringify(payload,null,2),"application/json");
    },"primary");
    return [heading("Schnittentwurf","Arbeitskopie · "+platforms[b.platform]),card(h(i?.title || i?.audience_question || b.audience_question),
      i?.title ? p(i.audience_question) : null,external("Primärquelle",i?.source_url),select,frame),
      openingStandard(),prep,
      section("Originalausschnitte"),segmentList(segments),hint("Lesemodus. Der Download enthält eine Arbeitskopie für den Produktionsclient. Es wird nichts im Studio gespeichert oder veröffentlicht."),
      row(save,action("Zurück zum Briefing",route("produktion",{...ctx,from:q.from,idea:q.idea,format:q.format,topic:q.topic})))];
  }
  const {production:d,checks,question_posts} = await api("productions/"+uuid(q.id));
  const cut = d.decisions;
  return [heading("Schnittentwurf","Gespeichert · "+platforms[d.briefing.platform]),
    card(h(d.variant),p(d.briefing.audience_question),row(external("Primärquelle",d.source_url),action("Gespeichertes Briefing",route("produktion",{saved:d.id}))),
      hint("Erstellt: "+date(d.created_at)+" · Briefing-ID: "+d.briefing_id)),
    note("Quellenrechte: "+(rights[cut.rights] || "nicht dokumentiert")
      +". Für die interne Zuordnung eines bereits veröffentlichten Beitrags ist kein separater Beleg erforderlich. Ausdrücklich nicht erteilte Rechte sperren die Verknüpfung. Das Studio erteilt keine Veröffentlichungsfreigabe."),
    question_posts?.length ? section("Ausgangsbeitrag zur Frage") : null,
    ...((question_posts || []).map(v=>node("article","feature",preview(v,"large"),node("div","featuretext",
      kicker(platforms[v.platform]+" · Archivbild"),h(v.title,3),hint("Dieses Bild gehört zum Beitrag, unter dem die Frage gestellt wurde."),
      ...((cut.source_segments || []).map(s=>p((s.speaker || "Sprecher offen")+" · Originalzeit "+number(s.start_seconds)+" – "+number(s.end_seconds)+" s"))),
      action("Zum Ausgangsbeitrag",route("beitrag",{id:v.id,back:current()})))))),
    openingRecord(cut.opening),
    cut.variants ? section("Gewählter Einstieg · "+hookNames[cut.selected]) : null,
    cut.variants ? p(cut.reason) : null,
    cut.variants ? group(cut.variants.map(x=>card(kicker(hookNames[x.type]+(x.type===cut.selected ? " · Gewählt" : "")),
      h(x.first_frame,3),p(x.first_words),hint(x.speaker+" · "+number(x.source_start_seconds)+" – "+number(x.source_end_seconds)+" s"),
      p(x.payoff),external("Quelle prüfen",x.source_url)))) : null,
    section("Originalausschnitte"),segmentList(cut.source_segments),
    ...(cut.source_segments || []).map(x=>details("Kontext bei "+number(x.start_seconds)+" s",
      p(x.previous_sentence || "Vorheriger Satz fehlt."),node("strong","",x.original_quote || "Wortlaut fehlt."),p(x.next_sentence || "Folgesatz fehlt."))),
    ...((cut.possible_duplicates || []).map(x=>hint("Mögliche Überschneidung im Original ab "+number(x.start_seconds)+" s bis "+number(x.end_seconds)+" s."))),
    ...(cut.context_flags || []).filter(x=>!(Object.keys(x).length===2 && x.status==="offen" && x.reason==="Quellenrechte prüfen"))
      .map(x=>note(x.reason)),section("Exportprüfung"),
    !checks.length ? hint("Noch keine Datei geprüft.") : checks.map(x=>card(h("Prüfung "+results[x.status],3),hint(date(x.checked_at)+" · "+duration(x.duration_seconds)),
      node("code","",x.file_sha256),details("Einzelprüfungen",table(["Prüfpunkt","Status","Befund"],x.checks.map(y=>[y.name,results[y.status],y.message])))))];
}

function observedCard(r,ctx) {
  const name = growthName(ctx.platform);
  const scope = r.period_from_on ? period(r) : "Momentaufnahme seit Veröffentlichung";
  return card(kicker(sources[r.source]+" · "+formats[r.format]),h(scope,3),
    p(r.rate==null ? "Keine eindeutigen Wertepaare." : number(r.rate)+" "+name+" je 1.000 Aufrufe","report-rate"),
    r.paired ? p(number(r.absolute)+" "+name+" · "+number(r.views)+" Aufrufe · Median je 1.000: "+number(r.median)) : null,
    hint("Abdeckung: "+r.paired+" von "+r.eligible+" Videos im Bericht · Abruf "+date(r.fetched_at)+" · Stand "+date(r.as_of)),
    r.excluded_conflicts ? note("Widersprüchliche Fälle ausgeschlossen: "+r.excluded_conflicts) : null,
    details("Einbezogene Videos und Definitionen",hint(r.definition),hint(r.views_definition),
      ...r.video_ids.map(id=>link(route("beitrag",{id,age_hours:ctx.age_hours,back:current()}),"more","Archivbeitrag "+id,icon("arrow")))));
}
function trialCard(x) {
  const state={planned:"Geplant",completed:"Abgeschlossen",inconclusive:"Unklar"};
  const a=x.assessment;
  return card(kicker(state[x.state] || "Offen"),h(x.hypothesis,3),p(x.change),hint(x.comparison),
    x.starts_at ? hint(date(x.starts_at)+" – "+date(x.ends_at)+" · Messalter "+windows[x.age_hours]) : null,
    x.stop_criterion ? hint("Abbruch bei: "+x.stop_criterion) : null,
    hint("Prüfen am "+date(x.review_at)),p(x.result || "Ergebnis offen."),
    x.alternative ? hint("Weitere Erklärung: "+x.alternative) : null,
    a ? details("Versuch auswerten",table(["Gruppe","Paare","Zuwachs","Aufrufe","Je 1.000","Median"],
      Object.entries(a.arms).map(([key,v])=>[key==="test" ? "Test" : "Kontrolle",v.paired+" / "+v.expected,
        number(v.absolute),number(v.views),number(v.rate),number(v.median)])),
      hint(a.delta_per_1000==null ? "Kein belastbarer Unterschied ableitbar." : "Differenz je 1.000: "+number(a.delta_per_1000)),
      ...a.reasons.map(x=>hint(x)),hint(a.interpretation)) : null);
}
async function experiments(q) {
  const ctx = context(q), {platform,age_hours} = ctx;
  const [exp,weekly,b,reports] = await Promise.all([api("experiments",{platform}),api("reports/weekly",{age_hours}),
    api("briefing",{...ctx,format:q.format}),api("reports/observed",{platform})]);
  const observed = reports.items.filter(r=>!q.format || r.format===q.format);
  const r = weekly.platforms[platform];
  const rows = [["followers",growth(platform)],["shares","shares"],["comments","comments"]].map(([key,metric])=>{
    const m = b.metrics[key+"_per_1000_views"];
    return [label(metric), m.value == null ? action("Daten fehlen",sourceRoute(ctx,metric)) : number(m.value),
      number(m.absolute),number(m.views),number(m.median),m.n+" / "+b.sample_size,m.source ? sources[m.source] : "unbekannt"];
  });
  return [heading("Experimente","Vergleich und Wochenbericht",scope("experimente",q,true)),
    section("Nach "+windows[age_hours]),table(["Kennzahl","Je 1.000","Absolut","Aufrufe","Median je 1.000","Abdeckung","Quelle"],rows),
    hint(b.uncertainty+" Letzter belegter Stand: "+date(b.data_as_of)),
    details("Vergleichsgruppe ("+b.sample_size+")",p("Auswahl nach Plattform, Messalter und "+(q.format ? "Format "+formats[q.format] : "allen Formaten")+". Thema und Dauer sind hier nicht eingeschränkt."),hint("Ziel für den nächsten Versuch: "+b.next_test.comparison),
      ...b.comparison_videos.map(x=>external(x.title,x.url))),
    section("Einzelberichte · "+platforms[platform]),
    hint("Direkt zugerechneter Zuwachs und Aufrufe aus demselben Bericht. Unterschiedliche Messalter erlauben keine Rangfolge."),
    observed.length ? group(observed.slice(0,4).map(r=>observedCard(r,ctx))) : hint("Noch kein Bericht mit direkt zugerechnetem Zuwachs."),
    observed.length>4 ? details("Ältere Berichte",group(observed.slice(4).map(r=>observedCard(r,ctx)))) : null,
    section("Wochenbericht · "+platforms[platform]),hint(date(weekly.period_start)+" – "+date(weekly.period_end)+" · "+r.published_video_count+" veröffentlichte Videos, alle Formate"),
    p(r.target),hint("Fällige Videos mit Wertepaar: "+r.coverage.paired+" von "+r.coverage.eligible+
      " · Widersprüche: "+r.coverage.excluded_conflicts+" · Veröffentlichungen der Woche ohne Uhrzeit: "+r.coverage.without_time),
    group(card(kicker("Beibehalten"),p(r.keep || "Noch kein belastbares Ergebnis.")),
      card(kicker("Nächster Versuch"),p(r.next_change)),card(kicker("Offene Frage"),p(r.open_question || "Keine Frage erfasst."))),
    details("Vergleichsgruppen und Grenzen",p(r.alternative),
      hint("Für die Differenz zur Vorwoche braucht jede Gruppe in beiden Wochen mindestens fünf Paare."),
      r.cohorts.length ? group(r.cohorts.map(x=>card(kicker(formats[x.format]+" · "+sources[x.source]),h(x.topic,3),
        hint(number(x.duration_min)+" – "+number(x.duration_max)+" s · "+({organic:"organisch",paid:"bezahlt",mixed:"gemischt",unknown:"Reichweitenart offen"})[x.reach]),
        p(number(x.absolute)+" "+growthName(platform)+" bei "+number(x.views)+" Aufrufen"),
        p(number(x.rate)+" je 1.000 · Median "+number(x.median)+" · "+x.paired+" von "+x.eligible+" Videos"),
        hint("Vorwoche: "+number(x.previous.rate)+" je 1.000 · "+x.previous.paired+" von "+x.previous.eligible+" Videos"),
        hint(x.delta_per_1000==null ? "Für einen Vergleich fehlen Paare." : "Differenz zur Vorwoche: "+number(x.delta_per_1000)+" je 1.000"),
        ...x.evidence.map(e=>link(route("beitrag",{id:e.archive_id,age_hours,back:current()}),"more","Datenstand "+date(e.as_of),icon("arrow")))))) :
      hint("Noch keine Gruppe mit passendem Thema, Format, Laufzeit und Messalter."),
      hint("Abbruchkriterium: "+(r.next_test.stop_criterion || "Im Versuchsplan festlegen."))),
    section("Schnittversuche"),!exp.items.length ? hint("Noch kein Versuch dokumentiert.") :
      group(exp.items.map(trialCard))];
}
function instructions(key,platform) {
  if (key === "published_at") return "Den genauen Veröffentlichungszeitpunkt mit Zeitzone im Beitrag prüfen. Ohne Uhrzeit bleibt das Messalter offen.";
  if (key === "as_of") return "Im Bericht nach dem ausgewiesenen Datenstand suchen. Ein Abrufzeitpunkt ersetzt ihn nicht.";
  if (key === growth(platform)) return "Im Einzelbericht direkt zugerechnete "+growthName(platform)+" und Aufrufe zum selben Datenstand prüfen. Kanalzuwachs lässt sich keinem einzelnen Video zuordnen.";
  if (key === "retention_curve") return "Prüfen, ob der Videobericht eine Kurve mit belegten Sekundenpositionen enthält.";
  return "Im Einzelbericht „"+label(key)+"“, Einheit und ausgewiesenen Datenstand prüfen. Fehlende frühere Stundenwerte offenlassen.";
}
function importPolicy(status) {
  if (status === "blocked") return note("Import gesperrt. Vorhandene Berichte bleiben lesbar.");
  if (status === "configuration_error") return note("Sperrdatei nicht prüfbar. Importe sind angehalten.");
  return hint(status === "not_blocked" ? "Keine lokale Importsperre." : "Lokale Sperrdatei nicht eingerichtet.");
}
function sourceCard(name,s,platform,focus) {
  const rows = Object.entries(s.metrics).filter(([key,m])=>
    m.available || ["views",growth(platform),"shares","average_watch_seconds","completion_rate","retention_curve",focus].includes(key)
    || platform==="youtube" && ["engaged_views","shown_in_feed","stayed_to_watch"].includes(key));
  const title = ({importiert:"Import bestätigt",nur_abruf_nachgewiesen:"Abruf ohne Messwerte",kein_import_nachgewiesen:"Kein Import belegt"})[s.status];
  return card(h(sources[name]),importPolicy(s.import_policy),p(title),hint("Letzter Abruf: "+date(s.last_fetched_at)),hint("Datenstand: "+date(s.last_known_as_of)),
    details("Abdeckung nach Kennzahl",table(["Kennzahl","Videos"],rows.map(([k,m])=>[
      details(label(k),hint("Einheit: "+(m.units.map(unitName).join(", ") || "unbekannt")),
        hint("Abruf: "+date(m.last_fetched_at)),hint("Stand: "+date(m.last_known_as_of)),
        hint("Ohne Stand: "+m.unknown_as_of+" · Intervallwerte: "+m.interval_count+" · Schätzwerte: "+m.estimated),
        m.reason ? hint(m.reason) : null),
      m.available+" von "+m.eligible]))),
    hint("Zugriff: "+(s.last_fetched_at ? "Import belegt. Ein dauerhafter Lesezugriff ist damit nicht bestätigt." : "Kein Abruf belegt. Leserecht beim Anbieter prüfen.")));
}
async function data(q) {
  const ctx = context(q), {platform} = ctx;
  const [co,jobs,detail] = await Promise.all([api("coverage",{platform}),api("measurement-jobs",{limit:100}),
    q.video ? api("videos/"+positiveId(q.video)) : null]);
  const r = co[platform], key = q.metric;
  const source = Object.hasOwn(r.sources,q.source) ? q.source : platform+"_studio", s = r.sources[source], m = Object.hasOwn(s.metrics,key) ? s.metrics[key] : null;
  const metricName = key === "published_at" ? "Veröffentlichungszeit" : key === "as_of" ? "Datenstand" : label(key);
  const c = key === growth(platform) ? "missing_growth" : key === "as_of" ? "undated" : "";
  const stopped = value => ["blocked","configuration_error"].includes(value);
  const check = key && (stopped(s.import_policy) || stopped(r.sources[platform+"_studio"].import_policy)) ?
    importPolicy(stopped(s.import_policy) ? s.import_policy : r.sources[platform+"_studio"].import_policy) :
    key ? node("article","panel check",kicker(sources[source]),h(metricName+" prüfen"),
    detail ? p(detail.video.title) : null,p(instructions(key,platform)),
    m ? hint("Abdeckung in "+sources[source]+": "+m.available+" von "+m.eligible+" Videos über alle Messalter.") : null,
    hint("Für den Vergleich nach "+windows[ctx.age_hours]+" müssen Veröffentlichung und Messzeit nachgewiesen sein."),
    row(detail ? action("Zurück zum Beitrag",q.back?.startsWith("#beitrag?") ? q.back : route("beitrag",{id:detail.video.id,...ctx})) :
      action(c ? "Betroffene Videos" : "Videos im Archiv",route("archiv",{...ctx,kind:"VIDEO",coverage:c})),
      external(sources[platform+"_studio"]+(source===platform+"_studio" ? " öffnen" : " zum Abgleich öffnen"),platform === "youtube" ? "https://studio.youtube.com/" : "https://www.tiktok.com/tiktokstudio/content"))) : null;
  return [heading("Datenquellen",platforms[platform],scope("quellen",ctx)),check,
    stopped(r.unattributed_import_policy) ? note("Archivimporte ohne eindeutige Herkunft, Verknüpfungen und Messaufträge sind angehalten.") : null,
    section("Quellen und Abdeckung",action("Einzelberichte",route("experimente",ctx))),group([source,...Object.keys(r.sources).filter(n=>n!==source)].map(name=>sourceCard(name,r.sources[name],platform,key))),
    section("Kanalweite Messungen"),table(["Kennzahl","Wert","Zeitraum Ende","Quelle"],r.channel_observations.map(x=>[label(x.metric),valueWithUnit(x),x.period_through_on ? day(x.period_through_on) : date(x.period_end),sources[x.source]])),
    section("Messaufträge"),table(["Video","Messalter","Fällig","Status"],jobs.items.filter(x=>x.platform===platform).map(x=>[
      x.video_id,windows[x.age_hours],date(x.due_at),({pending:"geplant",leased:"in Bearbeitung",done:"erfasst"})[x.state]])),
    jobs.items.length===100 ? hint("Auswahl aus den 100 zuletzt fälligen Aufträgen beider Plattformen.") : null];
}

const pages = {uebersicht:overview,archiv:archive,beitrag:post,redaktion:editorial,thema:topic,produktion:production,entwurf:draft,experimente:experiments,quellen:data};
const parentPage = {beitrag:"archiv",thema:"redaktion",entwurf:"produktion"};
let serial = 0;
const current = () => location.hash || "#uebersicht";
function go(dest) {
  if (dest===current()) void render();
  else navigate(dest);
}
function remember() {
  const el = document.activeElement;
  history.replaceState({...history.state,focus:el?.id || "",scroll:scrollY},"");
}
function navigate(dest) {
  const from = current();
  remember();
  history.pushState({from},"",dest);
  void render();
}
async function render(restore=false) {
  const request = ++serial;
  const [page,params] = current().slice(1).split("?");
  const q = Object.fromEntries(new URLSearchParams(params));
  const state = history.state, focus = restore && state?.focus;
  for (const a of document.querySelectorAll("nav a")) {
    if (a.hash==="#"+(parentPage[page] || page)) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  }
  $("status").textContent = "Studio wird geladen …";
  view.setAttribute("aria-busy","true");
  try {
    if (!Object.hasOwn(pages,page)) throw new Error("Diese Ansicht gibt es nicht.");
    const items = await pages[page](q);
    if (request!==serial) return;
    view.replaceChildren(...items.flat().filter(x=>x!=null));
  } catch (error) {
    if (request!==serial) return;
    const message = error.constructor === Error ? error.message : "Die Verbindung ist unterbrochen oder die Antwort unvollständig.";
    const alert = card(h("Daten konnten nicht geladen werden",1),p(message),
      row(button("Erneut versuchen",()=>void render(),"primary"),link("#uebersicht","more","Zur Übersicht")));
    alert.setAttribute("role","alert"); view.replaceChildren(alert);
  }
  view.removeAttribute("aria-busy");
  $("status").textContent = "";
  const heading = view.querySelector("h1");
  document.title = (heading?.textContent || "Redaktion")+" · Zeitkante Studio";
  if (heading) heading.tabIndex = -1;
  (focus && $(focus) || heading || $("inhalt")).focus({preventScroll:true});
  window.scrollTo(0,restore && state?.scroll || 0);
}
async function health() {
  try {
    const info = await api("health");
    $("system-state").textContent = (info.data_mode === "test" ? "Testbetrieb" : "Privat")+" · "+info.version;
    $("system-state").className = "system "+info.data_mode;
  } catch {
    $("system-state").className = "system";
    $("system-state").textContent = "Verbindung offen";
  }
}
$("refresh").append(icon("refresh"));
$("refresh").onclick = () => { void health(); void render(); };
history.scrollRestoration = "manual";
window.addEventListener("popstate",()=>void render(true));
document.addEventListener("click",event=>{
  const a = event.target.closest("a[href^='#']");
  if (!a || event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (a.hash==="#inhalt") { $("inhalt").focus(); return; }
  if (a.hash===current()) { void render(); return; }
  if (a.id) a.focus({preventScroll:true});
  navigate(a.hash);
});
void health();
void render();
