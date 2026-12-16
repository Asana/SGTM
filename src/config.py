import os
import boto3  # type: ignore
import json
from typing import Optional

# This config file sets the values of various configuration variables that
# SGTM's source code depends on. This file runs within the lambda itself, and
# relies on the env vars that Terraform sets in the `environment` block of the
# `aws_lambda_function.sgtm` resource.


ENV = os.getenv("ENV", "dev")
AWS_REGION = os.getenv("AWS_REGION")
LOCK_TABLE = os.getenv("LOCK_TABLE", "sgtm-lock")
OBJECTS_TABLE = os.getenv("OBJECTS_TABLE", "sgtm-objects")
CACHE_TABLE = os.getenv("CACHE_TABLE", "sgtm-cache")
GITHUB_USERNAMES_TO_ASANA_GIDS_S3_PATH = os.getenv(
    "GITHUB_USERNAMES_TO_ASANA_GIDS_S3_PATH",
)
SQS_URL = os.getenv("SQS_URL")
GITHUB_APP_NAME = os.getenv("GITHUB_APP_NAME", None)
GITHUB_APP_INSTALLATION_ACCESS_TOKEN_RETRIEVAL_URL = os.getenv(
    "GITHUB_APP_INSTALLATION_ACCESS_TOKEN_RETRIEVAL_URL", None
)


# Feature flags
def is_feature_flag_enabled(flag_name: str) -> bool:
    return os.getenv(flag_name) == "true"


SGTM_FEATURE__AUTOCOMPLETE_ENABLED = is_feature_flag_enabled(
    "SGTM_FEATURE__AUTOCOMPLETE_ENABLED"
)
SGTM_FEATURE__AUTOMERGE_ENABLED = is_feature_flag_enabled(
    "SGTM_FEATURE__AUTOMERGE_ENABLED"
)
SGTM_FEATURE__AUTOMERGE_DISABLED_REPOSITORIES = set(
    os.getenv("SGTM_FEATURE__AUTOMERGE_DISABLED_REPOSITORIES", "").split(",")
)
SGTM_FEATURE__EXCLUDED_ATTACHMENT_SOURCES_URLS = {
    url
    for url in os.getenv(
        "SGTM_FEATURE__EXCLUDED_ATTACHMENT_SOURCES_URLS",
        "",
    ).split(",")
    if url
}
SGTM_FEATURE__DISABLE_GITHUB_TEAM_SUBSCRIPTION = is_feature_flag_enabled(
    "SGTM_FEATURE__DISABLE_GITHUB_TEAM_SUBSCRIPTION"
)
SGTM_FEATURE__ALLOW_PERSISTENT_TASK_ASSIGNEE = is_feature_flag_enabled(
    "SGTM_FEATURE__ALLOW_PERSISTENT_TASK_ASSIGNEE"
)
SGTM_FEATURE__FOLLOWUP_REVIEW_GITHUB_USERS = {
    github_username
    for github_username in os.getenv(
        "SGTM_FEATURE__FOLLOWUP_REVIEW_GITHUB_USERS", ""
    ).split(",")
    if github_username
}

SGTM_FEATURE__SYNC_GITHUB_LABELS_ENABLED = is_feature_flag_enabled(
    "SGTM_FEATURE__SYNC_GITHUB_LABELS_ENABLED"
)

SGTM_FEATURE__GRAPHITE_LINK_ENABLED = is_feature_flag_enabled(
    "SGTM_FEATURE__GRAPHITE_LINK_ENABLED"
)

SGTM_FEATURE__SKIP_TEAM_SLUG = os.getenv("SGTM_FEATURE__SKIP_TEAM_SLUG", None)


# Codeowner tasks: one Asana subtask per group of codeowners whose approval a PR
# needs, created when the author adds a label. See docs/codeowner_tasks.md.
def _optional_env(name: str) -> Optional[str]:
    value = os.getenv(name, "")
    return value if value else None


