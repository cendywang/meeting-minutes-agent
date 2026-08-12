from __future__ import annotations

import unittest

from pipeline.common import extract_json_loose


class ExtractJsonLooseTests(unittest.TestCase):
    def test_parses_fenced_json(self) -> None:
        payload = extract_json_loose('```json\n{"key_points":[{"point":"ok"}]}\n```')
        self.assertEqual(payload["key_points"][0]["point"], "ok")

    def test_repairs_unescaped_inner_ascii_quotes(self) -> None:
        raw = """```json
{
  "key_points": [
    {
      "point": "计划先针对"场景美术师"单一岗位训练模型，内部分9级，可整理历史简历与项目数据",
      "evidence": {"quote": "比如说我们岗位可能也就从一个岗位开始训练", "line_no": 232}
    }
  ]
}
```"""
        payload = extract_json_loose(raw)
        self.assertEqual(
            payload["key_points"][0]["point"],
            "计划先针对「场景美术师」单一岗位训练模型，内部分9级，可整理历史简历与项目数据",
        )
        self.assertEqual(payload["key_points"][0]["evidence"]["line_no"], 232)

    def test_keeps_valid_escaped_quotes(self) -> None:
        payload = extract_json_loose(r'{"point":"他说\"你好\""}')
        self.assertEqual(payload["point"], '他说"你好"')


if __name__ == "__main__":
    unittest.main()
