import os
import requests
from github import Github
from github.GithubException import GithubException

def send_telegram_message(token, chat_id, message):
    if not token or not chat_id:
        print("Telegram credentials not provided, skipping notification.")
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "Markdown"
    }
    try:
        response = requests.post(url, json=payload)
        response.raise_for_status()
        print("Telegram notification sent.")
    except Exception as e:
        print(f"Failed to send Telegram notification: {e}")

def get_check_runs_status(repo, commit_sha):
    """
    Check if all checks (pipelines) for the commit have passed.
    """
    try:
        commit = repo.get_commit(commit_sha)
        check_runs = commit.get_check_runs()

        if check_runs.totalCount == 0:
            # If no check runs, consider it ok to proceed (or change to False if strict CI is required)
            return True, "No check runs found"

        for check in check_runs:
            if check.conclusion not in ["success", "skipped", "neutral"]:
                return False, f"Check run {check.name} failed with status: {check.conclusion}"

        return True, "All checks passed"
    except Exception as e:
        print(f"Error getting check runs: {e}")
        return False, f"Error checking pipeline status: {str(e)}"

def get_commit_status(repo, commit_sha):
    """
    Check the combined status of commit (older status API).
    """
    try:
        commit = repo.get_commit(commit_sha)
        status = commit.get_combined_status()
        if status.state == "success":
            return True, "All statuses passed"
        elif status.state == "pending":
            return False, "Statuses are still pending"
        elif status.state == "failure" or status.state == "error":
            return False, f"Combined status is {status.state}"
        # If no statuses, it's considered neutral.
        return True, "No statuses found or neutral"
    except Exception as e:
        print(f"Error getting commit status: {e}")
        return False, f"Error checking commit status: {str(e)}"

def check_pipeline_success(repo, commit_sha):
    """
    Check if the pipeline was successful by evaluating check runs and commit status.
    """
    check_runs_success, check_runs_msg = get_check_runs_status(repo, commit_sha)
    commit_status_success, commit_status_msg = get_commit_status(repo, commit_sha)

    if check_runs_success and commit_status_success:
        return True, "Pipeline checks passed"

    msg = []
    if not check_runs_success:
        msg.append(check_runs_msg)
    if not commit_status_success:
        msg.append(commit_status_msg)

    return False, " | ".join(msg)


def main():
    github_token = os.getenv("GITHUB_TOKEN")
    if not github_token:
        print("Error: GITHUB_TOKEN environment variable not set.")
        return

    telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID")

    # GITHUB_REPOSITORY format: "owner/repo"
    github_repository = os.getenv("GITHUB_REPOSITORY")
    github_owner = os.getenv("GITHUB_OWNER", "pedrolarva")

    # Only merge PRs from the following authors
    allowed_authors = [github_owner]

    g = Github(github_token)

    try:
        if github_repository:
            # Running inside a specific repository
            repos = [g.get_repo(github_repository)]
        else:
            # Fetch all repos for the user if GITHUB_REPOSITORY is not set
            print(f"Fetching repositories for user: {github_owner}")
            user = g.get_user(github_owner)
            repos = user.get_repos()

        for repo in repos:
            prs = repo.get_pulls(state='open')
            for pr in prs:
                print(f"Checking PR #{pr.number} in {repo.full_name}: {pr.title}")

                # Verify PR author
                if pr.user.login not in allowed_authors:
                    print(f"Skipping PR #{pr.number}: Author {pr.user.login} is not in allowed authors list.")
                    continue

                # Check if it's a draft
                if pr.draft:
                    print(f"Skipping PR #{pr.number}: PR is a draft.")
                    continue

                # Check if it's mergeable
                if pr.mergeable:
                    # Validate pipeline / checks status
                    pipeline_success, pipeline_msg = check_pipeline_success(repo, pr.head.sha)
                    if not pipeline_success:
                        print(f"Skipping PR #{pr.number}: Pipeline failed or pending ({pipeline_msg})")
                        continue

                    try:
                        merge_status = pr.merge(merge_method="squash")
                        if merge_status.merged:
                            message = f"✅ *PR Merged Successfully*\n\n*Repo*: {repo.full_name}\n*PR*: [#{pr.number}]({pr.html_url})\n*Title*: {pr.title}"
                            print(message)
                            send_telegram_message(telegram_bot_token, telegram_chat_id, message)
                        else:
                            message = f"⚠️ *Failed to merge PR*\n\n*Repo*: {repo.full_name}\n*PR*: [#{pr.number}]({pr.html_url})\n*Title*: {pr.title}\n*Reason*: Merge status not merged"
                            print(message)
                            send_telegram_message(telegram_bot_token, telegram_chat_id, message)
                    except GithubException as e:
                        message = f"❌ *Error merging PR*\n\n*Repo*: {repo.full_name}\n*PR*: [#{pr.number}]({pr.html_url})\n*Title*: {pr.title}\n*Error*: {e.data.get('message', str(e))}"
                        print(message)
                        send_telegram_message(telegram_bot_token, telegram_chat_id, message)
                elif pr.mergeable is False:
                    # Has conflicts or cannot be merged
                    message = f"⚠️ *PR cannot be merged*\n\n*Repo*: {repo.full_name}\n*PR*: [#{pr.number}]({pr.html_url})\n*Title*: {pr.title}\n*Reason*: Merge conflicts or blocked."
                    print(message)
                    send_telegram_message(telegram_bot_token, telegram_chat_id, message)
                else:
                    print(f"Mergeable status is unknown for PR #{pr.number}. Skipping.")

    except Exception as e:
        error_msg = f"❌ *Error in Auto Merge Script*\n\n*Details*: {str(e)}"
        print(error_msg)
        send_telegram_message(telegram_bot_token, telegram_chat_id, error_msg)

if __name__ == "__main__":
    main()
