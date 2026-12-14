"""Offline tests for recipe response parsing."""

import json
import unittest

from meaf_agents.recipe_picker.output import (
    content_to_text,
    parse_agent_output,
)


ANSWER = {
    "artifacts": [
        {
            "recipe_id": "org.openrewrite.java.migrate.UpgradeToJava21",
            "artifact_path": (
                "src/main/resources/META-INF/rewrite/java-version-21.yml"
            ),
            "artifact_link": (
                "https://github.com/openrewrite/rewrite-migrate-java/"
                "blob/main/src/main/resources/META-INF/rewrite/"
                "java-version-21.yml"
            ),
            "reason": "Recipe found in search evidence.",
            "match": "exact",
            "confidence": "high",
        }
    ],
    "notes": "Check the recipe before applying it.",
}


class RecipeOutputTests(unittest.TestCase):

    def test_plain_string_remains_supported(self):
        result = parse_agent_output(json.dumps(ANSWER))
        self.assertEqual(result, ANSWER)

    def test_mistral_text_block_list(self):
        response = [
            {
                "type": "text",
                "text": json.dumps(ANSWER),
            }
        ]

        self.assertEqual(parse_agent_output(response), ANSWER)

    def test_multiple_string_fragments(self):
        response = json.dumps(ANSWER)

        result = parse_agent_output([
            response[:22],
            response[22:],
        ])

        self.assertEqual(result, ANSWER)

    def test_multiple_text_block_fragments(self):
        response = json.dumps(ANSWER)

        blocks = [
            {
                "type": "text",
                "text": response[:22],
            },
            {
                "type": "text",
                "text": response[22:],
            },
        ]

        self.assertEqual(parse_agent_output(blocks), ANSWER)

    def test_fenced_json_in_blocks(self):
        response = [
            {
                "type": "text",
                "text": "```json\n" + json.dumps(ANSWER) + "\n```",
            }
        ]

        self.assertEqual(parse_agent_output(response), ANSWER)

    def test_reasoning_and_tool_blocks_are_ignored(self):
        response = [
            {
                "type": "reasoning",
                "text": "This is not the final answer.",
            },
            {
                "type": "tool_use",
                "input": {
                    "artifacts": ["invented"],
                },
            },
            {
                "type": "text",
                "text": json.dumps(ANSWER),
            },
        ]

        self.assertEqual(parse_agent_output(response), ANSWER)

    def test_empty_and_unsupported_content_returns_no_recipes(self):
        values = [
            None,
            [],
            42,
            [{"type": "image", "source": {}}],
            [{"type": "text", "text": None}],
        ]

        for value in values:
            with self.subTest(value=value):
                result = parse_agent_output(value)

                self.assertEqual(result["artifacts"], [])
                self.assertIsInstance(result["notes"], str)

    def test_json_array_is_not_a_recipe_result(self):
        result = parse_agent_output([
            {
                "type": "text",
                "text": "[]",
            }
        ])

        self.assertEqual(result["artifacts"], [])
        self.assertIn("required object shape", result["notes"])

    def test_invalid_artifact_items_are_ignored(self):
        response = {
            "artifacts": [
                None,
                "wrong",
                ANSWER["artifacts"][0],
            ]
        }

        result = parse_agent_output(json.dumps(response))

        self.assertEqual(result["artifacts"], ANSWER["artifacts"])

    def test_dictionary_text_and_output_text_blocks(self):
        self.assertEqual(
            content_to_text({"text": "OK"}),
            "OK",
        )

        self.assertEqual(
            content_to_text({
                "type": "output_text",
                "text": "OK",
            }),
            "OK",
        )


if __name__ == "__main__":
    unittest.main()
