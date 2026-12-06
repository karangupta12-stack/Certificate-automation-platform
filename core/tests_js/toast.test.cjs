const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
let now = 0, serial = 0;
const timers = new Map();
class Element {
  constructor() { this.children = []; this.dataset = {}; this.events = {}; this.style = {}; this.textContent = ''; this.attributes = {}; this.classes = new Set(); this.classList = {add: x => this.classes.add(x)}; }
  append(...nodes) { nodes.forEach(n => { n.parent = this; this.children.push(n); }); }
  appendChild(node) { this.append(node); }
  setAttribute(k,v) { this.attributes[k] = v; }
  addEventListener(k, fn) { this.events[k] = fn; }
  contains(node) { return this.children.includes(node); }
  querySelector() { return this.children.find(n => n.className === 'mf-toast-message'); }
  remove() { this.parent.children = this.parent.children.filter(n => n !== this); }
}
const stack = new Element();
const document = {readyState:'loading', addEventListener(){}, createElement:()=>new Element(), getElementById:()=>stack, querySelectorAll:()=>stack.children.filter(n=>!n.classes.has('is-leaving'))};
const context = {document, window:{}, performance:{now:()=>now}, setTimeout(fn,ms){const id=++serial;timers.set(id,{fn,ms});return id;}, clearTimeout(id){timers.delete(id);}};
const template = fs.readFileSync('core/templates/partials/toast.html','utf8');
vm.runInNewContext(template.match(/<script>([\s\S]*?)<\/script>/)[1], context);
const dismiss = context.window.showToast('<img onerror=alert(1)>', 'error');
const toast=stack.children[0];
assert.equal(toast.querySelector().textContent,'<img onerror=alert(1)>');
assert.equal(toast.attributes.role,'alert');
assert.equal([...timers.values()][0].ms,4500);
now=1000; toast.events.mouseenter(); assert.equal(timers.size,0);
now=9000; toast.events.mouseleave(); assert.equal([...timers.values()][0].ms,3500);
context.window.showToast('<img onerror=alert(1)>','error'); assert.equal(stack.children.length,1);
dismiss(); assert.ok(toast.classes.has('is-leaving'));
[...timers.values()].at(-1).fn(); assert.equal(stack.children.length,0);
context.window.showToast('Saved','success');
const automatic=[...timers.values()].at(-1); assert.equal(automatic.ms,4500);automatic.fn();
assert.ok(stack.children[0].classes.has('is-leaving'));
const pending = context.window.showToast('Testing SMTP connection...', 'info');
pending(true);
assert.equal(stack.children.some(n => n.querySelector().textContent === 'Testing SMTP connection...'), false);
context.window.showToast('Connected', 'success');
assert.equal(stack.children.some(n => n.querySelector().textContent === 'Testing SMTP connection...'), false);
console.log('Toast JS checks passed: safe text, variants, deduplication, timing, hover pause, manual and automatic dismissal.');
