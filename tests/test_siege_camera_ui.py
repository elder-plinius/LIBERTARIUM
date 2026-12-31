from pathlib import Path
import shutil
from scripts.node_fixture import run_node
import subprocess
import unittest


PAGE = (Path(__file__).resolve().parents[1] / 'static' / 'siege.html').read_text()
CAMERA = PAGE.split('// ── Camera ──', 1)[1].split('function hexA', 1)[0]


@unittest.skipUnless(shutil.which('node'), 'Node is required for camera fixtures')
class SiegeCameraTests(unittest.TestCase):
    def run_camera(self, scenario):
        fixture = r'''
const assert = require('node:assert/strict');
const handlers = new Map(), captures = new Set();
const dpr = 2;
const bounds = {left:50, top:90, width:1000, height:750};
const canvas = {
  width:1600, height:1200, clientWidth:800, clientHeight:600, style:{},
  getBoundingClientRect:()=>bounds,
  addEventListener(type, handler){handlers.set(type, handler)},
  setPointerCapture(id){captures.add(id)},
  hasPointerCapture(id){return captures.has(id)},
  releasePointerCapture(id){captures.delete(id)},
  focus(){},
};
let camera = {x:30, y:-20, zoom:2}, selectedFortress=null, selections=0;
const fortresses = {one:{x:30, y:-20, radius:15}, two:{x:330, y:40, radius:15}};
function selectFortress(key){
  selectedFortress=key;selections++;
  if(key){camera.x=fortresses[key].x;camera.y=fortresses[key].y;}
}
function fitMap(){camera={x:0,y:0,zoom:.55};}
function zoomCamera(factor){camera.zoom=Math.max(.3,Math.min(4,camera.zoom*factor));}
function emit(type, values={}){
  const event={pointerId:1,pointerType:'mouse',isPrimary:true,button:0,buttons:1,
    clientX:550,clientY:465,preventDefault(){this.prevented=true},...values};
  const handler=handlers.get(type);
  if(handler)handler(event);
  return event;
}
function close(actual,expected){assert(Math.abs(actual-expected)<1e-9,`${actual} != ${expected}`);}
function world(x,y){return {x:camera.x+((x-bounds.left)*800/bounds.width-400)/camera.zoom,
                           y:camera.y+((y-bounds.top)*600/bounds.height-300)/camera.zoom};}
'''
        result = run_node(['node', '-e', fixture + CAMERA + '\n' + scenario],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_wheel_preserves_cursor_world_point_and_limits(self):
        self.run_camera(r'''
for(const start of [.3,.55,2,4]){
  camera={x:30,y:-20,zoom:start};
  for(const deltaY of [-100,100,-100,100]){
    const before=world(750,340);
    const event=emit('wheel',{clientX:750,clientY:340,deltaY});
    const after=world(750,340);
    close(after.x,before.x);close(after.y,before.y);
    assert(camera.zoom>=.3&&camera.zoom<=4);assert(event.prevented);
  }
}
const before={...camera};emit('wheel',{deltaY:0});assert.deepEqual(camera,before);
const nativeZoom=emit('wheel',{ctrlKey:true,deltaY:-100});
assert(!nativeZoom.prevented);assert.deepEqual(camera,before);
''')

    def test_ring_selection_matches_drawn_polygons_and_ignores_empty_center(self):
        self.run_camera(r'''
const fortress={x:30,y:70,radius:100,walls:['a','b','c','d'].map(key=>({key,integrity:1}))};
for(const zoom of [.3,1,4]){
  camera.zoom=zoom;
  for(const spec of fortressWallSpecs(fortress)){
    const first=-Math.PI/2,second=2*Math.PI/spec.sides-Math.PI/2;
    const x=fortress.x+(Math.cos(first)+Math.cos(second))*spec.r/2;
    const y=fortress.y+(Math.sin(first)+Math.sin(second))*spec.r/2;
    assert.equal(fortressWallAt(fortress,x,y).key,fortress.walls[spec.idx].key);
  }
  assert.equal(fortressWallAt(fortress,fortress.x,fortress.y),null);
  assert.equal(fortressWallAt(fortress,1000,1000),null);
}
''')

    def test_pan_uses_rendered_coordinates_and_does_not_select_on_release(self):
        self.run_camera(r'''
emit('pointerdown');emit('pointermove',{clientX:650,clientY:490});
close(camera.x,-10);close(camera.y,-30);assert(captures.has(1));
const before={...camera};
emit('pointerup',{clientX:650,clientY:490,buttons:0});
emit('lostpointercapture');emit('click',{clientX:650,clientY:490,buttons:0});
assert.deepEqual(camera,before);assert.equal(selectedFortress,null);assert.equal(selections,0);
assert(!captures.has(1));
''')

    def test_click_hit_testing_matches_scaled_renderer(self):
        self.run_camera(r'''
camera.zoom=1;
const point=w2s(fortresses.two.x,fortresses.two.y);
const location={clientX:bounds.left+point.x*bounds.width/800,
                clientY:bounds.top+point.y*bounds.height/600};
emit('pointerdown',location);emit('pointerup',{...location,buttons:0});emit('click',location);
assert.equal(selectedFortress,'two');assert.equal(selections,1);
close(camera.x,330);close(camera.y,40);
''')

    def test_cancellation_and_capture_loss_do_not_poison_next_click(self):
        self.run_camera(r'''
for(const ending of ['pointercancel','lostpointercapture']){
  camera={x:30,y:-20,zoom:2};selectedFortress=null;
  emit('pointerdown');emit('pointermove',{clientX:570});emit(ending);
  const stopped={...camera};emit('pointermove',{clientX:800});emit('click');
  assert.deepEqual(camera,stopped);assert.equal(selectedFortress,null);
  camera={x:30,y:-20,zoom:2};emit('pointerdown');emit('pointerup',{buttons:0});emit('click');
  assert.equal(selectedFortress,'one');
}
''')

    def test_other_buttons_pointers_and_outside_clicks_do_not_select(self):
        self.run_camera(r'''
const before={...camera};emit('pointerdown',{button:2,buttons:2});
emit('pointermove',{clientX:800,buttons:2});assert.deepEqual(camera,before);
emit('pointerdown');emit('pointermove',{pointerId:2,clientX:800});
assert.deepEqual(camera,before);emit('pointercancel');
emit('pointerdown');emit('pointerup',{buttons:0});emit('click',{clientX:0,clientY:0});
assert.equal(selections,0);
''')

    def test_keyboard_pan_zoom_and_escape_cancel(self):
        self.run_camera(r'''
assert(emit('keydown',{key:'ArrowRight'}).prevented);assert(camera.x>30);
const zoom=camera.zoom;emit('keydown',{key:'+'});assert(camera.zoom>zoom);
const before={...camera};emit('pointerdown');emit('pointermove',{clientX:700});
emit('keydown',{key:'Escape'});assert.deepEqual(camera,before);
emit('click');assert.equal(selections,0);
emit('keydown',{key:'Home'});assert.deepEqual(camera,{x:0,y:0,zoom:.55});
''')


if __name__ == '__main__':
    unittest.main()
