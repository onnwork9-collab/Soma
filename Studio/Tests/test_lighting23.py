"""Native optical acceptance checks. Use identical geometry and camera across material changes."""
from pathlib import Path
import tempfile,sys,json,unittest
import numpy as np
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from Agent.Studio import compiler as st
import soma23

class OpticalChecks(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)
        self.seq=0
    def render(self,project):
        self.seq+=1
        f=self.path/f'{self.seq}.json'
        f.write_text(json.dumps(project))
        d=self.path/str(self.seq)
        st.build(f,d)
        out=self.path/f'{self.seq}.png'
        soma23.snapshot(d,out,640,0)
        with Image.open(out) as im:
            return np.asarray(im.convert('RGB'),float)/255.
    def through(self,materials,light=None):
        objects=[{'shape':'plane','size':[40,40],'material':{'preset':'matte','color':'#cccccc'}}]
        for i,m in enumerate(materials):
            objects.append({'shape':'box','position':[0,2+.3*i,0],'size':[1.10,.02,1.10],'material':m})
        section=self.render({'objects':objects,'camera':{'eye':[0,1.8,4.8],'target':[0,0,0],'fov':23},
                 'world':{'strength':0},'lights':[light or {'position':[0,4,0],'power':48,'radius':.08}],
                 'samples':64,'bounces':0})[160:200,300:340]
        y=np.where(section<=.04045,section/12.92,((section+.055)/1.055)**2.4)
        self.assertLess(y.max(),.64,'Use data below the tone curve shoulder')
        return y.mean(axis=(0,1))
    def test_flat_panes(self):
        glass=dict(preset='glass',color='#ffffff',ior=1.5,transmission=1.)
        bare=self.through([])
        self.assertGreater(bare.min(),.4)
        opaque=self.through([dict(glass,transmission=0)])
        self.assertLess(opaque.max(),.0001)
        for layers in [1,2]:
            ratio=self.through([glass]*layers)/bare
            np.testing.assert_allclose(ratio,.96**(2*layers),atol=.012)
        tinted=self.through([dict(glass,color=[.2,.5,1.])])/bare
        np.testing.assert_allclose(tinted,.96**2*np.array([.2,.5,1.]),atol=.012)
    def test_panel_direction(self):
        panel=dict(position=[0,4,0],target=[0,0,0],size=[1.2,1.8],power=42)
        self.assertGreater(self.through([],panel).mean(),.3)
        self.assertLess(self.through([],dict(panel,target=[0,5,0])).mean(),.0001)
    def test_invalid_panel(self):
        panel=dict(position=[0,4,0],size=[2,1],radius=.2,power=15)
        with self.assertRaisesRegex(ValueError,'rectangle'):self.through([],panel)
    def test_mapped_normal_roughness_and_metal(self):
        scene={'objects':[{'shape':'sphere','material':'matte'}],'samples':16}
        bare=self.render(scene)
        for channel,color in [('normal_map',(176,192,227)),('metallic_map',(255,)*3),('roughness_map',(28,)*3),('ao_map',(0,)*3)]:
            Image.new('RGB',(8,8),color).save(self.path/'test.png')
            scene['objects'][0]['material']={'preset':'matte',channel:'test.png'}
            delta=np.abs(self.render(scene)-bare)
            self.assertGreater((delta>.02).sum(),150,channel)
if __name__=='__main__':unittest.main()

