"""The approved execution path must not cold-import a remote model SDK."""
from pathlib import Path
import subprocess
import sys
import pytest


def test_motion_configuration_import_does_not_load_remote_sdk():
    script='''import sys
class NoSDK:
 def find_spec(self,fullname,*args):
  if fullname.split('.')[0] in ('openai','httpx','rich'):raise AssertionError('execution configuration imported '+fullname)
sys.meta_path.insert(0,NoSDK())
from python_controller.llm.environment import motion_timeout
assert motion_timeout({})==.8
'''
    result=subprocess.run([sys.executable,'-c',script],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr


def test_existing_motion_timing_validation_is_preserved():
    from python_controller.llm.environment import motion_timeout
    from python_controller.planning.validator import PlanError
    assert motion_timeout({'LLM_TELEMETRY_TIMEOUT_S':'.4'})==.4
    for setting in ({'LLM_TELEMETRY_TIMEOUT_S':'.9'},{'LLM_TELEMETRY_TIMEOUT_S':'.3'},
                    {'ESP32_COMMAND_PORT':'9999'},{'LLM_LINEAR_SPEED_CM_S':'6'},{'LLM_HEARTBEAT_S':'.2'}):
        with pytest.raises(PlanError,match='INVALID_ESP32_OR_TIMING_SETTING'):motion_timeout(setting)
