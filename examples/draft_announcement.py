"""Writes one draft in the run folder. Nothing is sent: the draft waits in "To review"."""
import json
import os
from pathlib import Path

run = Path(os.environ["ROUTINES_RUN"])
drafts = [{"title": "Weekly announcement", "context": "Example data written by examples/draft_announcement.py",
           "text": "This week's release is out. The changes are listed in the changelog.",
           "platform": "linkedin"}]
(run / "drafts.json").write_text(json.dumps(drafts, indent=1))
print("1 draft written")
