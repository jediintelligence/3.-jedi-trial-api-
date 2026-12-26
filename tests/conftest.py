import os
import tempfile

# Set before app is imported, so tests never touch a real database file.
os.environ["JEDI_PHASE4_DB"] = os.path.join(tempfile.mkdtemp(), "test.sqlite")
