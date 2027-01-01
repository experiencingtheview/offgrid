# Phone Field Page Checklist

Use this checklist on a real iPhone and a real Android phone. Automated tests
can check the files and routes, but they cannot replace a check on real phones.

## Before you start

1. Connect the computer and the phone to the same local Wi-Fi or Ethernet
   network.
2. Start the OffGrid phone server on the computer.
3. On the computer, open the Field pairing page from the Command Center or go to
   `http://127.0.0.1:<port>/phone/field-pair/` while the phone server runs.
4. Keep the phone screen unlocked and the browser camera ready.

## Field kit on the computer

1. Open Field mode on the computer and find **One-click Field kit**.
2. Choose **Prepare field kit**. Confirm that the page shows a packet, the
   backup result, and a phone pairing code.
3. Print the packet or download the HTML file and check that the contents list
   and sections are readable.
4. On the phone, enter the pairing code in the phone hub when it asks for one.
5. If the laptop lock is on, confirm that private notes and chats lock after
   the idle time and after you close the page. There is no password recovery.

## Install and pairing

1. On the computer, show the Field pairing QR code.
2. Scan the QR code with the phone camera and open the link.
3. Confirm that the Field page opens and shows "Pairing test passed" with the
   card and checklist count.
4. If the pairing test fails, return to the computer for a new code and check
   that both devices use the same network.
5. Install the page:
   - iPhone (Safari): tap Share, then Add to Home Screen.
   - Android (Chrome): tap the browser menu, then Add to Home screen or Install
     app.
6. Read the on-page note: install needs HTTPS or localhost. On an open LAN HTTP
   link, use Add to Home Screen instead.

## Offline reload

1. Open the installed Field page once while the computer's phone server is
   running.
2. On HTTPS or localhost, turn on airplane mode or stop Wi-Fi. Then
   close and reopen the Field page while offline. The cached cards and
   checklists should load, with an **Offline copy** label and the time the copy
   was saved.
3. Confirm that an old copy warns the reader. When the saved copy is older
   than 24 hours, the page should show **Old offline copy** and say the
   guidance may be out of date. It must still show the cached cards.
4. On an open LAN HTTP link, the browser does not allow the offline service
   worker. Return to the local network to load the page. If the page stays
   open and the hub stops answering, Refresh shows the saved **Offline copy**.
5. Turn the network back on, refresh, and confirm the cards load again and the
   **Offline copy** label is gone.

Automated Node tests simulate closing and reopening the page with the saved
browser storage. They do not replace the close-and-reopen check on real phones.

## Large text

1. Turn on "Large text".
2. Confirm that card titles, body text, and buttons grow and stay readable.
3. Close and reopen the page. Confirm that the large-text setting is kept.
4. Check that no text is cut off at the right edge or under a button.

## Read-aloud

1. Open an emergency card and tap "Read aloud".
2. Confirm that the phone voice reads the card text.
3. Tap "Stop" and confirm that reading stops.
4. If the phone has no built-in voice, confirm that the page says so and the
   full card text remains visible.
5. Confirm that no account, cloud service, or sign-in is needed.

## Phone update notice

1. While the Field page is open, update the Field files on the computer and
   reload the phone server.
2. Refresh the page or return to it from the background.
3. Confirm that the "New Field version ready" banner appears and that "Refresh
   to update" loads the page again.

## Spanish language check

1. Open the Language selector on the Field page and choose **Español**.
2. Confirm that the page title, toolbar, buttons, pairing status and privacy
   line show Spanish text. Reload and confirm the choice is kept.
3. Open every emergency card (Primeros auxilios, Agua, Fuego, Electricidad)
   and the 5 base checklists (before work, water, fire, first aid, power).
   Confirm that the Spanish title, steps, stop conditions and disclaimer are
   readable and nothing is cut off. The 4 later safety checklists stay in
   English for now.
4. Open a phrasebook entry. Confirm it shows the Spanish phrase, the English
   line and the rough pronunciation guide.
5. Tap "Leer en voz alta" / "Read aloud" on a Spanish card. Confirm that the
   phone tries the Spanish voice (`es-ES`). If no voice is available, confirm
   the page says so and the full text stays visible.
6. Stop the local hub and Refresh. Confirm the saved copy shows the Spanish
   **Copia sin conexión** label and notice, then start the hub again.
7. Switch back to **English** and confirm the English text returns.
   Also check the **English / Español** selectors on Phone Home, AR Field,
   Studio (sign-in, Translate and Voice panels) and Command Center core
   navigation. Confirm long help text that stays English is expected and
   listed as a gap in TRANSLATION.md.
8. Optional local voice: after
   `sh scripts/termux_voice_setup.sh --install --tts-model-es`, test
   **Speak translation** in Studio. Record whether real Spanish audio plays
   and how long it takes. Do not mark the Spanish voice verified until this
   passes on the phone.

## Results

Record each result on both phones. Use "Pass", "Fail", or "Not checked".

| Check | iPhone | Android | Notes |
| --- | --- | --- | --- |
| Field pairing QR opens the Field page |  |  |  |
| Pairing test passes and shows counts |  |  |  |
| Add to Home Screen works |  |  |  |
| Install prompt works on HTTPS or localhost |  |  |  |
| Offline reload works on HTTPS or localhost |  |  |  |
| Old offline copy warning appears after 24 hours |  |  |  |
| Large text stays readable and is kept |  |  |  |
| Read aloud starts and stops |  |  |  |
| Spanish selector localizes labels, 4 cards, 5 base checklists and offline copy text |  |  |  |
| 4 later safety checklists stay in English (known gap) |  |  |  |
| Spanish phrasebook opens and reads aloud |  |  |  |
| Optional Spanish local voice plays (not yet verified) |  |  |  |
| Text stays visible without a phone voice |  |  |  |
| Update notice appears and refresh works |  |  |  |

Tester: ____________________  Date: ____________

iPhone model and browser: ____________________________________

Android model and browser: ____________________________________
