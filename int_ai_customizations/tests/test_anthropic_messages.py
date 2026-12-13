import importlib.util
import unittest
from pathlib import Path


def _load():
    path = Path(__file__).resolve().parents[1] / "models" / "anthropic_messages.py"
    spec = importlib.util.spec_from_file_location("anthropic_messages", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


messages = _load()


class AnthropicMessageTests(unittest.TestCase):
    def test_chat_history_and_prompt_stay_in_order(self):
        body = messages.build_body(
            "claude-sonnet-5-5",
            ["You are a sales assistant.", ""],
            [],
            None,
            None,
            None,
            0.5,
            [
                {"role": "user", "content": "Earlier question"},
                {"role": "assistant", "content": "Earlier answer"},
                {"role": "user", "content": "What is on this PO?"},
            ],
        )
        self.assertEqual(body["model"], "claude-sonnet-5-5")
        self.assertEqual(body["system"], "You are a sales assistant.")
        self.assertNotIn("temperature", body)
        self.assertEqual(body["output_config"]["effort"], "medium")
        self.assertEqual(
            [message["role"] for message in body["messages"]],
            ["user", "assistant", "user"],
        )
        self.assertEqual(body["messages"][2]["content"][0]["text"], "What is on this PO?")

    def test_tool_results_merge_into_one_user_turn(self):
        first = messages.tool_result_message("toolu_1", "found 2")
        second = messages.tool_result_message("toolu_2", "found 1")
        built = messages.build_messages(inputs=[
            {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_1", "name": "search", "input": {}}]},
            first,
            second,
        ])
        self.assertEqual([message["role"] for message in built], ["assistant", "user"])
        self.assertEqual(
            [block["tool_use_id"] for block in built[1]["content"]],
            ["toolu_1", "toolu_2"],
        )

    def test_tools_keep_their_schema_and_skip_json_format(self):
        body = messages.build_body(
            "claude-haiku-5-5",
            [],
            ["Count the orders"],
            {
                "search": (
                    "Search records",
                    True,
                    None,
                    {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
                ),
            },
            None,
            {"type": "object"},
            0.2,
            [],
        )
        self.assertEqual(body["output_config"], {"effort": "low"})
        self.assertNotIn("format", body["output_config"])
        self.assertEqual(body["tools"][0]["name"], "search")
        self.assertEqual(body["tools"][0]["input_schema"]["required"], ["query"])

    def test_schema_is_sent_when_there_are_no_tools(self):
        body = messages.build_body(
            "claude-opus-5-5",
            ["Return JSON"],
            [],
            None,
            None,
            {"type": "object", "properties": {"name": {"type": "string"}}},
            0.8,
            [{"role": "user", "content": "Name the customer"}],
        )
        self.assertEqual(body["output_config"]["effort"], "high")
        self.assertEqual(body["output_config"]["format"]["type"], "json_schema")

    def test_response_with_a_tool_call_keeps_the_tool_and_hides_the_text(self):
        parsed = messages.parse_response({
            "stop_reason": "tool_use",
            "content": [
                {"type": "text", "text": "Looking that up."},
                {"type": "tool_use", "id": "toolu_9", "name": "search", "input": {"query": "PMP"}},
            ],
        })
        self.assertEqual(parsed["texts"], [])
        self.assertEqual(parsed["to_call"], [("search", "toolu_9", {"query": "PMP"})])
        self.assertEqual(parsed["assistant_content"][0]["text"], "Looking that up.")

    def test_plain_text_response_is_returned(self):
        parsed = messages.parse_response({
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": "Two inverters."}],
        })
        self.assertEqual(parsed["texts"], ["Two inverters."])
        self.assertEqual(parsed["to_call"], [])

    def test_image_file_becomes_an_image_block(self):
        built = messages.build_messages(files=[{
            "mimetype": "image/png",
            "value": "abc",
        }])
        self.assertEqual(built[0]["content"][0]["type"], "image")
        self.assertEqual(built[0]["content"][0]["source"]["data"], "abc")


if __name__ == "__main__":
    unittest.main()
