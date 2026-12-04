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

## Run progress and summaries

Each script run shows its status, output, and a final summary. Azure group
mirroring and Bitbucket permission mirroring report phase-based percentages
using completed group/repository counts, not elapsed time. The bar reaches
100% only after the process exits successfully. A failed run keeps its last
reported percentage and shows error details, including partial update failures.
Bitbucket preview runs explicitly report that no changes were made.

Other scripts show an indeterminate loading bar until they exit because they
do not report measurable progress. Their result is based on their exit code;
review the output as well. If a status request fails, use **Refresh run status**
rather than starting the script again. Closing and reopening a script within
the same page resumes its latest run; job history is not persisted on restart.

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
