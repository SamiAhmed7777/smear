// UI state regression controls, no browser renderer or native compiler claimed.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
class Element {
  constructor(){this.value="";this.children=[];this.disabled=false;this.dataset={};this.attrs={};}
  append(...xs){this.children.push(...xs);}
  replaceChildren(...xs){this.children=xs;}
  setAttribute(k,v){this.attrs[k]=v;}
  focus(){}
}
const elements=new Map();
const get=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
const document={getElementById:get,querySelector:()=>({content:"test"}),querySelectorAll:()=>[],createElement:()=>new Element()};
const context=vm.createContext({document,window:{addEventListener(){},confirm(){return true;}},crypto:{randomUUID(){return "abc";}},console});
let source=fs.readFileSync(new URL("./studio.js",import.meta.url),"utf8");
source=source.slice(0,source.lastIndexOf("\nrun(async()=>{")); // exclude only the startup network read
vm.runInContext(source,context);
vm.runInContext(`
site={schema:1,title:"Saved",description:"",theme:"paper",pages:[{slug:"welcome",title:"Welcome",status:"draft",revision:3,blocks:[]}]};
published={...site,pages:[{...site.pages[0],status:"published",revision:2}]};
draft=clone(site.pages[0]);expected=3;dirty=false;controls();showPages();
`,context);
assert.equal(get("unpublish").disabled,false);
assert.equal(get("publish").disabled,false);
assert.match(get("pages").children[0].children[0].textContent,/public copy retained/);
vm.runInContext('published.pages=[];controls();',context);
assert.equal(get("unpublish").disabled,true);
get("siteTitle").value="Pending title";
get("siteTitle").oninput();
vm.runInContext('setSite({...site,title:"Server title"});',context);
assert.equal(get("siteTitle").value,"Pending title");
vm.runInContext('setSite({...site,title:"Reloaded"},true,true);',context);
assert.equal(get("siteTitle").value,"Reloaded");
console.log("PASS: unpublish prior public copy and preserve unsaved settings");
