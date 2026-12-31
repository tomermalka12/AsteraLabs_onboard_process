# astera_onboard_process_app

Onboarding automation app: Python backend (scripts exposed as services), frontend (TBD), Jenkins CI/CD.

## Layout
- `backend/` – Python code (`app/scripts` holds the original scripts), tests, Dockerfile
- `frontend/` – UI (placeholder)
- `ci/scripts/` – helper scripts called by the Jenkinsfile
- `deploy/` – CD manifests
- `docs/` – documentation

## Develop
```
cp .env.example .env   # fill in values, never commit .env
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
flake8 .
python -m pytest
```

CI runs from the `Jenkinsfile` (Setup, Lint, Test stages).

### Automatic onboarding

Choose **Open onboarding** above the script list. Enter two different work
emails, each valid as both an Azure sign-in name and an Atlassian email.
**Start onboarding** asks for one confirmation to apply all steps, not a preview:

1. **Prepare target Entra account** enables the target if disabled, sets the
   company name to **Astera Labs**, assigns **Microsoft 365 E3** (`SPE_E3`) if
   not already assigned, and ensures direct membership in **New Hires Device
   Enrollment Group** and **New Mac Device Enrollment Group**. If setup
   fails, the remaining steps don't run; changes already applied are not undone.
2. **Azure Mirror User Groups** uses `DefaultAzureCredential` and Microsoft
   Graph to add missing, non-dynamic group memberships. An Azure sign-in,
   lookup, or other interruption stops onboarding; individual group failures do not.
3. **Atlassian Grant Jira & Confluence Access** adds the target to the app access
   groups (by default `jira-software-users-asteralabs` and `confluence-users`;
   override with `ATLASSIAN_APP_ACCESS_GROUPS`). It uses the `JIRA_*` settings,
   which must belong to a site admin. If this step fails (for example, no free
   license seats), onboarding continues and reports it. The first time this step
   runs during onboarding for a target, it waits
   `ATLASSIAN_APP_ACCESS_WAIT_MINUTES` (default 10) so the new account can reach
   Atlassian. Later onboarding runs for that target (according to the saved run
   history) and running the script on its own don't wait.
4. **Atlassian Mirror User Groups** copies the source's Atlassian groups to the
   target. A failure here fails onboarding.
5. **Bitbucket Mirror Repo Permissions** copies the source's explicit repository
   permissions. Bitbucket's API can't invite users and only grants permissions to
   workspace members, so **invite the target to the Bitbucket workspace yourself**
   (before or during onboarding). The step finds both users by exact email and
   checks every `BITBUCKET_INVITE_POLL_SECONDS` (default 60) until the target
   accepts, for up to `BITBUCKET_INVITE_WAIT_MINUTES` (default 180). If they don't
   accept in time, onboarding finishes with issues; start onboarding again later.
   Bitbucket allows about 1,000 repository requests per hour and each scan makes
   about one per repository. When the limit is reached, the script waits and
   retries, so a scan can take an hour or more.

**Resuming a run:** if the last saved onboarding run for the same two emails
failed or completed with issues, **Start onboarding** skips the steps that
succeeded and runs only the failed, partial and not-yet-run steps. After a fully
successful run, every step runs again. To repeat a skipped step, run its script
on its own. A run cut off by an app restart isn't saved, so it can't be resumed.

