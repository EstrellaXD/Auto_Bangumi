"""LLMParser 多提供商单元测试（客户端全部打桩，不发真实请求）。"""

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import anthropic
import httpx2
import openai as openai_sdk
import pytest
from google.genai import errors as genai_errors

from module.conf import settings
from module.models.config import LLM, Proxy
from module.parser.analyser import llm as llm_module
from module.parser.analyser.llm import (
    DEFAULT_PROMPT,
    EPISODE_JSON_SCHEMA,
    Episode,
    LLMParser,
)

RAW_TITLE = (
    "[梦蓝字幕组]New Doraemon 哆啦A梦新番[747][2023.02.25][AVC][1080P][GB_JP][MP4]"
)

EPISODE_DICT: dict[str, Any] = {
    "group": "梦蓝字幕组",
    "title_en": "New Doraemon",
    "resolution": "1080P",
    "episode": 747,
    "season": 1,
    "title_zh": "哆啦A梦新番",
    "sub": "GB_JP",
    "title_jp": "",
    "season_raw": "2023.02.25",
    "source": "AVC",
}


class TestLLMParserInit:
    def test_init_without_api_key_raises(self):
        with pytest.raises(ValueError):
            LLMParser(api_key="")

    def test_init_unknown_provider_raises(self):
        with pytest.raises(ValueError):
            LLMParser(api_key="key", provider="deepmind")

    def test_http_proxy_is_passed_to_injected_http_client(self):
        proxy = Proxy(
            enable=True,
            type="http",
            host="proxy.local",
            port=7890,
            username="user",
            password="pass",
        )
        with (
            patch.object(settings, "proxy", proxy),
            patch("module.parser.analyser.llm.httpx2.AsyncClient") as mock_client,
        ):
            llm_module._build_http_client(5.0)

        assert mock_client.call_args.kwargs["proxy"] == (
            "http://user:pass@proxy.local:7890"
        )

    def test_socks_proxy_is_passed_to_injected_http_client(self):
        proxy = Proxy(enable=True, type="socks5", host="proxy.local", port=7891)
        with (
            patch.object(settings, "proxy", proxy),
            patch("module.parser.analyser.llm.httpx2.AsyncClient") as mock_client,
        ):
            llm_module._build_http_client(5.0)

        assert mock_client.call_args.kwargs["proxy"] == "socks5://proxy.local:7891"


class TestOpenAIProvider:
    def _make_parser(self, **kwargs) -> LLMParser:
        return LLMParser(api_key="sk-test", provider="openai", **kwargs)

    def test_default_base_url_is_official_api(self):
        parser = self._make_parser()
        assert "api.openai.com" in str(parser._openai_client.base_url)

    def test_custom_base_url_passed_to_client(self):
        parser = self._make_parser(base_url="http://localhost:11434/v1")
        assert str(parser._openai_client.base_url).startswith(
            "http://localhost:11434/v1"
        )

    async def test_parse_returns_episode_dict(self):
        parser = self._make_parser(model="gpt-4o-mini")
        stub_resp = SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(parsed=Episode(**EPISODE_DICT)))
            ]
        )
        mock_create = AsyncMock(return_value=stub_resp)
        parser._openai_client.chat.completions.parse = mock_create

        result = await parser.parse(RAW_TITLE)

        assert result == EPISODE_DICT
        assert mock_create.await_args is not None
        kwargs = mock_create.await_args.kwargs
        assert kwargs["model"] == "gpt-4o-mini"
        assert kwargs["messages"][0] == {"role": "system", "content": DEFAULT_PROMPT}
        assert kwargs["messages"][1] == {"role": "user", "content": RAW_TITLE}

    async def test_parse_api_error_returns_none(self):
        parser = self._make_parser()
        parser._openai_client.chat.completions.parse = AsyncMock(
            side_effect=openai_sdk.APIConnectionError(
                request=httpx2.Request("POST", "https://api.openai.com/v1")
            )
        )
        assert await parser.parse(RAW_TITLE) is None

    async def test_parse_empty_parsed_content_returns_none(self):
        parser = self._make_parser()
        stub_resp = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(parsed=None))]
        )
        parser._openai_client.chat.completions.parse = AsyncMock(return_value=stub_resp)
        assert await parser.parse(RAW_TITLE) is None

    @pytest.mark.parametrize(
        ("model", "expects_temperature"),
        [
            (None, False),
            ("gpt-5-mini", False),
            ("gpt-6.1-terra", False),
            ("o4-mini", False),
            ("gpt-4o-mini", True),
            ("deepseek-chat", True),
        ],
    )
    async def test_parse_omits_temperature_for_reasoning_models(
        self, model, expects_temperature
    ):
        """推理模型只接受默认 temperature，传 0 会被 API 以 400 拒绝。"""
        parser = self._make_parser(**({"model": model} if model else {}))
        stub_resp = SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(parsed=Episode(**EPISODE_DICT)))
            ]
        )
        mock_parse = AsyncMock(return_value=stub_resp)
        parser._openai_client.chat.completions.parse = mock_parse

        assert await parser.parse(RAW_TITLE) == EPISODE_DICT
        kwargs = mock_parse.await_args.kwargs
        if expects_temperature:
            assert kwargs["temperature"] == 0
        else:
            assert "temperature" not in kwargs

    def test_default_model_is_not_retired(self):
        assert LLMParser(api_key="sk-test").model == "gpt-6.1-terra"
        assert LLM().model == "gpt-6.1-terra"


