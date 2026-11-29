"""The run loop's own contract: budget, request limits, settings, capabilities."""

from __future__ import annotations

import unittest
from unittest import mock

from pydantic_ai.capabilities import RetryOnModelErrors
from pydantic_ai.models.test import TestModel

from agentcore import config, lifecycle, provider
from agentcore.context.compaction import ContextManager
from tests.fakes import make_runtime


class UsageLimitsTest(unittest.TestCase):
    def test_no_request_cap_by_default(self):
        # pydantic-ai defaults request_limit to 50, which a 6h task exceeds.
        self.assertIsNone(lifecycle._usage_limits().request_limit)
        self.assertIsNone(config.MAX_MODEL_REQUESTS)

    def test_token_limits_are_left_open(self):
        limits = lifecycle._usage_limits()
        self.assertIsNone(limits.input_tokens_limit)
        self.assertIsNone(limits.output_tokens_limit)
        self.assertIsNone(limits.total_tokens_limit)


class BudgetTest(unittest.TestCase):
    def test_wrap_up_is_reserved(self):
        self.assertEqual(lifecycle._agent_budget(3600.0), 3600.0 - config.WRAP_UP_SEC)

    def test_short_budget_is_not_negative(self):
        self.assertGreaterEqual(lifecycle._agent_budget(60.0), 5.0)

    def test_unlimited_task_stays_unlimited(self):
        self.assertIsNone(lifecycle._agent_budget(None))


class ModelSettingsTest(unittest.TestCase):
    def test_settings_carry_tokens_and_timeouts(self):
        settings = lifecycle._model_settings()
        self.assertEqual(settings["max_tokens"], config.MAX_OUTPUT_TOKENS)
        self.assertEqual(settings["timeout"], config.REQUEST_TIMEOUT)
        self.assertEqual(settings["request_timeout"], config.MODEL_REQUEST_TIMEOUT)

    def test_no_reasoning_effort_unless_configured(self):
        self.assertNotIn("extra_body", lifecycle._model_settings())


class HttpTimeoutTest(unittest.TestCase):
    def test_http_client_timeout_covers_a_stalled_read(self):
        timeout = provider.http_timeout()
        self.assertEqual(timeout.read, config.REQUEST_TIMEOUT)
        self.assertEqual(timeout.connect, config.MODEL_CONNECT_TIMEOUT)

    def test_model_build_uses_an_explicit_http_client(self):
        patched = mock.patch.object(config, "BASE_URL", "http://localhost:4000/v1")
        patched.start()
        self.addCleanup(patched.stop)
        model = provider.build_model()
        client = model.client
        self.assertEqual(client.timeout.read, config.REQUEST_TIMEOUT)


class CapabilityTest(unittest.TestCase):
    def test_context_manager_and_retries_are_installed(self):
        kinds = [type(capability) for capability in lifecycle.build_capabilities()]
        self.assertIn(ContextManager, kinds)
        self.assertIn(RetryOnModelErrors, kinds)

    def test_agent_builds_with_the_task_tools(self):
        runtime = make_runtime()
        with mock.patch.object(
            provider, "build_model", lambda: TestModel(call_tools=[])
        ):
            agent = lifecycle.build_agent(runtime)
        self.assertIsNotNone(agent)


class RequirementFlagTest(unittest.TestCase):
    def test_requirements_are_on_by_default(self):
        self.assertTrue(config.REQUIREMENTS)

if __name__ == "__main__":
    unittest.main()
