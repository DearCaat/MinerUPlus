"""A script option that names no file fails before any work, naming the option and where the script is now."""
import pytest
from mineru_plus import config


def test_missing_script_names_option_and_renamed_place(tmp_path):
    new = tmp_path / "agents" / "skills" / "calling-models" / "scripts"
    new.mkdir(parents=True)
    (new / "tool-call.py").write_text("")
    old = tmp_path / "agents" / "skills" / "executing-model-combinations" / "scripts" / "tool-call.py"
    spec = config.Spec("primary_reader", "cfg.json", {"tool_call": str(old)})
    with pytest.raises(config.ConfigError) as e:
        spec.require_file("tool_call")
    m = str(e.value)
    assert "primary_reader" in m and "'tool_call'" in m and str(new / "tool-call.py") in m
    assert config.Spec("r", "c", {"tool_call": str(new / "tool-call.py")}).require_file("tool_call") == str(new / "tool-call.py")
