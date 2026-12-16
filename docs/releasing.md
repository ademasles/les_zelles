# Releasing

A release is made by pushing a tag. The `Release` workflow then checks, builds,
signs and publishes everything; nothing is built on a laptop.

## Steps

1. On `main`, set the version in `pyproject.toml` and give its section in
   `CHANGELOG.md` a date: `## [0.2.0] - 2027-01-15`. A section still marked
   "unreleased" stops the release.
2. Merge that change, then tag the merge commit and push the tag:

   ```sh
   git tag -s v0.2.0 -m "Zeal 0.2.0"
   git push origin v0.2.0
   ```

3. Watch the `Release` workflow. It:
   - checks the tag is `v` + the project version and the changelog section is dated,
     then runs the tests and the extraction quality gate;
   - builds the wheel and the source archive, writes a CycloneDX SBOM of what the
     wheel installs, and signs build provenance for all three and an SBOM
     attestation for the wheel;
   - installs the wheel on Linux, Windows and macOS and runs the smoke test
     (`.github/scripts/smoke.py`): the server starts, serves the interface, reads a
     sample CCTP and gives its recap workbook. CI runs the same test on every change;
   - builds and pushes the Docker image to `ghcr.io/ademasles/zeal` tagged
     `0.2.0` and `0.2`, with BuildKit provenance and SBOM, a CycloneDX SBOM of the
     image, and signed provenance and SBOM attestations stored with the image;
   - creates the GitHub release with the changelog section as notes and the
     wheel, archive and both SBOMs attached.

The image package on GitHub Container Registry starts private. Make it public in
the package's settings if clients pull it without a GitHub account.

## Checking a release

Anyone can check that a file or the image was built by this repository's
workflow from the tagged commit:

```sh
gh attestation verify zeal-0.2.0-py3-none-any.whl --repo ademasles/zeal
gh attestation verify oci://ghcr.io/ademasles/zeal:0.2.0 --repo ademasles/zeal
```

## If a release fails

Fix the cause on `main`, delete the tag (`git push --delete origin v0.2.0` and
`git tag -d v0.2.0`) and tag again. Once a release is published, never move its
tag: publish the next patch version instead.
