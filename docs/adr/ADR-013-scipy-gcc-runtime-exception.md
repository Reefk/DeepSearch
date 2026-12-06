# ADR-013 — License exception: scipy bundles GCC runtime libraries

- **Status:** accepted (owner's decision, 2026-12-06)
- **Date:** 2026-12-06
- **Phase:** 1

## Context
The policy is "no GPL-family licenses" (CLAUDE.md §7), enforced in CI by pip-licenses, which fails
on any license text containing "GPL". sentence-transformers (approved in Phase 1, D3) requires
scipy, and scipy's compiled files bundle GCC runtime libraries. From the wheel metadata of
scipy 1.18.1:

| Component | Linux (manylinux x86_64) | Windows (win_amd64) | License |
|---|---|---|---|
| GCC Fortran runtime (`libgfortran`) | yes | yes (inside the OpenBLAS DLL) | `GPL-3.0-or-later WITH GCC-exception-3.1` |
| GCC quad-precision math (`libquadmath`) | yes | no | `LGPL-2.1-or-later` |

The other bundled components are BSD-3-Clause and BSD-3-Clause-Open-MPI.

- The GCC Runtime Library Exception exists so that programs compiled with GCC, including non-GPL
  and proprietary ones, can use and ship the runtime under their own license.
- libquadmath is a separate shared library that scipy loads unmodified. We never ship it: users
  install scipy from PyPI. Our code only calls it through scipy, which the LGPL allows without
  changing our license.

Neither makes our code GPL or LGPL.

## Options considered
1. **Narrow exception** — skip scipy in pip-licenses, and check scipy's bundled licenses line by
   line: only the exact licenses approved are allowed; any other GPL or LGPL text fails CI.
2. **Drop sentence-transformers** — use transformers directly with our own pooling (~30 lines),
   which removes scipy and scikit-learn (~50 MB). More code and risk: each model's pooling must be
   re-implemented, and sentence-transformers' ONNX path for Phase 2 is lost.
3. **Turn the check off for "WITH ... exception" licenses in general** — too broad.

## Decision
Option 1 (owner's choice, in two steps on 2026-12-06: first the GCC runtime; then libquadmath,
after CI found it in the Linux wheel). `.github/scripts/check_license_exceptions.py` holds the
approved list (`scipy`: `GPL-3.0-or-later WITH GCC-exception-3.1` and `LGPL-2.1-or-later`) and
runs in the License check workflow right after pip-licenses, which skips only the packages on that
list.

## Evidence
- scipy 1.18.1 wheel metadata for Linux and Windows (table above).
- The check works both ways: it passed locally on Windows, and on its first CI run on Linux it
  failed on the not-yet-approved `LGPL-2.1-or-later` (libquadmath), which is what led to the second
  decision. It also fails locally when an approved license is removed.

## Consequences
- Any other GPL-family component inside scipy (a new library, or a different license version) still
  fails CI and needs a new decision.
- Adding a package to the list requires a new ADR.
