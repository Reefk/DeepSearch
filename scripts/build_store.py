"""Build the Microsoft Store package (MSIX) of Unbury.

    uv run python scripts/build_store.py --identity path/to/identity.json   # -> dist/*.msix

``identity.json`` holds what Partner Center gives the app under "Product identity": ``name``,
``publisher``, ``publisher_display_name`` and ``package_family_name``.

The package is the portable build's ``app`` folder (``build_portable.py``) with a manifest and
icons, and two more copies of Python's signed program: ``Unbury Startup.exe``, which Windows starts
at sign-in if the user turns that on, and ``unbury-mcp.exe``, the command for AI assistants. What
each one starts is in ``portable/sitecustomize.py``. The package isn't signed here: the Store signs
it. Needs the Windows SDK (``makeappx.exe``, ``makepri.exe``).
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import build_portable as portable

from deepsearch.core.store_package import ASSISTANT_COMMAND
from deepsearch.desktop import icon

SDK = Path(r"C:\Program Files (x86)\Windows Kits\10\bin")
STARTUP_EXE = "Unbury Startup.exe"
ASSETS = "Assets"
SQUARES = {"Square44x44Logo": 44, "Square150x150Logo": 150, "StoreLogo": 50}
SCALES = (100, 200, 400)
TARGETS = (16, 24, 32, 48, 256)
"""The taskbar's and the Start menu's own sizes, without the coloured plate behind them."""
RESERVED = "[Content_Types].xml"
"""A name that packages keep for themselves."""
UNUSED = f"{portable.LIB}/docx/templates/default-docx-template"
"""python-docx's sample document as loose files, one of them :data:`RESERVED`. Its code never
reads it."""
OLDEST_WINDOWS = "10.0.17763.0"
TESTED_WINDOWS = "10.0.26100.0"
DESCRIPTION = "Find any file by describing it: documents, scans and photos, in English and Hebrew."


@dataclass(frozen=True, slots=True)
class Identity:
    name: str
    publisher: str
    publisher_display_name: str
    package_family_name: str


def read_identity(path: Path) -> Identity:
    """``SystemExit`` if the values don't belong together, e.g. a letter lost while copying."""
    data = json.loads(path.read_text(encoding="utf-8"))
    identity = Identity(**{field: data[field].strip() for field in Identity.__slots__})
    expected = f"{identity.name}_{publisher_id(identity.publisher)}"
    if expected != identity.package_family_name:
        raise SystemExit(f"{path.name}: these values make {expected}, not the family name in it.")
    return identity


def publisher_id(publisher: str) -> str:
    """Windows' short form of the publisher: the first 64 bits of its SHA-256, 5 at a time."""
    digest = hashlib.sha256(publisher.encode("utf-16-le")).digest()[:8]
    bits = "".join(f"{byte:08b}" for byte in digest) + "0"
    letters = "0123456789abcdefghjkmnpqrstvwxyz"
    return "".join(letters[int(bits[at : at + 5], 2)] for at in range(0, 65, 5))


def store_version(version: str) -> str:
    """Four numbers; the Store keeps the last one for itself, so it must be 0."""
    parts = version.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise SystemExit(f"The Store needs a version like 1.2.3, not {version}.")
    return f"{version}.0"


def manifest(identity: Identity, version: str) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Package
  xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:uap5="http://schemas.microsoft.com/appx/manifest/uap/windows10/5"
  xmlns:desktop="http://schemas.microsoft.com/appx/manifest/desktop/windows10"
  xmlns:desktop4="http://schemas.microsoft.com/appx/manifest/desktop/windows10/4"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap uap5 desktop desktop4 rescap">
  <Identity Name={quoteattr(identity.name)} Publisher={quoteattr(identity.publisher)}
    Version="{store_version(version)}" ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>Unbury</DisplayName>
    <PublisherDisplayName>{escape(identity.publisher_display_name)}</PublisherDisplayName>
    <Logo>{ASSETS}\\StoreLogo.png</Logo>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="{OLDEST_WINDOWS}"
      MaxVersionTested="{TESTED_WINDOWS}" />
  </Dependencies>
  <Resources>
    <Resource Language="en-us" />
  </Resources>
  <Applications>
    <Application Id="App" Executable="{portable.APP_EXE}" EntryPoint="Windows.FullTrustApplication"
      desktop4:SupportsMultipleInstances="true">
      <uap:VisualElements DisplayName="Unbury" Description={quoteattr(DESCRIPTION)}
        BackgroundColor="transparent" Square150x150Logo="{ASSETS}\\Square150x150Logo.png"
        Square44x44Logo="{ASSETS}\\Square44x44Logo.png" />
      <Extensions>
        <desktop:Extension Category="windows.startupTask" Executable="{STARTUP_EXE}"
          EntryPoint="Windows.FullTrustApplication">
          <desktop:StartupTask TaskId="UnburyStartup" Enabled="false" DisplayName="Unbury" />
        </desktop:Extension>
        <uap5:Extension Category="windows.appExecutionAlias" Executable="{ASSISTANT_COMMAND}"
          EntryPoint="Windows.FullTrustApplication">
          <uap5:AppExecutionAlias desktop4:Subsystem="console">
            <uap5:ExecutionAlias Alias="{ASSISTANT_COMMAND}" />
          </uap5:AppExecutionAlias>
        </uap5:Extension>
      </Extensions>
    </Application>
  </Applications>
  <Capabilities>
    <Capability Name="internetClient" />
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
</Package>
"""


def draw_icons(folder: Path) -> None:
    folder.mkdir()
    for name, side in SQUARES.items():
        for scale in SCALES:
            picture = icon.png(side * scale // 100)
            (folder / f"{name}.scale-{scale}.png").write_bytes(picture)
    for side in TARGETS:
        picture = icon.png(side)
        for form in ("", "_altform-unplated", "_altform-lightunplated"):
            (folder / f"Square44x44Logo.targetsize-{side}{form}.png").write_bytes(picture)


def tool(name: str) -> Path:
    """The newest SDK's program."""
    found = [path for path in SDK.glob(f"10.*/x64/{name}") if path.is_file()]
    if not found:
        raise SystemExit(f"{name} is needed: install the Windows SDK.")
    return max(found, key=lambda path: tuple(map(int, path.parts[-3].split("."))))