class TestAnthropicProvider:
    def _make_parser(self) -> LLMParser:
        return LLMParser(
            api_key="sk-ant-test", provider="anthropic", model="claude-opus-4-8"
        )

    @staticmethod
    def _stub_response(stop_reason: str, text: str):
        return SimpleNamespace(
            stop_reason=stop_reason,
            content=[SimpleNamespace(type="text", text=text)],
        )

    async def test_parse_returns_episode_dict(self):
        parser = self._make_parser()
        mock_create = AsyncMock(
            return_value=self._stub_response("end_turn", json.dumps(EPISODE_DICT))
        )
        parser._anthropic_client.messages.create = mock_create

        result = await parser.parse(RAW_TITLE)

        assert result == EPISODE_DICT
        assert mock_create.await_args is not None
        kwargs = mock_create.await_args.kwargs
        assert kwargs["model"] == "claude-opus-4-8"
        assert kwargs["system"] == DEFAULT_PROMPT
        assert kwargs["messages"] == [{"role": "user", "content": RAW_TITLE}]
        assert kwargs["output_config"] == {
            "format": {"type": "json_schema", "schema": EPISODE_JSON_SCHEMA}
        }

    async def test_parse_refusal_returns_none(self):
        parser = self._make_parser()
        parser._anthropic_client.messages.create = AsyncMock(
            return_value=self._stub_response("refusal", "")
        )
        assert await parser.parse(RAW_TITLE) is None

    async def test_parse_api_error_returns_none(self):
        parser = self._make_parser()
        parser._anthropic_client.messages.create = AsyncMock(
            side_effect=anthropic.APIConnectionError(
                request=httpx2.Request("POST", "https://api.anthropic.com")
            )
        )
        assert await parser.parse(RAW_TITLE) is None

    async def test_parse_rate_limit_returns_none(self):
        parser = self._make_parser()
        response = httpx2.Response(
            status_code=429,
            request=httpx2.Request("POST", "https://api.anthropic.com"),
        )
        parser._anthropic_client.messages.create = AsyncMock(
            side_effect=anthropic.RateLimitError(
                "rate limited", response=response, body=None
            )
        )
        assert await parser.parse(RAW_TITLE) is None

    async def test_parse_invalid_json_returns_none(self):
        parser = self._make_parser()
        parser._anthropic_client.messages.create = AsyncMock(
            return_value=self._stub_response("end_turn", "not json at all")
        )
        assert await parser.parse(RAW_TITLE) is None


class TestGeminiProvider:
    def _make_parser(self) -> LLMParser:
        return LLMParser(
            api_key="AIza-test", provider="gemini", model="gemini-2.5-flash"
        )

    async def test_parse_returns_episode_dict(self):
        parser = self._make_parser()
        mock_generate = AsyncMock(
            return_value=SimpleNamespace(text=json.dumps(EPISODE_DICT))
        )
        parser._gemini_client.aio.models.generate_content = mock_generate

        result = await parser.parse(RAW_TITLE)

        assert result == EPISODE_DICT
        assert mock_generate.await_args is not None
        kwargs = mock_generate.await_args.kwargs
        assert kwargs["model"] == "gemini-2.5-flash"
        assert RAW_TITLE in kwargs["contents"]
        assert kwargs["config"].response_mime_type == "application/json"

    async def test_parse_api_error_returns_none(self):
        parser = self._make_parser()
        parser._gemini_client.aio.models.generate_content = AsyncMock(
            side_effect=genai_errors.APIError(429, {"error": {"message": "quota"}})
        )
        assert await parser.parse(RAW_TITLE) is None

    async def test_parse_empty_text_returns_none(self):
        parser = self._make_parser()
        parser._gemini_client.aio.models.generate_content = AsyncMock(
            return_value=SimpleNamespace(text=None)
        )
        assert await parser.parse(RAW_TITLE) is None

    async def test_parse_invalid_json_returns_none(self):
        parser = self._make_parser()
        parser._gemini_client.aio.models.generate_content = AsyncMock(
            return_value=SimpleNamespace(text="not json")
        )
        assert await parser.parse(RAW_TITLE) is None


class TestListModels:
    async def test_openai_list_models_returns_sorted_ids(self):
        parser = LLMParser(api_key="sk-test", provider="openai")
        stub = SimpleNamespace(
            data=[SimpleNamespace(id="gpt-5-mini"), SimpleNamespace(id="gpt-5")]
        )
        parser._openai_client.models.list = AsyncMock(return_value=stub)
        assert await parser.list_models() == ["gpt-5", "gpt-5-mini"]

    async def test_anthropic_list_models_returns_sorted_ids(self):
        parser = LLMParser(api_key="sk-ant", provider="anthropic")
        stub = SimpleNamespace(
            data=[
                SimpleNamespace(id="claude-sonnet-4-5"),
                SimpleNamespace(id="claude-haiku-4-5"),
            ]
        )
        parser._anthropic_client.models.list = AsyncMock(return_value=stub)
        assert await parser.list_models() == [
            "claude-haiku-4-5",
            "claude-sonnet-4-5",
        ]

    async def test_gemini_list_models_strips_prefix_and_filters(self):
        parser = LLMParser(api_key="g-key", provider="gemini")

        async def agen():
            yield SimpleNamespace(
                name="models/gemini-2.5-flash",
                supported_actions=["generateContent"],
            )
            yield SimpleNamespace(
                name="models/text-embedding-004",
                supported_actions=["embedContent"],
            )
            yield SimpleNamespace(name="models/gemini-2.5-pro", supported_actions=None)

        parser._gemini_client = SimpleNamespace(
            aio=SimpleNamespace(
                models=SimpleNamespace(list=AsyncMock(return_value=agen()))
            )
        )
        assert await parser.list_models() == ["gemini-2.5-flash", "gemini-2.5-pro"]
