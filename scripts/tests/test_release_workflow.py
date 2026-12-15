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
    publish_steps = publish.split("    steps:\n", 1)[1]
    assert 'github.event.inputs.tag' not in publish_steps


def test_manual_dispatch_still_requires_exact_confirmation_to_publish():
    assert "github.event_name == 'workflow_dispatch'" in WORKFLOW
    assert "github.event.inputs.confirm == github.event.inputs.tag" in WORKFLOW
    assert "github.ref == 'refs/heads/ChatGPT'" in WORKFLOW

def test_release_android_build_reuses_runner_toolchain():
    build = WORKFLOW.split(
        "      - name: Build Android APK and JVM tests\n", 1
    )[1].split("      - name: Install Linux packaging tools\n", 1)[0]
    assert "./gradlew :app:testDebugUnitTest" in build
    assert "./gradlew :app:lintDebug" in build
    assert "./gradlew :app:assembleDebug" in build
    assert "sha256sum continuity-android-debug.apk" in build
    assert "scripts/build-android.sh" not in build
    assert "bootstrap-toolchain.sh" not in build

def test_publish_requires_a_fine_grained_token():
    assert "secrets.RELEASE_TOKEN" in WORKFLOW
    assert "Workflows: write" in WORKFLOW
    assert "GH_TOKEN: ${{ secrets.RELEASE_TOKEN }}" in WORKFLOW

    
PUBLISH_WORKFLOW = (ROOT / ".github/workflows/publish-verified-candidate.yml").read_text()


def test_retained_candidate_publisher_downloads_and_reverifies_before_release():
    assert "branches: [publish/v0.1.0-test.10]" in PUBLISH_WORKFLOW
    assert 'ARTIFACT_RUN_ID: "49447329903"' in PUBLISH_WORKFLOW
    assert "SOURCE_COMMIT: 74d0ba1c887e19857a38b2744923c429580a0108" in PUBLISH_WORKFLOW
    assert "actions: read" in PUBLISH_WORKFLOW
    assert "secrets.RELEASE_TOKEN" in PUBLISH_WORKFLOW
    assert "verify_release.py --local" in PUBLISH_WORKFLOW
    assert "gh release create" in PUBLISH_WORKFLOW
    assert 'verify_release.py "$RELEASE_TAG"' in PUBLISH_WORKFLOW


if __name__ == "__main__":
    test_dedicated_release_push_trigger_is_present()
    test_push_publication_resolves_a_tag_without_workflow_inputs()
    test_manual_dispatch_still_requires_exact_confirmation_to_publish()
    test_release_android_build_reuses_runner_toolchain()
    test_publish_requires_a_fine_grained_token()
    test_retained_candidate_publisher_downloads_and_reverifies_before_release()
