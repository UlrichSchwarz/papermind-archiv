"use strict";
const byId=id=>document.getElementById(id);
const csrf=document.querySelector('meta[name="csrf"]').content;
let offset=0, serial=0;
function failure(message,technical=""){return Object.assign(Error(message),{technical})}
function describe(target,message,technical){
  target.textContent=message;
  if(!technical)return;
  const box=node(target,"details");
  node(box,"summary",tr("Technische Details"));
  box.append(technical);
}
async function api(url,method="GET",body,signal) {
  const r=await fetch(url,{method,headers:{"X-CSRF":csrf,"Content-Type":"application/json"},body:JSON.stringify(body),signal}).catch(e=>{
    throw failure(tr("Papermind ist gerade nicht erreichbar. Prüfe deine Netzwerkverbindung und versuche es in einigen Minuten noch einmal."),e.message);
  });
  if(r.status===401){location.replace("/login");throw Error(tr("Bitte erneut anmelden."))}
  const data=await r.json().catch(()=>({}));
  if(!r.ok) throw failure(typeof data.detail==="string"?said(data.detail):
    r.status>=500?tr("In Papermind ist ein Fehler aufgetreten. Versuche es in einigen Minuten noch einmal."):
    tr("Eine Eingabe passt nicht oder dir fehlt das nötige Recht."),
    said(data.technical)||(typeof data.detail==="string"?"":"HTTP "+r.status+" · "+method+" "+url.split("?")[0]));
  return data;
}
function handle(element,event,fn){
  element.addEventListener(event,async e=>{
    e.preventDefault();
    byId("notice").textContent="";
    try{await fn(e)}catch(err){describe(byId("notice"),err.message,err.technical); if(event==="change") await load();}
  });
}
function node(parent,tag,text=""){
  const n=document.createElement(tag); n.textContent=text;parent.append(n);return n;
}
handle(byId("leave"),"click",async()=>{await api("/logout","POST");location.replace("/login")});
handle(byId("password"),"submit",async e=>{
  await api("/portal/password","PUT",Object.fromEntries(new FormData(e.target)));location.replace("/login")
});
function render(d){
  const box=node(byId("items"),"section");box.className="box";
  const heading=node(box,"h3",d.title);
  const line=()=>[d.day,d.kind,d.party,...d.tags].filter(Boolean).join(" · ");
  const facts=node(box,"p",line());
  const link=node(box,"a",tr("Original herunterladen"));
  link.href="/api/documents/"+d.id+"/file/original";
  if(byId("rights")){
    const restore=byId("mode").value==="trash";
    const action=node(box,"button",restore?tr("Wiederherstellen"):tr("In den Papierkorb"));
    handle(action,"click",async()=>{
      if(!restore && !await ask(tr("In den Papierkorb verschieben?"),tr("Alle Freigaben werden entzogen. Das Original bleibt erhalten."),tr("In den Papierkorb"),true))return;
      await api("/portal/trash/"+d.id+"?"+new URLSearchParams({restore,revision:d.revision}),"PUT");
      offset=0;await load();
    });
    if(restore)return;
    const row=node(box,"div");row.className="row";
    row.append(byId("rights").content.cloneNode(true));
    for(const select of row.querySelectorAll("select")){
      const {user,client}=select.dataset;
      const levels=client?d.mcp:d.rights;
      select.value=Object.hasOwn(levels,client||user)?levels[client||user]:"none";
      if(client&&d.managed_agents.includes(client)){
        select.disabled=true;
        node(select.parentElement,"small",tr("In den Agenteneinstellungen geregelt"));
        continue;
      }
      handle(select,"change",async()=>{
        if(client) await api("/api/documents/"+d.id+"/grant?"+new URLSearchParams({client,level:select.value}),"PUT");
        else await api("/portal/grant/"+d.id,"PUT",{login:user,access:select.value});
        byId("notice").textContent=tr("Freigabe gespeichert.");
      });
    }
  }
  if(d.editable){
    const form=node(box,"form");
    const title=node(node(form,"label",tr("Titel")),"input");title.value=d.title;title.required=true;
    const tags=node(node(form,"label",tr("Tags (eine Zeile pro Tag)")),"textarea");tags.value=d.tags.join("\n");
    node(form,"button",tr("Speichern"));
    handle(form,"submit",async()=>{
      if(form.inert)return;
      form.inert=true;
      try{
        const change={title:title.value.trim(),tags:tags.value.split("\n").map(t=>t.trim()).filter(Boolean)};
        await api("/portal/edit/"+d.id,"PATCH",{revision:d.revision,...change});
        // Only this box changes. The other forms may hold unsaved input.
        Object.assign(d,change,{revision:d.revision+1});
        heading.textContent=d.title;facts.textContent=line();
        byId("notice").textContent=tr("Gespeichert.");
      }finally{form.inert=false;}
    });
  }
}
async function load(){
  const stamp=++serial;
  const r=await api("/portal/search?"+new URLSearchParams({mode:byId("mode")?.value||"all",q:byId("find").elements.q.value,offset}));
  if(stamp!==serial)return;
  byId("items").replaceChildren();
  r.items.forEach(render);
  byId("count").textContent=r.total? tr("{0}–{1} von {2}", offset+1, offset+r.items.length, r.total):tr("Keine Dokumente");
  byId("prev").disabled=!offset;byId("next").disabled=offset+r.items.length>=r.total;
}
if(byId("mode"))handle(byId("mode"),"change",()=>{offset=0;return load()});
handle(byId("find"),"submit",()=>{offset=0;return load()});
async function turnPage(step){
  const before=offset;offset=Math.max(0,offset+step);
  byId("prev").disabled=byId("next").disabled=true;
  try{await load()}catch(error){offset=before;byId("prev").disabled=!before;byId("next").disabled=false;throw error;}
}
handle(byId("prev"),"click",()=>turnPage(-20));
handle(byId("next"),"click",()=>turnPage(20));
const userForm=byId("userForm"), mailForm=byId("mailForm");
function edit(form,title,values) {
  form.reset();
  for(const [name,value] of Object.entries(values)){
    const field=form.elements.namedItem(name);
    if(!field) continue;
    if(field.type==="checkbox")field.checked=value;
    else field.value=value;
  }
  form.querySelector("h2").textContent=title;
  form.hidden=false;
  form.scrollIntoView({block:"nearest"});
}
function editUser(button){
  const u=button?.dataset;
  edit(userForm,u?tr("Benutzer bearbeiten"):tr("Benutzer anlegen"),u?{...u,active:u.active==="1"}:{});
  const fields=userForm.elements;
  fields.login.readOnly=!!u;
  fields.password.required=!u;
  fields.password.placeholder=u?tr("Leer lassen zum Beibehalten"):tr("Mindestens 12 Zeichen");
  (u?fields.role:fields.login).focus();
}
let currentBox;
function editMail(box){
  ruleEditor.reset();
  currentBox=box;
  edit(mailForm,box?tr("Postfach bearbeiten"):tr("Postfach hinzufügen"),box||{});
  byId("mailNote").textContent="";
  byId("mailRule").hidden=!!box;
  byId("removeMail").hidden=!box||box.active;
  mailForm.elements.password.required=!box;
  mailForm.elements.password.placeholder=box?tr("Leer lassen bei unverändertem Zugang"):"";
  mailForm.elements.host.focus();
}
const ruleEditor=byId("ruleEditor");
let ruleBox, ruleOrder;
function describeRule(r){
  const selection=r.action===3?tr("Ungelesene Nachrichten"):tr("Auch gelesene Nachrichten ohne Kennzeichen „{0}“", r.keyword);
  const match=r.subject?" " + tr("mit „{0}“ im Betreff", r.subject):" " + tr("mit beliebigem Betreff");
  const scope=["",tr("Anhänge"),tr("Nachricht (EML)"),tr("Nachricht und Anhänge")][r.scope];
  const mark=r.action===3?tr("als gelesen markieren"):tr("Kennzeichen „{0}“ setzen", r.keyword);
  return selection+match + " · " + (r.days===1?tr("1 Tag"):tr("{0} Tage", r.days)) + " · " + scope + (r.scope===2?"":" ("+r.include+")") + ". " + tr("Danach {0}.", mark)+
    (r.kind?" " + tr("Typ „{0}“.", r.kind):"") + (r.tags.length?" " + tr("Tags „{0}“.", r.tags.join("“, „")):"");
}
function ruleValues(){
  const f=ruleEditor.elements;
  return {order:ruleOrder,active:f.active.checked,scope:Number(f.scope.value),days:Number(f.days.value),
    subject:f.subject.value,include:f.include.value,action:Number(f.action.value),keyword:f.keyword.value.trim(),
    kind:f.kind.value.trim(),tags:f.tags.value.split("\n").map(v=>v.trim()).filter(Boolean)};
}
function previewRule(){
  const r=ruleValues(), fields=ruleEditor.elements;
  fields.include.disabled=r.scope===2;
  fields.keyword.disabled=r.action!==5;
  fields.keyword.required=r.action===5;
  const state=!r.active?tr("Regel pausiert.") + " ":!ruleBox.active?tr("Postfach pausiert.") + " ":"";
  byId("ruleSummary").textContent=state+describeRule(r);
}
function editRule(box,rule,index){
  mailForm.reset();
  ruleBox=box;
  ruleOrder=rule?.order??null;
  edit(ruleEditor,(rule?tr("Regel {0} bearbeiten", index+1):tr("Neue Importregel"))+" · "+box.user,
    rule?{...rule,tags:rule.tags.join("\n")}:{});
  byId("ruleNote").textContent="";
  previewRule();
  ruleEditor.elements.subject.focus();
}
function renderRules(list,box,opened){
  const panel=node(list,"details");
  panel.className="mailRules";
  panel.open=opened;
  node(panel,"summary",tr("Importregeln · {0} von {1} aktiv", box.rules.filter(r=>r.active).length, box.rules.length));
  node(panel,"small",tr("Papermind prüft die Regeln nacheinander. Eine frühere Markierung kann beeinflussen, welche Nachrichten spätere Regeln finden."));
  box.rules.forEach((rule,index)=>{
    const line=node(panel,"div");line.className="ruleLine";
    const text=node(line,"div");
    node(text,"strong",tr("Regel {0}", index+1));
    node(text,"span",rule.active?tr("Aktiv"):tr("Pausiert")).className="badge"+(rule.active?" on":"");
    node(text,"p",describeRule(rule));
    node(line,"button",tr("Bearbeiten")).onclick=()=>editRule(box,rule,index);
  });
  node(panel,"button","＋ " + tr("Regel hinzufügen")).onclick=()=>editRule(box);
}
async function listMail(openId){

  const list=byId("boxes");
  const boxes=await api("/portal/mail");
  list.replaceChildren();
  byId("newMail").disabled=false;
  if(!boxes.length)node(list,"div",tr("Noch kein Postfach eingerichtet.")).className="account";
  for(const box of boxes){
    const row=node(list,"div");row.className="account";
    const text=node(row,"div");
    node(text,"strong",box.user);
    node(text,"small",box.host);
    const [plain,technical]=box.status.split(" · Technisch: ").map(said);
    describe(node(text,"small"),plain,technical);
    node(row,"span",box.active?tr("Aktiv"):tr("Pausiert")).className="badge"+(box.active?" on":"");
    node(row,"button",tr("Konto bearbeiten")).onclick=()=>editMail(box);
    renderRules(list,box,openId===box.id || boxes.length===1);
  }
}
if(userForm){
  for(const form of [userForm,mailForm,ruleEditor]) form.onreset=()=>{form.hidden=true};
  byId("newUser").onclick=()=>editUser();
  for(const button of document.querySelectorAll("[data-login]"))button.onclick=()=>editUser(button);
  handle(userForm,"submit",async()=>{
    const fields=Object.fromEntries(new FormData(userForm));
    await api("/portal/account","PUT",{...fields,active:!!fields.active,create:!userForm.elements.login.readOnly});
    location.reload();
  });
  ruleEditor.oninput=previewRule;
  handle(ruleEditor,"submit",async()=>{
    const buttons=document.querySelectorAll("#mail button");
    buttons.forEach(b=>b.disabled=true);
    const note=byId("ruleNote");
    note.textContent=tr("Speichere …");
    try{
      const rule=ruleValues();
      await api("/portal/mail/rules","PUT",{id:ruleBox.id,revision:ruleBox.revision,rule});
      ruleEditor.reset();
      await listMail(ruleBox.id);
      byId("notice").textContent=!rule.active?tr("Regel gespeichert und pausiert."):ruleBox.active?
        tr("Regel gespeichert. Sie gilt ab dem nächsten Abruf."):tr("Regel gespeichert. Das Postfach ist pausiert.");
    }catch(error){describe(byId(ruleEditor.hidden?"notice":"ruleNote"),error.message,error.technical)}
    finally{buttons.forEach(b=>b.disabled=false)}
  });
  byId("newMail").onclick=()=>editMail();
  handle(mailForm,"submit",async e=>{
    const action=e.submitter?.value||"save";
    const fields=Object.fromEntries(new FormData(mailForm));
    const note=byId("mailNote");
    const buttons=document.querySelectorAll("#mail button");
    buttons.forEach(b=>b.disabled=true);
    note.textContent=action==="test"||fields.active?tr("Verbindung wird geprüft …"):tr("Speichere …");
    try{
      await api("/portal/mail/"+action,"POST",{...fields,id:currentBox?.id||"",revision:currentBox?.revision||"",
        active:!!fields.active,days:Number(fields.days),scope:Number(fields.scope)});
      if(action==="test") note.textContent=tr("Verbindung erfolgreich. Kein Import gestartet. Zum Übernehmen bitte speichern.");
      else {
        mailForm.reset();
        await listMail();
        byId("notice").textContent=fields.active?tr("Gespeichert. Abruf aktiv."):tr("Gespeichert. Abruf pausiert.");
      }
    }catch(error){describe(byId(mailForm.hidden?"notice":"mailNote"),error.message,error.technical)}
    finally{buttons.forEach(b=>b.disabled=false)}
  });
  handle(byId("removeMail"),"click",async()=>{
    if(!await ask(tr("Postfach entfernen?"),tr("Importierte Dokumente bleiben im Archiv."),tr("Entfernen"),true))return;
    await api("/portal/mail/delete","POST",{id:currentBox.id,revision:currentBox.revision});
    mailForm.reset();
    await listMail();
  });
}
const scannerForm=byId("scannerForm");
let scannerTimer,scanRevision,scanCheck,scanSerial=0;
function selectFolder(){
  const {root,folder}=scannerForm.elements;
  byId("scannerTarget").textContent=root.value+"/"+folder.value;
  byId("scannerNote").textContent="";
  scanCheck="";
  scannerForm.querySelector(".primary").disabled=true;
}
const folderForm=byId("folderForm");
let folderChecked=null, folderActive="", folderSerial=0;
const pdfCount=n=>n===1?tr("1 PDF-Datei"):tr("{0} PDF-Dateien", n);
function wantedFolder(){
  const {kind,path}=folderForm.elements;
  return kind.value==="custom"?path.value.trim():"";
}
function selectFolderKind(){
  const custom=folderForm.elements.kind.value==="custom";
  byId("folderCustom").hidden=byId("folderHint").hidden=!custom;
  folderForm.elements.path.required=custom;
  byId("folderNote").textContent="";
  folderChecked=null;
  folderSerial++;
  folderForm.querySelector(".primary").disabled=true;
}
function drawFolder(box,initial){
  byId("scannerCurrent").textContent=box.path;
  byId("scannerHealth").textContent=box.available===undefined?tr("Wird geprüft …"):!box.available?said(box.error):
    tr("{0}Neue Scans übernimmt Papermind nach etwa zwei bis drei Minuten.", box.count?tr("{0} im Ordner.", pdfCount(box.count)) + " ":tr("Bereit.") + " ");
  folderActive=box.custom?box.path:"";
  if(!initial)return;
  byId("folderStandard").textContent=box.standard;
  byId("folderHint").textContent=box.docker?
    tr("Papermind sieht nur Ordner, die für den Container freigegeben sind. Einen Ordner des Rechners trägst du in der Datei .env ein und lässt hier den Standardordner stehen. Die Anleitung zeigt die Befehle."):
    tr("Der Ordner muss schon existieren und unter /srv, /mnt oder /media liegen.");
  folderForm.elements.kind.value=box.custom?"custom":"standard";
  folderForm.elements.path.value=box.custom?box.path:"";
  selectFolderKind();
}
async function loadScanner(initial=false){
  clearTimeout(scannerTimer);
  const serial=++scanSerial;
  const {status:s,pending,inbox}=await api("/portal/scanner");
  if(serial!==scanSerial || byId("scanner").hidden)return;
  folderForm.hidden=byId("folderGuide").hidden=!inbox;
  if(inbox){
    scannerForm.hidden=true;
    drawFolder(inbox,initial);
    scannerTimer=setTimeout(()=>loadScanner().catch(()=>{byId("scannerHealth").textContent=tr("Verbindung unterbrochen. Bitte neu laden.")}),15000);
    return;
  }
  const now=Date.now()/1000;
  const online=s && now-s.at<180;
  const waiting=pending && pending.expires>=now;
  byId("scannerCurrent").textContent=s?s.active.join("/"):tr("Kein Scannerverteiler verbunden");
  byId("scannerHealth").textContent=!s?tr("Für die automatische Abholung wird ein separater Scannerverteiler benötigt."):
    !online?tr("Der Scannereingang meldet sich gerade nicht. Prüfe, ob der Server läuft."):
    s.available?tr("Verteiler verbunden · Eingang erreichbar"):tr("Der Scannerordner ist nicht erreichbar. Prüfe, ob TrueNAS läuft und es den Ordner noch gibt.");
  scannerForm.hidden=!online;
  if(online){
    const {root,folder}=scannerForm.elements;
    if(initial || scanRevision!==s.revision || !root.options.length){
      root.replaceChildren(...s.roots.map(r=>new Option(r,r)));
      [root.value,folder.value]=s.active;
      selectFolder();
      scanRevision=s.revision;
      byId("scannerRoots").textContent=tr("{0}Zur Auswahl stehen nur Freigaben, die am Scannerverteiler eingetragen sind. Papermind legt keine Freigaben oder Ordner an.", s.roots.length===1?tr("Eingerichtet ist bisher nur „{0}“.", s.roots[0]) + " ":"");
    }
    const match=s.target?.[0]===root.value && s.target?.[1]===folder.value;
    const valid=match && s.result==="checked" && s.until>=now;
    scanCheck=valid?s.receipt:"";
    for(const input of scannerForm.elements)input.disabled=!!waiting;
    scannerForm.querySelector(".primary").disabled=!!waiting || !valid || s.active.every((v,i)=>v===s.target[i]);
    const messages={
      checked:valid?tr("Ordner erreichbar · {0} PDF-Dateien.", s.count) + " " + (s.active.every((v,i)=>v===s.target[i])?tr("Dieser Eingang ist bereits aktiv. Zum Ändern einen Unterordner eintragen") + (s.roots.length>1?" " + tr("oder eine andere Freigabe wählen."):"."):tr("Du kannst den Pfad jetzt übernehmen.")):tr("Prüfung abgelaufen. Bitte erneut prüfen."),
      applied:tr("Der neue Eingang ist aktiv."), busy:tr("Im bisherigen Eingang warten noch PDFs oder Bestätigungen. Bitte später erneut prüfen."),
      invalid:tr("Ordner nicht erreichbar oder unzulässig. Pfad und Zugriffsrechte prüfen."),
      stale:tr("Einstellung oder Prüfstand geändert. Bitte erneut prüfen.")
    };
    byId("scannerNote").textContent=waiting?tr("Warte auf den nächsten Verteilerlauf …"):match?messages[s.result]||"":"";
  }
  scannerTimer=setTimeout(()=>loadScanner().catch(()=>{scannerForm.hidden=true;byId("scannerHealth").textContent=tr("Verbindung unterbrochen. Bitte neu laden.")}),waiting?2500:15000);
}
if(scannerForm){
  scannerForm.oninput=selectFolder;
  handle(scannerForm,"submit",async e=>{
    const apply=e.submitter?.value==="apply";
    const {root,folder}=scannerForm.elements;
    // What was on screen counts, the report may be read again while the question is open.
    const revision=scanRevision,check=scanCheck;
    if(apply && !await ask(tr("Eingang auf „{0}/{1}“ umstellen?",root.value,folder.value),tr("Auch vorhandene PDFs werden nach doppelter Bestätigung aus diesem Ordner entfernt. Der bisherige Ordner wird danach nicht mehr überwacht."),tr("Umstellen")))return;
    await api("/portal/scanner","PUT",{root:root.value,folder:folder.value,revision,apply,check});
    await loadScanner();
  });
}
if(folderForm){
  folderForm.oninput=selectFolderKind;
  handle(folderForm,"submit",async e=>{
    const apply=e.submitter?.value==="apply" && folderChecked;
    const path=wantedFolder();
    if(apply && !await ask(tr("Scans ab jetzt aus „{0}“ holen?",folderChecked.path),
      folderChecked.count?tr("Schon vorhanden: {0}. Papermind übernimmt vorhandene Dateien ins Archiv und entfernt sie danach aus dem Ordner.",pdfCount(folderChecked.count)):
        tr("Papermind entfernt übernommene Dateien aus dem Ordner."),tr("Übernehmen")))return;
    const serial=++folderSerial;
    byId("folderNote").textContent=tr("Wird geprüft …");
    let found;
    try{found=await api("/portal/scanner/folder","PUT",{path,apply:!!apply})}
    catch(err){
      if(serial!==folderSerial)return;
      folderChecked=null;
      folderForm.querySelector(".primary").disabled=true;
      byId("folderNote").textContent=err.message;
      return;
    }
    if(apply){
      await loadScanner(true);
      byId("folderNote").textContent=tr("Gespeichert. Papermind holt Scans jetzt aus diesem Ordner.");
      return;
    }
    if(serial!==folderSerial)return;
    const same=(path?found.path:"")===folderActive;
    folderChecked=same?null:found;
    folderForm.querySelector(".primary").disabled=same;
    byId("folderNote").textContent=tr("Ordner erreichbar · {0}. {1}", pdfCount(found.count), same?tr("Dieser Ordner ist bereits aktiv."):tr("Du kannst ihn jetzt übernehmen."));
  });
}
const agentEditor=byId("agentEditor"), agentCreate=byId("agentCreate");
const scopeLabels={individual:tr("Einzelfreigaben"),filter:tr("Nach Kriterien"),all:tr("Alle abgelegten Dokumente")};
let selectedAgent, agentTypes=[], selectedKinds, previewStamp="", keyUrl, agentSerial=0, previewSerial=0;
let setupName, availableDocs, keySaved=false;
function clearKey(){
  if(!setupName)return;
  if(keyUrl)URL.revokeObjectURL(keyUrl);
  keyUrl=null;
  setupName=null;
  keySaved=false;
  byId("downloadKey").removeAttribute("href");
  byId("agentPrompt").value="";
  byId("agentKey").hidden=true;
}
function showKey(name,token=null){
  clearKey();
  const panel=byId("agentKey");
  const download=byId("downloadKey");
  setupName=name;
  let keyHint=tr("Verwende den bereits eingerichteten Papermind-Schlüssel aus dem lokalen Geheimnisspeicher oder der zugehörigen Schlüsseldatei.");
  if(token){
    const id=crypto.getRandomValues(new Uint32Array(1))[0].toString(16).padStart(8,"0");
    download.download="papermind-"+id+".key";
    keyUrl=URL.createObjectURL(new Blob([token+"\n"],{type:"application/octet-stream"}));
    download.href=keyUrl;
    keyHint=tr("Verwende die Schlüsseldatei {0} aus meinem lokalen Downloadordner. Falls sie fehlt, frage mich nur nach dem lokalen Dateipfad.", download.download);
  }
  byId("saveAgentKey").hidden=!token;
  byId("existingKey").hidden=!!token;
  panel.querySelector("h2").textContent=tr("{0} verbinden", (token?"2 · ":"")+name);
  byId("agentPrompt").value=[
    tr("Richte für dich den lokalen MCP-Server Papermind ein. Übernimm die Einrichtung selbst, wenn du deine lokalen Einstellungen bearbeiten kannst."),
    tr("Verwende Streamable HTTP unter {0} und die Anmeldung per Bearer-Token.", byId("agentAddress").value),
    keyHint,
    tr("Binde den Schlüssel über einen geschützten lokalen Speicher ein. Gib ihn niemals im Chat, in Protokollen oder in der URL aus. Erhalte bestehende Verbindungen und ändere keine Freigaben."),
    tr("Arbeite ausschließlich im lokalen Netz. Gib keine Archivdaten an externe Dienste weiter. Prüfe das Serverzertifikat. Bei einem Fehler halte an und nenne mir den nötigen Schritt."),
    tr("Rufe zum Abschluss nur check_connection auf. Suche und öffne keine Dokumente. Melde Erfolg erst nach der Bestätigung connected=true. Falls du die Verbindung nicht selbst einrichten kannst, nenne mir den nächsten Klick in deiner Oberfläche.")
  ].join("\n\n");
  byId("promptStatus").textContent=byId("addressStatus").textContent="";
  byId("showPrompt").open=byId("agentSetup").open=false;
  byId("setupCheck").classList.remove("checked");
  byId("setupCheck").textContent=tr("Warte auf den Verbindungstest des Agenten …");
  agentEditor.hidden=agentCreate.hidden=true;
  panel.hidden=false;
  (token?download:byId("copyAgentPrompt")).focus({preventScroll:true});
  panel.scrollIntoView({block:"start"});
}
async function copySetup(field,status){
  const source=byId(field);
  try{
    await navigator.clipboard.writeText(source.value);
    byId(status).textContent=field==="agentPrompt"?tr("Kopiert. Jetzt im lokalen Agenten einfügen."):tr("Adresse kopiert.");
  }catch{
    source.closest("details").open=true;
    source.select();
    byId(status).textContent=tr("Text markiert. Drücke ⌘C oder Strg+C.");
  }
}
function setupScope(){
  const access=agentCreate.elements.access.value;
  byId("setupScope").textContent=access==="individual"?
    tr("Noch kein Dokumentzugriff. Wähle später unter „Verwalten“ einzelne Dokumente oder Kriterien wie Typ und Datum."):
    tr("Der Agent kann {0} abgelegte Dokumente {1} Das gilt auch für künftige Ablagen.", availableDocs.total, access==="text"?tr("einschließlich der Texte lesen."):tr("anhand ihrer Metadaten durchsuchen."));
}
function agentCounts(data){
  return (data.total===1?tr("1 Dokument"):tr("{0} Dokumente", data.total))+" · "+tr("{0} mit Volltext", data.text);
}
function agentIdentity(){
  return {name:selectedAgent.name,revision:selectedAgent.revision};
}
function drawKinds(){
  const select=byId("agentKind");
  select.replaceChildren(new Option(selectedKinds.size?tr("Weiteren Typ hinzufügen …"):tr("Alle Typen"),""));
  for(const kind of agentTypes)if(!selectedKinds.has(kind))select.add(new Option(kind,kind));
  const box=byId("agentKinds");
  box.replaceChildren();
  for(const kind of selectedKinds){
    const remove=node(box,"button",kind+" ×");
    remove.type="button";
    remove.setAttribute("aria-label",tr("{0} entfernen", kind));
    remove.onclick=()=>{selectedKinds.delete(kind);drawKinds();resetAgentPreview()};
  }
}
function resetAgentPreview(){
  previewSerial++;
  previewStamp="";
  const f=agentEditor.elements;
  const individual=f.scope.value==="individual", filter=f.scope.value==="filter";
  byId("agentLevel").hidden=individual;
  byId("agentFilters").hidden=!filter;
  for(const input of byId("agentFilters").querySelectorAll("input"))input.disabled=!filter;
  byId("agentScopeHint").textContent=individual?
    tr("Einzelne Dokumente unter „Freigaben“ oder „Details und Freigaben“ auswählen. Gespeichert sind {0} Einzelfreigaben.", selectedAgent.individual):
    tr("Die Auswahl gilt auch für künftig abgelegte und wiederhergestellte Dokumente. Einzelfreigaben bleiben gespeichert und sind in diesem Modus inaktiv.");
  byId("agentLevelHint").textContent=f.paused.checked?tr("Während der Pause sind alle Zugriffe gesperrt."):
    individual?tr("Das Leserecht wird pro Dokument festgelegt."):
    f.level.value==="metadata"?tr("Der Agent kann z. B. Titel, Datum und Tags lesen. Seitentexte bleiben gesperrt."):
    tr("Der Agent darf auch den vollständigen erkannten Text durchsuchen und lesen.");
  byId("agentPreview").textContent=tr("Prüfe vor dem Speichern die neue Auswahl.");
  agentEditor.querySelector('[value="save"]').disabled=true;
}
function editAgent(item){
  if(keyUrl&&!keySaved){byId("downloadKey").focus();return}
  clearKey();
  agentCreate.hidden=true;
  selectedAgent=item;
  const p=item.policy, f=agentEditor.elements;
  agentEditor.reset();
  for(const field of ["scope","level","start","end","party","tag"])f[field].value=p[field]??"";
  f.paused.checked=p.paused;
  selectedKinds=new Set(p.kinds);
  drawKinds();
  agentEditor.querySelector("h2").textContent=tr("Zugriff für {0}", item.name);
  agentEditor.querySelector("details").open=false;
  resetAgentPreview();
  agentEditor.hidden=false;
  f.scope.focus({preventScroll:true});
  agentEditor.scrollIntoView({block:"start"});
}
const agentRows=new Map();
const mcpActions={search_documents:tr("Suche"),get_document:tr("Dokumentangaben"),read_pages:tr("Seitentext"),check_connection:tr("Verbindungstest")};
let networkTimer,networkSerial=0;
function stopNetwork(){
  clearTimeout(networkTimer);
  networkSerial++;
}
function connectionState(item,now,latest){
  if(!item)return ["unknown",tr("Status unbekannt")];
  if(item.paused)return ["paused",tr("Pausiert")];
  if(item.running)return ["running",tr("Anfrage läuft")];
  if(!item.last)return ["unused",tr("Noch kein Kontakt")];
  if(now-item.last<=300)return ["recent",tr("Kürzlich aktiv")];
  if(item.last===latest)return ["latest",tr("Zuletzt aktiv")];
  return ["idle",tr("Keine aktuelle Anfrage")];
}
function renderNetwork(data){
  const byName=new Map(data?.items.map(item=>[item.name,item]));
  if(setupName){
    const agent=byName.get(setupName);
    const checked=agent?.checked&&!agent.paused;
    byId("setupCheck").classList.toggle("checked",!!checked);
    byId("setupCheck").textContent=!agent?tr("Status derzeit nicht verfügbar."):agent.paused?
      tr("Der Zugang ist pausiert. Aktiviere ihn unter „Verwalten“."):checked?
      tr("Letzter erfolgreicher Verbindungstest") + " · " + new Date(agent.checked*1000).toLocaleString(locale):
      tr("Warte auf den Verbindungstest des Agenten …");
  }
  const latest=data?.items.reduce((last,item)=>item.paused?last:Math.max(last,item.last||0),0);
  let running=0, calls=0;
  for(const [name,view] of agentRows){
    const item=byName.get(name);
    const [state,label]=connectionState(item,data?.now,latest);
    view.row.dataset.state=state;
    view.status.textContent=label;
    const last=item?.last?new Date(item.last*1000):null;
    const stamp=last?.toLocaleString(locale,{dateStyle:"short",timeStyle:"medium"});
    view.contact.textContent=last?tr("Letzter Kontakt {0}", stamp) + " · " + mcpActions[item.action]:"";
    view.contact.hidden=!last;
    view.activity.textContent=item?tr("{0} in 24 h", item.calls+(item.calls===1?" " + tr("Anfrage"):" " + tr("Anfragen"))):"";
    running+=item?.running||0;
    calls+=item?.calls||0;
  }
  const changed=data&&(byName.size!==agentRows.size||[...agentRows.keys()].some(n=>!byName.has(n)));
  byId("networkSummary").textContent=!data?tr("Status unbekannt"):running?
    running+(running===1?" " + tr("Anfrage läuft"):" " + tr("Anfragen laufen")):
    calls+(calls===1?" " + tr("Anfrage in 24 h"):" " + tr("Anfragen in 24 h"));
  byId("networkTime").textContent=!data?tr("Status nicht erreichbar"):changed?tr("Zugänge geändert · Seite neu laden"):
    tr("Stand {0}", new Date(data.now*1000).toLocaleTimeString(locale));
}
async function updateNetwork(){
  stopNetwork();
  if(!agentEditor||byId("agents").hidden||document.hidden)return;
  const serial=networkSerial;
  let data;
  try{
    data=await api("/portal/agents/activity","GET",undefined,AbortSignal.timeout(8000));
  }catch{
    data=null;
  }
  if(serial!==networkSerial)return;
  renderNetwork(data);
  networkTimer=setTimeout(updateNetwork,data?4000:10000);
}
async function loadAgents(){
  stopNetwork();
  const stamp=++agentSerial;
  const data=await api("/portal/agents");
  if(stamp!==agentSerial)return;
  agentTypes=data.kinds;
  availableDocs=data.available;
  byId("newAgent").disabled=false;
  agentEditor.hidden=agentCreate.hidden=true;
  const list=byId("agentList");
  list.replaceChildren();
  agentRows.clear();
  byId("networkHub").hidden=byId("networkHint").hidden=!data.items.length;
  byId("agentGraph").classList.toggle("hasAgents",!!data.items.length);
  const rights=byId("rights").content;
  for(const element of rights.querySelectorAll("select[data-client]"))element.closest("label").remove();
  if(!data.items.length)node(list,"p",tr("Noch kein Agent angebunden."));
  for(const item of data.items){
    const row=node(list,"div");
    row.className="agentBranch";
    row.dataset.state="unknown";
    const wire=node(row,"div");
    wire.className="agentWire";
    wire.setAttribute("aria-hidden","true");
    const card=node(row,"div");
    card.className="agentCard";
    const title=node(card,"div");
    title.className="agentTitle";
    node(title,"strong",item.name);
    const status=node(title,"span",tr("Status wird geladen …"));
    status.className="connectionBadge";
    const contact=node(card,"small");
    const activity=node(card,"small");
    node(card,"small",scopeLabels[item.policy.scope]+" · "+agentCounts(item));
    agentRows.set(item.name,{row,status,contact,activity});
    const manage=node(card,"button",tr("Verwalten"));
    manage.type="button";
    manage.setAttribute("aria-label",tr("Verwalten") + " · " + item.name);
    manage.onclick=()=>editAgent(item);
    const select=node(node(rights,"label",tr("Agent") + " · " + item.name),"select");
    select.dataset.client=item.name;
    for(const [key,value] of [["none",tr("Kein Zugriff")],["metadata",tr("Metadaten")],["text",tr("Mit Volltext")]])
      select.add(new Option(value,key));
  }
  await updateNetwork();
}
if(agentEditor){
  byId("refreshNetwork").onclick=updateNetwork;
  document.addEventListener("visibilitychange",updateNetwork);
  byId("agentAddress").value=location.origin+"/mcp/agent";
  byId("downloadKey").onclick=()=>{keySaved=true};
  byId("copyAgentPrompt").onclick=()=>copySetup("agentPrompt","promptStatus");
  byId("copyAgentAddress").onclick=()=>copySetup("agentAddress","addressStatus");
  byId("repeatSetup").onclick=()=>{
    if(keyUrl){byId("downloadKey").focus();return}
    showKey(selectedAgent.name);
    updateNetwork();
  };
  agentCreate.elements.access.onchange=setupScope;
  byId("newAgent").onclick=()=>{
    if(keyUrl){byId("downloadKey").focus();return}
    if(!availableDocs)return;
    clearKey();
    agentEditor.hidden=true;
    agentCreate.reset();setupScope();agentCreate.hidden=false;agentCreate.elements.agentName.focus();
  };
  byId("cancelAgent").onclick=()=>agentCreate.hidden=true;
  byId("cancelRights").onclick=()=>agentEditor.hidden=true;
  byId("closeKey").onclick=async()=>{
    if(keyUrl&&!keySaved&&!await ask(tr("Trotzdem schließen?"),tr("Ohne gespeicherte Datei musst du den Schlüssel später erneuern."),tr("Schließen"),true))return;
    clearKey();
  };
  window.addEventListener("pagehide",clearKey);
  handle(agentCreate,"submit",async()=>{
    const name=agentCreate.elements.agentName.value.trim();
    if(!/^[\p{L}\p{N}][\p{L}\p{N} ._-]{0,63}$/u.test(name))
      throw Error(tr("Beginne mit einem Buchstaben oder einer Zahl. Leerzeichen, Punkt, Bindestrich und Unterstrich sind erlaubt."));
    const access=agentCreate.elements.access.value;
    if(access!=="individual"&&!await ask(tr("„{0}“ Zugriff auf alle jetzigen und künftigen Ablagen {1} gewähren?",name,access==="text"?tr("mit Volltext"):tr("nur mit Metadaten")),"",tr("Zugriff gewähren")))return;
    const button=agentCreate.querySelector(".primary");
    button.disabled=true;
    try{
      const data=await api("/portal/agents","POST",{name,access,preview:availableDocs[access]||""});
      agentCreate.hidden=true;
      showKey(name,data.token);
      await loadAgents();
    }finally{button.disabled=false}
  });
  byId("agentKind").onchange=e=>{
    if(e.target.value)selectedKinds.add(e.target.value);
    drawKinds();resetAgentPreview();
  };
  agentEditor.oninput=resetAgentPreview;
  handle(agentEditor,"submit",async e=>{
    const f=agentEditor.elements;
    const policy={scope:f.scope.value,paused:f.paused.checked};
    if(policy.scope!=="individual")policy.level=f.level.value;
    if(policy.scope==="filter"){
      Object.assign(policy,{kinds:[...selectedKinds],start:f.start.value||null,end:f.end.value||null,
        party:f.party.value.trim(),tag:f.tag.value.trim()});
      if(!policy.kinds.length&&!policy.start&&!policy.end&&!policy.party&&!policy.tag)
        throw Error(tr("Wähle mindestens ein Kriterium oder ausdrücklich alle abgelegten Dokumente."));
      if(policy.end&&policy.start&&policy.end<policy.start)throw Error(tr("Das Enddatum liegt vor dem Startdatum."));
    }
    const save=e.submitter?.value==="save";
    if(save&&!previewStamp)return;
    const identity=agentIdentity(),item=selectedAgent,serial=++previewSerial;
    const data={...identity,policy,preview:previewStamp};
    const saveButton=agentEditor.querySelector('[value="save"]');
    saveButton.disabled=true;
    const result=await api(save?"/portal/agents/access":"/portal/agents/preview",save?"PUT":"POST",data);
    if(save){
      byId("notice").textContent=tr("Zugriff für {0} gespeichert.", identity.name);
      await loadAgents();
    }else if(serial===previewSerial && item===selectedAgent && !agentEditor.hidden){
      previewStamp=result.preview;
      byId("agentPreview").textContent=tr("Bisher {0} · Neu {1}", agentCounts(item), agentCounts(result))+
        (policy.paused?" · " + tr("Zugang pausiert"):"");
      saveButton.disabled=false;
    }
  });
  for(const [id,action] of [["rotateAgent","rotate"],["removeAgent","revoke"]]){
    handle(byId(id),"click",async()=>{
      if(keyUrl){byId("downloadKey").focus();return}
      const item=agentIdentity();
      if(!await(action==="rotate"?ask(tr("Schlüssel für „{0}“ erneuern?",item.name),tr("Der bisherige Schlüssel wird sofort ungültig."),tr("Erneuern"),true):
        ask(tr("„{0}“ entfernen?",item.name),tr("Schlüssel und alle Freigaben dieses Agenten werden gelöscht."),tr("Entfernen"),true)))return;
      const button=byId(id);
      button.disabled=true;
      let data;
      try{data=await api("/portal/agents/key/"+action,"POST",item)}
      finally{button.disabled=false}
      if(data.token)showKey(item.name,data.token);
      else byId("notice").textContent=tr("Zugang entfernt.");
      await loadAgents();
    });
  }
}

