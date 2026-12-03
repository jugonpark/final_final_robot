"""Lightweight configuration for execution; importing it never loads a model SDK."""
import os
from dotenv import dotenv_values

from python_controller.execution.control_lease import ESP32_COMMAND_PORT, ESP32_TELEMETRY_PORT
from python_controller.execution.motion_executor import HEARTBEAT_S
from python_controller.planning.validator import PlanError


def load_environment(reader=dotenv_values):
    return {**{key: value for key, value in reader('.env', interpolate=False).items()
               if value is not None}, **os.environ}


def motion_timeout(config):
    try:
        if (int(config.get('ESP32_COMMAND_PORT', ESP32_COMMAND_PORT)) != ESP32_COMMAND_PORT
                or int(config.get('ESP32_TELEMETRY_PORT', ESP32_TELEMETRY_PORT)) != ESP32_TELEMETRY_PORT
                or float(config.get('LLM_LINEAR_SPEED_CM_S', 5)) != 5
                or float(config.get('LLM_HEARTBEAT_S', HEARTBEAT_S)) != HEARTBEAT_S):
            raise ValueError
        timeout = float(config.get('LLM_TELEMETRY_TIMEOUT_S', .8))
        if not .4 <= timeout <= .8:
            raise ValueError
    except ValueError:
        raise PlanError('INVALID_ESP32_OR_TIMING_SETTING') from None
    return timeout
