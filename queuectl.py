import sys
import os

# Add queuectl directory to Python path to allow app.* imports
current_dir = os.path.dirname(os.path.abspath(__file__))
queuectl_dir = os.path.join(current_dir, "queuectl")
if queuectl_dir not in sys.path:
    sys.path.insert(0, queuectl_dir)

from app.cli.main import app, init_db

if __name__ == "__main__":
    init_db()
    app()
