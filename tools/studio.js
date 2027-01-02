"use strict";
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="smear-token"]').content;
const kinds = ["heading", "paragraph", "video", "beep-feed"];
const beepGrant = {id:"beep-feed",version:"0.1.0",capability:"render-inline-public-snapshot"};
const beepEnabled = () => (site?.plugins || []).some(g => g.id === beepGrant.id && g.version === beepGrant.version && g.capability === beepGrant.capability);
let site = null, published = null, projectRevision = 0, durable = false, draft = null, expected = 0, dirty = false, busy = false;
let projectDirty = false, settingsDirty = false, dragging = null;
let heritageCheckpoint = null, heritageLatest = null, heritageCheckedId = null;
const clone = x => JSON.parse(JSON.stringify(x));
const hasPublicPage = slug => !!published?.pages?.some(p => p.slug === slug);
const pageLabel = p => p.status === "published" ? "Published" : hasPublicPage(p.slug) ? "Draft · public copy retained" : "Draft";
const say = message => { $("status").textContent = message; };
const element = (tag, text, cls) => {
  const x = document.createElement(tag);
  if (text !== undefined) x.textContent = text;
  if (cls) x.className = cls;
  return x;
};
const button = (label, fn, title) => {
  const x = element("button", label);
  x.type = "button"; x.onclick = fn;
  if (title) x.setAttribute("aria-label", title);
  return x;
};
async function core(req, zip = false) {
  const project = req.action !== "compile";
  const route = zip ? "/api/export" : project ? "/api/project" : "/api/core";
  if(project || zip) req={...req,project_revision:projectRevision};
  const res = await fetch(route, {
    method: "POST", headers: {"Content-Type": "application/json", "X-Smear-Token": token},
    body: JSON.stringify(req)
  });
  if (!res.ok) throw new Error((await res.json()).error || "Request failed");
  if(zip)return res.blob();
  const r=await res.json();
  if(project){projectRevision=r.project_revision;published=r.published;durable=r.persistent===true;$("storageMode").textContent=durable?"Saved locally":"Temporary session";}
  return r;
}

