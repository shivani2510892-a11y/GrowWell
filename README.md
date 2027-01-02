# GrowWell

**One connection. An entire learning community.**

GrowWell turns one laptop into a learning hub for a whole community. Students save lessons over local Wi-Fi, learn and take quizzes with no connection at all, and swap files directly from phone to phone. Their work reaches the teacher the next time any of it can.

Made for Cosmo Hacks 2026, "Tech for Student & Community Life".

![A student's phone, working with no hub nearby](docs/images/student.png)

## Try it

You need [Python 3.10 or newer](https://www.python.org/downloads/). The first run needs internet to install.

- **Windows:** double-click `start-hub.bat`. If Windows Firewall asks, allow access on private networks.
- **macOS or Linux:** run `./start-hub.sh`

Then:

1. Open <http://localhost:8080> on that computer, name the hub, and enter your name and a passcode. You are the **lead teacher**.
2. Choose **New class**, then scan the class's QR code with a phone on the same Wi-Fi.
3. On the phone, join as a student, then follow **Use GrowWell without Wi-Fi** once to set it up for offline use.

To add other teachers, open **School**. Each one gets their own passcode and makes their own classes.

**Updating a hub from before teachers had their own sign-ins?** Replace the files and start it as usual. It asks once for your name and the passcode you already use. Your lessons, students and results stay, and existing students go into a class called **My class**. The hub first saves a copy of its data as `growwell-before-update.db`, next to the original.

If a phone can't open the address, check that it's on the same Wi-Fi as the hub. On Windows, also check that the firewall allows Python on that network. Windows treats many Wi-Fi networks as public and blocks them unless you allow it.

On Windows, the hub keeps its data in `%LOCALAPPDATA%\GrowWell`. On macOS and Linux it is in `growwell-data`, next to the start file.

The Wi-Fi doesn't need internet, so any router works. Windows' own Mobile Hotspot may refuse to start without internet and accepts only a few devices, so use a router for a class.

## What it does

| | |
|---|---|
| **Offline learning** | Lessons, pictures, PDFs and quizzes are stored on the device. Quizzes are marked there too. |
| **Community hub** | A laptop holds the library and serves it on the local network. Teachers can queue a web link, and the hub downloads it when it next has internet. |
| **Phone to phone** | Students send files directly to each other over WebRTC. Every file is checked against its SHA-256 checksum. |
| **Sync** | Work queues on the device and sends itself when the hub is back. Interrupted downloads continue where they stopped. |
| **Teachers and classes** | Each teacher has their own sign-in and classes, and sees only their own students. A student joins any number of classes with one account, using a code from each teacher. |
| **Teacher dashboard** | Write lessons and quizzes, see who needs help with which topic, and reset PINs. |
| **Suggestions** | The app picks what to study next from quiz results, finished lessons and what is saved. It works offline. |
| **Live network map** | Shows real devices, transfers and waiting work as they happen. |

![The network map during a phone-to-phone transfer](docs/images/network.png)

[How it works](docs/ARCHITECTURE.md) covers the design, the sync rules and the limits. [The demo script](docs/DEMO.md) is a three-minute walkthrough.

## Link hubs through the cloud

A cloud server is the same program with a different role. It can use SQLite, or PostgreSQL such as Supabase:

```sh
cd server && pip install -r requirements.txt
GROWWELL_ROLE=cloud DATABASE_URL="postgresql://..." GROWWELL_PASSCODE="..." GROWWELL_COMMUNITY_KEY="..." python -m growwell
```

Put it behind HTTPS, then enter its address and community key on each hub's **Connect** page. Two hubs on one network can also link directly.

## Develop

```sh
cd web && npm install && npm run dev      # app, using the hub on port 8080
cd web && npm run build                   # rebuilds what the hub serves
cd web && npm test                        # marking, suggestions, device storage
cd server && pip install -r requirements-dev.txt && python -m pytest
cd web && node tests/e2e.mjs              # real hub and browsers; needs Linux, Chrome and certutil
cd server && python tests/load.py http://localhost:8080 220 6   # a school at once; needs a new, empty hub
```

Built with FastAPI, SQLAlchemy, React, Vite, IndexedDB, a service worker, WebRTC and mDNS.

## AI disclosure

GrowWell was built with **Claude**, an AI assistant made by Anthropic, using Claude Code.

**Shivani** came up with GrowWell: the problem, the idea of one connected device serving a whole community, the name and the tagline. Shivani also wrote the project brief, which set out the seven modules, what each one must do and which technologies to explore.

**Claude**, working from that brief:

- researched the options and chose the technical design, including WebRTC for phone-to-phone sharing
- wrote the code for the hub, the student app and the teacher dashboard
- wrote the starter lessons, quizzes and diagrams
- wrote and ran the automated tests
- wrote this README, the design notes and the demo script

GrowWell doesn't use AI while it runs. Its study suggestions come from [fixed rules](docs/ARCHITECTURE.md#suggestions) that work offline.
