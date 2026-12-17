# Instructions for AI assistants

Follow these steps whenever you change files in this repository.

## 1. Choose the version bump

Pick the highest level that applies to the whole set of changes:

- **major**: breaks existing behaviour or saved data in `~/.kurt`, or needs a manual migration.
- **minor**: adds a new feature, command, provider or API route.
- **patch**: fixes a bug, or changes performance, wording or styling.
- **none**: only docs, comments, CI or developer tooling changed.

For **none**, skip steps 2 and 3.

## 2. Set the new version

Read the current version in `VERSION.txt`, apply the bump and write the new `x.y.z` to that file. It contains only the version number.
Do not write the version anywhere else. The package, the CLI and the MCP client all read it from this file.
Bump once per delivery. If the top version in `CHANGELOG.md` has not been pushed yet, add to it instead of bumping again. Ask if you cannot tell.

## 3. Write the changelog

Add a section at the top of `CHANGELOG.md`, below the title, in this format:

    ## [x.y.z] - YYYY-MM-DD

    ### Added
    - One line per change, written for a reader of the release page.

Use `Added`, `Changed`, `Fixed`, `Removed` or `Security`, and only the headings you need.
The `x.y.z` must match `VERSION.txt`. Describe only changes actually made. Do not include secrets or personal data.

## 4. Deliver

- Output only the modified files, keeping their repository paths, and a comment-free `git_commands.txt`. When the version was bumped, always include `VERSION.txt` and `CHANGELOG.md`.
- In `git_commands.txt`, for each file put `git add <file>` then `git commit` with a detailed message for that file. No co-author or session tags.
- End with a single `git push`, so the release is built from the complete change.
- A new top-level Python module must also be listed in `py-modules` in `pyproject.toml`.

## 5. Releases

`.github/workflows/release.yml` runs when a push to `main` changes `VERSION.txt` or `CHANGELOG.md`. It:

1. Checks that `VERSION.txt` matches the top `CHANGELOG.md` section.
2. Publishes the changelog section as the GitHub release `vx.y.z`, unless that release already exists.

- Do not create tags or releases by hand.
- Only the top section is released, so push each version before starting the next.
- The workflow must not commit or push to the repository.
- Do not add build, packaging, publishing or deploy steps to the workflow.