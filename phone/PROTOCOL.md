# Freefall on the phone

Three programs, and a web app beside the Android one. The phone is a second microphone, speaker and screen for the one Freefall bar that runs on the laptop.

    Android app  <-- TCP over Tailscale, port 47615 -->  gui/phone.py (daemon, user service)  <-- unix socket -->  gui/remote.py (inside the bar)

- The daemon listens only on the laptop's Tailscale IPv4 address. It checks who connects, pairs, locks and unlocks, takes snapshots, keeps the
  laptop awake, starts the bar when a phone connects, and passes everything else between the phone and the bar unchanged.
- Several devices may be connected, and one of them has the bar. Another gets `{"ev":"bar","up":false}` and everything the daemon does itself.
  It takes the bar with `front`, or by talking or typing. When the one with the bar goes, the next one has it.
- The bar listens on `$XDG_RUNTIME_DIR/freefall-guide/phone.sock` (mode 0600). It accepts one connection at a time; a new one replaces the old one.

## Frames (both links, both directions)

    4 bytes  big-endian length of what follows (type + payload), at most 32 MiB. Larger: close the connection.
    1 byte   type
    payload

| type | payload |
|---|---|
| `J` | one UTF-8 JSON object |
| `A` | sound, mono s16le. Phone to laptop: 16000 Hz microphone, any size up to 100 ms per frame. Laptop to phone: 24000 Hz speech |
| `B` | a file: 2 bytes big-endian length of a JSON header, the header, then the bytes of the file |

Unknown JSON fields, `op` and `ev` values are ignored. Every side sends `{"op":"ping"}` / `{"ev":"ping"}` after 15 s without sending anything
and closes the connection after 45 s without receiving anything.

## The web app

`gui/web.py` serves the files in `web/` at `https://<laptop>:47616` (the port can be changed) on the same Tailscale address, once it is switched on.
Its page opens `wss://<laptop>:<port>/link` and speaks this protocol in binary messages: each holds one or more whole frames as above. Differences:

- Pairing needs no `key`, and each browser has its own pairing beside the app's. There is no fingerprint: it unlocks with `password`.
- The certificate is Tailscale's if the tailnet has HTTPS certificates on. Else it is self-signed, and the browser warns once.

**A new feature of the Android app also goes into the web app**, and the other way round unless it makes no sense on a phone.

## Start of a connection

Phone, first frame, within 10 s:

    {"op":"hello","version":1,"device":"Samsung S25","token":"..."}         paired before
    {"op":"hello","version":1,"device":"Samsung S25","code":"123456","key":"base64 X.509 SubjectPublicKeyInfo"}    pairing
    {"op":"hello","version":1,"device":"Samsung S25"}                        has no token yet: asks the laptop to show a code

Daemon:

    {"ev":"welcome","laptop":"name","locked":true,"challenge":"base64","token":"only when just paired"}
    {"ev":"pair"}                         a 6-digit code is now shown on the laptop (or by `phone.py pair`). Send hello with code and key on the same connection
    {"ev":"denied","reason":"One sentence for the user.","forget":true}     then closes. forget: throw the token away and pair again

Nothing else is accepted or sent before welcome, except that the phone sends pings while the user types the code (the daemon stays silent then). Two things must fit: the Tailscale identity (same user as the laptop, and after pairing the same
device) and the token. `key` is the public half of an EC P-256 key in the Android Keystore that signs only right after a fingerprint.

## Phone to daemon (never reach the bar)

    {"op":"unlock","signature":"base64"}     SHA256withECDSA (DER) over the UTF-8 bytes "freefall-unlock:" + challenge, as in the last challenge received
    {"op":"lock"}                            lock now
    {"op":"snapshot"}                        a picture of the laptop screen now, without the model
    {"op":"live","on":true}                  the laptop screen from now on, up to 10 pictures a second, until on:false or the end of the connection
          "fast":true: up to 25 a second, for computer mode. "monitor":"DP-1": that one instead of the one in use. Sent again, it replaces the last
    {"op":"front"}                           this device is looked at now: it gets the bar
    {"op":"password","text":"..."}           types the password into the laptop's lock screen, which checks it. lock follows, after error if it was wrong
    {"op":"input","kind":"move","x":0.5,"y":0.5}          the mouse, as fractions of the live picture. Needs a live view and an unlocked laptop
    {"op":"input","kind":"button","button":"left","down":true,"x":0.5,"y":0.5}     left, right or middle. x and y may be missing
    {"op":"input","kind":"scroll","dx":0,"dy":1}          in notches, whole numbers, down and right are positive. May have x and y
    {"op":"input","kind":"key","key":"KeyA","down":true}  KeyboardEvent.code. The laptop repeats a held key itself
    {"op":"input","kind":"text","text":"é"}               types any text
    {"op":"input","kind":"release"}          lets go of everything that is held. Also happens when the connection ends
    {"op":"web"}                             asks for the state of the web app. With "on":true or false it starts or stops, with "port":47700 it moves
    {"op":"seen"}                            after every live picture, once it is shown. Only two may be unanswered, so a slow network gets fewer
    {"op":"bye"}                             the user disconnects on purpose: locks at once what the phone had unlocked
    {"op":"ping"}