async function run(fn) {
  if (busy) return;
  busy = true; controls();
  try { await fn(); } catch (e) { say(e instanceof Error ? e.message : "Action failed"); }
  finally { busy = false; controls(); }
}
function controls() {
  for (const el of document.querySelectorAll("button,input,textarea,select")) el.disabled = busy;
  $("saveProject").disabled = busy || !site;
  $("export").disabled = busy || !site;
  $("apply").disabled = busy || !site;
  $("publishSite").disabled = busy || !site;
  $("addPage").disabled = busy || !site;
  $("saveDraft").disabled = busy || !draft;
  $("publish").disabled = busy || !draft || expected === 0 || dirty || draft.status === "published";
  $("unpublish").disabled = busy || !draft || expected === 0 || dirty || !hasPublicPage(draft.slug);
  $("render").disabled = busy || !site;
  for (const el of document.querySelectorAll(".palette button")) el.disabled = busy || !draft || (el.dataset.kind === "beep-feed" && !beepEnabled());
  $("slug").readOnly = expected > 0;
  $("makeBackup").disabled = busy || !site || (heritageCheckpoint !== null && heritageCheckedId !== $("heritageId").value);
  $("inspectHeritage").disabled = busy || heritageCheckpoint === null;
  $("restoreBackup").disabled = busy || heritageCheckpoint === null || !heritageLatest || heritageCheckedId !== $("heritageId").value;
}
function canDiscard(all = false) {
  return !(dirty || (all && (projectDirty || settingsDirty))) || window.confirm("Discard unsaved changes?");
}
function canReplace() {
  return !site || window.confirm("Replace the current project? Save a portable project backup first if needed.");
}
function markDirty() { dirty = true; controls(); $("pageStatus").textContent = "Unsaved edits"; }
function setSite(s, changed = true, resetSettings = false) {
  if (!s || s.schema !== 1 || !Array.isArray(s.pages)) throw new Error("Compiler did not return a site");
  site = s; projectDirty = changed;
  if(!settingsDirty || resetSettings){
    $("siteTitle").value = s.title; $("description").value = s.description;
    $("theme").value = s.theme || "paper";
    $("beepEnabled").checked = beepEnabled();
    settingsDirty=false;
  }
  showPages(); controls();
}
function showPages() {
  $("pages").replaceChildren();
  if (!site) return;
  for (const p of site.pages) {
    const el = button(p.title + " • " + pageLabel(p), () => {
      if (!canDiscard()) return;
      select(p.slug);
    });
    el.className = "page"; el.setAttribute("aria-current", String(draft?.slug === p.slug && expected > 0));
    const li = element("div"); li.setAttribute("role", "listitem"); li.append(el);
    $("pages").append(li);
  }
}
function select(slug) {
  const p = site?.pages.find(x => x.slug === slug);
  draft = p ? clone(p) : null; expected = p?.revision ?? 0; dirty = false;
  showEditor(); showPages();
}
function showEditor(focus = false) {
  $("canvas").hidden = !draft; $("empty").hidden = !!draft;
  $("pageStatus").textContent = draft ? (dirty ? "Unsaved edits" : pageLabel(draft) + " · revision " + expected) : "No page selected";
  if (draft) {
    $("pageTitle").value = draft.title; $("slug").value = draft.slug;
    renderBlocks();
    if (focus) $("pageTitle").focus();
  }
  controls();
}
function newPage() {
  if (!site || !canDiscard()) return;
  let n = 1; while (site.pages.some(p => p.slug === "page-" + n)) n++;
  draft = {slug:"page-" + n,title:"New page",status:"draft",revision:1,blocks:[]};
  expected = 0; dirty = true; showEditor(true); showPages();
}
function addBlock(kind, at = draft?.blocks.length ?? 0) {
  if (busy || !draft || !kinds.includes(kind) || (kind === "beep-feed" && !beepEnabled()) || draft.blocks.length >= 128) return;
  const defaults = {heading:"New heading",paragraph:"Write your text here.",video:"", "beep-feed":JSON.stringify({schema:1,title:"Beep public feed",entries:[]},null,2)};
  draft.blocks.splice(at,0,{id:"b-"+crypto.randomUUID(),kind,text:defaults[kind]}); markDirty(); renderBlocks();
  $("blocks").children[at]?.querySelector("textarea")?.focus();
}
function moveBlock(from,to) {
  if (!draft || !Number.isInteger(from) || from<0 || from>=draft.blocks.length || !Number.isInteger(to) || to<0 || to>draft.blocks.length) return;
  const [b]=draft.blocks.splice(from,1);
  if (to>from) to--;
  draft.blocks.splice(to,0,b); markDirty(); renderBlocks();
  $("blocks").children[to]?.querySelector("textarea")?.focus();
}
function dropAt(ev, to) {
  ev.preventDefault();
  if (busy || !dragging) return;
  if (dragging.kind) addBlock(dragging.kind,to); else moveBlock(dragging.index,to);
  dragging = null;
}
function dropTarget(el, to) {
  el.ondragover = ev => { if (dragging) { ev.preventDefault(); el.classList.add("over"); } };
  el.ondragleave = () => el.classList.remove("over");
  el.ondrop = ev => { el.classList.remove("over"); dropAt(ev,to); };
}
function renderBlocks() {
  $("blocks").replaceChildren();
  if (!draft) return;
  draft.blocks.forEach((b,i) => {
    const card=element("section",undefined,"block");
    const header=element("div",undefined,"blockHead");
    const handle=element("span","↕ "+b.kind); handle.draggable=true;
    handle.ondragstart=ev=>{dragging={index:i};ev.dataTransfer.setData("text/plain","smear-block");};
    handle.ondragend=()=>{dragging=null;};
    const actions=element("div",undefined,"actions");
    actions.append(button("↑",()=>moveBlock(i,Math.max(0,i-1)),"Move block "+(i+1)+" up"),
      button("↓",()=>moveBlock(i,Math.min(draft.blocks.length,i+2)),"Move block "+(i+1)+" down"),
      button("Remove",()=>{draft.blocks.splice(i,1);markDirty();renderBlocks();$("drop").focus();},"Remove block "+(i+1)));
    header.append(handle,actions);card.append(header);
    const input=element("textarea");input.rows=b.kind==="beep-feed"?8:b.kind==="paragraph"?4:2;input.value=b.text;
    input.setAttribute("aria-label",b.kind+" block "+(i+1));
    input.placeholder=b.kind==="video"?"YouTube video URL or ID":b.kind==="beep-feed"?"Paste a public snapshot JSON (schema 1, title, entries: author, date, message)":"Enter text";
    input.oninput=()=>{b.text=input.value;markDirty();};
    if(b.kind==="beep-feed") card.append(element("p","Public messages only. This snapshot is static and does not connect to a Beep account."));
    card.append(input);dropTarget(card,i);$("blocks").append(card);
  });
  dropTarget($("drop"),draft.blocks.length); controls();
}
for(const el of document.querySelectorAll("[data-kind]")){
  el.onclick=()=>addBlock(el.dataset.kind);
  el.ondragstart=ev=>{dragging={kind:el.dataset.kind};ev.dataTransfer.setData("text/plain","smear-palette");};
  el.ondragend=()=>{dragging=null;};
}
$("pageTitle").oninput=()=>{draft.title=$("pageTitle").value;markDirty();};
$("slug").oninput=()=>{if(expected===0){draft.slug=$("slug").value;markDirty();}};
$("new").onclick=()=>run(async()=>{
  if(!canReplace())return;
  const r=await core({action:"new",title:"My website",description:""});
  setSite(r.site,true,true);select(null);newPage();say("New site. Add blocks, save a draft, then publish.");
});
$("addPage").onclick=newPage;
$("apply").onclick=()=>run(async()=>{
  const r=await core({action:"settings",title:$("siteTitle").value,description:$("description").value,theme:$("theme").value,plugins:$("beepEnabled").checked?[beepGrant]:[]});
  settingsDirty=false;setSite(r.site);say("Working style and plugins saved. Refresh preview to see them; public output is unchanged.");
});
$("publishSite").onclick=()=>run(async()=>{
  if(settingsDirty)throw new Error("Save site settings first.");
  if(!window.confirm("Publish the saved site name, description and style?"))return;
  const r=await core({action:"publish_site"});setSite(r.site);say("Site settings published. Published pages are retained.");
});
$("reload").onclick=()=>run(async()=>{
  if(!canDiscard(true))return;
  const r=await core({action:"snapshot"});
  if(!r.site){say("No shared project open.");return;}
  const slug=draft?.slug;setSite(r.site,true,true);select(slug||r.site.pages[0]?.slug);say("Latest shared project loaded.");
});
$("saveDraft").onclick=()=>run(async()=>{
  if(!draft)return;
  if(expected===0&&site.pages.some(p=>p.slug===draft.slug))throw new Error("That page slug is already in use.");
  const r=await core({action:"save",site,page:draft,expected});
  const slug=draft.slug;setSite(r.site);select(slug);say(durable?"Draft saved to the private project database.":"Draft saved in memory; save a project file before closing.");
});
async function togglePublish(action) {
  if(!draft||dirty||expected===0)throw new Error("Save the draft first.");
  const r=await core({action,site,slug:draft.slug,expected});
  const slug=draft.slug;setSite(r.site);select(slug);
  say(action==="publish"?"Page marked published. Export to create the static website.":"Page unpublished; future exports exclude it.");
}
$("publish").onclick=()=>run(()=>togglePublish("publish"));
$("unpublish").onclick=()=>run(()=>togglePublish("unpublish"));
function download(blob, name) {
  const url=URL.createObjectURL(blob),a=element("a");a.href=url;a.download=name;
  document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),3000);
}
$("saveProject").onclick=()=>run(async()=>{
  if(dirty||settingsDirty)throw new Error("Save the page draft and site settings first.");
  const snap=await core({action:"save_file"});
  download(new Blob([JSON.stringify({format:"smear-studio-1",working:snap.site,published:snap.published})+"\n"],{type:"application/json"}),"smear-project.json");
  projectDirty=false;say("Project file downloaded. It contains editable drafts; keep it private.");
});
$("openButton").onclick=()=>$("open").click();
$("open").onchange=()=>run(async()=>{
  const file=$("open").files[0];$("open").value="";
  if(!file||!canReplace())return;
  if(file.size>24*1024*1024)throw new Error("Project file is too large.");
  const data=JSON.parse(await file.text());
  const r=await core({action:"open",document:data});setSite(r.site,false,true);select(r.site.pages[0]?.slug);say("Project opened and validated.");
});
$("export").onclick=()=>run(async()=>{
  if(dirty)throw new Error("Save the current draft before exporting.");
  const blob=await core({action:"compile"},true);
  download(blob,"smear-website.zip");say("Static website downloaded from the last explicit publication.");
});
$("render").onclick=()=>run(async()=>{
  const p=clone(site);let file="index.html";
  if(draft){
    const specimen={...clone(draft),status:"published",revision:Math.max(1,expected)};
    if(expected===0&&p.pages.some(x=>x.slug===specimen.slug))throw new Error("Duplicate page slug.");
    p.pages=p.pages.filter(x=>x.slug!==specimen.slug);p.pages.push(specimen);file=specimen.slug+".html";
  }
  const r=await core({action:"compile",site:p});
  const f=r.artifacts.find(x=>x.path===file);
  if(!f)throw new Error("Preview file was not generated.");
  const policy='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:; base-uri \'none\'; form-action \'none\'">';
  $("preview").srcdoc=f.content.replace("<head>","<head>"+policy);
  say("Native preview generated. Unsaved edits are visible only here.");
});
async function heritage(req){
  const response=await fetch("/api/heritage",{method:"POST",headers:{"Content-Type":"application/json","X-Smear-Token":token},body:JSON.stringify(req)});
  if(!response.ok)throw new Error((await response.json()).error||"Heritage request failed");
  return response.json();
}
function heritageId(){return $("heritageId").value;}
function resetHeritageCheck(){
  heritageLatest=null;heritageCheckedId=null;
  $("heritageInfo").textContent=heritageCheckpoint===null?"No archive loaded. A backup creates version 1.":"Archive loaded. Check the selected project ID before saving or restoring.";
  controls();
}
$("heritageId").oninput=resetHeritageCheck;
$("chooseHeritage").onclick=()=>$("heritageFile").click();
$("heritageFile").onchange=()=>run(async()=>{
  const file=$("heritageFile").files[0];$("heritageFile").value="";
  if(!file)return;
  if(file.size>2*1024*1024)throw new Error("Heritage checkpoint exceeds this adapter's 2 MiB limit.");
  const raw=await file.text();JSON.parse(raw);
  heritageCheckpoint=raw;resetHeritageCheck();say("Archive loaded privately in this browser. Check project ID.");
});
$("inspectHeritage").onclick=()=>run(async()=>{
  const id=heritageId();
  const r=await heritage({action:"inspect-project-backup",project_id:id,checkpoint:heritageCheckpoint});
  heritageLatest=r.record||null;heritageCheckedId=id;
  $("heritageInfo").textContent=heritageLatest?"Latest version "+heritageLatest.version:"No existing record for this project ID.";
  if(heritageLatest)$("heritageVersion").value=heritageLatest.version;
  say("Heritage archive verified by the native backup adapter.");
});
$("makeBackup").onclick=()=>run(async()=>{
  if(dirty||settingsDirty)throw new Error("Save draft and site settings first.");
  const id=heritageId();
  if(heritageCheckpoint!==null&&heritageCheckedId!==id)throw new Error("Check the archive and project ID first.");
  if(heritageCheckpoint!==null&&!window.confirm("This downloads the entire selected vault, including other applications’ existing records, unencrypted. Continue?"))return;
  const r=await heritage({action:"backup-project",project_id:id,checkpoint:heritageCheckpoint,expected:heritageLatest?.version??0,project_revision:projectRevision});
  if(typeof r.checkpoint!=="string"||!r.record)throw new Error("Backup did not return a checkpoint.");
  heritageCheckpoint=r.checkpoint;heritageLatest=r.record;heritageCheckedId=id;
  $("heritageVersion").value=r.record.version;
  $("heritageInfo").textContent="Latest version "+r.record.version;
  download(new Blob([r.checkpoint],{type:"application/json"}),"smear-heritage.json");
  say("Heritage backup downloaded unencrypted. Keep the entire archive private.");
});
$("restoreBackup").onclick=()=>run(async()=>{
  if(!canReplace())return;
  const id=heritageId(),version=Number($("heritageVersion").value);
  if(!Number.isSafeInteger(version)||version<1||version>heritageLatest.version)throw new Error("Select a valid backup version.");
  const r=await heritage({action:"restore-project",project_id:id,checkpoint:heritageCheckpoint,version});
  if(!r.project)throw new Error("Backup restore did not return a project.");
  const loaded=await core({action:"open",document:r.project});
  setSite(loaded.site,false,true);select(loaded.site.pages[0]?.slug);
  say("Restored to local Studio only. No website was deployed.");
});
$("mobile").onclick=()=>$("preview").classList.add("mobile");
$("desktop").onclick=()=>$("preview").classList.remove("mobile");
window.addEventListener("beforeunload",ev=>{if(dirty||(!durable&&projectDirty)||settingsDirty){ev.preventDefault();ev.returnValue="";}});
for(const id of ["siteTitle","description","theme","beepEnabled"]){$(id).oninput=()=>{settingsDirty=true;};}
controls();

run(async()=>{
  const r=await core({action:"snapshot"});
  if(r.site){setSite(r.site,false);select(r.site.pages[0]?.slug);say("Shared project loaded.");}
});
