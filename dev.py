"""Dev server: restarts on .py changes and the browser reloads on any change."""
import os

import uvicorn

if __name__ == "__main__":
    os.environ["DEV_RELOAD"] = "1"
    uvicorn.run("mailgen.api:create_app", factory=True, reload=True,
                reload_dirs=["mailgen"], host="127.0.0.1", port=8000)
