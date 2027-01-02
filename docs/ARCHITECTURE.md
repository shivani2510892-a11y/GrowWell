# How GrowWell works

```
 phone ──┐                        ┌── phone
         │ Wi-Fi          Wi-Fi   │
 phone ──┼────── hub (laptop) ────┼── phone
   │     │           │            │     │
   └─────┴─ direct (WebRTC) ──────┴─────┘
                     │ whenever there is internet
              cloud, or another hub
```

| Part | Where | Job |
|---|---|---|
| Hub | `server/growwell` (FastAPI, SQLite) | Holds the library, accepts work, introduces devices to each other |
| Student app | `web/src/student`, `web/src/lib` | Runs from the device, stores everything in IndexedDB |
| Teacher app | `web/src/teacher` | Lessons, progress and the network map |
| Cloud | The hub program with `GROWWELL_ROLE=cloud` | Lets hubs exchange lessons and backs up progress |

## Files are named by their contents

Each file is stored under the SHA-256 of its bytes. This one choice gives three things:

- The same file is never stored or downloaded twice.
- Any copy can be checked, whoever it came from.
- A half-finished download can continue from any source. It can start from the hub and finish from a classmate.

A student's phone checks a classmate's file against the checksum in the **hub's** list, not one the classmate sends. An altered file is refused.

## Sync

A finished quiz is saved and queued in one database transaction, so one can't happen without the other. The app asks the hub for a reply every 10 seconds, because a browser's own "online" flag only says that Wi-Fi is on. When the hub answers:

1. The device sends queued work in batches of 25. An item leaves the queue only after the hub confirms it.
2. The device asks for everything changed since its last sync. Every change on a hub gets the next number from one counter, so this is a simple "after number 412".

If the connection drops, the same step runs again. Repeats are harmless because each record's id is made on the device.

| Data | When two versions meet |
|---|---|
| Quiz attempts, finished lessons | Never overwritten. All are kept, and a repeated id is ignored. |
| Reading progress | The furthest percentage wins, finished stays finished, and the latest position wins. |
| Teachers, classes, who is in a class | The latest change wins. |
| Lessons and quizzes | The higher version wins, then the later edit, then a fixed tie-break. The losing edit's file and title stay on record. |

The hub marks each quiz again using the exact version the student saw. Device clocks are often wrong, so the app follows the hub's clock, and the hub treats times in the future as now.

If a hub is lost and replaced, phones notice the new hub and send their finished lessons and quizzes again. Students then join their classes again with the codes, unless the new hub gets them from a linked one.

## Teachers and classes

One student account can be in many classes, and one teacher can have many classes. A class joins three things: a teacher, its students, and the lessons the teacher ticked. Quizzes and files follow their lesson.

| Who | Sees and changes |
|---|---|
| Student | Their own work. Their classes' lessons come first, and the rest of the library is still there. Nearby shows classmates only. |
| Teacher | The students in their own classes, and those students' work on that class's lessons. A maths teacher doesn't see science results. They can use any lesson but change only their own. |
| Lead teacher | The same, plus teacher accounts, every student's name and PIN reset, every lesson, the whole network map and links to other hubs. Not results from other teachers' classes. |

The hub applies these rules to every request and live update, so hiding a button is never what protects a student.

A phone keeps its list of classes, so everything works offline. Joining a class needs the hub, because the hub checks the code.

Removing a teacher moves their classes to the lead. Removing a student from a class, or a class itself, never deletes anyone's work.

## How many students

`server/tests/load.py` plays a whole school arriving at once: 220 students, each joining the classes of 6 teachers, downloading lessons and sending a quiz twice, while every teacher's page is open. On a 4-core computer it took about 40 seconds, and the slowest single request took about 5. Every quiz arrived exactly once, and every teacher saw exactly their own students.

This runs on one computer, so it doesn't test Wi-Fi. Home routers often struggle with more than about 30 devices, so a school needs proper access points, or one hub per building linked together.

Two choices keep this affordable. Phones are told only what changed in the list of classmates, not the whole list again. Checking PINs, which uses a lot of memory on purpose, happens a few at a time.

## Why WebRTC for phone to phone

| Option | Problem |
|---|---|
| Web Bluetooth | A web page can't act as the receiving side, and it isn't available on iPhone |
| Wi-Fi Direct, Nearby Share | Not available to web pages; needs a native app on each platform |
| Each phone runs a server | Browsers can't accept incoming connections |
| **WebRTC data channels** | Works in current mobile browsers, encrypted, direct over local Wi-Fi |

WebRTC needs someone to introduce the two devices, and the hub does this. After that, the connection doesn't use the hub, and sharing carries on if the hub is switched off. No internet servers (STUN or TURN) are involved.

Browsers hide a device's local address behind a random `.local` name that many routers can't look up. The hub can see the real address, so it passes that along as well.

## Why each phone needs one setup step

Browsers allow offline apps (service workers) only on secure pages, and a laptop in a village can't have an ordinary web certificate. So the hub makes its own certificate authority, and each device trusts it once. The authority is restricted to local names and private addresses, so it can't vouch for a website on the internet.

Before setup, the app still works in the browser while the hub is in reach.

## Finding the hub

The hub announces itself as `growwell.local` using multicast DNS, and finds other hubs the same way. Web pages can't search the network themselves, so a phone's first visit uses the QR code or address.

## Suggestions

Each topic's mastery is a weighted score in which the latest attempt counts for 65%. The rules, in order of weight:

1. A low score on a topic whose earlier lesson is also weak: go back to the earlier lesson.
2. A low score: read this lesson again.
3. A lesson that is part-read: carry on.
4. A finished lesson with an untried quiz: take the quiz.
5. A lesson whose earlier lessons are all done: start it.
6. A quiz passed over a week ago: refresh it.

Items saved on the device rank higher. The rules are plain code rather than a trained model, so they run on any phone and each suggestion can say why it was made.

## The network map

Every item on the map comes from the hub: an open connection, bytes being sent, or an event stored when it happened. Transfers between phones are reported by the receiving phone. If the hub was off at the time, the report arrives later.

## Limits

- **First meeting needs the hub.** Two phones that have never met can't connect without it.
- **Some routers keep devices apart** ("client isolation" or "guest mode"). Phone-to-phone sharing then fails, and the app downloads from the hub if it can.
- **`growwell.local` needs Android 12 or later.** Older phones can use the hub's address instead. Give the hub a fixed address in the router, because a browser treats a new address as a new app.
- **Answers are on the device.** Marking offline requires it, so a determined student could find them. Use these quizzes for learning, not exams.
- **PINs are short.** They keep students' work apart on shared phones. They aren't strong security, and before setup the first connection isn't encrypted.
- **The community key is powerful.** Anyone who has it can read and add records on that hub or cloud, including teacher accounts. It can't change the lead teacher, whose passcode never leaves the hub. So a lead signs in only on their own hub.
- **Anyone with a class code can join that class.** The teacher can remove a student and change the code.
- **A lost lead passcode can't be reset.** Keep it somewhere safe.
- **Browsers can clear storage.** The app asks to be kept, and iPhones are the strictest. Work that has synced is safe on the hub.
