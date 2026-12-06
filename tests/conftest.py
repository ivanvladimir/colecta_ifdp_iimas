import os
import tempfile

# Must run before colecta imports settings: tests never touch the dev DB.
_tmp = tempfile.mkdtemp()
os.environ["SQLITE_URI"] = os.path.join(_tmp, "test.db")
os.environ["RECORDINGS_DIR_PATH"] = os.path.join(_tmp, "recordings")

import colecta.core.db.token_blacklist  # noqa: E402,F401  (registers the table)
from colecta.core.db.database_sync import init_db  # noqa: E402

init_db()
