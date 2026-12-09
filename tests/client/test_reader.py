from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from secure_agent.client.reader import PromptReader


def test_prompt_reader_returns_typed_line():
    with create_pipe_input() as inp, create_app_session(input=inp, output=DummyOutput()):
        reader = PromptReader(["/help", "/exit"], lambda: "mock")
        inp.send_text("check disk\r")
        assert reader.read() == "check disk"
