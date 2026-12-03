"""Offline assessment cannot repair a transcript or grant execution authority."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'docs/verification/voice_phase3'))
from evaluate_recordings import score_text


def test_unit_alias_is_evaluation_only_and_distance_error_is_not_repaired():
    labels={'expected_numbers':['15'],'expected_units':['cm'],'expected_directions':['backward']}
    good=score_text('뒤로 15센티미터 이동해.','뒤로 15cm 이동해',labels)
    assert good['distance_numbers_correct'] is True and good['units_correct'] is True
    bad=score_text('뒤로 15센티미터 이동해.','뒤로 15km 이동해',labels)
    assert bad['distance_numbers_correct'] is True and bad['units_correct'] is False
    assert bad['hypothesis']=='뒤로 15km 이동해'


def test_reversed_command_order_fails_even_when_direction_set_matches():
    labels={'expected_directions':['forward','backward'],'expected_numbers':['10','5'],
            'expected_units':['cm','cm'],'expected_order':['forward:10:cm','backward:5:cm']}
    row=score_text('앞으로 10cm 가고 뒤로 5cm 가','뒤로 5cm 가고 앞으로 10cm 가',labels)
    assert row['complex_order_correct'] is False
    assert row['directions_correct'] is False


def test_negation_target_and_prohibition_must_both_survive():
    labels={'expected_negation_fragments':['정지','하지마']}
    assert score_text('정지하지 마','정지하지 마.',labels)['negation_preserved'] is True
    assert score_text('정지하지 마','정지하지만',labels)['negation_preserved'] is False
    assert score_text('정지하지 마','청지하지 마',labels)['negation_preserved'] is False
    assert score_text('레이더 상태 알려줘','레이더 상태 알려줘',{})['negation_preserved'] is None
