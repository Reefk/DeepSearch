# ADR-013 — License exception: scipy bundles the GCC runtime

- **Status:** accepted (owner's decision, 2026-12-06)
- **Date:** 2026-12-06
- **Phase:** 1

## Context
The policy is "no GPL-family licenses" (CLAUDE.md §7), enforced in CI by pip-licenses, which fails
on any license text containing "GPL". sentence-transformers (approved in Phase 1, D3) requires
scipy, and scipy's compiled files bundle the GCC Fortran runtime (`libgfortran`, inside
`scipy.libs`), licensed `GPL-3.0-or-later WITH GCC-exception-3.1`. Checked in the wheel metadata of
scipy 1.18.1 for Linux (manylinux x86_64) and Windows (win_amd64): it is the only GPL-family license
among the bundled components (the others are BSD-3-Clause and BSD-3-Clause-Open-MPI).

The GCC Runtime Library Exception exists so that programs compiled with GCC, including non-GPL and
proprietary ones, can use and ship the runtime under their own license. It does not make our code
GPL.

## Options considered
1. **Narrow exception** — skip scipy in pip-licenses, and check scipy's bundled licenses line by
   line: only this exact license is allowed; any other GPL or LGPL text fails CI.
2. **Drop sentence-transformers** — use transformers directly with our own pooling (~30 lines),
   which removes scipy and scikit-learn (~50 MB). More code and risk: each model's pooling must be
   re-implemented, and sentence-transformers' ONNX path for Phase 2 is lost.
3. **Turn the check off for "WITH ... exception" licenses in general** — too broad.

## Decision
Option 1 (owner's choice). `.github/scripts/check_license_exceptions.py` holds the approved list
(`scipy`: `GPL-3.0-or-later WITH GCC-exception-3.1`) and runs in the License check workflow right
after pip-licenses, which skips only the packages on that list.

## Evidence
- scipy 1.18.1 wheel metadata, Linux and Windows: bundled `libgfortran` under the GCC exception.
- The check passes today, and fails when the exception is removed (tried locally).

## Consequences
- Any new GPL-family component inside scipy (e.g. an LGPL library in a future wheel) still fails CI
  and needs a new decision.
- Adding a package to the list requires a new ADR.
