const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('index.html','utf8');
const embedded = html.match(/id="data">([\s\S]*?)<\/script>/)[1];
const {items} = JSON.parse(embedded);
const ids = {}, groups = {};
const make = dataset => ({dataset, options: [], addEventListener(ev, fn){this[ev]=fn;},
  setAttribute(name,val){this[name]=val;}, add(option){this.options.push(option);}});
for (const [,id] of html.matchAll(/\bid="([^"]+)"/g)) ids[id] = make({});
for (const name of ['w','lang']) {
  groups['[data-'+name+']']=[...html.matchAll(new RegExp('data-'+name+'="([^"]+)"','g'))]
    .map(m=>make({[name]:m[1]}));
}
ids.data.textContent = embedded;
const document = {getElementById: name=>ids[name],querySelectorAll: q=>groups[q]};
function Option(text,value){this.text=text;this.value=value;}
vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1],{document,Option},{timeout:2000});
let schedules=0, messages=0;
for (const b of groups['[data-w]']) {
  b.click();
  const winner=b.dataset.w;
  for (const design of ['split','atomic']) {
    const cells=[...ids[design].innerHTML.matchAll(/<time>([^<]+)<\/time><span[^>]*>([^<]+)</g)];
    const slots=Object.fromEntries(cells.map(([,time,text])=>[time,text==='Libre'?null:text.split(' ')[1]]));
    const first = winner==='start';
    assert.deepEqual(slots,{
      '09:00': first || (design==='atomic' && winner==='B') ? 'A':null,
      '10:00': first ? null : winner,
      '11:00': first || (design==='atomic' && winner==='A') ? 'B':null,
    });
    schedules++;
  }
}
assert.equal(schedules,6);
for (const btn of groups['[data-lang]']) {
  btn.click();
  for (const opt of ids.pick.options) {
    ids.pick.value=opt.value;
    ids.pick.change();
    const record=items[btn.dataset.lang+opt.value];
    assert.equal(ids.quote.textContent,'«'+record.text+'»');
    for (const k of ['expected','rule','direct','screened']) {
      assert.equal(ids[k].textContent,record[k]==='REVIEW'?'Revisar':record[k]);
    }
    messages++;
  }
}
assert.equal(messages,32);
console.log('VERIFIED',schedules,'schedules and',messages,'message cards');