SGTM_FEATURE__CODEOWNER_TASKS_ENABLED = is_feature_flag_enabled(
    "SGTM_FEATURE__CODEOWNER_TASKS_ENABLED"
)
# Asana project that every codeowner subtask is multi-homed into. It carries the
# subtask custom fields ("Codeowner Approval (SGTM)", "Codeowners (SGTM)").
SGTM_FEATURE__CODEOWNER_TASKS_PROJECT_ID = _optional_env(
    "SGTM_FEATURE__CODEOWNER_TASKS_PROJECT_ID"
)
# S3 path (bucket/key) of a JSON list of GitHub logins who opted in to the
# heads-up PR comment. The label itself works for everyone.
SGTM_FEATURE__CODEOWNER_TASKS_OPT_IN_S3_PATH = _optional_env(
    "SGTM_FEATURE__CODEOWNER_TASKS_OPT_IN_S3_PATH"
)
# GitHub label the author adds to ask SGTM to create and route codeowner tasks.
SGTM_FEATURE__CODEOWNER_TASKS_LABEL = (
    _optional_env("SGTM_FEATURE__CODEOWNER_TASKS_LABEL") or "assign-tasks-to-codeowners"
)


def _optional_int_env(name: str, default: int) -> int:
    """An integer setting; a malformed value falls back to the default instead of
    failing every import of this module (and with it every webhook)."""
    value = _optional_env(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


# Business days (Mon-Fri) a subtask assignee may sit without reviewing before
# SGTM re-picks another codeowner.
SGTM_FEATURE__CODEOWNER_TASKS_IDLE_BUSINESS_DAYS = _optional_int_env(
    "SGTM_FEATURE__CODEOWNER_TASKS_IDLE_BUSINESS_DAYS", 1
)
# Asana workspace used for out-of-office lookups (GET /ooo_entries).
SGTM_FEATURE__CODEOWNER_TASKS_ASANA_WORKSPACE_ID = _optional_env(
    "SGTM_FEATURE__CODEOWNER_TASKS_ASANA_WORKSPACE_ID"
)
# Links and the opt-in command shown in comments and task footers.
SGTM_FEATURE__CODEOWNER_TASKS_DOCS_URL = (
    _optional_env("SGTM_FEATURE__CODEOWNER_TASKS_DOCS_URL")
    or "https://github.com/Asana/SGTM/blob/master/docs/codeowner_tasks.md"
)
SGTM_FEATURE__CODEOWNER_TASKS_ORG_DOCS_URL = _optional_env(
    "SGTM_FEATURE__CODEOWNER_TASKS_ORG_DOCS_URL"
)
SGTM_FEATURE__CODEOWNER_TASKS_OPT_IN_COMMAND = _optional_env(
    "SGTM_FEATURE__CODEOWNER_TASKS_OPT_IN_COMMAND"
)


#### Particularly sensitive variables are retrieved from an S3 bucket, instead of
# from terraform-set environment variables. When SGTM is being manually tested,
# we retrieve the values of these variables from the environment, and expect
# that the user who is running the tests has set these environment variables.

__api_keys_s3_bucket = os.getenv("API_KEYS_S3_BUCKET")
__api_keys_s3_key = os.getenv("API_KEYS_S3_KEY")
if ENV == "test":
    # This means that we are running in a test environment, and we should
    # use dummy values
    LOG_LEVEL = "CRITICAL"
    AWS_REGION = "us-east-1"
    ASANA_API_KEY = "asana-test-key"
    GITHUB_API_KEY = "github-test-key"
    GITHUB_HMAC_SECRET = "github-test-secret"
    SGTM_FEATURE__EXCLUDED_ATTACHMENT_SOURCES_URLS = set(["excludedsource.test.com"])
elif __api_keys_s3_bucket and __api_keys_s3_key:
    # This means that we are running in a production environment, and we should
    # retrieve the API keys from the S3 bucket.
    LOG_LEVEL = "INFO"
    s3 = boto3.client("s3")
    obj = s3.get_object(Bucket=__api_keys_s3_bucket, Key=__api_keys_s3_key)
    keys = json.loads(obj["Body"].read())
    ASANA_API_KEY = keys.get("ASANA_API_KEY", "")
    GITHUB_API_KEY = keys.get("GITHUB_API_KEY", "")
    GITHUB_HMAC_SECRET = keys.get("GITHUB_HMAC_SECRET", "")
else:
    LOG_LEVEL = "DEBUG"
    # This means that we are running in a local environment, and we should
    # retrieve the API keys from the environment.
    ASANA_API_KEY = os.getenv("ASANA_API_KEY", "")
    GITHUB_API_KEY = os.getenv("GITHUB_API_KEY", "")
    GITHUB_HMAC_SECRET = os.getenv("GITHUB_HMAC_SECRET", "")
