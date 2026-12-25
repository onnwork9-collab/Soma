"""Register the camera controls for a developer build of the supplied shaders."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from Agent.look.build import main

if __name__ == '__main__':
    main()
