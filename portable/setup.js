import {Decrypter} from "/vendor/age-encryption/dist/index.js";
import {sha256} from "@noble/hashes/sha2.js";
import {bytesToHex} from "@noble/hashes/utils.js";
const $=id=>document.getElementById(id);
let session="",cancelled=false;
function status(text,error=false){$("status").textContent=text;$("status").classList.toggle("error",error)}
function show(panel){for(const id of ["login","access","choose","restore","progress"])$(id).hidden=id!==panel}
async function post(action,body="",offset=0){
  const res=await fetch("/setup/"+action,{method:"POST",body,headers:{"X-Setup":"1","X-Session":session,"X-Offset":String(offset)}});
  if(!res.ok)throw Object.assign(new Error(String(res.status)),{detail:(await res.json().catch(()=>({}))).detail||""});
  return res.json();
}
function success({total,links}){
  show("");session="";
  status("Archiv eingerichtet · "+total.toLocaleString("de-DE")+" Dokumente. Der Dienst startet neu. Melde dich als „archiv“ an. Nach einem Import gilt dein bisheriges Archivpasswort.");
  $("links").replaceChildren(...links.map(link=>{const p=document.createElement("p"),a=document.createElement("a");a.href=a.textContent=link;p.append(a);return p}));
  setTimeout(()=>{$("open").hidden=false;$("ready").hidden=!links.length},3200);
}
$("open").onclick=()=>location.replace("/");
$("unlock").onsubmit=async e=>{
  e.preventDefault();
  try{
    const answer=await post("login",$("phrase").value),{available,networks}=answer.network;
    session=answer.session;
    $("networks").textContent=networks.length?"Das sind alle Adressen aus "+networks.join(", ")+".":"Dieser Server hat keine Adresse im eigenen Netzwerk.";
    show(available?"access":"choose");$("again").hidden=!available;status("");
  }
  catch{status("Anmeldung fehlgeschlagen. Passwort prüfen und kurz warten.",true)}
  finally{$("phrase").value=""}
};
function addDevice(){
  const row=document.createElement("div");row.className="device";
  for(const [text,limit] of [["Adresse",40],["Name (freiwillig)",60]]){
    const label=document.createElement("label"),field=document.createElement("input");
    field.maxLength=limit;field.autocomplete="off";field.spellcheck=false;
    label.append(text,field);row.append(label);
  }
  const remove=document.createElement("button");remove.type="button";remove.textContent="Entfernen";
  remove.onclick=()=>{row.remove();$("add").focus()};
  row.append(remove);$("rows").append(row);
  return row;
}
$("add").onclick=()=>addDevice().querySelector("input").focus();
$("rules").onchange=()=>{
  const own=$("rules").elements.mode.value==="devices";
  $("devices").hidden=!own;
  if(own && !$("rows").children.length)addDevice();
};
$("rules").onsubmit=async e=>{
  e.preventDefault();
  const devices=[...$("rows").children].map(row=>{
    const [address,name]=[...row.querySelectorAll("input")].map(field=>field.value.trim());
    return {address,name};
  }).filter(device=>device.address||device.name);
  const mode=$("rules").elements.mode.value;
  try{await post("access",JSON.stringify({mode,devices:mode==="devices"?devices:[]}));show("choose");status("")}
  catch(err){status(err.message==="401"?"Sitzung abgelaufen. Bitte neu laden.":err.detail||"Auswahl nicht gespeichert. Bitte noch einmal versuchen.",true)}
};
$("again").onclick=()=>{show("access");status("")};
$("empty").onclick=async()=>{
  if(!await ask("Leeres Archiv einrichten?","Der Importassistent wird damit beendet.","Einrichten"))return;
  try{success(await post("new"))}catch{status("Einrichtung fehlgeschlagen. Bitte neu laden.",true)}
};
$("import").onclick=()=>{show("restore");status("")};
$("back").onclick=()=>{$("upload").reset();method();show("choose");status("")};
function method(){
  const m=$("method").value;
  for(const [row,id,type] of [["kitRow","kit","kit"],["passRow","pass","kit"],["keyRow","identity","file"],["textRow","key","text"]]){
    $(row).hidden=m!==type;$(id).required=m===type;$(id).value="";
  }
}
$("method").onchange=method;method();
const decoder=new TextDecoder();
function require(ok){if(!ok)throw new Error("invalid")}
async function read(id,limit=512000){
  const file=$(id).files[0];require(file && file.size<=limit);
  return new Uint8Array(await file.arrayBuffer());
}
async function identities(){
  const m=$("method").value;
  if(m==="text")return [$("key").value.trim()];
  if(m==="file")return decoder.decode(await read("identity")).split(/\r?\n/).map(x=>x.trim()).filter(x=>x.startsWith("AGE-SECRET-KEY-"));
  const kit=new Decrypter();kit.addPassphrase($("pass").value);
  const bytes=await kit.decrypt(await read("kit")),files=new Map();
  try{
    for(let i=0;i+512<=bytes.length && bytes[i];){
      const field=(start,n)=>decoder.decode(bytes.subarray(i+start,i+start+n)).split("\0")[0];
      const name=field(0,100),len=parseInt(field(124,12),8);
      require(len>0 && i+512+len<=bytes.length && !files.has(name));
      files.set(name,bytes.subarray(i+512,i+512+len));i+=512+Math.ceil(len/512)*512;
    }
    const manifest=JSON.parse(decoder.decode(files.get("manifest.json")));
    require(manifest.format===1);
    return ["archive.agekey","legacy.agekey"].filter(n=>files.has(n)).map(n=>{
      require(bytesToHex(sha256(files.get(n)))===manifest.sha256[n]);
      return decoder.decode(files.get(n)).split(/\r?\n/).find(x=>x.startsWith("AGE-SECRET-KEY-"));
    });
  }finally{bytes.fill(0)}
}
$("stop").onclick=()=>{cancelled=true;status("Übertragung wird beendet …")};
$("upload").onsubmit=async e=>{
  e.preventDefault();cancelled=false;show("progress");$("bar").removeAttribute("value");$("stop").hidden=false;
  let started=false,phase="Schlüssel, Paket oder Passwort prüfen.";
  try{
    status("Schlüssel wird lokal geprüft …");
    await new Promise(resolve=>setTimeout(resolve,80));
    const file=$("backup").files[0],proof=$("proof").files.length?decoder.decode(await read("proof",4096)).trim().split(/\s/)[0]:null;
    const dec=new Decrypter(),keys=await identities();require(keys.length);
    for(const key of keys)dec.addIdentity(key);
    keys.length=0;method();
    const hash=sha256.create();
    const plain=await dec.decrypt(file.stream().pipeThrough(new TransformStream({transform(chunk,c){hash.update(chunk);c.enqueue(chunk)}})));
    const size=plain.size(file.size);require(!cancelled);
    phase="Übertragung fehlgeschlagen. Datei, Schlüssel und Verbindung prüfen.";
    await post("begin",String(size));started=true;
    const reader=plain.getReader(),buffer=new Uint8Array(4*1024*1024);
    let used=0,offset=0;
    async function send(){
      require(!cancelled);await post("chunk",buffer.subarray(0,used),offset);
      offset+=used;used=0;$("bar").value=offset/size;
      status("Lokal entschlüsselt und übertragen · "+Math.floor(offset/size*100)+" %");
    }
    try{
      while(!cancelled){
        const {value,done}=await reader.read();if(done)break;
        for(let i=0;i<value.length;){
          const n=Math.min(value.length-i,buffer.length-used);buffer.set(value.subarray(i,i+n),used);used+=n;i+=n;
          if(used===buffer.length)await send();
        }
      }
      if(used)await send();require(!cancelled && offset===size);
    }finally{await reader.cancel().catch(()=>{});buffer.fill(0)}
    phase="Prüfsumme der Sicherung stimmt nicht überein.";
    if(proof)require(bytesToHex(hash.digest())===proof.toLowerCase());
    phase="Archivprüfung fehlgeschlagen. Sicherung und Version prüfen.";
    $("stop").hidden=true;status("Datenbank und alle Dateiprüfsummen werden geprüft …");
    success(await post("finish"));
  }catch(err){
    if(started)await post("cancel").catch(()=>{});
    show("restore");
    status(cancelled?"Abgebrochen.":err.message==="507"?"Zu wenig Speicherplatz.":err.message==="401"?"Sitzung abgelaufen. Bitte neu laden.":phase,true);
  }finally{method()}
};
status("");
