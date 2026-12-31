"""Exercise popup layout with pointer, keyboard, viewport and storage fixtures."""
from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / 'static/consul-window.js').read_text()


@unittest.skipUnless(shutil.which('node'), 'Node is required for UI fixtures')
class ConsulWindowUITests(unittest.TestCase):
    def fixture(self, scenario, saved='null', blocked=False):
        program = r'''
const assert = require('node:assert/strict');
class Element {
  constructor() { this.style={}; this.dataset={}; this.attrs={}; this.events={}; this.children=[]; this.hidden=false; this.classes=new Set(); this.classList={add:(...names)=>names.forEach(n=>this.classes.add(n)),remove:(...names)=>names.forEach(n=>this.classes.delete(n)),toggle:(name,on)=>on?this.classes.add(name):this.classes.delete(name)}; }
  setAttribute(k,v){this.attrs[k]=v;} append(...nodes){this.children.push(...nodes);} appendChild(node){this.append(node);} prepend(node){this.children.unshift(node);}
  addEventListener(type,fn){(this.events[type] ||= []).push(fn);}
  emit(type,args={}){for(const fn of this.events[type]||[])fn({preventDefault(){},stopPropagation(){},...args});}
  focus(){document.activeElement=this;} contains(node){return node===this||this.children.some(child=>child.contains(node));}
  setPointerCapture(id){this.pointer=id;} hasPointerCapture(id){return this.pointer===id;} releasePointerCapture(id){this.pointer=null;this.emit('lostpointercapture',{pointerId:id});}
  querySelectorAll(selector){return this.children.filter(n=>n.dataset.desktopLayout!==undefined);}
  querySelector(selector){return this.children.find(n=>!n.disabled);}
  getBoundingClientRect(){return {left:Number.parseFloat(this.style.left||100)*scale,top:Number.parseFloat(this.style.top||120)*scale,width:Number.parseFloat(this.style.width||600)*scale,height:Number.parseFloat(this.style.height||400)*scale};}
}
let scale=1.1, stored=SAVED, blocked=BLOCKED;
const writes=[];
const localStorage={getItem(){if(blocked)throw Error('blocked');return stored;},setItem(key,value){if(blocked)throw Error('blocked');stored=value;writes.push(value);},removeItem(){if(blocked)throw Error('blocked');stored=null;}};
const document={createElement(){return new Element();},activeElement:null};
const window=new Element();window.innerWidth=1400;window.innerHeight=1000;
const view=new Element();Object.assign(view,{width:1400,height:1000,offsetLeft:0,offsetTop:0});window.visualViewport=view;
const root=new Element(),bar=new Element(),panel=new Element();root.id='popup';root.currentCSSZoom=scale;
const getComputedStyle=node=>({zoom:node===root?String(scale):'1'});
root.append(bar,panel);let docked=0;
'''.replace('SAVED', saved).replace('BLOCKED', str(blocked).lower())
        program += SOURCE
        program += r'''
const controller=window.LibertariumConsulWindow.attach({root,bar,panel,onDock(){docked++;controller.setOpen(false);}});
const move=bar.children[0],controls=root.children[2],resize=root.children[3];
const button=label=>controls.children.find(n=>n.textContent===label);
const box=()=>root.getBoundingClientRect();
const close=(a,b)=>assert(Math.abs(a-b)<.01,`${a} != ${b}`);
controller.setOpen(true);
'''
        result = run_node(['node', '-e', program + scenario], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_pointer_drag_and_cancel_restore_geometry_without_saving_cancelled_state(self):
        self.fixture(r'''
const initial=box();move.emit('pointerdown',{pointerId:3,isPrimary:true,button:0,clientX:120,clientY:140});
move.emit('pointermove',{pointerId:99,clientX:900,clientY:900});close(box().left,initial.left);
move.emit('pointermove',{pointerId:3,clientX:186,clientY:184});close(box().left,initial.left+66);close(box().top,initial.top+44);
move.emit('pointercancel',{pointerId:3});close(box().left,initial.left);close(box().top,initial.top);assert.equal(writes.length,0);assert.equal(move.pointer,null);
move.emit('pointermove',{pointerId:3,clientX:500,clientY:500});close(box().left,initial.left);
''')

    def test_capture_loss_finishes_once_and_ignores_later_movement(self):
        self.fixture(r'''
resize.emit('pointerdown',{pointerId:4,isPrimary:true,button:0,clientX:750,clientY:580});
resize.emit('pointermove',{pointerId:4,clientX:640,clientY:536});close(box().width,550);close(box().height,396);
resize.releasePointerCapture(4);assert.equal(writes.length,1);const last=box();
resize.emit('pointermove',{pointerId:4,clientX:100,clientY:100});assert.deepEqual(box(),last);
resize.emit('pointerup',{pointerId:4});assert.equal(writes.length,1);
''')

    def test_click_and_keyboard_controls_are_equivalent_and_dock_preserves_geometry(self):
        self.fixture(r'''
const initial=box();move.emit('keydown',{key:'ArrowRight'});close(box().left,initial.left+11);
resize.emit('keydown',{key:'ArrowDown',shiftKey:true});close(box().height,initial.height+44);
move.emit('click',{detail:0});assert.equal(controls.hidden,false);
button('Left').emit('click');close(box().left,initial.left-33);button('Narrower').emit('click');close(box().width,initial.width-44);
button('Done').emit('click');assert(controls.hidden);assert.equal(document.activeElement,move);
const previous=box();button('Dock').emit('click');assert.equal(docked,1);assert.equal(root.style.width,'');
controller.setOpen(true);assert.deepEqual(box(),previous);
button('Reset').emit('click');assert.equal(stored,null);assert.deepEqual(box(),initial);
''')

    def test_narrow_viewport_and_visual_viewport_offsets_preserve_desktop_preference(self):
        self.fixture(r'''
move.emit('keydown',{key:'ArrowRight'});const saved=stored,previous=box();
Object.assign(view,{width:390,height:250,offsetLeft:50,offsetTop:80});view.emit('resize');
assert(box().left>=50&&box().top>=80);assert(box().left+box().width<=440);assert(box().top+box().height<=330);
assert(button('Left').disabled);button('Shorter').emit('click');assert.equal(stored,saved);
Object.assign(view,{width:1400,height:1000,offsetLeft:0,offsetTop:0});view.emit('resize');assert.deepEqual(box(),previous);assert(!button('Left').disabled);
''')

    def test_extreme_saved_geometry_is_clamped_and_resettable(self):
        self.fixture(r'''
assert(box().left>=0&&box().top>=0);assert(box().left+box().width<=1400);assert(box().top+box().height<=1000);
button('Reset').emit('click');close(box().width,660);assert.equal(stored,null);
''', saved='JSON.stringify({x:1e9,y:-1e9,width:1e9,height:1e9})')

    def test_bad_storage_and_zoom_api_fallback_do_not_disable_controls(self):
        self.fixture(r'''
root.currentCSSZoom=undefined;const initial=box();
move.emit('keydown',{key:'ArrowRight'});close(box().left,initial.left+11);
assert(controls.children.at(-1).textContent.includes('Browser storage is unavailable'));
controller.setOpen(false);controller.setOpen(true);close(box().left,initial.left+11);
button('Reset').emit('click');close(box().left,initial.left);
''', blocked=True)

    def test_resize_at_viewport_edge_keeps_opposite_corner_fixed(self):
        self.fixture(r'''
const initial=box();resize.emit('pointerdown',{pointerId:8,isPrimary:true,button:0,clientX:770,clientY:600});
resize.emit('pointermove',{pointerId:8,clientX:4000,clientY:4000});resize.emit('pointerup',{pointerId:8});
close(box().left,initial.left);close(box().top,initial.top);assert(box().left+box().width<=1400);assert(box().top+box().height<=1000);
''')

    def test_escape_cancels_drag_before_popup_close(self):
        self.fixture(r'''
const initial=box();move.emit('pointerdown',{pointerId:5,isPrimary:true,button:0,clientX:120,clientY:140});
move.emit('pointermove',{pointerId:5,clientX:164,clientY:184});let stopped=false;
root.emit('keydown',{key:'Escape',stopPropagation(){stopped=true;}});assert(stopped);assert.deepEqual(box(),initial);assert.equal(docked,0);
''')


if __name__ == '__main__':
    unittest.main()
