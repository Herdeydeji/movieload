"""Status model tests §6-7."""

from movie_agent.types import PipelineResult, StageResult, ResultStatusEnum
from movie_agent.ai.agent import decide_next_action

def test_pass_means_verified():
    r = PipelineResult(status=ResultStatusEnum.PASS, completed_stages=["SEARCH","DETAIL","MEDIA_VALIDATION"], reason=None)
    assert r.status == "PASS"
    d = decide_next_action(r)
    assert d["action"] == "COMPLETE"

def test_partial_human_verification():
    r = PipelineResult(status=ResultStatusEnum.PARTIAL, blocked_stage="MEDIA_RESOLUTION", reason="HUMAN_VERIFICATION_REQUIRED", retryable=False, fallback_available=True, completed_stages=["SEARCH","DETAIL"])
    d = decide_next_action(r)
    assert d["action"] == "REPORT_PARTIAL"
    assert d["retryable"] == False
    assert d["fallback"] == True

def test_partial_retryable_fallback():
    r = PipelineResult(status=ResultStatusEnum.PARTIAL, blocked_stage="SOURCE_HEALTH", reason="DNS_FAILURE", retryable=True, fallback_available=True)
    d = decide_next_action(r)
    assert d["action"] == "FALLBACK_SOURCE"

def test_not_testable():
    r = PipelineResult(status=ResultStatusEnum.NOT_TESTABLE, reason="ffprobe unavailable", retryable=False)
    d = decide_next_action(r)
    assert d["action"] == "REPORT_NOT_TESTABLE"

def test_fail():
    r = PipelineResult(status=ResultStatusEnum.FAIL, reason="parser exception", retryable=False)
    d = decide_next_action(r)
    assert d["action"] == "FAIL"

def test_stage_result_fields():
    s = StageResult(stage="MEDIA_VALIDATION", status="FAIL", reason="html_signature", retryable=False, fallback_available=True, details={"ct":"text/html"})
    assert s.stage == "MEDIA_VALIDATION"
    assert s.fallback_available == True

def test_pipeline_to_compact():
    r = PipelineResult(status="PARTIAL", completed_stages=["SEARCH"], blocked_stage="MEDIA_RESOLUTION", reason="HUMAN_VERIFICATION_REQUIRED", retryable=False, fallback_available=True, candidate_count=2, successful_stage_count=1)
    d = r.to_compact_dict()
    assert d["status"] == "PARTIAL"
    assert d["blocked_stage"] == "MEDIA_RESOLUTION"
    assert d["candidate_count"] == 2
