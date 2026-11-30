"""scripts/real_roundtrip_v2.py and scripts/live_tailscale_v2.py never touch a real profile's keychain file.

Run as they are, they use per-run test profiles ``secure-input-test-<hex>`` and a keychain folder under /tmp (never
``~/Library/Keychains``); plugin items are read back from that profile's file, and the files are deleted at the end
(card t_e5f5a534 S1-S6).
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import sys
from pathlib import Path

from conftest import REPO_ROOT

SCRIPTS = REPO_ROOT / "scripts"
RT = SCRIPTS / "real_roundtrip_v2.py"
LIVE = SCRIPTS / "live_tailscale_v2.py"
REAL_PROFILE = r"""["'](?:default|worker|sage)["']"""


def load_rt():
    spec = importlib.util.spec_from_file_location("real_roundtrip_v2_under_test", RT)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(str(SCRIPTS))
    return mod


def test_no_real_profile_name_is_written_in_either_script():
    for path in (RT, LIVE):
        text = path.read_text(encoding="utf-8")
        for pattern in (rf"target_profile\W{{1,4}}{REAL_PROFILE}", rf"\bprofile\W{{1,4}}{REAL_PROFILE}",
                        rf"profiles[\"']\s*/\s*{REAL_PROFILE}"):
            assert not re.search(pattern, text), (path.name, pattern)


def test_the_profiles_are_test_profiles_made_per_run():
    rt = load_rt()
    assert rt.TP.startswith("secure-input-test-") and rt.TP2.startswith("secure-input-test-") and rt.TP != rt.TP2
    assert re.fullmatch(r"secure-input-test-[0-9a-f]{8}", rt.TP)
    assert load_rt().TP != rt.TP  # a new pair every run


def test_the_keychain_folder_is_a_temp_folder_not_the_default():
    rt = load_rt()
    folder = rt.keychain_dir()
    try:
        assert str(folder).startswith(("/tmp/", "/private/tmp/"))
        default = Path("~/Library/Keychains").expanduser()
        assert folder.resolve() != default.resolve() and default not in folder.resolve().parents
        assert ".hermes" not in folder.parts
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_the_storage_process_uses_that_folder_and_counts_both_security_modules():
    text = RT.read_text(encoding="utf-8")
    boot = load_rt().BOOT
    assert "keychain_file.default_keychain_dir = lambda" in boot
    assert "keychain._run = _timed(keychain._run)" in boot and "keychain_file._run = _timed(keychain_file._run)" in boot
    assert '"1_save_calls_4"' in text and "1_save_calls_3" not in text


def test_plugin_items_are_read_from_the_profile_file_and_files_are_deleted():
    text = RT.read_text(encoding="utf-8")
    assert "def kc_equal(service: str, account: str, expected: str, profile: str | None = None)" in text
    assert "delete-keychain" in text and "TEST_FILE_PREFIX" in text
    live = LIVE.read_text(encoding="utf-8")
    assert "rt.TP" in live and "rt.delete_profile_keychains()" in live


def test_existing_targets_are_overwritten_only_when_asked():
    text = RT.read_text(encoding="utf-8")
    assert text.count("overwrite=True") >= 2
    assert '"7_would_overwrite_refused"' in text
