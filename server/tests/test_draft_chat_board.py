"""The whiteboard in the new-ticket chat: payload bounds, prompt, image hand-off and the bot's board ops."""

from __future__ import annotations

import base64

from api_helpers import R
from test_api_integration import live  # noqa: F401  (fixture)

from mifal.draft_chat import build_prompt
from mifal.runtime.ports import AgentResult
from mifal.schemas import BoardPayload, DraftChatRequest

from api_helpers import ctx_of

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 32).decode()


def _el(i: int, **kw):
    return {"id": f"e{i}", "type": "rectangle", "text": "box", "x": 1, "y": 2, "w": 10, "h": 10, **kw}


def test_prompt_has_whiteboard_section_only_when_board_has_content():
    empty = DraftChatRequest(title="T", board=BoardPayload())
    assert "# Whiteboard" not in build_prompt(empty)
    req = DraftChatRequest(title="T", board=BoardPayload(elements=[_el(1)]))
    prompt = build_prompt(req)
    assert "# Whiteboard" in prompt and '"id": "e1"' in prompt and "board.png" not in prompt
    assert "board.png" in build_prompt(req, has_image=True)


def test_too_many_elements_is_422(live):
    body = {"title": "x", "board": {"elements": [_el(i) for i in range(201)]}}
    assert live.post(f"{R}/issues/draft/chat", json=body).status_code == 422


def test_oversize_image_is_422(live):
    body = {"title": "x", "board": {"elements": [], "image_png_b64": "A" * 2_000_001}}
    assert live.post(f"{R}/issues/draft/chat", json=body).status_code == 422


def test_fake_bot_draws_when_the_board_is_sent(live):
    body = {"title": "x", "board": {"elements": [_el(1)]}}
    res = live.post(f"{R}/issues/draft/chat", json=body)
    assert res.status_code == 200, res.text
    ops = res.json()["board_ops"]
    assert [o["kind"] for o in ops] == ["rect", "ellipse", "arrow"]
    assert ops[2]["from"] == "fake_a" and ops[2]["to"] == "fake_b"


def test_no_board_means_no_ops(live):
    res = live.post(f"{R}/issues/draft/chat", json={"title": "x"})
    assert res.json()["board_ops"] == []


def _spy(live, structured):
    seen = []

    class Spy:
        async def run(self, req, on_trace):
            seen.append(req)
            if req.tools:
                assert (req.cwd / "board.png").read_bytes().startswith(b"\x89PNG")
            return AgentResult(status="ok", structured=structured)

    ctx_of(live).runtime.ports.agents = Spy()
    return seen


def test_image_gives_the_agent_read_and_more_turns(live):
    seen = _spy(live, {"reply": "ok"})
    live.post(f"{R}/issues/draft/chat", json={"title": "x", "board": {"elements": [], "image_png_b64": PNG}})
    live.post(f"{R}/issues/draft/chat", json={"title": "x", "board": {"elements": [_el(1)]}})
    assert seen[0].tools == ["Read"] and "board.png" in seen[0].prompt
    assert seen[1].tools == [] and seen[1].max_turns < seen[0].max_turns


def test_bad_image_is_ignored(live):
    seen = _spy(live, {"reply": "ok"})
    live.post(f"{R}/issues/draft/chat", json={"title": "x", "board": {"elements": [], "image_png_b64": "not png!"}})
    assert seen[0].tools == []


def test_ops_are_cleaned_dropping_bad_arrows_and_redacting_text(live):
    ops = [
        {"kind": "rect", "id": "a", "text": " Api "},
        {"kind": "arrow", "from": "a", "to": "e1"},  # e1 is on the board
        {"kind": "arrow", "from": "a", "to": "ghost"},  # unknown
        {"kind": "arrow", "from": "a"},  # no end
    ]
    _spy(live, {"reply": "ok", "board_ops": ops})
    res = live.post(f"{R}/issues/draft/chat", json={"title": "x", "board": {"elements": [_el(1)]}})
    out = res.json()["board_ops"]
    assert [o["kind"] for o in out] == ["rect", "arrow"] and out[0]["text"] == "Api"
