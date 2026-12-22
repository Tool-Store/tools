import sys
from pathlib import Path

# Tool modules import each other by bare name, as they do inside the container.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
