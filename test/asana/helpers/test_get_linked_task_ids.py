from src.asana.helpers import get_linked_task_ids

from test.impl.builders import builder, build
from test.impl.base_test_case_class import BaseClass
from functools import reduce


class TestGetLinkedTaskIds(BaseClass):
    def test_gets_many_task_ids(self):
        task_ids = {"1", "2", "3", "4", "5", "6", "7", "8", "9"}
        url_list = [
            f"https://app.asana.com/0/1162076285812014/{id}/f " for id in task_ids
        ]
        url_string = reduce(lambda url_str, url: url_str + url, url_list)
        pull_request = build(
            builder.pull_request().body(
                f"Blah blah blah\nblah\n                Asana tasks:\n{url_string}"
            )
        )

        self.assertCountEqual(get_linked_task_ids(pull_request), task_ids)

    def test_gets_many_task_ids_newline(self):
        task_ids = {"1", "2", "3", "4", "5", "6", "7", "8", "9"}
        url_list = [
            f"https://app.asana.com/0/1162076285812014/{id}/f " for id in task_ids
        ]
        url_string = reduce(lambda url_str, url: url_str + "\n" + url, url_list)
        pull_request = build(
            builder.pull_request().body(
                f"Blah blah blah\nblah\n                Asana tasks:\n{url_string}"
            )
        )

        self.assertCountEqual(get_linked_task_ids(pull_request), task_ids)

    def test_gets_many_task_ids_after_leading_blank_line(self):
        task_ids = {"1", "2", "3"}
        url_list = [
            f"https://app.asana.com/0/1162076285812014/{id}/f " for id in task_ids
        ]
        url_string = reduce(lambda url_str, url: url_str + "\n" + url, url_list)
        pull_request = build(
            builder.pull_request().body(
                f"Blah blah blah\nblah\n                Asana tasks:\n\n{url_string}"
            )
        )

        self.assertCountEqual(get_linked_task_ids(pull_request), task_ids)

    def test_does_not_register_after_blank_line_following_urls(self):
        pull_request = build(
            builder.pull_request().body(
                "Asana tasks:\n"
                "https://app.asana.com/0/1162076285812014/1/f\n"
                "\n"
                "https://app.asana.com/0/1162076285812014/2/f\n"
            )
        )

        self.assertCountEqual(get_linked_task_ids(pull_request), {"1"})

    def test_gets_same_line_and_continuation_task_ids(self):
        pull_request = build(
            builder.pull_request().body(
                "### Summary\n"
                "Fixes a bug.\n\n"
                "Asana tasks: https://app.asana.com/1/12345/task/111, "
                "https://app.asana.com/1/12345/project/999/task/222?focus=true\n"
                "- https://app.asana.com/0/0/333\n\n"
                "CC: @reviewer\n"
            )
        )

        self.assertCountEqual(get_linked_task_ids(pull_request), {"111", "222", "333"})

    def test_gets_v1_task_and_ticket_ids_without_comment_or_session_ids(self):
        pull_request = build(
            builder.pull_request().body(
                "Asana tasks:\n"
                "- https://app.asana.com/1/12345/project/999/task/111/comment/777?focus=true\n"
                "- https://app.asana.com/1/12345/dev/space/999/development/ticket/222/agentSession/888\n"
                "- https://app.asana.com/1/12345/project/999/list\n"
                "- https://app.asana.com/0/555/list\n"
            )
        )

        self.assertCountEqual(get_linked_task_ids(pull_request), {"111", "222"})

    def test_gets_markdown_and_html_links_without_non_asana_numbers(self):
        pull_request = build(
            builder.pull_request().body(
                "Asana tasks: [Step 2](https://app.asana.com/1/12345/project/999/task/111)\n"
                '- 1. <a href="https://app.asana.com/0/444/444">10. Follow-up</a>\n'
                "- Fixes #456 https://github.com/org/repo/pull/789\n"
            )
        )

        self.assertCountEqual(get_linked_task_ids(pull_request), {"111", "444"})

    def test_handles_template_html_comments(self):
        pull_request = build(
            builder.pull_request().body(
                "<!--\n"
                "Keep `Asana tasks:` outside collapsible notes.\n"
                "-->\n\n"
                "Asana tasks: <!-- Add urls -->\n"
                "<!-- WARNING: links note -->\n"
                "https://app.asana.com/0/0/111\n"
            )
        )
        self.assertCountEqual(get_linked_task_ids(pull_request), {"111"})

        pull_request_comment_between_urls = build(
            builder.pull_request().body(
                "<!-- inline --> Summary text\n"
                "Asana tasks: https://app.asana.com/1/12345/task/111 <!-- Add urls -->\n"
                "<!-- WARNING: links note -->\n"
                "https://app.asana.com/1/12345/task/222\n"
                "<!-- trailing comment -->\n\n"
                "Related: [Other](https://app.asana.com/0/0/888)\n"
            )
        )
        self.assertCountEqual(
            get_linked_task_ids(pull_request_comment_between_urls), {"111", "222"}
        )

    def test_handles_header_variants(self):
        for header in (
            "Asana task:",
            "Asana Task:",
            "**Asana tasks:**",
            "### Asana tasks:",
        ):
            with self.subTest(header=header):
                pull_request = build(
                    builder.pull_request().body(
                        f"{header} https://app.asana.com/1/12345/task/123"
                    )
                )
                self.assertCountEqual(get_linked_task_ids(pull_request), {"123"})

    def test_ignores_sgtm_sync_line_and_na_header(self):
        pull_request_with_sync = build(
            builder.pull_request().body(
                "Asana tasks: https://app.asana.com/1/12345/task/111?focus=true\n"
                "Pull Request synchronized with [Asana task](https://app.asana.com/0/0/999)\n"
            )
        )
        self.assertCountEqual(get_linked_task_ids(pull_request_with_sync), {"111"})

        pull_request_empty_before_sync = build(
            builder.pull_request().body(
                "Asana tasks:\n\n"
                "Pull Request synchronized with [Asana task](https://app.asana.com/0/0/999)\n"
            )
        )
        self.assertCountEqual(get_linked_task_ids(pull_request_empty_before_sync), [])

        pull_request_na = build(
            builder.pull_request().body(
                "Asana tasks: N/A\nhttps://app.asana.com/0/0/777\n"
            )
        )
        self.assertCountEqual(get_linked_task_ids(pull_request_na), [])

    def test_returns_empty_list_if_no_asana_tasks_line(self):
        pull_request = build(builder.pull_request().body(f"Blah blah blah\nblah\n"))

        self.assertCountEqual(get_linked_task_ids(pull_request), [])

    def test_returns_empty_list_if_no_linked_tasks(self):
        pull_request = build(
            builder.pull_request().body(f"Blah blah blah\nblah\nAsana tasks:")
        )

        self.assertCountEqual(get_linked_task_ids(pull_request), [])

    def test_returns_empty_list_for_malformed_description(self):
        pull_request = build(
            builder.pull_request().body(f"Blah blah blah\nblah\nAsana tasks:\neng jank")
        )

        self.assertCountEqual(get_linked_task_ids(pull_request), [])


if __name__ == "__main__":
    from unittest import main as run_tests

    run_tests()