const aiForm=byId("aiForm");
let aiPresets;
function showAI(){
  const {profile,size,minutes,automatic}=aiForm.elements;
  const estimate=aiPresets[profile.value][size.value];
  const auto=automatic.checked;
  minutes.disabled=byId("aiApply").disabled=auto;
  const value=auto?estimate:Number(minutes.value);
  if(auto)minutes.value=estimate;
  const label=value===1?tr("1 Minute"):tr("{0} Minuten", value);
  minutes.setAttribute("aria-valuetext",label);
  byId("aiValue").textContent=auto?tr("Automatisch · Beispiel {0}", label):label;
  byId("aiEstimate").textContent=tr("Etwa {0} Minuten", estimate);
  byId("aiMode").textContent=auto?
    tr("Die Beispielgröße dient zur Vorschau. Entscheidend ist die tatsächliche Seitenzahl der erkannten Fassung."):
    tr("Für alle Dokumente gilt die eingestellte Wartezeit.");
  byId("aiStatus").textContent="";
}
function setAI(settings){
  for(const name of ["profile","size","minutes"])aiForm.elements[name].value=settings[name];
  aiForm.elements.automatic.checked=settings.automatic;
  showAI();
}
async function loadAI(){
  aiForm.hidden=true;
  const {settings,presets,pages}=await api("/portal/local-ai");
  aiPresets=presets;
  aiForm.elements.size.replaceChildren(...pages.map((end,i)=>
    new Option(tr("{0}–{1} Seiten", i?pages[i-1]+1:1, end),i)));
  setAI(settings);
  aiForm.hidden=false;
}
const aiService=byId("aiService");
const aiHetzner="https://inference.hetzner.com";
const aiHints={
  local:tr("Geeignet sind Programme mit OpenAI-Schnittstelle, zum Beispiel Ollama, LM Studio oder llama.cpp. Die Adresse muss in deinem eigenen Netzwerk liegen."),
  hetzner:tr("Den Schlüssel legst du in der Hetzner Console in deinem Projekt unter „Inference“ an. Dort setzt du auch eine monatliche Ausgabengrenze."),
  other:tr("Der Anbieter muss die OpenAI-Schnittstelle anbieten. Die Adresse beginnt mit https:// und steht in seiner Anleitung.")
};
let aiKeySaved=false;
function showAIService(){
  const {provider,address}=aiService.elements,kind=provider.value;
  address.readOnly=kind==="hetzner";
  address.placeholder=kind==="local"?"http://192.168.1.20:11434":"https://";
  byId("aiAddressHint").textContent=aiHints[kind];
  byId("aiOnline").hidden=kind==="local";
  byId("aiCertificate").hidden=kind!=="local";
  byId("aiPlace").textContent=address.value.trim().replace(/^https?:\/\//i,"").replace(/[/:].*/,"")||tr("den Anbieter");
  byId("aiKeyHint").textContent=aiKeySaved?
    tr("Leer lassen, um den gespeicherten Schlüssel zu behalten. Für eine andere Adresse gib ihn neu ein."):
    kind==="local"?tr("Nur nötig, wenn deine KI einen verlangt."):
    tr("Papermind speichert ihn in der Datenbank des Archivs und zeigt ihn nicht wieder an.");
}
function setAIService(saved){
  const {provider,agreed,address,model,active,key}=aiService.elements;
  provider.value=!saved.settings.online?"local":saved.settings.address===aiHetzner?"hetzner":"other";
  agreed.checked=saved.settings.agreed;
  aiKeySaved=saved.key;
  address.value=saved.settings.address;
  model.value=saved.settings.model;
  active.checked=saved.settings.active;
  aiService.elements.any_kind.checked=saved.any_kind;
  aiService.elements.ca.value=saved.settings.ca;
  byId("aiCertificateFile").value="";
  byId("aiCertificate").open=!!saved.certificate;
  byId("aiCertificateHint").textContent=saved.certificate?
    tr("Gespeichert: {0}, gültig bis {1}. Zum Entfernen den Text löschen und speichern.", saved.certificate.name, showDay(saved.certificate.until)):"";
  key.value="";
  key.placeholder=saved.key?tr("Gespeichert"):"";
  showAIService();
  byId("aiServiceStatus").textContent=!saved.settings.active?"":said(saved.error)||
    (saved.answered?tr("Letzte Antwort der KI: {0}.", new Date(saved.answered*1000).toLocaleString(locale)):tr("Eingeschaltet. Bisher gab es seit dem Start keine Anfrage."));
}
async function loadAIService(){
  aiService.hidden=true;
  setAIService(await api("/portal/ai-service"));
  aiService.hidden=false;
}
function aiServiceInput(){
  const {provider,agreed,address,model,active,key}=aiService.elements;
  const online=provider.value!=="local";
  return {online,agreed:online&&agreed.checked,address:address.value,model:model.value,active:active.checked,any_kind:aiService.elements.any_kind.checked,ca:online?"":aiService.elements.ca.value,...(key.value?{key:key.value}:{})};
}
if(aiForm){
  // Whoever chooses another receiver has to agree again.
  aiService.elements.provider.onchange=()=>{
    const {provider,agreed,address,model,active}=aiService.elements;
    address.value=provider.value==="hetzner"?aiHetzner:"";
    model.value="";
    agreed.checked=active.checked=false;
    byId("aiModels").replaceChildren();
    byId("aiServiceStatus").textContent="";
    showAIService();
  };
  aiService.elements.address.oninput=()=>{
    aiService.elements.agreed.checked=false;
    showAIService();
  };
  byId("aiCertificateFile").onchange=async e=>{
    const file=e.target.files[0],hint=byId("aiCertificateHint");
    if(!file)return;
    if(file.size>40000){e.target.value="";hint.textContent=tr("Diese Datei ist zu groß für ein Zertifikat.");return}
    const bytes=new Uint8Array(await file.arrayBuffer());
    let text=new TextDecoder().decode(bytes);
    // Some systems export the same certificate in binary form.
    if(!text.includes("-----BEGIN"))text="-----BEGIN CERTIFICATE-----\n"+
      btoa(Array.from(bytes,b=>String.fromCharCode(b)).join("")).replace(/.{64}/g,"$&\n")+"\n-----END CERTIFICATE-----\n";
    aiService.elements.ca.value=text;
    hint.textContent=tr("Eingelesen. Klicke auf „Verbindung prüfen“ und dann auf „Speichern“.");
  };
  handle(byId("aiTest"),"click",async()=>{
    const button=byId("aiTest"),status=byId("aiServiceStatus");
    button.disabled=true;
    status.textContent=tr("Papermind fragt die KI …");
    try{
      const {address,models}=await api("/portal/ai-service/test","POST",aiServiceInput());
      aiService.elements.address.value=address;
      byId("aiModels").replaceChildren(...models.map(name=>new Option(name,name)));
      const model=aiService.elements.model;
      if(!model.value&&models.length===1)model.value=models[0];
      status.textContent=!models.length?tr("Die KI antwortet, hat aber noch kein Modell geladen."):
        model.value&&!models.includes(model.value)?tr("Die KI antwortet, kennt dieses Modell aber nicht. Vorhanden: {0}", models.join(", ")):
        tr("Die Verbindung steht. Vorhandene Modelle: {0}", models.join(", "));
    }catch(error){status.textContent="";throw error}
    finally{button.disabled=false}
  });
  handle(aiService,"submit",async()=>{
    const button=aiService.querySelector(".primary");
    button.disabled=true;
    try{
      setAIService(await api("/portal/ai-service","PUT",aiServiceInput()));
      byId("aiServiceStatus").textContent=tr("Gespeichert.");
    }finally{button.disabled=false}
  });
  aiForm.oninput=showAI;
  byId("aiApply").onclick=()=>{
    const {profile,size,minutes}=aiForm.elements;
    minutes.value=aiPresets[profile.value][size.value];
    showAI();
  };
  byId("aiDefault").onclick=()=>setAI({profile:0,size:1,minutes:8,automatic:false});
  handle(aiForm,"submit",async()=>{
    const {profile,size,minutes,automatic}=aiForm.elements;
    const button=aiForm.querySelector(".primary");
    button.disabled=true;
    try{
      await api("/portal/local-ai","PUT",{profile:Number(profile.value),size:Number(size.value),
        minutes:Number(minutes.value),automatic:automatic.checked});
      byId("aiStatus").textContent=tr("Gespeichert. Das Zeitlimit gilt ab der nächsten KI-Anfrage.");
    }finally{button.disabled=false}
  });
}
const languageForm=byId("languageForm");
if(languageForm)handle(languageForm,"submit",async()=>{
  const button=languageForm.querySelector("button");
  button.disabled=true;
  try{
    await api("/portal/language","PUT",{language:languageForm.elements.language.value});
    location.reload();
  }catch(error){
    describe(byId("languageStatus"),error.message,error.technical);
    button.disabled=false;
  }
});
const nameForm=byId("nameForm");
if(nameForm)handle(nameForm,"submit",async()=>{
  const button=nameForm.querySelector("button");
  button.disabled=true;
  try{
    await api("/portal/name","PUT",{name:nameForm.elements.name.value});
    location.reload();
  }finally{button.disabled=false}
});
// The page itself is the preview. Without saving, leaving the form brings the stored look back.
const lookForm=byId("lookForm"),page=document.documentElement;
let storedLook={theme:page.dataset.theme,accent:page.dataset.accent||"",backdrop:page.dataset.backdrop};
function showLook(look){
  page.dataset.theme=look.theme;page.dataset.backdrop=look.backdrop;
  if(look.accent)page.dataset.accent=look.accent;else delete page.dataset.accent;
  const own=byId("ownAccent");
  if(own)own.disabled=look.accent!==storedLook.accent;
  if(look.accent)page.style.setProperty("--accent",look.accent);else page.style.removeProperty("--accent");
  if(lookForm)byId("themeColor").querySelector("i").dataset.theme=look.theme;
}
function chosenLook(){
  const {theme,accent,backdrop}=lookForm.elements;
  return {theme:theme.value,accent:accent.value==="own"?byId("ownColor").value:accent.value,backdrop:backdrop.value};
}
function resetLook(){
  const {theme,accent,backdrop}=lookForm.elements,saved=storedLook.accent;
  theme.value=storedLook.theme;backdrop.value=storedLook.backdrop;
  accent.value=[...accent].some(field=>field.value===saved)?saved:"own";
  if(accent.value==="own")byId("ownColor").value=saved;
  byId("lookStatus").textContent="";
  showLook(storedLook);
}
if(lookForm){
  byId("ownColor").oninput=()=>{lookForm.elements.accent.value="own";showLook(chosenLook())};
  byId("ownColor").onclick=byId("ownColor").oninput;
  lookForm.onchange=()=>{byId("lookStatus").textContent="";showLook(chosenLook())};
  byId("lookDefault").onclick=()=>{
    lookForm.elements.theme.value="ember";lookForm.elements.accent.value="";lookForm.elements.backdrop.value="full";
    lookForm.onchange();
  };
  handle(lookForm,"submit",async()=>{
    const button=lookForm.querySelector("footer button");
    button.disabled=true;
    try{
      storedLook=await api("/portal/look","PUT",chosenLook());
      showLook(storedLook);
      byId("lookStatus").textContent=tr("Gespeichert.");
    }finally{button.disabled=false}
  });
}
const blankForm=byId("blankForm");
if(blankForm)handle(blankForm,"submit",async()=>{
  const button=blankForm.querySelector("button"),{scanner,upload}=blankForm.elements;
  button.disabled=true;
  byId("blankStatus").textContent="";
  try{
    const saved=await api("/portal/blank-pages","PUT",{scanner:scanner.checked,upload:upload.checked});
    scanner.checked=scanner.defaultChecked=saved.scanner;
    upload.checked=upload.defaultChecked=saved.upload;
    byId("blankStatus").textContent=tr("Gespeichert.");
  }finally{button.disabled=false}
});
const sizeForm=byId("sizeForm");
if(sizeForm)handle(sizeForm,"submit",async()=>{
  const button=sizeForm.querySelector("button"),field=sizeForm.elements.megabytes;
  button.disabled=true;
  byId("sizeStatus").textContent="";
  try{
    const saved=await api("/portal/file-size","PUT",{megabytes:Number(field.value)});
    field.value=field.defaultValue=saved.megabytes;
    byId("sizeStatus").textContent=tr("Gespeichert.");
  }finally{button.disabled=false}
});
const accessForm=byId("accessForm");
function addDevice(address="",name=""){
  const row=node(byId("accessRows"),"div");row.className="fields accessRow";
  for(const [key,label,value] of [["address",tr("Adresse"),address],["label",tr("Name (freiwillig)"),name]]){
    const field=node(node(row,"label",label),"input");
    field.name=key;field.value=value;field.maxLength=key==="address"?40:60;field.autocomplete="off";field.spellcheck=false;
  }
  const remove=node(row,"button",tr("Entfernen"));remove.type="button";
  remove.onclick=()=>{row.remove();byId("accessAdd").focus()};
  return row;
}
const deviceRows=()=>[...byId("accessRows").children].map(row=>{
  const [address,name]=[...row.querySelectorAll("input")].map(field=>field.value.trim());
  return {address,name};
}).filter(device=>device.address||device.name);
function showDevices(){
  const own=accessForm.elements.mode.value==="devices";
  byId("accessDevices").hidden=!own;
  if(own && !byId("accessRows").children.length)addDevice();
}
function drawAccess(data,initial){
  const open=data.mode!=="tunnel";
  accessForm.hidden=!data.available;
  byId("accessState").hidden=false;
  byId("accessTitle").textContent=!data.available?tr("Hier nicht einstellbar"):open?tr("Im Netzwerk erreichbar"):tr("Im Netzwerk gesperrt");
  byId("accessLinks").replaceChildren();
  if(open)for(const link of data.links){const a=node(node(byId("accessLinks"),"p"),"a",link);a.href=link}
  byId("accessError").textContent=!data.available?tr("In Docker und auf dem Mac ist Papermind nur auf dem eigenen Rechner erreichbar."):
    data.error?said(data.error):
    data.proxy?tr("Vor Papermind läuft ein eigener Webserver. Welche Geräte er zulässt, steht in seiner Konfiguration und ändert sich hier nicht."):"";
  byId("accessNetworks").textContent=data.networks.length?tr("Das sind alle Adressen aus {0}.",data.networks.join(", ")):tr("Dieser Server hat keine Adresse im eigenen Netzwerk.");
  byId("accessTrust").hidden=!open||!data.fingerprint;
  byId("accessPrint").textContent=data.fingerprint;
  if(initial){
    accessForm.elements.mode.value=data.mode;
    byId("accessRows").replaceChildren();
    for(const device of data.devices)addDevice(device.address,device.name);
    showDevices();
  }
  const refused=byId("accessRefused");
  refused.replaceChildren();refused.hidden=!data.refused.length;
  if(data.refused.length)node(refused,"h2",tr("Zuletzt abgewiesen"));
  for(const {address,at} of data.refused){
    const row=node(refused,"div");row.className="ruleLine";
    node(row,"span",address+" · "+new Date(at*1000).toLocaleString(locale));
    const add=node(row,"button",tr("In die Liste"));add.type="button";
    add.onclick=()=>{
      accessForm.elements.mode.value="devices";
      if(!deviceRows().some(d=>d.address===address)){
        for(const empty of [...byId("accessRows").children])if([...empty.querySelectorAll("input")].every(f=>!f.value.trim()))empty.remove();
        addDevice(address).querySelectorAll("input")[1].focus();
      }
      showDevices();
      byId("accessStatus").textContent=tr("Noch nicht gespeichert.");
    };
  }
}
if(accessForm){
  accessForm.addEventListener("change",showDevices);
  byId("accessAdd").onclick=()=>addDevice().querySelector("input").focus();
  handle(accessForm,"submit",async()=>{
    const button=accessForm.querySelector(".primary");
    button.disabled=true;
    byId("accessStatus").textContent="";
    try{
      const saved=await api("/portal/access","PUT",{mode:accessForm.elements.mode.value,devices:deviceRows()});
      drawAccess(saved,true);
      byId("accessStatus").textContent=tr("Gespeichert.");
      // The listener starts a moment later. Its state and the certificate are known then.
      await new Promise(done=>setTimeout(done,3000));
      if(!byId("accessView").hidden)drawAccess(await api("/portal/access"));
    }finally{button.disabled=false}
  });
}
const serviceForm=byId("serviceForm");
let scanService=null;
function showService(){
  const {share,active}=serviceForm.elements,value=Number(share.value),ai=scanService.ai;
  const kinds=[...serviceForm.querySelectorAll("[name=kinds]:checked")].map(b=>b.value);
  byId("serviceValue").textContent=value+" %";
  share.setAttribute("aria-valuetext",value+" %");
  byId("serviceHint").textContent=value===100?tr("Der Dienst arbeitet ohne Pause, bis alles erledigt ist."):
    tr("Nach 10 Minuten Arbeit pausiert der Dienst etwa {0} Minuten.",Math.round(10*(100/value-1)));
  byId("serviceOnline").hidden=!ai.place||!active.checked||!kinds.some(k=>k!=="ocr");
  byId("serviceOnlineText").textContent=tr("Der Dienst schickt nach und nach den Text aller Dokumente an {0}. Jede Anfrage kann beim Anbieter Geld kosten.",ai.place);
}
function drawService(data,message=""){
  scanService=data;
  const {active,share,agreed}=serviceForm.elements,s=data.service;
  active.checked=s.active;
  share.value=s.share;
  agreed.checked=s.agreed&&!!data.ai.place;
  for(const box of serviceForm.querySelectorAll("[name=kinds]"))box.checked=s.kinds.includes(box.value);
  showService();
  const paused=s.active&&data.ai.place&&!s.agreed;
  byId("serviceStatus").textContent=[message,!s.active?"":paused?tr("Die Online-KI wurde geändert. Stimme noch einmal zu, damit der Dienst sie verwendet."):
    data.auto&&data.state==="running"?tr("Der Dienst arbeitet: {0} von {1} Dokumenten fertig.",data.total-data.left,data.total):
    data.state==="running"||data.state==="paused"?tr("Der Dienst wartet, bis dein Komplettscan beendet ist."):tr("Der Dienst ist eingeschaltet und sieht jede Minute nach, ob etwas zu tun ist.")].filter(Boolean).join(" ");
}
if(serviceForm){
  serviceForm.oninput=showService;
  handle(serviceForm,"submit",async()=>{
    const button=serviceForm.querySelector("footer button"),{active,share,agreed}=serviceForm.elements;
    button.disabled=true;
    byId("serviceStatus").textContent="";
    try{
      drawService(await api("/portal/scan-service","PUT",{active:active.checked,share:Number(share.value),
        kinds:[...serviceForm.querySelectorAll("[name=kinds]:checked")].map(b=>b.value),
        agreed:agreed.checked?scanService.ai.origin:""}),tr("Gespeichert."));
    }finally{button.disabled=false}
  });
}
const copyForm=byId("copyForm");
let tiles=null;
async function saveTiles(chosen){
  byId("tileStatus").textContent="";
  drawTiles(await api("/api/layout","PUT",{tiles:chosen}));
  byId("tileStatus").textContent=tr("Gespeichert.");
}
async function loadTiles(){byId("tileStatus").textContent="";drawTiles(await api("/api/layout"))}
function drawTiles(report){
  tiles=report;
  const list=byId("tileList"),focused=document.activeElement?.dataset.tileControl;
  list.replaceChildren();
  const shown=tiles.tiles.map(t=>t.key);
  const rows=[...shown.map(key=>tiles.available.find(t=>t.key===key)),...tiles.available.filter(t=>!shown.includes(t.key))];
  const control=(element,key,name)=>{element.dataset.tileControl=key+"/"+name;return element};
  for(const tile of rows){
    const place=shown.indexOf(tile.key),on=place>=0;
    const row=node(list,"div");row.className="account tileChoice";
    const label=node(row,"label");label.className="check";
    const box=control(node(label,"input"),tile.key,"on");box.type="checkbox";box.checked=on;
    label.append(" "+said(tile.name));
    handle(box,"change",()=>saveTiles(box.checked?[...tiles.tiles,{key:tile.key,size:tile.size}]:tiles.tiles.filter(t=>t.key!==tile.key)));
    const size=control(node(row,"select"),tile.key,"size");
    size.setAttribute("aria-label",tr("Größe von {0}", said(tile.name)));
    for(const s of tile.sizes)size.add(new Option(said(tiles.sizes[s]),s));
    size.value=on?tiles.tiles[place].size:tile.size;size.disabled=!on;
    handle(size,"change",()=>saveTiles(tiles.tiles.map(t=>t.key===tile.key?{...t,size:size.value}:t)));
    const moves=node(row,"div");moves.className="inline";
    for(const [step,sign,text] of [[-1,"↑",tr("nach vorn")],[1,"↓",tr("nach hinten")]]){
      const button=control(node(moves,"button",sign),tile.key,step);button.type="button";
      button.setAttribute("aria-label",said(tile.name)+" "+text);
      button.disabled=!on||place+step<0||place+step>=shown.length;
      handle(button,"click",()=>{
        const next=[...tiles.tiles];next.splice(place+step,0,...next.splice(place,1));
        return saveTiles(next);
      });
    }
  }
  if(focused)list.querySelector('[data-tile-control="'+focused+'"]')?.focus({preventScroll:true});
}
async function loadCopies(){byId("copyStatus").textContent="";drawCopies(await api("/portal/copies"))}
function drawCopies({items}){
  const list=byId("copyList");
  list.replaceChildren();
  if(!items.length)node(list,"p",tr("Noch kein Stand gesichert.")).className="account";
  for(const item of items){
    const row=node(list,"div");row.className="account copyRow";
    const about=node(row,"div");
    node(about,"strong",item.automatic?said(item.name):item.name);
    node(about,"small",tr("{0} Uhr", new Date(item.at*1000).toLocaleString(locale,{dateStyle:"medium",timeStyle:"short"})) + (item.automatic?" · " + tr("automatisch gesichert"):""));
    const tools=node(row,"div");tools.className="inline";
    handle(node(tools,"button",tr("Wiederherstellen")),"click",async()=>{
      if(!await ask(tr("Alle Einstellungen auf den Stand „{0}“ zurücksetzen?",item.automatic?said(item.name):item.name),tr("Der jetzige Stand wird vorher automatisch gesichert."),tr("Zurücksetzen")))return;
      await restored(await api("/portal/copies/"+item.id+"/restore","POST"));
    });
    const link=node(tools,"a",tr("Als Datei speichern"));link.className="button";link.href="/portal/copies/"+item.id+"/file";link.download="";
    handle(node(tools,"button",tr("Löschen")),"click",async()=>{
      if(await ask(tr("Den gesicherten Stand „{0}“ löschen?",item.automatic?said(item.name):item.name),"",tr("Löschen"),true))drawCopies(await api("/portal/copies/"+item.id,"DELETE"));
    });
  }
}
async function restored({notes}){
  await loadCopies();
  byId("copyStatus").textContent=[tr("Wiederhergestellt."),...notes.map(said)].join(" ");
}
if(copyForm){
  handle(byId("tileDefault"),"click",()=>saveTiles(tiles.standard));
  handle(copyForm,"submit",async()=>{
    drawCopies(await api("/portal/copies","POST",{name:copyForm.elements.name.value}));
    copyForm.reset();
    byId("copyStatus").textContent=tr("Gesichert.");
  });
  handle(byId("copyFile"),"click",()=>byId("copyInput").click());
  byId("copyInput").onchange=async e=>{
    const [file]=e.target.files;
    e.target.value="";
    if(!file)return;
    try{
      let body;
      try{body=JSON.parse(await file.text())}catch{throw failure(tr("Das ist keine gesicherte Einstellung von Papermind, oder die Datei ist beschädigt."))}
      if(!await ask(tr("Alle Einstellungen durch den Stand aus „{0}“ ersetzen?",file.name),tr("Der jetzige Stand wird vorher automatisch gesichert."),tr("Ersetzen")))return;
      await restored(await api("/portal/copies/file","POST",body));
    }catch(err){describe(byId("notice"),err.message,err.technical)}
  };
}
async function navigate(){
  clearTimeout(scannerTimer);
  stopNetwork();
  const panels=[userForm&&"users",accessForm&&"accessView",mailForm&&"mail",scannerForm&&"scanner",aiForm&&"localAI",agentEditor&&"agents",lookForm&&"lookView",nameForm&&"nameView",languageForm&&"languageView",copyForm&&"dashboardView",copyForm&&"copiesView",blankForm&&"blankView",sizeForm&&"sizeView",serviceForm&&"serviceView","passwordView","rightsView"].filter(Boolean);
  const target=panels.includes(location.hash.slice(1))?location.hash.slice(1):"rightsView";
  for(const id of panels)byId(id).hidden=id!==target;
  byId("notice").textContent="";
  for(const link of document.querySelectorAll("aside nav a")){
    if(link.hash==="#"+target)link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  if(lookForm)resetLook();
  userForm?.reset();nameForm?.reset();languageForm?.reset();blankForm?.reset();sizeForm?.reset();mailForm?.reset();ruleEditor?.reset();byId("password").reset();
  if(blankForm)byId("blankStatus").textContent="";
  if(sizeForm)byId("sizeStatus").textContent="";
  if(target==="scanner")await loadScanner(true);
  if(target==="accessView"){byId("accessStatus").textContent="";drawAccess(await api("/portal/access"),true)}
  if(target==="agents")await loadAgents();
  else clearKey();
  if(target==="localAI")await Promise.all([loadAI(),loadAIService()]);
  if(target==="serviceView"){
    // Shown with the stored values only, so that no early click is lost.
    serviceForm.hidden=true;
    drawService(await api("/portal/scan-service"));
    serviceForm.hidden=false;
  }
  if(target==="mail")await listMail();
  if(target==="dashboardView")await loadTiles();
  if(target==="copiesView")await loadCopies();
  if(target==="rightsView")await load();
}
window.onhashchange=()=>navigate().catch(e=>describe(byId("notice"),e.message,e.technical));
window.onhashchange();
