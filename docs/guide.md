# Freefall for Hyprland

Launch Freefall from the application menu or run ~/.local/bin/freefall-gui.
The original ~/.local/bin/freefall v0.3.2 CLI is unchanged.
The launcher runs freefall-guide.service on demand. Closing the bar shuts down its worker.

## Controls

- Click the mode button to cycle through Drive, Guide and Dry run. Starting the mic or submitting text in Drive enables desktop control immediately. Super+Escape closes Freefall immediately. The square stops the current session.
- Drive only asks before something that cannot be taken back: paying, sending, submitting, deleting for good, passwords,
  closing a window you had open. Answer **yes** or **no** by voice, or click. “Yes, but…” declines and passes on the change.
- Drive uses the bundled Freefall Session, SessionBrain, instant command grammar, safety gate, task history and result acknowledgments. The Linux adapter handles desktop entries, virtual keyboard and pointer input. Guide can draw but cannot operate the desktop. Dry run previews actions.
- The selected display is captured during speech and throughout active screen tasks. Codex can receive multiple frames. Screen-off chat has no desktop tools. No private-window or background automation mode is provided.


- Click the model name to cycle **Codex Terra**, **Claude Haiku** and **Qwen NPU**. The choice persists in
  ~/.config/freefall/guide-model. Switching stops voice, discards this conversation and unloads the previous worker.
- Fast mode gives Terra Codex's Fast tier: replies start about 0.8 s sooner, and it uses your Codex plan about 2.5 times
  as fast. It is off by default. Ask for it in your own words (“can you go quicker?”, “save my usage again”), or ask what it is.
- While Freefall does something, a slim line in the bar shows what: the command, the text it writes, the words it marks.
  Passwords are masked.
- The small arrow in the bar opens details: tokens per second, session duration, tokens used, and how much of the
  subscription of the chosen model is left. The speed includes hidden reasoning. A few helper calls are not counted (spend.py).
- To give it another name, open the arrow, type it under Name and press Enter. The bar starts anew.
  The name is the word that wakes it, and only the new one works then. Everyday words cause false alarms, and unusual
  names are often misheard. It is kept in ~/.config/freefall/guide-name. Empty the field to get Freefall back.
- Drag the orange drop to position the bar. The arrow switches edges.
- Click the microphone to start listening. Wait for Listening and speak naturally.
  Say “stop listening” or “mute for a second” for standby. The darker red mic stays open.
  After 20 seconds without a request it goes on standby by itself (IDLE in app.py), also while it works. That standby
  ends when the work is done, when an agent or a background command reports, or when something needs a yes or no.
  Standby you asked for lasts until you call it. “Do this and that, and then go on standby” works too.
  Speech is transcribed locally. A local filter sends plausible wake phrases, including mentions of Freefall,
  to the selected model as text for an intent check. Other standby speech is ignored.
  Say “Freefall”, “start listening again” or “Freefall, open Firefox” to return.
  If classification fails, Freefall stays on standby or enters it for a possible sleep request.
- For a full mute, click the active mic, say “turn my microphone off” while awake or click the recording dot in Waybar.
  Current work continues. The square stops the session, muted or not. When only
  background agents or commands are left, it stops those. Speak again while listening to interrupt a spoken reply.
- Click the keyboard to type. Press Escape to close the field.
- Right-click the speaker to choose a voice: Heart, Bella, Emma, Michael, Puck or George. Or say “change your voice” or
  “use the Emma voice”. The choice persists in ~/.config/freefall/guide-voice. More Kokoro voices can be added to VOICES
  in speak.py.
- The speaker toggles spoken answers. The square stops voice and ongoing work.
  Kokoro starts with a sentence, a short clause or five complete words as the answer appears. The rest plays in order. Short replies may finish generating before speech starts.
  Successful desktop actions stay silent. Freefall only speaks text that is also shown on screen: answers and questions to you.
  Drawings appear stroke by stroke and stay through later requests. Say “clear it”
  or “clear drawings” to erase the overlay while keeping the conversation.
  The Clear button removes both the conversation and drawings.
- Written text goes away once there was time to read it (PER_WORD, MIN_READ and AFTER_READ in app.py). Questions stay longer. The model is told which text
  of its own is still on screen, and can remove it earlier or keep it when you need it for longer.
- Click the display to disable screen sharing before asking a question.
  This stops voice and resets conversation history. Reopen on another monitor
  to change the display.
- Waybar turns red while the voice capture stream is open, including during replies.
  Click to toggle voice. Right-click to close Freefall.

## Background agents