def add_store_parts(folder: Path, identity: Identity, version: str, work: Path) -> None:
    """The manifest, the icons with their index, and the two extra programs."""
    shutil.copy2(folder / "pythonw.exe", folder / STARTUP_EXE)  # the signature stays valid
    shutil.copy2(folder / "python.exe", folder / ASSISTANT_COMMAND)
    draw_icons(folder / ASSETS)
    manifest_file = folder / "AppxManifest.xml"
    manifest_file.write_text(manifest(identity, version), encoding="utf-8")
    # The index is made from the icons alone: it would otherwise list every file of the app.
    pictures, config = work / "pictures", work / "priconfig.xml"
    shutil.copytree(folder / ASSETS, pictures / ASSETS)
    makepri = str(tool("makepri.exe"))
    portable.run([makepri, "createconfig", "/cf", str(config), "/dq", "en-US", "/o"])
    settings = config.read_text(encoding="utf-8")
    # All sizes in one index: the extra ones are only read in a package that is split up.
    config.write_text(re.sub(r"<packaging>.*?</packaging>", "", settings, flags=re.S), "utf-8")
    portable.run(
        [
            *(makepri, "new", "/pr", str(pictures), "/cf", str(config)),
            *("/mn", str(manifest_file), "/of", str(folder / "resources.pri"), "/o"),
        ]
    )


def build(identity: Identity, out: Path, cache: Path, unpacked: Path | None = None) -> Path:
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv is needed: https://docs.astral.sh/uv/")
    embeddable = portable.fetch(cache, portable.EMBED_URL, portable.EMBED_SHA256)
    sqlite = portable.fetch(cache, portable.SQLITE_URL, portable.SQLITE_SHA256)
    version = portable.project_version()
    destination = out / f"{portable.FOLDER}-{version}-x64.msix"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="unbury-store-") as temp:
        work = Path(temp)
        folder = work / portable.APP
        portable.assemble(folder, embeddable, sqlite)
        portable.check_sqlite(folder / "python.exe")
        portable.install_packages(folder, uv, work)
        portable.trim(folder / portable.LIB)
        shutil.rmtree(folder / UNUSED)
        if left := [
            str(path.relative_to(folder)) for path in folder.rglob("[[]Content_Types].xml")
        ]:
            raise SystemExit(f"A package can't hold a file named {RESERVED}: {', '.join(left)}")
        portable.run(portable.compile_command(folder / "python.exe", folder))
        portable.pack(folder)
        add_store_parts(folder, identity, version, work)
        makeappx = str(tool("makeappx.exe"))
        packed = subprocess.run(
            [makeappx, "pack", "/d", str(folder), "/p", str(destination), "/o"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        if packed.returncode != 0:  # it prints a line for every file, and what is wrong last
            raise SystemExit("\n".join((packed.stdout + packed.stderr).splitlines()[-12:]))
        if unpacked is not None:
            shutil.copytree(folder, unpacked)
    portable.say(f"{destination}: {destination.stat().st_size / 1e6:.0f} MB")
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Microsoft Store package.")
    parser.add_argument("--identity", type=Path, required=True, help="Partner Center's values")
    parser.add_argument("--out", type=Path, default=portable.ROOT / "dist")
    parser.add_argument("--cache", type=Path, default=portable.ROOT / "build")
    parser.add_argument("--unpacked", type=Path, help="also leave the package's folder here")
    args = parser.parse_args(argv)
    build(read_identity(args.identity), args.out, args.cache, args.unpacked)
    return 0


if __name__ == "__main__":
    sys.exit(main())
