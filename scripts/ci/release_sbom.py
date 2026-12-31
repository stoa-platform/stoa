#!/usr/bin/env python3
"""Validate and name the SPDX SBOMs attached to GitHub releases.

release_sbom.py check FILE NAME VERSION   validate a Syft source SBOM
release_sbom.py metadata VERSION APP_VERSION
                                          check the output of `helm show chart`,
                                          read on stdin
release_sbom.py chart ARCHIVE VERSION     describe a Helm chart archive; reads
                                          the rendered manifests on stdin
release_sbom.py verify-chart FILE ARCHIVE VERSION
                                          check a published chart SBOM against
                                          the published archive and manifests
"""

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

IMAGE = re.compile(r"^\s*(?:-\s+)?image:\s*[\"']?([^\s\"']+)[\"']?\s*$", re.M)
PINNED = re.compile(r"([a-z0-9][a-z0-9./_-]*)(?::[\w.-]+)?@sha256:([0-9a-f]{64})", re.ASCII)
DATE = "%Y-%m-%dT%H:%M:%SZ"
UNKNOWN = dict.fromkeys(("downloadLocation", "copyrightText", "licenseConcluded", "licenseDeclared"), "NOASSERTION")


def require(condition, message):
    if not condition:
        raise SystemExit(f"::error::{message}")


def described(raw, label):
    """Return the document and the packages it describes."""
    document = json.loads(raw)
    require(str(document.get("spdxVersion", "")).startswith("SPDX-2."), f"{label} is not an SPDX document")
    roots = {r["relatedSpdxElement"] for r in document["relationships"]
             if r["spdxElementId"] == "SPDXRef-DOCUMENT" and r["relationshipType"] == "DESCRIBES"}
    packages = [p for p in document["packages"] if p["SPDXID"] in roots]
    require(len(packages) == 1, f"{label} does not describe exactly one object")
    return document, packages[0]


def source_sbom(raw, name, version):
    """Check a Syft scan of the released sources, including its locked dependencies."""
    document, root = described(raw, f"Source SBOM of {name}")
    require((root["name"], root.get("versionInfo")) == (name, version), f"Source SBOM does not describe {name} {version}")
    require(len(document["packages"]) > 1, f"Source SBOM of {name} lists no dependency")
    return raw


def image_sboms(archive, proof, name):
    """Read the SBOMs that were attested with the published image, bound by digest."""
    result = {}
    digests = {**proof["children"], "index": proof["ref"].split("@")[1]}
    for kind, digest in digests.items():
        member = f"evidence/{kind}.spdx.json"
        require(archive.namelist().count(member) == 1, f"Missing {kind} image SBOM for {name}")
        raw = archive.read(member)
        document, root = described(raw, f"{kind} image SBOM of {name}")
        checksums = [c["checksumValue"] for c in root.get("checksums", []) if c["algorithm"] == "SHA256"]
        require(checksums == [digest.removeprefix("sha256:")], f"{kind} image SBOM of {name} describes another image")
        result[f"image-{kind}"] = raw
    linked = {r["externalDocumentId"]: r["checksum"]["checksumValue"] for r in document["externalDocumentRefs"]}
    require(linked == {f"DocumentRef-{arch}": hashlib.sha256(result[f"image-{arch}"]).hexdigest()
                       for arch in proof["children"]}, f"Index SBOM of {name} does not match its platform SBOMs")
    return result


def chart_sbom(archive, version, manifests):
    """Describe the chart archive and the images it deploys with default values."""
    digest = hashlib.sha256(archive).hexdigest()
    images = sorted(set(IMAGE.findall(manifests)))
    require(images, "The chart renders no image")
    packages = [{"SPDXID": "SPDXRef-Chart", "name": "stoa-platform", "versionInfo": version, "filesAnalyzed": False,
                 "checksums": [{"algorithm": "SHA256", "checksumValue": digest}], **UNKNOWN,
                 "licenseDeclared": "Apache-2.0"}]
    relationships = [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                      "relatedSpdxElement": "SPDXRef-Chart"}]
    for number, image in enumerate(images, 1):
        match = PINNED.fullmatch(image)
        require(match, f"Image {image} is not pinned by digest")
        repository, sha = match.groups()
        packages.append({
            "SPDXID": f"SPDXRef-Image-{number}", "name": repository, "versionInfo": f"sha256:{sha}",
            "filesAnalyzed": False, "primaryPackagePurpose": "CONTAINER", **UNKNOWN,
            "checksums": [{"algorithm": "SHA256", "checksumValue": sha}],
            "externalRefs": [{
                "referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl",
                "referenceLocator": f"pkg:oci/{repository.split('/')[-1]}@sha256%3A{sha}?repository_url={repository}",
            }],
        })
        relationships.append({"spdxElementId": "SPDXRef-Chart", "relationshipType": "DEPENDS_ON",
                              "relatedSpdxElement": f"SPDXRef-Image-{number}"})
    return {
        "spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"stoa-platform-{version}",
        "documentNamespace": f"https://github.com/stoa-platform/stoa/spdx/helm-v{version}/{digest}",
        "creationInfo": {"created": datetime.now(timezone.utc).strftime(DATE),
                         "creators": ["Tool: STOA chart publisher"]},
        "packages": packages, "relationships": relationships,
    }


def check_chart_metadata(shown, version, app_version):
    """Check the metadata inside a chart archive, because its file name proves nothing."""
    for key, expected in (("name", "stoa-platform"), ("version", version), ("appVersion", app_version)):
        # Dependencies and maintainers also have names. Only unindented keys describe the chart.
        values = re.findall(rf"^{key}:[ \t]*(.*?)[ \t]*$", shown, re.M)
        require(len(values) == 1, f"Chart archive metadata must contain {key} exactly once")
        value = re.sub(r"""^(["'])(.*)\1$""", r"\2", values[0])
        require(value == expected, f"Chart archive has {key} {value!r} instead of {expected!r}")


def comparable(raw):
    """Return the canonical text of a chart SBOM without its creation date, which must be valid."""
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "Chart SBOM contains a duplicate key")
        return dict(pairs)

    try:
        document = json.loads(raw, object_pairs_hook=unique)
        created = document["creationInfo"].pop("created")
        # The round trip rejects forms that strptime tolerates, such as missing zeros.
        valid = datetime.strptime(created, DATE).strftime(DATE) == created
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        raise SystemExit("::error::Chart SBOM is not valid JSON with a creation date") from error
    require(valid, "Chart SBOM has an invalid creation date")
    # Text keeps apart values that Python considers equal, such as 0, 0.0 and false.
    return json.dumps(document, sort_keys=True)


def verify_chart_sbom(raw, archive, version, manifests):
    """Check that a chart SBOM is the one generated for this archive, except for its creation date."""
    expected = json.dumps(chart_sbom(archive, version, manifests))
    require(comparable(raw) == comparable(expected), f"Chart SBOM does not match the published archive of {version}")
    print(f"Chart SBOM verified for {version}")


def main(args):
    if len(args) == 4 and args[0] == "check":
        source_sbom(Path(args[1]).read_bytes(), args[2], args[3])
    elif len(args) == 3 and args[0] == "metadata":
        check_chart_metadata(sys.stdin.read(), args[1], args[2])
    elif len(args) == 3 and args[0] == "chart":
        print(json.dumps(chart_sbom(Path(args[1]).read_bytes(), args[2], sys.stdin.read()), indent=2))
    elif len(args) == 4 and args[0] == "verify-chart":
        verify_chart_sbom(Path(args[1]).read_bytes(), Path(args[2]).read_bytes(), args[3], sys.stdin.read())
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