Entra setup uses the same Azure credential as the mirror step. It needs Graph
permissions and Entra roles that allow updating the target's account and
company, assigning licenses, and reading and changing group memberships. See
Microsoft's documentation for [updating users](https://learn.microsoft.com/graph/api/user-update),
[assigning licenses](https://learn.microsoft.com/graph/api/user-assignlicense),
and [adding group members](https://learn.microsoft.com/graph/api/group-post-members).
The target needs an existing Usage location and the tenant needs an available
seat if E3 must be assigned. Both enrollment group names must resolve uniquely
to groups whose memberships Microsoft Graph can change.

The steps run on the server. Close and reopen the onboarding window on the
same page to resume watching. Each step accounts for an equal share of the
progress bar. Review the step summaries, live activity, changes and errors.
**Groups not added** lists failed additions by step. Use **Copy unmirrored
Entra groups** to copy just the failed Azure mirror group names, one per line.
Dynamic groups are excluded because they can't be added manually. If any step had failures
but onboarding still reached the end, it shows **Completed with issues** at
100%; no earlier additions are undone. If the users have different Azure and
Atlassian emails, run the scripts separately with the appropriate identifiers.

### Atlassian Administration group mirroring

**Atlassian Mirror User Groups** copies the groups shown in
**Atlassian Administration → Users → Groups** from one existing user to another.
The standalone script accepts exact email addresses or Atlassian account IDs and
previews the missing groups before applying changes. It never invites users or
removes memberships.

It uses one of two credential sets from the root `.env`:

1. **Organization API (preferred, needs the organization admin role):** set
   `ATLASSIAN_ORG_ID`, `ATLASSIAN_DIRECTORY_ID` and `ATLASSIAN_ADMIN_API_KEY`.
   Create the key under **Atlassian Administration → Settings → API keys** and
   get the directory ID from the
   [Get directories API](https://developer.atlassian.com/cloud/admin/organization/rest/api-group-directory/).
   The key needs permission to read users and groups and add group members.
2. **Jira site API (fallback):** if any organization setting is empty, the
   script uses `JIRA_DOMAIN`, `JIRA_USER` and `JIRA_API_TOKEN`. The Jira user
   must be a Jira administrator who can manage groups.

Keep keys private.

Groups managed by an external identity provider are listed as not mirrored if
the target is missing from them. Update those memberships in the identity
provider (for example, Microsoft Entra ID) and let them sync to Atlassian.

## Jenkins observer builds for app runs

The app remains the script executor. Jenkins only observes an existing run:
it never repeats user/group/permission changes. Each app run can request one
build of `Onboard_pipline_test_01`, with these learning stages:

1. **Validate Run**: verify that the run ID exists in the app.
2. **Observe Script**: poll progress until the script exits (up to 10 minutes).
3. **Report Result**: print the summary and fail the build if the script failed.

The run snapshot is archived as `reports/app-run.json`. A run may already be
finished by the time an agent picks up the build; that is normal. An observer
timeout, an app restart, or a connection failure fails the Jenkins build but
does not stop or rerun the script. The UI distinguishes script failures from
Jenkins trigger failures and links to the job dashboard. "Build requested"
means Jenkins accepted the request, not that the build succeeded.

### One-time Jenkins setup

1. Push the updated project, including `Jenkinsfile` and
   `ci/scripts/observe_run.py`, to the repository Jenkins checks out.
2. Open `http://localhost:8080/job/Onboard_pipline_test_01/configure`.
   Set **Pipeline script from SCM**, your Git repository and branch, and
   **Script Path** to `Jenkinsfile`. The base URL is `http://localhost:8080`,
   not `http://localhost:8080/jenkinsfile`.
3. In the job's General settings, enable **This project is parameterized** and
   add two **String Parameters** before the first app-triggered build:
   - `APP_RUN_ID`: empty default.
   - `APP_URL`: default `http://127.0.0.1:8000`.
   Save. These names match the parameters declared in the pipeline.
   Alternatively, an initial **Build Now** loads the parameter definitions,
   but an empty run ID executes the existing CI stages and can fail on the
   copied scripts' existing lint issues.
4. The Jenkins agent needs Git, Python 3, and network access to the app.
   Observation uses the Python standard library: no dependency installation
   or Bitbucket/Azure credentials are needed. Keep the existing Pipeline,
   Git, JUnit and Workspace Cleanup plugins available.
5. In your Jenkins user's **Security** page, generate an **API token**. Give
   that user Overall/Read and Job/Read + Job/Build permissions on this job.
   Use an API token, not your password; do not disable CSRF protection.
6. Edit the existing root `.env` locally, preserving the existing script
   credentials. Add:

   ```dotenv
   JENKINS_URL=http://localhost:8080
   JENKINS_USER=your-jenkins-username
   JENKINS_API_TOKEN=your-generated-api-token
   JENKINS_JOB=Onboard_pipline_test_01
   JENKINS_APP_URL=http://127.0.0.1:8000
   ```

   Never commit the token or paste it into chat. Restart the app:

   ```bash
   systemctl --user restart astera-onboard.service
   ```

7. Refresh the UI and run a script when you intend to run it. Follow the
   **Open Jenkins dashboard** link to see its build and stages. Use a
   Bitbucket preview (`n`) if testing without permission changes. Trigger
   errors appear separately in the app; do not rerun a modifying script just
   to retry Jenkins.

Leave `JENKINS_URL` empty to disable integration. There is intentionally no
automatic POST retry, because an interrupted response may still have queued
a build. If Jenkins is in a container or on another host, `JENKINS_APP_URL`
must address the app from that agent; localhost means the agent itself.
Do not expose the unauthenticated app publicly to solve connectivity issues.

**Build Now with an empty `APP_RUN_ID` still runs the original CI workflow**
(Setup, Lint, Test). App-triggered observer builds skip those CI stages.

## VNC Slowness Debug

Enter the VM's IPv4 address or DNS name, your SSH username and password. The app
connects over SSH and runs the checks on that VM at low priority. No sudo is
needed and nothing is installed there. It checks the VNC server, CPU, memory,
load, disk space, processes stuck on storage and the viewer's network latency.
With **Apply safe fixes** set to yes, it:

- lowers the priority of your own processes using 50% CPU or more, and of file
  indexers (only an admin can raise it again; it lasts until the process ends);
- turns off desktop animations or compositing on GNOME, Xfce, MATE or KDE, and
  shows how to turn them back on.

It never kills processes, closes sessions or deletes files. The password isn't
saved. The VM's host key is remembered on first connection; if the VM is
recreated with the same name, remove the old key with
`docker compose exec app ssh-keygen -R <name>`.

## Run progress and summaries

Each script run shows its status, a progress bar with percentage, output, a
final summary, a **Changes** list and an **Errors** section. Percentages are
phase-based (completed items, not elapsed time). The bar reaches 100% only after
the process exits successfully; a failed run keeps its last reported percentage.
A run is failed if the script exits non-zero or reports an error.

Scripts report to the UI by printing lines to stdout when `ASTERA_PROGRESS=1`:
`ASTERA_PROGRESS:{"progress":40,"phase":"...","summary":null}` and
`ASTERA_CHANGE:{"action":"...","target":"...","status":"applied|preview|skipped|failed|info","detail":"..."}`.
Python scripts use `report()` and `change()` from `scripts/progress.py`.
Scripts that print nothing show an indeterminate bar. Review the output as well. If a status request fails, use **Refresh run status**
rather than starting the script again. Closing and reopening a script within
the same page resumes its latest run. Choose **Run history** above the script
list for the last 100 completed runs, including their summaries and Entra
mirror failures. History survives app restarts, but runs completed before this
feature and runs interrupted by an app shutdown aren't recoverable. Raw output
is available only from the live run view.

Summaries are stored locally in `.run-history/runs.sqlite3` (override the path
with `ASTERA_RUN_HISTORY_DB`). Docker Compose uses the `run-history` volume.
The history can contain employee emails and group names: keep its directory
private and restrict access to the app.

## Run with Docker Desktop

Start Docker Desktop. From the project root, copy `.env.example` to `.env`
if you don't already have one, and fill in the credentials for the services
you use. Then run:

```bash
docker compose up --build -d --wait
```

On macOS, if Docker reports `docker-credential-desktop` is not on `PATH`,
add Docker Desktop's user CLI directory with `export PATH="$PATH:$HOME/.docker/bin"`
and retry.

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The app only publishes
its port on localhost. If port 8000 is already in use, stop the other app or
set `ASTERA_APP_PORT=8001` in `.env`, rerun the command, and open port 8001.

In **Docker Desktop → Containers**, expand this Compose project and use the
start/stop controls for the `app` container. Auto-restart is not enabled.
The equivalent commands are:

| Action | Command |
| --- | --- |
| Stop the app | `docker compose stop` |
| Start the existing container | `docker compose start --wait` |
| Apply code or `.env` changes | `docker compose up --build -d --wait` |
| View status or logs | `docker compose ps` or `docker compose logs -f app` |
| Remove the container, keep run history | `docker compose down` |

Wait for active runs to finish before stopping the app. Completed Docker runs
are stored in the Compose `run-history` volume, separate from native runs.
Do not use `docker compose down -v` unless you intend to delete that history.

### Sign in to Entra from Docker

The web UI starts without Azure credentials. To run Entra automation without
an app registration, sign in with your work account **inside** the running
container from a local terminal:

```bash
docker compose exec app az login --use-device-code --allow-no-subscriptions
docker compose exec app az account get-access-token --resource-type ms-graph --output none
```

Follow the terminal's Microsoft sign-in prompt and complete MFA if required.
Do not share the sign-in code. The second command checks token acquisition
without printing the token; it does not verify permissions for user, license,
or group changes. If you have multiple tenants, add `--tenant <tenant-id-or-domain>`
to the login command. The signed-in account must have the necessary Entra
roles, and company policy must permit Azure CLI and device-code sign-in. If
sign-in is blocked or Graph returns `403`, ask your Entra admin for an
approved authentication method or the required permissions.

The Docker `azure-cli-state` volume keeps the session across container stops
and rebuilds; it does not share your Mac's `az login`. Keep that volume
private. Sign in again when prompted or sign out with
`docker compose exec app az logout`. For unattended operation, an approved
service principal can still be configured with `AZURE_TENANT_ID`,
`AZURE_CLIENT_ID`, and `AZURE_CLIENT_SECRET` in `.env`; leave those unset to
use your own sign-in.

If Jenkins runs directly on the Mac, set `JENKINS_URL` to its Docker Desktop host address
(for example, `http://host.docker.internal:8080`) and keep `JENKINS_APP_URL`
pointing at the app's published localhost port for the host Jenkins agent.
The base image does not include PowerShell; run the standalone PowerShell
scripts separately on a machine with `pwsh`.

## Run on macOS

From the project root, prepare the Python environment once:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
```

Start the app whenever you need it:

```bash
bash deploy/macos/run.sh
```

Then open **http://localhost:8000**. Keep the terminal open while using the app;
press Ctrl+C to stop the server. It listens only on your Mac, not on the
network. The app's Python scripts work natively. The PowerShell actions require
PowerShell (`pwsh`) to be installed; the VNC diagnostics script is intended for
Linux hosts.

## Bookmark and automatic startup (Windows + WSL)

Bookmark **http://localhost:8000** with Ctrl+D. A bookmark does not start the
server: the background service and Windows sign-in task keep it available
without an open terminal.

This machine uses the `Ubuntu-26.04` WSL distribution, Linux user
`tomermalka12`, and the existing Python environment at `~/.venv`. The service
uses that environment rather than the development environment above.

One-time setup in WSL, with any manually started app stopped first:

```bash
mkdir -p ~/.config/systemd/user
ln -s ~/astera_onboard_process_app/deploy/systemd/astera-onboard.service \
  ~/.config/systemd/user/astera-onboard.service
systemctl --user daemon-reload
```

Then copy `deploy/windows/install-startup.ps1` to a local Windows folder and run
it in Windows PowerShell. Running it directly from the WSL network path can
fail Windows script trust checks. On this machine the installer is saved at
`%LOCALAPPDATA%\AsteraOnboardApp\install-startup.ps1`.
It creates the `AsteraOnboardApp` Task Scheduler entry for your Windows account
and starts it immediately. The task starts WSL, starts the user service, and keeps WSL
running. It runs only while you are signed in, without administrator privileges.
If task registration is denied, use Task Scheduler to create an equivalent
task or ask your administrator; do not expose the app publicly as a workaround.

Service management in WSL:

```bash
systemctl --user status astera-onboard.service
systemctl --user restart astera-onboard.service
journalctl --user -u astera-onboard.service -n 50 --no-pager
```

The app remains bound to localhost. Windows must be awake and WSL running.
After `wsl --shutdown`, run the `AsteraOnboardApp` task again in Task Scheduler.
Azure authentication can still expire and require another `az login`.
To disable automatic startup, disable `AsteraOnboardApp` in Task Scheduler,
end that task, and run `systemctl --user stop astera-onboard.service`.
