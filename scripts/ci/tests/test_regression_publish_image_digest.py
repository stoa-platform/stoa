"""The publish path must validate and consume content-addressed images."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / '.github/workflows'
SPEC = importlib.util.spec_from_file_location('publish_image_ref', ROOT / 'scripts/ci/publish_image_ref.py')
publisher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publisher)


def workflow(name):
    return yaml.safe_load((WORKFLOWS / f'{name}.yml').read_text())


@pytest.mark.parametrize('name,job', [
    ('reusable-docker-ghcr', 'docker'), ('docker-publish', 'build'),
])
def test_regression_publish_validates_digest_before_consumption(name, job):
    document = workflow(name)
    steps = document['jobs'][job]['steps']
    ids = [step.get('id') for step in steps]
    metadata = next(step for step in steps if step.get('id') == 'meta')['with']
    assert metadata['flavor'] == 'latest=false'
    assert 'latest' not in metadata['tags']
    if name == 'reusable-docker-ghcr':
        build = ids.index('build')
        validate = ids.index('image')
        assert validate == build + 1
        step = steps[validate]
        assert step['run'] == 'python3 -B scripts/ci/publish_image_ref.py'
        assert step['env']['IMAGE_DIGEST'] == '${{ steps.build.outputs.digest }}'
        assert 'continue-on-error' not in step
        assert 'if' not in step
        assert document[True]['workflow_call']['outputs']['image-ref']['value'] == (
            '${{ jobs.docker.outputs.image_ref }}'
        )
        assert document['jobs'][job]['outputs']['image_ref'] == '${{ steps.image.outputs.ref }}'
        assert document['jobs'][job]['outputs']['image_tag'] == (
            '${{ env.IMAGE_NAME }}:${{ inputs.environment }}-${{ github.sha }}'
        )
    else:
        assert ids.index('build') < ids.index('verify-version') < ids.index('push')
        build_step = steps[ids.index('build')]
        assert build_step['with']['load'] is True
        assert build_step['with']['push'] is False
        assert build_step['with']['platforms'] == 'linux/${{ matrix.arch }}'
        assert build_step['with']['build-args'] == '${{ steps.app-version.outputs.build_args }}'
        verify = steps[ids.index('verify-version')]
        assert 'verify_image_version.py --image-tags "$image_id"' in verify['run']
        assert 'continue-on-error' not in verify
        assert 'push_loaded_image.py' in steps[ids.index('push')]['run']
        assert document['jobs'][job]['strategy']['matrix']['arch'] == ['amd64', 'arm64']

        publish = document['jobs']['publish']
        assert publish['needs'] == ['setup', 'build']
        assert "needs.build.result == 'success'" in publish['if']
        consumers = publish['steps']
        index = next(step for step in consumers if step.get('id') == 'index')
        reference = next(step for step in consumers if step.get('id') == 'image')
        sbom = next(step for step in consumers if step.get('name') == 'Generate and sign SPDX SBOMs')
        provenance = next(step for step in consumers if step.get('name') == 'Generate SLSA provenance (attestation)')
        promote = next(step for step in consumers if step.get('name') == 'Publish final tags for the signed object')
        assert [consumers.index(step) for step in (index, reference, sbom, provenance, promote)] == sorted(
            consumers.index(step) for step in (index, reference, sbom, provenance, promote)
        )
        assert reference['env']['IMAGE_DIGEST'] == '${{ steps.index.outputs.digest }}'
        assert provenance['with']['subject-digest'] == '${{ steps.index.outputs.digest }}'
        assert sbom['env']['IMAGE_REF'] == promote['env']['IMAGE_REF'] == '${{ steps.image.outputs.ref }}'
        assert all('continue-on-error' not in step for step in (index, reference, sbom, provenance, promote))


@pytest.mark.parametrize('case', ['missing-arm64', 'wrong-config', 'wrong-index', 'verified'])
def test_publication_requires_exact_native_receipts(tmp_path, monkeypatch, case):
    monkeypatch.chdir(tmp_path)
    publisher.RECEIPTS.mkdir()
    image = 'ghcr.io/team/portal'
    children = {'amd64': 'sha256:' + 'a' * 64, 'arm64': 'sha256:' + 'b' * 64}
    image_id = 'sha256:' + 'c' * 64
    index_digest = 'sha256:' + 'd' * 64
    aliases = [image + ':sha-1234567']
    for arch, digest in children.items():
        if case == 'missing-arm64' and arch == 'arm64':
            continue
        (publisher.RECEIPTS / f'{arch}.json').write_text(json.dumps({
            'revision': '1234567', 'repository': image, 'platform': f'linux/{arch}',
            'digest': digest, 'image_id': image_id, 'tags': aliases,
        }))
    descriptors = [
        {'platform': {'os': 'linux', 'architecture': arch}, 'digest': digest}
        for arch, digest in children.items()
    ]
    if case == 'wrong-index':
        descriptors[1]['digest'] = children['amd64']

    def inspect(ref, *_options):
        if ref.endswith(index_digest):
            return json.dumps({'manifests': descriptors})
        if case == 'wrong-config' and ref.endswith(children['arm64']):
            return json.dumps({'config': {'digest': index_digest}})
        return json.dumps({'config': {'digest': image_id}})

    pushes = []
    monkeypatch.setattr(publisher, 'inspect', inspect)
    monkeypatch.setattr(publisher, 'create', lambda *args: pushes.append(args))
    monkeypatch.setattr(publisher, 'registry_digest', lambda ref: index_digest)
    stage = image + ':test-stage'
    if case != 'verified':
        with pytest.raises(ValueError):
            publisher.stage(image, 'portal', '1234567', 'test-stage')
        assert not publisher.EVIDENCE.exists()
        assert {push[0] for push in pushes} <= {stage}
        return

    assert publisher.stage(image, 'portal', '1234567', 'test-stage') == index_digest
    final = f'{image}@{index_digest}'
    assert pushes == [(stage, *(f'{image}@{child}' for child in children.values()))]
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(tmp_path / 'summary'))
    publisher.promote(final)
    assert pushes[-1] == (aliases[0], final)


def test_regression_docker_publish_gates_release_aliases_to_release_event():
    document = workflow('docker-publish')
    steps = document['jobs']['build']['steps']
    meta_tags = next(step for step in steps if step.get('id') == 'meta')['with']['tags']
    rules = [
        dict(part.strip().split('=', 1) for part in line.strip().split(',') if '=' in part)
        for line in meta_tags.splitlines()
        if line.strip()
    ]
    release_gated = [rule for rule in rules if rule.get('type') in {'match', 'semver'}]
    assert len(release_gated) == 3
    assert sum(1 for rule in release_gated if rule.get('type') == 'match') == 1
    assert sum(1 for rule in release_gated if rule.get('type') == 'semver') == 2
    for rule in release_gated:
        assert rule.get('enable') == "${{ github.event_name == 'release' }}"
    sha_rules = [rule for rule in rules if rule.get('type') == 'sha']
    assert sha_rules == [{'type': 'sha', 'prefix': 'sha-'}]


@pytest.mark.parametrize('name', [
    'control-plane-api-ci', 'control-plane-ui-ci', 'stoa-portal-ci', 'stoa-gateway-ci',
])
def test_regression_deploy_retains_full_commit_tag_contract(name):
    assert workflow(name)['jobs']['deploy']['with']['image-tag'] == (
        '${{ needs.docker.outputs.image-tag }}'
    )


@pytest.mark.parametrize('digest', [
    'sha256:' + 'a' * 64, '', 'latest', 'dev-latest', 'sha256:abc',
    'sha256:' + 'A' * 64, 'sha256:' + 'a' * 64 + '\nref=evil',
])
def test_regression_digest_validation_is_fail_closed(tmp_path, digest):
    output = tmp_path / 'output'
    result = subprocess.run(
        [sys.executable, '-B', str(ROOT / 'scripts/ci/publish_image_ref.py')],
        env={**os.environ, 'IMAGE_NAME': 'ghcr.io/stoa-platform/example',
             'IMAGE_DIGEST': digest, 'GITHUB_OUTPUT': str(output)},
        capture_output=True, text=True, check=False,
    )
    if digest == 'sha256:' + 'a' * 64:
        assert result.returncode == 0, result.stderr
        assert output.read_text() == f'ref=ghcr.io/stoa-platform/example@{digest}\n'
    else:
        assert result.returncode == 1
        assert '::error::Expected a published sha256 image digest' in result.stderr
        assert not output.exists()


@pytest.mark.parametrize('image', [
    '', 'ghcr.io/team/app' + ':latest', 'ghcr.io/team/app' + ':dev-latest',
    'ghcr.io/team/app@sha256:' + 'a' * 64, 'ghcr.io/team/app\nref=evil',
])
def test_regression_rejects_tagged_or_injected_repository(tmp_path, image):
    output = tmp_path / 'output'
    result = subprocess.run(
        [sys.executable, '-B', str(ROOT / 'scripts/ci/publish_image_ref.py')],
        env={**os.environ, 'IMAGE_NAME': image, 'IMAGE_DIGEST': 'sha256:' + 'a' * 64,
             'GITHUB_OUTPUT': str(output)},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1
    assert '::error::Expected an untagged GHCR image repository' in result.stderr
    assert not output.exists()
