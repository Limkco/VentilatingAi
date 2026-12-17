"""Client-local privacy audit history. Prompt and result contents are never written."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


class PrivacyAuditLog:
    def __init__(self, owner_dir:Path):
        self.owner_dir=Path(owner_dir)
        self.owner_dir.mkdir(parents=True,exist_ok=True)
        self.path=self.owner_dir/"privacy-audit.jsonl"

    def append_task(self,task_id,workers,privacy_mode,redacted,min_model_quality=None):
        row={"timestamp":time.time(),"task_id":task_id,"workers":workers,
             "privacy_mode":privacy_mode,"min_model_quality":min_model_quality,
             "redacted":bool(redacted)}
        fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
        with os.fdopen(fd,"a",encoding="utf-8") as handle:
            handle.write(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n")
            handle.flush()
            os.fsync(handle.fileno())

    def read(self):
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line]

    def delete_all(self):
        if self.path.exists():
            self.path.unlink()
            return True
        return False