## Daemon to phone

    {"ev":"lock","locked":false,"challenge":"base64"}    whenever the lock state changes, and after every failed unlock (a challenge is used once)
    {"ev":"error","text":"One sentence."}
    B {"kind":"snapshot","mime":"image/jpeg","name":"Laptop 14:03"}
    B {"kind":"live","mime":"image/jpeg","name":"Laptop"}      replaces the last one. Not sent while nothing changes or the laptop is locked
    {"ev":"bar","up":false}    the bar is not there (starting, or closed). {"ev":"bar","up":true} when it is: the bar then sends its whole state, `state` first

    {"ev":"monitors","items":["eDP-1","DP-1"],"shown":"eDP-1"}      during a live view, at its start and on a change
    {"ev":"web","on":true,"running":true,"port":47616,"url":"https://laptop.example.ts.net:47616","browsers":1,"error":""}
          the web app, after the welcome, on a change and as the answer to web. on: wanted. running: reachable. url: "" unless it runs.
          browsers: connected now. error: a sentence, when it or the last change did not work. A port that cannot be used leaves all as it was

## Phone to bar (passed on)

    {"op":"mic","on":true}         A frames follow until on:false. The bar may switch it off too, see state
    {"op":"mic","on":true,"standby":true}      the microphone stays on, but only the name counts from now on. Ignored while it is off or the voice is at the laptop
    {"op":"say","text":"..."}      typed instead of spoken
    B {"kind":"picture","mime":"image/jpeg","name":"IMG_1.jpg"}      a picture, sent just before the message that it belongs to
    {"op":"say","text":"...","pictures":2}           with the last 2 pictures (at most 4; 0 or missing: none). text may be "" then
    {"op":"tell","id":"...","text":"...","pictures":1}      a message to a background agent, with pictures as in say. A failure: error
    {"op":"answer","id":"...","yes":true}
    {"op":"stop"}                  stops the task and the speech, like the stop button
    {"op":"hush"}                  stops only the speech
    {"op":"clear"}                 a new conversation, without marks
    {"op":"model","scope":"guide","id":"claude"}   save the next guide model. Use scope "agent" for background work
    {"op":"sound","on":true}       whether answers are spoken on the phone. On at the start
    {"op":"tasks","on":true}       a screen with the background tasks is visible, on:false when it goes away. Off at the start
    {"op":"task","id":"..."}       the task whose chat is open there, "" for none
    {"op":"screen","on":false}     switches the laptop's own screen. state follows when it is done, or error
    {"op":"override","on":true}    nothing asks for permission any more, until on:false or the assistant turns it off. Only for a press of its button
    {"op":"companion","on":true}   the phone is a control pad: voice and microphone go to the laptop (state: here) and the bar to the side.
          on:false when the user leaves it. Ends with the connection, so send it again after "bar" up:true.
          With "independent":true the microphone and voice are on the phone instead
    {"op":"laptop","mic":"on"}     the laptop's own microphone: on (also ends standby), standby or off. {"op":"laptop","sound":false}: Freefall's voice there
    {"op":"do","name":"volume up"}      also volume down, mute (toggles), play pause, next track, previous track, previous workspace, next workspace,
          next window, fullscreen, brightness up, brightness down. Not while locked
    {"op":"say","text":"...","stay":true}       typed on the control pad: voice and microphone stay at the laptop
    {"op":"notes","on":true}       the notepad is visible, on:false when it goes away. Off at the start
    {"op":"kept","on":true}        this phone keeps a copy of notes and memories: tell them now and whenever they change. Off at the start.
          This, keep and later: only after "bar" up:true
    {"op":"keep","id":"c1","note":"Shopping","was":"milk","text":"milk, eggs"}     a note that was changed on the phone.
          was null: it is new there. text null: deleted there. Answered by keeps
    {"op":"keep","id":"c2","memory":true,"was":null,"text":"The bike code is blue"}       the same for a memory
    {"op":"later","stay":false,"items":[{"id":"q1","text":"Start an agent that ..."}]}    requests to carry out now, in this order (at most 20
          waiting, text at most 2000 characters). stay:true: voice and microphone stay where they are, unless the laptop is locked
    A frames

sound, say and mic may include speechSpeed (integer percent, 75 to 200 in steps of 5, default 100).
It changes only synthesized phone replies. Include it on the first request in case the bar just started.

mic on:true and say also bring the voice to the phone when it is at the laptop (state: here). Everything else leaves it there.