Freefall hands work that has to be made or worked out (an app, a script, debugging, research) to a bigger model that works
on its own. You can go on using Freefall meanwhile. It tells you when an agent is finished or asks something, and does what
you wanted next, like opening the result.

- “Code me a tip calculator website and open it when it's ready”, “assign an Astra agent on high effort to find out why my
  build fails”, “give this to Opus”. Models: Astra 6.3, Sol 6.2, Terra 6.1, Opus 5.6, Sonnet 5.6, Haiku 5.5.
- “Tell it to make the button green” steers without interrupting. “Ask it which file it is editing” gets its own answer.
  “Stop that agent.”
- “What are your agents working on?”, “how many are running?”, “what models are they?”, “how much usage is left?”
- “Show me that agent in T3” opens its thread. With T3 Code running, agents are normal threads in its project **Freefall**
  (~/Freefall). Without T3 they run directly through Codex or Claude Code.
- “Prompt this agent to…”, “open Codex”, “look at my running agent” are about what is on the screen, not about these.
- The gear button in the bar shows how many agents work and opens a panel: model, effort, threads, plan, activity, usage
  left, with fields to steer, answer or stop each one.
- Without a named model it picks Opus or Astra by what is left of each subscription and how fast each uses it up, Sol for small
  jobs or when both run low (pick() in usage.py). Usage is read from the two command line tools and costs no model turn.
- Each agent gets its own folder in ~/Freefall, or the project folder you name.

## Background terminal

For files, system information and commands nobody needs to watch, Freefall runs a command in the background. Plainly
read-only commands run at once. Others are first judged by Claude Haiku (Terra if that fails). Deleting for good,
administrator rights, uploading, reading secrets and similar ask for your yes or no first (shell.py). A long command goes
on by itself and is reported when it ends.

## Messages and dictation

“Tell Maya I'm late”, “prompt this agent to…”, “send it”: that is the order to send, so it goes out without another question.
The same message twice, paying and deleting still ask. “Write a reply saying…” only writes it: say “send it” when it is right.

“Dictate what I'm saying” or “write down exactly what I'm saying” starts a dictation, and nothing else does: Freefall writes into the
field while you talk and never sends on its own. It keeps your words, unless you ask it to phrase them.
Go on talking to add to it. “No wait, the header, not the footer” corrects what is written. When you talk to Freefall
instead of to the reader (“make that shorter”, “Freefall, scroll down”), it does that and does not write it down.
“Send it” or “I'm ready” sends it. “Stop”, “cancel” or “Freefall, stop” ends the dictation at once and leaves the text unsent.
A sentence that ends in the middle (“…and”) is waited for. Do not type in
that field yourself meanwhile: Freefall corrects from the end and does not see your changes. See dictate.py.

## Marking and reading the screen

“Highlight the adjectives”, “circle the total”, “underline the sentence about the cost”: the model only names the words.
Freefall finds them on the picture of the screen with Tesseract (textmark.py) and puts the mark exactly there. Clicks on
something with text snap to that text in the same way, and apps that do not tell their controls are read from the
picture. This works in any app. It takes about 0.3 to 0.5 s and only happens when needed. Icons without text are
still placed by the model's eye. Needs the packages tesseract and tesseract-data-eng.

## Drawing

“Draw a tree” streams 20 to 45 coloured strokes from one model reply, over the screen (sketch.py). Name a place or size to
put it somewhere (“a small boat in the top right”). “Find and highlight…” and “where is…” mark something on the screen.
Freefall draws nothing unless you ask. The local Qwen model cannot draw pictures and says so.

## Pictures

Freefall puts pictures on top of the screen, anywhere and at any size: “put my last screenshot in the top right”, “show
that cat picture across the whole screen”, “pin this part of the page to the left”.

- From a file, an https address, the clipboard, or a fresh screenshot of the screen or a part of it (picture.py).
- “Make it bigger”, “move it down”. Undo and clear work as for drawings.
- Clicks go through a picture to what is below.
- Still pictures only (an animation shows its first frame), no svg or pdf (it converts them to png first), and not with
  Qwen.

## Acting while you speak

In Drive, each step starts once you move on to the next one. “Open Firefox and
go…” opens Firefox before the sentence ends. The rest runs when you finish.

- The step you are still saying always waits, and so does a single-step request.
- Typing, Enter, send, delete, buy, close, save and similar steps wait for the
  full sentence, along with every step after them.
- “Wait”, “no”, “actually”, “instead”, “if” and similar words stop early steps.
  Whatever already ran stays done, and the model is told about it.
- A step that needs approval is left for the full sentence, which then asks.
- The word lists are in ahead.py. Check them with test_ahead.py.

