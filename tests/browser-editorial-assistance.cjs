"use strict";

const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const { chromium }=require("playwright");
const root=path.join(__dirname,"..","studio","web");
const origin="https://zeitkante-test.invalid";
const id="6da21867-013b-4bdf-baf9-c41b984ed230";
const idea={id,title:"Belegte Zwischenfrage",rights:"verified",stage:"debate",
  audience_question:"Wie ist das finanziert?",source_url:"https://source.invalid/debate",
  next_step:"Originalrede vergleichen."};
const evidence={message:"Es fehlen je fünf vergleichbare Fälle.",primary_metric:null,
  recommendation:null,groups:[],growth:{reason:"Daten fehlen."}};
const profile={focus:"AfD",presence_requirement:"Belegte Mitwirkung im Original.",context_requirement:"Gegenrede bewahren."};
const check={status:"documented",reason:"Originalton und offizielle Zuordnung dokumentiert."};
const assessments={editorial_profile:profile,ranking:"Belegte Quellen zuerst.",items:[{idea_id:id,title:idea.title,
  readiness:{status:"eligible_for_editorial_review"},exchange_kind:"direct_exchange",
  exchange_documented:true,evidence_reason:"Frage und Antwort sind belegt.",
  exchange_segments:[{speaker:"Ada Beispiel",start_seconds:10,end_seconds:15}],
  afd_presence_check:check,opening_evidence:evidence,editorial_next_step:idea.next_step}]};
const payloads={"ideas":{items:[idea]},"series":{items:[]},"videos":{items:[]},
  "editorial/questions":{items:[]},"editorial/calendar":{items:[]},
  "candidate-assessments":assessments,"productions":{items:[]},
  "editorial/openrouter-status":{enabled:false,configured:false,request_only:true},
  "briefing":{platform:"youtube",format:"short",recommended_edit:"Kontext bewahren.",
    audience_question:idea.audience_question,briefing_id:"isoliert",hook_variants:[],
    comparison_videos:[],constraints:[],sample_size:0,opening_evidence:evidence,editorial_profile:profile,afd_presence_check:check}};

(async()=> {
  const b=await chromium.launch({executablePath:process.env.STUDIO_TEST_BROWSER||"/usr/bin/google-chrome",
    args:["--no-sandbox","--disable-background-networking"]});
  try {
    for (const width of [375,1440]) {
      const context=await b.newContext({viewport:{width,height:820}});
      const page=await context.newPage();
      const errors=[];
      page.on("pageerror",e=>errors.push(e.message));
      await context.route("**/*",route=>{
        const req=route.request(),u=new URL(req.url());
        if (u.origin!==origin || req.method()!=="GET") { errors.push("Unexpected request"); return route.abort(); }
        const file={"/":"index.html","/assets/studio.js":"studio.js","/assets/studio.css":"studio.css"}[u.pathname];
        if (file) return route.fulfill({path:path.join(root,file)});
        const payload=payloads[u.pathname.replace(/^\/api\/v1\//,"")];
        if (payload) return route.fulfill({json:payload});
        return route.fulfill({status:404,json:{}});
      });
      const read=page.getByRole("main");
      await page.goto(origin+"/#redaktion?platform=youtube&format=short");
      await read.getByText("Kandidaten nach Quellenlage und Wortwechsel").waitFor();
      await read.getByText("Direkter Wortwechsel").waitFor();
      await read.getByText("Originalstellen des Wortwechsels").click();
      await read.getByText(/Ada Beispiel/).waitFor();
      await read.getByRole("link",{name:"Themenkarte öffnen",exact:true}).click();
      await read.getByText(/Assistenz ist derzeit nicht betriebsbereit/).waitFor();
      await read.getByRole("link",{name:"Briefing öffnen"}).click();
      await read.getByRole("heading",{name:"Zeitkante · AfD-Schwerpunkt"}).waitFor();
      await read.getByRole("heading",{name:"AfD-Mitwirkung belegt"}).waitFor();
      await read.getByText("Messdaten, keine KI-Prognose").waitFor();
      await read.getByRole("heading",{name:"Noch keine klare Empfehlung"}).waitFor();
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),true);
      assert.deepEqual(errors,[]);
      await context.close();
      console.log(width+" px: Kandidat, Belegdetails, KI aus und Messdaten getrennt");
    }
  } finally { await b.close(); }
})().catch(err=>{console.error(err.message); process.exitCode=1;});
