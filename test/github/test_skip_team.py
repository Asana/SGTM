import time
from unittest.mock import patch
from uuid import uuid4

import src.aws.dynamodb_client as dynamodb_client
import src.github.controller as github_controller
import src.github.graphql.client as github_graphql_client
from test.impl.builders import builder
from test.impl.mock_dynamodb_test_case import MockDynamoDbTestCase

ORG = "Asana"
STALE_AGE = github_controller._TEAM_STORED_FRESH_SECONDS + 60


class SkipTeamTest(MockDynamoDbTestCase):
    def setUp(self):
        super().setUp()
        github_controller._team_members_cache.clear()
        self.team_slug = f"team-{uuid4().hex}"
        slug_patcher = patch.object(
            github_controller, "SGTM_FEATURE__SKIP_TEAM_SLUG", self.team_slug
        )
        slug_patcher.start()
        self.addCleanup(slug_patcher.stop)

    def _pull_request(self, author: str, reviewers=(), reviews=()):
        return (
            builder.pull_request()
            .author(builder.user(author))
            .requested_reviewers([builder.user(r) for r in reviewers])
            .reviews([builder.review().author(builder.user(r)) for r in reviews])
            .repository_owner(ORG)
            .build()
        )

    def _map_asana_users(self, handles):
        patcher = patch(
            "src.aws.s3_client.get_asana_domain_user_id_from_github_handle",
            side_effect=lambda handle: "gid" if handle in handles else None,
        )
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def _store(self, members, age_seconds):
        dynamodb_client.put_team_members(
            ORG, self.team_slug, members, int(time.time()) - age_seconds
        )

    @patch.object(github_graphql_client, "get_team_members")
    def test_fetches_from_github_and_stores_when_nothing_stored(self, get_mock):
        get_mock.return_value = ["alice"]

        self.assertTrue(
            github_controller._should_skip_task_creation(self._pull_request("alice"))
        )

        get_mock.assert_called_once_with(ORG, self.team_slug)
        members, _ = dynamodb_client.get_team_members(ORG, self.team_slug)
        self.assertEqual(members, ["alice"])

    @patch.object(github_graphql_client, "get_team_members")
    def test_uses_fresh_stored_list_without_calling_github(self, get_mock):
        self._store(["alice"], age_seconds=10)

        self.assertTrue(
            github_controller._should_skip_task_creation(self._pull_request("alice"))
        )
        self.assertFalse(
            github_controller._should_skip_task_creation(self._pull_request("bob"))
        )

        get_mock.assert_not_called()

    @patch.object(github_graphql_client, "get_team_members")
    def test_refreshes_stale_stored_list(self, get_mock):
        self._store(["alice"], age_seconds=STALE_AGE)
        get_mock.return_value = ["alice", "bob"]

        self.assertTrue(
            github_controller._should_skip_task_creation(self._pull_request("bob"))
        )

        get_mock.assert_called_once_with(ORG, self.team_slug)
        members, fetched_at = dynamodb_client.get_team_members(ORG, self.team_slug)
        self.assertEqual(members, ["alice", "bob"])
        self.assertLess(
            int(time.time()) - fetched_at, github_controller._TEAM_STORED_FRESH_SECONDS
        )

    @patch.object(github_graphql_client, "get_team_members")
    def test_uses_stale_stored_list_when_github_fails(self, get_mock):
        self._store(["alice"], age_seconds=STALE_AGE)
        get_mock.side_effect = Exception("API rate limit already exceeded")

        self.assertTrue(
            github_controller._should_skip_task_creation(self._pull_request("alice"))
        )

        get_mock.assert_called_once()

    @patch.object(github_graphql_client, "get_team_members")
    def test_uses_stale_stored_list_when_another_container_holds_lease(self, get_mock):
        self._store(["alice"], age_seconds=STALE_AGE)
        self.assertTrue(
            dynamodb_client.try_acquire_team_members_refresh_lease(
                ORG,
                self.team_slug,
                int(time.time()),
                github_controller._TEAM_REFRESH_LEASE_SECONDS,
            )
        )

        self.assertTrue(
            github_controller._should_skip_task_creation(self._pull_request("alice"))
        )

        get_mock.assert_not_called()

    @patch.object(github_graphql_client, "get_team_members")
    def test_does_not_skip_when_nothing_stored_and_github_fails(self, get_mock):
        get_mock.side_effect = Exception("API rate limit already exceeded")

        self.assertFalse(
            github_controller._should_skip_task_creation(self._pull_request("alice"))
        )

        get_mock.assert_called_once_with(ORG, self.team_slug)
        self.assertIsNone(dynamodb_client.get_team_members(ORG, self.team_slug))

    @patch.object(github_graphql_client, "get_team_members")
    def test_empty_github_response_does_not_replace_stored_list(self, get_mock):
        self._store(["alice"], age_seconds=STALE_AGE)
        get_mock.return_value = []

        self.assertTrue(
            github_controller._should_skip_task_creation(self._pull_request("alice"))
        )

        members, _ = dynamodb_client.get_team_members(ORG, self.team_slug)
        self.assertEqual(members, ["alice"])

    @patch.object(github_graphql_client, "get_team_members")
    def test_falls_back_to_github_when_dynamodb_read_fails(self, get_mock):
        get_mock.return_value = ["alice"]

        with patch.object(
            dynamodb_client, "get_team_members", side_effect=Exception("throttled")
        ):
            self.assertTrue(
                github_controller._should_skip_task_creation(
                    self._pull_request("alice")
                )
            )

        get_mock.assert_called_once_with(ORG, self.team_slug)

    @patch.object(github_graphql_client, "get_team_members")
    def test_skips_when_dynamodb_write_fails(self, get_mock):
        get_mock.return_value = ["alice"]

        with patch.object(
            dynamodb_client, "put_team_members", side_effect=Exception("throttled")
        ):
            self.assertTrue(
                github_controller._should_skip_task_creation(
                    self._pull_request("alice")
                )
            )
            self.assertTrue(
                github_controller._should_skip_task_creation(
                    self._pull_request("alice")
                )
            )

        get_mock.assert_called_once_with(ORG, self.team_slug)

    @patch.object(github_graphql_client, "get_team_members")
    def test_uses_stale_stored_list_when_lease_call_fails(self, get_mock):
        self._store(["alice"], age_seconds=STALE_AGE)

        with patch.object(
            dynamodb_client,
            "try_acquire_team_members_refresh_lease",
            side_effect=Exception("throttled"),
        ):
            self.assertTrue(
                github_controller._should_skip_task_creation(
                    self._pull_request("alice")
                )
            )

        get_mock.assert_not_called()

    @patch.object(github_graphql_client, "get_team_members")
    def test_memory_cache_avoids_dynamodb_on_repeat_lookups(self, get_mock):
        get_mock.return_value = ["alice"]
        github_controller._should_skip_task_creation(self._pull_request("alice"))

        with patch.object(dynamodb_client, "get_team_members") as stored_mock:
            self.assertTrue(
                github_controller._should_skip_task_creation(
                    self._pull_request("alice")
                )
            )
            stored_mock.assert_not_called()

        get_mock.assert_called_once()

    @patch.object(github_graphql_client, "get_team_members")
    def test_does_not_skip_when_a_requested_reviewer_has_not_opted_out(self, get_mock):
        get_mock.return_value = ["alice"]
        self._map_asana_users({"alice", "bob"})

        self.assertFalse(
            github_controller._should_skip_task_creation(
                self._pull_request("alice", reviewers=["bob"])
            )
        )

    @patch.object(github_graphql_client, "get_team_members")
    def test_skips_when_everyone_on_the_pull_request_has_opted_out(self, get_mock):
        get_mock.return_value = ["alice", "carol"]
        self._map_asana_users({"alice", "carol"})

        self.assertTrue(
            github_controller._should_skip_task_creation(
                self._pull_request("alice", reviewers=["carol"])
            )
        )

    @patch.object(github_graphql_client, "get_team_members")
    def test_does_not_skip_when_someone_who_reviewed_has_not_opted_out(self, get_mock):
        get_mock.return_value = ["alice"]
        self._map_asana_users({"alice", "bob"})

        self.assertFalse(
            github_controller._should_skip_task_creation(
                self._pull_request("alice", reviews=["bob"])
            )
        )

    @patch.object(github_graphql_client, "get_team_members")
    def test_ignores_participants_without_an_asana_user(self, get_mock):
        get_mock.return_value = ["alice"]
        self._map_asana_users({"alice"})

        self.assertTrue(
            github_controller._should_skip_task_creation(
                self._pull_request("alice", reviewers=["some-review-bot"])
            )
        )

    @patch.object(github_graphql_client, "get_team_members")
    def test_does_not_look_up_asana_users_when_author_has_not_opted_out(self, get_mock):
        get_mock.return_value = ["alice"]
        s3_mock = self._map_asana_users(set())

        self.assertFalse(
            github_controller._should_skip_task_creation(
                self._pull_request("bob", reviewers=["alice"])
            )
        )

        s3_mock.assert_not_called()

    @patch.object(github_graphql_client, "get_team_members")
    def test_does_not_skip_when_asana_user_lookup_fails(self, get_mock):
        get_mock.return_value = ["alice"]
        s3_mock = self._map_asana_users(set())
        s3_mock.side_effect = Exception("S3 unavailable")

        self.assertFalse(
            github_controller._should_skip_task_creation(
                self._pull_request("alice", reviewers=["bob"])
            )
        )

    def test_refresh_lease_is_exclusive_until_it_expires(self):
        now = int(time.time())
        self.assertTrue(
            dynamodb_client.try_acquire_team_members_refresh_lease(
                ORG, self.team_slug, now, 60
            )
        )
        self.assertFalse(
            dynamodb_client.try_acquire_team_members_refresh_lease(
                ORG, self.team_slug, now + 30, 60
            )
        )
        self.assertTrue(
            dynamodb_client.try_acquire_team_members_refresh_lease(
                ORG, self.team_slug, now + 61, 60
            )
        )


if __name__ == "__main__":
    from unittest import main as run_tests

    run_tests()
