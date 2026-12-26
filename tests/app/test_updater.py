from pathlib import Path

from cornet.app import updater

SPARKLE = Path(__file__).resolve().parents[2] / "vendor/sparkle/Sparkle.framework"   # parents[2]: the repository root


def test_no_framework_means_no_op():
    assert updater.start(Path("/nonexistent/Sparkle.framework")) is False
    assert updater.available() is False   # run from source: no bundle, no framework
    assert updater.check_for_updates() is False


def test_the_real_framework_loads_its_controller_class():
    import objc
    if not SPARKLE.exists():
        import pytest
        pytest.skip("run scripts/fetch_sparkle.sh first")
    namespace: dict = {}
    objc.loadBundle("Sparkle", namespace, bundle_path=str(SPARKLE))
    assert "SPUStandardUpdaterController" in namespace
