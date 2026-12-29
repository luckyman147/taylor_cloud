"""Unit tests for is_llm_configured helper in app.llm."""

from unittest.mock import patch
from app.llm import LLMConfig, is_llm_configured


class TestIsLlmConfigured:
    """Tests for validating whether an LLM is configured."""

    def test_empty_provider_returns_false(self):
        config = LLMConfig(provider="", model="gpt-4o", api_key="sk-test")
        assert is_llm_configured(config) is False

    def test_empty_model_returns_false(self):
        config = LLMConfig(provider="openai", model="", api_key="sk-test")
        assert is_llm_configured(config) is False

    def test_whitespace_model_returns_false(self):
        config = LLMConfig(provider="openai", model="   ", api_key="sk-test")
        assert is_llm_configured(config) is False

    def test_cloud_provider_missing_api_key_returns_false(self):
        config = LLMConfig(provider="openai", model="gpt-4o", api_key="")
        assert is_llm_configured(config) is False

    def test_cloud_provider_with_key_and_model_returns_true(self):
        config = LLMConfig(provider="openai", model="gpt-4o", api_key="sk-test")
        assert is_llm_configured(config) is True

    def test_local_provider_without_key_returns_true(self):
        config = LLMConfig(provider="ollama", model="llama3", api_key="")
        assert is_llm_configured(config) is True

    def test_local_provider_empty_model_returns_false(self):
        config = LLMConfig(provider="ollama", model="", api_key="")
        assert is_llm_configured(config) is False

    def test_openai_compatible_without_key_returns_true(self):
        config = LLMConfig(provider="openai_compatible", model="local-model", api_key="")
        assert is_llm_configured(config) is True

    def test_none_config_reads_from_get_llm_config(self):
        with patch("app.llm.get_llm_config") as mock_get:
            mock_get.return_value = LLMConfig(provider="openai", model="gpt-4o", api_key="sk-test")
            assert is_llm_configured() is True
            mock_get.assert_called_once()
