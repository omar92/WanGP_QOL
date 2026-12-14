# AI Agent Guidelines — WanGP Studio

Follow these rules whenever making changes to **WanGP Studio** (`plugins/studio/`):

## 1. Scope & Architecture
- **Keep edits strictly inside `plugins/studio/`**. Do **not** modify core Wan2GP files (`wgp.py`, `models/`, `shared/`, `postprocessing/`, etc.) unless the user explicitly asks to change core Wan2GP.
- Prefer using Wan2GP's existing native session APIs, model capabilities, and post-processors via `plugins/studio/service.py`.

## 2. Documentation & Version Updates (Required)
Whenever you add, modify, or fix features, UI workflows, settings, or API endpoints:

1. **Update [`README.md`](README.md)**:
   - Document any new or changed tasks, buttons/menus, contextual panels, shortcuts, or API endpoints.
   - Keep the Architecture & File Map table up to date if files are added or renamed.
2. **Bump the Version in [`plugin_info.json`](plugin_info.json)**:
   - Increment `"version"` (`0.X.Y`): bump the **minor** version for new features/UI additions, or the **patch** version for bug fixes.
3. **Update [`CHANGELOG.md`](CHANGELOG.md)**:
   - Add a new section at the top (`## vX.Y.Z (YYYY-MM-DD)`) summarizing every feature, fix, and test change.
   - When committing, record or update the commit hash next to the version heading where applicable.

## 3. Verification Before Finishing or Committing
Run these checks in the repository root (`e:\pinokio\api\wan2gp.git\app`) after code edits:

```powershell
env\Scripts\python.exe -m py_compile plugins\studio\service.py plugins\studio\api.py plugins\studio\tests\test_studio.py
node --check plugins\studio\web\js\app.js
env\Scripts\python.exe -m unittest plugins.studio.tests.test_studio
```

- Add or update regression tests in [`tests/test_studio.py`](tests/test_studio.py) for backend behavior changes.

## 4. Git Hygiene
- Only stage `plugins/studio/` files for Studio commits (`git status -sb`).
- Never stage or commit unrelated local plugins (`plugins/ImageSuite-Wan2GP/`, `plugins/Refmods-Studio-For-WanGP/`, `plugins/Video-Editor-For-WanGP/`) or local helper scripts (`pull_latest_main.bat`).
