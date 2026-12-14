# Drift

Drift is a standalone repository change tool inspired by fleet-wide change workflows.
A **track** is a repeatable operation across an explicitly selected set of repositories.
The first track, **dotnet-inventory**, reports declared .NET target frameworks and previews descriptor updates. It does not need Backstage running, Copilot, or GitHub credentials.

## Run the starter

Requires Python 3.11 or later.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python drift.py preview --workspace example --manifest example/track.yaml
python -m unittest -v
```

Point `--workspace` at a directory with pre-staged checkouts, and copy the example manifest.
Each repository path is relative to that workspace. Each mapped project and optional descriptor
path is relative to the checkout. Repositories without a verified mapping remain unmeasured;
a test project, SDK in global.json, or second service never supplies the mapped service's version.

The JSON includes per-component statuses, project evidence (file, property and literal value), sorted frameworks and a proposed unified diff. No checkout files are modified.
Use an organisation-owned annotation key in real configurations. Its semicolon-delimited
value represents **declared target frameworks**, not installed SDK, built image or deployed runtime.
Missing descriptors are inventory-only; this track never creates one.

The static parser recognises straightforward literal project declarations and explicitly
defers custom imports, conditional properties, build props/targets, missing files and unknown
formats. It does not run MSBuild or .NET and cannot reproduce full project evaluation.
The YAML preview is semantic and may reformat the file or drop comments; do not feed
its diffs to a publisher as-is. Each preview should be reviewed.

## Runtime boundary

The Dockerfile packages the same CLI as a non-root worker. Mount the staged input read-only, then invoke the same preview command; JSON is emitted to standard output. Example:

```sh
docker build -t drift:dev .
docker run --rm --network none -v "$PWD/example:/input:ro" drift:dev \
  preview --workspace /input --manifest /input/track.yaml
```

This is a local first slice, not an AKS deployment. Next: pin checkout SHAs and persist
per-repository outcomes; give an AKS Job one immutable repository input; add bounded rollout
and re-try of individual jobs. Build approval and PR publishing separately, with short-lived
repo-scoped credentials unavailable to workers. No service or external access is provisioned.
