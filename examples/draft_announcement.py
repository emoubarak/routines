"""Writes one draft in the run folder. Nothing is sent: the draft waits in "To review"."""
import json
import os
from pathlib import Path

run = Path(os.environ["ROUTINES_PASSAGE"])
drafts = [{"titre": "Weekly announcement", "contexte": "Example data written by examples/draft_announcement.py",
           "texte": "This week's release is out. The changes are listed in the changelog.",
           "plateforme": "linkedin"}]
(run / "brouillons.json").write_text(json.dumps(drafts, indent=1))
print("1 draft written")
