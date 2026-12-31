"""Accessible control names describe purpose, never options or edited contents."""
from pathlib import Path
import unittest
from scripts.node_fixture import run_node

SOURCE = (Path(__file__).resolve().parents[1] / 'static' / 'interaction-contract.js').read_text()
CONTROL = SOURCE[SOURCE.index('  function enhanceControl('):SOURCE.index('  function scan(')]

SETUP = r"""
const assert = require('node:assert/strict');
const FORM_CONTROLS = 'input:not([type="hidden"]), select, textarea';
class HTMLElement {
  constructor(tag, text='', children=[], attrs={}) {
    this.tagName=tag.toUpperCase();this.ownText=text;this.children=children;
    this.attrs={...attrs};this.id=attrs.id||'';
    for(const child of children)child.parentElement=this;
  }
  get textContent(){return this.ownText+this.children.map(c=>c.textContent).join('')}
  hasAttribute(k){return Object.hasOwn(this.attrs,k)}
  getAttribute(k){return this.attrs[k]??null}
  setAttribute(k,v){this.attrs[k]=v}
  closest(selector){for(let n=this;n;n=n.parentElement)if(n.tagName===selector.toUpperCase())return n;return null}
  cloneNode(){return new HTMLElement(this.tagName,this.ownText,this.children.map(c=>c.cloneNode(true)),this.attrs)}
  matches(selector){return selector.split(',').some(s=>{
    s=s.trim();if(s==='[aria-hidden="true"]')return this.attrs['aria-hidden']==='true';
    return this.tagName===s.split(':')[0].toUpperCase();
  })}
  querySelectorAll(selector){let result=[];for(const c of this.children){if(c.matches(selector))result.push(c);result.push(...c.querySelectorAll(selector))}return result}
  remove(){if(this.parentElement)this.parentElement.children=this.parentElement.children.filter(c=>c!==this)}
}
const el=(tag,text='',children=[],attrs={})=>new HTMLElement(tag,text,children,attrs);
let explicitLabel=null;
const document={querySelector(){return explicitLabel}};
const CSS={escape:value=>value};
"""


class ControlNameTests(unittest.TestCase):
    def run_js(self, code):
        result = run_node(['node', '-e', SETUP + CONTROL + '\n' + code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr[-4000:])

    def test_wrapped_select_excludes_choices_and_current_default_without_mutating_dom(self):
        self.run_js(r"""
const select=el('select','',[el('option','Default'),el('option','model-a'),el('option','model-b')]);
const title=el('span','Judge model (accuracy pool)',[el('small','default · model-a')]);
const label=el('label','',[title,select]);
const original=label.textContent;
enhanceControl(select);
assert.equal(select.getAttribute('aria-label'),'Judge model (accuracy pool)');
assert.equal(label.textContent,original);assert.equal(select.children.length,3);
assert.equal(select.parentElement,label);
""")

    def test_textarea_contents_and_decorative_text_do_not_become_its_name(self):
        self.run_js(r"""
const area=el('textarea','Edited operator content');
const label=el('label','System prompt',[el('span','Decorative note',[],{'aria-hidden':'true'}),area]);
enhanceControl(area);assert.equal(area.getAttribute('aria-label'),'System prompt');
assert.equal(area.textContent,'Edited operator content');assert.equal(label.children.length,2);
""")

    def test_existing_author_names_and_small_only_labels_remain_usable(self):
        self.run_js(r"""
for(const attrs of [{'aria-label':'Chosen purpose'},{'aria-labelledby':'visible-title'}]){
 const control=el('input','',[],attrs);enhanceControl(control);assert.deepEqual(control.attrs,attrs);
}
const input=el('input');el('label','',[el('small','Operator note'),input]);
enhanceControl(input);assert.equal(input.getAttribute('aria-label'),'Operator note');
""")

    def test_explicit_sibling_and_fallback_names_do_not_include_control_values(self):
        self.run_js(r"""
explicitLabel=el('label','Route preference',[el('select','irrelevant choices'),el('small','Extra explanation')]);
const explicit=el('select','',[],{id:'route'});enhanceControl(explicit);
assert.equal(explicit.getAttribute('aria-label'),'Route preference');
explicitLabel=null;
const sibling=el('textarea','Operator data');el('div','',[el('label','Task',[el('small','Optional')]),sibling]);
enhanceControl(sibling);assert.equal(sibling.getAttribute('aria-label'),'Task');
const fallback=el('input','',[],{id:'target-model'});enhanceControl(fallback);
assert.equal(fallback.getAttribute('aria-label'),'target model');
""")
