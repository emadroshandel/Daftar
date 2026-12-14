import json
import httpx
from daftar.config import LLMConfig
from daftar.llm import LLMClient


def _client(backend, handler):
    c = LLMClient(LLMConfig(backend=backend, base_url="http://x"))
    c.http = httpx.Client(base_url="http://x", transport=httpx.MockTransport(handler))
    return c


def test_ollama_json_and_think_strip():
    seen = {}
    def h(req):
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"message": {"content": '<think>hmm</think>```json\n{"kind":"diary"}\n```'}})
    c = _client("ollama", h)
    assert c.chat_json("s", "u", {"type": "object"}) == {"kind": "diary"}
    assert seen["think"] is False and seen["format"] == {"type": "object"} and seen["stream"] is False


def test_openai_backend():
    def h(req):
        assert req.url.path == "/v1/chat/completions"
        body = json.loads(req.content)
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        return httpx.Response(200, json={"choices": [{"message": {"content": "hello"}}]})
    assert _client("openai", h).chat("s", "u") == "hello"