## Bar to phone (passed on)

    {"ev":"state","status":"Listening","line":"open the report","model":"Codex Terra","name":"Freefall","mic":true,"standby":false,"busy":false,"here":false,"working":1,"tasks":3,"screen":true,"override":false}
          after connecting and whenever any of it changes. line: what it does right now, may be "". mic: whether the bar takes microphone sound.
          When it turns false, the phone stops recording (the user said "mute"). standby: after a while without talk, or when the user says
          "stop listening", only its name counts. The phone then sends A frames only while there is sound, 0.6 s before to 1.2 s after it.
          here: the user did not talk or type on the phone last, so it gives no notice of messages. Microphone, speech and marks are there. The phone still gets the words
          working: background agents and commands that are starting or working. tasks: all of them. screen: whether the laptop's own
          screen is lit, left out when that is unknown. override: nothing asks for permission
    {"ev":"tasks","items":[{"id":"a1","name":"Tidy notes","state":"working","meta":"Opus 5.6 · high · 2 min","line":"Reading files"}]}
          only while asked for, whenever it changes. The agents and commands of the desktop panel, in its order and words. state:
          starting, working, waiting, done, failed or stopped. For a command, name is the command
    {"ev":"task","id":"a1","chat":[{"who":"user","text":"..."}]}      only the open one, whenever it changes. who: user, agent or output (the
          last 3000 characters of a command). An agent: the request, the messages both ways, open questions, and the result at the end.
          chat [] : there is no such task any more
          What the user sent with pictures has one line "Picture from the user: <path>" for each at its end
    {"ev":"notes","items":[{"name":"Mail to Bo","text":"Hi Bo,..."}]}      only while asked for, whenever it changes. All notes, the last one
          changed first. Empty while the laptop is locked
    {"ev":"kept","notes":[{"name":"Shopping","text":"milk"}],"memories":["The bike code is blue"]}     all of it, last changed
          note first. Only while asked for, when it changes, never while the laptop is locked
    {"ev":"keeps","id":"c1","error":""}       that change is in. error: one sentence, it is not
    {"ev":"later","id":"q1"}                  that request was started (now or on an earlier connection). The phone drops it
    {"ev":"companion","status":"Listening","mic":true,"standby":false,"sound":true,"volume":40,"muted":false,"playing":"Song · Band","plays":true}
          only in companion mode, whenever it changes: the laptop itself, while state is about the phone. The last four are left out while unknown
    {"ev":"plans","items":[{"name":"Codex","fiveHour":70,"week":null,"text":"..."}]}       only in companion mode: what is left of both, as in usage
    {"ev":"notepad","on":true}     the assistant opens the notepad on the phone, on:false closes it
    {"ev":"models","guide":[{"id":"claude","label":"Claude Haiku"}],"agent":[{"id":"auto","label":"Automatic"}],"guideSelected":"claude","agentSelected":"auto"}
          after connecting and when choices change. Options come from the bar. Selection applies to new work, so state.model can still show the guide model running now.
    {"ev":"usage","fiveHour":50,"week":82,"text":"Codex usage\n5-hour: 50% left, resets 18:23\nWeekly: 82% left, resets Mon"}
          percent left of the limits of the chosen model's provider, after connecting and on a change. null: not known, or no limit. text: the same in words, may be ""
    {"ev":"heard","text":"what the user is saying so far","final":false}      final:true: a finished request. Replaces the line that is not final
    {"ev":"text","text":"the answer so far","done":false}       streams: the whole text each time. done:true: it is complete. The next one is a new message
    {"ev":"ask","id":"...","text":"Delete the folder?"}         a yes or no question. Voice, typing or buttons can answer it
    {"ev":"asked","id":"..."}                                   it is answered or gone
    {"ev":"error","text":"One sentence."}
    {"ev":"hush"}                  throw away all speech that has not been played yet
    A frames                       speech, to be played in order
    B {"kind":"file","mime":"...","name":"notes.md"}            opens in the viewer
    B {"kind":"stage","mime":"image/webp","part":"back"}        what lies under the marks: a picture of the laptop screen
    B {"kind":"stage","mime":"image/webp","part":"ink"}         the drawings, marks and placed pictures, transparent elsewhere. Same ratio as back. Replaces the last one
    {"ev":"stage","back":true,"ink":true}                       which parts are shown now. Both false: the stage is empty and goes away

Every keep and later may come twice (an ack was lost) and then changes nothing and is acknowledged again.

A note changed on both sides: none is lost. The phone's goes to a note "<name> phone" ("<name> phone 2", ...). Deleted on one side and
changed on the other: the changed text stays.

Requests for later run one at a time, each as if it had been typed on the phone, so that all the usual rules and questions apply. The next
one waits until the bar is idle. Its id is stored on disk before it starts, so that no request ever runs twice. Those still waiting when
the connection ends are forgotten: the phone sends them again.

Files: `text/markdown` comes ready made as `text/html` with the original name. Everything readable comes as `text/plain` (UTF-8), `text/html`
(no scripts, no network), `image/*` or `application/pdf`. Anything else can only be saved or shared from the viewer.
