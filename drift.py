"""Drift: generate review-only repository track proposals."""
import argparse
import difflib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

FIELDS = {"TargetFramework", "TargetFrameworks", "TargetFrameworkVersion"}


def within(root, relative):
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"path must be relative and confined: {relative}")
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"path escapes workspace: {relative}")
    return target


def frameworks(repo, filename):
    path = within(repo, filename)
    if path.suffix.lower() not in {".csproj", ".fsproj", ".vbproj"}:
        raise ValueError("not a recognised .NET project file")
    for directory in (path.parent, *path.parent.parents):
        if not directory.is_relative_to(repo):
            break
        for name in ("Directory.Build.props", "Directory.Build.targets", "Directory.Build.rsp"):
            if (directory / name).exists():
                raise ValueError(f"build customisation needs review: {name}")
    source = path.read_text(encoding="utf-8-sig")
    if len(source) > 1_000_000 or re.search(r"<!\s*(DOCTYPE|ENTITY)", source, re.I):
        raise ValueError("oversized XML or prohibited DTD")
    root = ET.fromstring(source)
    tag = lambda node: node.tag.split("}")[-1]
    if tag(root) != "Project" or root.get("Condition") or any(tag(n) == "Import" for n in root.iter()):
        raise ValueError("custom project or import needs review")
    candidates = [n for n in root.iter() if tag(n) in FIELDS]
    if len(candidates) != 1:
        raise ValueError("expected one explicit framework declaration")
    node = candidates[0]
    if not any(tag(g) == "PropertyGroup" and not g.get("Condition") and node in list(g) for g in root):
        raise ValueError("conditional or nested framework declaration")
    if node.attrib or len(node):
        raise ValueError("nonliteral framework declaration")
    value = (node.text or "").strip()
    if tag(node) == "TargetFrameworkVersion":
        if not re.fullmatch(r"v[1-4]\.\d(?:\.\d)?", value):
            raise ValueError("unrecognised legacy framework")
        versions = ["net" + value[1:].replace(".", "")]
    else:
        versions = [x.strip() for x in value.split(";")]
        if (tag(node) == "TargetFramework" and len(versions) != 1) or not all(
            re.fullmatch(r"net(?:standard|coreapp)?\d+(?:\.\d+)?(?:-[a-z][a-z0-9]*(?:\.\d+)*)?", x)
            for x in versions
        ):
            raise ValueError("unrecognised or nonliteral target framework")
    return {"path": filename, "property": tag(node), "value": value}, sorted(set(versions))


def component_id(entity):
    metadata = entity.get("metadata") or {}
    return f"{entity.get('kind', '').lower()}:{metadata.get('namespace', 'default')}/{metadata.get('name', '')}"


def track(workspace, config):
    if config.get("track") != "dotnet-inventory":
        raise ValueError("expected track: dotnet-inventory")
    key = config["annotation"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z0-9.-]+/[A-Za-z0-9._-]+", key):
        raise ValueError("expected an organisation-prefixed annotation key")
    reports = []
    names = set()
    for spec in config["repositories"]:
        name = spec["name"]
        if name in names:
            raise ValueError(f"duplicate repository: {name}")
        names.add(name)
        report = {"repository": name, "components": [], "diff": ""}
        reports.append(report)
        try:
            repo = within(workspace, spec["path"])
            if not repo.is_dir():
                raise ValueError("checkout not found")
            descriptor = spec.get("descriptor", "catalog-info.yaml")
            catalog = within(repo, descriptor)
            before = catalog.read_text(encoding="utf-8") if catalog.is_file() else None
            entities = list(yaml.safe_load_all(before)) if before is not None else []
            seen = set()
            for mapping in spec.get("components", []):
                ref = mapping["ref"]
                item = {"component": ref, "project": mapping["project"]}
                report["components"].append(item)
                if ref in seen:
                    raise ValueError(f"duplicate component mapping: {ref}")
                seen.add(ref)
                try:
                    evidence, versions = frameworks(repo, mapping["project"])
                    item.update(evidence=evidence, target_frameworks=versions)
                    if before is None:
                        item["status"] = "inventory-only"
                        continue
                    matches = [e for e in entities if isinstance(e, dict) and component_id(e) == ref]
                    if len(matches) != 1 or not ref.startswith("component:"):
                        raise ValueError("no unique matching Component")
                    annotations = matches[0]["metadata"].setdefault("annotations", {})
                    if not isinstance(annotations, dict):
                        raise ValueError("unexpected annotations structure")
                    value = ";".join(versions)
                    if annotations.get(key) == value:
                        item["status"] = "unchanged"
                    else:
                        annotations[key] = value
                        item["status"] = "proposed"
                except (OSError, ValueError, ET.ParseError) as exc:
                    item.update(status="review", reason=str(exc))
            if not seen:
                report["reason"] = "no explicit component mappings"
            if any(i["status"] == "proposed" for i in report["components"]):
                after = yaml.safe_dump_all(entities, sort_keys=False, allow_unicode=True)
                report["diff"] = "".join(difflib.unified_diff(
                    before.splitlines(keepends=True), after.splitlines(keepends=True),
                    f"a/{descriptor}", f"b/{descriptor}",
                ))
        except (OSError, TypeError, AttributeError, ValueError, yaml.YAMLError) as exc:
            report.update(reason=str(exc), diff="")
    return {"track": config["track"], "mode": "preview", "repositories": reports}


def main():
    parser = argparse.ArgumentParser(prog="drift")
    parser.add_argument("command", choices=["preview"])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        result = track(args.workspace.resolve(), yaml.safe_load(args.manifest.read_text(encoding="utf-8")))
    except (OSError, AttributeError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"drift: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
