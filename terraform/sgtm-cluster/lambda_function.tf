
resource "aws_lambda_function" "sgtm" {
  s3_bucket        = var.lambda_code_s3_bucket_name
  s3_key           = aws_s3_object.lambda_code_bundle.key
  function_name    = "sgtm${local.cluster}"
  role             = aws_iam_role.sgtm_lambda.arn
  handler          = "src.handler.handler"
  source_code_hash = data.archive_file.create_dist_pkg.output_base64sha256

  runtime = var.lambda_runtime

  timeout = var.lambda_function_timeout
  environment {
    variables = {

      # general config
      API_KEYS_S3_BUCKET = var.api_key_s3_bucket_name,
      API_KEYS_S3_KEY    = var.api_key_s3_object,
      SQS_URL            = aws_sqs_queue.sgtm-webhooks-queue-fifo.url

      # SGTM features
      SGTM_FEATURE__AUTOMERGE_ENABLED                = var.sgtm_feature__automerge_enabled,
      SGTM_FEATURE__AUTOMERGE_DISABLED_REPOSITORIES  = var.sgtm_feature__automerge_disabled_repositories,
      SGTM_FEATURE__AUTOCOMPLETE_ENABLED             = var.sgtm_feature__autocomplete_enabled,
      SGTM_FEATURE__DISABLE_GITHUB_TEAM_SUBSCRIPTION = var.sgtm_feature__disable_github_team_subscription,
      SGTM_FEATURE__ALLOW_PERSISTENT_TASK_ASSIGNEE   = var.sgtm_feature__allow_persistent_task_assignee,
      SGTM_FEATURE__FOLLOWUP_REVIEW_GITHUB_USERS     = var.sgtm_feature__followup_review_github_users,
      SGTM_FEATURE__EXCLUDED_ATTACHMENT_SOURCES_URLS = var.sgtm_feature__excluded_attachment_sources_urls,
      SGTM_FEATURE__SYNC_GITHUB_LABELS_ENABLED       = var.sgtm_feature__sync_github_labels_enabled,
      SGTM_FEATURE__GRAPHITE_LINK_ENABLED            = var.sgtm_feature__graphite_link_enabled,
      SGTM_FEATURE__SKIP_TEAM_SLUG                   = var.sgtm_feature__skip_team_slug,

      # github usernames to asana IDs mapping
      GITHUB_USERNAMES_TO_ASANA_GIDS_S3_PATH = var.github_usernames_to_asana_gids_s3_path

      # variables used for Github Authentication
      GITHUB_APP_NAME                                    = var.github_app_name
      GITHUB_APP_INSTALLATION_ACCESS_TOKEN_RETRIEVAL_URL = var.github_app_installation_access_token_retrieval_url
    }
  }
}

locals {
  dist_dir_name = "lambda_dist_pkg/pkg${local.cluster}"
}

resource "null_resource" "install_python_dependencies" {
  triggers = {
    # terragrunt writes .terragrunt-source-manifest files, which hold cache paths, into the copy
    src_sha1 = sha1(join("", [for f in fileset(path.root, "../src/**") : filesha1(f) if basename(f) != ".terragrunt-source-manifest"]))
  }

  provisioner "local-exec" {
    command = "bash ${path.module}/../../scripts/create_pkg.sh"

    environment = {
      source_code_path = "../src"
      PIPENV_PIPFILE   = abspath("${path.cwd}/../Pipfile")
      function_name    = "sgtm"
      runtime          = var.lambda_runtime
      path_cwd         = path.cwd
      dist_dir_name    = local.dist_dir_name
      cluster          = local.cluster
    }
  }
}

data "archive_file" "create_dist_pkg" {
  depends_on  = [null_resource.install_python_dependencies]
  source_dir  = "${path.cwd}/${local.dist_dir_name}"
  output_path = "build/pkg${local.cluster}/function.zip"
  type        = "zip"

  lifecycle {
    # The package is built on the machine that last applied, so a fresh checkout has none to zip.
    # The id is unknown while a rebuild is pending, which defers this check until after the build.
    precondition {
      condition     = fileexists("${path.cwd}/${local.dist_dir_name}/src/handler.py") || null_resource.install_python_dependencies.id == ""
      error_message = "The Lambda package has not been built on this machine. Apply once with -replace=module.sgtm-prod.null_resource.install_python_dependencies -replace=module.sgtm-staging.null_resource.install_python_dependencies to build it (keep only the module you are applying if you use --target)."
    }
  }
}

resource "aws_s3_object" "lambda_code_bundle" {
  ## The lambda code bundle is created by the null_resource.install_python_dependencies
  depends_on  = [null_resource.install_python_dependencies]
  bucket      = var.lambda_code_s3_bucket_name
  key         = "sgtm_bundle${local.cluster}.zip"
  source      = data.archive_file.create_dist_pkg.output_path
  source_hash = data.archive_file.create_dist_pkg.output_base64sha256
}
