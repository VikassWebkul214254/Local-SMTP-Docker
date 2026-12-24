# Local Inbox

Local Inbox lets you test emails from a development app on your computer. It captures messages sent to its SMTP server and displays them in a browser. It stores the messages locally and never forwards them to real recipients.

**Already have Docker Compose?** Run `docker compose up -d --build` in the folder containing `compose.yaml`. Open [Local Inbox](http://localhost:8025/) to see a sample email, then [connect your development app](#connect-your-development-app).

## What you need

- **Docker with Docker Compose** running Linux containers. See step 1 for installation links.
- **The Local Inbox project folder** containing `compose.yaml`, `Dockerfile`, and the application files.
- **A web browser** and a terminal such as PowerShell, Terminal, or a Linux shell.
- **Internet access for the first build** so Docker can download the Python image and packages.
- **Two free ports** on your computer. The defaults are `1025` for SMTP and `8025` for the web inbox. You can [change the ports](#change-the-ports) if needed.

Docker runs Python, the SMTP server, and SQLite inside the container. You do not need to install Python, pip, npm, or a database on your computer. You do not need an email account.

## Install and start Local Inbox

### 1. Install and start Docker

- **Windows or macOS** — Install [Docker Desktop](https://docs.docker.com/get-docker/), open it, and wait for the engine to start. Docker Desktop includes Compose. On Windows, use Linux containers.
- **Linux** — Install [Docker Engine](https://docs.docker.com/engine/install/) and the [Docker Compose plugin](https://docs.docker.com/compose/install/linux/), or use Docker Desktop.

Once Docker is running, open a terminal and check that both commands work.

```sh
docker version
docker compose version
```

The first command should show both **Client** and **Server** details. The second should print a Compose version. If you only have Docker Engine, you can also [run without Compose](#run-without-compose).

### 2. Open the project folder

If you downloaded a ZIP file, extract it first. Open a terminal in the folder that contains `compose.yaml`. If your terminal is in the parent folder, run this command.

```sh
cd local-inbox-docker
```

Run the remaining Docker commands from this folder. The default setup works without a `.env` file.

### 3. Build and start the inbox

```sh
docker compose up -d --build
docker compose ps
```

The first build may take a few minutes. Docker runs the automated tests during the build and starts the `inbox` service in the background. If the status says `starting`, wait a few seconds and run `docker compose ps` again. Look for `healthy`.

### 4. Check your first email

Open [http://localhost:8025](http://localhost:8025/) in your browser. An empty inbox receives a sample message titled **Your test verification code**. Open it and look for **482193** in the Preview tab.

To send another sample through the local SMTP server, run this command.

```sh
docker compose exec inbox python -c "from inbox import demo; demo(1025)"
```

The message should appear within a few seconds. This command runs Python inside Docker.

## Connect your development app

Open your app's email settings and select **SMTP** as the sending method. Choose the host based on where the app runs.

| Where your app runs | SMTP host | SMTP port |
| --- | --- | --- |
| Directly on the computer running Docker | `127.0.0.1` | `1025` |
| In a container on the same Docker network as Local Inbox | `inbox` | `1025` |

| Setting | Value |
| --- | --- |
| SMTP authentication | Off |
| Username and password | Leave both blank |
| SSL, TLS, and STARTTLS | Off |
| Example sender | `app@example.test` |
| Example recipient | `user@example.test` |

Save the settings and restart your app or its email worker if needed. Trigger a test email, such as a password reset for a test account. Open [Local Inbox](http://localhost:8025/) and search for the subject or recipient address.

**Only messages sent to Local Inbox are captured.** A real email provider's API or a fallback mail service can still deliver mail. Disable those routes in your development configuration and use test addresses.

### If your app uses a separate Compose project

Compose projects normally have [separate networks](https://docs.docker.com/compose/how-tos/networking/). Inside an app container, `127.0.0.1` points to that container. To run both services together in a new setup, follow these steps.

1. Place the `local-inbox-docker` folder beside your app's `compose.yaml`.
2. Copy the `inbox` service into your app's existing `services` section. Change its build path to `build: ./local-inbox-docker`.
3. Add `inbox_data: {}` under the top-level `volumes` section. Make sure both services share a trusted Docker network.
4. If a separate inbox is using the same ports, stop it from its original folder with `docker compose stop inbox`.
5. From the app's project folder, run `docker compose up -d --build inbox`. Set the app's SMTP host to `inbox` and port to `1025`.

A different Compose project normally creates a separate volume. To keep using an existing inbox and its messages, keep the original project and [share a Docker network](https://docs.docker.com/compose/how-tos/networking/#connecting-multiple-compose-projects) with your app.

## Read captured emails

- **Preview** opens automatically for HTML emails. Use **Expand** and **Collapse** to change the viewing area.
- **HTML source** shows the original markup. **Text** shows the plain-text part when available. Plain-text-only messages open in Text.
- **Headers** shows the message headers. You can also see attachment names and use **Save .eml** to download the original message.
- The inbox refreshes every two seconds. Search by subject, sender, or recipient.

Preview runs in a sandbox. It blocks JavaScript, link navigation, remote images, external stylesheets, and remote fonts. Embedded PNG, JPEG, GIF, WebP, and AVIF images work with CID or base64 sources in `<img>` tags. The original message stays unchanged.

## Stop, restart, and update

| Task | Command |
| --- | --- |
| Stop the inbox and keep messages | `docker compose stop inbox` |
| Start it again | `docker compose up -d` |
| Check status and ports | `docker compose ps` |
| View logs | `docker compose logs inbox` |
| Run tests with a temporary database | `docker compose exec inbox python test_inbox.py` |
| Rebuild after updating project files | `docker compose up -d --build inbox` |

When updating from a ZIP, extract it separately and merge the updated files into your existing project. Keep your custom settings, `.env`, Compose project name, and volume. Rebuild from the original folder and refresh the browser. Existing HTML messages use the updated preview automatically.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Docker cannot connect to the daemon | Start Docker Desktop or Docker Engine and run `docker version` again. |
| Compose cannot find a configuration file | Open the terminal in the folder containing `compose.yaml`. |
| The inbox does not open | Run `docker compose ps` and `docker compose logs inbox`. Check the published web port. |
| The sample arrives but app emails do not | Check the app's SMTP host, port, encryption, and delivery method. Restart any email workers and clear the inbox search. |
| A port is already in use | Choose unused ports using the instructions below. |

### Change the ports

Create or edit `.env` next to `compose.yaml`. For example, use these values to switch to ports `1026` and `8026`.

```dotenv
INBOX_SMTP_PORT=1026
INBOX_WEB_PORT=8026
```

Run `docker compose up -d --build` and open [http://localhost:8026](http://localhost:8026/). Apps running directly on your computer should use `127.0.0.1:1026`. Containers on the shared network still use `inbox:1025`.

### Run without Compose

Use this alternative if you have Docker Engine without Compose. Run these commands from the project folder with the default ports free.

```sh
docker build -t local-inbox .
docker run -d --name local-inbox -p 127.0.0.1:1025:1025 -p 127.0.0.1:8025:8025 -v local-inbox-data:/data local-inbox
```

Open [http://localhost:8025](http://localhost:8025/). Manage this container with `docker logs local-inbox`, `docker stop local-inbox`, and `docker start local-inbox`. This setup uses its own volume, `local-inbox-data`, separate from the Compose volume.

## Storage and limits

- Compose stores the SQLite database at `/data/db/inbox.sqlite3` in the `inbox_data` volume. Keep this volume to preserve your messages across restarts and rebuilds.
- The inbox keeps the **100 most recent messages**. Each message can be up to **5 MiB**, including attachments and MIME encoding.
- Use test data on a trusted development network. The service has no login or TLS. Docker publishes both ports on `127.0.0.1`, and containers on the same network can also reach the service.

## REST API

Use `http://localhost:8025` as the base URL. Get an ID from the message list and replace `{id}` with that number.

| Request | Result |
| --- | --- |
| `GET /api/messages` | Message summaries, newest first |
| `GET /api/messages/{id}` | Message details, bodies, headers, and attachment names |
| `GET /api/messages/{id}/preview` | Sandboxed HTML preview |
| `GET /api/messages/{id}/raw` | Original `.eml` file |
