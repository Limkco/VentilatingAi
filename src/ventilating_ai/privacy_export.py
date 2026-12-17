"""Local account export-and-delete helpers."""
from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from pathlib import Path


def export_and_delete_user_data(state_dir:Path,owner:str,output:Path)->dict:
    """Atomically archive one owner's local state, then remove it after success."""
    state_dir=Path(state_dir).resolve()
    owner_dir=(state_dir/owner).resolve()
    output=Path(output).expanduser().resolve()
    if owner_dir.parent!=state_dir or owner_dir==state_dir:
        raise ValueError("owner must be a single safe path component")
    if output==owner_dir or owner_dir in output.parents:
        raise ValueError("export archive must be outside the user data directory")
    if output==state_dir/".device" or state_dir/".device" in output.parents:
        raise ValueError("export archive cannot overwrite shared device identity data")
    if not owner_dir.exists():
        raise FileNotFoundError(f"no local data found for owner {owner!r}")
    output.parent.mkdir(parents=True,exist_ok=True)
    fd,temp_name=tempfile.mkstemp(prefix=f".{output.name}.",suffix=".tmp",dir=output.parent)
    os.close(fd)
    temp=Path(temp_name)
    try:
        with zipfile.ZipFile(temp,"w",compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(owner_dir.rglob("*")):
                if path.is_symlink():
                    continue
                if path.is_file():
                    archive.write(path,path.relative_to(state_dir).as_posix())
        os.chmod(temp,0o600)
        os.replace(temp,output)
        with zipfile.ZipFile(output,"r") as archive:
            exported_count=len(archive.namelist())
        shutil.rmtree(owner_dir)
        return {"export":str(output),"deleted_local_directory":str(owner_dir),"files_exported":exported_count}
    except Exception:
        temp.unlink(missing_ok=True)
        raise
