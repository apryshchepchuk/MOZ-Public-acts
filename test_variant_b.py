import os, unittest, base64, tempfile
from pathlib import Path
from unittest.mock import patch
import consultations as c


def project(*labels):
    return dict(
        title="Проєкт",
        files=[
            dict(label=l, url=f"https://moz.gov.ua/{i}.pdf")
            for i, l in enumerate(labels)
        ],
    )


class Test(unittest.TestCase):
    def test_table(self):
        r = project(
            "Проєкт постанови",
            "ЗМІНИ",
            "ПОЯСНЮВАЛЬНА ЗАПИСКА",
            "ПОРІВНЯЛЬНА ТАБЛИЦЯ",
            "Довідка",
            "Аналіз регуляторного впливу",
            "Фінансово-економічні розрахунки",
        )
        self.assertEqual([x["role"] for x in c.plan(r)], ["table", "act"])

    def test_new(self):
        r = project(
            "Проект наказу",
            "Пояснювальна записка",
            "Зміни",
            "Порядок",
            "Додаток до аналізу регуляторного впливу",
        )
        self.assertEqual([x["role"] for x in c.plan(r)], ["act", "changes", "annex"])

    def test_unknown(self):
        r = project("Проєкт постанови", "Файл 1")
        c.plan(r)
        self.assertIn("blocked", r)

    def test_api(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            c, "OUT", Path(tmp)
        ), patch.dict(os.environ, GEMINI_API_KEY="fake"), patch.object(
            c.requests, "post"
        ) as post:
            r = project(
                "Проєкт постанови", "Порівняльна таблиця", "Пояснювальна записка"
            )
            files = c.plan(r)
            for i, f in enumerate(files):
                f.update(path=str(i), pages=[8, 1][i])
                (c.OUT / f["path"]).write_bytes(f["role"].encode())
            post.return_value.status_code = 200
            post.return_value.json.return_value = {
                "usageMetadata": {"totalTokenCount": 123},
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": "Тест"}]}}
                ],
            }
            c.analyze(r, files, True, dict(calls=0, limit=1, remaining=8))
            post.assert_not_called()
            r.pop("blocked")
            budget = dict(calls=0, limit=1, remaining=60)
            c.analyze(r, files, True, budget)
            self.assertEqual(r["usageMetadata"]["totalTokenCount"], 123)
            self.assertEqual(r["summary"], "Тест")
            c.analyze(r, files, True, budget)
            post.assert_called_once()
            parts = post.call_args.kwargs["json"]["contents"][0]["parts"]
            self.assertEqual(
                [
                    base64.b64decode(x["inlineData"]["data"])
                    for x in parts
                    if "inlineData" in x
                ],
                [b"table", b"act"],
            )


if __name__ == "__main__":
    unittest.main()
