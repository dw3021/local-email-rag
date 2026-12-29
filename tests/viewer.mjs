// Lightweight UI logic test with a fake DOM. No browser, network or npm install.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const html = readFileSync(new URL("../app/index.html", import.meta.url), "utf8");
class Element {
  children = [];
  set textContent(value) { this.children = [value]; }
  get textContent() { return this.children.map(x => x.textContent ?? x).join(""); }
  replaceChildren() { this.children = []; }
  append(...nodes) { this.children.push(...nodes); }
  setAttribute() {}
  reset() {}
  scrollIntoView() {}
}
const dom = Object.fromEntries([...html.matchAll(/id="(\w+)"/g)].map(m => [m[1],new Element()]));
const sources = [1,2].map(n => ({file:"doc"+n, url:"/sources/"+n, excerpt:"budget", location:"Page 1"}));
let delayed;
vm.runInNewContext(html.split("<script>")[1].split("</script>")[0], {
  URL,
  document: {getElementById: id => dom[id], createElement: () => new Element()},
  window: {addEventListener() {}},
  FormData: class extends Map {constructor(){super();}},
  fetch: async (path, options) => {
    if (path !== "/login") assert.equal(options.headers.Authorization,"Bearer test");
    if (path === "/sources/2") await new Promise(resolve => { delayed = resolve; });
    return {ok:true, json:async () => ({
      "/login":{access_token:"test"},
      "/query":{answer:"See [1] and [2]", sources},
      "/sources/1":{title:"PDF",text:"The budget changed",parent:"/sources/3",
                    gmail_url:"https://mail.google.com/mail/u/?authuser=example#all/test"},
      "/sources/2":{title:"private",text:"late response"},
      "/sources/3":{title:"Mail",text:"See attachment"},
      "/sources/4":{title:"Drive",text:"Rehearsal",drive_url:"https://drive.google.com/open?id=notes"}
    })[path]};
  }
});
const event = {preventDefault() {}};
await dom.login.onsubmit(event);
await dom.query.onsubmit(event);
assert.equal(dom.links.children.length, 2);
await dom.links.children[0].onclick();
assert.equal(dom.evidence.children[2].textContent, "budget");
assert.equal(dom.parent.children[2].rel, "noopener noreferrer");
assert.match(dom.parent.children[2].href, /#all\/test$/);
await dom.parent.children[0].onclick();
assert.match(dom.evidence.textContent,/See attachment/);
assert.equal(dom.links.children.length, 2);
sources.push({file:"Notes",url:"/sources/4",provider:"drive",location:"Document"});
await dom.query.onsubmit(event);
assert.match(dom.links.children[2].textContent, /Drive/);
await dom.links.children[2].onclick();
assert.equal(dom.parent.children[0].href, "https://drive.google.com/open?id=notes");
assert.equal(dom.parent.children[0].rel, "noopener noreferrer");
const pending = dom.links.children[1].onclick();
dom.logout.onclick();
delayed();
await pending;
assert.equal(dom.links.children.length, 0);
assert.equal(dom.evidence.textContent, "");
console.log("PASS: citation highlight, parent navigation, preserved links, logout race");
