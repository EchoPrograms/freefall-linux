# Guide

Freefall is a bar that floats over your Hyprland or Sway desktop. Start it from the application menu or with
`~/.local/bin/freefall-gui`. It runs as the user unit `freefall-guide.service`. Closing the bar ends its worker.

In this guide, ROOT means `~/.local/opt/freefall`, where `install.sh` puts everything. For installing, first start,
privacy and safety see [install.md](install.md).

## Controls

- Click the mode button to cycle through **Drive**, **Guide** and **Dry run**. Drive controls the desktop as soon as you
  start the microphone or send text. Guide can draw but cannot operate the desktop. Dry run shows what it would do.
- The square stops the current session. To close Freefall with a key, add one as shown in
  [integrations/README.md](../integrations/README.md).
- Click the microphone to start listening. Wait for **Listening** and speak naturally.
- Say "stop listening" or "mute for a second" for standby. The darker red microphone stays open. After 20 seconds without
  a request it goes on standby by itself, also while it works, and at once when you probably talk to somebody else. That
  standby ends when the work is done, when an agent or a background command reports, or when something needs a yes or no.
  Standby you asked for lasts until you call it. "Do this and that, and then go on standby" works too. See
  [Waking it](#waking-it).
- In standby, speech is transcribed on your computer. Likely wake phrases, and with an NPU also what sounds like a request
  to it, go to the selected model as text to check what you meant. Other speech is not acted on. Say "Freefall",
  "start listening again" or "Freefall, open Firefox" to return. If the check fails, it stays on standby, or goes there
  if you may have asked it to sleep.
- For a full mute, click the active microphone, or say "turn my microphone off". Current work goes on. The square stops
  the session, muted or not. When only background agents or commands are left, it stops those. Speak while it listens to
  interrupt a spoken reply.
- Click the keyboard to type. Press Escape to close the field.
- Right-click the speaker to choose a voice: Heart, Bella, Emma, Michael, Puck or George. Or say "change your voice" or
  "use the Emma voice". The choice is kept in `~/.config/freefall/guide-voice`. More Kokoro voices can be added to
  `VOICES` in `gui/speak.py`.
- The speaker toggles spoken answers. Speech starts with a sentence, a short clause or the first five words, while the
  answer appears. Successful desktop actions stay silent. Freefall only speaks text that is also on screen: answers and
  questions to you.
- Click the model name for a menu. **Model** is the one you talk to: **Codex Terra**, **Claude Haiku** or a
  [local model](#local-models), as far as they are there. A request that is running ends first. The new model gets the conversation too. Kept in
  `~/.config/freefall/guide-model`.
- **Model for tasks**, in the same menu, is the one for new background agents. **Automatic** goes by what is left of each
  subscription. A model you name in the request always wins. Kept in `~/.config/freefall/agent-model`.
- The ring around the orange drop shows what is left of the subscription of the chosen model: the top half for the five
  hours, the bottom half for the week. Yellow from 25%, red from 10%. Point at it for the numbers. A local model has no ring.
- **Fast mode** gives Codex's fast tier: replies start about 0.8 s sooner, and your Codex plan is used about 2.5 times as
  fast. It is off by default. Ask for it in your own words ("can you go quicker?", "save my usage again"), or ask what
  it is.
- While Freefall does something, a slim line in the bar shows what: the command, the text it writes, the words it marks.
  Passwords are masked.
- The small arrow opens details: tokens per second, session duration, tokens used, how much of the subscription of the
  chosen model is left, the speech speed (0.75× to 2×), the name and, for Terra, the effort level. The token speed includes
  hidden reasoning. A few helper calls are not counted.
- To give it another name, type it under **Name** and press Enter. The bar starts anew. The name is the word that wakes
  it, and only the new one works then. Everyday words cause false alarms, and unusual names are often misheard. It is
  kept in `~/.config/freefall/guide-name`. Empty the field to get Freefall back.
- Drag the orange drop to move the bar. One arrow switches edges, the one next to the X [hides the bar](#hiding-the-bar).
- Click the display button to switch screen sharing off before asking something. This stops voice and resets the
  conversation. Reopen Freefall on another monitor to share that one.
- Written text goes away once there was time to read it. Questions stay longer. The model is told which of its text is
  still on screen, and can remove it earlier or keep it longer. The Clear button removes the conversation and drawings.
- With screen sharing on, written text goes where it hides least. An answer about one thing on the screen stands beside
  that thing. Or name a place: "tell me in the top left corner".

## Waking it

- The name wakes it at once, also in the middle of a sentence. Common misspellings of it by the speech recognition count
  too. No model is needed for that.
- After standby that began by itself, you can just ask, without the name. A decision model on the NPU judges the sentence
  first, on your computer. What it takes for a request goes to the chosen model for a second check, with the last exchange
  and what was heard in the last 5 minutes. Unless both are sure, nothing happens. Without that decision model only the
  name and other wake phrases work.
- After standby you asked for, you have to call it.
- It goes on standby at once when you probably talk to somebody else, not only after 20 seconds.
- Said a whole request before you noticed the standby? "Freefall, do what I just said."

What is heard on standby is kept in memory only, for 30 minutes at most, and Clear erases it. Besides the check above, the
last 5 minutes leave your computer only when a request points back to them, and older sentences only when the model asks for
them because you mean something it does not know. While muted nothing is kept.

## Only listen to me

Open the arrow in the bar, press **Record** under **My voice** and read the text aloud. From then on other voices are removed
before speech is recognised, all on your computer.

- The switch **Only listen to me** turns it off, **Forget** deletes the recording.
- Each microphone needs its own recording, the phone too.
- The recording is kept in `~/.config/freefall`, readable by you only.
- It is a convenience, not security: a recording of you could pass. It can also let others through or silence you now and
  then. It uses VoxLock (Apache-2.0) and a voice print.

## Hiding the bar

The arrow next to the X, or "hide the bar", leaves only a small tab at the side of the screen. It shows the state (a turning
arc: works, a dot: listens, two bars: standby, a ring: off, an exclamation mark: error), what is left of the usage, and how
many agents work. Rest the pointer on it for session and tokens.

![The tab while it works, listens, is on standby, is off, and after an error](media/tab.png)

Drag it along the edge or to the other side. Click it or say "show the bar" to get the bar back. A question brings the bar
back until it is answered.

## Requests and follow-ups

- A request can be one action or a goal. For a goal it works out the steps, up to 40 model turns or 10 minutes.
- Drive asks only before something that cannot be taken back: paying, sending, submitting, deleting for good, passwords,
  closing a window you had open. Answer **yes** or **no** by voice, or click. "Yes, but ..." declines and passes on the
  change. Declined actions are never retried by themselves.
- Ctrl+W closes a tab without asking. So does closing a window the task opened, or one you asked to close.
- With toolkit accessibility enabled, Freefall reads the name of the control under a click and of the one that has the
  keyboard. That control decides whether to ask. It also reads the full text of a window, including what is scrolled
  away. If an app hides its controls, a task that mentions sending, deleting or paying asks once.
- A visible terminal that is running something is left alone and a new one opens. Commands that delete for good, publish
  or power off ask first.
- A name that is not an installed app or a folder in your home goes to the model, which works out the website or the
  target on screen. Failed steps go back to it to try another way. Recent turns, including failures, stay in memory until
  you clear them.
- Simple greetings are answered locally.
- Only with a local model do questions in Drive run in Guide. Select Guide yourself for read-only work.

## Going on with a task

- Lights, music on an Echo, and the computer's volume and brightness change at once beside a running task, which does not
  notice. That also works while it waits for a yes or no: the question stays open. Other small errands go through the
  model, which then returns to the task.
- A task that failed, was stopped, met its limit of turns or asked you something is kept for half an hour. "Continue", "try
  again", "finish that", or your answer in any words goes on from there without repeating what worked. Other requests in
  between leave it alone.
- After a no to a question, going on asks again.
- Closing the bar or changing the model forgets the unfinished task.

## Permission override

The open shield on the bar, and the same button in the phone app, stops all questions for permission. It is meant for a
harmless task that keeps asking. **It covers payments, sending, deleting, background commands and the agents, so mind what
runs.** If a question is open, pressing it answers yes.

- Only a real press turns it on. Freefall cannot do that itself.
- It goes off by the same button, when Freefall finds the task finished, and with every restart. The shield is yellow while
  it is on.
- What is refused without a question stays refused, such as buying through Alexa or commands that wreck the system.

## Conversation memory

Every request takes the conversation along: what you said, the answers, and the reports of agents, about half an hour of
talk. So you can give feedback in pieces and then say "pass that on".

- It outlasts a restart, another mode and another model, for a day, in `~/.local/state/freefall/conversation.json`, readable
  by you only and without long numbers. A model you switch to gets it too.
- Clear erases it, and so does switching screen sharing off or on.
- A local model has no room for it and gets the last six messages, shortened.

This is separate from the [facts you ask it to remember](#teaching-it-your-system).

## Teaching it your system

- **Memory.** Say "remember ...", or just mention something worth keeping. "Forget ..." removes it, and a correction
  changes it. The bar shows each line as it is saved. It is kept in `~/.config/freefall/memory.json`, readable by you
  only: at most 60 lines of 300 characters, since all of them go to the model with every request. Only your own finished
  sentences are kept. Reports of agents cannot write to it, and the model is told to ignore pages that ask it to. Card
  numbers are refused, and the model is told to leave out passwords and codes. Memory gives no permission: what needs
  your yes still does. Not with a local model, which has no room for it. You can edit the file; a damaged one is left alone and
  not used.
- **Your keys.** Say "my terminal is Alt plus T". The key must be one your compositor uses to start a program (an `exec`
  binding in Hyprland, `bindsym ... exec` in Sway). It is kept in `~/.config/freefall/launcher-keys.json`. Delete the
  file to forget.
- **Your commands.** "Remember: super plus x brings up my notes board." It can add, change and forget such abilities.
  They are kept in `~/.config/freefall/abilities.json` and can only press one shortcut, open one app, run a built-in
  action or send a checked Alexa order for lights or a song, through the same safety checks.

## Background agents

Freefall hands work that has to be made or worked out (an app, a script, debugging, research) to a bigger model that
works on its own. You can go on using Freefall meanwhile. It tells you when an agent is finished or asks something, and
does what you wanted next, like opening the result. You need your own access to the models you use.

- "Code me a tip calculator website and open it when it's ready", "assign an Astra agent on high effort to find out why
  my build fails", "give this to Opus". Models: Astra 6.3, Sol 6.2, Terra 6.1, Opus 5.6, Sonnet 5.6, Haiku 5.5.
- "Tell it to make the button green" steers without interrupting. "Ask it which file it is editing" gets its own answer.
  "Stop that agent."
- "What are your agents working on?", "how many are running?", "what models are they?", "how much usage is left?"
- "Show me that agent in T3" opens its thread. With [T3 Code](https://github.com/pingdotgg/t3code) running, agents are
  normal threads in its project **Freefall** (`~/Freefall`). Without it they run through Codex or Claude Code.
- "Prompt this agent to ...", "open Codex" and "look at my running agent" are about what is on the screen, not these.
- The gear button shows how many agents work and opens a panel: model, effort, threads, plan, activity, usage left, with
  fields to steer, answer or stop each one.
- Without a named model, and with **Model for tasks** on **Automatic**, it picks Opus or Astra by what is left of each
  subscription and how fast each is used up, and Sol for small jobs or when both run low. Usage is read from the two command
  line tools and costs no model turn.
- Each agent gets its own folder in `~/Freefall`, or the project folder you name.

The task planner picks the model of a task and warns when a plan could run out. See [Plugins](plugins.md).

## Plugins

They add commands, buttons, settings and colours, and run in a sandbox. [Plugins](plugins.md) says which come with Freefall
and how to make one.

## Background terminal

For files, system information and commands nobody needs to watch, Freefall runs a command in the background. Plainly
read-only commands run at once. Others are first judged by Claude Haiku (Codex if that fails). Deleting for good,
administrator rights, uploading, reading secrets and similar ask for your yes or no first. A long command goes on by
itself and is reported when it ends.

## Waiting for something

Freefall can wait for something to happen and then do what you said, while you go on with other things. Just say it:

- "Respond to Sam when he messages."
- "When Builder and Tester are done, open the result."
- "If an agent fails, tell me why."
- "Wait until the screen shows Build passed, then deploy it."
- "In ten minutes, remind me to stretch." "Every time a PDF arrives in Downloads, move it to Documents."

| It can wait for | Meaning |
| --- | --- |
| an agent | done, failed, or ended (done, failed or stopped); or all agents ended |
| a background command | done, failed or ended |
| a message | from a person, if you like in one app |
| the screen | words appear, words go away, or anything changes, on all of it or a part |
| a window | one with certain words in its title opens or closes |
| a file | a file or a pattern like `~/Downloads/*.pdf` changes |
| a time | in some minutes or hours, or at a clock time |

These combine with "and" and "or" ("when Builder is done and it is after 18:00"). All parts of an "and" must have happened,
in any order. One thing can set off several actions.

It happens once, unless you say "whenever" or "every time". "For two hours" ends it after that. The agents panel lists
what is being waited for, each with a button to stop it. You can also ask what Freefall is waiting for, or say "stop
waiting for Sam".

Limits:

- It works while Freefall runs. Hooks are saved and go on with the next start.
- Messages come from desktop notifications. An app that shows none, or whose chat is open in front, is not noticed. The
  name is the one the app shows. There is no message trigger on Windows.
- Only text that is visible on the screen is seen, and nothing while the computer is locked.
- A message goes out by itself only to the person you named when you asked, once each time. Everything else asks as
  usual. What a message or an agent says can never set a new hook.

## Messages and dictation

"Tell Maya I'm late", "prompt this agent to ...", "send it": that is the order to send, so it goes out without another
question. The same message twice, paying and deleting still ask. "Write a reply saying ..." only writes it: say
"send it" when it is right.

"Dictate what I'm saying" or "write down exactly what I'm saying" starts a dictation, and nothing else does. Freefall
writes into the field while you talk and never sends on its own. It keeps your words, unless you ask it to phrase them.
Go on talking to add to it. "No wait, the header, not the footer" corrects what is written. When you talk to Freefall
instead of to the reader ("make that shorter", "Freefall, scroll down"), it does that and does not write it down.
"Send it" or "I'm ready" sends it. "Stop", "cancel" or "Freefall, stop" ends the dictation at once and leaves the text
unsent. A sentence that ends in the middle ("... and") is waited for. Do not type in that field yourself meanwhile:
Freefall corrects from the end and does not see your changes.

## Notepad

Say "draft a message to my landlord", "take notes" or "add that to my notes", and change it over as many requests as you
like ("make the second sentence shorter").

![The bar and the floating notepad with a message to a landlord, the changed day marked](media/notepad.png)

- You do not see the notepad, and Freefall knows that: it reads the new part to you. "Show me the notepad" opens a floating
  box that follows every edit and marks what changed. "Move it to the left", "hide it", or its X.
- "Paste it here" or "put it into the chat" pastes the whole note through the clipboard, which holds it afterwards. It asks
  wherever typing would ask, and sends nothing unless you say so.
- Each note is a text file in `~/.local/state/freefall/notepad`, readable by you only, until you have it deleted. All notes
  together hold 12,000 characters.
- Every request gives the model all notes, so they go to the provider you chose. Not with a local model.

## Marking and reading the screen

"Highlight the adjectives", "circle the total", "underline the sentence about the cost": the model only names the words.
Freefall finds them on the picture of the screen with Tesseract and puts the mark exactly there. Clicks on something with
text snap to that text in the same way, and apps that do not tell their controls are read from the picture. This works in
any app and takes about 0.3 to 0.5 s when needed. Icons without text are placed by the model's eye. Needs Tesseract with
English data.

## Drawing

"Draw a tree" streams 20 to 45 coloured strokes over the screen. Name a place or size to put it somewhere ("a small boat
in the top right"). "Find and highlight ..." and "where is ..." mark something on the screen. Drawings stay until you say
"clear it" or "clear drawings". Freefall draws nothing unless you ask. A local model cannot draw pictures and says
so.

## Pictures

Freefall puts pictures on top of the screen, anywhere and at any size: "put my last screenshot in the top right", "show
that cat picture across the whole screen", "pin this part of the page to the left".

- From a file, an https address, the clipboard, or a fresh screenshot of the screen or a part of it.
- "Make it bigger", "move it down". Undo and clear work as for drawings.
- Clicks go through a picture to what is below.
- Still pictures only (an animation shows its first frame), no svg or pdf (it converts them to png first), and not with
  a local model.

## Acting while you speak

In Drive, each step starts once you move on to the next one. "Open Firefox and go ..." opens Firefox before the sentence
ends. The rest runs when you finish.

- The step you are still saying always waits, and so does a single-step request.
- Typing, Enter, send, delete, buy, close, save and similar steps wait for the full sentence, along with every step after
  them.
- "Wait", "no", "actually", "instead", "if" and similar words stop early steps. Whatever already ran stays done, and the
  model is told about it.
- A step that needs approval is left for the full sentence, which then asks.

## Talking while it works

A running Drive task goes on while you talk. What you say decides what happens:

- "Stop", "cancel", "hold on" or "never mind" stops it.
- A correction, a detail or a new action ("no, the green one", "and turn off emails too") steers the running task.
- A question is answered by voice while the task continues, without screen access.
- Anything else is ignored.

## Turning the laptop screen off (Hyprland only)

"Turn off my laptop screen" blacks out the built-in screen while the computer keeps working, and "turn it on" brings it
back. Any key or pointer movement does too. On ASUS laptops the keyboard light goes off too. It needs a small helper that `install.sh` builds when a C compiler,
`wayland-scanner`, the libwayland development files and `wayland-protocols` are installed.

## Instant abilities (optional, needs an AMD NPU)

With [FastFlowLM](https://github.com/FastFlowLM/FastFlowLM) and `flm pull d3:lite`, short orders in any wording ("slide
over to the next desktop", "make it louder") run without the main model, in about 0.6 s and without using a
subscription. A small decision model (about 2 GB of memory) picks one ability and checks that it is all you asked for.
When it is not sure, the main model gets the request. Without it, everything goes to the main model. Not while a
local model of Freefall's own has the NPU to itself.

The built-in abilities cover workspaces, windows, tabs, scrolling, volume (`wpctl`), media (`playerctl`), brightness
(`brightnessctl`), zoom and lock. Abilities you taught it join them.

## Local models

Freefall works with any server that speaks the OpenAI chat API: Ollama, LM Studio, llama.cpp, vLLM and others.

1. Start the server and load a model there.
2. Click the model name on the bar, then **Model**, **Local model address…**, and enter the address, like
   `http://localhost:11434/v1` (Ollama) or `http://localhost:1234/v1` (LM Studio).
3. The models of that server now appear under **Model**. The list is read anew each time you open the menu.

- To see the screen and act on it, the model has to take pictures (a vision model). Freefall tries that when it starts.
  A text-only model answers questions, but knows nothing of the screen.
- Small models (4B) answer questions about the screen, but often get stuck on tasks with several steps. Use a larger one for those.
- Give it at least 8192 tokens of context. Some servers start with less and then cut off the instructions without a word.
- `http://` works for this computer and your own network, not for a server on the internet, which needs `https://`. What
  goes to another computer over `http://` is not encrypted. Servers that want a key are not supported.
- It never falls back to a cloud model, also when the server is down. Background agents, and the check of commands, still
  use Codex or Claude.
- The address is kept in `~/.config/freefall/local-endpoint`. To remove it, empty the field.

On an AMD NPU, Freefall can also run the models itself: with [FastFlowLM](https://github.com/FastFlowLM/FastFlowLM) installed,
the chat models you pulled (`flm pull qwen3vl-it:4b`) appear in the menu with **NPU** behind the name, without an address. With
`qwen3vl-flash:4b` as well, Qwen3-VL answers spoken questions faster. They listen on this computer only and stop when you
switch away or close the bar. If your system XRT driver does not fit, a private copy can be put in `ROOT/xrt`; it applies to
the model processes only.

## Lights and music through Alexa (optional)

Freefall can switch, dim and colour the lights your Alexa knows. It sends Alexa the sentence you would say to an Echo
("turn off the kitchen lights"). A local model cannot do that by itself, only through
[instant abilities](#instant-abilities-optional-needs-an-amd-npu). Set it up once (this needs [uv](https://docs.astral.sh/uv/), as it wants
Python 3.13):

    uv venv --python 3.13 ~/.local/opt/freefall/alexa-env
    uv pip install --python ~/.local/opt/freefall/alexa-env/bin/python aioamazondevices==18.6.0
    ~/.local/opt/freefall/alexa-env/bin/python ~/.local/opt/freefall/gui/alexa.py login

- The login asks for your Amazon e-mail, password and the code of your authenticator app (two-step verification must be
  on), then which Echo carries out the orders. Restart Freefall afterwards.
- "Play Thriller by Michael Jackson on the kitchen Echo" starts on that Echo from Spotify, without a model. Use the name from
  the Alexa app; "my Echo Dot" is the one you chose at login. "Stop the music on the kitchen Echo" ends it.
- It works in a command you teach: "When I say party time, tell Alexa to play Thriller on the kitchen Echo."
- "Which lights are on?" or "is the hall lamp off?" reads the states from Alexa and changes nothing. Offline means that Alexa
  cannot reach the device, so its state is unknown. Temperatures, locks and sensors are not read.
- Orders for lights, fans, blinds, music and the like run at once. Locks, doors, alarms, heat, plugs and routines ask yes
  or no first.
- Buying is blocked, also after a yes: only English orders that start like one for a device and hold no buying word are
  sent. Freefall cannot see what a routine or skill of yours does. For a block inside Alexa itself, switch off voice
  purchasing in the Alexa app.
- `~/.config/freefall/alexa`, readable by you only, holds the login tokens and the chosen Echo. Not your e-mail and
  password.
- To remove it, delete that folder and `ROOT/alexa-env`, and deregister the device in your Amazon account.
- This is unofficial (the library aioamazondevices, which Home Assistant uses), so Amazon can break it. Alexa gives no
  result back: Freefall knows that a sentence was sent, not what happened.

## On the phone

The Android app is a second microphone, speaker and screen for the Freefall that runs on your computer. It reaches it over
Tailscale only.

- On the computer run `./install.sh --phone`. Build the app as in [install.md](install.md#phone-app) and install it on the
  phone. Open it, enter the computer's Tailscale name, then the 6-digit code the computer shows. The computer must be
  unlocked for that. One phone can be paired. `/usr/bin/python3 ~/.local/opt/freefall/gui/phone.py status`, `pair` and
  `forget` manage it.
- Talk or type. Answers are written and spoken on the phone. Ask for a file, a picture or the screen and it opens there;
  drawings, marks and placed pictures appear there and not on the computer. The camera button takes a picture of the
  computer's screen.
- Add up to 4 pictures to a message, or share them to Freefall from another app. They wait in the text field until you send.
- **Tasks** lists the background agents and commands. Open one to read its messages and result, and write to an agent, also
  with pictures.
- The ring around the status dot shows the usage left, as in the bar. Tap it for the numbers.
- The menu has the model, the model for tasks, a new conversation, the phone's own speech speed, and locking the computer.
- The screen button shows the screen live, up to 10 pictures a second, while you talk or type. Tap it for the full screen,
  pinch to zoom. It is off until you switch it on, and pauses while the app is not in front. A busy screen needs up to
  2 MB a second.
- **Companion mode**, in the menu, makes the phone a control pad while you sit at the computer: what Freefall says and does,
  its questions, the computer's microphone, voice, volume, brightness, music, workspaces, windows and screen, the notepad,
  the tasks, and what is left of both Codex and Claude. Microphone and voice stay at the computer, and the bar goes to the
  side until you leave.
- **Independent mode** has the same controls for use away from the computer: microphone and voice are on the phone, and the
  live view shows the desktop above the buttons.
- **Notepad**, in the menu, shows all notes and follows every edit. Not while the computer is locked.
- Tap **Screen on** or **Screen off** under the title to switch the computer's built-in screen.
- The microphone button goes on standby first. A tap on standby mutes, the next one listens again.
- Outside the app, and with the phone's screen off, it stays connected: a notification mutes and unmutes the microphone
  and the voice, stops the work or disconnects. Answers and questions come as messages there, which you can answer by
  typing. The computer counts as in use until you disconnect, so it stays unlocked too. After 10 minutes without a
  connection the app gives up.
- Unmute or type at the computer and the voice is there again; the phone stays connected and shows the conversation. Its
  microphone button, or typing there, takes it back. Opening the app alone does not.
- After 20 seconds without talk the phone goes on standby: its microphone stays on and it waits for the name. Only sound
  goes to the computer then, no silence.
- It may do what it may at the computer. Sensitive steps ask yes or no on the phone. Buying through Alexa stays blocked.
- While the computer is locked it sees no screen and does nothing on the desktop. Unlock needs the phone's fingerprint or
  screen lock. The computer locks again when you disconnect, or 60 seconds after the connection is lost. Anyone who can
  unlock your paired phone can therefore unlock your computer: keep a screen lock on it, and run `phone.py forget` if it
  is lost.
- Plugged in, the computer stays awake for the phone, also with the lid closed. On battery it sleeps as usual and cannot
  be reached.
- The service is `freefall-phone.service`, port 47615 on the Tailscale address, only for your own paired device.
  [phone/PROTOCOL.md](../phone/PROTOCOL.md) says what goes over the wire.

### Without the computer

When the computer cannot be reached, or none is paired, the Android app goes on by itself as **local mode**. It then talks to
Codex directly, with your ChatGPT subscription. Once the computer is back, everything is as above.

- Without a paired computer, tap **Use without a laptop**. With one, the app changes over by itself, says "On this phone" and
  keeps looking for the computer.
- Tap **Connect Codex** once and sign in with your ChatGPT account in the phone's browser.
- Talk or type, also with pictures. It answers, searches the web and keeps notes. Speech uses the phone's own recognition and
  voice, so those must be installed; recognition stays on the phone if Android offers that, else Android's service does it.
- It cannot see, open or do anything on the computer.
- **Remember**: "Remember that the bike code is blue" is only kept, and nothing is started by it. Ask for it, correct it or have it
  forgotten later. **Memory** in the menu shows all of it; tap an entry to remove it.
- **Requests for the computer**: "When the laptop is back, start an agent that tidies the downloads" waits, and runs by itself
  once the computer is connected. Say several at once, if you like. They run one after the other, in your order and each only
  once, as if you had typed them on the phone: sensitive steps still ask. At most 20 wait. **For the laptop** in the menu shows
  them; tap one to remove it.
- Notes and memories are kept on both sides. What changed on the phone goes to the computer when it connects, and the other way
  round. If a note changed on both, the phone's becomes "Shopping phone" next to "Shopping", so that nothing is lost. While the
  computer is locked, the phone gets none of its notes and memories.
- With the app closed, the phone looks for the computer about every 15 minutes while something waits, so it can take that long.
  Android may delay it to save power. Opening the app does it at once. After **Force stop** in Android's settings it only
  goes on when you open the app.
- **Alexa** in the menu signs the phone in to Amazon by itself: it does not get the computer's sign-in. Choose the Echo that
  carries out the orders. The rules are those [above](#lights-and-music-through-alexa-optional): doors, heat and the like ask
  first, and buying is blocked.
- The sign-ins, notes, memories and requests are in the app's private storage and are left out of Android's backups. **Sign out of Codex** is
  in the menu, **Sign out** of Alexa on its page. Also deregister the device in your Amazon account.
- Both sign-ins are unofficial uses of OpenAI's and Amazon's services, so either can stop working.

### In a browser

The web app does what the Android app does, in a browser on a phone or a computer, and adds **Computer mode**: you see the
computer's screen and use it with your own mouse, fingers and keyboard.

- Start it in the bar (click the model name, then **Web app**), in the Android app's menu, or with
  `/usr/bin/python3 ~/.local/opt/freefall/gui/phone.py web start`. `web stop`, `web 47700` (another port) and `web` (its state)
  work the same way. It is off until then, and needs the phone service and Tailscale.
- Open the address shown there, press **Connect**, and enter the code that the unlocked computer shows. Each browser pairs once.
- The browser warns about the certificate the first time, as it is the computer's own. With HTTPS certificates switched on in
  Tailscale's admin console (DNS page), Freefall uses a trusted one after the next start and the warning goes. That
  publishes the computer's name in public certificate logs.
- Computer mode is in the menu. Click the picture and your keys go to the computer; **Full screen** also passes on shortcuts
  like Super and Alt+Tab, in Chrome. On a phone: tap to click, hold for a right click, hold and move to drag, one finger
  scrolls, two fingers zoom, and the keyboard button has Ctrl, Alt, Super and arrows.
- Key positions count as on a US keyboard.
- Unlock asks for the computer's password and types it into its real lock screen. It locks again when that browser is gone
  for a minute.
- The phone app and browsers can stay open together. Whichever you look at or talk to has the assistant; the others wait.
- `phone.py forget` also forgets all browsers.

<img src="media/phone-companion.png" alt="The buttons of companion mode: light, desktop, sound, music, microphone" width="270">
<img src="media/phone-notepad.png" alt="The notepad on the phone with a shopping list" width="270">

## Data flow

You can pause in a request. Freefall already thinks, but says and does nothing until you have been quiet for about 1.4 s, or 2 s
when the sentence seems to go on. What you add before the answer starts belongs to the same request. "Stop" works at once, and
so do instant commands.

Audio stays on your computer. Kokoro 82M makes the speech on the CPU (about 600 MB of memory while the bar is open). A
temporary PipeWire echo canceller routes only this session's input and speech output. Silero detects speech and Parakeet
transcribes it. In Drive, finished steps of a sentence can trigger actions and reach the model before you stop talking.
The microphone stays on while it speaks, so nearby voices or loud playback may interrupt a reply or start a new turn.

With sharing on, the chosen display is sampled about every 300 ms while you speak and during screen tasks. Typed requests
use a single capture. There is no window redaction. Frames, transcript and recent text history go to the selected
provider. Samples are held in memory. Clear before discussing unrelated private things: another model gets the conversation
too.

- **Codex**: uses the ChatGPT provider of Freefall 0.3.2 and `~/.config/freefall/config.toml`, through one read-only
  Codex app-server and your Codex sign-in.
- **Claude**: your signed-in Claude Code and its quota. Up to three warm processes (about 200 MB each) with no tools, MCP
  servers or saved sessions. For general questions it drafts during pauses, so unfinished sentences can reach Claude
  before you stop talking. Change `MODEL` in `gui/claude_cli.py` to use another Claude model.
- **Agents and commands**: run by a separate process (`freefall-crew`) that goes on when the bar closes and ends when
  nothing is left to do. Its state is in `~/.local/state/freefall`. Agents run in the auto mode of T3 Code or Claude Code,
  or Codex's workspace sandbox with automatic review. Commands to be judged, with your request, go to Claude or Codex.
  Before "Send" in a chat, the names of the window and field and your message go to the model, which decides whether only
  a program reads it; then it does not ask you.

## When something is wrong

    systemctl --user status freefall-guide
    journalctl --user -u freefall-guide -n 30

- The services get the `PATH` you had when you ran `install.sh`. After installing `codex`, `claude` or `node` somewhere
  new, run `install.sh` again.
- If you installed Codex after Freefall, add `codex_bin = "/full/path/to/codex"` to `~/.config/freefall/config.toml` if it
  is not found.
