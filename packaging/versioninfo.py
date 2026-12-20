"""Windows version resources for the PC executables, from release.json (used by the .spec files)."""

import json
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                 VarStruct, VSVersionInfo)

ROOT = Path(__file__).resolve().parent.parent


def version_info(description: str, filename: str) -> VSVersionInfo:
    version = json.loads((ROOT / "release.json").read_text(encoding="utf-8"))["version"]
    numbers = tuple(int(n) for n in version.split(".")) + (0,)
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers, mask=0x3F, flags=0x0, OS=0x40004, fileType=1,
                          subtype=0, date=(0, 0)),
        kids=[StringFileInfo([StringTable("041204B0", [
            StringStruct("CompanyName", "JaeBinary"),
            StringStruct("FileDescription", description),
            StringStruct("FileVersion", version),
            StringStruct("InternalName", filename.removesuffix(".exe")),
            StringStruct("OriginalFilename", filename),
            StringStruct("ProductName", "Token Monitor"),
            StringStruct("ProductVersion", version),
        ])]), VarFileInfo([VarStruct("Translation", [1042, 1200])])])
