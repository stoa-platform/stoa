"""Reference the two signed SPDX documents from the published OCI index."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

repository, digest, amd64, arm64 = sys.argv[1:]
package_id = "SPDXRef-OCIIndex"
external_documents = []
relationships = [{"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES", "relatedSpdxElement": package_id}]
for architecture, filename in (("amd64", amd64), ("arm64", arm64)):
    raw = Path(filename).read_bytes()
    document = json.loads(raw)
    identifier = f"DocumentRef-{architecture}"
    external_documents.append({"externalDocumentId": identifier, "spdxDocument": document["documentNamespace"],
                               "checksum": {"algorithm": "SHA256", "checksumValue": hashlib.sha256(raw).hexdigest()}})
    described = set(document.get("documentDescribes", [])) | {
        relation["relatedSpdxElement"] for relation in document.get("relationships", [])
        if relation["spdxElementId"] == document["SPDXID"] and relation["relationshipType"] == "DESCRIBES"
    }
    if not described:
        raise ValueError(f"Missing described image in {architecture} SBOM")
    for item in sorted(described):
        relationships.append({"spdxElementId": package_id, "relationshipType": "CONTAINS", "relatedSpdxElement": f"{identifier}:{item}"})

name = f"{repository}@{digest}"
component = repository.rsplit("/", 1)[1]
result = {
    "spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT",
    "name": name, "documentNamespace": f"https://github.com/stoa-platform/stoa/spdx/{component}/{digest}",
    "creationInfo": {"created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "creators": ["Tool: STOA demo OCI candidate publication"]},
    "packages": [{"SPDXID": package_id, "name": name, "downloadLocation": "NOASSERTION", "filesAnalyzed": False,
                  "copyrightText": "NOASSERTION", "licenseConcluded": "NOASSERTION", "licenseDeclared": "NOASSERTION",
                  "checksums": [{"algorithm": "SHA256", "checksumValue": digest.removeprefix("sha256:")}]}],
    "externalDocumentRefs": external_documents, "relationships": relationships,
}
print(json.dumps(result, indent=2))
