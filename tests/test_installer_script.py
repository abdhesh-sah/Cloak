# tests/test_installer_script.py: cheap guards on the installer script, which CI cannot build.
from pathlib import Path

ISS = (Path(__file__).parent.parent / "installer" / "cloak.iss").read_text(encoding="utf-8")


def test_app_id_never_changes():
    # Changing it would make Windows treat every upgrade as a different program.
    assert "AppId={{939E7AFF-85DC-4D44-B03B-FFD27F4DE73A}" in ISS


def test_installs_per_user_without_admin_rights():
    assert "PrivilegesRequired=lowest" in ISS
    assert "DefaultDirName={autopf}\\Cloak" in ISS


def test_shell_integration_is_delegated_to_the_program_and_is_silent():
    assert 'Parameters: "install-shell --quiet"' in ISS
    assert 'Parameters: "uninstall-shell --quiet"' in ISS
    assert "RunOnceId" in ISS


def test_uninstall_only_removes_cloaks_own_files():
    deletes = [line for line in ISS.splitlines() if line.startswith("Type:")]
    assert deletes == ['Type: filesandordirs; Name: "{localappdata}\\Cloak"']


def test_everything_the_installer_needs_exists():
    root = Path(__file__).parent.parent
    for rel in ("LICENSE", "assets/cloak.ico"):
        assert (root / rel).is_file(), rel
