# Release process

This project uses semantic package versions from `pyproject.toml` and annotated
Git tags named `v<version>` (for example, `v0.2.0`).

Before tagging:

1. Update `pyproject.toml` and add a dated entry to `CHANGELOG.md`.
2. Run the full test suite and `git diff --check`.
3. If publishing a trained adapter, retain its `training_manifest.json`.
   Check its repository revision/dirty flag, source-document hashes, dataset
   hash, base-model fingerprints, and adapter fingerprints.
4. Review the licenses and exact revisions recorded in
   `training-data/README.md`. Do not include ignored local model weights or
   downloaded reference data in a source release unless their licenses and
   distribution terms have been reviewed.
5. Commit the reviewed release contents, then create an annotated tag on that
   commit:

   ```powershell
   git tag -a v0.2.0 -m "Release v0.2.0"
   git show --no-patch --decorate v0.2.0
   ```

6. Publish the tag and release notes only after confirming the tag points to
   the intended commit.

Do not tag a dirty worktree or a commit that does not contain the release
changes. Model training and EDA checks are not a guarantee of electrical or
regulatory correctness; document any remaining review and validation items in
the release notes.
