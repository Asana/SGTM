import time
from typing import Dict, Any, List

import src.asana.controller as asana_controller
import src.asana.helpers as asana_helpers
import src.github.logic as github_logic
import src.github.client as github_client
import src.github.graphql.client as github_graphql_client
import src.aws.dynamodb_client as dynamodb_client
import src.aws.s3_client as s3_client
import src.aws.sqs_client as sqs_client
from src.config import (
    SGTM_FEATURE__FOLLOWUP_REVIEW_GITHUB_USERS,
    SGTM_FEATURE__SKIP_TEAM_SLUG,
)
from src.github.models import Comment, PullRequest, Review
from src.logger import logger

_TEAM_MEMORY_CACHE_TTL_SECONDS = 300
_TEAM_STORED_FRESH_SECONDS = 900
_TEAM_REFRESH_LEASE_SECONDS = 60

_team_members_cache: Dict[str, Any] = {}


def _get_skip_team_members(org: str, team_slug: str) -> List[str]:
    cache_key = f"{org}/{team_slug}"
    cached = _team_members_cache.get(cache_key)
    if cached and (time.monotonic() - cached["ts"]) < _TEAM_MEMORY_CACHE_TTL_SECONDS:
        return cached["members"]

    members = _get_stored_or_refreshed_team_members(org, team_slug)
    _team_members_cache[cache_key] = {"members": members, "ts": time.monotonic()}
    return members


def _get_stored_or_refreshed_team_members(org: str, team_slug: str) -> List[str]:
    now = int(time.time())
    try:
        stored = dynamodb_client.get_team_members(org, team_slug)
    except Exception as e:
        logger.warning(f"Failed to read stored {org}/{team_slug} team members: {e}")
        stored = None

    if stored is not None:
        stored_members, fetched_at = stored
        if now - fetched_at < _TEAM_STORED_FRESH_SECONDS:
            return stored_members
        try:
            lease_acquired = dynamodb_client.try_acquire_team_members_refresh_lease(
                org, team_slug, now, _TEAM_REFRESH_LEASE_SECONDS
            )
        except Exception as e:
            logger.warning(f"Failed to acquire {org}/{team_slug} refresh lease: {e}")
            lease_acquired = False
        if not lease_acquired:
            return stored_members

    try:
        members = github_graphql_client.get_team_members(org, team_slug)
    except Exception as e:
        if stored is None:
            raise
        logger.warning(
            f"Failed to refresh {org}/{team_slug} team members, using stored list: {e}"
        )
        return stored[0]

    if not members:
        if stored is not None and stored[0]:
            logger.warning(
                f"GitHub returned no members for {org}/{team_slug}, using stored list"
            )
            return stored[0]
        return members

    try:
        dynamodb_client.put_team_members(org, team_slug, members, now)
    except Exception as e:
        logger.warning(f"Failed to store {org}/{team_slug} team members: {e}")
    logger.info(f"Refreshed {len(members)} members for {org}/{team_slug}")
    return members


def _should_skip_task_creation(pull_request: PullRequest) -> bool:
    """Check if a new task should be skipped for this PR.

    Returns True only when SGTM_FEATURE__SKIP_TEAM_SLUG is configured, the PR
    author is in that GitHub team, and so is everyone else on the PR who maps to
    an Asana user. One person who has not opted out is enough to create the task.
    """
    if not SGTM_FEATURE__SKIP_TEAM_SLUG:
        return False
    try:
        org = pull_request.repository_owner_handle()
        team_members = set(_get_skip_team_members(org, SGTM_FEATURE__SKIP_TEAM_SLUG))
        author = pull_request.author_handle()
        if author not in team_members:
            return False
        others = set(github_logic.pull_request_participants(pull_request))
        others.update(pull_request.reviewers())
        others -= team_members
        # Bots and other handles without an Asana mapping can't use SGTM, so they don't count.
        return not any(
            s3_client.get_asana_domain_user_id_from_github_handle(handle) is not None
            for handle in others
        )
    except Exception as e:
        logger.warning(
            f"Failed to check {SGTM_FEATURE__SKIP_TEAM_SLUG} team membership: {e}"
        )
        return False