## Talking while it works

A running Drive task keeps going while you talk. What you say decides what happens:

- “Stop”, “cancel”, “hold on” or “never mind” stops it.
- A correction, a detail or a new action (“no, the green one”, “and turn off emails too”, “open Spotify instead”) steers
  the running task. It adapts from its next step.
- A question is answered by voice while the task continues, without screen access.
- Anything else is ignored.

## Requests and follow-ups

- A request can be one action or a goal. For a goal it works out the steps, up to 40 model turns or 10 minutes.
- Only with Qwen do information requests in Drive run in Guide. Select Guide explicitly for read-only work.
- Simple greetings are acknowledged locally. The bar shows status only, along with the keyboard field and approval prompts when needed. Speech and ordinary replies stay off screen. Only explicit written answers and drawing commands appear in the click-through overlay.
- Drive uses desktop entry names, generic roles and keywords. A name that is not an installed app or home folder goes to the model, which works out the website or on-screen target. Failed steps go back to it to try another way. Recent turns, including failures, are kept in memory until cleared. Declined actions are never retried automatically.
- To teach a launcher binding say “my terminal is Alt plus T”. Only active Hyprland exec bindings qualify. This saves the mapping separately in ~/.config/freefall/launcher-keys.json. Remove that file to forget saved mappings.
- Ctrl+W closes a tab without asking. So does closing a window the task opened, or one you asked to close.
- With toolkit accessibility enabled, access.py names the control under a click and the one that has the keyboard. That
  control decides whether to ask (permission.py). It also reads the full text of a window, with what is scrolled away.
  If an app hides its controls, a task that mentions sending, deleting or paying asks once.
- A visible terminal that is running something is left alone and a new one opens. Commands that delete for good, publish or power off ask first (LOSES in permission.py).

## Data flow

Audio stays local. Kokoro 82M (speak.py, model in ../kokoro) makes the speech on the CPU, about 600 MB of memory while the bar is open. A temporary PipeWire WebRTC echo canceller routes only this
session's input and speech output. Silero detects speech. Parakeet transcribes
through Freefall's VoicePipeline, including local partials and early transcription.
In Drive, finished steps of a sentence can trigger desktop actions and reach the selected model before you stop talking. Because the microphone remains on during speech,
nearby voices or loud playback may interrupt a reply or trigger a new turn.

With sharing enabled the guide samples the chosen display about every 300 ms
during speech, using Freefall ChangeGate and FrameRing. Typed requests use a single
capture. There is no window redaction. Task frames, transcript and recent text
history go to the selected provider. Screen samples are held in memory. Clear or switch
models before discussing unrelated private content.

Codex uses the ChatGPT provider from the extracted Freefall 0.3.2 AppImage
and ~/.config/freefall/config.toml. It reuses a read-only Codex app-server.
Claude uses your signed-in Claude Code CLI and its subscription quota. It keeps up
to three warm processes (about 200 MB each) with no tools, MCP servers or saved
sessions. For general questions it drafts during pauses, so unfinished sentences
can reach Claude before you stop talking. Change MODEL in claude_cli.py to use
another Claude model. Check it offline with test_claude_cli.py.
Local mode keeps two FastFlowLM processes for Qwen3-VL 4B on the AMD NPU.
The full qwen3vl-it profile handles screen and desktop tasks. The qwen3vl-flash
profile uses the same installed weights and a shorter context for spoken Q&A.
Both bind loopback on dynamically assigned ports. Switching away from Qwen or
closing the bar stops both processes. It never falls back to Codex.
FastFlowLM may check for updates. The private XRT 2.21.75 runtime and matching
AMD XDNA plugin under ../xrt apply only to this model process.

The Hyprland adapter uses freefall-wayland and wtype for input. Background agents, background commands and usage belong to
crew.py, a separate process (user unit freefall-crew) that goes on when the bar closes and ends by itself when nothing is
left to do. The bar and the worker talk to it over crew.sock in $XDG_RUNTIME_DIR/freefall-guide. Its state is in
~/.local/state/freefall. For T3 Code it asks the t3 command for a 12-hour access token, keeps it in memory and revokes it
when it closes. Agents run in T3's and Claude Code's auto mode or Codex's workspace sandbox with automatic review.
Commands to be judged, with your request, go to Claude or Codex. Before “Send” in a chat, the names of the window and field
and your message go to the selected model, which decides whether only a program reads it. Then it does not ask you.

## Instant abilities

