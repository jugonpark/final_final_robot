"""Ultralytics CPU initialization must not undo the controller's measured budget."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pytest


def test_cpu_predictor_initialization_preserves_two_thread_budget(tmp_path):
    torch=pytest.importorskip('torch')
    pytest.importorskip('ultralytics')
    from ultralytics.utils.torch_utils import select_device
    from python_controller.vision.person_detector import PersonDetector
    weights=tmp_path/'weights.pt';weights.write_bytes(b'test-only model factory')
    settings={'model_path':str(weights),'device':'cpu','tracker':'bytetrack.yaml','confidence':.35,'image_size':480}
    def track(image,**kwargs):
        # Exercise the real library initializer that formerly reset CPU threads to 8.
        select_device(kwargs['device'],verbose=False)
        return [SimpleNamespace(boxes=None)]
    previous=torch.get_num_threads()
    try:
        torch.set_num_threads(3)
        with patch('ultralytics.YOLO',return_value=SimpleNamespace(track=track)):
            detector=PersonDetector(settings);assert detector.detect(None,1)==()
        assert torch.get_num_threads()==2
        assert settings['device']=='cpu' and settings['image_size']==480
    finally:torch.set_num_threads(previous)
