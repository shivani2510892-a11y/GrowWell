# Three-minute demo

**You need:** a laptop, two phones and a Wi-Fi router with no internet cable.

**Before recording:** start the hub, set up both phones for offline use, make a class, and join it as Asha and Ravi with its QR code. In **School**, add a second teacher. Save all lessons on Asha's phone and none on Ravi's. Add one large PDF (20 MB or more) from the teacher's **Lessons** page and save it on Asha's phone. Keep the hub's **Network** page open.

| Time | Show | Say |
|---|---|---|
| 0:00 | The router with no internet cable | "One hundred students, one device with internet. That device becomes the school." |
| 0:20 | The **Network** page with both phones on it | "This laptop is the hub. These are real devices, and nothing here is simulated." |
| 0:35 | **Stop the hub.** On Asha's phone, open a lesson and take the quiz. Get some answers wrong. | "The hub is off. The lesson opens and the quiz is marked on the phone." |
| 1:10 | Asha's home page, now suggesting the lesson again, then **My work** | "It noticed what she needs to review. Her work is waiting to send." |
| 1:25 | **Start the hub.** Watch the waiting items clear, then open your class | "No button pressed. The teacher sees who needs help, and with what." |
| 1:50 | On Ravi's phone, open **Nearby** and get the large PDF from Asha. Show the green line on the map. | "This goes from phone to phone, not through the hub." |
| 2:10 | **Stop the hub during the transfer.** It still finishes. | "The hub is gone, and they're still sharing. Every file is checked before it's kept." |
| 2:35 | Start the hub. The transfer appears in **What happened**. | "We're in the [your division] division. I designed the idea and wrote the brief, and Claude, an AI assistant, wrote the code from it. One connection. An entire learning community." |

The [hackathon rules](https://www.cosmohacks.com/rules.html) ask the video to state your division and show how you used AI, so keep that line in.

To stop the hub, press Ctrl+C in its window. To start it, run the start file again. Practise the stop at 2:10, because small files finish too fast to interrupt.

## Questions judges may ask

- **What if two devices send the same work?** Each record has an id made on the device, so the hub keeps one copy.
- **What if a student changes a file before sharing it?** Its checksum no longer matches the hub's list, so the other phone refuses it.
- **Why install a certificate?** Browsers allow offline apps only on secure pages. The certificate is limited to local addresses.
- **Is the suggestion engine AI?** No. It is a set of rules that runs offline and can explain each suggestion.
- **How many students can it serve?** In our load test, 100 simulated students joined, downloaded the starter library and sent their work in about 20 seconds, with no record lost or repeated.