Short orders in any wording ("slide over to the next desktop", "make it louder") can run without the main model.
abilities.py starts d3:lite, a small decision model, on the NPU (about 2 GB of memory; the graphics card stays free). It picks one
ability and then judges whether that alone is all you asked for. That takes about 0.6 s, mostly in the pause after your
words, and uses no subscription. Whatever it is not sure of goes to the main model as before. Not with Qwen, which has the NPU to itself.

- The built-in abilities (BASE) never change: workspaces, windows, tabs, scrolling, volume, media, brightness, zoom, lock.
- The main model can use the desktop ones too, in requests of several steps, and it can add, change and forget others:
  "Remember: super plus x brings up my notes board". Those are kept in ~/.config/freefall/abilities.json and can only press one
  shortcut or open one app, through the same safety checks.
- It needs the model once: flm pull d3:lite. Without it, all requests go to the main model.
- ../lab/ability_bench.py on 278 sentences it was not tuned on: 47 of 124 commands ran at once, 1 of 278 sentences ran something wrong.
- House lights: 9 of 13 orders ran at once, none of 293 other sentences was taken for one. In all, 2 of 306 sentences ran something
  wrong ("turn on dark mode" lowered the brightness).

## Lights through Alexa

Freefall can switch, dim and colour the lights that your Alexa knows. It sends Alexa the sentence you would say to an Echo
("turn off the kitchen lights"), as an instant ability or from the main model. Not with Qwen. Set it up once; ROOT is the
folder that holds gui:

    uv venv --python 3.13 ROOT/alexa-env
    uv pip install --python ROOT/alexa-env/bin/python aioamazondevices==18.6.0
    ROOT/alexa-env/bin/python ROOT/gui/alexa.py login

- The login asks for your Amazon e-mail, password and the code of your authenticator app (two-step verification must be on),
  then which Echo carries out the orders. Restart Freefall afterwards.
- Orders for lights, fans, blinds, music and the like run at once. Locks, doors, alarms, heat, plugs and routines ask yes or no first.
- Buying is blocked, also after a yes: only English orders that start like one for a device (turn, set, dim, lock, play...) and hold
  no buying word are sent. Freefall cannot see what a routine or skill of yours does. For a block inside Alexa itself, switch off
  voice purchasing in the Alexa app.
- Stored in ~/.config/freefall/alexa, readable by you only: the tokens of the login and the chosen Echo. Not your e-mail and password.
- To remove it, delete that folder and deregister the device in your Amazon account.
- This is unofficial (the library aioamazondevices, which Home Assistant uses), so Amazon can break it. Alexa gives no result back:
  Freefall knows that a sentence was sent, not what happened.

## On the phone

The Android app is a second microphone, speaker and screen for the Freefall that runs here. It reaches the laptop over Tailscale only.

- Install ROOT/phone/Freefall.apk on the phone. Open it, enter the laptop's Tailscale name, then the 6-digit code that the laptop
  shows. The laptop must be unlocked for that. One phone can be paired; `python3 ROOT/gui/phone.py status`, `pair` and `forget` manage it.
- Talk or type. Answers are written and spoken on the phone. Ask for a file, a picture or the screen and it opens there; drawings,
  marks and placed pictures appear there and not here. The camera button takes a picture of the laptop's screen.
- The screen button shows the laptop's screen live, up to 10 pictures a second, while you talk or type. Tap it for the full screen, pinch
  to zoom. It is off until you switch it on, and pauses while the app is not in front. A busy screen needs up to 2 MB a second.
- Outside the app, and with the phone's screen off, it stays connected: a notification mutes and unmutes the microphone and
  the voice, stops the work or disconnects. Answers and questions come as messages there, which you can answer by typing. The laptop
  counts as in use until you disconnect, so it stays unlocked too. After 10 minutes without a connection the app gives up.
- Unmute or type at the laptop and the voice is there again; the phone stays connected and shows the conversation. Its microphone
  button, or typing there, takes it back. Opening the app alone does not. Messages pop up on the phone only while you talk or type there.
- After 20 seconds without talk the phone goes on standby like the laptop: its microphone stays on and it waits for the name. Only
  sound goes to the laptop then, no silence.
- It may do what it may at the laptop. Sensitive steps ask yes or no on the phone. Buying through Alexa stays blocked.
- While the laptop is locked it sees no screen and does nothing on the desktop. Unlock needs the phone's fingerprint or screen lock.
  The laptop locks again when you disconnect or 60 seconds after the connection is lost.
- Plugged in, the laptop stays awake for the phone, also with the lid closed. On battery it sleeps as before and cannot be reached.
- gui/phone.py is the service (freefall-phone.service, port 47615 on the Tailscale address, only for your own paired device).
  gui/remote.py is the part inside the bar. phone/PROTOCOL.md says what goes over the wire.
