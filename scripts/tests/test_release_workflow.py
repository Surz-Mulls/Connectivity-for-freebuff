"""Regression tests for release-candidate workflow_dispatch and push publication paths."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github/workflows/release-candidate.yml").read_text()


def test_dedicated_release_push_trigger_is_present():
    assert "branches: [release/v0.1.0-test.10]" in WORKFLOW
    assert "github.event_name == 'push'" in WORKFLOW
    assert "refs/heads/release/v0.1.0-test.10" in WORKFLOW


def test_push_publication_resolves_a_tag_without_workflow_inputs():
    assert "RELEASE_TAG: ${{ github.event.inputs.tag || 'v0.1.0-test.10' }}" in WORKFLOW
    publish = WORKFLOW.split("  publish:\n", 1)[1]
    assert 'path: dist/release/${{ env.RELEASE_TAG }}' in publish
    assert '--local "dist/release/$RELEASE_TAG"' in publish
    assert 'tag="$RELEASE_TAG"' in publish
    assert 'tools/verify_release.py "$RELEASE_TAG"' in publish
    publish_steps = publish.split("    steps:\\n", 1)[1]
    assert 'github.event.inputs.tag' not in publish_steps


def test_manual_dispatch_still_requires_exact_confirmation_to_publish():
    assert "github.event_name == 'workflow_dispatch'" in WORKFLOW
    assert "github.event.inputs.confirm == github.event.inputs.tag" in WORKFLOW
    assert "github.ref == 'refs/heads/ChatGPT'" in WORKFLOW