def upsert_pull_request(pull_request: PullRequest):
    pull_request_id = pull_request.id()

    task_id = dynamodb_client.get_asana_id_from_github_node_id(pull_request_id)
    if task_id is None:
        if _should_skip_task_creation(pull_request):
            logger.info(
                f"Skipping task creation for PR {pull_request_id} - everyone on it "
                f"is in the {SGTM_FEATURE__SKIP_TEAM_SLUG} team"
            )
            return

        task_id = asana_controller.create_task(pull_request.repository_id())
        if task_id is None:
            logger.error(f"Failed to create task for pull request {pull_request_id}.")
            return

        logger.info(f"Task created for pull request {pull_request_id}: {task_id}")
        dynamodb_client.insert_github_node_to_asana_id_mapping(pull_request_id, task_id)
        asana_helpers.create_attachments(pull_request.body_html(), task_id)
        _add_asana_task_to_pull_request(pull_request, task_id)
    else:
        logger.info(
            f"Task found for pull request {pull_request_id}, updating task {task_id}"
        )
    asana_controller.update_task(
        pull_request,
        task_id,
        asana_helpers.task_followers_from_pull_request(pull_request),
    )


def _add_asana_task_to_pull_request(pull_request: PullRequest, task_id: str):
    owner = pull_request.repository_owner_handle()
    task_url = asana_helpers.task_url_from_task_id(task_id)
    new_body = github_logic.inject_metadata_into_pull_request_body(
        pull_request.body(), task_url=task_url, pr_url=pull_request.url()
    )
    github_client.edit_pr_description(
        owner, pull_request.repository_name(), pull_request.number(), new_body
    )

    # Update the PullRequest object to represent the new body, so we don't have
    # to query it again
    pull_request.set_body(new_body)


def upsert_comment(pull_request: PullRequest, comment: Comment, org_name: str):
    pull_request_id = pull_request.id()
    task_id = dynamodb_client.get_asana_id_from_github_node_id(pull_request_id)
    if task_id:
        asana_controller.upsert_github_comment_to_task(comment, task_id)
        # Comments can sometimes post-merge approve a PR, so we requeue a full sync via the "pull_request" event
        if github_logic.is_approval_comment_body(comment.body()):
            sqs_client.queue_full_sync(pull_request_id, org_name)
    else:
        logger.warning(
            f"Task not found for pull request {pull_request_id}. Queueing a new event..."
        )
        sqs_client.queue_full_sync(pull_request_id, org_name)


def upsert_review(pull_request: PullRequest, review: Review, org_name: str):
    pull_request_id = pull_request.id()
    task_id = dynamodb_client.get_asana_id_from_github_node_id(pull_request_id)
    if task_id:
        logger.info(
            f"Found task id {task_id} for pull_request {pull_request_id}. Adding review"
            " now."
        )
        asana_controller.upsert_github_review_to_task(review, task_id)
        force_update_due_today = False
        if review.is_approval_or_changes_requested():
            # If this action was taken by a user that's marked for follow-up
            # review, we should leave the PR assignee as is so they can do the
            # follow-up.  Otherwise, reassign to the author so they can take
            # action on the PR.
            if (
                review.author().login()
                not in SGTM_FEATURE__FOLLOWUP_REVIEW_GITHUB_USERS
            ):
                assign_pull_request_to_author(pull_request)
                force_update_due_today = True
        asana_controller.update_task(
            pull_request,
            task_id,
            asana_helpers.task_followers_from_review(review),
            force_update_due_today=force_update_due_today,
        )
    else:
        logger.warning(
            f"Task not found for pull request {pull_request_id}. Queueing a new event..."
        )
        sqs_client.queue_full_sync(pull_request_id, org_name)


def assign_pull_request_to_author(pull_request: PullRequest):
    owner = pull_request.repository_owner_handle()
    new_assignee = pull_request.author_handle()
    github_client.set_pull_request_assignee(
        owner, pull_request.repository_name(), pull_request.number(), new_assignee
    )
    # so we don't have to re-query the PR
    pull_request.set_assignees([new_assignee])


def delete_comment(github_comment_id: str):
    asana_controller.delete_comment(github_comment_id)