- phone/android/build.sh builds the app. The signing key is in ~/.local/share/freefall-phone: keep a copy, an update of the app needs it.

## Memory

memory.py keeps what you tell it across sessions in ~/.config/freefall/memory.json, readable by you only: facts, wishes, and how
something is done here. Say "remember ...", or just mention it; "forget ..." removes it, and a correction changes it. The bar shows
each line as it is saved. At most 60 of 300 characters, since all of them go to the selected model with every request.

- Only your own finished sentences are kept. Reports of agents cannot write to it, and the model is told to ignore pages that ask it
  to. Card numbers are refused, passwords and codes the model is told to leave out.
- It gives no permission: what needs your yes still does.
- Not with Qwen, which has no room for it. You can edit the file yourself; a damaged one is left alone and not used.
- ../lab/live_bar.py memory tries all of this, with a page that asks to be remembered.

## Voice latency

Freefall starts recognizing during pauses. Codex skips periodic partials and receives only the final transcript. In local mode a provisional transcript can start a text-only
answer before the utterance ends. It releases this output only if the final
transcript matches the draft, ignoring trailing sentence punctuation. No draft
has access to desktop tools. Routing uses English phrasing and may miss an
implicit reference to the display. Screen requests, follow-ups with long context,
and desktop control can take considerably longer.

Guide streams explicit written answers while the complete lines go through Freefall's parser.
The NPU worker primes the Guide system prompt with a single-token local request
during startup. This adds initialization work but lets subsequent screen questions
reuse the initial prompt. The cache is held only in the local model process.

The Codex worker shares an app-server. It opens separate text and Guide threads
during startup without sending any user request or screenshot. It reuses an ephemeral thread for up to
12 completed turns with the same instructions. Chat has no tools and uses a
separate thread from desktop planning. An interruption invalidates the thread.
Clear or switch models to start fresh. Spoken answers have no automatic captions.
Spoken playback
starts at a sentence boundary or when the reply finishes.

## Checks

Run these commands from ~/.local/opt/freefall/gui. The benchmarks use a synthetic
image with a red square. They report warm request times after microphone and
capture processing. The Codex benchmark uses subscription quota.

The voice benchmark replays synthetic audio in real time. It times from the last
audible sample to worker output, excluding physical microphone, display and sound
device latency. The Codex variant uses subscription quota.

The task suite in ../lab runs 89 tasks, from single actions to goals, steering, permission, agents, drawing, marking and dictation, in a virtual desktop with a
throwaway home folder. It uses subscription quota. Keep to -j 2 for Codex: more parallel sessions get throttled.

    python3 ../lab/suite.py --model codex -j 2
    python3 ../lab/suite.py goal-tidy --model codex
    for t in start abilities alexa memory agents crew t3 gate recovery open claude_cli ahead dictate spend textmark picture name named standby; do ../squashfs-root/python/bin/python3 -I test_$t.py; done
    for t in bar panel speech; do ../lab/enter.sh python3 ~/.local/opt/freefall/gui/test_$t.py; done
    for t in remote phone draw; do setsid -w python3 test_$t.py; done    # the phone, both sides on the laptop
    ../phone/android/test.sh    # the app, without a phone
    LAB_OUT=/tmp/desk LAB_MODEL=codex ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/phone_desk.py    # a whole laptop for an Android emulator
    ../squashfs-root/python/bin/python3 -I ../lab/first.py codex    # first replies to typical requests, without a desktop
    python3 ../lab/talk.py ../lab/results/<run>/*    # what was said
    python3 ../lab/trace.py ../lab/results/<run>/<case>    # every model turn and command
    LAB_MODEL=codex ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/live_bar.py dictate    # real bar, worker and model
    LAB_MODEL=codex ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/live_bar.py talk    # talking to Freefall in the middle of a dictation
    ../lab/enter.sh env GDK_BACKEND=wayland python3 ~/.local/opt/freefall/lab/mute_probe.py    # mute and unmute, real audio server
    for i in 0 1 2; do ../squashfs-root/python/bin/python3 -I ../lab/ability_bench.py $i 3; done    # instant abilities, needs the NPU
    ../lab/enter.sh ~/.local/opt/freefall/squashfs-root/python/bin/python3 -I ~/.local/opt/freefall/lab/ability_probe.py    # do they work here
    python3 voice_bench.py
    python3 voice_bench.py --codex
    python3 bench.py --local
    python3 bench.py --codex
    systemctl --user status freefall-guide
    journalctl --user -u freefall-guide -n 15
