"""License policy exceptions (ADR-013, ADR-028), checked line by line.

The policy is "no GPL-family licenses" (CLAUDE.md §7). pip-licenses fails on any "GPL" text, so a
package with an approved exception is skipped there and checked here instead: each component it
bundles must have either a non-GPL license or exactly the license approved below. Anything else
that mentions GPL (a new LGPL library inside scipy, for example) fails CI.

Run with the project's environment: ``uv run python .github/scripts/check_license_exceptions.py``.
"""

import re
import sys
from importlib.metadata import PackageNotFoundError, files, metadata

APPROVED = {
    # scipy's compiled files bundle the GCC runtime (libgfortran; the GCC Runtime Library Exception
    # lets non-GPL programs, including proprietary ones, use it) and, on Linux, libquadmath (LGPL,
    # a separate library file loaded unmodified). Owner's decisions, 2026-12-06.
    "scipy": {"GPL-3.0-or-later WITH GCC-exception-3.1", "LGPL-2.1-or-later"},
    # pi-heif's wheels hold libheif and libde265 (separate library files, loaded unmodified): they
    # open HEIC photos. Owner's decision, 2026-12-22 (ADR-028). x265 (GPL), which its sister
    # package pillow-heif holds, is not approved.
    "pi-heif": {"LGPLv3"},
}

_BUNDLED_LICENSE = re.compile(r"^\s*License:\s*(.+?)\s*$", re.MULTILINE)
_GPL_FAMILY = re.compile(r"GPL|General Public License")


def problems() -> list[str]:
    found: list[str] = []
    for package, approved in APPROVED.items():
        try:
            text = metadata(package).get("License") or ""
        except PackageNotFoundError:
            continue  # not installed, nothing to check
        text += "".join(
            f"\n{file.read_text(encoding='utf-8')}"
            for file in files(package) or []
            if file.name == "LICENSES_bundled.txt"  # where pi-heif lists what it bundles
        )
        for license_ in sorted(set(_BUNDLED_LICENSE.findall(text))):
            if _GPL_FAMILY.search(license_) and license_ not in approved:
                found.append(f"{package} bundles a component under {license_!r} (not approved)")
    return found


if __name__ == "__main__":
    errors = problems()
    for error in errors:
        sys.stdout.write(f"::error::{error}\n")  # shown as an error annotation in GitHub Actions
    sys.stdout.write(f"License exceptions: {'OK' if not errors else f'{len(errors)} problem(s)'}\n")
    sys.exit(1 if errors else 0)
