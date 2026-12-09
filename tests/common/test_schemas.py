import pytest
from pydantic import ValidationError

from secure_agent.common.schemas import ChatRequest, ChatResponse, Step


def test_request_strips_message():
    assert ChatRequest(session_id="s", message="  df -h  ").message == "df -h"


@pytest.mark.parametrize("message", ["", "   ", "\n\t"])
def test_request_rejects_blank_message(message):
    with pytest.raises(ValidationError):
        ChatRequest(session_id="s", message=message)


def test_request_rejects_blank_session():
    with pytest.raises(ValidationError):
        ChatRequest(session_id=" ", message="hi")


def test_response_steps_default_to_empty_and_are_not_shared():
    a, b = ChatResponse(reply="x"), ChatResponse(reply="y")
    a.steps.append(Step(command="ls", exit_code=0, duration_s=0.1))
    assert b.steps == []


def test_step_rejects_negative_duration():
    with pytest.raises(ValidationError):
        Step(command="ls", exit_code=0, duration_s=-1)


def test_response_round_trips_through_json():
    r = ChatResponse(reply="ok", steps=[Step(command="ls", exit_code=0, stdout="a\nb", duration_s=0.1)])
    assert ChatResponse.model_validate_json(r.model_dump_json()) == r
