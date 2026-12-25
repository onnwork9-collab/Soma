"""Windows directory notifications for the live, read-only indexing cache.

On other filesystems, or when notification setup fails, read file contents
again. Never return a cached index after a change or a watcher error.
"""
import os
if os.name=='nt':
    from ctypes import WinDLL,wintypes as W
    _kernel=WinDLL('kernel32',use_last_error=True)
    _start=_kernel.FindFirstChangeNotificationW
    _start.argtypes=[W.LPCWSTR,W.BOOL,W.DWORD]
    _start.restype=W.HANDLE
    _wait=_kernel.WaitForSingleObject
    _wait.argtypes=[W.HANDLE,W.DWORD];_wait.restype=W.DWORD
    _stop=_kernel.FindCloseChangeNotification
    _stop.argtypes=[W.HANDLE];_stop.restype=W.BOOL

class Watch:
    def __init__(self,folder):
        self.handle=None
        if os.name=='nt':
            # Files, directories, attributes, size, last write and creation.
            h=_start(str(folder),True,0x5f)
            if h and h!=W.HANDLE(-1).value:self.handle=h
    def unchanged(self):
        return bool(self.handle and _wait(self.handle,0)==258)
    def close(self):
        if self.handle:
            _stop(self.handle)
            self.handle=None
    def __del__(self):
        self.close()

