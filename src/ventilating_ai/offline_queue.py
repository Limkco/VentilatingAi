"""Private, append-only encrypted client outbox for prompts queued while offline."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class OfflineQueue:
    def __init__(self, directory: Path):
        self.directory=Path(directory)
        self.directory.mkdir(parents=True,exist_ok=True)
        try:
            os.chmod(self.directory,0o700)
        except OSError:
            pass
        self.key_path=self.directory/"outbox.key"
        self.queue_path=self.directory/"outbox.jsonl"
        if not self.key_path.exists():
            key=os.urandom(32)
            fd=os.open(self.key_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"wb") as handle:
                handle.write(key)
        try:
            os.chmod(self.key_path,0o600)
        except OSError:
            pass

    def _encode(self,item):
        nonce=os.urandom(12)
        plaintext=json.dumps(item,ensure_ascii=False,separators=(",",":")).encode()
        encrypted=AESGCM(self.key_path.read_bytes()).encrypt(nonce,plaintext,b"vai-offline-outbox-v1")
        return base64.urlsafe_b64encode(nonce+encrypted).decode("ascii")

    def _decode(self,line):
        raw=base64.urlsafe_b64decode(line.encode("ascii"))
        plaintext=AESGCM(self.key_path.read_bytes()).decrypt(raw[:12],raw[12:],b"vai-offline-outbox-v1")
        return json.loads(plaintext.decode("utf-8"))

    def enqueue(self,item):
        with self.queue_path.open("a",encoding="ascii") as handle:
            handle.write(self._encode(item)+"\n")
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(self.queue_path,0o600)
        except OSError:
            pass

    def pending(self):
        if not self.queue_path.exists():
            return []
        lines=self.queue_path.read_text(encoding="ascii").splitlines()
        return [(index,self._decode(line)) for index,line in enumerate(lines) if line.strip()]

    def ready(self):
        return [(index,item) for index,item in self.pending()
                if item.get("delivery_state","queued")=="queued"]

    def mark_attempting(self,index):
        lines=self.queue_path.read_text(encoding="ascii").splitlines() if self.queue_path.exists() else []
        if index<0 or index>=len(lines):
            raise IndexError("offline queue item no longer exists")
        item=self._decode(lines[index])
        item["delivery_state"]="attempting"
        lines[index]=self._encode(item)
        temp=self.queue_path.with_suffix(".tmp")
        temp.write_text("\n".join(lines)+"\n",encoding="ascii")
        os.chmod(temp,0o600)
        os.replace(temp,self.queue_path)

    def remove(self,index):
        lines=self.queue_path.read_text(encoding="ascii").splitlines() if self.queue_path.exists() else []
        if index<0 or index>=len(lines):
            raise IndexError("offline queue item no longer exists")
        lines.pop(index)
        temp=self.queue_path.with_suffix(".tmp")
        temp.write_text("\n".join(lines)+("\n" if lines else ""),encoding="ascii")
        os.chmod(temp,0o600)
        os.replace(temp,self.queue_path)
