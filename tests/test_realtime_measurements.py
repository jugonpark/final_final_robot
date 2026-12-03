"""Units and long gaps in reported real-time measurements must remain truthful."""
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'docs/verification/voice_phase4'))
from analyze import display_rates,stats


def test_display_fps_uses_monotonic_seconds_and_retains_long_gap():
    rates=display_rates([{'mono':10.0},{'mono':10.2},{'mono':12.2}])
    assert rates==pytest.approx([5,.5])
    assert stats(rates)['n']==2 and stats(rates)['max']==pytest.approx(5)
