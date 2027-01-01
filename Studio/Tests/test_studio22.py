"""Run native integration checks against independent project data."""
import json,sys,unittest,subprocess as sp,tempfile
from pathlib import Path
import numpy as np
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import soma23
from Agent.Studio import compiler as st
class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.s=self.folder/'scene.json'
        self.d=self.folder/'result'
    def use(self,obj):
        self.s.write_text(json.dumps(obj))
        return self.s
    def test_data_only(self):
        soma23.cli(['new',str(self.d)])
        self.assertEqual([p.name for p in self.d.iterdir()],['scene.json'])
        with self.assertRaises(FileExistsError):soma23.cli(['new',str(self.d)])
    def test_input_integrity(self):
        self.use(soma23.DEFAULT)
        a=st.build(self.s,self.d,'proof')
        self.assertTrue(a['auto_camera'] and a['auto_lights'])
        (self.d/'view.f32').write_bytes(b'short')
        with self.assertRaises(ValueError):st.check(self.d)
    def test_reject_bad_fields(self):
        for scene in [dict(objects=[]),dict(soma23.DEFAULT,samples=-1),dict(soma23.DEFAULT,camra={}),dict(soma23.DEFAULT,shader='bad.hlsl'),dict(soma23.DEFAULT,camera={'eye':[0,0,0],'target':[0,0,0]}),dict(objects=[{'shape':'sphere','diamter':2}])]:
            with self.assertRaises(ValueError):st.prepare(self.use(scene),self.d)
    def test_dupe(self):
        self.s.write_text('{"samples":3,"samples":12}')
        with self.assertRaises(ValueError):st.project(self.s)
    def test_local_texture(self):
        Image.new('RGB',(8,8),'#dc160e').save(self.folder/'red.png')
        o={'shape':'sphere','material':{'preset':'matte','texture':'red.png'}}
        st.build(self.use({'objects':[o]}),self.d,'proof')
        p=self.folder/'red-test.png';self.assertTrue(soma23.snapshot(self.d,p,320,0)['ok'])
        with Image.open(p) as im:
            r,g,b=im.convert('RGB').getpixel((160,90))
        self.assertGreater(r,g+50)
        o['material']['texture']='../red.png'
        with self.assertRaises(ValueError):st.prepare(self.use({'objects':[o]}),self.d)
    def test_motion(self):
        obj={'objects':[{'shape':'box','size':[1,2,3],'bevel':.1,'material':'copper'}],'frames':11,'camera':{'orbit':70}}
        st.build(self.use(obj),self.d,'proof')
        frames=[self.folder/f'{i}.png' for i in range(3)]
        for p,i in zip(frames,[0,10,0]):
            self.assertTrue(soma23.snapshot(self.d,p,320,i)['ok'])
        self.assertEqual(soma23.compare_frames(frames[0],frames[2])['changed_pixels'],0)
        self.assertGreater(soma23.compare_frames(frames[0],frames[1])['changed_pixels'],1000)
    def test_moving_groups(self):
        # A dark stationary floor and a moving red prop use separate trees.
        sign={'shape':'sphere','radius':.48,'material':{'color':'#da2408'},'position':[-1,.48,0],
              'motion':{'translate':[2,0,0]}}
        scene={'frames':11,'camera':{'eye':[0,1.9,5.8],'target':[0,.55,0]},
               'objects':[sign,{'shape':'plane','size':[40,40],'material':'stone'}]}
        info=st.build(self.use(scene),self.d,'proof')
        self.assertEqual(info['rigid_groups'],2)
        centers=[]
        for f in (0,5,10):
            p=self.folder/f'pose{f}.png'
            self.assertTrue(soma23.snapshot(self.d,p,320,f)['ok'])
            with Image.open(p) as im:
                a=np.array(im.convert('RGB'),dtype=int)
                y,x=np.where((a[:,:,0]-a[:,:,2])>60)
                self.assertGreater(len(x),450)
                centers.append(float(np.mean(x)))
        self.assertGreater(centers[1]-centers[0],32)
        self.assertGreater(centers[2]-centers[1],32)
    def test_group_budget(self):
        motions=[{'shape':'box','motion':{'translate':[i,0,0]}} for i in range(17)]
        with self.assertRaisesRegex(ValueError,'16 distinct'):
            st.prepare(self.use(dict(frames=6,objects=motions)),self.d)
    def test_blank_blocked(self):
        src=self.use({'objects':[{'shape':'sphere'}],'lights':[],'world':{'strength':0}})
        out=self.folder/'blocked.png'
        result=soma23.cli(['frame',str(src),'--width','320','--quality','proof','--out',str(out)])
        self.assertFalse(result['ok']);self.assertFalse(out.exists())
    def test_auto_and_locked_exposure(self):
        src=self.use(dict(soma23.DEFAULT,exposure=-6))
        for lock in [True,False]:
            out=self.folder/f'exp{lock}.png'
            result=soma23.cli(['frame',str(src),'--width','320','--quality','proof','--out',str(out)]+(['--lock-exposure'] if lock else []))
            self.assertTrue(result['ok'])
            if lock:self.assertEqual(result['exposure_adjustment_ev'],0)
            else:self.assertGreater(result['exposure_adjustment_ev'],0)
    def test_output_guard(self):
        p=self.folder/'keep.png';p.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):soma23.cli(['frame',str(self.use(soma23.DEFAULT)),'--out',str(p)])
        self.assertEqual(p.read_bytes(),b'keep')
    def test_different_sources_same_shader(self):
        a=st.build(ROOT/'Examples/Studio/Optics.json',self.d,'proof')
        b=st.build(ROOT/'Examples/Studio/Form.obj',self.folder/'other','proof')
        self.assertEqual(a['shaders'],b['shaders'])
        self.assertTrue(b['auto_camera'] and b['auto_lights'])
        self.assertNotEqual(a['triangles'],b['triangles'])
if __name__=='__main__':unittest.main()
