"""Lossless RGB previews. Split only on scanline boundaries.

Each worker terminates a raw DEFLATE block on a byte boundary. A single
zlib header and Adler checksum wrap the sequence. All rows use PNG Sub,
so the next row has no dependency on the previous row or worker.
"""
import numpy as np,cv2,zlib,struct,os
from concurrent.futures import ThreadPoolExecutor

class Encoder:
    def __init__(self):
        self.n=min(8,max(1,(os.cpu_count() or 2)//2))
        self.pool=ThreadPoolExecutor(max_workers=self.n,thread_name_prefix='png')
    @staticmethod
    def _deflate(data,final):
        stream=zlib.compressobj(1,zlib.DEFLATED,-15,8,zlib.Z_RLE)
        return stream.compress(data)+stream.flush(zlib.Z_FINISH if final else zlib.Z_FULL_FLUSH)
    def encode(self,rgba):
        h,w=rgba.shape[:2]
        scan=np.empty((h,1+3*w),np.uint8)
        rgb=cv2.cvtColor(rgba,cv2.COLOR_RGBA2RGB)
        a=scan[:,1:].reshape((h,w,3))
        scan[:,0]=1
        a[:,0,:]=rgb[:,0,:]
        np.subtract(rgb[:,1:,:],rgb[:,:-1,:],out=a[:,1:,:])
        blocks=min(self.n,max(1,scan.nbytes//85000))
        jobs=[self.pool.submit(self._deflate,scan[(i*h)//blocks:((i+1)*h)//blocks],i==blocks-1) for i in range(blocks)]
        trailer=struct.pack('>I',zlib.adler32(scan))
        def chunk(name,data):
            crc=zlib.crc32(data,zlib.crc32(name))
            return struct.pack('>I',len(data))+name+data+struct.pack('>I',crc)
        header=chunk(b'IHDR',struct.pack('>2I5B',w,h,8,2,0,0,0))
        body=b'\x78\x01'+b''.join(job.result() for job in jobs)+trailer
        return b'\x89PNG\r\n\x1a\n'+header+chunk(b'IDAT',body)+chunk(b'IEND',b'')
    def close(self):
        self.pool.shutdown(wait=True)

