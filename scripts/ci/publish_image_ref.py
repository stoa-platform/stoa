#!/usr/bin/env python3
"""Stage and promote verified manifests, or export a validated GHCR digest reference."""

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
REPOSITORY = re.compile(r"ghcr\.io/[a-z0-9._-]+/[a-z0-9._/-]+")
EVIDENCE = Path("evidence")
RECEIPTS = Path("receipts")


def inspect(ref, *options):
    return subprocess.check_output(
        ["docker", "buildx", "imagetools", "inspect", *options, ref], text=True,
    )


def create(ref, *sources):
    subprocess.run(
        ["docker", "buildx", "imagetools", "create", "--prefer-index=false", "--tag", ref, *sources],
        check=True,
    )


def registry_digest(ref):
    return inspect(ref, "--format", "{{.Manifest.Digest}}").strip()


def stage(image, service, revision, staging_tag):
    platforms = ("amd64",) if service == "keycloak" else ("amd64", "arm64")
    if set(RECEIPTS.glob("*.json")) != {RECEIPTS / f"{arch}.json" for arch in platforms}:
        raise ValueError(f"{service}: one verified receipt is required for each of {platforms}")
    children = {}
    aliases = None
    for arch in platforms:
        receipt = json.loads((RECEIPTS / f"{arch}.json").read_text())
        if (receipt["revision"], receipt["repository"], receipt["platform"]) != (
            revision, image, f"linux/{arch}",
        ):
            raise ValueError(f"{service}: unexpected {arch} receipt identity")
        digest = receipt["digest"]
        if not DIGEST.fullmatch(digest) or not DIGEST.fullmatch(receipt["image_id"]):
            raise ValueError(f"{service}: invalid {arch} manifest or config digest")
        manifest = json.loads(inspect(f"{image}@{digest}", "--raw"))
        if manifest.get("config", {}).get("digest") != receipt["image_id"]:
            raise ValueError(f"{service}: {arch} manifest is not the verified image")
        children[arch] = digest
        tags = receipt["tags"]
        if not tags or any(
            not re.fullmatch(re.escape(image) + r":[\w][\w.-]{0,127}", tag, re.ASCII) for tag in tags
        ):
            raise ValueError(f"{service}: invalid final tags")
        if aliases is not None and tags != aliases:
            raise ValueError(f"{service}: platform receipts disagree on final tags")
        aliases = tags

    digest = children["amd64"]
    if len(children) > 1:
        if len(set(children.values())) != len(platforms):
            raise ValueError(f"{service}: platforms cannot share a runnable manifest")
        candidate = f"{image}:{staging_tag}"
        create(candidate, *(f"{image}@{child}" for child in children.values()))
        digest = registry_digest(candidate)
        if not DIGEST.fullmatch(digest):
            raise ValueError(f"{service}: invalid staged index digest")
        index = json.loads(inspect(f"{image}@{digest}", "--raw"))
        descriptors = sorted(
            (entry["platform"]["os"], entry["platform"]["architecture"], entry["digest"])
            for entry in index["manifests"]
        )
        if descriptors != sorted(("linux", arch, child) for arch, child in children.items()):
            raise ValueError(f"{service}: the staged index changed the verified platform manifests")

    EVIDENCE.mkdir(exist_ok=True)
    (EVIDENCE / "publication.json").write_text(json.dumps({
        "revision": revision, "ref": f"{image}@{digest}", "children": children, "tags": aliases,
    }, indent=2) + "\n")
    return digest


def promote(ref):
    publication = json.loads((EVIDENCE / "publication.json").read_text())
    if publication["ref"] != ref:
        raise ValueError("Final image does not match the staged publication")
    _, digest = ref.rsplit("@", 1)
    for tag in publication["tags"]:
        create(tag, ref)
        if registry_digest(tag) != digest:
            raise ValueError(f"{tag}: final tag changed the verified digest")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        summary.write(f"### Published image\n\n`{ref}`\n\n")
        summary.writelines(f"- `{tag}`\n" for tag in publication["tags"])


def index_sbom(ref):
    package_id = "SPDXRef-OCIIndex"
    external_documents = []
    relationships = [
        {"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES", "relatedSpdxElement": package_id},
    ]
    for arch in ("amd64", "arm64"):
        raw = (EVIDENCE / f"{arch}.spdx.json").read_bytes()
        document = json.loads(raw)
        identifier = f"DocumentRef-{arch}"
        external_documents.append({
            "externalDocumentId": identifier, "spdxDocument": document["documentNamespace"],
            "checksum": {"algorithm": "SHA256", "checksumValue": hashlib.sha256(raw).hexdigest()},
        })
        described = set(document.get("documentDescribes", [])) | {
            relation["relatedSpdxElement"] for relation in document.get("relationships", [])
            if relation["spdxElementId"] == document["SPDXID"] and relation["relationshipType"] == "DESCRIBES"
        }
        if not described:
            raise ValueError(f"No described image in the {arch} SBOM")
        relationships.extend({
            "spdxElementId": package_id, "relationshipType": "CONTAINS",
            "relatedSpdxElement": f"{identifier}:{item}",
        } for item in sorted(described))

    return {
        "spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT",
        "name": ref, "documentNamespace": f"https://{ref.replace('@', '/spdx/')}",
        "creationInfo": {"created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "creators": ["Tool: STOA image publisher"]},
        "packages": [{
            "SPDXID": package_id, "name": ref, "downloadLocation": "NOASSERTION", "filesAnalyzed": False,
            "copyrightText": "NOASSERTION", "licenseConcluded": "NOASSERTION", "licenseDeclared": "NOASSERTION",
            "checksums": [{"algorithm": "SHA256", "checksumValue": ref.rsplit("sha256:", 1)[1]}],
        }],
        "externalDocumentRefs": external_documents, "relationships": relationships,
    }


def write_output(name, value):
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        output.write(f"{name}={value}\n")


def main():
    args = sys.argv[1:]
    if args and args[0] == "index-sbom":
        print(json.dumps(index_sbom(args[1]), indent=2))
        return
    if args and args[0] == "promote":
        promote(args[1])
        return
    image = os.environ.get("IMAGE_NAME", "")
    if not REPOSITORY.fullmatch(image):
        sys.exit("::error::Expected an untagged GHCR image repository")
    if args == ["stage"]:
        staging_tag = f"verified-index-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
        write_output("digest", stage(image, os.environ["SERVICE"], os.environ["GITHUB_SHA"], staging_tag))
        return
    if args:
        sys.exit("::error::Unknown image publication command")
    digest = os.environ.get("IMAGE_DIGEST", "")
    if not DIGEST.fullmatch(digest):
        sys.exit("::error::Expected a published sha256 image digest")
    write_output("ref", f"{image}@{digest}")


if __name__ == "__main__":
    main()
